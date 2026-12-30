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
- [24_PARALLEL_3SERVICE_10ITER_SELF_LEARNING_REPORT.md](../artifacts/24_PARALLEL_3SERVICE_10ITER_SELF_LEARNING_REPORT.md)
- [25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md](../artifacts/25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md)
- [26_POSTGRESQL_UNIVERSAL_AUTH_CONFIGURABLE_ACTIONS_KB_AND_CHAT_ARCHITECT_REPORT.md](../artifacts/26_POSTGRESQL_UNIVERSAL_AUTH_CONFIGURABLE_ACTIONS_KB_AND_CHAT_ARCHITECT_REPORT.md)
- [27_UBUNTU_STAND_V2_DEPLOY_AND_STEP_BY_STEP_GUIDE.md](../artifacts/27_UBUNTU_STAND_V2_DEPLOY_AND_STEP_BY_STEP_GUIDE.md)
- [28_AUTONOMOUS_LLM_PRESETS_SKILLS_AND_SNAPSHOT_MAPS_REPORT.md](../artifacts/28_AUTONOMOUS_LLM_PRESETS_SKILLS_AND_SNAPSHOT_MAPS_REPORT.md)
- [29_SERVICE_DOCS_PROCEDURAL_MEMORY_AND_CACHED_LINEAR_BLOCKS_V4_REPORT.md](../artifacts/29_SERVICE_DOCS_PROCEDURAL_MEMORY_AND_CACHED_LINEAR_BLOCKS_V4_REPORT.md)
- [30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md](../artifacts/30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md)


---

## Приоритеты P1–P3

### P1. Развернуть PhoneFarm на Ubuntu стенде для офиса — ЗАВЕРШЕНО (`2026-12-25`)

- **Принято на боевом железе (`10.10.31.244`, `Ubuntu 26.04.1 LTS`).** Развёрнут автономный контур 24/7 (`~/phonefarm`, пользовательская служба `phonefarm-stand.service` + сторожевой `cron` `ensure_stand_alive.sh`, `sleep.target`/`suspend.target` замаскированы), включён вход в Веб-дашборд `http://10.10.31.244:8765` по паролю для сотрудников офиса (`HTTP 401` и `WS 1008` для гостей).
- **Перенос и приёмка `Google Pixel 10a` (`67031JEA321773`).** Телефон переключён по USB в стенд Ubuntu и мгновенно подхвачен вотчдогом без запросов на экране (`connected_devices: 1`, `PFVF` **`18.21–18.44 FPS`**, проводной интернет `eth9` `IS_VALIDATED` при `wifi_on=0`). Пройдены 2 боевых контрольных сценария (`04_blueprint_apk_notes_and_settings.yaml` — `32.27 с`, `2/2 verified`; `01_blueprint_account_auth.yaml` — `48.92 с`, `1/1 verified` с `grok-4.7`) и подтверждено автовосстановление при аппаратном сбросе/переподключении USB (`svc usb resetUsbGadget`, `Bus 001 Device 005 -> 006`, самовосстановление за **`4.67 с`**). [Отчёт приёмки P1](../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md) · [План Track 08](./tracks/track_08_office_lan_auth_and_ubuntu_stand_20261225/plan.md)

### P2. Пройти демо reCAPTCHA с оператором и закрепить сессионный вход — в работе

- **Готово.** На Pixel 10a подтверждены открытие демо, пропуск недоступных полей и пауза `paused_operator`. Доработан вход Google на экране `accountchooser` (выбор сохранённой карточки `ZiA` и приоритет редактируемого поля пароля `EditText` с автоповтором фокуса Gboard — [Track 07.D](./tracks/track_07d_google_auth_sar_report_and_llm_telemetry_20261227/plan.md)). [Отчёт прогона](../artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md) · [Сценарий](../scenarios/02_blueprint_google_and_captcha_hitl.yaml)
- **Приёмка.** Оператор проходит виджет вручную и возобновляет сценарий через офисный Веб-дашборд `http://10.10.31.244:8765`. Сценарий отправляет форму и фиксирует `Verification Success`.
- **Повторный запуск.** Повторное использование штатной сессии (`skip_if_active`) проверяется на аккаунте сервиса с авторизацией после раскатки на стенд Ubuntu.

