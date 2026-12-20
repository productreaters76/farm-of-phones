"""TDD & Cross-Language E2E tests for Track B (Physical Phone Stealth Root & On-Device Go Agent)."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import subprocess
from pathlib import Path

import uvicorn

from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
from phonefarm.dal.physical.manager import PhysicalAdbTransport, PhysicalPhoneManager
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import TouchPathCommandPayload, TouchPoint


class _FakePhysicalAdb(PhysicalAdbTransport):
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    async def run_host_adb(self, *args: str) -> str:
        self.calls.append(args)
        joined = " ".join(args)
        if args == ("devices",):
            return "List of devices attached\n49121FDJH0010P\tdevice\n\n"
        if "dumpsys battery" in joined:
            return (
                "Current Battery Service state:\n"
                "  AC powered: false\n"
                "  USB powered: true\n"
                "  level: 49\n"
                "  temperature: 315\n"
            )
        return "ok"


async def test_physical_phone_manager_provisions_local_and_wifi_stand_agent(tmp_path: Path) -> None:
    registry = DeviceRegistry()
    fake_adb = _FakePhysicalAdb()
    agent_bin = tmp_path / "phonefarm-agent-arm64"
    agent_bin.write_bytes(b"\x7fELFfake_arm64_static_binary")

    mgr = PhysicalPhoneManager(registry=registry, adb=fake_adb)
    registry.register_provider(mgr)
    assert registry.get_provider("physical") is mgr

    serials = await mgr.discover_usb_serials()
    assert serials == ["49121FDJH0010P"]

    # Provisioning on under-desk Arch Wi-Fi stand forwarding to a central server URL with token
    await mgr.deploy_and_start_agent(
        serial="49121FDJH0010P",
        agent_binary_arm64=agent_bin,
        server_ws_url="ws://192.168.1.25:8765/ws/device",
        agent_token="wifi-stand-token",
        use_usb_reverse=False,
    )
    assert any("push" in c for c in fake_adb.calls)
    assert any("/data/adb/phonefarm/phonefarm-agent" in " ".join(c) for c in fake_adb.calls)

    health = await mgr.read_battery_health("49121FDJH0010P")
    assert health.level == 49
    assert health.temperature_celsius == 31.5
    assert health.overheated is False


def test_firmware_stealth_verifier_detects_pixel_10_init_boot_and_10_checks() -> None:
    from firmware.verify_stealth_phone import evaluate_stealth_probes

    probes = {
        "model": "Pixel 10 Pro",
        "device_codename": "blazer",
        "android_version": "16",
        "kernel_uname": "Linux localhost 6.6.58-android15-8-g1a2b3c #1 SMP PREEMPT aarch64",
        "ab_init_boot_present": "true",
        "root_id": "uid=0(root) gid=0(root) context=u:r:su:s0",
        "uinput_writable": "writable",
        "selinux_mode": "Enforcing",
        "unprivileged_which_su": "",
        "verified_boot_state": "green",
        "wifi_state": "Wi-Fi is disabled",
        "battery_temp_tenths": "308",
        "battery_level": "50",
        "wm_size": "Physical size: 1344x2992",
    }
    report = evaluate_stealth_probes(probes)
    assert report["is_pixel_10_family"] is True
    assert report["partition_profile"] == "modern_gki_init_boot"
    assert report["passed_count"] == 10
    assert report["total_checks"] == 10
    assert report["all_passed"] is True


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def test_e2e_compiled_go_on_device_agent_talks_pfdp_and_writes_uinput_packets(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    agent_exe = tmp_path / "phonefarm-agent-host"
    sink_file = tmp_path / "uinput_capture.bin"

    subprocess.run(
        [
            "/usr/bin/go",
            "-C",
            str(repo_root / "device_agent_android"),
            "build",
            "-o",
            str(agent_exe),
            "./cmd/phonefarm-agent",
        ],
        check=True,
    )

    port = _pick_free_port()
    settings = CoreSettings(
        bind_host="127.0.0.1",
        port=port,
        agent_token="arch-wifi-stand-e2e-token",
        node_label="arch-stand-test",
    )
    app = create_app(settings=settings)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())

    try:
        while not server.started:
            await asyncio.sleep(0.02)

        proc = await asyncio.create_subprocess_exec(
            str(agent_exe),
            "--server-url",
            f"ws://127.0.0.1:{port}/ws/device",
            "--device-id",
            "pixel10-physical-e2e",
            "--token",
            "arch-wifi-stand-e2e-token",
            "--dry-run-sink",
            str(sink_file),
            "--once",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        registry: DeviceRegistry = app.state.registry
        for _ in range(80):
            if registry.get("pixel10-physical-e2e") is not None:
                break
            await asyncio.sleep(0.03)

        drv = registry.get("pixel10-physical-e2e")
        assert drv is not None
        assert drv.driver_kind == "physical"
        assert drv.info.model == "Google Pixel 10"

        ack = await drv.send_touch_path(
            TouchPathCommandPayload(
                gesture_kind="tap",
                points=[
                    TouchPoint(t_offset_ms=0, x=540, y=1980, pressure=0.62, touch_major=13.0),
                    TouchPoint(t_offset_ms=45, x=541, y=1981, pressure=0.0, touch_major=0.0),
                ],
            )
        )
        assert ack.status == "ok"

        await drv.close()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        if proc.returncode is None:
            proc.kill()

        raw_uinput = sink_file.read_bytes()
        # 8 events on touch down (8*24 = 192B) + 4 events on release (4*24 = 96B) = 288 bytes
        assert len(raw_uinput) == 288
        assert len(raw_uinput) % 24 == 0
    finally:
        server.should_exit = True
        await server_task
