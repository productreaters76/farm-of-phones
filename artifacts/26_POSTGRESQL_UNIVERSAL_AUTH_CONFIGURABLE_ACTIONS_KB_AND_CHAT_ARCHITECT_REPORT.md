# Отчёт о реализации очереди v2.0 (Треки 12–16): PostgreSQL 17, Универсальная Авторизация, Конфигурируемый Объект Действий, База Знаний LLM и Чат-Архитектор Сценариев Налету

**Дата приёмки:** `2026-12-27`  
**Ветка и репозиторий:** `main -> origin/main` (`git@github.com:productreaters76/farm-of-phones.git`)

---

## 1. Аудит занятых локальных портов PostgreSQL и топология БД PhoneFarm

На локальной рабочей станции порты `5432–5434` заняты изолированными контейнерами других проектов:
- `127.0.0.1:5432` — контейнер `zakonny_postgres` (`postgres:17`, проект `company_zakonniy-site_nextjs-laravel12`);
- `127.0.0.1:5433` — контейнер `invest_mvp_postgres` (`postgres:16-alpine`, проект `company_investt-api_react-go`);
- `127.0.0.1:5434` — контейнер `vpnc_postgres` (`postgres:16-alpine`, проект `vpn-commerce-platform`).

Для **PhoneFarm** поднят отдельный постоянный контейнер **`phonefarm-postgres`** (`postgres:17-alpine`, порт **`127.0.0.1:5439`**, постоянный Docker-том `phonefarm_pgdata`, метка защиты `com.phonefarm.persistent_db="true"` в `docker-compose.postgres.yml`).

---

## 2. Сводка выполненных треков (`Track 12 -> Track 16`)

### Трек 12 (`6412aa7`) — Миграция с SQLite на PostgreSQL 17 и перенос всех аккаунтов в БД
- Реализованы `backend/src/phonefarm/db/sql_adapter.py` (`PostgresSqlAdapter` на `psycopg 3` с автопереподключением и поддержкой изолированных схем), `backend/src/phonefarm/db/migration.py` и `scripts/migrate_to_postgres.py`.
- На PostgreSQL переведены все хранилища ядра: `EntityVaultDB` (`device_entities`, `entity_credentials`, `domain_profiles`), `LlmExperienceStore` (`llm_experience`), `LlmTelemetryStore` (`llm_usage_state`), а также `ScenarioChatStore` (`scenario_chat_sessions`, `scenario_chat_messages`).
- В PostgreSQL перенесены все существующие данные: сущность смартфона `67031JEA321773`, **5 записей доступов сервисов** (`automationexercise.com`, `google.com`, `ya.ru`, `proton.me`, `wordpress.org`), `4` доменных профиля САР и `68` записей накопленного опыта самообучения LLM. Устаревшие локальные файлы `./data/*.db*` удалены, открытые пароли из `scenarios/*.yaml` и пресетов убраны в пользу `credential_binding` к PostgreSQL.

### Трек 13 (`41d081f`) — Универсальный блок регистрации и входа для любой веб-формы (`universal_web_auth`)
- Созданы спецификация модуля `blocks/universal_web_auth.json`, компилятор `backend/src/phonefarm/domain/universal_auth_blocks.py` и эталонный сценарий `scenarios/09_blueprint_universal_any_form_auth.yaml`.
- Три режима (`universal_auth_auto`, `universal_register`, `universal_login`) работают **без какой-либо привязки к CMS** (`cms_hint` отсутствует): единый словарь полей покрывает одноэкранные SPA-формы, многошаговые визарды (`Next / Далее / Continue -> Пароль`), привязку логина/пароля из PostgreSQL `EntityVaultDB` и автономную реакцию системы после отправки (`ai_branch` + резерв UI: подтверждение сессии, принятие условий, переключение с «аккаунт уже существует» на вход и передача CAPTCHA/SMS/2FA живому оператору `HITL`).

