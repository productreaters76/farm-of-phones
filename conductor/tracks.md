# Реестр треков разработки (Conductor Tracks) — PhoneFarm

Архитектурный стандарт проекта: **Единое переносимое Общее Ядро (`Shared Core`) + Два непересекающихся контура исполнения (`Направление А: Без телефона` и `Направление Б: С телефоном`)** с поддержкой развертывания на любых Linux-машинах, выделенном стенде `Ubuntu 24.04/26.04 LTS` / `Arch Linux` и удаленных серверах.
Ключевые архитектурные документы и отчеты:
- [08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md](../artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md)
- [09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md](../artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md)
- [10_DUAL_TRACK_VERIFICATION_REPORT.md](../artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md)
- [11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md](../artifacts/11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md)
- [12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md](../artifacts/12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md)
- [13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md](../artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md)
- [14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md](../artifacts/14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md)
- [15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md](../artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md)
- [16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md](../artifacts/16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md)
- [17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md](../artifacts/17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md)
- [18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md](../artifacts/18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md)
- [19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md](../artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md)
- [20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md](../artifacts/20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md)
- [23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md](../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md)


---

## Приоритеты P1–P3

### P1. Развернуть PhoneFarm на Ubuntu стенде для офиса — ЗАВЕРШЕНО (`2026-12-25`)

- **Принято на боевом железе (`10.10.31.244`, `Ubuntu 26.04.1 LTS`).** Развёрнут автономный контур 24/7 (`~/phonefarm`, пользовательская служба `phonefarm-stand.service` + сторожевой `cron` `ensure_stand_alive.sh`, `sleep.target`/`suspend.target` замаскированы), включён вход в Веб-дашборд `http://10.10.31.244:8765` по паролю для сотрудников офиса (`HTTP 401` и `WS 1008` для гостей).
- **Перенос и приёмка `Google Pixel 10a` (`67031JEA321773`).** Телефон переключён по USB в стенд Ubuntu и мгновенно подхвачен вотчдогом без запросов на экране (`connected_devices: 1`, `PFVF` **`18.21–18.44 FPS`**, проводной интернет `eth9` `IS_VALIDATED` при `wifi_on=0`). Пройдены 2 боевых контрольных сценария (`04_blueprint_apk_notes_and_settings.yaml` — `32.27 с`, `2/2 verified`; `01_blueprint_account_auth.yaml` — `48.92 с`, `1/1 verified` с `grok-4.7`) и подтверждено автовосстановление при аппаратном сбросе/переподключении USB (`svc usb resetUsbGadget`, `Bus 001 Device 005 -> 006`, самовосстановление за **`4.67 с`**). [Отчёт приёмки P1](../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md) · [План Track 08](./tracks/track_08_office_lan_auth_and_ubuntu_stand_20261225/plan.md)

### P2. Пройти демо reCAPTCHA с оператором — в работе

- **Готово.** На Pixel 10a подтверждены открытие демо, пропуск недоступных полей и пауза `paused_operator`. Текущая сборка содержит шаги возобновления, отправки формы и проверки `Verification Success`. В живом прогоне Track 06.B проверку завершили на паузе. [Отчёт прогона](../artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md) · [Сценарий](../scenarios/02_blueprint_google_and_captcha_hitl.yaml)
- **Приёмка.** Оператор проходит виджет вручную и возобновляет сценарий. Сценарий отправляет форму и фиксирует подтверждение сервиса. Теперь проверку можно провести прямо через офисный Веб-дашборд `http://10.10.31.244:8765`.
- **Повторный запуск.** Повторное использование штатной сессии проверяется отдельно на тестовом аккаунте сервиса с авторизацией. Если сервис снова запрашивает проверку, управление передаётся оператору.

### P3. Усилить AI в исполнении сценариев — в работе

