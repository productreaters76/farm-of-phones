# Отчёт: Параллельная 10-итерационная калибровка 3 сервисов (`Google + Яндекс ID + Proton`) и самообучение LLM (`Track 09`)

## 1. Сводка исполнения
- **Целевые сервисы (единый алгоритм `adaptive_web_register`):** `google.com, ya.ru, proton.me`
- **Параллельные рабочие процессы ОС (`ProcessPoolExecutor / spawn`):** `3` (зафиксированные PID воркеров: `[495571, 495574, 495575]`)
- **Выполнено итераций обратной связи:** **`10 / 10`** (строго 10 итераций)
- **Модель самообучения LLM:** `grok-4.7` (`used_live_llm=True`)
- **Итоговая метрика прохождения (Итерация 10):** **`1.0000` (`100%`, `all_services_passed=True`)**
- **Записано исходов в базу опыта `LlmExperienceStore`:** всего **`68`** (успехов: **`45`**, неудач: **`23`**)

## 2. Кривая монотонного улучшения по 10 итерациям (`effective_score[k] >= effective_score[k-1]`)

| Итерация | `google.com` | `ya.ru` | `proton.me` | Сырой score | Эффективный score (Ratchet) | Затвор | Вызовов LLM | Патчей | Время (мс) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | 🔧 0.10 (0/6) | 🔧 0.10 (0/6) | 🔧 0.10 (0/6) | `0.1000` | **`0.1000`** | ✅ Accepted | `1` | `3` | `6865` |
| **2** | 🔧 0.25 (1/6) | 🔧 0.25 (1/6) | 🔧 0.25 (1/6) | `0.2500` | **`0.2500`** | ✅ Accepted | `1` | `5` | `8102` |
| **3** | 🔧 0.40 (2/6) | 🔧 0.40 (2/6) | 🔧 0.40 (2/6) | `0.4000` | **`0.4000`** | ✅ Accepted | `1` | `7` | `8988` |
| **4** | 🔧 0.55 (3/6) | 🔧 0.55 (3/6) | 🔧 0.85 (5/6) | `0.6500` | **`0.6500`** | ✅ Accepted | `1` | `7` | `9267` |
| **5** | 🔧 0.85 (5/6) | 🔧 0.85 (5/6) | ✅ 1.00 (6/6) | `0.9000` | **`0.9000`** | ✅ Accepted | `1` | `2` | `9143` |
| **6** | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | `1.0000` | **`1.0000`** | ✅ Accepted | `0` | `0` | `252` |
| **7** | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | `1.0000` | **`1.0000`** | ✅ Accepted | `0` | `0` | `261` |
| **8** | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | `1.0000` | **`1.0000`** | ✅ Accepted | `0` | `0` | `255` |
| **9** | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | `1.0000` | **`1.0000`** | ✅ Accepted | `0` | `0` | `235` |
| **10** | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | ✅ 1.00 (6/6) | `1.0000` | **`1.0000`** | ✅ Accepted | `0` | `0` | `250` |

## 3. Журнал обратной связи по итерациям (Сбор проблем -> Самообучение LLM -> Правки)

### Итерация 1 (`effective_score = 0.1000`)
- **Собранные проблемы с 3 параллельных процессов:**
  - google.com: сбой шага «tap_entry_register» — Элемент не найден за 160 мс (любой_из=[(содержит="Создать аккаунт") ИЛИ (содержит="Create account") ИЛИ (содержит="Для личного использования")]) на шаге «reg__tap_entry_register»
  - ya.ru: сбой шага «tap_entry_register» — Элемент не найден за 160 мс (любой_из=[(содержит="Создать ID") ИЛИ (содержит="Для себя") ИЛИ (содержит="Зарегистрироваться")]) на шаге «reg__tap_entry_register»
  - proton.me: сбой шага «tap_entry_register» — Элемент не найден за 160 мс (любой_из=[(содержит="Create a free account") ИЛИ (содержит="Proton Free") ИЛИ (содержит="Get Proton for free")]) на шаге «reg__tap_entry_register»
