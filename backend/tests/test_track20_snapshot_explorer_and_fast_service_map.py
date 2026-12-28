"""Track 20 TDD Suite: Continuous Frame/UI Snapshot Recorder (`ContinuousSnapshotRecorder`),
Causal Service Action Tree (`ServiceActionTree` / Дерево Действий), and 2-Phase PostgreSQL
`ServiceMapStore` (`1st run: recon_first_run -> 2nd+ runs: fast_mapped_run` + Drift Re-Learning).
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import ActionPresetVault
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    ScreenHierarchyPayload,
    ScreenInfo,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
)
from phonefarm.domain.scenario import parse_scenario_text
from phonefarm.engine.precheck import DynamicScenarioRebuilder, LiveStepPreCheckGuard
from phonefarm.engine.runner import RunManager
from phonefarm.engine.service_map import ContinuousSnapshotRecorder, ServiceMapStore

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    schema_name = f"test_pf20_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id=str(uuid.uuid4()), status="ok", duration_ms=5)


class _NordelActionTreeDriver(DeviceDriver):
    """Mobile `nordelvpn.com` replica supporting full Account Dashboard buttons & v2 redesign."""

    def __init__(self, device_id: str = "nordel-tree-dev", *, redesign_v2: bool = False) -> None:
        super().__init__(
            device_id=device_id,
            driver_kind="virtual",
            hello=DeviceHelloPayload(
                model="Google Pixel 10a",
                android_version="17",
                screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
                capabilities=["uinput_native"],
                current_package="com.android.chrome",
            ),
        )
        self.redesign_v2 = redesign_v2
        self.reset_form_and_nav()

    def reset_form_and_nav(self) -> None:
        self.page: str = "landing"
        self.drawer_open: bool = False
        self.focused_field: str = ""
        self.display_name_val: str = ""
        self.email_val: str = ""
        self.password_val: str = ""
        self.password_confirm_val: str = ""
        self.terms_checked: bool = False
        self.burger_tap_count: int = 0
        self.latest_frame = b"PFVF_MOCK_JPEG_LANDING"

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.drawer_open = False
        self.page = "landing"
        self.latest_frame = b"PFVF_MOCK_JPEG_LANDING"
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        url_by_page = {
            "landing": "https://nordelvpn.com/",
            "register": "https://nordelvpn.com/create-account.html",
            "login": "https://nordelvpn.com/login.html",
            "account": "https://nordelvpn.com/account.html",
        }
        cur_url = url_by_page[self.page]
        frame_tag = f"PFVF_FRAME::{self.page}::{self.drawer_open}::{self.redesign_v2}"
        self.latest_frame = frame_tag.encode()
        nodes: list[UiNode] = [
            UiNode(
                node_id="chrome_url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text=cur_url,
                editable=True,
                bounds=UiBounds(left=80, top=40, right=1000, bottom=110),
            )
        ]

        if self.page == "landing":
            if not self.redesign_v2:
                nodes.extend(
                    [
                        UiNode(
                            node_id="hdr_logo",
                            class_name="android.widget.TextView",
                            text="nordel",
                            clickable=True,
                            bounds=UiBounds(left=60, top=135, right=300, bottom=215),
                        ),
                        UiNode(
                            node_id="hdr_burger",
                            class_name="android.widget.Button",
                            text="☰",
                            content_desc="Open navigation",
                            clickable=True,
                            bounds=UiBounds(left=920, top=130, right=1030, bottom=220),
                        ),
                    ]
                )
            else:
                # Redesigned header: completely new resource_id, text, and left-side coordinates!
                nodes.extend(
                    [
                        UiNode(
                            node_id="hdr_v2_drawer_chip",
                            class_name="android.widget.Button",
                            resource_id="nordel-v2-portal-trigger",
                            text="Portal",
                            content_desc="Expand portal drawer",
                            clickable=True,
                            bounds=UiBounds(left=60, top=130, right=240, bottom=220),
                        ),
                        UiNode(
                            node_id="hdr_v2_banner",
                            class_name="android.widget.TextView",
                            text="Nordel Quantum Mesh 2.0",
                            bounds=UiBounds(left=280, top=135, right=980, bottom=215),
                        ),
                    ]
                )

            if self.drawer_open:
                create_txt = "Join Nordel" if self.redesign_v2 else "Create account"
                nodes.extend(
                    [
                        UiNode(
                            node_id="nav_signin",
                            class_name="android.widget.Button",
                            text="Sign in",
                            clickable=True,
                            bounds=UiBounds(left=80, top=380, right=980, bottom=480),
                        ),
                        UiNode(
                            node_id="nav_create",
                            class_name="android.widget.Button",
                            text=create_txt,
                            clickable=True,
                            bounds=UiBounds(left=80, top=510, right=980, bottom=610),
                        ),
                    ]
                )

        elif self.page == "register":
            nodes.extend(
                [
                    UiNode(
                        node_id="lbl_name",
                        class_name="android.widget.TextView",
                        text="Display Name",
                        bounds=UiBounds(left=80, top=480, right=500, bottom=530),
                    ),
                    UiNode(
                        node_id="inp_name",
                        class_name="android.widget.EditText",
                        text=self.display_name_val or "Alex",
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=535, right=1000, bottom=635),
                    ),
                    UiNode(
                        node_id="lbl_email",
                        class_name="android.widget.TextView",
                        text="Email",
                        bounds=UiBounds(left=80, top=660, right=400, bottom=710),
                    ),
                    UiNode(
                        node_id="inp_email",
                        class_name="android.widget.EditText",
                        text=self.email_val or "you@example.com",
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=715, right=1000, bottom=815),
                    ),
                    UiNode(
                        node_id="lbl_pwd",
                        class_name="android.widget.TextView",
                        text="Password",
                        bounds=UiBounds(left=80, top=840, right=700, bottom=890),
                    ),
                    UiNode(
                        node_id="inp_pwd",
                        class_name="android.widget.EditText",
                        resource_id="password",
                        text="•" * len(self.password_val),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=895, right=860, bottom=995),
                    ),
                    UiNode(
                        node_id="lbl_pwd2",
                        class_name="android.widget.TextView",
                        text="Confirm Password",
                        bounds=UiBounds(left=80, top=1020, right=600, bottom=1070),
                    ),
                    UiNode(
                        node_id="inp_pwd2",
                        class_name="android.widget.EditText",
                        resource_id="password-confirmation",
                        text="•" * len(self.password_confirm_val),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=1075, right=860, bottom=1175),
                    ),
                    UiNode(
                        node_id="cb_terms",
                        class_name="android.widget.CheckBox",
                        clickable=True,
                        checked=self.terms_checked,
                        bounds=UiBounds(left=80, top=1220, right=150, bottom=1290),
                    ),
                    UiNode(
                        node_id="lbl_terms",
                        class_name="android.widget.TextView",
                        text="I agree to the Terms of Use and Privacy Policy.",
                        bounds=UiBounds(left=160, top=1220, right=1000, bottom=1290),
                    ),
                    UiNode(
                        node_id="btn_reg_submit",
                        class_name="android.widget.Button",
                        text="Create Account ↗",
                        clickable=True,
                        bounds=UiBounds(left=80, top=1340, right=1000, bottom=1460),
                    ),
                ]
            )

        elif self.page == "account":
            nodes.extend(
                [
                    UiNode(
                        node_id="acc_h1",
                        class_name="android.widget.TextView",
                        text="Account Dashboard",
                        bounds=UiBounds(left=80, top=220, right=680, bottom=300),
                    ),
                    UiNode(
                        node_id="acc_tab_overview",
                        class_name="android.widget.Button",
                        text="Overview & Profile",
                        clickable=True,
                        bounds=UiBounds(left=80, top=340, right=520, bottom=430),
                    ),
                    UiNode(
                        node_id="acc_tab_plan",
                        class_name="android.widget.Button",
                        text="Subscription & Plan",
                        clickable=True,
                        bounds=UiBounds(left=540, top=340, right=1000, bottom=430),
                    ),
                    UiNode(
                        node_id="acc_tab_vpnkey",
                        class_name="android.widget.Button",
                        text="VPN Key & Available Servers",
                        clickable=True,
                        bounds=UiBounds(left=80, top=450, right=520, bottom=540),
                    ),
                    UiNode(
                        node_id="acc_tab_security",
                        class_name="android.widget.Button",
                        text="Security",
                        clickable=True,
                        bounds=UiBounds(left=540, top=450, right=1000, bottom=540),
                    ),
                    UiNode(
                        node_id="acc_logout",
                        class_name="android.widget.Button",
                        text="Sign Out",
                        clickable=True,
                        bounds=UiBounds(left=700, top=220, right=1000, bottom=300),
                    ),
                ]
            )

        h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name=cur_url,
            nodes=nodes,
        )
        self.latest_hierarchy = h
        return h

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        x, y = pt.x, pt.y
        if self.page == "landing":
            if not self.redesign_v2 and 900 <= x <= 1045 and 120 <= y <= 230:
                self.burger_tap_count += 1
                self.drawer_open = not self.drawer_open
            elif self.redesign_v2 and 50 <= x <= 250 and 120 <= y <= 230:
                self.burger_tap_count += 1
                self.drawer_open = not self.drawer_open
            elif self.drawer_open and 70 <= x <= 990 and 370 <= y <= 490:
                self.page = "login"
                self.drawer_open = False
            elif self.drawer_open and 70 <= x <= 990 and 500 <= y <= 620:
                self.page = "register"
                self.drawer_open = False
        elif self.page == "register":
            if 530 <= y <= 640:
                self.focused_field = "display_name"
            elif 710 <= y <= 820:
                self.focused_field = "email"
            elif 890 <= y <= 1000:
                self.focused_field = "password"
            elif 1070 <= y <= 1180:
                self.focused_field = "password_confirm"
            elif 1215 <= y <= 1295:
                self.terms_checked = not self.terms_checked
            elif 1335 <= y <= 1465:
                if (
                    self.email_val
                    and self.password_val
                    and self.password_confirm_val == self.password_val
                    and self.terms_checked
                ):
                    self.page = "account"
        return _ok_ack()

    async def send_type_sequence(
        self,
        sequence: TypeSequenceCommandPayload,
    ) -> AckResponsePayload:
        typed = "".join(k.char for k in sequence.keystrokes)
        if self.focused_field == "display_name":
            self.display_name_val = typed
        elif self.focused_field == "email":
            self.email_val = typed
        elif self.focused_field == "password":
            self.password_val = typed
        elif self.focused_field == "password_confirm":
            self.password_confirm_val = typed
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self.reset_form_and_nav()
        return _ok_ack()

    async def close(self) -> None:
        return None


class _AdaptiveLlmMapClient:
    """Mock LLM returning causal presets matching either v1 (`☰`) or v2 (`Portal`) layout."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        parsed = json.loads(user_prompt)
        self.calls.append(parsed)
        vis_flat = " ".join(str(x) for x in parsed.get("visible_elements", []))
        if "nordel-v2-portal-trigger" in vis_flat or "Portal" in vis_flat:
            return {
                "decision": "inject_presets",
                "reason_ru": "Обнаружен редизайн v2: раскрываем кнопку Portal -> Join Nordel.",
                "injected_presets": [
                    {
                        "preset_id": "v2_open_portal_drawer",
                        "kind": "find_and_tap",
                        "intent": "open_burger_menu",
                        "title_ru": "Раскрыть меню Portal (v2)",
                        "service_domain": "nordelvpn.com",
                        "unlocks_capabilities": ["nav_drawer_open"],
                        "params": {
                            "resource_id": "nordel-v2-portal-trigger",
                            "target_text": "Portal",
                            "timeout_ms": 4000,
                        },
                    },
                    {
                        "preset_id": "v2_tap_join_nordel",
                        "kind": "find_and_tap",
                        "intent": "open_register_form",
                        "title_ru": "Нажать Join Nordel (v2)",
                        "service_domain": "nordelvpn.com",
                        "requires_capability": "nav_drawer_open",
                        "unlocks_capabilities": ["register_form_open"],
                        "params": {"target_text": "Join Nordel", "timeout_ms": 4000},
                    },
                ],
            }

        return {
            "decision": "inject_presets",
            "reason_ru": "1-й прогон: раскрываем бургер-меню ☰ -> Create account.",
            "injected_presets": [
                {
                    "preset_id": "v1_open_burger",
                    "kind": "open_navigation_drawer",
                    "intent": "open_burger_menu",
                    "title_ru": "Открыть бургер-меню ☰",
                    "service_domain": "nordelvpn.com",
                    "unlocks_capabilities": ["nav_drawer_open"],
                    "params": {"timeout_ms": 4000},
                },
                {
                    "preset_id": "v1_tap_create_account",
                    "kind": "find_and_tap",
                    "intent": "open_register_form",
                    "title_ru": "Нажать Create account",
                    "service_domain": "nordelvpn.com",
                    "requires_capability": "nav_drawer_open",
                    "unlocks_capabilities": ["register_form_open"],
                    "params": {"target_text": "Create account", "timeout_ms": 4000},
                },
            ],
        }