- **Анализ кадров и решения.** В живых прогонах подтверждены анализ кадра PFVF и дерева UI, советник и выбор ветки из переходов сценария. Для шагов с AI предусмотрена резервная ветка при недоступности модели. [Отчёт Track 03](../artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md) · [Отчёт Track 06.B](../artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md)
- **Помощь при CAPTCHA.** Детекция активного виджета и передача управления оператору покрыты локальными проверками. Сквозная приёмка с человеком входит в P2. [Тесты Track 07](../backend/tests/test_track07_json_blocks_3tier_and_correctness.py)
- **Саморемонт и мониторинг.** Есть журнал инцидентов и решений, ограниченные попытки восстановления и лимит переходов графа. Внедрён контур `Domain Guard САР` (детекция ухода `id=url_bar` на рекламные домены и `gclid=` / `doubleclick` с мгновенным возвратом `back` / `login_url`), повторная сверка `bounds` после паузы Фиттса против CLS и подсказка возврата `navigate_back_and_retry` в промпте AI-супервизора ([Track 07.C](./tracks/track_07c_domain_guard_cls_and_ad_hijack_20261227/plan.md)). В работе остаются живое восстановление с подтверждённым результатом, сохранение проверенного патча и проактивное обнаружение зависаний и повторяющихся сбоев. [Отчёт Track 07](../artifacts/22_MODULAR_JSON_BLOCKS_3TIER_AI_AND_CORRECTNESS_REPORT.md)
- **Изменение подхода.** Линейные шаги перешли в граф сценария с проверками результата. Штатные шаги выполняет алгоритм. AI анализирует экран, выбирает разрешённый переход или предлагает ограниченное восстановление. Оператор разбирает случаи, требующие человека. Статус `completed` фиксирует завершение прогона, результат проверок отражается в `verification_report`.

---

## Блок 0. Единое Общее Ядро (`Shared Core` — 100% одинаковые шаги для обоих направлений и любых серверов)

### [x] Track 01: `mvp_core_dashboard_sim_20261219` — Базовое ядро MVP, Протокол `PFDP/1.0`, Синтезатор моторики и Веб-дашборд
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/mvp_core_dashboard_sim_20261219/spec.md) | [plan.md](./tracks/mvp_core_dashboard_sim_20261219/plan.md)
- **Отчет испытаний:** [07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md](../artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md)

### [x] Track 02: `track_02_shared_core_lockin_20261220` — Закрепление Общих Шагов Ядра под реальную ОС Android и мультисерверное развертывание (`Shared Core v1.1`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_02_shared_core_lockin_20261220/spec.md) | [plan.md](./tracks/track_02_shared_core_lockin_20261220/plan.md)
- **Итог:** Закреплены `.env`-переносимость (`CoreSettings`), токен-авторизация удаленных стендов `PHONEFARM_AGENT_TOKEN`, скрипт `scripts/preflight_host_check.py`, локальный модуль зрения `vision/ocr.py`, `Scenario DSL v1.1` (`optional`, `any_of`, `ocr_text`, `press_key`), декодер `WebCodecs H.264` и визуальный Инспектор шагов в Веб-дашборде.

### [x] Track 02.B: `track_02b_operator_hitl_and_keyboard_ux_20261220` — Прямой ввод с клавиатуры ПК по экрану смартфона, сбор нештатных ситуаций (`IncidentStore`) и контур эскалации `AI-оператор -> Человек-оператор` (`Shared Core v1.2`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_02b_operator_hitl_and_keyboard_ux_20261220/spec.md) | [plan.md](./tracks/track_02b_operator_hitl_and_keyboard_ux_20261220/plan.md)
- **Отчет испытаний:** [12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md](../artifacts/12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md)
- **Итог:** Реализованы прямой набор символов, `Backspace`, `Enter` и `Ctrl+V` с клавиатуры ПК прямо на `<canvas>`, верхняя панель ручного ввода над экраном телефона, клавиша `"backspace"` в `PFDP/1.0`, сборщик нештатных экранов `IncidentStore` (`GET /api/incidents` + JSONL), подключаемый интерфейс `IncidentAdvisor` (с жесткой защитой: любые экраны безопасности/капчи/2FA эскалируются исключительно человеку) и карточка оператора с решениями `Повторить шаг`, `Пропустить шаг` и `Завершить на ошибку`.

