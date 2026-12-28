# Отчёт о реализации очереди v3.0 (Треки 18–21): Пошаговая LLM-перепроверка экрана, Атомарные JSON-пресеты в PostgreSQL, Причинно-следственное Дерево Действий (`ServiceActionTree`) и `LLM Skills`

**Дата приёмки:** `2026-12-28`  
**Ветка и репозиторий:** `main -> origin/main` (`git@github.com:productreaters76/farm-of-phones.git`)  
**Версия ядра оркестратора:** `v0.10.0` (`PhoneFarmKnowledgeBase v3.0`, `PostgreSQL 17`)

---

## 1. Инженерная диагностика сбоя линейного прохода на мобильном `https://nordelvpn.com`

Аудит живого мобильного DOM и журналов прогона сценария на `https://nordelvpn.com` выявил **4 корневые архитектурные причины**, из-за которых линейный сценарий формально завершался без падения, но фактически не проходил регистрацию и вход:

1. **Скрытая навигация за закрытым мобильным бургер-меню `☰` (`aria-label="Open navigation"`):**
   - На мобильном экране (`Google Pixel 10a`, `1080×2424`) на главной странице `https://nordelvpn.com/` ссылки **`Sign in`** (`/login.html`) и **`Create account`** (`/create-account.html`) физически скрыты внутри закрытого выдвижного меню (`drawer`), пока не нажата кнопка **`☰`**.
   - Линейный шаг поиска кнопки `Create account` / `Sign in` не находил её на главной странице и не проверял наличие родительского бургер-меню `☰`.
2. **Молчаливый пропуск шагов с `optional: true` и `default_goto` при отсутствии самой формы:**
   - В прежнем контуре универсальной формы шаги ввода `Email`, `Password`, `Confirm Password` имели `optional: true` для переносимости между разными сайтами.
   - Когда переход на `/create-account.html` не состоялся и на экране оставался лендинг (`0` открытых полей формы), движок молча пропускал все поля по `optional: true` без вызова LLM-перепроверки.
3. **Стартовая фаза загрузки `data-page-boot="pending"`:**
   - Страницы `nordelvpn.com` рендерят первичный загрузочный каркас до гидратации интерактивного меню и формы.
4. **Поля формы без `id`/`name` с привязкой к соседнему `<label>` / `placeholder` и чекбоксу условий:**
   - На `/create-account.html` поля привязаны к визуальным подписям `<label>` (`Email`, `Display name`, `Password`, `Confirm password` / `password-confirmation`) и обязательному согласию `accept_terms` перед кнопкой отправки.

---

## 2. Архитектура решения v3.0 (`Track 18 -> Track 21`)

Вместо слепого линейного исполнения внедрён **замкнутый причинно-следственный контур управления по живым слепкам экрана** с двухфазным обучением в PostgreSQL:

```mermaid
flowchart TD
    S0["Перед КАЖДЫМ шагом сценария: живой слепок экрана (UiTree + PFVF)"] --> G["LiveStepPreCheckGuard (Track 19)"]
    G -->|"Цель уже выполнена"| SKIP["Умный пропуск шага"]
    G -->|"Элемент видим и разблокирован"| EXEC["Биометрическое действие (/dev/uinput + Gboard)"]
    G -->|"Элемент скрыт / 0 полей формы на экране"| MAP{"Есть проверенная карта в PostgreSQL ServiceMapStore?"}
    MAP -->|"Да (2-й+ прогон: fast_mapped_run)"| TREE["Мгновенная подстановка цепочки родителей из ServiceActionTree (0 вызовов LLM)"]
    MAP -->|"Нет или сменилась вёрстка (1-й прогон: recon_first_run)"| LLM["AI-супервизор + 6 LLM Skills + DynamicScenarioRebuilder"]
    TREE --> SPLICE["Врезка атомарных JSON-пресетов (☰ -> Create account -> Поля) налету"]
    LLM --> SPLICE
    SPLICE --> EXEC
    EXEC --> REC["ContinuousSnapshotRecorder -> PostgreSQL ActionPresetVault + ServiceMapStore"]
```

---

