"""TDD tests for Track 07.C:
1. Domain Guard in Closed-Loop Control (САР): foreign domain & gclid=/doubleclick detection
   in Chrome `id=url_bar`, immediate `back` (or fallback to `login_url`) and step retry.
2. Post-Fitts' Law coordinate re-verification in `_perform_motorized_tap` (`CLS` protection).
3. AI Supervisor prompt hint & `navigate_back_and_retry` when `url_bar` leaves `service_domain`.
"""

from __future__ import annotations

import json
from typing import Any

from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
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
from phonefarm.domain.scenario import parse_scenario_text
from phonefarm.engine.incidents import (
    IncidentStore,
    extract_browser_url_bar,
    inspect_domain_hijack,
)
from phonefarm.engine.runner import RunManager


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-t07c", status="ok", duration_ms=2)


def _url_bar_node(url_text: str) -> UiNode:
    return UiNode(
        node_id="chrome_omnibox",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text=url_text,
        clickable=True,
        editable=True,
        bounds=UiBounds(left=140, top=108, right=920, bottom=204),
    )


class _DomainGuardMockDriver(DeviceDriver):
    """Controllable mock Chrome Android driver supporting CLS shifts and ad-click hijacks."""

    def __init__(self, device_id: str = "67031JEA321773") -> None:
        hello = DeviceHelloPayload(
            model="Pixel 10a",
            android_version="17",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap", "ui_hierarchy"],
            root_provider="KernelSU-Next+SUSFS",
            battery_level=80,
            current_package="com.android.chrome",
        )
        super().__init__(device_id=device_id, driver_kind="physical", hello=hello)
        self.package_name = "com.android.chrome"
        self.activity_name = "org.chromium.chrome.browser.ChromeTabbedActivity"
        self.nodes: list[UiNode] = []
        self.hierarchy_calls = 0
        self.tapped_points: list[tuple[float, float]] = []
        self.typed_texts: list[str] = []
        self.pressed_keys: list[SystemKeyName] = []
        self.launched_urls: list[tuple[str, str]] = []
        self.on_request_hierarchy: Any = None
        self.on_tap: Any = None
        self.on_back: Any = None
        self.on_launch: Any = None
        self.on_type: Any = None

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.package_name = package
        self.launched_urls.append((package, screen_hint))
        if self.on_launch is not None:
            self.on_launch(package, screen_hint)
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        self.hierarchy_calls += 1
        if self.on_request_hierarchy is not None:
            self.on_request_hierarchy(self.hierarchy_calls)
        snap = ScreenHierarchyPayload(
            package_name=self.package_name,
            activity_name=self.activity_name,
            nodes=list(self.nodes),
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        self.tapped_points.append((pt.x, pt.y))
        if self.on_tap is not None:
            self.on_tap(pt.x, pt.y, touch_path)
        return _ok_ack()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        if self.on_type is not None:
            self.on_type(text)
        return _ok_ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        self.pressed_keys.append(key)
        if key == "back" and self.on_back is not None:
            self.on_back()
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self.nodes.clear()
        return _ok_ack()

    async def close(self) -> None:
        return None


class _RecordingAiClient:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "has_frame": pfvf_frame is not None,
            }
        )
        if not self._responses:
            return {"action": "escalate_human", "reason": "No scripted responses"}
        return self._responses.pop(0)


