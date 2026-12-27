# Пошаговый TDD-план Направления Б.2 («Автономный сервер 24/7 на ПК-стенде Ubuntu»): `track_b2_autonomous_arch_stand_20261221`

Связанная спецификация: `./spec.md`
Отчет приемки: `../../../artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md`
Статус: **ЗАВЕРШЕН НА 100% НА БОЕВОМ СТЕНДЕ UBUNTU `10.10.31.244` С `Google Pixel 10a` (`2026-12-25`)**

---

## Фаза 1: Локальная подготовка автономного `24/7` режима стенда под `Ubuntu` (`Local-First + TDD`)
- [x] **1.1 (Red — Тесты USB Hotplug & Ubuntu Stand Config):** Добавлены в `./backend/tests/physical/test_physical_and_firmware.py` тесты горячего подключения, восстановления обоих `adb reverse` (`:8765`, `:10808`) и синтаксиса скриптов настройки и деплоя.
- [x] **1.2 (Green — Реализация USB Hotplug Watchdog):** Реализованы `ensure_usb_phone_connected`, `poll_usb_hotplug_once` и фоновый `run_usb_hotplug_loop` в `./backend/src/phonefarm/dal/physical/manager.py` + запуск из `./scripts/run_physical.py`.
- [x] **1.3 (Green — Скрипты настройки `Ubuntu`, `systemd` и однокомандного деплоя):** Созданы `./firmware/host_setup/setup_linux_stand.sh`, `./firmware/host_setup/phonefarm-stand.service` и `./scripts/deploy_to_stand.sh` (включая автономный пользовательский режим без `sudo` + `cron` `ensure_stand_alive.sh`).
- [x] **1.4 (Verify):** Локальные проверки `pytest`, `ruff`, `mypy`, `bash -n`, `go test` и `vitest` пройдены.

## Фаза 2: Подключение сетевого ПК-стенда `Ubuntu` (`10.10.31.244`) и боевой перенос `Google Pixel 10a`
- [x] **2.1:** Зафиксированы `10.10.31.244` (`Ubuntu 26.04.1 LTS`, `um1`), SSH-доступ (пароль для офиса + ключ `~/.ssh/phonefarm_stand_ed25519`), пароль Веб-дашборда (`PHONEFARM_DASHBOARD_PASSWORD`) и токен агента (`PHONEFARM_AGENT_TOKEN`) в `./artifacts/00_ACCESS_AND_CREDENTIALS.md`.
- [x] **2.2:** Развернут автономный сервер `24/7` через `./scripts/deploy_to_stand.sh um1@10.10.31.244` (`~/phonefarm`, `systemctl --user phonefarm-stand.service`, `cron` `@reboot` + `*/2`, перенос `~/.android/adbkey`), проверен `GET http://10.10.31.244:8765/api/health` (`HTTP 200`).
- [x] **2.3:** Переключён USB-кабель `Google Pixel 10a` (`67031JEA321773`) в USB-порт стенда `Ubuntu` (`10.10.31.244`), подтверждены автоподхват без запросов на экране, поток `PFVF` (`18.21–18.44 FPS`), проводной интернет `eth9` (`Wi-Fi OFF`), 2 боевых контрольных сценария (`blueprint_apk_notes_and_settings` и `blueprint_account_auth`) и автовосстановление при аппаратном сбросе USB (`4.67 с`). Отчет сохранен в `./artifacts/23_UBUNTU_OFFICE_STAND_AND_PASSWORD_AUTH_REPORT.md`.