### P3. Усилить AI в исполнении сценариев — в работе (`v3.0–v4.0` выкачены на стенд Ubuntu `10.10.31.244`, ожидает живого приёмочного прогона `Track 26`)

- **Анализ кадров и решения.** В живых прогонах подтверждены анализ кадра PFVF и дерева UI, советник и выбор ветки из переходов сценария. Для шагов с AI предусмотрена резервная ветка при недоступности модели. [Отчёт Track 03](../artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md) · [Отчёт Track 06.B](../artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md)
- **Помощь при CAPTCHA.** Детекция активного виджета и передача управления оператору покрыты локальными проверками. Сквозная приёмка с человеком входит в P2. [Тесты Track 07](../backend/tests/test_track07_json_blocks_3tier_and_correctness.py)
- **Саморемонт, пошаговая LLM-перепроверка слепков экрана, Дерево Действий в PostgreSQL и `LLM Skills` (`v3.0`).** Реализованы и запушены контур `Domain Guard САР` ([Track 07.C](./tracks/track_07c_domain_guard_cls_and_ad_hijack_20261227/plan.md)), честная сводка САР и телеметрия квот LLM ([Track 07.D](./tracks/track_07d_google_auth_sar_report_and_llm_telemetry_20261227/plan.md)), постоянная база самообучения LLM (`LlmExperienceStore` + `MonotonicImprovementRatchet` — [Track 07.E](./tracks/track_07e_sar_self_healing_persistence_and_loop_guard_20261227/plan.md)), параллельная 10-итерационная калибровка онбординга ([Track 09](./tracks/track_09_parallel_3service_onboarding_and_self_learning_20261227/plan.md)), а также полный контур `v3.0` (`Track 18..21`: атомарные JSON-пресеты `ActionPresetVault`, `LiveStepPreCheckGuard` + `DynamicScenarioRebuilder`, причинно-следственное `ServiceActionTree` `recon_first_run -> fast_mapped_run` и 6 модульных `LLM Skills` в `PhoneFarmKnowledgeBase v3.0` — [Отчёт 28](../artifacts/28_AUTONOMOUS_LLM_PRESETS_SKILLS_AND_SNAPSHOT_MAPS_REPORT.md)) и `v4.0` (`Track 22..25`: `CachedPromptFoundation`, `ServiceDocVault`, `InterfaceExplorer`, `ServiceProceduralMemory`, `LinearBlockScenarioCompiler`, `OperatorGuidanceCompiler`, `DriftFullRerunOrchestrator` — [Отчёт 29](../artifacts/29_SERVICE_DOCS_PROCEDURAL_MEMORY_AND_CACHED_LINEAR_BLOCKS_V4_REPORT.md)).

---

## Блок 0. Единое Общее Ядро (`Shared Core` — 100% одинаковые шаги для обоих направлений и любых серверов)

### [x] Track 01: `mvp_core_dashboard_sim_20261219` — Базовое ядро MVP, Протокол `PFDP/1.0`, Синтезатор моторики и Веб-дашборд
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/mvp_core_dashboard_sim_20261219/spec.md) | [plan.md](./tracks/mvp_core_dashboard_sim_20261219/plan.md)
- **Отчет испытаний:** [07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md](../artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md)

### [x] Track 02: `track_02_shared_core_lockin_20261220` — Закрепление Общих Шагов Ядра под реальную ОС Android и мультисерверное развертывание (`Shared Core v1.1`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_02_shared_core_lockin_20261220/spec.md) | [plan.md](./tracks/track_02_shared_core_lockin_20261220/plan.md)

### [x] Track 02.B: `track_02b_operator_hitl_and_keyboard_ux_20261220` — Прямой ввод с клавиатуры ПК по экрану смартфона, сбор нештатных ситуаций (`IncidentStore`) и контур эскалации `AI-оператор -> Человек-оператор` (`Shared Core v1.2`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_02b_operator_hitl_and_keyboard_ux_20261220/spec.md) | [plan.md](./tracks/track_02b_operator_hitl_and_keyboard_ux_20261220/plan.md)
- **Отчет испытаний:** [12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md](../artifacts/12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md)

