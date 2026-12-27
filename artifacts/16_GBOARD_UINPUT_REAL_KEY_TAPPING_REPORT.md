# Отчет о реализации и боевых испытаниях Трека 04.B (`Gboard /dev/uinput Biometric Key Tapping`) на `Google Pixel 10a`

- **Дата верификации:** `2026-12-23`
- **Трек разработки:** `./conductor/tracks/track_04b_gboard_uinput_key_tapping_20261223/` (`spec.md` + `plan.md`)
- **Боевое устройство:** `Google Pixel 10a` (`67031JEA321773`, `Stock Android 17 CP3A.261005.005`, `KernelSU-Next v3.4.2 + SUSFS v2.3.0`, экран `1080×2424`, проводной USB-интернет `eth9`, Wi-Fi `OFF`)
- **Утвержденный режим строгости:** `100% ТОЛЬКО физические нажатия /dev/uinput по клавишам Gboard` (полный запрет системного `input text` и вставки из буфера обмена `pf_clip.dex` / `KEYCODE_PASTE`), естественный стелс-режим на экране смартфона (`show_touches=0`, всплывающие облачка нажатых клавиш `enable_popup_on_keypress=true`, красные биометрические метки касаний на `<canvas>` Веб-дашборда `http://127.0.0.1:8765/`).

---

## 1. Что реализовано (Архитектура `Shared Core` + `Track B`)

### 1.1. Общее Ядро (`Shared Core` — `./backend/`)
1. **Живая телеметрия физических нажатий клавиш в `PFDP/1.0` (`./backend/src/phonefarm/domain/pfdp.py` и `./backend/src/phonefarm/dal/ws_driver.py`):**
   - Добавлен тип сообщения `PfdpMessageType.EVENT_INPUT_TOUCH_FEEDBACK` (`event.input.touch_feedback`) и модель `TouchFeedbackEventPayload` (`gesture_kind`, `key_label`, `fitts_delay_ms`, `target_bounds`, `points`).
   - `PfdpWebSocketDriver` в реальном времени транслирует каждое нажатие клавиши `Gboard` в событие дашборда `run.step.motorics` (`step_id: "gboard_key:<label>"`), отображая на `<canvas>` Веб-дашборда красную точку касания и контур нажимаемой кнопки клавиатуры.
2. **Адаптивный таймаут физического набора:**
   - В `PfdpWebSocketDriver.send_type_sequence` внедрен динамический расчет таймаута ожидания `ACK` пропорционально длине набираемой фразы (`max(command_timeout_sec, 12.0 + len(keystrokes) * 0.65)`), обеспечивающий устойчивый посимвольный набор длинных `email`, паролей и многоязычных заметок со сменой раскладок.

### 1.2. Направление Б («С телефоном» — `./device_agent_android/`, `0%` пересечений с Направлением А)
1. **Полный отказ от `input text` и буфера обмена (`strict /dev/uinput`):**
   - Из `./device_agent_android/cmd/phonefarm-agent/main.go` полностью удалены вызовы `input text`, `pf_clip.dex` и `KEYCODE_PASTE` (`279`). Соблюдение политики контролируется автоматическим тестом `TestEmbeddedPfImeDexHeaderValidAndStrictNoInputTextOrClipboard` в `./device_agent_android/cmd/phonefarm-agent/main_test.go`.
2. **Автопровижининг штатной `Gboard` (`./device_agent_android/internal/gboard/android_device.go`):**
   - При старте бортового демона автоматически активируются `show_touches=0`, раскладки `en-US:qwerty;ru-RU:russian`, выделенная клавиша смены языка `🌐` (`show_language_switch_key=true`, `show_emoji_switch_key=false`), визуальное всплытие нажатых кнопок (`enable_popup_on_keypress=true`) и отключение автозамены слов (`pref_key_auto_correction=false`) с сохранением `UID/GID` и SELinux-контекста `restorecon`.
3. **Двухуровневый локатор клавиш `Gboard` и мультиоконный дамп `Chrome WebView` (`pf_ime.dex`):**
   - Генератор `./device_agent_android/scripts/build_pf_ime_dex.py` собирает встраиваемый `pf_ime.dex` (`1520` байт, `FLAG_RETRIEVE_INTERACTIVE_WINDOWS = 0x40`), считывающий живые координаты всех кнопок окна `TYPE_INPUT_METHOD` (`com.google.android.inputmethod.latin`), текущий язык (`EN`/`RU`), страницу (`prime`/`sym1`/`sym2`), состояние автозаглавной `Shift enabled` и динамический цифровой ряд в полях паролей.
   - Добавлен мультиоконный фолбэк в `dumpLiveHierarchy` и фильтрация узлов `Gboard`/`SystemUI` в `parseUiAutomatorXML`: кнопки открытой клавиатуры никогда не засоряют UI-дерево целевого приложения, а `Chrome WebView` надежно отдает DOM-дерево даже сразу после переходов форм.
4. **Биометрический мотор набора по кнопкам `Gboard` (`./device_agent_android/internal/gboard/typer.go`):**
   - Каждое нажатие буквы, цифры, спецсимвола и модификатора (`Shift`, `?123`, `=\<`, `ABC`, `🌐`, `Space`, `Enter`, `Backspace`) выполняется через ядерное устройство `/dev/uinput` (`synaptics_dsx_i2c_pf`, `Multi-Touch Protocol Type B`): усеченный `2D`-Гаусс внутри безопасной зоны клавиши (`22%..78%`), реалистичная кривая давления `ABS_MT_PRESSURE` и пятна контакта `ABS_MT_TOUCH_MAJOR`, микротремор и задержка переноса пальца по **закону Фиттса** между реальными координатами соседних кнопок.
   - Поддержаны физические `long-press` жесты `/dev/uinput` по кнопкам `Gboard` для символов **`№`** (удержание `#` на `?123`), **`ъ`/`Ъ`** (удержание `ь`) и **`ё`/`Ё`** (удержание `е` со сдвигом во всплывающий символ), а также ускоренный поток кадров `PFVF PNG` (`220 ms`) во время набора текста.

