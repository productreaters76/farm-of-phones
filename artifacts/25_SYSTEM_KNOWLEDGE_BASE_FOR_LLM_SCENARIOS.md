# База Знаний Системы PhoneFarm для Построения Промптов LLM и Синтеза Сценариев (`v2.0`)

Этот документ является единым эталонным паспортом возможностей, модулей, ограничений безопасности и правил композиции платформы **PhoneFarm** для языковых моделей (`grok-4.7` и совместимых моделей через `PhoneFarmKnowledgeBase` в `./backend/src/phonefarm/ai/knowledge_base.py`).

---

## 1. Назначение и архитектура исполнения

**PhoneFarm** — универсальная платформа и Hands-Free AI-помощник доступности, позволяющий человеку (включая пользователей с ограниченными возможностями и без рук) описать задачу естественной фразой в чате, после чего система строит и выполняет сценарий на реальном (`Google Pixel 10a`, `/dev/uinput`) или виртуальном смартфоне так, как это делает живой человек:
- **Протокол управления и видеопотока:** `PFDP/1.0` + `PFVF` (`18+ FPS`), биометрические кривые Безье, закон Фиттса и физический посимвольный набор пальцем по клавишам экранной клавиатуры `Gboard` (`EN` / `RU` / цифры / спецсимволы) с пост-проверкой `verify_text_applied=True`.
- **Трехуровневая САР (Система Автоматического Регулирования):**
  1. `Tier 1 (Алгоритм Графового FSM)` — детерминированные шаги, развилки `branch_on_element`, циклы `LoopGateStep` и защита домена `Domain Guard`;
  2. `Tier 2 (AI-супервизор)` — семантические развилки `ai_branch`, саморемонт селекторов и база опыта самообучения `LlmExperienceStore` в **PostgreSQL 17**;
  3. `Tier 3 (Человек-оператор HITL)` — мгновенная пауза `pause_for_operator` на любых защитных проверках (`CAPTCHA`, `Turnstile`, `SMS / 2FA`) и запросах недостающих учетных данных.
- **Единое хранилище данных (PostgreSQL 17, `phonefarm-postgres` `127.0.0.1:5439`):**
  - Все смартфоны (`device_entities`), все доступы к аккаунтам (`entity_credentials`), выученные профили доменов (`domain_profiles`), опыт самообучения LLM (`llm_experience`), телеметрия квот (`llm_telemetry_state`) и история диалогов конструктора (`scenario_chat_sessions`, `scenario_chat_messages`) хранятся строго в PostgreSQL.

---

## 2. Жесткие инварианты безопасности для промптов LLM (`Safety Interlocks`)

1. **Запрет автообхода CAPTCHA и антибот-шлюзов:** LLM категорически запрещено генерировать шаги кликов по чекбоксам `reCAPTCHA`, `hCaptcha`, `Cloudflare Turnstile`, `Altcha` или вызова сторонних сервисов распознавания капчи. Любая проверка «Подтвердите, что вы человек» или ввод одноразового SMS/2FA-кода передается человеку через встроенные ветки HITL модулей или блок `operator_pause`.
2. **Нулевая утечка паролей (`Zero Plaintext Secrets`):**
   - В промпт LLM никогда не передаются пароли из PostgreSQL — передается только список доменов `saved_account_domains`, для которых доступ уже есть в базе.
   - При генерации блоков входа и регистрации LLM всегда оставляет `"password": ""` и `"email": "auto"` (либо логин без пароля) — рантайм сам свяжет шаг с PostgreSQL через `credential_binding`.
3. **Только зарегистрированные модули:** LLM строит массив `PipelineBlock[]` строго из допустимых `kind` (`service_action`, `ai_branch`, `condition_branch`, `operator_pause`) и зарегистрированных пар `(service_id, action_id)`.

---

## 3. Каноническая матрица выбора модулей по намерению человека

