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
- Все серверные доступы (IP, SSH-порты, пользователи, пароли, пути к ключам), параметры стендов (включая выделенный ПК-стенд `Ubuntu 24.04 LTS` / `Arch Linux`), API-токены, прокси и параметры устройств **немедленно записываются на диск** в `./artifacts/00_ACCESS_AND_CREDENTIALS.md`.
- **Перед тем как запросить у пользователя любой доступ, IP, токен или конфигурацию**, агент обязан сначала прочитать `./artifacts/00_ACCESS_AND_CREDENTIALS.md`. Повторно запрашивать уже выданные доступы категорически запрещено.
- Файл `./artifacts/00_ACCESS_AND_CREDENTIALS.md` добавлен в `.gitignore` для защиты секретов от попадания в публичные Git-репозитории.

## 3. Локальная разработка -> Удаленная проверка (Local-First Workflow) и Изоляция направлений А/Б
- Вся разработка, сборка, мокирование интерфейсов устройств, отладка и первичное тестирование выполняются **строго локально**, без жесткой привязки к одному дистрибутиву (система должна свободно переноситься на любые Linux-серверы и выделенные стенды).
- **Строгое соблюдение границ непересечения (см. `./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md`):**
  - Все общие шаги (Веб-дашборд, `Scenario DSL v1.0..v1.4`, каталог `./apps/`, реестр сервисов `./services/`, `Vision/OCR`, `Motorics`, модульный пакет `ai/` + `RuntimeModuleController` + `AiScenarioGenerator`, `IncidentStore / IncidentAdvisor`, `.env`-конфиг, контракт `DAL / PFDP/1.0`) живут только в **Общем Ядре (`Shared Core`)**.
  - **Направление А («Без телефона»)** изолировано в `backend/src/phonefarm/dal/virtual/`, `backend/src/phonefarm/simulator/`, `runtimes/phone_free/`, `docker-compose.phone-free.yml`.
  - **Направление Б («С телефоном»)** изолировано в `device_agent_android/`, `firmware/`, `backend/src/phonefarm/dal/physical/`.
  - Прямые импорты или перекрестные зависимости между Направлением А и Направлением Б категорически запрещены.

