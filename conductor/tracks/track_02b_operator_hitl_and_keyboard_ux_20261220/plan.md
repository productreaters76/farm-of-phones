# Пошаговый TDD-план: `track_02b_operator_hitl_and_keyboard_ux_20261220`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (`Completed — 2026-12-20`)**

---

## Фаза 1: Клавиша `backspace` в протоколе `PFDP/1.0` и драйверах устройств (TDD)
- [x] **1.1 (Red):** Добавлены модульные тесты на `press_key("backspace")` в `backend/tests/virtual/test_mobile_browser_cdp.py`, `backend/tests/test_operator_incidents_and_hitl.py` и Go-тест в `device_agent_android/cmd/phonefarm-agent/main_test.go`.
- [x] **1.2 (Green):** Расширен `SystemKeyName` (`"backspace"`), реализована обработка `Backspace` в `ChromiumCdpMobileBrowser` (включая сохранение фокуса при клике по `<iframe>`), `VirtualAndroidStateMachine.delete_last_char()`, `AdbDeviceDriver` (`KEYCODE_DEL`) и `device_agent_android` (`KEYCODE_DEL`).
- [x] **1.3 (Verify):** Пройдены `CI=true pytest`, `mypy`, `ruff` и `CI=true go test ./...` (`0%` пересечений между контурами А и Б).

## Фаза 2: Сбор нештатных ситуаций (`IncidentStore`), контур `IncidentAdvisor -> Human Operator` и решения `Retry / Skip / Fail` в `ScenarioRunner` (TDD)
- [x] **2.1 (Red):** Написаны модульные и API-тесты в `backend/tests/test_operator_incidents_and_hitl.py`:
  - при ошибке/таймауте на любом шаге с `pause_on_error=True` создается `ScenarioIncident` со снимком элементов экрана, а запуск переходит в `paused_operator`;
  - решение оператора `retry_step` повторяет текущий шаг и доводит сценарий до `completed`;
  - решение оператора `skip_step` пропускает проблемный шаг и продолжает сценарий со следующего шага;
  - решение оператора `fail_run` («пропустить на ошибку») переводит запуск в `failed` и фиксирует комментарий оператора в `GET /api/incidents`;
  - подключаемый `IncidentAdvisor` (AI-оператор) автоматически разруливает обычные UI-сбои (`resolved_by="ai_advisor"`), но при экране с маркером безопасности (`requires_human_security_gate=True`) жестко эскалирует человеку-оператору.
- [x] **2.2 (Green):** Реализован `backend/src/phonefarm/engine/incidents.py`, обновлен `backend/src/phonefarm/engine/runner.py` и добавлены `POST /api/runs/{run_id}/resolve` + `GET /api/incidents` в `backend/src/phonefarm/api/app.py`.
- [x] **2.3 (Verify):** Пройдены `CI=true pytest` (`43 passed`), `ruff check` (`All checks passed!`), `mypy` (`0` ошибок в `44` файлах).

## Фаза 3: Прямой ввод с клавиатуры ПК на `<canvas>`, верхняя панель ручного ввода, карточка решений оператора и журнал инцидентов в Веб-дашборде (TDD)
- [x] **3.1 (Red):** Добавлены фронтенд-тесты в `frontend/tests/Dashboard.test.tsx`:
  - верхняя панель ручного ввода текста над экраном смартфона (`Ввести`, `Ввести + ↵`, `⌫`);
  - прямой набор текста и `Backspace` прямо на `<canvas>`;
  - карточка нештатной ситуации с 3 кнопками (`▶ Повторить шаг и продолжить`, `⏭ Пропустить шаг`, `✕ Завершить на ошибку`) и отображение журнала инцидентов.
- [x] **3.2 (Green):** Обновлены `frontend/src/types/protocol.ts`, `frontend/src/api/client.ts`, `frontend/src/components/DeviceScreenCanvas.tsx`, `frontend/src/components/RunControlsBar.tsx`, `frontend/src/components/IncidentHistoryPanel.tsx`, `frontend/src/App.tsx`, `frontend/src/styles.css` и `scenarios/live_web_google_account_login.yaml`.
- [x] **3.3 (Verify):** Пройдены `CI=true npm --prefix frontend test` (`4 passed`) и `CI=true npm --prefix frontend run build` (`tsc --noEmit` + `vite build`).

## Фаза 4: Обновление контейнерного стенда `-p phonefarm-virtual`, очистка слоев сборки и фиксация отчета
- [x] **4.1:** Пересобран и обновлен стенд `http://127.0.0.1:8765` (`version: 0.3.0`, `connected_devices: 1`), очищены промежуточные слои сборки (`освобождено 1.063 GB`).
- [x] **4.2:** Обновлены `./conductor/tracks.md`, `./README.md`, `./AGENTS.md` и записан отчет `./artifacts/12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md`.
