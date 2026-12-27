# Спецификация Трека 07.C (`Domain Guard САР, повторная сверка координат CLS после паузы Фиттса и защита AI-супервизора от рекламных перехватов`): `track_07c_domain_guard_cls_and_ad_hijack_20261227`

Дата фиксации: `2026-12-27`
Связанные документы:
- `./plan.md`
- `../../../AGENTS.md`
- `../../../artifacts/21_AUTOMATIC_CONTROL_SYSTEMS_FEEDBACK_RESEARCH.md`
- `../../../artifacts/22_MODULAR_JSON_BLOCKS_3TIER_AI_AND_CORRECTNESS_REPORT.md`

---

## 1. Инженерная постановка проблемы

По результатам живого прогона сборки `05_blueprint_adaptive_multi_service_login.yaml` на стенде `Pixel 10a` (`run_id: eb436465-8d76-4335-b960-40e9eafe82f3`) выявлен класс сбоев перехвата клика динамической рекламой (`Google AdSense Auto Ads` / CLS):
1. Во время биометрической паузы закона Фиттса (`fitts_ms`) в `_perform_motorized_tap` на веб-странице (`automationexercise.com/login`) может дозагрузиться или сдвинуться рекламный блок (Cumulative Layout Shift, CLS), либо плавающий баннер перекрывает старые координаты кнопки.
2. Касание по устаревшим координатам попадает в рекламный баннер и вызывает редирект в мобильном Chrome (`com.android.chrome:id/url_bar`) на посторонний рекламный домен или трекинговый URL (`gclid=`, `dclid=`, `doubleclick`, `googlesyndication.com`, `googleadservices.com`, например `datewhirl.com/land/...?gclid=...`).
3. Без детерминированного датчика домена контур САР ожидает элементы целевого сервиса на чужом лендинге и передаёт инцидент AI-супервизору Уровня 2, который без явного правила и действия возврата может пытаться нажимать кнопки на чужом сайте (например, выбор языка лендинга).

---

## 2. Архитектурные требования (`Shared Core`, 100% одинаково для Направлений А и Б)

### 2.1. Domain Guard (защита целевого домена в контуре САР)
- Если у блока/шага задан целевой `service_domain` (например, `automationexercise.com`, `google.com`, `ya.ru`, `proton.me`), датчик `extract_browser_url_bar` извлекает текущий URL из адресной строки браузера (`id=url_bar` / `mozac_browser_toolbar_url_view` / `location_bar_edit_text` с очисткой невидимых Unicode-маркеров направления, а при работе в виртуальном Chromium CDP без узла `url_bar` — из HTTP(S) `activity_name`).
- Функция `inspect_domain_hijack(current_url, expected_service_domain)` фиксирует перехват клика рекламой в двух случаях:
  1. В URL присутствуют рекламные трекинговые маркеры (`gclid=`, `dclid=`, `gclsrc=`, `gbraid=`, `wbraid=`, `doubleclick`, `googlesyndication.com`, `googleadservices.com`, `adservice.google.`, `/aclk?`).
  2. Нормализованный домен открытой страницы (`normalize_service_domain`) не совпадает с целевым `service_domain` (и не является его поддоменом или доверенным техническим доменом SSO-синхронизации).
- Проверка выполняется:
  - сразу после клика (`human_tap`, `scroll_to_element` с `tap_when_found=True`);
  - при опросе иерархии в `wait_for_element` и `scroll_to_element` (чтобы мгновенно перехватывать отложенные рекламные редиректы без ожидания полного `timeout_ms` и исключить ввод учётных данных на чужом домене).
- При срабатывании `Domain Guard` контур САР Уровня 1 (до вызова AI, с ограничением числа автопопыток во избежание бесконечных циклов):
  1. Фиксирует перехват клика рекламой в журнале запуска.
  2. Выполняет системный возврат `press_key("back")` и перепроверяет `url_bar`.
  3. Если `back` не вернул браузер на целевой `service_domain` (например, многошаговый редирект или новая вкладка), выполняет прямой повторный переход на `login_url` блока (`launch_app`).
  4. Повторяет целевой шаг (а если перехват обнаружился на шаге пост-проверки сразу после клика, либо перезагрузка `login_url` очистила ранее заполненные поля блока — возвращается к соответствующему шагу клика/ввода внутри блока).

### 2.2. Повторная сверка координат после паузы Фиттса (защита от CLS)
- В `_perform_motorized_tap` (`backend/src/phonefarm/engine/runner.py`) непосредственно после `scaled_sleep_ms(fitts_ms)` и `checkpoint()`, перед синтезом траектории касания `synthesize_tap(...)`:
  - запрашивается свежий снимок `request_hierarchy()`;
  - целевой элемент перечитывается по `refresh_selector` (либо по идентификаторам исходного узла) с повторной проверкой `is_protected_security_widget`;
  - если `bounds` элемента изменились за время `fitts_ms` из-за дозагрузки рекламы (CLS), касание выполняется строго по свежим координатам `bounds` с записью предупреждения о компенсации CLS в журнал прогона.
- Аналогичная сверка `bounds` после паузы Фиттса выполняется перед фокусирующим касанием в `HumanTypeStep`.

### 2.3. Правило Domain Guard и действие возврата для AI-супервизора (Уровень 2)
- В `IncidentDecisionAction` и `IncidentAdviceAction` (`backend/src/phonefarm/engine/incidents.py`, `frontend/src/types/protocol.ts`) добавляется действие `"navigate_back_and_retry"`.
- `ScenarioIncident` обогащается полями `service_domain`, `current_url_bar` и `domain_hijack_reason`.
- В системный промпт и входной JSON-контекст `AiSupervisorAdvisor.advise_with_context` (`backend/src/phonefarm/ai/advisor.py`) добавляется жёсткая инструкция `Domain Guard`: если `url_bar` ушёл с целевого `service_domain` на посторонний/рекламный сайт, AI обязан выбрать возврат назад (`"navigate_back_and_retry"` или `"jump_to_step"` на шаг открытия `login_url`), и ему запрещено кликать по кнопкам чужого лендинга или патчить селекторы под чужой сайт.
- В `AiSupervisorAdvisor.verify_block_outcome` уточняется, что при открытом постороннем/рекламном домене в `id=url_bar` цель блока не может быть подтверждена (`verified: false`).
