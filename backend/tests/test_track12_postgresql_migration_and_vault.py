"""Track 12 TDD Suite: PostgreSQL 17 Migration (`phonefarm-postgres` on `127.0.0.1:5439`)
and Unified Credentials & Self-Learning Persistence in PostgreSQL.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
import yaml
from fastapi.testclient import TestClient
from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.ai.telemetry import AiTokenUsage, LlmTelemetryStore
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.db.migration import migrate_all_legacy_data_to_postgres
from phonefarm.domain.entity_vault import EntityVaultDB, OnboardingPersona

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    """Create an isolated PostgreSQL schema on `127.0.0.1:5439` and drop it on teardown."""
    schema_name = f"test_pf_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def test_core_settings_parses_and_masks_postgresql_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "PHONEFARM_DATABASE_URL",
        "postgresql://phonefarm:SuperSecretPass2026@127.0.0.1:5439/phonefarm",
    )
    settings = CoreSettings.from_env()
    assert settings.database_url.startswith("postgresql://phonefarm:")
    masked = settings.masked_database_url()
    assert "SuperSecretPass2026" not in masked
    assert "127.0.0.1:5439/phonefarm" in masked


def test_entity_vault_experience_and_telemetry_operate_on_live_postgresql(
    pg_test_schema: tuple[str, str],
) -> None:
    dsn, schema = pg_test_schema

    vault = EntityVaultDB(dsn=dsn, schema=schema)
    exp = LlmExperienceStore(dsn=dsn, schema=schema)
    tel = LlmTelemetryStore(dsn=dsn, schema=schema, daily_call_budget=100)

    try:
        assert vault.backend_kind == "postgresql"
        assert exp.backend_kind == "postgresql"
        assert tel.backend_kind == "postgresql"

        # 1. Entity & Credential CRUD in PostgreSQL
        dev = vault.upsert_device_entity(
            device_id="67031JEA321773",
            display_name="Pixel 10a Stand",
            model="Pixel 10a",
            driver_kind="physical",
        )
        assert dev.device_id == "67031JEA321773"

        onboarded = vault.prepare_onboarding_credentials(
            device_id="67031JEA321773",
            service_domain="https://accounts.google.com/signup",
            persona=OnboardingPersona(
                first_name="Алексей",
                last_name="Смирнов",
                username_seed="alexey.pg.2026",
            ),
        )
        assert onboarded.login == "alexey.pg.2026@gmail.com"
        fetched = vault.get_credentials("67031JEA321773", "google.com")
        assert fetched is not None
        assert fetched.password == onboarded.password
        assert fetched.extra_fields["onboarding_status"] == "pending_verification"

        verified = vault.mark_onboarding_verified("67031JEA321773", "google.com")
        assert verified is not None
        assert verified.extra_fields["onboarding_status"] == "verified"
        assert (
            vault.resolve_preferred_email_for_device("67031JEA321773")
            == "alexey.pg.2026@gmail.com"
        )

        # Domain profile selector overrides persist across fresh PostgreSQL connections
        vault.save_domain_step_override(
            "proton.me",
            "tap_entry_register",
            {"selector": {"resource_id": "proton_pg_btn"}},
        )

        # 2. LLM Self-Learning Experience in PostgreSQL
        exp.record_outcome(
            service_domain="google.com",
            step_suffix="tap_entry_register",
            action_kind="calibration_patch_verified",
            outcome="success",
            selector={"resource_id": "google_pg_btn"},
            detail_ru="Проверка записи опыта в PostgreSQL",
            iteration=3,
            score_before=0.25,
            score_after=0.55,
        )
        exp.record_outcome(
            service_domain="google.com",
            step_suffix="tap_entry_register",
            action_kind="step_failure",
            outcome="failure",
            selector={"resource_id": "dead_btn"},
            detail_ru="Устаревший селектор",
            iteration=1,
        )
        assert exp.is_selector_known_failed(
            "google.com",
            "tap_entry_register",
            {"resource_id": "dead_btn"},
        )
        mem = exp.build_prompt_memory("google.com", "tap_entry_register")
        assert len(mem["verified_successes"]) == 1
        assert len(mem["forbidden_failures"]) == 1

        # 3. LLM Telemetry persists in PostgreSQL across reopen
        tel.record_call(
            operation="ai_branch",
            model="grok-4.7",
            status="ok",
            latency_ms=420,
            usage=AiTokenUsage(input_tokens=300, output_tokens=80, total_tokens=380),
        )
    finally:
        vault.close()
        exp.close()
        tel.close()

    # Re-open fresh connections to verify true PostgreSQL persistence
    vault2 = EntityVaultDB(dsn=dsn, schema=schema)
    exp2 = LlmExperienceStore(dsn=dsn, schema=schema)
    tel2 = LlmTelemetryStore(dsn=dsn, schema=schema)
    try:
        prof = vault2.get_domain_profile("proton.me")
        assert prof.step_overrides["tap_entry_register"]["selector"] == {
            "resource_id": "proton_pg_btn"
        }
        assert exp2.summary().total_records == 2
        assert tel2.snapshot().total_tokens == 380
    finally:
        vault2.close()
        exp2.close()
        tel2.close()


def test_idempotent_migration_transfers_legacy_sqlite_and_scenario_accounts_to_postgresql(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema

    # Prepare synthetic legacy SQLite databases + scenario YAML with embedded credentials
    legacy_entities_db = tmp_path / "phonefarm_entities.db"
    with sqlite3.connect(str(legacy_entities_db)) as conn:
        conn.executescript(
            """
            CREATE TABLE device_entities (
                device_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                model TEXT NOT NULL,
                driver_kind TEXT NOT NULL,
                assigned_proxy TEXT NOT NULL,
                notes TEXT NOT NULL,
                updated_at_ms INTEGER NOT NULL
            );
            CREATE TABLE entity_credentials (
                device_id TEXT NOT NULL,
                service_domain TEXT NOT NULL,
                login TEXT NOT NULL,
                password TEXT NOT NULL,
                display_name TEXT NOT NULL,
                extra_fields_json TEXT NOT NULL,
                updated_at_ms INTEGER NOT NULL,
                PRIMARY KEY (device_id, service_domain)
            );
            CREATE TABLE domain_profiles (
                domain TEXT PRIMARY KEY,
                profile_json TEXT NOT NULL,
                updated_at_ms INTEGER NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO device_entities VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("67031JEA321773", "Pixel 10a", "Pixel 10a", "physical", "", "", 1798180562828),
        )
        conn.execute(
            "INSERT INTO entity_credentials VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "*",
                "automationexercise.com",
                "phonefarm.verified.20261220@mailinator.com",
                "PfLive!Pass2026",
                "Verified Shop Account",
                '{"onboarding_status":"verified"}',
                1798138542897,
            ),
        )
        conn.commit()

    legacy_exp_db = tmp_path / "phonefarm_ai_experience.db"
    with sqlite3.connect(str(legacy_exp_db)) as conn:
        conn.execute(
            """
            CREATE TABLE llm_experience (
                record_id TEXT PRIMARY KEY,
                timestamp_ms INTEGER NOT NULL,
                service_domain TEXT NOT NULL,
                step_suffix TEXT NOT NULL,
                action_kind TEXT NOT NULL,
                outcome TEXT NOT NULL,
                selector_key TEXT NOT NULL,
                selector_json TEXT NOT NULL,
                branch_key TEXT NOT NULL,
                screen_signature TEXT NOT NULL,
                detail_ru TEXT NOT NULL,
                iteration INTEGER NOT NULL,
                score_before REAL,
                score_after REAL
            )
            """
        )
        conn.execute(
            "INSERT INTO llm_experience VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "rec-legacy-001",
                1798384337428,
                "google.com",
                "tap_entry_register",
                "calibration_patch_verified",
                "success",
                "78d3ecd100bb0c9be5833256",
                '{"resource_id":"google_mobile_create_personal"}',
                "",
                "76636d3fadf4fb77",
                "Мигрированная запись из SQLite",
                2,
                0.1,
                0.25,
            ),
        )
        conn.commit()

    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()
    (scenarios_dir / "sample_onboarding.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.4",
                "id": "sample_onboarding",
                "name": "Тест переноса доступов",
                "variables": {
                    "b1__register_url": "https://passport.yandex.ru/registration",
                    "b1__username": "alexey.assist.2026",
                    "b1__password": "Pf!9MigratedYandexPass",
                },
                "steps": [],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    report1 = migrate_all_legacy_data_to_postgres(
        dsn=dsn,
        schema=schema,
        legacy_entities_db_path=legacy_entities_db,
        legacy_experience_db_path=legacy_exp_db,
        scenarios_dir=scenarios_dir,
        remove_sqlite_after_verify=False,
    )
    assert report1.migrated_entities >= 1
    assert report1.migrated_credentials >= 2
    assert report1.migrated_experience_records == 1

    # Running a second time must be 100% idempotent (no duplicates, no crashes)
    report2 = migrate_all_legacy_data_to_postgres(
        dsn=dsn,
        schema=schema,
        legacy_entities_db_path=legacy_entities_db,
        legacy_experience_db_path=legacy_exp_db,
        scenarios_dir=scenarios_dir,
        remove_sqlite_after_verify=True,
    )
    assert report2.total_pg_experience_records == 1
    assert not legacy_entities_db.exists()
    assert not legacy_exp_db.exists()

    vault = EntityVaultDB(dsn=dsn, schema=schema)
    try:
        shop_cred = vault.get_credentials("*", "automationexercise.com")
        assert shop_cred is not None
        assert shop_cred.password == "PfLive!Pass2026"

        ya_cred = vault.get_credentials("*", "ya.ru")
        assert ya_cred is not None
        assert ya_cred.login == "alexey.assist.2026@yandex.ru"
        assert ya_cred.password == "Pf!9MigratedYandexPass"
    finally:
        vault.close()


def test_api_health_reports_postgresql_backend_and_yaml_blueprints_hold_no_plaintext_passwords(
    pg_test_schema: tuple[str, str],
) -> None:
    dsn, schema = pg_test_schema
    settings = CoreSettings(database_url=dsn)
    vault = EntityVaultDB(dsn=dsn, schema=schema)
    exp = LlmExperienceStore(dsn=dsn, schema=schema)
    app = create_app(
        settings=settings,
        entity_vault=vault,
        experience_store=exp,
    )
    try:
        with TestClient(app) as client:
            resp = client.get("/api/health")
            assert resp.status_code == 200
            body = resp.json()
            assert body["database_backend"] == "postgresql"
    finally:
        vault.close()
        exp.close()

    repo_root = Path(__file__).resolve().parents[2]
    for yaml_path in sorted((repo_root / "scenarios").glob("*.yaml")):
        raw = yaml_path.read_text(encoding="utf-8")
        assert "PfLive!Pass2026" not in raw, f"Plaintext password left in {yaml_path.name}"
        assert "Pf!9" not in raw, f"Generated plaintext password left in {yaml_path.name}"
