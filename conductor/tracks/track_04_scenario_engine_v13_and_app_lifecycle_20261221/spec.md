# Спецификация Трека 04 (`Scenario DSL v1.3` + Управление `.apk` + Русский `UTF-8` + USB-Интернет): `track_04_scenario_engine_v13_and_app_lifecycle_20261221`

## Название
**Прокачка движка сценариев до `Scenario DSL v1.3` (`ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press`), загрузка `.apk` из Веб-дашборда, нативный ввод кириллицы (`UTF-8`) и спецсимволов без сторонних клавиатур, безопасный интернет по USB (без Wi-Fi) и боевые испытания на физическом `Google Pixel 10a`**

## Главная цель трека
Сделать платформу `PhoneFarm` полностью готовой к выполнению реальных пользовательских и бизнес-сценариев в любых Android-приложениях и мобильном браузере прямо на подключенном к рабочему ПК физическом `Google Pixel 10a` (`67031JEA321773`), закрыв все 4 выявленных пробела:
1. **Установка и жизненный цикл приложений (`.apk`):** шаги сценария `ensure_app` и `stop_app` + панель загрузки/установки `.apk` в Веб-дашборде.
2. **Умная навигация в длинных экранах и жесты:** шаги `scroll_to_element` (плавный поиск свайпами Безье через `/dev/uinput`) и `human_long_press` (биометрическое удержание пальца).
3. **Полноценный ввод русского текста (`UTF-8` / Кириллица) и спецсимволов паролей (`!@#$%^&*()_+-=`):** без установки палевных сторонних IME-клавиатур (`ADBKeyBoard`), с сохранением чистого списка пакетов и штатной клавиатуры `Gboard`.
4. **Безопасный интернет на телефоне по USB-кабелю (без включения домашнего Wi-Fi и утечек `BSSID`):** проброс сети с рабочего ПК на `Pixel 10a` по USB для живых онлайн-сценариев в `Chrome` и сторонних приложениях.

---

## 1. Архитектурные границы (строгое соблюдение `Shared Core` vs `Track A` / `Track B`)
- **Общее Ядро (`Shared Core`):**
  - `./backend/src/phonefarm/domain/scenario.py` — `Scenario DSL v1.3` (обратно совместим с `1.0`, `1.1`, `1.2`): `EnsureAppStep`, `StopAppStep`, `ScrollToElementStep`, `HumanLongPressStep`.
  - `./backend/src/phonefarm/domain/pfdp.py` и `./backend/src/phonefarm/dal/` (`base.py`, `ws_driver.py`, `adb_driver.py`) — команда `command.app.stop` (`package`, `clear_data`) и интерфейс `install_apk` / `is_app_installed`.
  - `./backend/src/phonefarm/motorics/synthesizer.py` — `synthesize_long_press(bounds, duration_ms)` (Гаусс + микродрожание пальца во время удержания + реалистичный профиль давления).
  - `./backend/src/phonefarm/engine/runner.py` — исполнение `ensure_app`, `stop_app`, `scroll_to_element`, `human_long_press`.
  - `./backend/src/phonefarm/api/app.py` и `./frontend/src/` — каталог локальных `.apk` (`./apps/`), загрузка `.apk` через браузер и кнопка установки на выбранное устройство + отображение новых шагов в Инспекторе сценария.
- **Направление Б («С телефоном» — изолировано от Направления А):**
  - `./device_agent_android/` — обработка `command.app.stop` (`am force-stop` / `pm clear`), полноценный ввод **кириллицы (`UTF-8`) и любых ASCII-спецсимволов** через встроенный системный механизм Android без сторонних IME-пакетов.
  - `./backend/src/phonefarm/dal/physical/` — проверка установленных пакетов (`pm path`), установка `.apk` с автовыдачей разрешений (`adb install -r -g`), а также модуль безопасного проброса интернета по USB (`Reverse USB Network / Proxy over adb reverse`) при выключенном Wi-Fi.
- **Направление А («Без телефона» — поддержка контракта):**
  - `./backend/src/phonefarm/simulator/` — корректный `ACK` на `command.app.stop`, чтобы все виртуальные тесты оставались на `100%` зелеными (`0` перекрестных импортов между `dal/virtual/` и `dal/physical/`).

---

## 2. Функциональные требования

