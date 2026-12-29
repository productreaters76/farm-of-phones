# Спецификация Трека 23 (`Задача 2/4`): Постоянная Процедурная Память «Как выполнять действия» (`ServiceProceduralMemory`) и Компиляция Готовых Линейных Сценариев из Обычных Блоков (`LinearBlockScenarioCompiler`)

**Дата:** `2026-12-29`  
**Статус:** `УТВЕРЖДЕНО ВЛАДЕЛЬЦЕМ — ОЖИДАЕТ ЗАВЕРШЕНИЯ ТРЕКА 22`  
**Контур:** `Общее Ядро (Shared Core: domain + engine + ai + api)`  
**Связанные треки:** `Track 22 -> Track 23 -> Track 24 -> Track 25`

---

## 1. Назначение

1. **Постоянная память действий («Нужно помнить как это делать в постоянную память»):**
   - Для каждого изученного сайта или Android-приложения (`service_key`) агент сохраняет в PostgreSQL `service_procedural_memory` воспроизводимые рецепты «Как сделать действие X» (`login`, `register`, `open_profile`, `create_note`, произвольные действия пользователя) без утечки паролей/секретов.
2. **От изученного сервиса -> готовые ЛИНЕЙНЫЕ сценарии с обычными блоками (`LinearBlockScenarioCompiler`):**
   - После того как сервис один раз изучен по кешированной основе (`ServiceDocVault` + `ServiceProceduralMemory` + `ServiceMapStore`), агент от сервиса к сервису строит **готовые чистые ЛИНЕЙНЫЕ сценарии из обычных стандартных блоков Make Studio (`PipelineBlock[]`: `atomic_step` / `operator_pause` / `service_action`)**:
     - например, для `nordelvpn.com`: `[1. Открыть https://nordelvpn.com] -> [2. Открыть меню ☰] -> [3. Нажать Create account / Sign in] -> [4. Ввести Email ({{account_login}})] -> [5. Ввести Пароль ({{account_password}})] -> [6. Нажать Submit] -> [7. Проверить вход]`;
     - для `app:org.fossify.notes`: `[1. Запустить приложение org.fossify.notes] -> [2. Нажать Новая заметка] -> [3. Ввести текст] -> [4. Сохранить]`.
   - Такие готовые линейные сценарии наглядно отображаются обычными блоками на холсте Make Studio, сохраняются в каталог сценариев, безопасно подтягивают логин/пароль из PostgreSQL `EntityVaultDB` через `credential_binding` и выполняются линейно и быстро без лишних вызовов LLM на каждом шаге.

---

## 2. Целевой контракт Трека 23

### 2.1. Таблица `service_procedural_memory` в PostgreSQL (`ServiceProceduralMemory`)
- Поля `ProceduralMemoryRecord`:
  - `memory_id`, `service_key`, `action_intent`, `title_ru`, `trigger_queries`,
  - `presets: list[AtomicActionPreset]` (с автоматической очисткой секретов -> `{{account_login}}` / `{{account_password}}`),
  - `linear_blocks: list[PipelineBlock]` (скомпилированная линейная цепочка обычных блоков Make Studio для данного сервиса и задачи),
  - `entry_screen_role`, `expected_outcome_ru`, `postcheck_markers`,
  - `source` (`"operator_verified" | "ai_autonomous" | "interface_exploration"`),
  - `status` (`"active" | "invalidated_drift"`), `success_count`, `failure_count`, `updated_at_ms`.

### 2.2. `LinearBlockScenarioCompiler` и расширение `atomic_step` в `service_blocks.py`
- Модуль `backend/src/phonefarm/domain/linear_scenario_compiler.py`:
  - преобразует изученный паспорт сервиса (`ServiceDocRecord`) и рецепт `ServiceProceduralMemory` в готовый линейный `CompiledPipelineResult` из обычных блоков `PipelineBlock` (`launch_app`, `human_tap`, `human_type`, `scroll_to_element`, `press_key`, `assert_element`, `operator_pause`) без циклов и лишних развилок;
  - автоматически связывает поля логина/email и пароля с переменными `{{account_login}}` / `{{account_password}}` и `CredentialBindingSpec` в `EntityVaultDB`.
- В `ChatScenarioArchitect`: при запросе сценария для уже изученного `service_key` (или фразе *«собери линейный сценарий по изученному»* / *«запомни как это делать»*) использует выученную память сервиса и выдаёт готовый линейный конвейер обычных блоков.

### 2.3. REST API
- `GET /api/procedural-memory`, `POST /api/procedural-memory`, `POST /api/procedural-memory/recall`;
- `POST /api/service-docs/{service_key:path}/compile-linear-scenario` — сборка готового линейного сценария из обычных блоков по изученному сервису (с опциональным сохранением в `ScenarioCatalog`).
