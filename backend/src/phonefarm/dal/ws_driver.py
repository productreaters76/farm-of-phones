"""PFDP/1.0 WebSocket DeviceDriver connecting remote/simulated phone agents to Core."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from pydantic import BaseModel

from phonefarm.dal.base import DeviceDriver, DriverKind
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    AppLaunchCommandPayload,
    DeviceHeartbeatPayload,
    DeviceHelloPayload,
    KeyEventCommandPayload,
    PfdpEnvelope,
    PfdpMessageType,
    RequestHierarchyCommandPayload,
    ResetStateCommandPayload,
    ScreenHierarchyPayload,
    SystemKeyName,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    build_envelope,
    decode_pfvf_frame,
    parse_pfdp_payload,
)


class PfdpWebSocketDriver(DeviceDriver):
    """Bidirectional PFDP/1.0 driver over an active WebSocket connection."""

    def __init__(
        self,
        *,
        device_id: str,
        hello: DeviceHelloPayload,
        send_text_fn: Callable[[str], Awaitable[None]],
        close_fn: Callable[[], Awaitable[None]],
        registry: DeviceRegistry,
        driver_kind: DriverKind = "pfdp_ws",
        command_timeout_sec: float = 15.0,
    ) -> None:
        super().__init__(device_id=device_id, driver_kind=driver_kind, hello=hello)
        self._send_text = send_text_fn
        self._close_fn = close_fn
        self._registry = registry
        self._command_timeout_sec = command_timeout_sec
        self._pending_acks: dict[str, asyncio.Future[AckResponsePayload]] = {}

    def handle_incoming_binary(self, raw_bytes: bytes) -> None:
        """Validate incoming PFVF frame header and broadcast to dashboard subscribers."""
        decode_pfvf_frame(raw_bytes)
        self._registry.publish_frame(self.device_id, raw_bytes)

    def handle_incoming_envelope(self, envelope: PfdpEnvelope) -> None:
        """Process incoming PFDP/1.0 telemetry, UI hierarchy, or command ACK."""
        self.touch_seen()
        parsed = parse_pfdp_payload(envelope)

        if isinstance(parsed, DeviceHeartbeatPayload):
            self.info.battery_level = parsed.battery_level
            if parsed.current_package:
                self.info.current_package = parsed.current_package
        elif isinstance(parsed, ScreenHierarchyPayload):
            self.latest_hierarchy = parsed
            if parsed.package_name:
                self.info.current_package = parsed.package_name
        elif isinstance(parsed, AckResponsePayload):
            if parsed.hierarchy is not None:
                self.latest_hierarchy = parsed.hierarchy
                if parsed.hierarchy.package_name:
                    self.info.current_package = parsed.hierarchy.package_name
            fut = self._pending_acks.pop(parsed.correlation_id, None)
            if fut is not None and not fut.done():
                fut.set_result(parsed)

    async def _send_command(
        self,
        msg_type: PfdpMessageType,
        payload: BaseModel,
    ) -> AckResponsePayload:
        env = build_envelope(device_id=self.device_id, msg_type=msg_type, payload=payload)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[AckResponsePayload] = loop.create_future()
        self._pending_acks[env.msg_id] = fut
        try:
            await self._send_text(env.model_dump_json())
            ack = await asyncio.wait_for(fut, timeout=self._command_timeout_sec)
        except Exception:
            self._pending_acks.pop(env.msg_id, None)
            raise

        if ack.status == "error":
            raise RuntimeError(
                ack.error_message or f"Device {self.device_id} returned error for {msg_type}"
            )
        return ack

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        return await self._send_command(
            PfdpMessageType.COMMAND_APP_LAUNCH,
            AppLaunchCommandPayload(package=package, screen_hint=screen_hint),
        )

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        ack = await self._send_command(
            PfdpMessageType.COMMAND_SCREEN_REQUEST_HIERARCHY,
            RequestHierarchyCommandPayload(include_invisible=False),
        )
        if ack.hierarchy is not None:
            self.latest_hierarchy = ack.hierarchy
            return ack.hierarchy
        if self.latest_hierarchy is not None:
            return self.latest_hierarchy
        return ScreenHierarchyPayload(package_name=self.info.current_package, nodes=[])

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        return await self._send_command(
            PfdpMessageType.COMMAND_INPUT_TOUCH_PATH,
            touch_path,
        )

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        return await self._send_command(
            PfdpMessageType.COMMAND_INPUT_TYPE_SEQUENCE,
            sequence,
        )

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        return await self._send_command(
            PfdpMessageType.COMMAND_INPUT_KEY_EVENT,
            KeyEventCommandPayload(key=key),
        )

    async def reset_state(self) -> AckResponsePayload:
        return await self._send_command(
            PfdpMessageType.COMMAND_DEVICE_RESET_STATE,
            ResetStateCommandPayload(reason="operator_reset"),
        )

    async def close(self) -> None:
        for fut in self._pending_acks.values():
            if not fut.done():
                fut.cancel()
        self._pending_acks.clear()
        await self._close_fn()
