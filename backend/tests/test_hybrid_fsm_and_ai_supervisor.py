"""TDD Phase 2 & 3 tests: Scenario DSL v1.2 Graph FSM, Modular Fallback, and AI Advisor."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.client import AiGatewayError
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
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
from phonefarm.domain.scenario import (
    AiBranchStep,
    BranchOnElementStep,
    ScenarioValidationError,
    parse_scenario_text,
)
from phonefarm.engine.incidents import IncidentStore
from phonefarm.engine.runner import RunManager


class _HybridMockDriver(DeviceDriver):
    """In-memory DeviceDriver tracking taps, swipes, and typing for Graph FSM & AI tests."""

    def __init__(self, device_id: str = "dev-hybrid-01") -> None:
        hello = DeviceHelloPayload(
            model="Pixel 10 Hybrid Test",
            android_version="16",
            screen=ScreenInfo(width=1080, height=2400),
            capabilities=["ui_hierarchy"],
            current_package="com.android.chrome",
        )
        super().__init__(device_id=device_id, driver_kind="pfdp_ws", hello=hello)
        self.activity_url: str = "https://automationexercise.com/login"
        self.nodes: list[UiNode] = []
        self.touch_paths: list[TouchPathCommandPayload] = []
        self.typed_texts: list[str] = []
        self.launched: list[tuple[str, str]] = []
        self.on_tap_callback: Any = None
        self.on_swipe_callback: Any = None

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.launched.append((package, screen_hint))
        if screen_hint:
            self.activity_url = screen_hint
        return AckResponsePayload(correlation_id="1", status="ok")

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name=self.activity_url,
            nodes=list(self.nodes),
        )
        self.latest_hierarchy = h
        return h

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        self.touch_paths.append(touch_path)
        if touch_path.gesture_kind == "tap" and self.on_tap_callback is not None:
            pt = touch_path.points[0]
            self.on_tap_callback(pt.x, pt.y)
        elif touch_path.gesture_kind == "swipe" and self.on_swipe_callback is not None:
            self.on_swipe_callback(touch_path)
        return AckResponsePayload(correlation_id="2", status="ok")

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        self.typed_texts.append("".join(k.char for k in sequence.keystrokes))
        return AckResponsePayload(correlation_id="3", status="ok")

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="4", status="ok")

    async def reset_state(self) -> AckResponsePayload:
        self.nodes.clear()
        return AckResponsePayload(correlation_id="5", status="ok")

    async def close(self) -> None:
        return None


class _ScriptedAiClient:
    """Offline mock of AiStructuredClient returning scripted dicts or raising AiGatewayError."""

    def __init__(self, responses: list[dict[str, Any] | Exception]) -> None:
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
            raise AiGatewayError("unavailable", "No scripted AI response remaining")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_scenario_dsl_v12_parsing_and_static_graph_validation() -> None:
    valid_yaml = """
schema_version: "1.2"
id: "hybrid_v12_demo"
name: "Гибридный сценарий v1.2"
variables:
  target_user: "KArtem"
steps:
  - id: "open_site"
    action: "launch_app"
    package: "com.android.chrome"
    screen_hint: "https://automationexercise.com/login"
  - id: "fast_session_check"
    action: "branch_on_element"
    timeout_ms: 400
    cases:
      - selector:
          text_contains: "{{target_user}}"
        goto: "already_in_assert"
    default_goto: "ai_route_screen"
  - id: "ai_route_screen"
    action: "ai_branch"
    goal: "Проверить, вошел ли пользователь {{target_user}} или открыта форма входа"
    branches:
      logged_in: "already_in_assert"
      login_form: "type_email"
    fallback_goto: "type_email"
  - id: "already_in_assert"
    action: "assert_element"
    branch_only: true
    next_step_id: "__complete__"
    selector:
      text_contains: "{{target_user}}"
  - id: "type_email"
    action: "human_type"
    selector:
      resource_id: "login-email"
    text: "demo@example.com"
"""
    scen = parse_scenario_text(valid_yaml)
    assert scen.schema_version == "1.2"
    assert isinstance(scen.steps[1], BranchOnElementStep)
    assert isinstance(scen.steps[2], AiBranchStep)

    # Unknown target step_id must fail static validation in Russian
    with pytest.raises(ScenarioValidationError) as bad_target_exc:
        parse_scenario_text(
            """
schema_version: "1.2"
id: "bad_jump"
name: "Неверный переход"
steps:
  - id: "step_1"
    action: "launch_app"
    package: "com.android.chrome"
    next_step_id: "non_existent_step"
