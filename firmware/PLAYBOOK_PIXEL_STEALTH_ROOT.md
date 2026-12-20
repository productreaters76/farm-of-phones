# Плейбук подготовки физического смартфона со скрытым Root и ядерным агентом `/dev/uinput` (Направление Б)

Связанные инструменты в папке `./firmware/`:
- `./firmware/verify_stealth_phone.py` — автоматическая проверка 10 критериев готовности и скрытности смартфона.
- `./firmware/host_setup/99-phonefarm-android.rules` — универсальные правила `udev` для любого Linux-сервера или ПК-стенда.
- `./firmware/host_setup/setup_arch_wifi_stand.sh` — автоматическая настройка выделенного ПК-стенда на `Arch Linux + Wi-Fi`.
- `../device_agent_android/` — статический `linux/arm64` бортовой демон `phonefarm-agent` (`/dev/uinput` + `PFDP/1.0`).

---

## 1. Поддерживаемые модели и профили разделов

| Профиль разделов | Модели (СТРОГО версии `Unlocked`, не Verizon!) | Раздел под LKM `KernelSU-Next` | Раздел под GKI-ядро с `SUSFS` | Контроль АКБ `24/7` у сервера |
| :--- | :--- | :--- | :--- | :--- |
| **`Modern GKI init_boot` (Флагманский)** | **`Google Pixel 10`**, **`Pixel 10 Pro`**, **`Pixel 10 Pro XL`**, **`Pixel 10a`**, а также `Pixel 9 / 8 / 7` | `init_boot.img` | `boot.img` (GKI 2.0 `6.6+ / 6.12`) | Штатный аппаратный **Bypass Charging (лимит 80% PMIC)** на `Tensor G5` + точное удержание `45–50%` через модуль `ACC` |
| **`Classic boot.img`** | `Google Pixel 6a`, `Google Pixel 5`, `OnePlus 8T / 9R` | `boot.img` | `boot.img` | Удержание `45–50%` через модуль `ACC` или прямое питание `4.25V` вместо АКБ |

---

## 2. Пошаговая подготовка смартфона (на примере `Google Pixel 10` / `Pixel 7`)

### Шаг 1. Разблокировка загрузчика
1. Включите смартфон, откройте *Настройки → О телефоне → 7 раз нажмите «Номер сборки»*.
2. В разделе *Система → Для разработчиков* включите **«Заводская разблокировка» (`OEM Unlocking`)** и **«Отладка по USB»**.
3. Подключите телефон к серверу/стенду по USB и выполните:
   ```bash
   adb reboot bootloader
   fastboot flashing unlock
   ```
   *(Подтвердите разблокировку кнопками громкости и питания на экране смартфона).*

### Шаг 2. Установка ядерного Root `KernelSU-Next + SUSFS`
- **Для `Google Pixel 10` серии (`10 / 10 Pro / 10 Pro XL / 10a`) и `Pixel 7 / 8 / 9`:**
  1. Скачайте заводской архив прошивки Google строго той же сборки, которая установлена на смартфоне, и извлеките из него `init_boot.img` и `boot.img`.
  2. Пропатчите `init_boot.img` через `KernelSU-Next Manager` (`ksud boot-patch -b init_boot.img`) либо используйте готовый GKI-образ `boot.img` с интегрированным патчем VFS `SUSFS` под вашу ветку ядра (`android15-6.6` / `android16-6.12`).
  3. Прошейте разделы:
     ```bash
     adb reboot bootloader
     fastboot flash init_boot kernelsu_patched_init_boot.img
     # При установке GKI-ядра с SUSFS:
     # fastboot flash boot gki_susfs_boot.img
     fastboot reboot
     ```
- **Для `Google Pixel 6a / 5`:** патчится и прошивается единый раздел `fastboot flash boot kernelsu_susfs_boot.img`.

### Шаг 3. Модули скрытия Root и безопасности питания `24/7`
В приложении `KernelSU-Next` установите модули (и перезагрузите устройство):
1. **`ZygiskNext` + `susfs4ksu`** — скрытие точек монтирования и следов модификации системы от непривилегированных приложений.
2. **`PlayIntegrityFork` + `TrickyStore`** — маскировка состояния загрузчика (`ro.boot.verifiedbootstate=green`) и прохождение `Play Integrity`.
3. **`ACC (Advanced Charging Controller)`** (на **Google Pixel 10** дополнительно включите в *Настройках → Батарея → Оптимизация зарядки → Ограничить до 80%* штатный аппаратный обход заряда PMIC):
   ```bash
   adb shell su -c "acc 50 45"
   ```

### Шаг 4. Отключение Wi-Fi на смартфоне и проверка 10 критериев скрытности
1. На самом смартфоне **выключите Wi-Fi** (чтобы исключить утечку домашних/офисных MAC-адресов роутеров `BSSID`). Используйте мобильный интернет SIM, проксированный USB-канал со стенда или проводной адаптер `USB-C -> Gigabit OTG-RJ45 + USB-PD`.
2. Запустите автодиагностику с ПК-стенда:
   ```bash
   python3 firmware/verify_stealth_phone.py
   ```
   Убедитесь, что результат — **`10/10 PASS`**.

### Шаг 5. Сборка и деплой статического бортового демона `/dev/uinput`
```bash
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go -C device_agent_android build \
  -o /tmp/phonefarm-agent-arm64 ./cmd/phonefarm-agent
```
После этого `PhysicalPhoneManager` (или запуск агента на стенде) загружает бинарник в `/data/adb/phonefarm/phonefarm-agent`, и реальный смартфон мгновенно появляется в Веб-дашборде со статусом `ONLINE` и поддержкой ядерного мультитача `/dev/uinput`!
