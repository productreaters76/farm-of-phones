# Пошаговый TDD-план Трека 04 (`Scenario DSL v1.3` + `.apk` + Русский `UTF-8` + USB-Интернет): `track_04_scenario_engine_v13_and_app_lifecycle_20261221`

Связанная спецификация: `./spec.md`
Отчет испытаний: `../../../artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md`
Статус: **ЗАВЕРШЕН НА 100% (Completed on real Google Pixel 10a — 2026-12-22)**

---

## Фаза 1: Расширение Общего Ядра до `Scenario DSL v1.3` (`ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press`) (TDD)
- [x] **1.1 (Red):** Написать модульные тесты парсера `Scenario DSL v1.3`, синтезатора `synthesize_long_press`, комбинированных селекторов `ElementSelector` (`direct + any_of`) и `ScenarioRunner` в `./backend/tests/test_scenario_dsl_v13.py`:
  - парсинг и шаблонизация `{{var}}` для `ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press`;
  - биометрический профиль `synthesize_long_press` (`gesture_kind == "long_press"`, длительность `duration_ms`, ненулевой микротремор, отрыв `pressure == 0.0`);
  - логика `scroll_to_element`: `0` свайпов если элемент сразу виден, серия свайпов до появления элемента, `tap_when_found=True`, и корректная ошибка/эскалация при превышении `max_swipes`;
  - логика `ensure_app` (пропуск установки если пакет уже есть; вызов установки `.apk` из `./apps/` если пакета нет) и `stop_app`.
- [x] **1.2 (Green):** Реализовать модели `Scenario DSL v1.3` в `domain/scenario.py`, команды `command.app.stop` / `command.app.check_installed` в `domain/pfdp.py`, `synthesize_long_press` в `motorics/synthesizer.py`, методы `stop_app` / `check_app_installed` / `install_apk` в `dal/` + `simulator/` и исполнение всех 4 шагов в `engine/runner.py`.
- [x] **1.3 (Verify):** Прогнать `CI=true uv run --project backend pytest` и убедиться в 100% прохождении всех старых и новых тестов ядра (`60 passed`).

## Фаза 2: Каталог `./apps/` и установка `.apk` из Веб-дашборда (TDD)
- [x] **2.1 (Red):** Добавить API-тесты `GET /api/apps`, `POST /api/apps/upload` (включая защиту от path traversal и проверку ZIP-заголовка APK) и `POST /api/devices/{id}/apps/install`, а также Vitest-тест UI-компонента управления `.apk` и новых шагов в Инспекторе сценария.
- [x] **2.2 (Green):** Реализовать REST-эндпоинты в `api/app.py`, обновить `frontend/src/` (`ApkManagerPanel.tsx` + подписи шагов `ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press` в Инспекторе) и пересобрать `frontend/dist`.

## Фаза 3: Бортовой агент `Pixel 10a` — Кириллица (`UTF-8`), спецсимволы, `stop_app`, `.apk` и USB-Интернет без Wi-Fi (TDD)
- [x] **3.1 (Red):** Написать Go-тесты в `./device_agent_android/cmd/phonefarm-agent/main_test.go` и `./device_agent_android/internal/usbnet/bridge_test.go` на классификацию строк ввода (чистый ASCII vs спецсимволы паролей `!@#$%^&*?%` vs русский `UTF-8` текст), резолвинг `MAIN/LAUNCHER` активити без `monkey` и DHCPv4-ответы `eth9`, плюс Python-тесты в `./backend/tests/physical/` на установку `.apk` (`adb install -r -g`) и локальный USB-туннель `UsbNetworkRelay`.
- [x] **3.2 (Green):**
  - Обновить `./device_agent_android/cmd/phonefarm-agent/main.go` (поддержка `command.app.stop`, `command.app.check_installed`, запуск пакетов через `cmd package resolve-activity` без `monkey`, нативный ввод кириллицы `UTF-8` и любых спецсимволов через встроенный `pf_clip.dex` + `KEYCODE_PASTE` без сторонних IME-клавиатур и виртуальный Ethernet-мост `eth9` `TRANSPORT_ETHERNET`) и скомпилировать статический `linux/arm64` бинарник.
  - Реализовать установку `.apk` и USB-релей интернета без включения Wi-Fi в `./backend/src/phonefarm/dal/physical/` и `./scripts/run_physical.py`.

## Фаза 4: Боевые испытания на живом подключенном `Google Pixel 10a` (`67031JEA321773`)
- [x] **4.1:** Обновить бортовой демон `/data/adb/phonefarm/phonefarm-agent` и автозапуск `/data/adb/service.d/99-phonefarm-agent.sh` на подключенном `Pixel 10a` (`67031JEA321773`).
- [x] **4.2:** Прогнать на живом `Pixel 10a` все 3 целевых боевых сценария `Scenario DSL v1.3`:
  - `scenarios/physical_pixel_apk_and_russian_notes.yaml` (`10/10 completed`: живая автоустановка `fossify-notes.apk` через `ensure_app`, сброс `stop_app`, русский `UTF-8` текст со спецсимволами, `human_long_press` `750 мс` и `scroll_to_element` до `About phone` -> `Pixel 10a`);
  - `scenarios/physical_pixel_chrome_automationexercise_login.yaml` (`11/11 completed`: живой вход в аккаунт на `https://automationexercise.com/login` в мобильном `Chrome` по USB-интернету `eth9` при выключенном Wi-Fi);
  - `scenarios/physical_pixel_chrome_google_russian_search.yaml` (`6/6 completed`: живой русский поиск на `https://www.google.com/?hl=ru` в мобильном `Chrome` по USB-интернету `eth9` без единой капчи + свайп Безье; `verify_stealth_phone.py` подтверждает `10/10 PASS`).
- [x] **4.3:** Зафиксировать результаты в отчете `./artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md` и обновить `./conductor/tracks.md`.
