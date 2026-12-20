# Отчет о реализации и испытаниях Общего Ядра v1.1 и двух непересекающихся направлений («Без телефона» и «С телефоном»)

Дата фиксации: `2026-12-20`
Связанные документы:
- `./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md`
- `./artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md`
- `./conductor/tracks.md`

---

## 1. Итоги реализации по трекам

### А) Трек 02 (`Shared Core v1.1` — Закрепленные общие шаги) — ЗАВЕРШЕН НА 100%
- **Мультисерверная переносимость и удаленные стенды:** добавлены `.env.example`, `backend/src/phonefarm/config.py` (`CoreSettings`), токен-авторизация `PHONEFARM_AGENT_TOKEN` на сокете `/ws/device` и кросс-дистрибутивный анализатор любого нового Linux-сервера `scripts/preflight_host_check.py`.
- **Гибридное восприятие `UI-дерево + OCR`:** реализован общий модуль `backend/src/phonefarm/vision/ocr.py` (`LocalPfvfOcrEngine`) и расширение `Scenario DSL v1.1` (`optional: true`, альтернативные селекторы `any_of`, `ocr_text` / `ocr_contains`, действие `press_key`).
- **Веб-дашборд v1.1:** добавлена поддержка декодирования `PFVF H264 (0x02)` через браузерный `VideoDecoder (WebCodecs)` и режим **«Инспектор шагов (UI + OCR)»** (`GET /api/devices/{id}/inspect` + кнопка `+ Вставить шаг в YAML`).

### Б) Направление А («БЕЗ ТЕЛЕФОНА» — `Track A`) — ЗАВЕРШЕНО НА 100%
- Строго в своей изолированной зоне (`backend/src/phonefarm/dal/virtual/`, `runtimes/phone_free/`, `docker-compose.phone-free.yml`, `backend/tests/virtual/` — **0% пересечений с Направлением Б**):
  - `HostVirtualizationProbe` автоматически определяет возможности любого целевого сервера (`/dev/kvm`, `/dev/dri`, `binderfs / ReDroid`).
  - `VirtualProfile` (пресеты `Google Pixel 10` `1080×2424` и `Google Pixel 7` `1080×2400`, локаль, таймзона, прокси) и оркестратор `VirtualDeviceManager` (`create_and_start`, `install_apk`, `reset_snapshot`, `destroy`, автоочистка Docker).
  - `VirtualAndroidDriver` исполняет многоточечные кривые Безье единым пакетным конвейером `motionevent DOWN -> MOVE... -> UP` без накладных расходов на запуск отдельных процессов.

### В) Направление Б («С ТЕЛЕФОНОМ» — `Track B`, Локальные Фазы 1–3) — ГОТОВО НА 100% ДО ПОКУПКИ ТЕЛЕФОНА
- Строго в своей изолированной зоне (`device_agent_android/`, `firmware/`, `backend/src/phonefarm/dal/physical/`, `backend/tests/physical/` — **0% пересечений с Направлением А**):
  - **Нативный бортовой демон на Go (`./device_agent_android/`):** `0` сторонних зависимостей, кросс-компилируется с `CGO_ENABLED=0` в единый статический `linux/arm64` бинарник для Android. Генерирует точные 24-байтные структуры ядра Linux `struct input_event` (**Multi-Touch Protocol Type B** через `/dev/uinput`) и подключается к локальному или удаленному серверу по `PFDP/1.0` (`ws://` / `wss://` + `Bearer` токен).
  - **Серверный провижинер (`PhysicalPhoneManager`):** автообнаружение USB-смартфонов, проброс локального туннеля или удаленного Wi-Fi стенда, деплой демона в `/data/adb/phonefarm/phonefarm-agent` и контроль температуры/заряда АКБ.
  - **Плейбук прошивки и подготовка ПК-стенда под столом (`./firmware/`):**
    - `./firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md` — инструкции прошивки `KernelSU-Next + SUSFS + TrickyStore + Bypass Charging / ACC` для **`Google Pixel 10` серии (`10 / 10 Pro / 10 Pro XL / 10a Unlocked` — профиль `init_boot.img` + `boot.img`)** и `Pixel 6a / 7 / 8 / 9 / 5`.
    - `./firmware/verify_stealth_phone.py` — автопроверка 10 критериев скрытности Root и готовности `/dev/uinput`.
    - `./firmware/host_setup/setup_arch_wifi_stand.sh` + `./artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md` — превращение выделенного ПК на `Arch Linux + Wi-Fi` под столом в автономный удаленно управляемый USB-стенд.

---

## 2. Сводка автотестов (`CI=true`) и очистки Docker

| Контур испытаний | Команда | Результат |
| :--- | :--- | :--- |
| **Backend + Общее Ядро v1.1 + Направление А + Направление Б + Межъязыковой E2E Go↔Python** | `CI=true PYTHONPATH=. backend/.venv/bin/pytest -c backend/pyproject.toml` | **32 passed (`1.38s`)** |
| **Бортовой демон Android (`Go /dev/uinput + PFVF` + кросс-компиляция `linux/arm64`)** | `CI=true go -C device_agent_android test ./...` и `GOARCH=arm64 go build` | **PASSED (`0.003s`, статический `arm64` бинарник собран)** |
| **Веб-дашборд (`Vitest` + `tsc --noEmit` + `vite build`)** | `CI=true npm --prefix frontend test && CI=true npm --prefix frontend run build` | **3 passed, `0` TS errors, сборка `136ms`** |
| **Контейнерный E2E-стенд `-p phonefarm-virtual` с токен-авторизацией и OCR-инспектором** | `docker compose -p phonefarm-virtual -f docker-compose.phone-free.yml up -d --build` | **PASSED: `21/21` шагов сценария Google, `5` OCR-блоков** |
| **Обязательная полная очистка Docker после испытаний** | `down -v --rmi local` + `prune label=com.phonefarm.managed=true` + `builder prune` | **`0` оставшихся контейнеров/образов PhoneFarm, `Build Cache: 0B`** |
