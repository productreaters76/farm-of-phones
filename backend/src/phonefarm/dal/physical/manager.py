"""PhysicalPhoneManager provisioning USB / Wi-Fi Stand / OTG-RJ45 physical phones (Track B)."""

from __future__ import annotations

import asyncio
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from phonefarm.dal.registry import DeviceRegistry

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
    """DeviceProvider deploying static arm64 on-device Root agent to physical smartphones."""

    def __init__(
        self,
        *,
        registry: DeviceRegistry,
        adb: PhysicalAdbTransport | None = None,
    ) -> None:
        self._registry = registry
        self._adb: PhysicalAdbTransport = adb or SubprocessPhysicalAdb()
        self._managed_serials: set[str] = set()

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

    async def deploy_and_start_agent(
        self,
        *,
        serial: str,
        agent_binary_arm64: Path,
        server_ws_url: str = "ws://127.0.0.1:8765/ws/device",
        agent_token: str = "",
        use_usb_reverse: bool = True,
        reverse_port: int = 8765,
    ) -> None:
        """Deploy static arm64 `/dev/uinput` daemon onto a rooted phone (local USB or remote Wi-Fi stand)."""
        if not agent_binary_arm64.is_file():
            raise FileNotFoundError(f"Статический arm64 агент не найден: {agent_binary_arm64}")

        await self._adb.run_host_adb("-s", serial, "push", str(agent_binary_arm64), "/data/local/tmp/pf_agent")
        install_cmd = (
            f"mkdir -p /data/adb/phonefarm && "
            f"cp /data/local/tmp/pf_agent {_REMOTE_AGENT_PATH} && "
            f"chmod 755 {_REMOTE_AGENT_PATH} && "
            f"rm -f /data/local/tmp/pf_agent"
        )
        await self._adb.run_host_adb("-s", serial, "shell", f"su -c {shlex.quote(install_cmd)}")

        if use_usb_reverse:
            await self._adb.run_host_adb(
                "-s",
                serial,
                "reverse",
                f"tcp:{reverse_port}",
                f"tcp:{reverse_port}",
            )

        token_arg = f" --token {shlex.quote(agent_token)}" if agent_token else ""
        launch_cmd = (
            f"killall phonefarm-agent 2>/dev/null || true; "
            f"nohup {_REMOTE_AGENT_PATH} "
            f"--server-url {shlex.quote(server_ws_url)} "
            f"--device-id {shlex.quote(serial)}"
            f"{token_arg} >/data/adb/phonefarm/agent.log 2>&1 &"
        )
        await self._adb.run_host_adb("-s", serial, "shell", f"su -c {shlex.quote(launch_cmd)}")
        self._managed_serials.add(serial)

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