def test_extract_url_bar_and_inspect_domain_hijack_detectors() -> None:
    """1. URL bar parser cleans Android Chrome omnibox bidi marks & detects ad/foreign hijacks."""
    bidi_chrome_h = ScreenHierarchyPayload(
        package_name="com.android.chrome",
        activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
        nodes=[
            _url_bar_node(
                "\u200ehttps://datewhirl.com/land/sp/99ccc677/?partner=adw_datewhirl_ua"
                "&campaignid=24667564741&gclid=EAIaIQobChMI\u200e"
            )
        ],
    )
    extracted = extract_browser_url_bar(bidi_chrome_h)
    assert extracted.startswith("https://datewhirl.com/land/sp/99ccc677/")

    placeholder_h = ScreenHierarchyPayload(
        package_name="com.android.chrome",
        nodes=[_url_bar_node("Введите запрос или веб-адрес")],
    )
    assert extract_browser_url_bar(placeholder_h) == ""

    virtual_cdp_h = ScreenHierarchyPayload(
        package_name="com.android.chrome",
        activity_name="https://automationexercise.com/login",
        nodes=[],
    )
    assert extract_browser_url_bar(virtual_cdp_h) == "https://automationexercise.com/login"

    # Legitimate target & SSO URLs pass cleanly
    assert (
        inspect_domain_hijack("https://automationexercise.com/login", "automationexercise.com")
        is None
    )
    assert inspect_domain_hijack("automationexercise.com/account", "automationexercise.com") is None
    assert inspect_domain_hijack("https://accounts.google.com/v3/signin", "google.com") is None
    assert (
        inspect_domain_hijack("https://accounts.youtube.com/accounts/SetSID", "google.com") is None
    )
    assert inspect_domain_hijack("https://datewhirl.com/land", "") is None

    # Foreign domain + gclid= (real datewhirl.com case)
    v_datewhirl = inspect_domain_hijack(extracted, "automationexercise.com")
    assert v_datewhirl is not None
    assert v_datewhirl.actual_domain == "datewhirl.com"
    assert v_datewhirl.expected_domain == "automationexercise.com"
    assert v_datewhirl.ad_marker == "gclid="

    # Chrome Android unfocused omnibox hiding query string (foreign domain alone)
    v_foreign_short = inspect_domain_hijack("datewhirl.com", "automationexercise.com")
    assert v_foreign_short is not None
    assert v_foreign_short.actual_domain == "datewhirl.com"

    # DoubleClick redirector even when expected domain is google.com
    v_doubleclick = inspect_domain_hijack(
        "https://googleads.g.doubleclick.net/pagead/aclk?sa=L&ai=C123",
        "google.com",
    )
    assert v_doubleclick is not None
    assert "doubleclick" in (v_doubleclick.ad_marker or "")


async def test_perform_motorized_tap_rechecks_bounds_after_fitts_pause_cls_shift() -> None:
    """2. During `fitts_ms`, AdSense inserts an ad at the old button coords (820..920) and shifts
    `Login` down to (1480..1580). `_perform_motorized_tap` must re-read bounds before touching!
    """
    dev_reg = DeviceRegistry()
    driver = _DomainGuardMockDriver()

    # Initial snapshot before Fitts' pause: Login button is at y=820..920
    driver.nodes = [
        _url_bar_node("https://automationexercise.com/login"),
        UiNode(
            node_id="login_btn",
            class_name="android.widget.Button",
            resource_id="login-button",
            text="Login",
            clickable=True,
            bounds=UiBounds(left=80, top=820, right=420, bottom=920),
        ),
    ]

    # When hierarchy is re-queried right after Fitts' pause (call #2), CLS has shifted Login down
    # and placed an AdSense banner at the stale y=820..920 coordinates!
    def _on_hierarchy(call_num: int) -> None:
        if call_num == 2:
            driver.nodes = [
                _url_bar_node("https://automationexercise.com/login"),
                UiNode(
                    node_id="adsense_banner",
                    class_name="android.view.View",
                    resource_id="aswift_1",
                    text="Datewhirl Ad",
                    clickable=True,
                    bounds=UiBounds(left=40, top=780, right=1040, bottom=960),
                ),
                UiNode(
                    node_id="login_btn",
                    class_name="android.widget.Button",
                    resource_id="login-button",
                    text="Login",
                    clickable=True,
                    bounds=UiBounds(left=80, top=1480, right=420, bottom=1580),
                ),
            ]

    def _on_tap(_x: float, y: float, _tp: TouchPathCommandPayload) -> None:
        if y < 1000:
            # Hit the stale coordinates -> ad banner hijack!
            driver.nodes = [
                _url_bar_node("https://datewhirl.com/land/sp/99ccc677/?gclid=EAIa123"),
                UiNode(
                    node_id="dw_lang",
                    class_name="android.widget.Button",
                    text="English",
                    clickable=True,
                    bounds=UiBounds(left=120, top=900, right=960, bottom=1020),
                ),
            ]
        elif 1480 <= y <= 1580:
            # Hit the refreshed CLS-adjusted Login button coordinates!
            driver.nodes = [
                _url_bar_node("https://automationexercise.com/"),
                UiNode(
                    node_id="logged_in_badge",
                    class_name="android.widget.TextView",
                    text="Logged in as KArtem PhoneFarm",
                    bounds=UiBounds(left=60, top=260, right=820, bottom=340),
                ),
            ]

    driver.on_request_hierarchy = _on_hierarchy
    driver.on_tap = _on_tap
    dev_reg.register(driver)

    mgr = RunManager(
        registry=dev_reg,
        module_controller=RuntimeModuleController(ai_configured=False, ai_healing_enabled=False),
    )
    scenario = parse_scenario_text(
        """
schema_version: "1.5"
id: "cls_shift_fitts_recheck"
name: "Сверка координат CLS после паузы Фиттса"
steps:
  - id: "b4__tap_submit"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "human_tap"
    selector:
      resource_id: "login-button"
  - id: "b4__verify_logged_in"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "assert_element"
    timeout_ms: 1000
    selector:
      text_contains: "Logged in as"
"""
    )

    run = await mgr.start_run(device_id=driver.device_id, scenario=scenario, delay_scale=0.0)
    done = await mgr.wait_for_run(run.run_id, timeout_sec=3.0)
    assert done.status == "completed", done.error_message
    assert len(driver.tapped_points) == 1
    assert 1480 <= driver.tapped_points[0][1] <= 1580
    assert any("CLS" in entry.message or "сдвин" in entry.message for entry in done.logs)


