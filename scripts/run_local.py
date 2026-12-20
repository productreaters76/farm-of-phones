"""One-command local launcher for PhoneFarm Core + Virtual Android 15 Simulator + Web Dashboard."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn

from phonefarm.api.app import create_app
from phonefarm.simulator.agent import SimulatorWsAgent


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PhoneFarm Dashboard + Virtual Simulator locally")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--device-id", default="sim-pixel7-01")
    parser.add_argument("--delay-scale", type=float, default=0.35)
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    scenarios_dir = repo_root / "scenarios"
    static_dir = repo_root / "frontend" / "dist"

    @asynccontextmanager
    async def _lifespan(_app: object) -> AsyncIterator[None]:
        sim = SimulatorWsAgent(
            server_ws_url=f"ws://127.0.0.1:{args.port}/ws/device",
            device_id=args.device_id,
            realtime_delays=args.delay_scale > 0.0,
            delay_scale=args.delay_scale,
        )

        async def _delayed_connect() -> None:
            await asyncio.sleep(0.35)
            await sim.run_forever(reconnect_delay_sec=1.0)

        sim_task = asyncio.create_task(_delayed_connect())
        try:
            yield
        finally:
            sim.stop()
            sim_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await sim_task

    app = create_app(scenarios_dir=scenarios_dir, static_dir=static_dir, lifespan=_lifespan)
    print(f"\n[PhoneFarm] Веб-дашборд доступен по адресу: http://{args.host}:{args.port}\n")
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