### Трек 18 (`0b3ab0f`) — Атомарные переконфигурируемые JSON-пресеты и хранилище `ActionPresetVault` в PostgreSQL
- **Код и каталог:** [action_presets.py](../backend/src/phonefarm/domain/action_presets.py), [atomic_presets_catalog.json](../blocks/atomic_presets_catalog.json), [v3_routes.py](../backend/src/phonefarm/api/v3_routes.py), [test_track18_atomic_json_presets_and_pg_vault.py](../backend/tests/test_track18_atomic_json_presets_and_pg_vault.py).
- Введён контракт `AtomicActionPreset` (`schema_version = "phonefarm.preset.v1"`) для минимальных атомарных действий:
  - `open_url`, `open_navigation_drawer` (`☰`), `tap_target`, `find_and_scroll`, `focus_and_type`, `toggle_checkbox`, `wait_screen_ready`, `press_key`, `operator_gate` (`HITL` для CAPTCHA/2FA).
- Каждый пресет несёт **причинно-следственные атрибуты**:
  - `requires_capability` (какое условие должно быть открыто до шага, например `nav_drawer_open` или `auth_authenticated`);
  - `unlocks_capabilities` (какие дочерние возможности открывает этот шаг).
- В сценарии (`ScenarioDefinition.presets`) пресеты хранятся прямо внутри JSON/YAML сценария, а после верифицированного прохождения автоматически сохраняются в PostgreSQL (`json_action_presets` и `scenario_preset_snapshots`, фильтрация всех секретов).
- Открыты REST-ручки `GET /api/presets`, `POST /api/presets` и `GET /api/presets/bundles`.

---

### Трек 19 (`b1c38be`) — Пошаговая LLM-перепроверка слепка экрана (`LiveStepPreCheckGuard`) и пересборка налету (`DynamicScenarioRebuilder`)
- **Код и тесты:** [precheck.py](../backend/src/phonefarm/engine/precheck.py), [universal_auth_blocks.py](../backend/src/phonefarm/domain/universal_auth_blocks.py), [advisor.py](../backend/src/phonefarm/ai/advisor.py), [runner.py](../backend/src/phonefarm/engine/runner.py), [test_track19_live_precheck_and_nordelvpn_burger_rebuild.py](../backend/tests/test_track19_live_precheck_and_nordelvpn_burger_rebuild.py).
- **Строгий запрет молчаливого пропуска закрытой формы:** если шаг пытается ввести данные в форму (`Email`, `Password`, `Confirm password`), а на текущем экране `0` редактируемых полей формы — `optional: true` **блокируется от пропуска**, и запускается причинно-следственное восстановление маршрута.
- **Автораскрытие мобильного бургер-меню `☰`:** при отсутствии целевой кнопки (`Create account` / `Sign in`) `LiveStepPreCheckGuard` обнаруживает закрытую кнопку навигации (`☰`, `Open navigation`, `Menu`, `drawer`) и через `DynamicScenarioRebuilder` налету врезает перед текущим шагом цепочку пресетов:
  1. `open_navigation_drawer` (раскрытие `☰`);
  2. `tap_target` (нажатие открывшейся кнопки `Create account` или `Sign in`);
  3. `wait_screen_ready` (ожидание снятия `data-page-boot` и появления полей формы).
- **Семантический поиск полей без `id`:** `resolve_semantic_form_node()` сопоставляет `<input>`/`EditText` по соседнему заголовку `<label>` выше или левее поля, `placeholder`, `aria-label`, порядку полей пароля (`Password` vs `Confirm password`) и чекбоксу `accept_terms`.

---

### Трек 20 (`a92285b`) — Постоянные слепки экранов, Дерево Действий Сервиса (`ServiceActionTree`) и двухфазная карта в PostgreSQL
- **Код и тесты:** [service_map.py](../backend/src/phonefarm/engine/service_map.py), [v3_routes.py](../backend/src/phonefarm/api/v3_routes.py), [test_track20_snapshot_explorer_and_fast_service_map.py](../backend/tests/test_track20_snapshot_explorer_and_fast_service_map.py).
- **Причинно-следственное Дерево Действий (`ServiceActionTree`):** каждое действие на сайте моделируется как узел/ребро дерева возможностей, где нельзя нажать скрытый дочерний элемент, пока не выполнен родительский шаг:

