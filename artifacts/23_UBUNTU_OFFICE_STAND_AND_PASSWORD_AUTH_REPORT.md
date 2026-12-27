# Отчет о развертывании автономного офисного стенда Ubuntu (`10.10.31.244`), парольной защите Веб-дашборда и переносе `Google Pixel 10a` (Track 08 + Направление Б.2 / P1)

**Дата приемки:** `2026-12-25`
**Статус:** **`ЗАВЕРШЕНО НА 100% (P1 Принят на реальном железе)`**
**Связанные треки:**
- `./conductor/tracks/track_08_office_lan_auth_and_ubuntu_stand_20261225/spec.md`
- `./conductor/tracks/track_08_office_lan_auth_and_ubuntu_stand_20261225/plan.md`
- `./conductor/tracks/track_b2_autonomous_arch_stand_20261221/plan.md`
- `./artifacts/00_ACCESS_AND_CREDENTIALS.md`

---

## 1. Итоги развертывания инфраструктурного стенда `Ubuntu` (`10.10.31.244`)

| Параметр | Фактическое проверенное состояние |
|---|---|
| **ОС и узел стенда** | `Ubuntu 26.04.1 LTS` (`hostname: 2it1`, `node_label: phonefarm-stand`) |
| **Сетевой контур офиса** | Wi-Fi `CLEEQ`, IP **`10.10.31.244/23`** (`wlx002e2d515750`), Веб-дашборд **`http://10.10.31.244:8765`**, SSH `um1@10.10.31.244:22` |
| **Режим 24/7 и защита от сна** | Системные `sleep.target` и `suspend.target` замаскированы (`masked`); активна пользовательская служба `systemctl --user phonefarm-stand.service` (`Restart=always`) + сторожевой `cron` `ensure_stand_alive.sh` (`@reboot` и `*/2 * * * *` с ARP-удержанием шлюза Wi-Fi) |
| **Права USB и доверие ADB** | Пользователь `um1` состоит в группе `plugdev`, активны системные правила `70-uaccess.rules`; перенесен доверенный ключ `~/.android/adbkey` (`1:1 SHA-256`) и `platform-tools v37.0.3` (`Android 17`) |

---

## 2. Проверка парольной защиты Веб-дашборда для внутренней сети офиса

- Реализован HMAC-SHA256 менеджер операторских сессий (`./backend/src/phonefarm/api/auth.py`, `PHONEFARM_DASHBOARD_PASSWORD`) и русскоязычный экран входа «Вход в PhoneFarm Стенд» с кнопкой выхода в боковой панели студии.
- При пустом `PHONEFARM_DASHBOARD_PASSWORD=""` сохраняется 100% обратная совместимость локальной разработки; на боевом стенде включена обязательная авторизация (`dashboard_auth_required: true`).
- **Сетевая проверка из офисной подсети (`10.10.30.0/23`):**
  - Неавторизованный гость: `GET /api/devices` -> **`HTTP 401`**, `WS /ws/dashboard` -> **`HTTP 403 / WS 1008`** (видеопоток экрана смартфона и ручное управление полностью закрыты).
  - Сотрудник офиса с паролем из `./artifacts/00_ACCESS_AND_CREDENTIALS.md`: `POST /api/auth/login` -> **`HTTP 200`** (`HttpOnly; SameSite=Lax` cookie `pf_session` на 30 суток), открывается полный доступ к студии и живому потоку `PFVF`.
  - Контур бортового агента `/ws/device` изолирован отдельным секретом `PHONEFARM_AGENT_TOKEN`.

---

## 3. Перенос физического `Google Pixel 10a` (`67031JEA321773`) и живые испытания на стенде

