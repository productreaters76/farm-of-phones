# Пошаговый TDD-план Направления Б («С телефоном»): `track_b_physical_phone_root_20261220`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% — ВСЕ ФАЗЫ 1–4 ПОДТВЕРЖДЕНЫ НА ФИЗИЧЕСКОМ `Google Pixel 10a` (`67031JEA321773`, `2026-12-21`)**

---

## Фаза 1: Статический бортовой демон `device_agent_android` и ядерный кодек `/dev/uinput` (Локально, TDD)
- [x] **1.1 (Red):** Написаны Go unit-тесты (`internal/uinput/touch_test.go`, `internal/pfdp/pfvf_test.go`) генератора 24-байтных ядерных структур `struct input_event` (Multi-Touch Type B) под экраны `Google Pixel 10 / 10 Pro XL / 7`.
- [x] **1.2 (Green):** Реализован `./device_agent_android/` на чистой стандартной библиотеке Go (`0` внешних зависимостей, кросс-компиляция `GOOS=linux GOARCH=arm64 CGO_ENABLED=0`): модуль `/dev/uinput`, клиент `PFDP/1.0` (`ws://` и `wss://` с `Bearer` токеном), сборщик `uiautomator` XML и упаковщик `PFVF`.
- [x] **1.3 (Verify):** Пройдены `go test ./...`, кросс-компиляция `linux/arm64` и живой межъязыковой E2E-тест `Go phonefarm-agent <-> Python phonefarm-core` с верификацией бинарного потока `struct input_event` (`288` байт).

## Фаза 2: Переносимый серверный коннектор и Edge-мост физических смартфонов (`dal/physical/`) (Локально, TDD)
- [x] **2.1 (Red):** Написаны тесты в `backend/tests/physical/test_physical_and_firmware.py` на обнаружение USB-смартфона, деплой статического `arm64`-агента (локально и для удаленного Wi-Fi стенда) и контроль температуры АКБ.
- [x] **2.2 (Green):** Реализован `PhysicalPhoneManager` в изолированном пакете `backend/src/phonefarm/dal/physical/` (`0` пересечений с `dal/virtual/`).
- [x] **2.3 (Verify):** Пройден `CI=true pytest backend/tests/physical`.

## Фаза 3: Плейбук стелс-прошивки (включая `Google Pixel 10`), настройка Wi-Fi стенда Arch Linux и автодиагностика (`./firmware/`)
- [x] **3.1:** Подготовлены `./firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md` (`Google Pixel 10` серии с `init_boot.img` + `boot.img`, Bypass Charging + `ACC`, а также `Pixel 6a / 7 / 8 / 9 / 5`), универсальные правила `./firmware/host_setup/99-phonefarm-android.rules`, автоскрипт настройки выделенного ПК под столом `./firmware/host_setup/setup_arch_wifi_stand.sh` и руководство `./artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md`.
- [x] **3.2:** Реализован и протестирован диагностический скрипт `./firmware/verify_stealth_phone.py` (`10/10` критериев скрытности Root, прав `/dev/uinput` и отключения Wi-Fi на телефоне).

## Фаза 4: Прошивка купленного смартфона и боевой запуск (`2026-12-21`)
- [x] **4.1:** Серийник `67031JEA321773` (`Google Pixel 10a NAU Unlocked`, экран `1080×2424`) занесен в `./artifacts/00_ACCESS_AND_CREDENTIALS.md`, выполнена прошивка `Stock Android 17 (CP3A.261005.005) + KernelSU-Next v3.4.2 + SUSFS v2.3.0 + ZygiskNext + PlayIntegrityFork + TrickyStore` + аппаратный лимит заряда `80%`, подтверждено `verify_stealth_phone.py` (`10/10 PASS`).
- [x] **4.2:** Развернут статический `arm64`-бинарник `/data/adb/phonefarm/phonefarm-agent` (с автозапуском `/data/adb/service.d/99-phonefarm-agent.sh` и лаунчером `./scripts/run_physical.py`), подтверждено подключение смартфона в Веб-дашборде с живым потоком `PFVF PNG` `1080×2424`.
- [x] **4.3:** Выполнен живой многошаговый сценарий `./scenarios/physical_pixel_settings_navigation.yaml` (`6/6` шагов `completed`) на физическом `Pixel 10a` через ядерный мультитач `/dev/uinput` (отчет: `./artifacts/14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md`).