## 4. Локальный Docker и обязательная очистка диска после тестов
- Для локальных тестов, сборки и изоляции сервисов используется локальный **Docker / Docker Compose** (строго с префиксами `-p phonefarm` или `-p phonefarm-virtual` и метками `com.phonefarm.managed=true`).
- **ОБЯЗАТЕЛЬНОЕ ПРАВИЛО ПОСЛЕ ОТЛАДКИ**: Как только локальное тестирование завершено и функционал отлажен, агент обязан выполнить полную очистку остановленных тестовых контейнеров, локальных временных образов, томов и build-кэша Docker (используя фильтр `label=com.phonefarm.managed=true`, чтобы не затрагивать сторонние контейнеры на машине):
  ```bash
  docker compose -p phonefarm down -v --rmi local --remove-orphans 2>/dev/null || true
  docker compose -p phonefarm-virtual -f docker-compose.phone-free.yml down -v --rmi local --remove-orphans 2>/dev/null || true
  docker rmi -f phonefarm-runtime:local phonefarm-virtual-browser:local 2>/dev/null || true
  docker container prune -f --filter "label=com.phonefarm.managed=true"
  docker image prune -f --filter "label=com.phonefarm.managed=true"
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
- `./artifacts/00_ACCESS_AND_CREDENTIALS.md` — Единый реестр доступов, стендов, серверов, AI-шлюзов, устройств и проверенных тестовых аккаунтов.
- `./artifacts/01_OPERATIONAL_RULES.md` .. `./artifacts/05_AI_AGENT_HANDOFF_PACKET.md` — Регламент, ресерчи v1.0/v2.0, BOM и досье передачи.
- `./artifacts/06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md` — Протокол `PFDP/1.0` + памятка выбора смартфона (`Google Pixel 10` серии / `Pixel 7` / `6a`).
- `./artifacts/07_MVP_LOCAL_TEST_REPORT_AND_MANUAL.md` — Отчет об испытаниях базового MVP (Трек 01).
- `./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md` — Стандарт общих шагов ядра и изоляции направлений А («Без телефона») и Б («С телефоном»).
- `./artifacts/09_ARCH_LINUX_WIFI_STAND_REMOTE_SETUP.md` — Руководство по превращению выделенного ПК (`Ubuntu 24.04 LTS` / `Arch Linux`) в автономный удаленно управляемый USB-стенд.
- `./artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md` — Отчет о реализации и испытаниях `Track 02`, `Track A` и локальных Фаз 1–3 `Track B`.
- `./artifacts/11_LIVE_MOBILE_BROWSER_VERIFICATION_REPORT.md` — Отчет об испытаниях живого мобильного браузера `Chromium CDP` по `PFDP/1.0` и боевых веб-сценариев (`Track A.2`).
- `./artifacts/12_OPERATOR_HITL_AND_INCIDENT_ESCALATION_REPORT.md` — Отчет о реализации прямого ввода с клавиатуры ПК на `<canvas>`, сборщика нештатных ситуаций `IncidentStore` и контура эскалации `AI-помощник -> Человек-оператор` (`Track 02.B`).
- `./artifacts/13_HYBRID_FSM_AI_SUPERVISOR_REPORT.md` — Отчет о реализации и живых испытаниях модульного гибридного движка «Графовый FSM (`Scenario DSL v1.2`) + AI-супервизор (`apiai.cods.live`)» с авто-фолбэком на простой последовательный сценарий (`Track 03`).
- `./artifacts/14_PHYSICAL_PIXEL10A_STEALTH_ROOT_VERIFICATION_REPORT.md` — Отчет о прошивке и живых испытаниях физического `Google Pixel 10a` (`67031JEA321773`, `Stock Android 17 + KernelSU-Next + SUSFS + TrickyStore`, `10/10 PASS`, `/dev/uinput`) (`Track B` Фаза 4).
- `./artifacts/15_SCENARIO_DSL_V13_LIVE_PIXEL10A_REPORT.md` — Отчет о реализации и боевых испытаниях `Track 04` (`Scenario DSL v1.3`, загрузка/автоустановка `.apk`, нативный ввод кириллицы `UTF-8` и спецсимволов без сторонних IME, безопасный USB-интернет `eth9` без Wi-Fi и живые прогоны на `Google Pixel 10a` в `Fossify Notes`, `automationexercise.com` и `google.com`).
- `./artifacts/16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md` — Отчет о реализации и боевых испытаниях `Track 04.B` (100% физические нажатия `/dev/uinput` по кнопкам `Gboard` `EN + RU + цифры + спецсимволы + Enter/Backspace`, полный отказ от `input text` и буфера обмена, `show_touches=0`, всплывающие клавиши `Gboard` и красные точки касаний на `<canvas>` Веб-дашборда).
- `./artifacts/17_SCRATCH_SERVICE_BUILDER_AND_FLOW_CANVAS_REPORT.md` — Отчет о реализации и живых испытаниях `Track 05` (Scratch-конструктор «Действия + Сервисы» `./services/*.yaml`, `Scenario DSL v1.4`, консолидация в 4 эталонные сборки и интерактивный `<canvas>` графа всех переходов, ветвлений и живых решений `grok-4.7`).
- `./artifacts/18_MAKE_STYLE_CANVAS_STUDIO_AND_AI_GENERATOR_REPORT.md` — Отчет о реализации и живых испытаниях `Track 06` (Единая `100vh` студия сценариев в стиле `Make.com` без скролла, `Drag & Drop` узлов, `Obstacle-Avoiding Bezier Routing` без пересечений линий, изолированные параметры каждого блока внутри Canvas, Popup `⚙️ Настройки`, живой `Автофокус` и генерация сценариев из промпта/пресетов через `grok-4.7`).
- `./artifacts/19_STUDIO_STABILIZATION_AND_HIGH_FPS_STREAM_REPORT.md` — Отчет о реализации и живых испытаниях `Track 06.B` (стабилизация повторных запусков без `HTTP 409`, авто-сброс зелёных узлов Canvas к синему состоянию «Начало», устранение обрезки экрана телефона, поток `PFVF JPEG 18.24 FPS` через `PfIme --daemon`, связка `Инспектор шагов -> Canvas`, расширяемый конфиг `🟠 Условие` и мультимодальный `💡 Совет AI` на `grok-4.7`).
- `./artifacts/20_DOCS_AI_DYNAMIC_CONDITIONS_AND_AUTONOMOUS_RUN_NOTES.md` — База знаний (Docs): расширяемый AI-конфиг условий с динамической самоадаптацией в ходе прогона, `AI Scenario Coach` и концепция капсулированного блока «Автономный AI-прогон» (`Record & Freeze`).
- `./conductor/` — Контур Spec-Driven Development.
- `./backend/`, `./frontend/`, `./services/`, `./scenarios/`, `./apps/`, `./runtimes/phone_free/`, `./device_agent_android/`, `./firmware/`, `./scripts/` — Исходный код платформы.