"""
        )
    assert "несуществующий шаг" in str(bad_target_exc.value).lower()

    # Direct self-loop must fail static validation in Russian
    with pytest.raises(ScenarioValidationError) as loop_exc:
        parse_scenario_text(
            """
schema_version: "1.2"
id: "self_loop"
name: "Самоцикл"
steps:
  - id: "step_loop"
    action: "launch_app"
    package: "com.android.chrome"
    next_step_id: "step_loop"
"""
        )
    assert "самоцикл" in str(loop_exc.value).lower()


async def test_graph_fsm_branch_on_element_and_infinite_loop_guard() -> None:
    registry = DeviceRegistry()
    driver = _HybridMockDriver()
    driver.nodes = [
        UiNode(
            node_id="nav_user",
            class_name="android.widget.TextView",
            text="Logged in as KArtem",
            bounds=UiBounds(left=40, top=120, right=600, bottom=200),
        )
    ]
    registry.register(driver)

    ctrl = RuntimeModuleController(ai_configured=False, graph_fsm_enabled=True)
    manager = RunManager(registry=registry, module_controller=ctrl)

    branch_scen = parse_scenario_text(
        """
schema_version: "1.2"
id: "deterministic_branch_test"
name: "Детерминированная развилка"
steps:
  - id: "check_session"
    action: "branch_on_element"
    timeout_ms: 120
    cases:
      - selector:
          text_contains: "Logged in as"
        goto: "fast_done"
    default_goto: "fill_login"
  - id: "fill_login"
    action: "human_type"
    selector:
      resource_id: "email"
    text: "should_not_type@example.com"
  - id: "fast_done"
    action: "assert_element"
    branch_only: true
    next_step_id: "__complete__"
    selector:
      text_contains: "Logged in as"
"""
    )
    run = await manager.start_run(device_id=driver.device_id, scenario=branch_scen, delay_scale=0.0)
    done = await manager.wait_for_run(run.run_id, timeout_sec=3.0)
    assert done.status == "completed"
    assert driver.typed_texts == []

    # Verify runtime cycle limit stops indirect 2-step infinite loops
    cycle_scen = parse_scenario_text(
        """
schema_version: "1.2"
id: "cycle_guard_test"
name: "Тест защиты от цикла"
max_transitions: 6
steps:
  - id: "ping"
    action: "launch_app"
    package: "com.android.chrome"
    next_step_id: "pong"
  - id: "pong"
    action: "launch_app"
    package: "com.android.chrome"
    next_step_id: "ping"
"""
    )
    cycle_run = await manager.start_run(
        device_id=driver.device_id, scenario=cycle_scen, delay_scale=0.0
    )
    cycle_done = await manager.wait_for_run(cycle_run.run_id, timeout_sec=3.0)
    assert cycle_done.status == "failed"
    assert "лимит переходов" in (cycle_done.error_message or "").lower()


async def test_modular_switch_to_simple_sequential_mode_runs_same_v12_scenario_linearly() -> None:
    registry = DeviceRegistry()
    driver = _HybridMockDriver()
    driver.nodes = [
        UiNode(
            node_id="email_box",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/login-email",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=500, right=1000, bottom=620),
        ),
        UiNode(
            node_id="done_banner",
            class_name="android.widget.TextView",
            text="Sequential Welcome",
            bounds=UiBounds(left=80, top=200, right=800, bottom=300),
        ),
    ]
    registry.register(driver)

    ctrl = RuntimeModuleController(ai_configured=True)
    ctrl.apply_preset("sequential_only")
    manager = RunManager(registry=registry, module_controller=ctrl)

    dual_mode_scenario = parse_scenario_text(
        """
schema_version: "1.2"
id: "dual_mode_v12"
name: "Двухрежимный сценарий (Гибрид / Последовательный)"
steps:
  - id: "open_login"
    action: "launch_app"
    package: "com.android.chrome"
    screen_hint: "https://automationexercise.com/login"
  - id: "check_if_logged_in"
    action: "branch_on_element"
    timeout_ms: 80
    cases:
      - selector:
          text_contains: "Sequential Welcome"
        goto: "already_logged_branch"
  - id: "ai_check"
    action: "ai_branch"
    goal: "Определить состояние экрана"
    branches:
      already_in: "already_logged_branch"
      need_login: "type_login_email"
    fallback_goto: "type_login_email"
  - id: "already_logged_branch"
    action: "human_type"
    branch_only: true
    next_step_id: "__complete__"
    selector:
      resource_id: "login-email"
    text: "BRANCH_ONLY_SHOULD_BE_SKIPPED"
  - id: "type_login_email"
    action: "human_type"
    next_step_id: "__complete__"
    selector:
      resource_id: "login-email"
    text: "sequential_user@example.com"
  - id: "verify_welcome"
    action: "assert_element"
    selector:
      text_contains: "Sequential Welcome"