async def test_domain_guard_recovers_from_ad_hijack_via_back_and_retries_step() -> None:
    """3. Floating ad overlay hijacks first click to `datewhirl.com/?gclid=...`.
    Domain Guard immediately detects foreign/ad URL in `id=url_bar`, presses `back`,
    and retries `tap_submit` without wasting AI calls on the foreign landing page.
    """
    dev_reg = DeviceRegistry()
    driver = _DomainGuardMockDriver()

    def _login_form_nodes() -> list[UiNode]:
        return [
            _url_bar_node("https://automationexercise.com/login"),
            UiNode(
                node_id="login_btn",
                class_name="android.widget.Button",
                resource_id="login-button",
                text="Login",
                clickable=True,
                bounds=UiBounds(left=80, top=860, right=420, bottom=960),
            ),
        ]

    driver.nodes = _login_form_nodes()
    hijacked_once = False

    def _on_tap(_x: float, _y: float, _tp: TouchPathCommandPayload) -> None:
        nonlocal hijacked_once
        if not hijacked_once:
            hijacked_once = True
            driver.nodes = [
                _url_bar_node(
                    "https://datewhirl.com/land/sp/99ccc677/"
                    "?partner=adw_datewhirl_ua&campaignid=24667564741&gclid=EAIaIQobChMI"
                ),
                UiNode(
                    node_id="dw_en",
                    class_name="android.widget.Button",
                    text="English",
                    clickable=True,
                    bounds=UiBounds(left=120, top=900, right=960, bottom=1020),
                ),
            ]
        else:
            driver.nodes = [
                _url_bar_node("https://automationexercise.com/"),
                UiNode(
                    node_id="logout_link",
                    class_name="android.widget.TextView",
                    text="Logout",
                    clickable=True,
                    bounds=UiBounds(left=640, top=260, right=920, bottom=340),
                ),
            ]

    def _on_back() -> None:
        driver.nodes = _login_form_nodes()

    driver.on_tap = _on_tap
    driver.on_back = _on_back
    dev_reg.register(driver)

    ai_client = _RecordingAiClient([])
    ctrl = RuntimeModuleController(
        ai_configured=True,
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
    )
    advisor = AiSupervisorAdvisor(client=ai_client, module_controller=ctrl)
    mgr = RunManager(registry=dev_reg, incident_advisor=advisor, module_controller=ctrl)

    scenario = parse_scenario_text(
        """
schema_version: "1.5"
id: "domain_guard_back_recovery"
name: "Domain Guard: перехват datewhirl.com -> back -> повтор"
variables:
  b4__login_url: "https://automationexercise.com/login"
steps:
  - id: "b4__open_login"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "launch_app"
    package: "com.android.chrome"
    screen_hint: "{{b4__login_url}}"
  - id: "b4__tap_submit"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "human_tap"
    selector:
      resource_id: "login-button"
  - id: "b4__verify_logged_in"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "assert_element"
    timeout_ms: 1000
    selector:
      text_contains: "Logout"
"""
    )

    run = await mgr.start_run(device_id=driver.device_id, scenario=scenario, delay_scale=0.0)
    done = await mgr.wait_for_run(run.run_id, timeout_sec=3.0)
    assert done.status == "completed", done.error_message
    assert "back" in driver.pressed_keys
    assert len(driver.tapped_points) == 2
    assert len(ai_client.calls) == 0
    assert any("Domain Guard" in entry.message for entry in done.logs)


