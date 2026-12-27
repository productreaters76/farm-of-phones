"""TDD unit & protocol routing tests for Track A.2 (`ChromiumCdpMobileBrowser` over PFDP/1.0)."""

from __future__ import annotations

import asyncio
import base64
from typing import Any

import pytest
import websockets
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    AppLaunchCommandPayload,
    KeystrokeItem,
    PfdpEnvelope,
    PfdpMessageType,
    PfvfCodec,
    ResetStateCommandPayload,
    TouchPathCommandPayload,
    TouchPoint,
    TypeSequenceCommandPayload,
    UiBounds,
    build_envelope,
    decode_pfvf_frame,
    parse_pfdp_payload,
)
from phonefarm.simulator.agent import SimulatorWsAgent
from phonefarm.simulator.mobile_browser import (
    ChromiumCdpMobileBrowser,
    css_rect_to_device_bounds,
    device_point_to_css,
)
from websockets.asyncio.server import ServerConnection


class FakeCdpSession:
    """Deterministic in-memory CDP session mock verifying 360x800@3x mobile browser behavior."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.current_url: str = "about:blank"
        self.scroll_y: float = 0.0
        self.typed_chars: list[str] = []
        self.fake_jpeg: bytes = b"\xff\xd8\xff\xe0FAKE_JPEG_1080x2400\xff\xd9"
        self.dom_items: list[dict[str, Any]] = [
            {
                "tag": "h2",
                "rawId": "",
                "text": "New User Signup!",
                "desc": "",
                "clickable": False,
                "editable": False,
                "focused": False,
                "left": 20.0,
                "top": 120.0,
                "right": 340.0,
                "bottom": 152.0,
            },
            {
                "tag": "input",
                "rawId": "signup-email",
                "text": "",
                "desc": "Email Address",
                "clickable": True,
                "editable": True,
                "focused": True,
                "left": 24.0,
                "top": 210.0,
                "right": 336.0,
                "bottom": 254.0,
            },
            {
                "tag": "button",
                "rawId": "signup-button",
                "text": "Signup",
                "desc": "Signup",
                "clickable": True,
                "editable": False,
                "focused": False,
                "left": 24.0,
                "top": 270.0,
                "right": 140.0,
                "bottom": 312.0,
            },
        ]

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = params or {}
        self.calls.append((method, payload))

        if method == "Page.navigate":
            self.current_url = str(payload.get("url", "about:blank"))
            return {"frameId": "main-frame"}

        if method == "Page.captureScreenshot":
            return {"data": base64.b64encode(self.fake_jpeg).decode("ascii")}

        if method == "Input.insertText":
            ch = str(payload.get("text", ""))
            self.typed_chars.append(ch)
            self.dom_items[1]["text"] += ch
            return {}

        if method == "Input.dispatchKeyEvent":
            if payload.get("key") == "Backspace" and payload.get("type") in (
                "rawKeyDown",
                "keyDown",
            ):
                if self.typed_chars:
                    self.typed_chars.pop()
                cur_txt = str(self.dom_items[1]["text"])
                self.dom_items[1]["text"] = cur_txt[:-1]
            return {}

        if method == "Runtime.evaluate":
            expr = str(payload.get("expression", ""))
            if "document.readyState" in expr:
                return {"result": {"type": "string", "value": "complete"}}
            if "window.__pfScrollBy" in expr or "window.scrollBy" in expr:
                dy = float(payload.get("_test_dy", 0.0))
                if dy == 0.0 and "scrollBy(" in expr:
                    inner = expr.split("scrollBy(", 1)[1].split(")", 1)[0]
                    parts = [p.strip() for p in inner.split(",")]
                    if len(parts) >= 2:
                        dy = float(parts[1])
                self.scroll_y += dy
                return {"result": {"type": "number", "value": self.scroll_y}}
            if "__pfExtractDomHierarchy" in expr:
                return {
                    "result": {
                        "type": "object",
                        "value": {
                            "url": self.current_url,
                            "nodes": self.dom_items,
                        },
                    }
                }
            return {"result": {"type": "boolean", "value": True}}

        return {}

    async def close(self) -> None:
        return None


def test_coordinate_mapping_360x800_dpr3_to_1080x2400() -> None:
    bounds = css_rect_to_device_bounds(24.0, 210.0, 336.0, 254.0)
    assert bounds == UiBounds(left=72, top=630, right=1008, bottom=762)

    # Offscreen element below 800 CSS px viewport returns None
    assert css_rect_to_device_bounds(20.0, 820.0, 300.0, 860.0) is None

    cx, cy = device_point_to_css(540.0, 696.0)
    assert cx == pytest.approx(180.0)
    assert cy == pytest.approx(232.0)


async def test_chromium_cdp_mobile_browser_navigation_dom_motorics_and_pfvf() -> None:
    fake_cdp = FakeCdpSession()
    browser = ChromiumCdpMobileBrowser(session_factory=lambda: _async_return(fake_cdp))

    await browser.open_url("https://automationexercise.com/login")
    called_methods = [m for m, _ in fake_cdp.calls]
    assert "Emulation.setDeviceMetricsOverride" in called_methods
    assert "Emulation.setUserAgentOverride" in called_methods
    assert "Network.setBlockedURLs" in called_methods
    assert "Page.navigate" in called_methods

    ua_calls = [p for m, p in fake_cdp.calls if m == "Emulation.setUserAgentOverride"]
    assert "HeadlessChrome" not in ua_calls[0]["userAgent"]
    assert "Pixel 10" in ua_calls[0]["userAgent"]

    hierarchy = await browser.get_hierarchy()
    assert hierarchy.package_name == "com.android.chrome"
    assert hierarchy.activity_name == "https://automationexercise.com/login"
    assert len(hierarchy.nodes) == 3

    email_node = hierarchy.nodes[1]
    assert email_node.resource_id == "com.android.chrome:id/signup-email"
    assert email_node.content_desc == "Email Address"
    assert email_node.editable is True
    assert email_node.bounds == UiBounds(left=72, top=630, right=1008, bottom=762)

    # Tap inside email field in 1080x2400 space -> dispatches mouse press/release at (180, 232) CSS
    tap_cmd = TouchPathCommandPayload(
        gesture_kind="tap",
        points=[
            TouchPoint(t_offset_ms=0, x=540.0, y=696.0),
            TouchPoint(t_offset_ms=55, x=540.0, y=696.0),
        ],
    )
    await browser.apply_touch_path(tap_cmd)
    mouse_presses = [
        p
        for m, p in fake_cdp.calls
        if m == "Input.dispatchMouseEvent" and p.get("type") == "mousePressed"
    ]
    assert len(mouse_presses) == 1
    assert mouse_presses[0]["x"] == pytest.approx(180.0)
    assert mouse_presses[0]["y"] == pytest.approx(232.0)

    # Human typing char-by-char + backspace correction
    for ch in "hi@test.ioX":
        await browser.type_char(ch)
    stay = await browser.press_key("backspace")
    assert stay is True
    assert "".join(fake_cdp.typed_chars) == "hi@test.io"

    # Bezier swipe UP on phone screen (1800 -> 600 device px) scrolls webpage DOWN (+400 CSS px)
    swipe_cmd = TouchPathCommandPayload(
        gesture_kind="swipe",
        points=[
            TouchPoint(t_offset_ms=0, x=540.0, y=1800.0),
            TouchPoint(t_offset_ms=120, x=546.0, y=1200.0),
            TouchPoint(t_offset_ms=260, x=542.0, y=600.0),
        ],
    )
    await browser.apply_touch_path(swipe_cmd)
    assert fake_cdp.scroll_y == pytest.approx(400.0)

    # PFVF binary JPEG frame output
    pfvf = await browser.render_pfvf_frame()
    decoded = decode_pfvf_frame(pfvf)
    assert decoded.codec == PfvfCodec.JPEG
    assert decoded.width == 1080
    assert decoded.height == 2400
    assert decoded.payload == fake_cdp.fake_jpeg

    await browser.close()


async def test_simulator_ws_agent_routes_chrome_url_to_mobile_browser_and_resets() -> None:
    fake_cdp = FakeCdpSession()
    browser = ChromiumCdpMobileBrowser(session_factory=lambda: _async_return(fake_cdp))
    received_frames: list[bytes] = []
    ack_results: list[AckResponsePayload] = []

    async def _server_handler(ws: ServerConnection) -> None:
        # 1. Hello + initial hierarchy + initial PFVF frame
        hello_raw = await ws.recv()
        assert isinstance(hello_raw, str)
        init_hier = await ws.recv()
        assert isinstance(init_hier, str)
        init_frame = await ws.recv()
        assert isinstance(init_frame, bytes)

        # 2. Send launch_app com.android.chrome with live URL
        launch_env = build_envelope(
            device_id="virtual-pixel10-01",
            msg_type=PfdpMessageType.COMMAND_APP_LAUNCH,
            payload=AppLaunchCommandPayload(
                package="com.android.chrome",
                screen_hint="https://automationexercise.com/login",
            ),
        )
        await ws.send(launch_env.model_dump_json())

        while True:
            msg = await ws.recv()
            if isinstance(msg, bytes):
                received_frames.append(msg)
            else:
                env = PfdpEnvelope.model_validate_json(msg)
                if env.type == PfdpMessageType.RESPONSE_ACK:
                    parsed = parse_pfdp_payload(env)
                    assert isinstance(parsed, AckResponsePayload)
                    ack_results.append(parsed)
                    break

        # 3. Type into browser over PFDP/1.0
        type_env = build_envelope(
            device_id="virtual-pixel10-01",
            msg_type=PfdpMessageType.COMMAND_INPUT_TYPE_SEQUENCE,
            payload=TypeSequenceCommandPayload(
                keystrokes=[
                    KeystrokeItem(char="a", delay_before_ms=0, hold_ms=40),
                    KeystrokeItem(char="b", delay_before_ms=0, hold_ms=40),
                ]
            ),
        )
        await ws.send(type_env.model_dump_json())
        while True:
            msg = await ws.recv()
            if isinstance(msg, str):
                env = PfdpEnvelope.model_validate_json(msg)
                if env.type == PfdpMessageType.RESPONSE_ACK:
                    break

        # 4. Reset device returns to Android Home screen
        reset_env = build_envelope(
            device_id="virtual-pixel10-01",
            msg_type=PfdpMessageType.COMMAND_DEVICE_RESET_STATE,
            payload=ResetStateCommandPayload(reason="operator_reset"),
        )
        await ws.send(reset_env.model_dump_json())
        while True:
            msg = await ws.recv()
            if isinstance(msg, str):
                env = PfdpEnvelope.model_validate_json(msg)
                if env.type == PfdpMessageType.RESPONSE_ACK:
                    parsed = parse_pfdp_payload(env)
                    assert isinstance(parsed, AckResponsePayload)
                    ack_results.append(parsed)
                    break

    async with websockets.serve(_server_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        agent = SimulatorWsAgent(
            server_ws_url=f"ws://127.0.0.1:{port}",
            device_id="virtual-pixel10-01",
            realtime_delays=False,
            delay_scale=0.0,
            mobile_browser=browser,
        )
        await agent.run_once()

    assert len(received_frames) >= 1
    assert decode_pfvf_frame(received_frames[0]).codec == PfvfCodec.JPEG
    assert ack_results[0].hierarchy is not None
    assert ack_results[0].hierarchy.package_name == "com.android.chrome"
    assert "".join(fake_cdp.typed_chars) == "ab"
    assert ack_results[-1].hierarchy is not None
    assert ack_results[-1].hierarchy.package_name == "com.google.android.apps.nexuslauncher"


async def _async_return(val: FakeCdpSession) -> FakeCdpSession:
    await asyncio.sleep(0)
    return val
