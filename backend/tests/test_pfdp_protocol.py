"""Unit tests for PFDP/1.0 JSON envelopes, typed payloads, and PFVF binary video frames."""

from __future__ import annotations

import pytest
from phonefarm.domain.pfdp import (
    PFDP_VERSION,
    AckResponsePayload,
    DeviceHelloPayload,
    PfdpEnvelope,
    PfdpMessageType,
    PfvfCodec,
    PfvfDecodeError,
    ScreenHierarchyPayload,
    ScreenInfo,
    TouchFeedbackEventPayload,
    TouchPathCommandPayload,
    TouchPoint,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
    build_envelope,
    decode_pfvf_frame,
    encode_pfvf_frame,
    parse_pfdp_payload,
)
from pydantic import ValidationError


def test_device_hello_envelope_roundtrip() -> None:
    hello = DeviceHelloPayload(
        model="Google Pixel 7 (Simulated)",
        android_version="15",
        screen=ScreenInfo(width=1080, height=2400, density_dpi=420),
        capabilities=["uinput_touch", "ui_hierarchy", "mjpeg_stream"],
        root_provider="KernelSU-Next+SUSFS",
        battery_level=86,
        current_package="com.android.settings",
    )
    env = build_envelope(
        device_id="sim-pixel7-01",
        msg_type=PfdpMessageType.EVENT_DEVICE_HELLO,
        payload=hello,
    )
    raw_json = env.model_dump_json()
    restored = PfdpEnvelope.model_validate_json(raw_json)

    assert restored.protocol == PFDP_VERSION
    assert restored.device_id == "sim-pixel7-01"
    assert restored.type == PfdpMessageType.EVENT_DEVICE_HELLO

    parsed = parse_pfdp_payload(restored)
    assert isinstance(parsed, DeviceHelloPayload)
    assert parsed.screen.width == 1080
    assert parsed.screen.height == 2400
    assert "uinput_touch" in parsed.capabilities


def test_screen_hierarchy_and_bounds_geometry() -> None:
    bounds = UiBounds(left=64, top=1980, right=460, bottom=2110)
    assert bounds.width == 396
    assert bounds.height == 130
    assert bounds.center == (262.0, 2045.0)
    assert bounds.contains(262.0, 2045.0)
    assert not bounds.contains(10.0, 10.0)

    hierarchy = ScreenHierarchyPayload(
        package_name="com.google.android.gms",
        activity_name=".auth.uiflows.addaccount.AccountIntroActivity",
        nodes=[
            UiNode(
                node_id="n_14",
                class_name="android.widget.Button",
                resource_id="com.google.android.gms:id/sud_navbar_next",
                text="Создать аккаунт",
                clickable=True,
                bounds=bounds,
            )
        ],
    )
    env = build_envelope(
        device_id="sim-pixel7-01",
        msg_type=PfdpMessageType.EVENT_SCREEN_HIERARCHY,
        payload=hierarchy,
    )
    parsed = parse_pfdp_payload(env)
    assert isinstance(parsed, ScreenHierarchyPayload)
    assert parsed.nodes[0].text == "Создать аккаунт"


def test_invalid_bounds_and_non_monotonic_touch_path_rejected() -> None:
    with pytest.raises(ValidationError):
        UiBounds(left=500, top=100, right=200, bottom=300)

    with pytest.raises(ValidationError):
        TouchPathCommandPayload(
            gesture_kind="tap",
            points=[
                TouchPoint(t_offset_ms=30, x=100, y=200, pressure=0.5),
                TouchPoint(t_offset_ms=10, x=101, y=201, pressure=0.0),
            ],
        )


