"""Base motorics, Domain Guard, CLS re-verification, runtime override, and verification mixin
for `_ActiveRunContext` inside `ScenarioRunner`.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import ActionPresetVault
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
    AssertElementStep,
    ElementSelector,
    HumanLongPressStep,
    HumanTapStep,
    HumanTypeStep,
    LaunchAppStep,
    ScenarioDefinition,
    ScenarioStep,
    ScrollToElementStep,
    StepPostCheck,
    WaitForElementStep,
    render_template,
    validate_scenario_step_dict,
)
from phonefarm.engine._runner_models import (
    AiDecisionRecord,
    BlockVerificationItem,
    ConfigOverrideRecord,
    DomainHijackError,
    RunLogEntry,
    RunState,
    RunVerificationReport,
    StepTransitionRecord,
    StepVerificationError,
    TransitionKind,
    _extract_step_suffix,
    _is_missing_credential_value,
)
from phonefarm.engine.incidents import (
    BlockVerifierAdvisor,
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
from phonefarm.engine.precheck import (
    LiveStepPreCheckGuard,
    is_boot_or_loading_screen,
    is_oauth_or_aux_distractor_button,
    resolve_semantic_form_node,
)
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer
from phonefarm.vision.ocr import OcrEngine


class _BaseRunExecutionMixin:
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
        preset_vault: ActionPresetVault | None = None,
        precheck_guard: LiveStepPreCheckGuard | None = None,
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
        self.preset_vault = preset_vault
        self.precheck_guard = precheck_guard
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

    async def _wait_until_page_not_booting(self, max_wait_ms: int = 3500) -> ScreenHierarchyPayload:
        """Poll hierarchy until `data-page-boot` splash screen finishes rendering."""
        deadline = time.monotonic() + (max_wait_ms / 1000.0)
        poll_sec = 0.015 if self.delay_scale <= 0.0 else 0.12
        while True:
            await self.checkpoint()
            h = await self.driver.request_hierarchy()
            self.driver.latest_hierarchy = h
            if not is_boot_or_loading_screen(h) or time.monotonic() >= deadline:
                return h
            await asyncio.sleep(poll_sec)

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
            pfvf_frame=self.driver.latest_frame,
        )

    def _match_selector_in_snapshot(
        self,
        rendered: ElementSelector,
        hierarchy: ScreenHierarchyPayload,
        *,
        prefer_editable: bool = False,
        exclude_oauth_distractors: bool = False,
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
                if exclude_oauth_distractors and is_oauth_or_aux_distractor_button(node):
                    continue
                if node.editable and rendered.matches(node, screen_package=hierarchy.package_name):
                    return node
        for node in hierarchy.nodes:
            if exclude_oauth_distractors and is_oauth_or_aux_distractor_button(node):
                continue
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
        is_submit_tap = (
            guard_step is not None
            and isinstance(guard_step, HumanTapStep)
            and "submit" in f"{guard_step.id} {guard_step.title}".lower()
        )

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
                exclude_oauth_distractors=is_submit_tap,
            )
            if matched is None and guard_step is not None and self.precheck_guard is not None:
                matched = resolve_semantic_form_node(guard_step, hierarchy)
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

        is_submit_tap = (
            guard_step is not None
            and isinstance(guard_step, HumanTapStep)
            and "submit" in f"{guard_step.id} {guard_step.title}".lower()
        )
        refreshed: UiNode | None = None
        if refresh_selector is not None:
            rendered = refresh_selector.render(self.state.variables)
            refreshed = self._match_selector_in_snapshot(
                rendered,
                fresh_h,
                prefer_editable=prefer_editable,
                exclude_oauth_distractors=is_submit_tap,
            )
            if refreshed is None and guard_step is not None and self.precheck_guard is not None:
                refreshed = resolve_semantic_form_node(guard_step, fresh_h)
        if refreshed is None:
            for cand in fresh_h.nodes:
                if (
                    initial_node.resource_id
                    and cand.resource_id == initial_node.resource_id
                    and (not initial_node.text or cand.text == initial_node.text)
                ) or (
                    cand.node_id == initial_node.node_id
                    and cand.class_name == initial_node.class_name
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
        if checked is None and self.precheck_guard is not None:
            checked = resolve_semantic_form_node(step, after_h)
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
        if retry_node is None and self.precheck_guard is not None:
            retry_node = resolve_semantic_form_node(step, retry_h)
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
