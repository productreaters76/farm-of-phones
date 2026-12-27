"""TDD test suite for Track 02 & Track A.2 (Shared Core v1.1 / v1.2):
- Multi-server portability (.env CoreSettings + preflight_host_check)
- Token authentication on /ws/device for remote stands (e.g. Arch Wi-Fi stand)
- Scenario DSL v1.1 (optional steps, any_of selectors, ocr_text/ocr_contains, press_key)
- Unified Vision/OCR fallback over PFVF frames for closed WebView screens
- Live Screen Inspector endpoint (/api/devices/{device_id}/inspect)
- Universal Mobile Browser URL launcher, system navigation keys, and manual typing API
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    KeyEventCommandPayload,
    PfdpMessageType,
    PfvfCodec,
    ScreenHierarchyPayload,
    ScreenInfo,
    SystemKeyName,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
    build_envelope,
    encode_pfvf_frame,
)
from phonefarm.domain.scenario import parse_scenario_text
from phonefarm.engine.runner import RunManager
from phonefarm.vision.ocr import LocalPfvfOcrEngine


def test_core_settings_from_env_for_remote_stand(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHONEFARM_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("PHONEFARM_PORT", "9876")
    monkeypatch.setenv("PHONEFARM_AGENT_TOKEN", "stand-secret-token-42")
    monkeypatch.setenv("PHONEFARM_NODE_LABEL", "arch-under-desk-wifi")

    settings = CoreSettings.from_env()
    assert settings.bind_host == "0.0.0.0"
    assert settings.port == 9876
    assert settings.agent_token == "stand-secret-token-42"
    assert settings.node_label == "arch-under-desk-wifi"


def test_preflight_host_check_reports_capabilities(tmp_path: Path) -> None:
    from scripts.preflight_host_check import analyze_host_environment

    fake_udev = tmp_path / "99-phonefarm-android.rules"
    fake_udev.write_text(
        'SUBSYSTEM=="usb", ATTR{idVendor}=="18d1", MODE="0666"\n', encoding="utf-8"
    )

    report = analyze_host_environment(
        kvm_path=tmp_path / "nonexistent_kvm",
        dri_dir=tmp_path / "nonexistent_dri",
        proc_filesystems_text="nodev\tsysfs\nnodev\tbinder\n",
        udev_rules_paths=[fake_udev],
    )
    assert report["binderfs_supported"] is True
    assert report["kvm_available"] is False
    assert report["android_udev_configured"] is True
    assert report["recommended_virtual_backend"] == "redroid_binder"


def test_scenario_dsl_v11_optional_any_of_ocr_and_press_key() -> None:
    yaml_text = """
schema_version: "1.1"
id: "webview_google_flow"
name: "Регистрация с WebView OCR и опциональным баннером"
variables:
  user_login: "artem.pixel10"
steps:
  - id: "dismiss_optional_popup"
    action: "human_tap"
    optional: true
    timeout_ms: 150
    selector:
      text: "Не сейчас"

  - id: "tap_webview_create"
    action: "human_tap"
    selector:
      any_of:
        - resource_id: "missing_native_id"
        - ocr_contains: "Создать аккаунт"

  - id: "confirm_enter_key"
    action: "press_key"
    key: "enter"
"""
    scen = parse_scenario_text(yaml_text)
    assert scen.schema_version == "1.1"
    assert len(scen.steps) == 3
    assert getattr(scen.steps[0], "optional", False) is True


class _WebViewOnlyMockDriver(DeviceDriver):
    """Simulates an Android WebView screen where UI hierarchy is empty, only PFVF frames exist."""

    def __init__(self) -> None:
        hello = DeviceHelloPayload(
            model="Google Pixel 10",
            android_version="16",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_touch", "svg_stream"],
        )
        super().__init__(device_id="pixel10-webview-01", driver_kind="physical", hello=hello)
        self.tapped_points: list[tuple[float, float]] = []
        self.pressed_keys: list[str] = []
        self.launched: list[tuple[str, str]] = []
        self.typed_strings: list[str] = []

        svg_frame = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="2424">'
            '<rect x="0" y="0" width="1080" height="2424" fill="#111827"/>'
            '<text x="140" y="1980" font-size="44" data-bounds="120,1920,560,2040">'
            "Создать аккаунт"
            "</text>"
            "</svg>"
        ).encode()
        self.latest_frame = encode_pfvf_frame(
            codec=PfvfCodec.SVG, width=1080, height=2424, payload=svg_frame
        )

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.launched.append((package, screen_hint))
        return AckResponsePayload(correlation_id="1", status="ok")

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        return ScreenHierarchyPayload(package_name="com.google.android.gms", nodes=[])

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        p0 = touch_path.points[0]
        self.tapped_points.append((p0.x, p0.y))
        return AckResponsePayload(correlation_id="2", status="ok")

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        self.typed_strings.append("".join(k.char for k in sequence.keystrokes))
        return AckResponsePayload(correlation_id="3", status="ok")

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        self.pressed_keys.append(key)
        return AckResponsePayload(correlation_id="4", status="ok")

    async def reset_state(self) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="5", status="ok")

    async def close(self) -> None:
        return None


async def test_runner_executes_optional_skip_ocr_fallback_and_press_key() -> None:
    registry = DeviceRegistry()
    driver = _WebViewOnlyMockDriver()
    registry.register(driver)

    ocr_engine = LocalPfvfOcrEngine()
    blocks = ocr_engine.extract_text_blocks(driver.latest_frame or b"")
    assert len(blocks) == 1
    assert "Создать аккаунт" in blocks[0].text
    assert blocks[0].bounds == UiBounds(left=120, top=1920, right=560, bottom=2040)

    yaml_text = """
