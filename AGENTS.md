# Правила и контекст проекта PhoneFarm (AGENTS.md)

> [!IMPORTANT]
> Эти правила обязательны к исполнению для **ЛЮБОГО ИИ-агента** (Antigravity, Claude Code, Cursor, Codex, Windsurf, Cline и др.) во всех сессиях работы над проектом `PhoneFarm`.
> **Первое действие при входе в проект:** прочитай `./README.md` и `./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md`, затем проверь `./artifacts/00_ACCESS_AND_CREDENTIALS.md` и активные треки в `./conductor/tracks.md`.

---

## 1. Хранение всех артефактов строго в папке проекта
- **СТРОГО ЗАПРЕЩЕНО** сохранять проектные артефакты, отчеты, схемы, планы, заметки и промежуточные результаты исключительно в скрытые системные/технические директории (`~/.gemini/...`, `~/.claude/...`, `/tmp` и т.д.).
- **ВСЕ артефакты, исследования, документация, сметы и спецификации** обязаны сохраняться в видимую директорию внутри корня проекта: `./artifacts/` (а при ведении треков разработки — синхронизироваться с `./conductor/`).
- Все пути в документации внутри проекта должны быть относительными (`./artifacts/...`), чтобы проект оставался полностью переносимым при передаче архивом или папкой на другую машину или сервер.

## 2. Хранение доступов и данных в артефактах (Zero Re-Ask Policy)
- Все серверные доступы (IP, SSH-порты, пользователи, пароли, пути к ключам), параметры стендов (включая выделенный ПК-стенд `Arch Linux + Wi-Fi`), API-токены, прокси и параметры устройств **немедленно записываются на диск** в `./artifacts/00_ACCESS_AND_CREDENTIALS.md`.
- **Перед тем как запросить у пользователя любой доступ, IP, токен или конфигурацию**, агент обязан сначала прочитать `./artifacts/00_ACCESS_AND_CREDENTIALS.md`. Повторно запрашивать уже выданные доступы категорически запрещено.
- Файл `./artifacts/00_ACCESS_AND_CREDENTIALS.md` добавлен в `.gitignore` для защиты секретов от попадания в публичные Git-репозитории.

## 3. Локальная разработка -> Удаленная проверка (Local-First Workflow) и Изоляция направлений А/Б
- Вся разработка, сборка, мокирование интерфейсов устройств, отладка и первичное тестирование выполняются **строго локально**, без жесткой привязки к одному дистрибутиву (система должна свободно переноситься на любые Linux-серверы и выделенные стенды).
- **Строгое соблюдение границ непересечения (см. `./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md`):**
  - Все общие шаги (Веб-дашборд, `Scenario DSL`, `Vision/OCR`, `Motorics`, `.env`-конфиг, контракт `DAL / PFDP/1.0`) живут только в **Общем Ядре (`Shared Core`)**.
  - **Направление А («Без телефона»)** изолировано в `backend/src/phonefarm/dal/virtual/`, `runtimes/phone_free/`, `docker-compose.phone-free.yml`.
  - **Направление Б («С телефоном»)** изолировано в `device_agent_android/`, `firmware/`, `backend/src/phonefarm/dal/physical/`.
  - Прямые импорты или перекрестные зависимости между Направлением А и Направлением Б категорически запрещены.

## 4. Локальный Docker и обязательная очистка диска после тестов
- Для локальных тестов, сборки и изоляции сервисов используется локальный **Docker / Docker Compose** (строго с префиксами `-p phonefarm` или `-p phonefarm-virtual` и метками `com.phonefarm.managed=true`).
- **ОБЯЗАТЕЛЬНОЕ ПРАВИЛО ПОСЛЕ ОТЛАДКИ**: Как только локальное тестирование завершено и функционал отлажен, агент обязан выполнить полную очистку остановленных тестовых контейнеров, локальных временных образов, томов и build-кэша Docker, чтобы не переполнять диск рабочей машины:
  ```bash
  docker compose -p phonefarm down -v --rmi local --remove-orphans 2>/dev/null || true
  docker compose -p phonefarm-virtual -f docker-compose.phone-free.yml down -v --rmi local --remove-orphans 2>/dev/null || true
  docker rmi -f phonefarm-runtime:local 2>/dev/null || true
  docker container prune -f --filter "label=com.phonefarm.managed=true"
  docker image prune -f --filter "label=com.phonefarm.managed=true"
  docker image prune -f
  docker volume prune -f --filter "label=com.phonefarm.managed=true"
  docker builder prune -f
  docker system df
  ```

## 5. Языковой стандарт и методология разработки (Conductor SDD + TDD)
- **Язык общения:** Все диалоги с пользователем, вопросы, отчеты, планы, статусы и документация ведутся **строго на русском языке**.
- **Язык кода:** Исходный код приложения, имена переменных, комментарии/докстринги в коде, коммиты и технический синтаксис пишутся на стандартном английском языке.
- **Запрет на код без плана (Spec-Driven Development):** Строго запрещено писать прикладной код до согласования базовой архитектуры с пользователем и утверждения плана трека (`spec.md` + `plan.md`).
- **TDD и неинтерактивный CI:** Все тестовые и линт-команды запускать с `CI=true`.

---

## 6. Карта файлов проекта (Актуальное состояние)
- `./README.md`, `./AGENTS.md`, `./CLAUDE.md`, `./.env.example`
- `./artifacts/00_ACCESS_AND_CREDENTIALS.md` — Единый реестр доступов, стендов, серверов и устройств.
- `./artifacts/01_OPERATIONAL_RULES.md` .. `./artifacts/05_AI_AGENT_HANDOFF_PACKET.md` — Регламент, ресерчи v1.0/v2.0, BOM и досье передачи.
- `./artifacts/06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md` — Протокол `PFDP/1.0` + памятка выбора смартфона (`Google Pixel 10` серии / `Pixel 7` / `6a`).
- `./artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md` — Отчет об испытаниях базового MVP (Трек 01).
- `./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md` — Стандарт 8 общих шагов ядра и изоляции направлений А («Без телефона») и Б («С телефоном»).
- `./artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md` — Руководство по превращению ПК под столом (`Arch Linux + Wi-Fi`) в автономный удаленно управляемый USB-стенд.
- `./artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md` — Отчет о реализации и испытаниях `Track 02`, `Track A` и локальных Фаз 1–3 `Track B`.
- `./conductor/` — Контур Spec-Driven Development.
- `./backend/`, `./frontend/`, `./scenarios/`, `./runtimes/phone_free/`, `./device_agent_android/`, `./firmware/`, `./scripts/` — Исходный код платформы.
