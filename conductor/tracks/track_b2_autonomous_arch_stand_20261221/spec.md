# Спецификация Направления Б.2 («Автономный сервер 24/7 на ПК-стенде Ubuntu 24»): `track_b2_autonomous_arch_stand_20261221`

## Название
**Направление Б.2 («С телефоном» — Стенд `24/7`): Автономный сервер `PhoneFarm` на выделенном сетевом ПК-стенде `Ubuntu 24.04 LTS` (`0.0.0.0:8765`, автоподхват USB Hotplug + безопасный USB-интернет `eth9`, `systemd`, `mDNS phonefarm-stand.local` и кросс-дистрибутивный однокомандный деплой)**

## Главная цель трека
Превратить второй сетевой ПК под столом на **`Ubuntu 24` (`Ubuntu 24.04 LTS`)** (с полной совместимостью и для `Arch / Debian`) в автономный `Headless 24/7` сервер фермы смартфонов:
1. При включении питания стенда `Ubuntu 24` без монитора и клавиатуры автоматически поднимаются сеть, `ssh.service` (`openssh-server`), `avahi-daemon` (`phonefarm-stand.local`), правила USB `99-phonefarm-android.rules` (`plugdev` + `uaccess`), актуальный `adb` (`platform-tools v37+` для `Android 17`) и системная служба `phonefarm-stand.service` (`0.0.0.0:8765` + локальный релей USB-интернета `127.0.0.1:10808`).
2. Любой подключенный или переткнутый по USB смартфон (начиная с боевого `Google Pixel 10a` `67031JEA321773`) автоматически обнаруживается в фоне каждые 3 секунды, получает оба проброса `adb reverse` (`tcp:8765` для `PFDP/1.0` и `tcp:10808` для проводного интернета `eth9` при выключенном Wi-Fi) и поднимает бортовой агент `/dev/uinput` без ручного перезапуска сервера и без повторного запроса «Разрешить отладку по USB?» на экране телефона.
3. Веб-дашборд (включая `Scenario DSL v1.3`, каталог `./apps/` для `.apk`, русский `UTF-8` ввод и AI-супервизор) доступен с основного ПК (`Arch Linux`), ноутбука или планшета в сети по адресу `http://<IP-стенда>:8765` и по постоянному локальному имени `http://phonefarm-stand.local:8765`, а сценарии продолжают выполняться `24/7`, даже когда основной рабочий ПК выключен.

---

## 1. Строгая зона изоляции (0% пересечений с Направлением А)
- **Разрешенные директории трека:**
  - `./backend/src/phonefarm/dal/physical/` — фоновый цикл автоподхвата и самовосстановления USB-смартфонов (`USB Hotplug & Reverse Watchdog` для `PFDP` и `UsbNetworkRelay`).
  - `./scripts/run_physical.py` и `./scripts/deploy_to_stand.sh` — автономный запуск физического контура и скрипт удаленной выкатки на `Ubuntu 24` по SSH (включая перенос доверенного `~/.android/adbkey`, каталога `./apps/`, `.env` и свежего бинарника `platform-tools/adb v37+`).
  - `./firmware/host_setup/` — кросс-дистрибутивный скрипт `./firmware/host_setup/setup_linux_stand.sh` (`Ubuntu 24 / Debian apt` + `Arch pacman`), шаблон службы `./firmware/host_setup/phonefarm-stand.service` и USB-правила `99-phonefarm-android.rules`.
  - `./backend/tests/physical/` — модульные TDD-тесты фонового USB-вотчдога, перетыкания кабеля, конфигурации `systemd` и кросс-дистрибутивной настройки `Ubuntu 24`.
- **Запрет на пересечение:** ни один файл из `./backend/src/phonefarm/dal/virtual/`, `./backend/src/phonefarm/simulator/`, `./runtimes/phone_free/` или `./docker-compose.phone-free.yml` не затрагивается.

---

## 2. Функциональные требования (с учетом `Ubuntu 24.04 LTS` и `Track 04`)

### 2.1. Фоновый USB Hotplug & Auto-Recovery Watchdog (`PhysicalPhoneManager`)
- На автономном стенде сервер стартует при подаче питания (в том числе до втыкания USB-кабеля), а телефон может быть переткнут или перезагружен на горячую.
- В `PhysicalPhoneManager` реализуются `ensure_usb_phone_connected(...)` и асинхронный цикл `run_usb_hotplug_loop(poll_interval_sec=3.0)`:
  - опрашивает `discover_usb_serials()`;
  - для каждого подключенного смартфона в состоянии `device`, который еще не подключен по `PFDP/1.0` в `DeviceRegistry` (или потерял WebSocket-сессию), автоматически восстанавливает `adb reverse tcp:<port> tcp:<port>` (и `adb reverse tcp:<usb_net_port> tcp:<usb_net_port>`, если включен безопасный USB-интернет `eth9`) и гарантирует запуск `/data/adb/phonefarm/phonefarm-agent` (с автодеплоем свежего `arm64`-бинарника при первичном подключении или обновлении);
  - при отключении кабеля очищает состояние отслеживания данного серийного номера, чтобы при повторном втыкании туннели и бортовой агент мгновенно поднялись заново;
  - устойчив к временным ошибкам `adb` (логирует предупреждение, не прерывая работу сервера).

