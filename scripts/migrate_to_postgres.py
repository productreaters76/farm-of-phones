"""CLI migration utility: transfers all legacy SQLite tables, JSON telemetry, and scenario
accounts into PostgreSQL 17 (`phonefarm-postgres` on `127.0.0.1:5439`) and optionally cleans up
retired `.db` files once verified.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.db.migration import migrate_all_legacy_data_to_postgres


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    load_dotenv_into_environ(repo_root / ".env")
    settings = CoreSettings.from_env()

    parser = argparse.ArgumentParser(description="Migrate PhoneFarm data & accounts to PostgreSQL")
    parser.add_argument(
        "--dsn",
        default=settings.database_url,
        help="Target PostgreSQL DSN (defaults to PHONEFARM_DATABASE_URL from .env)",
    )
    parser.add_argument(
        "--remove-sqlite",
        action="store_true",
        help="Remove retired ./data/*.db SQLite files after verifying PostgreSQL migration",
    )
    args = parser.parse_args()
    if not args.dsn.strip():
        raise SystemExit("Ошибка: не задан PHONEFARM_DATABASE_URL или --dsn")

    report = migrate_all_legacy_data_to_postgres(
        dsn=args.dsn,
        schema="public",
        legacy_entities_db_path=repo_root / "data" / "phonefarm_entities.db",
        legacy_experience_db_path=repo_root / "data" / "phonefarm_ai_experience.db",
        legacy_telemetry_json_path=repo_root / "data" / "llm_usage_telemetry.json",
        domain_profiles_path=repo_root / "blocks" / "domain_profiles.json",
        scenarios_dir=repo_root / "scenarios",
        remove_sqlite_after_verify=bool(args.remove_sqlite),
    )
    print(report.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
