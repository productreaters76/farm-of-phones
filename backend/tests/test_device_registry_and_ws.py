"""Async unit tests for DeviceRegistry and PfdpWebSocketDriver (Phase 3.1 & Track 04.B)."""

from __future__ import annotations

import asyncio

from phonefarm.dal.registry import DeviceRegistry
from phonefarm.dal.ws_driver import PfdpWebSocketDriver
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    KeystrokeItem,
    PfdpEnvelope,
    PfdpMessageType,
    PfvfCodec,
    ScreenHierarchyPayload,
    ScreenInfo,
    TouchFeedbackEventPayload,
    TouchPathCommandPayload,
    TouchPoint,
    TypeSequenceCommandPayload,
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


async def test_pfdp_ws_driver_publishes_touch_feedback_motorics_and_scales_typing_timeout() -> None:
    registry = DeviceRegistry()
    transport = _InMemoryWsTransport()
    hello = DeviceHelloPayload(
        model="Pixel 10a",
        android_version="17",
        screen=ScreenInfo(width=1080, height=2424),
        capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap"],
    )
    driver = PfdpWebSocketDriver(
        device_id="67031JEA321773",
        hello=hello,
        send_text_fn=transport.send_text,
        close_fn=transport.close,
        registry=registry,
        command_timeout_sec=0.05,
    )
    event_queue = registry.subscribe_events()
    registry.register(driver)
    connected_evt = await asyncio.wait_for(event_queue.get(), timeout=1.0)
    assert connected_evt["event"] == "device.connected"

    feedback_env = build_envelope(
        device_id="67031JEA321773",
        msg_type=PfdpMessageType.EVENT_INPUT_TOUCH_FEEDBACK,
        payload=TouchFeedbackEventPayload(
            gesture_kind="tap",
            key_label="й",
            fitts_delay_ms=94,
            target_bounds=UiBounds(left=6, top=1607, right=103, bottom=1774),
            points=[
                TouchPoint(t_offset_ms=0, x=54.0, y=1690.0, pressure=0.52, touch_major=11.5),
                TouchPoint(t_offset_ms=48, x=54.4, y=1690.3, pressure=0.0, touch_major=0.0),
            ],
        ),
    )
    driver.handle_incoming_envelope(feedback_env)

    motorics_evt = await asyncio.wait_for(event_queue.get(), timeout=1.0)
    assert motorics_evt["event"] == "run.step.motorics"
    assert motorics_evt["device_id"] == "67031JEA321773"
    assert motorics_evt["gesture_kind"] == "tap"
    assert motorics_evt["fitts_delay_ms"] == 94
    assert motorics_evt["step_id"] == "gboard_key:й"
    assert motorics_evt["target_bounds"] == {
        "left": 6,
        "top": 1607,
        "right": 103,
        "bottom": 1774,
    }
    assert len(motorics_evt["points"]) == 2

    async def _delayed_typing_ack(raw_text: str) -> None:
        cmd_env = PfdpEnvelope.model_validate_json(raw_text)
        await asyncio.sleep(0.12)
        ack_env = build_envelope(
            device_id="67031JEA321773",
            msg_type=PfdpMessageType.RESPONSE_ACK,
            payload=AckResponsePayload(
                correlation_id=cmd_env.msg_id,
                status="ok",
                duration_ms=120,
            ),
        )
        driver.handle_incoming_envelope(ack_env)

    transport.set_responder(_delayed_typing_ack)
    ack = await driver.send_type_sequence(
        TypeSequenceCommandPayload(
            keystrokes=[
                KeystrokeItem(char=ch, delay_before_ms=80, hold_ms=50)
                for ch in "PhoneFarm"
            ]
        )
    )
    assert ack.status == "ok"
    registry.unsubscribe_events(event_queue)
