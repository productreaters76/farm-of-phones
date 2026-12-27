"""TDD tests for Track 02.B: backspace key, ScenarioIncident collector, and HITL escalation."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient
from phonefarm.api.app import create_app
from phonefarm.dal.adb_driver import AdbDeviceDriver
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
    IncidentAdvice,
    IncidentStore,
    ScenarioIncident,
)
from phonefarm.engine.runner import RunManager
from phonefarm.simulator.device_state import VirtualAndroidStateMachine


class _FakeAdbExec:
    def __init__(self) -> None:
        self.commands: list[tuple[str, ...]] = []

    async def run_adb(self, serial: str, *args: str) -> bytes:
        self.commands.append((serial, *args))
        return b""


class _ControllableScreenDriver(DeviceDriver):
    """In-memory DeviceDriver whose visible UI nodes can be changed dynamically during pauses."""

    def __init__(self, device_id: str = "dev-hitl-01") -> None:
        hello = DeviceHelloPayload(
            model="Pixel 10 Test",
            android_version="16",
            screen=ScreenInfo(width=1080, height=2400),
            capabilities=["ui_hierarchy"],
            current_package="com.android.chrome",
        )
        super().__init__(device_id=device_id, driver_kind="pfdp_ws", hello=hello)
        self.activity_url: str = "https://accounts.google.com/signin/v2/challenge"
        self.nodes: list[UiNode] = []
        self.typed_texts: list[str] = []
        self.pressed_keys: list[SystemKeyName] = []

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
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
        return AckResponsePayload(correlation_id="2", status="ok")

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        return AckResponsePayload(correlation_id="3", status="ok")

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        self.pressed_keys.append(key)
        return AckResponsePayload(correlation_id="4", status="ok")

    async def reset_state(self) -> AckResponsePayload:
        self.nodes.clear()
        return AckResponsePayload(correlation_id="5", status="ok")

    async def close(self) -> None:
        return None


async def test_backspace_supported_in_virtual_state_and_adb_driver() -> None:
    sim = VirtualAndroidStateMachine(device_id="sim-bs-01")
    sim.screen_id = "username_entry"
    sim.focused_field = "username"
    sim.append_char("a")
    sim.append_char("b")
    sim.append_char("c")
    assert sim.username == "abc"
    sim.delete_last_char()
    assert sim.username == "ab"

    fake_adb = _FakeAdbExec()
    hello = DeviceHelloPayload(
        model="Pixel 10",
        android_version="16",
        screen=ScreenInfo(width=1080, height=2424),
    )
    adb_drv = AdbDeviceDriver(serial="emulator-5554", hello=hello, executor=fake_adb)
    ack = await adb_drv.press_key("backspace")
    assert ack.status == "ok"
    assert ("emulator-5554", "shell", "input", "keyevent", "KEYCODE_DEL") in fake_adb.commands


async def test_pause_on_error_collects_incident_and_retries_step_after_operator_action(
    tmp_path: Path,
) -> None:
    registry = DeviceRegistry()
    driver = _ControllableScreenDriver()
    # Initially password field is NOT on screen — an unexpected intermediate screen is visible
    driver.nodes = [
        UiNode(
            node_id="challenge_box",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/ca",
            content_desc="Введите символы с картинки",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=600, right=1000, bottom=740),
        )
    ]
    registry.register(driver)

    store = IncidentStore(jsonl_path=tmp_path / "incidents.jsonl")
    manager = RunManager(registry=registry, incident_store=store)

    scenario = parse_scenario_text(
        """
schema_version: "1.1"
id: "login_retry_test"
name: "Тест умной паузы и повтора шага"
steps:
  - id: "wait_password"
    action: "wait_for_element"
    timeout_ms: 90
    selector:
      resource_id: "Passwd"
  - id: "type_password"
    action: "human_type"
    timeout_ms: 500
    selector:
      resource_id: "Passwd"
    text: "MySecret123"
