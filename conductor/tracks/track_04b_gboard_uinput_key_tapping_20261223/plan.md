# Пошаговый TDD-план Трека 04.B (`Gboard /dev/uinput Biometric Key Tapping`): `track_04b_gboard_uinput_key_tapping_20261223`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% НА ЖИВОМ `Google Pixel 10a` (`2026-12-23`, strict `/dev/uinput` only, `show_touches=0`)**
Отчет об испытаниях: `../../../artifacts/16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md`

---

## Фаза 1: Телеметрия живых нажатий клавиш в Общем Ядре (`PFDP/1.0` + Дашборд) (TDD)
- [x] **1.1 (Red):** Добавить тесты в `./backend/tests/` на разбор события `event.input.touch_feedback` в `domain/pfdp.py`, адаптивный таймаут длинного физического набора и трансляцию `PfdpWebSocketDriver` -> `registry.publish_event({"event": "run.step.motorics", ...})` для визуализации каждого тапа по клавише на `<canvas>`.
- [x] **1.2 (Green):** Реализовать модель `TouchFeedbackEventPayload` (`PfdpMessageType.EVENT_INPUT_TOUCH_FEEDBACK`) в `./backend/src/phonefarm/domain/pfdp.py` и обработку в `./backend/src/phonefarm/dal/ws_driver.py`.
- [x] **1.3 (Verify):** Прогнать `CI=true uv run --project backend pytest`, `mypy --strict` и `ruff check`.

## Фаза 2: Локатор клавиш `Gboard` (`pf_ime.dex` + `--windows` + геометрический резерв) и биометрический тапер `/dev/uinput` в `device_agent_android` (TDD)
- [x] **2.1 (Red):** Написать Go unit-тесты в `./device_agent_android/internal/gboard/gboard_test.go`:
  - парсинг реальных XML-узлов окна `TYPE_INPUT_METHOD` (`com.google.android.inputmethod.latin`) в карту клавиш (`буквы EN/RU`, `Shift`, `?123`, `=\<`, `ABC`, `🌐`, `Space`, `Backspace`, `Enter/Action`);
  - планировщик последовательности физических нажатий клавиш для смешанных строк (`"PhoneFarm Pixel 10a"`, `"PfLive!Pass2026"`, `"phonefarm.pixel10a.live@mailinator.com"`, `"Привет, PhoneFarm! Заметка №1 (UTF-8 & тест !@#$%?)"`, `"ёлка и подъезд"`) с учетом начального состояния `Shift enabled`, удержания страницы `?123` на сериях цифр/символов, переключения языка `EN <-> RU` и long-press для `ъ`, `ё`, `№`;
  - генерация биометрических траекторий `/dev/uinput` (2D-Гаусс внутри границ клавиши, профиль давления, задержка по закону Фиттса между координатами соседних клавиш) и полный запрет `input text` / буфера обмена.
- [x] **2.2 (Green):**
  - Создать генератор `./device_agent_android/scripts/build_pf_ime_dex.py` и скомпилировать компактный `pf_ime.dex` (`UiAutomationShellWrapper` + `FLAG_RETRIEVE_INTERACTIVE_WINDOWS = 0x40` + `dumpWindowsToFile`) для чтения реальных прямоугольников всех клавиш открытой `Gboard` + реализовать калиброванную резервную сетку клавиш по окну `InputMethod`.
  - Реализовать пакет `./device_agent_android/internal/gboard/` (автопроверка настроек `Gboard` `en-US:qwerty;ru-RU:russian` + `show_language_switch_key=true` + `enable_popup_on_keypress=true` + `pref_key_auto_correction=false` + `show_touches=0`, кэширование раскладок, исполнение последовательности нажатий строго через `uinput.KernelTouchDevice` с отправкой `event.input.touch_feedback` и живых `PFVF` кадров).
  - Перевести `command.input.type_sequence` и `command.input.key_event` (`enter`, `backspace` при открытой клавиатуре) в `./device_agent_android/cmd/phonefarm-agent/main.go` строго на реальные нажатия по `Gboard` через `/dev/uinput` (полностью удалив вызовы `input text` и `KEYCODE_PASTE` из контура набора текста) + добавить мультиоконный фолбэк `Chrome WebView` и фильтрацию узлов `Gboard` из UI-иерархии приложения.
- [x] **2.3 (Verify):** Прогнать `CI=true go test ./...` и кросс-компиляцию `GOOS=linux GOARCH=arm64 CGO_ENABLED=0` для `phonefarm-agent`.

## Фаза 3: Боевое развертывание и живая проверка на `Google Pixel 10a` (`67031JEA321773`)
- [x] **3.1:** Обновить бинарник `/data/adb/phonefarm/phonefarm-agent` на подключенном `Google Pixel 10a`, перезапустить сервис и проверить автонастройку `EN + RU`, `show_touches=0` и всплытие клавиш на штатной `Gboard`.
- [x] **3.2:** Проверить вживую на `Google Pixel 10a` и в дашборде `http://127.0.0.1:8765/` реальный посимвольный набор тапами по кнопкам `Gboard` (смена регистра `Shift`, цифры/символы `?123` / `=\<`, переключение `EN <-> RU`, `Enter`, `Backspace`) на живых сценариях и зафиксировать результаты в `./artifacts/16_GBOARD_UINPUT_REAL_KEY_TAPPING_REPORT.md` и `./conductor/tracks.md`.
