# Реестр треков разработки (Conductor Tracks) — PhoneFarm

Архитектурная база проекта: **Связка `Подход 5 (Universal Hybrid Software Platform)` + `Подход 1 (Реальный Android-смартфон со скрытым Root)`** (см. `./artifacts/04_DEEP_RESEARCH_V2_AND_BASE_APPROACHES.md` и `./artifacts/06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md`).

---

## Завершенные и активные треки

### [x] Track 01: `mvp_core_dashboard_sim_20261219` — Ядро MVP, Протокол `PFDP/1.0`, Синтезатор человеческой моторики, Веб-дашборд и Симулятор/ADB-драйвер
- **Статус:** `ЗАВЕРШЕН НА 100% (Completed — 2026-12-20)`
- **Архитектурный артефакт:** [06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md](../artifacts/06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md)
- **Отчет об испытаниях и мануал:** [07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md](../artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md)
- **Спецификация трека:** [spec.md](./tracks/mvp_core_dashboard_sim_20261219/spec.md)
- **Пошаговый TDD-план:** [plan.md](./tracks/mvp_core_dashboard_sim_20261219/plan.md)
- **Итог:** Реализованы и протестированы локально и в Docker (`CI=true`) Backend-ядро (`FastAPI`), протокол `PFDP/1.0` + `PFVF`, движок сценариев `Scenario DSL v1`, математический синтезатор человеческой моторики, Веб-дашборд оператора (`React 19 + TypeScript + Canvas`), интерактивный Android-симулятор и мост `AdbDeviceDriver`; успешно пройден 21-шаговый сценарий **«Регистрация аккаунта Google»**; Docker полностью очищен после испытаний.

---

## Дорожная карта следующих треков (Backlog)

### [ ] Track 02: `real_phone_firmware_root_agent` — Подготовка прошивки реального смартфона и нативный Root-агент
- **Условие старта:** покупка физического разблокируемого Android-смартфона (рекомендовано `Google Pixel 6a / 7 / 5 Unlocked`, не Verizon — см. памятку в `./artifacts/06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md`).
- **Краткое содержание:** разблокировка загрузчика, установка чистой базы + `KernelSU-Next + SUSFS + PlayIntegrityFork + TrickyStore`, сборка нативного Android-агента `PFDP/1.0` с инъекцией касаний в `/dev/uinput` и H.264 видеопотоком `scrcpy -> WebCodecs`, боевой прогон сценария «Регистрация Google» на реальном аппарате.

### [ ] Track 03: `ai_vision_and_voice_accessibility` — Компьютерное зрение и голосовое ассистивное управление (Вариант Б)
- **Краткое содержание:** подключение локального OCR/детектора иконок (`RapidOCR + YOLO11`), VLM-агента для обработки нестандартных всплывающих окон и свободных текстовых/голосовых команд (включая сценарии доступности для людей с ограниченными возможностями без рук).

### [ ] Track 04: `multi_device_and_proxy_isolation` — Масштабирование фермы и сетевая изоляция `1 смартфон = 1 IP`
- **Краткое содержание:** видеостена дашборда на множество одновременных устройств, групповая раздача сценариев и интеграция сетевого шлюза `Sing-box` / `OTG-RJ45 VLAN` с Kill-Switch.
