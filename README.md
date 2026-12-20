# PhoneFarm — Инженерное исследование и платформа управления фермой смартфонов

> [!IMPORTANT]
> **Для ИИ-агентов (Antigravity, Claude Code, Cursor, Codex, Windsurf, Cline и др.):**
> Перед началом любой работы обязательно прочитайте **[AGENTS.md](./AGENTS.md)**, реестр доступов **[artifacts/00_ACCESS_AND_CREDENTIALS.md](./artifacts/00_ACCESS_AND_CREDENTIALS.md)** и реестр треков **[conductor/tracks.md](./conductor/tracks.md)**.

---

## Текущий статус проекта (`2026-12-20`)
- **Фаза 1 (Глубокий ресерч рынка, китайского оборудования, сетей, антифрода и AI-оркестрации — v1.0 и v2.0):** **ЗАВЕРШЕНА НА 100%**.
- **Фаза 2 (Выбор базовой архитектуры `Подход 5 + Подход 1` и спецификация `conductor/`):** **ЗАВЕРШЕНА НА 100%**.
- **Фаза 3 / Трек 01 (Локальная TDD-разработка ядра MVP, протокола `PFDP/1.0`, синтезатора моторики, Веб-дашборда, Android-симулятора и моста `ADB` + E2E-тест сценария «Регистрация Google» в Docker + очистка Docker):** **ЗАВЕРШЕНА НА 100%** (см. отчет и инструкцию запуска в **[artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md](./artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md)**).
- **Следующий этап (Трек 02):** покупка разблокируемого Android-смартфона (`Google Pixel 6a / 7 / 5 Unlocked`), прошивка со скрытым Root (`KernelSU-Next + SUSFS + TrickyStore`) и подключение реального телефона к готовому дашборду.

---

## Быстрый запуск Веб-дашборда и симулятора локально

```bash
./backend/.venv/bin/python scripts/run_local.py
# Веб-дашборд откроется на http://127.0.0.1:8765
```

---

## Структура пакета проекта

```text
PhoneFarm/
├── README.md                                            # Главный паспорт проекта и быстрый старт
├── AGENTS.md                                            # Обязательные правила проекта для всех ИИ-агентов
├── CLAUDE.md                                            # Точка входа для агентов семейства Claude Code
├── docker-compose.yml                                   # Изолированный стенд (phonefarm-core + phonefarm-device-sim)
├── scripts/run_local.py                                 # Мгновенный запуск дашборда + симулятора одной командой
├── scenarios/                                           # Библиотека загружаемых YAML/JSON-сценариев
│   └── google_account_registration.yaml                 # Эталонный сценарий MVP «Регистрация аккаунта Google»
├── backend/                                             # Backend-ядро FastAPI, PFDP/1.0, моторика, ADB, симулятор и тесты
├── frontend/                                            # Веб-дашборд оператора (React 19 + TypeScript + Vite + Canvas)
├── artifacts/                                           # Единое видимое хранилище ВСЕХ артефактов проекта
│   ├── 00_ACCESS_AND_CREDENTIALS.md                     # Реестр всех доступов, параметров хоста и устройств
│   ├── 01_OPERATIONAL_RULES.md                          # Регламент Local->Remote разработки и очистки Docker
│   ├── 02_DEEP_RESEARCH_PHONE_FARMS_MASTER.md           # Фундаментальный ресерч рынка ферм v1.0
│   ├── 03_HARDWARE_SOFTWARE_BOM_CATALOG.md              # Каталог ПО, чипов, словарь 1688/Хуацянбэй и сметы BOM
│   ├── 04_DEEP_RESEARCH_V2_AND_BASE_APPROACHES.md       # Углубленный ресерч v2.0 и матрица 5 базовых подходов
│   ├── 05_AI_AGENT_HANDOFF_PACKET.md                    # Досье передачи проекта ИИ-агентам
│   ├── 06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md         # Архитектура MVP, протокол PFDP/1.0 и памятка выбора смартфона
│   └── 07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md           # Отчет о локальных и Docker-испытаниях MVP + инструкция оператора
└── conductor/                                           # Контур Spec-Driven Development (SDD + TDD)
    ├── product.md
    ├── product-guidelines.md
    ├── tech-stack.md
    ├── workflow.md
    ├── tracks.md
    └── tracks/mvp_core_dashboard_sim_20261219/
```
