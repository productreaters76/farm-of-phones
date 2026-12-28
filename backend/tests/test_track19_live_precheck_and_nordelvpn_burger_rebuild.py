"""Track 19 TDD Suite: Step-by-Step Live Screen Pre-Check (`LiveStepPreCheckGuard`),
Causal Prerequisite Enforcement (No Silent `optional` Skipping When Form Is Not Open),
Label/Placeholder Semantic Input Matching, and On-The-Fly `DynamicScenarioRebuilder`
Verified Against Exact Mobile `nordelvpn.com` DOM (`data-page-boot` + `☰` Burger Menu).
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

from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.config import load_dotenv_into_environ
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import ActionPresetVault, AtomicActionPreset
from phonefarm.domain.entity_vault import EntityVaultDB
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
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    PipelineBlock,
    compile_block_pipeline,
)
from phonefarm.engine.precheck import (
    DynamicScenarioRebuilder,
    LiveStepPreCheckGuard,
)
from phonefarm.engine.runner import RunManager

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    schema_name = f"test_pf19_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id=str(uuid.uuid4()), status="ok", duration_ms=5)


class _NordelMobileDomDriver(DeviceDriver):
    """Exact mobile DOM replica of `https://nordelvpn.com` (`412x915` CSS / `1080x2424` px):
    - First hierarchy poll after launch shows `data-page-boot` splash spinner (`boot_polls_left`).
    - Mobile landing header ONLY shows logo + closed
      `<button aria-label="Open navigation">☰</button>`;
      `Sign in` and `Create account` are hidden until `☰` is tapped!
    - Tapping `☰` toggles `drawer_open` (so tapping `☰` twice would close it again!).
    - `/create-account.html` has `Continue with Google`, `Continue with Apple`, ID-less
      `Display Name` (`placeholder="Alex"`), ID-less `Email` (`placeholder="you@example.com"`),
      `id="password"` + `Show` button, `id="password-confirmation"` + `Show` button,
      ID-less `CheckBox` + adjacent `I agree to the Terms of Use`, and `Create Account ↗`.
    - `/login.html` has ID-less `Email` (`placeholder="you@example.com"`), `id="password"` + `Show`,
      `Sign In ↗`, and `Continue with Google`.
    """

    def __init__(self, device_id: str = "nordel-pixel10a", *, boot_polls: int = 1) -> None:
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
        self._initial_boot_polls = boot_polls
        self.boot_polls_left = boot_polls
        self.page: str = "landing"
        self.drawer_open: bool = False
        self.focused_field: str = ""
        self.display_name_val: str = ""
        self.email_val: str = ""
        self.password_val: str = ""
        self.password_confirm_val: str = ""
        self.terms_checked: bool = False
        self.oauth_clicked: bool = False
        self.show_pwd_clicked: bool = False
        self.burger_tap_count: int = 0

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.boot_polls_left = self._initial_boot_polls
        self.drawer_open = False
        if "login.html" in screen_hint:
            self.page = "login"
        elif "create-account.html" in screen_hint:
            self.page = "register"
        else:
            self.page = "landing"
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        url_by_page = {
            "landing": "https://nordelvpn.com/",
            "register": "https://nordelvpn.com/create-account.html",
            "login": "https://nordelvpn.com/login.html",
            "account": "https://nordelvpn.com/account.html",
        }
        cur_url = url_by_page[self.page]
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

        if self.boot_polls_left > 0:
            self.boot_polls_left -= 1
            nodes.extend(
                [
                    UiNode(
                        node_id="boot_screen",
                        class_name="android.widget.ProgressBar",
                        resource_id="data-page-boot-screen",
                        content_desc="Loading Nordel",
                        bounds=UiBounds(left=480, top=1150, right=600, bottom=1270),
                    ),
                    UiNode(
                        node_id="boot_brand",
                        class_name="android.widget.TextView",
                        text="nordel",
                        bounds=UiBounds(left=420, top=1040, right=660, bottom=1120),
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

        if self.page == "landing":
            nodes.extend(
                [
                    UiNode(
                        node_id="hdr_logo",
                        class_name="android.widget.TextView",
                        text="nordel",
                        content_desc="Nordel home",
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
                    UiNode(
                        node_id="hero_h1",
                        class_name="android.widget.TextView",
                        text="Your freedom starts here.",
                        bounds=UiBounds(left=60, top=640, right=1020, bottom=860),
                    ),
                ]
            )
            if self.drawer_open:
                nodes.extend(
                    [
                        UiNode(
                            node_id="nav_why",
                            class_name="android.widget.TextView",
                            text="Why Nordel",
                            clickable=True,
                            bounds=UiBounds(left=80, top=260, right=980, bottom=340),
                        ),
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
                            text="Create account",
                            clickable=True,
                            bounds=UiBounds(left=80, top=510, right=980, bottom=610),
                        ),
                    ]
                )

        elif self.page == "register":
            nodes.extend(
                [
                    UiNode(
                        node_id="oauth_google",
                        class_name="android.widget.Button",
                        text="Continue with Google",
                        clickable=True,
                        bounds=UiBounds(left=80, top=240, right=1000, bottom=330),
                    ),
                    UiNode(
                        node_id="oauth_apple",
                        class_name="android.widget.Button",
                        text="Continue with Apple",
                        clickable=True,
                        bounds=UiBounds(left=80, top=350, right=1000, bottom=440),
                    ),
                    UiNode(
                        node_id="lbl_name",
                        class_name="android.widget.TextView",
                        text="Display Name",
                        bounds=UiBounds(left=80, top=480, right=500, bottom=530),
                    ),
                    # Real nordelvpn.com: NO resource_id on display_name!
                    UiNode(
                        node_id="inp_name",
                        class_name="android.widget.EditText",
                        resource_id="",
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
                    # Real nordelvpn.com: NO resource_id on email!
                    UiNode(
                        node_id="inp_email",
                        class_name="android.widget.EditText",
                        resource_id="",
                        text=self.email_val or "you@example.com",
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=715, right=1000, bottom=815),
                    ),
                    UiNode(
                        node_id="lbl_pwd",
                        class_name="android.widget.TextView",
                        text="Password (min 8 characters)",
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
                        node_id="btn_show_pwd1",
                        class_name="android.widget.Button",
                        text="Show",
                        content_desc="Show",
                        clickable=True,
                        bounds=UiBounds(left=870, top=895, right=1000, bottom=995),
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
                        node_id="btn_show_pwd2",
                        class_name="android.widget.Button",
                        text="Show",
                        content_desc="Show",
                        clickable=True,
                        bounds=UiBounds(left=870, top=1075, right=1000, bottom=1175),
                    ),
                    # Real nordelvpn.com: CheckBox without resource_id or text, label is sibling!
                    UiNode(
                        node_id="cb_terms",
                        class_name="android.widget.CheckBox",
                        resource_id="",
                        text="",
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

        elif self.page == "login":
            nodes.extend(
                [
                    UiNode(
                        node_id="lbl_login_email",
                        class_name="android.widget.TextView",
                        text="Email",
                        bounds=UiBounds(left=80, top=360, right=400, bottom=410),
                    ),
                    UiNode(
                        node_id="inp_login_email",
                        class_name="android.widget.EditText",
                        resource_id="",
                        text=self.email_val or "you@example.com",
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=415, right=1000, bottom=515),
                    ),
                    UiNode(
                        node_id="lbl_login_pwd",
                        class_name="android.widget.TextView",
                        text="Password",
                        bounds=UiBounds(left=80, top=550, right=400, bottom=600),
                    ),
                    UiNode(
                        node_id="inp_login_pwd",
                        class_name="android.widget.EditText",
                        resource_id="password",
                        text="•" * len(self.password_val),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=605, right=860, bottom=705),
                    ),
                    UiNode(
                        node_id="btn_login_show",
                        class_name="android.widget.Button",
                        text="Show",
                        content_desc="Show",
                        clickable=True,
                        bounds=UiBounds(left=870, top=605, right=1000, bottom=705),
                    ),
                    UiNode(
                        node_id="btn_login_submit",
                        class_name="android.widget.Button",
                        text="Sign In ↗",
                        clickable=True,
                        bounds=UiBounds(left=80, top=760, right=1000, bottom=880),
                    ),
                    UiNode(
                        node_id="oauth_login_google",
                        class_name="android.widget.Button",
                        text="Continue with Google",
                        clickable=True,
                        bounds=UiBounds(left=80, top=940, right=1000, bottom=1040),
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
                        bounds=UiBounds(left=80, top=220, right=980, bottom=310),
                    ),
                    UiNode(
                        node_id="acc_logout",
                        class_name="android.widget.Button",
                        text="Sign Out",
                        clickable=True,
                        bounds=UiBounds(left=700, top=220, right=1000, bottom=310),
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
            if 900 <= x <= 1045 and 120 <= y <= 230:
                self.burger_tap_count += 1
                self.drawer_open = not self.drawer_open
            elif self.drawer_open and 70 <= x <= 990 and 370 <= y <= 490:
                self.page = "login"
                self.drawer_open = False
            elif self.drawer_open and 70 <= x <= 990 and 500 <= y <= 620:
                self.page = "register"
                self.drawer_open = False
        elif self.page == "register":
            if 230 <= y <= 445:
                self.oauth_clicked = True
            elif 530 <= y <= 640:
                self.focused_field = "display_name"
            elif 710 <= y <= 820:
                self.focused_field = "email"
            elif 890 <= y <= 1000 and x <= 865:
                self.focused_field = "password"
            elif 890 <= y <= 1180 and x >= 868:
                self.show_pwd_clicked = True
            elif 1070 <= y <= 1180 and x <= 865:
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
        elif self.page == "login":
            if 410 <= y <= 520:
                self.focused_field = "email"
            elif 600 <= y <= 710 and x <= 865:
                self.focused_field = "password"
            elif 600 <= y <= 710 and x >= 868:
                self.show_pwd_clicked = True
            elif 755 <= y <= 885:
                if self.email_val and self.password_val:
                    self.page = "account"
            elif 935 <= y <= 1045:
                self.oauth_clicked = True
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
        self.page = "landing"
        self.drawer_open = False
        return _ok_ack()

    async def close(self) -> None:
        return None


class _MockLlmRebuildClient:
    """Mock LLM structured client returning reconfigured atomic JSON presets for burger menu."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        self.calls.append({"system": system_prompt, "user": json.loads(user_prompt)})
        return {
            "decision": "inject_presets",
            "reason_ru": (
                "Форма регистрации скрыта на лендинге nordelvpn.com за закрытым бургер-меню ☰ — "
                "сначала открываем навигацию, затем нажимаем Create account."
            ),
            "injected_presets": [
                {
                    "preset_id": "llm_open_nordel_burger",
                    "kind": "open_navigation_drawer",
                    "intent": "open_burger_menu",
                    "title_ru": "LLM-пересборка: Открыть бургер-меню ☰",
                    "service_domain": "nordelvpn.com",
                    "unlocks_capabilities": ["nav_drawer_open"],
                    "params": {"timeout_ms": 4000},
                },
                {
                    "preset_id": "llm_tap_nordel_create_account",
                    "kind": "find_and_tap",
                    "intent": "open_register_form",
                    "title_ru": "LLM-пересборка: Нажать Create account в меню",
                    "service_domain": "nordelvpn.com",
                    "requires_capability": "nav_drawer_open",
                    "unlocks_capabilities": ["register_form_open"],
                    "params": {"target_text": "Create account", "timeout_ms": 4000},
                },
            ],
        }


