# Спецификация Track 26: Расширение живой визуальной авто-демонстрации до `v4.0` и сквозная боевая приёмка `P2 / P3 / v4.0` на стенде Ubuntu (`10.10.31.244`) с `Google Pixel 10a`

## 1. Контекст и цель
Владелец проекта утвердил последовательное выполнение на боевом стенде `Ubuntu 26.04.1 LTS` (`10.10.31.244`, монитор стенда / `ubuntu-rdp` `DISPLAY=:0`) с физическим `Google Pixel 10a` (`67031JEA321773`):
1. Расширение управляемой визуальной демонстрации в браузере `Google Chrome` с видимым курсором (`phonefarm.demo.visual_tour` + `scripts/run_ubuntu_visual_demo.py`) новыми блоками `v3.0–v4.0`:
   - библиотека JSON-пресетов действий из PostgreSQL (`ActionPresetVault`);
   - живой обход интерфейса **`🔍 Изучить интерфейс`** (`InterfaceExplorer`, эталон `https://nordelvpn.com` с безопасным раскрытием мобильного бургер-меню `☰` и записью документации/карты в PostgreSQL);
   - мгновенная компиляция изученной памяти сервиса в готовый **`🧱 Линейный сценарий`** из обычных блоков Make Studio (`LinearBlockScenarioCompiler`).
2. Проведение живых приёмочных прогонов на `Google Pixel 10a`:
   - первичный и повторный запуск `01_blueprint_account_auth.yaml` с подтверждением переиспользования активной авторизованной сессии (`skip_if_active`);
   - живое наполнение таблиц `v4.0` в PostgreSQL стенда (`service_documentation`, `service_navigation_maps`, `service_screen_snapshots`, `service_procedural_memory`);
   - подвод `Google Pixel 10a` по сценарию `02_blueprint_google_and_captcha_hitl.yaml` (`Приоритет P2`) строго к штатной паузе оператора `paused_operator` перед виджетом `reCAPTCHA` и передача открытого окна Веб-дашборда человеку-оператору для ручного клика и нажатия `▶ Продолжить`.

## 2. Функциональные требования и инварианты безопасности
1. **Мгновенное обновление списка изученных сервисов в `ScenarioChatPopover` (`frontend/src/App.tsx`):**
   - После успешного ответа `sendScenarioChat` в `handleSubmitScenarioChat` автоматически вызывается `refreshPresetsAndMaps()`, чтобы только что изученный через `🔍 Изучить интерфейс` сервис сразу отображал кнопку `🧱 Линейный сценарий` без закрытия окна чата.
2. **10-шаговый визуальный тур `v4.0` (`backend/src/phonefarm/demo/visual_tour.py`, `scripts/run_ubuntu_visual_demo.py`):**
   - Сохраняется жёсткий предохранитель `ensure_manual_trigger_confirmed` (`--confirm-live-display`).
   - Добавляются шаги демонстрации `v3_pg_action_presets`, `v4_explore_interface`, `v4_compile_linear_blocks`, повторный прогон `skip_if_active` и опциональный шаг `--prepare-p2-captcha` (`p2_captcha_hitl_handoff`).
   - **Инвариант Safety Interlock:** скрипт демонстрации НИКОГДА не кликает, не решает и не обходит `reCAPTCHA` / `hCaptcha` / `Turnstile` — при достижении `status-paused_operator` скрипт прекращает любые клики и оставляет открытое окно браузера оператору.