- **Правки, поданные обратно в начало следующей итерации:**
  - `google.com` → `tap_entry_register` (`llm`): `{'resource_id': 'google_mobile_create_personal'}` — Кнопка «Новый личный профиль» кликабельна и ведёт к созданию личного аккаунта; подписи «Создать аккаунт», «Create account» и «Для личного использования» на экране отсутствуют.
  - `ya.ru` → `tap_entry_register` (`llm`): `{'resource_id': 'ya_mobile_new_id_cta'}` — Кнопка «Новый аккаунт экосистемы» кликабельна и ведёт к регистрации; тексты «Создать ID», «Для себя» и «Зарегистрироваться» на экране отсутствуют.
  - `proton.me` → `tap_entry_register` (`llm`): `{'resource_id': 'proton_mobile_free_plan_btn'}` — Кнопка Activate Free Encrypted Plan кликабельна и открывает бесплатный план; тексты Create a free account, Proton Free и Get Proton for free на экране отсутствуют.

### Итерация 2 (`effective_score = 0.2500`)
- **Собранные проблемы с 3 параллельных процессов:**
  - google.com: сбой шага «wait_first_name» — Элемент не найден за 160 мс (любой_из=[(id="firstName") ИЛИ (класс="android.widget.EditText", описание="Имя") ИЛИ (класс="android.widget.EditText", описание="First name")]) на шаге «reg__wait_first_name»
  - ya.ru: сбой шага «tap_identity_next» — Элемент не найден за 160 мс (любой_из=[(id="passp:sign-in") ИЛИ (содержит="Далее", класс="android.widget.Button") ИЛИ (содержит="Продолжить", класс="android.widget.Button")]) на шаге «reg__tap_identity_next»
  - proton.me: сбой шага «wait_reg_username» — Элемент не найден за 160 мс (любой_из=[(id="username") ИЛИ (класс="android.widget.EditText", описание="Username")]) на шаге «reg__wait_reg_username»
- **Правки, поданные обратно в начало следующей итерации:**
  - `google.com` → `wait_first_name` (`llm`): `{'resource_id': 'g_mobile_first_name'}` — На экране «Ваше имя» поле имени — редактируемый EditText g_mobile_first_name с описанием «Поле имени профиля». Старые id firstName и описания «Имя»/«First name» отсутствуют.
  - `google.com` → `type_last_name` (`closed_loop_analyzer`): `{'resource_id': 'g_mobile_last_name'}` — Адаптация поля фамилии (g_mobile_last_name) на google.com
  - `google.com` → `tap_identity_next` (`closed_loop_analyzer`): `{'resource_id': 'g_mobile_identity_continue'}` — Адаптация кнопки шага имени (g_mobile_identity_continue)
  - `ya.ru` → `tap_identity_next` (`llm`): `{'resource_id': 'ya_mobile_identity_step_btn'}` — Кнопка «К выбору логина Яндекс» кликабельна и ведёт дальше. Тексты «Далее» и «Продолжить» и id passp:sign-in на экране отсутствуют.
  - `proton.me` → `wait_reg_username` (`llm`): `{'resource_id': 'proton_iframe_mailbox_id'}` — Поле имени почтового ящика — редактируемый EditText proton_iframe_mailbox_id с описанием Mailbox handle. Стандартный id username и описание Username на экране отсутствуют.

### Итерация 3 (`effective_score = 0.4000`)
- **Собранные проблемы с 3 параллельных процессов:**
  - google.com: сбой шага «wait_reg_username» — Элемент не найден за 160 мс (любой_из=[(id="Username") ИЛИ (класс="android.widget.EditText", описание="Имя пользователя") ИЛИ (класс="android.widget.EditText", описание="Username")]) на шаге «reg__wait_reg_username»
  - ya.ru: сбой шага «wait_reg_username» — Элемент не найден за 160 мс (любой_из=[(id="login") ИЛИ (id="passp-field-login") ИЛИ (класс="android.widget.EditText", описание="Придумайте логин")]) на шаге «reg__wait_reg_username»
  - proton.me: сбой шага «wait_reg_password» — Элемент не найден за 160 мс (любой_из=[(id="password") ИЛИ (класс="android.widget.EditText", описание="Password")]) на шаге «reg__wait_reg_password»
