# Пошаговый план реализации Track 15 (`TDD Red -> Green -> Refactor -> Git Push`)

## Фаза 1. TDD-контракт (`Red`)
- [x] Написать TDD-тесты `backend/tests/test_track15_system_knowledge_base.py`:
  1. Проверка полноты `PhoneFarmKnowledgeBase.snapshot()` (все сервисные и управляющие модули, инварианты безопасности, правила композиции `current` и `LoopGateStep`, золотые рецепты, домены из PostgreSQL `EntityVaultDB` и опыт из `LlmExperienceStore`).
  2. Проверка нулевой утечки секретов: реальный пароль из PostgreSQL `EntityVaultDB` гарантированно отсутствует и в `snapshot()`, и в сгенерированных `(system_prompt, user_prompt)`.
  3. Проверка генерации промптов `build_scenario_architect_prompts` в режимах `create`, `refine`, `recreate` и семантического синтезатора Базы Знаний на всех 3 эталонных пользовательских кейсах (TikTok 100 рилсов + лайк; Регистрация на сайте + последняя статья + комментарий; Вход на сайт + заполнение профиля + обход страниц) + доработка в диалоге.
  4. Проверка наличия документа `./artifacts/25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md` и эндпоинта `GET /api/ai/knowledge-base`.
- [x] Запустить `CI=true pytest` и подтвердить фазу `Red`.

## Фаза 2. Реализация Базы Знаний и документации (`Green`)
- [x] Создать фундаментальный документ `./artifacts/25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md`.
- [x] Реализовать `./backend/src/phonefarm/ai/knowledge_base.py` (`PhoneFarmKnowledgeBase`, DTO-модели, построитель промптов LLM и семантический компилятор намерений).
- [x] Интегрировать `PhoneFarmKnowledgeBase` в `AiScenarioGenerator` (`scenario_generator.py`) и опубликовать `GET /api/ai/knowledge-base` в `api/app.py`.

## Фаза 3. Проверка качества и публикация (`Refactor -> Git Push`)
- [x] Прогнать `CI=true pytest`, `ruff check`, `mypy --strict` (`52/52`), отметить `[x]` в `plan.md` и `conductor/tracks.md`, закоммитить и запушить в `origin/main`.