"""
    )

    state = await manager.start_run(
        device_id=driver.device_id,
        scenario=scenario,
        delay_scale=0.0,
        pause_on_error=True,
    )

    # Wait until run transitions to paused_operator instead of crashing
    for _ in range(80):
        cur = manager.get_run(state.run_id)
        if cur is not None and cur.status == "paused_operator":
            break
        await asyncio.sleep(0.015)

    paused = manager.get_run(state.run_id)
    assert paused is not None
    assert paused.status == "paused_operator"
    assert paused.current_step_id == "wait_password"
    assert paused.active_incident_id is not None
    assert paused.operator_message is not None
    assert "wait_password" in paused.operator_message

    incidents = store.list_incidents()
    assert len(incidents) == 1
    inc = incidents[0]
    assert inc.status == "pending"
    assert inc.step_id == "wait_password"
    assert any("Введите символы" in item or "ca" in item for item in inc.visible_elements_sample)

    # Operator manually completes the intermediate screen -> Passwd field appears
    driver.nodes = [
        UiNode(
            node_id="pwd_node",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/Passwd",
            content_desc="Введите пароль",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=620, right=1000, bottom=760),
        )
    ]

    await manager.resolve_run(
        state.run_id,
        decision="retry_step",
        note="Вручную прошел промежуточный экран",
    )
    finished = await manager.wait_for_run(state.run_id, timeout_sec=3.0)
    assert finished.status == "completed"
    assert driver.typed_texts == ["MySecret123"]

    resolved_inc = store.list_incidents()[0]
    assert resolved_inc.status == "resolved"
    assert resolved_inc.decision == "retry_step"
    assert resolved_inc.resolved_by == "human_operator"
    assert "Вручную прошел" in resolved_inc.resolution_note
    assert (tmp_path / "incidents.jsonl").is_file()


async def test_operator_can_skip_step_or_fail_run_into_incident_log() -> None:
    registry = DeviceRegistry()
    driver = _ControllableScreenDriver()
    driver.nodes = [
        UiNode(
            node_id="final_home",
            class_name="android.widget.TextView",
            text="Добро пожаловать",
            bounds=UiBounds(left=60, top=300, right=900, bottom=420),
        )
    ]
    registry.register(driver)
    store = IncidentStore()
    manager = RunManager(registry=registry, incident_store=store)

    scenario = parse_scenario_text(
        """
schema_version: "1.1"
id: "skip_or_fail_test"
name: "Тест пропуска и перевода в ошибку"
steps:
  - id: "missing_banner"
    action: "wait_for_element"
    timeout_ms: 80
    selector:
      text: "Редкое окно"
  - id: "verify_home"
    action: "assert_element"
    timeout_ms: 400
    selector:
      text_contains: "Добро пожаловать"
"""
    )

    # 1. Test skip_step -> finishes scenario as completed
    run1 = await manager.start_run(
        device_id=driver.device_id,
        scenario=scenario,
        delay_scale=0.0,
        pause_on_error=True,
    )
    for _ in range(80):
        cur = manager.get_run(run1.run_id)
        if cur is not None and cur.status == "paused_operator":
            break
        await asyncio.sleep(0.015)

    await manager.resolve_run(run1.run_id, decision="skip_step", note="Шаг уже не нужен")
    done1 = await manager.wait_for_run(run1.run_id, timeout_sec=3.0)
    assert done1.status == "completed"
    assert store.list_incidents()[0].decision == "skip_step"

    # 2. Test fail_run -> marks run failed and records incident for system improvement
    run2 = await manager.start_run(
        device_id=driver.device_id,
        scenario=scenario,
        delay_scale=0.0,
        pause_on_error=True,
    )
    for _ in range(80):
        cur = manager.get_run(run2.run_id)
        if cur is not None and cur.status == "paused_operator":
            break
        await asyncio.sleep(0.015)

    await manager.resolve_run(
        run2.run_id,
        decision="fail_run",
        note="Новый неизвестный экран блокировки — нужно добавить шаг в сценарий",
    )
    done2 = await manager.wait_for_run(run2.run_id, timeout_sec=3.0)
    assert done2.status == "failed"
    latest_inc = store.list_incidents()[0]
    assert latest_inc.decision == "fail_run"
    assert "нужно добавить шаг" in latest_inc.resolution_note


async def test_ai_advisor_resolves_ui_glitch_but_never_touches_security_gate() -> None:
    registry = DeviceRegistry()
    driver = _ControllableScreenDriver()
    driver.activity_url = "https://shop.example.com/welcome"
    driver.nodes = [
        UiNode(
            node_id="promo_popup",
            class_name="android.widget.TextView",
            text="Seasonal Promo Banner",
            bounds=UiBounds(left=60, top=400, right=900, bottom=520),
        ),
        UiNode(
            node_id="account_ready",
            class_name="android.widget.TextView",
            text="Account Dashboard",
            bounds=UiBounds(left=60, top=200, right=900, bottom=300),
        ),
    ]
    registry.register(driver)
    store = IncidentStore()

    advisor_calls: list[str] = []

    class _FakeAiOperatorAdvisor:
        async def advise(self, incident: ScenarioIncident) -> IncidentAdvice:
            advisor_calls.append(incident.step_id)
            return IncidentAdvice(
                action="skip_step",
                reason="AI-помощник: опциональный промо-шаг отсутствует, безопасно перейти далее",
            )

    manager = RunManager(
        registry=registry,
        incident_store=store,
        incident_advisor=_FakeAiOperatorAdvisor(),
    )

    scenario = parse_scenario_text(
        """
