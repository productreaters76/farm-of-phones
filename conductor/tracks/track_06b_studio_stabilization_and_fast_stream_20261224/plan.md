# Пошаговый TDD-план Трека 06.B (`Make Studio Stabilization, Extensible Condition Config, Canvas Reset, Step Inspector, AI Coach & High-FPS PFVF Stream`): `track_06b_studio_stabilization_and_fast_stream_20261224`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (`Completed on real hardware — 2026-12-24`)**
Отчет испытаний: `../../../artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md`
База знаний (Docs): `../../../artifacts/20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md`

---

## Фаза 1: Стабилизация запусков (`replace_paused`), расширяемый конфиг блока «🟠 Условие», защита от `url_bar` и `AI Scenario Coach` на Бэкенде (TDD, `Shared Core`)
- [x] **1.1 (Red):** Написать unit- и API-тесты в `./backend/tests/test_track06b_stabilization.py`:
  - блок `condition_branch` с заведомо отсутствующим на экране текстом гарантированно переходит по ветке **«Нет» (`__complete__`)** и **НЕ** запускает следующий блок сценария (даже если был включен `sequential_only` для `v1.4` сборки с `blocks`);
  - расширяемый конфиг `condition_branch` корректно компилирует и исполняет `text_contains`, `text_not_contains`, `resource_id_exists`, `package_is`, `ocr_text_contains` и `ai_context_check` (включая `ai_assist` с фолбэком на детерминированную проверку);
  - `RunManager.start_run(..., replace_paused=True)` при наличии зависшего в `paused_operator` / `paused` прошлого запуска на том же `device_id` атомарно завершает старый запуск (`status="stopped"`, закрывает активный инцидент) и стартует новый запуск без ошибки `HTTP 409`;
  - защита веб-селекторов ввода от ложного попадания в системную адресную строку браузера `com.android.chrome:id/url_bar` + корректная обработка read-only `<input disabled>` полей демо-формы Google без выхода из Chrome;
  - развилка `check_active_session` в `automationexercise` распознает редирект с `/login` на главную страницу (`id=slider` / `CATEGORY`) при активной сессии;
  - `POST /api/ai/coach` возвращает практические советы по сценарию и последнему прогону (как через AI-клиент, так и детерминированный эвристический фолбэк без AI, с жестким запретом советов по обходу CAPTCHA/2FA);
  - `LocalPfvfOcrEngine` корректно масштабирует координаты OCR при получении уменьшенного `PFVF CodecJPEG` (`540x1212` при логическом экране `1080x2424`).
- [x] **1.2 (Green):**
  - Обновить `./backend/src/phonefarm/domain/scenario.py`, `./backend/src/phonefarm/domain/service_blocks.py`, `./backend/src/phonefarm/engine/runner.py`, `./backend/src/phonefarm/vision/ocr.py`, `./backend/src/phonefarm/ai/advisor.py` и `./backend/src/phonefarm/api/app.py`.
  - Обновить `./services/google_recaptcha_demo.yaml`, `./scenarios/02_blueprint_google_and_captcha_hitl.yaml` и `./scenarios/01_blueprint_account_auth.yaml`.
  - Прогнать `PYTHONPATH=. CI=true uv run --project backend pytest -c backend/pyproject.toml backend/tests` (`78 passed`), `mypy --strict` (`0 issues`), `ruff` (`OK`).

---

## Фаза 2: Высокоскоростной поток кадров `PFVF JPEG` (`12–20+ FPS`), быстрый мультиоконный дамп и переключение `Gboard` в `URI/Email` полях (TDD, `Track B`)
- [x] **2.1 (Red):** Написать Go-тесты в `./device_agent_android/internal/gboard/gboard_test.go` и `./device_agent_android/cmd/phonefarm-agent/main_test.go`:
  - `needsMultiWindowFallback` возвращает `true` для `com.android.chrome` / WebView-экранов без DOM-дерева на любом языке системы (включая русский интерфейс Android);
  - `BiometricTyper` корректно переключает язык `ru -> en`, когда на нижнем ряду `Gboard` скрыта клавиша `RoleNextLanguage` (`🌐` заменена на `/` или `@` в `URI/Email` полях), не совершая 3 ложных нажатий по `/`;
  - парсинг бинарного протокола постоянного демона `PfIme --daemon` (`[4-byte BE length][payload]`, команды `F` = JPEG-кадр и `D` = мультиоконный XML-дамп) и кодирование `PFVF CodecJPEG`.
