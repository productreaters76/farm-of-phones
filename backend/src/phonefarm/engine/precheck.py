"""Step-by-Step Live Screen Snapshot Pre-Check (`LiveStepPreCheckGuard`) and On-The-Fly
`DynamicScenarioRebuilder` (`Track 19` + `Track 20` 2-Phase PostgreSQL Service Action Map).

Eliminates blind linear execution and silent `optional`-field skipping when the target form
is hidden behind a closed mobile navigation burger menu (`☰` / `Open navigation`), boot screen,
or ID-less `<label>` + `<input>` layout (such as mobile `nordelvpn.com`).
"""

from __future__ import annotations

import json
import time
import uuid
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.domain.action_presets import (
    BURGER_MENU_SELECTORS,
    ActionPresetVault,
    AtomicActionPreset,
)
from phonefarm.domain.entity_vault import normalize_service_domain
from phonefarm.domain.pfdp import ScreenHierarchyPayload, UiNode
from phonefarm.domain.scenario import (
    AssertElementStep,
    ElementSelector,
    HumanTapStep,
    HumanTypeStep,
    ScenarioStep,
    ScrollToElementStep,
    WaitForElementStep,
)
from phonefarm.engine.incidents import (
    compute_screen_signature,
    extract_browser_url_bar,
    is_protected_security_widget,
    summarize_visible_elements,
)

if TYPE_CHECKING:
    from phonefarm.ai.advisor import AiSupervisorAdvisor
    from phonefarm.engine.service_map import ServiceMapStore

PreCheckActionKind = Literal[
    "proceed",
    "skip_already_satisfied",
    "wait_page_ready",
    "inject_presets",
    "matched_semantic_node",
]

_OMNIBOX_SHORT_IDS: tuple[str, ...] = (
    "url_bar",
    "search_box_text",
    "mozac_browser_toolbar_url_view",
    "location_bar_edit_text",
)

_BOOT_RESOURCE_MARKERS: tuple[str, ...] = (
    "data-page-boot",
    "page-boot",
    "splash_screen",
    "preloader",
)

_OAUTH_DISTRACTOR_MARKERS: tuple[str, ...] = (
    "continue with google",
    "continue with apple",
    "continue with facebook",
    "continue with github",
    "sign in with google",
    "sign up with google",
    "войти через google",
    "войти с помощью",
)

_PASSWORD_TOGGLE_LABELS: frozenset[str] = frozenset(
    {"show", "hide", "show password", "hide password", "показать", "скрыть"}
)

_AUTH_ENTRY_REGISTER_TEXTS: tuple[str, ...] = (
    "create account",
    "sign up",
    "register",
    "регистрация",
    "зарегистрироваться",
    "создать аккаунт",
)

_AUTH_ENTRY_LOGIN_TEXTS: tuple[str, ...] = (
    "sign in",
    "log in",
    "login",
    "войти",
    "вход",
)


def is_browser_omnibox_node(node: UiNode) -> bool:
    rid = node.resource_id.strip().lower()
    if not rid:
        return False
    return any(rid == k or rid.endswith(f":id/{k}") for k in _OMNIBOX_SHORT_IDS)


def is_oauth_or_aux_distractor_button(node: UiNode) -> bool:
    """Return True if `node` is an OAuth provider button, password Show/Hide button, or `☰`."""
    txt = (node.text or "").strip().lower()
    desc = (node.content_desc or "").strip().lower()
    combined = f"{txt} {desc}".strip()
    if not combined:
        return False
    if txt in _PASSWORD_TOGGLE_LABELS or desc in _PASSWORD_TOGGLE_LABELS:
        return True
    if txt == "☰" or "open navigation" in combined:
        return True
    return any(m in combined for m in _OAUTH_DISTRACTOR_MARKERS)


def is_boot_or_loading_screen(hierarchy: ScreenHierarchyPayload | None) -> bool:
    """Detect active boot splash screens (`data-page-boot`) or spinner-only loading frames."""
    if hierarchy is None or not hierarchy.nodes:
        return False
    has_boot_marker = False
    has_progress = False
    interactive_page_controls = 0
    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node):
            continue
        rid_low = node.resource_id.strip().lower()
        desc_low = node.content_desc.strip().lower()
        if any(m in rid_low for m in _BOOT_RESOURCE_MARKERS):
            has_boot_marker = True
        if "progressbar" in node.class_name.lower() or "loading" in desc_low:
            has_progress = True
        if node.clickable or node.editable:
            interactive_page_controls += 1
    if has_boot_marker:
        return True
    return has_progress and interactive_page_controls == 0


