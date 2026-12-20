# Архитектура MVP, Протокол обмена «Дашборд ↔ Телефон» (PFDP/1.0), Формат сценариев и Памятка по выбору смартфона

Дата фиксации: `2026-12-19` (обновлено `2026-12-20`: переносимость на любые серверы + линейка `Google Pixel 10`)
Выбранная базовая архитектура: **Связка `Подход 5 (Universal Hybrid Software Platform)` + `Подход 1 (Реальный Android-смартфон с подготовленной прошивкой и скрытым Root)`**
Целевая ОС на этапе MVP: **Android**
Режим сценариев на этапе MVP: **Вариант А (Загружаемые структурированные YAML/JSON-сценарии с человекоподобной моторикой выполнения)**

---

## 1. Назначение системы, переносимость и границы MVP

Мы создаем **универсальную переносимую платформу управления смартфонами**, в которую через единый Веб-дашборд можно загрузить **любой пользовательский сценарий** и отправить его на выполнение на подключенное Android-устройство так, **будто смартфон держит в руках живой человек**.

### Переносимость между машинами и серверами (`Host-Agnostic Deployment`):
- Разработка и первичная отладка начинаются на текущей рабочей машине (`Arch Linux`), однако платформа **не имеет жесткой привязки к дистрибутиву или локальному ПК** и разворачивается на любых других машинах и серверах (`Ubuntu Server`, `Debian`, `Rocky/AlmaLinux`, `Arch`, архитектуры `x86_64` и `ARM64`), к которым подключаются устройства.
- Поддерживается как запуск **«всё на одном сервере»** (сервер + подключенные к нему телефоны/виртуалки), так и **распределенная топология** (центральный сервер с Веб-дашбордом + удаленные машины/узлы с подключенными смартфонами, соединяющиеся с ядром по `PFDP/1.0` WebSocket с токен-авторизацией).

### Ключевые области применения архитектуры:
1. **Универсальная автоматизация любых мобильных проектов** (регистрация и прогрев аккаунтов, мессенджеры, тестирование мобильных приложений, операционные бизнес-процессы).
2. **Ассистивные технологии (Accessibility)** — фундамент для управления смартфоном людьми с ограниченными возможностями (например, без рук), когда сложная последовательность действий на экране телефона выполняется платформой автономно, надежно и безопасно (в следующих итерациях поверх этого же протокола добавляется голосовой ввод и VLM-планировщик).

### Как мы работаем без блокировки ожидания железа:
Чтобы не зависеть от момента покупки физического смартфона и строго соблюсти принцип `Local-First`, архитектура строится вокруг **Слоя Абстракции Устройства (`Device Abstraction Layer — DAL`)** (детальное разделение на 2 непересекающихся направления зафиксировано в `./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md`).
Дашборд и Движок сценариев общаются с любым устройством по единому открытому протоколу **`PFDP/1.0` (PhoneFarm Device Protocol v1.0)**:
1. **`VirtualAndroidSimulator` (Встроенный интерактивный симулятор в Docker — работает сразу):**
   - Легковесный контейнер (`<100 МБ ОЗУ`, старт за 1–2 секунды), эмулирующий экран смартфона `1080×2400`, дерево UI-элементов Android и многошаговый интерфейс сценария **«Регистрация аккаунта Google»** (Настройки → Аккаунты → Добавить Google → Имя/Фамилия → Дата рождения → Выбор адреса → Пароль → Соглашение → Успех).
   - Отрисовывает на экране реальные траектории кривых Безье, точки Гауссова клика и посимвольный набор текста, позволяя визуально и автотестами проверить весь пайплайн.
2. **Контуры реальной ОС Android (без телефона и с телефоном):**
   - **Направление А («Без телефона»):** полноценная виртуальная ОС Android в `KVM / ReDroid` контейнере на любом совместимом сервере.
   - **Направление Б («С телефоном»):** реальный прошитый смартфон (`Google Pixel 10` / `Pixel 7` / `Pixel 6a` и др.) со скрытым Root и нативным бортовым агентом `/dev/uinput`.

---

## 2. Общая схема взаимодействия компонентов MVP

