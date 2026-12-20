# Детальный пошаговый TDD-план реализации Трека 01 (`plan.md`)

- **Трек:** `mvp_core_dashboard_sim_20261219`
- **Статус:** `ЗАВЕРШЕН (Completed — 2026-12-20)`
- **Спецификация:** [spec.md](./spec.md)
- **Архитектура и протокол:** [06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md](../../../artifacts/06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md)
- **Отчет об испытаниях:** [07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md](../../../artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md)
- **Методология:** Строгий цикл `Red -> Green -> Refactor` с `CI=true` и обязательной очисткой Docker после локальных контейнерных испытаний.

---

## Фаза 1: Инициализация структуры монорепозитория и контрактов протокола `PFDP/1.0` + `Scenario DSL v1`

- [x] **Задача 1.1:** Подготовить каркас проекта (`backend/` на `uv` с `FastAPI`, `Pydantic v2`, `PyYAML`, `websockets`, `pytest`, `pytest-asyncio`, `httpx`; `scenarios/`; обновить `.gitignore`).
- [x] **Задача 1.2 (TDD — Контракты `PFDP/1.0`):**
  - *Red:* Написаны тесты `backend/tests/test_pfdp_protocol.py` на сериализацию/десериализацию JSON-конвертов и 17-байтного бинарного заголовка видеокадра `PFVF`.
  - *Green & Refactor:* Реализованы модели и бинарный кодек `PFVF` в `backend/src/phonefarm/domain/pfdp.py`.
- [x] **Задача 1.3 (TDD — Контракты `Scenario DSL v1` и эталонный YAML):**
  - *Red:* Написаны тесты `backend/tests/test_scenario_dsl.py` на парсинг YAML/JSON-сценариев, подстановку переменных `{{var}}`, проверку всех 7 типов шагов и русскоязычную диагностику ошибок.
  - *Green & Refactor:* Реализован парсер и валидатор в `backend/src/phonefarm/domain/scenario.py` и сохранен эталонный сценарий `./scenarios/google_account_registration.yaml`.

---

## Фаза 2: Математическое ядро `Human Motorics Synthesizer`

- [x] **Задача 2.1 (TDD — Точки клика по Гауссу и закон Фиттса):**
  - *Red:* Написаны статистические тесты `backend/tests/test_motorics_tap.py` (200 сэмплирований внутри безопасной зоны `[15%..85%]` `bounds`, ненулевая дисперсия, реалистичный профиль `pressure`, закон Фиттса).
  - *Green & Refactor:* Реализован генератор нажатий и когнитивных пауз в `backend/src/phonefarm/motorics/synthesizer.py`.
- [x] **Задача 2.2 (TDD — Свайпы по кубическим кривым Безье и человеческий набор текста):**
  - *Red:* Написаны тесты `backend/tests/test_motorics_swipe_and_typing.py` (нелинейный изгиб кривой Безье, колоколообразный профиль скорости `minimum-jerk`, живой ритм печати для кириллицы/латиницы/спецсимволов).
  - *Green & Refactor:* Реализованы методы `synthesize_swipe`, `synthesize_swipe_between` и `synthesize_typing`.

---

## Фаза 3: Слой абстракции устройств (`DAL`) — WebSocket-драйвер `PFDP/1.0` и `AdbDeviceDriver`

- [x] **Задача 3.1 (TDD — Реестр устройств и `PfdpWebSocketDriver`):**
  - *Red:* Написаны асинхронные тесты `backend/tests/test_device_registry_and_ws.py`.
  - *Green & Refactor:* Реализованы `DeviceDriver`, `DeviceRegistry` и `PfdpWebSocketDriver` в `backend/src/phonefarm/dal/`.
- [x] **Задача 3.2 (TDD — Боевой мост `AdbDeviceDriver` для Android-эмулятора и реального смартфона):**
  - *Red:* Написаны тесты `backend/tests/test_adb_driver.py` с парсингом `uiautomator dump` XML, захватом PNG-кадра `PFVF` и инъекцией ввода.
  - *Green & Refactor:* Реализован `backend/src/phonefarm/dal/adb_driver.py`.

---

## Фаза 4: Интерактивный Android-симулятор (`VirtualAndroidSimulator`)

- [x] **Задача 4.1 (TDD — Модель экранов Android и мастера «Регистрация аккаунта Google»):**
  - *Red:* Написаны тесты `backend/tests/test_virtual_simulator.py` на переходы по всем экранам регистрации Google, выпадающие списки, блокировку «Принимаю» до свайпа вверх и рендеринг `1080×2400` `PFVF`.
  - *Green & Refactor:* Реализованы `backend/src/phonefarm/simulator/device_state.py` и сетевой WebSocket-агент `backend/src/phonefarm/simulator/agent.py`.

---

## Фаза 5: Движок выполнения сценариев (`ScenarioRunner`) и API/WebSocket для Дашборда

- [x] **Задача 5.1 (TDD — Исполнитель сценариев `ScenarioRunner`):**
  - *Red:* Написаны интеграционные тесты `backend/tests/test_scenario_runner.py` (шаги, пауза оператора, возобновление, русскоязычные таймауты).
  - *Green & Refactor:* Реализован `backend/src/phonefarm/engine/runner.py`.
- [x] **Задача 5.2 (TDD — REST API, `/ws/dashboard` и сквозной E2E-тест сценария «Регистрация Google»):**
  - *Red:* Написан сквозной сетевой тест `backend/tests/test_e2e_google_registration.py`.
  - *Green & Refactor:* Реализованы `backend/src/phonefarm/api/app.py`, `backend/src/phonefarm/main.py` и локальный лаунчер `scripts/run_local.py` (`21 passed` с `CI=true`).

---

## Фаза 6: Веб-Дашборд оператора (`React + TypeScript + Vite`)

- [x] **Задача 6.1 (Инициализация и TDD компонентов дашборда):**
  - *Red:* Написаны тесты `frontend/tests/Dashboard.test.tsx` (декодер `PFVF` + рендер устройств, переменных сценария, валидации и запуска).
  - *Green & Refactor:* Реализованы `DeviceScreenCanvas` (с отрисовкой дуг Безье, точек Гаусса и ручным вводом мышью), `ScenarioEditorPanel`, `RunControlsBar`, `ExecutionLogPanel` и `App.tsx`.
- [x] **Задача 6.2:** Выполнены `CI=true npm --prefix frontend test` (`2 passed`), `tsc --noEmit` (`0 errors`) и `vite build` (раздача статики через `FastAPI` проверена автотестом).

---

## Фаза 7: Локальная контейнерная E2E-верификация в Docker, фиксация артефактов и полная очистка диска

- [x] **Задача 7.1:** Созданы `.dockerignore`, `backend/Dockerfile` (`python:3.12-slim`) и `docker-compose.yml` с метками `com.phonefarm.managed=true`.
- [x] **Задача 7.2:** Стенд `docker compose -p phonefarm up -d --build` запущен и прошел сквозной E2E-тест сценария `google_account_registration` (`21/21` шагов, `79` `PFVF` кадров, `18` траекторий моторики).
- [x] **Задача 7.3 (Обязательная очистка Docker):** Выполнена полная очистка контейнеров, образов, сети, томов и build-кэша проекта, проверено через `docker system df` (`0` остаточных объектов `com.phonefarm.managed=true`).
- [x] **Задача 7.4:** Отчет испытаний и инструкция оператора сохранены в `./artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md`.