- [x] **2.2 (Green):**
  - Обновить `./device_agent_android/scripts/build_pf_ime_dex.py` и пересобрать `./device_agent_android/cmd/phonefarm-agent/pf_ime.dex` с поддержкой `PfIme --daemon <dumpPath>` (`UiAutomation.takeScreenshot` -> `Bitmap.copy(ARGB_8888)` -> `createScaledBitmap(w/2, h/2)` -> `compress(JPEG, 72)` + мгновенный `dumpWindowsToFile`) и сохранением одиночного CLI-режима.
  - Обновить `./device_agent_android/internal/gboard/layout.go`, `./device_agent_android/internal/gboard/android_device.go`, `./device_agent_android/internal/gboard/typer.go` и `./device_agent_android/cmd/phonefarm-agent/main.go` (убрать задержку `900 мс`, включить поток `PFVF JPEG` `18+ FPS`, закрепить портретную ориентацию стенда и безопасное скрытие `Gboard` через `/dev/uinput` по `input_method_nav_back`).
  - Прогнать `CI=true go test ./...` в `./device_agent_android` (`5/5 ok`).

---

## Фаза 3: Устранение обрезки смартфона, возврат блоков Canvas «Выполнено (зелёный) -> Начало (синий)», живой «Инспектор шагов -> Canvas», расширяемое «Условие» и `Совет AI` во Фронтенде (TDD, `Shared Core`)
- [x] **3.1 (Red):** Написать Vitest-тесты в `./frontend/tests/Track06bFixes.test.tsx`:
  - при старте `App` с висящим в `GET /api/runs` прогоном `paused_operator` дашборд восстанавливает `activeRun`, карточку паузы оператора и кнопку `■ Стоп`;
  - после завершения сценария (`status: "completed"`) узлы на Canvas автоматически сбрасываются из состояния **«Выполнено» (зелёный)** обратно в состояние **«Начало» (синий)**;
  - режим «Инспектор шагов» показывает баннер-подсказку, отсеивает полноэкранные контейнеры (`compositor_view_holder`) и по кнопке `+ Тап на Canvas` добавляет модуль прямо в цепочку Make.com Canvas;
  - инспектор модуля `🟠 Условие` на Canvas содержит расширяемый конфиг (`Тип условия`, значение, маршруты `Да` и `Нет`, переключатель `🤖 AI-помощь на условии`) и кнопка `💡 Совет AI` выводит рекомендации по сценарию;
  - экран смартфона `<canvas>` рендерится с точным соотношением сторон устройства без горизонтальной обрезки.
- [x] **3.2 (Green):**
  - Обновить `./frontend/src/types/protocol.ts`, `./frontend/src/api/client.ts`, `./frontend/src/styles.css`, `./frontend/src/components/DeviceScreenCanvas.tsx`, `./frontend/src/components/AiModulesPanel.tsx`, `./frontend/src/components/ScenarioFlowCanvas.tsx` и `./frontend/src/App.tsx`.
  - Прогнать `CI=true npm --prefix frontend test` (`13 passed`) и `npm --prefix frontend run build` (`OK`).

---

## Фаза 4: Пересборка, развертывание на `Pixel 10a` (`http://127.0.0.1:8765/`), живая проверка всех пунктов и Docs-база знаний
- [x] **4.1:** Пересобрать `arm64` бинарник `phonefarm-agent`, обновить агент на подключенном `Google Pixel 10a` (`67031JEA321773`), перезапустить локальный сервис `http://127.0.0.1:8765/` в режиме `Гибридный (Графовый FSM + AI-супервизор)`.
- [x] **4.2:** Проверить вживую на `Pixel 10a` все пункты:
  1) повторный запуск «Вход в аккаунт» без ошибки `409` и авто-сброс зеленых блоков Canvas к синему состоянию «Начало» после завершения;
  2) отсутствие обрезки экрана смартфона слева/справа в браузере;
  3) проверка полей формы на `google.com/recaptcha/api2/demo` и чистая передача управления человеку (`paused_operator`, строго без взаимодействия с виджетом CAPTCHA);
  4) клик «Инспектором шагов» и кнопки добавления модуля на Make.com Canvas;
  5) реальный замер FPS видеопотока `PFVF JPEG` (**`18.24 FPS`** по WebSocket / **`18–19 fps`** в браузере вместо `1 FPS`);
  6) срабатывание ветки «Нет -> Завершение» в блоке «🟠 Условие» на отсутствующем тексте + живая проверка `💡 Совет AI` (`grok-4.7`).
- [x] **4.3:** Зафиксировать отчет испытаний `./artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md`, документ идей/дорожной карты `./artifacts/20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md`, обновить `./conductor/tracks.md` и `./AGENTS.md`.
