"""Abstract DeviceDriver v1.2, DeviceProvider plugin contract, and DeviceSnapshot DTO."""

from __future__ import annotations

import abc
import time
import uuid
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict

from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    ScreenHierarchyPayload,
    SystemKeyName,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
)

DriverKind = Literal["pfdp_ws", "adb", "virtual", "physical"]


class DeviceSnapshot(BaseModel):
    """Serializable summary of a connected device exposed to the operator dashboard."""

    model_config = ConfigDict(extra="forbid")

    device_id: str
    driver_kind: DriverKind
    info: DeviceHelloPayload
    connected_at_ms: int
    last_seen_ms: int
    online: bool = True


class DeviceProvider(Protocol):
    """Frozen DAL plugin boundary for Track A (virtual) and Track B (physical)."""

    @property
    def provider_kind(self) -> Literal["virtual", "physical"]: ...

    def list_managed_device_ids(self) -> list[str]: ...

    async def shutdown(self) -> None: ...


@runtime_checkable
class ApkInstallerProvider(Protocol):
    """Optional capability on DeviceProvider for installing `.apk` packages onto a device."""

    async def install_apk(
        self,
        device_id: str,
        apk_path: Path,
        *,
        grant_permissions: bool = True,
    ) -> str: ...


class DeviceDriver(abc.ABC):
    """Hardware-agnostic interface used by ScenarioRunner and Dashboard API."""

    def __init__(
        self,
        *,
        device_id: str,
        driver_kind: DriverKind,
        hello: DeviceHelloPayload,
    ) -> None:
        self.device_id = device_id
        self.driver_kind: DriverKind = driver_kind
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

    async def stop_app(self, package: str, clear_data: bool = False) -> AckResponsePayload:
        """Force-stop target Android package (and optionally clear its state)."""
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=5,
        )

    async def check_app_installed(self, package: str) -> bool:
        """Return True if target Android package is currently installed on the device."""
        return True

    @abc.abstractmethod
    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        """Retrieve current normalized UI element tree from the device."""

    @abc.abstractmethod
    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        """Execute a biometric touch trajectory (tap, swipe, or long press)."""

    @abc.abstractmethod
    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        """Execute character-by-character human typing sequence."""

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        """Send a system navigation/action key (`back`, `enter`, `home`, `backspace`)."""
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=5,
        )

    @abc.abstractmethod
    async def reset_state(self) -> AckResponsePayload:
        """Reset device/simulator state to initial home screen."""

    @abc.abstractmethod
    async def close(self) -> None:
        """Release underlying transport resources."""