```mermaid
flowchart LR
    subgraph BROWSER["Веб-Дашборд Оператора (Browser SPA)"]
        UI_SCREEN["Живой экран устройства + Слой визуализации кривых касаний (Canvas)"]
        UI_SCENARIO["Загрузчик и редактор сценариев (YAML/JSON)"]
        UI_LOGS["Журнал шагов и телеметрия в реальном времени"]
    end

    subgraph BACKEND["Ядро Платформы (FastAPI / Python 3.14 — Любой Linux-сервер)"]
        API["REST API + WebSocket Hub"]
        ENGINE["Движок выполнения сценариев (Scenario Runner FSM)"]
        MOTOR["Синтезатор человеческой моторики (Bezier + Fitts + Gaussian + Typing)"]
        DAL["Слой абстракции устройств (Device Abstraction Layer)"]
    end

    subgraph DEVICES["Подключаемые устройства (Единый протокол PFDP/1.0 — локально или с других машин)"]
        SIM["1. Virtual Android Simulator (Встроенный в Docker тренажер)"]
        EMU["2. Направление А: Полноценный виртуальный Android (KVM / ReDroid)"]
        REAL["3. Направление Б: Реальный Android со скрытым Root (Pixel 10 / 7 / 6a + KernelSU + uinput)"]
    end

    BROWSER <-->|"REST + WS (/ws/dashboard)"| API
    API <--> ENGINE
    ENGINE --> MOTOR --> DAL
    DAL <-->|"PFDP/1.0"| SIM
    DAL <-->|"PFDP/1.0 over Local/Remote Node"| EMU
    DAL <-->|"PFDP/1.0 over USB/LAN/WSS"| REAL
```

---

## 3. Спецификация протокола обмена «Дашборд ↔ Сервер ↔ Телефон» (`PFDP/1.0`)

Обмен данными разделен на два контура:
1. **Внешний контур (`Дашборд ↔ Сервер Ядра`)** — управление парком устройств, загрузка сценариев, просмотр живого видеопотока и логов выполнения.
2. **Устройственный контур (`Сервер Ядра ↔ Агент Телефона / Симулятор`)** — передача снимков экрана, UI-дерева и низкоуровневых команд человеческой моторики.

### 3.1. Конверт сообщений протокола `PFDP/1.0` (JSON over WebSocket)

Все управляющие сообщения и события между сервером и агентом телефона передаются в едином строго типизированном конверте JSON (бинарные кадры экрана передаются отдельным бинарным фреймом WebSocket с компактным заголовком для минимальной задержки):

```json
{
  "protocol": "PFDP/1.0",
  "msg_id": "0195b4e2-7c4a-7000-8a12-3f91a8c40001",
  "timestamp_ms": 1797777600123,
  "device_id": "sim-pixel7-01",
  "type": "command.input.touch_path",
  "payload": {}
}
```

### 3.2. Сообщения от Телефона к Серверу (Телеметрия, Экран, UI-дерево)

#### А) Регистрация и статус устройства (`event.device.hello` / `event.device.heartbeat`)
Отправляется агентом смартфона сразу при подключении и далее каждые 5 секунд:
```json
{
  "protocol": "PFDP/1.0",
  "msg_id": "msg-001",
  "timestamp_ms": 1797777600000,
  "device_id": "sim-pixel7-01",
  "type": "event.device.hello",
  "payload": {
    "model": "Google Pixel 10",
    "android_version": "16",
    "screen": { "width": 1080, "height": 2424, "density_dpi": 420 },
    "capabilities": ["uinput_touch", "ui_hierarchy", "h264_stream", "root_shell"],
    "root_provider": "KernelSU-Next+SUSFS",
    "battery_level": 80,
    "current_package": "com.android.settings"
  }
}
```

#### Б) Дерево элементов текущего экрана (`event.screen.hierarchy`)
Нормализованное представление UI-элементов экрана (собирается на реальном телефоне через системный `UiAutomation` / Root-демон без включения палевного пользовательского Accessibility-сервиса, а на симуляторе — напрямую из модели активного экрана):
```json
{
  "protocol": "PFDP/1.0",
  "msg_id": "msg-002",
  "timestamp_ms": 1797777600150,
  "device_id": "sim-pixel7-01",
  "type": "event.screen.hierarchy",
  "payload": {
    "package_name": "com.google.android.gms",
    "activity_name": ".auth.uiflows.addaccount.AccountIntroActivity",
    "nodes": [
      {
        "node_id": "n_14",
        "class_name": "android.widget.Button",
        "resource_id": "com.google.android.gms:id/sud_navbar_next",
        "text": "Создать аккаунт",
        "content_desc": "",
        "clickable": true,
        "editable": false,
        "focused": false,
        "bounds": { "left": 64, "top": 1980, "right": 460, "bottom": 2110 }
      }
    ]
  }
}
```

