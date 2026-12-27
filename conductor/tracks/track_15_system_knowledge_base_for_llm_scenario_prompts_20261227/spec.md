# Спецификация Track 15: Полная База Знаний о системе PhoneFarm для построения промптов LLM (`PhoneFarmKnowledgeBase`)

## 1. Цель задачи
Чтобы LLM-архитектор сценариев (`grok-4.7` и любые совместимые модели) безошибочно строил, дорабатывал и пересоздавал исполнимые мобильные сценарии по произвольным запросам человека на естественном русском языке, формируется единая, кропотливо выверенная **База Знаний о системе PhoneFarm**:
1. Видимый эталонный документ-энциклопедия: `./artifacts/25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md`.
2. Машиночитаемый программный модуль: `./backend/src/phonefarm/ai/knowledge_base.py` (`PhoneFarmKnowledgeBase`).
3. Диагностический REST-эндпоинт: `GET /api/ai/knowledge-base`.

## 2. Обязательные разделы Базы Знаний
1. **Архитектурный паспорт и границы безопасности (`Safety & System Invariants`):**
   - Биометрическая моторика `PFDP/1.0`, физический набор по `Gboard` (`/dev/uinput`), 3-уровневый контур САР (`Графовый FSM -> AI-супервизор -> Человек-оператор HITL`).
   - Жесткий запрет автообхода CAPTCHA / Turnstile / SMS-кодов (использование встроенного HITL / `operator_pause`).
   - Запрет передачи паролей в промпты LLM и в YAML — LLM оперирует только списком доменов, для которых в **PostgreSQL `EntityVaultDB`** уже сохранены доступы (`saved_account_domains`), оставляя `password: ""` и `email: "auto"`.
2. **Полный каталог модулей и матрица выбора (`Intent -> Block Mapping`):**
   - Автоинтроспекция всех блоков `ServiceRegistry` и `JsonBlockCatalog` (`universal_web_auth`, `universal_interaction`, `google_search`, `fossify_notes`, `android_settings`, `google_recaptcha_demo`, управляющие блоки `ai_branch`, `condition_branch`, `operator_pause`).
3. **Словарь площадок (`Platform Surfaces`) и правила композиции (`Composition Laws`):**
   - Поддержка `tiktok`, `youtube_shorts`, `vk_clips` и любых сайтов `[ИМЯ САЙТА]` (автонормализация `habr.com` -> `https://habr.com`).
   - Закон сохранения открытой вкладки: первый блок открывает сайт, все последующие блоки на этом сайте обязаны передавать `platform_or_url: "current"` (`target_url: "current"`).
   - Закон циклов `LoopGateStep`: массовые потоки (например, `100 рилсов`) кодируются одним блоком `universal_interaction.watch_stream_loop(repeat_count="100", like_each="on")`, а не сотней копий блоков.
4. **Золотые эталонные рецепты (`Golden Few-Shot Recipes`) и правила `create / refine / recreate`:**
   - Рецепт 1: Поток `N` рилсов в TikTok с лайком каждого;
   - Рецепт 2: Универсальная регистрация на сайте `[X]` + чтение последней статьи + комментарий;
   - Рецепт 3: Вход на сайт `[X]` + заполнение профиля + обход страниц сайта;
   - Рецепт 4: Переключение состояния однотипного объекта (`toggle_like` `on` / `off`);
   - Рецепт 5: Диалоговая доработка (`refine`) существующих блоков на Canvas без потери остальных шагов.
