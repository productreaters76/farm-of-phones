"""ScenarioRunner Closed-Loop Control System (DSL v1.0-v1.5) with Strict 3-Tier Cascade
(`1: Algorithm + StepPostCheck + Domain Guard -> 2: Algorithm + AI Hot JSON Override -> 3: HITL`),
Verified Selector Patch Persistence & Rollback, Self-Learning Memory (`LlmExperienceStore`),
Stuck Screen / Loop Guard, Post-Type Field Verification, Post-Fitts' Law CLS Coordinate
Re-Verification, Safety Interlock (`CAPTCHA` / `2FA`), `EntityVaultDB` Credential Prompting,
Multi-Service Fault Isolation, and 3-Level Verification.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_serializer

from phonefarm.ai.experience import LlmExperienceStore, canonical_selector_key
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.dal.adb_driver import AdbDeviceDriver
from phonefarm.dal.base import ApkInstallerProvider, DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.entity_vault import (
    CredentialPromptRequest,
    EntityVaultDB,
    normalize_service_domain,
)
from phonefarm.domain.pfdp import (
    ScreenHierarchyPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
)
from phonefarm.domain.scenario import (
    COMPLETE_STEP_ID,
    AiBranchStep,
    AssertElementStep,
    BranchOnElementStep,
    ElementSelector,
    EnsureAppStep,
    HumanLongPressStep,
    HumanSwipeStep,
    HumanTapStep,
    HumanTypeStep,
    LaunchAppStep,
    LoopGateStep,
    PauseForOperatorStep,
    PressKeyStep,
    ScenarioDefinition,
    ScenarioStep,
    ScrollToElementStep,
    StepPostCheck,
    StopAppStep,
    WaitForElementStep,
    render_template,
    validate_scenario_step_dict,
)
from phonefarm.engine.incidents import (
    BlockVerifierAdvisor,
    DomainHijackVerdict,
    HumanOnlyIncidentAdvisor,
    HybridSupervisorAdvisor,
    IncidentAdvice,
    IncidentAdvisor,
    IncidentDecisionAction,
    IncidentStore,
    ScenarioIncident,
    SwipeDirectionName,
    compute_screen_signature,
    detect_active_security_widget,
    extract_browser_url_bar,
    inspect_domain_hijack,
    is_protected_security_widget,
    summarize_visible_elements,
)
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer
from phonefarm.vision.ocr import LocalPfvfOcrEngine, OcrEngine

RunStatus = Literal[
    "running",
    "paused",
    "paused_operator",
    "completed",
    "failed",
    "stopped",
]

ControlTierKind = Literal["tier1_algorithm", "tier2_ai", "tier3_operator"]
PauseReasonKind = Literal[
    "manual_pause",
    "operator_step",
    "security_gate",
    "missing_credentials",
    "incident_escalation",
]

TransitionKind = Literal[
    "linear",
    "explicit",
    "branch_match",
    "branch_default",
    "ai_branch",
    "ai_fallback",
    "ai_healing_jump",
    "operator_skip",
    "block_fault_isolated",
]

_VAR_REF_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_MAX_DOMAIN_GUARD_RETRIES = 2

_PLACEHOLDER_SECRETS: frozenset[str] = frozenset(
    {
        "",
        "введитепарольвдашборде",
        "changeme",
        "<password>",
    }
)


class StepVerificationError(RuntimeError):
    """Raised when `StepPostCheck` or Safety Interlock detects a step mismatch (`e_k != 0`)."""


class DomainHijackError(StepVerificationError):
    """Raised when `Domain Guard` detects an ad redirect or foreign domain in `id=url_bar`."""

    def __init__(self, verdict: DomainHijackVerdict, step_id: str) -> None:
        self.verdict = verdict
        self.step_id = step_id
        super().__init__(
            f"Domain Guard САР на шаге «{step_id}»: открыт «{verdict.actual_url}» "
            f"({verdict.reason_ru})"
        )


def _is_missing_credential_value(raw_val: str) -> bool:
    return raw_val.strip().lower() in _PLACEHOLDER_SECRETS


def _extract_step_suffix(step_id: str, block_id: str) -> str:
    if block_id and step_id.startswith(f"{block_id}__"):
        return step_id[len(block_id) + 2 :]
    if "__" in step_id:
        return step_id.split("__", 1)[1]
    return step_id


def _step_selector_signature(step: ScenarioStep) -> str:
    sel = getattr(step, "selector", None)
    if isinstance(sel, ElementSelector):
        return canonical_selector_key(sel.model_dump(exclude_none=True))
    return step.action


def resolve_safe_apk_path(apps_dir: Path, filename: str) -> Path:
    """Validate `.apk` basename and ensure it stays strictly inside `apps_dir`."""
    cleaned = filename.strip()
    if (
        not cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or Path(cleaned).name != cleaned
        or not cleaned.lower().endswith(".apk")
    ):
        raise ValueError(f"Недопустимое имя APK-файла: «{filename}»")
    base_resolved = apps_dir.resolve()
    target = (base_resolved / cleaned).resolve()
    if target.parent != base_resolved:
        raise ValueError(f"Выход за пределы каталога приложений запрещен: «{filename}»")
    return target


async def install_apk_on_registered_device(
    *,
    registry: DeviceRegistry,
    driver: DeviceDriver,
    apk_path: Path,
    grant_permissions: bool = True,
) -> str:
    """Install a local `.apk` onto `driver` via DAL ApkInstallerProvider or AdbDeviceDriver."""
    if not apk_path.is_file():
        raise FileNotFoundError(
            f"APK-файл «{apk_path.name}» не найден в каталоге ./apps/ "
            "(загрузите его через Веб-дашборд или положите в папку ./apps/)"
        )
    if isinstance(driver, AdbDeviceDriver):
        return await driver.install_apk(apk_path, grant_permissions=grant_permissions)

    for kind in ("physical", "virtual"):
        prov = registry.get_provider(kind)
        if isinstance(prov, ApkInstallerProvider):
            managed = prov.list_managed_device_ids()
            if not managed or driver.device_id in managed or driver.driver_kind == kind:
                return await prov.install_apk(
                    driver.device_id,
                    apk_path,
                    grant_permissions=grant_permissions,
                )
    raise RuntimeError(
        f"Драйвер устройства «{driver.device_id}» ({driver.driver_kind}) "
        "не поддерживает прямую установку APK"
    )


class RunLogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp_ms: int
    level: Literal["info", "success", "warning", "error"]
    step_id: str | None = None
    message: str


class StepTransitionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp_ms: int
    from_step_id: str
    to_step_id: str
    transition_kind: TransitionKind
    label: str = ""


class AiDecisionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp_ms: int
    step_id: str
    decision_kind: Literal[
        "ai_branch",
        "ai_healing",
        "ai_override",
        "ai_security_hint",
        "ai_verification",
    ]
    used_ai: bool
    ai_model: str
    chosen_branch: str | None = None
    target_step_id: str | None = None
    action: str | None = None
    reason: str
    latency_ms: int | None = None
    fallback_used: bool = False


class ConfigOverrideRecord(BaseModel):
    """Negative-feedback runtime JSON step patch with `previous_config` history."""

    model_config = ConfigDict(extra="forbid")

    override_id: str
    timestamp_ms: int
    step_id: str
    block_id: str = ""
    service_domain: str = ""
    step_suffix: str = ""
    previous_config: dict[str, Any]
    new_config: dict[str, Any]
    reason: str = ""
    status: Literal["active", "persisted", "rolled_back"] = "active"


class BlockVerificationItem(BaseModel):
    """Per-block correctness verdict inside `RunVerificationReport`."""

    model_config = ConfigDict(extra="forbid")

    block_id: str
    block_title: str = ""
    service_domain: str = ""
    status: Literal["verified", "warning", "failed"]
    isolated: bool = False
    used_ai_check: bool = False
    summary_ru: str = ""


class RunVerificationReport(BaseModel):
    """3-level closed-loop correctness report (Steps -> Blocks -> Overall Scenario)."""

    model_config = ConfigDict(extra="forbid")

    overall_status: Literal["verified", "partial", "failed"]
    summary_ru: str
    verified_steps_count: int = 0
    overridden_steps_count: int = 0
    blocks: list[BlockVerificationItem] = Field(default_factory=list)


class RunState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    device_id: str
    scenario_id: str
    scenario_name: str
    status: RunStatus
    active_tier: ControlTierKind = "tier1_algorithm"
    pause_reason: PauseReasonKind | None = None
    security_hint_ru: str | None = None
    credential_request: CredentialPromptRequest | None = None
    current_step_index: int = 0
    total_steps: int
    current_step_id: str | None = None
    started_at_ms: int
    finished_at_ms: int | None = None
    error_message: str | None = None
    pause_on_error: bool = False
    operator_message: str | None = None
    active_incident_id: str | None = None
    variables: dict[str, str] = Field(default_factory=dict)
    logs: list[RunLogEntry] = Field(default_factory=list)
    transitions: list[StepTransitionRecord] = Field(default_factory=list)
    ai_decisions: list[AiDecisionRecord] = Field(default_factory=list)
    config_overrides: list[ConfigOverrideRecord] = Field(default_factory=list)
    verification_report: RunVerificationReport | None = None
    _credential_variable_names: set[str] = PrivateAttr(default_factory=set)

    @field_serializer("variables")
    def _serialize_variables(self, variables: dict[str, str]) -> dict[str, str]:
        return {
            key: value
            for key, value in variables.items()
            if key not in self._credential_variable_names
        }


class _ActiveRunContext:
    def __init__(
        self,
        *,
        state: RunState,
        driver: DeviceDriver,
        scenario: ScenarioDefinition,
        registry: DeviceRegistry,
        ocr_engine: OcrEngine,
        incident_store: IncidentStore,
        incident_advisor: IncidentAdvisor,
        module_controller: RuntimeModuleController,
        entity_vault: EntityVaultDB | None,
        experience_store: LlmExperienceStore | None = None,
        apps_dir: Path,
        delay_scale: float,
        pause_on_error: bool,
        auto_persist_overrides: bool = True,
    ) -> None:
        self.state = state
        for step in scenario.steps:
            if step.credential_binding is not None:
                state._credential_variable_names.update(
                    v
                    for v in (
                        step.credential_binding.login_var,
                        step.credential_binding.password_var,
                    )
                    if v
                )
        self.driver = driver
        self.scenario = scenario
        self.runtime_steps: list[ScenarioStep] = [st.model_copy(deep=True) for st in scenario.steps]
        self.registry = registry
        self.ocr_engine = ocr_engine
        self.incident_store = incident_store
        self.incident_advisor = incident_advisor
        self.module_controller = module_controller
        self.entity_vault = entity_vault
        self.experience_store = experience_store
        self.apps_dir = apps_dir
        self.delay_scale = max(0.0, delay_scale)
        self.pause_on_error = pause_on_error
        self.auto_persist_overrides = auto_persist_overrides
        self.synth = HumanMotoricsSynthesizer(profile=scenario.human_profile)
        self._step_index_map: dict[str, int] = {st.id: i for i, st in enumerate(self.runtime_steps)}
        self._last_transition_kind: TransitionKind = "linear"
        self._last_transition_label: str = ""
        self._typed_since_last_nav: bool = False
        self._verified_steps_count: int = 0
        self._loop_counters: dict[str, int] = {}
        self._block_verdicts: dict[str, BlockVerificationItem] = {}
        self._pending_step_overrides: dict[int, ConfigOverrideRecord] = {}
        self._active_guard_block_id: str = ""
        self._active_guard_domain: str = ""
        self._prev_guard_domain: str = ""
        self._confirmed_current_block_domain: bool = False
        self._last_launch_mono: float = 0.0
        self.resume_event = asyncio.Event()
        self.resume_event.set()
        self.pending_decision: IncidentDecisionAction | None = None
        self.pending_decision_note: str = ""
        self.stop_requested = False
        self.done_event = asyncio.Event()
        self.task: asyncio.Task[None] | None = None

    def add_log(
        self,
        level: Literal["info", "success", "warning", "error"],
        message: str,
        step_id: str | None = None,
    ) -> None:
        entry = RunLogEntry(
            timestamp_ms=int(time.time() * 1000),
            level=level,
            step_id=step_id,
            message=message,
        )
        self.state.logs.append(entry)
        self.registry.publish_event(
            {
                "event": "run.log",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "entry": entry.model_dump(),
            }
        )

    def record_transition(
        self,
        from_step_id: str,
        to_step_id: str,
        kind: TransitionKind,
        label: str = "",
    ) -> None:
        rec = StepTransitionRecord(
            timestamp_ms=int(time.time() * 1000),
            from_step_id=from_step_id,
            to_step_id=to_step_id,
            transition_kind=kind,
            label=label,
        )
        self.state.transitions.append(rec)
        self.registry.publish_event(
            {
                "event": "run.step.transition",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "transition": rec.model_dump(),
            }
        )

    def record_ai_decision(
        self,
        *,
        step_id: str,
        decision_kind: Literal[
            "ai_branch",
            "ai_healing",
            "ai_override",
            "ai_security_hint",
            "ai_verification",
        ],
        used_ai: bool,
        reason: str,
        chosen_branch: str | None = None,
        target_step_id: str | None = None,
        action: str | None = None,
        latency_ms: int | None = None,
        fallback_used: bool = False,
    ) -> None:
        rec = AiDecisionRecord(
            timestamp_ms=int(time.time() * 1000),
            step_id=step_id,
            decision_kind=decision_kind,
            used_ai=used_ai,
            ai_model=self.module_controller.snapshot().ai_model or "ai-supervisor",
            chosen_branch=chosen_branch,
            target_step_id=target_step_id,
            action=action,
            reason=reason,
            latency_ms=latency_ms,
            fallback_used=fallback_used,
        )
        self.state.ai_decisions.append(rec)
        self.registry.publish_event(
            {
                "event": "run.ai.decision",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "decision": rec.model_dump(),
            }
        )

    def broadcast_status(self) -> None:
        self.registry.publish_event(
            {
                "event": "run.status",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "status": self.state.status,
                "active_tier": self.state.active_tier,
                "pause_reason": self.state.pause_reason,
                "security_hint_ru": self.state.security_hint_ru,
                "credential_request": (
                    self.state.credential_request.model_dump()
                    if self.state.credential_request is not None
                    else None
                ),
                "current_step_index": self.state.current_step_index,
                "total_steps": self.state.total_steps,
                "current_step_id": self.state.current_step_id,
                "error_message": self.state.error_message,
                "operator_message": self.state.operator_message,
                "active_incident_id": self.state.active_incident_id,
            }
        )

    async def checkpoint(self) -> None:
        if self.stop_requested:
            raise asyncio.CancelledError("Stopped by operator")
        await self.resume_event.wait()
        if self.stop_requested:
            raise asyncio.CancelledError("Stopped by operator")

    async def scaled_sleep_ms(self, duration_ms: int) -> None:
        if self.delay_scale <= 0.0 or duration_ms <= 0:
            return
        await asyncio.sleep((duration_ms * self.delay_scale) / 1000.0)

    def _resolve_jump_index(self, target_step_id: str) -> int:
        if target_step_id == COMPLETE_STEP_ID:
            return len(self.runtime_steps)
        if target_step_id not in self._step_index_map:
            raise RuntimeError(f"Целевой шаг перехода «{target_step_id}» не найден в сценарии")
        return self._step_index_map[target_step_id]

    def _next_linear_index(self, current_idx: int, *, skip_branch_only: bool) -> int:
        nxt = current_idx + 1
        while skip_branch_only and nxt < len(self.runtime_steps):
            if not self.runtime_steps[nxt].branch_only:
                break
            nxt += 1
        return nxt

    def _next_block_entry_index(self, current_idx: int, failed_block_id: str) -> int:
        nxt = current_idx + 1
        while nxt < len(self.runtime_steps):
            cand = self.runtime_steps[nxt]
            if cand.block_id != failed_block_id and not cand.branch_only:
                return nxt
            nxt += 1
        return len(self.runtime_steps)

    def _infer_step_domain(self, step: ScenarioStep) -> str:
        if step.service_domain:
            return normalize_service_domain(step.service_domain)
        for k, v in self.state.variables.items():
            if "url" in k.lower() and v.strip():
                if not step.block_id or k.startswith(f"{step.block_id}__") or k == "login_url":
                    return normalize_service_domain(v)
        return ""

    def _resolve_guard_service_domain(self, step: ScenarioStep) -> str:
        """Resolve explicit `service_domain` declared on a step or its enclosing block."""
        raw = step.service_domain.strip()
        if not raw and step.credential_binding is not None:
            raw = step.credential_binding.service_domain.strip()
        if not raw and step.block_id:
            for cand in self.runtime_steps:
                if cand.block_id == step.block_id:
                    if cand.service_domain.strip():
                        raw = cand.service_domain.strip()
                        break
                    if (
                        cand.credential_binding is not None
                        and cand.credential_binding.service_domain.strip()
                    ):
                        raw = cand.credential_binding.service_domain.strip()
                        break
        if not raw:
            return ""
        norm = normalize_service_domain(raw)
        return "" if norm == "generic" else norm

    def _resolve_block_login_navigation(self, step: ScenarioStep) -> tuple[str, str]:
        """Resolve `(browser_package, login_url)` for Domain Guard fallback re-navigation."""
        browser_pkg = "com.android.chrome"
        login_url = ""

        if step.credential_binding is not None and step.credential_binding.login_url.strip():
            raw_bind_url = step.credential_binding.login_url.strip()
            with contextlib.suppress(Exception):
                login_url = render_template(raw_bind_url, self.state.variables).strip()

        for cand in self.runtime_steps:
            if step.block_id and cand.block_id != step.block_id:
                continue
            if isinstance(cand, LaunchAppStep):
                pkg_rendered = cand.package.strip()
                with contextlib.suppress(Exception):
                    pkg_rendered = render_template(cand.package, self.state.variables).strip()
                if pkg_rendered:
                    browser_pkg = pkg_rendered
                if not login_url and cand.screen_hint.strip():
                    with contextlib.suppress(Exception):
                        cand_hint = render_template(cand.screen_hint, self.state.variables).strip()
                        if cand_hint.lower().startswith(("http://", "https://")):
                            login_url = cand_hint
            if (
                not login_url
                and cand.credential_binding is not None
                and cand.credential_binding.login_url.strip()
            ):
                with contextlib.suppress(Exception):
                    login_url = render_template(
                        cand.credential_binding.login_url.strip(),
                        self.state.variables,
                    ).strip()

        if not login_url and step.block_id:
            blk_url = self.state.variables.get(f"{step.block_id}__login_url", "").strip()
            if blk_url.lower().startswith(("http://", "https://")):
                login_url = blk_url

        if not login_url:
            generic_url = self.state.variables.get("login_url", "").strip()
            if generic_url.lower().startswith(("http://", "https://")):
                login_url = generic_url

        if not login_url:
            expected_dom = self._resolve_guard_service_domain(step)
            if expected_dom:
                login_url = f"https://{expected_dom}"

        return browser_pkg, login_url

    def _track_block_guard_scope(self, step: ScenarioStep) -> None:
        dom = self._resolve_guard_service_domain(step)
        blk_key = step.block_id or dom
        if blk_key != self._active_guard_block_id:
            if self._active_guard_domain and self._active_guard_domain != dom:
                self._prev_guard_domain = self._active_guard_domain
            self._active_guard_block_id = blk_key
            self._active_guard_domain = dom
            self._confirmed_current_block_domain = False

    def _assert_hierarchy_domain_guard(
        self,
        step: ScenarioStep,
        hierarchy: ScreenHierarchyPayload | None,
    ) -> None:
        expected_domain = self._resolve_guard_service_domain(step)
        if not expected_domain or hierarchy is None:
            return
        url_bar_val = extract_browser_url_bar(hierarchy)
        if not url_bar_val:
            return
        verdict = inspect_domain_hijack(url_bar_val, expected_domain)
        if verdict is None:
            self._confirmed_current_block_domain = True
            return

        # Grace window right after LaunchAppStep when transitioning between two service blocks
        # while Chrome has not yet committed the new intent URL over the previous block's tab.
        if (
            not self._confirmed_current_block_domain
            and verdict.ad_marker is None
            and bool(self._prev_guard_domain)
            and verdict.actual_domain == self._prev_guard_domain
            and (time.monotonic() - self._last_launch_mono) < 3.5
        ):
            return

        raise DomainHijackError(verdict, step.id)

    async def _verify_post_click_domain_guard(self, step: ScenarioStep) -> None:
        expected_domain = self._resolve_guard_service_domain(step)
        if not expected_domain:
            return
        await self.scaled_sleep_ms(550)
        await self.checkpoint()
        hierarchy = await self.driver.request_hierarchy()
        self.driver.latest_hierarchy = hierarchy
        self._assert_hierarchy_domain_guard(step, hierarchy)

    async def _execute_browser_back_or_reopen_login_url(
        self,
        *,
        idx: int,
        step: ScenarioStep,
        expected_domain: str,
        prev_click_idx: int | None,
    ) -> int:
        """Navigate `back` from hijacked/foreign site (or reopen `login_url`) and pick retry idx."""
        await self.driver.press_key("back")
        self._typed_since_last_nav = False
        await self.scaled_sleep_ms(550)
        await self.checkpoint()
        after_h = await self.driver.request_hierarchy()
        self.driver.latest_hierarchy = after_h

        reloaded_via_url = False
        if expected_domain:
            after_url = extract_browser_url_bar(after_h)
            still_hijacked = (
                inspect_domain_hijack(after_url, expected_domain) is not None
                if after_url
                else False
            )
            pkg_low = (after_h.package_name or "").lower()
            left_browser = bool(pkg_low) and ("launcher" in pkg_low or "systemui" in pkg_low)
            if still_hijacked or left_browser:
                browser_pkg, login_url = self._resolve_block_login_navigation(step)
                if login_url:
                    self.add_log(
                        "warning",
                        f"[{idx + 1}/{self.state.total_steps}] 🛡️ Domain Guard САР: клавиша "
                        f"«back» не вернула на «{expected_domain}» "
                        f"(открыт «{after_url or after_h.package_name}») -> "
                        f"повторный переход на {login_url}",
                        step.id,
                    )
                    await self.driver.launch_app(browser_pkg, login_url)
                    self._last_launch_mono = time.monotonic()
                    self._typed_since_last_nav = False
                    await self.scaled_sleep_ms(650)
                    await self.checkpoint()
                    after_h = await self.driver.request_hierarchy()
                    self.driver.latest_hierarchy = after_h
                    reloaded_via_url = True

        # If a fresh reload of `login_url` wiped previously filled inputs in this block,
        # resume from the first now-empty `HumanTypeStep` of the block.
        if reloaded_via_url and step.block_id:
            for cand_idx in range(idx):
                cand = self.runtime_steps[cand_idx]
                if (
                    cand.block_id == step.block_id
                    and not cand.branch_only
                    and isinstance(cand, HumanTypeStep)
                ):
                    rendered_cand = cand.selector.render(self.state.variables)
                    cand_node = self._match_selector_in_snapshot(rendered_cand, after_h)
                    if cand_node is not None and not cand_node.text.strip():
                        return cand_idx

        # If a delayed ad redirect was caught on a post-click wait/assert step (like
        # `verify_logged_in`), check whether we need to re-execute the preceding click step.
        is_current_click = isinstance(step, HumanTapStep) or (
            isinstance(step, ScrollToElementStep) and step.tap_when_found
        )
        if (
            not is_current_click
            and prev_click_idx is not None
            and 0 <= prev_click_idx < len(self.runtime_steps)
        ):
            prev_step = self.runtime_steps[prev_click_idx]
            same_scope = (bool(step.block_id) and prev_step.block_id == step.block_id) or (
                bool(expected_domain)
                and self._resolve_guard_service_domain(prev_step) == expected_domain
            )
            if same_scope and isinstance(prev_step, (HumanTapStep, ScrollToElementStep)):
                cur_already_matched = False
                if isinstance(
                    step,
                    (
                        WaitForElementStep,
                        ScrollToElementStep,
                        HumanTapStep,
                        HumanLongPressStep,
                        HumanTypeStep,
                        AssertElementStep,
                    ),
                ):
                    cur_sel = step.selector.render(self.state.variables)
                    cur_already_matched = (
                        self._match_selector_in_snapshot(cur_sel, after_h) is not None
                    )
                if not cur_already_matched:
                    prev_sel = prev_step.selector.render(self.state.variables)
                    if self._match_selector_in_snapshot(prev_sel, after_h) is not None:
                        return prev_click_idx

        return idx

    def apply_runtime_step_override(
        self,
        *,
        idx: int,
        patched_selector: dict[str, Any],
        reason: str,
    ) -> ConfigOverrideRecord | None:
        step = self.runtime_steps[idx]
        if not hasattr(step, "selector"):
            return None
        prev_cfg = step.model_dump(mode="json", exclude_none=True)
        next_cfg = dict(prev_cfg)
        next_cfg["selector"] = dict(patched_selector)
        try:
            validated_step = validate_scenario_step_dict(next_cfg)
        except Exception:
            return None

        self.runtime_steps[idx] = validated_step
        domain = self._infer_step_domain(step)
        record = ConfigOverrideRecord(
            override_id=str(uuid.uuid4()),
            timestamp_ms=int(time.time() * 1000),
            step_id=step.id,
            block_id=step.block_id,
            service_domain=domain,
            step_suffix=_extract_step_suffix(step.id, step.block_id),
            previous_config=prev_cfg,
            new_config=validated_step.model_dump(mode="json", exclude_none=True),
            reason=reason,
            status="active",
        )
        self.state.config_overrides.append(record)
        self._pending_step_overrides[idx] = record
        self.registry.publish_event(
            {
                "event": "run.config.override",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "override": record.model_dump(),
            }
        )
        return record

    def _finalize_pending_step_override_success(self, idx: int, step: ScenarioStep) -> None:
        ov = self._pending_step_overrides.pop(idx, None)
        if ov is None:
            return
        latest_h = self.driver.latest_hierarchy
        if detect_active_security_widget(latest_h) is not None:
            return
        blk_verdict = self._block_verdicts.get(step.block_id) if step.block_id else None
        if blk_verdict is not None and blk_verdict.status == "failed":
            return

        sel_dict = ov.new_config.get("selector")
        if self.experience_store is not None and isinstance(sel_dict, dict):
            self.experience_store.record_outcome(
                service_domain=ov.service_domain or "generic",
                step_suffix=ov.step_suffix or step.id,
                action_kind="patch_step_and_retry",
                outcome="success",
                selector=sel_dict,
                screen_signature=compute_screen_signature(latest_h),
                detail_ru=ov.reason or "Проверенный патч САР сохранен в память самообучения",
            )
        if not self.auto_persist_overrides:
            return

        ov.status = "persisted"
        if (
            self.entity_vault is not None
            and ov.service_domain
            and ov.step_suffix
            and isinstance(sel_dict, dict)
        ):
            self.entity_vault.save_domain_step_override(
                ov.service_domain,
                ov.step_suffix,
                {"selector": sel_dict},
            )
        self.registry.publish_event(
            {
                "event": "run.config.override",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "override": ov.model_dump(),
            }
        )

    def _rollback_pending_step_override_failure(self, idx: int, exc: Exception) -> None:
        ov = self._pending_step_overrides.pop(idx, None)
        if ov is None:
            return
        ov.status = "rolled_back"
        with contextlib.suppress(Exception):
            self.runtime_steps[idx] = validate_scenario_step_dict(ov.previous_config)
        bad_sel = ov.new_config.get("selector")
        if self.experience_store is not None:
            self.experience_store.record_outcome(
                service_domain=ov.service_domain or "generic",
                step_suffix=ov.step_suffix or ov.step_id,
                action_kind="patch_step_and_retry",
                outcome="failure",
                selector=bad_sel if isinstance(bad_sel, dict) else None,
                screen_signature=compute_screen_signature(self.driver.latest_hierarchy),
                detail_ru=f"Патч селектора отклонен САР: {exc}",
            )
        self.registry.publish_event(
            {
                "event": "run.config.override",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "override": ov.model_dump(),
            }
        )

    async def _inspect_screen_elements(
        self,
    ) -> tuple[ScreenHierarchyPayload | None, list[str], list[str]]:
        hierarchy: ScreenHierarchyPayload | None = None
        try:
            hierarchy = await self.driver.request_hierarchy()
            self.driver.latest_hierarchy = hierarchy
        except Exception:
            hierarchy = self.driver.latest_hierarchy

        ocr_texts: list[str] = []
        if self.driver.latest_frame is not None:
            try:
                ocr_texts = [
                    b.text for b in self.ocr_engine.extract_text_blocks(self.driver.latest_frame)
                ]
            except Exception:
                ocr_texts = []
        return hierarchy, ocr_texts, summarize_visible_elements(hierarchy, ocr_texts)

    async def _capture_incident(
        self,
        *,
        idx: int,
        step: ScenarioStep,
        exc: Exception,
    ) -> ScenarioIncident:
        hierarchy, ocr_texts, visible_sample = await self._inspect_screen_elements()
        return self.incident_store.record_incident(
            run_id=self.state.run_id,
            device_id=self.state.device_id,
            scenario_id=self.scenario.id,
            scenario_name=self.scenario.name,
            step_index=idx + 1,
            total_steps=self.state.total_steps,
            step_id=step.id,
            step_action=step.action,
            error_type=type(exc).__name__,
            error_message=str(exc),
            screen_package=hierarchy.package_name if hierarchy is not None else "",
            screen_activity=hierarchy.activity_name if hierarchy is not None else "",
            service_domain=self._resolve_guard_service_domain(step),
            visible_elements_sample=visible_sample,
            hierarchy=hierarchy,
            ocr_texts=ocr_texts,
        )

    def _match_selector_in_snapshot(
        self,
        rendered: ElementSelector,
        hierarchy: ScreenHierarchyPayload,
        *,
        prefer_editable: bool = False,
    ) -> UiNode | None:
        if rendered.matches_package_only(hierarchy.package_name):
            if hierarchy.nodes:
                return hierarchy.nodes[0]
            return UiNode(
                node_id="pkg_root",
                class_name="android.app.Application",
                text=hierarchy.package_name,
                bounds=UiBounds(
                    left=0,
                    top=0,
                    right=self.driver.info.screen.width,
                    bottom=self.driver.info.screen.height,
                ),
            )
        if prefer_editable:
            for node in hierarchy.nodes:
                if node.editable and rendered.matches(node, screen_package=hierarchy.package_name):
                    return node
        for node in hierarchy.nodes:
            if rendered.matches(node, screen_package=hierarchy.package_name):
                return node
        if rendered.uses_ocr() and self.driver.latest_frame is not None:
            ocr_blocks = self.ocr_engine.extract_text_blocks(self.driver.latest_frame)
            for idx, block in enumerate(ocr_blocks):
                if rendered.matches_ocr_text(block.text):
                    return UiNode(
                        node_id=f"ocr_{idx}",
                        class_name="vision.OcrTextBlock",
                        text=block.text,
                        clickable=True,
                        bounds=block.bounds,
                    )
        return None

    async def wait_for_element(
        self,
        selector: ElementSelector,
        timeout_ms: int,
        step_id: str,
        *,
        guard_step: ScenarioStep | None = None,
        prefer_editable: bool = False,
    ) -> UiNode:
        rendered = selector.render(self.state.variables)
        deadline = time.monotonic() + (timeout_ms / 1000.0)
        poll_sec = 0.015 if self.delay_scale <= 0.0 else min(0.20, max(0.05, timeout_ms / 4000.0))

        while True:
            await self.checkpoint()
            hierarchy = await self.driver.request_hierarchy()
            self.driver.latest_hierarchy = hierarchy
            if guard_step is not None:
                self._assert_hierarchy_domain_guard(guard_step, hierarchy)

            matched = self._match_selector_in_snapshot(
                rendered,
                hierarchy,
                prefer_editable=prefer_editable,
            )
            if matched is not None:
                return matched

            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Элемент не найден за {timeout_ms} мс ({rendered.describe_ru()}) "
                    f"на шаге «{step_id}»"
                )
            await asyncio.sleep(poll_sec)

    async def _resolve_or_skip_optional(
        self,
        *,
        selector: ElementSelector,
        timeout_ms: int,
        step_id: str,
        optional: bool,
        idx: int,
        guard_step: ScenarioStep | None = None,
        prefer_editable: bool = False,
    ) -> UiNode | None:
        try:
            return await self.wait_for_element(
                selector,
                timeout_ms,
                step_id,
                guard_step=guard_step,
                prefer_editable=prefer_editable,
            )
        except TimeoutError:
            if optional:
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Опциональный шаг «{step_id}» пропущен "
                    f"(элемент не появился за {timeout_ms} мс)",
                    step_id,
                )
                return None
            raise

    async def _refresh_node_bounds_after_fitts(
        self,
        *,
        idx: int,
        step_id: str,
        initial_node: UiNode,
        fitts_ms: int,
        refresh_selector: ElementSelector | None = None,
        guard_step: ScenarioStep | None = None,
        prefer_editable: bool = False,
    ) -> UiNode:
        """Re-read target element `bounds` right after Fitts' pause to compensate ad/CLS shifts."""
        try:
            fresh_h = await self.driver.request_hierarchy()
            self.driver.latest_hierarchy = fresh_h
        except Exception:
            return initial_node

        if guard_step is not None:
            self._assert_hierarchy_domain_guard(guard_step, fresh_h)

        refreshed: UiNode | None = None
        if refresh_selector is not None:
            rendered = refresh_selector.render(self.state.variables)
            refreshed = self._match_selector_in_snapshot(
                rendered,
                fresh_h,
                prefer_editable=prefer_editable,
            )
        else:
            for cand in fresh_h.nodes:
                if (
                    initial_node.resource_id
                    and cand.resource_id == initial_node.resource_id
                    and (not initial_node.text or cand.text == initial_node.text)
                ) or (
                    cand.node_id == initial_node.node_id
                    and cand.class_name == initial_node.class_name
                    and cand.text == initial_node.text
                ):
                    refreshed = cand
                    break

        if refreshed is None:
            return initial_node

        if is_protected_security_widget(refreshed):
            raise StepVerificationError(
                f"Safety Interlock: после сдвига вёрстки (CLS) под селектором оказался "
                f"защитный элемент «{refreshed.text or refreshed.resource_id}» — касание отменено."
            )

        old_b = initial_node.bounds
        new_b = refreshed.bounds
        if new_b != old_b:
            old_cx, old_cy = old_b.center
            new_cx, new_cy = new_b.center
            dx = new_cx - old_cx
            dy = new_cy - old_cy
            edge_shift = max(
                abs(new_b.left - old_b.left),
                abs(new_b.top - old_b.top),
                abs(new_b.right - old_b.right),
                abs(new_b.bottom - old_b.bottom),
            )
            if edge_shift >= 4:
                self.add_log(
                    "warning",
                    f"[{idx + 1}/{self.state.total_steps}] Сверка координат после паузы "
                    f"Фиттса ({fitts_ms} мс): элемент «{refreshed.text or step_id}» "
                    f"сдвинулся из-за CLS на ({dx:+.0f}, {dy:+.0f}) пкс -> касание по свежим "
                    f"границам [{new_b.left},{new_b.top}..{new_b.right},{new_b.bottom}]",
                    step_id,
                )
        return refreshed

    async def _perform_motorized_tap(
        self,
        *,
        idx: int,
        step_id: str,
        node: UiNode,
        label_prefix: str = "Живое касание",
        refresh_selector: ElementSelector | None = None,
        guard_step: ScenarioStep | None = None,
    ) -> UiNode:
        if is_protected_security_widget(node):
            raise StepVerificationError(
                f"Safety Interlock: автоматическое касание защитного элемента "
                f"«{node.text or node.resource_id}» запрещено — требуется человек-оператор."
            )
        fitts_ms = self.synth.compute_fitts_delay_ms(target=node.bounds)
        await self.scaled_sleep_ms(fitts_ms)
        await self.checkpoint()

        target_node = await self._refresh_node_bounds_after_fitts(
            idx=idx,
            step_id=step_id,
            initial_node=node,
            fitts_ms=fitts_ms,
            refresh_selector=refresh_selector,
            guard_step=guard_step,
        )

        touch_cmd = self.synth.synthesize_tap(target_node.bounds)
        pt0 = touch_cmd.points[0]
        self.registry.publish_event(
            {
                "event": "run.step.motorics",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "step_id": step_id,
                "gesture_kind": "tap",
                "fitts_delay_ms": fitts_ms,
                "target_bounds": target_node.bounds.model_dump(),
                "points": [p.model_dump() for p in touch_cmd.points],
            }
        )
        self.add_log(
            "info",
            f"[{idx + 1}/{self.state.total_steps}] {label_prefix} "
            f"«{target_node.text or step_id}» в ({pt0.x:.0f}, {pt0.y:.0f}), "
            f"реакция Фиттса {fitts_ms} мс",
            step_id,
        )
        await self.driver.send_touch_path(touch_cmd)
        return target_node

    async def _verify_tap_post_check(
        self,
        *,
        idx: int,
        step_id: str,
        tap_selector: ElementSelector,
        post_check: StepPostCheck,
        guard_step: ScenarioStep | None = None,
    ) -> None:
        if post_check.expect_any_selector is None and not post_check.expect_disappear:
            return

        async def _check_once() -> tuple[bool, ScreenHierarchyPayload]:
            await self.scaled_sleep_ms(post_check.settle_ms)
            if self.delay_scale <= 0.0 and post_check.settle_ms > 0:
                await asyncio.sleep(0.005)
            h = await self.driver.request_hierarchy()
            self.driver.latest_hierarchy = h
            if guard_step is not None:
                self._assert_hierarchy_domain_guard(guard_step, h)
            if post_check.expect_any_selector is not None:
                expected_rendered = post_check.expect_any_selector.render(self.state.variables)
                ok = self._match_selector_in_snapshot(expected_rendered, h) is not None
                return ok, h
            if post_check.expect_disappear:
                tap_rendered = tap_selector.render(self.state.variables)
                ok = self._match_selector_in_snapshot(tap_rendered, h) is None
                return ok, h
            return True, h

        passed, latest_h = await _check_once()
        if passed:
            return

        if post_check.retry_tap_on_mismatch:
            tap_rendered = tap_selector.render(self.state.variables)
            fresh_node = self._match_selector_in_snapshot(tap_rendered, latest_h)
            if fresh_node is not None and not is_protected_security_widget(fresh_node):
                self.add_log(
                    "warning",
                    f"[{idx + 1}/{self.state.total_steps}] Датчик САР обнаружил сдвиг кнопки "
                    f"«{fresh_node.text or step_id}» -> повторное нажатие по свежим координатам",
                    step_id,
                )
                await self._perform_motorized_tap(
                    idx=idx,
                    step_id=step_id,
                    node=fresh_node,
                    label_prefix="Повторное касание САР",
                    refresh_selector=tap_selector,
                    guard_step=guard_step,
                )
                passed, _ = await _check_once()
                if passed:
                    return

        raise StepVerificationError(
            f"Пост-проверка касания на шаге «{step_id}» не подтверждена: "
            "целевая реакция страницы не наступила."
        )

    async def _verify_post_type_text_applied(
        self,
        *,
        idx: int,
        step: HumanTypeStep,
        rendered_text: str,
        type_cmd: TypeSequenceCommandPayload,
    ) -> None:
        if not rendered_text or step.post_check is None or not step.post_check.verify_text_applied:
            return
        await self.scaled_sleep_ms(step.post_check.settle_ms)
        await self.checkpoint()
        after_h = await self.driver.request_hierarchy()
        self.driver.latest_hierarchy = after_h
        self._assert_hierarchy_domain_guard(step, after_h)

        rendered_sel = step.selector.render(self.state.variables)
        checked = self._match_selector_in_snapshot(rendered_sel, after_h, prefer_editable=True)
        if checked is None or not checked.editable or bool(checked.text.strip()):
            return

        label = checked.resource_id or step.id
        self.add_log(
            "warning",
            f"[{idx + 1}/{self.state.total_steps}] Пост-проверка ввода САР: поле «{label}» "
            "осталось пустым после набора -> однократный повтор фокуса и ввода",
            step.id,
        )
        refocus_tap = self.synth.synthesize_tap(checked.bounds)
        await self.driver.send_touch_path(refocus_tap)
        await self.scaled_sleep_ms(180)
        await self.checkpoint()
        await self.driver.send_type_sequence(type_cmd)
        self._typed_since_last_nav = True

        await self.scaled_sleep_ms(step.post_check.settle_ms)
        await self.checkpoint()
        retry_h = await self.driver.request_hierarchy()
        self.driver.latest_hierarchy = retry_h
        retry_node = self._match_selector_in_snapshot(rendered_sel, retry_h, prefer_editable=True)
        if retry_node is not None and retry_node.editable and not retry_node.text.strip():
            raise StepVerificationError(
                f"Поле «{retry_node.resource_id or step.id}» осталось пустым после повторного "
                "ввода — отправка пустой формы заблокирована датчиком САР."
            )

    async def _perform_motorized_long_press(
        self,
        *,
        idx: int,
        step_id: str,
        node: UiNode,
        duration_ms: int,
    ) -> None:
        if is_protected_security_widget(node):
            raise StepVerificationError(
                "Safety Interlock: удержание защитного виджета "
                f"«{node.text or node.resource_id}» запрещено."
            )
        fitts_ms = self.synth.compute_fitts_delay_ms(target=node.bounds)
        await self.scaled_sleep_ms(fitts_ms)
        await self.checkpoint()

        touch_cmd = self.synth.synthesize_long_press(node.bounds, duration_ms=duration_ms)
        pt0 = touch_cmd.points[0]
        self.registry.publish_event(
            {
                "event": "run.step.motorics",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "step_id": step_id,
                "gesture_kind": "long_press",
                "fitts_delay_ms": fitts_ms,
                "target_bounds": node.bounds.model_dump(),
                "points": [p.model_dump() for p in touch_cmd.points],
            }
        )
        self.add_log(
            "info",
            f"[{idx + 1}/{self.state.total_steps}] Долгое удержание «{node.text or step_id}» "
            f"в ({pt0.x:.0f}, {pt0.y:.0f}) на {duration_ms} мс",
            step_id,
        )
        await self.driver.send_touch_path(touch_cmd)

    async def _perform_healing_tap(
        self,
        *,
        idx: int,
        step_id: str,
        target_text: str | None,
        target_resource_id: str | None,
    ) -> bool:
        sub_selectors: list[ElementSelector] = []
        if target_resource_id:
            sub_selectors.append(ElementSelector(resource_id=target_resource_id))
        if target_text:
            sub_selectors.append(ElementSelector(text_contains=target_text))
            sub_selectors.append(ElementSelector(content_desc=target_text))
            sub_selectors.append(ElementSelector(ocr_contains=target_text))
        if not sub_selectors:
            return False

        combined = (
            sub_selectors[0] if len(sub_selectors) == 1 else ElementSelector(any_of=sub_selectors)
        )
        hierarchy = await self.driver.request_hierarchy()
        self.driver.latest_hierarchy = hierarchy
        node = self._match_selector_in_snapshot(combined, hierarchy)
        if node is None or is_protected_security_widget(node):
            return False

        await self._perform_motorized_tap(
            idx=idx,
            step_id=step_id,
            node=node,
            label_prefix="AI-саморемонт (касание)",
            refresh_selector=combined,
        )
        return True

    async def _perform_healing_swipe(
        self,
        *,
        idx: int,
        step_id: str,
        direction: SwipeDirectionName,
    ) -> None:
        read_ms = self.synth.compute_reading_pause_ms()
        await self.scaled_sleep_ms(read_ms)
        await self.checkpoint()

        swipe_cmd = self.synth.synthesize_swipe(
            screen=self.driver.info.screen,
            direction=direction,
            distance_ratio=0.55,
        )
        self.registry.publish_event(
            {
                "event": "run.step.motorics",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "step_id": step_id,
                "gesture_kind": "swipe",
                "fitts_delay_ms": read_ms,
                "target_bounds": None,
                "points": [p.model_dump() for p in swipe_cmd.points],
            }
        )
        self.add_log(
            "info",
            f"[{idx + 1}/{self.state.total_steps}] AI-саморемонт (свайп Безье {direction}, "
            f"{len(swipe_cmd.points)} точек)",
            step_id,
        )
        await self.driver.send_touch_path(swipe_cmd)

    async def _query_incident_advisor(self, incident: ScenarioIncident) -> IncidentAdvice:
        if not self.module_controller.ai_healing_enabled or self.module_controller.circuit_open:
            return IncidentAdvice(
                action="escalate_human",
                reason=self.module_controller.degraded_reason or "Модуль AI-саморемонта отключен",
            )
        self.state.active_tier = "tier2_ai"
        self.broadcast_status()

        if isinstance(self.incident_advisor, HybridSupervisorAdvisor):
            advice = await self.incident_advisor.advise_with_context(
                incident,
                allowed_step_ids=list(self._step_index_map.keys()),
                pfvf_frame=self.driver.latest_frame,
            )
        else:
            advice = await self.incident_advisor.advise(incident)

        if advice.action != "escalate_human":
            kind: Literal["ai_healing", "ai_override"] = (
                "ai_override" if advice.action == "patch_step_and_retry" else "ai_healing"
            )
            self.record_ai_decision(
                step_id=incident.step_id,
                decision_kind=kind,
                used_ai=True,
                action=advice.action,
                target_step_id=advice.goto_step_id,
                reason=advice.reason,
                latency_ms=advice.latency_ms,
                fallback_used=False,
            )
        elif advice.security_hint_ru:
            self.record_ai_decision(
                step_id=incident.step_id,
                decision_kind="ai_security_hint",
                used_ai=False,
                action="escalate_human",
                reason=advice.security_hint_ru,
                latency_ms=advice.latency_ms,
                fallback_used=False,
            )
        return advice

    async def _ensure_step_credentials(self, idx: int, step: ScenarioStep) -> str | None:
        """Check `EntityVaultDB` credentials; if missing, prompt Tier-3 Operator directly."""
        binding = step.credential_binding
        if binding is None:
            return None

        self.state._credential_variable_names.update(
            v for v in (binding.login_var, binding.password_var) if v
        )
        domain = normalize_service_domain(binding.service_domain or binding.login_url)
        cur_login = self.state.variables.get(binding.login_var, "").strip()
        cur_pass = self.state.variables.get(binding.password_var, "")

        if self.entity_vault is not None and (
            _is_missing_credential_value(cur_login) or _is_missing_credential_value(cur_pass)
        ):
            stored = self.entity_vault.get_credentials(self.driver.device_id, domain)
            if stored is not None:
                if _is_missing_credential_value(cur_login) and stored.login.strip():
                    cur_login = stored.login.strip()
                    if binding.login_var:
                        self.state.variables[binding.login_var] = cur_login
                if _is_missing_credential_value(cur_pass) and stored.password.strip():
                    cur_pass = stored.password
                    if binding.password_var:
                        self.state.variables[binding.password_var] = cur_pass

        missing: list[str] = []
        if binding.require_login and _is_missing_credential_value(cur_login):
            missing.append("login")
        if binding.require_password and _is_missing_credential_value(cur_pass):
            missing.append("password")

        if not missing:
            return None

        # Missing credentials cannot be solved by AI — signal Operator immediately!
        fields_ru = ", ".join("Логин / Email" if f == "login" else "Пароль" for f in missing)
        prompt_msg = (
            f"Для телефона-сущности «{self.driver.device_id}» не хватает доступов к сервису "
            f"«{domain}» ({fields_ru}). Введите данные в форму ниже — система сохранит их "
            "в единую БД сущностей и продолжит без повторного запроса."
        )
        self.state.active_tier = "tier3_operator"
        self.state.status = "paused_operator"
        self.state.pause_reason = "missing_credentials"
        self.state.credential_request = CredentialPromptRequest(
            device_id=self.driver.device_id,
            service_domain=domain,
            login_url=binding.login_url,
            block_id=step.block_id,
            step_id=step.id,
            missing_fields=missing,
            existing_login=cur_login if not _is_missing_credential_value(cur_login) else "",
            prompt_ru=prompt_msg,
        )
        self.state.operator_message = prompt_msg
        self.pending_decision = None
        self.pending_decision_note = ""
        self.resume_event.clear()
        self.add_log(
            "warning",
            f"[{idx + 1}/{self.state.total_steps}] Сигнал Оператору (БД сущностей): {prompt_msg}",
            step.id,
        )
        self.broadcast_status()
        await self.checkpoint()

        decision = self.pending_decision
        note = self.pending_decision_note
        self.pending_decision = None
        self.pending_decision_note = ""
        self.state.pause_reason = None
        self.state.credential_request = None
        self.state.operator_message = None
        self.state.active_tier = "tier1_algorithm"
        self.broadcast_status()

        if decision == "fail_run":
            raise RuntimeError(note or "Оператор отменил ввод доступов для сущности")
        if decision == "skip_step" and step.block_id:
            next_blk_idx = self._next_block_entry_index(idx, step.block_id)
            return (
                COMPLETE_STEP_ID
                if next_blk_idx >= len(self.runtime_steps)
                else self.runtime_steps[next_blk_idx].id
            )
        return None

    async def _evaluate_block_verification(self, step: ScenarioStep) -> None:
        if not step.block_id:
            return
        spec = step.block_verification
        domain = self._infer_step_domain(step)
        b_title = step.block_title or step.block_id

        if spec is None:
            if step.block_id not in self._block_verdicts:
                self._block_verdicts[step.block_id] = BlockVerificationItem(
                    block_id=step.block_id,
                    block_title=b_title,
                    service_domain=domain,
                    status="verified",
                    summary_ru="Шаги блока выполнены корректно.",
                )
            return

        rendered_goal = (
            render_template(spec.goal_ru, self.state.variables)
            if spec.goal_ru
            else f"Проверка блока «{b_title}»"
        )
        if (
            spec.kind in ("ai_semantic", "deterministic_and_ai")
            and isinstance(self.incident_advisor, BlockVerifierAdvisor)
            and self.module_controller.effective_ai_branching
        ):
            hierarchy, _ocr, visible_sample = await self._inspect_screen_elements()
            outcome = await self.incident_advisor.verify_block_outcome(
                block_id=step.block_id,
                block_title=b_title,
                goal_ru=rendered_goal,
                visible_elements=visible_sample,
                screen_package=hierarchy.package_name if hierarchy else "",
                pfvf_frame=self.driver.latest_frame,
            )
            if outcome.used_ai:
                self.record_ai_decision(
                    step_id=step.id,
                    decision_kind="ai_verification",
                    used_ai=True,
                    reason=outcome.summary_ru,
                    latency_ms=outcome.latency_ms,
                )
            self._block_verdicts[step.block_id] = BlockVerificationItem(
                block_id=step.block_id,
                block_title=b_title,
                service_domain=domain,
                status="verified" if outcome.verified else "warning",
                used_ai_check=outcome.used_ai,
                summary_ru=outcome.summary_ru,
            )
            return

        self._block_verdicts[step.block_id] = BlockVerificationItem(
            block_id=step.block_id,
            block_title=b_title,
            service_domain=domain,
            status="verified",
            used_ai_check=False,
            summary_ru=f"Уставка блока подтверждена: {rendered_goal}",
        )

    def _build_verification_report(self, *, run_failed: bool = False) -> RunVerificationReport:
        # Ensure every block that ran at least one step has a verdict entry
        seen_blocks: list[tuple[str, str, str]] = []
        seen_ids: set[str] = set()
        for st in self.runtime_steps:
            if st.block_id and st.block_id not in seen_ids:
                seen_ids.add(st.block_id)
                seen_blocks.append(
                    (st.block_id, st.block_title or st.block_id, self._infer_step_domain(st))
                )

        items: list[BlockVerificationItem] = []
        for b_id, b_title, dom in seen_blocks:
            if b_id in self._block_verdicts:
                items.append(self._block_verdicts[b_id])
            elif not run_failed:
                items.append(
                    BlockVerificationItem(
                        block_id=b_id,
                        block_title=b_title,
                        service_domain=dom,
                        status="verified",
                        summary_ru="Шаги блока пройдены.",
                    )
                )

        if run_failed:
            overall: Literal["verified", "partial", "failed"] = "failed"
            summary = f"Сценарий завершился с ошибкой: {self.state.error_message or 'сбой шага'}"
        elif items:
            verified_cnt = sum(1 for it in items if it.status == "verified")
            failed_cnt = sum(1 for it in items if it.status == "failed")
            warn_cnt = sum(1 for it in items if it.status == "warning")
            if failed_cnt == 0 and warn_cnt == 0:
                overall = "verified"
                summary = f"Все блоки ({len(items)}/{len(items)}) подтверждены контуром САР."
            elif failed_cnt < len(items):
                overall = "partial"
                if warn_cnt > 0:
                    summary = (
                        f"Конвейер САР выполнен частично: подтверждено блоков "
                        f"{verified_cnt}/{len(items)}, с предупреждением — {warn_cnt}, "
                        f"изолировано сбоев — {failed_cnt}."
                    )
                else:
                    summary = (
                        f"Конвейер САР выполнен частично: подтверждено блоков "
                        f"{verified_cnt}/{len(items)}, изолировано сбоев — {failed_cnt}."
                    )
            else:
                overall = "failed"
                summary = f"Все блоки конвейера ({failed_cnt}/{len(items)}) завершились со сбоем."
        else:
            overall = "verified"
            summary = f"Все шаги сценария ({self._verified_steps_count}) подтверждены."

        return RunVerificationReport(
            overall_status=overall,
            summary_ru=summary,
            verified_steps_count=self._verified_steps_count,
            overridden_steps_count=len(self.state.config_overrides),
            blocks=items,
        )

    async def execute_step(self, idx: int, step: ScenarioStep) -> str | None:
        await self.checkpoint()
        t0 = time.monotonic()
        self._track_block_guard_scope(step)
        self.state.active_tier = "tier1_algorithm"
        self.state.current_step_index = idx
        self.state.current_step_id = step.id
        jump_target: str | None = None
        has_explicit = (
            not isinstance(step, (BranchOnElementStep, AiBranchStep, LoopGateStep))
            and step.next_step_id is not None
        )
        self._last_transition_kind = "explicit" if has_explicit else "linear"
        self._last_transition_label = ""

        # Check EntityVaultDB credentials before starting the step
        cred_jump = await self._ensure_step_credentials(idx, step)
        if cred_jump is not None:
            self._last_transition_kind = "operator_skip"
            self._last_transition_label = "Пропуск сервиса оператором"
            return cred_jump

        self.registry.publish_event(
            {
                "event": "run.step.started",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "step_index": idx + 1,
                "total_steps": self.state.total_steps,
                "step_id": step.id,
                "action": step.action,
            }
        )

        if isinstance(step, BranchOnElementStep):
            rendered_cases = [
                (c.selector.render(self.state.variables), c.goto, c.label) for c in step.cases
            ]
            deadline = time.monotonic() + (step.timeout_ms / 1000.0)
            poll_sec = (
                0.015 if self.delay_scale <= 0.0 else min(0.15, max(0.04, step.timeout_ms / 3000.0))
            )
            matched_goto: str | None = None
            matched_desc: str = ""
            matched_label: str = ""
            while True:
                await self.checkpoint()
                hierarchy = await self.driver.request_hierarchy()
                self.driver.latest_hierarchy = hierarchy
                self._assert_hierarchy_domain_guard(step, hierarchy)
                for rendered_sel, target_id, case_lbl in rendered_cases:
                    if self._match_selector_in_snapshot(rendered_sel, hierarchy) is not None:
                        matched_goto = target_id
                        matched_desc = rendered_sel.describe_ru()
                        matched_label = case_lbl
                        break
                if matched_goto is not None or time.monotonic() >= deadline:
                    break
                await asyncio.sleep(poll_sec)

            if matched_goto is not None:
                self._last_transition_kind = "branch_match"
                self._last_transition_label = matched_label or f"Да: {matched_desc}"
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Детерминированная развилка: найден "
                    f"({matched_desc}) -> переход на «{matched_goto}»",
                    step.id,
                )
                jump_target = matched_goto
            elif step.default_goto is not None:
                self._last_transition_kind = "branch_default"
                self._last_transition_label = step.default_label or "Иначе"
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Детерминированная развилка: условия "
                    f"не совпали -> переход по умолчанию на «{step.default_goto}»",
                    step.id,
                )
                jump_target = step.default_goto
            else:
                self._last_transition_kind = "branch_default"
                self._last_transition_label = step.default_label or "Иначе"
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Детерминированная развилка: "
                    "продолжение по основному маршруту",
                    step.id,
                )

        elif isinstance(step, AiBranchStep):
            rendered_goal = render_template(step.goal, self.state.variables)
            hierarchy_opt, _ocr, visible_sample = await self._inspect_screen_elements()
            self._assert_hierarchy_domain_guard(step, hierarchy_opt)
            if (
                isinstance(self.incident_advisor, HybridSupervisorAdvisor)
                and self.module_controller.effective_ai_branching
            ):
                self.state.active_tier = "tier2_ai"
                outcome = await self.incident_advisor.choose_branch(
                    step_id=step.id,
                    goal=rendered_goal,
                    branches=step.branches,
                    visible_elements=visible_sample,
                    screen_package=hierarchy_opt.package_name if hierarchy_opt else "",
                    screen_activity=hierarchy_opt.activity_name if hierarchy_opt else "",
                    pfvf_frame=self.driver.latest_frame,
                )
                self.state.active_tier = "tier1_algorithm"
                if outcome.used_ai and outcome.target_step_id is not None:
                    b_key = outcome.branch_key or ""
                    self._last_transition_kind = "ai_branch"
                    self._last_transition_label = step.branch_labels.get(b_key) or f"🤖 AI: {b_key}"
                    self.record_ai_decision(
                        step_id=step.id,
                        decision_kind="ai_branch",
                        used_ai=True,
                        chosen_branch=b_key,
                        target_step_id=outcome.target_step_id,
                        reason=outcome.reason,
                        latency_ms=outcome.latency_ms,
                        fallback_used=False,
                    )
                    self.add_log(
                        "success",
                        f"[{idx + 1}/{self.state.total_steps}] AI-развилка выбрала ветку "
                        f"«{outcome.branch_key}» -> «{outcome.target_step_id}» ({outcome.reason})",
                        step.id,
                    )
                    jump_target = outcome.target_step_id
                else:
                    self._last_transition_kind = "ai_fallback"
                    self._last_transition_label = step.fallback_label or "🛡️ Резерв без AI"
                    self.record_ai_decision(
                        step_id=step.id,
                        decision_kind="ai_branch",
                        used_ai=False,
                        chosen_branch=None,
                        target_step_id=step.fallback_goto,
                        reason=outcome.reason,
                        latency_ms=outcome.latency_ms,
                        fallback_used=True,
                    )
                    self.add_log(
                        "warning",
                        f"[{idx + 1}/{self.state.total_steps}] AI-развилка перешла на резервный "
                        f"маршрут: {outcome.reason}",
                        step.id,
                    )
                    jump_target = step.fallback_goto
            else:
                reason_txt = (
                    self.module_controller.degraded_reason or "Модуль AI-ветвлений отключен"
                )
                self._last_transition_kind = "ai_fallback"
                self._last_transition_label = step.fallback_label or "🛡️ Резерв без AI"
                self.record_ai_decision(
                    step_id=step.id,
                    decision_kind="ai_branch",
                    used_ai=False,
                    chosen_branch=None,
                    target_step_id=step.fallback_goto,
                    reason=reason_txt,
                    latency_ms=None,
                    fallback_used=True,
                )
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Пропуск AI-развилки ({reason_txt}) "
                    "-> переход по резервному маршруту",
                    step.id,
                )
                jump_target = step.fallback_goto

        elif isinstance(step, EnsureAppStep):
            pkg = render_template(step.package, self.state.variables)
            apk_name = render_template(step.apk_file, self.state.variables) if step.apk_file else ""
            already_installed = False
            if not step.reinstall:
                already_installed = await self.driver.check_app_installed(pkg)

            if already_installed:
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Приложение {pkg} уже установлено — "
                    "установка пропущена",
                    step.id,
                )
            else:
                if not apk_name:
                    raise RuntimeError(
                        f"Пакет «{pkg}» не установлен на устройстве, а поле apk_file не указано"
                    )
                apk_path = resolve_safe_apk_path(self.apps_dir, apk_name)
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Установка приложения {pkg} из "
                    f"./apps/{apk_path.name}...",
                    step.id,
                )
                await install_apk_on_registered_device(
                    registry=self.registry,
                    driver=self.driver,
                    apk_path=apk_path,
                    grant_permissions=step.grant_permissions,
                )
                self.add_log(
                    "success",
                    f"[{idx + 1}/{self.state.total_steps}] Приложение {pkg} успешно установлено!",
                    step.id,
                )
            jump_target = step.next_step_id

        elif isinstance(step, StopAppStep):
            pkg = render_template(step.package, self.state.variables)
            action_word = "Остановка и сброс данных" if step.clear_data else "Остановка приложения"
            self.add_log(
                "info",
                f"[{idx + 1}/{self.state.total_steps}] {action_word} {pkg}",
                step.id,
            )
            await self.driver.stop_app(pkg, clear_data=step.clear_data)
            await self.scaled_sleep_ms(220)
            jump_target = step.next_step_id

        elif isinstance(step, LaunchAppStep):
            pkg = render_template(step.package, self.state.variables)
            hint = (
                render_template(step.screen_hint, self.state.variables) if step.screen_hint else ""
            )
            self.add_log(
                "info",
                f"[{idx + 1}/{self.state.total_steps}] Запуск приложения {pkg}"
                + (f" ({hint})" if hint else ""),
                step.id,
            )
            await self.driver.launch_app(pkg, hint)
            self._last_launch_mono = time.monotonic()
            self._confirmed_current_block_domain = False
            self._typed_since_last_nav = False
            await self.scaled_sleep_ms(self.synth.compute_reading_pause_ms())
            jump_target = step.next_step_id

        elif isinstance(step, WaitForElementStep):
            sel_desc = step.selector.render(self.state.variables).describe_ru()
            self.add_log(
                "info",
                f"[{idx + 1}/{self.state.total_steps}] Ожидание элемента ({sel_desc})",
                step.id,
            )
            await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
                guard_step=step,
            )
            jump_target = step.next_step_id

        elif isinstance(step, ScrollToElementStep):
            rendered_sel = step.selector.render(self.state.variables)
            sel_desc = rendered_sel.describe_ru()
            found_node: UiNode | None = None
            swipes_done = 0

            for attempt in range(step.max_swipes + 1):
                await self.checkpoint()
                hierarchy = await self.driver.request_hierarchy()
                self.driver.latest_hierarchy = hierarchy
                self._assert_hierarchy_domain_guard(step, hierarchy)
                found_node = self._match_selector_in_snapshot(rendered_sel, hierarchy)
                if found_node is not None:
                    break
                if attempt >= step.max_swipes:
                    break

                read_ms = self.synth.compute_reading_pause_ms()
                await self.scaled_sleep_ms(read_ms)
                await self.checkpoint()

                swipe_cmd = self.synth.synthesize_swipe(
                    screen=self.driver.info.screen,
                    direction=step.direction,
                    distance_ratio=step.distance_ratio,
                )
                self.registry.publish_event(
                    {
                        "event": "run.step.motorics",
                        "run_id": self.state.run_id,
                        "device_id": self.state.device_id,
                        "step_id": step.id,
                        "gesture_kind": "swipe",
                        "fitts_delay_ms": read_ms,
                        "target_bounds": None,
                        "points": [p.model_dump() for p in swipe_cmd.points],
                    }
                )
                swipes_done += 1
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Поиск прокруткой "
                    f"({swipes_done}/{step.max_swipes}, {step.direction}) -> ({sel_desc})",
                    step.id,
                )
                await self.driver.send_touch_path(swipe_cmd)
                await self.scaled_sleep_ms(step.settle_ms)

            if found_node is None:
                if step.optional:
                    self.add_log(
                        "info",
                        f"[{idx + 1}/{self.state.total_steps}] Опциональная прокрутка «{step.id}» "
                        f"завершена без совпадения ({swipes_done} свайпов)",
                        step.id,
                    )
                else:
                    raise TimeoutError(
                        f"Элемент ({sel_desc}) не найден после {step.max_swipes} прокруток "
                        f"на шаге «{step.id}»"
                    )
            else:
                self.add_log(
                    "success",
                    f"[{idx + 1}/{self.state.total_steps}] Элемент найден после {swipes_done} "
                    f"свайпов: «{found_node.text or found_node.node_id}»",
                    step.id,
                )
                if step.tap_when_found:
                    fresh_h = await self.driver.request_hierarchy()
                    self.driver.latest_hierarchy = fresh_h
                    self._assert_hierarchy_domain_guard(step, fresh_h)
                    tap_target = (
                        self._match_selector_in_snapshot(rendered_sel, fresh_h) or found_node
                    )
                    await self._perform_motorized_tap(
                        idx=idx,
                        step_id=step.id,
                        node=tap_target,
                        refresh_selector=step.selector,
                        guard_step=step,
                    )
                    await self._verify_post_click_domain_guard(step)
                    if step.post_check is not None:
                        await self._verify_tap_post_check(
                            idx=idx,
                            step_id=step.id,
                            tap_selector=step.selector,
                            post_check=step.post_check,
                            guard_step=step,
                        )
            jump_target = step.next_step_id

        elif isinstance(step, HumanTapStep):
            node = await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
                guard_step=step,
            )
            if node is not None:
                await self._perform_motorized_tap(
                    idx=idx,
                    step_id=step.id,
                    node=node,
                    refresh_selector=step.selector,
                    guard_step=step,
                )
                await self._verify_post_click_domain_guard(step)
                if step.post_check is not None:
                    await self._verify_tap_post_check(
                        idx=idx,
                        step_id=step.id,
                        tap_selector=step.selector,
                        post_check=step.post_check,
                        guard_step=step,
                    )
            jump_target = step.next_step_id

        elif isinstance(step, HumanLongPressStep):
            node = await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
                guard_step=step,
            )
            if node is not None:
                await self._perform_motorized_long_press(
                    idx=idx,
                    step_id=step.id,
                    node=node,
                    duration_ms=step.duration_ms,
                )
            jump_target = step.next_step_id

        elif isinstance(step, HumanTypeStep):
            node = await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
                guard_step=step,
                prefer_editable=True,
            )
            if node is not None:
                if is_protected_security_widget(node):
                    raise StepVerificationError(
                        f"Safety Interlock: автоматический ввод в защитное поле "
                        f"«{node.text or node.resource_id}» запрещен — требуется оператор."
                    )
                if (
                    step.post_check is not None
                    and step.post_check.require_editable
                    and not node.editable
                ):
                    label = node.resource_id or step.id
                    raise StepVerificationError(
                        f"Поле «{label}» недоступно для редактирования (disabled, editable=False) "
                        "— ложное зелёное выполнение заблокировано датчиком САР."
                    )

                if (
                    step.optional
                    and not node.editable
                    and "EditText" in node.class_name
                    and bool(node.text.strip())
                ):
                    label = node.resource_id or step.id
                    self.add_log(
                        "info",
                        f"[{idx + 1}/{self.state.total_steps}] Поле «{label}» уже "
                        f"предзаполнено на странице («{node.text}», read-only) — ввод пропущен",
                        step.id,
                    )
                else:
                    fitts_ms = self.synth.compute_fitts_delay_ms(target=node.bounds)
                    await self.scaled_sleep_ms(fitts_ms)
                    await self.checkpoint()

                    target_input = await self._refresh_node_bounds_after_fitts(
                        idx=idx,
                        step_id=step.id,
                        initial_node=node,
                        fitts_ms=fitts_ms,
                        refresh_selector=step.selector,
                        guard_step=step,
                        prefer_editable=True,
                    )

                    focus_tap = self.synth.synthesize_tap(target_input.bounds)
                    self.registry.publish_event(
                        {
                            "event": "run.step.motorics",
                            "run_id": self.state.run_id,
                            "device_id": self.state.device_id,
                            "step_id": step.id,
                            "gesture_kind": "tap",
                            "fitts_delay_ms": fitts_ms,
                            "target_bounds": target_input.bounds.model_dump(),
                            "points": [p.model_dump() for p in focus_tap.points],
                        }
                    )
                    await self.driver.send_touch_path(focus_tap)
                    await self.scaled_sleep_ms(140)
                    await self.checkpoint()

                    rendered_text = render_template(step.text, self.state.variables)
                    type_cmd = self.synth.synthesize_typing(rendered_text)
                    res_id_lower = (step.selector.resource_id or "").lower()
                    refs_in_text = set(_VAR_REF_RE.findall(step.text))
                    uses_bound_cred = bool(refs_in_text & self.state._credential_variable_names)
                    is_secret = (
                        uses_bound_cred or "pass" in res_id_lower or "pass" in step.id.lower()
                    )
                    preview = "•" * len(rendered_text) if is_secret else rendered_text
                    self.add_log(
                        "info",
                        f"[{idx + 1}/{self.state.total_steps}] Посимвольный ввод «{preview}» "
                        f"({len(type_cmd.keystrokes)} нажатий)",
                        step.id,
                    )
                    skipped_disabled = False
                    try:
                        await self.driver.send_type_sequence(type_cmd)
                        self._typed_since_last_nav = True
                    except RuntimeError as exc:
                        gboard_hidden = (
                            "gboard soft keyboard is not currently visible" in str(exc).lower()
                        )
                        if gboard_hidden and target_input.editable:
                            self.add_log(
                                "warning",
                                f"[{idx + 1}/{self.state.total_steps}] Клавиатура Gboard еще не "
                                f"раскрылась на поле «{target_input.resource_id or step.id}» -> "
                                "повторное касание фокуса и досылание ввода",
                                step.id,
                            )
                            retry_tap = self.synth.synthesize_tap(target_input.bounds)
                            await self.driver.send_touch_path(retry_tap)
                            await self.scaled_sleep_ms(320)
                            await self.checkpoint()
                            await self.driver.send_type_sequence(type_cmd)
                            self._typed_since_last_nav = True
                        elif (
                            step.optional
                            and (step.post_check is None or not step.post_check.require_editable)
                            and not target_input.editable
                            and gboard_hidden
                        ):
                            skipped_disabled = True
                            label = target_input.resource_id or step.id
                            self.add_log(
                                "warning",
                                f"[{idx + 1}/{self.state.total_steps}] Поле «{label}» "
                                "недоступно для редактирования (disabled) — ввод пропущен",
                                step.id,
                            )
                        else:
                            raise
                    if not skipped_disabled:
                        await self._verify_post_type_text_applied(
                            idx=idx,
                            step=step,
                            rendered_text=rendered_text,
                            type_cmd=type_cmd,
                        )
            jump_target = step.next_step_id

        elif isinstance(step, HumanSwipeStep):
            read_ms = self.synth.compute_reading_pause_ms()
            await self.scaled_sleep_ms(read_ms)
            await self.checkpoint()

            swipe_cmd = self.synth.synthesize_swipe(
                screen=self.driver.info.screen,
                direction=step.direction,
                distance_ratio=step.distance_ratio,
            )
            self.registry.publish_event(
                {
                    "event": "run.step.motorics",
                    "run_id": self.state.run_id,
                    "device_id": self.state.device_id,
                    "step_id": step.id,
                    "gesture_kind": "swipe",
                    "fitts_delay_ms": read_ms,
                    "target_bounds": None,
                    "points": [p.model_dump() for p in swipe_cmd.points],
                }
            )
            self.add_log(
                "info",
                f"[{idx + 1}/{self.state.total_steps}] Плавный свайп Безье ({step.direction}, "
                f"{len(swipe_cmd.points)} точек)",
                step.id,
            )
            await self.driver.send_touch_path(swipe_cmd)
            jump_target = step.next_step_id

        elif isinstance(step, PressKeyStep):
            pause_ms = self.synth.compute_reading_pause_ms()
            await self.scaled_sleep_ms(pause_ms)
            await self.checkpoint()
            is_hide_kbd_back = step.key == "back" and (
                "hide_kbd" in step.id or "hide_keyboard" in step.id
            )
            if is_hide_kbd_back and not self._typed_since_last_nav:
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Клавиатура Gboard не открывалась "
                    "— скрытие не требуется",
                    step.id,
                )
            else:
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Нажатие системной клавиши «{step.key}»",
                    step.id,
                )
                await self.driver.press_key(step.key)
                if step.key == "back":
                    self._typed_since_last_nav = False
            jump_target = step.next_step_id

        elif isinstance(step, AssertElementStep):
            node = await self._resolve_or_skip_optional(
                selector=step.selector,
                timeout_ms=step.timeout_ms,
                step_id=step.id,
                optional=step.optional,
                idx=idx,
                guard_step=step,
            )
            if node is not None:
                found_label = node.text or node.node_id
                self.add_log(
                    "success",
                    f"[{idx + 1}/{self.state.total_steps}] Проверка пройдена: "
                    f"найден элемент «{found_label}»",
                    step.id,
                )
            jump_target = step.next_step_id

        elif isinstance(step, PauseForOperatorStep):
            msg = render_template(step.message, self.state.variables)
            hierarchy_opt, ocr_texts, _vis = await self._inspect_screen_elements()
            gate_hint = detect_active_security_widget(hierarchy_opt, ocr_texts)
            if gate_hint:
                self.record_ai_decision(
                    step_id=step.id,
                    decision_kind="ai_security_hint",
                    used_ai=False,
                    reason=gate_hint,
                )
            self.state.active_tier = "tier3_operator"
            self.state.status = "paused_operator"
            self.state.pause_reason = "security_gate" if gate_hint else "operator_step"
            self.state.security_hint_ru = gate_hint
            self.state.operator_message = f"{msg} [{gate_hint}]" if gate_hint else msg
            self.pending_decision = None
            self.pending_decision_note = ""
            self.resume_event.clear()
            self.add_log(
                "warning",
                f"[{idx + 1}/{self.state.total_steps}] Пауза для оператора (Уровень 3): "
                f"{self.state.operator_message}",
                step.id,
            )
            self.broadcast_status()
            await self.checkpoint()
            decision = self.pending_decision
            note = self.pending_decision_note
            self.pending_decision = None
            self.pending_decision_note = ""
            self.state.operator_message = None
            self.state.pause_reason = None
            self.state.security_hint_ru = None
            self.state.active_tier = "tier1_algorithm"
            self.broadcast_status()
            if decision == "fail_run":
                raise RuntimeError(note or "Выполнение переведено в ошибку по решению оператора")
            jump_target = step.next_step_id

        elif isinstance(step, LoopGateStep):
            if step.watch_pause_ms > 0:
                await self.scaled_sleep_ms(step.watch_pause_ms)
                await self.checkpoint()
            raw_iters = (
                render_template(step.iterations, self.state.variables)
                if isinstance(step.iterations, str)
                else str(step.iterations)
            )
            try:
                target_iters = max(1, min(2000, int(str(raw_iters).strip())))
            except ValueError:
                target_iters = 1
            done_cnt = self._loop_counters.get(step.id, 0) + 1
            self._loop_counters[step.id] = done_cnt
            if done_cnt < target_iters:
                self._last_transition_kind = "branch_match"
                self._last_transition_label = f"🔁 Цикл {done_cnt}/{target_iters}"
                self.add_log(
                    "info",
                    f"[{idx + 1}/{self.state.total_steps}] Цикл {done_cnt}/{target_iters} "
                    f"-> повтор «{step.loop_goto}»",
                    step.id,
                )
                jump_target = step.loop_goto
            else:
                self._loop_counters[step.id] = 0
                self._last_transition_kind = "branch_default"
                self._last_transition_label = f"✅ Цикл завершен ({done_cnt}/{target_iters})"
                self.add_log(
                    "success",
                    (
                        f"[{idx + 1}/{self.state.total_steps}] "
                        f"Цикл выполнен ({done_cnt}/{target_iters})"
                    ),
                    step.id,
                )
                jump_target = step.exit_goto

        should_verify_blk = not (
            isinstance(step, LoopGateStep) and jump_target == step.loop_goto
        )
        if should_verify_blk:
            await self._evaluate_block_verification(step)
        self._verified_steps_count += 1

        dur_ms = int((time.monotonic() - t0) * 1000)
        self.registry.publish_event(
            {
                "event": "run.step.completed",
                "run_id": self.state.run_id,
                "device_id": self.state.device_id,
                "step_index": idx + 1,
                "total_steps": self.state.total_steps,
                "step_id": step.id,
                "duration_ms": dur_ms,
            }
        )
        return jump_target

    async def run(self) -> None:
        has_visual_blocks = bool(self.scenario.blocks)
        mode_label = self.module_controller.compute_mode_label_ru()
        self.add_log(
            "info",
            f"Запущен сценарий «{self.scenario.name}» на устройстве {self.driver.device_id} "
            f"[Режим: {mode_label}]",
        )
        self.broadcast_status()
        try:
            idx = 0
            transitions = 0
            loop_budget = 0
            for st_cand in self.runtime_steps:
                if isinstance(st_cand, LoopGateStep):
                    raw_it = (
                        render_template(st_cand.iterations, self.state.variables)
                        if isinstance(st_cand.iterations, str)
                        else str(st_cand.iterations)
                    )
                    try:
                        loop_budget += max(1, int(str(raw_it).strip())) * (
                            len(self.runtime_steps) + 4
                        )
                    except ValueError:
                        loop_budget += 64
            max_transitions = (
                self.scenario.max_transitions
                or (max(64, len(self.runtime_steps) * 4) + loop_budget)
            )
            came_from_explicit_jump = False
            ai_attempts_per_step: dict[int, int] = {}
            domain_guard_attempts: dict[int, int] = {}
            stuck_state_counts: dict[tuple[int, str, str], int] = {}
            last_click_step_idx: int | None = None

            while idx < len(self.runtime_steps):
                graph_enabled = self.module_controller.graph_fsm_enabled or has_visual_blocks
                step = self.runtime_steps[idx]

                if not graph_enabled:
                    if (
                        isinstance(step, (BranchOnElementStep, AiBranchStep, LoopGateStep))
                        or step.branch_only
                    ):
                        self.add_log(
                            "info",
                            f"[{idx + 1}/{self.state.total_steps}] Шаг «{step.id}» пропущен "
                            "(активен простой последовательный режим)",
                            step.id,
                        )
                        idx += 1
                        came_from_explicit_jump = False
                        continue
                elif step.branch_only and not came_from_explicit_jump:
                    idx += 1
                    continue

                transitions += 1
                if transitions > max_transitions:
                    raise RuntimeError(
                        f"Превышен лимит переходов графа сценария ({max_transitions}) — "
                        "возможен бесконечный цикл"
                    )

                failed_step_sel_sig = _step_selector_signature(step)
                try:
                    jump_target = await self.execute_step(idx, step)
                    self._finalize_pending_step_override_success(idx, step)
                    if isinstance(step, HumanTapStep) or (
                        isinstance(step, ScrollToElementStep) and step.tap_when_found
                    ):
                        last_click_step_idx = idx
                    elif isinstance(step, LaunchAppStep):
                        last_click_step_idx = None

                    if graph_enabled and jump_target is not None:
                        next_idx = self._resolve_jump_index(jump_target)
                        came_from_explicit_jump = True
                    else:
                        skip_bo = not (graph_enabled and step.branch_only)
                        next_idx = self._next_linear_index(idx, skip_branch_only=skip_bo)
                        came_from_explicit_jump = False

                    target_id = (
                        COMPLETE_STEP_ID
                        if next_idx >= len(self.runtime_steps)
                        else self.runtime_steps[next_idx].id
                    )
                    self.record_transition(
                        step.id,
                        target_id,
                        self._last_transition_kind,
                        self._last_transition_label,
                    )
                    idx = next_idx
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._rollback_pending_step_override_failure(idx, exc)

                    # Tier-1 Closed-Loop Domain Guard: recover from ad click-hijack immediately
                    # via `back` (or fallback re-navigation to `login_url`) before trying AI.
                    if (
                        isinstance(exc, DomainHijackError)
                        and domain_guard_attempts.get(idx, 0) < _MAX_DOMAIN_GUARD_RETRIES
                    ):
                        dg_attempt = domain_guard_attempts.get(idx, 0) + 1
                        domain_guard_attempts[idx] = dg_attempt
                        v = exc.verdict
                        self.add_log(
                            "warning",
                            f"[{idx + 1}/{self.state.total_steps}] 🛡️ Domain Guard САР "
                            f"(попытка {dg_attempt}/{_MAX_DOMAIN_GUARD_RETRIES}): зафиксирован "
                            f"{v.reason_ru} («{v.actual_url[:88]}») -> возврат назад и повтор шага",
                            step.id,
                        )
                        retry_idx = await self._execute_browser_back_or_reopen_login_url(
                            idx=idx,
                            step=step,
                            expected_domain=v.expected_domain,
                            prev_click_idx=last_click_step_idx,
                        )
                        self.state.active_tier = "tier1_algorithm"
                        if retry_idx != idx:
                            self.record_transition(
                                step.id,
                                self.runtime_steps[retry_idx].id,
                                "ai_healing_jump",
                                "🛡️ Domain Guard: повтор перехваченного шага",
                            )
                            idx = retry_idx
                            came_from_explicit_jump = True
                        else:
                            transitions -= 1
                        continue

                    incident = await self._capture_incident(idx=idx, step=step, exc=exc)
                    screen_sig = compute_screen_signature(self.driver.latest_hierarchy)
                    loop_key = (idx, failed_step_sel_sig, screen_sig)
                    seen_cnt = stuck_state_counts.get(loop_key, 0) + 1
                    stuck_state_counts[loop_key] = seen_cnt
                    loop_guard_tripped = seen_cnt >= 2 and not incident.requires_human_security_gate

                    # Strict 3-Tier Cascade:
                    # Tier 1 failed -> ALWAYS try Tier 2 (Algorithm + AI) when AI healing is active!
                    can_try_tier2 = (
                        not loop_guard_tripped
                        and self.module_controller.effective_ai_healing
                        and not isinstance(self.incident_advisor, HumanOnlyIncidentAdvisor)
                    )
                    if loop_guard_tripped:
                        self.add_log(
                            "warning",
                            f"[{idx + 1}/{self.state.total_steps}] 🔁 Loop Guard САР: "
                            f"обнаружено зацикливание неизменного экрана ({screen_sig}) "
                            f"на шаге «{step.id}» — повторные запросы к LLM остановлены",
                            step.id,
                        )
                        if self.experience_store is not None:
                            self.experience_store.record_outcome(
                                service_domain=self._resolve_guard_service_domain(step)
                                or "generic",
                                step_suffix=_extract_step_suffix(step.id, step.block_id),
                                action_kind="loop_guard",
                                outcome="failure",
                                screen_signature=screen_sig,
                                detail_ru=f"Зацикливание экрана на шаге {step.id}: {exc}",
                            )

                    if incident.requires_human_security_gate:
                        hint_txt = (
                            incident.security_gate_hint_ru
                            or "Обнаружена активная проверка безопасности (CAPTCHA / 2FA) — "
                            "выполните её вручную в окне смартфона и нажмите «▶ Продолжить»."
                        )
                        self.state.security_hint_ru = hint_txt
                        self.record_ai_decision(
                            step_id=step.id,
                            decision_kind="ai_security_hint",
                            used_ai=False,
                            action="escalate_human",
                            reason=hint_txt,
                        )
                    elif can_try_tier2 and ai_attempts_per_step.get(idx, 0) < 2:
                        advice = await self._query_incident_advisor(incident)

                        if advice.action == "navigate_back_and_retry":
                            ai_attempts_per_step[idx] = ai_attempts_per_step.get(idx, 0) + 1
                            retry_idx = await self._execute_browser_back_or_reopen_login_url(
                                idx=idx,
                                step=step,
                                expected_domain=self._resolve_guard_service_domain(step),
                                prev_click_idx=last_click_step_idx,
                            )
                            self.incident_store.resolve_incident(
                                incident.incident_id,
                                decision="navigate_back_and_retry",
                                resolved_by="ai_advisor",
                                note=advice.reason or "AI-супервизор: возврат назад с чужого сайта",
                            )
                            self.add_log(
                                "warning",
                                f"[{idx + 1}/{self.state.total_steps}] AI-супервизор вернул "
                                f"браузер назад на шаге «{step.id}»: {advice.reason}",
                                step.id,
                            )
                            self.state.active_tier = "tier1_algorithm"
                            if retry_idx != idx:
                                self.record_transition(
                                    step.id,
                                    self.runtime_steps[retry_idx].id,
                                    "ai_healing_jump",
                                    advice.reason,
                                )
                                idx = retry_idx
                                came_from_explicit_jump = True
                            else:
                                transitions -= 1
                            continue

                        elif (
                            advice.action == "patch_step_and_retry"
                            and advice.patched_selector is not None
                        ):
                            ov = self.apply_runtime_step_override(
                                idx=idx,
                                patched_selector=advice.patched_selector,
                                reason=advice.reason,
                            )
                            if ov is not None:
                                ai_attempts_per_step[idx] = ai_attempts_per_step.get(idx, 0) + 1
                                self.incident_store.resolve_incident(
                                    incident.incident_id,
                                    decision="patch_step_and_retry",
                                    resolved_by="ai_advisor",
                                    note=advice.reason or "Горячий JSON-патч САР (Уровень 2)",
                                )
                                self.add_log(
                                    "warning",
                                    f"[{idx + 1}/{self.state.total_steps}] САР Уровень 2 (AI) "
                                    f"переопределил JSON-конфиг шага «{step.id}»: {advice.reason}",
                                    step.id,
                                )
                                self.state.active_tier = "tier1_algorithm"
                                transitions -= 1
                                continue

                        elif advice.action == "tap_element_and_retry":
                            tapped = await self._perform_healing_tap(
                                idx=idx,
                                step_id=step.id,
                                target_text=advice.target_text,
                                target_resource_id=advice.target_resource_id,
                            )
                            if tapped:
                                ai_attempts_per_step[idx] = ai_attempts_per_step.get(idx, 0) + 1
                                self.incident_store.resolve_incident(
                                    incident.incident_id,
                                    decision="tap_element_and_retry",
                                    resolved_by="ai_advisor",
                                    note=advice.reason or "AI-саморемонт: закрытие окна и повтор",
                                )
                                self.add_log(
                                    "warning",
                                    f"[{idx + 1}/{self.state.total_steps}] AI-супервизор устранил "
                                    f"помеху на шаге «{step.id}»: {advice.reason}",
                                    step.id,
                                )
                                self.state.active_tier = "tier1_algorithm"
                                transitions -= 1
                                continue

                        elif advice.action == "swipe_and_retry":
                            swipe_dir: SwipeDirectionName = advice.swipe_direction or "up"
                            await self._perform_healing_swipe(
                                idx=idx,
                                step_id=step.id,
                                direction=swipe_dir,
                            )
                            ai_attempts_per_step[idx] = ai_attempts_per_step.get(idx, 0) + 1
                            self.incident_store.resolve_incident(
                                incident.incident_id,
                                decision="swipe_and_retry",
                                resolved_by="ai_advisor",
                                note=advice.reason or "AI-саморемонт: прокрутка экрана и повтор",
                            )
                            self.add_log(
                                "warning",
                                f"[{idx + 1}/{self.state.total_steps}] AI-супервизор доскроллил "
                                f"экран ({swipe_dir}) на шаге «{step.id}»: {advice.reason}",
                                step.id,
                            )
                            self.state.active_tier = "tier1_algorithm"
                            transitions -= 1
                            continue

                        elif (
                            advice.action == "jump_to_step"
                            and graph_enabled
                            and advice.goto_step_id is not None
                            and (
                                advice.goto_step_id == COMPLETE_STEP_ID
                                or advice.goto_step_id in self._step_index_map
                            )
                        ):
                            ai_attempts_per_step[idx] = ai_attempts_per_step.get(idx, 0) + 1
                            self.incident_store.resolve_incident(
                                incident.incident_id,
                                decision="jump_to_step",
                                resolved_by="ai_advisor",
                                note=f"{advice.reason} (-> {advice.goto_step_id})".strip(),
                            )
                            self.add_log(
                                "warning",
                                f"[{idx + 1}/{self.state.total_steps}] AI-супервизор переключил "
                                f"маршрут на «{advice.goto_step_id}»: {advice.reason}",
                                step.id,
                            )
                            self.record_transition(
                                step.id,
                                advice.goto_step_id,
                                "ai_healing_jump",
                                advice.reason,
                            )
                            self.state.active_tier = "tier1_algorithm"
                            idx = self._resolve_jump_index(advice.goto_step_id)
                            came_from_explicit_jump = True
                            continue

                        elif advice.action == "retry_step":
                            ai_attempts_per_step[idx] = ai_attempts_per_step.get(idx, 0) + 1
                            self.incident_store.resolve_incident(
                                incident.incident_id,
                                decision="retry_step",
                                resolved_by="ai_advisor",
                                note=advice.reason or "AI-помощник: повтор шага",
                            )
                            self.add_log(
                                "warning",
                                f"[{idx + 1}/{self.state.total_steps}] AI-оператор повторил шаг "
                                f"«{step.id}»: {advice.reason}",
                                step.id,
                            )
                            self.state.active_tier = "tier1_algorithm"
                            transitions -= 1
                            continue

                        elif advice.action == "skip_step":
                            self.incident_store.resolve_incident(
                                incident.incident_id,
                                decision="skip_step",
                                resolved_by="ai_advisor",
                                note=advice.reason or "AI-помощник: пропуск шага",
                            )
                            self.add_log(
                                "warning",
                                f"[{idx + 1}/{self.state.total_steps}] AI-оператор пропустил шаг "
                                f"«{step.id}»: {advice.reason}",
                                step.id,
                            )
                            self.state.active_tier = "tier1_algorithm"
                            skip_bo = not (graph_enabled and step.branch_only)
                            next_idx = self._next_linear_index(idx, skip_branch_only=skip_bo)
                            target_id = (
                                COMPLETE_STEP_ID
                                if next_idx >= len(self.runtime_steps)
                                else self.runtime_steps[next_idx].id
                            )
                            self.record_transition(step.id, target_id, "operator_skip", "Пропуск")
                            idx = next_idx
                            came_from_explicit_jump = False
                            continue

                        elif advice.action == "fail_run":
                            self.incident_store.resolve_incident(
                                incident.incident_id,
                                decision="fail_run",
                                resolved_by="ai_advisor",
                                note=advice.reason or "AI-помощник: остановка на ошибку",
                            )
                            raise

                    # Multi-Service Chain Fault Isolation (`fault_policy == "isolate_and_continue"`)
                    if (
                        step.fault_policy == "isolate_and_continue"
                        and step.block_id
                        and not incident.requires_human_security_gate
                    ):
                        next_blk_idx = self._next_block_entry_index(idx, step.block_id)
                        target_id = (
                            COMPLETE_STEP_ID
                            if next_blk_idx >= len(self.runtime_steps)
                            else self.runtime_steps[next_blk_idx].id
                        )
                        self._block_verdicts[step.block_id] = BlockVerificationItem(
                            block_id=step.block_id,
                            block_title=step.block_title or step.block_id,
                            service_domain=self._infer_step_domain(step),
                            status="failed",
                            isolated=True,
                            summary_ru=f"Сбой изолирован на шаге «{step.id}»: {exc}",
                        )
                        self.incident_store.resolve_incident(
                            incident.incident_id,
                            decision="skip_step",
                            resolved_by="ai_advisor",
                            note=("Сбой блока изолирован конвейером САР -> следующий сервис"),
                        )
                        self.add_log(
                            "warning",
                            f"[{idx + 1}/{self.state.total_steps}] Сбой блока «{step.block_id}» "
                            f"изолирован ({exc}) -> конвейер переходит к следующему сервису",
                            step.id,
                        )
                        self.record_transition(
                            step.id,
                            target_id,
                            "block_fault_isolated",
                            "Изоляция сбоя блока -> следующий сервис",
                        )
                        self.state.active_tier = "tier1_algorithm"
                        idx = next_blk_idx
                        came_from_explicit_jump = True
                        continue

                    if not self.pause_on_error:
                        self.incident_store.resolve_incident(
                            incident.incident_id,
                            decision="fail_run",
                            resolved_by="human_operator",
                            note="Строгий автоматический режим (pause_on_error=False)",
                        )
                        raise

                    # Tier 3: Human Operator Escalation
                    self.state.active_tier = "tier3_operator"
                    self.state.status = "paused_operator"
                    self.state.pause_reason = (
                        "security_gate"
                        if incident.requires_human_security_gate
                        else "incident_escalation"
                    )
                    self.state.active_incident_id = incident.incident_id
                    gate_prefix = (
                        f"🛡️ {incident.security_gate_hint_ru} "
                        if incident.security_gate_hint_ru
                        else ""
                    )
                    self.state.operator_message = (
                        f"{gate_prefix}Нештатная ситуация на шаге "
                        f"{idx + 1}/{self.state.total_steps} "
                        f"«{step.id}»: {exc}. Выполните ручное действие на экране смартфона "
                        "(клик + печать с клавиатуры ПК) и выберите решение."
                    )
                    self.pending_decision = None
                    self.pending_decision_note = ""
                    self.resume_event.clear()
                    self.add_log("warning", self.state.operator_message, step.id)
                    self.registry.publish_event(
                        {
                            "event": "run.incident",
                            "run_id": self.state.run_id,
                            "device_id": self.state.device_id,
                            "incident": incident.model_dump(),
                        }
                    )
                    self.broadcast_status()
                    await self.checkpoint()

                    decision: IncidentDecisionAction = self.pending_decision or "retry_step"
                    note = self.pending_decision_note
                    self.pending_decision = None
                    self.pending_decision_note = ""
                    self.state.active_incident_id = None
                    self.state.operator_message = None
                    self.state.pause_reason = None
                    self.state.security_hint_ru = None
                    self.state.active_tier = "tier1_algorithm"
                    self.broadcast_status()

                    self.incident_store.resolve_incident(
                        incident.incident_id,
                        decision=decision,
                        resolved_by="human_operator",
                        note=note,
                    )

                    if decision == "retry_step":
                        self.add_log(
                            "info",
                            f"[{idx + 1}/{self.state.total_steps}] Оператор выбрал повтор шага "
                            f"«{step.id}»" + (f" ({note})" if note else ""),
                            step.id,
                        )
                        transitions -= 1
                        continue
                    if decision == "skip_step":
                        self.add_log(
                            "warning",
                            f"[{idx + 1}/{self.state.total_steps}] Оператор пропустил шаг "
                            f"«{step.id}»" + (f" ({note})" if note else ""),
                            step.id,
                        )
                        skip_bo = not (graph_enabled and step.branch_only)
                        next_idx = self._next_linear_index(idx, skip_branch_only=skip_bo)
                        target_id = (
                            COMPLETE_STEP_ID
                            if next_idx >= len(self.runtime_steps)
                            else self.runtime_steps[next_idx].id
                        )
                        self.record_transition(
                            step.id, target_id, "operator_skip", "Пропуск оператором"
                        )
                        idx = next_idx
                        came_from_explicit_jump = False
                        continue

                    fail_msg = f"{exc}" + (f" [Комментарий оператора: {note}]" if note else "")
                    raise RuntimeError(fail_msg) from exc

            self.state.active_tier = "tier1_algorithm"
            self.state.current_step_index = self.state.total_steps
            self.state.verification_report = self._build_verification_report(run_failed=False)
            self.state.status = "completed"
            self.state.finished_at_ms = int(time.time() * 1000)
            self.add_log(
                "success",
                f"Сценарий «{self.scenario.name}» завершен! "
                f"[{self.state.verification_report.summary_ru}]",
            )
            self.broadcast_status()
        except asyncio.CancelledError:
            self.state.status = "stopped"
            self.state.operator_message = None
            self.state.active_incident_id = None
            self.state.pause_reason = None
            self.state.credential_request = None
            self.state.finished_at_ms = int(time.time() * 1000)
            self.add_log("warning", "Выполнение сценария остановлено оператором.")
            self.broadcast_status()
        except Exception as exc:
            self.state.status = "failed"
            self.state.operator_message = None
            self.state.active_incident_id = None
            self.state.pause_reason = None
            self.state.credential_request = None
            self.state.error_message = str(exc)
            self.state.verification_report = self._build_verification_report(run_failed=True)
            self.state.finished_at_ms = int(time.time() * 1000)
            self.add_log("error", f"Ошибка выполнения: {exc}", self.state.current_step_id)
            self.broadcast_status()
        finally:
            self.done_event.set()


