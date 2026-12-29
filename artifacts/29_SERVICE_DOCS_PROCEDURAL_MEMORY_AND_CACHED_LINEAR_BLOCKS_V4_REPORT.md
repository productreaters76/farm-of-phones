# Инженерный отчёт v4.0 (`Tracks 22 → 25`): Единый 100% Кешируемый Артефакт Промпта, Документация Сервисов, Постоянная Процедурная Память, Готовые Линейные Сценарии из Обычных Блоков и Обучение `AI + Оператор`

**Дата выпуска:** `2026-12-29`  
**Версия платформы:** `PhoneFarm Orchestrator Core v0.11.0` (`KnowledgeBase v4.0`, `9 LLM Skills`)  
**Связанные треки:**
- [Track 22 (`spec.md` / `plan.md`)](../conductor/tracks/track_22_service_doc_vault_and_interface_explorer_20261229/plan.md) — `CachedPromptFoundation` + `ServiceDocVault` (`PostgreSQL + Markdown`) + `InterfaceExplorer` («Изучи интерфейс»)
- [Track 23 (`spec.md` / `plan.md`)](../conductor/tracks/track_23_permanent_procedural_action_memory_20261229/plan.md) — `ServiceProceduralMemory` + `LinearBlockScenarioCompiler` (готовые линейные сценарии из обычных блоков Make Studio)
- [Track 24 (`spec.md` / `plan.md`)](../conductor/tracks/track_24_screenshot_ai_first_and_verified_operator_teaching_20261229/plan.md) — Контур `Скриншот -> Самостоятельное решение AI -> Консультация Оператора -> Повтор и Перепроверка -> Запись в Память Сервиса, только если Оператор прав`
- [Track 25 (`spec.md` / `plan.md`)](../conductor/tracks/track_25_memory_drift_full_rerun_and_studio_memory_ui_20261229/plan.md) — `DriftFullRerunOrchestrator` (автоматический полный перепрогон с Шага 0 при сбое на выученном месте) + `PhoneFarmKnowledgeBase v4.0` + UI Make Studio
- **Канонический кешируемый артефакт промпта:** [30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md](./30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md)

---

## 1. Архитектура 100% Кешируемой Основы LLM и Перехода к Готовым Линейным Блокам

```mermaid
flowchart TD
    A["Единый неизменяемый артефакт (100% статический префикс)\n./artifacts/30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md\nprompt_cache_key: pf_foundation_v4_*"] --> B["KV-Cache / Prompt Cache модели (cached_tokens)\nСрез в user_prompt ТОЛЬКО по 1 целевому service_key (O(1) при 1000+ сервисах)"]
    B --> C["1. Изучение нового софта / сайта («Изучи интерфейс»)\nInterfaceExplorer -> PostgreSQL ServiceDocVault + ./artifacts/service_docs/*.md"]
    C --> D["2. Постоянная память действий («Как это делать»)\nPostgreSQL ServiceProceduralMemory (0 утечек паролей -> EntityVaultDB)"]
    D --> E["3. От сервиса к сервису: готовые ЛИНЕЙНЫЕ сценарии из обычных блоков\nLinearBlockScenarioCompiler -> PipelineBlock[] (launch_app -> human_tap -> human_type -> assert)"]
    E --> F{"Исполнение на смартфоне\n(0 лишних вызовов LLM)"}
    F -->|"Успех"| G["Быстрый детерминированный проход\nsuccess_count += 1"]
    F -->|"Ошибка на новом шаге"| H["Скриншот PFVF -> AI пробует сам (кешированный префикс)\n-> Вопрос Оператору -> Повтор и Перепроверка совета\n-> Запись operator_verified ТОЛЬКО при успехе"]
    F -->|"Повторная ошибка на уже выученном месте\n(изменился дизайн / логика)"| I["DriftFullRerunOrchestrator:\nАвто-инвалидация старой памяти -> Сброс на Шаг 0\n-> Полный перепрогон через AI + Оператора -> Обновление линейного сценария"]
```

---

## 2. Что реализовано по 4 трекам (`Track 22 → Track 25`)

### 2.1. Единый 100% кешируемый артефакт-основа и документация сервисов (`Track 22`)
- **Канонический артефакт [30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md](./30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md) и `backend/src/phonefarm/ai/cached_foundation.py`:**
  - Все AI-модули платформы (`InterfaceExplorer`, `PhoneFarmKnowledgeBase`, `ChatScenarioArchitect`, `AiScenarioGenerator`, `AiSupervisorAdvisor`) отправляют **байт-в-байт идентичный `system_prompt`** (`~3000+` токенов, `0` динамических дат и `0` свалок всех сервисов из БД) и детерминированный `prompt_cache_key`.
  - Память из PostgreSQL подгружается в `scoped_service_context` (`user_prompt`) **строго для одного целевого `service_key`**, поэтому даже при тысячах сайтов и APK базовый префикс попадает в кеш модели на `100%`, а размер запроса остаётся `O(1)`.
  - В `HttpAiGatewayClient` реализована передача `prompt_cache_key` с бесшовным авто-откатом при `400 unsupported_parameter`, а в `LlmTelemetryStore` (`GET /api/ai/usage`) добавлена метрика `cache_hit_rate_pct`.