schema_version: "1.1"
id: "ai_advisor_demo"
name: "Тест AI-оператора"
steps:
  - id: "missing_promo_btn"
    action: "wait_for_element"
    timeout_ms: 80
    selector:
      text: "Old Promo Button"
  - id: "check_dashboard"
    action: "assert_element"
    timeout_ms: 400
    selector:
      text_contains: "Account Dashboard"
"""
    )

    # Case A: Non-security UI mismatch -> AI Advisor automatically resolves via skip_step!
    run_ai = await manager.start_run(
        device_id=driver.device_id,
        scenario=scenario,
        delay_scale=0.0,
        pause_on_error=True,
    )
    done_ai = await manager.wait_for_run(run_ai.run_id, timeout_sec=3.0)
    assert done_ai.status == "completed"
    assert advisor_calls == ["missing_promo_btn"]
    assert store.list_incidents()[0].resolved_by == "ai_advisor"

    # Case B: Security / CAPTCHA / 2FA screen -> AI Advisor MUST BE BYPASSED and escalated to Human!
    advisor_calls.clear()
    driver.activity_url = "https://accounts.google.com/signin/v2/challenge/captcha"
    driver.nodes = [
        UiNode(
            node_id="captcha_img",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/captcha_input",
            content_desc="Введите текст с картинки captcha",
            editable=True,
            bounds=UiBounds(left=60, top=500, right=900, bottom=620),
        )
    ]

    run_sec = await manager.start_run(
        device_id=driver.device_id,
        scenario=scenario,
        delay_scale=0.0,
        pause_on_error=True,
    )
    for _ in range(80):
        cur = manager.get_run(run_sec.run_id)
        if cur is not None and cur.status == "paused_operator":
            break
        await asyncio.sleep(0.015)

    paused_sec = manager.get_run(run_sec.run_id)
    assert paused_sec is not None
    assert paused_sec.status == "paused_operator"
    # Verify AI advisor was strictly NOT called on a CAPTCHA/security screen
    assert advisor_calls == []
    assert store.list_incidents()[0].requires_human_security_gate is True
    await manager.stop_run(run_sec.run_id)


def test_rest_api_endpoints_for_backspace_resolve_and_incidents() -> None:
    app = create_app()
    driver = _ControllableScreenDriver(device_id="api-dev-01")
    app.state.registry.register(driver)

    with TestClient(app) as client:
        key_resp = client.post("/api/devices/api-dev-01/key", json={"key": "backspace"})
        assert key_resp.status_code == 200
        assert driver.pressed_keys == ["backspace"]

        inc_resp = client.get("/api/incidents")
        assert inc_resp.status_code == 200
        assert inc_resp.json() == []
