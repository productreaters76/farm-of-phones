"""Continuous Screen Snapshot Recorder (`ContinuousSnapshotRecorder`), Causal Service Action Tree
(`ServiceActionTree` / Дерево Действий), and 2-Phase PostgreSQL `ServiceMapStore` (`Track 20`).

Implements the 2-phase exploration architecture:
1. `recon_first_run` (1st run on a new domain): captures continuous UI + OCR + PFVF frame digests
   into `service_screen_snapshots` and builds the causal `ServiceActionTree` in
   `service_navigation_maps`, tracking which parent action (e.g. `open_burger_menu` `☰`) unlocks
   hidden child actions (`Sign in`, `Create account`, `Account Dashboard` controls).
2. `fast_mapped_run` (2nd+ runs): resolves the verified causal preset chain directly from
   PostgreSQL without exploratory LLM calls, automatically detecting layout drift
   (`screen_signature` or selector mismatch) to re-learn only the changed node.
"""

from __future__ import annotations

import collections
import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.db.sql_adapter import DatabaseBackendKind, SqlAdapter, build_sql_adapter
from phonefarm.domain.action_presets import AtomicActionPreset
from phonefarm.domain.entity_vault import normalize_service_domain
from phonefarm.domain.pfdp import ScreenHierarchyPayload, UiNode
from phonefarm.domain.scenario import ElementSelector, HumanTapStep, WaitForElementStep
from phonefarm.engine.incidents import (
    compute_screen_signature,
    detect_active_security_widget,
    extract_browser_url_bar,
    is_protected_security_widget,
)
from phonefarm.engine.precheck import (
    count_page_form_inputs,
    find_burger_menu_node,
    is_browser_omnibox_node,
    is_navigation_drawer_already_open,
)

ScreenRoleKind = Literal[
    "landing",
    "nav_drawer",
    "login_form",
    "register_form",
    "account_dashboard",
    "profile",
    "content",
    "security_gate",
]

ExecutionStrategyKind = Literal[
    "standard",
    "recon_first_run",
    "fast_mapped_run",
    "full_rerun_ai_and_operator",
]

_REGISTER_CTA_HINTS: tuple[str, ...] = (
    "create account",
    "sign up",
    "register",
    "join ",
    "регистрация",
    "зарегистрироваться",
    "создать аккаунт",
)

_LOGIN_CTA_HINTS: tuple[str, ...] = (
    "sign in",
    "log in",
    "login",
    "войти",
    "вход",
)

_ACCOUNT_DASHBOARD_HINTS: tuple[str, ...] = (
    "account dashboard",
    "sign out",
    "log out",
    "overview & profile",
    "manage subscription",
    "subscription & plan",
    "vpn key",
    "личный кабинет",
    "выйти",
)

_DRAWER_TRIGGER_HINTS: tuple[str, ...] = (
    "open navigation",
    "expand portal drawer",
    "open drawer",
    "open menu",
    "menu-toggle",
    "portal-trigger",
)


class SnapshotActionCandidate(BaseModel):
    """An action available (or locked behind a parent action) on a captured screen snapshot."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    intent: str
    label: str
    kind: str = "find_and_tap"
    locked: bool = False
    requires_parent_action: str | None = None
    unlocks_screen_role: ScreenRoleKind | None = None
    selector: dict[str, Any] = Field(default_factory=dict)


class InteractiveTargetDto(BaseModel):
    """Compact summary of an interactive `UiNode` observed in a screen snapshot."""

    model_config = ConfigDict(extra="forbid")

    node_id: str
    resource_id: str = ""
    text: str = ""
    content_desc: str = ""
    editable: bool = False
    clickable: bool = False
    bounds: dict[str, int] = Field(default_factory=dict)


class ScreenSnapshotDto(BaseModel):
    """Persistent PostgreSQL screen snapshot node (`service_screen_snapshots`)."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str
    service_domain: str
    screen_signature: str
    url_pattern: str
    screen_role: ScreenRoleKind
    available_actions: list[SnapshotActionCandidate] = Field(default_factory=list)
    hidden_gated_actions: list[SnapshotActionCandidate] = Field(default_factory=list)
    interactive_targets: list[InteractiveTargetDto] = Field(default_factory=list)
    ocr_texts: list[str] = Field(default_factory=list)
    frame_digest: str = ""
    captured_at_ms: int


class NavigationEdgeDto(BaseModel):
    """Directed causal Action Tree edge stored in `service_navigation_maps`."""

    model_config = ConfigDict(extra="forbid")

    map_id: str
    service_domain: str
    goal_intent: str
    parent_action_id: str = ""
    action_id: str
    from_signature: str
    to_signature: str
    from_screen_role: ScreenRoleKind
    unlocks_screen_role: ScreenRoleKind
    unlocked_actions: list[str] = Field(default_factory=list)
    preset: AtomicActionPreset
    verified_count: int = 1
    avg_step_ms: int = 0
    updated_at_ms: int


