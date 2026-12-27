# PhoneFarm — Инженерное исследование и платформа управления фермой смартфонов

> [!IMPORTANT]
> **Для ИИ-агентов (Antigravity, Claude Code, Cursor, Codex, Windsurf, Cline и др.):**
> Перед началом любой работы обязательно прочитайте **[AGENTS.md](./AGENTS.md)**, реестр доступов **[artifacts/00_ACCESS_AND_CREDENTIALS.md](./artifacts/00_ACCESS_AND_CREDENTIALS.md)**, стандарт разделения контуров **[artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md](./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md)** и реестр треков **[conductor/tracks.md](./conductor/tracks.md)**.

---

## Текущий статус проекта (`2026-12-22`)
- **Трек 01 (Базовое ядро MVP, протокол `PFDP/1.0` + `PFVF`, синтезатор моторики, Веб-дашборд и симулятор):** **ЗАВЕРШЕН НА 100%**.
- **Трек 02 + 02.B (Общее Ядро v1.2 — переносимость на любые серверы, `UI + OCR`, `Scenario DSL v1.1`, `WebCodecs H.264`, прямой ввод с клавиатуры ПК по экрану, сборщик нештатных ситуаций `IncidentStore` и контур эскалации `AI-помощник -> Человек-оператор`):** **ЗАВЕРШЕНЫ НА 100%** (см. **[artifacts/12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md](./artifacts/12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md)**).
- **Трек 03 (Общее Ядро v1.3 — Модульный гибридный движок «Графовый FSM `Scenario DSL v1.2` + AI-супервизор `Responses/Chat Completions`» с горячим включением/выключением модулей и авто-фолбэком на простой последовательный сценарий при лимите/сбое AI):** **ЗАВЕРШЕН НА 100%** (см. **[artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md](./artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md)**).
- **Трек 04 (`Scenario DSL v1.3`: `ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press` + каталог/установка `.apk` из Дашборда + нативный ввод кириллицы `UTF-8` и спецсимволов без сторонних клавиатур + безопасный USB-интернет `eth9` без Wi-Fi и боевые онлайн-сценарии на `Pixel 10a`):** **ЗАВЕРШЕН НА 100%** (см. **[artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md](./artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md)**).
- **Направление А + А.2 («БЕЗ ТЕЛЕФОНА» — переносимый автономный виртуальный Android + живой мобильный браузер `Chromium CDP` по `PFDP/1.0` с выходом в реальный интернет):** **ЗАВЕРШЕНО НА 100%** (см. **[runtimes/phone_free/README.md](./runtimes/phone_free/README.md)**, **[artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md](./artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md)** и **[artifacts/11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md](./artifacts/11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md)**).
- **Направление Б («С ТЕЛЕФОНОМ» — физический `Google Pixel 10a` со скрытым Root `KernelSU-Next + SUSFS + TrickyStore`, бортовым демоном `/dev/uinput` и проводным USB-интернетом `eth9` без Wi-Fi):** **ЗАВЕРШЕНО НА 100% (`10/10 PASS` на реальном аппарате `67031JEA321773`)** (см. **[artifacts/14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md](./artifacts/14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md)**, **[artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md](./artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md)** и **[firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md](./firmware/PLAYBOOK_PIXEL_STEALTH_ROOT.md)**).

---

## Быстрый запуск Веб-дашборда

```bash
# С подключенным по USB физическим смартфоном (Google Pixel 10a, /dev/uinput + безопасный USB-интернет eth9 без Wi-Fi):
uv run --project backend python scripts/run_physical.py

# Локальный симулятор (без физического смартфона):
uv run --project backend python scripts/run_local.py

# Изолированный контейнерный стенд Направления А («Без телефона» + Живой мобильный браузер + AI-супервизор):
docker compose -p phonefarm-virtual -f docker-compose.phone-free.yml up -d --build
```

---

## Структура пакета проекта

```text
PhoneFarm/
├── README.md                                            # Главный паспорт проекта и быстрый старт
├── AGENTS.md                                            # Обязательные правила проекта для всех ИИ-агентов
├── .env.example                                         # Шаблон переносимых настроек сервера, AI-шлюза и модулей
├── docker-compose.yml                                   # Базовый стенд ядра и легкого симулятора
├── docker-compose.phone-free.yml                        # Изолированный стенд Направления А («Без телефона» + Mobile Chrome)
├── apps/                                                # Локальный каталог .apk для установки из Дашборда и шага ensure_app
├── scripts/
│   ├── preflight_host_check.py                          # Кросс-дистрибутивная диагностика любого Linux-сервера
│   ├── run_local.py                                     # Быстрый запуск дашборда с симулятором
│   └── run_physical.py                                  # Быстрый запуск дашборда с физическим USB-смартфоном (/dev/uinput + USB Net)
├── scenarios/                                           # Единая библиотека YAML/JSON-сценариев (v1.0..v1.3 гибридные и линейные)
├── backend/                                             # Общее Ядро (domain, motorics, vision, ai, engine + incidents, api) + dal/{virtual,physical}
├── frontend/                                            # Веб-дашборд (React 19 + Canvas + APK-панель + Модули AI/FSM + Инциденты)
├── runtimes/phone_free/                                 # Направление А («Без телефона»): контейнерный KVM/ReDroid + Headless Chromium
├── device_agent_android/                                # Направление Б («С телефоном»): статический Go arm64 демон (/dev/uinput + UTF-8 + eth9)
├── firmware/                                            # Направление Б («С телефоном»): плейбук Pixel 10/7/6a, udev и автодиагностика 10/10
├── artifacts/                                           # Единое видимое хранилище ВСЕХ артефактов проекта (00..15)
└── conductor/                                           # Контур Spec-Driven Development (SDD + TDD)
```