def find_burger_menu_node(hierarchy: ScreenHierarchyPayload | None) -> UiNode | None:
    """Locate a mobile navigation burger/drawer toggle (`☰`, `Open navigation`, `menu-toggle`)."""
    if hierarchy is None:
        return None
    burger_sel = ElementSelector.model_validate({"any_of": BURGER_MENU_SELECTORS})
    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node) or is_protected_security_widget(node):
            continue
        if burger_sel.matches(node, screen_package=hierarchy.package_name):
            return node
    return None


def is_navigation_drawer_already_open(hierarchy: ScreenHierarchyPayload | None) -> bool:
    """Return True if mobile navigation drawer items (`Sign in`, `Create account`) are open."""
    if hierarchy is None:
        return False
    if find_burger_menu_node(hierarchy) is None:
        return False
    nav_targets_visible = 0
    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node):
            continue
        low = f"{node.text} {node.content_desc}".strip().lower()
        if not low:
            continue
        if "close navigation" in low or "close menu" in low or "закрыть меню" in low:
            return True
        if any(t in low for t in (*_AUTH_ENTRY_REGISTER_TEXTS, *_AUTH_ENTRY_LOGIN_TEXTS)):
            nav_targets_visible += 1
    return nav_targets_visible >= 1


def count_page_form_inputs(hierarchy: ScreenHierarchyPayload | None) -> int:
    """Count editable page form inputs (`EditText`), excluding Chrome's `url_bar`."""
    if hierarchy is None:
        return 0
    count = 0
    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node):
            continue
        if node.editable or "edittext" in node.class_name.lower():
            count += 1
    return count


def _step_semantic_signature(step: ScenarioStep) -> str:
    sel = getattr(step, "selector", None)
    sel_txt = ""
    if isinstance(sel, ElementSelector):
        sel_txt = json.dumps(sel.model_dump(exclude_none=True), ensure_ascii=False)
    return f"{step.id} {step.title} {sel_txt}".lower()


def _is_drawer_open_step(step: ScenarioStep) -> bool:
    if not isinstance(step, HumanTapStep):
        return False
    sig = _step_semantic_signature(step)
    return any(
        k in sig
        for k in (
            "open_burger",
            "open_nav",
            "navigation_drawer",
            "burger",
            "menu-toggle",
            "open navigation",
            '"☰"',
        )
    )


def _preceding_or_adjacent_label_text(nodes: list[UiNode], target_idx: int) -> str:
    target = nodes[target_idx]
    collected: list[str] = []
    for idx in range(max(0, target_idx - 2), min(len(nodes), target_idx + 3)):
        if idx == target_idx:
            continue
        cand = nodes[idx]
        if is_browser_omnibox_node(cand):
            continue
        cls_low = cand.class_name.lower()
        if "textview" not in cls_low and "view" not in cls_low:
            continue
        if cand.editable or "button" in cls_low or "edittext" in cls_low or "checkbox" in cls_low:
            continue
        v_gap = target.bounds.top - cand.bounds.bottom
        same_row = abs(cand.bounds.top - target.bounds.top) <= 65
        just_above = -20 <= v_gap <= 95 and idx < target_idx
        if same_row or just_above:
            if cand.text.strip():
                collected.append(cand.text.strip().lower())
    return " ".join(collected)