class RunManager:
    """Coordinates active/historical scenario executions, modular FSM/AI toggles, and incidents."""

    def __init__(
        self,
        registry: DeviceRegistry,
        ocr_engine: OcrEngine | None = None,
        incident_store: IncidentStore | None = None,
        incident_advisor: IncidentAdvisor | None = None,
        module_controller: RuntimeModuleController | None = None,
        entity_vault: EntityVaultDB | None = None,
        experience_store: LlmExperienceStore | None = None,
        apps_dir: Path | None = None,
        delay_scale: float = 1.0,
        auto_persist_overrides: bool | None = None,
    ) -> None:
        self._registry = registry
        self._ocr_engine: OcrEngine = ocr_engine or LocalPfvfOcrEngine()
        self._incident_store: IncidentStore = incident_store or IncidentStore()
        self._incident_advisor: IncidentAdvisor = incident_advisor or HumanOnlyIncidentAdvisor()
        self._module_controller: RuntimeModuleController = (
            module_controller
            or RuntimeModuleController(
                ai_configured=incident_advisor is not None,
                graph_fsm_enabled=True,
                ai_branching_enabled=True,
                ai_healing_enabled=True,
            )
        )
        self._entity_vault = entity_vault
        self._experience_store = experience_store
        self._default_delay_scale = max(0.0, delay_scale)
        self._default_auto_persist_overrides = auto_persist_overrides
        default_apps = Path(__file__).resolve().parents[4] / "apps"
        self._apps_dir: Path = apps_dir if apps_dir is not None else default_apps
        self._runs: dict[str, _ActiveRunContext] = {}
        self._device_active_run: dict[str, str] = {}

    @property
    def apps_dir(self) -> Path:
        return self._apps_dir

    @property
    def incident_store(self) -> IncidentStore:
        return self._incident_store

    @property
    def module_controller(self) -> RuntimeModuleController:
        return self._module_controller

    @property
    def entity_vault(self) -> EntityVaultDB | None:
        return self._entity_vault

    @property
    def experience_store(self) -> LlmExperienceStore | None:
        return self._experience_store

    def get_run(self, run_id: str) -> RunState | None:
        ctx = self._runs.get(run_id)
        return ctx.state if ctx is not None else None

    def list_runs(self) -> list[RunState]:
        return [ctx.state for ctx in reversed(list(self._runs.values()))]

    def find_override(
        self,
        run_id: str,
        override_id: str,
    ) -> tuple[RunState, ConfigOverrideRecord]:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        for ov in ctx.state.config_overrides:
            if ov.override_id == override_id:
                return ctx.state, ov
        raise KeyError(f"Патч конфигурации «{override_id}» не найден в запуске «{run_id}»")

    async def start_run(
        self,
        device_id: str,
        scenario: ScenarioDefinition,
        *,
        variables: dict[str, str] | None = None,
        delay_scale: float | None = None,
        pause_on_error: bool = False,
        replace_paused: bool = True,
        auto_persist_overrides: bool | None = None,
    ) -> RunState:
        driver = self._registry.get(device_id)
        if driver is None:
            raise KeyError(f"Устройство «{device_id}» не найдено или отключено")

        if self._entity_vault is not None:
            self._entity_vault.upsert_device_entity(
                device_id=device_id,
                model=driver.info.model,
                driver_kind=driver.driver_kind,
            )

        existing_run_id = self._device_active_run.get(device_id)
        if existing_run_id is not None:
            existing_ctx = self._runs.get(existing_run_id)
            if existing_ctx is not None and not existing_ctx.done_event.is_set():
                if replace_paused and existing_ctx.state.status in ("paused", "paused_operator"):
                    if existing_ctx.state.active_incident_id:
                        with contextlib.suppress(KeyError, ValueError):
                            self._incident_store.resolve_incident(
                                existing_ctx.state.active_incident_id,
                                decision="fail_run",
                                resolved_by="human_operator",
                                note="Автоматически закрыт при запуске нового сценария",
                            )
                    await self.stop_run(existing_run_id)
                else:
                    raise RuntimeError(
                        f"На устройстве «{device_id}» уже выполняется сценарий ({existing_run_id})"
                    )

        merged_vars = dict(scenario.variables)
        if variables:
            for k, v in variables.items():
                merged_vars[k] = str(v)

        effective_delay_scale = (
            self._default_delay_scale if delay_scale is None else max(0.0, delay_scale)
        )
        resolved_auto_persist = (
            auto_persist_overrides
            if auto_persist_overrides is not None
            else (
                self._default_auto_persist_overrides
                if self._default_auto_persist_overrides is not None
                else (not pause_on_error)
            )
        )
        run_id = str(uuid.uuid4())
        state = RunState(
            run_id=run_id,
            device_id=device_id,
            scenario_id=scenario.id,
            scenario_name=scenario.name,
            status="running",
            active_tier="tier1_algorithm",
            current_step_index=0,
            total_steps=len(scenario.steps),
            started_at_ms=int(time.time() * 1000),
            pause_on_error=pause_on_error,
            variables=merged_vars,
        )
        ctx = _ActiveRunContext(
            state=state,
            driver=driver,
            scenario=scenario,
            registry=self._registry,
            ocr_engine=self._ocr_engine,
            incident_store=self._incident_store,
            incident_advisor=self._incident_advisor,
            module_controller=self._module_controller,
            entity_vault=self._entity_vault,
            experience_store=self._experience_store,
            apps_dir=self._apps_dir,
            delay_scale=effective_delay_scale,
            pause_on_error=pause_on_error,
            auto_persist_overrides=resolved_auto_persist,
        )
        self._runs[run_id] = ctx
        self._device_active_run[device_id] = run_id

        async def _supervised() -> None:
            try:
                await ctx.run()
            finally:
                if self._device_active_run.get(device_id) == run_id:
                    self._device_active_run.pop(device_id, None)

        ctx.task = asyncio.create_task(_supervised())
        return state

    async def provide_credentials_and_resume(
        self,
        run_id: str,
        *,
        login: str,
        password: str = "",
        display_name: str = "",
        extra_fields: dict[str, str] | None = None,
    ) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")

        req = ctx.state.credential_request
        domain = req.service_domain if req is not None else "generic"
        if self._entity_vault is not None:
            self._entity_vault.upsert_credentials(
                device_id=ctx.state.device_id,
                service_domain=domain,
                login=login,
                password=password,
                display_name=display_name,
                extra_fields=extra_fields,
            )

        # Inject directly into current run's bound step variables
        cur_idx = ctx.state.current_step_index
        if 0 <= cur_idx < len(ctx.runtime_steps):
            binding = ctx.runtime_steps[cur_idx].credential_binding
            if binding is not None:
                if binding.login_var and login.strip():
                    ctx.state.variables[binding.login_var] = login.strip()
                if binding.password_var and password != "":
                    ctx.state.variables[binding.password_var] = password

        ctx.add_log(
            "success",
            (
                f"Доступы для сущности «{ctx.state.device_id}» ({domain}) "
                "сохранены в БД — продолжаю сценарий."
            ),
            ctx.state.current_step_id,
        )
        return await self.resolve_run(run_id, decision="retry_step", note="Доступы внесены в БД")

    async def pause_run(self, run_id: str) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        if ctx.state.status == "running":
            ctx.resume_event.clear()
            ctx.state.status = "paused"
            ctx.state.active_tier = "tier3_operator"
            ctx.state.pause_reason = "manual_pause"
            ctx.state.operator_message = (
                "Выполнение поставлено на ручную паузу оператором. "
                "Вы можете управлять экраном смартфона и нажать «Продолжить»."
            )
            ctx.add_log("warning", "Выполнение поставлено на паузу оператором.")
            ctx.broadcast_status()
        return ctx.state

    async def resolve_run(
        self,
        run_id: str,
        *,
        decision: IncidentDecisionAction = "retry_step",
        note: str = "",
    ) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        if ctx.state.status in ("paused", "paused_operator"):
            ctx.pending_decision = decision
            ctx.pending_decision_note = note.strip()
            ctx.state.status = "running"
            ctx.state.active_tier = "tier1_algorithm"
            ctx.state.pause_reason = None
            ctx.state.credential_request = None
            ctx.broadcast_status()
            ctx.resume_event.set()
        return ctx.state

    async def resume_run(self, run_id: str) -> RunState:
        return await self.resolve_run(run_id, decision="retry_step", note="")

    async def stop_run(self, run_id: str) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        if not ctx.done_event.is_set():
            ctx.stop_requested = True
            ctx.resume_event.set()
            if ctx.task is not None:
                ctx.task.cancel()
            await asyncio.wait_for(ctx.done_event.wait(), timeout=3.0)
        return ctx.state

    async def wait_for_run(self, run_id: str, timeout_sec: float = 30.0) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        await asyncio.wait_for(ctx.done_event.wait(), timeout=timeout_sec)
        return ctx.state
