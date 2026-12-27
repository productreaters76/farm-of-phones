"""TDD tests for Scenario DSL v1.3 (ensure_app, stop_app, scroll, long_press) & APK API."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Literal

import pytest
from fastapi.testclient import TestClient
from phonefarm.api.app import create_app
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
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
from phonefarm.domain.scenario import (
    ElementSelector,
    EnsureAppStep,
    HumanLongPressStep,
    ScrollToElementStep,
    StopAppStep,
    parse_scenario_text,
)
from phonefarm.engine.runner import RunManager
from phonefarm.motorics.synthesizer import HumanMotoricsSynthesizer


class _FakeScrollAndAppDriver(DeviceDriver):
    def __init__(
        self,
        *,
        installed_packages: set[str] | None = None,
        reveal_after_swipes: int = 0,
    ) -> None:
        super().__init__(
            device_id="pixel10a-test",
            driver_kind="physical",
            hello=DeviceHelloPayload(
                model="Google Pixel 10a",
                android_version="17",
                screen=ScreenInfo(width=1080, height=2424),
                capabilities=["uinput_native", "ui_hierarchy"],
            ),
        )
        self.installed: set[str] = set(installed_packages or ())
        self.reveal_after_swipes = reveal_after_swipes
        self.swipe_count = 0
        self.stopped_calls: list[tuple[str, bool]] = []
        self.launched_calls: list[tuple[str, str]] = []
        self.touch_gestures: list[TouchPathCommandPayload] = []

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.launched_calls.append((package, screen_hint))
        return AckResponsePayload(correlation_id="launch-1", status="ok", duration_ms=10)

    async def stop_app(self, package: str, clear_data: bool = False) -> AckResponsePayload:
        self.stopped_calls.append((package, clear_data))
        return AckResponsePayload(correlation_id="stop-1", status="ok", duration_ms=10)

    async def check_app_installed(self, package: str) -> bool:
        return package in self.installed

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        nodes: list[UiNode] = [
            UiNode(
                node_id="top_header",
                class_name="android.widget.TextView",
                text="Заголовок списка",
                bounds=UiBounds(left=40, top=120, right=600, bottom=200),
            )
        ]
        if self.swipe_count >= self.reveal_after_swipes:
            nodes.append(
                UiNode(
                    node_id="target_item",
                    class_name="android.widget.Button",
                    text="Секретная кнопка внизу",
                    clickable=True,
                    bounds=UiBounds(left=100, top=1500, right=980, bottom=1680),
                )
            )
        return ScreenHierarchyPayload(package_name="org.fossify.notes", nodes=nodes)

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        self.touch_gestures.append(touch_path)
        if touch_path.gesture_kind == "swipe":
            self.swipe_count += 1
        return AckResponsePayload(correlation_id="touch-1", status="ok", duration_ms=15)

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="type-1", status="ok", duration_ms=15)

    async def reset_state(self) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="rst-1", status="ok", duration_ms=5)

    async def close(self) -> None:
        return None


class _FakeApkProvider:
    def __init__(self, driver: _FakeScrollAndAppDriver) -> None:
        self._driver = driver
        self.install_calls: list[tuple[str, Path, bool]] = []

    @property
    def provider_kind(self) -> Literal["virtual", "physical"]:
        return "physical"

    def list_managed_device_ids(self) -> list[str]:
        return [self._driver.device_id]

    async def install_apk(
        self,
        device_id: str,
        apk_path: Path,
        *,
        grant_permissions: bool = True,
    ) -> str:
        self.install_calls.append((device_id, apk_path, grant_permissions))
        self._driver.installed.add("org.fossify.notes")
        return "Success"

    async def shutdown(self) -> None:
        return None


def test_parse_scenario_dsl_v13_steps_and_variables() -> None:
    yaml_text = """
schema_version: "1.3"
id: "dsl_v13_full_check"
name: "Проверка DSL v1.3"
variables:
  target_pkg: "org.fossify.notes"
  apk_name: "fossify-notes.apk"
  item_label: "Секретная кнопка"
steps:
  - id: "ensure_notes"
    action: "ensure_app"
    package: "{{target_pkg}}"
    apk_file: "{{apk_name}}"
    grant_permissions: true
  - id: "clean_stop"
    action: "stop_app"
    package: "{{target_pkg}}"
    clear_data: false
  - id: "scroll_find"
    action: "scroll_to_element"
    selector:
      text_contains: "{{item_label}}"
    direction: "up"
    max_swipes: 5
    tap_when_found: true
  - id: "hold_item"
    action: "human_long_press"
    selector:
      text_contains: "{{item_label}}"
    duration_ms: 850
