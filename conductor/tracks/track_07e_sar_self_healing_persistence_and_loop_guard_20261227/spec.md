# Спецификация Задачи 1 (`Track 07.E`: `track_07e_sar_self_healing_persistence_and_loop_guard_20261227`)

## 1. Контекст и цель задачи
**Задача 1 (`Track 07.E`)** закладывает фундамент самообучающегося контура автоматического управления (**САР + LLM Self-Learning Memory**) перед запуском параллельной 10-итерационной отработки 3 сервисов (`Google + Яндекс ID + Proton` в **Задаче 2 / `Track 09`**).

По утверждённому владельцем регламенту:
- задачи выполняются строго по одной через **Ступень 1 (`Локально по TDD Red`) → Ступень 2 (`Реализация Green/Refactor`) → Ступень 3 (`Git Commit & Push`)**;
- **Ступень 4 (`Боевой стенд 10.10.31.244`)** выполняется общим финальным этапом при появлении сетевого доступа к офисному стенду.

## 2. Функциональные требования

### 2.1. База опыта самообучения модели LLM (`LlmExperienceStore` + `MonotonicImprovementRatchet`)
- Создать модуль `backend/src/phonefarm/ai/experience.py` с потоко- и процессо-безопасным SQLite WAL хранилищем (`./data/phonefarm_ai_experience.db`):
  - **Запись всех успехов и неудач (`ExperienceOutcomeRecord`):** фиксируются `service_domain`, `step_suffix`, `action_kind`, `outcome` (`"success"` | `"failure"`), `selector_json`, `screen_signature`, `detail_ru`, `iteration`, `score_before`, `score_after`.
  - **Контекст самообучения в промпте LLM (`build_prompt_memory`):** `AiSupervisorAdvisor` перед каждым вызовом LLM подтягивает для `(service_domain, step_suffix)` проверенные успешные паттерны (`verified_successes`) и список запрещённых провальных попыток (`forbidden_failures`), чтобы модель не повторяла старые ошибки и усиливала удачные решения.
  - **Детерминированный фильтр известных неудач (`is_selector_known_failed`):** если предложенный селектор ранее уже приводил к `"failure"` на том же `(service_domain, step_suffix)` и ни разу не подтверждался `"success"`, фильтр блокирует повтор провальной гипотезы.
  - **Монотонный затвор улучшений (`MonotonicImprovementRatchet`):** сравнивает метрику прохождения итерации `k` с лучшим достигнутым уровнем `best_score`; если кандидат-правка ухудшает метрику (`candidate_score < best_score`), затвор автоматически откатывает регрессионную правку, записывает её в `failures` и сохраняет предыдущее лучшее состояние, гарантируя `effective_score[k] >= effective_score[k-1]`.
  - **REST API мониторинга самообучения:** `GET /api/ai/experience` для просмотра накопленных успехов, неудач и динамики обучения по доменам.

### 2.2. Положительная и отрицательная обратная связь патчей (`Verified Patch Persistence & Rollback`)
- В `ScenarioRunner`:
  - Если шаг с применённым `patch_step_and_retry` (`ConfigOverrideRecord.status == "active"`) успешно выполняется без `DomainHijackError` и без экрана безопасности:
    - статус патча переводится в `"persisted"`;
    - вызывается `entity_vault.save_domain_step_override(domain, step_suffix, {"selector": patched_selector})`;
    - в `LlmExperienceStore` записывается `"success"`.
  - Если повтор шага с применённым патчем снова падает:
    - статус патча переводится в `"rolled_back"`, исходная конфигурация шага восстанавливается;
    - в `LlmExperienceStore` записывается `"failure"`, чтобы следующий запрос к LLM видел провальную попытку в `forbidden_failures`.

### 2.3. Проактивный детектор зацикливания экрана (`Stuck Screen / Loop Guard`)
- Функция `compute_screen_signature(hierarchy, ocr_texts=None)` формирует устойчивый хеш состояния экрана (`package_name + url_bar + видимые узлы`).
- Если на одном шаге при повторах сигнатура экрана остаётся неизменной сверх порога (`max_identical_screen_retries = 2`, т.е. `3` одинаковых застрявших снимка подряд без прогресса), `ScenarioRunner` прекращает дальнейшие запросы к LLM на этом шаге, записывает неудачу в `LlmExperienceStore` и изолирует блок (`isolate_and_continue`) либо переводит запуск в `paused_operator` / ошибку.

### 2.4. Верификация фактического заполнения поля (`Post-Type Field Verification`)
- При `step.post_check.verify_text_applied == True` в `HumanTypeStep` после отправки набора текста проверяется свежий снимок `ScreenHierarchyPayload`:
  - если целевой `EditText` (`editable=True`) остался пустым при непустом вводимом тексте, выполняется однократный повтор фокуса и набора;
  - если поле пусто и после повтора — выбрасывается `StepVerificationError` (блокируя отправку пустой формы и передавая управление контуру САР).
  - маскированные парольные поля (`•` / `*`) корректно распознаются как заполненные.

### 2.5. Железная граница безопасности (HITL для CAPTCHA / 2FA)
- Ни `LlmExperienceStore`, ни `AiSupervisorAdvisor`, ни `ScenarioRunner` никогда не сохраняют селекторы CAPTCHA/антибот-виджетов и не пытаются их обходить — при активном защитном виджете всегда используется чистая пауза `paused_operator`.
