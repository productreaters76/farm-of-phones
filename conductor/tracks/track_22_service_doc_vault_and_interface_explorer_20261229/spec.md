# Спецификация Трека 22 (`Задача 1/4`): Единый 100% Кешируемый Базовый Артефакт Промпта (`CachedPromptFoundation`), Документация нового софта/сайтов (`ServiceDocVault`) и «Изучи интерфейс» (`InterfaceExplorer`)

**Дата:** `2026-12-29`  
**Статус:** `ЗАВЕРШЕНО ЛОКАЛЬНО И ЗАПУШЕНО В GIT (2026-12-29)`  
**Контур:** `Общее Ядро (Shared Core: ai + domain + engine + api + artifacts)`  
**Связанные треки:** `Track 22 -> Track 23 -> Track 24 -> Track 25` (`v4.0` Кешируемая основа LLM, живая документация сервисов, линейные сценарии из обычных блоков и совместное обучение `AI + Оператор`)

---

## 1. Назначение и утверждённые архитектурные решения

1. **Единый 100% неизменяемый кешируемый артефакт-основа для масштабирования на сотни сервисов (`CachedPromptFoundation`):**
   - Канонический неизменяемый файл `./artifacts/30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md` подгружается **байт-в-байт первым (`system_prompt` / `instructions` префиксом + `prompt_cache_key`) в КАЖДОМ запросе к LLM** по всей платформе (`explore_interface`, `compile_linear_blocks`, `scenario_architect`, `precheck_rebuilder`, `supervisor_advisor`, `operator_diagnosis`, `verify_outcome`).
   - Внутри статического базового артефакта **запрещены** динамические таймстампы и свалка всех сервисов из PostgreSQL: там содержится `100%` повторяющаяся когнитивная основа (*«1. Изучи экран/интерфейс -> 2. Пойми куда и как устроена навигация, бургер-меню `☰`, формы и роли экранов -> 3. Соотнеси с текущей задачей -> 4. Проверь защитные шлюзы CAPTCHA/Domain Guard -> 5. Выдай атомарные шаги или готовые линейные обычные блоки по схеме `task_role`»*).
   - Данные из PostgreSQL подгружаются во вторую часть запроса (`user_prompt`) **строго срезом одного целевого `service_key`**, чтобы при росте базы до сотен и тысяч сервисов префикс-кеш модели (`cached_tokens`) попадал на `100%`, а контекст не раздувался.
   - В `LlmTelemetryStore` (`GET /api/ai/usage`) вычисляется `cache_hit_rate_pct` (`cached_tokens / input_tokens * 100`).
2. **Живая Документация нового софта и сайтов (`ServiceDocVault`):**
   - По утверждённому решению владельца хранится в **PostgreSQL (`service_documentation`) + автовыгрузка читаемых Markdown-паспортов в `./artifacts/service_docs/<safe_slug>.md`**.
   - Автоматически создаётся и пополняется при первом контакте агента с новым сайтом (`nordelvpn.com`) или Android-приложением (`app:org.fossify.notes`).
3. **Изучение по запросу «Изучи интерфейс» (`InterfaceExplorer`):**
   - По команде в Чат-архитекторе (*«Изучи интерфейс https://nordelvpn.com»*, *«Изучи интерфейс приложения Fossify Notes»*, *«Изучи интерфейс»*) или `POST /api/service-docs/explore` агент снимает скриншоты `PFVF` + `UiTree` + `OCR`, безопасно раскрывает скрытое мобильное бургер-меню `☰` / панели навигации (со строгим запретом нажимать CAPTCHA/2FA и деструктивные действия), через кешированный базовый запрос соотносит элементы с типовыми задачами и сохраняет паспорт в PostgreSQL + `./artifacts/service_docs/`.

---

## 2. Целевой контракт Трека 22

### 2.1. `CachedPromptFoundation` и `HttpAiGatewayClient`
- Модуль `backend/src/phonefarm/ai/cached_foundation.py` + артефакт `./artifacts/30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md`:
  - `load_universal_cached_foundation()` возвращает неизменяемый `CachedFoundationArtifact` (`version = "4.0"`, `sha256`, `prompt_cache_key`, `system_prompt`, `estimated_tokens >= 1100`).
  - `build_cached_task_envelope(task_role, response_schema_hint, service_context, task_payload)` формирует детерминированную пару `(system_prompt, user_prompt)` с байт-в-байт неизменным `system_prompt` и по-сервисным срезом `service_context` перед живой дельтой `task_payload`.
- `HttpAiGatewayClient.complete_json(...)` передаёт детерминированный `prompt_cache_key` (с автоматическим бесшовным ретраем без него, если шлюз возвращает `400 unsupported_parameter`).

### 2.2. Хранилище документации сервисов `ServiceDocVault` (`PostgreSQL + Markdown`)
- Унифицированный `normalize_service_key(target)`:
  - веб-сайты -> `nordelvpn.com` (`service_kind = "website"`);
  - Android-приложения -> `app:org.fossify.notes` (`service_kind = "android_app"`).
- Таблица `service_documentation` в PostgreSQL (`127.0.0.1:5439/phonefarm`) + синхронная выгрузка Markdown-паспорта в `docs_export_dir` (по умолчанию `./artifacts/service_docs/`).

### 2.3. `InterfaceExplorer` и REST API
- `GET /api/service-docs` — список всех паспортов софта и сайтов;
- `GET /api/service-docs/{service_key:path}` — полный паспорт сервиса (JSON + `markdown_ru`);
- `POST /api/service-docs/explore` — запуск безопасного обхода «Изучи интерфейс» по URL, `package_name`, текущему экрану устройства или переданному слепку;
- Распознавание команды *«Изучи интерфейс...»* в `ChatScenarioArchitect`.
