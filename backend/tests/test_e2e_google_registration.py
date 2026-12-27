"""End-to-end TCP/HTTP/WebSocket test executing Google Account Registration over PFDP/1.0."""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
from pathlib import Path

import httpx
import uvicorn
import websockets

from phonefarm.api.app import create_app
from phonefarm.domain.pfdp import decode_pfvf_frame
from phonefarm.simulator.agent import SimulatorWsAgent


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_full_e2e_google_registration_over_real_websockets_and_rest() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    scenarios_dir = Path(__file__).resolve().parent / "fixtures" / "legacy_scenarios"
    static_dir = repo_root / "frontend" / "dist"
    app = create_app(scenarios_dir=scenarios_dir, static_dir=static_dir)
    port = _find_free_port()

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())

    while not server.started:
        await asyncio.sleep(0.02)

    sim_agent = SimulatorWsAgent(
        server_ws_url=f"ws://127.0.0.1:{port}/ws/device",
        device_id="sim-pixel7-e2e",
        realtime_delays=False,
        delay_scale=0.0,
    )
    sim_task = asyncio.create_task(sim_agent.run_forever(reconnect_delay_sec=0.2))

    try:
        base_url = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
            if (static_dir / "index.html").is_file():
                spa_resp = await client.get("/")
                assert spa_resp.status_code == 200
                assert "PhoneFarm" in spa_resp.text

            # Wait for simulator registration over /ws/device
            devices = []
            for _ in range(50):
                resp = await client.get("/api/devices")
                assert resp.status_code == 200
                devices = resp.json()
                if any(d["device_id"] == "sim-pixel7-e2e" for d in devices):
                    break
                await asyncio.sleep(0.04)
            assert any(d["device_id"] == "sim-pixel7-e2e" for d in devices)

            # Verify scenario catalog includes google_account_registration
            scen_resp = await client.get("/api/scenarios")
            assert scen_resp.status_code == 200
            scenarios_list = scen_resp.json()
            assert any(s["id"] == "google_account_registration" for s in scenarios_list)

            # Connect a dashboard WebSocket client to receive binary PFVF frames & motorics events
            received_binary_frames: list[bytes] = []
            received_motorics_events: list[dict[str, object]] = []
            completed_event = asyncio.Event()

            async with websockets.connect(
                f"ws://127.0.0.1:{port}/ws/dashboard?device_id=sim-pixel7-e2e",
                max_size=8 * 1024 * 1024,
            ) as dash_ws:

                async def _consume_dashboard() -> None:
                    async for msg in dash_ws:
                        if isinstance(msg, bytes):
                            received_binary_frames.append(msg)
                        elif isinstance(msg, str):
                            evt = json.loads(msg)
                            if evt.get("event") == "run.step.motorics":
                                received_motorics_events.append(evt)
                            elif (
                                evt.get("event") == "run.status"
                                and evt.get("status") in ("completed", "failed")
                            ):
                                completed_event.set()
                                break

                consumer_task = asyncio.create_task(_consume_dashboard())

                # Trigger Google Registration run with custom operator variables
                run_resp = await client.post(
                    "/api/runs",
                    json={
                        "device_id": "sim-pixel7-e2e",
                        "scenario_id": "google_account_registration",
                        "variables": {
                            "first_name": "Elena",
                            "last_name": "Volkova",
                            "desired_username": "elena.volkova.2026",
                        },
                        "delay_scale": 0.0,
                    },
                )
                assert run_resp.status_code == 200
                run_id = run_resp.json()["run_id"]

                await asyncio.wait_for(completed_event.wait(), timeout=8.0)
                consumer_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await consumer_task

                # Verify final run status via REST
                final_run = (await client.get(f"/api/runs/{run_id}")).json()
                assert final_run["status"] == "completed"
                assert final_run["current_step_index"] == 21
                assert final_run["total_steps"] == 21

                # Verify Dashboard received PFVF binary frames and motorics trajectories
                assert len(received_binary_frames) >= 5
                last_pfvf = decode_pfvf_frame(received_binary_frames[-1])
                assert last_pfvf.width == 1080
                assert last_pfvf.height == 2400
                assert b"elena.volkova.2026@gmail.com" in last_pfvf.payload
                assert len(received_motorics_events) >= 10
    finally:
        sim_agent.stop()
        sim_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await sim_task
        server.should_exit = True
        await asyncio.wait_for(server_task, timeout=5.0)
