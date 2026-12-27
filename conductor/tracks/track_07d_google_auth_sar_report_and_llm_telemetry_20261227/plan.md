# Пошаговый TDD-план Трека 07.D (`track_07d_google_auth_sar_report_and_llm_telemetry_20261227`)

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (`2026-12-27`)**

---

## Фаза 1: Red — Написание падающих TDD-тестов (Backend & Frontend)
- [x] **1.1 (`backend/tests/test_google_chooser_and_sar_report.py`):**
  - выбор существующей карточки `ZiA@caminosdejubilacion.com` («Вы вышли из аккаунта») на экране Google `accountchooser` с прямым переходом к паролю без клика «Использовать другой аккаунт»;
  - выбор «Использовать другой аккаунт», когда нужного email нет в списке `accountchooser`;
  - авто-включение ввода пароля при передаче непустого `password` в `adaptive_web_login` + приоритет `editable=True` `EditText` над подписью `TextView` (`Введите пароль`, `editable=False`) + повтор фокуса при задержке Gboard;
  - отсутствие ложного мгновенного срабатывания `verify_probe_stage` по старому полю `identifierId` и честная сводка `_build_verification_report` (`подтверждено блоков 0/1, с предупреждением — 1`).
- [x] **1.2 (`backend/tests/test_llm_usage_telemetry.py`):**
  - парсинг `usage` (`input_tokens`, `output_tokens`, `total_tokens`, `cached_tokens`, `reasoning_tokens`) для `/v1/responses` и `/v1/chat/completions` + `x-ratelimit-*`;
  - накопление и перезагрузка с диска `LlmTelemetryStore` (суточные/общие итоги, разбивка по моделям и операциям `ai_branch`, `ai_healing`, `ai_verification`, `ai_coach`, `ai_generator`, счётчик `429`);
  - `POST /api/ai/usage/probe` (как с коннектором, отдающим `/codex/usage` `200`, так и с коннектором `grok-4.7`, отдающим `404` на `/codex/usage` и `200` на `/models`), `GET /api/ai/usage` и `POST /api/ai/usage/reset`.

## Фаза 2: Green — Реализация Приоритета 1 и Приоритета 2
- [x] **2.1 (Приоритет 1 — Ядро, блоки и сценарий №5):**
  - Безопасный рендер пустых шаблонных переменных в `ElementSelector` (`scenario.py`).
  - Приоритет `editable=True` и однократный повтор тапа фокуса Gboard в `HumanTypeStep`, а также исправление формулы `verified_cnt` / `warn_cnt` в `_build_verification_report` (`runner.py`).
  - Обновление `blocks/domain_profiles.json`, `blocks/google_account.json`, `service_blocks.py` и перекомпиляция `scenarios/05_blueprint_adaptive_multi_service_login.yaml`.
- [x] **2.2 (Приоритет 2 — Телеметрия и квоты LLM + UI):**
  - Реализация `backend/src/phonefarm/ai/telemetry.py`, подключение к `config.py`, `ai/client.py`, `ai/modules.py`, `ai/advisor.py`, `ai/scenario_generator.py` и маршрутам `api/app.py` (+ `.env.example`, `.gitignore`).
  - Обновление `frontend/src/types/protocol.ts`, `frontend/src/api/client.ts`, `frontend/src/components/AiModulesPanel.tsx` и добавление фронтенд-теста `frontend/tests/LlmUsageTelemetry.test.tsx`.

## Фаза 3: Полная локальная верификация, обновление дорожной карты и Git Push
- [x] **3.1:** Прогон всех тестов и линтеров с `CI=true`: `pytest` (`99/99 passed`), `ruff check` (`All checks passed!`), `mypy --strict` (`39/39 clean`), `vitest` (`17/17 passed`), `npm run build` (`dist/` собран).
- [x] **3.2:** Обновление `conductor/tracks.md` (закрытие `Track 07.D` + фиксация следующих треков ассистивной регистрации `Google / Yandex / Proton`, универсальной регистрации `WordPress` и hands-free сценариев действий для людей с ограниченными возможностями).
- [x] **3.3:** Тематические коммиты и `git push origin main`.