#### В) Бинарный видеокадр экрана (`Binary WebSocket Frame`)
Чтобы не раздувать трафик Base64-строками на 33%, кадры экрана идут сырым бинарным фреймом:
- Байты `0..3`: Magic `PFVF` (`0x50 0x46 0x56 0x46`).
- Байт `4`: Кодек (`0x01` = JPEG-кадр для легкого MVP/симулятора; `0x02` = H.264 Annex-B NAL для `WebCodecs` 60 FPS с реального телефона).
- Байты `5..8`: `width` (`uint16 BE`) + `height` (`uint16 BE`).
- Байты `9..16`: `timestamp_ms` (`uint64 BE`).
- Байты `17..N`: полезная нагрузка кадра.

---

### 3.3. Команды от Сервера к Телефону (Человекоподобное управление)

Главный архитектурный принцип: **телефон не принимает «тупых» команд `кликни в центр (540, 1200)`**. Серверный модуль `Human Motorics Synthesizer` заранее рассчитывает реалистичную биометрическую траекторию пальца и отправляет агенту телефона готовую серию микрособытий касания:

#### А) Касание или свайп по биометрической траектории (`command.input.touch_path`)
На реальном телефоне с Root агент воспроизводит эти точки напрямую через ядерное устройство `/dev/uinput` (`ABS_MT_POSITION_X`, `ABS_MT_POSITION_Y`, `ABS_MT_PRESSURE`, `ABS_MT_TOUCH_MAJOR`), поэтому для Android и антифрода Google это событие физического емкостного экрана:
```json
{
  "protocol": "PFDP/1.0",
  "msg_id": "cmd-101",
  "timestamp_ms": 1797777601000,
  "device_id": "sim-pixel7-01",
  "type": "command.input.touch_path",
  "payload": {
    "gesture_kind": "tap",
    "points": [
      { "t_offset_ms": 0,  "x": 248, "y": 2039, "pressure": 0.42, "touch_major": 11.2 },
      { "t_offset_ms": 18, "x": 249, "y": 2041, "pressure": 0.78, "touch_major": 14.6 },
      { "t_offset_ms": 54, "x": 250, "y": 2041, "pressure": 0.74, "touch_major": 14.4 },
      { "t_offset_ms": 79, "x": 250, "y": 2042, "pressure": 0.00, "touch_major": 0.0 }
    ]
  }
}
```
*(Для свайпа массив `points` содержит 25–60 точек вдоль кубической кривой Безье с плавным разгоном, дугой отклонения пальца и мягким торможением в конце).*

#### Б) Человеческий набор текста (`command.input.type_sequence`)
Текст никогда не вставляется мгновенным буфером обмена там, где важен траст — он вводится посимвольно с живым ритмом нажатий (`65–190 мс` между буквами + редкие микропаузы `250–450 мс` между слогами):
```json
{
  "protocol": "PFDP/1.0",
  "msg_id": "cmd-102",
  "timestamp_ms": 1797777602500,
  "device_id": "sim-pixel7-01",
  "type": "command.input.type_sequence",
  "payload": {
    "keystrokes": [
      { "char": "A", "delay_before_ms": 120, "hold_ms": 62 },
      { "char": "l", "delay_before_ms": 94,  "hold_ms": 51 },
      { "char": "e", "delay_before_ms": 88,  "hold_ms": 49 },
      { "char": "x", "delay_before_ms": 145, "hold_ms": 58 }
    ]
  }
}
```

#### В) Системные действия и подтверждение (`command.app.launch`, `command.screen.request_hierarchy`, `response.ack`)
Каждая команда подтверждается ответом `response.ack` со статусом `"ok"` или `"error"`, временем исполнения и актуальным состоянием экрана.

---

## 4. Формат загружаемых сценариев (`Scenario DSL v1` — Вариант А)

Любой сценарий описывается простым, читаемым человеком YAML или JSON файлом, который загружается в Веб-дашборд (или выбирается из библиотеки сценариев) и принимает входные переменные (`variables`).

