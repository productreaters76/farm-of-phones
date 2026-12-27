"""Idempotent data & credentials migration from legacy SQLite `.db` files, JSON telemetry,
and scenario YAML variables into PostgreSQL 17 (`phonefarm-postgres` on `127.0.0.1:5439`).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict

from phonefarm.ai.experience import (
    ExperienceOutcomeKind,
    ExperienceOutcomeRecord,
    LlmExperienceStore,
)
from phonefarm.ai.telemetry import LlmTelemetryStore
from phonefarm.domain.entity_vault import (
    DomainProfileSpec,
    EntityVaultDB,
    normalize_service_domain,
)

_DEFAULT_EMAIL_SUFFIXES: dict[str, str] = {
    "google.com": "@gmail.com",
    "ya.ru": "@yandex.ru",
    "proton.me": "@proton.me",
}


class PostgresMigrationReport(BaseModel):
    """Structured summary of migrated entities, credentials, domain profiles, and LLM records."""

    model_config = ConfigDict(extra="forbid")

    migrated_entities: int = 0
    migrated_credentials: int = 0
    migrated_domain_profiles: int = 0
    migrated_experience_records: int = 0
    migrated_telemetry: bool = False
    total_pg_entities: int = 0
    total_pg_credentials: int = 0
    total_pg_domain_profiles: int = 0
    total_pg_experience_records: int = 0
    removed_legacy_sqlite_files: list[str] = []


def _extract_accounts_from_scenarios_dir(
    scenarios_dir: Path | None,
) -> list[dict[str, Any]]:
    """Harvest any service credentials previously stored inside `scenarios/*.yaml` variables."""
    if scenarios_dir is None or not scenarios_dir.is_dir():
        return []

    harvested: list[dict[str, Any]] = []
    for path in sorted(scenarios_dir.glob("*.y*ml")):
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(raw, dict):
            continue
        vars_map = raw.get("variables")
        if not isinstance(vars_map, dict):
            continue

        # 1. Direct top-level `(login_url, email/login, password)`
        if "login_url" in vars_map and "password" in vars_map:
            url_val = str(vars_map.get("login_url") or "").strip()
            pwd_val = str(vars_map.get("password") or "").strip()
            login_val = str(vars_map.get("email") or vars_map.get("login") or "").strip()
            dom = normalize_service_domain(url_val)
            if dom != "generic" and login_val and pwd_val:
                harvested.append(
                    {
                        "service_domain": dom,
                        "login": login_val,
                        "password": pwd_val,
                        "display_name": f"{login_val} ({dom})",
                        "extra_fields": {"source": path.name},
                    }
                )

        # 2. Namespaced block variables (`<block_id>__register_url` / `<block_id>__site_url`)
        prefixes: set[str] = set()
        for k in vars_map:
            s_key = str(k)
            if "__" in s_key:
                prefixes.add(s_key.split("__", 1)[0])

        for pfx in sorted(prefixes):
            url_val = str(
                vars_map.get(f"{pfx}__register_url")
                or vars_map.get(f"{pfx}__site_url")
                or vars_map.get(f"{pfx}__login_url")
                or ""
            ).strip()
            pwd_val = str(vars_map.get(f"{pfx}__password") or "").strip()
            if not url_val or not pwd_val:
                continue
            dom = normalize_service_domain(url_val)
            if dom == "generic":
                continue

            raw_user = str(
                vars_map.get(f"{pfx}__username") or vars_map.get(f"{pfx}__login") or ""
            ).strip()
            raw_email = str(vars_map.get(f"{pfx}__email") or "").strip()
            fname = str(vars_map.get(f"{pfx}__first_name") or "").strip()
            lname = str(vars_map.get(f"{pfx}__last_name") or "").strip()

            suffix = _DEFAULT_EMAIL_SUFFIXES.get(dom, "")
            if raw_user and suffix and "@" not in raw_user:
                resolved_login = f"{raw_user}{suffix}"
            elif raw_user:
                resolved_login = raw_user
            else:
                resolved_login = raw_email

            if not resolved_login:
                continue

            extra: dict[str, str] = {
                "onboarding_status": "pending_verification",
                "migrated_from_scenario": path.name,
            }
            if raw_user:
                extra["username_local"] = raw_user.split("@", 1)[0]
            if raw_email:
                extra["registered_email"] = raw_email
            if fname:
                extra["first_name"] = fname
            if lname:
                extra["last_name"] = lname

            full_disp = f"{fname} {lname}".strip() or f"{resolved_login} ({dom})"
            harvested.append(
                {
                    "service_domain": dom,
                    "login": resolved_login,
                    "password": pwd_val,
                    "display_name": full_disp,
                    "extra_fields": extra,
                }
            )
    return harvested


def _unlink_sqlite_family(db_file: Path) -> list[str]:
    removed: list[str] = []
    for candidate in (
        db_file,
        Path(f"{db_file}-wal"),
        Path(f"{db_file}-shm"),
    ):
        if candidate.is_file():
            candidate.unlink()
            removed.append(str(candidate))
    return removed


def migrate_all_legacy_data_to_postgres(
    *,
    dsn: str,
    schema: str = "public",
    legacy_entities_db_path: Path | None = None,
    legacy_experience_db_path: Path | None = None,
    legacy_telemetry_json_path: Path | None = None,
    domain_profiles_path: Path | None = None,
    scenarios_dir: Path | None = None,
    remove_sqlite_after_verify: bool = False,
) -> PostgresMigrationReport:
    """Idempotently migrate all legacy SQLite tables, JSON telemetry, and YAML accounts into PG."""
    vault = EntityVaultDB(
        dsn=dsn,
        schema=schema,
        domain_profiles_path=domain_profiles_path,
        seed_defaults=True,
    )
    exp = LlmExperienceStore(dsn=dsn, schema=schema)
    tel = LlmTelemetryStore(dsn=dsn, schema=schema)

    migrated_entities = 0
    migrated_creds = 0
    migrated_profiles = 0
    migrated_exp = 0
    migrated_tel = False

    try:
        # 1. Legacy `phonefarm_entities.db`
        if legacy_entities_db_path is not None and legacy_entities_db_path.is_file():
            with sqlite3.connect(str(legacy_entities_db_path)) as s_conn:
                s_conn.row_factory = sqlite3.Row
                tables = {
                    str(r[0])
                    for r in s_conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                if "device_entities" in tables:
                    for row in s_conn.execute("SELECT * FROM device_entities").fetchall():
                        vault.upsert_device_entity(
                            device_id=str(row["device_id"]),
                            display_name=str(row["display_name"]),
                            model=str(row["model"]),
                            driver_kind=str(row["driver_kind"]),
                            assigned_proxy=str(row["assigned_proxy"]),
                            notes=str(row["notes"]),
                        )
                        migrated_entities += 1

                if "domain_profiles" in tables:
                    for row in s_conn.execute("SELECT * FROM domain_profiles").fetchall():
                        try:
                            prof = DomainProfileSpec.model_validate_json(str(row["profile_json"]))
                            base_prof = vault.get_domain_profile(prof.domain)
                            merged_overrides = {
                                **base_prof.step_overrides,
                                **prof.step_overrides,
                            }
                            merged_prof = base_prof.model_copy(
                                update={
                                    "step_overrides": merged_overrides,
                                    "updated_at_ms": max(
                                        base_prof.updated_at_ms,
                                        prof.updated_at_ms,
                                    ),
                                }
                            )
                            vault.upsert_domain_profile(merged_prof)
                            migrated_profiles += 1
                        except Exception:
                            continue

                if "entity_credentials" in tables:
                    for row in s_conn.execute("SELECT * FROM entity_credentials").fetchall():
                        try:
                            raw_extra = json.loads(str(row["extra_fields_json"] or "{}"))
                            extra = (
                                {str(k): str(v) for k, v in raw_extra.items()}
                                if isinstance(raw_extra, dict)
                                else {}
                            )
                        except Exception:
                            extra = {}
                        vault.upsert_credentials(
                            device_id=str(row["device_id"]),
                            service_domain=str(row["service_domain"]),
                            login=str(row["login"]),
                            password=str(row["password"]),
                            display_name=str(row["display_name"]),
                            extra_fields=extra,
                        )
                        migrated_creds += 1

        # 2. Harvest any accounts embedded in `scenarios/*.yaml`
        for item in _extract_accounts_from_scenarios_dir(scenarios_dir):
            dom = str(item["service_domain"])
            existing = vault.get_credentials("*", dom, include_wildcard_fallback=False)
            if (
                existing is not None
                and existing.extra_fields.get("onboarding_status") == "verified"
            ):
                # Keep already-verified credentials intact without overwriting with unverified seed
                continue
            vault.upsert_credentials(
                device_id="*",
                service_domain=dom,
                login=str(item["login"]),
                password=str(item["password"]),
                display_name=str(item["display_name"]),
                extra_fields=dict(item["extra_fields"]),
            )
            migrated_creds += 1

        # 3. Legacy `phonefarm_ai_experience.db`
        if legacy_experience_db_path is not None and legacy_experience_db_path.is_file():
            with sqlite3.connect(str(legacy_experience_db_path)) as e_conn:
                e_conn.row_factory = sqlite3.Row
                tables = {
                    str(r[0])
                    for r in e_conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                if "llm_experience" in tables:
                    for row in e_conn.execute("SELECT * FROM llm_experience").fetchall():
                        raw_sel = str(row["selector_json"] or "")
                        sel_obj = json.loads(raw_sel) if raw_sel else None
                        outcome_lit: ExperienceOutcomeKind = (
                            "success" if str(row["outcome"]) == "success" else "failure"
                        )
                        rec = ExperienceOutcomeRecord(
                            record_id=str(row["record_id"]),
                            timestamp_ms=int(row["timestamp_ms"]),
                            service_domain=str(row["service_domain"]),
                            step_suffix=str(row["step_suffix"]),
                            action_kind=str(row["action_kind"]),
                            outcome=outcome_lit,
                            selector=sel_obj if isinstance(sel_obj, dict) else None,
                            branch_key=str(row["branch_key"]) if row["branch_key"] else None,
                            screen_signature=str(row["screen_signature"] or ""),
                            detail_ru=str(row["detail_ru"] or ""),
                            iteration=int(row["iteration"] or 0),
                            score_before=(
                                float(row["score_before"])
                                if row["score_before"] is not None
                                else None
                            ),
                            score_after=(
                                float(row["score_after"])
                                if row["score_after"] is not None
                                else None
                            ),
                        )
                        exp.upsert_historical_record(rec)
                        migrated_exp += 1

        # 4. Legacy `llm_usage_telemetry.json`
        if legacy_telemetry_json_path is not None and legacy_telemetry_json_path.is_file():
            try:
                raw_tel = json.loads(legacy_telemetry_json_path.read_text(encoding="utf-8"))
                if isinstance(raw_tel, dict):
                    tel.import_legacy_payload(raw_tel)
                    migrated_tel = True
            except Exception:
                pass

        total_entities = len(vault.list_device_entities())
        total_creds = len(vault.list_credentials())
        total_profiles = len(vault.list_domain_profiles())
        total_exp = exp.summary().total_records
    finally:
        vault.close()
        exp.close()
        tel.close()

    removed_files: list[str] = []
    if remove_sqlite_after_verify:
        if legacy_entities_db_path is not None and total_creds >= 1:
            removed_files.extend(_unlink_sqlite_family(legacy_entities_db_path))
        if legacy_experience_db_path is not None and total_exp >= migrated_exp:
            removed_files.extend(_unlink_sqlite_family(legacy_experience_db_path))

    return PostgresMigrationReport(
        migrated_entities=migrated_entities,
        migrated_credentials=migrated_creds,
        migrated_domain_profiles=migrated_profiles,
        migrated_experience_records=migrated_exp,
        migrated_telemetry=migrated_tel,
        total_pg_entities=total_entities,
        total_pg_credentials=total_creds,
        total_pg_domain_profiles=total_profiles,
        total_pg_experience_records=total_exp,
        removed_legacy_sqlite_files=removed_files,
    )
