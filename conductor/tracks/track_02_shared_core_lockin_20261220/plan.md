# Пошаговый TDD-план Трека 02 (Общее Ядро): `track_02_shared_core_lockin_20261220`

Связанная спецификация: `./spec.md`
Статус: **ЗАВЕРШЕН НА 100% (`2026-12-20`)**

---

## Фаза 1: Мультисерверная переносимость (`.env` + токен-авторизация + `preflight_host_check.py`) и `DAL v1.1`
- [x] **1.1 (Red):** Написаны unit-тесты на `.env`-настройки `CoreSettings`, токен-авторизацию `PHONEFARM_AGENT_TOKEN` на `/ws/device`, анализатор возможностей нового сервера `preflight_host_check.py` и поля `Scenario DSL v1.1` (`optional: true`, `any_of`, `ocr_text` / `ocr_contains`, `press_key`).
- [x] **1.2 (Green):** Реализованы `phonefarm/config.py` + `.env.example`, `./scripts/preflight_host_check.py`, плагинный интерфейс `DeviceProvider` в `dal/base.py` и расширение `Scenario DSL v1.1` в `domain/scenario.py`.
- [x] **1.3 (Verify):** Пройдены автотесты с `100%` обратной совместимостью со сценарием `google_account_registration.yaml`.

## Фаза 2: Единый модуль компьютерного зрения `vision/` (OCR-фолбэк для WebView/Canvas)
- [x] **2.1 (Red):** Написаны тесты модуля `phonefarm/vision/ocr.py` на распознавание текста и прямоугольников `UiBounds` на кадрах `PFVF`.
- [x] **2.2 (Green):** Реализованы протокол `OcrEngine`, `LocalPfvfOcrEngine` и интеграция в `ScenarioRunner` + эндпоинт `/api/devices/{id}/inspect`.
- [x] **2.3 (Verify):** Пройден сквозной тест сценария с закрытым `WebView` деревом и кликом по 2D Гауссу в найденную через OCR кнопку.

## Фаза 3: `WebCodecs H.264` и Инспектор/Рекордер шагов в Веб-дашборде
- [x] **3.1 (Red):** Написаны фронтенд-тесты (`Vitest`) на декодирование `PFVF H264 (0x02)` ключевых кадров Annex-B и генерацию YAML-шага в режиме «Инспектор экрана».
- [x] **3.2 (Green):** Добавлены `VideoDecoder (WebCodecs)` для `H.264` кадров и режим «Инспектор шагов (UI + OCR) / + Вставить шаг в YAML» в `./frontend/src/`.
- [x] **3.3 (Verify):** Пройдены `CI=true npm --prefix frontend test`, `typecheck` и `build`.