"""
    )

    run = await manager.start_run(
        device_id=driver.device_id,
        scenario=dual_mode_scenario,
        delay_scale=0.0,
    )
    done = await manager.wait_for_run(run.run_id, timeout_sec=3.0)
    assert done.status == "completed"
    assert driver.typed_texts == ["sequential_user@example.com"]
    assert any("verify_welcome" == entry.step_id for entry in done.logs)


async def test_ai_branch_and_automatic_fallback_on_grok_quota_exhaustion() -> None:
    registry = DeviceRegistry()
    driver = _HybridMockDriver()
    driver.nodes = [
        UiNode(
            node_id="email_box",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/login-email",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=500, right=1000, bottom=620),
        ),
        UiNode(
            node_id="profile_badge",
            class_name="android.widget.TextView",
            text="Logged in as KArtem",
            bounds=UiBounds(left=60, top=140, right=600, bottom=220),
        ),
    ]
    registry.register(driver)

    ai_client = _ScriptedAiClient(
        [
            {"branch": "already_authenticated", "reason": "Виден профиль пользователя"},
            AiGatewayError("quota_exhausted", "HTTP 429: Grok token quota exhausted", 429),
        ]
    )
    ctrl = RuntimeModuleController(
        ai_configured=True,
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
        auto_sequential_fallback=True,
    )
    advisor = AiSupervisorAdvisor(client=ai_client, module_controller=ctrl)
    manager = RunManager(
        registry=registry,
        incident_advisor=advisor,
        module_controller=ctrl,
    )

    scenario = parse_scenario_text(
        """
schema_version: "1.2"
id: "ai_branch_quota_test"
name: "AI-развилка с защитой от лимита"
steps:
  - id: "decide_route"
    action: "ai_branch"
    goal: "Проверить активную сессию или форму входа"
    branches:
      already_authenticated: "confirm_profile"
      login_required: "enter_email"
    fallback_goto: "enter_email"
  - id: "confirm_profile"
    action: "assert_element"
    branch_only: true
    next_step_id: "__complete__"
    selector:
      text_contains: "Logged in as"
  - id: "enter_email"
    action: "human_type"
    selector:
      resource_id: "login-email"
    text: "fallback_after_429@example.com"
"""
    )

    # Run 1: AI chooses `already_authenticated` -> skips login typing
    r1 = await manager.start_run(device_id=driver.device_id, scenario=scenario, delay_scale=0.0)
    d1 = await manager.wait_for_run(r1.run_id, timeout_sec=3.0)
    assert d1.status == "completed"
    assert driver.typed_texts == []
    assert ctrl.snapshot().circuit_open is False

    # Run 2: Grok returns HTTP 429 quota exhausted -> Circuit Breaker opens & auto-falls back!
    r2 = await manager.start_run(device_id=driver.device_id, scenario=scenario, delay_scale=0.0)
    d2 = await manager.wait_for_run(r2.run_id, timeout_sec=3.0)
    assert d2.status == "completed"
    assert driver.typed_texts == ["fallback_after_429@example.com"]
    snap = ctrl.snapshot()
    assert snap.circuit_open is True
    assert snap.effective_ai_branching is False
    assert snap.auto_fallback_count == 1


async def test_ai_supervisor_self_healing_motorics_and_security_gate_guardrail() -> None:
    registry = DeviceRegistry()
    driver = _HybridMockDriver()
    cookie_bounds = UiBounds(left=120, top=1800, right=960, bottom=1940)
    driver.nodes = [
        UiNode(
            node_id="cookie_btn",
            class_name="android.widget.Button",
            text="Accept Cookies",
            clickable=True,
            bounds=cookie_bounds,
        )
    ]

    def _on_tap(x: float, y: float) -> None:
        if cookie_bounds.left <= x <= cookie_bounds.right and (
            cookie_bounds.top <= y <= cookie_bounds.bottom
        ):
            driver.nodes = [
                UiNode(
                    node_id="header_txt",
                    class_name="android.widget.TextView",
                    text="Checkout Page — scroll down",
                    bounds=UiBounds(left=60, top=180, right=800, bottom=280),
                )
            ]

    def _on_swipe(_path: TouchPathCommandPayload) -> None:
        driver.nodes = [
            UiNode(
                node_id="submit_btn",
                class_name="android.widget.Button",
                resource_id="com.android.chrome:id/submit_order",
                text="Submit Order",
                clickable=True,
                bounds=UiBounds(left=100, top=1500, right=980, bottom=1650),
            )
        ]

    driver.on_tap_callback = _on_tap
    driver.on_swipe_callback = _on_swipe
    registry.register(driver)

    ai_client = _ScriptedAiClient(
        [
            {
                "action": "tap_element_and_retry",
                "target_text": "Accept Cookies",
                "reason": "Закрываем баннер cookies, перекрывающий кнопку",
            },
            {
                "action": "swipe_and_retry",
                "swipe_direction": "up",
                "reason": "Прокручиваем экран вниз до кнопки Submit Order",
            },
        ]
    )
    ctrl = RuntimeModuleController(
        ai_configured=True,
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
    )
    store = IncidentStore()
    advisor = AiSupervisorAdvisor(client=ai_client, module_controller=ctrl)
    manager = RunManager(
        registry=registry,
        incident_store=store,
        incident_advisor=advisor,
        module_controller=ctrl,
    )

    heal_scenario = parse_scenario_text(
        """