---

## 2. Ядерная верификация `/dev/uinput` на `Google Pixel 10a` (`getevent -lt /dev/input/event4`)

Во время живого набора на смартфоне зафиксирован прямой поток ядерных емкостных событий `/dev/input/event4` (`synaptics_dsx_i2c_pf`, `INPUT_PROP_DIRECT`):

```text
# 1. Касание клавиши смены языка 🌐 на Gboard: (X = 0x0152 = 338 px, Y = 0x0884 = 2180 px)
[  162073.584419] EV_ABS       ABS_MT_TRACKING_ID   000000a9
[  162073.584419] EV_ABS       ABS_MT_POSITION_X    00000152
[  162073.584419] EV_ABS       ABS_MT_POSITION_Y    00000884
[  162073.584419] EV_ABS       ABS_MT_PRESSURE      000001cc
[  162073.584419] EV_ABS       ABS_MT_TOUCH_MAJOR   0000000b
[  162073.584419] EV_KEY       BTN_TOUCH            DOWN
[  162073.584419] EV_SYN       SYN_REPORT           00000000
[  162073.613764] EV_ABS       ABS_MT_PRESSURE      00000334
[  162073.613764] EV_ABS       ABS_MT_TOUCH_MAJOR   0000000e
[  162073.613764] EV_SYN       SYN_REPORT           00000000
[  162073.652313] EV_ABS       ABS_MT_TRACKING_ID   ffffffff
[  162073.652313] EV_KEY       BTN_TOUCH            UP
[  162073.652313] EV_SYN       SYN_REPORT           00000000

# 2. Касание русской клавиши «П» на Gboard: (X = 0x01ae = 430 px, Y = 0x0755 = 1877 px)
[  162075.696699] EV_ABS       ABS_MT_TRACKING_ID   000000aa
[  162075.696699] EV_ABS       ABS_MT_POSITION_X    000001ae
[  162075.696699] EV_ABS       ABS_MT_POSITION_Y    00000755
[  162075.696699] EV_ABS       ABS_MT_PRESSURE      000001cc
[  162075.696699] EV_ABS       ABS_MT_TOUCH_MAJOR   0000000b
[  162075.696699] EV_KEY       BTN_TOUCH            DOWN
[  162075.696699] EV_SYN       SYN_REPORT           00000000
```

---

## 3. Результаты боевых E2E-прогонов на `Google Pixel 10a` (`http://127.0.0.1:8765/`)

| Сценарий | Run ID | Статус | Кол-во физических нажатий клавиш `Gboard` (`/dev/uinput`) | Проверенные механики клавиатуры |
| :--- | :--- | :--- | :--- | :--- |
| `./scenarios/physical_pixel_chrome_automationexercise_login.yaml` *(Демо 2: Авторизация в аккаунт `automationexercise.com`)* | `064cb4e4-ac4e-4362-82ee-93b60dcedd0b` | **`COMPLETED` (`12/12`)** | **`64` касания** | Email `phonefarm.verified.20261220@mailinator.com` + пароль `PfLive!Pass2026` (`Shift` -> `P`, `?123` -> `!` -> `ABC`, живое чтение верхнего цифрового ряда пароля `2026`), вход подтвержден (`Logged in as KArtem PhoneFarm`). |
| `./scenarios/physical_pixel_apk_and_russian_notes.yaml` *(Fossify Notes: Русский + EN + спецсимволы)* | `1ac05916-d0ac-4f9a-a66c-8451f337a747` | **`COMPLETED` (`10/10`)** | **`74` касания** | Многократное физическое переключение `🌐` (`EN <-> RU`), учет автозаглавной `Shift enabled`, долгое удержание `#` -> `№`, страницы `?123` и `=\<` (`! @ # $ % ? ( ) & -`), точное совпадение строки `Привет, PhoneFarm! Заметка №1 (UTF-8 & тест !@#$%?)`. |
| `./scenarios/physical_pixel_chrome_google_russian_search.yaml` *(Chrome + USB Net `eth9`: Русский поиск в `google.com`)* | `98ee82e9-aa66-4f15-a209-304b6409fa6a` | **`COMPLETED` (`6/6`)** | **`47` касаний** | Автоопределение `ShiftActive=false` в поисковой строке Google (`Shift` -> `П`), переключения `RU -> EN -> RU` (`Привет PhoneFarm автоматизация смартфонов`) и физическое нажатие кнопки `Enter/Search` (`key_pos_ime_action` в `(998.0, 2166.2)`). |

---

## 4. Автотесты и статический анализ (`CI=true`)
- **Python Backend (`pytest`):** `64 passed`
- **Типизация (`mypy --strict`):** `Success: no issues found in 52 source files`
- **Линтер (`ruff check`):** `All checks passed`
- **Go On-Device Agent (`go test ./...` + `linux/arm64` static build):** `5/5 packages PASS` (`SHA-256` развернутого агента на `Pixel 10a`: `7dfb118212f5c4b797b7b6c84465ff0058535a7b9c8bc0c4045a78ff0a9f9545`)
- **React Dashboard (`vitest run`):** `5 passed`
- **Контейнерная гигиена Docker (`label=com.phonefarm.managed=true`):** `0` остаточных контейнеров.
