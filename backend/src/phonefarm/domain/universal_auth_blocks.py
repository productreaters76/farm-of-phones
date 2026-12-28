"""CMS-Agnostic Universal Web Registration & Login Block Compiler (`universal_web_auth`).

Implements the invariant that ALL web login and registration forms share the same anatomy:
1. Open site -> check active session (`skip_if_active`).
2. Discover form fields directly on screen, follow direct entry CTA (`Sign up / Войти`), OR
   open hidden mobile navigation drawer / burger menu (`☰` / `Open navigation`) first!
3. Fill available fields (single-screen, passwordless, ID-less `<label>` + `<input>`, or wizard)
   using credentials pre-saved & bound via PostgreSQL `EntityVaultDB` (zero plaintext passwords).
4. Submit -> let the system autonomously decide post-submit reaction (`ai_branch` + UI fallback):
   - Session active / confirmation email sent -> complete;
   - Terms/onboarding consent step -> accept & verify;
   - Already registered -> automatically switch into login sub-flow using PostgreSQL credentials;
   - CAPTCHA / SMS / OTP human gate -> clean `pause_for_operator` (`HITL`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from phonefarm.domain.action_presets import BURGER_MENU_SELECTORS
from phonefarm.domain.entity_vault import (
    DomainProfileSpec,
    EntityVaultDB,
    _generic_domain_profile,
    generate_strong_onboarding_password,
    normalize_service_domain,
)
from phonefarm.domain.onboarding_blocks import OverrideApplier, _paired_selectors

_BLOCK_EXIT = "__block_exit__"

_UNIVERSAL_SESSION_ACTIVE_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "Выйти"},
    {"text_contains": "Logout"},
    {"text_contains": "Log out"},
    {"text_contains": "Sign out"},
    {"text_contains": "Logged in as"},
    {"text_contains": "Account Dashboard"},
    {"text_contains": "Личный кабинет"},
    {"text_contains": "Мой профиль"},
    {"text_contains": "Мой аккаунт"},
    {"text_contains": "Добро пожаловать"},
    {"text_contains": "Inbox"},
    {"text_contains": "Входящие"},
    {"resource_id": "wp-admin-bar-my-account"},
]

_UNIVERSAL_POST_SUBMIT_SUCCESS_SELECTORS: list[dict[str, Any]] = [
    *_UNIVERSAL_SESSION_ACTIVE_SELECTORS,
    {"text_contains": "аккаунт создан"},
    {"text_contains": "Account created"},
    {"text_contains": "Registration complete"},
    {"text_contains": "Подтверждение регистрации"},
    {"text_contains": "Проверьте почту"},
    {"text_contains": "письмо отправлено"},
    {"text_contains": "Check your email"},
    {"text_contains": "Please check your email"},
    {"text_contains": "Welcome"},
]

_UNIVERSAL_ENTRY_REGISTER_SELECTORS: list[dict[str, Any]] = [
    {"text": "Регистрация"},
    {"text": "Зарегистрироваться"},
    {"text": "Register"},
    {"text": "Sign up"},
    {"text": "Sign Up"},
    {"text": "Create account"},
    {"text": "Create Account"},
    {"text_contains": "Создать аккаунт"},
    {"text_contains": "Создать профиль"},
    {"text_contains": "Зарегистрироваться"},
    {"text_contains": "Create account"},
    {"text_contains": "Sign up"},
    {"text_contains": "Join"},
]

_UNIVERSAL_ENTRY_LOGIN_SELECTORS: list[dict[str, Any]] = [
    {"text": "Войти"},
    {"text": "Вход"},
    {"text": "Sign in"},
    {"text": "Sign In"},
    {"text": "Log in"},
    {"text": "Login"},
    {"text_contains": "Войти"},
    {"text_contains": "Sign in"},
    {"text_contains": "Log in"},
]

_UNIVERSAL_EMAIL_INPUT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "email"},
    {"resource_id": "user_email"},
    {"resource_id": "reg_email"},
    {"resource_id": "signup_email"},
    {"resource_id": "login-email"},
    {"class_name": "android.widget.EditText", "content_desc": "E-mail"},
    {"class_name": "android.widget.EditText", "content_desc": "Email"},
    {"class_name": "android.widget.EditText", "content_desc": "почт"},
    {"class_name": "android.widget.EditText", "text_contains": "Email"},
    {"class_name": "android.widget.EditText", "text_contains": "E-mail"},
    {"class_name": "android.widget.EditText", "text_contains": "you@"},
    {"class_name": "android.widget.EditText", "text_contains": "почт"},
]

_UNIVERSAL_USERNAME_INPUT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "username"},
    {"resource_id": "user_login"},
    {"resource_id": "reg_username"},
    {"resource_id": "signup_username"},
    {"resource_id": "login"},
    {"class_name": "android.widget.EditText", "content_desc": "Имя пользователя"},
    {"class_name": "android.widget.EditText", "content_desc": "Логин"},
    {"class_name": "android.widget.EditText", "content_desc": "Username"},
    {"class_name": "android.widget.EditText", "content_desc": "Ник"},
]

_UNIVERSAL_LOGIN_IDENTIFIER_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "login-email"},
    {"resource_id": "identifierId"},
    {"resource_id": "passp-field-login"},
    *_UNIVERSAL_EMAIL_INPUT_SELECTORS,
    *_UNIVERSAL_USERNAME_INPUT_SELECTORS,
    {"class_name": "android.widget.EditText"},
]

_UNIVERSAL_NAME_INPUT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "name"},
    {"resource_id": "full_name"},
    {"resource_id": "display_name"},
    {"resource_id": "firstName"},
    {"resource_id": "first_name"},
    {"class_name": "android.widget.EditText", "content_desc": "Ваше имя"},
    {"class_name": "android.widget.EditText", "content_desc": "Display Name"},
    {"class_name": "android.widget.EditText", "content_desc": "Full name"},
    {"class_name": "android.widget.EditText", "content_desc": "First name"},
]

_UNIVERSAL_PASSWORD_INPUT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "password"},
    {"resource_id": "login-password"},
    {"resource_id": "reg_password"},
    {"resource_id": "signup_password"},
    {"resource_id": "user_pass"},
    {"resource_id": "Passwd"},
    {"resource_id": "passp-field-passwd"},
    {"class_name": "android.widget.EditText", "content_desc": "парол"},
    {"class_name": "android.widget.EditText", "content_desc": "Пароль"},
    {"class_name": "android.widget.EditText", "content_desc": "Password"},
    {"class_name": "android.widget.EditText", "text_contains": "Пароль"},
    {"class_name": "android.widget.EditText", "text_contains": "Password"},
]

_UNIVERSAL_PASSWORD_CONFIRM_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "password_confirm"},
    {"resource_id": "password-confirmation"},
    {"resource_id": "password_confirmation"},
    {"resource_id": "confirm_password"},
    {"resource_id": "repeat-password"},
    {"resource_id": "PasswdAgain"},
    {"class_name": "android.widget.EditText", "content_desc": "Повторите"},
    {"class_name": "android.widget.EditText", "content_desc": "Подтвердите пароль"},
    {"class_name": "android.widget.EditText", "content_desc": "Confirm password"},
    {"class_name": "android.widget.EditText", "content_desc": "Repeat password"},
]

_UNIVERSAL_CONSENT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "terms"},
    {"resource_id": "accept_terms"},
    {"resource_id": "privacy_policy_checkbox"},
    {"resource_id": "gdpr_consent"},
    {"class_name": "android.widget.CheckBox", "text_contains": "согласен"},
    {"class_name": "android.widget.CheckBox", "text_contains": "принимаю"},
    {"class_name": "android.widget.CheckBox", "text_contains": "политик"},
    {"class_name": "android.widget.CheckBox", "text_contains": "I agree"},
    {"class_name": "android.widget.CheckBox", "text_contains": "terms"},
    {"class_name": "android.widget.CheckBox", "text_contains": "privacy"},
]

_UNIVERSAL_NEXT_STEP_SELECTORS: list[dict[str, Any]] = [
    {"class_name": "android.widget.Button", "text": "Далее"},
    {"class_name": "android.widget.Button", "text": "Продолжить"},
    {"class_name": "android.widget.Button", "text": "Next"},
    {"class_name": "android.widget.Button", "text": "Continue"},
    {"class_name": "android.widget.Button", "text_contains": "Далее"},
    {"class_name": "android.widget.Button", "text_contains": "Продолжить"},
    {"class_name": "android.widget.Button", "text_contains": "Next"},
    {"class_name": "android.widget.Button", "text_contains": "Continue"},
]

_UNIVERSAL_REGISTER_SUBMIT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "wp-submit"},
    {"resource_id": "register-submit"},
    {"resource_id": "signup-submit"},
    {"class_name": "android.widget.Button", "text_contains": "Зарегистрироваться"},
    {"class_name": "android.widget.Button", "text_contains": "Регистрация"},
    {"class_name": "android.widget.Button", "text_contains": "Создать"},
    {"class_name": "android.widget.Button", "text_contains": "Create"},
    {"class_name": "android.widget.Button", "text_contains": "Sign up"},
    {"class_name": "android.widget.Button", "text_contains": "Sign Up"},
    {"class_name": "android.widget.Button", "text_contains": "Register"},
    {"class_name": "android.widget.Button", "text_contains": "Отправить"},
    {"class_name": "android.widget.Button", "text_contains": "Submit"},
    *_UNIVERSAL_NEXT_STEP_SELECTORS,
]

_UNIVERSAL_LOGIN_SUBMIT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "login-submit"},
    {"resource_id": "wp-submit"},
    {"class_name": "android.widget.Button", "text_contains": "Войти"},
    {"class_name": "android.widget.Button", "text_contains": "Вход"},
    {"class_name": "android.widget.Button", "text_contains": "Sign in"},
    {"class_name": "android.widget.Button", "text_contains": "Log in"},
    {"class_name": "android.widget.Button", "text_contains": "Login"},
    {"class_name": "android.widget.Button", "text_contains": "Submit"},
    *_UNIVERSAL_NEXT_STEP_SELECTORS,
]

_ALREADY_REGISTERED_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "уже зарегистрирован"},
    {"text_contains": "уже используется"},
    {"text_contains": "уже существует"},
    {"text_contains": "Already registered"},
    {"text_contains": "already exists"},
    {"text_contains": "already in use"},
    {"text_contains": "Sign in instead"},
]

_POST_TERMS_ACCEPT_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "Принимаю"},
    {"text_contains": "Принять"},
    {"text_contains": "I agree"},
    {"text_contains": "Accept"},
    {"text_contains": "Завершить"},
]

_HUMAN_SECURITY_GATE_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "Verify you are human"},
    {"text_contains": "Подтвердите, что вы человек"},
    {"text_contains": "Код подтверждения"},
    {"text_contains": "Введите код"},
    {"resource_id": "turnstile-widget"},
    {"resource_id": "recaptcha-anchor"},
    {"resource_id": "hcaptcha"},
    {"resource_id": "otp_input"},
]


def _normalize_target_url(raw_url: str, *, fallback_path: str = "") -> str:
    cleaned = (raw_url or "").strip()
    if not cleaned:
        return f"https://example.com{fallback_path}"
    if not cleaned.startswith(("http://", "https://", "about:")):
        return f"https://{cleaned}"
    return cleaned


def _resolve_profile(
    url_or_domain: str,
    entity_vault: EntityVaultDB | None,
) -> DomainProfileSpec:
    norm = normalize_service_domain(url_or_domain)
    if entity_vault is not None and norm != "generic":
        return entity_vault.get_domain_profile(norm)
    return _generic_domain_profile(norm)


def build_universal_web_auth_steps(
    *,
    action_id: str,
    block_id: str,
    block_title: str,
    service_id: str,
    service_icon: str,
    session_policy: str,
    fault_policy: str,
    ai_enabled: bool,
    params: dict[str, str],
    variables: dict[str, str],
    allocate_var: Callable[..., str],
    apply_domain_overrides: OverrideApplier,
    entity_vault: EntityVaultDB | None = None,
) -> list[dict[str, Any]]:
    """Compile `universal_web_auth` into universal Graph FSM auth steps."""
    p = block_id
    raw_site_url = _normalize_target_url(params.get("site_url", "https://example.com"))
    domain = normalize_service_domain(raw_site_url)
    profile = _resolve_profile(raw_site_url, entity_vault)

    effective_mode = action_id
    existing_cred = (
        entity_vault.get_credentials("*", domain, include_wildcard_fallback=True)
        if entity_vault is not None and domain != "generic"
        else None
    )
    if action_id == "universal_auth_auto":
        has_verified = (
            existing_cred is not None
            and bool(existing_cred.login.strip())
            and bool(existing_cred.password.strip())
            and existing_cred.extra_fields.get("onboarding_status") == "verified"
        )
        effective_mode = "universal_login" if has_verified else "universal_register"

    if effective_mode == "universal_login":
        return _compile_universal_login_flow(
            p=p,
            raw_site_url=raw_site_url,
            domain=domain,
            profile=profile,
            block_title=block_title,
            service_id=service_id,
            service_icon=service_icon,
            session_policy=session_policy,
            fault_policy=fault_policy,
            ai_enabled=ai_enabled,
            params=params,
            variables=variables,
            allocate_var=allocate_var,
            apply_domain_overrides=apply_domain_overrides,
        )

    return _compile_universal_register_flow(
        p=p,
        raw_site_url=raw_site_url,
        domain=domain,
        profile=profile,
        block_title=block_title,
        service_id=service_id,
        service_icon=service_icon,
        session_policy=session_policy,
        fault_policy=fault_policy,
        ai_enabled=ai_enabled,
        params=params,
        variables=variables,
        allocate_var=allocate_var,
        apply_domain_overrides=apply_domain_overrides,
        entity_vault=entity_vault,
    )


def _compile_universal_login_flow(
    *,
    p: str,
    raw_site_url: str,
    domain: str,
    profile: DomainProfileSpec,
    block_title: str,
    service_id: str,
    service_icon: str,
    session_policy: str,
    fault_policy: str,
    ai_enabled: bool,
    params: dict[str, str],
    variables: dict[str, str],
    allocate_var: Callable[..., str],
    apply_domain_overrides: OverrideApplier,
) -> list[dict[str, Any]]:
    raw_login = (params.get("login") or params.get("email") or "").strip()
    if raw_login.lower() in ("auto", "<auto>"):
        raw_login = ""
    raw_pwd = (params.get("password") or "").strip()
    if raw_pwd.lower() in ("введитепарольвдашборде", "changeme", "<password>"):
        raw_pwd = ""

    url_var = allocate_var(variables, p, "site_url", raw_site_url, force_namespace=True)
    login_var = allocate_var(variables, p, "login", raw_login, force_namespace=True)
    pwd_var = allocate_var(variables, p, "password", raw_pwd, force_namespace=True)

    url_ref = f"{{{{{url_var}}}}}"
    login_ref = f"{{{{{login_var}}}}}"
    pwd_ref = f"{{{{{pwd_var}}}}}"

    resolved_title = block_title.strip() or f"{service_icon} Универсальный вход ({domain})"

    def _meta(title: str, *, with_verification: bool = False) -> dict[str, Any]:
        m: dict[str, Any] = {
            "title": title,
            "block_id": p,
            "block_title": resolved_title,
            "service_id": service_id,
            "service_domain": domain,
            "fault_policy": fault_policy,
        }
        if with_verification:
            m["block_verification"] = {
                "kind": "deterministic_and_ai" if ai_enabled else "deterministic",
                "goal_ru": f"Подтвердить успешный вход и активную сессию на {domain}",
            }
        return m

    active_sels = _paired_selectors(
        _UNIVERSAL_SESSION_ACTIVE_SELECTORS,
        profile,
        "verify_universal_logged_in",
    )
    entry_login_sels = _paired_selectors(
        _UNIVERSAL_ENTRY_LOGIN_SELECTORS,
        profile,
        "tap_entry_login",
    )
    burger_sels = _paired_selectors(
        BURGER_MENU_SELECTORS,
        profile,
        "open_login_burger",
    )
    ident_sels = _paired_selectors(
        _UNIVERSAL_LOGIN_IDENTIFIER_SELECTORS,
        profile,
        "type_login_identifier",
    )
    pwd_sels = _paired_selectors(
        _UNIVERSAL_PASSWORD_INPUT_SELECTORS,
        profile,
        "type_login_password",
    )
    next_sels = _paired_selectors(
        _UNIVERSAL_NEXT_STEP_SELECTORS,
        profile,
        "tap_login_next",
    )
    submit_sels = _paired_selectors(
        _UNIVERSAL_LOGIN_SUBMIT_SELECTORS,
        profile,
        "tap_login_submit",
    )

    open_step: dict[str, Any] = {
        **_meta(f"Открыть сайт {domain}"),
        "id": f"{p}__open_site",
        "action": "launch_app",
        "package": "com.android.chrome",
        "screen_hint": url_ref,
    }
    if domain != "generic":
        open_step["credential_binding"] = {
            "service_domain": domain,
            "login_url": raw_site_url,
            "login_var": login_var,
            "password_var": pwd_var,
            "require_login": True,
            "require_password": True,
        }

    entry_cases: list[dict[str, Any]] = []
    if session_policy == "skip_if_active":
        entry_cases.append(
            {
                "label": "Сессия уже открыта -> Пропустить вход",
                "selector": {"any_of": active_sels},
                "goto": f"{p}__verify_universal_logged_in",
            }
        )
    entry_cases.extend(
        [
            {
                "label": "Поле логина/Email уже на экране",
                "selector": {"any_of": ident_sels},
                "goto": f"{p}__type_login_identifier",
            },
            {
                "label": "Перейти по кнопке «Войти / Sign in»",
                "selector": {"any_of": entry_login_sels},
                "goto": f"{p}__tap_entry_login",
            },
            {
                "label": "Скрытая мобильная навигация -> Раскрыть бургер-меню ☰",
                "selector": {"any_of": burger_sels},
                "goto": f"{p}__open_login_burger",
            },
        ]
    )

    steps: list[dict[str, Any]] = [
        open_step,
        {
            **_meta(f"Развилка экрана входа ({domain})"),
            "id": f"{p}__branch_login_entry",
            "action": "branch_on_element",
            "timeout_ms": 2000,
            "cases": entry_cases,
            "default_goto": f"{p}__type_login_identifier",
            "default_label": "Переход к вводу логина",
        },
        {
            **_meta(f"Раскрыть мобильное бургер-меню ☰ ({domain})"),
            "id": f"{p}__open_login_burger",
            "action": "human_tap",
            "branch_only": True,
            "next_step_id": f"{p}__tap_entry_login",
            "timeout_ms": 5000,
            "selector": {"any_of": burger_sels},
        },
        {
            **_meta(f"Открыть форму входа ({domain})"),
            "id": f"{p}__tap_entry_login",
            "action": "human_tap",
            "branch_only": True,
            "next_step_id": f"{p}__type_login_identifier",
            "timeout_ms": 6000,
            "selector": {"any_of": entry_login_sels},
        },
        {
            **_meta("Ввести логин / Email из PostgreSQL по Gboard"),
            "id": f"{p}__type_login_identifier",
            "action": "human_type",
            "timeout_ms": 10000,
            "selector": {"any_of": ident_sels},
            "text": login_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 90,
            },
        },
        {
            **_meta("Развилка: одношаговая или двухшаговая форма пароля"),
            "id": f"{p}__branch_password_visible",
            "action": "branch_on_element",
            "timeout_ms": 900,
            "cases": [
                {
                    "label": "Поле пароля уже на экране -> Ввести сразу",
                    "selector": {"any_of": pwd_sels},
                    "goto": f"{p}__type_login_password",
                }
            ],
            "default_goto": f"{p}__tap_login_next",
            "default_label": "Нажать «Далее / Next» для перехода к паролю",
        },
        {
            **_meta("Нажать «Далее / Next» к шагу пароля"),
            "id": f"{p}__tap_login_next",
            "action": "human_tap",
            "branch_only": True,
            "next_step_id": f"{p}__type_login_password",
            "timeout_ms": 6000,
            "selector": {"any_of": next_sels},
        },
        {
            **_meta("Ввести пароль из PostgreSQL по Gboard"),
            "id": f"{p}__type_login_password",
            "action": "human_type",
            "timeout_ms": 10000,
            "selector": {"any_of": pwd_sels},
            "text": pwd_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 90,
            },
        },
        {
            **_meta("Скрыть клавиатуру Gboard"),
            "id": f"{p}__hide_kbd_login",
            "action": "press_key",
            "key": "back",
        },
        {
            **_meta(f"Отправить форму входа ({domain})"),
            "id": f"{p}__tap_login_submit",
            "action": "human_tap",
            "timeout_ms": 8000,
            "selector": {"any_of": submit_sels},
        },
    ]

    if ai_enabled:
        steps.append(
            {
                **_meta(f"🤖 AI-Решение после отправки входа ({domain})"),
                "id": f"{p}__ai_decide_post_login",
                "action": "ai_branch",
                "goal": (
                    f"Проанализируй ответ сайта {domain} после нажатия кнопки входа: "
                    "если пользователь вошел в кабинет/профиль — выбери session_active; "
                    "если сайт запросил 2FA, SMS-код или CAPTCHA — выбери human_gate."
                ),
                "branches": {
                    "session_active": f"{p}__verify_universal_logged_in",
                    "human_gate": f"{p}__pause_login_human_gate",
                },
                "branch_labels": {
                    "session_active": "🤖 AI: Вход выполнен",
                    "human_gate": "🤖 AI: Передать 2FA/CAPTCHA человеку",
                },
                "fallback_goto": f"{p}__branch_post_login_ui",
                "fallback_label": "🛡️ UI-проверка ответа формы",
            }
        )

    steps.extend(
        [
            {
                **_meta(f"Развилка ответа сайта после входа ({domain})"),
                "id": f"{p}__branch_post_login_ui",
                "action": "branch_on_element",
                "timeout_ms": 1800,
                "cases": [
                    {
                        "label": "Вход выполнен -> Подтвердить сессию",
                        "selector": {"any_of": active_sels},
                        "goto": f"{p}__verify_universal_logged_in",
                    },
                    {
                        "label": "Защитная проверка (CAPTCHA / 2FA) -> Пауза HITL",
                        "selector": {"any_of": _HUMAN_SECURITY_GATE_SELECTORS},
                        "goto": f"{p}__pause_login_human_gate",
                    },
                ],
                "default_goto": f"{p}__pause_login_human_gate",
                "default_label": "Передача нестандартного ответа оператору (HITL)",
            },
            {
                **_meta(f"👤 Пауза оператора: Проверка входа на {domain}"),
                "id": f"{p}__pause_login_human_gate",
                "action": "pause_for_operator",
                "branch_only": True,
                "next_step_id": f"{p}__verify_universal_logged_in",
                "message": (
                    f"Сайт {domain} запросил ручное подтверждение входа (2FA / код / CAPTCHA). "
                    "Пройдите проверку один раз на экране смартфона и нажмите «▶ Продолжить»."
                ),
            },
            {
                **_meta(
                    f"Подтвердить активную сессию ({domain})",
                    with_verification=True,
                ),
                "id": f"{p}__verify_universal_logged_in",
                "action": "assert_element",
                "timeout_ms": 12000,
                "next_step_id": _BLOCK_EXIT,
                "selector": {"any_of": active_sels},
            },
        ]
    )
    return apply_domain_overrides(steps, p, profile)


def _compile_universal_register_flow(
    *,
    p: str,
    raw_site_url: str,
    domain: str,
    profile: DomainProfileSpec,
    block_title: str,
    service_id: str,
    service_icon: str,
    session_policy: str,
    fault_policy: str,
    ai_enabled: bool,
    params: dict[str, str],
    variables: dict[str, str],
    allocate_var: Callable[..., str],
    apply_domain_overrides: OverrideApplier,
    entity_vault: EntityVaultDB | None,
) -> list[dict[str, Any]]:
    username_val = (params.get("username") or "alexey_assist_2026").strip() or "alexey_assist_2026"
    disp_name_val = (params.get("display_name") or "Алексей Смирнов").strip() or "Алексей Смирнов"
    raw_email = (params.get("email") or "auto").strip()
    if not raw_email or raw_email.lower() in ("auto", "<auto>"):
        resolved_email = (
            entity_vault.resolve_preferred_email_for_device("*")
            if entity_vault is not None
            else "alexey.assist.2026@proton.me"
        )
    else:
        resolved_email = raw_email

    raw_pwd = (params.get("password") or "").strip()
    has_explicit_pwd = bool(raw_pwd) and raw_pwd.lower() not in (
        "введитепарольвдашборде",
        "changeme",
        "<password>",
    )

    if entity_vault is not None and domain != "generic":
        existing_any = entity_vault.get_credentials("*", domain, include_wildcard_fallback=True)
        existing_wild = entity_vault.get_credentials("*", domain, include_wildcard_fallback=False)
        if has_explicit_pwd:
            stored_pwd = raw_pwd
        elif existing_any is not None and existing_any.password.strip():
            stored_pwd = existing_any.password
        else:
            stored_pwd = generate_strong_onboarding_password()

        if existing_wild is None or has_explicit_pwd:
            entity_vault.upsert_credentials(
                device_id="*",
                service_domain=domain,
                login=resolved_email,
                password=stored_pwd,
                display_name=f"{disp_name_val} ({domain})",
                extra_fields={
                    "username": username_val,
                    "registered_email": resolved_email,
                    "onboarding_status": "pending_verification",
                },
            )
        yaml_pwd_val = raw_pwd if has_explicit_pwd else ""
    else:
        yaml_pwd_val = raw_pwd if has_explicit_pwd else generate_strong_onboarding_password()

    url_var = allocate_var(variables, p, "site_url", raw_site_url, force_namespace=True)
    email_var = allocate_var(variables, p, "email", resolved_email, force_namespace=True)
    uname_var = allocate_var(variables, p, "username", username_val, force_namespace=True)
    dname_var = allocate_var(variables, p, "display_name", disp_name_val, force_namespace=True)
    pwd_var = allocate_var(variables, p, "password", yaml_pwd_val, force_namespace=True)

    url_ref = f"{{{{{url_var}}}}}"
    email_ref = f"{{{{{email_var}}}}}"
    uname_ref = f"{{{{{uname_var}}}}}"
    dname_ref = f"{{{{{dname_var}}}}}"
    pwd_ref = f"{{{{{pwd_var}}}}}"

    resolved_title = block_title.strip() or f"{service_icon} Универсальная регистрация ({domain})"

    def _meta(title: str, *, with_verification: bool = False) -> dict[str, Any]:
        m: dict[str, Any] = {
            "title": title,
            "block_id": p,
            "block_title": resolved_title,
            "service_id": service_id,
            "service_domain": domain,
            "fault_policy": fault_policy,
        }
        if with_verification:
            m["block_verification"] = {
                "kind": "deterministic_and_ai" if ai_enabled else "deterministic",
                "goal_ru": (
                    f"Подтвердить регистрацию, письмо подтверждения или активный вход на {domain}"
                ),
            }
        return m

    active_sels = _paired_selectors(
        _UNIVERSAL_SESSION_ACTIVE_SELECTORS,
        profile,
        "verify_universal_complete",
    )
    success_sels = _paired_selectors(
        _UNIVERSAL_POST_SUBMIT_SUCCESS_SELECTORS,
        profile,
        "verify_universal_complete",
    )
    entry_reg_sels = _paired_selectors(
        _UNIVERSAL_ENTRY_REGISTER_SELECTORS,
        profile,
        "tap_entry_register",
    )
    burger_sels = _paired_selectors(
        BURGER_MENU_SELECTORS,
        profile,
        "open_reg_burger",
    )
    email_sels = _paired_selectors(
        _UNIVERSAL_EMAIL_INPUT_SELECTORS,
        profile,
        "type_reg_email",
    )
    uname_sels = _paired_selectors(
        _UNIVERSAL_USERNAME_INPUT_SELECTORS,
        profile,
        "type_reg_username",
    )
    name_sels = _paired_selectors(
        _UNIVERSAL_NAME_INPUT_SELECTORS,
        profile,
        "type_reg_display_name",
    )
    pwd_sels = _paired_selectors(
        _UNIVERSAL_PASSWORD_INPUT_SELECTORS,
        profile,
        "type_reg_password",
    )
    pwd2_sels = _paired_selectors(
        _UNIVERSAL_PASSWORD_CONFIRM_SELECTORS,
        profile,
        "type_reg_password_confirm",
    )
    consent_sels = _paired_selectors(
        _UNIVERSAL_CONSENT_SELECTORS,
        profile,
        "tap_reg_consent",
    )
    submit_sels = _paired_selectors(
        _UNIVERSAL_REGISTER_SUBMIT_SELECTORS,
        profile,
        "scroll_to_reg_submit",
        "tap_reg_submit",
    )
    login_entry_sels = _paired_selectors(
        _UNIVERSAL_ENTRY_LOGIN_SELECTORS,
        profile,
        "switch_to_login_entry",
    )
    login_ident_sels = _paired_selectors(
        _UNIVERSAL_LOGIN_IDENTIFIER_SELECTORS,
        profile,
        "switch_type_login_id",
    )
    login_submit_sels = _paired_selectors(
        _UNIVERSAL_LOGIN_SUBMIT_SELECTORS,
        profile,
        "switch_tap_login_submit",
    )

    any_form_field_sels = [
        *email_sels,
        *uname_sels,
        *name_sels,
        *pwd_sels,
        {"class_name": "android.widget.EditText"},
    ]

    open_step: dict[str, Any] = {
        **_meta(f"Открыть сайт {domain}"),
        "id": f"{p}__open_site",
        "action": "launch_app",
        "package": "com.android.chrome",
        "screen_hint": url_ref,
    }
    if not yaml_pwd_val and domain != "generic":
        open_step["credential_binding"] = {
            "service_domain": domain,
            "login_url": raw_site_url,
            "login_var": "",
            "password_var": pwd_var,
            "require_login": False,
            "require_password": True,
        }

    entry_cases: list[dict[str, Any]] = []
    if session_policy == "skip_if_active":
        entry_cases.append(
            {
                "label": "Сессия уже активна -> Пропустить регистрацию",
                "selector": {"any_of": active_sels},
                "goto": f"{p}__verify_universal_complete",
            }
        )
    entry_cases.extend(
        [
            {
                "label": "Поля формы регистрации уже на экране -> Заполнить",
                "selector": {"any_of": any_form_field_sels},
                "goto": f"{p}__type_reg_display_name",
            },
            {
                "label": "Открыть форму по кнопке «Регистрация / Sign up»",
                "selector": {"any_of": entry_reg_sels},
                "goto": f"{p}__tap_entry_register",
            },
            {
                "label": "Скрытая мобильная навигация -> Раскрыть бургер-меню ☰",
                "selector": {"any_of": burger_sels},
                "goto": f"{p}__open_reg_burger",
            },
        ]
    )

    steps: list[dict[str, Any]] = [
        open_step,
        {
            **_meta(f"Развилка обнаружения формы ({domain})"),
            "id": f"{p}__branch_form_entry",
            "action": "branch_on_element",
            "timeout_ms": 2000,
            "cases": entry_cases,
            "default_goto": f"{p}__type_reg_display_name",
            "default_label": "Переход к заполнению полей формы",
        },
        {
            **_meta(f"Раскрыть мобильное бургер-меню ☰ ({domain})"),
            "id": f"{p}__open_reg_burger",
            "action": "human_tap",
            "branch_only": True,
            "next_step_id": f"{p}__tap_entry_register",
            "timeout_ms": 5000,
            "selector": {"any_of": burger_sels},
        },
        {
            **_meta(f"Открыть анкету регистрации ({domain})"),
            "id": f"{p}__tap_entry_register",
            "action": "human_tap",
            "branch_only": True,
            "next_step_id": f"{p}__type_reg_display_name",
            "timeout_ms": 6000,
            "selector": {"any_of": entry_reg_sels},
        },
        {
            **_meta("Заполнить поле Имени (если есть на форме)"),
            "id": f"{p}__type_reg_display_name",
            "action": "human_type",
            "optional": True,
            "timeout_ms": 750,
            "selector": {"any_of": name_sels},
            "text": dname_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 80,
            },
        },
        {
            **_meta("Заполнить поле Логина / Никнейма (если есть на форме)"),
            "id": f"{p}__type_reg_username",
            "action": "human_type",
            "optional": True,
            "timeout_ms": 850,
            "selector": {"any_of": uname_sels},
            "text": uname_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 80,
            },
        },
        {
            **_meta("Заполнить поле Email из PostgreSQL (если есть на форме)"),
            "id": f"{p}__type_reg_email",
            "action": "human_type",
            "optional": True,
            "timeout_ms": 950,
            "selector": {"any_of": email_sels},
            "text": email_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 80,
            },
        },
        {
            **_meta("Развилка: пароль сразу или многошаговая форма («Далее»)"),
            "id": f"{p}__branch_wizard_or_pwd",
            "action": "branch_on_element",
            "timeout_ms": 700,
            "cases": [
                {
                    "label": "Поле пароля на текущем экране -> Ввести пароль",
                    "selector": {"any_of": pwd_sels},
                    "goto": f"{p}__type_reg_password",
                }
            ],
            "default_goto": f"{p}__tap_wizard_next",
            "default_label": "Проверить шаг «Далее» или переход к отправке",
        },
        {
            **_meta("Перейти к следующему шагу мастера (если форма многошаговая)"),
            "id": f"{p}__tap_wizard_next",
            "action": "human_tap",
            "optional": True,
            "branch_only": True,
            "next_step_id": f"{p}__type_reg_password",
            "timeout_ms": 700,
            "selector": {"any_of": _UNIVERSAL_NEXT_STEP_SELECTORS},
        },
        {
            **_meta("Ввести пароль из PostgreSQL по Gboard (если поле есть)"),
            "id": f"{p}__type_reg_password",
            "action": "human_type",
            "optional": True,
            "timeout_ms": 1100,
            "selector": {"any_of": pwd_sels},
            "text": pwd_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 80,
            },
        },
        {
            **_meta("Повторить пароль (если форма требует подтверждения)"),
            "id": f"{p}__type_reg_password_confirm",
            "action": "human_type",
            "optional": True,
            "timeout_ms": 750,
            "selector": {"any_of": pwd2_sels},
            "text": pwd_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 80,
            },
        },
        {
            **_meta("Скрыть клавиатуру Gboard перед отправкой"),
            "id": f"{p}__hide_kbd_reg",
            "action": "press_key",
            "key": "back",
        },
        {
            **_meta("Отметить согласие с правилами / политикой (если есть)"),
            "id": f"{p}__tap_reg_consent",
            "action": "human_tap",
            "optional": True,
            "timeout_ms": 700,
            "selector": {"any_of": consent_sels},
        },
        {
            **_meta("Прокрутить к кнопке отправки формы"),
            "id": f"{p}__scroll_to_reg_submit",
            "action": "scroll_to_element",
            "optional": True,
            "direction": "up",
            "max_swipes": 2,
            "distance_ratio": 0.34,
            "selector": {"any_of": submit_sels},
        },
        {
            **_meta(f"Отправить форму ({domain})"),
            "id": f"{p}__tap_reg_submit",
            "action": "human_tap",
            "timeout_ms": 8000,
            "selector": {"any_of": submit_sels},
        },
    ]

    if ai_enabled:
        steps.append(
            {
                **_meta(f"🤖 AI-Решение системы по ответу формы ({domain})"),
                "id": f"{p}__ai_decide_post_submit",
                "action": "ai_branch",
                "goal": (
                    f"Определи реакцию сайта {domain} после отправки формы регистрации: "
                    "1) если аккаунт создан, открыт профиль или отправлено письмо подтверждения — "
                    "выбери account_ready; "
                    "2) если сайт сообщил, что такой Email/аккаунт уже зарегистрирован — "
                    "выбери already_registered_switch_login; "
                    "3) если открыт экран принятия оферты/правил — выбери accept_terms; "
                    "4) если появилась CAPTCHA, SMS-код или антибот — выбери human_gate."
                ),
                "branches": {
                    "account_ready": f"{p}__verify_universal_complete",
                    "already_registered_switch_login": f"{p}__switch_to_login_entry",
                    "accept_terms": f"{p}__tap_post_terms",
                    "human_gate": f"{p}__pause_reg_human_gate",
                },
                "branch_labels": {
                    "account_ready": "🤖 AI: Регистрация принята",
                    "already_registered_switch_login": "🤖 AI: Уже есть аккаунт -> Войти из БД",
                    "accept_terms": "🤖 AI: Принять условия",
                    "human_gate": "🤖 AI: Передать проверку человеку (HITL)",
                },
                "fallback_goto": f"{p}__branch_post_submit_ui",
                "fallback_label": "🛡️ Автоматическая UI-развилка системы",
            }
        )

    steps.extend(
        [
            {
                **_meta(f"Решение системы после отправки формы ({domain})"),
                "id": f"{p}__branch_post_submit_ui",
                "action": "branch_on_element",
                "timeout_ms": 2000,
                "cases": [
                    {
                        "label": "Аккаунт создан или отправлено письмо -> Завершить",
                        "selector": {"any_of": success_sels},
                        "goto": f"{p}__verify_universal_complete",
                    },
                    {
                        "label": "Аккаунт уже существует -> Автопереход ко входу из PostgreSQL",
                        "selector": {"any_of": _ALREADY_REGISTERED_SELECTORS},
                        "goto": f"{p}__switch_to_login_entry",
                    },
                    {
                        "label": "Экран финального принятия правил -> Принять",
                        "selector": {"any_of": _POST_TERMS_ACCEPT_SELECTORS},
                        "goto": f"{p}__tap_post_terms",
                    },
                    {
                        "label": "CAPTCHA / SMS-код -> Пауза для человека (HITL)",
                        "selector": {"any_of": _HUMAN_SECURITY_GATE_SELECTORS},
                        "goto": f"{p}__pause_reg_human_gate",
                    },
                ],
                "default_goto": f"{p}__pause_reg_human_gate",
                "default_label": "Передача нестандартной проверки оператору (HITL)",
            },
            {
                **_meta(f"Переключиться на форму входа ({domain})"),
                "id": f"{p}__switch_to_login_entry",
                "action": "human_tap",
                "optional": True,
                "branch_only": True,
                "next_step_id": f"{p}__switch_type_login_id",
                "timeout_ms": 4000,
                "selector": {"any_of": login_entry_sels},
            },
            {
                **_meta("Ввести Email/логин существующего аккаунта из PostgreSQL"),
                "id": f"{p}__switch_type_login_id",
                "action": "human_type",
                "branch_only": True,
                "next_step_id": f"{p}__switch_type_login_pwd",
                "timeout_ms": 8000,
                "selector": {"any_of": login_ident_sels},
                "text": email_ref,
                "post_check": {
                    "require_editable": True,
                    "verify_text_applied": True,
                    "settle_ms": 80,
                },
            },
            {
                **_meta("Ввести пароль существующего аккаунта из PostgreSQL"),
                "id": f"{p}__switch_type_login_pwd",
                "action": "human_type",
                "branch_only": True,
                "next_step_id": f"{p}__switch_tap_login_submit",
                "timeout_ms": 8000,
                "selector": {"any_of": pwd_sels},
                "text": pwd_ref,
                "post_check": {
                    "require_editable": True,
                    "verify_text_applied": True,
                    "settle_ms": 80,
                },
            },
            {
                **_meta(f"Войти в существующий аккаунт ({domain})"),
                "id": f"{p}__switch_tap_login_submit",
                "action": "human_tap",
                "branch_only": True,
                "next_step_id": f"{p}__verify_universal_complete",
                "timeout_ms": 8000,
                "selector": {"any_of": login_submit_sels},
            },
            {
                **_meta(f"Принять финальные условия сервиса ({domain})"),
                "id": f"{p}__tap_post_terms",
                "action": "human_tap",
                "branch_only": True,
                "next_step_id": f"{p}__verify_universal_complete",
                "timeout_ms": 6000,
                "selector": {"any_of": _POST_TERMS_ACCEPT_SELECTORS},
            },
            {
                **_meta(f"👤 Пауза оператора: Ручная проверка на {domain}"),
                "id": f"{p}__pause_reg_human_gate",
                "action": "pause_for_operator",
                "branch_only": True,
                "next_step_id": f"{p}__verify_universal_complete",
                "message": (
                    f"Сайт {domain} запросил подтверждение человеком (CAPTCHA / код из SMS/почты). "
                    "Доступ уже сохранен в PostgreSQL EntityVaultDB. Пройдите проверку вручную "
                    "на экране смартфона и нажмите «▶ Продолжить»."
                ),
            },
            {
                **_meta(
                    f"Подтвердить готовность аккаунта или сессии ({domain})",
                    with_verification=True,
                ),
                "id": f"{p}__verify_universal_complete",
                "action": "assert_element",
                "timeout_ms": 15000,
                "next_step_id": _BLOCK_EXIT,
                "selector": {"any_of": success_sels},
            },
        ]
    )

    return apply_domain_overrides(steps, p, profile)
