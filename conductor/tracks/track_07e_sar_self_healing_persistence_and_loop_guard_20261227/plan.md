# Пошаговый TDD-план Задачи 1 (`Track 07.E`: `track_07e_sar_self_healing_persistence_and_loop_guard_20261227`)

Связанная спецификация: `./spec.md`
Статус: **СТУПЕНИ 1–3 ЗАВЕРШЕНЫ НА 100% (`2026-12-27`, Ступень 4 в общем финальном выкате)**

---

## Ступень 1: Локально по TDD (`Red` — сначала падающие тесты)
- [x] **1.1 (`backend/tests/test_track07e_patch_persistence_and_loop_guard.py`):**
  - тест `LlmExperienceStore` + `MonotonicImprovementRatchet`: запись успехов и неудач в SQLite WAL, генерация few-shot памяти `verified_successes / forbidden_failures` в промпт `AiSupervisorAdvisor`, блокировка повторно предложенного провального селектора и монотонный откат регрессионного шага (`effective_score[k] >= effective_score[k-1]`);
  - тест `Verified Selector Patch Persistence & Rollback`: успешный `patch_step_and_retry` переходит в `status="persisted"`, сохраняется в `EntityVaultDB` (`domain_profiles`) и подхватывается компилятором `service_blocks.py` без AI; неуспешный патч откатывается (`status="rolled_back"`) и попадает в `failures`, не загрязняя `domain_profiles`;
  - тест `Stuck Screen / Loop Guard` (`compute_screen_signature`): при неизменном зависшем экране цикл прерывается без лишних вызовов LLM;
  - тест `Post-Type Field Verification` (`verify_text_applied=True`): однократный повтор фокуса и ввода при потере фокуса на `EditText` + корректный пропуск повтора для маскированных полей пароля (`••••••`) + `GET /api/ai/experience`.
- [x] **1.2:** Запуск `CI=true uv run --project backend pytest backend/tests/test_track07e_patch_persistence_and_loop_guard.py` и подтверждение фазы `Red`.

## Ступень 2: Локальная реализация (`Green -> Refactor`)
- [x] **2.1 (`backend/src/phonefarm/ai/experience.py`):** реализация `LlmExperienceStore`, `ExperienceOutcomeRecord`, `ExperienceSummary`, `MonotonicImprovementRatchet`.
- [x] **2.2 (`backend/src/phonefarm/ai/advisor.py`):** интеграция `LlmExperienceStore` в `AiSupervisorAdvisor` (инъекция накопленных успехов/неудач в промпт и защита от повторных провальных селекторов).
- [x] **2.3 (`backend/src/phonefarm/engine/incidents.py` + `runner.py` + `api/app.py`):**
  - `compute_screen_signature` и `Loop Guard` в `ScenarioRunner`;
  - сохранение подтверждённых патчей (`persisted`) в `EntityVaultDB.save_domain_step_override(...)` и откат неуспешных (`rolled_back`) с записью в `LlmExperienceStore`;
  - `verify_text_applied` в `HumanTypeStep` и маршрут `GET /api/ai/experience`.
- [x] **2.4:** Полная проверка с `CI=true`: `pytest` (`105/105 passed`), `ruff check` (`All checks passed!`), `mypy --strict` (`40/40 clean`), `vitest` (`17/17 passed`), `npm run build` (`dist/` собран).

## Ступень 3: Фиксация в Git (`Commit & Push`)
- [x] **3.1:** Проверка отсутствия секретов (`git status`), тематический коммит и `git push origin main`.

## Ступень 4: Боевой стенд (`отложена в общий финальный этап по решению владельца`)
- [ ] **4.1:** Выкат на `10.10.31.244` (`Pixel 10a`) вместе с остальными задачами при подключении к офисной сети.
