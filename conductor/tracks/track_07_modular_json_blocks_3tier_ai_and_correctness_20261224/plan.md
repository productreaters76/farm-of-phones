# Пошаговый TDD-план Трека 07 (`Closed-Loop Control System (САР), Modular JSON Blocks, Adaptive Multi-Service Login, Entity Vault DB, Strict 3-Tier AI & Execution Correctness`): `track_07_modular_json_blocks_3tier_ai_and_correctness_20261224`

Связанная спецификация: `./spec.md`
Связанное исследование САР: `../../../artifacts/21_AUTOMATIC_CONTROL_SYSTEMS_FEEDBACK_RESEARCH.md`
Статус: **УТВЕРЖДЕНО К РЕАЛИЗАЦИИ (`2026-12-24`)**

---

## Фаза 0: Инженерное исследование САР (Отрицательная и Положительная обратная связь + Контур БД сущностей в PhoneFarm)
- [x] **0.1:** Подготовить и сохранить в `./artifacts/21_AUTOMATIC_CONTROL_SYSTEMS_FEEDBACK_RESEARCH.md` фундаментальное инженерное исследование по системам автоматического регулирования (САР / ТАУ / АСУ ТП), отрицательной обратной связи (точечный саморемонт ошибочных шагов без перезаписи успешных), вентильной положительной обратной связи (кристаллизация проверенных JSON-патчей в сценарий и доменный профиль хоста), каскадному 3-уровневому регулятору и единой БД телефонов-сущностей (`EntityVaultDB`).

---

## Фаза 1: Единая БД телефонов-сущностей (`EntityVaultDB`), Модульный JSON-каталог блоков (`./blocks/*.json`), Контракты корректности и Стек `previous_config` (TDD, `Shared Core`)
- [ ] **1.1 (Red):** Написать unit-тесты в `./backend/tests/test_track07_json_blocks_3tier_and_correctness.py`:
  - `EntityVaultDB` (`./backend/src/phonefarm/domain/entity_vault.py`): регистрация телефонов как единиц сущностей (`DeviceEntity`), хранение/чтение доступов `(device_id, service_domain)`, нормализация доменов (`google.com`, `ya.ru`, `proton.me`, `automationexercise.com`) и хранение доменных профилей ПОС;
  - загрузка модульных JSON-блоков из `./blocks/*.json` (включая `adaptive_web_login.json` со сменой `login_url` и подхватом `domain_profiles.json`) и сборка последовательных цепочек блоков в `Scenario DSL v1.5` (`fault_policy="isolate_and_continue"`) с обратной совместимостью с `v1.0..v1.4` и `./services/*.yaml`;
  - горячая подмена JSON-конфига на лету (`apply_runtime_override`) только для шагов с рассогласованием ($e_k \neq 0$) при сохранении успешных шагов нетронутыми и записи `previous_config -> new_config` в `RunState.config_overrides` + откат (`rollback_override`) и двойное сохранение патча (`persist_override`: в сценарий + в доменный профиль хоста);
  - проверка корректности шага (`StepPostCheck`): `human_type` на `editable=False` (`disabled`) поле фиксирует рассогласование, а не красит шаг ложным зелёным; `tap` с `post_check` перечитывает актуальные координаты кнопки `Submit` и проверяет реакцию экрана;
  - итоговый отчёт корректности сценария и блоков (`RunState.verification_report`).
- [ ] **1.2 (Green):**
  - Реализовать `./backend/src/phonefarm/domain/entity_vault.py` (`EntityVaultDB` на SQLite WAL + синхронизация с `./blocks/domain_profiles.json` и предзагрузка проверенного тестового аккаунта `automationexercise.com`).
  - Создать каталог декларативных JSON-блоков `./blocks/*.json` (`adaptive_web_login.json`, `domain_profiles.json`, `google_search.json`, `google_account.json`, `automationexercise.json`, `google_recaptcha_demo.json`, `fossify_notes.json`, `android_settings.json`, `condition_branch.json`, `operator_pause.json`) и `./services/adaptive_web_login.yaml`.
  - Расширить `./backend/src/phonefarm/domain/scenario.py` и `./backend/src/phonefarm/domain/service_blocks.py` (`Scenario DSL v1.5`, загрузчик `./blocks/*.json`, `StepPostCheck`, `BlockVerificationSpec`, `ScenarioCorrectnessContract`, `ConfigOverrideRecord`, `RunVerificationReport`).

---

