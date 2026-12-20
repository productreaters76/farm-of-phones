"""Async PFDP/1.0 WebSocket client agent for the container/local VirtualAndroidSimulator."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import time

import websockets
from websockets.asyncio.client import ClientConnection

from phonefarm.domain.pfdp import (
    AckResponsePayload,
    AppLaunchCommandPayload,
    DeviceHeartbeatPayload,
    KeyEventCommandPayload,
    PfdpEnvelope,
    PfdpMessageType,
    RequestHierarchyCommandPayload,
    ResetStateCommandPayload,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    build_envelope,
    parse_pfdp_payload,
)
from phonefarm.simulator.device_state import VirtualAndroidStateMachine

logger = logging.getLogger(__name__)


class SimulatorWsAgent:
    """Connects VirtualAndroidStateMachine to Core `/ws/device` over PFDP/1.0."""

    def __init__(
        self,
        *,
        server_ws_url: str,
        device_id: str = "sim-pixel7-01",
        device_model: str = "",
        realtime_delays: bool = True,
        delay_scale: float = 1.0,
        agent_token: str = "",
    ) -> None:
        self.server_ws_url = server_ws_url
        self.state = VirtualAndroidStateMachine(device_id=device_id)
        self.device_model = device_model.strip()
        self.realtime_delays = realtime_delays
        self.delay_scale = max(0.0, delay_scale)
        self.agent_token = agent_token
        self._stop_event = asyncio.Event()
        self._started_monotonic = time.monotonic()

    def stop(self) -> None:
        self._stop_event.set()

    async def _send_state_snapshot(self, ws: ClientConnection) -> None:
        hierarchy = self.state.get_hierarchy()
        h_env = build_envelope(
            device_id=self.state.device_id,
            msg_type=PfdpMessageType.EVENT_SCREEN_HIERARCHY,
            payload=hierarchy,
        )
        await ws.send(h_env.model_dump_json())
        await ws.send(self.state.render_pfvf_frame())

    async def _heartbeat_loop(self, ws: ClientConnection) -> None:
        while not self._stop_event.is_set():
            await asyncio.sleep(5.0)
            hb = DeviceHeartbeatPayload(
                battery_level=88,
                current_package=self.state.current_package,
                uptime_sec=int(time.monotonic() - self._started_monotonic),
            )
            env = build_envelope(
                device_id=self.state.device_id,
                msg_type=PfdpMessageType.EVENT_DEVICE_HEARTBEAT,
                payload=hb,
            )
            await ws.send(env.model_dump_json())

    async def _handle_command(self, ws: ClientConnection, raw_msg: str) -> None:
        t0 = time.monotonic()
        env = PfdpEnvelope.model_validate_json(raw_msg)
        parsed = parse_pfdp_payload(env)

        if isinstance(parsed, AppLaunchCommandPayload):
            self.state.launch_app(parsed.package, parsed.screen_hint)
            await ws.send(self.state.render_pfvf_frame())

        elif isinstance(parsed, RequestHierarchyCommandPayload):
            pass

        elif isinstance(parsed, TouchPathCommandPayload):
            total_gesture_ms = parsed.points[-1].t_offset_ms - parsed.points[0].t_offset_ms
            if self.realtime_delays and total_gesture_ms > 0:
                await asyncio.sleep((total_gesture_ms * self.delay_scale) / 1000.0)
            self.state.apply_touch_path(parsed)
            await ws.send(self.state.render_pfvf_frame())

        elif isinstance(parsed, TypeSequenceCommandPayload):
            for ks in parsed.keystrokes:
                if self.realtime_delays and ks.delay_before_ms > 0:
                    await asyncio.sleep((ks.delay_before_ms * self.delay_scale) / 1000.0)
                self.state.append_char(ks.char)
                if self.realtime_delays:
                    await ws.send(self.state.render_pfvf_frame())
            if not self.realtime_delays:
                await ws.send(self.state.render_pfvf_frame())

        elif isinstance(parsed, KeyEventCommandPayload):
            if parsed.key == "home":
                self.state.reset()
            await ws.send(self.state.render_pfvf_frame())

        elif isinstance(parsed, ResetStateCommandPayload):
            self.state.reset()
            await ws.send(self.state.render_pfvf_frame())

        dur_ms = int((time.monotonic() - t0) * 1000)
        ack = AckResponsePayload(
            correlation_id=env.msg_id,
            status="ok",
            duration_ms=dur_ms,
            hierarchy=self.state.get_hierarchy(),
        )
        ack_env = build_envelope(
            device_id=self.state.device_id,
            msg_type=PfdpMessageType.RESPONSE_ACK,
            payload=ack,
        )
        await ws.send(ack_env.model_dump_json())

    async def run_once(self) -> None:
        headers: dict[str, str] = {}
        if self.agent_token:
            headers["Authorization"] = f"Bearer {self.agent_token}"
        async with websockets.connect(
            self.server_ws_url,
            max_size=8 * 1024 * 1024,
            additional_headers=headers,
        ) as ws:
            hello_payload = self.state.build_hello()
            if self.device_model:
                hello_payload = hello_payload.model_copy(update={"model": self.device_model})
            elif "pixel10" in self.state.device_id.lower():
                hello_payload = hello_payload.model_copy(
                    update={"model": "Google Pixel 10 (Phone-Free Android 16)", "android_version": "16"}
                )
            hello_env = build_envelope(
                device_id=self.state.device_id,
                msg_type=PfdpMessageType.EVENT_DEVICE_HELLO,
                payload=hello_payload,
            )
            await ws.send(hello_env.model_dump_json())
            await self._send_state_snapshot(ws)

            hb_task = asyncio.create_task(self._heartbeat_loop(ws))
            try:
                async for message in ws:
                    if self._stop_event.is_set():
                        break
                    if isinstance(message, str):
                        await self._handle_command(ws, message)
            finally:
                hb_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await hb_task

    async def run_forever(self, reconnect_delay_sec: float = 1.5) -> None:
        while not self._stop_event.is_set():
            try:
                await self.run_once()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Simulator WS disconnected (%s); retrying in %.1fs", exc, reconnect_delay_sec)
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=reconnect_delay_sec)
                except TimeoutError:
                    continue


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="PhoneFarm Virtual Android 15 PFDP/1.0 Simulator")
    parser.add_argument(
        "--server-url",
        default=os.environ.get("PHONEFARM_SERVER_WS_URL", "ws://127.0.0.1:8000/ws/device"),
    )
    parser.add_argument(
        "--device-id",
        default=os.environ.get("PHONEFARM_DEVICE_ID", "sim-pixel7-01"),
    )
    parser.add_argument(
        "--device-model",
        default=os.environ.get("PHONEFARM_DEVICE_MODEL", ""),
    )
    parser.add_argument(
        "--delay-scale",
        type=float,
        default=float(os.environ.get("PHONEFARM_DELAY_SCALE", "1.0")),
    )
    args = parser.parse_args()

    agent = SimulatorWsAgent(
        server_ws_url=args.server_url,
        device_id=args.device_id,
        device_model=args.device_model,
        realtime_delays=args.delay_scale > 0.0,
        delay_scale=args.delay_scale,
        agent_token=os.environ.get("PHONEFARM_AGENT_TOKEN", "").strip(),
    )
    asyncio.run(agent.run_forever())


if __name__ == "__main__":
    main()