### [x] Track 03: `track_03_hybrid_fsm_ai_supervisor_20261220` — Модульный гибридный движок «Графовый конечный автомат (`Scenario DSL v1.2`) + AI-супервизор (`apiai.cods.live`)» с авто-фолбэком на последовательный сценарий (`Shared Core v1.3`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_03_hybrid_fsm_ai_supervisor_20261220/spec.md) | [plan.md](./tracks/track_03_hybrid_fsm_ai_supervisor_20261220/plan.md)
- **Отчет испытаний:** [13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md](../artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md)

### [x] Track 04: `track_04_scenario_engine_v13_and_app_lifecycle_20261221` — `Scenario DSL v1.3` (`ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press`), загрузка `.apk` из Дашборда, нативный ввод кириллицы (`UTF-8`) + спецсимволов, USB-интернет без Wi-Fi и боевой тест на `Pixel 10a`
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-22)`
- **Спецификация и план:** [spec.md](./tracks/track_04_scenario_engine_v13_and_app_lifecycle_20261221/spec.md) | [plan.md](./tracks/track_04_scenario_engine_v13_and_app_lifecycle_20261221/plan.md)
- **Отчет испытаний:** [15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md](../artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md)

### [x] Track 04.B: `track_04b_gboard_uinput_key_tapping_20261223` — Реальный физический набор текста пальцем (`/dev/uinput`) по кнопкам `Gboard` (`EN` + `RU` + цифры + спецсимволы + `Enter`/`Backspace`) с живой визуализацией касаний
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-23)`
- **Спецификация и план:** [spec.md](./tracks/track_04b_gboard_uinput_key_tapping_20261223/spec.md) | [plan.md](./tracks/track_04b_gboard_uinput_key_tapping_20261223/plan.md)
- **Отчет испытаний:** [16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md](../artifacts/16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md)

### [x] Track 05: `track_05_scratch_service_builder_and_flow_canvas_20261223` — Визуальный Scratch-конструктор «Действия + Сервисы» (`Scenario DSL v1.4`) и Интерактивный Canvas всех ветвлений и решений AI
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-23)`
- **Спецификация и план:** [spec.md](./tracks/track_05_scratch_service_builder_and_flow_canvas_20261223/spec.md) | [plan.md](./tracks/track_05_scratch_service_builder_and_flow_canvas_20261223/plan.md)
- **Отчет испытаний:** [17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md](../artifacts/17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md)

### [x] Track 06: `track_06_make_style_canvas_studio_and_ai_generator_20261223` — Единая студия сценариев в стиле `Make.com` (`100vh` без скролла, `Drag & Drop` узлов, обход пересечений линий, инкапсулированные поля каждого блока, Popup `⚙️ Настройки`, живой `Автофокус` и AI-генератор сценариев на `Grok 4.7`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-24)`
- **Спецификация и план:** [spec.md](./tracks/track_06_make_style_canvas_studio_and_ai_generator_20261223/spec.md) | [plan.md](./tracks/track_06_make_style_canvas_studio_and_ai_generator_20261223/plan.md)
- **Отчет испытаний:** [18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md](../artifacts/18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md)

### [x] Track 06.B: `track_06b_studio_stabilization_and_fast_stream_20261224` — Стабилизация Make Studio (авто-замена пауз без `HTTP 409`, авто-сброс узлов Canvas к «Началу», устранение обрезки экрана смартфона, поток `PFVF JPEG 18+ FPS`, связка `Инспектор шагов -> Canvas`, расширяемый конфиг `🟠 Условие` и `💡 Совет AI` на `Grok 4.7`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-24)`
- **Спецификация и план:** [spec.md](./tracks/track_06b_studio_stabilization_and_fast_stream_20261224/spec.md) | [plan.md](./tracks/track_06b_studio_stabilization_and_fast_stream_20261224/plan.md)
- **Отчет испытаний и Docs:** [19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md](../artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md) | [20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md](../artifacts/20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md)