## Фаза 2: Каскадный 3-уровневый регулятор (`1: Алгоритм -> 2: Алгоритм + AI -> 3: Алгоритм + AI + Оператор`), Изоляция сбоев цепочки, Запрос недостающих доступов в БД и Детекция CAPTCHA без обхода (TDD, `Shared Core`)
- [ ] **2.1 (Red):** Дополнить тесты в `./backend/tests/test_track07_json_blocks_3tier_and_correctness.py`:
  - строгий порядок уровней: при любом сбое шага и доступном AI **всегда** вызывается Уровень 2 (`Проактивный Совет AI / Супервизор`); Уровень 3 (`Оператор`) вызывается только если AI недоступен, AI передал управление человеку, либо не хватило доступов сущности;
  - прямой сигнал Оператору при нехватке доступов (`missing_credentials`): если для `(device_id, service_domain)` нет логина/пароля в `EntityVaultDB` (в режиме `full_or_ask_operator`), прогон сразу встаёт на `paused_operator` с `credential_request` без бесполезного вызова AI; после `POST /api/runs/{run_id}/credentials` данные сохраняются в `EntityVaultDB`, прогон успешно завершается, а повторный запуск на этом телефоне берёт их из БД без паузы и без дергания оператора;
  - точная детекция активного виджета безопасности (`detect_active_security_widget` вместо грубого поиска слова `"recaptcha"` по всей странице): после ручного прохождения капчи человеком Уровень 2 AI свободно дожимает кнопку `Submit`, а при реально активной `CAPTCHA` / `2FA` предохранитель `is_protected_security_widget` блокирует авто-клики и формирует русскую подсказку оператору;
  - изоляция сбоев в многосервисной цепочке (`fault_policy="isolate_and_continue"`): сбой одного блока не обрушивает цепочку `google.com -> ya.ru -> account.proton.me -> automationexercise.com`, собирая обратную связь и JSON-патчи по всем сервисам за один прогон;
  - гибкая AI-проверка корректности блока в `Google Поиск` и адаптивном входе.
- [ ] **2.2 (Green):**
  - Обновить `./backend/src/phonefarm/engine/incidents.py`, `./backend/src/phonefarm/ai/advisor.py`, `./backend/src/phonefarm/engine/runner.py` и `./backend/src/phonefarm/api/app.py` (REST API для `EntityVaultDB`, ввода недостающих доступов `POST /api/runs/{run_id}/credentials`, сохранения патча `POST /api/runs/{run_id}/overrides/{override_id}/persist` и отката `POST /api/runs/{run_id}/overrides/{override_id}/rollback`).
  - Обновить эталонные сценарии в `./scenarios/` (включая новый многосервисный адаптивный сценарий `05_blueprint_adaptive_multi_service_login.yaml` и обновлённый `02_blueprint_google_and_captcha_hitl.yaml`).
  - Прогнать `CI=true` тесты Python (`pytest`, `mypy --strict`, `ruff`).

---

## Фаза 3: Панель обратной связи САР и БД сущностей в Make.com Studio (`Сохранить патч / Откатить`, форма ввода недостающих доступов в БД, индикатор 3 уровней, вердикт корректности) + Живая проверка на `Google Pixel 10a`
- [ ] **3.1 (Red):** Написать фронтенд-тесты в `./frontend/tests/Track07CorrectnessAndOverrides.test.tsx` на отображение:
  - индикатора активного уровня САР (`Ур.1 Алгоритм` / `Ур.2 AI` / `Ур.3 Оператор`) и подсказки по CAPTCHA;
  - формы оперативного ввода недостающих доступов телефона-сущности (`Логин / Email`, `Пароль`, кнопка `💾 Сохранить в БД и продолжить`) и панели `🗄️ База сущностей`;
  - карточек `JSON Override` (`previous_config -> new_config` + кнопки `💾 Сохранить патч в сценарий` / `↩ Откатить`) и итогового бейджа корректности `verification_report`.
- [ ] **3.2 (Green):**
  - Обновить `./frontend/src/types/protocol.ts`, `./frontend/src/api/client.ts`, `./frontend/src/components/EntityVaultPanel.tsx`, `./frontend/src/components/MakeLeftSidebar.tsx`, `./frontend/src/components/ScenarioFlowCanvas.tsx`, `./frontend/src/components/DeviceScreenCanvas.tsx` и `./frontend/src/App.tsx`.
  - Собрать фронтенд (`CI=true npm test`, `npm run build`), перезапустить `http://127.0.0.1:8765/` и выполнить живую проверку на `Google Pixel 10a` (`67031JEA321773`) (строго без автоматического клика или обхода CAPTCHA/2FA!).
  - Зафиксировать отчет в `./artifacts/22_MODULAR_JSON_BLOCKS_3TIER_AI_AND_CORRECTNESS_REPORT.md`, обновить `./conductor/tracks.md`, `./AGENTS.md`, `./README.md`.