async def test_domain_guard_falls_back_to_login_url_when_back_stays_on_ad_domain() -> None:
    """4. When `press_key('back')` stays stuck on an intermediate ad redirect (`doubleclick.net`),
    Domain Guard automatically re-opens `login_url`, re-fills cleared inputs, and completes login.
    """
    dev_reg = DeviceRegistry()
    driver = _DomainGuardMockDriver()
    email_typed = ""
    hijacked_once = False

    def _render_login_page(*, prefilled_email: str = "") -> list[UiNode]:
        return [
            _url_bar_node("https://automationexercise.com/login"),
            UiNode(
                node_id="email_inp",
                class_name="android.widget.EditText",
                resource_id="login-email",
                text=prefilled_email,
                editable=True,
                clickable=True,
                bounds=UiBounds(left=80, top=520, right=980, bottom=620),
            ),
            UiNode(
                node_id="login_btn",
                class_name="android.widget.Button",
                resource_id="login-button",
                text="Login",
                clickable=True,
                bounds=UiBounds(left=80, top=860, right=420, bottom=960),
            ),
        ]

    def _on_launch(_pkg: str, url: str) -> None:
        nonlocal email_typed
        if "automationexercise.com/login" in url:
            # Fresh page load clears form inputs
            email_typed = ""
            driver.nodes = _render_login_page(prefilled_email="")

    def _on_type(text: str) -> None:
        nonlocal email_typed
        email_typed = text
        driver.nodes = _render_login_page(prefilled_email=email_typed)

    def _on_tap(_x: float, y: float, _tp: TouchPathCommandPayload) -> None:
        nonlocal hijacked_once
        if y < 700:
            # Focus tap on email input
            return
        if not hijacked_once:
            hijacked_once = True
            driver.nodes = [
                _url_bar_node("https://datewhirl.com/land/sp/99ccc677/?gclid=EAIa999"),
            ]
        else:
            assert email_typed == "user@automationexercise.com"
            driver.nodes = [
                _url_bar_node("https://automationexercise.com/"),
                UiNode(
                    node_id="logged_ok",
                    class_name="android.widget.TextView",
                    text="Logged in as Verified User",
                    bounds=UiBounds(left=60, top=260, right=820, bottom=340),
                ),
            ]

    def _on_back() -> None:
        # `back` gets trapped on doubleclick intermediate redirect instead of returning!
        driver.nodes = [
            _url_bar_node("https://googleads.g.doubleclick.net/pagead/aclk?sa=L&ai=trapped"),
        ]

    driver.on_launch = _on_launch
    driver.on_type = _on_type
    driver.on_tap = _on_tap
    driver.on_back = _on_back
    dev_reg.register(driver)

    mgr = RunManager(
        registry=dev_reg,
        module_controller=RuntimeModuleController(ai_configured=False, ai_healing_enabled=False),
    )
    scenario = parse_scenario_text(
        """
schema_version: "1.5"
id: "domain_guard_login_url_fallback"
name: "Domain Guard: резервный возврат на login_url"
variables:
  b4__login_url: "https://automationexercise.com/login"
steps:
  - id: "b4__open_login"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "launch_app"
    package: "com.android.chrome"
    screen_hint: "{{b4__login_url}}"
  - id: "b4__type_login"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "human_type"
    selector:
      resource_id: "login-email"
    text: "user@automationexercise.com"
  - id: "b4__tap_submit"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "human_tap"
    selector:
      resource_id: "login-button"
  - id: "b4__verify_logged_in"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "assert_element"
    timeout_ms: 1000
    selector:
      text_contains: "Logged in as"
"""
    )

    run = await mgr.start_run(device_id=driver.device_id, scenario=scenario, delay_scale=0.0)
    done = await mgr.wait_for_run(run.run_id, timeout_sec=3.0)
    assert done.status == "completed", done.error_message
    assert len(driver.launched_urls) == 2
    assert driver.launched_urls[1] == ("com.android.chrome", "https://automationexercise.com/login")
    assert driver.typed_texts == ["user@automationexercise.com", "user@automationexercise.com"]