### [x] Track 07 — Модульные JSON-блоки, обратная связь, база сущностей и проверка корректности
- **Статус:** подтреки `07.C + 07.D + 07.E` завершены и выкачены на боевой стенд Ubuntu `10.10.31.244` (`v0.9.0`, `2026-12-28`).
- **План:** [plan.md](./tracks/track_07_modular_json_blocks_3tier_ai_and_correctness_20261224/plan.md)
- **Отчёт:** [22_MODULAR_JSON_BLOCKS_3TIER_AI_AND_CORRECTNESS_REPORT.md](../artifacts/22_MODULAR_JSON_BLOCKS_3TIER_AI_AND_CORRECTNESS_REPORT.md)

### [x] Track 07.C: `track_07c_domain_guard_cls_and_ad_hijack_20261227` — Защита домена в САР (`Domain Guard`), повторная сверка координат после паузы Фиттса (против CLS рекламы) и подсказка возврата `navigate_back_and_retry` в промпт AI-супервизора
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-27)`
- **Спецификация и план:** [spec.md](./tracks/track_07c_domain_guard_cls_and_ad_hijack_20261227/spec.md) | [plan.md](./tracks/track_07c_domain_guard_cls_and_ad_hijack_20261227/plan.md)

### [x] Track 07.D: `track_07d_google_auth_sar_report_and_llm_telemetry_20261227` — Доводка входа Google (`accountchooser` + приоритет редактируемого поля пароля + повтор фокуса Gboard), честная сводка САР и постоянная телеметрия расхода/лимитов LLM
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-27)`
- **Спецификация и план:** [spec.md](./tracks/track_07d_google_auth_sar_report_and_llm_telemetry_20261227/spec.md) | [plan.md](./tracks/track_07d_google_auth_sar_report_and_llm_telemetry_20261227/plan.md)

### [x] Track 08: `track_08_office_lan_auth_and_ubuntu_stand_20261225` — Парольный вход для офиса в Веб-дашборд (`HMAC-SHA256`) + боевой выкат автономного стенда 24/7 на Ubuntu (`10.10.31.244`) и перенос `Google Pixel 10a`
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-25)`
- **Спецификация и план:** [spec.md](./tracks/track_08_office_lan_auth_and_ubuntu_stand_20261225/spec.md) | [plan.md](./tracks/track_08_office_lan_auth_and_ubuntu_stand_20261225/plan.md)
- **Отчет испытаний:** [23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md](../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md)

---

## Два непересекающихся направления исполнения (ниже границы `DAL / PFDP/1.0`)

### [x] Направление А («БЕЗ ТЕЛЕФОНА»): `track_a_phone_free_android_20261220` + `track_a2_live_mobile_browser_20261220`
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Отчет испытаний:** [11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md](../artifacts/11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md)

### [x] Направление Б («С ТЕЛЕФОНОМ»): `track_b_physical_phone_root_20261220` + `track_b2_autonomous_arch_stand_20261221`
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-25)`
- **Отчеты испытаний:** [14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md](../artifacts/14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md) | [23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md](../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md)

---

## Очередь последовательных задач: AI-помощник доступности (Hands-Free Accessibility Assistant)

### Регламент исполнения (утверждён владельцем проекта `2026-12-27`)
1. **Идём строго по одной задаче:** переход к `Задаче N+1` разрешён только после полного завершения по `Задаче N` **Ступени 1 (`Локально по TDD Red`) → Ступени 2 (`Реализация Green/Refactor`) → Ступени 3 (`Git Commit & Push`)**.
2. **Ступень 4 (`Боевой стенд 10.10.31.244`)** по всем задачам выполняется единым финальным этапом, как только появится сетевой доступ к офисному стенду Ubuntu с `Google Pixel 10a`.
3. **Параллелизм и самообучение LLM:** однотипные сервисы отрабатываются параллельно на едином замкнутом алгоритме обратной связи с записью всех успехов и неудач в базу опыта LLM (`LlmExperienceStore`) и монотонным затвором (`MonotonicImprovementRatchet`).

---

### [x] Задача 1 (`Track 07.E`): `track_07e_sar_self_healing_persistence_and_loop_guard_20261227` — Укрепление ядра САР + База самообучения LLM (`LlmExperienceStore` с записью успехов/неудач и монотонным затвором)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (b617ab2, 2026-12-28)`
- **Спецификация и план:** [spec.md](./tracks/track_07e_sar_self_healing_persistence_and_loop_guard_20261227/spec.md) | [plan.md](./tracks/track_07e_sar_self_healing_persistence_and_loop_guard_20261227/plan.md)

