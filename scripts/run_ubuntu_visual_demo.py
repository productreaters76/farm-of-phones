#!/usr/bin/env python3
"""Manual-only visual cursor & click demonstration launcher for the Ubuntu stand display.

SAFETY RULE:
This script NEVER runs from systemd, cron, or deploy_to_stand.sh. It executes ONLY when
invoked explicitly on owner command with `--confirm-live-display`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for the manual visual tour launcher."""
    parser = argparse.ArgumentParser(
        description="Launch visible browser tour with animated cursor & click highlights on Ubuntu."
    )
    parser.add_argument(
        "--confirm-live-display",
        action="store_true",
        help="Explicit owner confirmation required to open Chrome on DISPLAY=:0.",
    )
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8765",
        help="Dashboard URL to open in Chrome.",
    )
    parser.add_argument(
        "--skip-phone-run",
        action="store_true",
        help="Demonstrate UI, PostgreSQL Vault, and Chat Architect without starting a phone run.",
    )
    parser.add_argument(
        "--prepare-p2-captcha",
        action="store_true",
        help=(
            "After live runs, start scenario 02 up to paused_operator "
            "and hand off to the human operator."
        ),
    )
    parser.add_argument(
        "--explore-target",
        default="https://nordelvpn.com",
        help="Target URL or app:<package> for Step 7 live InterfaceExplorer pass (empty to skip).",
    )
    parser.add_argument(
        "--close-after",
        action="store_true",
        help="Close Chrome after tour completion (default keeps window open for the user).",
    )
    return parser


def main() -> int:
    parser = build_arg_parser()
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    backend_src = repo_root / "backend" / "src"
    if backend_src.is_dir() and str(backend_src) not in sys.path:
        sys.path.insert(0, str(backend_src))

    from phonefarm.config import CoreSettings, load_dotenv_into_environ
    from phonefarm.demo.visual_tour import (
        VisualTourSafetyError,
        run_live_ubuntu_visual_tour,
    )

    load_dotenv_into_environ(repo_root / ".env")
    stand_dotenv = Path.home() / "phonefarm" / ".env"
    if stand_dotenv.is_file():
        load_dotenv_into_environ(stand_dotenv)
    settings = CoreSettings.from_env()

    try:
        summary = asyncio.run(
            run_live_ubuntu_visual_tour(
                confirmed=bool(args.confirm_live_display),
                dashboard_url=args.url,
                dashboard_password=settings.dashboard_password,
                run_live_phone_scenario=not args.skip_phone_run,
                prepare_p2_captcha_handoff=bool(args.prepare_p2_captcha),
                explore_target_url=str(args.explore_target),
                keep_browser_open=not args.close_after,
            )
        )
    except VisualTourSafetyError as exc:
        print(f"[BLOCKED] {exc}")
        return 2

    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
