# Отчет о реализации и живых испытаниях `Track 03` (`Shared Core v1.3`)
## Модульный гибридный движок «Графовый конечный автомат (`Scenario DSL v1.2`) + AI-супервизор (`apiai.cods.live`)» с авто-фолбэком на простой последовательный сценарий

Дата верификации: `2026-12-20`
Статус трека: **ЗАВЕРШЕН НА 100% (`Completed`)**
Контур архитектуры: **Единое Общее Ядро (`Shared Core v1.3`) — `0%` пересечений между Направлением А («Без телефона») и Направлением Б («С телефоном»)**
Спецификация и план:
- `./conductor/tracks/track_03_hybrid_fsm_ai_supervisor_20261220/spec.md`
- `./conductor/tracks/track_03_hybrid_fsm_ai_supervisor_20261220/plan.md`

---

## 1. Реализованная модульная архитектура (`RuntimeModuleController`)

В соответствии с требованием модульности и безотказной работы при завершении лимитов или временной недоступности внешнего AI-провайдера (`Grok` / `OpenAI` / `Ollama`), все интеллектуальные и графовые функции выделены в 5 независимых включаемых/выключаемых модулей (`./backend/src/phonefarm/ai/modules.py`), управляемых как через `.env`, так и «на лету» из Веб-дашборда (`GET /api/ai/status`, `POST /api/ai/modules`):

| Модуль | Переменная `.env` | Назначение при включении (`ON`) | Поведение при выключении (`OFF`) или срабатывании Circuit Breaker |
| :--- | :--- | :--- | :--- |
| **1. Графовый FSM** | `PHONEFARM_MODULE_GRAPH_FSM=true` | Исполняет детерминированные развилки `branch_on_element` и переходы `next_step_id` (включая досрочное завершение `"__complete__"`). | Любой сценарий (включая `schema_version: "1.2"`) выполняется как **простой последовательный сценарий** шаг за шагом (`1 -> 2 -> 3`), автоматически пропуская узлы ветвления и шаги `branch_only: true`. |
| **2. AI-ветвления** | `PHONEFARM_MODULE_AI_BRANCHING=true` | На шагах `ai_branch` вызывает AI-супервизор для выбора смысловой ветки строго из словаря `branches`. | Шаг `ai_branch` без ошибки мгновенно переходит на `fallback_goto` (в графовом режиме) либо на следующий шаг. |
| **3. AI-саморемонт** | `PHONEFARM_MODULE_AI_HEALING=true` | При нештатном экране анализирует `UI+OCR` и устраняет помеху через `HumanMotoricsSynthesizer` (`tap_element_and_retry`, `swipe_and_retry`, `jump_to_step`, `retry_step`, `skip_step`). | Управление штатно передается человеку-оператору в Веб-дашборде (`paused_operator` при `pause_on_error=True`). |
| **4. AI Vision (`PFVF`)** | `PHONEFARM_MODULE_AI_VISION=false` | Извлекает растровый кадр `JPEG`/`PNG` из 17-байтного контейнера `PFVF` и прикладывает его к мультимодальному запросу вместе с деревом `UI+OCR`. | Передается только компактная текстовая сводка элементов `UI+OCR` (экономия квоты токенов). |
| **5. Авто-фолбэк при лимите/сбое AI** | `PHONEFARM_AI_AUTO_FALLBACK_SEQUENTIAL=true` | **Circuit Breaker:** при `HTTP 429 / 402` (`insufficient_quota`, `rate_limit`), `HTTP 401/403` или повторных сбоях шлюза (`timeout` / `5xx`) открывает предохранитель (`circuit_open=True`) и переводит прогон на последовательный маршрут без падения сценария. | В панели Веб-дашборда подсвечивается предупреждение лимита и доступна кнопка **`🔄 Сбросить блокировку лимита AI`**. |

Дополнительно в Веб-дашборде (`./frontend/src/components/AiModulesPanel.tsx`) доступны 3 быстрых пресета в 1 клик:
- **`🤖 Гибрид (Граф FSM + AI)`** (`hybrid_full`)
- **`🔀 Граф FSM без AI`** (`graph_no_ai`)
- **`➡ Простой последовательный сценарий`** (`sequential_only`)

---

## 2. Графовый язык сценариев `Scenario DSL v1.2` и защита безопасности

1. **Новые конструкции `./backend/src/phonefarm/domain/scenario.py` (100% обратная совместимость с `1.0` и `1.1`):**
   - `branch_on_element`: детерминированная развилка (`0` токенов, `<30 мс` на снимок экрана) со списком условий `cases: [{selector, goto}]` и `default_goto`.
   - `ai_branch`: управляемая AI-развилка с целью `goal`, конечным словарем разрешенных переходов `branches` и резервным переходом `fallback_goto`.
   - `next_step_id` и `branch_only: true` на всех шагах действий для построения изолированных веток и чистого последовательного фолбэка.
   - Статическая валидация графа при загрузке YAML: блокировка несуществующих `step_id` и прямых самоциклов с диагностикой на русском языке, а также рантайм-защита от косвенных циклов (`max_transitions`).
