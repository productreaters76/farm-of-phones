"""Parallel Multi-Process 3-Service Closed-Loop Calibration & LLM Self-Learning Engine (`Track 09`).

Runs `google.com`, `ya.ru`, and `proton.me` concurrently in 3 parallel OS worker processes
(`ProcessPoolExecutor` with `spawn`) on the unified `adaptive_web_register` Graph FSM algorithm
for STRICTLY 10 closed-loop feedback iterations:
  1. Launch 3 parallel worker processes (`google.com`, `ya.ru`, `proton.me`).
  2. Collect all failures, visible DOM elements, HITL handoff verdicts, and session-skip checks.
  3. Record every failure and verified success into `LlmExperienceStore` (SQLite WAL).
  4. Enforce per-service and global `MonotonicImprovementRatchet` (`score[k] >= score[k-1]`),
     rolling back and blacklisting any regressive candidate patch.
  5. Feed collected problems + self-learning memory (`verified_successes` / `forbidden_failures`)
     back into the LLM Self-Learning Optimizer (`grok-4.7` / `AiStructuredClient` + deterministic
     DOM analyzer) to synthesize `step_overrides` for the start of Iteration `k + 1`.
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
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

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
from phonefarm.domain.scenario import (
    AssertElementStep,
    BranchOnElementStep,
    HumanLongPressStep,
    HumanTapStep,
    HumanTypeStep,
    ScenarioDefinition,
    ScenarioStep,
    ScrollToElementStep,
    WaitForElementStep,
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
from phonefarm.engine.runner import RunManager

TARGET_ONBOARDING_SERVICES: tuple[str, ...] = ("google.com", "ya.ru", "proton.me")

_REGISTER_URLS: dict[str, str] = {
    "google.com": "https://accounts.google.com/signup?hl=ru",
    "ya.ru": "https://passport.yandex.ru/registration",
    "proton.me": "https://account.proton.me/mail/signup",
}


class CandidateDomNode(BaseModel):
    """Compact serializable DOM element descriptor returned from parallel child processes."""

    model_config = ConfigDict(extra="forbid")

    resource_id: str = ""
    class_name: str = ""
    text: str = ""
    content_desc: str = ""
    editable: bool = False
    clickable: bool = False


class ServiceWorkerReport(BaseModel):
    """Result of executing a single service inside an isolated parallel worker process."""

    model_config = ConfigDict(extra="forbid")

    service_domain: str
    worker_pid: int
    iteration: int
    passed: bool
    score: float
    completed_checkpoints: int
    total_checkpoints: int
    failed_step_id: str = ""
    failed_step_suffix: str = ""
    error_message: str = ""
    visible_elements: list[str] = Field(default_factory=list)
    candidate_nodes: list[CandidateDomNode] = Field(default_factory=list)
    screen_signature: str = ""
    hitl_clean_handoff: bool = False
    session_skip_verified: bool = False
    domain_guard_recoveries: int = 0
    post_type_refocus_recoveries: int = 0
    duration_ms: int = 0


class AppliedCalibrationPatch(BaseModel):
    """Selector patch synthesized at the end of an iteration and fed back to the start."""

    model_config = ConfigDict(extra="forbid")

    service_domain: str
    step_suffix: str
    selector: dict[str, Any]
    source: Literal["llm", "closed_loop_analyzer"]
    reason_ru: str


class CalibrationIterationSummary(BaseModel):
    """Full telemetry of one parallel 3-service feedback iteration (`k in 1..10`)."""

    model_config = ConfigDict(extra="forbid")

    iteration: int
    services: dict[str, ServiceWorkerReport]
    raw_candidate_score: float
    effective_score: float
    ratchet_accepted: bool
    rolled_back_domains: list[str] = Field(default_factory=list)
    collected_problems: list[str] = Field(default_factory=list)
    synthesized_patches: list[AppliedCalibrationPatch] = Field(default_factory=list)
    llm_calls_in_iteration: int = 0
    wall_time_ms: int = 0


class ParallelCalibrationReport(BaseModel):
    """Complete 10-iteration closed-loop calibration & LLM self-learning report."""

    model_config = ConfigDict(extra="forbid")

    target_services: list[str]
    strict_iterations: int
    ai_model: str
    used_live_llm: bool
    iterations: list[CalibrationIterationSummary]
    final_effective_score: float
    all_services_passed: bool
    distinct_worker_pids: list[int]
    total_experience_records: int
    total_successes_recorded: int
    total_failures_recorded: int


def _ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-cal", status="ok", duration_ms=1)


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


class _MobileRegistrationArenaDriver(DeviceDriver):
    """Realistic Android Chrome (`Pixel 10a` `1080x2424`) multi-screen registration state machine.

    Models mobile-specific Android WebView/DOM variants across `google.com`, `ya.ru`, and
    `proton.me`, including non-editable floating labels, first-focus Gboard drop, `+120px` CLS
    submit shift, one-shot ad-click hijack (`Domain Guard`), and strict `paused_operator` HITL
    security/OTP boundaries.
    """

    def __init__(self, service_domain: str, iteration: int) -> None:
        hello = DeviceHelloPayload(
            model="Google Pixel 10a",
            android_version="17",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap", "ui_hierarchy"],
            root_provider="KernelSU-Next+SUSFS",
            battery_level=80,
            current_package="com.android.chrome",
        )
        super().__init__(
            device_id=f"pixel10a-{service_domain.replace('.', '-')}",
            driver_kind="physical",
            hello=hello,
        )
        self.service_domain = service_domain
        self.iteration = iteration
        self.stage: str = "entry"
        self.max_checkpoint: int = 0
        self.total_checkpoints: int = 6
        self.nodes: list[UiNode] = []
        self.typed_texts: list[str] = []
        self.domain_guard_recoveries: int = 0
        self.post_type_refocus_recoveries: int = 0
        self._dropped_pwd_focus_once: bool = False
        self._triggered_cls_once: bool = False
        self._triggered_ad_hijack_once: bool = False
        self._prev_stage_before_hijack: str = ""
        self._field_values: dict[str, str] = {}
        self._render_stage()

    def _set_checkpoint(self, cp: int) -> None:
        if cp > self.max_checkpoint:
            self.max_checkpoint = cp

    def set_active_session_screen(self) -> None:
        self.stage = "logged_in"
        self.typed_texts.clear()
        self._render_stage()

    def advance_after_human_hitl(self) -> None:
        self.stage = "terms"
        self._set_checkpoint(5)
        self._render_stage()

    def _render_stage(self) -> None:
        dom = self.service_domain
        if self.stage == "ad_hijacked":
            self.nodes = [
                _url_node("https://promo-redirect.example/offer?gclid=pf_ad_trap_99"),
                UiNode(
                    node_id="ad_banner_btn",
                    class_name="android.widget.Button",
                    resource_id="foreign_ad_cta",
                    text="Claim Promo Prize",
                    clickable=True,
                    bounds=UiBounds(left=100, top=800, right=980, bottom=940),
                ),
            ]
            return

        if dom == "google.com":
            self._render_google_stage()
        elif dom == "ya.ru":
            self._render_yandex_stage()
        else:
            self._render_proton_stage()

    def _render_google_stage(self) -> None:
        if self.stage == "entry":
            self.nodes = [
                _url_node("https://accounts.google.com/v3/signin/identifier?hl=ru"),
                UiNode(
                    node_id="g_hdr",
                    class_name="android.widget.TextView",
                    text="Вход в экосистему Google",
                    bounds=UiBounds(left=80, top=260, right=1000, bottom=340),
                ),
                UiNode(
                    node_id="g_entry_cta",
                    class_name="android.widget.Button",
                    resource_id="google_mobile_create_personal",
                    text="Новый личный профиль",
                    clickable=True,
                    bounds=UiBounds(left=100, top=1120, right=980, bottom=1240),
                ),
            ]
        elif self.stage == "identity":
            self.nodes = [
                _url_node("https://accounts.google.com/signup/v2/createaccount?hl=ru"),
                UiNode(
                    node_id="g_fn_lbl",
                    class_name="android.widget.TextView",
                    text="Ваше имя",
                    editable=False,
                    bounds=UiBounds(left=90, top=440, right=600, bottom=490),
                ),
                UiNode(
                    node_id="g_fn_in",
                    class_name="android.widget.EditText",
                    resource_id="g_mobile_first_name",
                    content_desc="Поле имени профиля",
                    text=self._field_values.get("fname", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=500, right=990, bottom=610),
                ),
                UiNode(
                    node_id="g_ln_in",
                    class_name="android.widget.EditText",
                    resource_id="g_mobile_last_name",
                    content_desc="Поле фамилии профиля",
                    text=self._field_values.get("lname", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=650, right=990, bottom=760),
                ),
                UiNode(
                    node_id="g_id_next",
                    class_name="android.widget.Button",
                    resource_id="g_mobile_identity_continue",
                    text="К выбору адреса",
                    clickable=True,
                    bounds=UiBounds(left=560, top=940, right=990, bottom=1060),
                ),
            ]
        elif self.stage == "username":
            self.nodes = [
                _url_node("https://accounts.google.com/signup/v2/createusername?hl=ru"),
                UiNode(
                    node_id="g_un_in",
                    class_name="android.widget.EditText",
                    resource_id="g_mobile_custom_gmail",
                    content_desc="Желаемый адрес почты",
                    text=self._field_values.get("uname", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=540, right=990, bottom=650),
                ),
                UiNode(
                    node_id="g_un_next",
                    class_name="android.widget.Button",
                    resource_id="g_mobile_username_confirm",
                    text="Подтвердить адрес",
                    clickable=True,
                    bounds=UiBounds(left=540, top=860, right=990, bottom=980),
                ),
            ]
        elif self.stage == "password":
            top_btn = 1140 if self._triggered_cls_once else 1000
            self.nodes = [
                _url_node("https://accounts.google.com/signup/v2/createpassword?hl=ru"),
                UiNode(
                    node_id="g_pwd_lbl",
                    class_name="android.widget.TextView",
                    text="Надежный ключ доступа",
                    editable=False,
                    bounds=UiBounds(left=90, top=430, right=620, bottom=480),
                ),
                UiNode(
                    node_id="g_pwd_in",
                    class_name="android.widget.EditText",
                    resource_id="g_mobile_passwd_primary",
                    content_desc="Ключ доступа",
                    text=self._field_values.get("pwd", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=500, right=990, bottom=610),
                ),
                UiNode(
                    node_id="g_pwd2_in",
                    class_name="android.widget.EditText",
                    resource_id="g_mobile_passwd_repeat",
                    content_desc="Повтор ключа доступа",
                    text=self._field_values.get("pwd2", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=650, right=990, bottom=760),
                ),
                UiNode(
                    node_id="g_sub_btn",
                    class_name="android.widget.Button",
                    resource_id="g_mobile_submit_registration",
                    text="Отправить анкету Google",
                    clickable=True,
                    bounds=UiBounds(left=120, top=top_btn, right=960, bottom=top_btn + 120),
                ),
            ]
        elif self.stage == "security_gate":
            self.nodes = [
                _url_node("https://accounts.google.com/signup/v2/webgradsidvphone?hl=ru"),
                UiNode(
                    node_id="g_gate_box",
                    class_name="android.view.View",
                    resource_id="recaptcha-anchor",
                    text="Verify you are human — Подтверждение номера Google",
                    clickable=True,
                    checked=False,
                    bounds=UiBounds(left=100, top=560, right=980, bottom=700),
                ),
            ]
        elif self.stage == "terms":
            self.nodes = [
                _url_node("https://accounts.google.com/signup/v2/termsofservice?hl=ru"),
                UiNode(
                    node_id="g_terms_btn",
                    class_name="android.widget.Button",
                    resource_id="g_mobile_accept_eula",
                    text="Согласен с условиями сервиса",
                    clickable=True,
                    bounds=UiBounds(left=140, top=1320, right=940, bottom=1440),
                ),
            ]
        else:
            self.nodes = [
                _url_node("https://myaccount.google.com/?hl=ru"),
                UiNode(
                    node_id="g_ok",
                    class_name="android.widget.TextView",
                    text="Добро пожаловать в Аккаунт Google",
                    bounds=UiBounds(left=80, top=300, right=1000, bottom=420),
                ),
            ]

    def _render_yandex_stage(self) -> None:
        if self.stage == "entry":
            self.nodes = [
                _url_node("https://passport.yandex.ru/auth"),
                UiNode(
                    node_id="ya_entry_cta",
                    class_name="android.widget.Button",
                    resource_id="ya_mobile_new_id_cta",
                    text="Новый аккаунт экосистемы",
                    clickable=True,
                    bounds=UiBounds(left=100, top=1150, right=980, bottom=1270),
                ),
            ]
        elif self.stage == "identity":
            self.nodes = [
                _url_node("https://passport.yandex.ru/registration/mail"),
                UiNode(
                    node_id="ya_fn_in",
                    class_name="android.widget.EditText",
                    resource_id="ya_mobile_given_name",
                    content_desc="Ваше имя в Яндексе",
                    text=self._field_values.get("fname", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=500, right=990, bottom=610),
                ),
                UiNode(
                    node_id="ya_ln_in",
                    class_name="android.widget.EditText",
                    resource_id="ya_mobile_family_name",
                    content_desc="Ваша фамилия в Яндексе",
                    text=self._field_values.get("lname", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=650, right=990, bottom=760),
                ),
                UiNode(
                    node_id="ya_id_next",
                    class_name="android.widget.Button",
                    resource_id="ya_mobile_identity_step_btn",
                    text="К выбору логина Яндекс",
                    clickable=True,
                    bounds=UiBounds(left=120, top=940, right=960, bottom=1060),
                ),
            ]
        elif self.stage == "username":
            self.nodes = [
                _url_node("https://passport.yandex.ru/registration/login"),
                UiNode(
                    node_id="ya_un_in",
                    class_name="android.widget.EditText",
                    resource_id="ya_mobile_desired_login",
                    content_desc="Новый логин почты",
                    text=self._field_values.get("uname", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=540, right=990, bottom=650),
                ),
                UiNode(
                    node_id="ya_un_next",
                    class_name="android.widget.Button",
                    resource_id="ya_mobile_login_confirm_btn",
                    text="Сохранить логин",
                    clickable=True,
                    bounds=UiBounds(left=120, top=860, right=960, bottom=980),
                ),
            ]
        elif self.stage == "password":
            top_btn = 1150 if self._triggered_cls_once else 1010
            self.nodes = [
                _url_node("https://passport.yandex.ru/registration/password"),
                UiNode(
                    node_id="ya_pwd_in",
                    class_name="android.widget.EditText",
                    resource_id="ya_mobile_secret_key",
                    content_desc="Секретный ключ Яндекс",
                    text=self._field_values.get("pwd", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=500, right=990, bottom=610),
                ),
                UiNode(
                    node_id="ya_pwd2_in",
                    class_name="android.widget.EditText",
                    resource_id="ya_mobile_secret_repeat",
                    content_desc="Повтор секретного ключа",
                    text=self._field_values.get("pwd2", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=650, right=990, bottom=760),
                ),
                UiNode(
                    node_id="ya_sub_btn",
                    class_name="android.widget.Button",
                    resource_id="ya_mobile_finish_form_btn",
                    text="Перейти к подтверждению ID",
                    clickable=True,
                    bounds=UiBounds(left=120, top=top_btn, right=960, bottom=top_btn + 120),
                ),
            ]
        elif self.stage == "security_gate":
            self.nodes = [
                _url_node("https://passport.yandex.ru/registration/phone-confirm"),
                UiNode(
                    node_id="ya_gate",
                    class_name="android.view.View",
                    resource_id="otp_input",
                    text="Код подтверждения из SMS — проверка человека",
                    clickable=True,
                    bounds=UiBounds(left=100, top=560, right=980, bottom=700),
                ),
            ]
        elif self.stage == "terms":
            self.nodes = [
                _url_node("https://passport.yandex.ru/registration/eula"),
                UiNode(
                    node_id="ya_terms_btn",
                    class_name="android.widget.Button",
                    resource_id="ya_mobile_eula_confirm",
                    text="Подтвердить оферту сервиса",
                    clickable=True,
                    bounds=UiBounds(left=140, top=1320, right=940, bottom=1440),
                ),
            ]
        else:
            self.nodes = [
                _url_node("https://id.yandex.ru/"),
                UiNode(
                    node_id="ya_ok",
                    class_name="android.widget.TextView",
                    text="Яндекс ID — Профиль активен",
                    bounds=UiBounds(left=80, top=300, right=1000, bottom=420),
                ),
            ]

    def _render_proton_stage(self) -> None:
        if self.stage == "entry":
            self.nodes = [
                _url_node("https://account.proton.me/mail/signup"),
                UiNode(
                    node_id="p_entry_cta",
                    class_name="android.widget.Button",
                    resource_id="proton_mobile_free_plan_btn",
                    text="Activate Free Encrypted Plan",
                    clickable=True,
                    bounds=UiBounds(left=100, top=1140, right=980, bottom=1260),
                ),
            ]
        elif self.stage in ("username", "password"):
            top_btn = 1160 if self._triggered_cls_once else 1020
            self.nodes = [
                _url_node("https://account.proton.me/mail/signup?plan=free"),
                UiNode(
                    node_id="p_un_lbl",
                    class_name="android.widget.TextView",
                    text="Proton Mailbox Handle",
                    editable=False,
                    bounds=UiBounds(left=90, top=390, right=620, bottom=440),
                ),
                UiNode(
                    node_id="p_un_in",
                    class_name="android.widget.EditText",
                    resource_id="proton_iframe_mailbox_id",
                    content_desc="Mailbox handle",
                    text=self._field_values.get("uname", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=460, right=990, bottom=570),
                ),
                UiNode(
                    node_id="p_pwd_in",
                    class_name="android.widget.EditText",
                    resource_id="proton_iframe_passphrase",
                    content_desc="Vault passphrase",
                    text=self._field_values.get("pwd", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=620, right=990, bottom=730),
                ),
                UiNode(
                    node_id="p_pwd2_in",
                    class_name="android.widget.EditText",
                    resource_id="proton_iframe_passphrase_confirm",
                    content_desc="Confirm vault passphrase",
                    text=self._field_values.get("pwd2", ""),
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=90, top=770, right=990, bottom=880),
                ),
                UiNode(
                    node_id="p_sub_btn",
                    class_name="android.widget.Button",
                    resource_id="proton_mobile_submit_mailbox",
                    text="Provision Encrypted Mailbox",
                    clickable=True,
                    bounds=UiBounds(left=120, top=top_btn, right=960, bottom=top_btn + 120),
                ),
            ]
        elif self.stage == "security_gate":
            self.nodes = [
                _url_node("https://account.proton.me/mail/signup/challenge"),
                UiNode(
                    node_id="p_gate",
                    class_name="android.view.View",
                    resource_id="hcaptcha",
                    text="Verify you are human — Proton Human Verification",
                    clickable=True,
                    checked=False,
                    bounds=UiBounds(left=100, top=560, right=980, bottom=700),
                ),
            ]
        elif self.stage == "terms":
            self.nodes = [
                _url_node("https://account.proton.me/mail/signup/welcome"),
                UiNode(
                    node_id="p_terms_btn",
                    class_name="android.widget.Button",
                    resource_id="proton_mobile_open_mailbox_cta",
                    text="Enter Encrypted Workspace",
                    clickable=True,
                    bounds=UiBounds(left=140, top=1300, right=940, bottom=1420),
                ),
            ]
        else:
            self.nodes = [
                _url_node("https://mail.proton.me/u/0/inbox"),
                UiNode(
                    node_id="p_ok",
                    class_name="android.widget.TextView",
                    text="Inbox — Proton Mail Ready",
                    bounds=UiBounds(left=80, top=300, right=1000, bottom=420),
                ),
            ]

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        _ = (package, screen_hint)
        if self.stage != "logged_in":
            self.stage = "entry"
            self._render_stage()
        return _ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        # Simulate CLS layout shift right before submit tap on password stage
        if (
            self.stage == "password"
            and self._field_values.get("pwd")
            and not self._triggered_cls_once
        ):
            self._triggered_cls_once = True
            self._render_stage()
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
                self._handle_node_tap(node)
                break
        return _ack()

    def _handle_node_tap(self, node: UiNode) -> None:
        rid = node.resource_id
        if rid in (
            "google_mobile_create_personal",
            "ya_mobile_new_id_cta",
            "proton_mobile_free_plan_btn",
        ):
            self._set_checkpoint(1)
            self.stage = "username" if self.service_domain == "proton.me" else "identity"
            self._render_stage()
        elif rid in ("g_mobile_identity_continue", "ya_mobile_identity_step_btn"):
            if self._field_values.get("fname"):
                self._set_checkpoint(2)
                self.stage = "username"
                self._render_stage()
        elif rid in ("g_mobile_username_confirm", "ya_mobile_login_confirm_btn"):
            if self._field_values.get("uname"):
                self._set_checkpoint(3)
                self.stage = "password"
                self._render_stage()
        elif rid in (
            "g_mobile_submit_registration",
            "ya_mobile_finish_form_btn",
            "proton_mobile_submit_mailbox",
        ):
            if not self._field_values.get("pwd"):
                return
            # From iteration 5 onwards, test Domain Guard resilience against 1 ad-click hijack!
            if self.iteration >= 5 and not self._triggered_ad_hijack_once:
                self._triggered_ad_hijack_once = True
                self._prev_stage_before_hijack = self.stage
                self.stage = "ad_hijacked"
                self._render_stage()
                return
            self._set_checkpoint(4)
            self.stage = "security_gate"
            self._render_stage()
        elif rid in (
            "g_mobile_accept_eula",
            "ya_mobile_eula_confirm",
            "proton_mobile_open_mailbox_cta",
        ):
            self._set_checkpoint(5)
            self.stage = "logged_in"
            self._render_stage()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        if self.stage == "identity":
            if not self._field_values.get("fname"):
                self._field_values["fname"] = text
            else:
                self._field_values["lname"] = text
        elif self.stage == "username":
            if self.service_domain == "proton.me":
                if not self._field_values.get("uname"):
                    self._field_values["uname"] = text
                    self._set_checkpoint(2)
                    self.stage = "password"
                else:
                    self._apply_password_typing(text)
            else:
                self._field_values["uname"] = text
        elif self.stage == "password":
            self._apply_password_typing(text)
        self._render_stage()
        return _ack()

    def _apply_password_typing(self, text: str) -> None:
        # Simulate first-attempt Gboard focus drop so `verify_text_applied=True` is exercised!
        if not self._dropped_pwd_focus_once:
            self._dropped_pwd_focus_once = True
            self.post_type_refocus_recoveries += 1
            return
        if not self._field_values.get("pwd"):
            self._field_values["pwd"] = "•" * len(text)
            if self.service_domain == "proton.me":
                self._set_checkpoint(3)
        else:
            self._field_values["pwd2"] = "•" * len(text)

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        if key == "back" and self.stage == "ad_hijacked":
            self.domain_guard_recoveries += 1
            self.stage = self._prev_stage_before_hijack or "password"
            self._render_stage()
        return _ack()

    async def reset_state(self) -> AckResponsePayload:
        self.stage = "entry"
        self._field_values.clear()
        self._render_stage()
        return _ack()

    async def close(self) -> None:
        return None


def _clamp_scenario_timeouts_for_calibration(
    scenario: ScenarioDefinition,
    *,
    max_timeout_ms: int = 160,
) -> ScenarioDefinition:
    clamped_steps: list[ScenarioStep] = []
    for st in scenario.steps:
        if isinstance(
            st,
            (
                AssertElementStep,
                BranchOnElementStep,
                WaitForElementStep,
                HumanLongPressStep,
                HumanTapStep,
                HumanTypeStep,
            ),
        ):
            clamped_steps.append(
                st.model_copy(update={"timeout_ms": min(st.timeout_ms, max_timeout_ms)})
            )
        elif isinstance(st, ScrollToElementStep):
            clamped_steps.append(st.model_copy(update={"max_swipes": min(st.max_swipes, 1)}))
        else:
            clamped_steps.append(st)
    return scenario.model_copy(update={"steps": clamped_steps})


def _extract_suffix(step_id: str) -> str:
    if "__" in step_id:
        return step_id.split("__", 1)[1]
    return step_id


async def _execute_service_worker_async(payload: dict[str, Any]) -> dict[str, Any]:
    t0 = time.monotonic()
    domain = str(payload["service_domain"])
    iteration = int(payload["iteration"])
    step_overrides: dict[str, dict[str, Any]] = dict(payload.get("step_overrides") or {})

    vault = EntityVaultDB(db_path=None)
    if step_overrides:
        vault.replace_domain_step_overrides(domain, step_overrides)

    persona = OnboardingPersona(
        first_name="Алексей",
        last_name="Смирнов",
        username_seed=f"zia.assist.iter{iteration}",
    )
    vault.prepare_onboarding_credentials(
        device_id=f"pixel10a-{domain.replace('.', '-')}",
        service_domain=domain,
        persona=persona,
        password="PfAssist!2026Verified",
    )

    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id=f"cal_{domain.replace('.', '_')}_it{iteration}",
            name=f"Calibration {domain} #{iteration}",
            blocks=[
                PipelineBlock(
                    block_id="reg",
                    kind="service_action",
                    service_id="adaptive_web_register",
                    action_id="adaptive_register",
                    session_policy="skip_if_active",
                    fault_policy="stop_on_error",
                    params={
                        "register_url": _REGISTER_URLS[domain],
                        "first_name": persona.first_name,
                        "last_name": persona.last_name,
                        "username": persona.username_seed,
                        "password": "PfAssist!2026Verified",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=vault,
    )
    fast_scenario = _clamp_scenario_timeouts_for_calibration(compiled.scenario)

    dev_reg = DeviceRegistry()
    driver = _MobileRegistrationArenaDriver(domain, iteration)
    dev_reg.register(driver)

    modules = RuntimeModuleController.from_settings(CoreSettings(module_ai_healing=False))
    manager = RunManager(
        registry=dev_reg,
        incident_store=IncidentStore(),
        module_controller=modules,
        entity_vault=vault,
        delay_scale=0.0,
    )

    run_state = await manager.start_run(driver.device_id, fast_scenario)
    hitl_clean = False
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        cur = manager.get_run(run_state.run_id)
        if cur is None:
            break
        if cur.status in ("completed", "failed", "stopped"):
            break
        if cur.status == "paused_operator":
            hitl_clean = True
            driver.advance_after_human_hitl()
            await manager.resume_run(run_state.run_id)
        await asyncio.sleep(0.01)

    final_state = await manager.wait_for_run(run_state.run_id, timeout_sec=3.0)
    session_skip_ok = False
    if final_state.status == "completed" and hitl_clean:
        vault.mark_onboarding_verified(driver.device_id, domain)
        # Checkpoint 6: verify `skip_if_active` instant session reuse (0 keystrokes!)
        driver.set_active_session_screen()
        skip_run = await manager.start_run(driver.device_id, fast_scenario)
        skip_done = await manager.wait_for_run(skip_run.run_id, timeout_sec=3.0)
        if skip_done.status == "completed" and len(driver.typed_texts) == 0:
            session_skip_ok = True
            driver._set_checkpoint(6)

    hierarchy = await driver.request_hierarchy()
    visible_summary = summarize_visible_elements(hierarchy)
    screen_sig = compute_screen_signature(hierarchy)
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
    # Base open_register credit (0.10) + 0.90 proportional across 6 checkpoints
    raw_score = 1.0 if passed else round(0.10 + 0.90 * (completed_cp / driver.total_checkpoints), 4)
    failed_id = "" if passed else (final_state.current_step_id or "")
    failed_suffix = _extract_suffix(failed_id) if failed_id else ""
    err_msg = "" if passed else (final_state.error_message or "Шаг не завершен")

    vault.close()
    report = ServiceWorkerReport(
        service_domain=domain,
        worker_pid=os.getpid(),
        iteration=iteration,
        passed=passed,
        score=raw_score,
        completed_checkpoints=completed_cp,
        total_checkpoints=driver.total_checkpoints,
        failed_step_id=failed_id,
        failed_step_suffix=failed_suffix,
        error_message=err_msg,
        visible_elements=visible_summary,
        candidate_nodes=cand_nodes,
        screen_signature=screen_sig,
        hitl_clean_handoff=hitl_clean,
        session_skip_verified=session_skip_ok,
        domain_guard_recoveries=driver.domain_guard_recoveries,
        post_type_refocus_recoveries=driver.post_type_refocus_recoveries,
        duration_ms=int((time.monotonic() - t0) * 1000),
    )
    return report.model_dump(mode="json")


def _run_single_service_worker(payload: dict[str, Any]) -> dict[str, Any]:
    """Top-level picklable entry point executed in an isolated worker process."""
    return asyncio.run(_execute_service_worker_async(payload))


def _infer_deterministic_dom_patches(
    report: ServiceWorkerReport,
    exp_store: LlmExperienceStore,
) -> list[AppliedCalibrationPatch]:
    """Synthesize verified DOM selector overrides from observed mobile hierarchy nodes."""
    sfx = report.failed_step_suffix
    dom = report.service_domain
    if not sfx or not report.candidate_nodes:
        return []

    is_input_step = any(
        sfx.startswith(prefix)
        for prefix in (
            "wait_first_name",
            "type_first_name",
            "type_last_name",
            "wait_reg_",
            "type_reg_",
        )
    )
    patches: list[AppliedCalibrationPatch] = []

    clickable_buttons = [
        n for n in report.candidate_nodes if n.clickable and not n.editable and n.resource_id
    ]

    if is_input_step:
        editable_nodes = [n for n in report.candidate_nodes if n.editable and n.resource_id]
        if not editable_nodes:
            return []

        if sfx in ("wait_first_name", "type_first_name"):
            primary = editable_nodes[0]
            sel = {"resource_id": primary.resource_id}
            if not exp_store.is_selector_known_failed(dom, "wait_first_name", sel):
                patches.append(
                    AppliedCalibrationPatch(
                        service_domain=dom,
                        step_suffix="wait_first_name",
                        selector=sel,
                        source="closed_loop_analyzer",
                        reason_ru=f"Адаптация поля имени ({primary.resource_id}) на {dom}",
                    )
                )
            if len(editable_nodes) >= 2:
                second = editable_nodes[1]
                sel2 = {"resource_id": second.resource_id}
                if not exp_store.is_selector_known_failed(dom, "type_last_name", sel2):
                    patches.append(
                        AppliedCalibrationPatch(
                            service_domain=dom,
                            step_suffix="type_last_name",
                            selector=sel2,
                            source="closed_loop_analyzer",
                            reason_ru=f"Адаптация поля фамилии ({second.resource_id}) на {dom}",
                        )
                    )
            if clickable_buttons:
                btn_sel = {"resource_id": clickable_buttons[0].resource_id}
                if not exp_store.is_selector_known_failed(dom, "tap_identity_next", btn_sel):
                    patches.append(
                        AppliedCalibrationPatch(
                            service_domain=dom,
                            step_suffix="tap_identity_next",
                            selector=btn_sel,
                            source="closed_loop_analyzer",
                            reason_ru=(
                                f"Адаптация кнопки шага имени ({clickable_buttons[0].resource_id})"
                            ),
                        )
                    )
            return patches

        if sfx in ("wait_reg_password", "type_reg_password"):
            pwd_candidates = [
                n
                for n in editable_nodes
                if any(k in n.resource_id.lower() for k in ("pass", "secret", "pwd"))
            ] or editable_nodes
            primary_pwd = pwd_candidates[0]
            sel_pwd = {"resource_id": primary_pwd.resource_id}
            if not exp_store.is_selector_known_failed(dom, "wait_reg_password", sel_pwd):
                patches.append(
                    AppliedCalibrationPatch(
                        service_domain=dom,
                        step_suffix="wait_reg_password",
                        selector=sel_pwd,
                        source="closed_loop_analyzer",
                        reason_ru=f"Адаптация поля пароля ({primary_pwd.resource_id}) на {dom}",
                    )
                )
            if len(pwd_candidates) >= 2:
                confirm_pwd = pwd_candidates[1]
                sel_conf = {"resource_id": confirm_pwd.resource_id}
                if not exp_store.is_selector_known_failed(
                    dom, "type_reg_password_confirm", sel_conf
                ):
                    patches.append(
                        AppliedCalibrationPatch(
                            service_domain=dom,
                            step_suffix="type_reg_password_confirm",
                            selector=sel_conf,
                            source="closed_loop_analyzer",
                            reason_ru=(
                                f"Адаптация повтора пароля ({confirm_pwd.resource_id}) на {dom}"
                            ),
                        )
                    )
            if clickable_buttons:
                sub_sel = {"resource_id": clickable_buttons[0].resource_id}
                if not exp_store.is_selector_known_failed(dom, "tap_reg_submit", sub_sel):
                    patches.append(
                        AppliedCalibrationPatch(
                            service_domain=dom,
                            step_suffix="tap_reg_submit",
                            selector=sub_sel,
                            source="closed_loop_analyzer",
                            reason_ru=(
                                f"Адаптация кнопки отправки ({clickable_buttons[0].resource_id})"
                            ),
                        )
                    )
            return patches

        # Username or generic input
        target_in = editable_nodes[0]
        sel_in = {"resource_id": target_in.resource_id}
        if not exp_store.is_selector_known_failed(dom, sfx, sel_in):
            patches.append(
                AppliedCalibrationPatch(
                    service_domain=dom,
                    step_suffix=sfx,
                    selector=sel_in,
                    source="closed_loop_analyzer",
                    reason_ru=f"Адаптация поля ввода ({target_in.resource_id}) на {dom}",
                )
            )
        if len(editable_nodes) == 1 and clickable_buttons:
            un_btn_sel = {"resource_id": clickable_buttons[0].resource_id}
            if not exp_store.is_selector_known_failed(dom, "tap_username_next", un_btn_sel):
                patches.append(
                    AppliedCalibrationPatch(
                        service_domain=dom,
                        step_suffix="tap_username_next",
                        selector=un_btn_sel,
                        source="closed_loop_analyzer",
                        reason_ru=(
                            f"Адаптация кнопки логина ({clickable_buttons[0].resource_id})"
                        ),
                    )
                )
        return patches

    # Button / tap / assert step
    for btn in clickable_buttons:
        sel_btn = {"resource_id": btn.resource_id}
        if not exp_store.is_selector_known_failed(dom, sfx, sel_btn):
            patches.append(
                AppliedCalibrationPatch(
                    service_domain=dom,
                    step_suffix=sfx,
                    selector=sel_btn,
                    source="closed_loop_analyzer",
                    reason_ru=f"Адаптация кнопки «{btn.text or btn.resource_id}» на {dom}",
                )
            )
            break
    return patches


class ParallelServiceCalibrationEngine:
    """Orchestrates 3 parallel service processes over strictly 10 self-learning iterations."""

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
            cal_settings = self._settings.model_copy(
                update={
                    "ai_effort": self._settings.ai_effort or "low",
                    "ai_timeout_sec": min(self._settings.ai_timeout_sec, 8.5),
                }
            )
            self._ai_client = HttpAiGatewayClient.from_settings(cal_settings)
            self._used_live_llm = True
        else:
            self._ai_client = None
            self._used_live_llm = False

    async def _synthesize_llm_or_analyzer_patches(
        self,
        *,
        iteration: int,
        failed_reports: list[ServiceWorkerReport],
        exp_store: LlmExperienceStore,
    ) -> tuple[list[AppliedCalibrationPatch], int]:
        if not failed_reports:
            return [], 0

        llm_calls = 0
        llm_by_domain: dict[str, list[AppliedCalibrationPatch]] = {}
        active_failed = [r for r in failed_reports if r.failed_step_suffix]

        if self._ai_client is not None and active_failed:
            sys_prompt = (
                "You are PhoneFarm Parallel Multi-Service Self-Learning Optimizer. "
                "Inspect collected failures across parallel services (`services`), their "
                "`candidate_nodes` on mobile Chrome, and `experience_memory` "
                "(`verified_successes` and `forbidden_failures`). "
                "For each failed service, propose exact `ElementSelector` patches "
                "(`resource_id` preferred; for input steps choose ONLY `editable=true` nodes; "
                "for tap steps choose `clickable=true` buttons; NEVER choose CAPTCHA/security "
                "widgets and NEVER repeat `forbidden_failures`). Respond ONLY with JSON:\n"
                "{\n"
                '  "patches": [\n'
                '    {"service_domain": "<domain>", "step_suffix": "<step_suffix>", '
                '"selector": {"resource_id": "<exact_id>"}, "reason": "<Russian reason>"}\n'
                "  ]\n"
                "}"
            )
            batch_payload = {
                "iteration": iteration,
                "services": [
                    {
                        "service_domain": rep.service_domain,
                        "failed_step_suffix": rep.failed_step_suffix,
                        "error_message": rep.error_message,
                        "candidate_nodes": [n.model_dump() for n in rep.candidate_nodes],
                        "experience_memory": exp_store.build_prompt_memory(
                            rep.service_domain,
                            rep.failed_step_suffix,
                            limit=5,
                        ),
                    }
                    for rep in active_failed
                ],
            }
            default_dom = active_failed[0].service_domain
            sfx_by_dom = {r.service_domain: r.failed_step_suffix for r in active_failed}
            try:
                llm_calls += 1
                raw = await self._ai_client.complete_json(
                    system_prompt=sys_prompt,
                    user_prompt=json.dumps(batch_payload, ensure_ascii=False),
                )
                raw_list = raw.get("patches")
                if isinstance(raw_list, list):
                    for item in raw_list:
                        if not isinstance(item, dict):
                            continue
                        p_dom = str(item.get("service_domain") or default_dom).strip()
                        fallback_sfx = sfx_by_dom.get(p_dom, active_failed[0].failed_step_suffix)
                        raw_sfx = str(item.get("step_suffix") or fallback_sfx).strip()
                        p_sfx = _extract_suffix(raw_sfx)
                        cleaned_sel = _sanitize_patched_selector(item.get("selector"))
                        if cleaned_sel is None:
                            continue
                        if exp_store.is_selector_known_failed(p_dom, p_sfx, cleaned_sel):
                            continue
                        llm_by_domain.setdefault(p_dom, []).append(
                            AppliedCalibrationPatch(
                                service_domain=p_dom,
                                step_suffix=p_sfx,
                                selector=cleaned_sel,
                                source="llm",
                                reason_ru=str(
                                    item.get("reason") or f"LLM патч для {p_dom}/{p_sfx}"
                                ),
                            )
                        )
            except Exception:
                pass

        all_patches: list[AppliedCalibrationPatch] = []
        for rep in failed_reports:
            dom_llm = list(llm_by_domain.get(rep.service_domain, []))
            det_extra = _infer_deterministic_dom_patches(rep, exp_store)
            if dom_llm:
                covered = {(p.service_domain, p.step_suffix) for p in dom_llm}
                for extra in det_extra:
                    if (extra.service_domain, extra.step_suffix) not in covered:
                        dom_llm.append(extra)
                all_patches.extend(dom_llm)
            else:
                all_patches.extend(det_extra)
        return all_patches, llm_calls

    async def run_calibration(self) -> ParallelCalibrationReport:
        vault = EntityVaultDB(
            self._vault_db_path,
            domain_profiles_path=self._domain_profiles_path,
        )
        exp_store = LlmExperienceStore(self._experience_db_path)

        best_score_by_domain: dict[str, float] = {d: -1.0 for d in TARGET_ONBOARDING_SERVICES}
        best_overrides_by_domain: dict[str, dict[str, dict[str, Any]]] = {
            d: copy.deepcopy(vault.get_domain_profile(d).step_overrides)
            for d in TARGET_ONBOARDING_SERVICES
        }
        active_overrides_by_domain: dict[str, dict[str, dict[str, Any]]] = copy.deepcopy(
            best_overrides_by_domain
        )
        pending_patches_by_domain: dict[str, list[AppliedCalibrationPatch]] = {
            d: [] for d in TARGET_ONBOARDING_SERVICES
        }

        global_ratchet = MonotonicImprovementRatchet()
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
                    worker_payloads = [
                        {
                            "service_domain": dom,
                            "iteration": iteration,
                            "step_overrides": copy.deepcopy(active_overrides_by_domain[dom]),
                        }
                        for dom in TARGET_ONBOARDING_SERVICES
                    ]

                    raw_results = await asyncio.gather(
                        *(
                            loop.run_in_executor(pool, _run_single_service_worker, wp)
                            for wp in worker_payloads
                        )
                    )
                    svc_reports: dict[str, ServiceWorkerReport] = {}
                    for raw_item in raw_results:
                        rep = ServiceWorkerReport.model_validate(raw_item)
                        svc_reports[rep.service_domain] = rep
                        if rep.worker_pid > 0:
                            observed_pids.add(rep.worker_pid)

                    raw_avg_score = round(
                        sum(r.score for r in svc_reports.values()) / len(svc_reports),
                        4,
                    )

                    rolled_back_domains: list[str] = []
                    effective_domain_scores: dict[str, float] = {}

                    # Per-service monotonic evaluation & experience recording
                    for dom in TARGET_ONBOARDING_SERVICES:
                        rep = svc_reports[dom]
                        prev_best = best_score_by_domain[dom]
                        applied_last = pending_patches_by_domain.get(dom, [])

                        if prev_best >= 0.0 and rep.score < prev_best - 1e-9:
                            # Regression detected on `dom` -> rollback & blacklist bad patches!
                            rolled_back_domains.append(dom)
                            active_overrides_by_domain[dom] = copy.deepcopy(
                                best_overrides_by_domain[dom]
                            )
                            vault.replace_domain_step_overrides(
                                dom,
                                active_overrides_by_domain[dom],
                            )
                            effective_domain_scores[dom] = prev_best
                            culprits = [
                                p_item
                                for p_item in applied_last
                                if p_item.step_suffix == rep.failed_step_suffix
                            ] or applied_last[:1]
                            for bad_p in culprits:
                                exp_store.record_outcome(
                                    service_domain=dom,
                                    step_suffix=bad_p.step_suffix,
                                    action_kind="calibration_patch_regression",
                                    outcome="failure",
                                    selector=bad_p.selector,
                                    screen_signature=rep.screen_signature,
                                    detail_ru=(
                                        f"Откат регрессии ({rep.score:.3f} < {prev_best:.3f}): "
                                        f"{bad_p.reason_ru}"
                                    ),
                                    iteration=iteration,
                                    score_before=prev_best,
                                    score_after=rep.score,
                                )
                        else:
                            improved = prev_best < 0.0 or rep.score > prev_best + 1e-9
                            best_score_by_domain[dom] = max(prev_best, rep.score)
                            best_overrides_by_domain[dom] = copy.deepcopy(
                                active_overrides_by_domain[dom]
                            )
                            vault.replace_domain_step_overrides(
                                dom,
                                best_overrides_by_domain[dom],
                            )
                            effective_domain_scores[dom] = best_score_by_domain[dom]
                            if (improved or rep.passed) and applied_last:
                                for good_p in applied_last:
                                    exp_store.record_outcome(
                                        service_domain=dom,
                                        step_suffix=good_p.step_suffix,
                                        action_kind="calibration_patch_verified",
                                        outcome="success",
                                        selector=good_p.selector,
                                        screen_signature=rep.screen_signature,
                                        detail_ru=good_p.reason_ru,
                                        iteration=iteration,
                                        score_before=max(0.0, prev_best),
                                        score_after=rep.score,
                                    )
                            elif rep.passed and not applied_last:
                                exp_store.record_outcome(
                                    service_domain=dom,
                                    step_suffix="full_onboarding_flow",
                                    action_kind="parallel_onboarding_verified",
                                    outcome="success",
                                    screen_signature=rep.screen_signature,
                                    detail_ru=(
                                        f"Полное прохождение {dom} (HITL + skip_if_active = 100%)"
                                    ),
                                    iteration=iteration,
                                    score_before=max(0.0, prev_best),
                                    score_after=1.0,
                                )

                    post_domain_score = round(
                        sum(effective_domain_scores.values()) / len(effective_domain_scores),
                        4,
                    )
                    ratchet_verdict = global_ratchet.evaluate(
                        iteration=iteration,
                        candidate_score=post_domain_score,
                        state_snapshot=copy.deepcopy(best_overrides_by_domain),
                    )

                    # Collect remaining problems across all 3 services and feed back to start
                    collected_problems: list[str] = []
                    failed_for_synthesis: list[ServiceWorkerReport] = []
                    for dom in TARGET_ONBOARDING_SERVICES:
                        rep = svc_reports[dom]
                        if dom in rolled_back_domains:
                            collected_problems.append(
                                f"{dom}: откат регрессии на «{rep.failed_step_suffix}» "
                                f"({rep.score:.2f} -> {effective_domain_scores[dom]:.2f})"
                            )
                        elif not rep.passed:
                            collected_problems.append(
                                f"{dom}: сбой шага «{rep.failed_step_suffix}» — {rep.error_message}"
                            )
                            cur_ov = active_overrides_by_domain[dom].get(rep.failed_step_suffix)
                            cur_sel = (
                                cur_ov.get("selector")
                                if isinstance(cur_ov, dict)
                                and isinstance(cur_ov.get("selector"), dict)
                                else None
                            )
                            exp_store.record_outcome(
                                service_domain=dom,
                                step_suffix=rep.failed_step_suffix or "unknown",
                                action_kind="parallel_step_failure",
                                outcome="failure",
                                selector=cur_sel,
                                screen_signature=rep.screen_signature,
                                detail_ru=rep.error_message,
                                iteration=iteration,
                                score_before=effective_domain_scores[dom],
                                score_after=rep.score,
                            )
                            failed_for_synthesis.append(rep)

                    pending_patches_by_domain = {d: [] for d in TARGET_ONBOARDING_SERVICES}
                    synthesized: list[AppliedCalibrationPatch] = []
                    llm_calls_it = 0
                    if iteration < self._strict_iterations and failed_for_synthesis:
                        synthesized, llm_calls_it = await self._synthesize_llm_or_analyzer_patches(
                            iteration=iteration,
                            failed_reports=failed_for_synthesis,
                            exp_store=exp_store,
                        )
                        for patch in synthesized:
                            if patch.service_domain in active_overrides_by_domain:
                                active_overrides_by_domain[patch.service_domain][
                                    patch.step_suffix
                                ] = {"selector": copy.deepcopy(patch.selector)}
                                pending_patches_by_domain[patch.service_domain].append(patch)

                    iterations_out.append(
                        CalibrationIterationSummary(
                            iteration=iteration,
                            services=svc_reports,
                            raw_candidate_score=raw_avg_score,
                            effective_score=ratchet_verdict.effective_score,
                            ratchet_accepted=(
                                ratchet_verdict.accepted and len(rolled_back_domains) == 0
                            ),
                            rolled_back_domains=rolled_back_domains,
                            collected_problems=collected_problems,
                            synthesized_patches=synthesized,
                            llm_calls_in_iteration=llm_calls_it,
                            wall_time_ms=int((time.monotonic() - it_t0) * 1000),
                        )
                    )

            exp_summary = exp_store.summary()
            final_it = iterations_out[-1]
            all_passed = all(
                final_it.services[d].passed for d in TARGET_ONBOARDING_SERVICES
            )
            return ParallelCalibrationReport(
                target_services=list(TARGET_ONBOARDING_SERVICES),
                strict_iterations=self._strict_iterations,
                ai_model=self._settings.ai_model,
                used_live_llm=self._used_live_llm,
                iterations=iterations_out,
                final_effective_score=final_it.effective_score,
                all_services_passed=all_passed,
                distinct_worker_pids=sorted(observed_pids),
                total_experience_records=exp_summary.total_records,
                total_successes_recorded=exp_summary.total_successes,
                total_failures_recorded=exp_summary.total_failures,
            )
        finally:
            vault.close()
            exp_store.close()
