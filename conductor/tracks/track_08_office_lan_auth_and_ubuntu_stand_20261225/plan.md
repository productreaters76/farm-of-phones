# Пошаговый TDD-план Трека 08 + Б.2 («Парольный вход для офиса + Развертывание Ubuntu `10.10.31.244` и перенос `Pixel 10a`»): `track_08_office_lan_auth_and_ubuntu_stand_20261225`

Связанная спецификация: `./spec.md`
Отчет приемки: `../../../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md`
Статус: **ЗАВЕРШЕН НА 100% (`2026-12-25`, P1 принят на боевом стенде Ubuntu с `Google Pixel 10a`)**

---

## Фаза 1: Локальная разработка парольного входа в Веб-дашборд (`Local-First + TDD`, `Shared Core`)
- [x] **1.1 (Red — Backend Auth Tests):** Создан `./backend/tests/test_dashboard_password_auth.py` (`3/3 PASS`):
  - при пустом `dashboard_password=""` все маршруты `/api/*` и `/ws/dashboard` открыты (100% обратная совместимость для локальной отладки);
  - при заданном `dashboard_password` неавторизованные запросы к `/api/devices`, `/api/runs`, `/api/scenarios`, `/api/entities` возвращают `HTTP 401`, а подключение гостя к `/ws/dashboard` отклоняется кодом `1008`;
  - публичными остаются только `/api/health`, `/api/auth/status`, `/api/auth/login`, `/api/auth/logout`, статика SPA и изолированный контур `/ws/device` (под `agent_token`);
  - `POST /api/auth/login` с неверным паролем возвращает `HTTP 401`, с верным — `HTTP 200` + `HttpOnly` cookie `pf_session` + токен, открывающий `/api/*` и `/ws/dashboard`, а `POST /api/auth/logout` и ротация пароля сбрасывают доступ.
- [x] **1.2 (Green — Backend Implementation):**
  - Добавлен `dashboard_password: str = ""` (`PHONEFARM_DASHBOARD_PASSWORD`) в `./backend/src/phonefarm/config.py` и `./.env.example`.
  - Реализованы HMAC-SHA256 менеджер сессий `./backend/src/phonefarm/api/auth.py`, HTTP-middleware и проверка сессии в `/ws/dashboard` внутри `./backend/src/phonefarm/api/app.py`.
- [x] **1.3 (Red/Green — Frontend Login Gate):**
  - Обновлён `./frontend/src/api/client.ts` (`getAuthStatus`, `loginDashboard`, `logoutDashboard`, `credentials: "same-origin"`, перехват `HTTP 401` с переводом на экран входа).
  - Добавлены в `./frontend/src/App.tsx` и `./frontend/src/styles.css` экран входа по паролю на русском языке («Вход в PhoneFarm Стенд») + кнопка выхода в панели студии (`rail-logout-btn`).
  - Добавлен фронтенд-тест `./frontend/tests/DashboardAuth.test.tsx` (`PASS`, общий прогон `16/16 PASS`).
- [x] **1.4 (Local Verify):**
  - Проверены `pytest`, `mypy`, `vitest` (`16/16`) и сборка `frontend/dist` + `phonefarm-agent-arm64`.

## Фаза 2: Выкатка автономного стенда 24/7 на Ubuntu (`10.10.31.244`) с офисным доступом
- [x] **2.1 (Подготовка скрипта деплоя):**
  - Обновлён `./scripts/deploy_to_stand.sh`: исключено затирание удалённой папки `data/` (`EntityVaultDB`) при `rsync --delete`, добавлена проброска `PHONEFARM_DASHBOARD_PASSWORD`, автогенерация/сохранение `PHONEFARM_AGENT_TOKEN` и полноценный автономный режим без `sudo` (`~/phonefarm` + `systemctl --user phonefarm-stand.service` + `cron` `ensure_stand_alive.sh` с ARP keepalive шлюза Wi-Fi).
- [x] **2.2 (Настройка SSH и выкат на `um1@10.10.31.244`):**
  - Установлен ключ `~/.ssh/phonefarm_stand_ed25519.pub` с сохранением парольного SSH-входа для сотрудников офиса, перенесён доверенный ключ `~/.android/adbkey` (`1:1 SHA-256`), все доступы и сгенерированный пароль дашборда записаны в `./artifacts/00_ACCESS_AND_CREDENTIALS.md`.
  - Выполнен боевой деплой на `um1@10.10.31.244` (`Ubuntu 26.04.1 LTS`, `~/phonefarm`, `adb v37.0.3`, `phonefarm-stand.service` активен на `0.0.0.0:8765`).
- [x] **2.3 (Сетевая проверка безопасности стенда):**
  - Проверено по офисной сети `10.10.30.0/23`: `GET http://10.10.31.244:8765/api/health` -> `HTTP 200` (`dashboard_auth_required: true`), гостевой `/api/devices` -> `HTTP 401`, гостевой `/ws/dashboard` -> `HTTP 403 / WS 1008`, вход по паролю `POST /api/auth/login` -> `HTTP 200` + `pf_session` + рабочий WebSocket `101 Switching Protocols`.

## Фаза 3: Физический перенос `Google Pixel 10a` (`67031JEA321773`) на Ubuntu и приёмка P1
- [x] **3.1:** Переключён USB-кабель `Google Pixel 10a` (`67031JEA321773`) из `Arch Linux` в USB-порт стенда `Ubuntu` (`10.10.31.244`).
- [x] **3.2:** Подтверждён автоматический подхват телефона вотчдогом без запросов на экране (`connected_devices: 1`, поток `PFVF` `18.21–18.44 FPS`, проводной интернет `eth9` `IS_VALIDATED` при `wifi_on=0`), успешно выполнены 2 боевых контрольных сценария (`blueprint_apk_notes_and_settings` — `32.27 с`, `2/2 verified`; `blueprint_account_auth` — `48.92 с`, `1/1 verified` с `grok-4.7`) и проверено автовосстановление при аппаратном сбросе/переподключении USB (`svc usb resetUsbGadget`, `Bus 001 Device 005 -> 006`, самовосстановление за `4.67 с`).
- [x] **3.3:** Зафиксирован итоговый отчёт в `./artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md` и обновлён статус **P1** в `./conductor/tracks.md`.