### [x] Задача 2 (`Track 09`): `track_09_parallel_3service_onboarding_and_self_learning_20261227` — Единый параллельный алгоритм регистрации и онбординга **3 сервисов (`Google + Яндекс ID + Proton`)** в параллельных процессах (строго 10 итераций обратной связи и самообучения LLM)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (10/10 итераций, 1.0000 с живой grok-4.7, 2026-12-28)`
- **Спецификация, план и отчёт:** [spec.md](./tracks/track_09_parallel_3service_onboarding_and_self_learning_20261227/spec.md) | [plan.md](./tracks/track_09_parallel_3service_onboarding_and_self_learning_20261227/plan.md) | [24_PARALLEL_3SERVICE_10ITER_SELF_LEARNING_REPORT.md](../artifacts/24_PARALLEL_3SERVICE_10ITER_SELF_LEARNING_REPORT.md)

### [x] Задача 3 (`Track 10`): `track_10_universal_cms_and_wordpress_registration_20261227` — Универсальная регистрация на произвольных сайтах и CMS (эталон — **`WordPress`**) на самообучающемся контуре
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (WordPress + WooCommerce + CMS 3-process 10-iter 1.0000, 2026-12-28)`
- **Спецификация и план:** [spec.md](./tracks/track_10_universal_cms_and_wordpress_registration_20261227/spec.md) | [plan.md](./tracks/track_10_universal_cms_and_wordpress_registration_20261227/plan.md)

### [x] Задача 4 (`Track 11`): `track_11_hands_free_web_and_social_actions_20261227` — Hands-Free сценарии действий AI-помощника на разных сайтах (Скролл ленты, Лайки, Любые реакции, Комментирование)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (4 действия + 3-site 10-iter 1.0000, 2026-12-28)`
- **Спецификация и план:** [spec.md](./tracks/track_11_hands_free_web_and_social_actions_20261227/spec.md) | [plan.md](./tracks/track_11_hands_free_web_and_social_actions_20261227/plan.md)

---

## Очередь последовательных задач v2.0: PostgreSQL, Универсальная Авторизация/Действия, База Знаний LLM и Чат-Архитектор Сценариев Налету (`2026-12-27`..`2026-12-28`)

### [x] Трек 12 (`Задача 1/5`): `track_12_postgresql_migration_and_unified_vault_20261227` — Переход с SQLite на PostgreSQL (`127.0.0.1:5439`) и полный перенос всех данных, опыта LLM и всех аккаунтов в БД
- **Статус:** `ЗАВЕРШЕНО И ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (6412aa7, PostgreSQL 127.0.0.1:5439, 5 аккаунтов, 68 записей опыта LLM, 2026-12-28)`
- **Спецификация и план:** [spec.md](./tracks/track_12_postgresql_migration_and_unified_vault_20261227/spec.md) | [plan.md](./tracks/track_12_postgresql_migration_and_unified_vault_20261227/plan.md)

### [x] Трек 13 (`Задача 2/5`): `track_13_universal_any_form_auth_and_registration_20261227` — Единый универсальный блок регистрации и входа для ЛЮБОЙ формы без привязки к CMS (`universal_web_auth` + автопринятие решений системой после отправки)
- **Статус:** `ЗАВЕРШЕНО И ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (41d081f, universal_web_auth: auto/register/login + PostgreSQL + AI-реакция, 2026-12-28)`
- **Спецификация и план:** [spec.md](./tracks/track_13_universal_any_form_auth_and_registration_20261227/spec.md) | [plan.md](./tracks/track_13_universal_any_form_auth_and_registration_20261227/plan.md)

### [x] Трек 14 (`Задача 3/5`): `track_14_configurable_action_object_and_loops_20261227` — Единый конфигурируемый объект действий (`universal_interaction`: лайк вкл/выкл, рилсы/поток `x100` в цикле FSM, реакции, статьи, комментарии, заполнение профиля, обход страниц сайта)
- **Статус:** `ЗАВЕРШЕНО И ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (f84e9c5, LoopGateStep FSM x100 + ConfigurableActionSpec ВКЛ/ВЫКЛ, 2026-12-28)`
- **Спецификация и план:** [spec.md](./tracks/track_14_configurable_action_object_and_loops_20261227/spec.md) | [plan.md](./tracks/track_14_configurable_action_object_and_loops_20261227/plan.md)