def test_touch_path_type_sequence_and_ack_payloads() -> None:
    touch_cmd = TouchPathCommandPayload(
        gesture_kind="tap",
        points=[
            TouchPoint(t_offset_ms=0, x=248, y=2039, pressure=0.42, touch_major=11.2),
            TouchPoint(t_offset_ms=45, x=249, y=2041, pressure=0.78, touch_major=14.6),
            TouchPoint(t_offset_ms=82, x=250, y=2042, pressure=0.0, touch_major=0.0),
        ],
    )
    env_touch = build_envelope(
        device_id="sim-pixel7-01",
        msg_type=PfdpMessageType.COMMAND_INPUT_TOUCH_PATH,
        payload=touch_cmd,
    )
    assert isinstance(parse_pfdp_payload(env_touch), TouchPathCommandPayload)

    type_cmd = TypeSequenceCommandPayload.model_validate(
        {
            "keystrokes": [
                {"char": "A", "delay_before_ms": 120, "hold_ms": 60},
                {"char": "l", "delay_before_ms": 95, "hold_ms": 52},
            ]
        }
    )
    assert len(type_cmd.keystrokes) == 2

    ack = AckResponsePayload(correlation_id=env_touch.msg_id, status="ok", duration_ms=84)
    env_ack = build_envelope(
        device_id="sim-pixel7-01",
        msg_type=PfdpMessageType.RESPONSE_ACK,
        payload=ack,
    )
    parsed_ack = parse_pfdp_payload(env_ack)
    assert isinstance(parsed_ack, AckResponsePayload)
    assert parsed_ack.correlation_id == env_touch.msg_id


def test_touch_feedback_event_payload_roundtrip() -> None:
    feedback = TouchFeedbackEventPayload(
        gesture_kind="tap",
        key_label="q",
        fitts_delay_ms=88,
        target_bounds=UiBounds(left=5, top=1607, right=112, bottom=1774),
        points=[
            TouchPoint(t_offset_ms=0, x=58.4, y=1691.2, pressure=0.45, touch_major=11.0),
            TouchPoint(t_offset_ms=32, x=58.8, y=1691.5, pressure=0.81, touch_major=14.0),
            TouchPoint(t_offset_ms=58, x=58.9, y=1691.6, pressure=0.0, touch_major=0.0),
        ],
    )
    env = build_envelope(
        device_id="67031JEA321773",
        msg_type=PfdpMessageType.EVENT_INPUT_TOUCH_FEEDBACK,
        payload=feedback,
    )
    assert env.type.value == "event.input.touch_feedback"

    restored = parse_pfdp_payload(PfdpEnvelope.model_validate_json(env.model_dump_json()))
    assert isinstance(restored, TouchFeedbackEventPayload)
    assert restored.key_label == "q"
    assert restored.fitts_delay_ms == 88
    assert restored.target_bounds is not None
    assert restored.target_bounds.left == 5
    assert len(restored.points) == 3

    with pytest.raises(ValidationError):
        TouchFeedbackEventPayload(
            gesture_kind="tap",
            points=[
                TouchPoint(t_offset_ms=50, x=60, y=1690, pressure=0.6),
                TouchPoint(t_offset_ms=10, x=60, y=1690, pressure=0.0),
            ],
        )


def test_invalid_protocol_version_rejected() -> None:
    with pytest.raises(ValidationError):
        PfdpEnvelope.model_validate(
            {
                "protocol": "PFDP/9.9",
                "msg_id": "bad-1",
                "timestamp_ms": 1000,
                "device_id": "sim-1",
                "type": "event.device.heartbeat",
                "payload": {},
            }
        )


def test_pfvf_binary_frame_codec_roundtrip_and_errors() -> None:
    fake_jpeg = b"\xff\xd8\xff\xe0MOCK_JPEG_DATA\xff\xd9"
    encoded = encode_pfvf_frame(
        codec=PfvfCodec.JPEG,
        width=1080,
        height=2400,
        timestamp_ms=1797777600123,
        payload=fake_jpeg,
    )
    assert len(encoded) == 17 + len(fake_jpeg)
    assert encoded[:4] == b"PFVF"

    decoded = decode_pfvf_frame(encoded)
    assert decoded.codec == PfvfCodec.JPEG
    assert decoded.width == 1080
    assert decoded.height == 2400
    assert decoded.timestamp_ms == 1797777600123
    assert decoded.payload == fake_jpeg

    with pytest.raises(PfvfDecodeError):
        decode_pfvf_frame(b"SHORT")

    with pytest.raises(PfvfDecodeError):
        decode_pfvf_frame(b"XXXX" + encoded[4:])

    with pytest.raises(PfvfDecodeError):
        decode_pfvf_frame(b"PFVF\x99" + encoded[5:])