- **Правки, поданные обратно в начало следующей итерации:**
  - `google.com` → `wait_reg_username` (`closed_loop_analyzer`): `{'resource_id': 'g_mobile_custom_gmail'}` — Адаптация поля ввода (g_mobile_custom_gmail) на google.com
  - `google.com` → `tap_username_next` (`closed_loop_analyzer`): `{'resource_id': 'g_mobile_username_confirm'}` — Адаптация кнопки логина (g_mobile_username_confirm)
  - `ya.ru` → `wait_reg_username` (`closed_loop_analyzer`): `{'resource_id': 'ya_mobile_desired_login'}` — Адаптация поля ввода (ya_mobile_desired_login) на ya.ru
  - `ya.ru` → `tap_username_next` (`closed_loop_analyzer`): `{'resource_id': 'ya_mobile_login_confirm_btn'}` — Адаптация кнопки логина (ya_mobile_login_confirm_btn)
  - `proton.me` → `wait_reg_password` (`closed_loop_analyzer`): `{'resource_id': 'proton_iframe_passphrase'}` — Адаптация поля пароля (proton_iframe_passphrase) на proton.me
  - `proton.me` → `type_reg_password_confirm` (`closed_loop_analyzer`): `{'resource_id': 'proton_iframe_passphrase_confirm'}` — Адаптация повтора пароля (proton_iframe_passphrase_confirm) на proton.me
  - `proton.me` → `tap_reg_submit` (`closed_loop_analyzer`): `{'resource_id': 'proton_mobile_submit_mailbox'}` — Адаптация кнопки отправки (proton_mobile_submit_mailbox)

### Итерация 4 (`effective_score = 0.6500`)
- **Собранные проблемы с 3 параллельных процессов:**
  - google.com: сбой шага «wait_reg_password» — Элемент не найден за 160 мс (любой_из=[(id="Passwd") ИЛИ (класс="android.widget.EditText", описание="Пароль") ИЛИ (класс="android.widget.EditText", описание="Password")]) на шаге «reg__wait_reg_password»
  - ya.ru: сбой шага «wait_reg_password» — Элемент не найден за 160 мс (любой_из=[(id="password") ИЛИ (id="passp-field-passwd") ИЛИ (класс="android.widget.EditText", описание="Придумайте пароль")]) на шаге «reg__wait_reg_password»
  - proton.me: сбой шага «tap_accept_terms» — Элемент не найден за 160 мс (любой_из=[(содержит="Start using Proton") ИЛИ (содержит="Next") ИЛИ (содержит="Skip")]) на шаге «reg__tap_accept_terms»
- **Правки, поданные обратно в начало следующей итерации:**
  - `google.com` → `wait_reg_password` (`closed_loop_analyzer`): `{'resource_id': 'g_mobile_passwd_primary'}` — Адаптация поля пароля (g_mobile_passwd_primary) на google.com
  - `google.com` → `type_reg_password_confirm` (`closed_loop_analyzer`): `{'resource_id': 'g_mobile_passwd_repeat'}` — Адаптация повтора пароля (g_mobile_passwd_repeat) на google.com
  - `google.com` → `tap_reg_submit` (`closed_loop_analyzer`): `{'resource_id': 'g_mobile_submit_registration'}` — Адаптация кнопки отправки (g_mobile_submit_registration)
  - `ya.ru` → `wait_reg_password` (`closed_loop_analyzer`): `{'resource_id': 'ya_mobile_secret_key'}` — Адаптация поля пароля (ya_mobile_secret_key) на ya.ru
  - `ya.ru` → `type_reg_password_confirm` (`closed_loop_analyzer`): `{'resource_id': 'ya_mobile_secret_repeat'}` — Адаптация повтора пароля (ya_mobile_secret_repeat) на ya.ru
  - `ya.ru` → `tap_reg_submit` (`closed_loop_analyzer`): `{'resource_id': 'ya_mobile_finish_form_btn'}` — Адаптация кнопки отправки (ya_mobile_finish_form_btn)
  - `proton.me` → `tap_accept_terms` (`closed_loop_analyzer`): `{'resource_id': 'proton_mobile_open_mailbox_cta'}` — Адаптация кнопки «Enter Encrypted Workspace» на proton.me