schema_version: "1.1"
id: "ocr_fallback_test"
name: "Проверка OCR фолбэка и опционального шага"
steps:
  - id: "optional_banner_not_present"
    action: "human_tap"
    optional: true
    timeout_ms: 60
    selector:
      text: "Разрешить уведомления"

  - id: "tap_via_any_of_ocr"
    action: "human_tap"
    timeout_ms: 1000
    selector:
      any_of:
        - resource_id: "non_existent_webview_btn"
        - ocr_contains: "Создать аккаунт"

  - id: "press_enter_after"
    action: "press_key"
    key: "enter"
"""
    scenario = parse_scenario_text(yaml_text)
    manager = RunManager(registry=registry, ocr_engine=ocr_engine)
    run = await manager.start_run(device_id=driver.device_id, scenario=scenario, delay_scale=0.0)
    final = await manager.wait_for_run(run.run_id, timeout_sec=5.0)

    assert final.status == "completed"
    assert len(driver.tapped_points) == 1
    tx, ty = driver.tapped_points[0]
    assert 120 <= tx <= 560
    assert 1920 <= ty <= 2040
    assert driver.pressed_keys == ["enter"]


def test_ws_device_token_auth_and_screen_inspector_endpoint() -> None:
    settings = CoreSettings(agent_token="wifi-stand-secret", node_label="arch-stand")
    app = create_app(settings=settings)
    client = TestClient(app)

    hello_env = build_envelope(
        device_id="remote-pixel10",
        msg_type=PfdpMessageType.EVENT_DEVICE_HELLO,
        payload=DeviceHelloPayload(
            model="Google Pixel 10 Pro",
            android_version="16",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "h264_stream"],
        ),
    )

    with pytest.raises(Exception):  # noqa: B017
        with client.websocket_connect("/ws/device") as ws_unauth:
            ws_unauth.send_text(hello_env.model_dump_json())
            ws_unauth.receive_text()

    with client.websocket_connect("/ws/device?token=wifi-stand-secret") as ws_ok:
        ws_ok.send_text(hello_env.model_dump_json())
        hier_env = build_envelope(
            device_id="remote-pixel10",
            msg_type=PfdpMessageType.EVENT_SCREEN_HIERARCHY,
            payload=ScreenHierarchyPayload(
                package_name="com.android.settings",
                nodes=[
                    UiNode(
                        node_id="n1",
                        class_name="android.widget.Button",
                        resource_id="com.android.settings:id/add_account",
                        text="Добавить аккаунт",
                        clickable=True,
                        bounds=UiBounds(left=80, top=1400, right=1000, bottom=1560),
                    )
                ],
            ),
        )
        ws_ok.send_text(hier_env.model_dump_json())
        svg_bytes = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="2424">'
            '<text x="100" y="1480" data-bounds="80,1400,1000,1560">Добавить аккаунт</text>'
            "</svg>"
        ).encode()
        ws_ok.send_bytes(
            encode_pfvf_frame(codec=PfvfCodec.SVG, width=1080, height=2424, payload=svg_bytes)
        )

        key_env = build_envelope(
            device_id="remote-pixel10",
            msg_type=PfdpMessageType.COMMAND_INPUT_KEY_EVENT,
            payload=KeyEventCommandPayload(key="back"),
        )
        assert key_env.type == PfdpMessageType.COMMAND_INPUT_KEY_EVENT

        inspect_resp = client.get("/api/devices/remote-pixel10/inspect?use_cached=true")
        assert inspect_resp.status_code == 200
        body = inspect_resp.json()
        assert body["device_id"] == "remote-pixel10"
        assert len(body["hierarchy"]["nodes"]) == 1
        assert len(body["ocr_blocks"]) == 1


def test_shared_core_open_url_key_and_manual_type_endpoints() -> None:
    app = create_app()
    driver = _WebViewOnlyMockDriver()
    app.state.registry.register(driver)
    client = TestClient(app)

    open_resp = client.post(
        f"/api/devices/{driver.device_id}/open-url",
        json={"url": "https://automationexercise.com/login"},
    )
    assert open_resp.status_code == 200
    assert open_resp.json()["url"] == "https://automationexercise.com/login"
    assert driver.launched == [("com.android.chrome", "https://automationexercise.com/login")]

    key_resp = client.post(
        f"/api/devices/{driver.device_id}/key",
        json={"key": "back"},
    )
    assert key_resp.status_code == 200
    assert driver.pressed_keys == ["back"]

    type_resp = client.post(
        f"/api/devices/{driver.device_id}/type",
        json={"text": "482910"},
    )
    assert type_resp.status_code == 200
    assert driver.typed_strings == ["482910"]