class ActionTreeBranchDto(BaseModel):
    """Causal branch inside `ServiceActionTreeDto` linking an action to its unlocked screen."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    goal_intent: str
    title_ru: str
    parent_action_id: str = ""
    from_signature: str
    to_signature: str
    unlocks_screen_role: ScreenRoleKind
    unlocked_actions: list[str] = Field(default_factory=list)
    verified_count: int = 1
    preset: AtomicActionPreset
    target_node: ActionTreeNodeDto | None = None


class ActionTreeNodeDto(BaseModel):
    """Screen state node inside the hierarchical `ServiceActionTreeDto` (`Дерево Действий`)."""

    model_config = ConfigDict(extra="forbid")

    screen_signature: str
    screen_role: ScreenRoleKind
    url_pattern: str
    unlocked_actions: list[SnapshotActionCandidate] = Field(default_factory=list)
    locked_actions: list[SnapshotActionCandidate] = Field(default_factory=list)
    branches: list[ActionTreeBranchDto] = Field(default_factory=list)


ActionTreeBranchDto.model_rebuild()
ActionTreeNodeDto.model_rebuild()


class ServiceActionTreeDto(BaseModel):
    """Full causal Service Action Tree (`Дерево Действий Сервиса`) for a domain."""

    model_config = ConfigDict(extra="forbid")

    service_domain: str
    roots: list[ActionTreeNodeDto] = Field(default_factory=list)
    total_nodes: int = 0
    total_edges: int = 0


class ServiceMapSummaryDto(BaseModel):
    """Summary card returned by `GET /api/service-maps`."""

    model_config = ConfigDict(extra="forbid")

    service_domain: str
    execution_mode_ready: Literal["recon_first_run", "fast_mapped_run"]
    snapshots_count: int
    edges_count: int
    screen_roles: list[ScreenRoleKind] = Field(default_factory=list)
    updated_at_ms: int


class ServiceDomainMapDetailDto(BaseModel):
    """Detailed domain snapshots, edges, and `ServiceActionTreeDto` for `GET /api/service-maps`."""

    model_config = ConfigDict(extra="forbid")

    service_domain: str
    execution_mode_ready: Literal["recon_first_run", "fast_mapped_run"]
    snapshots: list[ScreenSnapshotDto] = Field(default_factory=list)
    edges: list[NavigationEdgeDto] = Field(default_factory=list)
    action_tree: ServiceActionTreeDto


def _compute_frame_digest(pfvf_frame: bytes | None) -> str:
    if not pfvf_frame:
        return ""
    return hashlib.sha256(pfvf_frame).hexdigest()[:16]


def _normalize_url_pattern(url_bar: str, domain: str) -> str:
    cleaned = url_bar.strip()
    if not cleaned:
        return f"https://{domain}/" if domain else ""
    base = cleaned.split("?", 1)[0].split("#", 1)[0]
    return base


def _has_custom_drawer_trigger(hierarchy: ScreenHierarchyPayload) -> UiNode | None:
    burger = find_burger_menu_node(hierarchy)
    if burger is not None:
        return burger
    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node) or is_protected_security_widget(node):
            continue
        low = f"{node.resource_id} {node.text} {node.content_desc}".lower()
        if any(h in low for h in _DRAWER_TRIGGER_HINTS):
            return node
    return None


def classify_screen_role(
    hierarchy: ScreenHierarchyPayload,
    ocr_texts: list[str] | None = None,
) -> ScreenRoleKind:
    """Classify the semantic role of a mobile screen snapshot."""
    if detect_active_security_widget(hierarchy, ocr_texts or []) is not None:
        return "security_gate"

    url_low = extract_browser_url_bar(hierarchy).lower()
    page_texts: list[str] = []
    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node):
            continue
        combined = f"{node.resource_id} {node.text} {node.content_desc}".strip().lower()
        if combined:
            page_texts.append(combined)
    for ocr_line in ocr_texts or []:
        if ocr_line.strip():
            page_texts.append(ocr_line.strip().lower())
    flat = " | ".join(page_texts)

    if "/account" in url_low or any(h in flat for h in _ACCOUNT_DASHBOARD_HINTS):
        return "account_dashboard"

    inputs_cnt = count_page_form_inputs(hierarchy)
    if inputs_cnt >= 1:
        is_reg = (
            "create-account" in url_low
            or "register" in url_low
            or "signup" in url_low
            or "confirm password" in flat
            or "password-confirmation" in flat
            or "display name" in flat
            or "create account" in flat
        )
        if is_reg:
            return "register_form"
        if (
            "login" in url_low
            or "signin" in url_low
            or "sign in" in flat
            or "password" in flat
            or "парол" in flat
        ):
            return "login_form"
        if "profile" in url_low or "save profile" in flat:
            return "profile"

    drawer_trigger = _has_custom_drawer_trigger(hierarchy)
    has_auth_links = any(h in flat for h in (*_LOGIN_CTA_HINTS, *_REGISTER_CTA_HINTS))
    if is_navigation_drawer_already_open(hierarchy) or (
        drawer_trigger is not None and has_auth_links and inputs_cnt == 0
    ):
        return "nav_drawer"

    path_part = url_low.split("://", 1)[-1]
    is_root_path = "/" not in path_part or path_part.endswith(("/", "/index.html"))
    if inputs_cnt == 0 and (drawer_trigger is not None or is_root_path):
        return "landing"

    return "content"


def build_screen_snapshot(
    *,
    service_domain: str,
    hierarchy: ScreenHierarchyPayload,
    ocr_texts: list[str] | None = None,
    pfvf_frame: bytes | None = None,
) -> ScreenSnapshotDto:
    """Build a structured `ScreenSnapshotDto` with unlocked and gated actions."""
    norm_dom = normalize_service_domain(service_domain) if service_domain.strip() else "generic"
    sig = compute_screen_signature(hierarchy)
    url_bar = extract_browser_url_bar(hierarchy)
    if norm_dom == "generic" and url_bar:
        inferred = normalize_service_domain(url_bar)
        if inferred != "generic":
            norm_dom = inferred

    role = classify_screen_role(hierarchy, ocr_texts)
    available: list[SnapshotActionCandidate] = []
    gated: list[SnapshotActionCandidate] = []
    targets: list[InteractiveTargetDto] = []

    drawer_trigger = _has_custom_drawer_trigger(hierarchy)
    seen_labels: set[str] = set()

    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node) or is_protected_security_widget(node):
            continue
        if not (node.clickable or node.editable):
            continue
        targets.append(
            InteractiveTargetDto(
                node_id=node.node_id,
                resource_id=node.resource_id,
                text=node.text,
                content_desc=node.content_desc,
                editable=node.editable,
                clickable=node.clickable,
                bounds={
                    "left": node.bounds.left,
                    "top": node.bounds.top,
                    "right": node.bounds.right,
                    "bottom": node.bounds.bottom,
                },
            )
        )
        lbl = (node.text or node.content_desc or node.resource_id or node.node_id).strip()
        if not lbl or lbl in seen_labels:
            continue
        seen_labels.add(lbl)
        low = f"{node.resource_id} {node.text} {node.content_desc}".lower()

        if drawer_trigger is not None and node.node_id == drawer_trigger.node_id:
            if role == "landing":
                sel_dict: dict[str, Any] = {}
                if node.resource_id:
                    sel_dict["resource_id"] = node.resource_id
                elif node.text:
                    sel_dict["text"] = node.text
                elif node.content_desc:
                    sel_dict["content_desc"] = node.content_desc
                available.append(
                    SnapshotActionCandidate(
                        action_id="open_burger_menu",
                        intent="open_burger_menu",
                        label=lbl,
                        kind="open_navigation_drawer",
                        locked=False,
                        unlocks_screen_role="nav_drawer",
                        selector=sel_dict,
                    )
                )
            continue

        if any(h in low for h in _REGISTER_CTA_HINTS) and not node.editable:
            intent = "submit_form" if role == "register_form" else "open_register_form"
            parent = "open_burger_menu" if role == "nav_drawer" else None
            unlock_role: ScreenRoleKind = (
                "account_dashboard" if role == "register_form" else "register_form"
            )
            available.append(
                SnapshotActionCandidate(
                    action_id=intent,
                    intent=intent,
                    label=lbl,
                    kind="submit_and_verify" if intent == "submit_form" else "find_and_tap",
                    locked=False,
                    requires_parent_action=parent,
                    unlocks_screen_role=unlock_role,
                    selector={"text_contains": node.text or lbl},
                )
            )
        elif any(h in low for h in _LOGIN_CTA_HINTS) and not node.editable:
            intent = "submit_form" if role == "login_form" else "open_login_form"
            parent = "open_burger_menu" if role == "nav_drawer" else None
            unlock_role = "account_dashboard" if role == "login_form" else "login_form"
            available.append(
                SnapshotActionCandidate(
                    action_id=intent,
                    intent=intent,
                    label=lbl,
                    kind="submit_and_verify" if intent == "submit_form" else "find_and_tap",
                    locked=False,
                    requires_parent_action=parent,
                    unlocks_screen_role=unlock_role,
                    selector={"text_contains": node.text or lbl},
                )
            )
        elif node.editable:
            available.append(
                SnapshotActionCandidate(
                    action_id=f"input_{node.node_id}",
                    intent="fill_form_input",
                    label=lbl,
                    kind="focus_and_type",
                    locked=False,
                )
            )
        elif node.clickable:
            act_intent = "account_action" if role == "account_dashboard" else "tap_element"
            available.append(
                SnapshotActionCandidate(
                    action_id=f"tap_{node.node_id}",
                    intent=act_intent,
                    label=lbl,
                    kind="find_and_tap",
                    locked=False,
                    requires_parent_action=("submit_form" if role == "account_dashboard" else None),
                    selector={"text": node.text} if node.text else {},
                )
            )

    # Record hidden/locked actions behind closed burger/drawer on landing page
    unlocked_intents = {a.intent for a in available}
    if role == "landing" and drawer_trigger is not None:
        if "open_login_form" not in unlocked_intents:
            gated.append(
                SnapshotActionCandidate(
                    action_id="gated_open_login_form",
                    intent="open_login_form",
                    label="Sign in (скрыто за меню)",
                    kind="find_and_tap",
                    locked=True,
                    requires_parent_action="open_burger_menu",
                    unlocks_screen_role="login_form",
                )
            )
        if "open_register_form" not in unlocked_intents:
            gated.append(
                SnapshotActionCandidate(
                    action_id="gated_open_register_form",
                    intent="open_register_form",
                    label="Create account (скрыто за меню)",
                    kind="find_and_tap",
                    locked=True,
                    requires_parent_action="open_burger_menu",
                    unlocks_screen_role="register_form",
                )
            )

    now_ms = int(time.time() * 1000)
    return ScreenSnapshotDto(
        snapshot_id=f"snap::{norm_dom}::{sig}",
        service_domain=norm_dom,
        screen_signature=sig,
        url_pattern=_normalize_url_pattern(url_bar, norm_dom),
        screen_role=role,
        available_actions=available,
        hidden_gated_actions=gated,
        interactive_targets=targets,
        ocr_texts=list(ocr_texts or [])[:25],
        frame_digest=_compute_frame_digest(pfvf_frame),
        captured_at_ms=now_ms,
    )


def _preset_matches_live_hierarchy(
    preset: AtomicActionPreset,
    hierarchy: ScreenHierarchyPayload,
) -> bool:
    """Verify whether `preset`'s compiled selector matches at least one node on `hierarchy`."""
    steps = preset.to_scenario_steps()
    if not steps:
        return False
    first = steps[0]
    sel: ElementSelector | None = getattr(first, "selector", None)
    if not isinstance(first, (HumanTapStep, WaitForElementStep)) or sel is None:
        return True
    for node in hierarchy.nodes:
        if is_browser_omnibox_node(node) or is_protected_security_widget(node):
            continue
        if sel.matches(node, screen_package=hierarchy.package_name):
            return True
    return False


