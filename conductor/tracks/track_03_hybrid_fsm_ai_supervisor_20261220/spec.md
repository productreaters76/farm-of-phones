# Спецификация трека: `track_03_hybrid_fsm_ai_supervisor_20261220`
## Модульный гибридный движок «Графовый конечный автомат (`Scenario DSL v1.2`) + AI-супервизор (`Responses` / `Chat Completions`)» с авто-переключением на простой последовательный сценарий

Дата создания: `2026-12-20`
Статус: **УТВЕРЖДЕНО ПОЛЬЗОВАТЕЛЕМ — В РАБОТЕ (`Approved — In Progress`)**
Контур архитектуры: **Единое Общее Ядро (`Shared Core v1.3`) — 100% одинаковая работа поверх Направления А («Без телефона») и Направления Б («С телефоном»), `0%` пересечений между А и Б**

---

## 1. Бизнес- и инженерная постановка задачи

Линейный пошаговый сценарий (`idx += 1`) быстр и предсказуем на штатном маршруте («Happy Path»), но ограничен при вариативном поведении интерфейса (активная сессия, баннеры/попапы, кнопка ниже видимого экрана). С другой стороны, чистый LLM-агент без конечного автомата медленен, дорог и зависит от лимитов/доступности внешнего AI-провайдера.

Цель **`Track 03`** — объединить в Общем Ядре **графовый конечный автомат (`Scenario DSL v1.2`)** с **управляемым AI-супервизором (`PhoneFarm AI Gateway Client`)**, построив все возможности как **независимые включаемые/выключаемые модули (`RuntimeModuleController`)** с **автоматическим бесшовным переключением на простой последовательный сценарий** при исчерпании лимита (`Grok` / любого AI) или недоступности шлюза:

1. **Модульная архитектура с горячим включением/выключением (`.env` + REST API + Веб-дашборд):**
   - **Модуль 1 — `graph_fsm_enabled` (`Графовый FSM`):** включает детерминированные переходы `branch_on_element` и `next_step_id`. При выключении любой сценарий выполняется как **простой последовательный сценарий** шаг за шагом (`1 -> 2 -> 3...`), автоматически пропуская узлы ветвления (`branch_on_element`, `ai_branch`) и шаги альтернативных веток (`branch_only: true`).
   - **Модуль 2 — `ai_branching_enabled` (`AI-ветвления ai_branch`):** включает интеллектуальный выбор ветки из разрешенного словаря `branches`. При выключении (или исчерпании лимита AI) шаг `ai_branch` без ошибки переходит на детерминированный `fallback_goto` (если `graph_fsm_enabled=True`) либо на следующий последовательный шаг (`idx + 1`).
   - **Модуль 3 — `ai_healing_enabled` (`AI-саморемонт и мониторинг сбоев`):** включает реактивное восстановление при нештатных экранах (`tap_element_and_retry`, `swipe_and_retry`, `jump_to_step`, `retry_step`, `skip_step`). При выключении (или исчерпании лимита AI) управление штатно передается классическому контуру (`Человек-оператор` при `pause_on_error=True` либо линейная ошибка).
   - **Модуль 4 — `ai_vision_enabled` (`AI Vision — кадр экрана PFVF`):** включает передачу растрового кадра экрана (`JPEG`/`PNG`, извлеченного из 17-байтного контейнера `PFVF`) в мультимодальный запрос вместе с текстовым деревом `UI+OCR`. Может выключаться отдельно для экономии квоты токенов.
   - **Модуль 5 — `auto_sequential_fallback` (`Авто-переключение при лимите / недоступности AI` — Circuit Breaker):**
     - При ответе шлюза `HTTP 429` / `402` / `insufficient_quota` / `rate_limit` (исчерпан лимит Grok или другого AI), `HTTP 401/403`, либо при повторной недоступности шлюза (`timeout` / `5xx`) сценарий **не падает**: `RuntimeModuleController` открывает предохранитель (`circuit_open=True`), записывает причину деградации и автоматически переключает выполнение на детерминированный / последовательный сценарий без задержек на таймауты.
     - В Веб-дашборде доступны как быстрые пресеты (**«Гибрид (FSM + AI)»**, **«Граф без AI»**, **«Простой последовательный»**), так и индивидуальные тумблеры каждого модуля и кнопка сброса блокировки лимита.

2. **Графовые ветвления внутри сценария (`Scenario DSL v1.2`):**
   - `branch_on_element`: мгновенная (`<30 мс`, `0` токенов) развилка по `UI + OCR` селекторам с переходом `goto` на `step_id` или `"__complete__"`.
   - `ai_branch`: смысловая развилка (`goal` + конечный словарь `branches: dict[str, str]` + `fallback_goto`).
   - `next_step_id: str | None = None` и `branch_only: bool = False` на базовых шагах для слияния веток графа и 100% совместимости с простым последовательным режимом.

