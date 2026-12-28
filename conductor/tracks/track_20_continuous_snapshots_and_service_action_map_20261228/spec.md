# Спецификация Трека 20 (`Задача 3/4`): Постоянные слепки экрана, Дерево Действий Сервиса (`ServiceActionTree`) и двухфазная Карта Навигации (`1-й прогон: глубокое изучение -> следующие: быстрый проход по дереву/карте`)

**Дата:** `2026-12-28`  
**Статус:** `УТВЕРЖДЕНО ВЛАДЕЛЬЦЕМ`  
**Контур:** `Общее Ядро (Shared Core: vision/snapshots + engine/service_map + db + api)`

---

## 1. Назначение

Реализовать двухфазную стратегию работы с любым новым сайтом или приложением по постоянным слепкам экрана **и причинно-следственному Дереву Действий (`ServiceActionTree`)**:

1. **Причинно-следственное Дерево Действий (`ServiceActionTree`):**
   - Каждое действие на экране открывает возможность для следующих дочерних действий, которые до этого были **скрыты / заблокированы**:
     - На главной странице (`landing`, `nordelvpn.com`) доступны действия верхнего уровня: `open_navigation_drawer` (нажать бургер-меню `☰`), прокрутка лендинга. Действия `tap_sign_in` и `tap_create_account` в шапке **заблокированы (`locked: true`, `requires_parent_action: "open_navigation_drawer"`)**, пока не открыто бургер-меню `☰`.
     - После нажатия бургер-меню (`nav_drawer`) в дереве **разблокируются** переходы на `Sign in` (`/login.html`) и `Create account` (`/create-account.html`).
     - После перехода на `Create account` (`register_form`) или `Sign in` (`login_form`) **разблокируются** действия заполнения полей формы и отправки (`submit_and_verify`).
     - После успешного входа или регистрации (`account_dashboard`, `/account.html`) **разблокируется** поддерево кнопок личного кабинета (`Overview & Profile`, `Subscription & Plan`, `VPN Key`, `Security`, `Support`, `Sign Out`).
   - Попытка вызвать скрытое дочернее действие напрямую без прохождения родительского узла дерева автоматически достраивает недостающий родительский путь (`resolve_causal_prerequisite_chain`).

2. **Автоматический 2-фазный режим (`Recon First Run -> Fast Mapped Run`):**
   - **1-й прогон на новом сервисе (`recon_first_run` — обстоятельный):** агент на каждом переходе снимает постоянные слепки (`screen_signature`, `url_path`, видимые интерактивные узлы с координатами `bounds`, бургер-меню, формы, OCR и дайджест кадра `PFVF`), изучает структуру сервиса и сохраняет в PostgreSQL **Дерево Действий (`ServiceActionTree`)** и **Карту Навигации (`ServiceActionMap`)**.
   - **2-й и все следующие прогоны (`fast_mapped_run` — быстрые):** при повторном запуске на изученном домене движок загружает готовое Дерево Действий и проверенную цепочку JSON-пресетов из PostgreSQL, проходя маршрут мгновенно без лишних поисковых вызовов LLM (а если вёрстка сайта обновилась и слепок отклонился — автоматически доизучает изменившийся узел и обновляет дерево в БД).

---

## 2. Таблицы PostgreSQL и модели данных

1. `service_screen_snapshots` — узлы дерева состояний сервиса (`snapshot_id`, `service_domain`, `screen_signature`, `url_pattern`, `screen_role: "landing" | "nav_drawer" | "login_form" | "register_form" | "account_dashboard" | "profile" | "content" | "security_gate"`, `available_actions_json`, `hidden_gated_actions_json`, `interactive_targets_json`, `frame_digest`, `captured_at_ms`).
2. `service_navigation_maps` — направленные рёбра Дерева Действий (`map_id`, `service_domain`, `goal_intent`, `parent_action_id`, `action_id`, `from_signature`, `to_signature`, `unlocks_screen_role`, `unlocked_actions_json`, `atomic_preset_json`, `verified_count`, `avg_step_ms`, `updated_at_ms`).
3. REST-эндпоинты:
   - `GET /api/service-maps` — список изученных сервисов со статистикой узлов и рёбер Дерева Действий;
   - `GET /api/service-maps/{domain}` — полная карта слепков и иерархическое **Дерево Действий (`action_tree`)** домена;
   - автоматическое переключение режима `execution_strategy: "recon_first_run" -> "fast_mapped_run"` с отображением в `RunState`.
