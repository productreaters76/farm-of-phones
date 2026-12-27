"""One-command launcher for PhoneFarm Core + Physical USB Smartphone (`/dev/uinput` + USB Net).

Automatically starts the zero-sudo USB Internet Relay (`127.0.0.1:10808` -> `eth9` on phone with
Wi-Fi strictly OFF and 0 BSSID leaks), runs a 24/7 background USB Hotplug Watchdog that detects
attached/re-plugged phones (`adb reverse` + static `arm64` Root daemon), and serves the Web
Dashboard (`127.0.0.1:8765` locally or `0.0.0.0:8765` on an autonomous Ubuntu 24 / Arch stand).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import shutil
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
from phonefarm.dal.physical.manager import PhysicalPhoneManager, SubprocessPhysicalAdb
from phonefarm.dal.physical.usb_network import UsbNetworkRelay


def _load_dotenv_if_present(dotenv_path: Path) -> None:
    if not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        clean_key = key.strip()
        clean_val = val.strip().strip('"').strip("'")
        if clean_key and clean_key not in os.environ:
            os.environ[clean_key] = clean_val


def _resolve_adb_binary(repo_root: Path) -> str:
    for candidate in (
        repo_root / "tools" / "platform-tools" / "adb",
        repo_root / "tmp" / "platform-tools" / "adb",
    ):
        if candidate.is_file():
            return str(candidate)
    sys_adb = shutil.which("adb")
    return sys_adb or "adb"


def _ensure_arm64_agent_binary(repo_root: Path) -> Path | None:
    prebuilt_tools_bin = repo_root / "tools" / "phonefarm-agent-arm64"
    tmp_build_bin = repo_root / "tmp" / "firmware_stallion" / "phonefarm-agent-arm64"
    go_bin = shutil.which("go")
    agent_src = repo_root / "device_agent_android"
    if go_bin and (agent_src / "go.mod").is_file():
        tmp_build_bin.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                go_bin,
                "-C",
                str(agent_src),
                "build",
                "-o",
                str(tmp_build_bin),
                "./cmd/phonefarm-agent",
            ],
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(Path.home()),
                "GOOS": "linux",
                "GOARCH": "arm64",
                "CGO_ENABLED": "0",
            },
            check=True,
        )
        return tmp_build_bin
    for candidate in (prebuilt_tools_bin, tmp_build_bin):
        if candidate.is_file():
            return candidate
    return None


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    _load_dotenv_if_present(repo_root / ".env")
    env_settings = CoreSettings.from_env()
    parser = argparse.ArgumentParser(description="Run PhoneFarm Dashboard with Physical Phone")
    parser.add_argument("--host", default=env_settings.bind_host)
    parser.add_argument("--port", type=int, default=env_settings.port)
    parser.add_argument("--usb-net-port", type=int, default=10808)
    parser.add_argument(
        "--hotplug-interval",
        type=float,
        default=3.0,
        help="USB hotplug & auto-recovery polling interval in seconds (default: 3.0)",
    )
    parser.add_argument(
        "--no-usb-internet",
        action="store_true",
        help="Disable USB Ethernet internet tunnel (use SIM card or offline mode instead)",
    )
    args = parser.parse_args()

    settings = env_settings.model_copy(update={"bind_host": args.host, "port": args.port})
    adb_bin = _resolve_adb_binary(repo_root)
    agent_arm64 = _ensure_arm64_agent_binary(repo_root)
    enable_usb_net = not args.no_usb_internet

    @asynccontextmanager
    async def _lifespan(app_obj: FastAPI) -> AsyncIterator[None]:
        usb_relay: UsbNetworkRelay | None = None
        relay_port = args.usb_net_port
        if enable_usb_net:
            usb_relay = UsbNetworkRelay(host="127.0.0.1", port=args.usb_net_port)
            relay_port = await usb_relay.start()

        reg = app_obj.state.registry
        adb = SubprocessPhysicalAdb(adb_binary=adb_bin)
        mgr = PhysicalPhoneManager(registry=reg, adb=adb)
        reg.register_provider(mgr)

        stop_event = asyncio.Event()
        watchdog_task = asyncio.create_task(
            mgr.run_usb_hotplug_loop(
                agent_binary_arm64=agent_arm64,
                server_ws_url=f"ws://127.0.0.1:{args.port}/ws/device",
                agent_token=settings.agent_token,
                use_usb_reverse=True,
                reverse_port=args.port,
                enable_usb_internet=enable_usb_net,
                usb_net_relay_port=relay_port,
                poll_interval_sec=args.hotplug_interval,
                stop_event=stop_event,
            )
        )
        try:
            yield
        finally:
            stop_event.set()
            watchdog_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watchdog_task
            await mgr.shutdown()
            if usb_relay is not None:
                await usb_relay.stop()

    app = create_app(
        scenarios_dir=repo_root / "scenarios",
        services_dir=repo_root / "services",
        static_dir=repo_root / "frontend" / "dist",
        apps_dir=repo_root / "apps",
        settings=settings,
        lifespan=_lifespan,
    )
    net_label = (
        f"ВКЛЮЧЕН (eth9 TRANSPORT_ETHERNET -> USB 127.0.0.1:{args.usb_net_port}, Wi-Fi OFF)"
        if enable_usb_net
        else "ВЫКЛЮЧЕН"
    )
    poll_label = f"АКТИВЕН (опрос каждые {args.hotplug_interval:.1f} с)"
    print(f"\n[PhoneFarm Physical] Веб-дашборд: http://{args.host}:{args.port}")
    print(f"[PhoneFarm Physical] USB Hotplug Watchdog: {poll_label}")
    print(f"[PhoneFarm Physical] Безопасный USB-интернет: {net_label}\n")
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