2. **Универсальный клиент AI-шлюза (`./backend/src/phonefarm/ai/client.py`):**
   - Поддержка как протокола **`Responses API` (`POST /v1/responses`**, включая `reasoning.effort` для профилей `gpt-6-luna`), так и **`Chat Completions API` (`POST /v1/chat/completions`**, включая мультимодальный `image_url`).
   - Секретный `PHONEFARM_AI_API_KEY` читается только из окружения / `.env` и маскируется (`agk_01...124121`) во всех ответах `/api/ai/status` и `/api/health`.
3. **Жесткий предохранитель безопасности (CAPTCHA / антибот / 2FA):**
   - При обнаружении любых маркеров проверки человека (`requires_human_security_gate=True`) ни `choose_branch`, ни `advise_with_context` **гарантированно не вызывают AI** (`0` запросов к модели) и мгновенно передают экран человеку-оператору в Веб-дашборде (`paused_operator`).

---

## 3. Результаты живых E2E-испытаний на стенде `http://127.0.0.1:8765`

На изолированном контейнерном стенде `-p phonefarm-virtual` (`phonefarm-core v0.4.0` + `virtual-pixel10-01` с реальным мобильным браузером `Chromium CDP` и боевым шлюзом `https://apiai.cods.live/v1`, модель `grok-4.7`) сценарий `./scenarios/live_web_hybrid_ai_login_and_check.yaml` успешно прошел 3 живых прогона подряд:

1. **Живой прогон №1 — Свежий браузер в режиме `Гибрид (Граф FSM + AI grok-4.7)`:**
   - Шаг `open_login_page` открыл `https://automationexercise.com/login`.
   - Шаг `fast_check_active_session` проверил отсутствие активной сессии и передал управление на `ai_route_login_screen`.
   - Шаг `ai_route_login_screen` выполнил реальный запрос к `https://apiai.cods.live/v1/responses` (`grok-4.7`), получил решение: *«Выбрана ветка `login_form` -> `type_account_email` (На экране открыта форма Login to your account с полями Email Address и Password и кнопкой Login)»*.
   - Движок ввел логин и пароль с биометрической WPM-печатью, выполнил касание по 2D-Гауссу с паузой Фиттса (`703 мс`) по кнопке `Login` и подтвердил вход `Logged in as KArtem PhoneFarm` -> **`status: completed`**.
2. **Живой прогон №2 — Повторный запуск на активной сессии в режиме `Гибрид`:**
   - Шаг `fast_check_active_session` (`branch_on_element`) мгновенно обнаружил активную сессию `Logged in as`, перепрыгнул сразу на ветку `already_authenticated_confirm` (`next_step_id: "__complete__"`) и завершил сценарий за ~2 секунды с **`0` дополнительных вызовов AI** -> **`status: completed`**.
3. **Живой прогон №3 — Горячее переключение того же сценария `v1.2` в пресет `Простой последовательный сценарий` (`sequential_only`):**
   - Через `POST /api/ai/modules` (`{"preset": "sequential_only"}`) графовый FSM и AI-модули были выключены без перезапуска контейнера.
   - Тот же самый сценарий `live_web_hybrid_ai_login_and_check.yaml` автоматически пропустил графовые узлы и ветку `branch_only: true`, нажал `Logout` (`(774, 444)`), линейно прошел шаги `6 -> 7 -> 8 -> 9 -> 10` и подтвердил `Logged in as KArtem PhoneFarm` с **`0` вызовов AI** -> **`status: completed`**.

---

## 4. Сводка автоматических тестов и очистки Docker (`CI=true`)

- **Python Backend (`pytest`):** `53 passed` (`0` ошибок).
- **Статическая типизация и линтер (`mypy --strict` + `ruff check`):** `Success: no issues found in 33 source files`, `All checks passed!`.
- **Android Go `/dev/uinput` Agent (`go test ./...`):** `ok` по всем 3 пакетам.
- **React 19 Web Dashboard (`vitest` + `tsc --noEmit && vite build`):** `5 passed`, production-сборка `dist/` без ошибок.
- **Очистка промежуточных слоев Docker (`label=com.phonefarm.managed=true`):** удалены все временные контейнеры и промежуточные образы сборки, освобождено **`2.69 GB`** дискового пространства; стенд `http://127.0.0.1:8765` оставлен запущенным в режиме `Гибридный (Графовый FSM + AI-супервизор)` для визуальной проверки пользователем.
