# Пошаговый план реализации Track 16 (`TDD Red -> Green -> Refactor -> Git Push`)

## Фаза 1. TDD-контракт Backend и Frontend (`Red`)
- [x] Написать Backend TDD-тесты `backend/tests/test_track16_chat_scenario_architect.py` (живой PostgreSQL `ScenarioChatStore`, многошаговый диалог `create -> refine -> recreate`, живая генерация/валидация с LLM и фолбэком по Базе Знаний, а также пересоздание сценария налету с горячей заменой активного прогона `auto_start_run=True`).
- [x] Написать Frontend TDD-тесты `frontend/tests/Track16ScenarioChat.test.tsx` (открытие Чат-архитектора в Make Studio, диалог `create -> refine`, отображение карточек изменений, переключение в режим `recreate` и кнопка «⚡ Пересоздать и запустить налету»).
- [x] Запустить `CI=true pytest` и `CI=true npm test` и подтвердить фазу `Red`.

## Фаза 2. Реализация Backend и Frontend Чат-архитектора (`Green`)
- [x] Реализовать `backend/src/phonefarm/ai/scenario_chat.py` (`ScenarioChatStore` на PostgreSQL 17 + `ChatScenarioArchitect`) и подключить эндпоинты `/api/ai/scenario-chat` в `backend/src/phonefarm/api/app.py`.
- [x] Добавить типы и методы `sendScenarioChat`, `listScenarioChats`, `getScenarioChat`, `deleteScenarioChat` в `frontend/src/types/protocol.ts` и `frontend/src/api/client.ts`.
- [x] Реализовать компонент `frontend/src/components/ScenarioChatPopover.tsx` и интегрировать его в `ScenarioFlowCanvas.tsx`, `App.tsx` и `styles.css` с полным сохранением совместимости со всеми существующими тестами Make Studio.

## Фаза 3. Проверка с живой LLM `grok-4.7`, сборка и публикация (`Refactor -> Git Push`)
- [x] Выполнить живую проверку `ChatScenarioArchitect` через реальный шлюз `apiai.cods.live` (`grok-4.7`) + PostgreSQL `127.0.0.1:5439` на 3 эталонных запросах владельца и диалоговом пересоздании (`TURN1 create 100 reels -> TURN2 refine 30 reels & likes OFF -> TURN3 recreate register + read_latest_article + post_comment`).
- [x] Прогнать весь тест-сьют проекта (`pytest 129/129`, `ruff check`, `mypy --strict 53/53`, `vitest 18/18`, `npm run build`), отметить `[x]` в `plan.md` и `conductor/tracks.md`, закоммитить и запушить в `origin/main`.