"""
    scen = parse_scenario_text(yaml_text)
    assert scen.schema_version == "1.3"
    assert isinstance(scen.steps[0], EnsureAppStep)
    assert isinstance(scen.steps[1], StopAppStep)
    assert isinstance(scen.steps[2], ScrollToElementStep)
    assert isinstance(scen.steps[3], HumanLongPressStep)
    assert scen.steps[3].duration_ms == 850


def test_element_selector_combines_direct_constraints_with_any_of() -> None:
    sel = ElementSelector(
        class_name="android.widget.EditText",
        any_of=[
            ElementSelector(content_desc="Поиск"),
            ElementSelector(content_desc="Search"),
        ],
    )
    ai_button = UiNode(
        node_id="btn_ai",
        class_name="android.widget.Button",
        content_desc="Поиск с помощью камеры",
        bounds=UiBounds(left=700, top=820, right=820, bottom=940),
    )
    other_input = UiNode(
        node_id="in_other",
        class_name="android.widget.EditText",
        content_desc="Введите логин",
        bounds=UiBounds(left=100, top=400, right=900, bottom=520),
    )
    google_input = UiNode(
        node_id="in_search",
        class_name="android.widget.EditText",
        content_desc="Поиск в Google Нажмите дважды",
        bounds=UiBounds(left=168, top=829, right=645, bottom=957),
    )
    assert sel.matches(ai_button) is False
    assert sel.matches(other_input) is False
    assert sel.matches(google_input) is True


def test_synthesize_long_press_biometrics() -> None:
    synth = HumanMotoricsSynthesizer()
    bounds = UiBounds(left=200, top=800, right=600, bottom=960)
    cmd = synth.synthesize_long_press(bounds, duration_ms=820)
    assert cmd.gesture_kind == "long_press"
    assert len(cmd.points) >= 6
    assert cmd.points[0].t_offset_ms == 0
    assert cmd.points[-1].t_offset_ms == 820
    assert cmd.points[-1].pressure == 0.0
    assert any(p.pressure >= 0.7 for p in cmd.points[1:-1])


@pytest.mark.asyncio
async def test_runner_executes_ensure_stop_scroll_and_long_press(tmp_path: Path) -> None:
    apps_dir = tmp_path / "apps"
    apps_dir.mkdir()
    fake_apk = apps_dir / "fossify-notes.apk"
    fake_apk.write_bytes(b"PK\x03\x04fake-apk-payload")

    registry = DeviceRegistry()
    driver = _FakeScrollAndAppDriver(installed_packages=set(), reveal_after_swipes=2)
    provider = _FakeApkProvider(driver)
    registry.register_provider(provider)
    registry.register(driver)

    mgr = RunManager(registry=registry, apps_dir=apps_dir)
    scen = parse_scenario_text(
        """
schema_version: "1.3"
id: "live_v13_flow"
name: "Автоустановка + Скролл + Долгое нажатие"
steps:
  - id: "install_if_missing"
    action: "ensure_app"
    package: "org.fossify.notes"
    apk_file: "fossify-notes.apk"
  - id: "already_installed_check"
    action: "ensure_app"
    package: "org.fossify.notes"
    apk_file: "fossify-notes.apk"
  - id: "stop_before_open"
    action: "stop_app"
    package: "org.fossify.notes"
  - id: "open_app"
    action: "launch_app"
    package: "org.fossify.notes"
  - id: "scroll_and_tap"
    action: "scroll_to_element"
    selector:
      text_contains: "Секретная кнопка"
    direction: "up"
    max_swipes: 5
    tap_when_found: true
  - id: "long_press_btn"
    action: "human_long_press"
    selector:
      text_contains: "Секретная кнопка"
    duration_ms: 700
"""
    )

    state = await mgr.start_run(device_id=driver.device_id, scenario=scen, delay_scale=0.0)
    final = await mgr.wait_for_run(state.run_id, timeout_sec=5.0)
    assert final.status == "completed", final.error_message
    # First ensure_app installed the APK; second ensure_app saw it installed -> 1 install call!
    assert len(provider.install_calls) == 1
    assert provider.install_calls[0][1] == fake_apk
    assert driver.stopped_calls == [("org.fossify.notes", False)]
    assert driver.swipe_count == 2
    gesture_kinds = [g.gesture_kind for g in driver.touch_gestures]
    assert gesture_kinds == ["swipe", "swipe", "tap", "long_press"]


def test_apps_upload_list_and_install_api(tmp_path: Path) -> None:
    apps_dir = tmp_path / "apps"
    app = create_app(apps_dir=apps_dir)
    registry: DeviceRegistry = app.state.registry
    driver = _FakeScrollAndAppDriver()
    provider = _FakeApkProvider(driver)
    registry.register_provider(provider)
    registry.register(driver)

    client = TestClient(app)
    b64 = base64.b64encode(b"PK\x03\x04valid-apk-zip").decode("ascii")

    bad = client.post("/api/apps/upload", json={"filename": "../evil.apk", "content_base64": b64})
    assert bad.status_code == 400

    up = client.post("/api/apps/upload", json={"filename": "notes.apk", "content_base64": b64})
    assert up.status_code == 200
    assert up.json()["filename"] == "notes.apk"

    listed = client.get("/api/apps")
    assert listed.status_code == 200
    assert [item["filename"] for item in listed.json()] == ["notes.apk"]

    inst = client.post(
        f"/api/devices/{driver.device_id}/apps/install",
        json={"filename": "notes.apk", "grant_permissions": True},
    )
    assert inst.status_code == 200
    assert len(provider.install_calls) == 1