async def test_domain_guard_catches_delayed_redirect_during_next_step_and_reexecutes_tap() -> None:
    """5. If a slow ad redirect updates `url_bar` only after moving to `verify_logged_in`,
    Domain Guard aborts the 18s wait immediately, goes `back`, and re-executes `tap_submit`.
    """
    dev_reg = DeviceRegistry()
    driver = _DomainGuardMockDriver()
    tap_attempts = 0
    pending_delayed_hijack = False

    def _login_nodes() -> list[UiNode]:
        return [
            _url_bar_node("https://automationexercise.com/login"),
            UiNode(
                node_id="login_btn",
                class_name="android.widget.Button",
                resource_id="login-button",
                text="Login",
                clickable=True,
                bounds=UiBounds(left=80, top=860, right=420, bottom=960),
            ),
        ]

    driver.nodes = _login_nodes()

    def _on_tap(_x: float, _y: float, _tp: TouchPathCommandPayload) -> None:
        nonlocal tap_attempts, pending_delayed_hijack
        tap_attempts += 1
        if tap_attempts == 1:
            # Right after tap_submit, url_bar still looks like automationexercise.com,
            # and flips to datewhirl.com only when verify_logged_in polls hierarchy!
            pending_delayed_hijack = True
        else:
            driver.nodes = [
                _url_bar_node("https://automationexercise.com/"),
                UiNode(
                    node_id="logout_ok",
                    class_name="android.widget.TextView",
                    text="Logout",
                    bounds=UiBounds(left=600, top=260, right=900, bottom=340),
                ),
            ]

    post_tap_polls = 0

    def _on_hierarchy(_call_num: int) -> None:
        nonlocal pending_delayed_hijack, post_tap_polls
        if pending_delayed_hijack:
            post_tap_polls += 1
            # Poll #1 after tap is post-click check (still loading); Poll #2 is verify_logged_in!
            if post_tap_polls >= 2:
                pending_delayed_hijack = False
                driver.nodes = [
                    _url_bar_node("https://datewhirl.com/land/sp/99ccc677/"),
                ]

    def _on_back() -> None:
        driver.nodes = _login_nodes()

    driver.on_tap = _on_tap
    driver.on_request_hierarchy = _on_hierarchy
    driver.on_back = _on_back
    dev_reg.register(driver)

    mgr = RunManager(
        registry=dev_reg,
        module_controller=RuntimeModuleController(ai_configured=False, ai_healing_enabled=False),
    )
    scenario = parse_scenario_text(
        """
schema_version: "1.5"
id: "delayed_ad_redirect_recovery"
name: "Domain Guard: отложенный редирект на шаге проверки"
steps:
  - id: "b4__tap_submit"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "human_tap"
    selector:
      resource_id: "login-button"
  - id: "b4__verify_logged_in"
    block_id: "b4"
    service_domain: "automationexercise.com"
    action: "assert_element"
    timeout_ms: 18000
    selector:
      text_contains: "Logout"
"""
    )

    run = await mgr.start_run(device_id=driver.device_id, scenario=scenario, delay_scale=0.0)
    done = await mgr.wait_for_run(run.run_id, timeout_sec=2.0)
    assert done.status == "completed", done.error_message
    assert tap_attempts == 2
    assert "back" in driver.pressed_keys


