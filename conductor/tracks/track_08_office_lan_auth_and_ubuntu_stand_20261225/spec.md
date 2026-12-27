# Спецификация Трека 08 + Б.2 («Парольный вход для офиса в Веб-дашборд + Боевой выкат автономного стенда 24/7 на Ubuntu `10.10.31.244` и перенос `Pixel 10a`»): `track_08_office_lan_auth_and_ubuntu_stand_20261225`

Статус: **ЗАВЕРШЕН НА 100% (`2026-12-25`, все критерии приёмки P1 подтверждены на живом стенде Ubuntu с `Google Pixel 10a`)**
Связанные документы:
- `./plan.md`
- `../../../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md`
- `../track_b2_autonomous_arch_stand_20261221/spec.md`
- `../../../artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md`
- `../../../artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md`

---

## 1. Исходные подтверждённые факты диагностики (`2026-12-25`)

1. **ПК-стенд Ubuntu (`10.10.31.244` в офисной сети `CLEEQ` `10.10.30.0/23`):**
   - Доступ по SSH проверен вживую (`um1@10.10.31.244:22` по паролю и SSH-ключу `~/.ssh/phonefarm_stand_ed25519` из `00_ACCESS_AND_CREDENTIALS.md`).
   - Фактическая ОС: **`Ubuntu 26.04.1 LTS`**, системный `hostname`: `2it1`, активный Wi-Fi интерфейс: `wlx002e2d515750` (`10.10.31.244/23`).
   - Пользователь `um1` состоит в группе `plugdev`, в системе активны USB-правила `/usr/lib/udev/rules.d/70-uaccess.rules` (`ID_DEBUG_APPLIANCE="android"`, `TAG+="uaccess"`), цели `sleep.target` и `suspend.target` замаскированы (`masked`), при этом учётная запись `um1` не включена в группу `sudo` — стенд разворачивается в автономном пользовательском режиме `~/phonefarm` + `systemctl --user phonefarm-stand.service` + `cron` watchdog (`@reboot` и `*/2 * * * *`).
2. **Физический смартфон `Google Pixel 10a` (`67031JEA321773`):**
   - Доверенный ключ `~/.android/adbkey` + `adbkey.pub` перенесён с `Arch Linux` на `Ubuntu` (`1:1 SHA-256`), благодаря чему при перетыкании USB-кабеля смартфон мгновенно подхвачен без запросов подтверждения отладки на экране.
3. **Защита от неавторизованного доступа в офисной сети:**
   - Веб-дашборд на `0.0.0.0:8765` закрыт обязательной авторизацией по паролю (`PHONEFARM_DASHBOARD_PASSWORD`): гости в подсети `10.10.30.0/23` блокируются на `/api/*` (`HTTP 401`) и `/ws/dashboard` (`WS 1008 / HTTP 403`).

---

## 2. Целевая архитектура и границы изоляции

### 2.1. Строгое соблюдение границ непересечения (Правило `AGENTS.md` §3)
- **Общее Ядро (`Shared Core`):**
  - `./backend/src/phonefarm/config.py`, `./.env.example` — опциональный параметр `PHONEFARM_DASHBOARD_PASSWORD` (`dashboard_password: str = ""`). При пустом значении локальная разработка (`127.0.0.1`) и существующие автотесты работают без изменений; при заданном пароле включается обязательная авторизация операторов.
  - `./backend/src/phonefarm/api/auth.py`, `./backend/src/phonefarm/api/app.py` — эндпоинты сессии оператора (`GET /api/auth/status`, `POST /api/auth/login`, `POST /api/auth/logout`), HTTP-защита всех управляющих маршрутов `/api/*` и WebSocket-защита `/ws/dashboard`.
  - `./frontend/src/api/client.ts`, `./frontend/src/App.tsx`, `./frontend/src/styles.css` — экран входа по паролю на русском языке («Вход в PhoneFarm Стенд») + кнопка «Выйти» в панели студии.
