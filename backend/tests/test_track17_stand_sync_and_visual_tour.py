"""TDD suite for Track 17: Stand PostgreSQL seed synchronization and manual-only visual tour."""

from __future__ import annotations

from pathlib import Path

import pytest

from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.db.stand_sync import (
    PostgresSeedSnapshot,
    export_postgres_seed_snapshot,
    import_postgres_seed_snapshot,
)
from phonefarm.demo.visual_tour import (
    DEFAULT_VISUAL_TOUR_STEPS,
    VisualTourSafetyError,
    build_cursor_glide_points,
    build_visual_overlay_bootstrap_js,
    ensure_manual_trigger_confirmed,
)
from phonefarm.domain.entity_vault import DomainProfileSpec, EntityVaultDB


def test_postgres_seed_snapshot_roundtrip_is_idempotent(tmp_path: Path) -> None:
    src_entities_db = tmp_path / "src_entities.db"
    src_exp_db = tmp_path / "src_exp.db"
    dst_entities_db = tmp_path / "dst_entities.db"
    dst_exp_db = tmp_path / "dst_exp.db"

    src_vault = EntityVaultDB(db_path=src_entities_db, seed_defaults=True)
    src_exp = LlmExperienceStore(db_path=src_exp_db)

    src_vault.upsert_device_entity(
        device_id="67031JEA321773",
        display_name="Google Pixel 10a Office",
        model="Pixel 10a",
        driver_kind="physical",
        assigned_proxy="eth9",
        notes="Office stand phone",
    )
    src_vault.upsert_credentials(
        device_id="*",
        service_domain="automationexercise.com",
        login="phonefarm.verified@mailinator.com",
        password="SecretPassword!123",
        display_name="Verified Account",
        extra_fields={"onboarding_status": "verified"},
    )
    src_vault.upsert_domain_profile(
        DomainProfileSpec(
            domain="example.org",
            title_ru="Портал Example",
            logged_in_selectors=[{"text_contains": "Logout"}],
            step_overrides={"tap_login": {"text_contains": "Sign In"}},
        )
    )
    src_exp.record_outcome(
        service_domain="google.com",
        step_suffix="tap_entry_register",
        action_kind="llm_patch",
        outcome="success",
        selector={"resource_id": "google_mobile_create_personal"},
        detail_ru="Подтвержденный селектор на мобильном экране",
        iteration=3,
        score_after=0.85,
    )
    src_exp.record_outcome(
        service_domain="google.com",
        step_suffix="tap_entry_register",
        action_kind="llm_patch",
        outcome="failure",
        selector={"text_contains": "NonExistentButton"},
        detail_ru="Элемент отсутствует",
        iteration=1,
        score_after=0.10,
    )

    snapshot: PostgresSeedSnapshot = export_postgres_seed_snapshot(
        vault=src_vault,
        experience_store=src_exp,
    )
    assert len(snapshot.entities) >= 1
    assert any(c.service_domain == "automationexercise.com" for c in snapshot.credentials)
    assert len(snapshot.experience_records) == 2

    dst_vault = EntityVaultDB(db_path=dst_entities_db, seed_defaults=False)
    dst_exp = LlmExperienceStore(db_path=dst_exp_db)

    first_report = import_postgres_seed_snapshot(
        snapshot=snapshot,
        vault=dst_vault,
        experience_store=dst_exp,
    )
    assert first_report.imported_entities >= 1
    assert first_report.imported_credentials >= 1
    assert first_report.imported_experience_records == 2

    # Re-importing the exact same snapshot must NOT duplicate experience records or credentials
    second_report = import_postgres_seed_snapshot(
        snapshot=snapshot,
        vault=dst_vault,
        experience_store=dst_exp,
    )
    assert second_report.imported_experience_records == 0
    assert dst_exp.summary().total_records == 2

    resolved = dst_vault.get_credentials(
        "67031JEA321773",
        "automationexercise.com",
        include_wildcard_fallback=True,
    )
    assert resolved is not None
    assert resolved.login == "phonefarm.verified@mailinator.com"
    assert resolved.password == "SecretPassword!123"


def test_visual_tour_blocks_execution_without_explicit_owner_confirmation() -> None:
    with pytest.raises(VisualTourSafetyError, match="confirm-live-display"):
        ensure_manual_trigger_confirmed(confirmed=False)

    # Succeeds only when explicit manual confirmation flag is passed
    ensure_manual_trigger_confirmed(confirmed=True)


def test_visual_tour_cursor_overlay_and_no_captcha_bypass() -> None:
    pts = build_cursor_glide_points(start=(100.0, 120.0), end=(640.0, 480.0), steps=18)
    assert len(pts) == 18
    assert pts[0] == (100.0, 120.0)
    assert pts[-1] == (640.0, 480.0)

    js_code = build_visual_overlay_bootstrap_js()
    assert "pf-visual-tour-cursor" in js_code
    assert "pf-visual-tour-banner" in js_code
    assert "__pfTourMove" in js_code
    assert "__pfTourRipple" in js_code

    for step in DEFAULT_VISUAL_TOUR_STEPS:
        lowered = (step.selector or "").lower()
        assert "recaptcha" not in lowered
        assert "hcaptcha" not in lowered
        assert "turnstile" not in lowered
