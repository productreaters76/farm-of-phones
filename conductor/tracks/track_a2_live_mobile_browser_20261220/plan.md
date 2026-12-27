# Пошаговый TDD-план: `track_a2_live_mobile_browser_20261220`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (`2026-12-20`)**

---

## Фаза 1: Мобильный браузерный движок `ChromiumCdpMobileBrowser` в Направлении А (TDD)
- [x] **1.1 (Red):** Написаны модульные тесты в `backend/tests/virtual/test_mobile_browser_cdp.py` на масштабирование координат `1080×2400 <-> 360×800 (@3x DPR)`, конвертацию DOM-узлов в `ScreenHierarchyPayload` (`UiNode` с `data-qa`/`id`/`name`/`placeholder`), обработку кликов Гаусса, свайп-прокрутки Безье, посимвольного ввода и маршрутизацию `com.android.chrome` в `SimulatorWsAgent`.
- [x] **1.2 (Green):** Реализован `ChromiumCdpMobileBrowser` в `backend/src/phonefarm/simulator/mobile_browser.py` (автопоиск `chromium` / `google-chrome-stable`, протокол CDP через `websockets` с атомарной блокировкой `_op_lock`, чистый мобильный профиль без `AutomationControlled`/`HeadlessChrome`, блокировка сторонних рекламных доменов, рендер `PFVF JPEG 1080×2400`) и подключен в `backend/src/phonefarm/simulator/agent.py`.
- [x] **1.3 (Verify):** Пройдены `CI=true pytest`, `ruff check`, `mypy` — `0%` пересечений с Направлением Б.

## Фаза 2: Универсальное открытие URL, ручной ввод текста и клавиши навигации в Общем Ядре и Веб-дашборде (TDD)
- [x] **2.1 (Red):** Добавлены API-тесты в `backend/tests/test_shared_core_v11.py` на `POST /api/devices/{device_id}/open-url`, `POST /api/devices/{device_id}/key` (`back`, `home`, `enter`) и `POST /api/devices/{device_id}/type` + фронтенд-тесты адресной строки мобильного браузера и генератора уникального `Email` в `frontend/tests/Dashboard.test.tsx`.
- [x] **2.2 (Green):** Реализованы эндпоинты в `backend/src/phonefarm/api/app.py` и обновлен интерфейс Веб-дашборда (`frontend/src/App.tsx`, `DeviceScreenCanvas.tsx`, `ScenarioEditorPanel.tsx`, `api/client.ts`, `styles.css`), включая маскирование парольных переменных (`Показать/Скрыть`) и ручную отправку текста/кода (для 2FA).
- [x] **2.3 (Verify):** Пройдены `CI=true npm --prefix frontend test` и `CI=true npm --prefix frontend run build`.

## Фаза 3: Боевые веб-сценарии (Регистрация на `automationexercise.com` + Вход на `automationexercise.com` + Вход в `Google`) и живой E2E-тест
- [x] **3.1:** Созданы 3 боевых веб-сценария в `./scenarios/`:
  1. `./scenarios/live_web_automationexercise_signup.yaml` — реальная регистрация нового аккаунта на `https://automationexercise.com` (`24` шага).
  2. `./scenarios/live_web_account_login.yaml` — реальный вход в готовый аккаунт на `https://automationexercise.com/login` или любом сайте по URL (`7` шагов, включая автовыход `Logout`, если сессия уже открыта).
  3. `./scenarios/live_web_google_account_login.yaml` — живой двухшаговый вход в готовый аккаунт Google (`https://accounts.google.com`) через мобильный браузер с поддержкой подтверждения 2FA оператором (`10` шагов).
- [x] **3.2:** Написан и пройден полный интеграционный E2E-тест `backend/tests/virtual/test_e2e_live_web_scenarios.py` (`38/38` тестов Backend зеленые).

## Фаза 4: Обновление контейнерного стенда `-p phonefarm-virtual` и натурная проверка в живом интернете
- [x] **4.1:** Добавлен браузерный образ `./runtimes/phone_free/Dockerfile.browser` и обновлен `./docker-compose.phone-free.yml` (с метками `com.phonefarm.managed=true`, промежуточные слои сборки очищены: освобождено `1.10 GB`).
- [x] **4.2:** Выполнен реальный живой прогон на `https://automationexercise.com` через стенд `http://127.0.0.1:8765`: создан реальный аккаунт `phonefarm.verified.20261220@mailinator.com` (`24/24` шага) и дважды подряд выполнен реальный вход/перевход в него (`7/7` шагов -> `Logged in as KArtem PhoneFarm`), а также проверен рендер `https://accounts.google.com` внутри контейнера. Отчет зафиксирован в `./artifacts/11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md`.