async def test_ai_supervisor_prompt_includes_domain_guard_hint_and_executes_navigate_back() -> None:
    """6. Tier-2 AI Supervisor receives explicit Domain Guard prompt rules + `target_service_domain`
    & `current_url_bar`, and `ScenarioRunner` executes `navigate_back_and_retry`.
    """
    store = IncidentStore()
    hijacked_h = ScreenHierarchyPayload(
        package_name="com.android.chrome",
        activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
        nodes=[
            _url_bar_node("https://datewhirl.com/land/sp/99ccc677/?gclid=EAIa123"),
            UiNode(
                node_id="dw_btn",
                class_name="android.widget.Button",
                text="English",
                clickable=True,
                bounds=UiBounds(left=120, top=900, right=960, bottom=1020),
            ),
        ],
    )
    inc = store.record_incident(
        run_id="run-ai-dg",
        device_id="67031JEA321773",
        scenario_id="scen-dg",
        scenario_name="Domain Guard AI Prompt Test",
        step_index=2,
        total_steps=2,
        step_id="b4__verify_logged_in",
        step_action="assert_element",
        error_type="DomainHijackError",
        error_message="Открыт посторонний сайт datewhirl.com",
        screen_package="com.android.chrome",
        screen_activity="org.chromium.chrome.browser.ChromeTabbedActivity",
        visible_elements_sample=["[input] id=url_bar «datewhirl.com»", "[btn] «English»"],
        hierarchy=hijacked_h,
        service_domain="automationexercise.com",
    )
    assert inc.service_domain == "automationexercise.com"
    assert "datewhirl.com" in inc.current_url_bar
    assert inc.domain_hijack_reason != ""

    ai_client = _RecordingAiClient(
        [
            {
                "action": "navigate_back_and_retry",
                "reason": (
                    "В url_bar открыт рекламный сайт datewhirl.com вместо automationexercise.com "
                    "— выбираю возврат назад без кликов по чужому лендингу."
                ),
            }
        ]
    )
    ctrl = RuntimeModuleController(
        ai_configured=True,
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
    )
    advisor = AiSupervisorAdvisor(client=ai_client, module_controller=ctrl)
    advice = await advisor.advise_with_context(
        inc,
        allowed_step_ids=["b4__open_login", "b4__verify_logged_in"],
    )
    assert advice.action == "navigate_back_and_retry"
    assert len(ai_client.calls) == 1
    sent_sys = ai_client.calls[0]["system_prompt"]
    sent_user = json.loads(ai_client.calls[0]["user_prompt"])
    assert "navigate_back_and_retry" in sent_sys
    assert "url_bar" in sent_sys
    assert "service_domain" in sent_sys
    assert sent_user["target_service_domain"] == "automationexercise.com"
    assert "datewhirl.com" in sent_user["current_url_bar"]
    assert sent_user["domain_hijack_detected"] is True

    # Also verify end-to-end execution of `navigate_back_and_retry` inside ScenarioRunner
    # (e.g., when a step without explicit `service_domain` fails on an ad page and Tier-2 AI
    # returns `navigate_back_and_retry`).
    dev_reg = DeviceRegistry()
    driver = _DomainGuardMockDriver()
    driver.nodes = [
        _url_bar_node("https://datewhirl.com/land/sp/99ccc677/?gclid=EAIa123"),
        UiNode(
            node_id="dw_btn",
            class_name="android.widget.Button",
            text="English",
            clickable=True,
            bounds=UiBounds(left=120, top=900, right=960, bottom=1020),
        ),
    ]

    def _on_back_ai() -> None:
        driver.nodes = [
            _url_bar_node("https://automationexercise.com/"),
            UiNode(
                node_id="logout_ok",
                class_name="android.widget.TextView",
                text="Logout",
                bounds=UiBounds(left=600, top=260, right=900, bottom=340),
            ),
        ]

    driver.on_back = _on_back_ai
    dev_reg.register(driver)

    ai_client_e2e = _RecordingAiClient(
        [
            {
                "action": "navigate_back_and_retry",
                "reason": "Возврат назад с рекламного лендинга datewhirl.com",
            }
        ]
    )
    advisor_e2e = AiSupervisorAdvisor(client=ai_client_e2e, module_controller=ctrl)
    mgr = RunManager(registry=dev_reg, incident_advisor=advisor_e2e, module_controller=ctrl)
    scen_ai_back = parse_scenario_text(
        """
schema_version: "1.5"
id: "ai_navigate_back_e2e"
name: "AI-супервизор: navigate_back_and_retry"
steps:
  - id: "verify_account"
    action: "assert_element"
    timeout_ms: 80
    selector:
      text_contains: "Logout"
"""
    )
    run = await mgr.start_run(device_id=driver.device_id, scenario=scen_ai_back, delay_scale=0.0)
    done = await mgr.wait_for_run(run.run_id, timeout_sec=3.0)
    assert done.status == "completed", done.error_message
    assert "back" in driver.pressed_keys
    assert any(d.action == "navigate_back_and_retry" for d in done.ai_decisions)
