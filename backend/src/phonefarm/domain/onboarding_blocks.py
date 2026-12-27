"""Unified Assistive Onboarding & Registration Block Compiler (`adaptive_web_register`).

Compiles a single modular Graph FSM onboarding pipeline shared across `google.com`, `ya.ru`,
`proton.me`, and arbitrary web services (Track 09 .. Track 12), supporting:
- Instant active-session skip (`session_policy == "skip_if_active"`).
- Pre-persistence of generated passwords in PostgreSQL `EntityVaultDB` with runtime
  `credential_binding` (no plaintext passwords baked into YAML blueprints).
- Identity (`first_name`, `last_name`), `username`, and dual `password` entry with
  `verify_text_applied=True` Gboard post-checks.
- Strict Human-in-the-Loop (`pause_for_operator`) handoff on any SMS / OTP / CAPTCHA gate.
- Paired-selector propagation + `DomainProfileSpec.step_overrides` injection from `EntityVaultDB`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from phonefarm.domain.entity_vault import (
    DomainProfileSpec,
    EntityVaultDB,
    OnboardingPersona,
    _generic_domain_profile,
    generate_strong_onboarding_password,
    load_builtin_domain_profiles,
    normalize_service_domain,
)

_BLOCK_EXIT = "__block_exit__"

OverrideApplier = Callable[
    [list[dict[str, Any]], str, DomainProfileSpec],
    list[dict[str, Any]],
]

_HUMAN_GATE_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "Verify you are human"},
    {"text_contains": "Подтвердите"},
    {"text_contains": "Код подтверждения"},
    {"text_contains": "SMS"},
    {"resource_id": "recaptcha-anchor"},
    {"resource_id": "hcaptcha"},
    {"resource_id": "otp_input"},
]


def _resolve_reg_profile(
    url_or_domain: str,
    entity_vault: EntityVaultDB | None,
) -> DomainProfileSpec:
    norm = normalize_service_domain(url_or_domain)
    fallback = _generic_domain_profile(norm)
    if entity_vault is not None:
        loaded = entity_vault.get_domain_profile(norm)
    else:
        builtin = load_builtin_domain_profiles()
        loaded = builtin.get(norm) or fallback

    updates: dict[str, Any] = {}
    for field_name in (
        "entry_register_button_selectors",
        "first_name_input_selectors",
        "last_name_input_selectors",
        "register_username_input_selectors",
        "register_password_input_selectors",
        "register_password_confirm_selectors",
        "register_next_button_selectors",
        "register_submit_button_selectors",
        "register_terms_selectors",
        "logged_in_selectors",
    ):
        if not getattr(loaded, field_name):
            updates[field_name] = list(getattr(fallback, field_name))
    if not loaded.default_register_url:
        updates["default_register_url"] = fallback.default_register_url
    if updates:
        return loaded.model_copy(update=updates)
    return loaded


def _paired_selectors(
    base: list[dict[str, Any]],
    profile: DomainProfileSpec,
    *paired_suffixes: str,
) -> list[dict[str, Any]]:
    """Prepend learned selector overrides across paired sensor/actuator steps (e.g. wait + type)."""
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sfx in paired_suffixes:
        ov = profile.step_overrides.get(sfx)
        if isinstance(ov, dict) and isinstance(ov.get("selector"), dict):
            cand = dict(ov["selector"])
            key = json.dumps(cand, ensure_ascii=False, sort_keys=True)
            if key not in seen:
                seen.add(key)
                merged.append(cand)
    for item in base:
        key = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if key not in seen:
            seen.add(key)
            merged.append(dict(item))
    return merged


def build_adaptive_web_register_steps(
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
    """Compile `adaptive_web_register` into a Graph FSM step list for `ScenarioRunner`."""
    p = block_id
    raw_url = (
        params.get("register_url") or "https://accounts.google.com/signup?hl=ru"
    ).strip() or "https://accounts.google.com/signup?hl=ru"
    domain = normalize_service_domain(raw_url)
    profile = _resolve_reg_profile(raw_url, entity_vault)

    first_name_val = (params.get("first_name") or "Алексей").strip() or "Алексей"
    last_name_val = (params.get("last_name") or "Смирнов").strip() or "Смирнов"
    raw_username = (params.get("username") or "alexey.assist.2026").strip() or "alexey.assist.2026"
    username_for_input = (
        raw_username.split("@", 1)[0]
        if profile.email_suffix and "@" in raw_username
        else raw_username
    )
    raw_pwd = (params.get("password") or "").strip()
    has_explicit_pwd = bool(raw_pwd) and raw_pwd.lower() not in (
        "введитепарольвдашборде",
        "changeme",
        "<password>",
    )

    if entity_vault is not None and domain != "generic":
        existing_cred = entity_vault.get_credentials("*", domain, include_wildcard_fallback=False)
        if has_explicit_pwd or existing_cred is None or not existing_cred.password.strip():
            entity_vault.prepare_onboarding_credentials(
                device_id="*",
                service_domain=domain,
                persona=OnboardingPersona(
                    first_name=first_name_val,
                    last_name=last_name_val,
                    username_seed=username_for_input,
                ),
                password=raw_pwd if has_explicit_pwd else "",
            )
        yaml_pwd_val = raw_pwd if has_explicit_pwd else ""
    else:
        yaml_pwd_val = raw_pwd if has_explicit_pwd else generate_strong_onboarding_password()

    url_var = allocate_var(variables, p, "register_url", raw_url, force_namespace=True)
    fname_var = allocate_var(variables, p, "first_name", first_name_val, force_namespace=True)
    lname_var = allocate_var(variables, p, "last_name", last_name_val, force_namespace=True)
    uname_var = allocate_var(variables, p, "username", username_for_input, force_namespace=True)
    pwd_var = allocate_var(variables, p, "password", yaml_pwd_val, force_namespace=True)

    url_ref = f"{{{{{url_var}}}}}"
    fname_ref = f"{{{{{fname_var}}}}}"
    lname_ref = f"{{{{{lname_var}}}}}"
    uname_ref = f"{{{{{uname_var}}}}}"
    pwd_ref = f"{{{{{pwd_var}}}}}"

    resolved_title = block_title.strip() or f"{service_icon} Ассистивная регистрация ({domain})"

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
                    f"Подтвердить создание аккаунта или активную постоянную сессию на {domain}"
                ),
            }
        return meta_obj

    entry_reg_sels = _paired_selectors(
        profile.entry_register_button_selectors,
        profile,
        "tap_entry_register",
    )
    fname_sels = _paired_selectors(
        profile.first_name_input_selectors,
        profile,
        "wait_first_name",
        "type_first_name",
    )
    lname_sels = _paired_selectors(
        profile.last_name_input_selectors,
        profile,
        "type_last_name",
    )
    id_next_sels = _paired_selectors(
        profile.register_next_button_selectors,
        profile,
        "tap_identity_next",
    )
    uname_sels = _paired_selectors(
        profile.register_username_input_selectors,
        profile,
        "wait_reg_username",
        "type_reg_username",
    )
    uname_next_sels = _paired_selectors(
        profile.register_next_button_selectors,
        profile,
        "tap_username_next",
    )
    pwd_sels = _paired_selectors(
        profile.register_password_input_selectors,
        profile,
        "wait_reg_password",
        "type_reg_password",
    )
    pwd2_sels = _paired_selectors(
        profile.register_password_confirm_selectors,
        profile,
        "type_reg_password_confirm",
    )
    submit_sels = _paired_selectors(
        profile.register_submit_button_selectors,
        profile,
        "scroll_to_reg_submit",
        "tap_reg_submit",
    )
    terms_sels = _paired_selectors(
        profile.register_terms_selectors,
        profile,
        "tap_accept_terms",
    )
    logged_in_sels = _paired_selectors(
        profile.logged_in_selectors,
        profile,
        "verify_registered_session",
    )

    first_form_step = (
        f"{p}__wait_first_name"
        if profile.requires_identity_step
        else f"{p}__wait_reg_username"
    )
    direct_input_target = (
        f"{p}__type_first_name"
        if profile.requires_identity_step
        else f"{p}__type_reg_username"
    )
    direct_input_selectors = fname_sels if profile.requires_identity_step else uname_sels

    entry_cases: list[dict[str, Any]] = []
    if session_policy == "skip_if_active" and logged_in_sels:
        entry_cases.append(
            {
                "label": "Сессия уже активна -> Пропустить регистрацию",
                "selector": {"any_of": logged_in_sels},
                "goto": f"{p}__verify_registered_session",
            }
        )
    if direct_input_selectors:
        entry_cases.append(
            {
                "label": "Анкета регистрации уже открыта",
                "selector": {"any_of": direct_input_selectors},
                "goto": direct_input_target,
            }
        )
    if entry_reg_sels:
        entry_cases.append(
            {
                "label": "Нажать кнопку начала регистрации",
                "selector": {"any_of": entry_reg_sels},
                "goto": f"{p}__tap_entry_register",
            }
        )

    open_step: dict[str, Any] = {
        **_meta(f"Открыть регистрацию {domain}"),
        "id": f"{p}__open_register",
        "action": "launch_app",
        "package": "com.android.chrome",
        "screen_hint": url_ref,
    }
    if not yaml_pwd_val and domain != "generic":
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
            **_meta(f"Развилка старта регистрации ({domain})"),
            "id": f"{p}__branch_entry",
            "action": "branch_on_element",
            "timeout_ms": 2200,
            "cases": entry_cases,
            "default_goto": f"{p}__tap_entry_register",
            "default_label": "Переход к кнопке регистрации",
        },
        {
            **_meta(f"Нажать кнопку создания аккаунта ({domain})"),
            "id": f"{p}__tap_entry_register",
            "action": "human_tap",
            "branch_only": True,
            "next_step_id": first_form_step,
            "timeout_ms": 6000,
            "selector": {"any_of": entry_reg_sels},
        },
    ]

    if profile.requires_identity_step:
        steps.extend(
            [
                {
                    **_meta(f"Дождаться поля Имени ({domain})"),
                    "id": f"{p}__wait_first_name",
                    "action": "wait_for_element",
                    "timeout_ms": 12000,
                    "selector": {"any_of": fname_sels},
                },
                {
                    **_meta("Ввести Имя по Gboard"),
                    "id": f"{p}__type_first_name",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"any_of": fname_sels},
                    "text": fname_ref,
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 120,
                    },
                },
                {
                    **_meta("Ввести Фамилию по Gboard"),
                    "id": f"{p}__type_last_name",
                    "action": "human_type",
                    "optional": True,
                    "timeout_ms": 8000,
                    "selector": {"any_of": lname_sels},
                    "text": lname_ref,
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 120,
                    },
                },
                {
                    **_meta("Скрыть клавиатуру после имени"),
                    "id": f"{p}__hide_kbd_identity",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Перейти от имени к выбору логина"),
                    "id": f"{p}__tap_identity_next",
                    "action": "human_tap",
                    "timeout_ms": 8000,
                    "selector": {"any_of": id_next_sels},
                },
            ]
        )

    steps.extend(
        [
            {
                **_meta(f"Дождаться поля логина ({domain})"),
                "id": f"{p}__wait_reg_username",
                "action": "wait_for_element",
                "timeout_ms": 12000,
                "selector": {"any_of": uname_sels},
            },
            {
                **_meta("Ввести желаемый логин по Gboard"),
                "id": f"{p}__type_reg_username",
                "action": "human_type",
                "timeout_ms": 10000,
                "selector": {"any_of": uname_sels},
                "text": uname_ref,
                "post_check": {
                    "require_editable": True,
                    "verify_text_applied": True,
                    "settle_ms": 120,
                },
            },
            {
                **_meta("Скрыть клавиатуру после логина"),
                "id": f"{p}__hide_kbd_username",
                "action": "press_key",
                "key": "back",
            },
        ]
    )

    if profile.requires_username_next_step:
        steps.append(
            {
                **_meta("Подтвердить выбор логина («Далее»)"),
                "id": f"{p}__tap_username_next",
                "action": "human_tap",
                "timeout_ms": 8000,
                "selector": {"any_of": uname_next_sels},
            }
        )

    steps.extend(
        [
            {
                **_meta(f"Дождаться поля создания пароля ({domain})"),
                "id": f"{p}__wait_reg_password",
                "action": "wait_for_element",
                "timeout_ms": 12000,
                "selector": {"any_of": pwd_sels},
            },
            {
                **_meta("Ввести новый пароль по Gboard"),
                "id": f"{p}__type_reg_password",
                "action": "human_type",
                "timeout_ms": 10000,
                "selector": {"any_of": pwd_sels},
                "text": pwd_ref,
                "post_check": {
                    "require_editable": True,
                    "verify_text_applied": True,
                    "settle_ms": 120,
                },
            },
        ]
    )

    if profile.requires_password_confirm:
        steps.append(
            {
                **_meta("Повторить пароль для подтверждения"),
                "id": f"{p}__type_reg_password_confirm",
                "action": "human_type",
                "optional": True,
                "timeout_ms": 6000,
                "selector": {"any_of": pwd2_sels},
                "text": pwd_ref,
                "post_check": {
                    "require_editable": True,
                    "verify_text_applied": True,
                    "settle_ms": 120,
                },
            }
        )

    steps.extend(
        [
            {
                **_meta("Скрыть клавиатуру перед отправкой анкеты"),
                "id": f"{p}__hide_kbd_reg_pwd",
                "action": "press_key",
                "key": "back",
            },
            {
                **_meta("Прокрутить к кнопке завершения анкеты"),
                "id": f"{p}__scroll_to_reg_submit",
                "action": "scroll_to_element",
                "optional": True,
                "direction": "up",
                "max_swipes": 2,
                "distance_ratio": 0.34,
                "selector": {"any_of": submit_sels},
            },
            {
                **_meta(f"Отправить анкету регистрации ({domain})"),
                "id": f"{p}__tap_reg_submit",
                "action": "human_tap",
                "timeout_ms": 8000,
                "selector": {"any_of": submit_sels},
            },
            {
                **_meta(
                    f"Развилка после анкеты: Сессия / Условия / Проверка человеком ({domain})"
                ),
                "id": f"{p}__branch_post_submit",
                "action": "branch_on_element",
                "timeout_ms": 2000,
                "cases": [
                    {
                        "label": "Кабинет уже открыт -> Подтвердить сессию",
                        "selector": {"any_of": logged_in_sels},
                        "goto": f"{p}__verify_registered_session",
                    },
                    {
                        "label": "Экран принятия условий сервиса",
                        "selector": {"any_of": terms_sels},
                        "goto": f"{p}__tap_accept_terms",
                    },
                    {
                        "label": "Рубеж проверки человеком (SMS / Код / CAPTCHA) -> Пауза HITL",
                        "selector": {"any_of": _HUMAN_GATE_SELECTORS},
                        "goto": f"{p}__pause_human_verification",
                    },
                ],
                "default_goto": f"{p}__pause_human_verification",
                "default_label": "Защитный шаг (SMS / Код / CAPTCHA) -> Пауза для человека (HITL)",
            },
            {
                **_meta(f"👤 Пауза для человека: Подтверждение регистрации ({domain})"),
                "id": f"{p}__pause_human_verification",
                "action": "pause_for_operator",
                "branch_only": True,
                "next_step_id": f"{p}__branch_after_human",
                "message": (
                    f"Сервис {domain} запросил подтверждение человеком (SMS-код, Email-код или "
                    "защитный виджет). Логин и пароль уже сохранены в PostgreSQL EntityVaultDB. "
                    "Выполните подтверждение один раз в окне смартфона и нажмите «▶ Продолжить»."
                ),
            },
            {
                **_meta(f"Развилка после подтверждения человеком ({domain})"),
                "id": f"{p}__branch_after_human",
                "action": "branch_on_element",
                "branch_only": True,
                "timeout_ms": 1800,
                "cases": [
                    {
                        "label": "Сессия уже открыта",
                        "selector": {"any_of": logged_in_sels},
                        "goto": f"{p}__verify_registered_session",
                    }
                ],
                "default_goto": f"{p}__tap_accept_terms",
                "default_label": "Принять финальные условия сервиса",
            },
            {
                **_meta(f"Принять условия сервиса ({domain})"),
                "id": f"{p}__tap_accept_terms",
                "action": "human_tap",
                "branch_only": True,
                "next_step_id": f"{p}__verify_registered_session",
                "timeout_ms": 6000,
                "selector": {"any_of": terms_sels},
            },
            {
                **_meta(
                    f"Подтвердить закрепление сессии ({domain})",
                    with_verification=True,
                ),
                "id": f"{p}__verify_registered_session",
                "action": "assert_element",
                "timeout_ms": 15000,
                "next_step_id": _BLOCK_EXIT,
                "selector": {"any_of": logged_in_sels},
            },
        ]
    )

    return apply_domain_overrides(steps, p, profile)