### Поддерживаемые типы шагов в MVP:
1. `launch_app` — открыть системный раздел или приложение по `package` / `action`.
2. `wait_for_element` — дождаться появления элемента на экране по селектору (`text`, `text_contains`, `resource_id`, `class_name`) с таймаутом.
3. `human_tap` — найти элемент по селектору, выждать естественную паузу чтения экрана (`think_time_ms`), выбрать случайную точку по Гауссу внутри границ кнопки и выполнить живое нажатие.
4. `human_type` — плавно нажать в поле ввода и набрать текст (с поддержкой переменных `{{first_name}}`) в человеческом темпе.
5. `human_swipe` — выполнить естественный свайп пальцем (`direction: up/down/left/right` или между областями) по кривой Безье (например, прокрутка условий использования Google).
6. `assert_element` — убедиться, что целевой экран или сообщение об успехе достигнуты.
7. `pause_for_operator` — опциональная пауза с уведомлением в дашборде (например, если в реальном сценарии потребуется ввести код из SMS вручную).

### Пример эталонного сценария MVP: `google_account_registration.yaml`

```yaml
schema_version: "1.0"
id: "google_account_registration"
name: "Регистрация аккаунта Google (Android)"
description: "Пошаговое человекоподобное создание нового аккаунта Google через системные настройки Android"

variables:
  first_name: "Alexey"
  last_name: "Smirnov"
  birth_day: "14"
  birth_month: "Май"
  birth_year: "1996"
  gender: "Мужской"
  desired_username: "alexey.smirnov.1996.dev"
  password: "Str0ng!HumanPass26"

human_profile:
  reading_pause_ms: [450, 1100]
  typing_wpm_range: [38, 58]
  tap_gaussian_sigma: 0.18
  swipe_curvature: [0.06, 0.16]

steps:
  - id: "open_add_account"
    action: "launch_app"
    package: "com.android.settings"
    screen_hint: "accounts_add_google"

  - id: "wait_welcome_screen"
    action: "wait_for_element"
    selector:
      text_contains: "Создать аккаунт"
    timeout_ms: 8000

  - id: "tap_create_account"
    action: "human_tap"
    selector:
      text_contains: "Создать аккаунт"

  - id: "select_personal_use"
    action: "human_tap"
    selector:
      text_contains: "Для личного использования"

  - id: "enter_first_name"
    action: "human_type"
    selector:
      resource_id: "firstName"
    text: "{{first_name}}"

  - id: "enter_last_name"
    action: "human_type"
    selector:
      resource_id: "lastName"
    text: "{{last_name}}"

  - id: "next_after_name"
    action: "human_tap"
    selector:
      text: "Далее"

  - id: "enter_birth_day"
    action: "human_type"
    selector:
      resource_id: "day"
    text: "{{birth_day}}"

  - id: "select_birth_month"
    action: "human_tap"
    selector:
      resource_id: "month"

  - id: "pick_month_value"
    action: "human_tap"
    selector:
      text: "{{birth_month}}"

  - id: "enter_birth_year"
    action: "human_type"
    selector:
      resource_id: "year"
    text: "{{birth_year}}"

  - id: "select_gender"
    action: "human_tap"
    selector:
      resource_id: "gender"

  - id: "pick_gender_value"
    action: "human_tap"
    selector:
      text: "{{gender}}"

  - id: "next_after_birthday"
    action: "human_tap"
    selector:
      text: "Далее"

  - id: "enter_username"
    action: "human_type"
    selector:
      resource_id: "username"
    text: "{{desired_username}}"

  - id: "next_after_username"
    action: "human_tap"
    selector:
      text: "Далее"

  - id: "enter_password"
    action: "human_type"
    selector:
      resource_id: "passwd"
    text: "{{password}}"

  - id: "next_after_password"
    action: "human_tap"
    selector:
      text: "Далее"

  - id: "scroll_privacy_terms"
    action: "human_swipe"
    direction: "up"
    distance_ratio: 0.55

  - id: "accept_terms"
    action: "human_tap"
    selector:
      text_contains: "Принимаю"

  - id: "verify_account_created"
    action: "assert_element"
    selector:
      text_contains: "Аккаунт Google добавлен"
    timeout_ms: 8000
```

---

## 5. Математика синтезатора человеческой моторики (`Human Motorics Synthesizer`)

Чтобы действия платформы были неотличимы от человека:
1. **Распределение точки клика (2D Truncated Gaussian):**
   - Для кнопки шириной $W$ и высотой $H$ точка касания выбирается с центром слегка смещенным под правшу `(+0.04W, +0.03H)` и стандартным отклонением $\sigma = 0.18 \cdot \min(W, H)$, жестко усеченным в пределах `15%..85%` площади кнопки (чтобы никогда не промахнуться мимо края и никогда не бить в один и тот же пиксель).