- **`ServiceDocVault` (`backend/src/phonefarm/domain/service_docs.py`) и `InterfaceExplorer` (`backend/src/phonefarm/engine/interface_explorer.py`):**
  - Хранит документацию веб-сайтов (`nordelvpn.com`) и Android-приложений (`app:org.fossify.notes`) в PostgreSQL (`service_documentation`) с автовыгрузкой читаемых Markdown-паспортов в `./artifacts/service_docs/`.
  - По команде «Изучи интерфейс» в Чат-архитекторе или `POST /api/service-docs/explore` безопасно снимает скриншоты `PFVF` + `UiTree`, раскрывает скрытое мобильное бургер-меню `☰` (**Safety Interlock**: никогда не нажимает CAPTCHA/2FA), соотносит элементы с задачами и сохраняет паспорт.

### 2.2. Постоянная процедурная память и готовые линейные сценарии из обычных блоков (`Track 23`)
- **`ServiceProceduralMemory` (`backend/src/phonefarm/domain/procedural_memory.py`):**
  - Таблица `service_procedural_memory` в PostgreSQL хранит проверенные рецепты действий с автоматической очисткой секретов (`{{account_login}}` / `{{account_password}}` через `StepCredentialBinding` -> `EntityVaultDB`) и строгим приоритетом `operator_verified > ai_autonomous > interface_exploration`.
- **`LinearBlockScenarioCompiler` (`backend/src/phonefarm/domain/linear_scenario_compiler.py`):**
  - По изученной документации и памяти любого сервиса строит **чистый готовый ЛИНЕЙНЫЙ сценарий из обычных стандартных блоков Make Studio (`PipelineBlock[]`: `atomic_step` / `operator_pause`)** с учётом специфики конкретного сервиса (например, с блоком `☰` для мобильного `nordelvpn.com` и без `☰` для `app:org.fossify.notes`), выполняющийся быстро и линейно без вызовов LLM (`POST /api/service-docs/{service_key}/compile-linear-scenario`).

### 2.3. Скриншот -> AI -> Повтор и Перепроверка совета Оператора (`Track 24`)
- При ошибке шага агент снимает свежий скриншот `PFVF` (`screenshot_captured`, `screenshot_digest`), сначала пытается устранить проблему самостоятельно через кешированный AI-супервизор, и только при неуспехе передаёт Оператору визуальный диагноз (`ai_visual_diagnosis_ru`), список уже предпринятых попыток (`ai_attempted_actions`) и конкретный вопрос (`operator_question_ru`).
- **`OperatorGuidanceCompiler` (`backend/src/phonefarm/engine/operator_teaching.py`) + цикл `Replay -> Double-Check -> Commit-if-Right`:**
  - Агент компилирует совет оператора, **сам повторяет** его на устройстве и **перепроверяет** прохождение шага.
  - Правило записывается в постоянную память сервиса (`source = "operator_verified"`) **только если перепроверка подтвердила, что оператор прав**; ошибочный совет в память не попадает (а попытки делегировать клик по CAPTCHA блокируются Safety Interlock).

### 2.4. Автоматический полный перепрогон с Шага 0 при дрейфе интерфейса и Make Studio UI (`Track 25`)
- **`DriftFullRerunOrchestrator` в `ScenarioRunner`:**
  - Если ошибка повторно возникает на ранее выученном месте (`fast_mapped_run`, активный рецепт `ServiceProceduralMemory` или доменный патч), агент **автоматически сразу** помечает старую память устаревшей (`invalidated_drift`, `needs_revalidation`, `drift_count += 1`), сбрасывает выполнение на **Шаг `0`** в стратегии `full_rerun_ai_and_operator` (с защитой `max_drift_full_reruns = 1`) и прогоняет весь маршрут заново через кешированный AI + Оператора, обновляя паспорт и линейный сценарий по завершении.
- **Веб-дашборд Make Studio (`React 19 + TypeScript`):**
  - В карточке оператора (`DeviceScreenCanvas.tsx` / `RunControlsBar.tsx`): блок визуального диагноза AI по скриншоту, поле подсказки оператора и кнопка **`🤖 Повторить совет оператора, перепроверить и запомнить`**.
  - В Чат-архитекторе (`ScenarioChatPopover.tsx`) и на холсте (`ScenarioFlowCanvas.tsx`): кнопка **`🔍 Изучить интерфейс`**, 1-клик сборка **`🧱 Линейный сценарий`** по любому задокументированному сервису и индикатор **`🔄 Полный перепрогон: переобучение AI + Оператор`**.

---

## 3. Результаты верификации (`CI=true`)

| Контур проверки | Команда | Результат |
| :--- | :--- | :--- |
| **Backend Tests (PostgreSQL 17 `127.0.0.1:5439`)** | `CI=true PYTHONPATH=.. uv --directory backend run pytest` | **`136 passed, 0 failed`** |
| **Backend Typecheck (`mypy`)** | `CI=true uv --directory backend run mypy src` | **`Success: no issues found in 70 source files`** |
| **Backend Linter (`ruff`)** | `CI=true uv --directory backend run ruff check ...` | **`All checks passed!`** |
| **Frontend Unit/Integration (`Vitest`)** | `CI=true npm --prefix frontend test -- --run` | **`10 test files passed, 20 tests passed`** |
| **Frontend Production Build (`tsc + Vite`)** | `CI=true npm --prefix frontend run build` | **`0 errors` (`built in 297ms`)** |
