# Пошаговый план реализации Track 14 (`TDD Red -> Green -> Refactor -> Git Push`)

## Фаза 1. TDD-контракт (`Red`)
- [x] Написать TDD-тесты `backend/tests/test_track14_configurable_action_object_and_loops.py`:
  1. Проверка `ConfigurableActionSpec` и регистрации `universal_interaction` в `JsonBlockCatalog` и `ServiceRegistry`.
  2. Проверка принципа выключателя `toggle_like` (`state="on"` включает выключенный и не трогает включенный; `state="off"` выключает включенный и не трогает выключенный).
  3. Проверка компактного цикла `LoopGateStep` на сценарии **«TikTok: посмотреть 100 рилсов и пролайкать каждый»** (`repeat_count="100"`, `like_each="on"`): граф содержит всего `5` шагов, а `RunManager` реально выполняет все `100` итераций (`100` лайков и `100` свайпов) со статусом `completed` за `1.62 с` при `delay_scale=0.0`.
  4. Сквозная проверка цепочки **«Заполнить профиль -> Пройтись по страницам сайта»**.
- [x] Запустить `CI=true pytest` и подтвердить фазу `Red`.

## Фаза 2. Реализация `LoopGateStep` и `universal_interaction` (`Green`)
- [x] Добавить `LoopGateStep` (`action: "loop_gate"`) в `backend/src/phonefarm/domain/scenario.py`, `service_blocks.py` (`compile_block_pipeline` + `extract_scenario_graph`) и `backend/src/phonefarm/engine/runner.py`.
- [x] Создать `./blocks/universal_interaction.json` и `./backend/src/phonefarm/domain/configurable_action_blocks.py` (`ConfigurableActionSpec`, словарь площадок `TikTok / Shorts / VK / Web`, компилятор всех однотипных действий) и подключить в `service_blocks.py`.
- [x] Добавить эталонную сборку `./scenarios/10_blueprint_tiktok_reels_and_configurable_actions.yaml`.

## Фаза 3. Проверка качества и публикация (`Refactor -> Git Push`)
- [x] Прогнать `CI=true pytest`, `ruff check`, `mypy --strict` (`51/51`), отметить `[x]` в `plan.md` и `conductor/tracks.md`, закоммитить и запушить в `origin/main`.
