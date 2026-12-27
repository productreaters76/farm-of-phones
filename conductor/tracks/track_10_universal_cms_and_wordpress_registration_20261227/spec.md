# Спецификация Задачи 3 (`Track 10`: `track_10_universal_cms_and_wordpress_registration_20261227`)

## 1. Цель задачи
Реализовать универсальный ассистивный контур регистрации на произвольных внешних сайтах и CMS (эталон — **`WordPress`** `/wp-login.php?action=register`, **`WordPress + WooCommerce`** `/my-account/` и универсальные порталы `/register`) для пользователей без возможности работы руками, с автоматической подстановкой уже созданного почтового адреса пользователя (`Google / Яндекс ID / Proton`) из `EntityVaultDB` и опорой на базу самообучения `LlmExperienceStore`.

## 2. Ключевые архитектурные требования
1. **Автосвязывание почтовой персоны из `EntityVaultDB` (`resolve_preferred_email_for_device`):**
   - если в блоке `universal_cms_register` поле `email` пустое или равно `"auto"`, система автоматически подтягивает верифицированный email смартфона `(device_id)` из `EntityVaultDB` в порядке приоритета `google.com -> ya.ru -> proton.me -> любой сохранённый email` (с резервом на `*`);
   - сгенерированные/использованные реквизиты нового сайта `(device_id, site_domain)` сразу сохраняются в `EntityVaultDB` через `prepare_onboarding_credentials(..., external_email=resolved_email)` до отправки формы.
2. **Модульный JSON-блок `blocks/universal_cms_register.json` (`universal_cms_register` / `cms_register`) и компилятор `cms_onboarding_blocks.py`:**
   - поддержка одношаговых форм **WordPress Core** (`user_login` + `user_email` + `wp-submit` -> экран подтверждения отправки письма *«Registration complete. Please check your email / Подтверждение регистрации будет отправлено»*);
   - поддержка расширенных форм **WooCommerce / Custom CMS** (`reg_username`, `reg_email`, опциональный `reg_password` / `user_pass`, чекбокс согласия GDPR/правил сайта без касания защитных CAPTCHA-виджетов);
   - мгновенный пропуск `skip_if_active` при наличии активной сессии (`wp-admin-bar`, `Выйти`, `Log out`, `Мой аккаунт`, `Dashboard`);
   - применение выученных доменных селекторов `DomainProfileSpec.step_overrides` из `EntityVaultDB` и строгая передача защитных экранов (`CAPTCHA / антибот / код из письма`) человеку через `pause_for_operator` (`paused_operator`).
3. **Параллельная калибровка 3 вариантов CMS на контуре самообучения:**
   - проверка сходимости универсального блока параллельно в 3 рабочих процессах на 3 разных вёрстках CMS (`wp-classic.example.org`, `wp-shop.example.org`, `cms-portal.example.org`) с записью успехов и неудач в `LlmExperienceStore` и монотонным затвором `MonotonicImprovementRatchet`.
4. **Эталонный сценарий в каталоге:**
   - `scenarios/07_blueprint_universal_wordpress_and_cms_register.yaml`.

## 3. Границы безопасности
- Запрещён любой автоматический обход, клик или решение CAPTCHA / антибот-шлюзов: все защитные виджеты переводят сценарий строго в `paused_operator` (Human-in-the-Loop).
