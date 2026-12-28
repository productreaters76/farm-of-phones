# План реализации Track 17 (`2026-12-28`)

- [x] **Шаг 1 (SDD):** Подготовить `spec.md` и `plan.md` для `Track 17`.
- [x] **Шаг 2 (TDD — Red):** Написать автотесты `backend/tests/test_track17_stand_sync_and_visual_tour.py` на:
  - экспорт/импорт снимка `PostgresSeedSnapshot` (сущности, доступы к сервисам, профили доменов, записи опыта LLM без дублей);
  - предохранитель запрета несанкционированного запуска визуальной демонстрации (`ensure_manual_trigger_confirmed`);
  - генерацию траектории плавного движения курсора, DOM-оверлея подсветки кликов и защиту от автоклика CAPTCHA.
- [x] **Шаг 3 (Green & Refactor):**
  - Реализовать `backend/src/phonefarm/db/stand_sync.py` и `scripts/sync_postgres_seed.py`.
  - Реализовать `backend/src/phonefarm/demo/visual_tour.py` и `scripts/run_ubuntu_visual_demo.py` (строго ручной запуск по команде владельца с `--confirm-live-display`).
  - Доработать `scripts/deploy_to_stand.sh` поддержкой user-space PostgreSQL (`~/phonefarm/tools/pgsql` + `127.0.0.1:5439`) и синхронизацией базы аккаунтов/опыта на стенд.
- [x] **Шаг 4 (Локальный CI-шлюз):** Прогнать `CI=true` (`pytest 132/132`, `mypy --strict 56/56`, `ruff check`, `npm run build`).
- [x] **Шаг 5 (Выкат на боевой стенд Ubuntu `10.10.31.244` БЕЗ автозапуска демо-тура):**
  - Выполнен `./scripts/deploy_to_stand.sh um1@10.10.31.244 --ssh-key ~/.ssh/phonefarm_stand_ed25519`.
  - Проверена работа PostgreSQL (`127.0.0.1:5439/phonefarm`, `database_backend: "postgresql"`), наличие всех 5 аккаунтов и 68 записей опыта LLM, `/api/health` (`version: 0.9.0`), подключение `Google Pixel 10a` (`67031JEA321773`) и всех API v2.0.
  - Пошаговая инструкция и отчёт выката сохранены в `artifacts/27_UBUNTU_STAND_V2_DEPLOY_AND_STEP_BY_STEP_GUIDE.md`; визуальная демонстрация находится в режиме ожидания прямой команды владельца.
