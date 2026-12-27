# Пошаговый TDD-план Задачи 3 (`Track 10`: `track_10_universal_cms_and_wordpress_registration_20261227`)

Связанная спецификация: `./spec.md`
Статус: **СТУПЕНИ 1–3 ЗАВЕРШЕНЫ (`2026-12-27`, `110/110 passed`); СТУПЕНЬ 4 ОТЛОЖЕНА В ОБЩИЙ ЭТАП СТЕНДА**

---

## Ступень 1: Локально по TDD (`Red` — сначала падающие тесты)
- [x] **1.1 (`backend/tests/test_track10_universal_cms_wordpress_registration.py`):**
  - тест автоподстановки почты `EntityVaultDB.resolve_preferred_email_for_device` из сохранённых аккаунтов `Google / Яндекс / Proton` и предсохранения реквизитов внешнего сайта `(device_id, site_domain)`;
  - тест прохождения классической регистрации **WordPress** (`/wp-login.php?action=register`: переход по ссылке `Register`, ввод `user_login` и `user_email` с проверкой `verify_text_applied=True`, нажатие `wp-submit` и детекция `Registration complete. Please check your email`), а также `skip_if_active` при активной сессии WordPress;
  - тест расширенной CMS/WooCommerce-формы (пароль + GDPR-чекбокс + HITL `paused_operator` при появлении антибот-проверки);
  - тест параллельной мультипроцессной калибровки на 3 вариантах CMS (`wp-classic.example.org`, `wp-shop.example.org`, `cms-portal.example.org`) с монотонным улучшением до `1.0` и записью опыта в `LlmExperienceStore`.
- [x] **1.2:** Запуск `pytest` с `CI=true` и фиксация статуса `Red`.

## Ступень 2: Локальная реализация (`Green -> Refactor`)
- [x] **2.1:** Добавление `resolve_preferred_email_for_device` в `entity_vault.py`, JSON-манифеста `blocks/universal_cms_register.json`, компилятора `backend/src/phonefarm/domain/cms_onboarding_blocks.py`, подключения в `service_blocks.py` и мультипроцессного движка `ParallelCmsCalibrationEngine` (`backend/src/phonefarm/engine/cms_calibration.py`).
- [x] **2.2:** Сборка эталонного сценария `scenarios/07_blueprint_universal_wordpress_and_cms_register.yaml`.
- [x] **2.3:** Полный прогон проверок с `CI=true`: `pytest` (`110/110 passed`), `ruff check` (`All checks passed!`), `mypy --strict` (`0` ошибок в `44` модулях).

## Ступень 3: Фиксация в Git (`Commit & Push`)
- [x] **3.1:** Обновление `plan.md` и `conductor/tracks.md`, проверка отсутствия секретов, тематический коммит и `git push origin main`.

## Ступень 4: Боевой стенд (`отложена в общий финальный этап`)
- [ ] **4.1:** Выкат на стенд `10.10.31.244` (`Pixel 10a`) в общем финальном этапе.