NAIVE_NORDEL_REGISTER_YAML = """
schema_version: "1.5"
id: "track20_nordel_register"
name: "Регистрация NordelVPN (2-фазная Карта и Дерево Действий)"
variables:
  site_url: "https://nordelvpn.com"
  dname: "Maria Volkova"
  email: "maria.nordel@proton.me"
  pwd: "NordelTree!2026"
steps:
  - id: "b1__open_site"
    block_id: "b1"
    service_domain: "nordelvpn.com"
    action: "launch_app"
    package: "com.android.chrome"
    screen_hint: "{{site_url}}"
  - id: "b1__type_reg_display_name"
    block_id: "b1"
    service_domain: "nordelvpn.com"
    action: "human_type"
    optional: true
    timeout_ms: 600
    selector:
      resource_id: "display_name"
    text: "{{dname}}"
  - id: "b1__type_reg_email"
    block_id: "b1"
    service_domain: "nordelvpn.com"
    action: "human_type"
    optional: true
    timeout_ms: 600
    selector:
      resource_id: "email"
    text: "{{email}}"
  - id: "b1__type_reg_password"
    block_id: "b1"
    service_domain: "nordelvpn.com"
    action: "human_type"
    optional: true
    timeout_ms: 600
    selector:
      resource_id: "password"
    text: "{{pwd}}"
  - id: "b1__type_reg_password_confirm"
    block_id: "b1"
    service_domain: "nordelvpn.com"
    action: "human_type"
    optional: true
    timeout_ms: 600
    selector:
      resource_id: "password_confirm"
    text: "{{pwd}}"
  - id: "b1__tap_reg_consent"
    block_id: "b1"
    service_domain: "nordelvpn.com"
    action: "human_tap"
    optional: true
    timeout_ms: 600
    selector:
      resource_id: "terms"
  - id: "b1__tap_reg_submit"
    block_id: "b1"
    service_domain: "nordelvpn.com"
    action: "human_tap"
    timeout_ms: 3000
    selector:
      text_contains: "Create Account"
  - id: "b1__verify_account"
    block_id: "b1"
    service_domain: "nordelvpn.com"
    action: "assert_element"
    timeout_ms: 3000
    selector:
      text_contains: "Account Dashboard"
"""


