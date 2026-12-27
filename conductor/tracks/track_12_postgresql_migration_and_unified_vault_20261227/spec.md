# Спецификация Track 12: Переход с SQLite на PostgreSQL и перенос всех аккаунтов и данных в БД

## 1. Контекст и бизнес-задача
Платформа **PhoneFarm** переходит от локальных файловых баз SQLite (`data/*.db`) к промышленной реляционной СУБД **PostgreSQL 17** в изолированном постоянном контейнере `phonefarm-postgres` (`127.0.0.1:5439`, постоянный том `phonefarm_pgdata`).
Одновременно **все доступы к аккаунтам** (ранее разбросанные между SQLite, тестовыми сборками `scenarios/*.yaml` и пресетами) переносятся и централизуются строго в таблице `entity_credentials` базы PostgreSQL.

## 2. Топология портов на хосте и изоляция контейнера БД
На рабочей машине порты `5432–5434` заняты сторонними проектами:
- `5432` — `zakonny_postgres` (`postgres:17`, контур `company_zakonniy-site_nextjs-laravel12`);
- `5433` — `invest_mvp_postgres` (`postgres:16-alpine`, контур `company_investt-api_react-go`);
- `5434` — `vpnc_postgres` (`postgres:16-alpine`, контур `vpn-commerce-platform`).

Поэтому `PhoneFarm` поднимает собственный изолированный контейнер `phonefarm-postgres` (`docker-compose.postgres.yml`, проект `-p phonefarm-db`) строго на `127.0.0.1:5439:5432` с постоянным томом `phonefarm_pgdata` и меткой `com.phonefarm.persistent_db="true"` (без временной метки `com.phonefarm.managed="true"`, чтобы регламентная очистка временных тестовых контейнеров не затрагивала постоянный том БД).

## 3. Архитектурные требования
1. **Конфигурация (`CoreSettings`):**
   - Поддержка `PHONEFARM_DATABASE_URL` (`database_url: str` в `CoreSettings`) формата `postgresql://user:pass@host:port/dbname`.
   - Метод `masked_database_url()` для безопасного отображения подключения без утечки пароля БД.
2. **Единый SQL-драйвер (`phonefarm/db/sql_adapter.py`) на базе `psycopg[binary]>=3.2`:**
   - Поддержка `PostgresSqlAdapter` (пул/потокобезопасное подключение с авто-переподключением, поддержкой изолированных PostgreSQL-схем `schema` для параллельных TDD-тестов без загрязнения боевой схемы `public`).
   - Прозрачный легковесный in-memory адаптер только для изолированных модульных тестов, не передающих `dsn`.
3. **Таблицы в PostgreSQL (`public` схема):**
   - `device_entities` — зарегистрированные смартфоны-сущности (`67031JEA321773` и др.);
   - `entity_credentials` — все логины, пароли и метаданные аккаунтов по ключу `(device_id, service_domain)`;
   - `domain_profiles` — выученные селекторы и профили доменов;
   - `llm_experience` — журнал успехов и неудач самообучения LLM (`LlmExperienceStore`);
   - `llm_telemetry_state` — постоянное состояние расхода токенов и квот LLM (`LlmTelemetryStore`).
4. **Миграция всех существующих данных и аккаунтов (`phonefarm/db/migration.py` + `scripts/migrate_to_postgres.py`):**
   - Идемпотентный перенос всех записей из `data/phonefarm_entities.db`, `data/phonefarm_ai_experience.db` (`68` записей опыта LLM), `data/llm_usage_telemetry.json`, `blocks/domain_profiles.json` и всех аккаунтов из эталонных сборок `scenarios/*.yaml` (`automationexercise.com`, `google.com`, `ya.ru`, `proton.me`, `wordpress.org`).
   - Очистка открытых паролей из YAML-сценариев и пресетов в пользу динамической привязки `credential_binding` к PostgreSQL `EntityVaultDB`.
   - Удаление устаревших файлов `data/*.db` после верифицированного переноса в PostgreSQL.
5. **REST-диагностика:**
   - `GET /api/health` возвращает `"database_backend": "postgresql"` при активном подключении к PostgreSQL.
