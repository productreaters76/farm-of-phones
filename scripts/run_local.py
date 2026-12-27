"""One-command launcher for PhoneFarm Core + Virtual Android 15 Simulator + Web Dashboard.

Supports both local developer laptop (`127.0.0.1`) and headless Wi-Fi / LAN stands (`0.0.0.0`),
automatically connecting to PostgreSQL (`PHONEFARM_DATABASE_URL` in `.env`).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.simulator.agent import SimulatorWsAgent


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    load_dotenv_into_environ(repo_root / ".env")
    env_settings = CoreSettings.from_env()
    parser = argparse.ArgumentParser(description="Run PhoneFarm Dashboard + Virtual Simulator")
    parser.add_argument("--host", default=env_settings.bind_host)
    parser.add_argument("--port", type=int, default=env_settings.port)
    parser.add_argument("--device-id", default="sim-pixel7-01")
    parser.add_argument("--delay-scale", type=float, default=0.35)
    parser.add_argument(
        "--no-sim",
        action="store_true",
        help="Run only Core Server without built-in simulator (for physical/virtual stand)",
    )
    args = parser.parse_args()

    settings = env_settings.model_copy(update={"bind_host": args.host, "port": args.port})
    scenarios_dir = repo_root / "scenarios"
    static_dir = repo_root / "frontend" / "dist"

    @asynccontextmanager
    async def _lifespan(_app: object) -> AsyncIterator[None]:
        if args.no_sim:
            yield
            return

        sim = SimulatorWsAgent(
            server_ws_url=f"ws://127.0.0.1:{args.port}/ws/device",
            device_id=args.device_id,
            realtime_delays=args.delay_scale > 0.0,
            delay_scale=args.delay_scale,
            agent_token=settings.agent_token,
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

    app = create_app(
        scenarios_dir=scenarios_dir,
        static_dir=static_dir,
        settings=settings,
        lifespan=_lifespan,
    )
    print(
        f"\n[PhoneFarm] Узел «{settings.node_label}» — Веб-дашборд доступен: "
        f"http://{args.host}:{args.port} (DB: {app.state.entity_vault.backend_kind})\n"
    )
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
