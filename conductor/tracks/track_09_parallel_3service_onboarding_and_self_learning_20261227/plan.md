# Пошаговый TDD-план Задачи 2 (`Track 09`: `track_09_parallel_3service_onboarding_and_self_learning_20261227`)

Связанная спецификация: `./spec.md`
Статус: **СТУПЕНИ 1–3 ЗАВЕРШЕНЫ (`2026-12-27`, `10/10` итераций `1.0000` с живой `grok-4.7`); СТУПЕНЬ 4 ОТЛОЖЕНА В ОБЩИЙ ЭТАП СТЕНДА**

---

## Ступень 1: Локально по TDD (`Red` — сначала падающие тесты)
- [x] **1.1 (`backend/tests/test_track09_parallel_3service_onboarding.py`):**
  - тест `OnboardingPersona`, предсохранения реквизитов `prepare_onboarding_credentials` / `mark_onboarding_verified` в `EntityVaultDB` и компиляции единого блока `adaptive_web_register` для `google.com`, `ya.ru`, `proton.me` (включая политику `skip_if_active` и чистую HITL-паузу `paused_operator` на защитном шаге);
  - тест параллельного мультипроцессного движка `ParallelServiceCalibrationEngine` (`strict_iterations=10`, `max_workers=3`):
    - параллельное исполнение `google.com`, `ya.ru`, `proton.me` в рабочих процессах;
    - строго 10 выполненных итераций (`len(report.iterations) == 10`);
    - строго монотонное неубывание метрики (`report.iterations[k].effective_score >= report.iterations[k-1].effective_score` для всех `k = 1..9`) с выходом на `1.0` (`3/3` сервиса);
    - запись как неудач (`total_failures > 0`), так и успехов (`total_successes > 0`) в `LlmExperienceStore` и сохранение выученных `step_overrides` в `EntityVaultDB`.
- [x] **1.2:** Запуск `pytest` с `CI=true` и подтверждение статуса `Red`.

## Ступень 2: Локальная реализация (`Green -> Refactor`) и реальный 10-итерационный прогон с `grok-4.7`
- [x] **2.1:** Расширение `EntityVaultDB` / `DomainProfileSpec` (`entity_vault.py`), `blocks/domain_profiles.json`, создание `blocks/adaptive_web_register.json`, компилятора `build_adaptive_web_register_steps` (`onboarding_blocks.py` + `service_blocks.py`) и сборка сценария `scenarios/06_blueprint_parallel_3service_onboarding.yaml`.
- [x] **2.2:** Реализация параллельного мультипроцессного контура калибровки и самообучения `backend/src/phonefarm/engine/parallel_calibration.py` + CLI-скрипта `scripts/run_parallel_3service_calibration.py`.
- [x] **2.3:** Выполнение реального 10-итерационного параллельного прогона (`Google + Яндекс ID + Proton` в 3 параллельных процессах с живой моделью `grok-4.7` на `apiai.cods.live`: кривая `0.1000 -> 0.2500 -> 0.4000 -> 0.6500 -> 0.9000 -> 1.0000 (IT 6..10)`, `68` записей опыта `+45` успехов / `23` неудач), сохранение отчёта `./artifacts/24_PARALLEL_3SERVICE_10ITER_SELF_LEARNING_REPORT.md`.
- [x] **2.4:** Полная верификация с `CI=true`: `pytest` (`107/107 passed`), `ruff check` (`All checks passed!`), `mypy --strict` (`0` ошибок в `42` модулях), `vitest` (`17/17 passed`), `npm run build` (`dist/` собран).

## Ступень 3: Фиксация в Git (`Commit & Push`)
- [x] **3.1:** Проверка `git status`, тематический коммит и `git push origin main`.

## Ступень 4: Боевой стенд (`отложена в общий финальный этап`)
- [ ] **4.1:** Боевой выкат на `10.10.31.244` (`Pixel 10a`) при подключении к офисной сети.