def resolve_semantic_form_node(
    step: ScenarioStep,
    hierarchy: ScreenHierarchyPayload | None,
) -> UiNode | None:
    """Match ID-less inputs, checkboxes, and submit buttons by sibling `<label>` & placeholder."""
    if hierarchy is None or not hierarchy.nodes:
        return None

    sig = _step_semantic_signature(step)
    nodes = hierarchy.nodes

    if isinstance(step, HumanTypeStep):
        editable_indices = [
            i
            for i, n in enumerate(nodes)
            if not is_browser_omnibox_node(n)
            and not is_protected_security_widget(n)
            and (n.editable or "edittext" in n.class_name.lower())
        ]
        if not editable_indices:
            return None

        is_pwd_confirm = any(
            k in sig
            for k in (
                "password_confirm",
                "confirm_password",
                "password-confirmation",
                "repeat-password",
                "passwdagain",
                "повтор",
                "подтвердите пароль",
            )
        )
        is_pwd = not is_pwd_confirm and any(
            k in sig for k in ("password", "passwd", "user_pass", "парол")
        )
        is_username_only = any(
            k in sig for k in ("reg_username", "type_reg_username", "signup_username", "никнейм")
        )
        is_display_name = not is_username_only and any(
            k in sig
            for k in (
                "display_name",
                "full_name",
                "firstname",
                "first_name",
                "имени",
                "ваше имя",
            )
        )
        not_other_kind = not (is_pwd or is_pwd_confirm or is_display_name or is_username_only)
        is_email_or_login = not_other_kind and any(
            k in sig
            for k in (
                "email",
                "e-mail",
                "почт",
                "login_identifier",
                "type_login_id",
                "identifier",
            )
        )

        if is_pwd_confirm:
            for i in editable_indices:
                n = nodes[i]
                rid = n.resource_id.lower()
                lbl = _preceding_or_adjacent_label_text(nodes, i)
                hint = f"{n.text} {n.content_desc}".lower()
                if any(
                    m in rid or m in lbl or m in hint
                    for m in ("confirm", "repeat", "again", "confirmation", "повтор", "подтверд")
                ):
                    return n
            return None

        if is_pwd:
            for i in editable_indices:
                n = nodes[i]
                rid = n.resource_id.lower()
                lbl = _preceding_or_adjacent_label_text(nodes, i)
                hint = f"{n.text} {n.content_desc}".lower()
                if "confirm" in rid or "confirm" in lbl or "повтор" in lbl:
                    continue
                if any(m in rid or m in lbl or m in hint for m in ("pass", "парол", "••••")):
                    return n
            return None

        if is_username_only:
            for i in editable_indices:
                n = nodes[i]
                rid = n.resource_id.lower()
                lbl = _preceding_or_adjacent_label_text(nodes, i)
                hint = f"{n.text} {n.content_desc}".lower()
                if any(
                    m in rid or m in lbl or m in hint
                    for m in ("username", "user_login", "nickname", "логин", "ник")
                ):
                    return n
            return None

        if is_display_name:
            for i in editable_indices:
                n = nodes[i]
                rid = n.resource_id.lower()
                lbl = _preceding_or_adjacent_label_text(nodes, i)
                hint = f"{n.text} {n.content_desc}".lower()
                if "email" in lbl or "pass" in lbl or "pass" in rid:
                    continue
                if any(
                    m in rid or m in lbl or m in hint
                    for m in ("display name", "full name", "first name", "name", "имя", "alex")
                ):
                    return n
            return None

        if is_email_or_login:
            for i in editable_indices:
                n = nodes[i]
                rid = n.resource_id.lower()
                lbl = _preceding_or_adjacent_label_text(nodes, i)
                hint = f"{n.text} {n.content_desc}".lower()
                if "pass" in rid or "pass" in lbl:
                    continue
                if any(
                    m in rid or m in lbl or m in hint
                    for m in ("email", "e-mail", "you@", "@", "почт", "login", "логин")
                ):
                    return n
            return None

    if isinstance(step, HumanTapStep):
        is_consent = any(
            k in sig for k in ("consent", "terms", "privacy", "gdpr", "соглас", "принимаю")
        )
        if is_consent:
            for i, n in enumerate(nodes):
                if is_protected_security_widget(n):
                    continue
                if "checkbox" in n.class_name.lower() or "accept_terms" in n.resource_id.lower():
                    lbl = _preceding_or_adjacent_label_text(nodes, i)
                    combined = f"{n.text} {n.content_desc} {lbl}".lower()
                    if not combined or any(
                        m in combined
                        for m in ("agree", "terms", "privacy", "соглас", "принимаю", "правил")
                    ):
                        return n

        is_submit = any(k in sig for k in ("submit", "отправить форму"))
        if is_submit:
            want_login = "login" in sig or "войти" in sig
            keywords = (
                (*_AUTH_ENTRY_LOGIN_TEXTS, "submit", "continue", "далее")
                if want_login
                else (*_AUTH_ENTRY_REGISTER_TEXTS, "submit", "create", "отправить")
            )
            for n in nodes:
                if (
                    is_browser_omnibox_node(n)
                    or is_protected_security_widget(n)
                    or is_oauth_or_aux_distractor_button(n)
                ):
                    continue
                if not n.clickable and "button" not in n.class_name.lower():
                    continue
                txt_low = f"{n.text} {n.content_desc}".strip().lower()
                if any(kw in txt_low for kw in keywords):
                    return n

    return None


