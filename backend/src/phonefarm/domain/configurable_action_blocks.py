"""Unified Configurable Action Object (`universal_interaction`, Track 14).

Models user interactions (Like ON/OFF, Subscribe ON/OFF, Watch Stream/Reels Loop x100,
Read Latest Article, Set Reaction, Post Comment, Fill Profile, Explore Site Pages) as a single
configurable action object (`ConfigurableActionSpec`) whose semantics remain identical while
platform button selectors adapt automatically across TikTok, YouTube Shorts, VK Clips, and any
arbitrary website.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.domain.entity_vault import (
    DomainProfileSpec,
    EntityVaultDB,
    _generic_domain_profile,
    normalize_service_domain,
)
from phonefarm.domain.onboarding_blocks import OverrideApplier, _paired_selectors

_BLOCK_EXIT = "__block_exit__"

ToggleStateKind = Literal["on", "off"]
ConfigurableActionType = Literal[
    "toggle_like",
    "toggle_subscribe",
    "watch_stream_loop",
    "read_latest_article",
    "set_reaction",
    "post_comment",
    "fill_profile",
    "explore_site_pages",
]


class PlatformSurfaceSelectors(BaseModel):
    """Per-platform button vocabulary keeping action semantics identical across surfaces."""

    model_config = ConfigDict(extra="forbid")

    surface_key: str
    default_url: str = ""
    like_button: list[dict[str, Any]]
    like_active: list[dict[str, Any]]
    subscribe_button: list[dict[str, Any]]
    subscribe_active: list[dict[str, Any]]
    latest_article: list[dict[str, Any]]
    comment_open: list[dict[str, Any]]
    comment_input: list[dict[str, Any]]
    comment_submit: list[dict[str, Any]]
    profile_open: list[dict[str, Any]]
    page_nav_links: list[dict[str, Any]]


class ConfigurableActionSpec(BaseModel):
    """Unified configurable action object (e.g., light-switch ON/OFF or x100 stream loop)."""

    model_config = ConfigDict(extra="forbid")

    platform_or_url: str = "current"
    action_type: ConfigurableActionType = "toggle_like"
    toggle_state: ToggleStateKind = "on"
    repeat_count: int = Field(default=1, ge=1, le=1000)
    watch_pause_ms: int = Field(default=1200, ge=0, le=60000)
    payload_text: str = ""
    display_name: str = "Алексей Смирнов"
    bio: str = ""
    city: str = ""


_GENERIC_LIKE_ACTIVE: list[dict[str, Any]] = [
    {"content_desc": "Liked"},
    {"content_desc": "Unlike"},
    {"content_desc": "Убрать лайк"},
    {"content_desc": "Нравится: включено"},
    {"text_contains": "Вам нравится"},
    {"text": "Liked"},
]

_GENERIC_LIKE_BUTTON: list[dict[str, Any]] = [
    {"resource_id": "tiktok_like_icon"},
    {"resource_id": "like-button"},
    {"resource_id": "post-like-button"},
    {"resource_id": "wp-ulike-btn"},
    {"resource_id": "reel_like_button"},
    {"content_desc": "Like video"},
    {"content_desc": "Like"},
    {"content_desc": "Нравится"},
    {"class_name": "android.widget.Button", "text": "Нравится"},
    {"class_name": "android.widget.Button", "text": "Like"},
]

_GENERIC_SUBSCRIBE_ACTIVE: list[dict[str, Any]] = [
    {"text": "Подписки"},
    {"text": "Вы подписаны"},
    {"text": "Following"},
    {"text": "Subscribed"},
    {"content_desc": "Отписаться"},
    {"content_desc": "Unsubscribe"},
]

_GENERIC_SUBSCRIBE_BUTTON: list[dict[str, Any]] = [
    {"resource_id": "subscribe-button"},
    {"resource_id": "follow-button"},
    {"text": "Подписаться"},
    {"text": "Follow"},
    {"text": "Subscribe"},
    {"content_desc": "Подписаться"},
    {"content_desc": "Follow"},
    {"content_desc": "Subscribe"},
]

_GENERIC_LATEST_ARTICLE: list[dict[str, Any]] = [
    {"resource_id": "latest-article-link"},
    {"resource_id": "post-title-link"},
    {"text_contains": "Читать далее"},
    {"text_contains": "Read more"},
    {"text_contains": "Подробнее"},
    {"content_desc": "Статья"},
    {"content_desc": "Article"},
]

_GENERIC_COMMENT_OPEN: list[dict[str, Any]] = [
    {"resource_id": "tiktok_comment_icon"},
    {"resource_id": "open-comments-btn"},
    {"content_desc": "Comments"},
    {"content_desc": "Комментарии"},
]

_GENERIC_COMMENT_INPUT: list[dict[str, Any]] = [
    {"resource_id": "comment"},
    {"resource_id": "comment-input"},
    {"resource_id": "reply-textarea"},
    {"class_name": "android.widget.EditText", "content_desc": "Комментарий"},
    {"class_name": "android.widget.EditText", "content_desc": "Comment"},
    {"class_name": "android.widget.EditText", "text_contains": "Комментарий"},
    {"class_name": "android.widget.EditText", "text_contains": "Add comment"},
    {"class_name": "android.widget.EditText", "text_contains": "Write a comment"},
]

_GENERIC_COMMENT_SUBMIT: list[dict[str, Any]] = [
    {"resource_id": "submit"},
    {"resource_id": "comment-submit"},
    {"resource_id": "send-comment-btn"},
    {"class_name": "android.widget.Button", "text_contains": "Отправить"},
    {"class_name": "android.widget.Button", "text_contains": "Опубликовать"},
    {"class_name": "android.widget.Button", "text_contains": "Post"},
    {"content_desc": "Send comment"},
    {"content_desc": "Отправить комментарий"},
]

_GENERIC_PROFILE_OPEN: list[dict[str, Any]] = [
    {"resource_id": "profile-tab"},
    {"resource_id": "edit-profile-btn"},
    {"text": "Профиль"},
    {"text": "Мой профиль"},
    {"text_contains": "Редактировать профиль"},
    {"text_contains": "Edit profile"},
    {"text": "Profile"},
]

_GENERIC_PAGE_NAV_LINKS: list[dict[str, Any]] = [
    {"resource_id": "site-nav-link"},
    {"resource_id": "menu-item-link"},
    {"text_contains": "Раздел"},
    {"text": "О сайте"},
    {"text": "О нас"},
    {"text": "Статьи"},
    {"text": "Блог"},
    {"text": "Каталог"},
    {"text": "Контакты"},
    {"text": "About"},
    {"text": "Blog"},
    {"text": "Articles"},
]

_PLATFORM_SURFACES: dict[str, PlatformSurfaceSelectors] = {
    "tiktok": PlatformSurfaceSelectors(
        surface_key="tiktok",
        default_url="https://www.tiktok.com/foryou",
        like_button=[
            {"resource_id": "tiktok_like_icon"},
            {"content_desc": "Like video"},
            {"content_desc": "Like"},
            {"content_desc": "Нравится"},
            *_GENERIC_LIKE_BUTTON,
        ],
        like_active=_GENERIC_LIKE_ACTIVE,
        subscribe_button=_GENERIC_SUBSCRIBE_BUTTON,
        subscribe_active=_GENERIC_SUBSCRIBE_ACTIVE,
        latest_article=_GENERIC_LATEST_ARTICLE,
        comment_open=_GENERIC_COMMENT_OPEN,
        comment_input=_GENERIC_COMMENT_INPUT,
        comment_submit=_GENERIC_COMMENT_SUBMIT,
        profile_open=_GENERIC_PROFILE_OPEN,
        page_nav_links=_GENERIC_PAGE_NAV_LINKS,
    ),
    "youtube_shorts": PlatformSurfaceSelectors(
        surface_key="youtube_shorts",
        default_url="https://m.youtube.com/shorts",
        like_button=[
            {"resource_id": "reel_like_button"},
            {"content_desc": "like this video"},
            *_GENERIC_LIKE_BUTTON,
        ],
        like_active=_GENERIC_LIKE_ACTIVE,
        subscribe_button=_GENERIC_SUBSCRIBE_BUTTON,
        subscribe_active=_GENERIC_SUBSCRIBE_ACTIVE,
        latest_article=_GENERIC_LATEST_ARTICLE,
        comment_open=_GENERIC_COMMENT_OPEN,
        comment_input=_GENERIC_COMMENT_INPUT,
        comment_submit=_GENERIC_COMMENT_SUBMIT,
        profile_open=_GENERIC_PROFILE_OPEN,
        page_nav_links=_GENERIC_PAGE_NAV_LINKS,
    ),
    "vk_clips": PlatformSurfaceSelectors(
        surface_key="vk_clips",
        default_url="https://m.vk.com/clips",
        like_button=_GENERIC_LIKE_BUTTON,
        like_active=_GENERIC_LIKE_ACTIVE,
        subscribe_button=_GENERIC_SUBSCRIBE_BUTTON,
        subscribe_active=_GENERIC_SUBSCRIBE_ACTIVE,
        latest_article=_GENERIC_LATEST_ARTICLE,
        comment_open=_GENERIC_COMMENT_OPEN,
        comment_input=_GENERIC_COMMENT_INPUT,
        comment_submit=_GENERIC_COMMENT_SUBMIT,
        profile_open=_GENERIC_PROFILE_OPEN,
        page_nav_links=_GENERIC_PAGE_NAV_LINKS,
    ),
    "generic_web": PlatformSurfaceSelectors(
        surface_key="generic_web",
        default_url="",
        like_button=_GENERIC_LIKE_BUTTON,
        like_active=_GENERIC_LIKE_ACTIVE,
        subscribe_button=_GENERIC_SUBSCRIBE_BUTTON,
        subscribe_active=_GENERIC_SUBSCRIBE_ACTIVE,
        latest_article=_GENERIC_LATEST_ARTICLE,
        comment_open=_GENERIC_COMMENT_OPEN,
        comment_input=_GENERIC_COMMENT_INPUT,
        comment_submit=_GENERIC_COMMENT_SUBMIT,
        profile_open=_GENERIC_PROFILE_OPEN,
        page_nav_links=_GENERIC_PAGE_NAV_LINKS,
    ),
}


def _resolve_surface_and_navigation(
    raw_target: str,
    variables: dict[str, str],
) -> tuple[PlatformSurfaceSelectors, bool, str, str]:
    """Return `(surface, should_navigate, effective_url, normalized_domain)`."""
    cleaned = (raw_target or "current").strip()
    low = cleaned.lower()

    if low in ("tiktok", "тикток", "тик-ток"):
        surf = _PLATFORM_SURFACES["tiktok"]
        return surf, True, surf.default_url, "tiktok.com"
    if low in ("youtube_shorts", "shorts", "ютуб шортс"):
        surf = _PLATFORM_SURFACES["youtube_shorts"]
        return surf, True, surf.default_url, "youtube.com"
    if low in ("vk_clips", "вк клипы"):
        surf = _PLATFORM_SURFACES["vk_clips"]
        return surf, True, surf.default_url, "vk.com"

    if not cleaned or low in ("current", "same", "<current>"):
        for key in reversed(list(variables.keys())):
            if key.endswith(("__target_url", "__site_url", "__login_url", "__register_url")):
                prev = variables[key].strip()
                if prev and prev.lower() not in ("current", "same", "<current>"):
                    dom = normalize_service_domain(prev)
                    surf_key = "tiktok" if "tiktok" in dom else "generic_web"
                    return _PLATFORM_SURFACES[surf_key], False, prev, dom
        return _PLATFORM_SURFACES["generic_web"], False, "", "generic"

    eff_url = cleaned if cleaned.startswith(("http://", "https://")) else f"https://{cleaned}"
    dom = normalize_service_domain(eff_url)
    surf_key = "tiktok" if "tiktok" in dom else "generic_web"
    return _PLATFORM_SURFACES[surf_key], True, eff_url, dom


def _parse_toggle(raw: str, default: ToggleStateKind = "on") -> ToggleStateKind:
    low = (raw or "").strip().lower()
    if low in ("off", "0", "false", "выкл", "нет", "no"):
        return "off"
    if low in ("on", "1", "true", "вкл", "да", "yes"):
        return "on"
    return default


def _parse_bounded_int(raw: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int((raw or "").strip())))
    except ValueError:
        return default


def build_configurable_interaction_steps(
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
    """Compile `universal_interaction` into Graph FSM steps (using `LoopGateStep` for loops)."""
    p = block_id
    eff_action: str = action_id
    if action_id == "execute_action_object":
        cand = (params.get("action_type") or "toggle_like").strip()
        eff_action = cand if cand else "toggle_like"

    surface, should_nav, eff_url, domain = _resolve_surface_and_navigation(
        params.get("platform_or_url", params.get("target_url", "current")),
        variables,
    )
    profile: DomainProfileSpec = (
        entity_vault.get_domain_profile(domain)
        if entity_vault is not None and domain != "generic"
        else _generic_domain_profile(domain)
    )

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
                **_meta(f"Открыть площадку {domain}"),
                "id": f"{p}__open_surface",
                "action": "launch_app",
                "package": "com.android.chrome",
                "screen_hint": f"{{{{{url_var}}}}}",
            }
        )

    # 1 & 2: Universal State Toggle (`toggle_like` / `toggle_subscribe` — ON/OFF switch)
    if eff_action in ("toggle_like", "toggle_subscribe"):
        is_like = eff_action == "toggle_like"
        desired = _parse_toggle(params.get("toggle_state", "on"), "on")
        label_noun = "Лайк" if is_like else "Подписка"
        active_sels = _paired_selectors(
            surface.like_active if is_like else surface.subscribe_active,
            profile,
            "check_toggle_state",
        )
        btn_sels = _paired_selectors(
            surface.like_button if is_like else surface.subscribe_button,
            profile,
            "tap_toggle_button",
        )
        # When turning OFF, the active state node (`Unlike` / `Liked`) is clickable.
        off_tap_sels = [*active_sels, *btn_sels]

        if desired == "on":
            steps.extend(
                [
                    {
                        **_meta(f"Проверить состояние: {label_noun} уже ВКЛ?"),
                        "id": f"{p}__check_toggle_state",
                        "action": "branch_on_element",
                        "timeout_ms": 900,
                        "cases": [
                            {
                                "label": f"{label_noun} уже ВКЛ -> Не выключать повторным нажатием",
                                "selector": {"any_of": active_sels},
                                "goto": _BLOCK_EXIT,
                            },
                            {
                                "label": f"{label_noun} сейчас ВЫКЛ -> Включить сразу",
                                "selector": {"any_of": btn_sels},
                                "goto": f"{p}__tap_toggle_button",
                            },
                        ],
                        "default_goto": f"{p}__tap_toggle_button",
                        "default_label": f"{label_noun} ВЫКЛ -> Включить",
                    },
                    {
                        **_meta(
                            f"Включить {label_noun} (ВКЛ)",
                            goal_ru=f"Включить состояние «{label_noun}: ВКЛ»",
                        ),
                        "id": f"{p}__tap_toggle_button",
                        "action": "human_tap",
                        "timeout_ms": 7000,
                        "next_step_id": _BLOCK_EXIT,
                        "selector": {"any_of": btn_sels},
                    },
                ]
            )
        else:
            steps.extend(
                [
                    {
                        **_meta(f"Проверить состояние: {label_noun} сейчас ВКЛ?"),
                        "id": f"{p}__check_toggle_state",
                        "action": "branch_on_element",
                        "timeout_ms": 900,
                        "cases": [
                            {
                                "label": f"{label_noun} ВКЛ -> Нажать для выключения (ВЫКЛ)",
                                "selector": {"any_of": active_sels},
                                "goto": f"{p}__tap_toggle_button",
                            }
                        ],
                        "default_goto": _BLOCK_EXIT,
                        "default_label": f"{label_noun} уже ВЫКЛ -> Пропустить",
                    },
                    {
                        **_meta(
                            f"Выключить {label_noun} (ВЫКЛ)",
                            goal_ru=f"Выключить состояние «{label_noun}: ВЫКЛ»",
                        ),
                        "id": f"{p}__tap_toggle_button",
                        "action": "human_tap",
                        "branch_only": True,
                        "timeout_ms": 7000,
                        "next_step_id": _BLOCK_EXIT,
                        "selector": {"any_of": off_tap_sels},
                    },
                ]
            )
        return apply_domain_overrides(steps, p, profile)

    # 3. Watch Stream / Reels Loop (`x1..x500`, e.g., 100 TikTok reels + optional Like each)
    if eff_action == "watch_stream_loop":
        count_int = _parse_bounded_int(params.get("repeat_count", "100"), 100, 1, 1000)
        like_each = _parse_toggle(
            params.get("like_each", params.get("toggle_state", "on")),
            "on",
        )
        pause_ms = _parse_bounded_int(params.get("watch_pause_ms", "1200"), 1200, 0, 60000)
        count_var = allocate_var(variables, p, "repeat_count", str(count_int), force_namespace=True)
        count_ref = f"{{{{{count_var}}}}}"

        active_sels = _paired_selectors(surface.like_active, profile, "reel_check_liked")
        like_sels = _paired_selectors(surface.like_button, profile, "reel_tap_like")

        loop_entry_id = (
            f"{p}__reel_check_liked" if like_each == "on" else f"{p}__reel_swipe_next"
        )
        if like_each == "on":
            steps.extend(
                [
                    {
                        **_meta("Проверить лайк текущего рилса"),
                        "id": f"{p}__reel_check_liked",
                        "action": "branch_on_element",
                        "timeout_ms": 600,
                        "cases": [
                            {
                                "label": "Уже лайкнут -> К следующему рилсу",
                                "selector": {"any_of": active_sels},
                                "goto": f"{p}__reel_swipe_next",
                            },
                            {
                                "label": "Кнопка лайка видна (ВЫКЛ) -> Нажать сразу",
                                "selector": {"any_of": like_sels},
                                "goto": f"{p}__reel_tap_like",
                            },
                        ],
                        "default_goto": f"{p}__reel_tap_like",
                        "default_label": "Поставить лайк рилсу",
                    },
                    {
                        **_meta("Поставить лайк рилсу (ВКЛ)"),
                        "id": f"{p}__reel_tap_like",
                        "action": "human_tap",
                        "optional": True,
                        "timeout_ms": 4000,
                        "selector": {"any_of": like_sels},
                    },
                ]
            )

        steps.extend(
            [
                {
                    **_meta("Свайп к следующему рилсу / публикации"),
                    "id": f"{p}__reel_swipe_next",
                    "action": "human_swipe",
                    "direction": "up",
                    "distance_ratio": 0.58,
                },
                {
                    **_meta(
                        f"🔁 Счетчик потока рилсов ({count_ref} шт.)",
                        goal_ru=f"Просмотреть поток из {count_int} элементов на {domain}",
                    ),
                    "id": f"{p}__reel_loop_gate",
                    "action": "loop_gate",
                    "iterations": count_ref,
                    "watch_pause_ms": pause_ms,
                    "loop_goto": loop_entry_id,
                    "exit_goto": _BLOCK_EXIT,
                },
            ]
        )
        return apply_domain_overrides(steps, p, profile)

    # 4. Read Latest Article on Site
    if eff_action == "read_latest_article":
        swipes = _parse_bounded_int(params.get("read_swipes", "3"), 3, 1, 12)
        art_sels = _paired_selectors(surface.latest_article, profile, "tap_latest_article")
        steps.append(
            {
                **_meta("Открыть последнюю статью / публикацию на сайте"),
                "id": f"{p}__tap_latest_article",
                "action": "human_tap",
                "optional": True,
                "timeout_ms": 5000,
                "selector": {"any_of": art_sels},
            }
        )
        for idx in range(swipes):
            is_last = idx == swipes - 1
            st: dict[str, Any] = {
                **_meta(
                    f"Плавное чтение статьи ({idx + 1}/{swipes})",
                    goal_ru="Прочитать последнюю статью на сайте" if is_last else "",
                ),
                "id": f"{p}__read_article_swipe_{idx + 1}",
                "action": "human_swipe",
                "direction": "up",
                "distance_ratio": 0.42,
            }
            if is_last:
                st["next_step_id"] = _BLOCK_EXIT
            steps.append(st)
        return apply_domain_overrides(steps, p, profile)

    # 5. Set Emoji Reaction
    if eff_action == "set_reaction":
        emoji = (params.get("reaction") or params.get("payload_text") or "🔥").strip() or "🔥"
        em_var = allocate_var(variables, p, "reaction", emoji, force_namespace=True)
        em_ref = f"{{{{{em_var}}}}}"
        chip_sels = [
            {"text": em_ref},
            {"content_desc": f"Реакция {emoji}"},
            {"content_desc": em_ref},
            {"text_contains": em_ref},
        ]
        steps.extend(
            [
                {
                    **_meta(f"Поставить реакцию {emoji}", goal_ru=f"Оставить реакцию {emoji}"),
                    "id": f"{p}__tap_reaction",
                    "action": "human_tap",
                    "timeout_ms": 6000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {"any_of": chip_sels},
                }
            ]
        )
        return apply_domain_overrides(steps, p, profile)

    # 6. Post Comment (works across TikTok/Shorts drawer AND web/blog articles)
    if eff_action == "post_comment":
        comment_val = (
            params.get("comment_text")
            or params.get("payload_text")
            or "Отличный материал, спасибо автору!"
        ).strip() or "Отличный материал, спасибо автору!"
        c_var = allocate_var(variables, p, "comment_text", comment_val, force_namespace=True)
        c_ref = f"{{{{{c_var}}}}}"
        resolved_email = (
            entity_vault.resolve_preferred_email_for_device("*")
            if entity_vault is not None
            else "alexey.assist.2026@proton.me"
        )
        mail_var = allocate_var(variables, p, "author_email", resolved_email, force_namespace=True)
        name_var = allocate_var(
            variables, p, "author_name", "Алексей Смирнов", force_namespace=True
        )

        c_open_sels = _paired_selectors(surface.comment_open, profile, "open_comments_panel")
        c_in_sels = _paired_selectors(surface.comment_input, profile, "type_comment")
        c_sub_sels = _paired_selectors(surface.comment_submit, profile, "tap_comment_submit")

        steps.extend(
            [
                {
                    **_meta("Открыть панель комментариев (если свернута)"),
                    "id": f"{p}__open_comments_panel",
                    "action": "human_tap",
                    "optional": True,
                    "timeout_ms": 900,
                    "selector": {"any_of": c_open_sels},
                },
                {
                    **_meta("Прокрутить к полю ввода комментария"),
                    "id": f"{p}__scroll_to_comment",
                    "action": "scroll_to_element",
                    "optional": True,
                    "direction": "up",
                    "max_swipes": 3,
                    "distance_ratio": 0.42,
                    "selector": {"any_of": c_in_sels},
                },
                {
                    **_meta("Набрать текст комментария по Gboard"),
                    "id": f"{p}__type_comment",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"any_of": c_in_sels},
                    "text": c_ref,
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 90,
                    },
                },
                {
                    **_meta("Заполнить имя гостя (если форма просит имя)"),
                    "id": f"{p}__type_comment_author",
                    "action": "human_type",
                    "optional": True,
                    "timeout_ms": 700,
                    "selector": {
                        "any_of": [
                            {"resource_id": "author"},
                            {"resource_id": "comment-author"},
                        ]
                    },
                    "text": f"{{{{{name_var}}}}}",
                },
                {
                    **_meta("Заполнить Email гостя из PostgreSQL (если требуется)"),
                    "id": f"{p}__type_comment_email",
                    "action": "human_type",
                    "optional": True,
                    "timeout_ms": 700,
                    "selector": {
                        "any_of": [
                            {"resource_id": "email"},
                            {"resource_id": "comment-email"},
                        ]
                    },
                    "text": f"{{{{{mail_var}}}}}",
                },
                {
                    **_meta("Скрыть клавиатуру Gboard"),
                    "id": f"{p}__hide_kbd_comment",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta(
                        "Отправить комментарий",
                        goal_ru="Отправить комментарий под публикацией",
                    ),
                    "id": f"{p}__tap_comment_submit",
                    "action": "human_tap",
                    "timeout_ms": 8000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {"any_of": c_sub_sels},
                },
            ]
        )
        return apply_domain_overrides(steps, p, profile)

    # 7. Fill User Profile on Website / App
    if eff_action == "fill_profile":
        dname = (params.get("display_name") or "Алексей Смирнов").strip() or "Алексей Смирнов"
        bio_val = (
            params.get("bio")
            or params.get("payload_text")
            or "Использую голосовой AI-помощник PhoneFarm"
        ).strip()
        city_val = (params.get("city") or "Санкт-Петербург").strip()

        dn_var = allocate_var(variables, p, "display_name", dname, force_namespace=True)
        bio_var = allocate_var(variables, p, "bio", bio_val, force_namespace=True)
        city_var = allocate_var(variables, p, "city", city_val, force_namespace=True)

        steps.extend(
            [
                {
                    **_meta("Открыть раздел редактирования профиля (если на главной)"),
                    "id": f"{p}__open_profile_section",
                    "action": "human_tap",
                    "optional": True,
                    "timeout_ms": 900,
                    "selector": {"any_of": surface.profile_open},
                },
                {
                    **_meta("Заполнить имя профиля по Gboard"),
                    "id": f"{p}__type_profile_name",
                    "action": "human_type",
                    "optional": True,
                    "timeout_ms": 1200,
                    "selector": {
                        "any_of": [
                            {"resource_id": "display_name"},
                            {"resource_id": "full_name"},
                            {"resource_id": "first_name"},
                            {"class_name": "android.widget.EditText", "content_desc": "Имя"},
                            {"class_name": "android.widget.EditText", "content_desc": "Name"},
                        ]
                    },
                    "text": f"{{{{{dn_var}}}}}",
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 80,
                    },
                },
                {
                    **_meta("Заполнить поле «О себе / Bio» по Gboard"),
                    "id": f"{p}__type_profile_bio",
                    "action": "human_type",
                    "optional": True,
                    "timeout_ms": 1200,
                    "selector": {
                        "any_of": [
                            {"resource_id": "bio"},
                            {"resource_id": "about"},
                            {"resource_id": "description"},
                            {"class_name": "android.widget.EditText", "content_desc": "О себе"},
                            {"class_name": "android.widget.EditText", "content_desc": "Bio"},
                        ]
                    },
                    "text": f"{{{{{bio_var}}}}}",
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 80,
                    },
                },
                {
                    **_meta("Заполнить город / локацию профиля по Gboard"),
                    "id": f"{p}__type_profile_city",
                    "action": "human_type",
                    "optional": True,
                    "timeout_ms": 1100,
                    "selector": {
                        "any_of": [
                            {"resource_id": "city"},
                            {"resource_id": "location"},
                            {"class_name": "android.widget.EditText", "content_desc": "Город"},
                            {"class_name": "android.widget.EditText", "content_desc": "City"},
                        ]
                    },
                    "text": f"{{{{{city_var}}}}}",
                    "post_check": {
                        "require_editable": True,
                        "verify_text_applied": True,
                        "settle_ms": 80,
                    },
                },
                {
                    **_meta("Скрыть клавиатуру перед сохранением профиля"),
                    "id": f"{p}__hide_kbd_profile",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta(
                        "Сохранить профиль пользователя",
                        goal_ru="Сохранить заполненный профиль пользователя",
                    ),
                    "id": f"{p}__tap_profile_save",
                    "action": "human_tap",
                    "timeout_ms": 7000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {
                        "any_of": [
                            {"resource_id": "save-profile"},
                            {"class_name": "android.widget.Button", "text_contains": "Сохранить"},
                            {"class_name": "android.widget.Button", "text_contains": "Save"},
                            {"class_name": "android.widget.Button", "text_contains": "Обновить"},
                            {"class_name": "android.widget.Button", "text_contains": "Update"},
                        ]
                    },
                },
            ]
        )
        return apply_domain_overrides(steps, p, profile)

    # 8. Explore Site Pages & Sections in a Loop (`explore_site_pages`)
    pages_cnt = _parse_bounded_int(
        params.get("pages_count", params.get("repeat_count", "4")),
        4,
        1,
        50,
    )
    pg_var = allocate_var(variables, p, "pages_count", str(pages_cnt), force_namespace=True)
    pg_ref = f"{{{{{pg_var}}}}}"
    nav_sels = _paired_selectors(surface.page_nav_links, profile, "tap_site_section")

    steps.extend(
        [
            {
                **_meta("Перейти в следующий раздел / страницу сайта"),
                "id": f"{p}__tap_site_section",
                "action": "human_tap",
                "optional": True,
                "timeout_ms": 3000,
                "selector": {"any_of": nav_sels},
            },
            {
                **_meta("Плавный осмотр содержимого страницы"),
                "id": f"{p}__inspect_page_scroll",
                "action": "human_swipe",
                "direction": "up",
                "distance_ratio": 0.44,
            },
            {
                **_meta(
                    f"🔁 Обход страниц сайта ({pg_ref} стр.)",
                    goal_ru="Обойти страницы сайта и ознакомиться с разделами",
                ),
                "id": f"{p}__explore_pages_loop",
                "action": "loop_gate",
                "iterations": pg_ref,
                "watch_pause_ms": 400,
                "loop_goto": f"{p}__tap_site_section",
                "exit_goto": _BLOCK_EXIT,
            },
        ]
    )
    return apply_domain_overrides(steps, p, profile)
