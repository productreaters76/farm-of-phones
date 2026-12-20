"""Async unit tests for DeviceRegistry and PfdpWebSocketDriver (Phase 3.1)."""

from __future__ import annotations

import asyncio

from phonefarm.dal.registry import DeviceRegistry
from phonefarm.dal.ws_driver import PfdpWebSocketDriver
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    PfvfCodec,
    PfdpEnvelope,
    PfdpMessageType,
    ScreenHierarchyPayload,
    ScreenInfo,
    TouchPathCommandPayload,
    TouchPoint,
    UiBounds,
    UiNode,
    build_envelope,
    encode_pfvf_frame,
)


class _InMemoryWsTransport:
    """Bidirectional in-memory transport simulating FastAPI WebSocket for unit testing."""

    def __init__(self) -> None:
        self.sent_texts: list[str] = []
        self.closed: bool = False
        self._on_send_callback = None

    def set_responder(self, responder) -> None:  # type: ignore[no-untyped-def]
        self._on_send_callback = responder

    async def send_text(self, data: str) -> None:
        self.sent_texts.append(data)
        if self._on_send_callback is not None:
            await self._on_send_callback(data)

    async def close(self) -> None:
        self.closed = True


async def test_device_registry_and_pfdp_websocket_driver_command_ack_and_frames() -> None:
    registry = DeviceRegistry()
    transport = _InMemoryWsTransport()
    hello = DeviceHelloPayload(
        model="Google Pixel 7 (Simulated)",
        android_version="15",
        screen=ScreenInfo(width=1080, height=2400),
        capabilities=["uinput_touch", "ui_hierarchy", "svg_stream"],
    )
    driver = PfdpWebSocketDriver(
        device_id="sim-pixel7-01",
        hello=hello,
        send_text_fn=transport.send_text,
        close_fn=transport.close,
        registry=registry,
    )
    registry.register(driver)
    assert len(registry.list_devices()) == 1
    assert registry.get("sim-pixel7-01") is driver

    # Subscribe a dashboard client to binary PFVF video frames
    frame_queue = registry.subscribe_frames("sim-pixel7-01")
    raw_pfvf = encode_pfvf_frame(
        codec=PfvfCodec.SVG,
        width=1080,
        height=2400,
        payload=b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
    )
    driver.handle_incoming_binary(raw_pfvf)

    received_frame = await asyncio.wait_for(frame_queue.get(), timeout=1.0)
    assert received_frame == raw_pfvf
    assert driver.latest_frame == raw_pfvf

    # Configure simulated device agent auto-ACK responder
    sample_hierarchy = ScreenHierarchyPayload(
        package_name="com.android.settings",
        nodes=[
            UiNode(
                node_id="n_1",
                class_name="android.widget.Button",
                text="Создать аккаунт",
                clickable=True,
                bounds=UiBounds(left=100, top=1800, right=500, bottom=1950),
            )
        ],
    )

    async def _auto_respond(raw_text: str) -> None:
        cmd_env = PfdpEnvelope.model_validate_json(raw_text)
        ack = AckResponsePayload(
            correlation_id=cmd_env.msg_id,
            status="ok",
            duration_ms=42,
            hierarchy=sample_hierarchy,
        )
        ack_env = build_envelope(
            device_id="sim-pixel7-01",
            msg_type=PfdpMessageType.RESPONSE_ACK,
            payload=ack,
        )
        driver.handle_incoming_envelope(ack_env)

    transport.set_responder(_auto_respond)

    hierarchy = await driver.request_hierarchy()
    assert hierarchy.package_name == "com.android.settings"
    assert hierarchy.nodes[0].text == "Создать аккаунт"

    touch_ack = await driver.send_touch_path(
        TouchPathCommandPayload(
            gesture_kind="tap",
            points=[
                TouchPoint(t_offset_ms=0, x=250, y=1870, pressure=0.7),
                TouchPoint(t_offset_ms=65, x=251, y=1871, pressure=0.0, touch_major=0.0),
            ],
        )
    )
    assert touch_ack.status == "ok"
    assert touch_ack.duration_ms == 42

    registry.unsubscribe_frames("sim-pixel7-01", frame_queue)
    await registry.unregister("sim-pixel7-01")
    assert registry.get("sim-pixel7-01") is None
