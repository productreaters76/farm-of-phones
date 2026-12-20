"""Abstract DeviceDriver interface and DeviceSnapshot DTO for the Device Abstraction Layer."""

from __future__ import annotations

import abc
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict

from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    ScreenHierarchyPayload,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
)


class DeviceSnapshot(BaseModel):
    """Serializable summary of a connected device exposed to the operator dashboard."""

    model_config = ConfigDict(extra="forbid")

    device_id: str
    driver_kind: Literal["pfdp_ws", "adb"]
    info: DeviceHelloPayload
    connected_at_ms: int
    last_seen_ms: int
    online: bool = True


class DeviceDriver(abc.ABC):
    """Hardware-agnostic interface used by ScenarioRunner and Dashboard API."""

    def __init__(
        self,
        *,
        device_id: str,
        driver_kind: Literal["pfdp_ws", "adb"],
        hello: DeviceHelloPayload,
    ) -> None:
        self.device_id = device_id
        self.driver_kind: Literal["pfdp_ws", "adb"] = driver_kind
        self.info = hello
        now_ms = int(time.time() * 1000)
        self.connected_at_ms: int = now_ms
        self.last_seen_ms: int = now_ms
        self.latest_frame: bytes | None = None
        self.latest_hierarchy: ScreenHierarchyPayload | None = None

    def touch_seen(self) -> None:
        self.last_seen_ms = int(time.time() * 1000)

    def to_snapshot(self) -> DeviceSnapshot:
        return DeviceSnapshot(
            device_id=self.device_id,
            driver_kind=self.driver_kind,
            info=self.info,
            connected_at_ms=self.connected_at_ms,
            last_seen_ms=self.last_seen_ms,
            online=True,
        )

    @abc.abstractmethod
    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        """Launch target Android package or activity screen."""

    @abc.abstractmethod
    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        """Retrieve current normalized UI element tree from the device."""

    @abc.abstractmethod
    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        """Execute a biometric touch trajectory (tap, swipe, or long press)."""

    @abc.abstractmethod
    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        """Execute character-by-character human typing sequence."""

    @abc.abstractmethod
    async def reset_state(self) -> AckResponsePayload:
        """Reset device/simulator state to initial home screen."""

    @abc.abstractmethod
    async def close(self) -> None:
        """Release underlying transport resources."""
