"""Reconfigurable Atomic JSON Action Presets (`AtomicActionPreset`, `phonefarm.preset.v1`),
Causal Action Tree Capability Links (`requires_capability` / `unlocks_capabilities`),
Bidirectional Scenario Compilation, and PostgreSQL 17 `ActionPresetVault` (`Track 18`).
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.db.sql_adapter import DatabaseBackendKind, SqlAdapter, build_sql_adapter
from phonefarm.domain.entity_vault import normalize_service_domain
from phonefarm.domain.scenario import (
    AssertElementStep,
    BlockFaultPolicy,
    ElementSelector,
    HumanSwipeStep,
    HumanTapStep,
    HumanTypeStep,
    LaunchAppStep,
    PauseForOperatorStep,
    PressKeyStep,
    ScenarioStep,
    ScrollToElementStep,
    StepPostCheck,
    WaitForElementStep,
)

if TYPE_CHECKING:
    from phonefarm.domain.scenario import ScenarioDefinition

AtomicPresetKind = Literal[
    "inspect_snapshot",
    "wait_page_ready",
    "open_navigation_drawer",
    "find_and_tap",
    "focus_and_type",
    "toggle_control",
    "scroll_and_scan",
    "submit_and_verify",
    "operator_gate",
]

PresetScopeKind = Literal["universal", "domain"]
PresetSourceKind = Literal["builtin", "llm_discovered", "operator", "scenario_verified"]
PresetMissingFallbackKind = Literal[
    "none",
    "open_navigation_drawer",
    "scroll_and_scan",
    "llm_rebuild",
]

_FORBIDDEN_SECURITY_MARKERS: tuple[str, ...] = (
    "recaptcha-anchor",
    "rc-imageselect",
    "g-recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "turnstile-widget",
    "altcha",
    "not a robot",
    "я не робот",
)

BURGER_MENU_SELECTORS: list[dict[str, Any]] = [
    {"text": "☰"},
    {"content_desc": "Open navigation"},
    {"content_desc": "Open menu"},
    {"content_desc": "Navigation"},
    {"content_desc": "Menu"},
    {"content_desc": "Меню"},
    {"content_desc": "Открыть меню"},
    {"content_desc": "Навигация"},
    {"resource_id": "menu-toggle"},
    {"resource_id": "nav-toggle"},
    {"resource_id": "burger-menu"},
    {"resource_id": "hamburger"},
    {"text_contains": "☰"},
    {"text_contains": "Menu"},
    {"text_contains": "Меню"},
]


def _assert_not_captcha_selector(raw_selector: Any, *, kind: AtomicPresetKind) -> None:
    if kind == "operator_gate" or raw_selector is None:
        return
    dumped = json.dumps(raw_selector, ensure_ascii=False).lower()
    for marker in _FORBIDDEN_SECURITY_MARKERS:
        if marker in dumped:
            raise ValueError(
                f"Safety Interlock: запрещено нацеливать автоматический пресет «{kind}» "
                f"на защитный виджет CAPTCHA/антибота («{marker}»)"
            )


class PresetPreCheckSpec(BaseModel):
    """Declarative precondition checked against live screen snapshot before executing preset."""

    model_config = ConfigDict(extra="forbid")

    require_not_booting: bool = True
    require_url_domain: str = ""
    expected_selector: dict[str, Any] | None = None
    fallback_if_missing: PresetMissingFallbackKind = "none"


class PresetPostCheckSpec(BaseModel):
    """Declarative post-condition verified after executing an atomic preset."""

    model_config = ConfigDict(extra="forbid")

    expect_screen_change: bool = False
    expect_selector: dict[str, Any] | None = None
    verify_text_applied: bool = False
    settle_ms: int = Field(default=220, ge=0, le=10000)


class AtomicActionPreset(BaseModel):
    """Minimal, reconfigurable JSON action preset with causal Action Tree links."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["phonefarm.preset.v1"] = "phonefarm.preset.v1"
    preset_id: str = Field(min_length=1)
    kind: AtomicPresetKind
    intent: str = Field(min_length=1)
    title_ru: str = Field(min_length=1)
    service_domain: str = ""
    parent_preset_id: str | None = None
    requires_capability: str | None = None
    unlocks_capabilities: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    precheck: PresetPreCheckSpec = Field(default_factory=PresetPreCheckSpec)
    postcheck: PresetPostCheckSpec = Field(default_factory=PresetPostCheckSpec)

    def reconfigure(self, **param_updates: Any) -> AtomicActionPreset:
        """Return a new reconfigured copy of this atomic JSON preset."""
        merged = dict(self.params)
        merged.update(param_updates)
        return self.model_copy(update={"params": merged}, deep=True)

    def _resolve_selector(
        self,
        *,
        fallback_selectors: list[dict[str, Any]] | None = None,
    ) -> ElementSelector:
        raw_sel = self.params.get("selector")
        _assert_not_captcha_selector(raw_sel, kind=self.kind)
        if isinstance(raw_sel, dict) and raw_sel:
            return ElementSelector.model_validate(raw_sel)

        target_rid = str(self.params.get("resource_id") or "").strip()
        target_txt = str(self.params.get("target_text") or "").strip()
        _assert_not_captcha_selector(
            {"resource_id": target_rid, "text": target_txt},
            kind=self.kind,
        )
        candidates: list[dict[str, Any]] = []
        if target_rid:
            candidates.append({"resource_id": target_rid})
        if target_txt:
            candidates.append({"text": target_txt})
            candidates.append({"text_contains": target_txt})
            candidates.append({"content_desc": target_txt})
        if fallback_selectors:
            candidates.extend(fallback_selectors)
        if not candidates:
            candidates.append({"class_name": "android.view.View"})
        if len(candidates) == 1:
            return ElementSelector.model_validate(candidates[0])
        return ElementSelector.model_validate({"any_of": candidates})

    def to_scenario_steps(
        self,
        *,
        block_id: str = "",
        block_title: str = "",
        service_id: str = "",
        fault_policy: BlockFaultPolicy = "stop_on_error",
    ) -> list[ScenarioStep]:
        """Compile this atomic JSON preset into validated `ScenarioStep` object(s)."""
        _assert_not_captcha_selector(self.params, kind=self.kind)
        step_id = f"{block_id}__{self.preset_id}" if block_id else self.preset_id
        dom = normalize_service_domain(self.service_domain) if self.service_domain.strip() else ""
        if dom == "generic":
            dom = ""
        timeout_ms = int(self.params.get("timeout_ms") or 6000)
        optional = bool(self.params.get("optional", False))

        meta: dict[str, Any] = {
            "title": self.title_ru,
            "block_id": block_id,
            "block_title": block_title or self.title_ru,
            "service_id": service_id,
            "service_domain": dom,
            "fault_policy": fault_policy,
        }

        expect_sel_raw = self.postcheck.expect_selector or self.params.get("expect_selector")
        expect_sel = (
            ElementSelector.model_validate(expect_sel_raw)
            if isinstance(expect_sel_raw, dict) and expect_sel_raw
            else None
        )

        if self.kind in ("inspect_snapshot", "wait_page_ready"):
            sel = self._resolve_selector(
                fallback_selectors=[
                    {"resource_id": "com.android.chrome:id/url_bar"},
                    {"class_name": "android.widget.Button"},
                    {"class_name": "android.widget.TextView"},
                ]
            )
            return [
                WaitForElementStep(
                    **meta,
                    id=step_id,
                    action="wait_for_element",
                    selector=sel,
                    timeout_ms=timeout_ms,
                    optional=optional,
                )
            ]

        if self.kind == "open_navigation_drawer":
            sel = self._resolve_selector(fallback_selectors=BURGER_MENU_SELECTORS)
            post_chk = (
                StepPostCheck(
                    expect_any_selector=expect_sel,
                    settle_ms=self.postcheck.settle_ms,
                    retry_tap_on_mismatch=True,
                )
                if expect_sel is not None
                else None
            )
            return [
                HumanTapStep(
                    **meta,
                    id=step_id,
                    action="human_tap",
                    selector=sel,
                    timeout_ms=timeout_ms,
                    optional=optional,
                    post_check=post_chk,
                )
            ]

        if self.kind in ("find_and_tap", "toggle_control", "submit_and_verify"):
            sel = self._resolve_selector()
            post_chk = (
                StepPostCheck(
                    expect_any_selector=expect_sel,
                    settle_ms=self.postcheck.settle_ms,
                    retry_tap_on_mismatch=self.kind == "submit_and_verify",
                )
                if expect_sel is not None
                else None
            )
            return [
                HumanTapStep(
                    **meta,
                    id=step_id,
                    action="human_tap",
                    selector=sel,
                    timeout_ms=timeout_ms,
                    optional=optional,
                    post_check=post_chk,
                )
            ]

        if self.kind == "focus_and_type":
            sel = self._resolve_selector(
                fallback_selectors=[{"class_name": "android.widget.EditText"}]
            )
            input_text = str(self.params.get("input_text") or self.params.get("text") or " ")
            verify_applied = bool(
                self.postcheck.verify_text_applied or self.params.get("verify_text_applied", True)
            )
            return [
                HumanTypeStep(
                    **meta,
                    id=step_id,
                    action="human_type",
                    selector=sel,
                    text=input_text,
                    timeout_ms=timeout_ms,
                    optional=optional,
                    post_check=StepPostCheck(
                        require_editable=True,
                        verify_text_applied=verify_applied,
                        settle_ms=self.postcheck.settle_ms,
                    ),
                )
            ]

        if self.kind == "scroll_and_scan":
            raw_dir = str(self.params.get("direction") or "up").strip().lower()
            direction: Literal["up", "down", "left", "right"] = (
                raw_dir  # type: ignore[assignment]
                if raw_dir in ("up", "down", "left", "right")
                else "up"
            )
            max_swipes = max(1, min(20, int(self.params.get("max_swipes") or 4)))
            tap_found = bool(self.params.get("tap_when_found", False))
            sel = self._resolve_selector()
            return [
                ScrollToElementStep(
                    **meta,
                    id=step_id,
                    action="scroll_to_element",
                    selector=sel,
                    direction=direction,
                    max_swipes=max_swipes,
                    tap_when_found=tap_found,
                    optional=optional,
                )
            ]

        msg_ru = str(
            self.params.get("message_ru")
            or "Требуется действие человека-оператора (CAPTCHA / 2FA). Нажмите «▶ Продолжить»."
        )
        return [
            PauseForOperatorStep(
                **meta,
                id=step_id,
                action="pause_for_operator",
                message=msg_ru,
            )
        ]