### [x] Track 03: `track_03_hybrid_fsm_ai_supervisor_20261220` — Модульный гибридный движок «Графовый конечный автомат (`Scenario DSL v1.2`) + AI-супервизор (`apiai.cods.live`)» с авто-фолбэком на последовательный сценарий (`Shared Core v1.3`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_03_hybrid_fsm_ai_supervisor_20261220/spec.md) | [plan.md](./tracks/track_03_hybrid_fsm_ai_supervisor_20261220/plan.md)
- **Отчет испытаний:** [13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md](../artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md)
- **Итог:** Реализованы 5 независимых включаемых/выключаемых модулей (`RuntimeModuleController` + Circuit Breaker лимитов `429/402` и недоступности шлюза), графовый `Scenario DSL v1.2` (`branch_on_element`, `ai_branch`, `next_step_id`, `branch_only`), универсальный клиент AI-шлюза (`Responses` + `Chat Completions` + `PFVF` Vision), интеллектуальный `AiSupervisorAdvisor` (саморемонт через `HumanMotoricsSynthesizer` с полным запретом вмешательства на экранах CAPTCHA/2FA), панель управления модулями `AiModulesPanel.tsx` в Веб-дашборде и боевой двухрежимный сценарий `live_web_hybrid_ai_login_and_check.yaml`, проверенный вживую с `grok-4.7` (`apiai.cods.live`) и в простом последовательном режиме.

### [x] Track 04: `track_04_scenario_engine_v13_and_app_lifecycle_20261221` — `Scenario DSL v1.3` (`ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press`), загрузка `.apk` из Дашборда, нативный ввод кириллицы (`UTF-8`) + спецсимволов, USB-интернет без Wi-Fi и боевой тест на `Pixel 10a`
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-22)`
- **Спецификация и план:** [spec.md](./tracks/track_04_scenario_engine_v13_and_app_lifecycle_20261221/spec.md) | [plan.md](./tracks/track_04_scenario_engine_v13_and_app_lifecycle_20261221/plan.md)
- **Отчет испытаний:** [15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md](../artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md)
- **Итог:** Реализованы `Scenario DSL v1.3` (`ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press`), каталог `./apps/` + панель `ApkManagerPanel.tsx` в Веб-дашборде, прозрачный проводной USB-интернет `eth9` (`TRANSPORT_ETHERNET` -> `adb reverse tcp:10808` -> `UsbNetworkRelay` при полностью выключенном Wi-Fi и `0` утечек `BSSID`) и боевые сценарии на живом `Google Pixel 10a` (`67031JEA321773`).

### [x] Track 04.B: `track_04b_gboard_uinput_key_tapping_20261223` — Реальный физический набор текста пальцем (`/dev/uinput`) по кнопкам `Gboard` (`EN` + `RU` + цифры + спецсимволы + `Enter`/`Backspace`) с живой визуализацией касаний
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-23)`
- **Спецификация и план:** [spec.md](./tracks/track_04b_gboard_uinput_key_tapping_20261223/spec.md) | [plan.md](./tracks/track_04b_gboard_uinput_key_tapping_20261223/plan.md)
- **Отчет испытаний:** [16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md](../artifacts/16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md)
- **Итог:** Полностью исключены системный `input text` и буфер обмена (`KEYCODE_PASTE`). Весь набор текста (`EN`, `RU`, `Shift`, `?123`, `=\<`, `🌐`, `Space`, `Enter`, `Backspace` и long-press `№`/`ъ`/`ё`) переведен на 100% реальные биометрические касания `/dev/uinput` по кнопкам открытой `Gboard` (`pf_ime.dex` + `show_touches=0` + всплывающие кнопки `Gboard` + красные точки касаний `event.input.touch_feedback` на `<canvas>` Веб-дашборда). Подтверждено ядерной трассой `getevent /dev/input/event4` и боевыми прогонами на `Google Pixel 10a` (`12/12` авторизация `automationexercise.com`, `10/10` `Fossify Notes`, `6/6` поиск `google.com`).

