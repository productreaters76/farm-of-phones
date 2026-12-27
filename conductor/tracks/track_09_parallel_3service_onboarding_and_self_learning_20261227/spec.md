# Спецификация Задачи 2 (`Track 09`: `track_09_parallel_3service_onboarding_and_self_learning_20261227`)

## 1. Контекст и цель задачи
По утверждённой владельцем проекта архитектуре три базовых сервиса (**`Google` (`google.com`)**, **`Яндекс ID` (`ya.ru` / `passport.yandex.ru`)** и **`Proton` (`proton.me` / `account.proton.me`)**) имеют единую структуру ассистивной регистрации и закрепления сессии и должны отрабатываться **параллельно в нескольких процессах** на едином замкнутом алгоритме обратной связи (**строго 10 итераций**) с постоянным самообучением модели LLM (`LlmExperienceStore`) и монотонным улучшением от шага к шагу (`MonotonicImprovementRatchet`).

## 2. Функциональные требования

### 2.1. Единый алгоритм ассистивной регистрации (`adaptive_web_register`) и профиль персоны в `EntityVaultDB`
1. **Расширение `DomainProfileSpec` и `EntityVaultDB` (`entity_vault.py`):**
   - Добавить поля регистрационного профиля домена: `default_register_url`, `email_suffix`, `requires_identity_step`, `requires_password_confirm`, `entry_register_button_selectors`, `first_name_input_selectors`, `last_name_input_selectors`, `register_username_input_selectors`, `register_password_input_selectors`, `register_password_confirm_selectors`, `register_next_button_selectors`, `register_terms_selectors`.
   - Добавить модель `OnboardingPersona` (`first_name`, `last_name`, `username_seed`, `birth_day`, `birth_month`, `birth_year`) и методы `EntityVaultDB.prepare_onboarding_credentials(...)` (мгновенное предсохранение логина и пароля за `device_id` со статусом `pending_verification` **до** отправки формы, чтобы реквизиты никогда не терялись на паузе оператора) и `mark_onboarding_verified(device_id, service_domain)`.
2. **Модульный JSON-блок `blocks/adaptive_web_register.json` и компилятор в `service_blocks.py`:**
   - Единый графовый конечный автомат регистрации для `google.com`, `ya.ru`, `proton.me` (и последующего расширения на `WordPress` в `Track 10`):
     - проверка уже активной сессии (`session_policy: skip_if_active`) на стартовой развилке — мгновенный пропуск регистрации за 1 шаг, если аккаунт уже авторизован на устройстве;
     - переход к регистрации (`entry_register_button_selectors`), ввод имени/фамилии (для сервисов с `requires_identity_step=True`), ввод логина, двойной ввод пароля с проверкой `verify_text_applied=True`, скрытие `Gboard`, отправка формы;
     - **строгая граница безопасности HITL (`paused_operator`):** при появлении экрана подтверждения номера, SMS/email-кода или CAPTCHA сценарий никогда не пытается обходить защиту, а чисто встаёт на паузу `pause_for_operator` для участия человека в видимом UI Веб-дашборда, после чего принимает условия сервиса и подтверждает вход.
   - Эталонный сценарий `scenarios/06_blueprint_parallel_3service_onboarding.yaml`.

### 2.2. Параллельный мультипроцессный контур обратной связи на 3 сервиса (`ParallelServiceCalibrationEngine`, строго 10 итераций)
1. **Истинный параллелизм в отдельных процессах ОС (`ProcessPoolExecutor` / `spawn`, `max_workers=3`):**
   - На каждой итерации `k = 1..10` одновременно в 3 параллельных рабочих процессах запускаются прогоны регистрации, HITL-границы и проверки повторной сессии `skip_if_active` для `google.com`, `ya.ru` и `proton.me`.
2. **Замкнутая петля обратной связи («Сбор проблем → Возврат в начало → Правки + Самообучение LLM → Повторный запуск»):**
   - После завершения параллельной тройки собираются все отказы, несовпавшие селекторы, задержки фокуса, CLS-сдвиги и рекламные редиректы по всем 3 сервисам.
   - Все неудачи (`outcome="failure"`) и подтверждённые успехи (`outcome="success"`) записываются в постоянную SQLite WAL базу самообучения `LlmExperienceStore`.
   - Собранные проблемы вместе с контекстом памяти `LlmExperienceStore.build_prompt_memory(...)` (`verified_successes` + `forbidden_failures`) подаются в оптимизатор обратной связи с моделью LLM (`grok-4.7` через `apiai.cods.live`, с безопасной валидацией селекторов и детерминированным резервом), который формирует пакет обновлений `step_overrides` для следующей итерации `k+1`.
3. **Строго 10 итераций и монотонный затвор (`MonotonicImprovementRatchet`):**
   - Цикл выполняет **строго 10 итераций (`iterations=10`)** без досрочного обрыва: на ранних итерациях устраняются расхождения селекторов и переходов, на последующих — закрепляются защита от регрессий, устойчивость к CLS/редиректам, предсохранение реквизитов в `EntityVaultDB` и мгновенный пропуск активной сессии `skip_if_active`.
   - На каждом шаге `k = 1..10` `MonotonicImprovementRatchet` гарантирует инвариант **`effective_score[k] >= effective_score[k-1]`**: если любая кандидат-правка ухудшает метрику хотя бы одного сервиса, она автоматически откатывается и заносится в `forbidden_failures`.

## 3. Критерии приёмки Задачи 2 (Ступени 1–3)
1. **Ступень 1 (`TDD Red`):** написаны падающие тесты `backend/tests/test_track09_parallel_3service_onboarding.py`.
2. **Ступень 2 (`Green -> Refactor` + Реальный 10-итерационный параллельный прогон):**
   - выполнен реальный 10-итерационный параллельный запуск 3 процессов (`Google + Яндекс ID + Proton`) с живым AI-шлюзом `apiai.cods.live` (`grok-4.7`), записью успехов/неудач в `LlmExperienceStore`, обновлением `blocks/domain_profiles.json` и фиксацией полного отчёта `./artifacts/24_PARALLEL_3SERVICE_10ITER_SELF_LEARNING_REPORT.md`;
   - все проверки (`pytest`, `ruff check`, `mypy --strict`, `vitest`, `npm run build`) пройдены на `100%`.
3. **Ступень 3 (`Git Commit & Push`):** все изменения и отчёт отправлены в `origin/main` без секретов.
