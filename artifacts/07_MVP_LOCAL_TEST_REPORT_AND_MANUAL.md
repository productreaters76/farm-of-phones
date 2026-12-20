# Отчет о локальных испытаниях MVP (Трек 01) и руководство оператора

Дата фиксации: `2026-12-20`
Трек разработки: `mvp_core_dashboard_sim_20261219` (Статус: **ЗАВЕРШЕН НА 100%**)
Связанные документы:
- `./artifacts/06_MVP_ARCHITECTURE_AND_PROTOCOL_SPEC.md`
- `./conductor/tracks/mvp_core_dashboard_sim_20261219/spec.md`
- `./conductor/tracks/mvp_core_dashboard_sim_20261219/plan.md`

---

## 1. Сводка реализованных модулей MVP

1. **Протокол обмена «Сервер ↔ Телефон» (`PFDP/1.0` + `PFVF`):**
   - Реализован в `./backend/src/phonefarm/domain/pfdp.py`.
   - Строго типизированные JSON-конверты (`event.device.hello`, `event.device.heartbeat`, `event.screen.hierarchy`, `command.app.launch`, `command.screen.request_hierarchy`, `command.input.touch_path`, `command.input.type_sequence`, `command.device.reset_state`, `response.ack`).
   - 17-байтный бинарный кодек видеокадров `PFVF` (`JPEG = 0x01`, `H264 = 0x02`, `PNG = 0x03`, `SVG = 0x04`).
2. **Декларативный формат сценариев (`Scenario DSL v1` — Вариант А):**
   - Реализован в `./backend/src/phonefarm/domain/scenario.py`.
   - Поддержка YAML и JSON, шаблонизации переменных `{{variable}}`, сопоставления селекторов по полному и короткому Android `resource-id`, `text`, `text_contains`, `content_desc` и диагностики ошибок на русском языке.
   - Эталонный сценарий: `./scenarios/google_account_registration.yaml` (21 шаг регистрации аккаунта Google).
3. **Математический синтезатор человеческой моторики (`Human Motorics Synthesizer`):**
   - Реализован в `./backend/src/phonefarm/motorics/synthesizer.py`.
   - Точки клика по двумерному усеченному распределению Гаусса внутри безопасной зоны `[15%..85%]` кнопки с микродрейфом пальца и динамикой давления `pressure`.
   - Свайпы по кубическим кривым Безье с колоколообразным профилем скорости `minimum-jerk` (плавный разгон → быстрая середина → мягкое торможение) и естественным микротремором.
   - Когнитивные паузы и время переноса пальца по закону Фиттса + посимвольный набор текста (`38–58 WPM`).
4. **Слой абстракции устройств (`DAL`), Симулятор и мост `ADB`:**
   - `./backend/src/phonefarm/dal/` — `DeviceRegistry`, сетевой `PfdpWebSocketDriver` и боевой драйвер `AdbDeviceDriver` (парсинг `uiautomator dump`, захват `screencap -p` в `PFVF`, инъекция ввода через `su` / `input` для подключения KVM-эмулятора или физического смартфона по USB).
   - `./backend/src/phonefarm/simulator/` — интерактивный Android 15 симулятор (`1080×2400`), подключающийся по реальному WebSocket `/ws/device` и воспроизводящий все экраны регистрации Google (включая выпадающие списки месяца/пола и экран условий использования, где кнопка «Принимаю» открывается только после реального свайпа вверх).
5. **Движок сценариев (`ScenarioRunner`) и Веб-дашборд оператора (`React 19 + TypeScript + Canvas`):**
   - `./backend/src/phonefarm/engine/runner.py` и `./backend/src/phonefarm/api/app.py`.
   - `./frontend/` — интерфейс на русском языке: живой экран `<canvas>`, визуальный слой отрисовки кривых Безье, рамок найденных элементов и точек Гауссова клика, ручной клик/свайп мышью по экрану, загрузка/валидация YAML-сценариев, редактирование переменных, кнопки Старт / Пауза / Продолжить / Стоп / Сброс и живой журнал шагов.

---

## 2. Результаты автоматического тестирования (`CI=true`)

| Контур проверки | Команда | Результат |
| :--- | :--- | :--- |
| **Backend + Протокол + Моторика + ADB + Симулятор + E2E WS/REST** | `CI=true backend/.venv/bin/pytest -c backend/pyproject.toml` | **21 passed (`0.87s`, 0 warnings)** |
| **Frontend (Декодер `PFVF` + Компоненты Дашборда)** | `CI=true npm --prefix frontend test` | **2 passed (`101ms`)** |
| **Строгая типизация TypeScript** | `CI=true npm --prefix frontend run typecheck` | **0 errors** |
| **Сборка production-бандла Дашборда** | `CI=true npm --prefix frontend run build` | **Успешно (`74.16 kB` gzip)** |
| **Двухконтейнерный E2E-стенд в Docker (`phonefarm-core` + `phonefarm-device-sim`)** | `docker compose -p phonefarm up -d --build` + сквозной прогон `google_account_registration` | **PASSED: `21/21` шагов, получено `79` бинарных `PFVF` видеокадров и `18` траекторий моторики, аккаунт `artem.kovalev.phonefarm@gmail.com` создан** |

### Подтверждение обязательной очистки локального Docker после испытаний
Сразу после завершения контейнерной E2E-проверки выполнена полная очистка ресурсов проекта:
- Удалены контейнеры `phonefarm-core`, `phonefarm-device-sim` и сеть `phonefarm_phonefarm_net`.
- Удален локальный образ `phonefarm-runtime:local` и висячие слои; очищен `builder` кэш (`Build Cache: 0B`).
- Проверка `docker ps -a --filter "label=com.phonefarm.managed=true"` и `docker images --filter "label=com.phonefarm.managed=true"` подтвердила **0 оставшихся объектов PhoneFarm** при полной сохранности сторонних контейнеров и томов рабочей машины.

---

## 3. Инструкция по запуску и проверке вручную

### Способ А — Мгновенный локальный запуск одной командой (без Docker, старт за 1 сек)
```bash
./backend/.venv/bin/python scripts/run_local.py
```
После запуска откройте в браузере: **`http://127.0.0.1:8765`**
- Симулятор `Google Pixel 7 (Virtual Android 15)` подключится автоматически.
- Выберите сценарий **«Регистрация аккаунта Google (Android)»**, при желании измените переменные (`Имя`, `Фамилия`, `Желаемый логин Gmail`, `Пароль`) и нажмите **«▶ Запустить сценарий»**.
- На экране смартфона в реальном времени будут отображаться переходы по экранам, подсветка найденных кнопок, точки Гауссова нажатия, посимвольный набор текста и дуга свайпа Безье при прокрутке условий Google.

### Способ Б — Запуск в изолированном Docker Compose
```bash
docker compose -p phonefarm up -d --build
# Открыть http://127.0.0.1:8765

# Обязательная очистка после завершения работы:
docker compose -p phonefarm down -v --rmi local --remove-orphans
docker rmi -f phonefarm-runtime:local
docker builder prune -f
```

### Подключение реального Android-эмулятора (KVM / Waydroid / ReDroid) или купленного смартфона по ADB
1. Убедитесь, что устройство видно в `adb devices` (например, `emulator-5554` или USB-серийник смартфона).
2. В верхней панели Веб-дашборда введите серийник в поле `ADB serial` и нажмите **«+ Подключить ADB»** — драйвер `AdbDeviceDriver` автоматически считает разрешение экрана, версию Android, статус Root и начнет трансляцию экрана в дашборд.
