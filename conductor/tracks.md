# Реестр треков разработки (Conductor Tracks) — PhoneFarm

Архитектурный стандарт проекта: **Единое переносимое Общее Ядро (`Shared Core`) + Два непересекающихся контура исполнения (`Направление А: Без телефона` и `Направление Б: С телефоном`)** с поддержкой развертывания на любых Linux-машинах, выделенном Wi-Fi стенде `Arch Linux` и удаленных серверах.
Ключевые архитектурные документы и отчеты:
- [08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md](../artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md)
- [09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md](../artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md)
- [10_DUAL_TRACK_VERIFICATION_REPORT.md](../artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md)

---

## Блок 0. Единое Общее Ядро (`Shared Core` — 100% одинаковые шаги для обоих направлений и любых серверов)

### [x] Track 01: `mvp_core_dashboard_sim_20261219` — Базовое ядро MVP, Протокол `PFDP/1.0`, Синтезатор моторики и Веб-дашборд
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/mvp_core_dashboard_sim_20261219/spec.md) | [plan.md](./tracks/mvp_core_dashboard_sim_20261219/plan.md)
- **Отчет испытаний:** [07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md](../artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md)

### [x] Track 02: `track_02_shared_core_lockin_20261220` — Закрепление Общих Шагов Ядра под реальную ОС Android и мультисерверное развертывание (`Shared Core v1.1`)
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_02_shared_core_lockin_20261220/spec.md) | [plan.md](./tracks/track_02_shared_core_lockin_20261220/plan.md)
- **Итог:** Закреплены `.env`-переносимость (`CoreSettings`), токен-авторизация удаленных стендов `PHONEFARM_AGENT_TOKEN`, скрипт `scripts/preflight_host_check.py`, локальный модуль зрения `vision/ocr.py`, `Scenario DSL v1.1` (`optional`, `any_of`, `ocr_text`, `press_key`), декодер `WebCodecs H.264` и визуальный Инспектор шагов в Веб-дашборде.

---

## Два непересекающихся направления исполнения (ниже границы `DAL / PFDP/1.0`)

### [x] Направление А («БЕЗ ТЕЛЕФОНА»): `track_a_phone_free_android_20261220` — Переносимый автономный виртуальный Android на ПК/сервере
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Спецификация и план:** [spec.md](./tracks/track_a_phone_free_android_20261220/spec.md) | [plan.md](./tracks/track_a_phone_free_android_20261220/plan.md)
- **Изолированная зона кода (0% пересечений с Б):** `./backend/src/phonefarm/dal/virtual/`, `./runtimes/phone_free/`, `./docker-compose.phone-free.yml`, `./backend/tests/virtual/`.
- **Итог:** Реализованы и проверены `HostVirtualizationProbe` (`/dev/kvm`, `/dev/dri`, `binderfs`), `VirtualProfile` (`Pixel 10 / 7`), `VirtualDeviceManager`, `VirtualAndroidDriver` с пакетной доставкой кривых Безье и изолированный стенд `-p phonefarm-virtual` (Docker полностью очищен после испытаний).

### [~] Направление Б («С ТЕЛЕФОНОМ»): `track_b_physical_phone_root_20261220` — Физический смартфон (`Google Pixel 10` / `7` / `6a`) со скрытым Root и ядерным агентом `/dev/uinput`
- **Статус:** `ФАЗЫ 1–3 ВЫПОЛНЕНЫ И ПРОТЕСТИРОВАНЫ ЛОКАЛЬНО НА 100% (осталась только Фаза 4 на физическом аппарате после покупки)`
- **Спецификация и план:** [spec.md](./tracks/track_b_physical_phone_root_20261220/spec.md) | [plan.md](./tracks/track_b_physical_phone_root_20261220/plan.md)
- **Изолированная зона кода (0% пересечений с А):** `./device_agent_android/`, `./firmware/`, `./backend/src/phonefarm/dal/physical/`, `./backend/tests/physical/`.
- **Итог локальных Фаз 1–3:** Реализован статический `linux/arm64` бортовой демон на Go (`./device_agent_android/` — `/dev/uinput` Multi-Touch Type B + `PFDP/1.0 ws/wss`), `PhysicalPhoneManager`, плейбук прошивки `Google Pixel 10 / 7 / 6a` (`./firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md`), автодиагностика `verify_stealth_phone.py` и автоскрипт настройки ПК-стенда под столом (`./firmware/host_setup/setup_arch_wifi_stand.sh`).

---

## Перспективный бэклог (поверх обоих направлений)

### [ ] Track 03: `ai_voice_accessibility_and_vlm` — Свободные текстовые и голосовые команды (`Вариант Б` + Accessibility)
### [ ] Track 04: `multi_device_video_wall_and_proxy_routing` — Масштабирование видеостены и шлюза `1 устройство = 1 IP`
