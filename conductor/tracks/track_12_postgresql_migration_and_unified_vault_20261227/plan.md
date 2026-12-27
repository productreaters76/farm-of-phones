# Пошаговый план реализации Track 12 (`TDD Red -> Green -> Refactor -> Git Push`)

## Фаза 1. Инфраструктура PostgreSQL 17 и TDD-контракт (`Red`)
- [x] Создать `docker-compose.postgres.yml` (`phonefarm-postgres`, `postgres:17-alpine`, `127.0.0.1:5439:5432`, постоянный том `phonefarm_pgdata`, `healthcheck` `pg_isready`), поднять контейнер и зафиксировать доступы в `.env`, `.env.example` и `artifacts/00_ACCESS_AND_CREDENTIALS.md`.
- [x] Добавить зависимость `psycopg[binary]>=3.2.0` в `backend/pyproject.toml`.
- [x] Написать TDD-тесты `backend/tests/test_track12_postgresql_migration_and_vault.py` (проверка живого подключения к PostgreSQL `127.0.0.1:5439` в изолированной тестовой схеме, CRUD `EntityVaultDB`, `LlmExperienceStore`, `LlmTelemetryStore`, идемпотентной миграции SQLite + аккаунтов сценариев в PostgreSQL, отсутствия открытых паролей в YAML-сборках и `"database_backend": "postgresql"` в `/api/health`) и убедиться в статусе `Red` (`CI=true`).

## Фаза 2. Реализация PostgreSQL-движка и мигратора (`Green`)
- [x] Реализовать `backend/src/phonefarm/db/sql_adapter.py` (`PostgresSqlAdapter` + `SqliteFallbackAdapter` для офлайн-моков) и обновить `CoreSettings` (`database_url`, `PHONEFARM_DATABASE_URL`).
- [x] Перевести `EntityVaultDB`, `LlmExperienceStore` и `LlmTelemetryStore` на `PostgresSqlAdapter` с сохранением 100% совместимости сигнатур.
- [x] Обновить `create_app` в `backend/src/phonefarm/api/app.py` (автоподключение к `active_settings.database_url` вне `PYTEST_CURRENT_TEST` или при явно заданном `dsn`, экспорт `database_backend` в `/api/health`).
- [x] Реализовать `backend/src/phonefarm/db/migration.py` и CLI-скрипт `scripts/migrate_to_postgres.py`.

## Фаза 3. Боевая миграция данных, очистка открытых паролей из YAML и `Refactor`
- [x] Запустить `scripts/migrate_to_postgres.py`, перенести все сущности (`67031JEA321773`), профили доменов (`4`), `68` записей `llm_experience` и все `5` аккаунтов сервисов в `phonefarm-postgres` (`127.0.0.1:5439`), проверить целостность строк и удалить старые файлы `data/*.db`.
- [x] Убрать захардкоженные пароли из `scenarios/01_blueprint_account_auth.yaml`, `06_blueprint_parallel_3service_onboarding.yaml`, `07_blueprint_universal_wordpress_and_cms_register.yaml` и `scenario_generator.py` (перевод на `EntityVaultDB` PostgreSQL).
- [x] Обновить `scripts/deploy_to_stand.sh` для автоматического подъема `docker-compose.postgres.yml` (если установлен Docker) при выкате на стенд.
- [x] Прогнать полный набор проверок (`CI=true pytest` — `116/116 passed`, `ruff check`, `mypy --strict`), отметить `[x]` в плане, закоммитить и запушить в `origin/main`.
