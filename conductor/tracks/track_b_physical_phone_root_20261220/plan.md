# Пошаговый TDD-план Направления Б («С телефоном»): `track_b_physical_phone_root_20261220`

Связанная спецификация: `./spec.md`
Статус: **ФАЗЫ 1–3 ЗАВЕРШЕНЫ НА 100% ЛОКАЛЬНО (`2026-12-20`); ФАЗА 4 ГОТОВА К ЗАПУСКУ СРАЗУ ПОСЛЕ ПОКУПКИ СМАРТФОНА**

---

## Фаза 1: Статический бортовой демон `device_agent_android` и ядерный кодек `/dev/uinput` (Локально, TDD)
- [x] **1.1 (Red):** Написаны Go unit-тесты (`internal/uinput/touch_test.go`, `internal/pfdp/pfvf_test.go`) генератора 24-байтных ядерных структур `struct input_event` (Multi-Touch Type B) под экраны `Google Pixel 10 / 10 Pro XL / 7`.
- [x] **1.2 (Green):** Реализован `./device_agent_android/` на чистой стандартной библиотеке Go (`0` внешних зависимостей, кросс-компиляция `GOOS=linux GOARCH=arm64 CGO_ENABLED=0`): модуль `/dev/uinput`, клиент `PFDP/1.0` (`ws://` и `wss://` с `Bearer` токеном) и упаковщик `PFVF`.
- [x] **1.3 (Verify):** Пройдены `go test ./...`, кросс-компиляция `linux/arm64` и живой межъязыковой E2E-тест `Go phonefarm-agent <-> Python phonefarm-core` с верификацией бинарного потока `struct input_event` (`288` байт).

## Фаза 2: Переносимый серверный коннектор и Edge-мост физических смартфонов (`dal/physical/`) (Локально, TDD)
- [x] **2.1 (Red):** Написаны тесты в `backend/tests/physical/test_physical_and_firmware.py` на обнаружение USB-смартфона, деплой статического `arm64`-агента (локально и для удаленного Wi-Fi стенда) и контроль температуры АКБ.
- [x] **2.2 (Green):** Реализован `PhysicalPhoneManager` в изолированном пакете `backend/src/phonefarm/dal/physical/` (`0` пересечений с `dal/virtual/`).
- [x] **2.3 (Verify):** Пройден `CI=true pytest backend/tests/physical`.

## Фаза 3: Плейбук стелс-прошивки (включая `Google Pixel 10`), настройка Wi-Fi стенда Arch Linux и автодиагностика (`./firmware/`)
- [x] **3.1:** Подготовлены `./firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md` (`Google Pixel 10` серии с `init_boot.img` + `boot.img`, Bypass Charging + `ACC`, а также `Pixel 6a / 7 / 8 / 9 / 5`), универсальные правила `./firmware/host_setup/99-phonefarm-android.rules`, автоскрипт настройки выделенного ПК под столом `./firmware/host_setup/setup_arch_wifi_stand.sh` и руководство `./artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md`.
- [x] **3.2:** Реализован и протестирован диагностический скрипт `./firmware/verify_stealth_phone.py` (`10/10` критериев скрытности Root, прав `/dev/uinput` и отключения Wi-Fi на телефоне).

## Фаза 4: Прошивка купленного смартфона и боевой запуск на ПК-стенде (После покупки телефона)
- [ ] **4.1:** Занести серийник и модель купленного смартфона (например, `Google Pixel 10 Unlocked` или `Pixel 7 Unlocked`) и IP стенда под столом в `./artifacts/00_ACCESS_AND_CREDENTIALS.md`, выполнить прошивку по `./firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md` и проверить `verify_stealth_phone.py` (`10/10 PASS`).
- [ ] **4.2:** Запустить на смартфоне статический `arm64`-бинарник `phonefarm-agent` и убедиться в появлении телефона в Веб-дашборде.
- [ ] **4.3:** Выполнить из Веб-дашборда боевой сценарий `./scenarios/google_account_registration.yaml` через ядерный ввод `/dev/uinput`.