```mermaid
flowchart LR
    ROOT["Главная страница nordelvpn.com (capabilities: landing)"] -->|"Пресет: open_navigation_drawer (☰)"| DRAWER["Открыто бургер-меню (unlocks: nav_drawer_open)"]
    DRAWER -->|"Дочернее действие: Sign in"| LOGIN["Форма входа /login.html (unlocks: login_form_visible)"]
    DRAWER -->|"Дочернее действие: Create account"| REG["Форма регистрации /create-account.html (unlocks: register_form_visible)"]
    LOGIN -->|"Отправка входа"| ACC["Личный кабинет Account (unlocks: auth_authenticated)"]
    REG -->|"Email + Password + Confirm + Terms -> Submit"| ACC
    ACC --> A1["Overview & Profile"]
    ACC --> A2["Subscription & Plan"]
    ACC --> A3["VPN Key / Configs"]
    ACC --> A4["Security Settings"]
    ACC --> A5["Sign Out"]
```

- **Двухфазный контур исполнения в PostgreSQL (`service_screen_snapshots` + `service_navigation_maps`):**
  1. **`1-й прогон` на новом домене (`execution_strategy = "recon_first_run"`):** `ContinuousSnapshotRecorder` снимает структурные слепки каждого экрана (`screen_signature`), фиксирует переходы `before_signature -> preset -> after_signature` и строит в PostgreSQL полное `ServiceActionTree`.
  2. **`2-й и все последующие прогоны` (`execution_strategy = "fast_mapped_run"`):** движок мгновенно разрешает цепочку переходов из PostgreSQL (`resolve_fast_presets_for_screen` + `resolve_causal_prerequisite_chain`) с **`0` поисковых вызовов LLM**.
  3. **Защита от смены дизайна (Drift Recovery):** если сайт изменил вёрстку и сохранённый селектор на конкретном узле перестал совпадать с живым слепком экрана, движок точечно включает LLM-разведку только для изменившегося узла (`map_drift_recoveries += 1`), обновляет ребро в PostgreSQL и со следующего запуска снова идёт в быстром режиме `fast_mapped_run`.
- Открыты REST-ручки `GET /api/service-maps` и `GET /api/service-maps/{domain}` (возвращают слепки, рёбра и готовое `action_tree`).

---

### Трек 21 — Реестр модульных `LLM Skills`, `PhoneFarmKnowledgeBase v3.0`, 10-итерационная калибровка и UI пресетов в Make Studio
- **Код и тесты:**
  - Backend: [skills/__init__.py](../backend/src/phonefarm/ai/skills/__init__.py), [knowledge_base.py](../backend/src/phonefarm/ai/knowledge_base.py), [advisor.py](../backend/src/phonefarm/ai/advisor.py), [app.py](../backend/src/phonefarm/api/app.py), [test_track21_llm_skills_kb_v3_and_preset_chat.py](../backend/tests/test_track21_llm_skills_kb_v3_and_preset_chat.py).
  - Frontend: [protocol.ts](../frontend/src/types/protocol.ts), [client.ts](../frontend/src/api/client.ts), [ScenarioChatPopover.tsx](../frontend/src/components/ScenarioChatPopover.tsx), [ScenarioFlowCanvas.tsx](../frontend/src/components/ScenarioFlowCanvas.tsx), [App.tsx](../frontend/src/App.tsx), [Track21PresetsAndReconMode.test.tsx](../frontend/tests/Track21PresetsAndReconMode.test.tsx).
