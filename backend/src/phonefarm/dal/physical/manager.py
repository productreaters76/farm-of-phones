"""PhysicalPhoneManager provisioning USB / Stand / OTG-RJ45 physical phones (Track B & B.2)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import shlex
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from phonefarm.dal.registry import DeviceRegistry

_LOGGER = logging.getLogger(__name__)
_LEVEL_RE = re.compile(r"^\s*level:\s*(\d+)", re.MULTILINE)
_TEMP_RE = re.compile(r"^\s*temperature:\s*(\d+)", re.MULTILINE)
_REMOTE_AGENT_PATH = "/data/adb/phonefarm/phonefarm-agent"


@dataclass(frozen=True, slots=True)
class BatteryHealthSnapshot:
    serial: str
    level: int
    temperature_celsius: float
    overheated: bool


class PhysicalAdbTransport(Protocol):
    """Host ADB CLI wrapper used only during physical phone provisioning & health checks."""

    async def run_host_adb(self, *args: str) -> str: ...


class SubprocessPhysicalAdb:
    def __init__(self, adb_binary: str = "adb") -> None:
        self._adb_binary = adb_binary

    async def run_host_adb(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            self._adb_binary,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Physical ADB provisioning command failed ({args}): {err}")
        return stdout.decode("utf-8", errors="replace")


class PhysicalPhoneManager:
    """DeviceProvider deploying static arm64 on-device Root agent & APKs to physical smartphones."""

    def __init__(
        self,
        *,
        registry: DeviceRegistry,
        adb: PhysicalAdbTransport | None = None,
    ) -> None:
        self._registry = registry
        self._adb: PhysicalAdbTransport = adb or SubprocessPhysicalAdb()
        self._managed_serials: set[str] = set()
        self._provisioned_at: dict[str, float] = {}
        self._seen_live_serials: set[str] = set()

    @property
    def provider_kind(self) -> Literal["virtual", "physical"]:
        return "physical"

    def list_managed_device_ids(self) -> list[str]:
        return sorted(self._managed_serials)

    async def discover_usb_serials(self) -> list[str]:
        raw = await self._adb.run_host_adb("devices")
        serials: list[str] = []
        for line in raw.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                serials.append(parts[0])
        return serials

    async def install_apk(
        self,
        device_id: str,
        apk_path: Path,
        *,
        grant_permissions: bool = True,
    ) -> str:
        """Install an `.apk` onto a physical USB smartphone with runtime permissions (`-g`)."""
        if not apk_path.is_file():
            raise FileNotFoundError(f"APK не найден: {apk_path}")
        serial = device_id[4:] if device_id.startswith("adb-") else device_id
        cmd_args: list[str] = ["-s", serial, "install", "-r"]
        if grant_permissions:
            cmd_args.append("-g")
        cmd_args.append(str(apk_path))
        out = await self._adb.run_host_adb(*cmd_args)
        self._managed_serials.add(serial)
        return out.strip()

    async def _setup_usb_reverse_and_launch(
        self,
        *,
        serial: str,
        server_ws_url: str,
        agent_token: str,
        use_usb_reverse: bool,
        reverse_port: int,
        enable_usb_internet: bool,
        usb_net_relay_port: int,
        restart_existing_only: bool = False,
    ) -> None:
        if use_usb_reverse:
            await self._adb.run_host_adb(
                "-s",
                serial,
                "reverse",
                f"tcp:{reverse_port}",
                f"tcp:{reverse_port}",
            )
            if enable_usb_internet:
                await self._adb.run_host_adb(
                    "-s",
                    serial,
                    "reverse",
                    f"tcp:{usb_net_relay_port}",
                    f"tcp:{usb_net_relay_port}",
                )

        token_arg = f" --token {shlex.quote(agent_token)}" if agent_token else ""
        usb_net_arg = (
            f" --usb-net-relay 127.0.0.1:{usb_net_relay_port}" if enable_usb_internet else ""
        )
        prefix = "killall phonefarm-agent 2>/dev/null || true; " if restart_existing_only else ""
        launch_cmd = (
            f"{prefix}nohup {_REMOTE_AGENT_PATH} "
            f"--server-url {shlex.quote(server_ws_url)} "
            f"--device-id {shlex.quote(serial)}"
            f"{token_arg}{usb_net_arg} >/data/adb/phonefarm/agent.log 2>&1 </dev/null &"
        )
        await self._adb.run_host_adb("-s", serial, "shell", f"su -c {shlex.quote(launch_cmd)}")
        self._managed_serials.add(serial)
        self._provisioned_at[serial] = time.monotonic()

    async def deploy_and_start_agent(
        self,
        *,
        serial: str,
        agent_binary_arm64: Path,
        server_ws_url: str = "ws://127.0.0.1:8765/ws/device",
        agent_token: str = "",
        use_usb_reverse: bool = True,
        reverse_port: int = 8765,
        enable_usb_internet: bool = False,
        usb_net_relay_port: int = 10808,
    ) -> None:
        """Deploy static arm64 `/dev/uinput` daemon onto a rooted smartphone."""
        if not agent_binary_arm64.is_file():
            raise FileNotFoundError(f"Статический arm64 агент не найден: {agent_binary_arm64}")

        await self._adb.run_host_adb(
            "-s", serial, "push", str(agent_binary_arm64), "/data/local/tmp/pf_agent"
        )
        install_cmd = (
            f"killall phonefarm-agent 2>/dev/null || true; "
            f"mkdir -p /data/adb/phonefarm && "
            f"rm -f {_REMOTE_AGENT_PATH} && "
            f"cp /data/local/tmp/pf_agent {_REMOTE_AGENT_PATH} && "
            f"chmod 755 {_REMOTE_AGENT_PATH} && "
            f"rm -f /data/local/tmp/pf_agent"
        )
        await self._adb.run_host_adb("-s", serial, "shell", f"su -c {shlex.quote(install_cmd)}")
        await self._setup_usb_reverse_and_launch(
            serial=serial,
            server_ws_url=server_ws_url,
            agent_token=agent_token,
            use_usb_reverse=use_usb_reverse,
            reverse_port=reverse_port,
            enable_usb_internet=enable_usb_internet,
            usb_net_relay_port=usb_net_relay_port,
            restart_existing_only=False,
        )

    async def ensure_usb_phone_connected(
        self,
        *,
        serial: str,
        agent_binary_arm64: Path | None = None,
        server_ws_url: str = "ws://127.0.0.1:8765/ws/device",
        agent_token: str = "",
        use_usb_reverse: bool = True,
        reverse_port: int = 8765,
        enable_usb_internet: bool = False,
        usb_net_relay_port: int = 10808,
        reconnect_grace_sec: float = 12.0,
    ) -> bool:
        """Ensure an attached USB smartphone has active reverse tunnels and PFDP/1.0 agent."""
        live_drv = self._registry.get(serial)
        if live_drv is not None:
            self._managed_serials.add(serial)
            self._seen_live_serials.add(serial)
            return False

        now = time.monotonic()
        last_prov = self._provisioned_at.get(serial)
        was_live = serial in self._seen_live_serials
        if was_live:
            self._seen_live_serials.discard(serial)
        elif last_prov is not None and (now - last_prov) < reconnect_grace_sec:
            return False

        if agent_binary_arm64 is not None and agent_binary_arm64.is_file():
            await self.deploy_and_start_agent(
                serial=serial,
                agent_binary_arm64=agent_binary_arm64,
                server_ws_url=server_ws_url,
                agent_token=agent_token,
                use_usb_reverse=use_usb_reverse,
                reverse_port=reverse_port,
                enable_usb_internet=enable_usb_internet,
                usb_net_relay_port=usb_net_relay_port,
            )
        else:
            await self._setup_usb_reverse_and_launch(
                serial=serial,
                server_ws_url=server_ws_url,
                agent_token=agent_token,
                use_usb_reverse=use_usb_reverse,
                reverse_port=reverse_port,
                enable_usb_internet=enable_usb_internet,
                usb_net_relay_port=usb_net_relay_port,
                restart_existing_only=True,
            )
        _LOGGER.info(
            "Provisioned physical USB smartphone %s (reverse=%s, usb_internet=%s:%s)",
            serial,
            reverse_port,
            enable_usb_internet,
            usb_net_relay_port,
        )
        return True

    async def poll_usb_hotplug_once(
        self,
        *,
        agent_binary_arm64: Path | None = None,
        server_ws_url: str = "ws://127.0.0.1:8765/ws/device",
        agent_token: str = "",
        use_usb_reverse: bool = True,
        reverse_port: int = 8765,
        enable_usb_internet: bool = False,
        usb_net_relay_port: int = 10808,
        reconnect_grace_sec: float = 12.0,
    ) -> list[str]:
        """Single USB hotplug scan tick handling detach cleanup and hot-attach provisioning."""
        attached = set(await self.discover_usb_serials())
        tracked = set(self._managed_serials) | set(self._provisioned_at)
        for gone in sorted(tracked - attached):
            self._managed_serials.discard(gone)
            self._provisioned_at.pop(gone, None)
            self._seen_live_serials.discard(gone)
            stale = self._registry.get(gone)
            if stale is not None and stale.driver_kind == "physical":
                await self._registry.unregister(gone)
            _LOGGER.info("USB smartphone %s unplugged; cleared hotplug state", gone)

        for serial in sorted(attached):
            try:
                await self.ensure_usb_phone_connected(
                    serial=serial,
                    agent_binary_arm64=agent_binary_arm64,
                    server_ws_url=server_ws_url,
                    agent_token=agent_token,
                    use_usb_reverse=use_usb_reverse,
                    reverse_port=reverse_port,
                    enable_usb_internet=enable_usb_internet,
                    usb_net_relay_port=usb_net_relay_port,
                    reconnect_grace_sec=reconnect_grace_sec,
                )
            except Exception as exc:
                _LOGGER.warning("USB hotplug provisioning failed for %s: %s", serial, exc)

        return sorted(attached)

    async def run_usb_hotplug_loop(
        self,
        *,
        agent_binary_arm64: Path | None = None,
        server_ws_url: str = "ws://127.0.0.1:8765/ws/device",
        agent_token: str = "",
        use_usb_reverse: bool = True,
        reverse_port: int = 8765,
        enable_usb_internet: bool = False,
        usb_net_relay_port: int = 10808,
        poll_interval_sec: float = 3.0,
        reconnect_grace_sec: float = 12.0,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        """Background 24/7 USB hotplug & reverse tunnel auto-recovery loop."""
        while stop_event is None or not stop_event.is_set():
            try:
                await self.poll_usb_hotplug_once(
                    agent_binary_arm64=agent_binary_arm64,
                    server_ws_url=server_ws_url,
                    agent_token=agent_token,
                    use_usb_reverse=use_usb_reverse,
                    reverse_port=reverse_port,
                    enable_usb_internet=enable_usb_internet,
                    usb_net_relay_port=usb_net_relay_port,
                    reconnect_grace_sec=reconnect_grace_sec,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                _LOGGER.warning("USB hotplug scan failed (will retry): %s", exc)

            if stop_event is not None:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_sec)
            else:
                await asyncio.sleep(poll_interval_sec)

    async def read_battery_health(
        self,
        serial: str,
        overheat_threshold_c: float = 42.0,
    ) -> BatteryHealthSnapshot:
        out = await self._adb.run_host_adb("-s", serial, "shell", "dumpsys", "battery")
        lvl_match = _LEVEL_RE.search(out)
        tmp_match = _TEMP_RE.search(out)
        level = int(lvl_match.group(1)) if lvl_match else 0
        temp_c = (int(tmp_match.group(1)) / 10.0) if tmp_match else 25.0
        return BatteryHealthSnapshot(
            serial=serial,
            level=level,
            temperature_celsius=temp_c,
            overheated=temp_c >= overheat_threshold_c,
        )

    async def shutdown(self) -> None:
        self._managed_serials.clear()
        self._provisioned_at.clear()
        self._seen_live_serials.clear()