### [x] Трек 15 (`Задача 4/5`): `track_15_system_knowledge_base_for_llm_scenario_prompts_20261227` — Полная структурированная База Знаний о системе PhoneFarm для эталонного построения промптов LLM (`PhoneFarmKnowledgeBase`)
- **Статус:** `ЗАВЕРШЕНО И ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (57ebda1, PhoneFarmKnowledgeBase v2.0 + артефакт 25 + PostgreSQL-контекст без утечки секретов, 2026-12-28)`
- **Спецификация, план и документ:** [spec.md](./tracks/track_15_system_knowledge_base_for_llm_scenario_prompts_20261227/spec.md) | [plan.md](./tracks/track_15_system_knowledge_base_for_llm_scenario_prompts_20261227/plan.md) | [25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md](../artifacts/25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md)

### [x] Трек 16 (`Задача 5/5`): `track_16_interactive_chat_scenario_architect_on_the_fly_20261227` — Интерактивный Чат-модуль создания, доработки и пересоздания сценариев налету (`ChatScenarioArchitect` + PostgreSQL история чатов + UI в Make Studio)
- **Статус:** `ЗАВЕРШЕНО И ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (ChatScenarioArchitect + ScenarioChatStore PG + ScenarioChatPopover + живая grok-4.7, 2026-12-28)`
- **Спецификация, план и сводный отчёт:** [spec.md](./tracks/track_16_interactive_chat_scenario_architect_on_the_fly_20261227/spec.md) | [plan.md](./tracks/track_16_interactive_chat_scenario_architect_on_the_fly_20261227/plan.md) | [26_POSTGRESQL_UNIVERSAL_AUTH_CONFIGURABLE_ACTIONS_KB_AND_CHAT_ARCHITECT_REPORT.md](../artifacts/26_POSTGRESQL_UNIVERSAL_AUTH_CONFIGURABLE_ACTIONS_KB_AND_CHAT_ARCHITECT_REPORT.md)

### [x] Трек 17 (`Ступень 4 — Боевой стенд + управляемый визуальный авто-тур`): `track_17_stand_userspace_postgres_and_on_demand_visual_demo_20261228` — Автономный user-space PostgreSQL без sudo/Docker на стенде Ubuntu `10.10.31.244`, синхронизация базы аккаунтов/опыта LLM, пошаговая инструкция и управляемая визуальная демонстрация с курсором по команде владельца
- **Статус:** `ВЫКАЧЕНО И АКТИВНО НА БОЕВОМ СТЕНДЕ (v0.9.0, database_backend=postgresql 127.0.0.1:5439, Pixel 10a online, 5 аккаунтов + 68 записей опыта LLM; визуальный авто-тур на предохранителе ожидает прямой команды владельца, 2026-12-28)`
- **Спецификация, план и руководство:** [spec.md](./tracks/track_17_stand_userspace_postgres_and_on_demand_visual_demo_20261228/spec.md) | [plan.md](./tracks/track_17_stand_userspace_postgres_and_on_demand_visual_demo_20261228/plan.md) | [27_UBUNTU_STAND_V2_DEPLOY_AND_STEP_BY_STEP_GUIDE.md](../artifacts/27_UBUNTU_STAND_V2_DEPLOY_AND_STEP_BY_STEP_GUIDE.md)

---

## Очередь последовательных задач v3.0: Автономное LLM-управление по слепкам экрана, Атомарные JSON-пресеты в PostgreSQL, Дерево Действий Сервиса (`ServiceActionTree`) и `LLM Skills` (`2026-12-28`, утверждено владельцем)