@pytest.mark.asyncio
async def test_first_recon_run_builds_snapshots_and_causal_action_tree_then_second_run_is_fast(
    pg_test_schema: tuple[str, str],
) -> None:
    dsn, schema = pg_test_schema
    preset_vault = ActionPresetVault(dsn=dsn, schema=schema)
    map_store = ServiceMapStore(dsn=dsn, schema=schema)
    recorder = ContinuousSnapshotRecorder(map_store=map_store)
    try:
        mock_llm = _AdaptiveLlmMapClient()
        mod_ctrl = RuntimeModuleController(
            ai_configured=True,
            ai_model="grok-4.7",
            graph_fsm_enabled=True,
            ai_branching_enabled=True,
            ai_healing_enabled=True,
        )
        advisor = AiSupervisorAdvisor(client=mock_llm, module_controller=mod_ctrl)
        rebuilder = DynamicScenarioRebuilder(
            advisor=advisor,
            preset_vault=preset_vault,
            service_map_store=map_store,
        )
        precheck_guard = LiveStepPreCheckGuard(rebuilder=rebuilder)

        driver = _NordelActionTreeDriver("pixel10a-map-1")
        registry = DeviceRegistry()
        registry.register(driver)
        scen = parse_scenario_text(NAIVE_NORDEL_REGISTER_YAML)

        rm = RunManager(
            registry=registry,
            incident_advisor=advisor,
            module_controller=mod_ctrl,
            preset_vault=preset_vault,
            precheck_guard=precheck_guard,
            service_map_store=map_store,
            snapshot_recorder=recorder,
            delay_scale=0.0,
        )

        # --- PHASE 1: 1st Run (`recon_first_run`) studies snapshots & builds Action Tree ---
        run1 = await rm.start_run("pixel10a-map-1", scen, delay_scale=0.0)
        done1 = await rm.wait_for_run(run1.run_id, timeout_sec=15.0)

        assert done1.status == "completed", f"Recon run failed: {done1.error_message}"
        assert done1.execution_strategy == "recon_first_run"
        assert done1.recorded_snapshots_count >= 4
        assert driver.page == "account"
        assert len(mock_llm.calls) == 1

        # Verify PostgreSQL snapshots & Causal Service Action Tree (`Дерево Действий`)
        domain_map = map_store.get_domain_map("nordelvpn.com")
        assert domain_map is not None
        assert domain_map.execution_mode_ready == "fast_mapped_run"
        roles_seen = {s.screen_role for s in domain_map.snapshots}
        assert {"landing", "nav_drawer", "register_form", "account_dashboard"}.issubset(roles_seen)
        assert all(bool(s.frame_digest) for s in domain_map.snapshots)

        # Causal lock check: on closed `landing`, `open_register_form` is LOCKED behind burger menu!
        driver.reset_form_and_nav()
        landing_h = await driver.request_hierarchy()
        assert (
            map_store.is_action_unlocked_on_screen(
                "nordelvpn.com",
                action_intent="open_register_form",
                hierarchy=landing_h,
            )
            is False
        )
        assert (
            map_store.is_action_unlocked_on_screen(
                "nordelvpn.com",
                action_intent="open_burger_menu",
                hierarchy=landing_h,
            )
            is True
        )

        # Resolving causal path to `open_register_form` prepends parent `open_burger_menu`!
        causal_chain = map_store.resolve_causal_prerequisite_chain(
            "nordelvpn.com",
            target_intent="open_register_form",
            current_hierarchy=landing_h,
        )
        assert [p.intent for p in causal_chain] == ["open_burger_menu", "open_register_form"]

        # Account Dashboard node in Action Tree exposes unlocked account buttons!
        acc_snaps = [s for s in domain_map.snapshots if s.screen_role == "account_dashboard"]
        assert acc_snaps
        acc_labels = {a.label for a in acc_snaps[0].available_actions}
        assert "Overview & Profile" in acc_labels
        assert "Subscription & Plan" in acc_labels
        assert "Sign Out" in acc_labels
        assert len(domain_map.action_tree.roots) >= 1

        # --- PHASE 2: 2nd Run (`fast_mapped_run`) traverses PostgreSQL map with ZERO LLM calls ---
        driver.reset_form_and_nav()
        llm_calls_before_run2 = len(mock_llm.calls)

        run2 = await rm.start_run("pixel10a-map-1", scen, delay_scale=0.0)
        done2 = await rm.wait_for_run(run2.run_id, timeout_sec=15.0)

        assert done2.status == "completed", f"Fast mapped run failed: {done2.error_message}"
        assert done2.execution_strategy == "fast_mapped_run"
        assert driver.page == "account"
        assert driver.burger_tap_count == 1
        assert len(mock_llm.calls) == llm_calls_before_run2, (
            "2nd run must use PostgreSQL Service Action Map without extra exploratory LLM calls!"
        )
    finally:
        map_store.close()
        preset_vault.close()