- **Библиотека из 6 модульных `LLM Skills` (`LlmSkillsRegistry`):**
  1. `mobile_burger_and_hidden_nav` (`SKILL_01`) — обнаружение закрытых мобильных бургер-меню `☰`, drawer-панелей и таб-баров;
  2. `step_precheck_and_screen_grounding` (`SKILL_02`) — обязательная проверка слепка экрана перед каждым шагом и ожидание `data-page-boot`;
  3. `causal_action_tree_traversal` (`SKILL_03`) — обход и построение причинно-следственного Дерева Действий (`ServiceActionTree`);
  4. `universal_form_anatomy` (`SKILL_04`) — семантическое связывание любых форм входа/регистрации без привязки к CMS (`<label>`, `Confirm password`, `accept_terms`);
  5. `preset_and_map_self_learning` (`SKILL_05`) — переиспользование и дообучение атомарных JSON-пресетов и двухфазных карт в PostgreSQL;
  6. `safety_hitl_interlock` (`SKILL_06`) — жёсткий предохранитель безопасности: запрет обхода CAPTCHA / Turnstile / hCaptcha / 2FA (`operator_gate` -> передача человеку-оператору) и нулевая утечка паролей в промпты.
- **`PhoneFarmKnowledgeBase v3.0` (`GET /api/ai/knowledge-base`):** объединяет все 6 `LLM Skills`, выученные JSON-пресеты из `ActionPresetVault`, сводки деревьев `ServiceMapStore`, домены аккаунтов `EntityVaultDB` и опыт `LlmExperienceStore` с гарантией **нулевой утечки секретов** (`_scrub_secret_params`).
- **Параллельная 10-итерационная калибровка на 3 сервисах со скрытым бургер-меню (`nordelvpn.com` + `cloudvault.example` + ` portalhub.example`):**
  - Итерация `1` проходит в режиме `recon_first_run` (LLM + Skills раскрывают бургер-меню `☰`, проходят форму регистрации и записывают JSON-пресеты и `ServiceActionTree` в PostgreSQL).
  - Итерации `2..10` автоматически переключаются в `fast_mapped_run` (`0` поисковых вызовов LLM на замапленных экранах), удерживая монотонный балл `MonotonicImprovementRatchet = 1.0000` на всех 10 итерациях.
- **Веб-дашборд Make Studio (`React 19 + TypeScript`):**
  - На верхней панели холста добавлен живой индикатор стратегии прогона (`🔍 1-й прогон: Изучение слепков` / `⚡ Быстрый прогон по карте PG` + счётчик записанных слепков).
  - В окне `💬 Чат со сценарием` добавлена секция **«Карты слепков и JSON-пресеты PostgreSQL»** со списком изученных доменов (`ServiceActionTree`) и кнопками вставки любого выученного JSON-пресета прямо в активный сценарий одним кликом.

---

## 3. Сводка верификации (`CI=true`)

| Контур проверки | Команда | Результат |
|---|---|---|
| Backend автотесты (`pytest` + PostgreSQL 17 `127.0.0.1:5439`) | `CI=true PYTHONPATH=. uv run --project backend pytest -c backend/pyproject.toml backend/tests -q` | **`140 passed` (`100%`)** |
| Статическая типизация Python (`mypy`) | `uv run --directory backend mypy src` | **`Success: no issues found in 63 source files`** |
| Линтер Python (`ruff`) | `uv run --directory backend ruff check ...` | **`All checks passed!`** |
| Frontend автотесты (`Vitest` + Testing Library) | `CI=true npm --prefix frontend test` | **`9 test files, 19 passed` (`100%`)** |
| Продакшен-сборка Frontend (`TypeScript + Vite`) | `CI=true npm --prefix frontend run build` | **`built in 193ms` (`0` ошибок)** |
| Контроль временных Docker-контейнеров | `docker ps -a --filter label=com.phonefarm.managed=true` | **`0` висячих контейнеров** |

---

## 4. Выкат обновления `v0.10.0` на боевой стенд Ubuntu (`10.10.31.244`)

Все миграции таблиц PostgreSQL (`json_action_presets`, `scenario_preset_snapshots`, `service_screen_snapshots`, `service_navigation_maps`) выполняются идемпотентно при старте оркестратора (`CREATE TABLE IF NOT EXISTS`), сохраняя все уже накопленные на стенде аккаунты и записи опыта LLM.

Как только офисный ПК Ubuntu (`10.10.31.244`) в сети `CLEEQ` будет разбужен, обновление раскатывается одной штатной командой:

```bash
./scripts/deploy_to_stand.sh um1@10.10.31.244 --ssh-key ~/.ssh/phonefarm_stand_ed25519
```