class ServiceMapStore:
    """PostgreSQL 17 store for `service_screen_snapshots` and `service_navigation_maps`."""

    def __init__(
        self,
        *,
        dsn: str | None = None,
        schema: str = "public",
        db_path: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._db: SqlAdapter = build_sql_adapter(dsn=dsn, schema=schema, db_path=db_path)
        with self._lock:
            self._init_schema()

    @property
    def backend_kind(self) -> DatabaseBackendKind:
        return self._db.backend_kind

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _init_schema(self) -> None:
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS service_screen_snapshots (
                snapshot_id TEXT PRIMARY KEY,
                service_domain TEXT NOT NULL,
                screen_signature TEXT NOT NULL,
                url_pattern TEXT NOT NULL DEFAULT '',
                screen_role TEXT NOT NULL DEFAULT 'content',
                available_actions_json TEXT NOT NULL DEFAULT '[]',
                hidden_gated_actions_json TEXT NOT NULL DEFAULT '[]',
                interactive_targets_json TEXT NOT NULL DEFAULT '[]',
                ocr_texts_json TEXT NOT NULL DEFAULT '[]',
                frame_digest TEXT NOT NULL DEFAULT '',
                captured_at_ms BIGINT NOT NULL
            )
            """
        )
        self._db.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_service_screen_snapshots_domain
            ON service_screen_snapshots (service_domain, screen_role)
            """
        )
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS service_navigation_maps (
                map_id TEXT PRIMARY KEY,
                service_domain TEXT NOT NULL,
                goal_intent TEXT NOT NULL,
                parent_action_id TEXT NOT NULL DEFAULT '',
                action_id TEXT NOT NULL,
                from_signature TEXT NOT NULL,
                to_signature TEXT NOT NULL,
                from_screen_role TEXT NOT NULL DEFAULT 'content',
                unlocks_screen_role TEXT NOT NULL DEFAULT 'content',
                unlocked_actions_json TEXT NOT NULL DEFAULT '[]',
                atomic_preset_json TEXT NOT NULL,
                verified_count INTEGER NOT NULL DEFAULT 1,
                avg_step_ms INTEGER NOT NULL DEFAULT 0,
                updated_at_ms BIGINT NOT NULL
            )
            """
        )
        self._db.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_service_navigation_maps_domain
            ON service_navigation_maps (service_domain, from_signature, goal_intent)
            """
        )

    def upsert_snapshot(self, snapshot: ScreenSnapshotDto) -> ScreenSnapshotDto:
        now_ms = snapshot.captured_at_ms or int(time.time() * 1000)
        with self._lock:
            existing = self._db.fetchone(
                "SELECT snapshot_id FROM service_screen_snapshots WHERE snapshot_id = %s",
                (snapshot.snapshot_id,),
            )
            avail_json = json.dumps(
                [a.model_dump(mode="json") for a in snapshot.available_actions],
                ensure_ascii=False,
            )
            gated_json = json.dumps(
                [g.model_dump(mode="json") for g in snapshot.hidden_gated_actions],
                ensure_ascii=False,
            )
            targets_json = json.dumps(
                [t.model_dump(mode="json") for t in snapshot.interactive_targets],
                ensure_ascii=False,
            )
            ocr_json = json.dumps(snapshot.ocr_texts, ensure_ascii=False)
            if existing is None:
                self._db.execute(
                    """
                    INSERT INTO service_screen_snapshots (
                        snapshot_id, service_domain, screen_signature, url_pattern,
                        screen_role, available_actions_json, hidden_gated_actions_json,
                        interactive_targets_json, ocr_texts_json, frame_digest, captured_at_ms
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        snapshot.snapshot_id,
                        snapshot.service_domain,
                        snapshot.screen_signature,
                        snapshot.url_pattern,
                        snapshot.screen_role,
                        avail_json,
                        gated_json,
                        targets_json,
                        ocr_json,
                        snapshot.frame_digest,
                        now_ms,
                    ),
                )
            else:
                self._db.execute(
                    """
                    UPDATE service_screen_snapshots
                    SET url_pattern = %s,
                        screen_role = %s,
                        available_actions_json = %s,
                        hidden_gated_actions_json = %s,
                        interactive_targets_json = %s,
                        ocr_texts_json = %s,
                        frame_digest = %s,
                        captured_at_ms = %s
                    WHERE snapshot_id = %s
                    """,
                    (
                        snapshot.url_pattern,
                        snapshot.screen_role,
                        avail_json,
                        gated_json,
                        targets_json,
                        ocr_json,
                        snapshot.frame_digest,
                        now_ms,
                        snapshot.snapshot_id,
                    ),
                )
        return snapshot

    def record_transition_edge(
        self,
        *,
        service_domain: str,
        goal_intent: str,
        action_id: str,
        parent_action_id: str,
        from_snapshot: ScreenSnapshotDto,
        to_snapshot: ScreenSnapshotDto,
        preset: AtomicActionPreset,
        step_duration_ms: int = 0,
    ) -> NavigationEdgeDto:
        norm_dom = normalize_service_domain(service_domain) if service_domain.strip() else "generic"
        map_id = (
            f"edge::{norm_dom}::{from_snapshot.screen_signature}"
            f"::{goal_intent}::{to_snapshot.screen_signature}"
        )
        before_labels = {a.label for a in from_snapshot.available_actions}
        newly_unlocked = [
            a.label for a in to_snapshot.available_actions if a.label not in before_labels
        ]
        now_ms = int(time.time() * 1000)
        preset_norm = preset.model_copy(update={"service_domain": norm_dom}, deep=True)
        preset_json = json.dumps(preset_norm.model_dump(mode="json"), ensure_ascii=False)
        unlocked_json = json.dumps(newly_unlocked, ensure_ascii=False)

        with self._lock:
            existing = self._db.fetchone(
                "SELECT * FROM service_navigation_maps WHERE map_id = %s",
                (map_id,),
            )
            if existing is None:
                v_cnt = 1
                avg_ms = max(0, step_duration_ms)
                self._db.execute(
                    """
                    INSERT INTO service_navigation_maps (
                        map_id, service_domain, goal_intent, parent_action_id, action_id,
                        from_signature, to_signature, from_screen_role, unlocks_screen_role,
                        unlocked_actions_json, atomic_preset_json,
                        verified_count, avg_step_ms, updated_at_ms
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        map_id,
                        norm_dom,
                        goal_intent,
                        parent_action_id,
                        action_id,
                        from_snapshot.screen_signature,
                        to_snapshot.screen_signature,
                        from_snapshot.screen_role,
                        to_snapshot.screen_role,
                        unlocked_json,
                        preset_json,
                        v_cnt,
                        avg_ms,
                        now_ms,
                    ),
                )
            else:
                prev_cnt = int(existing["verified_count"] or 1)
                prev_avg = int(existing["avg_step_ms"] or 0)
                v_cnt = prev_cnt + 1
                avg_ms = (
                    int((prev_avg * prev_cnt + max(0, step_duration_ms)) / v_cnt)
                    if step_duration_ms > 0
                    else prev_avg
                )
                self._db.execute(
                    """
                    UPDATE service_navigation_maps
                    SET parent_action_id = %s,
                        action_id = %s,
                        from_screen_role = %s,
                        unlocks_screen_role = %s,
                        unlocked_actions_json = %s,
                        atomic_preset_json = %s,
                        verified_count = %s,
                        avg_step_ms = %s,
                        updated_at_ms = %s
                    WHERE map_id = %s
                    """,
                    (
                        parent_action_id or str(existing["parent_action_id"] or ""),
                        action_id,
                        from_snapshot.screen_role,
                        to_snapshot.screen_role,
                        unlocked_json,
                        preset_json,
                        v_cnt,
                        avg_ms,
                        now_ms,
                        map_id,
                    ),
                )
        return NavigationEdgeDto(
            map_id=map_id,
            service_domain=norm_dom,
            goal_intent=goal_intent,
            parent_action_id=parent_action_id,
            action_id=action_id,
            from_signature=from_snapshot.screen_signature,
            to_signature=to_snapshot.screen_signature,
            from_screen_role=from_snapshot.screen_role,
            unlocks_screen_role=to_snapshot.screen_role,
            unlocked_actions=newly_unlocked,
            preset=preset_norm,
            verified_count=v_cnt,
            avg_step_ms=avg_ms,
            updated_at_ms=now_ms,
        )

    def _row_to_snapshot(self, row: dict[str, Any]) -> ScreenSnapshotDto:
        avail = [
            SnapshotActionCandidate.model_validate(it)
            for it in json.loads(str(row["available_actions_json"] or "[]"))
        ]
        gated = [
            SnapshotActionCandidate.model_validate(it)
            for it in json.loads(str(row["hidden_gated_actions_json"] or "[]"))
        ]
        targets = [
            InteractiveTargetDto.model_validate(it)
            for it in json.loads(str(row["interactive_targets_json"] or "[]"))
        ]
        ocr_list = [str(x) for x in json.loads(str(row["ocr_texts_json"] or "[]"))]
        return ScreenSnapshotDto(
            snapshot_id=str(row["snapshot_id"]),
            service_domain=str(row["service_domain"]),
            screen_signature=str(row["screen_signature"]),
            url_pattern=str(row["url_pattern"] or ""),
            screen_role=row["screen_role"],
            available_actions=avail,
            hidden_gated_actions=gated,
            interactive_targets=targets,
            ocr_texts=ocr_list,
            frame_digest=str(row["frame_digest"] or ""),
            captured_at_ms=int(row["captured_at_ms"] or 0),
        )

    def _row_to_edge(self, row: dict[str, Any]) -> NavigationEdgeDto:
        return NavigationEdgeDto(
            map_id=str(row["map_id"]),
            service_domain=str(row["service_domain"]),
            goal_intent=str(row["goal_intent"]),
            parent_action_id=str(row["parent_action_id"] or ""),
            action_id=str(row["action_id"]),
            from_signature=str(row["from_signature"]),
            to_signature=str(row["to_signature"]),
            from_screen_role=row["from_screen_role"],
            unlocks_screen_role=row["unlocks_screen_role"],
            unlocked_actions=[
                str(x) for x in json.loads(str(row["unlocked_actions_json"] or "[]"))
            ],
            preset=AtomicActionPreset.model_validate(json.loads(str(row["atomic_preset_json"]))),
            verified_count=int(row["verified_count"] or 1),
            avg_step_ms=int(row["avg_step_ms"] or 0),
            updated_at_ms=int(row["updated_at_ms"] or 0),
        )

    def list_snapshots(self, domain: str) -> list[ScreenSnapshotDto]:
        norm_dom = normalize_service_domain(domain)
        with self._lock:
            rows = self._db.fetchall(
                """
                SELECT * FROM service_screen_snapshots
                WHERE service_domain = %s
                ORDER BY captured_at_ms ASC
                """,
                (norm_dom,),
            )
        return [self._row_to_snapshot(r) for r in rows]

    def list_edges(self, domain: str) -> list[NavigationEdgeDto]:
        norm_dom = normalize_service_domain(domain)
        with self._lock:
            rows = self._db.fetchall(
                """
                SELECT * FROM service_navigation_maps
                WHERE service_domain = %s
                ORDER BY verified_count DESC, updated_at_ms DESC
                """,
                (norm_dom,),
            )
        return [self._row_to_edge(r) for r in rows]

    def invalidate_domain_map(self, domain: str) -> int:
        norm_dom = normalize_service_domain(domain)
        if not norm_dom or norm_dom == "generic":
            return 0
        with self._lock:
            return self._db.execute(
                "DELETE FROM service_navigation_maps WHERE service_domain = %s",
                (norm_dom,),
            )

    def has_verified_domain_map(self, domain: str) -> bool:
        if not domain.strip():
            return False
        norm_dom = normalize_service_domain(domain)
        if norm_dom == "generic":
            return False
        with self._lock:
            row = self._db.fetchone(
                """
                SELECT map_id FROM service_navigation_maps
                WHERE service_domain = %s AND verified_count > 0
                LIMIT 1
                """,
                (norm_dom,),
            )
        return row is not None

    def is_action_unlocked_on_screen(
        self,
        domain: str,
        *,
        action_intent: str,
        hierarchy: ScreenHierarchyPayload,
    ) -> bool:
        """Return True ONLY if `action_intent` is directly unlocked on `hierarchy` right now."""
        live_snap = build_screen_snapshot(service_domain=domain, hierarchy=hierarchy)
        if any(a.intent == action_intent and not a.locked for a in live_snap.available_actions):
            return True
        if any(g.intent == action_intent and g.locked for g in live_snap.hidden_gated_actions):
            return False

        edges = self.list_edges(domain)
        direct_edges = [
            e
            for e in edges
            if e.from_signature == live_snap.screen_signature and e.goal_intent == action_intent
        ]
        if direct_edges and _preset_matches_live_hierarchy(direct_edges[0].preset, hierarchy):
            return True
        return False

    def _bfs_edge_chain(
        self,
        edges: list[NavigationEdgeDto],
        *,
        start_signatures: list[str],
        target_intent: str,
        target_role: ScreenRoleKind | None = None,
    ) -> list[NavigationEdgeDto]:
        by_from: dict[str, list[NavigationEdgeDto]] = collections.defaultdict(list)
        for edge in edges:
            by_from[edge.from_signature].append(edge)

        queue: collections.deque[tuple[str, list[NavigationEdgeDto]]] = collections.deque()
        visited: set[str] = set()
        for sig in start_signatures:
            if sig not in visited:
                visited.add(sig)
                queue.append((sig, []))

        while queue:
            cur_sig, path = queue.popleft()
            for edge in by_from.get(cur_sig, []):
                candidate_path = [*path, edge]
                if edge.goal_intent == target_intent or (
                    target_role is not None and edge.unlocks_screen_role == target_role
                ):
                    return candidate_path
                if edge.to_signature not in visited and len(candidate_path) < 6:
                    visited.add(edge.to_signature)
                    queue.append((edge.to_signature, candidate_path))
        return []

    def resolve_causal_prerequisite_chain(
        self,
        domain: str,
        *,
        target_intent: str,
        current_hierarchy: ScreenHierarchyPayload | None = None,
    ) -> list[AtomicActionPreset]:
        """Resolve the full parent-to-child preset chain required to unlock `target_intent`."""
        edges = self.list_edges(domain)
        if not edges:
            return []
        snaps = self.list_snapshots(domain)
        target_role: ScreenRoleKind | None = None
        if target_intent == "open_register_form":
            target_role = "register_form"
        elif target_intent == "open_login_form":
            target_role = "login_form"
        elif target_intent in ("authenticated_account", "submit_form", "explore_account"):
            target_role = "account_dashboard"

        start_sigs: list[str] = []
        if current_hierarchy is not None:
            start_sigs.append(compute_screen_signature(current_hierarchy))
        if not start_sigs:
            landing_sigs = [s.screen_signature for s in snaps if s.screen_role == "landing"]
            start_sigs.extend(landing_sigs or [edges[0].from_signature])

        chain = self._bfs_edge_chain(
            edges,
            start_signatures=start_sigs,
            target_intent=target_intent,
            target_role=target_role,
        )
        return [e.preset for e in chain]

    def resolve_fast_presets_for_screen(
        self,
        domain: str,
        *,
        target_intent: str,
        current_hierarchy: ScreenHierarchyPayload,
    ) -> tuple[list[AtomicActionPreset], bool]:
        """Return `(fast_presets, drift_detected)` for `fast_mapped_run` on `current_hierarchy`."""
        if not self.has_verified_domain_map(domain):
            return [], False

        cur_sig = compute_screen_signature(current_hierarchy)
        edges = self.list_edges(domain)
        target_role: ScreenRoleKind | None = (
            "register_form"
            if target_intent == "open_register_form"
            else ("login_form" if target_intent == "open_login_form" else None)
        )
        chain = self._bfs_edge_chain(
            edges,
            start_signatures=[cur_sig],
            target_intent=target_intent,
            target_role=target_role,
        )
        if not chain:
            return [], True

        first_preset = chain[0].preset
        if not _preset_matches_live_hierarchy(first_preset, current_hierarchy):
            return [], True

        return [e.preset for e in chain], False

    def build_action_tree(self, domain: str) -> ServiceActionTreeDto:
        """Assemble the hierarchical `ServiceActionTreeDto` (`Дерево Действий`) from PG tables."""
        norm_dom = normalize_service_domain(domain)
        snaps = self.list_snapshots(norm_dom)
        edges = self.list_edges(norm_dom)
        snap_by_sig = {s.screen_signature: s for s in snaps}
        edges_by_from: dict[str, list[NavigationEdgeDto]] = collections.defaultdict(list)
        incoming_sigs: set[str] = set()
        for e in edges:
            edges_by_from[e.from_signature].append(e)
            if e.to_signature != e.from_signature:
                incoming_sigs.add(e.to_signature)

        root_sigs = [
            s.screen_signature
            for s in snaps
            if s.screen_role == "landing" or s.screen_signature not in incoming_sigs
        ]
        if not root_sigs and snaps:
            root_sigs = [snaps[0].screen_signature]

        def _build_node(sig: str, ancestor_sigs: frozenset[str]) -> ActionTreeNodeDto:
            snap = snap_by_sig.get(sig)
            role: ScreenRoleKind = snap.screen_role if snap is not None else "content"
            url_pat = snap.url_pattern if snap is not None else ""
            unlocked = list(snap.available_actions) if snap is not None else []
            locked = list(snap.hidden_gated_actions) if snap is not None else []
            branches: list[ActionTreeBranchDto] = []
            for edge in edges_by_from.get(sig, []):
                child_node: ActionTreeNodeDto | None = None
                if edge.to_signature not in ancestor_sigs and edge.to_signature in snap_by_sig:
                    child_node = _build_node(
                        edge.to_signature,
                        ancestor_sigs | {edge.to_signature},
                    )
                branches.append(
                    ActionTreeBranchDto(
                        action_id=edge.action_id,
                        goal_intent=edge.goal_intent,
                        title_ru=edge.preset.title_ru,
                        parent_action_id=edge.parent_action_id,
                        from_signature=edge.from_signature,
                        to_signature=edge.to_signature,
                        unlocks_screen_role=edge.unlocks_screen_role,
                        unlocked_actions=edge.unlocked_actions,
                        verified_count=edge.verified_count,
                        preset=edge.preset,
                        target_node=child_node,
                    )
                )
            return ActionTreeNodeDto(
                screen_signature=sig,
                screen_role=role,
                url_pattern=url_pat,
                unlocked_actions=unlocked,
                locked_actions=locked,
                branches=branches,
            )

        seen_roots: list[str] = []
        for r_sig in root_sigs:
            if r_sig not in seen_roots:
                seen_roots.append(r_sig)

        roots = [_build_node(r_sig, frozenset({r_sig})) for r_sig in seen_roots]
        return ServiceActionTreeDto(
            service_domain=norm_dom,
            roots=roots,
            total_nodes=len(snaps),
            total_edges=len(edges),
        )

    def get_domain_map(self, domain: str) -> ServiceDomainMapDetailDto | None:
        norm_dom = normalize_service_domain(domain)
        snaps = self.list_snapshots(norm_dom)
        edges = self.list_edges(norm_dom)
        if not snaps and not edges:
            return None
        mode: Literal["recon_first_run", "fast_mapped_run"] = (
            "fast_mapped_run" if any(e.verified_count > 0 for e in edges) else "recon_first_run"
        )
        return ServiceDomainMapDetailDto(
            service_domain=norm_dom,
            execution_mode_ready=mode,
            snapshots=snaps,
            edges=edges,
            action_tree=self.build_action_tree(norm_dom),
        )

    def list_domain_summaries(self) -> list[ServiceMapSummaryDto]:
        with self._lock:
            snap_rows = self._db.fetchall(
                """
                SELECT service_domain, COUNT(*) AS cnt, MAX(captured_at_ms) AS last_ts
                FROM service_screen_snapshots
                GROUP BY service_domain
                ORDER BY last_ts DESC
                """
            )
        summaries: list[ServiceMapSummaryDto] = []
        for row in snap_rows:
            dom = str(row["service_domain"])
            snaps = self.list_snapshots(dom)
            edges = self.list_edges(dom)
            roles: list[ScreenRoleKind] = []
            for s in snaps:
                if s.screen_role not in roles:
                    roles.append(s.screen_role)
            last_edge_ts = max((e.updated_at_ms for e in edges), default=0)
            last_ts = max(int(row["last_ts"] or 0), last_edge_ts)
            summaries.append(
                ServiceMapSummaryDto(
                    service_domain=dom,
                    execution_mode_ready=(
                        "fast_mapped_run"
                        if any(e.verified_count > 0 for e in edges)
                        else "recon_first_run"
                    ),
                    snapshots_count=len(snaps),
                    edges_count=len(edges),
                    screen_roles=roles,
                    updated_at_ms=last_ts,
                )
            )
        return summaries