### 3.1. Автоподхват по USB, видеопоток и проводной интернет `eth9`
1. После переключения USB-кабеля `Google Pixel 10a` (`67031JEA321773`) из `Arch Linux` в USB-порт машины `Ubuntu` (`10.10.31.244`) устройство определено ядром (`Bus 001 Device 005: ID 18d1:4ee7 Google Inc. Nexus/Pixel Device`) и мгновенно авторизовано `adb` в статусе `device` **без единого всплывающего запроса на экране телефона**.
2. Фоновый `PhysicalPhoneManager.run_usb_hotplug_loop` автоматически поднял туннели `UsbFfs tcp:8765` (`PFDP/1.0`) и `UsbFfs tcp:10808` (проводной USB-интернет), зарегистрировал смартфон онлайн (`connected_devices: 1`, АКБ `80%` — активна аппаратная защита `charging paused for battery protection`).
3. **Скорость живого видеопотока по офисной сети (`10.10.31.244 -> 10.10.31.35`):** `37` кадров за `2.03 с` (**`18.21 FPS`**, `PFVF JPEG 540×1212`, средний кадр `~49.8 КБ`).
4. **Сетевая гигиена и проводной интернет смартфона:**
   - `wifi_on=0`, `wifi_scan_always_enabled=0`, `ble_scan_always_enabled=0` (0 радиоутечек Wi-Fi BSSID).
   - Поднят виртуальный проводной интерфейс `eth9` (`10.254.200.2/24`), в статус-баре Android 17 активен значок `Ethernet.`, в `ConnectivityService` соединение имеет статус `Transports: ETHERNET`, `IS_VALIDATED`, `NOT_VPN`, `100000Kbps`.

### 3.2. Боевые контрольные сценарии на удаленном стенде Ubuntu
1. **Контрольный сценарий №1 — Офлайн APK + Gboard `/dev/uinput` (`RU/EN/спецсимволы`) + системные Настройки Android:**
   - Сценарий: `blueprint_apk_notes_and_settings` (`4. Сборка: Приложение APK (Fossify Notes) + Настройки Android`).
   - Run ID: `a6e5eb50-8ed2-4f26-b3a7-6f029ae3176b`.
   - Итог: **`completed` за `32.27 с`**, `verification_report.overall_status = "verified"`, **`10/10` шагов и `2/2` блока подтверждены контуром САР** (проверка/сброс `fossify-notes.apk`, физический набор по клавишам Gboard строки `Привет, PhoneFarm! Заметка №1 (UTF-8 & тест !@#$%?)`, удержание заметки `/dev/uinput`, прокрутка Безье в `Настройки -> О телефоне` и верификация `Pixel 10a`).
2. **Контрольный сценарий №2 — Живой Web по проводному USB `eth9` + AI-супервизор `grok-4.7` + Gboard `/dev/uinput`:**
   - Сценарий: `blueprint_account_auth` (`1. Сборка: Вход в аккаунт на сайте (Ветвление сессии + AI + Gboard)` на `https://automationexercise.com/login`).
   - Дополнительно усилен селектор шага `b1_site_login__accept_cookies` (`content_desc: Consent`, `timeout_ms: 2200`) под GDPR-диалог мобильного Chrome на Android 17 и синхронизирован на стенд.
   - Run ID: `9ca84a80-eebc-498a-8213-1ada202e6ac1`.
   - Итог: **`completed` за `48.92 с`**, `verification_report.overall_status = "verified"` (`used_ai_check: true`), AI-развилка `grok-4.7` (`apiai.cods.live`) корректно распознала форму входа, Gboard автоматически переключилась с `RU` на `EN` на поле `<input type="email">` через `SpacePicker`, выполнила 42 физических касания логина и 15 касаний пароля, вошла в аккаунт и подтвердила `Logout` / `Logged in as`.

### 3.3. Испытание автовосстановления при аппаратном сбросе / переподключении USB
- Выполнен аппаратный сброс USB-контроллера смартфона через системный HAL Android 17 (`svc usb resetUsbGadget`):
  - До сброса: `Bus 001 Device 005: ID 18d1:4ee7 Google Inc. Nexus/Pixel Device`.
  - На отметке `1.13 с`: зафиксирован разрыв USB-шины (`connected_devices: 0`).
  - Ядро Ubuntu перенумеровало устройство как `Bus 001 Device 006: ID 18d1:4ee7`.
  - На отметке **`5.80 с`** (время чистого автовосстановления **`4.67 с`**): `PhysicalPhoneManager` автоматически восстановил оба туннеля `UsbFfs tcp:8765` и `UsbFfs tcp:10808`, переподключил бортовой агент (`connected_devices: 1`) и возобновил живой поток `PFVF` на скорости **`18.44 FPS`** без участия человека.