### 2.2. Учет особенностей ОС `Ubuntu 24.04 LTS` (`setup_linux_stand.sh`)
Кросс-дистрибутивный скрипт `./firmware/host_setup/setup_linux_stand.sh` автоматически определяет `Ubuntu / Debian` (`/etc/os-release` / `apt-get`) или `Arch Linux` (`pacman`):
1. **Пакеты и службы `Ubuntu 24`:**
   - устанавливает `openssh-server`, `avahi-daemon`, `libnss-mdns`, `curl`, `ca-certificates`, `python3`, `python3-venv`, `rsync`;
   - включает и запускает **`ssh`** (`systemctl enable --now ssh` — в `Ubuntu 24.04` используется `ssh.service` / `ssh.socket`, а не `sshd.service`) и `avahi-daemon`.
2. **Брандмауэр `UFW` на `Ubuntu 24`:**
   - если `ufw` активен (`ufw status | grep -q "Status: active"`), автоматически разрешает локальный доступ к портам `22/tcp` (SSH), `8765/tcp` (PhoneFarm Web Dashboard) и `5353/udp` (mDNS `phonefarm-stand.local`).
3. **Запрет сна `Headless 24/7` (включая `Ubuntu 24 Desktop / Laptop`):**
   - маскирует `sleep.target suspend.target hibernate.target hybrid-sleep.target`;
   - создает `/etc/systemd/logind.conf.d/99-phonefarm-headless.conf` (`HandleLidSwitch=ignore`, `HandleLidSwitchExternalPower=ignore`, `IdleAction=ignore`), чтобы стенд не уснул ни от простоя GNOME/GDM, ни от закрытой крышки.
4. **Права USB без `sudo` и свежий `adb` для `Android 17`:**
   - устанавливает `./firmware/host_setup/99-phonefarm-android.rules` в `/etc/udev/rules.d/`, добавляет целевого пользователя стенда в группу `plugdev` (`usermod -aG plugdev <user>`) и перезагружает `udevadm`;
   - использует официальный `platform-tools v37+` (`tools/platform-tools/adb`, поставляемый при деплое с рабочей машины или скачиваемый с `dl.google.com`), так как стоковый пакет `apt install adb` в Ubuntu старее `Android 17` на `Pixel 10a`.
5. **Окружение Python на `Ubuntu 24`:**
   - `Ubuntu 24.04` штатно поставляется с **`Python 3.12`**, что на 100% совпадает с `requires-python = ">=3.12"` в `./backend/pyproject.toml`; скрипт устанавливает `uv` (если еще не установлен) для быстрой и воспроизводимой сборки `backend/.venv`.

### 2.3. Служба `systemd` (`24/7`) и постоянный адрес `phonefarm-stand.local`
- Шаблон `./firmware/host_setup/phonefarm-stand.service`:
  - запускает `scripts/run_physical.py --host 0.0.0.0 --port 8765` от пользователя стенда после `network-online.target`;
  - подхватывает `.env` стенда (`PHONEFARM_BIND_HOST=0.0.0.0`, настройки AI-шлюза) и автоматически перезапускается при сбоях (`Restart=always`, `RestartSec=3`).
- При передаче `--hostname phonefarm-stand` стенд получает постоянное сетевое имя `phonefarm-stand.local`.

### 2.4. Однокомандная выкатка с рабочей машины на `Ubuntu 24` (`./scripts/deploy_to_stand.sh`)
- Скрипт `./scripts/deploy_to_stand.sh <user@ubuntu-stand>` выполняет с основной машины:
  1. сборку актуального фронтенда `frontend/dist` и статического `arm64`-агента `phonefarm-agent` (включая встроенный `pf_clip.dex` и мост `eth9`);
  2. синхронизацию кода проекта, каталога `./apps/` (`.apk`) и актуального `adb` (`platform-tools v37.0.3`) на стенд `Ubuntu 24` по `rsync`/`ssh`;
  3. перенос доверенного ключа `~/.android/adbkey` и `~/.android/adbkey.pub` с рабочей машины на стенд (`0600`/`0644`), чтобы `Google Pixel 10a` при втыкании USB-кабеля в `Ubuntu 24` **мгновенно** переходил в статус `device` без состояния `unauthorized` и окон подтверждения на экране;
  4. сборку Python-окружения на стенде (`uv sync --project backend`), активацию `phonefarm-stand.service` и проверку `GET http://<ubuntu-stand>:8765/api/health`.