schema_version: "1.2"
id: "self_heal_test"
name: "Тест AI-саморемонта"
steps:
  - id: "tap_submit_order"
    action: "human_tap"
    timeout_ms: 80
    selector:
      resource_id: "submit_order"
"""
    )

    run = await manager.start_run(
        device_id=driver.device_id,
        scenario=heal_scenario,
        delay_scale=0.0,
        pause_on_error=True,
    )
    done = await manager.wait_for_run(run.run_id, timeout_sec=3.0)
    assert done.status == "completed"
    assert [p.gesture_kind for p in driver.touch_paths] == ["tap", "swipe", "tap"]
    decisions = [inc.decision for inc in store.list_incidents()]
    assert "tap_element_and_retry" in decisions
    assert "swipe_and_retry" in decisions

    # Security Gate Guardrail: CAPTCHA screen MUST NEVER call AI even when hybrid_full is active!
    ai_client.calls.clear()
    driver.activity_url = "https://accounts.google.com/signin/v2/challenge/captcha"
    driver.nodes = [
        UiNode(
            node_id="captcha_gate",
            class_name="android.widget.EditText",
            content_desc="Verify you are human — captcha",
            editable=True,
            bounds=UiBounds(left=80, top=600, right=1000, bottom=740),
        )
    ]
    sec_run = await manager.start_run(
        device_id=driver.device_id,
        scenario=heal_scenario,
        delay_scale=0.0,
        pause_on_error=True,
    )
    for _ in range(80):
        cur = manager.get_run(sec_run.run_id)
        if cur is not None and cur.status == "paused_operator":
            break
        await asyncio.sleep(0.015)

    paused = manager.get_run(sec_run.run_id)
    assert paused is not None
    assert paused.status == "paused_operator"
    assert ai_client.calls == []
    await manager.stop_run(sec_run.run_id)


def test_ai_modules_rest_api_hot_toggle_and_secret_masking() -> None:
    secret_key = "agk_SUPER_SECRET_DO_NOT_LEAK_999999"
    settings = CoreSettings(
        ai_base_url="https://apiai.cods.live/v1",
        ai_api_key=secret_key,
        ai_model="grok-4.7",
        ai_protocol="responses",
        module_graph_fsm=True,
        module_ai_branching=True,
        module_ai_healing=True,
        module_ai_vision=False,
    )
    app = create_app(settings=settings)

    with TestClient(app) as client:
        st_resp = client.get("/api/ai/status")
        assert st_resp.status_code == 200
        body_text = st_resp.text
        assert secret_key not in body_text
        st_json = st_resp.json()
        assert st_json["ai_configured"] is True
        assert st_json["graph_fsm_enabled"] is True
        assert st_json["effective_ai_branching"] is True

        # Switch to pure sequential mode via preset
        seq_resp = client.post("/api/ai/modules", json={"preset": "sequential_only"})
        assert seq_resp.status_code == 200
        seq_json = seq_resp.json()
        assert seq_json["graph_fsm_enabled"] is False
        assert seq_json["ai_branching_enabled"] is False
        assert seq_json["ai_healing_enabled"] is False
        assert secret_key not in seq_resp.text

        # Toggle individual module back on
        upd_resp = client.post(
            "/api/ai/modules",
            json={"graph_fsm_enabled": True, "ai_vision_enabled": True},
        )
        assert upd_resp.status_code == 200
        assert upd_resp.json()["graph_fsm_enabled"] is True
        assert upd_resp.json()["ai_vision_enabled"] is True

        health_resp = client.get("/api/health")
        assert health_resp.status_code == 200
        assert secret_key not in health_resp.text
        assert "execution_mode" in health_resp.json()
