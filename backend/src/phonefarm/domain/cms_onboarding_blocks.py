"""Universal Website & CMS Assistive Registration Compiler (`universal_cms_register`).

Supports:
- Classic WordPress `/wp-login.php?action=register` (`user_login` + `user_email` + `wp-submit` ->
  `"Registration complete. Please check your email"` / `"Подтверждение регистрации"`).
- WooCommerce & custom CMS registration forms (`reg_username`, `reg_email`, optional
  `reg_password` / `user_pass`, GDPR / privacy consent checkbox).
- Automatic binding of the smartphone's verified email (`google.com` / `ya.ru` / `proton.me`)
  and password storage in PostgreSQL `EntityVaultDB` (no plaintext passwords in YAML).
- Fast `skip_if_active` session reuse, `DomainProfileSpec.step_overrides` self-learning memory,
  and strict Human-in-the-Loop (`pause_for_operator`) handoff on any CAPTCHA / anti-bot gate.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from phonefarm.domain.entity_vault import (
    DomainProfileSpec,
    EntityVaultDB,
    _generic_domain_profile,
    generate_strong_onboarding_password,
    normalize_service_domain,
)
from phonefarm.domain.onboarding_blocks import OverrideApplier, _paired_selectors

_BLOCK_EXIT = "__block_exit__"

_DEFAULT_CMS_ENTRY_SELECTORS: list[dict[str, Any]] = [
    {"text": "Register"},
    {"text": "Регистрация"},
    {"text_contains": "Зарегистрироваться"},
    {"text_contains": "Sign up"},
    {"text_contains": "Создать аккаунт"},
]

_DEFAULT_CMS_USERNAME_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "user_login"},
    {"resource_id": "reg_username"},
    {"resource_id": "signup_username"},
    {"resource_id": "username"},
    {"class_name": "android.widget.EditText", "content_desc": "Username"},
    {"class_name": "android.widget.EditText", "content_desc": "Имя пользователя"},
]

_DEFAULT_CMS_EMAIL_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "user_email"},
    {"resource_id": "reg_email"},
    {"resource_id": "signup_email"},
    {"resource_id": "email"},
    {"class_name": "android.widget.EditText", "content_desc": "Email"},
    {"class_name": "android.widget.EditText", "content_desc": "E-mail"},
    {"class_name": "android.widget.EditText", "content_desc": "Email address"},
]

_DEFAULT_CMS_PASSWORD_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "reg_password"},
    {"resource_id": "user_pass"},
    {"resource_id": "signup_password"},
    {"resource_id": "password"},
    {"class_name": "android.widget.EditText", "content_desc": "Password"},
    {"class_name": "android.widget.EditText", "content_desc": "Пароль"},
]

_DEFAULT_CMS_CONSENT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "privacy_policy_checkbox"},
    {"resource_id": "terms"},
    {"resource_id": "gdpr_consent"},
    {"class_name": "android.widget.CheckBox", "text_contains": "согласен"},
    {"class_name": "android.widget.CheckBox", "text_contains": "политик"},
    {"class_name": "android.widget.CheckBox", "text_contains": "I agree"},
    {"class_name": "android.widget.CheckBox", "text_contains": "privacy"},
]

_DEFAULT_CMS_SUBMIT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "wp-submit"},
    {"class_name": "android.widget.Button", "text": "Register"},
    {"class_name": "android.widget.Button", "text": "Регистрация"},
    {"class_name": "android.widget.Button", "text_contains": "Зарегистрироваться"},
    {"class_name": "android.widget.Button", "text_contains": "Create account"},
    {"class_name": "android.widget.Button", "text_contains": "Sign up"},
]

_DEFAULT_CMS_LOGGED_IN_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "wp-admin-bar-my-account"},
    {"text_contains": "Howdy,"},
    {"text_contains": "Log out"},
    {"text_contains": "Logout"},
    {"text_contains": "Выйти"},
    {"text_contains": "Мой аккаунт"},
    {"text_contains": "Консоль"},
]

_DEFAULT_CMS_SUCCESS_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "Registration complete"},
    {"text_contains": "Please check your email"},
    {"text_contains": "Подтверждение регистрации"},
    {"text_contains": "Проверьте почту"},
    {"text_contains": "Account created"},
    *_DEFAULT_CMS_LOGGED_IN_SELECTORS,
]

_CMS_HUMAN_GATE_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "Verify you are human"},
    {"resource_id": "turnstile-widget"},
    {"resource_id": "recaptcha-anchor"},
    {"resource_id": "hcaptcha"},
    {"text_contains": "Подтвердите, что вы человек"},
]


def _resolve_cms_profile(
    url_or_domain: str,
    entity_vault: EntityVaultDB | None,
) -> DomainProfileSpec:
    norm = normalize_service_domain(url_or_domain)
    if entity_vault is not None:
        return entity_vault.get_domain_profile(norm)
    return _generic_domain_profile(norm)


def build_universal_cms_register_steps(
    *,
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
    """Compile `universal_cms_register` into a Graph FSM step list for WordPress & CMS sites."""
    p = block_id
    raw_url = (
        params.get("site_url") or "https://demo-wp-blog.org/wp-login.php?action=register"
    ).strip() or "https://demo-wp-blog.org/wp-login.php?action=register"
    cms_hint = (params.get("cms_hint") or "auto").strip().lower() or "auto"
    domain = normalize_service_domain(raw_url)
    profile = _resolve_cms_profile(raw_url, entity_vault)

    username_val = (params.get("username") or "alexey_assist_2026").strip() or "alexey_assist_2026"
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
        existing_cred = entity_vault.get_credentials("*", domain, include_wildcard_fallback=False)
        if (
            existing_cred is not None
            and existing_cred.extra_fields.get("onboarding_status") == "verified"
        ):
            stored_pwd = raw_pwd if has_explicit_pwd else existing_cred.password
        else:
            stored_pwd = (
                raw_pwd
                if has_explicit_pwd
                else (
                    existing_cred.password
                    if existing_cred is not None and existing_cred.password.strip()
                    else generate_strong_onboarding_password()
                )
            )
            entity_vault.upsert_credentials(
                device_id="*",
                service_domain=domain,
                login=username_val,
                password=stored_pwd,
                display_name=f"{username_val} ({domain})",
                extra_fields={
                    "registered_email": resolved_email,
                    "cms_hint": cms_hint,
                    "onboarding_status": "pending_verification",
                },
            )
        yaml_pwd_val = raw_pwd if has_explicit_pwd else ""
    else:
        yaml_pwd_val = raw_pwd if has_explicit_pwd else generate_strong_onboarding_password()

    url_var = allocate_var(variables, p, "site_url", raw_url, force_namespace=True)
    uname_var = allocate_var(variables, p, "username", username_val, force_namespace=True)
    email_var = allocate_var(variables, p, "email", resolved_email, force_namespace=True)
    pwd_var = allocate_var(variables, p, "password", yaml_pwd_val, force_namespace=True)

    url_ref = f"{{{{{url_var}}}}}"
    uname_ref = f"{{{{{uname_var}}}}}"
    email_ref = f"{{{{{email_var}}}}}"
    pwd_ref = f"{{{{{pwd_var}}}}}"

    resolved_title = block_title.strip() or f"{service_icon} Регистрация CMS ({domain})"

    def _meta(title: str, *, with_verification: bool = False) -> dict[str, Any]:
        meta_obj: dict[str, Any] = {
            "title": title,
            "block_id": p,
            "block_title": resolved_title,
            "service_id": service_id,
            "service_domain": domain,
            "fault_policy": fault_policy,
        }
        if with_verification:
            meta_obj["block_verification"] = {
                "kind": "deterministic_and_ai" if ai_enabled else "deterministic",
                "goal_ru": (
                    f"Подтвердить регистрацию или отправку письма активации на сайте {domain}"
                ),
            }
        return meta_obj

    entry_sels = _paired_selectors(
        _DEFAULT_CMS_ENTRY_SELECTORS,
        profile,
        "tap_cms_entry_register",
    )
    user_sels = _paired_selectors(
        _DEFAULT_CMS_USERNAME_SELECTORS,
        profile,
        "wait_cms_username",
        "type_cms_username",
    )
    email_sels = _paired_selectors(
        _DEFAULT_CMS_EMAIL_SELECTORS,
        profile,
        "type_cms_email",
    )
    pwd_sels = _paired_selectors(
        _DEFAULT_CMS_PASSWORD_SELECTORS,
        profile,
        "type_cms_password",
    )
    consent_sels = _paired_selectors(
        _DEFAULT_CMS_CONSENT_SELECTORS,
        profile,
        "tap_cms_consent",
    )
    submit_sels = _paired_selectors(
        _DEFAULT_CMS_SUBMIT_SELECTORS,
        profile,
        "scroll_to_cms_submit",
        "tap_cms_submit",
    )
    logged_in_sels = _paired_selectors(
        _DEFAULT_CMS_LOGGED_IN_SELECTORS,
        profile,
        "verify_cms_registered",
    )
    success_sels = _paired_selectors(
        _DEFAULT_CMS_SUCCESS_SELECTORS,
        profile,
        "verify_cms_registered",
    )

    entry_cases: list[dict[str, Any]] = []
    if session_policy == "skip_if_active":
        entry_cases.append(
            {
                "label": "Сессия на сайте уже активна -> Пропустить регистрацию",
                "selector": {"any_of": logged_in_sels},
                "goto": f"{p}__verify_cms_registered",
            }
        )
    entry_cases.extend(
        [
            {
                "label": "Форма регистрации CMS уже открыта",
                "selector": {"any_of": user_sels},
                "goto": f"{p}__type_cms_username",
            },
            {
                "label": "Перейти по ссылке «Регистрация / Register»",
                "selector": {"any_of": entry_sels},
                "goto": f"{p}__tap_cms_entry_register",
            },
        ]
    )

    open_step: dict[str, Any] = {
        **_meta(f"Открыть страницу сайта {domain}"),
        "id": f"{p}__open_cms_site",
        "action": "launch_app",
        "package": "com.android.chrome",
        "screen_hint": url_ref,
    }
    if not yaml_pwd_val and domain != "generic" and (has_explicit_pwd or cms_hint != "wordpress"):
        open_step["credential_binding"] = {
            "service_domain": domain,
            "login_url": raw_url,
            "login_var": "",
            "password_var": pwd_var,
            "require_login": False,
            "require_password": True,
        }

    steps: list[dict[str, Any]] = [
        open_step,
        {
            **_meta(f"Развилка экрана CMS ({domain})"),
            "id": f"{p}__branch_cms_entry",
            "action": "branch_on_element",
            "timeout_ms": 2200,
            "cases": entry_cases,
            "default_goto": f"{p}__tap_cms_entry_register",
            "default_label": "Переход к кнопке регистрации сайта",
        },
        {
            **_meta(f"Открыть форму регистрации ({domain})"),
            "id": f"{p}__tap_cms_entry_register",
            "action": "human_tap",
            "branch_only": True,
            "next_step_id": f"{p}__wait_cms_username",
            "timeout_ms": 6000,
            "selector": {"any_of": entry_sels},
        },
        {
            **_meta(f"Дождаться поля логина CMS ({domain})"),
            "id": f"{p}__wait_cms_username",
            "action": "wait_for_element",
            "timeout_ms": 12000,
            "selector": {"any_of": user_sels},
        },
        {
            **_meta("Ввести логин пользователя по Gboard"),
            "id": f"{p}__type_cms_username",
            "action": "human_type",
            "timeout_ms": 10000,
            "selector": {"any_of": user_sels},
            "text": uname_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 90,
            },
        },
        {
            **_meta("Ввести верифицированный Email из БД сущностей"),
            "id": f"{p}__type_cms_email",
            "action": "human_type",
            "timeout_ms": 10000,
            "selector": {"any_of": email_sels},
            "text": email_ref,
            "post_check": {
                "require_editable": True,
                "verify_text_applied": True,
                "settle_ms": 90,
            },
        },
    ]

    if has_explicit_pwd or cms_hint != "wordpress":
        steps.append(
            {
                **_meta("Ввести пароль сайта (если поле присутствует на форме)"),
                "id": f"{p}__type_cms_password",
                "action": "human_type",
                "optional": True,
                "timeout_ms": 900,
                "selector": {"any_of": pwd_sels},
                "text": pwd_ref,
                "post_check": {
                    "require_editable": True,
                    "verify_text_applied": True,
                    "settle_ms": 90,
                },
            }
        )

    steps.extend(
        [
            {
                **_meta("Скрыть клавиатуру Gboard"),
                "id": f"{p}__hide_kbd_cms",
                "action": "press_key",
                "key": "back",
            },
            {
                **_meta("Отметить согласие с правилами / политикой (если есть)"),
                "id": f"{p}__tap_cms_consent",
                "action": "human_tap",
                "optional": True,
                "timeout_ms": 700,
                "selector": {"any_of": consent_sels},
            },
            {
                **_meta("Прокрутить к кнопке отправки регистрации CMS"),
                "id": f"{p}__scroll_to_cms_submit",
                "action": "scroll_to_element",
                "optional": True,
                "direction": "up",
                "max_swipes": 2,
                "distance_ratio": 0.34,
                "selector": {"any_of": submit_sels},
            },
            {
                **_meta(f"Отправить форму регистрации ({domain})"),
                "id": f"{p}__tap_cms_submit",
                "action": "human_tap",
                "timeout_ms": 8000,
                "selector": {"any_of": submit_sels},
            },
            {
                **_meta(f"Развилка результата регистрации ({domain})"),
                "id": f"{p}__branch_cms_post_submit",
                "action": "branch_on_element",
                "timeout_ms": 2000,
                "cases": [
                    {
                        "label": "Аккаунт создан или письмо отправлено -> Завершить",
                        "selector": {"any_of": success_sels},
                        "goto": f"{p}__verify_cms_registered",
                    },
                    {
                        "label": "Антибот / CAPTCHA -> Пауза для человека (HITL)",
                        "selector": {"any_of": _CMS_HUMAN_GATE_SELECTORS},
                        "goto": f"{p}__pause_cms_human_gate",
                    },
                ],
                "default_goto": f"{p}__pause_cms_human_gate",
                "default_label": "Проверка человеком (HITL)",
            },
            {
                **_meta(f"👤 Пауза оператора: Ручная проверка на {domain}"),
                "id": f"{p}__pause_cms_human_gate",
                "action": "pause_for_operator",
                "branch_only": True,
                "next_step_id": f"{p}__verify_cms_registered",
                "message": (
                    f"Сайт {domain} показал защитную проверку для человека. "
                    "Пройдите проверку вручную в окне смартфона и нажмите «▶ Продолжить»."
                ),
            },
            {
                **_meta(
                    f"Подтвердить регистрацию на сайте ({domain})",
                    with_verification=True,
                ),
                "id": f"{p}__verify_cms_registered",
                "action": "assert_element",
                "timeout_ms": 15000,
                "next_step_id": _BLOCK_EXIT,
                "selector": {"any_of": success_sels},
            },
        ]
    )

    return apply_domain_overrides(steps, p, profile)
