"""Production FastAPI entrypoint for PhoneFarm Orchestrator Core."""

from __future__ import annotations

import os
from pathlib import Path

from phonefarm.api.app import create_app


def _resolve_default_paths() -> tuple[Path, Path]:
    repo_root = Path(__file__).resolve().parents[3]
    scenarios_dir = Path(os.environ.get("PHONEFARM_SCENARIOS_DIR", str(repo_root / "scenarios")))
    static_dir = Path(os.environ.get("PHONEFARM_STATIC_DIR", str(repo_root / "frontend" / "dist")))
    return scenarios_dir, static_dir


_scenarios_dir, _static_dir = _resolve_default_paths()
app = create_app(scenarios_dir=_scenarios_dir, static_dir=_static_dir)
