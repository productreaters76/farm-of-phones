# Отчет о реализации и боевых испытаниях Трека 05: Визуальный Scratch-конструктор «Действия + Сервисы» и Интерактивный Canvas Графа Ветвлений и Решений AI (`Shared Core v1.4`)

**Дата:** `2026-12-23`
**Трек:** `track_05_scratch_service_builder_and_flow_canvas_20261223`
**Устройство живой верификации:** `Google Pixel 10a` (`67031JEA321773`, `Android 17`, `KernelSU-Next + SUSFS`, `/dev/uinput` + физический набор по `Gboard`, проводной USB-интернет `eth9` без Wi-Fi)
**AI-супервизор:** `grok-4.7` (`apiai.cods.live`, `PHONEFARM_AI_EFFORT=low`)

---

## 1. Устраненная корневая проблема

1. **Падение при повторном входе и размножение плоских сценариев:**
   - В каталоге `./scenarios/` ранее находилось 12 разрозненных YAML-сценариев разных версий (`v1.0`..`v1.3`). Старый линейный сценарий `2. Живой вход в готовый аккаунт` (`v1.1`) не содержал графовых развилок (`branch_on_element` / `ai_branch`), поэтому при уже открытой активной сессии (`Logged in as ...` / `Logout`) не выполнял выход и сразу падал по таймауту ожидания поля `login-email`.
   - Дублирование сценариев полностью устранено: старые фикстуры `v1.0/v1.1` изолированы в `./backend/tests/fixtures/legacy_scenarios/` для автотестов обратной совместимости, а в `./scenarios/` оставлены **только 4 чистые эталонные композитные сборки (`Scenario DSL v1.4`)**, собранные из универсального реестра сервисов `./services/`.

2. **Фильтрация системного шума контейнеров Chrome для AI-супервизора:**
   - В ходе живого теста на `Google Pixel 10a` выявлено, что первые ~14 узлов `uiautomator` в мобильном Chrome занимают пустые системные контейнеры (`coordinator`, `compositor_view_holder`, `toolbar_container`), из-за чего прежний лимит `max_items=16` в `summarize_visible_elements` отсекал кнопку `Logout` и надпись `Logged in as`.
   - В `./backend/src/phonefarm/engine/incidents.py` добавлена фильтрация пустых системных контейнеров `_NOISY_CONTAINER_IDS` и расширено окно видимости до `40` значимых элементов экрана + включен быстрый профиль рассуждений `PHONEFARM_AI_EFFORT=low` (`~3.7–4.2 с` на решение `grok-4.7`).

---

## 2. Реализованная архитектура (`Shared Core v1.4`)

### 2.1. Реестр Сервисов и Scratch-блоков (`./services/*.yaml` + `./backend/src/phonefarm/domain/service_blocks.py`)
- Введена двухуровневая система композиции по принципу языка **Scratch**:
  - **Действия (Intents):** `login` («Вход на сайт / в аккаунт»), `logout` («Выход»), `register` («Регистрация»), `search` («Поиск запроса»), `captcha_hitl` («Форма с CAPTCHA — HITL»), `app_task` («Действие в APK»), `system_nav` («Навигация в Android»), а также управляющие блоки `ai_branch` (**«🤖 AI-Развилка»**), `condition_branch` (**«🟠 Условие Если/Иначе»**) и `operator_pause` (**«👤 Пауза оператора»**).
  - **Сервисные адаптеры (`./services/`):**
    1. `./services/automationexercise.yaml` (`login` с политикой по умолчанию **«Выйти из старого аккаунта и войти заново»** и переключателем **«Пропустить вход, если сессия активна»**, `logout`, `register` с развилкой занятого Email, `verify_session`);
    2. `./services/google_account.yaml` (`login` с развилкой `Поле пароля` vs `CAPTCHA -> Пауза человека` и паузой `2FA`);
    3. `./services/google_search.yaml` (`search` с развилкой Cookie, русским набором по `Gboard` и `AI-проверкой` выдачи);
    4. `./services/google_recaptcha_demo.yaml` (`captcha_form_hitl`);
    5. `./services/fossify_notes.yaml` (`create_note`);
    6. `./services/android_settings.yaml` (`navigate_section`).
- Компилятор `compile_block_pipeline` (`POST /api/blocks/compile`) сшивает произвольную цепочку блоков разных сервисов в единый ориентированный граф `ScenarioDefinition` (`schema_version: "1.4"`) и извлекает полную карту узлов, групп блоков и всех ребер ветвлений (`extract_scenario_graph`).