def compile_presets_to_steps(
    presets: Sequence[AtomicActionPreset],
    *,
    block_id: str = "",
    block_title: str = "",
    service_id: str = "",
    fault_policy: BlockFaultPolicy = "stop_on_error",
) -> list[ScenarioStep]:
    """Compile a sequence of `AtomicActionPreset` items into validated `ScenarioStep`s."""
    steps: list[ScenarioStep] = []
    for preset in presets:
        steps.extend(
            preset.to_scenario_steps(
                block_id=block_id,
                block_title=block_title,
                service_id=service_id,
                fault_policy=fault_policy,
            )
        )
    return steps


def step_to_atomic_preset(step: ScenarioStep) -> AtomicActionPreset | None:
    """Deconstruct an imperative `ScenarioStep` into a readable `AtomicActionPreset`."""
    dom = step.service_domain.strip()
    title = step.title.strip() or step.id
    low_id = step.id.lower()
    low_title = title.lower()

    if isinstance(step, PauseForOperatorStep):
        return AtomicActionPreset(
            preset_id=step.id,
            kind="operator_gate",
            intent="human_security_gate",
            title_ru=title,
            service_domain=dom,
            params={"message_ru": step.message},
        )
    if isinstance(step, HumanTypeStep):
        return AtomicActionPreset(
            preset_id=step.id,
            kind="focus_and_type",
            intent="fill_input_field",
            title_ru=title,
            service_domain=dom,
            params={
                "selector": step.selector.model_dump(exclude_none=True),
                "input_text": step.text,
                "optional": step.optional,
                "timeout_ms": step.timeout_ms,
            },
        )
    if isinstance(step, ScrollToElementStep):
        return AtomicActionPreset(
            preset_id=step.id,
            kind="scroll_and_scan",
            intent="scroll_to_discover",
            title_ru=title,
            service_domain=dom,
            params={
                "selector": step.selector.model_dump(exclude_none=True),
                "direction": step.direction,
                "max_swipes": step.max_swipes,
                "tap_when_found": step.tap_when_found,
                "optional": step.optional,
            },
        )
    if isinstance(step, HumanTapStep):
        sel_dump = step.selector.model_dump(exclude_none=True)
        sel_flat = json.dumps(sel_dump, ensure_ascii=False).lower()
        burger_keys = ("burger", "drawer", "☰", "open navigation", "menu-toggle")
        if any(k in low_id or k in low_title or k in sel_flat for k in burger_keys):
            return AtomicActionPreset(
                preset_id=step.id,
                kind="open_navigation_drawer",
                intent="open_burger_menu",
                title_ru=title,
                service_domain=dom,
                unlocks_capabilities=["nav_drawer_open"],
                params={"selector": sel_dump, "timeout_ms": step.timeout_ms},
            )
        toggle_keys = ("consent", "terms", "like", "toggle", "checkbox")
        if any(k in low_id or k in low_title for k in toggle_keys):
            return AtomicActionPreset(
                preset_id=step.id,
                kind="toggle_control",
                intent="toggle_checkbox_or_like",
                title_ru=title,
                service_domain=dom,
                params={"selector": sel_dump, "target_state": "on", "optional": step.optional},
            )
        if any(k in low_id or k in low_title for k in ("submit", "отправ")):
            return AtomicActionPreset(
                preset_id=step.id,
                kind="submit_and_verify",
                intent="submit_form",
                title_ru=title,
                service_domain=dom,
                unlocks_capabilities=["authenticated_account"],
                params={"selector": sel_dump, "timeout_ms": step.timeout_ms},
            )
        return AtomicActionPreset(
            preset_id=step.id,
            kind="find_and_tap",
            intent="tap_interactive_element",
            title_ru=title,
            service_domain=dom,
            params={"selector": sel_dump, "optional": step.optional, "timeout_ms": step.timeout_ms},
        )
    if isinstance(step, (WaitForElementStep, AssertElementStep)):
        return AtomicActionPreset(
            preset_id=step.id,
            kind="inspect_snapshot",
            intent="verify_screen_state",
            title_ru=title,
            service_domain=dom,
            params={
                "selector": step.selector.model_dump(exclude_none=True),
                "timeout_ms": step.timeout_ms,
                "optional": step.optional,
            },
        )
    if isinstance(step, (LaunchAppStep, HumanSwipeStep, PressKeyStep)):
        return None
    return None


