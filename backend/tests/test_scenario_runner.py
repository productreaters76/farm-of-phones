"""Integration unit tests for ScenarioRunner FSM (steps, pause/resume/stop, timeouts)."""

from __future__ import annotations

import asyncio

from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    ScreenHierarchyPayload,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
)
from phonefarm.domain.scenario import parse_scenario_text
from phonefarm.engine.runner import RunManager
from phonefarm.simulator.device_state import VirtualAndroidStateMachine


class _DirectSimDriver(DeviceDriver):
    """In-memory DeviceDriver wrapping VirtualAndroidStateMachine for fast FSM unit tests."""

    def __init__(self, device_id: str = "sim-test-01") -> None:
        self.sim = VirtualAndroidStateMachine(device_id=device_id)
        super().__init__(device_id=device_id, driver_kind="pfdp_ws", hello=self.sim.build_hello())

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.sim.launch_app(package, screen_hint)
        return AckResponsePayload(correlation_id="1", status="ok", hierarchy=self.sim.get_hierarchy())

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        return self.sim.get_hierarchy()

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        self.sim.apply_touch_path(touch_path)
        return AckResponsePayload(correlation_id="2", status="ok", hierarchy=self.sim.get_hierarchy())

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        self.sim.apply_type_sequence(sequence)
        return AckResponsePayload(correlation_id="3", status="ok", hierarchy=self.sim.get_hierarchy())

    async def reset_state(self) -> AckResponsePayload:
        self.sim.reset()
        return AckResponsePayload(correlation_id="4", status="ok", hierarchy=self.sim.get_hierarchy())

    async def close(self) -> None:
        return None


async def test_scenario_runner_pause_for_operator_and_resume() -> None:
    registry = DeviceRegistry()
    driver = _DirectSimDriver()
    registry.register(driver)
    manager = RunManager(registry=registry)

    yaml_text = """
schema_version: "1.0"
id: "operator_pause_test"
name: "Тест паузы оператора"
steps:
  - id: "open_settings"
    action: "launch_app"
    package: "com.android.settings"
    screen_hint: "accounts_add_google"
  - id: "ask_operator"
    action: "pause_for_operator"
    message: "Введите SMS-код и нажмите Продолжить"
  - id: "check_welcome"
    action: "assert_element"
    selector:
      text_contains: "Создать аккаунт"
"""
    scenario = parse_scenario_text(yaml_text)
    run_state = await manager.start_run(
        device_id=driver.device_id,
        scenario=scenario,
        variables={},
        delay_scale=0.0,
    )

    # Wait until runner hits pause_for_operator
    for _ in range(50):
        cur = manager.get_run(run_state.run_id)
        if cur is not None and cur.status == "paused_operator":
            break
        await asyncio.sleep(0.02)

    paused = manager.get_run(run_state.run_id)
    assert paused is not None
    assert paused.status == "paused_operator"

    await manager.resume_run(run_state.run_id)
    finished = await manager.wait_for_run(run_state.run_id, timeout_sec=3.0)
    assert finished.status == "completed"


async def test_scenario_runner_reports_russian_timeout_error_when_element_missing() -> None:
    registry = DeviceRegistry()
    driver = _DirectSimDriver()
    registry.register(driver)
    manager = RunManager(registry=registry)

    yaml_text = """
schema_version: "1.0"
id: "missing_element_test"
name: "Тест таймаута"
steps:
  - id: "wait_nonexistent"
    action: "wait_for_element"
    selector:
      text: "Кнопка которой нет"
    timeout_ms: 120
"""
    scenario = parse_scenario_text(yaml_text)
    run_state = await manager.start_run(
        device_id=driver.device_id,
        scenario=scenario,
        variables={},
        delay_scale=0.0,
    )
    finished = await manager.wait_for_run(run_state.run_id, timeout_sec=3.0)
    assert finished.status == "failed"
    assert finished.error_message is not None
    assert "Кнопка которой нет" in finished.error_message