### 2.2. Живая телеметрия переходов и решений AI (`./backend/src/phonefarm/engine/runner.py`)
- Добавлены структурированные события реального времени в `/ws/dashboard` и поля `RunState`:
  - `run.step.transition` (`StepTransitionRecord`: `from_step_id`, `to_step_id`, `transition_kind`: `linear` | `explicit` | `branch_match` | `branch_default` | `ai_branch` | `ai_fallback` | `ai_healing_jump` | `operator_skip`, `label`);
  - `run.ai.decision` (`AiDecisionRecord`: `step_id`, `decision_kind`, `used_ai`, `ai_model`, `chosen_branch`, `target_step_id`, `reason`, `latency_ms`, `fallback_used`).

### 2.3. Визуальный Canvas графа и Scratch-студия в Веб-дашборде (`./frontend/src/`)
- **`ScenarioFlowCanvas.tsx` + `scenarioGraphLayout.ts`:**
  - High-DPI HTML5 `<canvas>` с автоукладкой параллельных веток без пересечений узлов, панорамированием мышью, масштабированием (`− / + / ⟲ Вписать весь граф`), автофокусом на активном шаге и кликом по любому узлу.
  - Отрисовывает группирующие контейнеры Scratch-блоков, все кривые переходов со стрелками и подписями условий (`🤖 AI: ...`, `Да: ...`, `Иначе`, `🛡️ Резерв без AI`), статус подключения AI прямо на узлах развилок (`🤖 AI: grok-4.7` / `⚡ Резерв без AI`) и всплывающие плашки принятых решений AI с обоснованием и задержкой в мс.
  - Пройденный маршрут на смартфоне в реальном времени окрашивается изумрудным свечением (`#10b981`).
- **`ScratchScenarioBuilder.tsx`:**
  - Палитра выбора «Тип действия -> Сервис -> Действие -> `+ Добавить блок в цепочку`» + кнопки вставки блоков `🤖 AI-Развилка`, `🟠 Условие`, `👤 Пауза оператора`.
  - В каждом сервисном блоке доступны смена Сервиса/Действия на лету, переключатель **`🤖 AI на развилке: ВКЛ / ВЫКЛ`**, политика активной сессии (`relogin` / `skip_if_active`), перестановка `▲ / ▼` и параметры с генератором `🎲 Новый Email`.

---

## 3. Результаты живых боевых испытаний на `Google Pixel 10a` (`67031JEA321773`)

1. **Прогон №1 — Вход на `automationexercise.com` из чистой сессии (`run_id: 515ec1b8-4289-44b9-94a9-3d92de5f0139`):**
   - `ai_branch` (`grok-4.7`): выбрана ветка **`login_form`** -> `b1_site_login__scroll_to_login` (*«Заголовок страницы Automation Exercise - Signup / Login... Кнопки Logout и надписи Logged in as нет — это форма входа»*).
   - Физический набор логина (`42` нажатия) и пароля (`15` нажатий) по кнопкам `Gboard` через `/dev/uinput`, нажатие `Login`, проверка входа: **`COMPLETED` (`0` ошибок)**.

2. **Прогон №2 — Повторный запуск «Вход в аккаунт» при УЖЕ открытой активной сессии (`run_id: 6d0064ce-73b9-43a7-8313-546539c6aa02`):**
   - `ai_branch` (`grok-4.7`, задержка **`4222 мс`**): выбрана ветка **`active_session`** -> `b1_site_login__logout_active_session` (*«На экране видны кнопка Logout и надпись Logged in as KArtem PhoneFarm, форма входа не открыта — сессия уже активна»*).
   - Автоматический выход через `/logout`, ожидание формы входа, повторный физический ввод `email` и `password` по кнопкам `Gboard`, нажатие `Login` и подтверждение входа (`12` переходов графа): **`COMPLETED` (`0` ошибок)**.

3. **Прогон №3 — Мультисервисная Scratch-сборка из 2 разных сервисов подряд (`[automationexercise: Вход (skip_if_active)] -> [google_search: Русский поиск]`, `run_id: 220d2b80-9c4d-4e15-8b2b-c803a991c8b1`):**
   - Блок 1 (`grok-4.7`, **`3699 мс`**): обнаружил активный вход (`active_session`), подтвердил сессию без лишнего выхода и автоматически перешел к Блоку 2 (`b2_google_ru__open_google_search`).
   - Блок 2: открыл `google.com`, прошел развилку Cookie, физически набрал `Привет PhoneFarm Scratch` по клавишам `Gboard` (`RU <-> EN`), нажал `Enter`, `grok-4.7` подтвердил загрузку выдачи (`results_ready`), выполнил свайп Безье и завершил сценарий: **`COMPLETED` (`0` ошибок)**.

---

## 4. Автотесты и статический анализ (`CI=true`)
- `pytest` (`backend/tests`): **`68 passed`**
- `mypy --strict` (`backend/src`): **`Success: no issues found in 35 source files`**
- `ruff check`: **`All checks passed!`**
- `vitest run` (`frontend/tests`): **`7 passed` (`2` test suites)**
- `tsc --noEmit && vite build`: **`OK` (`dist/` обновлен)**
- `go test ./...` (`device_agent_android`): **`5/5 PASS`**
