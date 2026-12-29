"""ScenarioRunner Closed-Loop Control System (DSL v1.0-v1.5) with Strict 3-Tier Cascade,
Step-by-Step Live Screen Pre-Check (`LiveStepPreCheckGuard`), Dynamic On-The-Fly Preset
Rebuilding (`DynamicScenarioRebuilder`), Continuous Snapshot Recorder & 2-Phase Causal
Service Action Map (`ServiceMapStore`), Verified Selector Patch Persistence & Rollback,
Self-Learning Memory (`LlmExperienceStore`), PostgreSQL `ActionPresetVault`, Stuck Screen /
Loop Guard, Post-Type Field Verification, Post-Fitts' Law CLS Coordinate Re-Verification,
Safety Interlock (`CAPTCHA` / `2FA`), and 3-Level Verification.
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
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import (
    ActionPresetVault,
    AtomicActionPreset,
    step_to_atomic_preset,
)
from phonefarm.domain.entity_vault import EntityVaultDB, normalize_service_domain
from phonefarm.domain.pfdp import ScreenHierarchyPayload, UiNode
from phonefarm.domain.procedural_memory import (
    ServiceProceduralMemory,
    normalize_action_intent,
)
from phonefarm.domain.scenario import (
    COMPLETE_STEP_ID,
    AiBranchStep,
    AssertElementStep,
    BranchOnElementStep,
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
    StopAppStep,
    WaitForElementStep,
    render_template,
)
from phonefarm.domain.service_docs import ServiceDocVault
from phonefarm.engine._runner_base import _BaseRunExecutionMixin
from phonefarm.engine._runner_models import (
    _MAX_DOMAIN_GUARD_RETRIES,
    _VAR_REF_RE,
    AiDecisionRecord,
    BlockVerificationItem,
    ConfigOverrideRecord,
    ControlTierKind,
    DomainHijackError,
    ExecutionStrategyName,
    PauseReasonKind,
    RunLogEntry,
    RunState,
    RunStatus,
    RunVerificationReport,
    StepTransitionRecord,
    StepVerificationError,
    TransitionKind,
    _extract_step_suffix,
    _step_selector_signature,
    install_apk_on_registered_device,
    resolve_safe_apk_path,
)
from phonefarm.engine.incidents import (
    HumanOnlyIncidentAdvisor,
    HybridSupervisorAdvisor,
    IncidentAdvisor,
    IncidentDecisionAction,
    IncidentStore,
    SwipeDirectionName,
    compute_screen_signature,
    detect_active_security_widget,
    is_protected_security_widget,
)
from phonefarm.engine.operator_teaching import (
    CompiledOperatorGuidance,
    compile_operator_guidance,
)
from phonefarm.engine.precheck import (
    LiveStepPreCheckGuard,
    build_dynamic_rebuild_record,
    is_boot_or_loading_screen,
)
from phonefarm.engine.service_map import (
    ContinuousSnapshotRecorder,
    ScreenSnapshotDto,
    ServiceMapStore,
)
from phonefarm.vision.ocr import LocalPfvfOcrEngine, OcrEngine

__all__ = [
    "AiDecisionRecord",
    "BlockVerificationItem",
    "ConfigOverrideRecord",
    "ControlTierKind",
    "DomainHijackError",
    "ExecutionStrategyName",
    "PauseReasonKind",
    "RunLogEntry",
    "RunManager",
    "RunState",
    "RunStatus",
    "RunVerificationReport",
    "StepTransitionRecord",
    "StepVerificationError",
    "TransitionKind",
    "install_apk_on_registered_device",
    "resolve_safe_apk_path",
]


def _infer_scenario_primary_domain(
    scenario: ScenarioDefinition,
    variables: dict[str, str],
) -> str:
    for step in scenario.steps:
        if step.service_domain.strip():
            dom = normalize_service_domain(step.service_domain)
            if dom != "generic":
                return dom
        if isinstance(step, LaunchAppStep) and step.screen_hint:
            rendered = render_template(step.screen_hint, variables)
            if rendered.startswith(("http://", "https://")):
                dom = normalize_service_domain(rendered)
                if dom != "generic":
                    return dom
    return ""


class _ActiveRunContext(_BaseRunExecutionMixin):
    def __init__(
        self,
        *,
        service_map_store: ServiceMapStore | None = None,
        snapshot_recorder: ContinuousSnapshotRecorder | None = None,
        service_doc_vault: ServiceDocVault | None = None,
        procedural_memory: ServiceProceduralMemory | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.service_map_store = service_map_store
        self.snapshot_recorder = snapshot_recorder
        self.service_doc_vault = service_doc_vault
        self.procedural_memory = procedural_memory
        self._compiled_step_presets: dict[str, AtomicActionPreset] = {}
        self._seen_snapshot_ids: set[str] = set()
        self._last_causal_action_id: str = ""
        self.pending_operator_guidance: str = ""
        self.pending_guided_preset: AtomicActionPreset | None = None
        self.pending_patched_selector: dict[str, Any] | None = None
        self._ai_attempted_per_step: dict[int, list[str]] = {}

    def _record_live_snapshot(
        self,
        step: ScenarioStep,
        hierarchy: ScreenHierarchyPayload | None,
    ) -> ScreenSnapshotDto | None:
        if (
            self.snapshot_recorder is None
            or hierarchy is None
            or is_boot_or_loading_screen(hierarchy)
        ):
            return None
        dom = self._resolve_guard_service_domain(step) or self._infer_step_domain(step)
        snap = self.snapshot_recorder.capture_snapshot(
            service_domain=dom,
            hierarchy=hierarchy,
            pfvf_frame=self.driver.latest_frame,
        )
        if snap is not None and snap.snapshot_id not in self._seen_snapshot_ids:
            self._seen_snapshot_ids.add(snap.snapshot_id)
            self.state.recorded_snapshots_count = len(self._seen_snapshot_ids)
        return snap

    async def _run_live_precheck_if_enabled(
        self,
        idx: int,
        step: ScenarioStep,
    ) -> Literal["proceed", "skip_already_satisfied", "rebuilt"]:
        if self.precheck_guard is None:
            return "proceed"

        if isinstance(step, BranchOnElementStep):
            h_branch = await self._wait_until_page_not_booting(max_wait_ms=2500)
            self._record_live_snapshot(step, h_branch)
            return "proceed"

        if not isinstance(
            step,
            (
                HumanTapStep,
                HumanTypeStep,
                WaitForElementStep,
                AssertElementStep,
                ScrollToElementStep,
            ),
        ):
            return "proceed"

        hierarchy = await self._wait_until_page_not_booting(max_wait_ms=2500)
        self._assert_hierarchy_domain_guard(step, hierarchy)
        self._record_live_snapshot(step, hierarchy)
        rendered_sel = step.selector.render(self.state.variables)
        is_submit_tap = (
            isinstance(step, HumanTapStep) and "submit" in f"{step.id} {step.title}".lower()
        )
        direct_node = self._match_selector_in_snapshot(
            rendered_sel,
            hierarchy,
            prefer_editable=isinstance(step, HumanTypeStep),
            exclude_oauth_distractors=is_submit_tap,
        )

        verdict = await self.precheck_guard.inspect_before_step(
            run_id=self.state.run_id,
            step=step,
            service_domain=self._resolve_guard_service_domain(step),
            rendered_selector=rendered_sel,
            direct_matched_node=direct_node,
            hierarchy=hierarchy,
            pfvf_frame=self.driver.latest_frame,
        )
        if verdict.action == "wait_page_ready":
            hierarchy = await self._wait_until_page_not_booting(max_wait_ms=3500)
            self._record_live_snapshot(step, hierarchy)
            direct_node = self._match_selector_in_snapshot(
                rendered_sel,
                hierarchy,
                prefer_editable=isinstance(step, HumanTypeStep),
                exclude_oauth_distractors=is_submit_tap,
            )
            verdict = await self.precheck_guard.inspect_before_step(
                run_id=self.state.run_id,
                step=step,
                service_domain=self._resolve_guard_service_domain(step),
                rendered_selector=rendered_sel,
                direct_matched_node=direct_node,
                hierarchy=hierarchy,
                pfvf_frame=self.driver.latest_frame,
            )

        if verdict.action == "skip_already_satisfied":
            self.add_log(
                "info",
                f"[{idx + 1}/{self.state.total_steps}] 🔍 {verdict.reason_ru}",
                step.id,
            )
            return "skip_already_satisfied"

        if verdict.action == "inject_presets" and verdict.injected_presets:
            existing_ids = set(self._step_index_map.keys())
            reb_num = len(self.state.dynamic_rebuilds) + 1
            unique_steps: list[ScenarioStep] = []
            c_counter = 0
            for preset in verdict.injected_presets:
                preset_steps = preset.to_scenario_steps(
                    block_id=step.block_id,
                    block_title=step.block_title,
                    service_id=step.service_id,
                    fault_policy=step.fault_policy,
                )
                for c_step in preset_steps:
                    c_counter += 1
                    cand_id = c_step.id
                    if cand_id in existing_ids:
                        cand_id = f"{cand_id}__dyn{reb_num}_{c_counter}"
                        c_step = c_step.model_copy(update={"id": cand_id})
                    existing_ids.add(cand_id)
                    self._compiled_step_presets[cand_id] = preset
                    unique_steps.append(c_step)

            self.runtime_steps[idx:idx] = unique_steps
            self._step_index_map = {st.id: i for i, st in enumerate(self.runtime_steps)}
            self.state.total_steps = len(self.runtime_steps)

            if verdict.drift_detected:
                self.state.map_drift_recoveries += 1

            dom = self._resolve_guard_service_domain(step) or self._infer_step_domain(step)
            reb_rec = build_dynamic_rebuild_record(
                trigger_step_id=step.id,
                service_domain=dom,
                used_ai=verdict.used_ai,
                drift_detected=verdict.drift_detected,
                reason_ru=verdict.reason_ru,
                presets=verdict.injected_presets,
                injected_step_ids=[s.id for s in unique_steps],
            )
            self.state.dynamic_rebuilds.append(reb_rec.model_dump(mode="json"))
            if verdict.used_ai:
                self.record_ai_decision(
                    step_id=step.id,
                    decision_kind="ai_healing",
                    used_ai=True,
                    action="inject_presets",
                    reason=verdict.reason_ru,
                )
            mode_tag = (
                "⚡ Карта Дерева Действий"
                if not verdict.used_ai and self.state.execution_strategy == "fast_mapped_run"
                else "🔄 Пересборка сценария налету"
            )
            self.add_log(
                "info" if not verdict.used_ai else "warning",
                f"[{idx + 1}/{self.state.total_steps}] {mode_tag} "
                f"(+{len(unique_steps)} шаг.): {verdict.reason_ru}",
                step.id,
            )
            self.registry.publish_event(
                {
                    "event": "run.scenario.rebuilt",
                    "run_id": self.state.run_id,
                    "device_id": self.state.device_id,
                    "rebuild": reb_rec.model_dump(mode="json"),
                }
            )
            self.broadcast_status()
            return "rebuilt"

        return "proceed"

    async def _diagnose_incident_for_operator(
        self,
        incident: Any,
        *,
        idx: int,
    ) -> tuple[str, str]:
        attempted = list(self._ai_attempted_per_step.get(idx, []))
        diag_fn = getattr(self.incident_advisor, "diagnose_for_operator", None)
        if callable(diag_fn):
            res = await diag_fn(
                incident,
                attempted_actions=attempted,
                pfvf_frame=self.driver.latest_frame,
            )
            if isinstance(res, tuple) and len(res) == 2:
                return str(res[0]), str(res[1])
        vis_txt = ", ".join(incident.visible_elements_sample[:6]) or "нет элементов"
        tried_txt = "; ".join(attempted) if attempted else "автопоиск селектора"
        diag = f"На экране видны: {vis_txt}. Попытки AI: {tried_txt}."
        quest = (
            f"Подскажите, какое действие выполнить для шага «{incident.step_id}» "
            "(агент повторит, перепроверит и при успехе запомнит для сервиса)?"
        )
        return diag, quest

    async def _replay_and_verify_operator_guidance(
        self,
        *,
        idx: int,
        step: ScenarioStep,
        compiled_g: CompiledOperatorGuidance,
    ) -> tuple[bool, str | None, str]:
        applied_temp_override = False
        try:
            if compiled_g.navigate_back:
                await self.driver.press_key("back")
                await self.scaled_sleep_ms(220)
            if compiled_g.swipe_direction is not None:
                await self._perform_healing_swipe(
                    idx=idx,
                    step_id=step.id,
                    direction=compiled_g.swipe_direction,
                )
            for pre_p in compiled_g.prerequisite_presets:
                p_steps = pre_p.to_scenario_steps(
                    block_id=step.block_id,
                    block_title=step.block_title,
                    service_id=step.service_id,
                    fault_policy="stop_on_error",
                )
                for p_st in p_steps:
                    if isinstance(p_st, (HumanTapStep, HumanTypeStep, WaitForElementStep)):
                        p_st = p_st.model_copy(update={"timeout_ms": min(p_st.timeout_ms, 1200)})
                    await self.execute_step(idx, p_st)

            if compiled_g.patched_selector is not None:
                ov = self.apply_runtime_step_override(
                    idx=idx,
                    patched_selector=compiled_g.patched_selector,
                    reason=f"Совет оператора: {compiled_g.raw_guidance_ru}",
                )
                applied_temp_override = ov is not None

            target_step = self.runtime_steps[idx]
            jump_target = await self.execute_step(idx, target_step)
            if applied_temp_override:
                self._finalize_pending_step_override_success(idx, target_step)
            return True, jump_target, ""
        except Exception as replay_exc:
            if applied_temp_override:
                self._rollback_pending_step_override_failure(idx, replay_exc)
            return False, None, str(replay_exc)

    def _commit_verified_operator_teaching(
        self,
        *,
        idx: int,
        step: ScenarioStep,
        compiled_g: CompiledOperatorGuidance,
    ) -> None:
        dom = self._resolve_guard_service_domain(step) or self._infer_step_domain(step)
        target_key = dom
        entry_pt = ""
        for st in self.runtime_steps:
            if isinstance(st, LaunchAppStep):
                pkg = render_template(st.package, self.state.variables).strip()
                hint = (
                    render_template(st.screen_hint, self.state.variables).strip()
                    if st.screen_hint
                    else ""
                )
                if pkg and pkg != "com.android.chrome" and not target_key:
                    target_key = f"app:{pkg}"
                    entry_pt = pkg
                elif hint.startswith(("http://", "https://")) and not entry_pt:
                    entry_pt = hint
                    if not target_key:
                        target_key = normalize_service_domain(hint)

        if self.preset_vault is not None and compiled_g.prerequisite_presets:
            self.preset_vault.record_verified_presets(
                compiled_g.prerequisite_presets,
                source="operator",
            )

        if self.experience_store is not None and dom:
            self.experience_store.record_outcome(
                service_domain=dom,
                step_suffix=_extract_step_suffix(step.id, step.block_id),
                action_kind="operator_verified",
                outcome="success",
                selector=compiled_g.patched_selector,
                screen_signature=compute_screen_signature(self.driver.latest_hierarchy),
                detail_ru=f"Проверенный совет оператора: {compiled_g.raw_guidance_ru}",
            )

        if not target_key or target_key == "generic":
            return

        note_summary = (
            f"Шаг «{step.id}»: подтверждён совет оператора — «{compiled_g.raw_guidance_ru}»"
        )
        if self.service_doc_vault is not None:
            self.service_doc_vault.append_operator_note(target_key, note_summary)

        if self.procedural_memory is not None:
            full_presets: list[AtomicActionPreset] = []
            for s_idx, st in enumerate(self.runtime_steps):
                if st.branch_only:
                    continue
                if s_idx == idx:
                    full_presets.extend(compiled_g.prerequisite_presets)
                conv = step_to_atomic_preset(st)
                if conv is not None:
                    full_presets.append(conv)
            if not full_presets:
                full_presets = list(compiled_g.prerequisite_presets)
            intent = normalize_action_intent(f"{self.scenario.name} {self.scenario.description}")
            self.procedural_memory.remember_procedure(
                target=target_key,
                action_intent=intent,
                title_ru=self.scenario.name,
                presets=full_presets,
                trigger_queries=[self.scenario.name],
                entry_point=entry_pt,
                source="operator_verified",
            )

    def _resolve_step_service_key(self, step: ScenarioStep) -> str:
        dom = self._resolve_guard_service_domain(step) or self._infer_step_domain(step)
        if dom and dom != "generic":
            return dom
        for st in self.runtime_steps:
            if isinstance(st, LaunchAppStep):
                pkg = render_template(st.package, self.state.variables).strip()
                if pkg and pkg != "com.android.chrome":
                    return f"app:{pkg}"
        return ""

    def _step_relies_on_learned_service_memory(self, step: ScenarioStep) -> tuple[bool, str]:
        if (
            self.procedural_memory is None
            and self.service_map_store is None
            and self.service_doc_vault is None
        ):
            return False, ""
        svc_key = self._resolve_step_service_key(step)
        if not svc_key:
            return False, ""
        if self.state.execution_strategy == "fast_mapped_run":
            return True, svc_key
        if self.procedural_memory is not None:
            active_procs = self.procedural_memory.list_procedures(
                service_key=svc_key,
                status="active",
            )
            if active_procs:
                return True, svc_key
        if self.entity_vault is not None and not svc_key.startswith("app:"):
            suffix = _extract_step_suffix(step.id, step.block_id)
            overrides = self.entity_vault.get_domain_profile(svc_key).step_overrides
            if suffix in overrides:
                return True, svc_key
        return False, svc_key

    def _invalidate_service_memory_for_drift(
        self,
        *,
        service_key: str,
        step: ScenarioStep,
        exc: Exception,
    ) -> None:
        if self.procedural_memory is not None:
            self.procedural_memory.invalidate_service_procedures(service_key)
        if self.service_doc_vault is not None:
            self.service_doc_vault.mark_needs_revalidation(
                service_key,
                reason_ru=f"Повторная ошибка на выученном шаге «{step.id}»: {exc}",
            )
        if not service_key.startswith("app:"):
            if self.service_map_store is not None:
                self.service_map_store.invalidate_domain_map(service_key)
            if self.entity_vault is not None:
                suffix = _extract_step_suffix(step.id, step.block_id)
                self.entity_vault.remove_domain_step_override(service_key, suffix)

    def _persist_verified_procedural_memory_after_run(self) -> None:
        if self.procedural_memory is None or not self.auto_persist_overrides:
            return
        if detect_active_security_widget(self.driver.latest_hierarchy) is not None:
            return
        report = self.state.verification_report
        if report is not None and report.overall_status == "failed":
            return

        target_key = _infer_scenario_primary_domain(self.scenario, self.state.variables)
        entry_pt = ""
        for st in self.runtime_steps:
            if isinstance(st, LaunchAppStep):
                pkg = render_template(st.package, self.state.variables).strip()
                hint = (
                    render_template(st.screen_hint, self.state.variables).strip()
                    if st.screen_hint
                    else ""
                )
                if pkg and pkg != "com.android.chrome" and not target_key:
                    target_key = f"app:{pkg}"
                    entry_pt = pkg
                    break
                if hint.startswith(("http://", "https://")) and not entry_pt:
                    entry_pt = hint
                    if not target_key:
                        target_key = normalize_service_domain(hint)

        if not target_key or target_key == "generic":
            return

        extracted_presets: list[AtomicActionPreset] = []
        for st in self.runtime_steps:
            if st.branch_only:
                continue
            conv = step_to_atomic_preset(st)
            if conv is not None:
                extracted_presets.append(conv)
        if not extracted_presets:
            return

        if (
            self.service_doc_vault is not None
            and self.state.execution_strategy == "full_rerun_ai_and_operator"
        ):
            self.service_doc_vault.mark_verified(target_key)

        intent = normalize_action_intent(f"{self.scenario.name} {self.scenario.description}")
        self.procedural_memory.remember_procedure(
            target=target_key,
            action_intent=intent,
            title_ru=self.scenario.name,
            presets=extracted_presets,
            entry_point=entry_pt,
            source="ai_autonomous",
        )

    def _persist_verified_presets_after_run(self) -> None:
        self._persist_verified_procedural_memory_after_run()
        if self.preset_vault is None or not self.auto_persist_overrides:
            return
        if detect_active_security_widget(self.driver.latest_hierarchy) is not None:
            return
        report = self.state.verification_report
        if report is not None and report.overall_status == "failed":
            return

        unverified_blocks = {
            blk.block_id
            for blk in (report.blocks if report is not None else [])
            if blk.status != "verified"
        }

        # Persist dynamically rebuilt LLM/precheck presets from this verified run
        for reb in self.state.dynamic_rebuilds:
            raw_presets = reb.get("injected_presets", [])
            if isinstance(raw_presets, list) and raw_presets:
                rebuilt_objs = [AtomicActionPreset.model_validate(it) for it in raw_presets]
                self.preset_vault.record_verified_presets(
                    rebuilt_objs,
                    source="llm_discovered" if reb.get("used_ai") else "scenario_verified",
                )

        if self.scenario.presets:
            if unverified_blocks:
                return
            declared_presets = [
                AtomicActionPreset.model_validate(item) for item in self.scenario.presets
            ]
            if not declared_presets:
                return
            self.preset_vault.record_verified_presets(
                declared_presets,
                source="scenario_verified",
            )
            primary_dom = next(
                (
                    normalize_service_domain(p.service_domain)
                    for p in declared_presets
                    if p.service_domain.strip()
                ),
                "generic",
            )
            self.preset_vault.save_verified_bundle(
                service_domain=primary_dom,
                goal_ru=self.scenario.name,
                presets=declared_presets,
            )
            return

        extracted: list[AtomicActionPreset] = []
        for st in self.runtime_steps:
            if st.branch_only or (st.block_id and st.block_id in unverified_blocks):
                continue
            conv = step_to_atomic_preset(st)
            if conv is not None:
                if not conv.service_domain:
                    inferred = self._infer_step_domain(st)
                    if inferred and inferred != "generic":
                        conv = conv.model_copy(update={"service_domain": inferred})
                extracted.append(conv)

        if not extracted:
            return
        self.preset_vault.record_verified_presets(
            extracted,
            source="scenario_verified",
        )
        if not unverified_blocks:
            primary_dom = next(
                (
                    normalize_service_domain(p.service_domain)
                    for p in extracted
                    if p.service_domain.strip()
                ),
                "generic",
            )
            self.preset_vault.save_verified_bundle(
                service_domain=primary_dom,
                goal_ru=self.scenario.name,
                presets=extracted,
            )

    def _auto_register_service_doc_for_step(self, step: ScenarioStep) -> None:
        if self.service_doc_vault is None:
            return
        if isinstance(step, (EnsureAppStep, LaunchAppStep)):
            pkg = render_template(step.package, self.state.variables).strip()
            if pkg and pkg != "com.android.chrome":
                self.service_doc_vault.ensure_service_registered(
                    f"app:{pkg}",
                    entry_point=pkg,
                )
            if isinstance(step, LaunchAppStep) and step.screen_hint:
                hint = render_template(step.screen_hint, self.state.variables).strip()
                if hint.startswith(("http://", "https://")):
                    self.service_doc_vault.ensure_service_registered(
                        hint,
                        entry_point=hint,
                    )
        dom = self._resolve_guard_service_domain(step) or self._infer_step_domain(step)
        if dom and dom != "generic":
            self.service_doc_vault.ensure_service_registered(dom)

    async def execute_step(self, idx: int, step: ScenarioStep) -> str | None:
        await self.checkpoint()
        t0 = time.monotonic()
        self._track_block_guard_scope(step)
        self._auto_register_service_doc_for_step(step)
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

        before_snap: ScreenSnapshotDto | None = None
        if self.snapshot_recorder is not None and isinstance(
            step, (HumanTapStep, ScrollToElementStep)
        ):
            before_snap = self._record_live_snapshot(step, self.driver.latest_hierarchy)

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
            self._last_causal_action_id = ""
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

        if self.snapshot_recorder is not None:
            if isinstance(step, HumanTapStep) or (
                isinstance(step, ScrollToElementStep) and step.tap_when_found
            ):
                if before_snap is None:
                    before_snap = self._record_live_snapshot(step, self.driver.latest_hierarchy)
                post_h = await self.driver.request_hierarchy()
                self.driver.latest_hierarchy = post_h
                after_snap = self._record_live_snapshot(step, post_h)
                step_preset = self._compiled_step_presets.get(step.id) or step_to_atomic_preset(
                    step
                )
                step_dur = int((time.monotonic() - t0) * 1000)
                edge = self.snapshot_recorder.record_transition(
                    service_domain=self._resolve_guard_service_domain(step)
                    or self._infer_step_domain(step),
                    before_snapshot=before_snap,
                    after_snapshot=after_snap,
                    preset=step_preset,
                    parent_action_id=self._last_causal_action_id,
                    step_duration_ms=step_dur,
                )
                if edge is not None:
                    self._last_causal_action_id = edge.action_id
            elif isinstance(step, (AssertElementStep, WaitForElementStep)):
                self._record_live_snapshot(step, self.driver.latest_hierarchy)

        should_verify_blk = not (isinstance(step, LoopGateStep) and jump_target == step.loop_goto)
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
        strat_suffix = ""
        if self.state.execution_strategy == "recon_first_run":
            strat_suffix = " · 🔍 1-й прогон: изучение слепков и построение Дерева Действий"
        elif self.state.execution_strategy == "fast_mapped_run":
            strat_suffix = " · ⚡ Быстрый проход по сохранённому Дереву Действий PostgreSQL"
        self.add_log(
            "info",
            f"Запущен сценарий «{self.scenario.name}» на устройстве {self.driver.device_id} "
            f"[Режим: {mode_label}{strat_suffix}]",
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
            max_transitions = self.scenario.max_transitions or (
                max(64, len(self.runtime_steps) * 4) + loop_budget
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
                    pre_action = await self._run_live_precheck_if_enabled(idx, step)
                    if pre_action == "rebuilt":
                        transitions -= 1
                        continue
                    if pre_action == "skip_already_satisfied":
                        if (
                            graph_enabled
                            and not isinstance(
                                step, (BranchOnElementStep, AiBranchStep, LoopGateStep)
                            )
                            and step.next_step_id is not None
                        ):
                            next_idx = self._resolve_jump_index(step.next_step_id)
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
                            "linear",
                            "Уже выполнено на экране",
                        )
                        idx = next_idx
                        continue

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
                        self._ai_attempted_per_step.setdefault(idx, []).append(
                            f"{advice.action}: "
                            f"{advice.reason or advice.target_text or 'попытка AI'}"
                        )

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

                    relies_on_mem, drift_svc_key = self._step_relies_on_learned_service_memory(step)
                    if (
                        relies_on_mem
                        and drift_svc_key
                        and self.state.drift_full_rerun_count < 1
                        and not incident.requires_human_security_gate
                    ):
                        self._invalidate_service_memory_for_drift(
                            service_key=drift_svc_key,
                            step=step,
                            exc=exc,
                        )
                        self.state.drift_full_rerun_count += 1
                        self.state.map_drift_recoveries += 1
                        self.state.execution_strategy = "full_rerun_ai_and_operator"
                        self.pause_on_error = True
                        self.state.pause_on_error = True
                        self.auto_persist_overrides = True
                        self.runtime_steps = [
                            st_orig.model_copy(deep=True) for st_orig in self.scenario.steps
                        ]
                        self._step_index_map = {
                            st_r.id: i_r for i_r, st_r in enumerate(self.runtime_steps)
                        }
                        self.state.total_steps = len(self.runtime_steps)
                        ai_attempts_per_step.clear()
                        domain_guard_attempts.clear()
                        stuck_state_counts.clear()
                        self._ai_attempted_per_step.clear()
                        self._loop_counters.clear()
                        self.incident_store.resolve_incident(
                            incident.incident_id,
                            decision="retry_step",
                            resolved_by="ai_advisor",
                            note=(
                                "Дрейф интерфейса на выученном месте -> автоматический сброс "
                                "на Шаг 0 и полный перепрогон через AI + Оператора"
                            ),
                        )
                        self.add_log(
                            "warning",
                            f"🔄 На выученном шаге «{step.id}» сервиса «{drift_svc_key}» "
                            "изменился интерфейс -> старая память помечена устаревшей, "
                            "запущен полный перепрогон с Шага 0 через AI + Оператора!",
                            step.id,
                        )
                        self.registry.publish_event(
                            {
                                "event": "run.drift.full_rerun",
                                "run_id": self.state.run_id,
                                "device_id": self.state.device_id,
                                "service_key": drift_svc_key,
                                "failed_step_id": step.id,
                            }
                        )
                        self.broadcast_status()
                        idx = 0
                        came_from_explicit_jump = False
                        continue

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
                            note="Сбой блока изолирован конвейером САР -> следующий сервис",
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

                    operator_verified_next_idx: int | None = None
                    operator_verified_explicit = False
                    extra_feedback_prefix = ""
                    while True:
                        diag_ru, quest_ru = await self._diagnose_incident_for_operator(
                            incident,
                            idx=idx,
                        )
                        attempted_list = list(self._ai_attempted_per_step.get(idx, []))
                        enriched = self.incident_store.enrich_for_operator(
                            incident.incident_id,
                            ai_visual_diagnosis_ru=diag_ru,
                            ai_attempted_actions=attempted_list,
                            operator_question_ru=quest_ru,
                        )
                        if enriched is not None:
                            incident = enriched

                        self.state.active_tier = "tier3_operator"
                        self.state.status = "paused_operator"
                        self.state.pause_reason = (
                            "security_gate"
                            if incident.requires_human_security_gate
                            else "incident_escalation"
                        )
                        self.state.active_incident_id = incident.incident_id
                        self.state.ai_visual_diagnosis_ru = diag_ru
                        self.state.ai_attempted_actions = attempted_list
                        self.state.operator_question_ru = quest_ru
                        gate_prefix = (
                            f"🛡️ {incident.security_gate_hint_ru} "
                            if incident.security_gate_hint_ru
                            else ""
                        )
                        self.state.operator_message = (
                            f"{extra_feedback_prefix}{gate_prefix}Нештатная ситуация на шаге "
                            f"{idx + 1}/{self.state.total_steps} «{step.id}»: {exc}. "
                            f"{quest_ru}"
                        )
                        self.pending_decision = None
                        self.pending_decision_note = ""
                        self.pending_operator_guidance = ""
                        self.pending_guided_preset = None
                        self.pending_patched_selector = None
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
                        op_guidance = self.pending_operator_guidance
                        op_preset = self.pending_guided_preset
                        op_patch = self.pending_patched_selector
                        self.pending_decision = None
                        self.pending_decision_note = ""
                        self.pending_operator_guidance = ""
                        self.pending_guided_preset = None
                        self.pending_patched_selector = None
                        self.state.active_incident_id = None
                        self.state.operator_message = None
                        self.state.operator_question_ru = None
                        self.state.ai_visual_diagnosis_ru = None
                        self.state.pause_reason = None
                        self.state.security_hint_ru = None
                        self.state.active_tier = "tier1_algorithm"
                        self.broadcast_status()

                        has_teaching_input = bool(
                            op_guidance.strip() or op_preset is not None or op_patch is not None
                        )
                        if has_teaching_input and decision not in ("skip_step", "fail_run"):
                            step_dom = self._resolve_guard_service_domain(
                                step
                            ) or self._infer_step_domain(step)
                            compiled_g = compile_operator_guidance(
                                operator_guidance=op_guidance,
                                service_domain=step_dom,
                                guided_preset=op_preset,
                                patched_selector=op_patch,
                            )
                            if (
                                compiled_g.blocked_security_widget
                                or not compiled_g.has_executable_plan
                            ):
                                fail_reason = (
                                    compiled_g.blocked_reason_ru
                                    or "Не удалось выделить кнопку или селектор из подсказки"
                                )
                                self.state.last_operator_guidance_verified = False
                                self.incident_store.record_operator_guidance_attempt(
                                    incident.incident_id,
                                    guidance_ru=op_guidance,
                                    verified=False,
                                )
                                extra_feedback_prefix = (
                                    f"⚠️ Совет оператора не применён ({fail_reason}). "
                                )
                                continue

                            (
                                ok_rep,
                                jump_rep,
                                rep_err,
                            ) = await self._replay_and_verify_operator_guidance(
                                idx=idx,
                                step=step,
                                compiled_g=compiled_g,
                            )
                            self.state.last_operator_guidance_verified = ok_rep
                            self.incident_store.record_operator_guidance_attempt(
                                incident.incident_id,
                                guidance_ru=op_guidance or "JSON-пресет оператора",
                                verified=ok_rep,
                            )
                            if not ok_rep:
                                self.add_log(
                                    "warning",
                                    f"[{idx + 1}/{self.state.total_steps}] ❌ Перепроверка совета "
                                    f"оператора («{op_guidance}») не прошла ({rep_err}) — "
                                    "в память сервиса НЕ записано, запрашиваю уточнение.",
                                    step.id,
                                )
                                extra_feedback_prefix = (
                                    f"❌ Совет «{op_guidance}» проверен, "
                                    f"но шаг не прошёл ({rep_err}). "
                                )
                                continue

                            self._commit_verified_operator_teaching(
                                idx=idx,
                                step=step,
                                compiled_g=compiled_g,
                            )
                            self.incident_store.resolve_incident(
                                incident.incident_id,
                                decision=decision,
                                resolved_by="human_operator",
                                note=f"Проверено и сохранено в память сервиса: {op_guidance}",
                            )
                            self.add_log(
                                "success",
                                f"[{idx + 1}/{self.state.total_steps}] ✅ Совет оператора "
                                f"(«{op_guidance}») повторен, перепроверен и сохранён "
                                "в постоянную память сервиса!",
                                step.id,
                            )
                            if graph_enabled and jump_rep is not None:
                                operator_verified_next_idx = self._resolve_jump_index(jump_rep)
                                operator_verified_explicit = True
                            else:
                                skip_bo_op = not (graph_enabled and step.branch_only)
                                operator_verified_next_idx = self._next_linear_index(
                                    idx,
                                    skip_branch_only=skip_bo_op,
                                )
                                operator_verified_explicit = False
                            break

                        self.incident_store.resolve_incident(
                            incident.incident_id,
                            decision=decision,
                            resolved_by="human_operator",
                            note=note,
                        )
                        break

                    if operator_verified_next_idx is not None:
                        target_id_op = (
                            COMPLETE_STEP_ID
                            if operator_verified_next_idx >= len(self.runtime_steps)
                            else self.runtime_steps[operator_verified_next_idx].id
                        )
                        self.record_transition(
                            step.id,
                            target_id_op,
                            "linear",
                            "Обучено и проверено оператором",
                        )
                        idx = operator_verified_next_idx
                        came_from_explicit_jump = operator_verified_explicit
                        continue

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
            self._persist_verified_presets_after_run()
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
        preset_vault: ActionPresetVault | None = None,
        precheck_guard: LiveStepPreCheckGuard | None = None,
        service_map_store: ServiceMapStore | None = None,
        snapshot_recorder: ContinuousSnapshotRecorder | None = None,
        service_doc_vault: ServiceDocVault | None = None,
        procedural_memory: ServiceProceduralMemory | None = None,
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
        self._preset_vault = preset_vault
        self._precheck_guard = precheck_guard
        self._service_map_store = service_map_store
        self._service_doc_vault = service_doc_vault
        self._procedural_memory = procedural_memory
        self._snapshot_recorder = snapshot_recorder or (
            ContinuousSnapshotRecorder(map_store=service_map_store)
            if service_map_store is not None
            else None
        )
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

    @property
    def preset_vault(self) -> ActionPresetVault | None:
        return self._preset_vault

    @property
    def precheck_guard(self) -> LiveStepPreCheckGuard | None:
        return self._precheck_guard

    @property
    def service_map_store(self) -> ServiceMapStore | None:
        return self._service_map_store

    @property
    def service_doc_vault(self) -> ServiceDocVault | None:
        return self._service_doc_vault

    @property
    def procedural_memory(self) -> ServiceProceduralMemory | None:
        return self._procedural_memory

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

        exec_strategy: ExecutionStrategyName = "standard"
        if self._service_map_store is not None:
            prim_dom = _infer_scenario_primary_domain(scenario, merged_vars)
            if prim_dom and prim_dom != "generic":
                exec_strategy = (
                    "fast_mapped_run"
                    if self._service_map_store.has_verified_domain_map(prim_dom)
                    else "recon_first_run"
                )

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
            execution_strategy=exec_strategy,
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
            preset_vault=self._preset_vault,
            precheck_guard=self._precheck_guard,
            service_map_store=self._service_map_store,
            snapshot_recorder=self._snapshot_recorder,
            service_doc_vault=self._service_doc_vault,
            procedural_memory=self._procedural_memory,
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
        operator_guidance: str = "",
        guided_preset: AtomicActionPreset | None = None,
        patched_selector: dict[str, Any] | None = None,
    ) -> RunState:
        ctx = self._runs.get(run_id)
        if ctx is None:
            raise KeyError(f"Запуск «{run_id}» не найден")
        if ctx.state.status in ("paused", "paused_operator"):
            ctx.pending_decision = decision
            ctx.pending_decision_note = note.strip()
            ctx.pending_operator_guidance = operator_guidance.strip()
            ctx.pending_guided_preset = guided_preset
            ctx.pending_patched_selector = patched_selector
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
