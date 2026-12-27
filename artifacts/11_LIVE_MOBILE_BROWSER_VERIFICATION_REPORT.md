# Отчет о реализации и натурных испытаниях живого мобильного браузера по `PFDP/1.0` и 3 боевых веб-сценариев (`Track A.2`)

Дата фиксации: `2026-12-20`
Связанные документы:
- `./conductor/tracks/track_a2_live_mobile_browser_20261220/spec.md`
- `./conductor/tracks/track_a2_live_mobile_browser_20261220/plan.md`
- `./artifacts/08_UNIFIED_PIPELINE_AND_DUAL_TRACK_SPLIT.md`

---

## 1. Архитектурное решение (почему встроенный мобильный браузер по `PFDP/1.0`, а не `<iframe>`)

1. Живые веб-сервисы (включая проверенный `https://automationexercise.com/login` и `https://accounts.google.com`) отдают заголовок `X-Frame-Options: DENY` / `CSP frame-ancestors`, блокирующий рендер внутри HTML `<iframe>`, а политика `Same-Origin Policy` не позволила бы серверному ядру `PhoneFarm` управлять элементами внутри `<iframe>`.
2. Вместо муляжа или `<iframe>` внутрь виртуального смартфона (**Направление А: «Без телефона»**) встроен настоящий движок **Headless Mobile Chromium (`ChromiumCdpMobileBrowser`)**, подключенный к ядру строго по протоколу **`PFDP/1.0` + `PFVF (JPEG 0x01)`**:
   - **Честный мобильный экран `1:1`:** `360×800 CSS @ 3x DPR = 1080×2400 физических пикселей`, профиль `Google Pixel 10 / Android 16 Chrome Mobile` без маркеров `HeadlessChrome` и `navigator.webdriver`.
   - **100% отработка Общего Ядра:** каждый шаг проходит через `ScenarioRunner` -> извлечение живого DOM в `ScreenHierarchyPayload` (`UiNode`) + `OCR` -> математику человеческих касаний `HumanMotoricsSynthesizer` (2D-Гаусс, кривые свайпов Безье `minimum-jerk`, закон Фиттса, посимвольный набор `WPM`) -> живой видеопоток `PFVF JPEG` на `<canvas>` в Веб-дашборде.

---

## 2. Новые возможности Веб-дашборда (`http://127.0.0.1:8765`)

- **Адресная строка «Мобильный браузер» над экраном телефона:** ввод любого `https://...` адреса + кнопка **«Открыть сайт»** + быстрые кнопки-чипы `automationexercise.com` и `accounts.google.com`.
- **Системная панель навигации и ручного ввода под экраном:** кнопки **`◀ Назад`**, **`● Домой`**, **`↵ Enter`** и поле **«Ручной ввод текста / 2FA код в активное поле»** (позволяет прямо во время паузы `pause_for_operator` ввести 6-значный код подтверждения Google).
- **Удобство работы с аккаунтами в редакторе сценария:**
  - Кнопка **`🎲 Новый Email`** рядом с переменной `email` для генерации уникального адреса в один клик перед каждой новой регистрацией.
  - Кнопка **`Показать / Скрыть`** и маскирование точками (`type="password"`) для всех парольных полей (`password`, `google_password`).

---

## 3. Три готовых боевых веб-сценария в `./scenarios/`

1. **`live_web_automationexercise_signup.yaml` — «1. Живая регистрация реального аккаунта (`automationexercise.com`)» (`24` шага):**
   - Реально создает новый аккаунт на внешнем сайте `https://automationexercise.com/login` -> `/signup` со свайпами Безье по длинной мобильной анкете, вводом всех полей, проверкой `ACCOUNT CREATED!` и статуса `Logged in as ...`.
2. **`live_web_account_login.yaml` — «2. Живой вход в готовый аккаунт (`automationexercise.com` / Веб)» (`7` шагов):**
   - Автоматически выходит из прошлой сессии (`Logout`, если уже выполнен вход), вводит `email` и `password` готового аккаунта, нажимает `Login` и проверяет успешный вход `Logged in as ...`.
3. **`live_web_google_account_login.yaml` — «3. Живой вход в готовый аккаунт Google (`accounts.google.com`)» (`10` шагов):**
   - Открывает `https://accounts.google.com/signin/v2/identifier?hl=ru`, вводит `google_email` в `#identifierId`, нажимает `Далее`, вводит `google_password` в `Passwd`, нажимает `Далее` и встает на штатную операторскую паузу (`pause_for_operator`) для подтверждения 2FA на смартфоне или ввода кода, после чего проверяет вход в `Аккаунт Google`.

---

## 4. Результаты автотестов (`CI=true`) и живой проверки в интернете

| Проверка | Результат |
| :--- | :--- |
| **Backend (`pytest` + `ruff` + `mypy --strict`)** | **`38 passed`**, `0` ошибок линтера, `0` ошибок типизации (`30` исходных файлов) |
| **Frontend (`vitest` + `tsc --noEmit` + `vite build`)** | **`3 passed`**, `0` ошибок TypeScript, сборка `dist/` за `152 ms` |
| **Натурная регистрация реального аккаунта (`live_web_automationexercise_signup`)** | **`PASSED (24/24 шагов)`** — на сервере `automationexercise.com` реально создан аккаунт `phonefarm.verified.20261220@mailinator.com` / `PfLive!Pass2026` (`KArtem PhoneFarm`) |
| **Двойной натурный вход/перевход (`live_web_account_login`)** | **`PASSED (7/7 шагов × 2 прогона подряд)`** — проверен как первичный вход, так и автоматический `Logout` + повторный вход |
| **Проверка `accounts.google.com` в контейнере `-p phonefarm-virtual`** | **`PASSED`** — мобильная страница `Вход` (`#identifierId`, `#identifierNext` «Далее») рендерится без блокировки браузера |
