"""Parallel Multi-Process 3-CMS (`WordPress Core + WooCommerce + Community CMS`) Closed-Loop
Calibration & LLM Self-Learning Engine (`Track 10`).

Executes `wp-classic.example.org`, `wp-shop.example.org`, and `cms-portal.example.org`
concurrently in 3 parallel OS worker processes (`ProcessPoolExecutor` with `spawn`) over
STRICTLY 10 iterations on the unified `universal_cms_register` Graph FSM block, recording
every success and failure in `LlmExperienceStore` and enforcing `MonotonicImprovementRatchet`.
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

TARGET_CMS_DOMAINS: tuple[str, ...] = (
    "wp-classic.example.org",
    "wp-shop.example.org",
    "cms-portal.example.org",
)

_CMS_URLS: dict[str, tuple[str, str]] = {
    "wp-classic.example.org": (
        "https://wp-classic.example.org/wp-login.php?action=register",
        "wordpress",
    ),
    "wp-shop.example.org": (
        "https://wp-shop.example.org/my-account/",
        "woocommerce",
    ),
    "cms-portal.example.org": (
        "https://cms-portal.example.org/signup",
        "generic_cms",
    ),
}


def _ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-cms", status="ok", duration_ms=1)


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


class _MobileCmsArenaDriver(DeviceDriver):
    """Simulates 3 customized mobile CMS/WordPress registration DOMs on `Pixel 10a`."""

    def __init__(self, domain: str) -> None:
        hello = DeviceHelloPayload(
            model="Google Pixel 10a",
            android_version="17",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap", "ui_hierarchy"],
            root_provider="KernelSU-Next+SUSFS",
            battery_level=82,
            current_package="com.android.chrome",
        )
        super().__init__(
            device_id=f"pixel10a-{domain.replace('.', '-')}",
            driver_kind="physical",
            hello=hello,
        )
        self.domain = domain
        self.stage: str = "entry"
        self.max_checkpoint: int = 0
        self.total_checkpoints: int = 6
        self.nodes: list[UiNode] = []
        self.typed_texts: list[str] = []
        self._vals: dict[str, str] = {}
        self._checked_consent: bool = False
        self._render()

    def _set_cp(self, cp: int) -> None:
        if cp > self.max_checkpoint:
            self.max_checkpoint = cp

    def set_active_session_screen(self) -> None:
        self.stage = "logged_in"
        self.typed_texts.clear()
        self._render()

    def advance_after_human_hitl(self) -> None:
        self.stage = "completed_banner"
        self._set_cp(5)
        self._render()

    def _render(self) -> None:
        d = self.domain
        if self.stage == "entry":
            cta_map = {
                "wp-classic.example.org": ("wp_theme_reg_link", "Стать автором блога"),
                "wp-shop.example.org": ("woo_mobile_open_signup", "Анкета нового покупателя"),
                "cms-portal.example.org": ("portal_join_btn", "Присоединиться к сообществу"),
            }
            rid, label = cta_map[d]
            self.nodes = [
                _url_node(f"https://{d}/"),
                UiNode(
                    node_id="cms_cta",
                    class_name="android.widget.Button",
                    resource_id=rid,
                    text=label,
                    clickable=True,
                    bounds=UiBounds(left=100, top=1100, right=980, bottom=1220),
                ),
            ]
        elif self.stage == "form":
            if d == "wp-classic.example.org":
                self.nodes = [
                    _url_node(f"https://{d}/wp-login.php?action=register"),
                    UiNode(
                        node_id="u",
                        class_name="android.widget.EditText",
                        resource_id="wp_custom_login_box",
                        content_desc="Псевдоним автора",
                        text=self._vals.get("u", ""),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=90, top=460, right=990, bottom=570),
                    ),
                    UiNode(
                        node_id="e",
                        class_name="android.widget.EditText",
                        resource_id="wp_custom_email_box",
                        content_desc="Контактная почта",
                        text=self._vals.get("e", ""),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=90, top=620, right=990, bottom=730),
                    ),
                    UiNode(
                        node_id="s",
                        class_name="android.widget.Button",
                        resource_id="wp_custom_reg_btn",
                        text="Отправить заявку автора",
                        clickable=True,
                        bounds=UiBounds(left=120, top=860, right=960, bottom=980),
                    ),
                ]
            elif d == "wp-shop.example.org":
                self.nodes = [
                    _url_node(f"https://{d}/my-account/"),
                    UiNode(
                        node_id="u",
                        class_name="android.widget.EditText",
                        resource_id="woo_mobile_handle_input",
                        text=self._vals.get("u", ""),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=90, top=400, right=990, bottom=500),
                    ),
                    UiNode(
                        node_id="e",
                        class_name="android.widget.EditText",
                        resource_id="woo_mobile_mail_input",
                        text=self._vals.get("e", ""),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=90, top=530, right=990, bottom=630),
                    ),
                    UiNode(
                        node_id="p",
                        class_name="android.widget.EditText",
                        resource_id="woo_mobile_pass_input",
                        text=self._vals.get("p", ""),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=90, top=660, right=990, bottom=760),
                    ),
                    UiNode(
                        node_id="c",
                        class_name="android.widget.CheckBox",
                        resource_id="woo_mobile_gdpr_box",
                        text="Принимаю оферту магазина",
                        clickable=True,
                        checked=self._checked_consent,
                        bounds=UiBounds(left=90, top=800, right=990, bottom=880),
                    ),
                    UiNode(
                        node_id="s",
                        class_name="android.widget.Button",
                        resource_id="woo_mobile_register_cta",
                        text="Оформить покупателя",
                        clickable=True,
                        bounds=UiBounds(left=120, top=940, right=960, bottom=1060),
                    ),
                ]
            else:
                self.nodes = [
                    _url_node(f"https://{d}/signup"),
                    UiNode(
                        node_id="u",
                        class_name="android.widget.EditText",
                        resource_id="portal_nickname_field",
                        text=self._vals.get("u", ""),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=90, top=440, right=990, bottom=550),
                    ),
                    UiNode(
                        node_id="e",
                        class_name="android.widget.EditText",
                        resource_id="portal_contact_email",
                        text=self._vals.get("e", ""),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=90, top=590, right=990, bottom=700),
                    ),
                    UiNode(
                        node_id="p",
                        class_name="android.widget.EditText",
                        resource_id="portal_passkey_field",
                        text=self._vals.get("p", ""),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=90, top=740, right=990, bottom=850),
                    ),
                    UiNode(
                        node_id="s",
                        class_name="android.widget.Button",
                        resource_id="portal_submit_join",
                        text="Активировать участника",
                        clickable=True,
                        bounds=UiBounds(left=120, top=920, right=960, bottom=1040),
                    ),
                ]
        elif self.stage == "security_gate":
            self.nodes = [
                _url_node(f"https://{d}/challenge"),
                UiNode(
                    node_id="gate",
                    class_name="android.view.View",
                    resource_id="turnstile-widget",
                    text="Verify you are human",
                    clickable=True,
                    bounds=UiBounds(left=100, top=540, right=980, bottom=680),
                ),
            ]
        elif self.stage == "completed_banner":
            banner = (
                "Registration complete. Please check your email."
                if d == "wp-classic.example.org"
                else "Account created — Log out"
            )
            self.nodes = [
                _url_node(f"https://{d}/welcome"),
                UiNode(
                    node_id="ok",
                    class_name="android.widget.TextView",
                    text=banner,
                    bounds=UiBounds(left=80, top=300, right=1000, bottom=420),
                ),
            ]
        else:
            self.nodes = [
                _url_node(f"https://{d}/wp-admin/"),
                UiNode(
                    node_id="bar",
                    class_name="android.view.View",
                    resource_id="wp-admin-bar-my-account",
                    text="Howdy, zia_cms — Log out",
                    bounds=UiBounds(left=80, top=180, right=800, bottom=250),
                ),
            ]

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        _ = (package, screen_hint)
        if self.stage != "logged_in":
            self.stage = "entry"
            self._render()
        return _ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        snap = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
            nodes=list(self.nodes),
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        for node in list(self.nodes):
            b = node.bounds
            if b.left <= pt.x <= b.right and b.top <= pt.y <= b.bottom:
                rid = node.resource_id
                if rid in ("wp_theme_reg_link", "woo_mobile_open_signup", "portal_join_btn"):
                    self._set_cp(1)
                    self.stage = "form"
                    self._render()
                elif rid == "woo_mobile_gdpr_box":
                    self._checked_consent = True
                    self._render()
                elif rid in (
                    "wp_custom_reg_btn",
                    "woo_mobile_register_cta",
                    "portal_submit_join",
                ):
                    consent_ok = self.domain != "wp-shop.example.org" or self._checked_consent
                    if self._vals.get("u") and self._vals.get("e") and consent_ok:
                        self._set_cp(4)
                        self.stage = "security_gate"
                        self._render()
                break
        return _ack()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        if self.stage == "form":
            if "@" in text:
                self._vals["e"] = text
                self._set_cp(3)
            elif not self._vals.get("u"):
                self._vals["u"] = text
                self._set_cp(2)
            else:
                self._vals["p"] = "•" * len(text)
            self._render()
        return _ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        _ = key
        return _ack()

    async def reset_state(self) -> AckResponsePayload:
        self.stage = "entry"
        self._vals.clear()
        self._render()
        return _ack()

    async def close(self) -> None:
        return None


async def _execute_cms_worker_async(payload: dict[str, Any]) -> dict[str, Any]:
    t0 = time.monotonic()
    domain = str(payload["service_domain"])
    iteration = int(payload["iteration"])
    step_overrides: dict[str, dict[str, Any]] = dict(payload.get("step_overrides") or {})

    vault = EntityVaultDB(db_path=None)
    vault.prepare_onboarding_credentials(
        device_id=f"pixel10a-{domain.replace('.', '-')}",
        service_domain="proton.me",
        persona=OnboardingPersona(username_seed="zia.cms.user"),
    )
    if step_overrides:
        vault.replace_domain_step_overrides(domain, step_overrides)

    site_url, cms_hint = _CMS_URLS[domain]
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id=f"cms_{domain.replace('.', '_')}_it{iteration}",
            name=f"CMS Calibration {domain} #{iteration}",
            blocks=[
                PipelineBlock(
                    block_id="cms",
                    kind="service_action",
                    service_id="universal_cms_register",
                    action_id="cms_register",
                    session_policy="skip_if_active",
                    params={
                        "site_url": site_url,
                        "cms_hint": cms_hint,
                        "username": f"zia_cms_{iteration}",
                        "email": "auto",
                        "password": "PfCms!2026Verified" if cms_hint != "wordpress" else "",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=vault,
    )
    fast_scenario = _clamp_scenario_timeouts_for_calibration(compiled.scenario, max_timeout_ms=140)

    dev_reg = DeviceRegistry()
    driver = _MobileCmsArenaDriver(domain)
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
    hitl_clean = False
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        cur = manager.get_run(run_state.run_id)
        if cur is None or cur.status in ("completed", "failed", "stopped"):
            break
        if cur.status == "paused_operator":
            hitl_clean = True
            driver.advance_after_human_hitl()
            await manager.resume_run(run_state.run_id)
        await asyncio.sleep(0.01)

    final_state = await manager.wait_for_run(run_state.run_id, timeout_sec=3.0)
    session_skip_ok = False
    if final_state.status == "completed" and hitl_clean:
        driver.set_active_session_screen()
        skip_run = await manager.start_run(driver.device_id, fast_scenario)
        skip_done = await manager.wait_for_run(skip_run.run_id, timeout_sec=3.0)
        if skip_done.status == "completed" and len(driver.typed_texts) == 0:
            session_skip_ok = True
            driver._set_cp(6)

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

    passed = final_state.status == "completed" and hitl_clean and session_skip_ok
    completed_cp = driver.total_checkpoints if passed else driver.max_checkpoint
    raw_score = (
        1.0 if passed else round(0.10 + 0.90 * (completed_cp / driver.total_checkpoints), 4)
    )
    failed_id = "" if passed else (final_state.current_step_id or "")
    vault.close()

    rep = ServiceWorkerReport(
        service_domain=domain,
        worker_pid=os.getpid(),
        iteration=iteration,
        passed=passed,
        score=raw_score,
        completed_checkpoints=completed_cp,
        total_checkpoints=driver.total_checkpoints,
        failed_step_id=failed_id,
        failed_step_suffix=_extract_suffix(failed_id) if failed_id else "",
        error_message="" if passed else (final_state.error_message or "Шаг CMS не завершен"),
        visible_elements=summarize_visible_elements(hierarchy),
        candidate_nodes=cand_nodes,
        screen_signature=compute_screen_signature(hierarchy),
        hitl_clean_handoff=hitl_clean,
        session_skip_verified=session_skip_ok,
        duration_ms=int((time.monotonic() - t0) * 1000),
    )
    return rep.model_dump(mode="json")


def _run_cms_worker(payload: dict[str, Any]) -> dict[str, Any]:
    return asyncio.run(_execute_cms_worker_async(payload))


def _infer_cms_dom_patches(
    report: ServiceWorkerReport,
    exp_store: LlmExperienceStore,
) -> list[AppliedCalibrationPatch]:
    dom = report.service_domain
    sfx = report.failed_step_suffix
    if not sfx or not report.candidate_nodes:
        return []

    patches: list[AppliedCalibrationPatch] = []
    editable = [n for n in report.candidate_nodes if n.editable and n.resource_id]
    checkboxes = [
        n
        for n in report.candidate_nodes
        if "CheckBox" in n.class_name and n.clickable and n.resource_id
    ]
    buttons = [
        n
        for n in report.candidate_nodes
        if n.clickable
        and not n.editable
        and "CheckBox" not in n.class_name
        and n.resource_id
    ]

    if sfx == "tap_cms_entry_register" and buttons:
        sel = {"resource_id": buttons[0].resource_id}
        if not exp_store.is_selector_known_failed(dom, sfx, sel):
            patches.append(
                AppliedCalibrationPatch(
                    service_domain=dom,
                    step_suffix=sfx,
                    selector=sel,
                    source="closed_loop_analyzer",
                    reason_ru=f"Адаптация кнопки регистрации CMS ({buttons[0].resource_id})",
                )
            )
        return patches

    if editable:
        u_sel = {"resource_id": editable[0].resource_id}
        if not exp_store.is_selector_known_failed(dom, "wait_cms_username", u_sel):
            patches.append(
                AppliedCalibrationPatch(
                    service_domain=dom,
                    step_suffix="wait_cms_username",
                    selector=u_sel,
                    source="closed_loop_analyzer",
                    reason_ru=f"Адаптация поля логина CMS ({editable[0].resource_id})",
                )
            )
        if len(editable) >= 2:
            e_sel = {"resource_id": editable[1].resource_id}
            if not exp_store.is_selector_known_failed(dom, "type_cms_email", e_sel):
                patches.append(
                    AppliedCalibrationPatch(
                        service_domain=dom,
                        step_suffix="type_cms_email",
                        selector=e_sel,
                        source="closed_loop_analyzer",
                        reason_ru=f"Адаптация поля Email CMS ({editable[1].resource_id})",
                    )
                )
        if len(editable) >= 3:
            p_sel = {"resource_id": editable[2].resource_id}
            if not exp_store.is_selector_known_failed(dom, "type_cms_password", p_sel):
                patches.append(
                    AppliedCalibrationPatch(
                        service_domain=dom,
                        step_suffix="type_cms_password",
                        selector=p_sel,
                        source="closed_loop_analyzer",
                        reason_ru=f"Адаптация поля пароля CMS ({editable[2].resource_id})",
                    )
                )
    if checkboxes:
        c_sel = {"resource_id": checkboxes[0].resource_id}
        if not exp_store.is_selector_known_failed(dom, "tap_cms_consent", c_sel):
            patches.append(
                AppliedCalibrationPatch(
                    service_domain=dom,
                    step_suffix="tap_cms_consent",
                    selector=c_sel,
                    source="closed_loop_analyzer",
                    reason_ru=f"Адаптация GDPR-чекбокса CMS ({checkboxes[0].resource_id})",
                )
            )
    if buttons:
        b_sel = {"resource_id": buttons[0].resource_id}
        if not exp_store.is_selector_known_failed(dom, "tap_cms_submit", b_sel):
            patches.append(
                AppliedCalibrationPatch(
                    service_domain=dom,
                    step_suffix="tap_cms_submit",
                    selector=b_sel,
                    source="closed_loop_analyzer",
                    reason_ru=f"Адаптация кнопки отправки CMS ({buttons[0].resource_id})",
                )
            )
    return patches


class ParallelCmsCalibrationEngine:
    """Runs 3 distinct WordPress/CMS targets in parallel processes over strictly 10 iterations."""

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
                self._settings.model_copy(
                    update={"ai_effort": "low", "ai_timeout_sec": 8.5}
                )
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

        best_score: dict[str, float] = {d: -1.0 for d in TARGET_CMS_DOMAINS}
        best_ov: dict[str, dict[str, dict[str, Any]]] = {d: {} for d in TARGET_CMS_DOMAINS}
        active_ov: dict[str, dict[str, dict[str, Any]]] = copy.deepcopy(best_ov)
        pending: dict[str, list[AppliedCalibrationPatch]] = {d: [] for d in TARGET_CMS_DOMAINS}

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
                        for dom in TARGET_CMS_DOMAINS
                    ]
                    raw_results = await asyncio.gather(
                        *(loop.run_in_executor(pool, _run_cms_worker, wp) for wp in payloads)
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

                    for dom in TARGET_CMS_DOMAINS:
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
                                    action_kind="cms_patch_regression",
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
                                        action_kind="cms_patch_verified",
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
                    for dom in TARGET_CMS_DOMAINS:
                        rep = svc_reports[dom]
                        if not rep.passed and dom not in rolled_back:
                            problems.append(
                                f"{dom}: {rep.failed_step_suffix} — {rep.error_message}"
                            )
                            exp_store.record_outcome(
                                service_domain=dom,
                                step_suffix=rep.failed_step_suffix or "unknown",
                                action_kind="cms_step_failure",
                                outcome="failure",
                                screen_signature=rep.screen_signature,
                                detail_ru=rep.error_message,
                                iteration=iteration,
                                score_before=eff_scores[dom],
                                score_after=rep.score,
                            )
                            failed_reps.append(rep)

                    pending = {d: [] for d in TARGET_CMS_DOMAINS}
                    synthesized: list[AppliedCalibrationPatch] = []
                    llm_calls_it = 0
                    if iteration < self._strict_iterations and failed_reps:
                        if self._ai_client is not None:
                            try:
                                llm_calls_it += 1
                                raw_llm = await self._ai_client.complete_json(
                                    system_prompt=(
                                        "Return JSON {\"patches\": [{\"service_domain\": ..., "
                                        "\"step_suffix\": ..., \"selector\": {...}}]}"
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
                                                    reason_ru=str(item.get("reason") or "LLM CMS"),
                                                )
                                            )
                            except Exception:
                                pass

                        covered = {(p.service_domain, p.step_suffix) for p in synthesized}
                        for rep in failed_reps:
                            for det in _infer_cms_dom_patches(rep, exp_store):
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
                target_services=list(TARGET_CMS_DOMAINS),
                strict_iterations=self._strict_iterations,
                ai_model=self._settings.ai_model,
                used_live_llm=self._used_live_llm,
                iterations=iterations_out,
                final_effective_score=final_it.effective_score,
                all_services_passed=all(
                    final_it.services[d].passed for d in TARGET_CMS_DOMAINS
                ),
                distinct_worker_pids=sorted(observed_pids),
                total_experience_records=exp_sum.total_records,
                total_successes_recorded=exp_sum.total_successes,
                total_failures_recorded=exp_sum.total_failures,
            )
        finally:
            vault.close()
            exp_store.close()
