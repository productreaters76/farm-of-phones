# Отчет о реализации и живых испытаниях Track 06.B (`Make Studio Stabilization, Extensible Condition Config, Canvas Reset, Step Inspector, AI Coach & High-FPS PFVF Stream`)

Дата испытаний: `2026-12-24`
Статус: **ЗАВЕРШЕНО НА 100% (`Completed & Verified Live on Google Pixel 10a — 67031JEA321773`)**
Связанные документы:
- `./conductor/tracks/track_06b_studio_stabilization_and_fast_stream_20261224/spec.md`
- `./conductor/tracks/track_06b_studio_stabilization_and_fast_stream_20261224/plan.md`
- `./artifacts/18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md`
- `./artifacts/20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md`

---

## 1. Сводка устранённых проблем и архитектурных доработок

| № | Проблема / Задача от пользователя | Найденная первопричина | Реализованное инженерное решение | Результат живой проверки на `Pixel 10a` |
| :-: | :--- | :--- | :--- | :--- |
| **1** | Ошибка `HTTP 409: На устройстве «67031JEA321773» уже выполняется сценарий` при повторном запуске + зелёные блоки Canvas не возвращаются в синее состояние «Начало» | После `F5` прогон в `paused` / `paused_operator` оставался в памяти сервера без карточки/кнопки `■ Стоп` в UI; после `completed` граф Canvas хранил `completedSteps` до следующего старта | `StartRunRequest.replace_paused = True` автоматически закрывает старый прогон на паузе и его инцидент; `App.tsx` восстанавливает активный/стоящий на паузе прогон при `F5` (`GET /api/runs`); через `~1.5 с` после `completed`/`stopped` все узлы Canvas автоматически сбрасываются из зелёного («Выполнено») в синий («Начало», `idle`) | **PASS:** Повторный запуск поверх `paused_operator` стартует без `409`; два подряд прогона `blueprint_account_auth` (`grok-4.7` ветка `active_session` -> `/logout` -> повторный вход через `Gboard /dev/uinput`) завершились `completed` со сбросом узлов Canvas |
| **2** | Экран смартфона в браузере обрезается слева и справа | Фиксированная ширина колонки `.make-phone-dock` (`294px`) была уже рамки `.phone-bezel` (`365px` при высоте `798px`), из-за чего `overflow: hidden` срезал края | Док расширен до `356px`, добавлен 2D-расчёт вписывания (`ResizeObserver` по ширине И высоте контейнера с точным соотношением `1080×2424`) и `data-aspect-ratio` | **PASS:** Проверено в реальном браузере (`Playwright` на `http://127.0.0.1:8765/`): рамка и `<canvas>` целиком вписаны в док без горизонтального среза |
| **3** | Сценарий `2. Сборка: Google + Ручная CAPTCHA (HITL)` открывал `recaptcha/api2/demo`, но не переходил корректно к паузе оператора | 1) Общий селектор `EditText` попадал в `com.android.chrome:id/url_bar`; 2) на официальном стенде Google поля `input-1..3` имеют `<input disabled>` (`enabled="false"`, read-only `Jane / Smith / stopallbots@gmail.com`); 3) `KEYCODE_BACK` при закрытой `Gboard` закрывал вкладку Chrome; 4) автоповорот `Pixel 10a` на столе переворачивал экран в Landscape | 1) Защита `ElementSelector` от `url_bar`; 2) учёт `enabled="false"` -> `editable=false` в `phonefarm-agent`, пропуск предзаполненных read-only полей и условный `hide_kbd` (плюс физический тап `/dev/uinput` по `input_method_nav_back` `⌄`, когда `Gboard` открыта); 3) фиксация портретной ориентации стенда (`user_rotation=0`) | **PASS:** Chrome остаётся на форме `recaptcha/api2/demo`, поля `input-1..3` проверены, сценарий чисто встаёт на `paused_operator` (`b1_google_captcha__pause_for_captcha`) для человека-оператора (автотест немедленно вызвал `/stop` без касания CAPTCHA) |
| **4** | Не работала функция «Инспектор шагов» | В русской локали Android триггер мультиоконного дампа искал только англ. `"WebView"`, возвращая пустую оболочку `compositor_view_holder` (`1080×2200`), а в карточке была только старая кнопка `+ В YAML` | Быстрый мультиоконный дамп `PfIme --daemon` (`<120 мс`, `188` DOM-узлов Chrome на любой локали), фильтр контейнеров `>72%` площади экрана, активный баннер режима и прямые кнопки **`+ Тап на Canvas`**, **`+ Ввод на Canvas`**, **`+ Условие на Canvas`** | **PASS:** Клик по экрану `Pixel 10a` в браузере мгновенно выделил DOM-элемент страницы и вывел кнопки прямой вставки блока в цепочку Make.com Canvas |
| **5** | Слабая передача кадров (`~1 FPS`) | Порождение `screencap -p` (`PNG ~970 мс`) на каждый кадр + жёсткий `time.Sleep(900 мс)` в цикле стриминга | Постоянный бортовой демон `PfIme --daemon` (`UiAutomation.takeScreenshot` -> `540×1212` `JPEG q=72` по `PFVF CodecJPEG=0x01`, `~45.9 КБ`), масштабирование `LocalPfvfOcrEngine` `2x` (`540×1212 -> 1080×2424`) и асинхронный `createImageBitmap` на фронтенде | **PASS:** Замер по WebSocket `ws://127.0.0.1:8765/ws/dashboard?device_id=67031JEA321773` — **`18.24 FPS`** (`55` кадров за `3.02 с`), в шапке браузера стабильно **`18–19 fps`** (рост скорости в **18 раз**) |
| **6** | Блок «🟠 Условие» пропускал дальше на отсутствующем тексте + мало типов условий + нужен `💡 Совет AI` и задел в Docs | При пресете `sequential_only` движок игнорировал `branch_on_element` даже у визуальных блоков Canvas; конфиг условия поддерживал только `text_contains` | Визуальные ветвления `blocks` (`DSL v1.4`) исполняются всегда + авто-включение `graph_fsm_enabled` при добавлении ветвлений и понятное объяснение пресетов; внедрён расширяемый конфиг условия (`6` типов + маршруты `Да`/`Нет` + `🤖 AI-помощь на условии`), советник `POST /api/ai/coach` (`💡 Совет AI` на `grok-4.7`) и база знаний `./artifacts/20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md` | **PASS:** На отсутствующем тексте `АБРАКАДАБРА_КОТОРОЙ_ТОЧНО_НЕТ_777888` блок «Условие» ушёл по ветке `branch_default -> __complete__` (второй блок не запустился); `💡 Совет AI` в браузере проанализировал кадр + DOM `Pixel 10a` через `grok-4.7` и выдал 4 точных совета |