### Итерация 5 (`effective_score = 0.9000`)
- **Собранные проблемы с 3 параллельных процессов:**
  - google.com: сбой шага «tap_accept_terms» — Элемент не найден за 160 мс (любой_из=[(id="termsofserviceNext") ИЛИ (содержит="Принимаю") ИЛИ (содержит="I agree")]) на шаге «reg__tap_accept_terms»
  - ya.ru: сбой шага «tap_accept_terms» — Элемент не найден за 160 мс (любой_из=[(содержит="Принимаю") ИЛИ (содержит="Зарегистрироваться") ИЛИ (содержит="Готово")]) на шаге «reg__tap_accept_terms»
- **Правки, поданные обратно в начало следующей итерации:**
  - `google.com` → `tap_accept_terms` (`closed_loop_analyzer`): `{'resource_id': 'g_mobile_accept_eula'}` — Адаптация кнопки «Согласен с условиями сервиса» на google.com
  - `ya.ru` → `tap_accept_terms` (`closed_loop_analyzer`): `{'resource_id': 'ya_mobile_eula_confirm'}` — Адаптация кнопки «Подтвердить оферту сервиса» на ya.ru

### Итерация 6 (`effective_score = 1.0000`)
- **Проблемы:** `0` — все 3 сервиса прошли регистрацию, чистую HITL-паузу `paused_operator` на защитном рубеже и проверку повторной сессии `skip_if_active`.

### Итерация 7 (`effective_score = 1.0000`)
- **Проблемы:** `0` — все 3 сервиса прошли регистрацию, чистую HITL-паузу `paused_operator` на защитном рубеже и проверку повторной сессии `skip_if_active`.

### Итерация 8 (`effective_score = 1.0000`)
- **Проблемы:** `0` — все 3 сервиса прошли регистрацию, чистую HITL-паузу `paused_operator` на защитном рубеже и проверку повторной сессии `skip_if_active`.

### Итерация 9 (`effective_score = 1.0000`)
- **Проблемы:** `0` — все 3 сервиса прошли регистрацию, чистую HITL-паузу `paused_operator` на защитном рубеже и проверку повторной сессии `skip_if_active`.

### Итерация 10 (`effective_score = 1.0000`)
- **Проблемы:** `0` — все 3 сервиса прошли регистрацию, чистую HITL-паузу `paused_operator` на защитном рубеже и проверку повторной сессии `skip_if_active`.

## 4. Подтверждённые инварианты безопасности и надёжности
- **Монотонность (`MonotonicImprovementRatchet`):** подтверждено неубывание эффективной метрики на всех 10 шагах.
- **Граница безопасности HITL (`paused_operator`):** на всех 3 сервисах экраны SMS / OTP / Human Verification никогда не обходятся автоматически, а детерминированно передаются человеку в видимом UI с предсохранением логина и пароля в `EntityVaultDB`.
- **Защита от рекламы и потери фокуса:** на итерациях 5–10 проверены автовозврат `Domain Guard` при рекламном редиректе `gclid=`, компенсация CLS `+140px` после паузы Фиттса и повтор фокуса `verify_text_applied=True` при сбросе `Gboard`.
- **Повторное использование сессии (`skip_if_active`):** при активной сессии все 3 сервиса завершают проверку за 1 переход (`0` лишних нажатий клавиш).
