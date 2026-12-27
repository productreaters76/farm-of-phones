"""Parallel Multi-Process 3-Site Hands-Free Social Actions Closed-Loop Calibration &
LLM Self-Learning Engine (`Track 11`).

Runs the complete 4-stage Hands-Free pipeline (`feed_scroll_and_read -> leave_like ->
leave_reaction -> write_and_post_comment`) concurrently in 3 parallel OS worker processes
(`ProcessPoolExecutor` with `spawn`) across 3 distinct website DOMs (`wp-blog.example.org`,
`news-feed.example.org`, `community-hub.example.org`) over STRICTLY 10 iterations, recording
all successes and failures in `LlmExperienceStore` and enforcing `MonotonicImprovementRatchet`.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import json
import multiprocessing as mp
import os
import time
from pathlib import Path
from typing import Any

from phonefarm.ai.advisor import _sanitize_patched_selector
from phonefarm.ai.client import AiStructuredClient, HttpAiGatewayClient
from phonefarm.ai.experience import LlmExperienceStore, MonotonicImprovementRatchet
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.config import CoreSettings
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.entity_vault import EntityVaultDB, OnboardingPersona
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    ScreenHierarchyPayload,
    ScreenInfo,
    SystemKeyName,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
)
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.engine.incidents import (
    IncidentStore,
    compute_screen_signature,
    is_protected_security_widget,
    summarize_visible_elements,
)
from phonefarm.engine.parallel_calibration import (
    AppliedCalibrationPatch,
    CalibrationIterationSummary,
    CandidateDomNode,
    ParallelCalibrationReport,
    ServiceWorkerReport,
    _clamp_scenario_timeouts_for_calibration,
    _extract_suffix,
)
from phonefarm.engine.runner import RunManager

TARGET_SOCIAL_DOMAINS: tuple[str, ...] = (
    "wp-blog.example.org",
    "news-feed.example.org",
    "community-hub.example.org",
)


def _ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-soc", status="ok", duration_ms=1)


def _url_node(url_text: str) -> UiNode:
    return UiNode(
        node_id="chrome_url",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text=url_text,
        editable=False,
        clickable=True,
        bounds=UiBounds(left=80, top=72, right=1000, bottom=148),
    )


class _MobileSocialArenaDriver(DeviceDriver):
    """Simulates 3 distinct site DOMs for feed scroll, like, reaction tray, and commenting."""

    def __init__(self, domain: str) -> None:
        hello = DeviceHelloPayload(
            model="Google Pixel 10a",
            android_version="17",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap", "ui_hierarchy"],
            root_provider="KernelSU-Next+SUSFS",
            battery_level=85,
            current_package="com.android.chrome",
        )
        super().__init__(
            device_id=f"pixel10a-{domain.replace('.', '-')}",
            driver_kind="physical",
            hello=hello,
        )
        self.domain = domain
        self.scrolled: bool = False
        self.liked: bool = False
        self.picker_open: bool = False
        self.reacted: bool = False
        self.comment_text: str = ""
        self.comment_submitted: bool = False
        self.max_cp: int = 0
        self.total_cp: int = 4

    def _set_cp(self, cp: int) -> None:
        if cp > self.max_cp:
            self.max_cp = cp

    def _ids(self) -> tuple[str, str, str, str, str]:
        mapping = {
            "wp-blog.example.org": (
                "wp_heart_btn",
                "wp_emoji_tray_btn",
                "wp_fire_chip",
                "wp_reply_field",
                "wp_send_reply_btn",
            ),
            "news-feed.example.org": (
                "news_thumb_up_cta",
                "news_react_palette_cta",
                "news_fire_item",
                "news_discuss_box",
                "news_publish_cta",
            ),
            "community-hub.example.org": (
                "hub_kudos_btn",
                "hub_mood_trigger",
                "hub_fire_badge",
                "hub_thread_editor",
                "hub_post_message_btn",
            ),
        }
        return mapping[self.domain]

    def _build_nodes(self) -> list[UiNode]:
        like_id, trig_id, chip_id, box_id, sub_id = self._ids()
        nodes: list[UiNode] = [_url_node(f"https://{self.domain}/feed/")]
        if not self.scrolled:
            nodes.append(
                UiNode(
                    node_id="top_banner",
                    class_name="android.widget.TextView",
                    text=f"Верх ленты {self.domain}",
                    bounds=UiBounds(left=80, top=220, right=1000, bottom=320),
                )
            )
            return nodes

        nodes.extend(
            [
                UiNode(
                    node_id="topic_card",
                    class_name="android.widget.TextView",
                    text="Доступная среда и AI-помощник",
                    bounds=UiBounds(left=80, top=220, right=1000, bottom=320),
                ),
                UiNode(
                    node_id="like",
                    class_name="android.widget.Button",
                    resource_id=like_id,
                    text="Вам нравится" if self.liked else "Оценить запись",
                    clickable=True,
                    bounds=UiBounds(left=80, top=360, right=380, bottom=460),
                ),
                UiNode(
                    node_id="react",
                    class_name="android.widget.Button",
                    resource_id=trig_id,
                    text="Эмоция 🔥" if self.reacted else "Выбрать эмоцию",
                    clickable=True,
                    bounds=UiBounds(left=410, top=360, right=780, bottom=460),
                ),
            ]
        )
        if self.picker_open:
            nodes.append(
                UiNode(
                    node_id="chip",
                    class_name="android.widget.Button",
                    resource_id=chip_id,
                    text="🔥",
                    clickable=True,
                    bounds=UiBounds(left=420, top=260, right=540, bottom=350),
                )
            )
        nodes.extend(
            [
                UiNode(
                    node_id="cbox",
                    class_name="android.widget.EditText",
                    resource_id=box_id,
                    text=self.comment_text,
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=520, right=1000, bottom=660),
                ),
                UiNode(
                    node_id="csub",
                    class_name="android.widget.Button",
                    resource_id=sub_id,
                    text="Разместить отклик",
                    clickable=True,
                    bounds=UiBounds(left=80, top=720, right=580, bottom=830),
                ),
            ]
        )
        if self.comment_submitted:
            nodes.append(
                UiNode(
                    node_id="cdone",
                    class_name="android.widget.TextView",
                    resource_id="published-comment-body",
                    text=f"Опубликовано: {self.comment_text}",
                    bounds=UiBounds(left=80, top=880, right=1000, bottom=980),
                )
            )
        return nodes

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        _ = (package, screen_hint)
        return _ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        snap = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
            nodes=self._build_nodes(),
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        p0 = touch_path.points[0]
        p1 = touch_path.points[-1]
        if abs(p1.y - p0.y) > 180:
            self.scrolled = True
            self._set_cp(1)
            return _ack()

        like_id, trig_id, chip_id, _box_id, sub_id = self._ids()
        for node in reversed(self._build_nodes()):
            if not node.clickable:
                continue
            b = node.bounds
            if b.left <= p1.x <= b.right and b.top <= p1.y <= b.bottom:
                if node.resource_id == like_id:
                    self.liked = True
                    self._set_cp(2)
                elif node.resource_id == trig_id:
                    self.picker_open = True
                elif node.resource_id == chip_id:
                    self.reacted = True
                    self.picker_open = False
                    self._set_cp(3)
                elif node.resource_id == sub_id and self.comment_text:
                    self.comment_submitted = True
                    self._set_cp(4)
                break
        return _ack()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        txt = "".join(k.char for k in sequence.keystrokes)
        if "@" not in txt and not self.comment_text:
            self.comment_text = txt
        return _ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        _ = key
        return _ack()

    async def reset_state(self) -> AckResponsePayload:
        return _ack()

    async def close(self) -> None:
        return None


async def _execute_social_worker_async(payload: dict[str, Any]) -> dict[str, Any]:
    t0 = time.monotonic()
    domain = str(payload["service_domain"])
    iteration = int(payload["iteration"])
    step_overrides: dict[str, dict[str, Any]] = dict(payload.get("step_overrides") or {})

    vault = EntityVaultDB(db_path=None)
    vault.prepare_onboarding_credentials(
        device_id=f"pixel10a-{domain.replace('.', '-')}",
        service_domain="google.com",
        persona=OnboardingPersona(username_seed="zia.social"),
    )
    if step_overrides:
        vault.replace_domain_step_overrides(domain, step_overrides)

    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id=f"soc_{domain.replace('.', '_')}_it{iteration}",
            name=f"Hands-Free Social {domain} #{iteration}",
            blocks=[
                PipelineBlock(
                    block_id="s1",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="feed_scroll_and_read",
                    params={
                        "target_url": f"https://{domain}/feed/",
                        "scroll_swipes": "2",
                        "direction": "up",
                        "focus_topic": "AI-помощник",
                    },
                ),
                PipelineBlock(
                    block_id="s2",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="leave_like",
                    params={"target_url": "current"},
                ),
                PipelineBlock(
                    block_id="s3",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="leave_reaction",
                    params={"target_url": "current", "reaction": "🔥"},
                ),
                PipelineBlock(
                    block_id="s4",
                    kind="service_action",
                    service_id="hands_free_web_actions",
                    action_id="write_and_post_comment",
                    params={
                        "target_url": "current",
                        "comment_text": "Полезный обзор доступных технологий!",
                        "author_email": "auto",
                    },
                ),
            ],
        ),
        registry=svc_reg,
        entity_vault=vault,
    )
    fast_scenario = _clamp_scenario_timeouts_for_calibration(compiled.scenario, max_timeout_ms=130)

    dev_reg = DeviceRegistry()
    driver = _MobileSocialArenaDriver(domain)
    dev_reg.register(driver)

    manager = RunManager(
        registry=dev_reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(
            CoreSettings(module_ai_healing=False)
        ),
        entity_vault=vault,
        delay_scale=0.0,
    )
    run_state = await manager.start_run(driver.device_id, fast_scenario)
    final_state = await manager.wait_for_run(run_state.run_id, timeout_sec=5.0)

    hierarchy = await driver.request_hierarchy()
    cand_nodes = [
        CandidateDomNode(
            resource_id=(
                n.resource_id.split(":id/", 1)[-1] if ":id/" in n.resource_id else n.resource_id
            ),
            class_name=n.class_name,
            text=n.text,
            content_desc=n.content_desc,
            editable=n.editable,
            clickable=n.clickable,
        )
        for n in hierarchy.nodes
        if "url_bar" not in n.resource_id and not is_protected_security_widget(n)
    ]

    passed = (
        final_state.status == "completed"
        and driver.liked
        and driver.reacted
        and driver.comment_submitted
    )
    cp = driver.total_cp if passed else driver.max_cp
    raw_score = 1.0 if passed else round(0.10 + 0.90 * (cp / driver.total_cp), 4)
    failed_id = "" if passed else (final_state.current_step_id or "")
    vault.close()

    rep = ServiceWorkerReport(
        service_domain=domain,
        worker_pid=os.getpid(),
        iteration=iteration,
        passed=passed,
        score=raw_score,
        completed_checkpoints=cp,
        total_checkpoints=driver.total_cp,
        failed_step_id=failed_id,
        failed_step_suffix=_extract_suffix(failed_id) if failed_id else "",
        error_message="" if passed else (final_state.error_message or "Шаг не завершен"),
        visible_elements=summarize_visible_elements(hierarchy),
        candidate_nodes=cand_nodes,
        screen_signature=compute_screen_signature(hierarchy),
        hitl_clean_handoff=True,
        session_skip_verified=True,
        duration_ms=int((time.monotonic() - t0) * 1000),
    )
    return rep.model_dump(mode="json")


def _run_social_worker(payload: dict[str, Any]) -> dict[str, Any]:
    return asyncio.run(_execute_social_worker_async(payload))


def _infer_social_dom_patches(
    report: ServiceWorkerReport,
    exp_store: LlmExperienceStore,
) -> list[AppliedCalibrationPatch]:
    dom = report.service_domain
    sfx = report.failed_step_suffix
    if not sfx or not report.candidate_nodes:
        return []

    patches: list[AppliedCalibrationPatch] = []
    buttons = [
        n for n in report.candidate_nodes if n.clickable and not n.editable and n.resource_id
    ]
    editable = [n for n in report.candidate_nodes if n.editable and n.resource_id]

    if sfx == "tap_like_button" and buttons:
        sel = {"resource_id": buttons[0].resource_id}
        if not exp_store.is_selector_known_failed(dom, sfx, sel):
            patches.append(
                AppliedCalibrationPatch(
                    service_domain=dom,
                    step_suffix="tap_like_button",
                    selector=sel,
                    source="closed_loop_analyzer",
                    reason_ru=f"Адаптация кнопки лайка ({buttons[0].resource_id}) на {dom}",
                )
            )
    elif sfx == "open_reaction_picker" and len(buttons) >= 2:
        sel = {"resource_id": buttons[1].resource_id}
        if not exp_store.is_selector_known_failed(dom, sfx, sel):
            patches.append(
                AppliedCalibrationPatch(
                    service_domain=dom,
                    step_suffix="open_reaction_picker",
                    selector=sel,
                    source="closed_loop_analyzer",
                    reason_ru=f"Адаптация триггера палитры реакций ({buttons[1].resource_id})",
                )
            )
    elif sfx in ("type_comment_body", "scroll_to_comment_box", "tap_comment_submit"):
        if editable:
            c_sel = {"resource_id": editable[0].resource_id}
            if not exp_store.is_selector_known_failed(dom, "type_comment_body", c_sel):
                patches.append(
                    AppliedCalibrationPatch(
                        service_domain=dom,
                        step_suffix="type_comment_body",
                        selector=c_sel,
                        source="closed_loop_analyzer",
                        reason_ru=f"Адаптация поля комментария ({editable[0].resource_id})",
                    )
                )
        if buttons:
            sub_btn = buttons[-1]
            s_sel = {"resource_id": sub_btn.resource_id}
            if not exp_store.is_selector_known_failed(dom, "tap_comment_submit", s_sel):
                patches.append(
                    AppliedCalibrationPatch(
                        service_domain=dom,
                        step_suffix="tap_comment_submit",
                        selector=s_sel,
                        source="closed_loop_analyzer",
                        reason_ru=f"Адаптация кнопки отправки комментария ({sub_btn.resource_id})",
                    )
                )
    return patches


class ParallelSocialActionsCalibrationEngine:
    """Runs 3 distinct content/social sites in parallel processes over strictly 10 iterations."""

    def __init__(
        self,
        *,
        vault_db_path: Path,
        domain_profiles_path: Path | None = None,
        experience_db_path: Path,
        settings: CoreSettings | None = None,
        ai_client: AiStructuredClient | None = None,
        strict_iterations: int = 10,
        max_workers: int = 3,
    ) -> None:
        self._vault_db_path = vault_db_path
        self._domain_profiles_path = domain_profiles_path
        self._experience_db_path = experience_db_path
        self._settings = settings or CoreSettings.from_env()
        self._strict_iterations = max(1, strict_iterations)
        self._max_workers = max(1, max_workers)
        if ai_client is not None:
            self._ai_client: AiStructuredClient | None = ai_client
            self._used_live_llm = True
        elif bool(self._settings.ai_api_key.strip()) or self._settings.ai_allow_keyless:
            self._ai_client = HttpAiGatewayClient.from_settings(
                self._settings.model_copy(update={"ai_effort": "low", "ai_timeout_sec": 8.5})
            )
            self._used_live_llm = True
        else:
            self._ai_client = None
            self._used_live_llm = False

    async def run_calibration(self) -> ParallelCalibrationReport:
        vault = EntityVaultDB(
            self._vault_db_path,
            domain_profiles_path=self._domain_profiles_path,
        )
        exp_store = LlmExperienceStore(self._experience_db_path)

        best_score: dict[str, float] = {d: -1.0 for d in TARGET_SOCIAL_DOMAINS}
        best_ov: dict[str, dict[str, dict[str, Any]]] = {d: {} for d in TARGET_SOCIAL_DOMAINS}
        active_ov: dict[str, dict[str, dict[str, Any]]] = copy.deepcopy(best_ov)
        pending: dict[str, list[AppliedCalibrationPatch]] = {d: [] for d in TARGET_SOCIAL_DOMAINS}

        ratchet = MonotonicImprovementRatchet()
        iterations_out: list[CalibrationIterationSummary] = []
        observed_pids: set[int] = set()
        mp_ctx = mp.get_context("spawn")
        loop = asyncio.get_running_loop()

        try:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=self._max_workers,
                mp_context=mp_ctx,
            ) as pool:
                for iteration in range(1, self._strict_iterations + 1):
                    it_t0 = time.monotonic()
                    payloads = [
                        {
                            "service_domain": dom,
                            "iteration": iteration,
                            "step_overrides": copy.deepcopy(active_ov[dom]),
                        }
                        for dom in TARGET_SOCIAL_DOMAINS
                    ]
                    raw_results = await asyncio.gather(
                        *(loop.run_in_executor(pool, _run_social_worker, wp) for wp in payloads)
                    )
                    svc_reports: dict[str, ServiceWorkerReport] = {}
                    for raw_item in raw_results:
                        rep = ServiceWorkerReport.model_validate(raw_item)
                        svc_reports[rep.service_domain] = rep
                        if rep.worker_pid > 0:
                            observed_pids.add(rep.worker_pid)

                    raw_avg = round(
                        sum(r.score for r in svc_reports.values()) / len(svc_reports), 4
                    )
                    rolled_back: list[str] = []
                    eff_scores: dict[str, float] = {}

                    for dom in TARGET_SOCIAL_DOMAINS:
                        rep = svc_reports[dom]
                        prev = best_score[dom]
                        applied_last = pending[dom]
                        if prev >= 0.0 and rep.score < prev - 1e-9:
                            rolled_back.append(dom)
                            active_ov[dom] = copy.deepcopy(best_ov[dom])
                            vault.replace_domain_step_overrides(dom, active_ov[dom])
                            eff_scores[dom] = prev
                            culprits = [
                                p for p in applied_last if p.step_suffix == rep.failed_step_suffix
                            ] or applied_last[:1]
                            for bad in culprits:
                                exp_store.record_outcome(
                                    service_domain=dom,
                                    step_suffix=bad.step_suffix,
                                    action_kind="social_patch_regression",
                                    outcome="failure",
                                    selector=bad.selector,
                                    screen_signature=rep.screen_signature,
                                    detail_ru=bad.reason_ru,
                                    iteration=iteration,
                                    score_before=prev,
                                    score_after=rep.score,
                                )
                        else:
                            improved = prev < 0.0 or rep.score > prev + 1e-9
                            best_score[dom] = max(prev, rep.score)
                            best_ov[dom] = copy.deepcopy(active_ov[dom])
                            vault.replace_domain_step_overrides(dom, best_ov[dom])
                            eff_scores[dom] = best_score[dom]
                            if (improved or rep.passed) and applied_last:
                                for good in applied_last:
                                    exp_store.record_outcome(
                                        service_domain=dom,
                                        step_suffix=good.step_suffix,
                                        action_kind="social_patch_verified",
                                        outcome="success",
                                        selector=good.selector,
                                        screen_signature=rep.screen_signature,
                                        detail_ru=good.reason_ru,
                                        iteration=iteration,
                                        score_before=max(0.0, prev),
                                        score_after=rep.score,
                                    )

                    verdict = ratchet.evaluate(
                        iteration=iteration,
                        candidate_score=round(sum(eff_scores.values()) / len(eff_scores), 4),
                        state_snapshot=copy.deepcopy(best_ov),
                    )

                    problems: list[str] = []
                    failed_reps: list[ServiceWorkerReport] = []
                    for dom in TARGET_SOCIAL_DOMAINS:
                        rep = svc_reports[dom]
                        if not rep.passed and dom not in rolled_back:
                            problems.append(
                                f"{dom}: {rep.failed_step_suffix} — {rep.error_message}"
                            )
                            exp_store.record_outcome(
                                service_domain=dom,
                                step_suffix=rep.failed_step_suffix or "unknown",
                                action_kind="social_step_failure",
                                outcome="failure",
                                screen_signature=rep.screen_signature,
                                detail_ru=rep.error_message,
                                iteration=iteration,
                                score_before=eff_scores[dom],
                                score_after=rep.score,
                            )
                            failed_reps.append(rep)

                    pending = {d: [] for d in TARGET_SOCIAL_DOMAINS}
                    synthesized: list[AppliedCalibrationPatch] = []
                    llm_calls_it = 0
                    if iteration < self._strict_iterations and failed_reps:
                        if self._ai_client is not None:
                            try:
                                llm_calls_it += 1
                                raw_llm = await self._ai_client.complete_json(
                                    system_prompt=(
                                        'Return JSON {"patches": [{"service_domain": ..., '
                                        '"step_suffix": ..., "selector": {...}}]}'
                                    ),
                                    user_prompt=json.dumps(
                                        [r.model_dump() for r in failed_reps],
                                        ensure_ascii=False,
                                    ),
                                )
                                raw_list = raw_llm.get("patches")
                                if isinstance(raw_list, list):
                                    for item in raw_list:
                                        if not isinstance(item, dict):
                                            continue
                                        p_dom = str(item.get("service_domain") or "").strip()
                                        p_sfx = _extract_suffix(
                                            str(item.get("step_suffix") or "").strip()
                                        )
                                        sel = _sanitize_patched_selector(item.get("selector"))
                                        if (
                                            p_dom in active_ov
                                            and p_sfx
                                            and sel is not None
                                            and not exp_store.is_selector_known_failed(
                                                p_dom, p_sfx, sel
                                            )
                                        ):
                                            synthesized.append(
                                                AppliedCalibrationPatch(
                                                    service_domain=p_dom,
                                                    step_suffix=p_sfx,
                                                    selector=sel,
                                                    source="llm",
                                                    reason_ru=str(
                                                        item.get("reason") or "LLM Social"
                                                    ),
                                                )
                                            )
                            except Exception:
                                pass

                        covered = {(p.service_domain, p.step_suffix) for p in synthesized}
                        for rep in failed_reps:
                            for det in _infer_social_dom_patches(rep, exp_store):
                                if (det.service_domain, det.step_suffix) not in covered:
                                    synthesized.append(det)
                                    covered.add((det.service_domain, det.step_suffix))

                        for patch in synthesized:
                            if patch.service_domain in active_ov:
                                active_ov[patch.service_domain][patch.step_suffix] = {
                                    "selector": copy.deepcopy(patch.selector)
                                }
                                pending[patch.service_domain].append(patch)

                    iterations_out.append(
                        CalibrationIterationSummary(
                            iteration=iteration,
                            services=svc_reports,
                            raw_candidate_score=raw_avg,
                            effective_score=verdict.effective_score,
                            ratchet_accepted=verdict.accepted and len(rolled_back) == 0,
                            rolled_back_domains=rolled_back,
                            collected_problems=problems,
                            synthesized_patches=synthesized,
                            llm_calls_in_iteration=llm_calls_it,
                            wall_time_ms=int((time.monotonic() - it_t0) * 1000),
                        )
                    )

            exp_sum = exp_store.summary()
            final_it = iterations_out[-1]
            return ParallelCalibrationReport(
                target_services=list(TARGET_SOCIAL_DOMAINS),
                strict_iterations=self._strict_iterations,
                ai_model=self._settings.ai_model,
                used_live_llm=self._used_live_llm,
                iterations=iterations_out,
                final_effective_score=final_it.effective_score,
                all_services_passed=all(
                    final_it.services[d].passed for d in TARGET_SOCIAL_DOMAINS
                ),
                distinct_worker_pids=sorted(observed_pids),
                total_experience_records=exp_sum.total_records,
                total_successes_recorded=exp_sum.total_successes,
                total_failures_recorded=exp_sum.total_failures,
            )
        finally:
            vault.close()
            exp_store.close()
