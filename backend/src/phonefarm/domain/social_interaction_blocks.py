"""Hands-Free Web & Social Interaction Block Compiler (`hands_free_web_actions`, Track 11).

Compiles accessible hands-free actions for arbitrary websites, blogs (WordPress), news feeds,
and community portals:
1. `feed_scroll_and_read` — smooth Bezier feed scrolling with optional `focus_topic` stop.
2. `leave_like` — idempotent Like action (skips tapping when already liked).
3. `leave_reaction` — leaves any reaction (`🔥`, `❤️`, `👍`, `👏`, etc.) directly or via
   `human_long_press` reaction-picker tray.
4. `write_and_post_comment` — types comment via biometric Gboard (`verify_text_applied=True`),
   auto-fills WordPress guest `#author` / `#email` from `EntityVaultDB`, submits, and hands off
   any anti-spam challenge cleanly to `pause_for_operator` (`paused_operator`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from phonefarm.domain.entity_vault import (
    DomainProfileSpec,
    EntityVaultDB,
    _generic_domain_profile,
    normalize_service_domain,
)
from phonefarm.domain.onboarding_blocks import OverrideApplier, _paired_selectors
from phonefarm.domain.scenario import ScenarioValidationError

_BLOCK_EXIT = "__block_exit__"

_ALREADY_LIKED_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "Вам нравится"},
    {"text_contains": "Liked"},
    {"content_desc": "Unlike"},
    {"content_desc": "Убрать лайк"},
]

_DEFAULT_LIKE_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "post-like-button"},
    {"resource_id": "like-button"},
    {"resource_id": "wp-ulike-btn"},
    {"class_name": "android.widget.Button", "text": "Нравится"},
    {"class_name": "android.widget.Button", "text": "Like"},
    {"content_desc": "Нравится"},
    {"content_desc": "Like"},
]

_DEFAULT_REACTION_TRIGGER_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "post-reaction-trigger"},
    {"resource_id": "reaction-button"},
    {"text_contains": "Добавить реакцию"},
    {"text_contains": "Add reaction"},
    {"content_desc": "Добавить реакцию"},
    {"content_desc": "Add reaction"},
    {"text": "Реакция"},
]

_DEFAULT_COMMENT_INPUT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "comment"},
    {"resource_id": "comment-input"},
    {"resource_id": "reply-textarea"},
    {"class_name": "android.widget.EditText", "content_desc": "Комментарий"},
    {"class_name": "android.widget.EditText", "content_desc": "Comment"},
    {"class_name": "android.widget.EditText", "text_contains": "Комментарий"},
    {"class_name": "android.widget.EditText", "text_contains": "Write a comment"},
]

_DEFAULT_COMMENT_AUTHOR_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "author"},
    {"resource_id": "comment-author"},
    {"class_name": "android.widget.EditText", "content_desc": "Имя"},
    {"class_name": "android.widget.EditText", "content_desc": "Name"},
]

_DEFAULT_COMMENT_EMAIL_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "email"},
    {"resource_id": "comment-email"},
    {"class_name": "android.widget.EditText", "content_desc": "Email"},
    {"class_name": "android.widget.EditText", "content_desc": "E-mail"},
]

_DEFAULT_COMMENT_SUBMIT_SELECTORS: list[dict[str, Any]] = [
    {"resource_id": "submit"},
    {"resource_id": "comment-submit"},
    {"class_name": "android.widget.Button", "text_contains": "Отправить комментарий"},
    {"class_name": "android.widget.Button", "text_contains": "Post Comment"},
    {"class_name": "android.widget.Button", "text_contains": "Опубликовать"},
    {"class_name": "android.widget.Button", "text": "Отправить"},
]

_SOCIAL_HUMAN_GATE_SELECTORS: list[dict[str, Any]] = [
    {"text_contains": "Verify you are human"},
    {"resource_id": "turnstile-widget"},
    {"resource_id": "recaptcha-anchor"},
    {"resource_id": "hcaptcha"},
]


def _resolve_active_url_and_domain(
    raw_target_url: str,
    variables: dict[str, str],
) -> tuple[bool, str, str]:
    """Return `(should_navigate, effective_url, normalized_domain)` supporting `current` tab."""
    cleaned = (raw_target_url or "").strip()
    if cleaned and cleaned.lower() not in ("current", "same", "<current>"):
        return True, cleaned, normalize_service_domain(cleaned)

    # Inherit active page URL/domain from any preceding block in the same pipeline
    for key in reversed(list(variables.keys())):
        if key.endswith(("__target_url", "__site_url", "__login_url", "__register_url")):
            val = variables[key].strip()
            if val and val.lower() not in ("current", "same", "<current>"):
                return False, val, normalize_service_domain(val)
    return False, "", "generic"


def _resolve_social_profile(
    domain: str,
    entity_vault: EntityVaultDB | None,
) -> DomainProfileSpec:
    if entity_vault is not None and domain != "generic":
        return entity_vault.get_domain_profile(domain)
    return _generic_domain_profile(domain)


def build_hands_free_social_action_steps(
    *,
    action_id: str,
    block_id: str,
    block_title: str,
    service_id: str,
    service_icon: str,
    fault_policy: str,
    ai_enabled: bool,
    params: dict[str, str],
    variables: dict[str, str],
    allocate_var: Callable[..., str],
    apply_domain_overrides: OverrideApplier,
    entity_vault: EntityVaultDB | None = None,
) -> list[dict[str, Any]]:
    """Compile a `hands_free_web_actions` block into Graph FSM steps."""
    p = block_id
    should_nav, eff_url, domain = _resolve_active_url_and_domain(
        params.get("target_url", "current"),
        variables,
    )
    profile = _resolve_social_profile(domain, entity_vault)

    def _meta(title: str, *, goal_ru: str = "") -> dict[str, Any]:
        m: dict[str, Any] = {
            "title": title,
            "block_id": p,
            "block_title": block_title.strip() or f"{service_icon} {title}",
            "service_id": service_id,
            "fault_policy": fault_policy,
        }
        if domain != "generic":
            m["service_domain"] = domain
        if goal_ru:
            m["block_verification"] = {
                "kind": "deterministic_and_ai" if ai_enabled else "deterministic",
                "goal_ru": goal_ru,
            }
        return m

    steps: list[dict[str, Any]] = []
    if should_nav and eff_url:
        url_var = allocate_var(variables, p, "target_url", eff_url, force_namespace=True)
        steps.append(
            {
                **_meta(f"Открыть страницу {domain}"),
                "id": f"{p}__open_target_page",
                "action": "launch_app",
                "package": "com.android.chrome",
                "screen_hint": f"{{{{{url_var}}}}}",
            }
        )

    if action_id == "feed_scroll_and_read":
        raw_swipes = (params.get("scroll_swipes") or "3").strip()
        try:
            swipes = max(1, min(10, int(raw_swipes)))
        except ValueError:
            swipes = 3
        direction = (params.get("direction") or "up").strip().lower()
        if direction not in ("up", "down"):
            direction = "up"
        focus_topic = (params.get("focus_topic") or "").strip()

        if focus_topic:
            topic_var = allocate_var(variables, p, "focus_topic", focus_topic, force_namespace=True)
            topic_ref = f"{{{{{topic_var}}}}}"
            topic_sels = _paired_selectors(
                [{"text_contains": topic_ref}, {"content_desc": topic_ref}],
                profile,
                "scroll_to_topic",
                "verify_topic_visible",
            )
            steps.extend(
                [
                    {
                        **_meta(f"Прокрутить ленту до темы «{focus_topic[:24]}»"),
                        "id": f"{p}__scroll_to_topic",
                        "action": "scroll_to_element",
                        "direction": direction,
                        "max_swipes": max(2, swipes),
                        "distance_ratio": 0.44,
                        "tap_when_found": False,
                        "selector": {"any_of": topic_sels},
                    },
                    {
                        **_meta(
                            f"Подтвердить публикацию по теме «{focus_topic[:24]}»",
                            goal_ru=f"Найти в ленте материал по теме «{focus_topic}»",
                        ),
                        "id": f"{p}__verify_topic_visible",
                        "action": "assert_element",
                        "timeout_ms": 8000,
                        "next_step_id": _BLOCK_EXIT,
                        "selector": {"any_of": topic_sels},
                    },
                ]
            )
        else:
            for idx in range(swipes):
                is_last = idx == swipes - 1
                sw_step: dict[str, Any] = {
                    **_meta(
                        f"Плавный скролл ленты ({idx + 1}/{swipes})",
                        goal_ru="Выполнить плавный просмотр ленты сайта" if is_last else "",
                    ),
                    "id": f"{p}__feed_swipe_{idx + 1}",
                    "action": "human_swipe",
                    "direction": direction,
                    "distance_ratio": 0.45,
                }
                if is_last:
                    sw_step["next_step_id"] = _BLOCK_EXIT
                steps.append(sw_step)
        return apply_domain_overrides(steps, p, profile)

    if action_id == "leave_like":
        hint = (params.get("target_hint") or "Нравится").strip() or "Нравится"
        base_like_sels = list(_DEFAULT_LIKE_SELECTORS)
        if hint not in ("Нравится", "Like"):
            base_like_sels.insert(0, {"text_contains": hint})
        like_sels = _paired_selectors(
            base_like_sels,
            profile,
            "scroll_to_like",
            "tap_like_button",
        )
        verify_like_sels = _paired_selectors(
            [*_ALREADY_LIKED_SELECTORS, *like_sels],
            profile,
            "verify_liked",
        )
        steps.extend(
            [
                {
                    **_meta("Развилка: Лайк уже поставлен?"),
                    "id": f"{p}__branch_already_liked",
                    "action": "branch_on_element",
                    "timeout_ms": 1100,
                    "cases": [
                        {
                            "label": "Лайк уже активен -> Не снимать повторным нажатием",
                            "selector": {"any_of": _ALREADY_LIKED_SELECTORS},
                            "goto": f"{p}__verify_liked",
                        }
                    ],
                    "default_goto": f"{p}__scroll_to_like",
                    "default_label": "Поставить лайк",
                },
                {
                    **_meta("Прокрутить к кнопке «Нравится / Like»"),
                    "id": f"{p}__scroll_to_like",
                    "action": "scroll_to_element",
                    "optional": True,
                    "direction": "up",
                    "max_swipes": 2,
                    "distance_ratio": 0.35,
                    "selector": {"any_of": like_sels},
                },
                {
                    **_meta("Нажать кнопку «Нравится / Like»"),
                    "id": f"{p}__tap_like_button",
                    "action": "human_tap",
                    "timeout_ms": 8000,
                    "selector": {"any_of": like_sels},
                },
                {
                    **_meta(
                        "Подтвердить поставленный лайк",
                        goal_ru="Подтвердить активный лайк на публикации",
                    ),
                    "id": f"{p}__verify_liked",
                    "action": "assert_element",
                    "timeout_ms": 8000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {"any_of": verify_like_sels},
                },
            ]
        )
        return apply_domain_overrides(steps, p, profile)

    if action_id == "leave_reaction":
        reaction_val = (params.get("reaction") or "🔥").strip() or "🔥"
        react_var = allocate_var(variables, p, "reaction", reaction_val, force_namespace=True)
        react_ref = f"{{{{{react_var}}}}}"

        trigger_sels = _paired_selectors(
            _DEFAULT_REACTION_TRIGGER_SELECTORS,
            profile,
            "open_reaction_picker",
        )
        chip_sels = _paired_selectors(
            [
                {"text": react_ref},
                {"content_desc": f"Реакция {reaction_val}"},
                {"content_desc": react_ref},
                {"text_contains": react_ref},
            ],
            profile,
            "tap_reaction_chip",
        )
        verify_react_sels = _paired_selectors(
            [
                {"text_contains": react_ref},
                {"content_desc": react_ref},
            ],
            profile,
            "verify_reaction_applied",
        )
        steps.extend(
            [
                {
                    **_meta(f"Развилка палитры реакций ({reaction_val})"),
                    "id": f"{p}__branch_reaction_mode",
                    "action": "branch_on_element",
                    "timeout_ms": 1100,
                    "cases": [
                        {
                            "label": f"Реакция {reaction_val} уже видна -> Нажать сразу",
                            "selector": {"any_of": chip_sels},
                            "goto": f"{p}__tap_reaction_chip",
                        }
                    ],
                    "default_goto": f"{p}__open_reaction_picker",
                    "default_label": "Удерживать кнопку реакций для открытия палитры",
                },
                {
                    **_meta("Открыть палитру реакций долгим удержанием"),
                    "id": f"{p}__open_reaction_picker",
                    "action": "human_long_press",
                    "branch_only": True,
                    "duration_ms": 620,
                    "next_step_id": f"{p}__tap_reaction_chip",
                    "selector": {"any_of": trigger_sels},
                },
                {
                    **_meta(f"Выбрать реакцию «{reaction_val}»"),
                    "id": f"{p}__tap_reaction_chip",
                    "action": "human_tap",
                    "timeout_ms": 8000,
                    "selector": {"any_of": chip_sels},
                },
                {
                    **_meta(
                        f"Подтвердить реакцию «{reaction_val}»",
                        goal_ru=f"Подтвердить установку реакции {reaction_val} на записи",
                    ),
                    "id": f"{p}__verify_reaction_applied",
                    "action": "assert_element",
                    "timeout_ms": 8000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {"any_of": verify_react_sels},
                },
            ]
        )
        return apply_domain_overrides(steps, p, profile)

    if action_id == "write_and_post_comment":
        comment_val = (
            params.get("comment_text") or "Спасибо за полезный материал!"
        ).strip() or "Спасибо за полезный материал!"
        author_val = (params.get("author_name") or "Алексей Смирнов").strip() or "Алексей Смирнов"
        raw_email = (params.get("author_email") or "auto").strip()
        if not raw_email or raw_email.lower() in ("auto", "<auto>"):
            resolved_email = (
                entity_vault.resolve_preferred_email_for_device("*")
                if entity_vault is not None
                else "alexey.assist.2026@proton.me"
            )
        else:
            resolved_email = raw_email

        c_var = allocate_var(variables, p, "comment_text", comment_val, force_namespace=True)
        a_var = allocate_var(variables, p, "author_name", author_val, force_namespace=True)
        e_var = allocate_var(variables, p, "author_email", resolved_email, force_namespace=True)

        c_ref = f"{{{{{c_var}}}}}"
        a_ref = f"{{{{{a_var}}}}}"
        e_ref = f"{{{{{e_var}}}}}"

        c_in_sels = _paired_selectors(
            _DEFAULT_COMMENT_INPUT_SELECTORS,
            profile,
            "scroll_to_comment_box",
            "type_comment_body",
        )
        a_in_sels = _paired_selectors(
            _DEFAULT_COMMENT_AUTHOR_SELECTORS,
            profile,
            "type_comment_author",
        )
        e_in_sels = _paired_selectors(
            _DEFAULT_COMMENT_EMAIL_SELECTORS,
            profile,
            "type_comment_email",
        )
        c_sub_sels = _paired_selectors(
            _DEFAULT_COMMENT_SUBMIT_SELECTORS,
            profile,
            "tap_comment_submit",
        )
        c_ver_sels = _paired_selectors(
            [
                {"resource_id": "published-comment-body"},
                {"text_contains": "Опубликовано"},
                {"text_contains": "ожидает модерации"},
                {"text_contains": "awaiting moderation"},
                {"text_contains": c_ref},
            ],
            profile,
            "verify_comment_posted",
        )
        steps.extend(
            [
                {
                    **_meta("Прокрутить к форме комментария"),
                    "id": f"{p}__scroll_to_comment_box",
                    "action": "scroll_to_element",
                    "optional": True,
                    "direction": "up",
                    "max_swipes": 3,
                    "distance_ratio": 0.38,
                    "selector": {"any_of": c_in_sels},
                },
                {
                    **_meta("Набрать текст комментария по Gboard"),
                    "id": f"{p}__type_comment_body",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"any_of": c_in_sels},
                    "text": c_ref,
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 80,
                    },
                },
                {
                    **_meta("Заполнить Имя автора (если форма гостевая)"),
                    "id": f"{p}__type_comment_author",
                    "action": "human_type",
                    "optional": True,
                    "timeout_ms": 700,
                    "selector": {"any_of": a_in_sels},
                    "text": a_ref,
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 60,
                    },
                },
                {
                    **_meta("Заполнить Email автора из БД сущностей (если форма гостевая)"),
                    "id": f"{p}__type_comment_email",
                    "action": "human_type",
                    "optional": True,
                    "timeout_ms": 700,
                    "selector": {"any_of": e_in_sels},
                    "text": e_ref,
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 60,
                    },
                },
                {
                    **_meta("Скрыть клавиатуру Gboard перед отправкой"),
                    "id": f"{p}__hide_kbd_comment",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Опубликовать комментарий"),
                    "id": f"{p}__tap_comment_submit",
                    "action": "human_tap",
                    "timeout_ms": 8000,
                    "selector": {"any_of": c_sub_sels},
                },
                {
                    **_meta("Развилка: Комментарий опубликован или антиспам-проверка?"),
                    "id": f"{p}__branch_comment_post_submit",
                    "action": "branch_on_element",
                    "timeout_ms": 1800,
                    "cases": [
                        {
                            "label": "Комментарий опубликован / на модерации",
                            "selector": {"any_of": c_ver_sels},
                            "goto": f"{p}__verify_comment_posted",
                        },
                        {
                            "label": "Антиспам / CAPTCHA -> Пауза для человека (HITL)",
                            "selector": {"any_of": _SOCIAL_HUMAN_GATE_SELECTORS},
                            "goto": f"{p}__pause_comment_human_gate",
                        },
                    ],
                    "default_goto": f"{p}__pause_comment_human_gate",
                    "default_label": "Передача антиспам-проверки человеку (HITL)",
                },
                {
                    **_meta("👤 Пауза оператора: Подтверждение отправки комментария"),
                    "id": f"{p}__pause_comment_human_gate",
                    "action": "pause_for_operator",
                    "branch_only": True,
                    "next_step_id": f"{p}__verify_comment_posted",
                    "message": (
                        "Сайт запросил антиспам-проверку перед публикацией комментария. "
                        "Подтвердите отправку вручную и нажмите «▶ Продолжить»."
                    ),
                },
                {
                    **_meta(
                        "Подтвердить публикацию комментария",
                        goal_ru="Подтвердить публикацию комментария или приём на модерацию",
                    ),
                    "id": f"{p}__verify_comment_posted",
                    "action": "assert_element",
                    "timeout_ms": 10000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {"any_of": c_ver_sels},
                },
            ]
        )
        return apply_domain_overrides(steps, p, profile)

    raise ScenarioValidationError(
        f"Неизвестное Hands-Free действие «{action_id}» в блоке «{service_id}»"
    )