def _infer_missing_form_intent(step: ScenarioStep) -> Literal["register", "login"] | None:
    sig = _step_semantic_signature(step)
    if any(
        k in sig
        for k in (
            "_reg_",
            "register",
            "signup",
            "sign_up",
            "create_account",
            "create account",
            "регистрац",
            "создать аккаунт",
        )
    ):
        return "register"
    if any(
        k in sig
        for k in (
            "_login",
            "login",
            "signin",
            "sign_in",
            "sign in",
            "войти",
            "вход",
        )
    ):
        return "login"
    return None


class DynamicRebuildRecord(BaseModel):
    """Audit record of an on-the-fly scenario preset injection (`DynamicScenarioRebuilder`)."""

    model_config = ConfigDict(extra="forbid")

    rebuild_id: str
    timestamp_ms: int
    trigger_step_id: str
    service_domain: str
    used_ai: bool
    drift_detected: bool = False
    reason_ru: str
    injected_presets: list[dict[str, Any]]
    injected_step_ids: list[str]


class PreCheckVerdict(BaseModel):
    """Structured decision emitted by `LiveStepPreCheckGuard` prior to step execution."""

    model_config = ConfigDict(extra="forbid")

    action: PreCheckActionKind = "proceed"
    reason_ru: str = ""
    used_ai: bool = False
    drift_detected: bool = False
    semantic_node: UiNode | None = None
    injected_presets: list[AtomicActionPreset] = Field(default_factory=list)


