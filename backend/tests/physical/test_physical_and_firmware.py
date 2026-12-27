"""TDD & E2E tests for Track B & Track B.2 (Physical Phone, USB Hotplug & Ubuntu 24 Stand)."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import struct
import subprocess
from pathlib import Path
from unittest.mock import patch

import uvicorn
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.physical.manager import PhysicalAdbTransport, PhysicalPhoneManager
from phonefarm.dal.physical.usb_network import FRAME_TCP_CONNECT, UsbNetworkRelay
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    KeystrokeItem,
    ScreenHierarchyPayload,
    ScreenInfo,
    TouchPathCommandPayload,
    TouchPoint,
    TypeSequenceCommandPayload,
)


class _StubPhysicalDriver(DeviceDriver):
    def __init__(self, device_id: str) -> None:
        super().__init__(
            device_id=device_id,
            driver_kind="physical",
            hello=DeviceHelloPayload(
                model="Google Pixel 10a",
                android_version="17",
                screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            ),
        )

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        return AckResponsePayload(correlation_id="c1", status="ok", duration_ms=1)

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        return ScreenHierarchyPayload(package_name="com.android.launcher3", nodes=[])

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="c2", status="ok", duration_ms=1)

    async def send_type_sequence(
        self, sequence: TypeSequenceCommandPayload
    ) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="c3", status="ok", duration_ms=1)

    async def reset_state(self) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="c4", status="ok", duration_ms=1)

    async def close(self) -> None:
        return None


class _FakePhysicalAdb(PhysicalAdbTransport):
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.attached_serials: list[str] = ["49121FDJH0010P"]
        self.fail_next_devices: bool = False

    async def run_host_adb(self, *args: str) -> str:
        self.calls.append(args)
        joined = " ".join(args)
        if args == ("devices",):
            if self.fail_next_devices:
                self.fail_next_devices = False
                raise RuntimeError("adb server transient restart")
            rows = "".join(f"{ser}\tdevice\n" for ser in self.attached_serials)
            return f"List of devices attached\n{rows}\n"
        if "dumpsys battery" in joined:
            return (
                "Current Battery Service state:\n"
                "  AC powered: false\n"
                "  USB powered: true\n"
                "  level: 49\n"
                "  temperature: 315\n"
            )
        return "Success"


async def test_physical_phone_manager_provisions_agent_apk_and_usb_internet(
    tmp_path: Path,
) -> None:
    registry = DeviceRegistry()
    fake_adb = _FakePhysicalAdb()
    agent_bin = tmp_path / "phonefarm-agent-arm64"
    agent_bin.write_bytes(b"\x7fELFfake_arm64_static_binary")
    sample_apk = tmp_path / "notes.apk"
    sample_apk.write_bytes(b"PK\x03\x04fake")

    mgr = PhysicalPhoneManager(registry=registry, adb=fake_adb)
    registry.register_provider(mgr)
    assert registry.get_provider("physical") is mgr

    serials = await mgr.discover_usb_serials()
    assert serials == ["49121FDJH0010P"]

    out = await mgr.install_apk("49121FDJH0010P", sample_apk, grant_permissions=True)
    assert out == "Success"
    assert any("install" in c and "-g" in c for c in fake_adb.calls)

    await mgr.deploy_and_start_agent(
        serial="49121FDJH0010P",
        agent_binary_arm64=agent_bin,
        server_ws_url="ws://127.0.0.1:8765/ws/device",
        agent_token="stand-token",
        use_usb_reverse=True,
        enable_usb_internet=True,
        usb_net_relay_port=10808,
    )
    assert any("tcp:10808" in " ".join(c) for c in fake_adb.calls)
    assert any("--usb-net-relay 127.0.0.1:10808" in " ".join(c) for c in fake_adb.calls)

    health = await mgr.read_battery_health("49121FDJH0010P")
    assert health.level == 49
    assert health.temperature_celsius == 31.5
    assert health.overheated is False


async def test_usb_hotplug_watchdog_detects_plug_unplug_replug_and_session_drop(
    tmp_path: Path,
) -> None:
    registry = DeviceRegistry()
    fake_adb = _FakePhysicalAdb()
    fake_adb.attached_serials = []
    agent_bin = tmp_path / "phonefarm-agent-arm64"
    agent_bin.write_bytes(b"\x7fELFfake_arm64_static_binary")

    mgr = PhysicalPhoneManager(registry=registry, adb=fake_adb)
    stop_event = asyncio.Event()
    watchdog_task = asyncio.create_task(
        mgr.run_usb_hotplug_loop(
            agent_binary_arm64=agent_bin,
            server_ws_url="ws://127.0.0.1:8765/ws/device",
            agent_token="ubuntu24-stand-token",
            reverse_port=8765,
            enable_usb_internet=True,
            usb_net_relay_port=10808,
            poll_interval_sec=0.02,
            reconnect_grace_sec=0.5,
            stop_event=stop_event,
        )
    )

    try:
        # 1. Server starts headless with 0 phones attached
        await asyncio.sleep(0.05)
        assert mgr.list_managed_device_ids() == []
        assert not any("push" in c for c in fake_adb.calls)

        # 2. Hotplug Google Pixel 10a (67031JEA321773) via USB
        fake_adb.attached_serials = ["67031JEA321773"]
        for _ in range(30):
            if "67031JEA321773" in mgr.list_managed_device_ids():
                break
            await asyncio.sleep(0.02)

        assert mgr.list_managed_device_ids() == ["67031JEA321773"]
        reverse_8765 = [c for c in fake_adb.calls if "reverse" in c and "tcp:8765" in c]
        reverse_10808 = [c for c in fake_adb.calls if "reverse" in c and "tcp:10808" in c]
        push_calls = [c for c in fake_adb.calls if "push" in c]
        assert len(reverse_8765) == 1
        assert len(reverse_10808) == 1
        assert len(push_calls) == 1

        # Simulate on-device agent registering live PFDP/1.0 session in DeviceRegistry
        registry.register(_StubPhysicalDriver("67031JEA321773"))
        await asyncio.sleep(0.06)
        # Healthy live session must NOT be needlessly redeployed
        assert len([c for c in fake_adb.calls if "push" in c]) == 1

        # 3. Simulate WebSocket session drop while USB stays plugged -> immediate auto-recovery
        await registry.unregister("67031JEA321773")
        for _ in range(30):
            if len([c for c in fake_adb.calls if "push" in c]) >= 2:
                break
            await asyncio.sleep(0.02)
        assert len([c for c in fake_adb.calls if "push" in c]) == 2
        registry.register(_StubPhysicalDriver("67031JEA321773"))
        await asyncio.sleep(0.04)

        # 4. Unplug USB cable + transient adb hiccup -> state resets cleanly without crashing loop
        fake_adb.attached_serials = []
        fake_adb.fail_next_devices = True
        for _ in range(30):
            if mgr.list_managed_device_ids() == []:
                break
            await asyncio.sleep(0.02)
        assert mgr.list_managed_device_ids() == []
        assert registry.get("67031JEA321773") is None

        # 5. Re-plug USB cable -> both adb reverse tunnels and on-device daemon auto-recover
        fake_adb.attached_serials = ["67031JEA321773"]
        for _ in range(30):
            if len([c for c in fake_adb.calls if "push" in c]) >= 3:
                break
            await asyncio.sleep(0.02)

        assert mgr.list_managed_device_ids() == ["67031JEA321773"]
        assert len([c for c in fake_adb.calls if "reverse" in c and "tcp:8765" in c]) >= 3
        assert len([c for c in fake_adb.calls if "reverse" in c and "tcp:10808" in c]) >= 3
    finally:
        stop_event.set()
        await asyncio.wait_for(watchdog_task, timeout=2.0)


def test_ubuntu24_stand_scripts_and_systemd_unit_are_valid_and_complete() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    setup_script = repo_root / "firmware" / "host_setup" / "setup_linux_stand.sh"
    service_unit = repo_root / "firmware" / "host_setup" / "phonefarm-stand.service"
    deploy_script = repo_root / "scripts" / "deploy_to_stand.sh"

    assert setup_script.is_file(), f"Missing {setup_script}"
    assert service_unit.is_file(), f"Missing {service_unit}"
    assert deploy_script.is_file(), f"Missing {deploy_script}"

    for sh_path in (setup_script, deploy_script):
        res = subprocess.run(
            ["/usr/bin/bash", "-n", str(sh_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"bash -n failed for {sh_path}: {res.stderr}"

    setup_text = setup_script.read_text(encoding="utf-8")
    assert "apt-get" in setup_text
    assert "openssh-server" in setup_text
    assert "avahi-daemon" in setup_text
    assert "plugdev" in setup_text
    assert "ufw" in setup_text
    assert "99-phonefarm-android.rules" in setup_text
    assert "HandleLidSwitch=ignore" in setup_text
    assert "pacman" in setup_text

    unit_text = service_unit.read_text(encoding="utf-8")
    assert "0.0.0.0" in unit_text
    assert "8765" in unit_text
    assert "Restart=always" in unit_text
    assert "plugdev" in unit_text

    deploy_text = deploy_script.read_text(encoding="utf-8")
    assert "adbkey" in deploy_text
    assert "phonefarm-stand.service" in deploy_text
    assert "/api/health" in deploy_text
    assert "platform-tools" in deploy_text
    assert "apps" in deploy_text


async def test_usb_network_relay_pipes_tcp_traffic_cleanly() -> None:
    async def _echo_handler(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        data = await reader.read(1024)
        writer.write(b"ECHO:" + data)
        await writer.drain()
        writer.close()

    upstream = await asyncio.start_server(_echo_handler, "127.0.0.1", 0)
    upstream_port = int(upstream.sockets[0].getsockname()[1])
    relay = UsbNetworkRelay(host="127.0.0.1", port=0)
    relay_port = await relay.start()

    try:
        r, w = await asyncio.open_connection("127.0.0.1", relay_port)
        target = f"127.0.0.1:{upstream_port}".encode("ascii")
        w.write(bytes([FRAME_TCP_CONNECT]) + struct.pack(">H", len(target)) + target)
        await w.drain()
        status = await r.readexactly(1)
        assert status == b"\x00"
        w.write(b"hello-over-usb")
        await w.drain()
        reply = await r.read(1024)
        assert reply == b"ECHO:hello-over-usb"
        w.close()
    finally:
        await relay.stop()
        upstream.close()
        await upstream.wait_closed()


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

    overcharged_unmanaged = dict(probes, battery_level="100")
    assert evaluate_stealth_probes(overcharged_unmanaged)["all_passed"] is False

    bypass_managed = dict(probes, battery_level="100", charge_optimization_mode="1")
    assert evaluate_stealth_probes(bypass_managed)["all_passed"] is True


def test_collect_live_adb_probes_uses_unprivileged_app_uid_and_android17_wifi_status() -> None:
    from firmware import verify_stealth_phone

    seen_cmds: list[str] = []

    def _fake_shell(serial: str, cmd: str) -> str:
        assert serial == "67031JEA321773"
        seen_cmds.append(cmd)
        if "dumpsys battery" in cmd:
            return "  level: 46\n  temperature: 306\n  Charging policy: 1"
        if "su 10200" in cmd:
            return ""
        if "cmd wifi status" in cmd:
            return "Wifi is disabled"
        return "ok"

    with patch.object(verify_stealth_phone, "_adb_shell", side_effect=_fake_shell):
        probes = verify_stealth_phone.collect_live_adb_probes("67031JEA321773")

    assert any("su 10200" in c for c in seen_cmds)
    assert any("cmd wifi status" in c for c in seen_cmds)
    assert probes["unprivileged_which_su"] == ""
    assert probes["charging_policy"] == "1"
    assert "disabled" in probes["wifi_state"].lower()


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

        registry: DeviceRegistry = app.state.registry
        event_queue = registry.subscribe_events()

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

        for _ in range(80):
            if registry.get("pixel10-physical-e2e") is not None:
                break
            await asyncio.sleep(0.03)

        drv = registry.get("pixel10-physical-e2e")
        assert drv is not None
        assert drv.driver_kind == "physical"
        assert drv.info.model == "Google Pixel 10"
        assert "gboard_uinput_tap" in drv.info.capabilities

        installed = await drv.check_app_installed("com.android.chrome")
        assert installed is True
        stop_ack = await drv.stop_app("com.android.chrome")
        assert stop_ack.status == "ok"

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
        single_tap_bytes = len(sink_file.read_bytes())
        assert single_tap_bytes == 288

        type_ack = await drv.send_type_sequence(
            TypeSequenceCommandPayload(
                keystrokes=[
                    KeystrokeItem(char=ch, delay_before_ms=65, hold_ms=48)
                    for ch in "Hi! Тест1"
                ]
            )
        )
        assert type_ack.status == "ok"

        enter_ack = await drv.press_key("enter")
        assert enter_ack.status == "ok"

        motorics_steps: list[str] = []
        while not event_queue.empty():
            evt = event_queue.get_nowait()
            if evt.get("event") == "run.step.motorics":
                motorics_steps.append(str(evt.get("step_id", "")))

        assert any(s == "gboard_key:Shift" for s in motorics_steps)
        assert any(s == "gboard_key:🌐" for s in motorics_steps)
        assert any(s == "gboard_key:?123" for s in motorics_steps)
        assert any(s == "gboard_key:enter" for s in motorics_steps)

        registry.unsubscribe_events(event_queue)
        await drv.close()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        if proc.returncode is None:
            proc.kill()

        raw_uinput = sink_file.read_bytes()
        assert len(raw_uinput) > single_tap_bytes + 2400
        assert len(raw_uinput) % 24 == 0
    finally:
        server.should_exit = True
        await server_task
