"""PFDP/1.0 WebSocket DeviceDriver connecting remote/simulated phone agents to Core."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from pydantic import BaseModel

from phonefarm.dal.base import DeviceDriver, DriverKind
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    AppCheckInstalledCommandPayload,
    AppLaunchCommandPayload,
    AppStopCommandPayload,
    DeviceHeartbeatPayload,
    DeviceHelloPayload,
    KeyEventCommandPayload,
    PfdpEnvelope,
    PfdpMessageType,
    RequestHierarchyCommandPayload,
    ResetStateCommandPayload,
    ScreenHierarchyPayload,
    SystemKeyName,
    TouchFeedbackEventPayload,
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
        """Process incoming PFDP/1.0 telemetry, UI hierarchy, touch feedback, or ACK."""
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
        elif isinstance(parsed, TouchFeedbackEventPayload):
            step_suffix = f":{parsed.key_label}" if parsed.key_label else ""
            self._registry.publish_event(
                {
                    "event": "run.step.motorics",
                    "run_id": "gboard",
                    "device_id": self.device_id,
                    "step_id": f"gboard_key{step_suffix}",
                    "gesture_kind": parsed.gesture_kind,
                    "fitts_delay_ms": parsed.fitts_delay_ms,
                    "target_bounds": (
                        parsed.target_bounds.model_dump()
                        if parsed.target_bounds is not None
                        else None
                    ),
                    "points": [p.model_dump() for p in parsed.points],
                }
            )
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
        *,
        timeout_sec: float | None = None,
    ) -> AckResponsePayload:
        env = build_envelope(device_id=self.device_id, msg_type=msg_type, payload=payload)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[AckResponsePayload] = loop.create_future()
        self._pending_acks[env.msg_id] = fut
        effective_timeout = timeout_sec if timeout_sec is not None else self._command_timeout_sec
        try:
            await self._send_text(env.model_dump_json())
            ack = await asyncio.wait_for(fut, timeout=effective_timeout)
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

    async def stop_app(self, package: str, clear_data: bool = False) -> AckResponsePayload:
        return await self._send_command(
            PfdpMessageType.COMMAND_APP_STOP,
            AppStopCommandPayload(package=package, clear_data=clear_data),
        )

    async def check_app_installed(self, package: str) -> bool:
        ack = await self._send_command(
            PfdpMessageType.COMMAND_APP_CHECK_INSTALLED,
            AppCheckInstalledCommandPayload(package=package),
        )
        if ack.package_installed is not None:
            return ack.package_installed
        return True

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
        adaptive_timeout = max(
            self._command_timeout_sec,
            12.0 + len(sequence.keystrokes) * 0.65,
        )
        return await self._send_command(
            PfdpMessageType.COMMAND_INPUT_TYPE_SEQUENCE,
            sequence,
            timeout_sec=adaptive_timeout,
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