class DynamicScenarioRebuilder:
    """Rebuilds missing causal prerequisite steps via PostgreSQL ServiceMapStore or Tier-2 LLM."""

    def __init__(
        self,
        *,
        advisor: AiSupervisorAdvisor | None = None,
        preset_vault: ActionPresetVault | None = None,
        service_map_store: ServiceMapStore | None = None,
    ) -> None:
        self._advisor = advisor
        self._preset_vault = preset_vault
        self._service_map_store = service_map_store
        self.last_drift_detected: bool = False

    @property
    def advisor(self) -> AiSupervisorAdvisor | None:
        return self._advisor

    @property
    def preset_vault(self) -> ActionPresetVault | None:
        return self._preset_vault

    @property
    def service_map_store(self) -> ServiceMapStore | None:
        return self._service_map_store

    async def rebuild_navigation_to_target(
        self,
        *,
        step: ScenarioStep,
        service_domain: str,
        target_intent: Literal["register", "login"],
        hierarchy: ScreenHierarchyPayload,
        ocr_texts: list[str] | None = None,
        pfvf_frame: bytes | None = None,
    ) -> tuple[list[AtomicActionPreset], bool, str]:
        self.last_drift_detected = False
        norm_dom = normalize_service_domain(service_domain) if service_domain.strip() else ""
        if norm_dom == "generic":
            norm_dom = ""
        url_bar = extract_browser_url_bar(hierarchy)
        if not norm_dom and url_bar:
            cand_dom = normalize_service_domain(url_bar)
            if cand_dom != "generic":
                norm_dom = cand_dom

        goal_intent = "open_register_form" if target_intent == "register" else "open_login_form"

        # Phase 2 Fast Path: reuse verified PostgreSQL Service Action Tree (`0` LLM calls!)
        if self._service_map_store is not None and norm_dom:
            fast_presets, drift = self._service_map_store.resolve_fast_presets_for_screen(
                norm_dom,
                target_intent=goal_intent,
                current_hierarchy=hierarchy,
            )
            if fast_presets and not drift:
                return (
                    fast_presets,
                    False,
                    (
                        f"Быстрый проход по сохранённому Дереву Действий PostgreSQL ({norm_dom}): "
                        f"подставлено пресетов — {len(fast_presets)}."
                    ),
                )
            self.last_drift_detected = drift

        known_presets: list[dict[str, Any]] = []
        if self._preset_vault is not None and norm_dom:
            known_presets = [
                dto.preset.model_dump(mode="json")
                for dto in self._preset_vault.list_presets(domain=norm_dom, verified_only=True)[:8]
            ]

        if self._advisor is not None:
            visible = summarize_visible_elements(hierarchy, ocr_texts or [])
            llm_outcome = await self._advisor.rebuild_presets_for_missing_target(
                step_id=step.id,
                step_title=step.title or step.id,
                service_domain=norm_dom,
                current_url_bar=url_bar,
                goal_intent=goal_intent,
                visible_elements=visible,
                known_domain_presets=known_presets,
                pfvf_frame=pfvf_frame,
            )
            if llm_outcome.used_ai and llm_outcome.injected_presets:
                return (
                    llm_outcome.injected_presets,
                    True,
                    llm_outcome.reason_ru,
                )

        uid = uuid.uuid4().hex[:6]
        cta_selectors: list[dict[str, Any]] = (
            [
                {"text_contains": "Create account"},
                {"text_contains": "Sign up"},
                {"text_contains": "Register"},
                {"text_contains": "Регистрация"},
                {"text_contains": "Зарегистрироваться"},
                {"text_contains": "Создать аккаунт"},
            ]
            if target_intent == "register"
            else [
                {"text_contains": "Sign in"},
                {"text_contains": "Log in"},
                {"text_contains": "Login"},
                {"text_contains": "Войти"},
                {"text_contains": "Вход"},
            ]
        )
        cta_label = (
            "Create account / Регистрация" if target_intent == "register" else "Sign in / Войти"
        )
        unlock_cap = "register_form_open" if target_intent == "register" else "login_form_open"

        drawer_opened = is_navigation_drawer_already_open(hierarchy)
        fallback_chain: list[AtomicActionPreset] = []
        if not drawer_opened:
            fallback_chain.append(
                AtomicActionPreset(
                    preset_id=f"auto_burger_{uid}",
                    kind="open_navigation_drawer",
                    intent="open_burger_menu",
                    title_ru=f"Раскрыть скрытое бургер-меню ☰ ({norm_dom or 'сайт'})",
                    service_domain=norm_dom,
                    unlocks_capabilities=["nav_drawer_open"],
                    params={"timeout_ms": 4000},
                )
            )
        fallback_chain.append(
            AtomicActionPreset(
                preset_id=f"auto_nav_cta_{uid}",
                kind="find_and_tap",
                intent=goal_intent,
                title_ru=f"Перейти на «{cta_label}» из меню навигации",
                service_domain=norm_dom,
                requires_capability="nav_drawer_open",
                unlocks_capabilities=[unlock_cap],
                params={"selector": {"any_of": cta_selectors}, "timeout_ms": 5000},
            )
        )
        reason = (
            f"Перепроверка слепка экрана: целевая форма ({cta_label}) скрыта за закрытым "
            "мобильным бургер-меню ☰ — сценарий динамически пересобран налету."
        )
        return fallback_chain, False, reason