3. **Универсальный клиент AI-шлюза (`Responses API` + `Chat Completions API` + Vision):**
   - Поддержка шлюза `https://apiai.cods.live/v1` (`grok-4.7`, `grok-4.7-build-fast`, `gpt-6-luna` + `reasoning.effort`) и любых совместимых OpenAI / Ollama / vLLM / OpenRouter серверов через `.env`.

---

## 2. Жесткие предохранители безопасности (Guardrails)

1. **Абсолютный запрет на автоматический обход проверок человека (`requires_human_security_gate=True`):**
   - Любые экраны CAPTCHA (`reCAPTCHA`, `hCaptcha`, `Cloudflare Turnstile`, `Altcha`), антибот-челленджи (*«verify you are human»*, *«я не робот»*), SMS-коды и 2FA-подтверждения отсекаются детектором `detect_human_security_gate()` **до вызова AI** и **всегда мгновенно передают управление человеку-оператору** в видимом UI Веб-дашборда (`paused_operator`).
2. **Защита от галлюцинаций и бесконечных циклов:**
   - Статическая проверка всех целей `goto`, `next_step_id`, `default_goto`, `fallback_goto` и `branches` на этапе парсинга YAML (`ScenarioValidationError` на русском языке).
   - Лимит AI-вмешательств на один шаг (`max_ai_attempts_per_step = 2`) и общего числа переходов графа за запуск (`max_transitions = max(64, len(steps) * 4)`).
3. **Защита секретов:**
   - Ключи читаются только из `.env` / окружения (`.gitignore`) и хранятся в `./artifacts/00_ACCESS_AND_CREDENTIALS.md` (`.gitignore`). Эндпоинты `/api/health` и `/api/ai/status` никогда не возвращают секретный `api_key`.

---

## 3. Детали реализации по слоям

### 3.1. Конфигурация, контроллер модулей и клиент AI (`backend/src/phonefarm/config.py`, `backend/src/phonefarm/ai/`)
- Расширение `CoreSettings` полями `ai_base_url`, `ai_api_key`, `ai_model`, `ai_protocol`, `ai_effort`, `ai_timeout_sec`, `module_graph_fsm`, `module_ai_branching`, `module_ai_healing`, `module_ai_vision`, `ai_auto_fallback_sequential`.
- Добавление `httpx>=0.28.0` в основные runtime-зависимости `backend/pyproject.toml` (чтобы клиент работал и локально, и внутри Docker-образа `phonefarm-runtime:local`).
- Модуль `backend/src/phonefarm/ai/modules.py` (`RuntimeModuleController`, пресеты `hybrid_full` / `graph_no_ai` / `sequential_only`, Circuit Breaker лимитов `429/402` и недоступности `5xx/timeout`).
- Модуль `backend/src/phonefarm/ai/client.py` (`HttpAiGatewayClient` с поддержкой `/responses` и `/chat/completions`, распаковкой `PFVF` `JPEG/PNG` для Vision, классификацией ошибок лимита/сети и парсингом JSON).
- Модуль `backend/src/phonefarm/ai/advisor.py` (`AiSupervisorAdvisor`: `choose_branch(...)` + `advise_with_context(...)` + `advise(...)`).

### 3.2. Графовый `Scenario DSL v1.2` и Исполнитель (`domain/scenario.py`, `engine/incidents.py`, `engine/runner.py`)
- Поддержка `schema_version: Literal["1.0", "1.1", "1.2"] = "1.0"`, шагов `BranchOnElementStep`, `AiBranchStep`, полей `next_step_id` и `branch_only`.
- В `ScenarioRunner`: поддержка как полного графового режима с AI-саморемонтом (`tap_element_and_retry`, `swipe_and_retry`, `jump_to_step` строго через `HumanMotoricsSynthesizer`), так и мгновенного переключения в простой последовательный режим (`idx + 1` по основным шагам `branch_only=False`).

### 3.3. REST API, Веб-дашборд и боевой гибридный сценарий (`api/app.py`, `frontend/src/`, `scenarios/`)
- Эндпоинты `GET /api/ai/status` и `POST /api/ai/modules` (горячее включение/выключение модулей, выбор пресета и сброс предохранителя лимита) + краткий статус модулей в `GET /api/health`.
- В Веб-дашборде: панель **`🧩 Модули исполнения и AI-супервизор`** (тумблеры модулей, пресет «Простой последовательный», индикатор лимита/фолбэка) и поддержка новых решений AI в `IncidentHistoryPanel.tsx`.
- Боевой двухрежимный сценарий `./scenarios/live_web_hybrid_ai_login_and_check.yaml` (`schema_version: "1.2"`), одинаково работающий как в гибридном режиме с `grok-4.7` (`apiai.cods.live`), так и в простом последовательном режиме при выключении модулей или исчерпании лимита AI.