- **Направление Б.2 (`With Phone — Ubuntu Stand 24/7`):**
  - `./scripts/deploy_to_stand.sh`, `./firmware/host_setup/setup_linux_stand.sh` — поддержка как системного режима (`sudo` -> `/opt/phonefarm`), так и автономного пользовательского режима без `sudo` (`~/phonefarm` + `~/.config/systemd/user/phonefarm-stand.service` + `cron` `ensure_stand_alive.sh`), сохранение `data/` при повторных деплоях, передача `PHONEFARM_DASHBOARD_PASSWORD` и автогенерация `PHONEFARM_AGENT_TOKEN`.
- **Запрет на пересечение:** ни один файл Направления А (`./backend/src/phonefarm/dal/virtual/`, `./backend/src/phonefarm/simulator/`, `./runtimes/phone_free/`, `./docker-compose.phone-free.yml`) не затрагивается.

---

## 3. Спецификация парольной защиты Веб-дашборда для офисной сети

1. **Контракт авторизации оператора:**
   - `GET /api/auth/status` — публичный эндпоинт: возвращает `{"auth_required": bool, "authenticated": bool, "node_label": str}`.
   - `POST /api/auth/login` — принимает `{"password": "..."}`, сверяет пароль через `hmac.compare_digest` (константное время; при неверном пароле — задержка `0.35 с` и `HTTP 401`), выдаёт подписанный HMAC-SHA256 токен сессии в `HttpOnly; SameSite=Lax` cookie `pf_session` (срок `30 суток`, переживает рестарт службы и мгновенно инвалидируется при смене `PHONEFARM_DASHBOARD_PASSWORD`) и возвращает токен в JSON для совместимости с API/WebSocket-клиентами.
   - `POST /api/auth/logout` — очищает cookie `pf_session`.
2. **Закрытие управления телефоном для гостей:**
   - Без валидной сессии (`pf_session` cookie или `Authorization: Bearer <token>`) **все** маршруты `/api/*` (кроме `/api/health` и `/api/auth/*`) возвращают `HTTP 401 Unauthorized`.
   - Маршрут `/ws/dashboard` проверяет cookie `pf_session` (или `?token=` / `Authorization: Bearer`) **до** `websocket.accept()`: гости получают отказ (`1008` / `403`) без доступа к видеопотоку `PFVF` и ручным нажатиям `manual_tap` / `manual_swipe`.
   - Маршрут `/ws/device` остаётся изолированным под отдельным секретом `PHONEFARM_AGENT_TOKEN`, который `PhysicalPhoneManager` автоматически передаёт бортовому демону `phonefarm-agent --token ...` на `Google Pixel 10a` через `adb reverse`.
   - Статика React SPA (`/`, `/index.html`, `/assets/*`) отдаётся свободно, чтобы любой сотрудник в офисе по адресу `http://10.10.31.244:8765` сразу видел форму ввода пароля.

---

## 4. Критерии приёмки на боевом стенде Ubuntu (`10.10.31.244`) — ВЫПОЛНЕНЫ

1. Локально (`CI=true`) зелёные тесты (`pytest`, `mypy`, `vitest` + сборка `frontend/dist` и `phonefarm-agent-arm64`).
2. На `10.10.31.244` (`Ubuntu 26.04.1 LTS`) развёрнут автономный контур `~/phonefarm`, активна служба `phonefarm-stand.service` (`0.0.0.0:8765`) и сторожевой `cron` `ensure_stand_alive.sh`, цели сна замаскированы.
3. Проверка безопасности по сети:
   - Гость без пароля: `GET http://10.10.31.244:8765/api/devices` -> `HTTP 401`, `WS ws://10.10.31.244:8765/ws/dashboard` -> закрыт (`1008` / `403`).
   - Сотрудник офиса с паролем: `POST /api/auth/login` -> `HTTP 200`, полный доступ к Веб-дашборду из браузера по `http://10.10.31.244:8765`.
4. После переключения USB-кабеля `Google Pixel 10a` (`67031JEA321773`) с `Arch Linux` в USB-порт стенда `Ubuntu`:
   - Вотчдог автоматически подхватил смартфон без запросов на экране телефона (`connected_devices: 1`);
   - Подтверждены живой экран `PFVF` (`18.21–18.44 FPS`), проводной интернет `eth9` (`Wi-Fi OFF`, `IS_VALIDATED`), 2 контрольных сценария (`blueprint_apk_notes_and_settings` и `blueprint_account_auth`) и автовосстановление после аппаратного сброса USB (`4.67 с`).