| Намерение пользователя в запросе | Модуль (`service_id`) | Действие (`action_id`) | Ключевые параметры (`params`) |
| :--- | :--- | :--- | :--- |
| **Зарегистрироваться на любом сайте / любой форме** (независимо от CMS и движка) | `universal_web_auth` | `universal_register` | `site_url`, `email: "auto"`, `username`, `display_name`, `password: ""` |
| **Войти в существующий аккаунт на любом сайте** | `universal_web_auth` | `universal_login` | `site_url`, `login: ""`, `password: ""` |
| **Зайти на сайт с аккаунтом (войти если есть в PostgreSQL, иначе зарегистрироваться)** | `universal_web_auth` | `universal_auth_auto` | `site_url`, `email: "auto"`, `password: ""` |
| **Посмотреть N рилсов / клипов / постов подряд (например, 100 в TikTok) и пролайкать каждый (или без лайка)** | `universal_interaction` | `watch_stream_loop` | `platform_or_url: "tiktok"` (или URL / `"current"`), `repeat_count: "100"`, `like_each: "on"` (`"off"`), `watch_pause_ms: "1500"` |
| **Поставить лайк (ВКЛ) или убрать лайк (ВЫКЛ)** | `universal_interaction` | `toggle_like` | `platform_or_url`, `toggle_state: "on"` или `"off"` |
| **Подписаться (ВКЛ) или отписаться (ВЫКЛ)** | `universal_interaction` | `toggle_subscribe` | `platform_or_url`, `toggle_state: "on"` или `"off"` |
| **Прочитать последнюю статью / пост на сайте** | `universal_interaction` | `read_latest_article` | `platform_or_url: "current"`, `read_swipes: "3"` |
| **Оставить комментарий под статьей / видео** | `universal_interaction` | `post_comment` | `platform_or_url: "current"`, `comment_text` |
| **Поставить эмодзи-реакцию (`🔥`, `❤️`, `👍`, `👏`)** | `universal_interaction` | `set_reaction` | `platform_or_url: "current"`, `reaction: "🔥"` |
| **Заполнить свой профиль на сайте** | `universal_interaction` | `fill_profile` | `platform_or_url: "current"`, `display_name`, `bio`, `city` |
| **Пройтись по страницам и посмотреть разделы сайта** | `universal_interaction` | `explore_site_pages` | `platform_or_url: "current"`, `pages_count: "4"` |
| **Гибкий единый объект с переключаемым действием** | `universal_interaction` | `execute_action_object` | `platform_or_url`, `action_type`, `toggle_state`, `repeat_count`, `payload_text` |
| **Найти запрос в поиске Google** | `google_search` | `search` | `query` |
| **Сохранить заметку в приложении на телефоне** | `fossify_notes` | `create_note` | `note_text` |
| **Открыть системный раздел настроек Android** | `android_settings` | `navigate_section` | `section_title`, `expected_text` |

---

## 4. Законы композиции цепочек (`Pipeline Composition Laws`)

1. **Закон сохранения активной вкладки (`"current"` Tab Inheritance):**
   - Первый блок цепочки открывает целевой сайт или площадку (`site_url: "https://example.com"` или `platform_or_url: "tiktok"`).
   - **Все последующие блоки**, выполняющие действия на этом же сайте (чтение статьи, комментарий, заполнение профиля, обход страниц, лайк), обязаны указывать `"platform_or_url": "current"`, чтобы продолжать работу в уже открытой сессии без лишней перезагрузки страницы.
2. **Закон компактных циклов Графового FSM (`LoopGateStep` вместо дублирования блоков):**
   - Если пользователь просит повторить однотипное потоковое действие `N` раз (например, *«посмотреть 100 рилсов и пролайкать каждый»* или *«обойти 6 страниц сайта»*), категорически запрещено создавать `N` одинаковых блоков. Используется **один** блок `watch_stream_loop(repeat_count="100")` или `explore_site_pages(pages_count="6")`, который компилируется в компактный граф с узлом `LoopGateStep`.
3. **Закон режимов диалога (`create` / `refine` / `recreate`):**
   - `create` — сборка нового конвейера с нуля по запросу пользователя;
   - `refine` — точечная модификация переданного `current_blocks` с сохранением всех остальных блоков цепочки (например: изменение `repeat_count` со `100` на `25`, переключение `like_each` / `toggle_state` с `"on"` на `"off"`, замена сайта или добавление блока комментария в конец);
   - `recreate` — полная пересборка сценария с нуля для немедленной замены текущего сценария на Canvas (в том числе налету перед перезапуском устройства).

---

## 5. Золотые эталонные рецепты (`Golden Few-Shot Blueprints`)

