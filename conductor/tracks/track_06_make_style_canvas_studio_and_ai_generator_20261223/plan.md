# Пошаговый TDD-план Трека 06 (`Make.com-Style Single-Canvas Studio & Grok AI Scenario Generator`): `track_06_make_style_canvas_studio_and_ai_generator_20261223`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (Completed on real hardware — 2026-12-24)**
Отчет испытаний: `../../../artifacts/18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md`

---

## Фаза 1: Изоляция параметров каждого блока (`Per-Block Params`) и AI-генератор сценариев через `Grok 4.7` на Бэкенде (TDD)
- [x] **1.1 (Red):** Написать unit- и API-тесты в `./backend/tests/test_make_studio_and_ai_generator.py`:
  - компиляция сценария с **2 и более одинаковыми сервисными блоками** (например, два блока `google_search:search` с разными запросами `query="Курс биткоина сегодня"` и `query="Погода в Санкт-Петербурге"`): проверка, что каждый блок получает собственную изолированную переменную (`b1__query`, `b2__query`) и шаги первого блока никогда не перезаписываются параметрами второго блока;
  - генерация сценария по текстовому промпту и пресету через `POST /api/blocks/generate-ai` (с моком `AiStructuredClient` для `grok-4.7` и проверкой детерминированного фолбэка пресетов при отключенном AI): возврат валидных `blocks`, скомпилированного `graph`, `raw_text`, `variables` и пояснения `summary_ru`;
  - защита генератора от неизвестных `service_id` / `action_id` (санитизация и автоподстановка дефолтных параметров сервиса).
- [x] **1.2 (Green):**
  - Обновить аллокатор переменных блоков в `./backend/src/phonefarm/domain/service_blocks.py` для строгой изоляции параметров каждого `block_id` и универсальной проверки результатов поиска `{{block_id__query}}` / `rso` / `center_col`.
  - Реализовать `AiScenarioGenerator` (`./backend/src/phonefarm/ai/scenario_generator.py`) и REST-эндпоинты `GET /api/blocks/presets` + `POST /api/blocks/generate-ai` в `./backend/src/phonefarm/api/app.py`.
  - Прогнать `PYTHONPATH=. CI=true uv run --project backend pytest -c backend/pyproject.toml backend/tests` (`71 passed`), `mypy --strict` (`0 issues`), `ruff` (`OK`).

---

## Фаза 2: Маршрутизация графа без пересечения узлов, Drag & Drop узлов, Автофокус и Инкапсулированный Make-Canvas во Фронтенде (TDD)
- [x] **2.1 (Red):** Написать Vitest-тесты во фронтенде (`./frontend/tests/MakeStudioCanvas.test.tsx`):
  - проверка отсутствия пересечения кривой Безье с промежуточными узлами на примере `blueprint_account_auth` (ребро `login_form` из Шага 4 `ai_route_session` к Шагу 8 `scroll_to_login` гарантированно огибает прямоугольник Шага 5 `check_active_session`);
  - поддержка ручного перетаскивания координат узла (`positionOverrides`) с пересчетом входящих/исходящих кривых и сбросом по `⟲ Выровнять`;
  - отсутствие удаленных блоков `branches-inspector-grid`, `browser-url-bar` и внешнего `selected-node-bar` в DOM главного экрана;
  - открытие компактного инспектора выбранного блока **внутри Canvas** с редактированием собственных параметров каждого из двух блоков поиска независимо друг от друга;
  - открытие модального окна **«⚙️ Настройки»** с вкладками `Тайминги и выполнение` (`speed-row`) и `Модули исполнения и AI-супервизор`;
  - работа **Автофокуса** камеры холста при смене `activeRun.current_step_id` во время выполнения сценария и панель генерации сценариев через `Grok AI`.
- [x] **2.2 (Green):**
  - Обновить `./frontend/src/utils/scenarioGraphLayout.ts`: поддержка горизонтальной (`Make.com Left → Right`) и вертикальной раскладки, `positionOverrides` для перетаскивания мышью и `Obstacle-Avoiding Bezier Routing` (обход промежуточных карточек шагов по боковым коридорам + антиколлизия подписей веток).
  - Переработать `./frontend/src/components/ScenarioFlowCanvas.tsx`:
    - интерактивное перетаскивание узлов мышью (`Drag Node`) + панорамирование фона + зум колесом мыши + `ResizeObserver`;
    - инкапсулированный внутри холста компактный Make-поповер выбранного узла/модуля (поля параметров именно этого блока, AI-тумблер, добавление/удаление модуля);
    - исправленный живой **Автофокус** по `(X, Y)` на активном шаге во время прогона + наглядные бейджи прогресса и решений AI прямо на узлах;
    - удаление `branches-inspector-grid` и внешнего `selected-node-bar`.
  - Создать `./frontend/src/components/SettingsModal.tsx` (вкладки `Тайминги и выполнение` и `Модули исполнения и AI-супервизор`), `./frontend/src/components/MakeLeftSidebar.tsx` и встроенную панель `✨ AI-генератор сценариев (Grok + Пресеты)`.
  - Очистить `./frontend/src/components/DeviceScreenCanvas.tsx` (убрать `browser-url-bar` и `quick-url-chips`, компактно вписать экран смартфона в высоту окна `100vh`) и обновить `./frontend/src/App.tsx` + `./frontend/src/styles.css` под единый нескроллируемый дизайн `Make.com` (включая устранение гонки WebSocket `run.step.started` при запуске).
  - Прогнать `CI=true npm --prefix frontend test` (`9 passed`) и `CI=true npm --prefix frontend run build` (`OK`).

---

## Фаза 3: Боевая проверка на `http://127.0.0.1:8765/` с живым `Google Pixel 10a` и `grok-4.7`
- [x] **3.1:** Пересобрать статический бандл `frontend/dist` и перезапустить `phonefarm-local-physical.service`.
- [x] **3.2:** Проверить вживую через `grok-4.7` генерацию мульти-блочного сценария по русскому промпту (2 разных поиска в Google подряд с разными запросами `«курс BTC»` и `«погода Москва»`), убедиться в отсутствии пересечений линий на Canvas, работе перетаскивания узлов, попапа `⚙️ Настройки` и живого Автофокуса при выполнении на `Google Pixel 10a` (`16/16 COMPLETED`, `run_id = b4af387c-3af5-4fec-9ac1-fba49fdf3b5b`).
- [x] **3.3:** Зафиксировать отчет `./artifacts/18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md` и обновить `./conductor/tracks.md`.