2. **Траектория свайпа (Кубическая кривая Безье + профиль скорости):**
   - Между стартовой и конечной точками генерируются 2 контрольные точки с естественной дугой изгиба большого пальца руки (`6–16%` от длины свайпа) и микротремором `±1.5 px`.
   - Скорость вдоль кривой подчиняется колоколообразному профилю (`minimum-jerk trajectory` из биомеханики человека): плавный разгон → пик скорости в середине → мягкое замедление перед отрывом пальца.
3. **Закон Фиттса для пауз между действиями:**
   - Время переноса взгляда и пальца между двумя элементами на расстоянии $D$ и размере цели $S$ рассчитывается как $T = a + b \cdot \log_2(1 + D / S) + \varepsilon$, где $a \in [280, 550]\text{ мс}$ (чтение/реакция), $b \in [95, 140]\text{ мс}$.

---

## 6. Памятка к покупке реального Android-смартфона (Направление Б «С телефоном»)

Физические смартфоны для Направления Б выбираются так, чтобы аппарат гарантированно разблокировал загрузчик за 5 секунд, поддерживал ядерный Root **`KernelSU-Next + SUSFS`** и бесшовно работал с нашим бортовым агентом `/dev/uinput`:

### Рекомендуемые модели (от флагманского современного поколения до бюджетных рабочих лошадок):

1. **`Google Pixel 10` серии (`Pixel 10`, `Pixel 10 Pro`, `Pixel 10 Pro XL`, `Pixel 10a` — 12–16 GB RAM, чип `Tensor G5` TSMC 3nm, GKI 2.0)** — **Флагманский выбор с максимальным запасом ресурса и траста:**
   - Современный холодный 3-нм техпроцесс `Tensor G5` (`ARMv9`): существенно меньший нагрев при круглосуточной работе `24/7` у сервера по сравнению с ранними поколениями Tensor.
   - Архитектура загрузки **Modern GKI 2.0** с раздельным разделом **`init_boot.img`** (для быстрой установки `KernelSU-Next` в режиме LKM) и **`boot.img`** (для кастомного GKI-ядра с вшитым `SUSFS`), полная доступность официальных заводских образов Google.
   - Встроенный аппаратный режим **Bypass Charging / лимит заряда `80%` на уровне контроллера питания PMIC** (+ удержание `45–50%` через `KernelSU / ACC`), что защищает АКБ при постоянном питании от сервера.
   - Скоростной порт `USB-C 3.2`: одновременная работа гигабитного проводного адаптера `OTG-RJ45` (интернет без утечки Wi-Fi `BSSID`) и питания `USB-PD` по одному кабелю.
2. **`Google Pixel 6a / Pixel 7` (а также `Pixel 8 / 9` Unlocked, 6–12 GB RAM, GKI 2.0)** — **Оптимальный выбор по соотношению цена / траст для масштабирования.**
   - Разблокировка загрузчика одной командой `fastboot flashing unlock` без ожидания недель.
   - Эталонная поддержка **`KernelSU-Next + SUSFS`** и `TrickyStore` (скрытие Root от Google Play Integrity / GMS).
3. **`Google Pixel 5` (`Snapdragon 765G`) или `OnePlus 8T / 9R` (`Snapdragon 865/870`)** — компактные и недорогие варианты на вторичном рынке (`~80–130 USD`).

### Критический чек-лист при покупке любого Pixel (включая `Pixel 10`!):
- **СТРОГО БРАТЬ ТОЛЬКО ВЕРСИЮ `Unlocked` (Google Store / EU / Global) и КАТЕГОРИЧЕСКИ НЕ БРАТЬ `Verizon (VZW)` или залоченные контрактные аппараты США!**
- Перед покупкой зайти в *Настройки → О телефоне → 7 раз нажать «Номер сборки» → Для разработчиков* и глазами проверить, что тумблер **«Заводская разблокировка» (`OEM Unlocking`) активен и переключается** (не серый; для проверки подключить телефон к интернету).
- Избегать свежих смартфонов **Xiaomi на HyperOS** и любых **Huawei/Honor** — на них разблокировка загрузчика официально закрыта или крайне затруднена.
