# Отчет о реализации и боевых испытаниях `Track 04` (`Scenario DSL v1.3` + Управление `.apk` + Русский `UTF-8` + USB-Интернет без Wi-Fi на `Google Pixel 10a`)

Дата выполнения: `2026-12-22`
Статус трека `track_04_scenario_engine_v13_and_app_lifecycle_20261221`: **ЗАВЕРШЕН НА 100% (проверено автотестами и на живом физическом `Google Pixel 10a` `67031JEA321773`)**
Связанные файлы:
- `./conductor/tracks/track_04_scenario_engine_v13_and_app_lifecycle_20261221/spec.md`
- `./conductor/tracks/track_04_scenario_engine_v13_and_app_lifecycle_20261221/plan.md`
- `./backend/src/phonefarm/domain/scenario.py`
- `./backend/src/phonefarm/motorics/synthesizer.py`
- `./backend/src/phonefarm/engine/runner.py`
- `./backend/src/phonefarm/api/app.py`
- `./backend/src/phonefarm/dal/physical/usb_network.py`
- `./device_agent_android/cmd/phonefarm-agent/main.go`
- `./device_agent_android/internal/usbnet/bridge.go`
- `./frontend/src/components/ApkManagerPanel.tsx`
- `./scripts/run_physical.py`
- `./scenarios/physical_pixel_apk_and_russian_notes.yaml`
- `./scenarios/physical_pixel_chrome_automationexercise_login.yaml`
- `./scenarios/physical_pixel_chrome_google_russian_search.yaml`

---

## 1. Закрытые архитектурные задачи Трека 04

### 1.1. Расширение Общего Ядра до `Scenario DSL v1.3` (100% обратная совместимость с `v1.0..v1.2`)
В `./backend/src/phonefarm/domain/scenario.py`, `./backend/src/phonefarm/motorics/synthesizer.py` и `./backend/src/phonefarm/engine/runner.py` реализованы 4 новых универсальных шага:
1. **`ensure_app` (`EnsureAppStep`):** проверяет наличие пакета на устройстве (`command.app.check_installed` / `pm path`); если пакет уже установлен (`reinstall: false`) — шаг завершается за миллисекунды без лишней переустановки; если отсутствует — устанавливает `.apk` из локального каталога `./apps/` с автоматической выдачей runtime-разрешений (`adb install -r -g`), устраняя системные всплывающие окна разрешений.
2. **`stop_app` (`StopAppStep`):** принудительно останавливает приложение (`am force-stop <pkg>`) или полностью сбрасывает его состояние (`clear_data: true` -> `pm clear <pkg>`) для стерильного старта сценария с первого экрана.
3. **`scroll_to_element` (`ScrollToElementStep`):** если целевой селектор уже виден на экране — делает `0` лишних движений; иначе выполняет серию биометрических кривых Безье (`synthesize_swipe`) через `/dev/uinput` с паузами оседания `settle_ms` до появления элемента и при `tap_when_found: true` сразу нажимает на него с задержкой по закону Фиттса.
4. **`human_long_press` (`HumanLongPressStep`):** генерирует траекторию `gesture_kind="long_press"` с точкой контакта по усеченному 2D-Гауссу, реалистичным профилем давления, физиологическим микротремором пальца (`±0.55 px`) на протяжении `duration_ms` и мягким отрывом (`pressure=0.0`).
5. **Точное комбинирование атрибутов и `any_of` в `ElementSelector.matches`:** при одновременном задании прямых ограничений (например, `class_name: "android.widget.EditText"`) и списка `any_of` оба условия работают по строгому `И` (`class_name == EditText AND any(any_of)`), исключая ложные срабатывания на соседние кнопки с похожими подсказками.

### 1.2. Каталог `./apps/` и установка `.apk` из Веб-дашборда в 1 клик
- В `FastAPI` (`./backend/src/phonefarm/api/app.py`, версия ядра `0.5.0`) добавлены:
  - `GET /api/apps` — список `.apk` в `./apps/` с размерами;
  - `POST /api/apps/upload` — загрузка `.apk` из браузера с защитой от выхода за пределы каталога (`resolve_safe_apk_path`) и проверкой ZIP-сигнатуры `PK\x03\x04`;
  - `POST /api/devices/{device_id}/apps/install` и `POST /api/devices/{device_id}/apps/stop`.
- В Веб-дашборд (`./frontend/src/components/ApkManagerPanel.tsx` и `./frontend/src/components/ScenarioEditorPanel.tsx`) добавлены карточка загрузки/установки `.apk` на подключенный смартфон и русскоязычные подписи всех шагов `Scenario DSL v1.3` в Инспекторе сценария.

### 1.3. Нативный ввод кириллицы (`UTF-8`) и спецсимволов паролей без сторонних клавиатур (`0` лишних IME)
- В бортовой статический `linux/arm64` демон `./device_agent_android/cmd/phonefarm-agent/main.go` встроен крошечный системный helper `pf_clip.dex` (`//go:embed pf_clip.dex`, собираемый скриптом `./device_agent_android/scripts/build_pf_clip_dex.py`).
- Обычный ASCII-текст (например, email) вводится посимвольно с биометрическими интервалами, а любой русский `UTF-8` текст и сложные спецсимволы паролей (`!@#$%^&*?%№`) передаются через системный `ClipboardManager` (`UID 2000 shell`) + `KEYCODE_PASTE` (`279`) с выдержкой человеческой паузы набора.
- В системе **не устанавливаются** палевные сторонние клавиатуры (`ADBKeyBoard` и аналоги) — единственной клавиатурой смартфона остается штатная `Gboard`.
- Запуск приложений переведен с `monkey` (не имеющего `#!/system/bin/sh` в `Android 17` при прямом `execve`) на чистый системный резолвер `cmd package resolve-activity --brief <pkg>` -> `am start -n <component>`.