### [x] Трек 18 (`Задача 1/4`): `track_18_atomic_json_presets_and_pg_vault_20261228` — Атомарные переконфигурируемые JSON-пресеты минимальных действий (`AtomicActionPreset`) с причинно-следственными связями в сценариях и хранилище успешных пресетов в PostgreSQL (`ActionPresetVault`)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (0b3ab0f -> cf272ec, PostgreSQL ActionPresetVault + AtomicActionPreset + /api/presets, 2026-12-29)`
- **Спецификация и план:** [spec.md](./tracks/track_18_atomic_json_presets_and_pg_vault_20261228/spec.md) | [plan.md](./tracks/track_18_atomic_json_presets_and_pg_vault_20261228/plan.md)

### [x] Трек 19 (`Задача 2/4`): `track_19_live_step_precheck_and_dynamic_rebuilder_20261228` — Пошаговая LLM-перепроверка экрана ПЕРЕД каждым шагом («нужен ли шаг / есть ли кнопка / бургер-меню `☰` / где форма») и динамическая пересборка сценария налету (эталон: мобильный `nordelvpn.com`)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (b1c38be -> cf272ec, LiveStepPreCheckGuard + DynamicScenarioRebuilder + nordelvpn.com бургер-меню ☰ и ID-less поля, 2026-12-29)`
- **Спецификация и план:** [spec.md](./tracks/track_19_live_step_precheck_and_dynamic_rebuilder_20261228/spec.md) | [plan.md](./tracks/track_19_live_step_precheck_and_dynamic_rebuilder_20261228/plan.md)

### [x] Трек 20 (`Задача 3/4`): `track_20_continuous_snapshots_and_service_action_map_20261228` — Постоянные слепки фреймов/UI, причинно-следственное Дерево Действий Сервиса (`ServiceActionTree`) и двухфазная Карта Навигации в PostgreSQL (`1-й прогон: глубокое изучение -> 2-й и следующие: быстрый проход по дереву/карте`)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (a92285b -> cf272ec, ServiceMapStore PG + ServiceActionTree + recon_first_run -> fast_mapped_run + /api/service-maps, 2026-12-29)`
- **Спецификация и план:** [spec.md](./tracks/track_20_continuous_snapshots_and_service_action_map_20261228/spec.md) | [plan.md](./tracks/track_20_continuous_snapshots_and_service_action_map_20261228/plan.md)