---

## 2. Результаты автоматизированных тестов и статического анализа (`CI=true`)

Все контуры (`Shared Core` + `Track B Go Agent` + `Frontend Studio`) проверены в неинтерактивном режиме:
- **Backend (`pytest`):** `78 passed` (включая новый набор `./backend/tests/test_track06b_stabilization.py`).
- **Строгая типизация (`mypy --strict backend/src`):** `Success: no issues found in 36 source files`.
- **Линтер (`ruff check`):** `All checks passed!`.
- **Android Go Agent (`go -C device_agent_android test -count=1 ./...`):** `5/5` пакетов `ok` (`cmd/phonefarm-agent`, `internal/gboard`, `internal/pfdp`, `internal/uinput`, `internal/usbnet`).
- **Frontend (`vitest` + `tsc --noEmit && vite build`):** `4 passed` тест-файла (`13 passed` тестов, включая `./frontend/tests/Track06bFixes.test.tsx`), production-бандл собран без предупреждений.

---

## 3. Протокол живых испытаний на физическом `Google Pixel 10a` (`67031JEA321773`)

Параметры стенда:
- Устройство: `Google Pixel 10a` (`67031JEA321773`), `Android 17`, `KernelSU-Next+SUSFS`, заряд `80%`, ориентация закреплена в `Portrait 1080×2424`, интернет через проводной USB-туннель `eth9` (Wi-Fi выключен).
- Локальный сервер: `http://127.0.0.1:8765/` (`phonefarm-local-physical.service`), AI-контур `grok-4.7` (`apiai.cods.live/v1`, `AI Vision = ВКЛ`).

### 3.1. Замер скорости видеопотока `PFVF JPEG`
- Подписка на `ws://127.0.0.1:8765/ws/dashboard?device_id=67031JEA321773`: получено **`55` бинарных кадров `PFVF` (`codec=0x01 JPEG`) за `3.02 с` = `18.24 FPS`**, средний размер кадра `45.9 КБ`.
- В реальном окне браузера (`http://127.0.0.1:8765/`) индикатор статуса смартфона отображает: `Android 17 • 🔋80% • 18–19 fps`.

### 3.2. Повторный запуск `1. Сборка: Вход в аккаунт на сайте` и авто-замена паузы без `HTTP 409`
1. При висящем на устройстве `paused_operator` старт нового сценария с `replace_paused=true` автоматически перевёл старый прогон в `stopped` и запустил вход без ошибки `HTTP 409`.
2. Первый прогон выполнил физический посимвольный набор Email и пароля по клавишам `Gboard` через `/dev/uinput` (`status: completed`).
3. Немедленный повторный прогон при уже открытой активной сессии распознал вход через `grok-4.7` (`chosen_branch: "active_session"`), перешёл на `/logout`, повторно ввёл учётные данные и завершился `status: completed` (`error_message: null`).

### 3.3. Сценарий `2. Сборка: Google + Ручная CAPTCHA (Human-in-the-Loop)` (строго до границы HITL)
- Прогон `4ca57b8a-0e3a-4af0-9983-09fb065e0db9`:
  - открыл `https://www.google.com/recaptcha/api2/demo` в `com.android.chrome`;
  - дождался загрузки полей формы (`input-1`);
  - корректно распознал предзаполненные read-only поля демо-стенда (`input-1="Jane"`, `input-2="Smith"`, `input-3="stopallbots@gmail.com"`), не трогая `com.android.chrome:id/url_bar` и не закрывая вкладку Chrome;
  - перешёл в `status: "paused_operator"` на шаге `b1_google_captcha__pause_for_captcha` с сообщением оператору для ручного прохождения проверки;
  - в рамках автопроверки прогон немедленно остановлен через `POST /api/runs/{run_id}/stop` (`stopped`) без какого-либо взаимодействия с виджетом CAPTCHA.

### 3.4. Проверка блока `🟠 Условие`, `Инспектора шагов` и `💡 Совет AI`
- Сборка с блоком `condition_branch` на заведомо отсутствующий текст `АБРАКАДАБРА_КОТОРОЙ_ТОЧНО_НЕТ_777888` выбрала переход `branch_default -> __complete__` и гарантированно не запустила следующий блок.
- В браузере включён `Инспектор шагов`: клик по `<canvas>` смартфона вернул точный DOM-элемент страницы и кнопки `+ Тап на Canvas`, `+ Ввод на Canvas`, `+ Условие на Canvas`.
- Кнопка `💡 Совет AI` в верхней панели Canvas обратилась к `grok-4.7` с мультимодальным кадром `PFVF JPEG` и деревом элементов `Pixel 10a` и вывела в поповере 4 практические рекомендации по улучшению сценария.
