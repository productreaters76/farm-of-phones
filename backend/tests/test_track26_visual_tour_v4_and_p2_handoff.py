"""TDD suite for Track 26: Visual Tour v4.0 (PG presets, Explore, Linear Blocks & P2 handoff)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from phonefarm.demo.visual_tour import (
    DEFAULT_VISUAL_TOUR_STEPS,
    VisualTourSafetyError,
    ensure_manual_trigger_confirmed,
)


def test_visual_tour_v4_includes_pg_presets_explore_linear_and_p2_handoff_steps() -> None:
    step_ids = [s.step_id for s in DEFAULT_VISUAL_TOUR_STEPS]
    assert "login_gate" in step_ids
    assert "postgres_vault" in step_ids
    assert "llm_telemetry" in step_ids
    assert "chat_architect_create" in step_ids
    assert "chat_architect_refine" in step_ids
    assert "v3_pg_action_presets" in step_ids
    assert "v4_explore_interface" in step_ids
    assert "v4_compile_linear_blocks" in step_ids
    assert "live_pixel_run" in step_ids
    assert "p2_captcha_hitl_handoff" in step_ids
    assert len(DEFAULT_VISUAL_TOUR_STEPS) == 10


def test_visual_tour_v4_strictly_forbids_captcha_selectors_and_enforces_manual_guard() -> None:
    forbidden = ("recaptcha", "hcaptcha", "turnstile", "captcha-checkbox", "rc-anchor")
    for step in DEFAULT_VISUAL_TOUR_STEPS:
        sel_low = (step.selector or "").lower()
        for token in forbidden:
            assert token not in sel_low, (
                f"Forbidden CAPTCHA selector token {token!r} in {step.step_id}"
            )

    try:
        ensure_manual_trigger_confirmed(confirmed=False)
        raised = False
    except VisualTourSafetyError:
        raised = True
    assert raised is True


def test_run_ubuntu_visual_demo_cli_supports_v4_flags_and_blocks_unconfirmed_run() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "run_ubuntu_visual_demo.py"
    help_proc = subprocess.run(
        [sys.executable, str(script_path), "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--confirm-live-display" in help_proc.stdout
    assert "--prepare-p2-captcha" in help_proc.stdout
    assert "--explore-target" in help_proc.stdout

    blocked_proc = subprocess.run(
        [sys.executable, str(script_path), "--prepare-p2-captcha"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert blocked_proc.returncode == 2
    assert "[BLOCKED]" in blocked_proc.stdout