class LiveStepPreCheckGuard:
    """Step-by-step live screen verifier enforcing causal prerequisites before execution."""

    def __init__(self, *, rebuilder: DynamicScenarioRebuilder | None = None) -> None:
        self._rebuilder = rebuilder or DynamicScenarioRebuilder()
        self._rebuild_counts: dict[tuple[str, str, str], int] = {}

    @property
    def rebuilder(self) -> DynamicScenarioRebuilder:
        return self._rebuilder

    async def inspect_before_step(
        self,
        *,
        run_id: str,
        step: ScenarioStep,
        service_domain: str,
        rendered_selector: ElementSelector | None,
        direct_matched_node: UiNode | None,
        hierarchy: ScreenHierarchyPayload | None,
        ocr_texts: list[str] | None = None,
        pfvf_frame: bytes | None = None,
    ) -> PreCheckVerdict:
        if hierarchy is None:
            return PreCheckVerdict(action="proceed")

        if is_boot_or_loading_screen(hierarchy):
            return PreCheckVerdict(
                action="wait_page_ready",
                reason_ru="Обнаружен boot-экран загрузки страницы — ожидание готовности DOM.",
            )

        if _is_drawer_open_step(step) and is_navigation_drawer_already_open(hierarchy):
            return PreCheckVerdict(
                action="skip_already_satisfied",
                reason_ru=(
                    "Перепроверка слепка: мобильное меню навигации уже раскрыто — "
                    "повторное нажатие на ☰ пропущено."
                ),
            )

        if isinstance(step, HumanTapStep):
            sig = _step_semantic_signature(step)
            if any(k in sig for k in ("consent", "terms", "соглас", "принимаю")):
                sem_cb = resolve_semantic_form_node(step, hierarchy)
                if sem_cb is not None and sem_cb.checked:
                    return PreCheckVerdict(
                        action="skip_already_satisfied",
                        reason_ru="Перепроверка слепка: чекбокс согласия уже отмечен.",
                    )

        if direct_matched_node is not None:
            if isinstance(step, HumanTapStep) and "submit" in _step_semantic_signature(step):
                if is_oauth_or_aux_distractor_button(direct_matched_node):
                    direct_matched_node = None
            if direct_matched_node is not None:
                return PreCheckVerdict(action="proceed")

        if isinstance(
            step,
            (
                HumanTypeStep,
                HumanTapStep,
                WaitForElementStep,
                AssertElementStep,
                ScrollToElementStep,
            ),
        ):
            semantic_node = resolve_semantic_form_node(step, hierarchy)
            if semantic_node is not None:
                return PreCheckVerdict(
                    action="matched_semantic_node",
                    semantic_node=semantic_node,
                    reason_ru=(
                        f"Сопоставлен элемент без HTML id по соседней метке/placeholder: "
                        f"«{semantic_node.node_id}»."
                    ),
                )

        intent = _infer_missing_form_intent(step)
        burger_node = find_burger_menu_node(hierarchy)
        screen_sig = compute_screen_signature(hierarchy)
        rebuild_key = (run_id, step.block_id or step.id, screen_sig)
        has_mapped_or_llm_nav = bool(service_domain.strip()) and (
            self._rebuilder.service_map_store is not None or self._rebuilder.advisor is not None
        )
        has_clickable_controls = any(
            not is_browser_omnibox_node(n) and n.clickable for n in hierarchy.nodes
        )

        needs_form_navigation = False
        if isinstance(step, HumanTypeStep) and count_page_form_inputs(hierarchy) == 0:
            if intent is not None and (
                burger_node is not None or (has_mapped_or_llm_nav and has_clickable_controls)
            ):
                needs_form_navigation = True
        elif (
            isinstance(step, (HumanTapStep, WaitForElementStep))
            and rendered_selector is not None
            and burger_node is not None
            and not is_navigation_drawer_already_open(hierarchy)
            and intent is not None
        ):
            needs_form_navigation = True

        can_rebuild = (
            needs_form_navigation
            and intent is not None
            and self._rebuild_counts.get(rebuild_key, 0) < 1
        )
        if can_rebuild and intent is not None:
            self._rebuild_counts[rebuild_key] = self._rebuild_counts.get(rebuild_key, 0) + 1
            presets, used_ai, reason_ru = await self._rebuilder.rebuild_navigation_to_target(
                step=step,
                service_domain=service_domain,
                target_intent=intent,
                hierarchy=hierarchy,
                ocr_texts=ocr_texts,
                pfvf_frame=pfvf_frame,
            )
            if presets:
                return PreCheckVerdict(
                    action="inject_presets",
                    used_ai=used_ai,
                    drift_detected=self._rebuilder.last_drift_detected,
                    reason_ru=reason_ru,
                    injected_presets=presets,
                )

        return PreCheckVerdict(action="proceed")


def build_dynamic_rebuild_record(
    *,
    trigger_step_id: str,
    service_domain: str,
    used_ai: bool,
    drift_detected: bool = False,
    reason_ru: str,
    presets: list[AtomicActionPreset],
    injected_step_ids: list[str],
) -> DynamicRebuildRecord:
    return DynamicRebuildRecord(
        rebuild_id=f"reb_{uuid.uuid4().hex[:10]}",
        timestamp_ms=int(time.time() * 1000),
        trigger_step_id=trigger_step_id,
        service_domain=service_domain,
        used_ai=used_ai,
        drift_detected=drift_detected,
        reason_ru=reason_ru,
        injected_presets=[p.model_dump(mode="json") for p in presets],
        injected_step_ids=injected_step_ids,
    )
