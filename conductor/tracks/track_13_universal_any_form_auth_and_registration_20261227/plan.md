# Пошаговый план реализации Track 13 (`TDD Red -> Green -> Refactor -> Git Push`)

## Фаза 1. TDD-контракт (`Red`)
- [x] Написать TDD-тесты `backend/tests/test_track13_universal_any_form_auth.py` на живом PostgreSQL `EntityVaultDB`:
  1. Наличие `universal_web_auth` (`universal_register`, `universal_login`, `universal_auth_auto`) в `JsonBlockCatalog` и `ServiceRegistry` без параметра `cms_hint`.
  2. Регистрация на произвольной одноэкранной SPA-форме (Email + Пароль + Submit) с предсохранением доступа в PostgreSQL и отсутствием открытого пароля в YAML.
  3. Регистрация на многошаговой форме-мастере (Email/Логин -> «Далее» -> Пароль + Повтор + Чекбокс -> Письмо активации).
  4. Автономное решение системы после отправки: при ответе сайта «Email уже зарегистрирован / Already registered» — автоматический переход системы к входу с паролем из PostgreSQL; при CAPTCHA/SMS — чистая пауза `paused_operator` (`HITL`).
  5. `universal_login` (одношаговая и двухшаговая формы) и `universal_auth_auto` (автовыбор Вход vs Регистрация по наличию записи в PostgreSQL).
- [x] Запустить `CI=true pytest` и подтвердить фазу `Red`.

## Фаза 2. Реализация `universal_web_auth` (`Green`)
- [x] Создать `./blocks/universal_web_auth.json`.
- [x] Реализовать `./backend/src/phonefarm/domain/universal_auth_blocks.py` (`build_universal_web_auth_steps`) и подключить в `service_blocks.py`.
- [x] Добавить эталонную сборку `./scenarios/09_blueprint_universal_any_form_auth.yaml`.

## Фаза 3. Проверка качества и публикация (`Refactor -> Git Push`)
- [x] Прогнать `CI=true pytest`, `ruff check`, `mypy --strict` (`50/50`), отметить `[x]` в `plan.md` и `conductor/tracks.md`, закоммитить и запушить в `origin/main`.