def extract_presets_from_scenario(scenario: ScenarioDefinition) -> list[AtomicActionPreset]:
    """Return explicit `scenario.presets` or deconstruct `scenario.steps` into JSON presets."""
    if scenario.presets:
        return [AtomicActionPreset.model_validate(item) for item in scenario.presets]
    extracted: list[AtomicActionPreset] = []
    for step in scenario.steps:
        if step.branch_only:
            continue
        conv = step_to_atomic_preset(step)
        if conv is not None:
            extracted.append(conv)
    return extracted


def load_builtin_atomic_presets(catalog_path: Path | None = None) -> list[AtomicActionPreset]:
    """Load universal minimal JSON presets from `./blocks/atomic_presets_catalog.json`."""
    resolved = (
        catalog_path
        if catalog_path is not None
        else Path(__file__).resolve().parents[4] / "blocks" / "atomic_presets_catalog.json"
    )
    if not resolved.is_file():
        return []
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    items = raw.get("presets", []) if isinstance(raw, dict) else []
    return [AtomicActionPreset.model_validate(it) for it in items if isinstance(it, dict)]


class StoredActionPresetDto(BaseModel):
    """PostgreSQL record representation of a saved or learned `AtomicActionPreset`."""

    model_config = ConfigDict(extra="forbid")

    preset_key: str
    scope: PresetScopeKind
    service_domain: str
    intent: str
    kind: AtomicPresetKind
    title_ru: str
    preset: AtomicActionPreset
    success_count: int = 0
    failure_count: int = 0
    avg_duration_ms: int = 0
    source: PresetSourceKind = "builtin"
    updated_at_ms: int