class ContinuousSnapshotRecorder:
    """Captures continuous snapshots and causal Action Tree transitions into `ServiceMapStore`."""

    def __init__(self, *, map_store: ServiceMapStore) -> None:
        self._map_store = map_store

    @property
    def map_store(self) -> ServiceMapStore:
        return self._map_store

    def capture_snapshot(
        self,
        *,
        service_domain: str,
        hierarchy: ScreenHierarchyPayload | None,
        ocr_texts: list[str] | None = None,
        pfvf_frame: bytes | None = None,
    ) -> ScreenSnapshotDto | None:
        if hierarchy is None or not hierarchy.nodes:
            return None
        snap = build_screen_snapshot(
            service_domain=service_domain,
            hierarchy=hierarchy,
            ocr_texts=ocr_texts,
            pfvf_frame=pfvf_frame,
        )
        if snap.service_domain in ("", "generic"):
            return None
        return self._map_store.upsert_snapshot(snap)

    def record_transition(
        self,
        *,
        service_domain: str,
        before_snapshot: ScreenSnapshotDto | None,
        after_snapshot: ScreenSnapshotDto | None,
        preset: AtomicActionPreset | None,
        parent_action_id: str = "",
        step_duration_ms: int = 0,
    ) -> NavigationEdgeDto | None:
        if before_snapshot is None or after_snapshot is None or preset is None:
            return None
        if before_snapshot.screen_signature == after_snapshot.screen_signature:
            return None
        dom = service_domain or after_snapshot.service_domain or before_snapshot.service_domain
        if not dom or dom == "generic":
            return None
        return self._map_store.record_transition_edge(
            service_domain=dom,
            goal_intent=preset.intent,
            action_id=preset.preset_id,
            parent_action_id=parent_action_id,
            from_snapshot=before_snapshot,
            to_snapshot=after_snapshot,
            preset=preset,
            step_duration_ms=step_duration_ms,
        )