@pytest.mark.asyncio
async def test_naive_linear_optional_scenario_rebuilds_on_the_fly_via_llm_and_burger_menu(
    pg_test_schema: tuple[str, str],
) -> None:
    """Even if a naive scenario opens `nordelvpn.com` and immediately attempts `optional: true`
    form fields without a burger-menu step, `LiveStepPreCheckGuard` + `DynamicScenarioRebuilder`:
    1. Waits out `data-page-boot` splash screen;
    2. Refuses to silently skip `optional` fields on the landing page;
    3. Rebuilds the scenario on the fly with
       `[open_navigation_drawer -> find_and_tap(Create account)]`;
    4. Matches ID-less `Display Name`, `Email`, `password-confirmation`,
       and `accept_terms` CheckBox;
    5. Reaches `Account Dashboard` and saves the rebuilt JSON presets in PostgreSQL!
    """
    dsn, schema = pg_test_schema
    preset_vault = ActionPresetVault(dsn=dsn, schema=schema)
    try:
        mock_llm = _MockLlmRebuildClient()
        mod_ctrl = RuntimeModuleController(
            ai_configured=True,
            ai_model="grok-4.7",
            graph_fsm_enabled=True,
            ai_branching_enabled=True,
            ai_healing_enabled=True,
        )
        advisor = AiSupervisorAdvisor(client=mock_llm, module_controller=mod_ctrl)
        rebuilder = DynamicScenarioRebuilder(advisor=advisor, preset_vault=preset_vault)
        precheck_guard = LiveStepPreCheckGuard(rebuilder=rebuilder)

        # Naive linear scenario that completely forgot the burger menu and used generic IDs!
        naive_yaml = """
schema_version: "1.5"
id: "naive_nordel_register"
name: "Наивная линейная регистрация NordelVPN"
variables:
  site_url: "https://nordelvpn.com"
  dname: "Alexey Smirnov"
  email: "alexey.nordel@proton.me"
  pwd: "NordelStrong!2026"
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
        scen = parse_scenario_text(naive_yaml)
        driver = _NordelMobileDomDriver("pixel10a-nordel-1", boot_polls=2)
        registry = DeviceRegistry()
        registry.register(driver)

        rm = RunManager(
            registry=registry,
            incident_advisor=advisor,
            module_controller=mod_ctrl,
            preset_vault=preset_vault,
            precheck_guard=precheck_guard,
            delay_scale=0.0,
        )
        run_state = await rm.start_run("pixel10a-nordel-1", scen, delay_scale=0.0)
        done = await rm.wait_for_run(run_state.run_id, timeout_sec=15.0)

        assert done.status == "completed", f"Run failed: {done.error_message} | logs={done.logs}"
        assert driver.page == "account"
        assert driver.burger_tap_count == 1
        assert driver.display_name_val == "Alexey Smirnov"
        assert driver.email_val == "alexey.nordel@proton.me"
        assert driver.password_val == "NordelStrong!2026"
        assert driver.password_confirm_val == "NordelStrong!2026"
        assert driver.terms_checked is True
        assert driver.oauth_clicked is False
        assert driver.show_pwd_clicked is False
        assert len(mock_llm.calls) >= 1
        assert len(done.dynamic_rebuilds) >= 1

        # Rebuilt burger-menu presets were automatically persisted to PostgreSQL!
        saved_presets = preset_vault.list_presets(domain="nordelvpn.com", verified_only=True)
        assert any(p.kind == "open_navigation_drawer" for p in saved_presets)
    finally:
        preset_vault.close()


@pytest.mark.asyncio
async def test_universal_web_auth_and_precheck_skip_already_open_drawer_on_nordelvpn(
    pg_test_schema: tuple[str, str],
) -> None:
    """`universal_web_auth` (`universal_register` & `universal_login`) navigates mobile
    `nordelvpn.com` cleanly via burger menu `☰`, and `LiveStepPreCheckGuard` skips
    `open_navigation_drawer` if the drawer is already open (never toggling it shut!).
    """
    dsn, schema = pg_test_schema
    entity_vault = EntityVaultDB(dsn=dsn, schema=schema)
    preset_vault = ActionPresetVault(dsn=dsn, schema=schema)
    try:
        # 1) Compile `universal_web_auth` (`universal_login`) for `https://nordelvpn.com`
        entity_vault.upsert_credentials(
            device_id="*",
            service_domain="nordelvpn.com",
            login="alexey.login@nordel.test",
            password="LoginPass!2026",
            extra_fields={"onboarding_status": "verified"},
        )
        compiled = compile_block_pipeline(
            BlockCompileRequest(
                id="nordel_universal_login_flow",
                name="NordelVPN Universal Login",
                blocks=[
                    PipelineBlock(
                        block_id="b1_login",
                        kind="service_action",
                        service_id="universal_web_auth",
                        action_id="universal_login",
                        session_policy="skip_if_active",
                        ai_enabled=False,
                        params={"site_url": "https://nordelvpn.com"},
                    )
                ],
            ),
            entity_vault=entity_vault,
        )

        driver = _NordelMobileDomDriver("pixel10a-nordel-login", boot_polls=1)
        registry = DeviceRegistry()
        registry.register(driver)
        guard = LiveStepPreCheckGuard(
            rebuilder=DynamicScenarioRebuilder(advisor=None, preset_vault=preset_vault)
        )
        rm = RunManager(
            registry=registry,
            entity_vault=entity_vault,
            preset_vault=preset_vault,
            precheck_guard=guard,
            delay_scale=0.0,
        )
        st = await rm.start_run("pixel10a-nordel-login", compiled.scenario, delay_scale=0.0)
        done = await rm.wait_for_run(st.run_id, timeout_sec=15.0)
        assert done.status == "completed", f"Login failed: {done.error_message}"
        assert driver.page == "account"
        assert driver.email_val == "alexey.login@nordel.test"
        assert driver.password_val == "LoginPass!2026"
        assert driver.oauth_clicked is False
        assert driver.show_pwd_clicked is False

        # 2) Pre-check "is step needed?": if drawer is ALREADY open, `open_navigation_drawer`
        # must be skipped rather than tapping `☰` again and closing it!
        driver2 = _NordelMobileDomDriver("pixel10a-already-open", boot_polls=0)
        driver2.drawer_open = True
        registry.register(driver2)
        already_open_scen = parse_scenario_text(
            json.dumps(
                {
                    "schema_version": "1.5",
                    "id": "nordel_drawer_already_open",
                    "name": "Drawer Already Open Check",
                    "presets": [
                        AtomicActionPreset(
                            preset_id="open_burger",
                            kind="open_navigation_drawer",
                            intent="open_burger_menu",
                            title_ru="Открыть бургер-меню ☰",
                            service_domain="nordelvpn.com",
                        ).model_dump(mode="json"),
                        AtomicActionPreset(
                            preset_id="tap_signin",
                            kind="find_and_tap",
                            intent="open_login_form",
                            title_ru="Нажать Sign in",
                            service_domain="nordelvpn.com",
                            params={"target_text": "Sign in"},
                        ).model_dump(mode="json"),
                    ],
                },
                ensure_ascii=False,
            )
        )
        st2 = await rm.start_run(
            "pixel10a-already-open",
            already_open_scen,
            delay_scale=0.0,
        )
        done2 = await rm.wait_for_run(st2.run_id, timeout_sec=10.0)
        assert done2.status == "completed"
        assert driver2.burger_tap_count == 0
        assert driver2.page == "login"
    finally:
        preset_vault.close()
        entity_vault.close()
