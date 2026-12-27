"""PFDP/1.0 (PhoneFarm Device Protocol) JSON contracts and PFVF binary video frame codec."""

from __future__ import annotations

import struct
import time
import uuid
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PFDP_VERSION: Literal["PFDP/1.0"] = "PFDP/1.0"
PFVF_MAGIC = b"PFVF"
PFVF_HEADER_STRUCT = struct.Struct(">4sBHHQ")  # 4 + 1 + 2 + 2 + 8 = 17 bytes
PFVF_HEADER_SIZE = PFVF_HEADER_STRUCT.size

SystemKeyName = Literal["back", "enter", "home", "backspace"]


class PfdpMessageType(StrEnum):
    """Supported PFDP/1.0 message types between Core Server and Device Agent."""

    EVENT_DEVICE_HELLO = "event.device.hello"
    EVENT_DEVICE_HEARTBEAT = "event.device.heartbeat"
    EVENT_SCREEN_HIERARCHY = "event.screen.hierarchy"
    EVENT_INPUT_TOUCH_FEEDBACK = "event.input.touch_feedback"

    COMMAND_APP_LAUNCH = "command.app.launch"
    COMMAND_APP_STOP = "command.app.stop"
    COMMAND_APP_CHECK_INSTALLED = "command.app.check_installed"
    COMMAND_SCREEN_REQUEST_HIERARCHY = "command.screen.request_hierarchy"
    COMMAND_INPUT_TOUCH_PATH = "command.input.touch_path"
    COMMAND_INPUT_TYPE_SEQUENCE = "command.input.type_sequence"
    COMMAND_INPUT_KEY_EVENT = "command.input.key_event"
    COMMAND_DEVICE_RESET_STATE = "command.device.reset_state"

    RESPONSE_ACK = "response.ack"


class ScreenInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    density_dpi: int = Field(default=420, gt=0)


class DeviceHelloPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1)
    android_version: str = Field(min_length=1)
    screen: ScreenInfo
    capabilities: list[str] = Field(default_factory=list)
    root_provider: str | None = None
    battery_level: int = Field(default=100, ge=0, le=100)
    current_package: str = ""
    node_origin: str = "local"


class DeviceHeartbeatPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    battery_level: int = Field(default=100, ge=0, le=100)
    current_package: str = ""
    uptime_sec: int = Field(default=0, ge=0)


class UiBounds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    left: int
    top: int
    right: int
    bottom: int

    @model_validator(mode="after")
    def _validate_rectangle(self) -> UiBounds:
        if self.right < self.left or self.bottom < self.top:
            raise ValueError(f"Invalid UI bounds rectangle: {self}")
        return self

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2.0, (self.top + self.bottom) / 2.0)

    def contains(self, x: float, y: float) -> bool:
        return self.left <= x <= self.right and self.top <= y <= self.bottom


class UiNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1)
    class_name: str = Field(min_length=1)
    resource_id: str = ""
    text: str = ""
    content_desc: str = ""
    clickable: bool = False
    editable: bool = False
    focused: bool = False
    checked: bool = False
    bounds: UiBounds


class ScreenHierarchyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package_name: str = ""
    activity_name: str = ""
    nodes: list[UiNode] = Field(default_factory=list)


class TouchPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    t_offset_ms: int = Field(ge=0)
    x: float
    y: float
    pressure: float = Field(default=0.7, ge=0.0, le=1.0)
    touch_major: float = Field(default=12.0, ge=0.0)


class TouchPathCommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gesture_kind: Literal["tap", "swipe", "long_press"]
    points: list[TouchPoint] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_monotonic_timestamps(self) -> TouchPathCommandPayload:
        last_t = -1
        for point in self.points:
            if point.t_offset_ms < last_t:
                raise ValueError("TouchPoint timestamps must be monotonically non-decreasing")
            last_t = point.t_offset_ms
        return self


class TouchFeedbackEventPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gesture_kind: Literal["tap", "swipe", "long_press"] = "tap"
    key_label: str = ""
    fitts_delay_ms: int = Field(default=0, ge=0)
    target_bounds: UiBounds | None = None
    points: list[TouchPoint] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_monotonic_timestamps(self) -> TouchFeedbackEventPayload:
        last_t = -1
        for point in self.points:
            if point.t_offset_ms < last_t:
                raise ValueError("TouchPoint timestamps must be monotonically non-decreasing")
            last_t = point.t_offset_ms
        return self


class KeystrokeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    char: str = Field(min_length=1, max_length=1)
    delay_before_ms: int = Field(ge=0)
    hold_ms: int = Field(gt=0)


class TypeSequenceCommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keystrokes: list[KeystrokeItem] = Field(min_length=1)


class KeyEventCommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: SystemKeyName


class AppLaunchCommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package: str = Field(min_length=1)
    screen_hint: str = ""
    intent_action: str = ""


class AppStopCommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package: str = Field(min_length=1)
    clear_data: bool = False


class AppCheckInstalledCommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    package: str = Field(min_length=1)


class RequestHierarchyCommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_invisible: bool = False


class ResetStateCommandPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = "operator_reset"


class AckResponsePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correlation_id: str = Field(min_length=1)
    status: Literal["ok", "error"]
    duration_ms: int = Field(default=0, ge=0)
    error_message: str | None = None
    hierarchy: ScreenHierarchyPayload | None = None
    package_installed: bool | None = None


PfdpPayloadModel = (
    DeviceHelloPayload
    | DeviceHeartbeatPayload
    | ScreenHierarchyPayload
    | TouchFeedbackEventPayload
    | AppLaunchCommandPayload
    | AppStopCommandPayload
    | AppCheckInstalledCommandPayload
    | RequestHierarchyCommandPayload
    | TouchPathCommandPayload
    | TypeSequenceCommandPayload
    | KeyEventCommandPayload
    | ResetStateCommandPayload
    | AckResponsePayload
)

_PAYLOAD_TYPE_MAP: dict[PfdpMessageType, type[BaseModel]] = {
    PfdpMessageType.EVENT_DEVICE_HELLO: DeviceHelloPayload,
    PfdpMessageType.EVENT_DEVICE_HEARTBEAT: DeviceHeartbeatPayload,
    PfdpMessageType.EVENT_SCREEN_HIERARCHY: ScreenHierarchyPayload,
    PfdpMessageType.EVENT_INPUT_TOUCH_FEEDBACK: TouchFeedbackEventPayload,
    PfdpMessageType.COMMAND_APP_LAUNCH: AppLaunchCommandPayload,
    PfdpMessageType.COMMAND_APP_STOP: AppStopCommandPayload,
    PfdpMessageType.COMMAND_APP_CHECK_INSTALLED: AppCheckInstalledCommandPayload,
    PfdpMessageType.COMMAND_SCREEN_REQUEST_HIERARCHY: RequestHierarchyCommandPayload,
    PfdpMessageType.COMMAND_INPUT_TOUCH_PATH: TouchPathCommandPayload,
    PfdpMessageType.COMMAND_INPUT_TYPE_SEQUENCE: TypeSequenceCommandPayload,
    PfdpMessageType.COMMAND_INPUT_KEY_EVENT: KeyEventCommandPayload,
    PfdpMessageType.COMMAND_DEVICE_RESET_STATE: ResetStateCommandPayload,
    PfdpMessageType.RESPONSE_ACK: AckResponsePayload,
}


class PfdpEnvelope(BaseModel):
    """Top-level JSON envelope for all control/telemetry messages in PFDP/1.0."""

    model_config = ConfigDict(extra="forbid")

    protocol: Literal["PFDP/1.0"] = PFDP_VERSION
    msg_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=1)
    timestamp_ms: int = Field(default_factory=lambda: int(time.time() * 1000), ge=0)
    device_id: str = Field(min_length=1)
    type: PfdpMessageType
    payload: dict[str, Any] = Field(default_factory=dict)


