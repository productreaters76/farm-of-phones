# Отчет о прошивке и боевых испытаниях физического `Google Pixel 10a` (`Track B` — Фаза 4)

Дата выполнения: `2026-12-21`
Статус трека `track_b_physical_phone_root_20261220`: **ЗАВЕРШЕН НА 100% (Фазы 1–4 подтверждены на физическом аппарате)**
Связанные файлы:
- `./firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md`
- `./firmware/verify_stealth_phone.py`
- `./device_agent_android/cmd/phonefarm-agent/main.go`
- `./backend/src/phonefarm/dal/physical/manager.py`
- `./scripts/run_physical.py`
- `./scenarios/physical_pixel_settings_navigation.yaml`

---

## 1. Аппаратный профиль и стек прошивки (`Google Pixel 10a`)

1. **Отсев заблокированного экземпляра (`1UUSAZUZ41EM8G`):**
   - Первичный осмотр загрузчика по `adb` выявил `ro.boot.warranty.sku = UVZ` (`US Verizon`, ревизия `GE1GQ`) с необратимым серверным запретом `OEM unlocking` (`pst = false`). Экземпляр оперативно возвращен продавцу без изменений системы и заменен на разблокируемый аппарат.
2. **Подготовка боевого экземпляра (`67031JEA321773`):**
   - Модель: **`Google Pixel 10a` (`stallion`, SKU `G4H7L`, `8 GB LPDDR5 / 128 GB UFS`, экран `1080×2424`, `ro.boot.warranty.sku = NAU` — `North America Unlocked`)**.
   - Выполнена штатная разблокировка загрузчика (`fastboot flashing unlock`), очистка ключа `avb_custom_key` после `GrapheneOS` и прошивка официального заводского образа **`Stock Android 17` (`CP3A.261005.005`, ядро `6.1.162-android14-11`)**.
   - В раздел `init_boot` установлен **`KernelSU-Next v3.4.2` (`LKM GKI2`, режим хуков `Tracepoint`, менеджер со случайным именем пакета `spoofed`)**.
   - Активированы встроенный ядерный модуль **`SUSFS v2.3.0` (`autoload = enabled`)**, флаги `selinux_hide=1`, `shell_su_adb_only=1`, `avc_spoof=1` и модули **`Zygisk Next 1.5.3`**, **`Play Integrity Fork v19`** и **`Tricky Store v1.4.1`**.
   - Включен штатный аппаратный лимит заряда батареи **`80%` (`charge_optimization_mode = 1`)** для круглосуточного питания от USB и полностью отключены Wi-Fi и фоновое сканирование `BSSID` (`wifi_scan_always_enabled = 0`, `ble_scan_always_enabled = 0`).

---

## 2. Автодиагностика `verify_stealth_phone.py` (`10/10 PASS`)

Запуск `python3 firmware/verify_stealth_phone.py --serial 67031JEA321773` на живом аппарате подтвердил **10 из 10 критериев**:
- `[PASS]` Ядерный Root (`KernelSU uid=0` доступен для демона)
- `[PASS]` Доступность ядерного мультитача `/dev/uinput` на запись
- `[PASS]` Режим `SELinux` строго `Enforcing`
- `[PASS]` Скрытие бинарника `su` от обычных непривилегированных приложений (`SUSFS v2.3.0`, проверка из-под `UID 10200`)
- `[PASS]` Статус загрузчика `ro.boot.verifiedbootstate=green` (`TrickyStore`)
- `[PASS]` Wi-Fi и фоновое сканирование `BSSID` на смартфоне выключены
- `[PASS]` Температура АКБ в безопасной зоне (`30.6 °C < 42.0 °C`)
- `[PASS]` Уровень заряда АКБ под контролем аппаратного лимита `80%` (`46%`)
- `[PASS]` Корректное определение геометрии дисплея (`1080×2424`)
- `[PASS]` Архитектура ядра `aarch64` совместима со статическим `arm64` агентом

---

## 3. Боевой запуск бортового демона `/dev/uinput` и живого сценария

1. Статический `linux/arm64` демон `phonefarm-agent` развернут в `/data/adb/phonefarm/phonefarm-agent` с автозапуском при старте ОС в `/data/adb/service.d/99-phonefarm-agent.sh`.
2. Реализованы передача реального UI-дерева `uiautomator` по `PFDP/1.0` (`command.screen.request_hierarchy`), непрерывный поток кадров экрана `PFVF PNG` (`1080×2424`) и однокомандный лаунчер `./scripts/run_physical.py`.
3. На физическом `Google Pixel 10a` (`67031JEA321773`) успешно выполнен сценарий `./scenarios/physical_pixel_settings_navigation.yaml` (`6/6` шагов `completed`: запуск системных Настроек, чтение живого UI-дерева, касание `Network & internet` в `(415, 933)` с реакцией Фиттса `738 мс` через `/dev/uinput`, проверка подменю, возврат `back` и плавный свайп Безье из `41` точки).