### 2.1. `Scenario DSL v1.3`: 4 новых шага
1. **`ensure_app` (`EnsureAppStep`):**
   - `package: str` — пакет приложения (например, `com.simplemobiletools.notes.pro` или любой целевой пакет).
   - `apk_file: str = ""` — имя файла в каталоге `./apps/` проекта (поддерживает шаблоны `{{var}}`).
   - `grant_permissions: bool = True` — автоматическая выдача runtime-разрешений при установке (`-g`), чтобы системные всплывающие окна Android не блокировали сценарий.
   - `reinstall: bool = False` — если `False` и пакет уже установлен на смартфоне, шаг мгновенно завершается успехом (`already installed`); если пакет отсутствует — устанавливает `./apps/<apk_file>`.
2. **`stop_app` (`StopAppStep`):**
   - `package: str` — принудительно закрывает приложение (`am force-stop <package>`).
   - `clear_data: bool = False` — опциональная полная очистка состояния приложения (`pm clear <package>`) для стерильного старта сценария.
3. **`scroll_to_element` (`ScrollToElementStep`):**
   - `selector: ElementSelector` — целевой элемент (нативные атрибуты Android UI, `any_of` или `ocr_text` / `ocr_contains`).
   - `direction: Literal["up", "down", "left", "right"] = "up"` — направление прокрутки ленты (`"up"` — палец идет снизу вверх, прокручивая страницу вниз).
   - `max_swipes: int = 8` (`1..30`), `distance_ratio: float = 0.45`, `settle_ms: int = 550`, `tap_when_found: bool = False`, `optional: bool = False`.
   - Если элемент уже на экране — `0` лишних свайпов; иначе выполняет плавные кривые Безье через `/dev/uinput` до появления элемента (и при `tap_when_found: true` сразу нажимает на него с задержкой Фиттса).
4. **`human_long_press` (`HumanLongPressStep`):**
   - `selector: ElementSelector`, `duration_ms: int = 750` (`350..5000`), `timeout_ms: int = 8000`, `optional: bool = False`.
   - Генерирует траекторию `gesture_kind="long_press"` с точкой по усеченному 2D-Гауссу, плавным нажимом, живым микротремором пальца (`±0.5 px`) на протяжении `duration_ms` и мягким отрывом.

### 2.2. Каталог `./apps/` и установка `.apk` из Веб-дашборда
- Директория `./apps/` добавляется в `.gitignore` для тяжелых бинарных `.apk` (кроме `.gitkeep`).
- REST API:
  - `GET /api/apps` — список доступных `.apk` файлов в `./apps/` (имя, размер).
  - `POST /api/apps/upload` — загрузка `.apk` файла из браузера в `./apps/` (с защитой от path traversal и проверкой расширения `.apk`).
  - `POST /api/devices/{device_id}/apps/install` — установка выбранного `.apk` из `./apps/` на подключенный смартфон с автовыдачей разрешений (`grant_permissions=True`).

### 2.3. Нативный ввод кириллицы (`UTF-8`) и любых спецсимволов на `Pixel 10a`
- Бортовой демон `phonefarm-agent` (`./device_agent_android/`) при получении `command.input.type_sequence`:
  - для безопасных одиночных ASCII-символов (`a-z`, `A-Z`, `0-9`) использует посимвольный ввод с точным соблюдением биометрических интервалов `delay_before_ms`;
  - для пробелов, спецсимволов паролей (`!@#$%^&*()_+-=[]{};:'",.<>/?\|~%`) и **любых не-ASCII символов `UTF-8` (включая русский язык / кириллицу `А-Яа-яЁё`)** использует встроенный нативный буфер обмена Android + `KEYCODE_PASTE` (`279`) (либо безопасную посимвольную передачу через системный helper без установки сторонних клавиатур `ADBKeyBoard`), сохраняя `Gboard` единственной клавиатурой в системе.

### 2.4. Безопасный интернет на `Pixel 10a` по USB (без Wi-Fi)
- Чтобы `Pixel 10a` выходил в интернет в мобильном `Chrome` и приложениях при **полностью выключенном Wi-Fi (`0` утечек `BSSID`)** и даже без SIM-карты:
  - на хосте в `dal/physical/usb_network.py` поднимается локальный асинхронный HTTP/SOCKS-прокси на `127.0.0.1:<proxy_port>` (с поддержкой цепочки внешнего прокси из `.env`, если он задан) и пробрасывается в телефон через `adb reverse tcp:<proxy_port> tcp:<proxy_port>`;
  - для мобильного `Chrome` и системных HTTP/HTTPS-клиентов прокси активируется прозрачно (через флаги командной строки Chrome `/data/local/chrome-command-line` под Root + системный `http_proxy` / либо прозрачный `tun`/`iptables`-редирект под `KernelSU-Next`), с чистым отключением при завершении.