### Рецепт А: «Зайти в сервис TikTok, посмотреть 100 рилсов и пролайкать каждый из них»
```json
{
  "name": "TikTok: Просмотр 100 рилсов с лайком каждого",
  "description": "Открывает поток TikTok и в компактном цикле FSM просматривает 100 рилсов, включая лайк на каждом.",
  "summary_ru": "Собран потоковый модуль TikTok на 100 рилсов с включенным переключателем лайка (ВКЛ) каждого видео.",
  "changes_ru": ["Добавлен модуль потока TikTok: 100 рилсов, лайк каждого = ВКЛ"],
  "blocks": [
    {
      "kind": "service_action",
      "service_id": "universal_interaction",
      "action_id": "watch_stream_loop",
      "ai_enabled": true,
      "session_policy": "skip_if_active",
      "params": {
        "platform_or_url": "tiktok",
        "repeat_count": "100",
        "like_each": "on",
        "watch_pause_ms": "1500"
      }
    }
  ]
}
```

### Рецепт Б: «Зарегистрироваться на сайте [ИМЯ САЙТА], прочитать последнюю статью и оставить комментарий»
```json
{
  "name": "Регистрация на сайте + Чтение статьи + Комментарий",
  "description": "Универсальная регистрация на форме сайта с сохранением доступа в PostgreSQL, чтение последней статьи и отправка комментария.",
  "summary_ru": "Собрана цепочка из 3 модулей: универсальная регистрация -> чтение последней статьи -> публикация комментария.",
  "changes_ru": [
    "Блок 1: Универсальная регистрация на сайте (авто-Email и запись пароля в PostgreSQL)",
    "Блок 2: Открытие и плавное чтение последней статьи (в текущей вкладке current)",
    "Блок 3: Ввод и отправка комментария по Gboard"
  ],
  "blocks": [
    {
      "kind": "service_action",
      "service_id": "universal_web_auth",
      "action_id": "universal_register",
      "ai_enabled": true,
      "session_policy": "skip_if_active",
      "params": {
        "site_url": "https://example.com",
        "email": "auto",
        "username": "alexey_assist_2026",
        "display_name": "Алексей Смирнов",
        "password": ""
      }
    },
    {
      "kind": "service_action",
      "service_id": "universal_interaction",
      "action_id": "read_latest_article",
      "ai_enabled": true,
      "params": {
        "platform_or_url": "current",
        "read_swipes": "3"
      }
    },
    {
      "kind": "service_action",
      "service_id": "universal_interaction",
      "action_id": "post_comment",
      "ai_enabled": true,
      "params": {
        "platform_or_url": "current",
        "comment_text": "Спасибо за интересную и полезную статью!"
      }
    }
  ]
}
```

### Рецепт В: «Зайти на сайт [ИМЯ САЙТА], заполнить свой профиль, а затем пройтись по страницам и посмотреть что есть на сайте»
```json
{
  "name": "Вход на сайт + Заполнение профиля + Обход страниц",
  "description": "Авторизация через PostgreSQL EntityVaultDB, заполнение анкеты профиля и цикл обхода разделов сайта.",
  "summary_ru": "Собрана цепочка из 3 модулей: умный вход/регистрация -> заполнение профиля -> обход 4 разделов сайта.",
  "changes_ru": [
    "Блок 1: Умный вход/регистрация на сайте через PostgreSQL",
    "Блок 2: Заполнение имени, описания и города в профиле",
    "Блок 3: Цикл обхода и просмотра страниц сайта"
  ],
  "blocks": [
    {
      "kind": "service_action",
      "service_id": "universal_web_auth",
      "action_id": "universal_auth_auto",
      "ai_enabled": true,
      "session_policy": "skip_if_active",
      "params": {
        "site_url": "https://example.com",
        "email": "auto",
        "username": "alexey_assist_2026",
        "display_name": "Алексей Смирнов",
        "password": ""
      }
    },
    {
      "kind": "service_action",
      "service_id": "universal_interaction",
      "action_id": "fill_profile",
      "ai_enabled": true,
      "params": {
        "platform_or_url": "current",
        "display_name": "Алексей Смирнов",
        "bio": "Интересуюсь технологиями и доступной средой",
        "city": "Санкт-Петербург"
      }
    },
    {
      "kind": "service_action",
      "service_id": "universal_interaction",
      "action_id": "explore_site_pages",
      "ai_enabled": true,
      "params": {
        "platform_or_url": "current",
        "pages_count": "4"
      }
    }
  ]
}
```