### [x] Трек 21 (`Задача 4/4`): `track_21_llm_skills_self_learning_kb_and_studio_presets_20261228` — База Знаний самообучения LLM v3.0, библиотека модульных `LLM Skills` (включая обход Дерева Действий), боевые системные промпты и UI библиотеки JSON-пресетов / Дерева Действий в студии
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (9c3cfae -> cf272ec, LlmSkillsRegistry 6 Skills + PhoneFarmKnowledgeBase v3.0 + 10-iter calibration + Studio UI пресетов/карт PG + отчёт 28, 2026-12-29)`
- **Спецификация, план и сводный отчёт:** [spec.md](./tracks/track_21_llm_skills_self_learning_kb_and_studio_presets_20261228/spec.md) | [plan.md](./tracks/track_21_llm_skills_self_learning_kb_and_studio_presets_20261228/plan.md) | [28_AUTONOMOUS_LLM_PRESETS_SKILLS_AND_SNAPSHOT_MAPS_REPORT.md](../artifacts/28_AUTONOMOUS_LLM_PRESETS_SKILLS_AND_SNAPSHOT_MAPS_REPORT.md)

---

## Очередь последовательных задач v4.0: Единый 100% Кешируемый Артефакт Промпта, Живая Документация Софта/Сайтов, Постоянная Процедурная Память, Готовые Линейные Сценарии из Обычных Блоков и Обучение `AI + Оператор` (`2026-12-29`, утверждено владельцем)

### [x] Трек 22 (`Задача 1/4`): `track_22_service_doc_vault_and_interface_explorer_20261229` — Единый 100% неизменяемый кешируемый артефакт промпта (`CachedPromptFoundation`, `./artifacts/30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md`, `prompt_cache_key`, `cache_hit_rate_pct`), документация нового софта/сайтов (`ServiceDocVault` в PostgreSQL + `./artifacts/service_docs/*.md`) и обход «Изучи интерфейс» (`InterfaceExplorer`)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (0a7dbe6 -> cf272ec, CachedPromptFoundation + ServiceDocVault PG/MD + InterfaceExplorer, 2026-12-29)`
- **Спецификация и план:** [spec.md](./tracks/track_22_service_doc_vault_and_interface_explorer_20261229/spec.md) | [plan.md](./tracks/track_22_service_doc_vault_and_interface_explorer_20261229/plan.md)

### [x] Трек 23 (`Задача 2/4`): `track_23_permanent_procedural_action_memory_20261229` — Постоянная процедурная память «Как выполнять действия» (`ServiceProceduralMemory` в PostgreSQL) и компиляция изученных сервисов в готовые ЛИНЕЙНЫЕ сценарии из обычных блоков Make Studio (`LinearBlockScenarioCompiler`)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (daf14a5 -> cf272ec, ServiceProceduralMemory PG + LinearBlockScenarioCompiler + /compile-linear-scenario, 2026-12-29)`
- **Спецификация и план:** [spec.md](./tracks/track_23_permanent_procedural_action_memory_20261229/spec.md) | [plan.md](./tracks/track_23_permanent_procedural_action_memory_20261229/plan.md)

### [x] Трек 24 (`Задача 3/4`): `track_24_screenshot_ai_first_and_verified_operator_teaching_20261229` — Контур «Скриншот -> Самостоятельное решение AI (по кешированному префиксу) -> Контекстный вопрос Оператору -> Повтор и Перепроверка совета Оператора -> Запись в Память Сервиса, только если Оператор прав» (`OperatorGuidanceCompiler`)
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (2bb4c9c -> cf272ec, Screenshot-First Cached AI + Replay/Double-Check Operator Teaching, 2026-12-29)`
- **Спецификация и план:** [spec.md](./tracks/track_24_screenshot_ai_first_and_verified_operator_teaching_20261229/spec.md) | [plan.md](./tracks/track_24_screenshot_ai_first_and_verified_operator_teaching_20261229/plan.md)

### [x] Трек 25 (`Задача 4/4`): `track_25_memory_drift_full_rerun_and_studio_memory_ui_20261229` — Автоматический полный перепрогон с Шага 0 через AI + Оператора при повторной ошибке на выученном месте (`DriftFullRerunOrchestrator`), `PhoneFarmKnowledgeBase v4.0` (`9 LLM Skills`, 100% единый кешируемый префикс во всех AI-модулях) и UI в Make Studio
- **Статус:** `ВЫКАЧЕНО НА БОЕВОЙ СТЕНД (cf272ec, v0.10.0 на 10.10.31.244, DriftFullRerunOrchestrator + KnowledgeBase v4.0 9 Skills + Make Studio UI + Отчёт 29, 2026-12-29)`
- **Спецификация, план и отчёт:** [spec.md](./tracks/track_25_memory_drift_full_rerun_and_studio_memory_ui_20261229/spec.md) | [plan.md](./tracks/track_25_memory_drift_full_rerun_and_studio_memory_ui_20261229/plan.md) | [29_SERVICE_DOCS_PROCEDURAL_MEMORY_AND_CACHED_LINEAR_BLOCKS_V4_REPORT.md](../artifacts/29_SERVICE_DOCS_PROCEDURAL_MEMORY_AND_CACHED_LINEAR_BLOCKS_V4_REPORT.md)

### [~] Трек 26 (`Живая визуальная демонстрация v4.0 + Боевая приёмка P2/P3/v4.0 на стенде Ubuntu`): `track_26_visual_demo_v4_and_live_stand_acceptance_20261229` — 10-шаговый визуальный тур `v4.0` в Chrome (`ActionPresetVault`, живой обход `🔍 Изучить интерфейс` `nordelvpn.com`, `🧱 Линейный сценарий`, двукратный вход `skip_if_active` и подвод `P2` к `paused_operator` для оператора)
- **Статус:** `В РАБОТЕ — КОД И ТЕСТЫ v4.0 ЗАВЕРШЕНЫ И ЗАПУШЕНЫ В GIT (ожидает живого запуска на мониторе Ubuntu 10.10.31.244 через RustDesk 184 330 315, 2026-12-30)`
- **Спецификация и план:** [spec.md](./tracks/track_26_visual_demo_v4_and_live_stand_acceptance_20261229/spec.md) | [plan.md](./tracks/track_26_visual_demo_v4_and_live_stand_acceptance_20261229/plan.md)
