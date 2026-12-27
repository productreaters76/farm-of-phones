# Пошаговый TDD-план Трека 07.C (`Domain Guard САР, сверка координат CLS после паузы Фиттса и подсказка AI-супервизору`): `track_07c_domain_guard_cls_and_ad_hijack_20261227`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (`2026-12-27`)**

---

## Фаза 1: Красные TDD-тесты (`Red`, `Shared Core`)
- [x] **1.1:** Создан тестовый набор `./backend/tests/test_domain_guard_and_cls_tap.py` (`6/6 PASS`), проверяющий все 3 контура защиты:
  1. **Повторная сверка координат после паузы Фиттса (`CLS` в `_perform_motorized_tap`):** во время паузы `fitts_ms` рекламный блок сдвигает кнопку `Login` вниз (старые координаты указывают на баннер); движок перечитывает свежие `bounds` перед самым касанием и нажимает строго по новым координатам кнопки без попадания в рекламу.
  2. **Domain Guard с возвратом `back` и повтором шага:** клик по кнопке перехватывается рекламой и уводит `com.android.chrome:id/url_bar` на `https://datewhirl.com/land/sp/99ccc677/?gclid=EAIa...` (а также кейсы с `doubleclick.net` и чужим доменом без `gclid=`); контур САР мгновенно фиксирует перехват, нажимает `back`, убеждается в возврате на `service_domain` и успешно повторяет шаг без вызова AI на чужом лендинге.
  3. **Domain Guard с резервным возвратом на `login_url`:** если `press_key("back")` не возвращает браузер с рекламного сайта на `service_domain`, контур САР автоматически выполняет повторный переход на `login_url` блока (`launch_app`), заново вводит очищенные перезагрузкой поля блока и доводит вход до успешного завершения.
  4. **Domain Guard при отложенном редиректе на следующем шаге (`verify_logged_in`):** если рекламный редирект в `id=url_bar` завершился уже после перехода к `assert_element`, датчик не ждёт весь таймаут на чужом сайте, возвращает браузер назад и повторяет перехваченный клик.
  5. **Промпт и действие возврата AI-супервизора (`AiSupervisorAdvisor`):** подтверждена передача `target_service_domain`, `current_url_bar`, флага `domain_hijack_detected` и жёсткого правила возврата в `system_prompt` / `user_prompt`, а также сквозное исполнение действия `"navigate_back_and_retry"` в `ScenarioRunner`.

## Фаза 2: Реализация в Общем Ядре и синхронизация типов Дашборда (`Green`)
- [x] **2.1:** Реализованы в `./backend/src/phonefarm/engine/incidents.py`:
  - `clean_omnibox_url_text`, `extract_browser_url_bar`, `extract_url_bar_from_visible_summary`, `DomainHijackVerdict`, `inspect_domain_hijack`;
  - действие `"navigate_back_and_retry"` в `IncidentDecisionAction` / `IncidentAdviceAction`;
  - поля `service_domain`, `current_url_bar`, `domain_hijack_reason` в `ScenarioIncident` и `IncidentStore.record_incident`.
- [x] **2.2:** Реализованы в `./backend/src/phonefarm/engine/runner.py`:
  - повторная сверка `bounds` после паузы Фиттса в `_perform_motorized_tap` и перед фокусирующим тапом в `HumanTypeStep` (`_refresh_node_bounds_after_fitts`) с проверкой `is_protected_security_widget` и маскированием связанных `credential_binding`-переменных в логах ввода;
  - пост-кликовая и потоковая проверка `Domain Guard` (`DomainHijackError`) и автовосстановление (`_execute_browser_back_or_reopen_login_url`: `back` -> при необходимости повторное открытие `login_url` -> повтор шага) с защитой от зацикливания (`_MAX_DOMAIN_GUARD_RETRIES = 2`);
  - исполнение решения AI-супервизора `"navigate_back_and_retry"`.
- [x] **2.3:** Обновлён `./backend/src/phonefarm/ai/advisor.py` (правило `DOMAIN GUARD RULE` в промптах `advise_with_context` и `verify_block_outcome`, контекст `target_service_domain` / `current_url_bar` и обработка `"navigate_back_and_retry"`) и синхронизирован тип `IncidentDecisionAction` во фронтенде (`./frontend/src/types/protocol.ts`, `./frontend/src/components/IncidentHistoryPanel.tsx`, `./frontend/src/styles.css`).

## Фаза 3: Полная локальная верификация (`CI=true`) и документация
- [x] **3.1:** Пройдены с `CI=true`: `pytest` (`93 passed`), `ruff check` (`All checks passed!`), `mypy --strict` (`Success: no issues found in 38 source files`), `vitest` (`6/6 files, 16/16 tests passed`) и `npm run build` (`tsc --noEmit && vite build`).
- [x] **3.2:** Обновлены статусы в `./plan.md` и `./conductor/tracks.md`.