### Трек 14 (`f84e9c5`) — Единый конфигурируемый объект действий (`universal_interaction`) и нативные циклы FSM (`LoopGateStep`)
- В `Scenario DSL v1.5` (`scenario.py`, `service_blocks.py`, `runner.py`) добавлен компактный шаг графового цикла **`LoopGateStep` (`action: "loop_gate"`)** с динамическим масштабированием лимита переходов FSM. Сценарий просмотра и лайка **100 рилсов подряд** компилируется всего в **5 узлов графа** вместо сотен линейных шагов (`scenarios/10_blueprint_tiktok_reels_and_configurable_actions.yaml`).
- В `blocks/universal_interaction.json` и `backend/src/phonefarm/domain/configurable_action_blocks.py` (`ConfigurableActionSpec`) объединены 9 конфигурируемых действий по принципу выключателя света (`ВКЛ / ВЫКЛ` + число повторов + платформа/URL): `watch_stream_loop` (`repeat_count=1..500`, `like_each=on/off`), `toggle_like` (`on/off`), `toggle_subscribe` (`on/off`), `set_reaction`, `read_latest_article`, `post_comment`, `fill_profile`, `explore_site_pages`, `scroll_feed` с адаптацией кнопок под `TikTok`, `YouTube Shorts`, `VK Клипы` и любые веб-сайты.

### Трек 15 (`57ebda1`) — Полная системная База Знаний для промптов LLM (`PhoneFarmKnowledgeBase`)
- Созданы канонический документ `artifacts/25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md`, модуль `backend/src/phonefarm/ai/knowledge_base.py` и эндпоинт `GET /api/ai/knowledge-base`.
- База Знаний автоматически внедряет в системный промпт LLM все инварианты платформы (запрет обхода CAPTCHA/2FA, нулевая утечка паролей из PostgreSQL, правило `platform_or_url: "current"` при цепочках действий на одном сайте, правило компактных циклов `watch_stream_loop` и золотые эталонные рецепты).

### Трек 16 — Интерактивный Чат-архитектор создания, доработки и пересоздания сценариев налету (`ChatScenarioArchitect`)
- Реализованы `backend/src/phonefarm/ai/scenario_chat.py` (`ScenarioChatStore` на PostgreSQL + `ChatScenarioArchitect` с режимами `auto / create / refine / recreate`), REST-контур `/api/ai/scenario-chat` в `backend/src/phonefarm/api/app.py` (включая `auto_start_run=True` с автоматической остановкой прошлого прогона и горячим запуском нового сценария на смартфоне) и диалоговый UI `frontend/src/components/ScenarioChatPopover.tsx` в Make Studio.
- Проведена живая многошаговая приёмка с реальной моделью **`grok-4.7`** (`apiai.cods.live`) и живым **PostgreSQL 17** (`127.0.0.1:5439`):
  1. `TURN 1 (create)`: запрос *«Хочу зайти в сервис TikTok, посмотреть 100 рилсов и пролайкать каждый из них»* → `grok-4.7` собрал `universal_interaction.watch_stream_loop(platform_or_url="tiktok", repeat_count="100", like_each="on")`.
  2. `TURN 2 (auto -> refine)`: запрос *«Измени на 30 рилсов и выключи лайки»* в той же сессии → `grok-4.7` обновил текущий граф налету (`repeat_count="30"`, `like_each="off"`).
  3. `TURN 3 (recreate)`: запрос *«Пересоздай: хочу зарегистрироваться на сайте https://blog.example.org, прочитать последнюю статью и оставить комментарий: Супер!»* → `grok-4.7` собрал цепочку из 3 модулей (`universal_web_auth.universal_register` с `password=""` под PostgreSQL Vault → `universal_interaction.read_latest_article(platform_or_url="current")` → `universal_interaction.post_comment(platform_or_url="current", comment_text="Супер!")`).

---

## 3. Результаты контрольного шлюза качества (`CI=true`)
- **Backend `pytest`:** `129/129 passed` (`0 failed`)
- **Backend `mypy --strict`:** `Success: no issues found in 53 source files`
- **Backend `ruff check`:** `All checks passed!`
- **Frontend `vitest`:** `18/18 passed` (`8/8 test files`)
- **Frontend `npm run build` (`tsc --noEmit && vite build`):** `✓ built in 287ms`