@pytest.mark.asyncio
async def test_service_map_detects_layout_drift_relearns_changed_node_and_serves_rest_api(
    pg_test_schema: tuple[str, str],
) -> None:
    dsn, schema = pg_test_schema
    preset_vault = ActionPresetVault(dsn=dsn, schema=schema)
    map_store = ServiceMapStore(dsn=dsn, schema=schema)
    recorder = ContinuousSnapshotRecorder(map_store=map_store)
    try:
        mock_llm = _AdaptiveLlmMapClient()
        mod_ctrl = RuntimeModuleController(
            ai_configured=True,
            ai_model="grok-4.7",
            graph_fsm_enabled=True,
            ai_branching_enabled=True,
            ai_healing_enabled=True,
        )
        advisor = AiSupervisorAdvisor(client=mock_llm, module_controller=mod_ctrl)
        rebuilder = DynamicScenarioRebuilder(
            advisor=advisor,
            preset_vault=preset_vault,
            service_map_store=map_store,
        )
        precheck_guard = LiveStepPreCheckGuard(rebuilder=rebuilder)
        driver = _NordelActionTreeDriver("pixel10a-drift", redesign_v2=False)
        registry = DeviceRegistry()
        registry.register(driver)
        scen = parse_scenario_text(NAIVE_NORDEL_REGISTER_YAML)

        rm = RunManager(
            registry=registry,
            incident_advisor=advisor,
            module_controller=mod_ctrl,
            preset_vault=preset_vault,
            precheck_guard=precheck_guard,
            service_map_store=map_store,
            snapshot_recorder=recorder,
            delay_scale=0.0,
        )

        # 1) Initial v1 recon run
        st1 = await rm.start_run("pixel10a-drift", scen, delay_scale=0.0)
        done1 = await rm.wait_for_run(st1.run_id, timeout_sec=15.0)
        assert done1.status == "completed"
        assert len(mock_llm.calls) == 1

        # 2) Site deploys Redesign v2 (`Portal` -> `Join Nordel` instead of `☰`)
        driver.redesign_v2 = True
        driver.reset_form_and_nav()

        st_drift = await rm.start_run("pixel10a-drift", scen, delay_scale=0.0)
        done_drift = await rm.wait_for_run(st_drift.run_id, timeout_sec=15.0)
        assert done_drift.status == "completed", f"Drift run failed: {done_drift.error_message}"
        assert done_drift.execution_strategy == "fast_mapped_run"
        assert done_drift.map_drift_recoveries >= 1
        assert driver.page == "account"
        assert len(mock_llm.calls) == 2

        # 3) Next run on Redesign v2 uses newly updated PostgreSQL Action Tree with 0 LLM calls!
        driver.reset_form_and_nav()
        st_v2_fast = await rm.start_run("pixel10a-drift", scen, delay_scale=0.0)
        done_v2_fast = await rm.wait_for_run(st_v2_fast.run_id, timeout_sec=15.0)
        assert done_v2_fast.status == "completed"
        assert done_v2_fast.execution_strategy == "fast_mapped_run"
        assert len(mock_llm.calls) == 2

        # 4) Verify REST endpoints `/api/service-maps` and `/api/service-maps/nordelvpn.com`
        app = create_app(
            settings=CoreSettings(database_url=""),
            preset_vault=preset_vault,
            service_map_store=map_store,
            registry=registry,
            run_manager=rm,
        )
        with TestClient(app) as client:
            resp_list = client.get("/api/service-maps")
            assert resp_list.status_code == 200
            summaries = resp_list.json()
            assert any(item["service_domain"] == "nordelvpn.com" for item in summaries)

            resp_detail = client.get("/api/service-maps/nordelvpn.com")
            assert resp_detail.status_code == 200
            detail = resp_detail.json()
            assert detail["service_domain"] == "nordelvpn.com"
            assert detail["execution_mode_ready"] == "fast_mapped_run"
            assert len(detail["snapshots"]) >= 4
            assert len(detail["edges"]) >= 2
            assert len(detail["action_tree"]["roots"]) >= 1
    finally:
        map_store.close()
        preset_vault.close()
