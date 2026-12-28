#!/usr/bin/env python3
"""CLI utility to export or import a `PostgresSeedSnapshot` JSON file for stand deployment."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.db.stand_sync import (
    PostgresSeedSnapshot,
    export_postgres_seed_snapshot,
    import_postgres_seed_snapshot,
)
from phonefarm.domain.entity_vault import EntityVaultDB


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Export or import PhoneFarm PostgreSQL seed snapshot."
    )
    parser.add_argument(
        "action",
        choices=("export", "import"),
        help="Operation mode: export to file or import from file.",
    )
    parser.add_argument(
        "--file",
        required=True,
        help="Path to the temporary JSON snapshot file.",
    )
    parser.add_argument(
        "--dsn",
        default="",
        help="Explicit PostgreSQL DSN (defaults to PHONEFARM_DATABASE_URL from .env).",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    load_dotenv_into_environ(repo_root / ".env")
    settings = CoreSettings.from_env()
    dsn = args.dsn.strip() or settings.database_url.strip()
    if not dsn:
        raise SystemExit("Ошибка: не задан PHONEFARM_DATABASE_URL для синхронизации PostgreSQL.")

    target_file = Path(args.file)
    vault = EntityVaultDB(
        dsn=dsn,
        domain_profiles_path=repo_root / "blocks" / "domain_profiles.json",
        seed_defaults=(args.action == "export"),
    )
    exp = LlmExperienceStore(dsn=dsn)
    try:
        if args.action == "export":
            snap = export_postgres_seed_snapshot(vault=vault, experience_store=exp)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text(snap.model_dump_json(indent=2), encoding="utf-8")
            os.chmod(target_file, 0o600)
            print(
                f"[PG-SYNC EXPORT] entities={len(snap.entities)} "
                f"credentials={len(snap.credentials)} "
                f"profiles={len(snap.domain_profiles)} "
                f"experience={len(snap.experience_records)}"
            )
        else:
            raw_json = target_file.read_text(encoding="utf-8")
            snap = PostgresSeedSnapshot.model_validate_json(raw_json)
            report = import_postgres_seed_snapshot(
                snapshot=snap,
                vault=vault,
                experience_store=exp,
            )
            print(
                f"[PG-SYNC IMPORT] entities={report.total_entities} "
                f"credentials={report.total_credentials} "
                f"new_experience={report.imported_experience_records} "
                f"total_experience={report.total_experience_records}"
            )
    finally:
        vault.close()
        exp.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
