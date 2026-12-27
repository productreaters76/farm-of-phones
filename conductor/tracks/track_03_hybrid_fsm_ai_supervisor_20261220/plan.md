# Пошаговый TDD-план: `track_03_hybrid_fsm_ai_supervisor_20261220`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (`Completed — 2026-12-20`)**
Отчет испытаний: `../../../artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md`

---

## Фаза 1: Конфигурация `.env`, контроллер модулей (`RuntimeModuleController`) и клиент AI-шлюза (`Responses` + `Chat Completions` + Vision + Circuit Breaker лимитов) (TDD)
- [x] **1.1 (Red):** Написать модульные тесты в `backend/tests/test_ai_gateway_client.py`:
  - загрузка `CoreSettings` с параметрами `PHONEFARM_AI_*` и `PHONEFARM_MODULE_*`, маскировка секретного ключа;
  - запросы `HttpAiGatewayClient` по протоколу `responses` (`POST /v1/responses`, включая `reasoning.effort`) и по протоколу `chat_completions` (`POST /v1/chat/completions`, включая извлечение `JPEG/PNG` из 17-байтного `PFVF`-кадра);
  - классификация исчерпания лимита (`HTTP 429` / `402` / `insufficient_quota`) и недоступности шлюза (`timeout` / `HTTP 503`), автоматическое срабатывание Circuit Breaker в `RuntimeModuleController` и горячее переключение пресетов (`hybrid_full`, `graph_no_ai`, `sequential_only`).
- [x] **1.2 (Green):** Обновить `backend/pyproject.toml` (`httpx` в runtime dependencies), `backend/src/phonefarm/config.py`, `.env.example`, `docker-compose.phone-free.yml` и реализовать `backend/src/phonefarm/ai/__init__.py`, `backend/src/phonefarm/ai/modules.py`, `backend/src/phonefarm/ai/client.py`.
- [x] **1.3 (Verify):** Запустить `CI=true pytest`, `ruff check` и `mypy`.

## Фаза 2: Графовый конечный автомат `Scenario DSL v1.2` (`branch_on_element`, `ai_branch`, `next_step_id`, `branch_only`) и последовательный режим (TDD)
- [x] **2.1 (Red):** Написать модульные тесты в `backend/tests/test_hybrid_fsm_and_ai_supervisor.py`:
  - парсинг `schema_version: "1.2"` с шагами `branch_on_element`, `ai_branch`, полями `next_step_id` и `branch_only` при 100% обратной совместимости с `1.0` и `1.1`;
  - статическая валидация графа (`ScenarioValidationError` на русском языке при ссылке на несуществующий `step_id` или самоцикл);
  - защита от бесконечного цикла при превышении `max_transitions`;
  - переключение того же сценария `1.2` в **простой последовательный режим** (`graph_fsm_enabled=False`) с автоматическим пропуском узлов ветвления и веток `branch_only: true`.
- [x] **2.2 (Green):** Расширить `backend/src/phonefarm/domain/scenario.py` и цикл переходов в `backend/src/phonefarm/engine/runner.py`.
- [x] **2.3 (Verify):** Запустить `CI=true pytest`, `ruff check` и `mypy`.

## Фаза 3: Интеллектуальный `AiSupervisorAdvisor`, авто-фолбэк при исчерпании лимита AI и REST API управления модулями (TDD)
- [x] **3.1 (Red):** Дополнить тесты в `backend/tests/test_hybrid_fsm_and_ai_supervisor.py`:
  - выбор ветки на шаге `ai_branch` строго из разрешенного словаря `branches`;
  - **автоматический фолбэк при завершении лимита Grok/AI (`HTTP 429`) или недоступности шлюза**: сценарий не падает, переходит на последовательный шаг / `fallback_goto` и открывает предохранитель `circuit_open`;
  - реактивный саморемонт при нештатном экране (`tap_element_and_retry`, `swipe_and_retry`, `jump_to_step`) через `HumanMotoricsSynthesizer` и отключение саморемонта при `ai_healing_enabled=False`;
  - жесткий предохранитель безопасности: при `requires_human_security_gate=True` (капча / антибот / 2FA) AI-клиент **не вызывается**, выполнение гарантированно встает на паузу человека-оператора (`paused_operator`);
  - проверка REST-эндпоинтов `GET /api/ai/status` и `POST /api/ai/modules` (горячее включение/выключение модулей без утечки ключа).
- [x] **3.2 (Green):** Обновить `backend/src/phonefarm/engine/incidents.py`, реализовать `backend/src/phonefarm/ai/advisor.py`, подключить модули в `backend/src/phonefarm/engine/runner.py` и `backend/src/phonefarm/api/app.py`.
- [x] **3.3 (Verify):** Запустить `CI=true pytest`, `ruff check` и `mypy`.

## Фаза 4: Панель модулей в Веб-дашборде, боевой двухрежимный сценарий и живое E2E-испытание с `apiai.cods.live` (`grok-4.7`) + проверка фолбэка
- [x] **4.1 (Red/Green Frontend):** Добавить панель управления модулями **`🧩 Модули исполнения и AI-супервизор`** (`AiModulesPanel.tsx`), поддержку новых решений саморемонта в `IncidentHistoryPanel.tsx` и фронтенд-тесты в `frontend/tests/Dashboard.test.tsx`.
- [x] **4.2 (Live Scenario & E2E):** Добавить сценарий `./scenarios/live_web_hybrid_ai_login_and_check.yaml` (`schema_version: "1.2"`) и провести живое испытание на стенде `-p phonefarm-virtual` в трех прогонах: (1) гибридный прогон с реальным `https://apiai.cods.live/v1` (`grok-4.7`), (2) мгновенный детерминированный переход `branch_on_element` на активной сессии (`0` токенов), (3) горячее переключение модулей в простой последовательный режим (`sequential_only`).
- [x] **4.3 (Cleanup & Docs):** Проверить все тесты (`CI=true`: `53 passed` `pytest`, `0` ошибок `ruff` и `mypy`, `go test`, `5 passed` `vitest`, `vite build`), очистить промежуточные слои Docker (`label=com.phonefarm.managed=true`, освобождено `2.69 GB`), обновить `./conductor/tracks.md`, `./README.md`, `./AGENTS.md` и сохранить отчет `./artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md`.
