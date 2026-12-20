# PhoneFarm — Инженерное исследование и платформа управления фермой смартфонов

> [!IMPORTANT]
> **Для ИИ-агентов (Antigravity, Claude Code, Cursor, Codex, Windsurf, Cline и др.):**
> Перед началом любой работы обязательно прочитайте **[AGENTS.md](./AGENTS.md)**, реестр доступов **[artifacts/00_ACCESS_AND_CREDENTIALS.md](./artifacts/00_ACCESS_AND_CREDENTIALS.md)**, стандарт разделения контуров **[artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md](./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md)** и реестр треков **[conductor/tracks.md](./conductor/tracks.md)**.

---

## Текущий статус проекта (`2026-12-20`)
- **Трек 01 (Базовое ядро MVP, протокол `PFDP/1.0` + `PFVF`, синтезатор моторики, Веб-дашборд и симулятор):** **ЗАВЕРШЕН НА 100%**.
- **Трек 02 (Общее Ядро v1.1 — переносимость на любые серверы, токен-авторизация, `UI + OCR` фолбэк для WebView, `Scenario DSL v1.1`, `WebCodecs H.264` и Инспектор шагов в Дашборде):** **ЗАВЕРШЕН НА 100%**.
- **Направление А («БЕЗ ТЕЛЕФОНА» — переносимый автономный виртуальный Android `KVM / ReDroid / Docker`):** **ЗАВЕРШЕНО НА 100%** (см. **[runtimes/phone_free/README.md](./runtimes/phone_free/README.md)** и отчет **[artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md](./artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md)**).
- **Направление Б («С ТЕЛЕФОНОМ» — `Google Pixel 10` серии / `Pixel 7` / `6a` со скрытым Root и бортовым демоном `/dev/uinput`):** **ЛОКАЛЬНЫЕ ФАЗЫ 1–3 ЗАВЕРШЕНЫ НА 100%** (статический `linux/arm64` демон на Go, плейбук **[firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md](./firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md)**, автодиагностика `verify_stealth_phone.py` и настройка выделенного ПК-стенда `Arch Linux + Wi-Fi` **[artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md](./artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md)**; Фаза 4 готова к запуску сразу после покупки смартфона).

---

## Быстрый запуск Веб-дашборда

```bash
# На локальной машине разработчика:
./backend/.venv/bin/python scripts/run_local.py

# На выделенном ПК-стенде под столом (Arch Linux + Wi-Fi) для доступа с других устройств в сети:
PHONEFARM_BIND_HOST=0.0.0.0 PHONEFARM_PORT=8765 ./backend/.venv/bin/python scripts/run_local.py --host 0.0.0.0 --port 8765
```

---

## Структура пакета проекта

```text
PhoneFarm/
├── README.md                                            # Главный паспорт проекта и быстрый старт
├── AGENTS.md                                            # Обязательные правила проекта для всех ИИ-агентов
├── .env.example                                         # Шаблон переносимых настроек сервера / Wi-Fi стенда
├── docker-compose.yml                                   # Базовый стенд ядра и легкого симулятора
├── docker-compose.phone-free.yml                        # Изолированный стенд Направления А («Без телефона»)
├── scripts/
│   ├── preflight_host_check.py                          # Кросс-дистрибутивная диагностика любого Linux-сервера
│   └── run_local.py                                     # Быстрый запуск дашборда (локально или на 0.0.0.0 стенда)
├── scenarios/                                           # Единая библиотека YAML/JSON-сценариев для А и Б
├── backend/                                             # Общее Ядро (domain, motorics, vision, engine, api) + dal/{virtual,physical}
├── frontend/                                            # Веб-дашборд (React 19 + Canvas + WebCodecs H.264 + Инспектор шагов)
├── runtimes/phone_free/                                 # Направление А («Без телефона»): контейнерный KVM/ReDroid Android
├── device_agent_android/                                # Направление Б («С телефоном»): статический Go arm64 демон /dev/uinput
├── firmware/                                            # Направление Б («С телефоном»): плейбук Pixel 10/7/6a, udev и скрипт Arch Wi-Fi стенда
├── artifacts/                                           # Единое видимое хранилище ВСЕХ артефактов проекта (00..10)
└── conductor/                                           # Контур Spec-Driven Development (SDD + TDD)
```