### 1.4. Безопасный интернет по USB-кабелю без включения Wi-Fi (`eth9` `TRANSPORT_ETHERNET`, `0` утечек `BSSID`)
- На хосте (`./backend/src/phonefarm/dal/physical/usb_network.py`, `UsbNetworkRelay`) поднимается локальный мультиплексор `TCP + DNS` на `127.0.0.1:10808` (без `sudo` на рабочем ПК), пробрасываемый в телефон через `adb reverse tcp:10808 tcp:10808`.
- Внутри смартфона под `KernelSU-Next` пакет `./device_agent_android/internal/usbnet/bridge.go` поднимает виртуальную Ethernet-пару `eth9 <-> veth_pf9` (`10.254.200.2/24`, встроенный DHCPv4-сервер, локальный DNS-форвардер `10.254.200.1:53` и прозрачный `iptables nat OUTPUT REDIRECT` на `SO_ORIGINAL_DST`).
- Служба `ConnectivityService` в `Android 17` регистрирует `eth9` как **штатное проводное подключение `Transports: ETHERNET` (`TRUSTED`, `NOT_VPN`, `INTERNET`, `EVER_VALIDATED`)**: работают мобильный `Chrome` и любые приложения, при этом **Wi-Fi и фоновое сканирование `BSSID`/`BLE` полностью выключены**.

---

## 2. Сводка автоматических тестов и статического анализа (`CI=true`)

- **Python Backend (`pytest`):** `60 passed` (`test_scenario_dsl_v13.py`, `test_physical_and_firmware.py`, `test_hybrid_fsm_and_ai_supervisor.py`, `test_operator_incidents_and_hitl.py` и др.).
- **Типизация и линтер (`mypy --strict` + `ruff`):** `0` ошибок в `34` исходных модулях ядра.
- **Go Бортовой демон (`go test ./...` + кросс-компиляция `GOOS=linux GOARCH=arm64 CGO_ENABLED=0`):** `4/4` пакетов `ok` (`cmd/phonefarm-agent`, `internal/pfdp`, `internal/uinput`, `internal/usbnet`).
- **Frontend (`vitest` + `tsc --noEmit && vite build`):** `5/5 passed`, production-бандл `./frontend/dist` пересобран без ошибок.

---

## 3. Результаты боевых испытаний на живом `Google Pixel 10a` (`67031JEA321773`)

Аппарат: **`Google Pixel 10a` (`67031JEA321773`, `Stock Android 17 CP3A.261005.005`, `1080×2424`, `KernelSU-Next v3.4.2 + SUSFS v2.3.0 + TrickyStore`, Wi-Fi `DISABLED`, активная сеть `eth9 TRANSPORT_ETHERNET`)**.

| № | Боевой сценарий (`Scenario DSL v1.3`) | Проверенные возможности на реальном `Pixel 10a` | Шаги | Время | Результат |
| :- | :--- | :--- | :---: | :---: | :---: |
| **1** | `./scenarios/physical_pixel_apk_and_russian_notes.yaml` | 1) Живая автоустановка реального `./apps/fossify-notes.apk` (`org.fossify.notes`) с нуля через `ensure_app` + проверка повторного пропуска (`уже установлено`);<br>2) Чистый сброс `stop_app` (`clear_data: true`) и запуск без `monkey`;<br>3) Русский `UTF-8` ввод со спецсимволами: `«Привет, PhoneFarm! Заметка №1 (UTF-8 & тест !@#$%?)»`;<br>4) Долгое биометрическое удержание `human_long_press` (`750 мс`) через `/dev/uinput`;<br>5) Сброс Настроек к началу, поиск прокруткой Безье `scroll_to_element` (`tap_when_found: true`) до `About phone` и проверка `Pixel 10a`. | `10/10` | `33.86 с` | **`COMPLETED`** |
| **2** | `./scenarios/physical_pixel_chrome_automationexercise_login.yaml` | Живой вход в аккаунт на **`https://automationexercise.com/login`** в мобильном `Chrome` через USB-интернет (`eth9`, Wi-Fi выключен): `scroll_to_element` до кнопки `Login`, ввод `phonefarm.verified.20261220@mailinator.com`, ввод пароля со спецсимволом `!` (`PfLive!Pass2026`), скрытие клавиатуры `back`, живое касание `Login` в `(158, 2060)` с реакцией Фиттса `920 мс` через `/dev/uinput` и подтверждение входа (`KArtem` / `Logout`). | `11/11` | `47.73 с` | **`COMPLETED`** |
| **3** | `./scenarios/physical_pixel_chrome_google_russian_search.yaml` | Живой поиск на **`https://www.google.com/?hl=ru`** в мобильном `Chrome` через USB-интернет (`eth9`, Wi-Fi выключен): нативный ввод русского запроса `«Привет PhoneFarm автоматизация смартфонов»`, отправка `enter`, загрузка реальной поисковой выдачи Google (`«Привет PhoneFarm автоматизация смартфонов - Поиск в Google»`) **без единой капчи** и плавная прокрутка результатов кривой Безье из `38` точек через `/dev/uinput`. | `6/6` | `20.81 с` | **`COMPLETED`** |

### Контрольная проверка стелс-профиля после серии живых сценариев
Повторный прогон `uv run --project backend python firmware/verify_stealth_phone.py --serial 67031JEA321773` после всех трех боевых сценариев и работы `eth9` подтвердил **`10/10 PASS`** (включая `SELinux=Enforcing`, скрытие `su` под `SUSFS`, `ro.boot.verifiedbootstate=green`, выключенный Wi-Fi без утечек `BSSID`, активный `charge_optimization_mode=1` и температуру АКБ `26.5 °C < 42.0 °C`).
