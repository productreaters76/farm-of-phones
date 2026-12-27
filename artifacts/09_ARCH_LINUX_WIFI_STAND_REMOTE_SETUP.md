# Превращение выделенного ПК под столом (`Ubuntu 24.04 LTS` / `Arch Linux` + Wi-Fi/LAN) в автономный стенд PhoneFarm `24/7` с USB-телефонами

Дата фиксации: `2026-12-20` (обновлено под **`Ubuntu 24.04 LTS`** `2026-12-21`)
Связанные скрипты автоматизации:
- `./firmware/host_setup/setup_linux_stand.sh` — кросс-дистрибутивная настройка стенда (`Ubuntu 24 / Debian` и `Arch Linux`)
- `./firmware/host_setup/setup_arch_wifi_stand.sh` — профиль `Arch Linux`
- `./firmware/host_setup/99-phonefarm-android.rules` — универсальные правила `udev` (`plugdev` + `uaccess`) для USB-смартфонов (`Google Pixel 10a / 10 / 7 / 6a` и др.)
- `./scripts/preflight_host_check.py` — диагностика готовности стенда

---

## 0. Быстрый старт для вашего второго ПК на `Ubuntu 24` (`Ubuntu 24.04 LTS`)

На `Ubuntu 24` пакет SSH называется `openssh-server`, а системная служба — **`ssh`** (не `sshd`). Чтобы один раз включить удаленный доступ и закрепить за стендом постоянное сетевое имя **`phonefarm-stand.local`**, выполните на ПК с `Ubuntu 24` одну команду:

```bash
sudo apt update && sudo apt install -y openssh-server avahi-daemon libnss-mdns && sudo hostnamectl set-hostname phonefarm-stand && sudo systemctl enable --now ssh avahi-daemon && (sudo ufw status | grep -q "Status: active" && sudo ufw allow 22/tcp && sudo ufw allow 8765/tcp && sudo ufw allow 5353/udp || true) && echo "USER=$(whoami)" && ip -4 -br addr
```

После этого с вашего основного ПК (`Arch Linux`, где `avahi` уже установлен) стенд сразу будет доступен и по IP, и по постоянному имени **`ssh <USER>@phonefarm-stand.local`**, а дашборд после выкатки — по **`http://phonefarm-stand.local:8765`**.

### Важные нюансы `Ubuntu 24.04 LTS`, которые автоматически закрывает `Track B.2`
1. **`Python 3.12` из коробки:** в `Ubuntu 24.04` системный Python — `3.12`, что на 100% совпадает с `requires-python = ">=3.12"` нашего бэкенда (`./backend/pyproject.toml`).
2. **Свежий `adb v37+` для `Android 17` (`Pixel 10a`):** пакет `apt install adb` в репозиториях Ubuntu старее `Android 17`, поэтому скрипт деплоя сразу переносит на стенд официальный Google `platform-tools v37.0.3` (`adb`), проверенный на вашем `Pixel 10a`.
3. **Права USB (`plugdev` + `udev`) и бесшовный ключ ADB:** на свежей Ubuntu без правил `/etc/udev/rules.d/99-phonefarm-android.rules` телефон в `adb` пишет `no permissions`, а на новом ПК просит нажать «Разрешить» на экране. Автоскрипт ставит `udev`-правила, добавляет пользователя в `plugdev` и переносит ваш доверенный `~/.android/adbkey`, поэтому `Pixel 10a` подхватывается сразу без единого окна на экране.
4. **Запрет автосна GNOME / крышки ноутбука:** маскируются `sleep.target / suspend.target` и настраивается `logind` (`HandleLidSwitch=ignore`, `IdleAction=ignore`), чтобы `Ubuntu 24 Desktop` не засыпала через 15 минут без монитора.

---

## 1. Архитектурная оценка и безопасность сети

1. **ПК под столом работает полностью без монитора, мыши и клавиатуры (`Headless 24/7`):** при включении питания он сам поднимает сеть, никогда не засыпает, поднимает `SSH` и службу `phonefarm-stand.service`.
2. **Важнейший совет по антифроду (Wi-Fi на ПК vs интернет на самом телефоне):**
   - То, что **сам ПК-стенд (`Ubuntu 24`)** подключен к роутеру по **Wi-Fi или кабелю**, **абсолютно безопасно** — приложения внутри Android не видят сетевую карту вашего Linux-ПК.
   - А вот **на самом смартфоне (`Pixel 10a`)**, подключенном к стенду по USB, домашний Wi-Fi держим **выключенным** (мы уже отключили Wi-Fi и `wifi_scan_always_enabled=0`), чтобы Google Play Services не сканировал MAC-адреса `BSSID` роутеров.

---

## 2. Два варианта работы PhoneFarm на ПК-стенде под столом

### Вариант 1: «Автономный сервер `24/7` под столом» *(Выбранный основной режим)*
- На стенде `Ubuntu 24` работает служба `phonefarm-stand.service` (`PHONEFARM_BIND_HOST=0.0.0.0`, `PHONEFARM_PORT=8765`), а `Pixel 10a` воткнут в его USB-порт.
- Фоновый `USB Hotplug Watchdog` автоматически подхватывает смартфон при старте или перетыкании кабеля.
- Со своего основного ПК (или планшета) вы открываете в браузере **`http://<IP-стенда>:8765`** или **`http://phonefarm-stand.local:8765`** — сценарий продолжает выполняться на стенде `24/7`, даже если основной ПК выключить.

### Вариант 2: «Выносной USB-мост (`Edge Bridge`) к вашей основной машине»
- Веб-дашборд запущен на основном компьютере (или VPS), а стенд под столом пробрасывает подключенные USB-смартфоны по сети в центральный дашборд через `/ws/device` с токеном `PHONEFARM_AGENT_TOKEN`.

---

## 3. Настройка автоподключения Wi-Fi до входа пользователя (для `Ubuntu 24` и `Arch Linux` с `NetworkManager`)

Если стенд подключен по Wi-Fi (а не по Ethernet-кабелю), чтобы Wi-Fi поднимался сразу при включении питания **до входа пользователя** и без засыпания Wi-Fi карты:
```bash
sudo nmcli connection modify "ИМЯ_ВАШЕГО_WIFI" \
  connection.autoconnect yes \
  connection.autoconnect-retries 0 \
  connection.permissions "" \
  802-11-wireless.powersave 2
```
*(Параметр `802-11-wireless.powersave 2` отключает энергосбережение Wi-Fi адаптера на `Ubuntu 24`, чтобы пинг до стенда и видеопоток экрана телефона никогда не фризили).*
