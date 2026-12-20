"""Unit tests for AdbDeviceDriver XML hierarchy parser, screenshot framing, and input injection."""

from __future__ import annotations

from phonefarm.dal.adb_driver import AdbDeviceDriver, parse_uiautomator_xml
from phonefarm.domain.pfdp import (
    KeystrokeItem,
    PfvfCodec,
    TouchPathCommandPayload,
    TouchPoint,
    TypeSequenceCommandPayload,
    decode_pfvf_frame,
)

SAMPLE_UIAUTOMATOR_XML = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="com.google.android.gms" content-desc="" clickable="false" enabled="true" focusable="false" focused="false" bounds="[0,0][1080,2400]">
    <node index="1" text="" resource-id="com.google.android.gms:id/firstName" class="android.widget.EditText" package="com.google.android.gms" content-desc="Имя" clickable="true" enabled="true" focusable="true" focused="true" bounds="[64,520][1016,668]" />
    <node index="2" text="Создать аккаунт" resource-id="com.google.android.gms:id/sud_navbar_next" class="android.widget.Button" package="com.google.android.gms" content-desc="" clickable="true" enabled="true" focusable="true" focused="false" bounds="[64,1980][460,2110]" />
  </node>
</hierarchy>
"""


class _MockAdbExecutor:
    def __init__(self) -> None:
        self.commands: list[tuple[str, ...]] = []

    async def run_adb(self, serial: str, *args: str) -> bytes:
        self.commands.append((serial, *args))
        joined = " ".join(args)
        if "wm size" in joined:
            return b"Physical size: 1080x2400\n"
        if "ro.product.model" in joined:
            return b"sdk_gphone64_x86_64\n"
        if "ro.build.version.release" in joined:
            return b"15\n"
        if "su -c id" in joined:
            return b"uid=0(root) gid=0(root)\n"
        if "uiautomator dump" in joined:
            return SAMPLE_UIAUTOMATOR_XML.encode("utf-8")
        if "screencap -p" in joined:
            return b"\x89PNG\r\n\x1a\nFAKE_PNG_PAYLOAD"
        return b""


def test_parse_uiautomator_xml_extracts_bounds_and_editability() -> None:
    hierarchy = parse_uiautomator_xml(SAMPLE_UIAUTOMATOR_XML)
    assert hierarchy.package_name == "com.google.android.gms"
    assert len(hierarchy.nodes) == 3

    edit_node = next(n for n in hierarchy.nodes if n.resource_id.endswith("firstName"))
    assert edit_node.editable is True
    assert edit_node.focused is True
    assert edit_node.bounds.left == 64
    assert edit_node.bounds.right == 1016

    btn_node = next(n for n in hierarchy.nodes if n.text == "Создать аккаунт")
    assert btn_node.clickable is True
    assert btn_node.bounds.top == 1980
    assert btn_node.bounds.bottom == 2110


async def test_adb_device_driver_connect_hierarchy_screenshot_and_inputs() -> None:
    mock_exec = _MockAdbExecutor()
    driver = await AdbDeviceDriver.connect(serial="emulator-5554", executor=mock_exec)

    assert driver.device_id == "adb-emulator-5554"
    assert driver.info.model == "sdk_gphone64_x86_64"
    assert driver.info.screen.width == 1080
    assert driver.info.screen.height == 2400

    hierarchy = await driver.request_hierarchy()
    assert any(n.text == "Создать аккаунт" for n in hierarchy.nodes)

    pfvf_bytes = await driver.capture_pfvf_frame()
    decoded = decode_pfvf_frame(pfvf_bytes)
    assert decoded.codec == PfvfCodec.PNG
    assert decoded.width == 1080
    assert decoded.height == 2400
    assert decoded.payload.startswith(b"\x89PNG")

    ack_tap = await driver.send_touch_path(
        TouchPathCommandPayload(
            gesture_kind="tap",
            points=[
                TouchPoint(t_offset_ms=0, x=240, y=2040, pressure=0.6),
                TouchPoint(t_offset_ms=72, x=241, y=2041, pressure=0.0, touch_major=0.0),
            ],
        )
    )
    assert ack_tap.status == "ok"

    ack_type = await driver.send_type_sequence(
        TypeSequenceCommandPayload(
            keystrokes=[
                KeystrokeItem(char="A", delay_before_ms=5, hold_ms=10),
                KeystrokeItem(char="l", delay_before_ms=5, hold_ms=10),
            ]
        )
    )
    assert ack_type.status == "ok"
    assert any("input" in " ".join(cmd) for cmd in mock_exec.commands)
