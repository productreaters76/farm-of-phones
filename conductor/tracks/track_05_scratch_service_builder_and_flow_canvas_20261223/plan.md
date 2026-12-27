# Пошаговый TDD-план Трека 05 (`Scratch Service Builder & Live Flow Canvas`): `track_05_scratch_service_builder_and_flow_canvas_20261223`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% НА ЖИВОМ `Google Pixel 10a` (`2026-12-23`, `Scenario DSL v1.4` + `grok-4.7` + `/dev/uinput Gboard`)**
Отчет об испытаниях: `../../../artifacts/17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md`

---

## Фаза 1: Модель «Действия + Сервисы», Компилятор Scratch-блоков в Граф `Scenario DSL v1.4` и Телеметрия Переходов/AI в Ядре (TDD)
- [x] **1.1 (Red):** Написать unit-тесты в `./backend/tests/test_service_blocks_and_transitions.py`:
  - загрузка реестра сервисов (`./services/*.yaml`) и проверка наличия проверенных шаблонов действий (`login`, `logout`, `register`, `search`, `captcha_form_hitl`, `create_note`, `navigate_section`);
  - компиляция цепочки Scratch-блоков (`service_action` + `condition_branch` + `ai_branch` + `operator_pause`) в единый граф `ScenarioDefinition` (`v1.4`) без коллизий `step.id`, с корректной сшивкой всех веток выхода каждого блока со следующим блоком цепочки и сохранением визуальных метаданных узлов/ребер для Canvas;
  - переключение режима AI на развилке сервисного блока (`ai_enabled: true/false`) с генерацией узла `ai_branch` + детерминированного `fallback_goto`;
  - публикация `ScenarioRunner` живых событий `run.step.transition` (с точным типом ребра `linear` / `branch_match` / `branch_default` / `ai_branch` / `ai_fallback`) и `run.ai.decision` (выбранная ветка, причина от AI, задержка мс) и сохранение их в `RunState`.
- [x] **1.2 (Green):**
  - Расширить `./backend/src/phonefarm/domain/scenario.py` до `schema_version: "1.4"` (опциональные поля визуальной группировки `block_id`, `block_title`, `service_id`, `title` при `100%` обратной совместимости с `1.0..1.3`).
  - Реализовать `./backend/src/phonefarm/domain/service_blocks.py` и каталог сервисов `./services/` (`automationexercise.yaml`, `google_account.yaml`, `google_search.yaml`, `google_recaptcha_demo.yaml`, `fossify_notes.yaml`, `android_settings.yaml`) с продуманными ветвлениями активной сессии и защитой от коллизий селекторов.
  - Добавить в `./backend/src/phonefarm/engine/runner.py` публикацию и запись `run.step.transition` и `run.ai.decision`, а в `incidents.py` — фильтрацию пустых контейнеров Chrome для точного зрения `AI-супервизора`.
  - Добавить REST-эндпоинты в `./backend/src/phonefarm/api/app.py`: `GET /api/services` и `POST /api/blocks/compile`.
- [x] **1.3 (Verify):** Прогнать `CI=true uv run --project backend pytest` (`68 passed`), `mypy --strict` (`0 issues`) и `ruff check` (`OK`).

## Фаза 2: Консолидация библиотеки сценариев (устранение дублей `v1.0/v1.1`)
- [x] **2.1:** Заменить разрозненный список из 12 дублирующихся YAML-файлов в `./scenarios/` на 4 чистые эталонные композитные сборки `v1.4` с ветвлениями и метаданными блоков (сохранив фикстуры обратной совместимости `v1.0..v1.1` в `./backend/tests/fixtures/legacy_scenarios/`).
- [x] **2.2:** Проверить валидацию всех эталонных сборок и сервисных шаблонов автотестами.

## Фаза 3: Scratch-конструктор блоков и Интерактивный Canvas Графа Ветвлений + AI в Веб-дашборде (TDD)
- [x] **3.1 (Red):** Написать frontend unit/component-тесты в `./frontend/tests/ScratchAndFlowCanvas.test.tsx`.
- [x] **3.2 (Green):**
  - Реализовать автоукладку ориентированного графа с ветвлениями `./frontend/src/utils/scenarioGraphLayout.ts`.
  - Реализовать интерактивный High-DPI холст `./frontend/src/components/ScenarioFlowCanvas.tsx` (панорамирование, зум, контейнеры блоков, все ветки условий и AI, индикатор подключения AI на развилках, живая подсветка переходов и карточки решений AI).
  - Реализовать Scratch-конструктор `./frontend/src/components/ScratchScenarioBuilder.tsx` и интегрировать в `./frontend/src/App.tsx` и `./frontend/src/styles.css`.
- [x] **3.3 (Verify):** Прогнать `CI=true npm --prefix frontend test` (`7 passed`) и `CI=true npm --prefix frontend run build` (`OK`).

## Фаза 4: Боевая проверка на подключенном `Google Pixel 10a` (`67031JEA321773`) и Дашборде `http://127.0.0.1:8765/`
- [x] **4.1:** Пересобрать фронтенд в статическую раздачу сервера, подключить `.env` (`grok-4.7`, `PHONEFARM_AI_EFFORT=low`) и перезапустить `phonefarm-local-physical.service`.
- [x] **4.2:** Выполнить живые прогоны сервисных Scratch-блоков на `Google Pixel 10a` (чистый вход, повторный вход при активной сессии с выбором ветки `active_session` от `grok-4.7` за `4.2 с`, мультисервисная сборка `[Вход skip_if_active] -> [Google Поиск RU]`).
- [x] **4.3:** Зафиксировать результаты в `./artifacts/17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md`, обновить `./conductor/tracks.md` и `./AGENTS.md`.