### [x] Track 05: `track_05_scratch_service_builder_and_flow_canvas_20261223` — Визуальный Scratch-конструктор «Действия + Сервисы» (`Scenario DSL v1.4`) и Интерактивный Canvas всех ветвлений и решений AI
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-23)`
- **Спецификация и план:** [spec.md](./tracks/track_05_scratch_service_builder_and_flow_canvas_20261223/spec.md) | [plan.md](./tracks/track_05_scratch_service_builder_and_flow_canvas_20261223/plan.md)
- **Отчет испытаний:** [17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md](../artifacts/17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md)
- **Итог:** Устранено размножение дублирующихся плоских YAML-сценариев: внедрен реестр сервисов `./services/*.yaml` (`automationexercise.com`, `Google Аккаунт`, `Google Поиск`, `Google CAPTCHA`, `Fossify Notes`, `Android Настройки`), Scratch-компилятор цепочек сервисных и управляющих блоков в граф `Scenario DSL v1.4`, живая телеметрия `run.step.transition` + `run.ai.decision`, интерактивный High-DPI `<canvas>` графа всех развилок и решений `grok-4.7` (`ScenarioFlowCanvas.tsx` + `ScratchScenarioBuilder.tsx`) и подтверждены боевые прогоны на `Google Pixel 10a` (включая повторный вход при активной сессии и мультисервисные сборки).

### [x] Track 06: `track_06_make_style_canvas_studio_and_ai_generator_20261223` — Единая студия сценариев в стиле `Make.com` (`100vh` без скролла, `Drag & Drop` узлов, обход пересечений линий, инкапсулированные поля каждого блока, Popup `⚙️ Настройки`, живой `Автофокус` и AI-генератор сценариев на `Grok 4.7`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-24)`
- **Спецификация и план:** [spec.md](./tracks/track_06_make_style_canvas_studio_and_ai_generator_20261223/spec.md) | [plan.md](./tracks/track_06_make_style_canvas_studio_and_ai_generator_20261223/plan.md)
- **Отчет испытаний:** [18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md](../artifacts/18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md)
- **Итог:** Весь интерфейс переведен на нескроллируемую `100vh` студию в стиле `Make.com` (`MakeLeftSidebar` + компактный док смартфона без `browser-url-bar` + полноэкранный `ScenarioFlowCanvas`). Внедрены горизонтальный поток `Слева → Направо`, `Obstacle-Avoiding Bezier Routing` (линия `Шаг 4 -> Шаг 8` огибает `Шаг 5`), ручной `Drag & Drop` узлов, изоляция параметров каждого блока (`{{block_id__param}}`) во внутреннем поповере Canvas, модальное окно `⚙️ Настройки`, надежный живой `Автофокус` и генерация мульти-блочных сценариев по промпту/пресетам через `grok-4.7` (проверено вживую на `Google Pixel 10a`, `16/16 COMPLETED`).

### [x] Track 06.B: `track_06b_studio_stabilization_and_fast_stream_20261224` — Стабилизация Make Studio (авто-замена пауз без `HTTP 409`, авто-сброс узлов Canvas к «Началу», устранение обрезки экрана смартфона, поток `PFVF JPEG 18+ FPS`, связка `Инспектор шагов -> Canvas`, расширяемый конфиг `🟠 Условие` и `💡 Совет AI` на `Grok 4.7`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-24)`
- **Спецификация и план:** [spec.md](./tracks/track_06b_studio_stabilization_and_fast_stream_20261224/spec.md) | [plan.md](./tracks/track_06b_studio_stabilization_and_fast_stream_20261224/plan.md)
- **Отчет испытаний и Docs:** [19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md](../artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md) | [20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md](../artifacts/20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md)
- **Итог:** Устранены все 6 замечаний живой эксплуатации и добавлены утвержденные улучшения: `replace_paused=True` и восстановление активных пауз после `F5` без ошибки `409`, авто-возврат завершённых зелёных блоков Canvas к синему состоянию «Начало», 2D-вписывание экрана телефона без горизонтальной обрезки, постоянный бортовой демон `PfIme --daemon` с ростом видеопотока с `1 FPS` до **`18.24 FPS`** (`PFVF JPEG 540×1212`), прямая вставка модулей на Canvas из «Инспектора шагов», защита от `url_bar` и read-only полей на `google.com/recaptcha/api2/demo` с чистой передачей управления человеку (`paused_operator`), расширяемый конфиг блока `🟠 Условие` (`6` типов проверок + `AI-помощь`) и мультимодальный `💡 Совет AI` (`POST /api/ai/coach` на `grok-4.7`).

### [~] Track 07 — Модульные JSON-блоки, обратная связь, база сущностей и проверка корректности
- **Статус:** в работе. Локальные проверки пройдены, результат живой цепочки — `partial`.
- **План:** [plan.md](./tracks/track_07_modular_json_blocks_3tier_ai_and_correctness_20261224/plan.md)
- **Отчёт:** [22_MODULAR_JSON_BLOCKS_3TIER_AI_AND_CORRECTNESS_REPORT.md](../artifacts/22_MODULAR_JSON_BLOCKS_3TIER_AI_AND_CORRECTNESS_REPORT.md)

### [x] Track 07.C: `track_07c_domain_guard_cls_and_ad_hijack_20261227` — Защита домена в САР (`Domain Guard`), повторная сверка координат после паузы Фиттса (против CLS рекламы) и подсказка возврата `navigate_back_and_retry` в промпт AI-супервизора
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-27)`
- **Спецификация и план:** [spec.md](./tracks/track_07c_domain_guard_cls_and_ad_hijack_20261227/spec.md) | [plan.md](./tracks/track_07c_domain_guard_cls_and_ad_hijack_20261227/plan.md)
- **Итог:** Реализованы детерминированный датчик `Domain Guard` по `com.android.chrome:id/url_bar` (фиксация ухода с `service_domain` на посторонний сайт или URL с `gclid=` / `doubleclick` / `googlesyndication`, немедленный возврат `back` с резервным переходом на `login_url` и повтором шага), повторное чтение `bounds` целевого элемента непосредственно после паузы Фиттса (`fitts_ms`) в `_perform_motorized_tap` и `HumanTypeStep` для компенсации рекламного CLS, а также правило `DOMAIN GUARD RULE` и действие `"navigate_back_and_retry"` в `AiSupervisorAdvisor` (`6/6` новых TDD-тестов, всего `93/93 PASS`).

### [x] Track 08: `track_08_office_lan_auth_and_ubuntu_stand_20261225` — Парольный вход для офиса в Веб-дашборд (`HMAC-SHA256`) + боевой выкат автономного стенда 24/7 на Ubuntu (`10.10.31.244`) и перенос `Google Pixel 10a`
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-25)`
- **Спецификация и план:** [spec.md](./tracks/track_08_office_lan_auth_and_ubuntu_stand_20261225/spec.md) | [plan.md](./tracks/track_08_office_lan_auth_and_ubuntu_stand_20261225/plan.md)
- **Отчет испытаний:** [23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md](../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md)
- **Итог:** Реализована парольная авторизация сотрудников офиса (`PHONEFARM_DASHBOARD_PASSWORD`, `HttpOnly` сессия `pf_session`, `HTTP 401` на `/api/*` и `WS 1008` на `/ws/dashboard` для гостей), развёрнут автономный стенд 24/7 на `Ubuntu 26.04.1 LTS` (`um1@10.10.31.244`), перенесён `Google Pixel 10a` (`67031JEA321773`) с мгновенным автоподхватом, проводным интернетом `eth9`, живым потоком `18.21–18.44 FPS`, двумя контрольными сценариями и автовосстановлением USB за `4.67 с`.

---

## Два непересекающихся направления исполнения (ниже границы `DAL / PFDP/1.0`)

### [x] Направление А («БЕЗ ТЕЛЕФОНА»): `track_a_phone_free_android_20261220` — Переносимый автономный виртуальный Android на ПК/сервере
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_a_phone_free_android_20261220/spec.md) | [plan.md](./tracks/track_a_phone_free_android_20261220/plan.md)
- **Изолированная зона кода (0% пересечений с Б):** `./backend/src/phonefarm/dal/virtual/`, `./runtimes/phone_free/`, `./docker-compose.phone-free.yml`, `./backend/tests/virtual/`.
- **Итог:** Реализованы и проверены `HostVirtualizationProbe` (`/dev/kvm`, `/dev/dri`, `binderfs`), `VirtualProfile` (`Pixel 10 / 7`), `VirtualDeviceManager`, `VirtualAndroidDriver` с пакетной доставкой кривых Безье и изолированный стенд `-p phonefarm-virtual`.

### [x] Направление А.2 («БЕЗ ТЕЛЕФОНА» + Живой Web): `track_a2_live_mobile_browser_20261220` — Реальный мобильный браузер (`Chromium CDP`) внутри виртуального смартфона по `PFDP/1.0` + живые веб-сценарии
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_a2_live_mobile_browser_20261220/spec.md) | [plan.md](./tracks/track_a2_live_mobile_browser_20261220/plan.md)
- **Отчет испытаний:** [11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md](../artifacts/11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md)
- **Итог:** Встроен живой мобильный браузер `ChromiumCdpMobileBrowser` (`360×800 @ 3x DPR = 1080×2400`) по `PFDP/1.0` + `PFVF JPEG`, адресная строка URL и панель ручного ввода текста/2FA в Веб-дашборде, а также боевые веб-сценарии регистрации и входа.

### [x] Направление Б («С ТЕЛЕФОНОМ»): `track_b_physical_phone_root_20261220` — Физический смартфон (`Google Pixel 10a`) со скрытым Root и ядерным агентом `/dev/uinput`
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-21)`
- **Спецификация и план:** [spec.md](./tracks/track_b_physical_phone_root_20261220/spec.md) | [plan.md](./tracks/track_b_physical_phone_root_20261220/plan.md)
- **Отчет испытаний:** [14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md](../artifacts/14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md)
- **Изолированная зона кода (0% пересечений с А):** `./device_agent_android/`, `./firmware/`, `./backend/src/phonefarm/dal/physical/`, `./backend/tests/physical/`, `./scripts/run_physical.py`.
- **Итог Фаз 1–4:** Физический `Google Pixel 10a` (`67031JEA321773`, `NAU Unlocked`) прошит на `Stock Android 17 (CP3A.261005.005) + KernelSU-Next v3.4.2 + SUSFS v2.3.0 + Zygisk Next + Play Integrity Fork + Tricky Store` с аппаратным лимитом заряда `80%`, прошел автодиагностику `verify_stealth_phone.py` (**`10/10 PASS`**), развернут бортовой демон `/data/adb/phonefarm/phonefarm-agent` (`/dev/uinput` + `uiautomator` + живой поток `PFVF PNG` `1080×2424`) и успешно выполнен живой сценарий `physical_pixel_settings_navigation.yaml` (`6/6` шагов `completed`).

### [x] Направление Б.2 («С телефоном» — автономный офисный стенд 24/7 на Ubuntu `10.10.31.244`): `track_b2_autonomous_arch_stand_20261221`
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-25)`
- **Спецификация и план:** [spec.md](./tracks/track_b2_autonomous_arch_stand_20261221/spec.md) | [plan.md](./tracks/track_b2_autonomous_arch_stand_20261221/plan.md)
- **Отчет испытаний:** [23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md](../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md)

---

## Перспективный бэклог (поверх обоих направлений)

### [ ] Track 03.B: `voice_accessibility_commands` — Голосовые команды запуска сценариев и Accessibility-помощник поверх гибридного AI-ядра
### [ ] Track 07.B: `human_likeness_scorecard_and_registration_mvp` — Docs-база знаний и живые метрики человечности (`Human-Likeness Scorecard`) + конвейер форм MVP
### [ ] Track 09: `multi_device_video_wall_and_proxy_routing` — Масштабирование видеостены и шлюза `1 устройство = 1 IP`