class StoredPresetBundleDto(BaseModel):
    """PostgreSQL record of a verified full scenario JSON preset pipeline."""

    model_config = ConfigDict(extra="forbid")

    preset_bundle_id: str
    service_domain: str
    goal_ru: str
    presets: list[AtomicActionPreset]
    verified_runs_count: int = 1
    last_verified_at_ms: int


def _compute_preset_key(preset: AtomicActionPreset, scope: PresetScopeKind, domain: str) -> str:
    if scope == "universal":
        return f"universal::{preset.preset_id}"
    sig_raw = json.dumps(
        {
            "domain": domain,
            "preset_id": preset.preset_id,
            "kind": preset.kind,
            "intent": preset.intent,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    digest = hashlib.sha256(sig_raw.encode("utf-8")).hexdigest()[:10]
    return f"domain::{domain}::{preset.intent}::{digest}"


class ActionPresetVault:
    """PostgreSQL 17 vault storing universal & domain-learned `AtomicActionPreset` items."""

    def __init__(
        self,
        *,
        dsn: str | None = None,
        schema: str = "public",
        db_path: Path | None = None,
        catalog_path: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._db: SqlAdapter = build_sql_adapter(dsn=dsn, schema=schema, db_path=db_path)
        with self._lock:
            self._init_schema()
            self._seed_builtins(catalog_path=catalog_path)

    @property
    def backend_kind(self) -> DatabaseBackendKind:
        return self._db.backend_kind

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _init_schema(self) -> None:
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS json_action_presets (
                preset_key TEXT PRIMARY KEY,
                scope TEXT NOT NULL,
                service_domain TEXT NOT NULL DEFAULT '',
                intent TEXT NOT NULL,
                kind TEXT NOT NULL,
                title_ru TEXT NOT NULL,
                preset_json TEXT NOT NULL,
                requires_capability TEXT NOT NULL DEFAULT '',
                unlocks_json TEXT NOT NULL DEFAULT '[]',
                success_count INTEGER NOT NULL DEFAULT 0,
                failure_count INTEGER NOT NULL DEFAULT 0,
                avg_duration_ms INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'builtin',
                updated_at_ms BIGINT NOT NULL
            )
            """
        )
        self._db.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_json_action_presets_domain
            ON json_action_presets (service_domain, scope, success_count)
            """
        )
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS scenario_preset_snapshots (
                preset_bundle_id TEXT PRIMARY KEY,
                service_domain TEXT NOT NULL,
                goal_ru TEXT NOT NULL,
                presets_json TEXT NOT NULL,
                verified_runs_count INTEGER NOT NULL DEFAULT 1,
                last_verified_at_ms BIGINT NOT NULL
            )
            """
        )

    def _seed_builtins(self, *, catalog_path: Path | None = None) -> None:
        builtins = load_builtin_atomic_presets(catalog_path=catalog_path)
        now_ms = int(time.time() * 1000)
        for preset in builtins:
            pkey = _compute_preset_key(preset, "universal", "")
            existing = self._db.fetchone(
                "SELECT preset_key FROM json_action_presets WHERE preset_key = %s",
                (pkey,),
            )
            if existing is None:
                self._db.execute(
                    """
                    INSERT INTO json_action_presets (
                        preset_key, scope, service_domain, intent, kind, title_ru,
                        preset_json, requires_capability, unlocks_json,
                        success_count, failure_count, avg_duration_ms, source, updated_at_ms
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        pkey,
                        "universal",
                        "",
                        preset.intent,
                        preset.kind,
                        preset.title_ru,
                        json.dumps(preset.model_dump(mode="json"), ensure_ascii=False),
                        preset.requires_capability or "",
                        json.dumps(preset.unlocks_capabilities, ensure_ascii=False),
                        1,
                        0,
                        0,
                        "builtin",
                        now_ms,
                    ),
                )

    def _row_to_dto(self, row: dict[str, Any]) -> StoredActionPresetDto:
        parsed_preset = AtomicActionPreset.model_validate(json.loads(str(row["preset_json"])))
        scope_val: PresetScopeKind = (
            "universal" if str(row["scope"]) == "universal" else "domain"
        )
        raw_src = str(row.get("source") or "builtin")
        src_val: PresetSourceKind = (
            raw_src  # type: ignore[assignment]
            if raw_src in ("builtin", "llm_discovered", "operator", "scenario_verified")
            else "builtin"
        )
        return StoredActionPresetDto(
            preset_key=str(row["preset_key"]),
            scope=scope_val,
            service_domain=str(row["service_domain"] or ""),
            intent=str(row["intent"]),
            kind=parsed_preset.kind,
            title_ru=str(row["title_ru"]),
            preset=parsed_preset,
            success_count=int(row["success_count"] or 0),
            failure_count=int(row["failure_count"] or 0),
            avg_duration_ms=int(row["avg_duration_ms"] or 0),
            source=src_val,
            updated_at_ms=int(row["updated_at_ms"] or 0),
        )

    def upsert_preset(
        self,
        preset: AtomicActionPreset,
        *,
        scope: PresetScopeKind | None = None,
        source: PresetSourceKind = "operator",
        verified_success: bool = False,
        duration_ms: int = 0,
    ) -> StoredActionPresetDto:
        """Validate and upsert a reconfigurable JSON action preset into PostgreSQL."""
        _assert_not_captcha_selector(preset.params, kind=preset.kind)
        norm_dom = (
            normalize_service_domain(preset.service_domain)
            if preset.service_domain.strip()
            else ""
        )
        if norm_dom == "generic":
            norm_dom = ""
        resolved_scope: PresetScopeKind = scope or ("domain" if norm_dom else "universal")
        normalized_preset = preset.model_copy(update={"service_domain": norm_dom}, deep=True)
        pkey = _compute_preset_key(normalized_preset, resolved_scope, norm_dom)
        now_ms = int(time.time() * 1000)

        with self._lock:
            existing = self._db.fetchone(
                "SELECT * FROM json_action_presets WHERE preset_key = %s",
                (pkey,),
            )
            inc_succ = 1 if verified_success else 0
            if existing is None:
                self._db.execute(
                    """
                    INSERT INTO json_action_presets (
                        preset_key, scope, service_domain, intent, kind, title_ru,
                        preset_json, requires_capability, unlocks_json,
                        success_count, failure_count, avg_duration_ms, source, updated_at_ms
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        pkey,
                        resolved_scope,
                        norm_dom,
                        normalized_preset.intent,
                        normalized_preset.kind,
                        normalized_preset.title_ru,
                        json.dumps(normalized_preset.model_dump(mode="json"), ensure_ascii=False),
                        normalized_preset.requires_capability or "",
                        json.dumps(normalized_preset.unlocks_capabilities, ensure_ascii=False),
                        inc_succ,
                        0,
                        max(0, duration_ms),
                        source,
                        now_ms,
                    ),
                )
            else:
                prev_succ = int(existing["success_count"] or 0)
                prev_avg = int(existing["avg_duration_ms"] or 0)
                new_succ = prev_succ + inc_succ
                new_avg = (
                    int((prev_avg * prev_succ + max(0, duration_ms)) / max(1, new_succ))
                    if inc_succ and duration_ms > 0
                    else prev_avg
                )
                self._db.execute(
                    """
                    UPDATE json_action_presets
                    SET title_ru = %s,
                        preset_json = %s,
                        requires_capability = %s,
                        unlocks_json = %s,
                        success_count = %s,
                        avg_duration_ms = %s,
                        source = %s,
                        updated_at_ms = %s
                    WHERE preset_key = %s
                    """,
                    (
                        normalized_preset.title_ru,
                        json.dumps(normalized_preset.model_dump(mode="json"), ensure_ascii=False),
                        normalized_preset.requires_capability or "",
                        json.dumps(normalized_preset.unlocks_capabilities, ensure_ascii=False),
                        new_succ,
                        new_avg,
                        source,
                        now_ms,
                        pkey,
                    ),
                )
            saved_row = self._db.fetchone(
                "SELECT * FROM json_action_presets WHERE preset_key = %s",
                (pkey,),
            )
            assert saved_row is not None
            return self._row_to_dto(saved_row)

    def record_verified_presets(
        self,
        presets: Sequence[AtomicActionPreset],
        *,
        source: PresetSourceKind = "scenario_verified",
        duration_ms: int = 0,
    ) -> list[StoredActionPresetDto]:
        """Persist only verified presets from a successful scenario/block execution."""
        saved: list[StoredActionPresetDto] = []
        for preset in presets:
            try:
                _assert_not_captcha_selector(preset.params, kind=preset.kind)
            except ValueError:
                continue
            saved.append(
                self.upsert_preset(
                    preset,
                    source=source,
                    verified_success=True,
                    duration_ms=duration_ms,
                )
            )
        return saved

    def save_verified_bundle(
        self,
        *,
        service_domain: str,
        goal_ru: str,
        presets: Sequence[AtomicActionPreset],
        bundle_id: str | None = None,
    ) -> StoredPresetBundleDto:
        """Persist a verified scenario preset chain into `scenario_preset_snapshots`."""
        norm_dom = normalize_service_domain(service_domain) if service_domain.strip() else "generic"
        serialized_presets = [p.model_dump(mode="json") for p in presets]
        resolved_id = bundle_id or (
            f"bundle::{norm_dom}::"
            + hashlib.sha256(
                json.dumps(serialized_presets, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest()[:12]
        )
        now_ms = int(time.time() * 1000)
        with self._lock:
            existing = self._db.fetchone(
                "SELECT * FROM scenario_preset_snapshots WHERE preset_bundle_id = %s",
                (resolved_id,),
            )
            if existing is None:
                self._db.execute(
                    """
                    INSERT INTO scenario_preset_snapshots (
                        preset_bundle_id, service_domain, goal_ru, presets_json,
                        verified_runs_count, last_verified_at_ms
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        resolved_id,
                        norm_dom,
                        goal_ru,
                        json.dumps(serialized_presets, ensure_ascii=False),
                        1,
                        now_ms,
                    ),
                )
                count = 1
            else:
                count = int(existing["verified_runs_count"] or 0) + 1
                self._db.execute(
                    """
                    UPDATE scenario_preset_snapshots
                    SET goal_ru = %s,
                        presets_json = %s,
                        verified_runs_count = %s,
                        last_verified_at_ms = %s
                    WHERE preset_bundle_id = %s
                    """,
                    (
                        goal_ru,
                        json.dumps(serialized_presets, ensure_ascii=False),
                        count,
                        now_ms,
                        resolved_id,
                    ),
                )
        return StoredPresetBundleDto(
            preset_bundle_id=resolved_id,
            service_domain=norm_dom,
            goal_ru=goal_ru,
            presets=list(presets),
            verified_runs_count=count,
            last_verified_at_ms=now_ms,
        )

    def list_presets(
        self,
        *,
        domain: str | None = None,
        intent: str | None = None,
        scope: PresetScopeKind | None = None,
        verified_only: bool = False,
    ) -> list[StoredActionPresetDto]:
        clauses: list[str] = []
        params: list[Any] = []
        if domain is not None and domain.strip():
            norm_dom = normalize_service_domain(domain)
            if scope == "domain" or verified_only:
                clauses.append("service_domain = %s")
                params.append(norm_dom)
            else:
                clauses.append("(service_domain = %s OR scope = 'universal')")
                params.append(norm_dom)
        if scope is not None:
            clauses.append("scope = %s")
            params.append(scope)
        if intent is not None and intent.strip():
            clauses.append("intent = %s")
            params.append(intent.strip())
        if verified_only:
            clauses.append("success_count > 0")

        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            "SELECT * FROM json_action_presets"
            + where_sql
            + " ORDER BY CASE WHEN scope = 'domain' THEN 0 ELSE 1 END, "
            "success_count DESC, updated_at_ms DESC"
        )
        with self._lock:
            rows = self._db.fetchall(sql, tuple(params))
        return [self._row_to_dto(r) for r in rows]

    def list_bundles(self, *, domain: str | None = None) -> list[StoredPresetBundleDto]:
        with self._lock:
            if domain is not None and domain.strip():
                norm_dom = normalize_service_domain(domain)
                rows = self._db.fetchall(
                    """
                    SELECT * FROM scenario_preset_snapshots
                    WHERE service_domain = %s
                    ORDER BY verified_runs_count DESC, last_verified_at_ms DESC
                    """,
                    (norm_dom,),
                )
            else:
                rows = self._db.fetchall(
                    """
                    SELECT * FROM scenario_preset_snapshots
                    ORDER BY verified_runs_count DESC, last_verified_at_ms DESC
                    """
                )
        out: list[StoredPresetBundleDto] = []
        for row in rows:
            raw_list = json.loads(str(row["presets_json"]))
            out.append(
                StoredPresetBundleDto(
                    preset_bundle_id=str(row["preset_bundle_id"]),
                    service_domain=str(row["service_domain"]),
                    goal_ru=str(row["goal_ru"]),
                    presets=[AtomicActionPreset.model_validate(it) for it in raw_list],
                    verified_runs_count=int(row["verified_runs_count"] or 1),
                    last_verified_at_ms=int(row["last_verified_at_ms"] or 0),
                )
            )
        return out