def build_envelope(
    *,
    device_id: str,
    msg_type: PfdpMessageType,
    payload: BaseModel | dict[str, Any],
    msg_id: str | None = None,
    timestamp_ms: int | None = None,
) -> PfdpEnvelope:
    payload_dict = payload.model_dump() if isinstance(payload, BaseModel) else payload
    expected_cls = _PAYLOAD_TYPE_MAP[msg_type]
    expected_cls.model_validate(payload_dict)
    return PfdpEnvelope(
        msg_id=msg_id or str(uuid.uuid4()),
        timestamp_ms=timestamp_ms if timestamp_ms is not None else int(time.time() * 1000),
        device_id=device_id,
        type=msg_type,
        payload=payload_dict,
    )


def parse_pfdp_payload(envelope: PfdpEnvelope) -> PfdpPayloadModel:
    model_cls = _PAYLOAD_TYPE_MAP[envelope.type]
    parsed = model_cls.model_validate(envelope.payload)
    assert isinstance(
        parsed,
        (
            DeviceHelloPayload,
            DeviceHeartbeatPayload,
            ScreenHierarchyPayload,
            TouchFeedbackEventPayload,
            AppLaunchCommandPayload,
            AppStopCommandPayload,
            AppCheckInstalledCommandPayload,
            RequestHierarchyCommandPayload,
            TouchPathCommandPayload,
            TypeSequenceCommandPayload,
            KeyEventCommandPayload,
            ResetStateCommandPayload,
            AckResponsePayload,
        ),
    )
    return parsed


class PfvfCodec(IntEnum):
    """Binary video frame codecs supported by PFVF."""

    JPEG = 0x01
    H264 = 0x02
    PNG = 0x03
    SVG = 0x04


class PfvfDecodeError(ValueError):
    """Raised when a binary WebSocket frame is not a valid PFVF frame."""


@dataclass(frozen=True, slots=True)
class PfvfFrame:
    codec: PfvfCodec
    width: int
    height: int
    timestamp_ms: int
    payload: bytes


def encode_pfvf_frame(
    *,
    codec: PfvfCodec,
    width: int,
    height: int,
    payload: bytes,
    timestamp_ms: int | None = None,
) -> bytes:
    if width <= 0 or width > 65535 or height <= 0 or height > 65535:
        raise ValueError(f"Invalid PFVF dimensions: {width}x{height}")
    if not payload:
        raise ValueError("PFVF payload cannot be empty")
    ts = timestamp_ms if timestamp_ms is not None else int(time.time() * 1000)
    header = PFVF_HEADER_STRUCT.pack(PFVF_MAGIC, int(codec), width, height, ts)
    return header + payload


def decode_pfvf_frame(raw: bytes) -> PfvfFrame:
    if len(raw) <= PFVF_HEADER_SIZE:
        raise PfvfDecodeError(f"Frame too short ({len(raw)} bytes); expected > {PFVF_HEADER_SIZE}")
    magic, codec_byte, width, height, timestamp_ms = PFVF_HEADER_STRUCT.unpack(
        raw[:PFVF_HEADER_SIZE]
    )
    if magic != PFVF_MAGIC:
        raise PfvfDecodeError(f"Invalid PFVF magic header: {magic!r}")
    try:
        codec = PfvfCodec(codec_byte)
    except ValueError as exc:
        raise PfvfDecodeError(f"Unsupported PFVF codec byte: 0x{codec_byte:02x}") from exc
    if width == 0 or height == 0:
        raise PfvfDecodeError("PFVF frame width and height must be positive")
    return PfvfFrame(
        codec=codec,
        width=width,
        height=height,
        timestamp_ms=timestamp_ms,
        payload=raw[PFVF_HEADER_SIZE:],
    )
