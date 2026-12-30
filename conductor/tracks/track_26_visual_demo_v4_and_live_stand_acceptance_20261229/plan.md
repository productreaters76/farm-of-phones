# План реализации Track 26: Визуальная демонстрация `v4.0` и живая приёмка `P2 / P3 / v4.0` на `10.10.31.244`

- [x] **Шаг 1 (SDD):** Зафиксировать спецификацию и план `Track 26` после утверждения владельцем объёма и порядка запуска.
- [x] **Шаг 2 (TDD Red):** Написать тесты `backend/tests/test_track26_visual_tour_v4_and_p2_handoff.py` на 10-шаговый маршрут визуальной демонстрации `v4.0`, флаги `--prepare-p2-captcha` / `--explore-target` и строгий запрет любых селекторов CAPTCHA.
- [x] **Шаг 3 (TDD Green & Refactor):**
  - Обновить `frontend/src/App.tsx` (автообновление `refreshPresetsAndMaps()` сразу после хода `sendScenarioChat`).
  - Обновить `backend/src/phonefarm/demo/visual_tour.py` и `scripts/run_ubuntu_visual_demo.py` до `v4.0` (10 шагов + `skip_if_active` + подвод к паузе оператора `P2`).
  - Прогнать `CI=true` проверки (`pytest`, `ruff`, `mypy`, `vitest`, `npm run build`).
- [ ] **Шаг 4 (Боевой стенд `10.10.31.244` + `Google Pixel 10a`):**
  - Синхронизировать обновление на `um1@10.10.31.244`.
  - Запустить живую визуальную авто-демонстрацию `v4.0` на экране Ubuntu (`DISPLAY=:0`) с живым изучением `https://nordelvpn.com`, сборкой линейного сценария, двукратным прогоном `01_blueprint_account_auth` (`skip_if_active`) и подводом `02_blueprint_google_and_captcha_hitl` к `paused_operator` для клика владельца.
- [ ] **Шаг 5 (Фиксация приёмки и Git):** После клика владельца по `reCAPTCHA` и завершения `Verification Success` зафиксировать итоговый отчёт приёмки в `./artifacts/`, обновить `./conductor/tracks.md` и запушить коммит в `origin/main`.
