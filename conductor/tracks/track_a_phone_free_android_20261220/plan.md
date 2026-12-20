# Пошаговый TDD-план Направления А («Без телефона»): `track_a_phone_free_android_20261220`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (`2026-12-20`)**

---

## Фаза 1: Автодетектор возможностей сервера, модели профиля и `VirtualDeviceManager` (TDD)
- [x] **1.1 (Red):** Написаны unit-тесты в `backend/tests/virtual/test_virtual_manager_and_driver.py` на автоопределение возможностей любого Linux-сервера (`/dev/kvm`, `/dev/dri`, `binderfs`), пресеты `VirtualProfile` (`Google Pixel 10` и `Pixel 7`), жизненный цикл инстанса и команды очистки Docker.
- [x] **1.2 (Green):** Реализованы `HostVirtualizationProbe`, `VirtualProfile`, `VirtualRuntimeExecutor` и `VirtualDeviceManager` в изолированном пакете `backend/src/phonefarm/dal/virtual/`.
- [x] **1.3 (Verify):** Пройден `CI=true pytest backend/tests/virtual` — пересечений с пакетами физического телефона `0`.

## Фаза 2: Драйвер `VirtualAndroidDriver` и плавная доставка биометрической моторики
- [x] **2.1 (Red):** Написаны тесты на пакетную трансляцию многоточечной траектории Безье (`motionevent DOWN/MOVE/UP`), посимвольного набора текста и потока кадров `PFVF`.
- [x] **2.2 (Green):** Реализован `VirtualAndroidDriver` в `backend/src/phonefarm/dal/virtual/driver.py`.
- [x] **2.3 (Verify):** Проверены тайминги и зеленый прогон `CI=true`.

## Фаза 3: Переносимый контейнерный образ и стенд (`runtimes/phone_free/`)
- [x] **3.1:** Подготовлены `./runtimes/phone_free/` (`Dockerfile`, `entrypoint.sh` с copy-on-write `qcow2` оверлеями, `README.md`) и `./docker-compose.phone-free.yml`.
- [x] **3.2:** Подключен плагинный интерфейс `DeviceProvider` (`provider_kind="virtual"`) в `DeviceRegistry`.

## Фаза 4: Натурные E2E-испытания в Docker и полная очистка Docker
- [x] **4.1:** Выполнен контейнерный E2E-прогон `-p phonefarm-virtual` с проверкой `PHONEFARM_AGENT_TOKEN`, OCR-инспектора и прохождением `21/21` шагов сценария регистрации Google.
- [x] **4.2:** Отчет зафиксирован в `./artifacts/10_DUAL_TRACK_VERIFICATION_REPORT.md`.
- [x] **4.3:** Выполнена полная очистка контейнеров, локальных образов, томов и build-кэша (`0` оставшихся объектов `com.phonefarm.managed=true`, `Build Cache: 0B`).
