# Пошаговый TDD-план Задачи 4 (`Track 11`: `track_11_hands_free_web_and_social_actions_20261227`)

Связанная спецификация: `./spec.md`
Статус: **СТУПЕНИ 1–3 ЗАВЕРШЕНЫ (`2026-12-27`, `112/112 passed`); СТУПЕНЬ 4 ОТЛОЖЕНА В ОБЩИЙ ЭТАП СТЕНДА**

---

## Ступень 1: Локально по TDD (`Red` — сначала падающие тесты)
- [x] **1.1 (`backend/tests/test_track11_hands_free_web_and_social_actions.py`):**
  - тест конвейера `hands_free_web_actions`: `feed_scroll_and_read` (скролл ленты до целевого поста), `leave_like` (постановка лайка + идемпотентный пропуск уже активного лайка), `leave_reaction` (прямой чип и открытие палитры реакций долгим удержанием `human_long_press` для выбора `🔥`), `write_and_post_comment` (ввод текста комментария с `verify_text_applied=True`, автоподстановка Email из `EntityVaultDB` в поля WordPress `#author`/`#email`, отправка `#submit` и проверка опубликованного текста / статуса модерации + HITL `paused_operator` на антиспам-шлюзе);
  - тест параллельной 10-итерационной калибровки `ParallelSocialActionsCalibrationEngine` на 3 сайтах в 3 параллельных процессах (`wp-blog.example.org`, `news-feed.example.org`, `community-hub.example.org`) с монотонным улучшением до `1.0` и записью успехов/неудач в `LlmExperienceStore`.
- [x] **1.2:** Запуск `pytest` с `CI=true` и подтверждение статуса `Red`.

## Ступень 2: Локальная реализация (`Green -> Refactor`)
- [x] **2.1:** Создание JSON-блока `blocks/hands_free_web_actions.json`, компилятора `backend/src/phonefarm/domain/social_interaction_blocks.py`, подключение в `service_blocks.py`.
- [x] **2.2:** Реализация параллельного 3-сайтового 10-итерационного калибратора `backend/src/phonefarm/engine/social_calibration.py` и сборка эталонного сценария `scenarios/08_blueprint_hands_free_feed_reactions_and_comments.yaml`.
- [x] **2.3:** Полная проверка с `CI=true`: `pytest` (`112/112 passed`), `ruff check` (`All checks passed!`), `mypy --strict` (`0` ошибок в `46` модулях), `vitest` (`17/17 passed`), `npm run build` (`dist/` собран).

## Ступень 3: Фиксация в Git (`Commit & Push`)
- [x] **3.1:** Обновление `plan.md` и `conductor/tracks.md`, аудит секретов, коммит и `git push origin main`.

## Ступень 4: Боевой стенд (`отложена в общий финальный этап`)
- [ ] **4.1:** Выкат на стенд `10.10.31.244` (`Pixel 10a`) при подключении к офисной сети.
