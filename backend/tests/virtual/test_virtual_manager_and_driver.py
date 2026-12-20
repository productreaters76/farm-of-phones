"""TDD tests for Track A (Phone-Free Virtual Android Runtime — 0% overlap with Track B)."""

from __future__ import annotations

from pathlib import Path

from phonefarm.dal.registry import DeviceRegistry
from phonefarm.dal.virtual.driver import GuestCommandTransport, VirtualAndroidDriver
from phonefarm.dal.virtual.manager import (
    HostVirtualizationProbe,
    VirtualDeviceManager,
    VirtualProfile,
    VirtualRuntimeExecutor,
)
from phonefarm.domain.pfdp import (
    KeystrokeItem,
    PfvfCodec,
    TouchPathCommandPayload,
    TouchPoint,
    TypeSequenceCommandPayload,
    decode_pfvf_frame,
)


class _FakeRuntimeExecutor(VirtualRuntimeExecutor):
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def start_container(
        self,
        *,
        instance_id: str,
        backend_kind: str,
        profile: VirtualProfile,
        overlay_path: Path,
    ) -> str:
        self.calls.append(
            (
                "start_container",
                {
                    "instance_id": instance_id,
                    "backend_kind": backend_kind,
                    "model": profile.model,
                    "overlay": str(overlay_path),
                },
            )
        )
        return f"127.0.0.1:55{len(self.calls):02d}"

    async def wipe_overlay(self, *, instance_id: str, overlay_path: Path) -> None:
        self.calls.append(
            ("wipe_overlay", {"instance_id": instance_id, "overlay": str(overlay_path)})
        )

    async def push_and_install_apk(self, *, endpoint: str, apk_path: Path) -> None:
        self.calls.append(("install_apk", {"endpoint": endpoint, "apk": str(apk_path)}))

    async def destroy_container(self, *, instance_id: str, overlay_path: Path) -> None:
        self.calls.append(("destroy_container", {"instance_id": instance_id}))


class _FakeGuestTransport(GuestCommandTransport):
    def __init__(self) -> None:
        self.commands: list[str] = []
        self._png_header = b"\x89PNG\r\n\x1a\nfake_android_guest_screen"

    async def exec_guest_shell(self, script: str) -> bytes:
        self.commands.append(script)
        if "screencap -p" in script:
            return self._png_header
        if "uiautomator dump" in script:
            return (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<hierarchy rotation="0">'
                '<node index="0" text="Создать аккаунт" '
                'resource-id="com.google.android.gms:id/create_account_btn" '
                'class="android.widget.Button" package="com.google.android.gms" '
                'content-desc="" clickable="true" focused="false" '
                'bounds="[72,1940][520,2090]" />'
                "</hierarchy>"
            ).encode("utf-8")
        return b"ok"


def test_host_virtualization_probe_auto_selects_portable_backend(tmp_path: Path) -> None:
    kvm_file = tmp_path / "kvm"
    kvm_file.write_text("", encoding="utf-8")

    probe_kvm = HostVirtualizationProbe.detect(
        kvm_path=kvm_file,
        dri_dir=tmp_path,
        proc_filesystems="nodev\tsysfs\n",
    )
    assert probe_kvm.kvm_available is True
    assert probe_kvm.preferred_backend == "kvm_qemu"

    probe_redroid = HostVirtualizationProbe.detect(
        kvm_path=tmp_path / "no_kvm",
        dri_dir=tmp_path,
        proc_filesystems="nodev\tbinder\n",
    )
    assert probe_redroid.kvm_available is False
    assert probe_redroid.binderfs_available is True
    assert probe_redroid.preferred_backend == "redroid_binder"


async def test_virtual_device_manager_lifecycle_presets_and_docker_cleanup(tmp_path: Path) -> None:
    registry = DeviceRegistry()
    exec_mock = _FakeRuntimeExecutor()
    transport = _FakeGuestTransport()

    manager = VirtualDeviceManager(
        registry=registry,
        storage_dir=tmp_path / "overlays",
        executor=exec_mock,
        transport_factory=lambda _ep: transport,
        forced_backend="kvm_qemu",
    )
    registry.register_provider(manager)
    assert registry.get_provider("virtual") is manager

    profile = VirtualProfile.preset_pixel_10(proxy_url="socks5://10.0.0.2:1080")
    assert profile.width == 1080
    assert profile.height == 2424

    driver = await manager.create_and_start(instance_id="virt-pixel10-01", profile=profile)
    assert driver.device_id == "virtual-virt-pixel10-01"
    assert driver.driver_kind == "virtual"
    assert registry.get(driver.device_id) is driver

    apk_file = tmp_path / "app.apk"
    apk_file.write_bytes(b"PK\x03\x04dummy")
    await manager.install_apk("virt-pixel10-01", apk_file)

    await manager.reset_snapshot("virt-pixel10-01")
    await manager.destroy("virt-pixel10-01")
    assert registry.get(driver.device_id) is None

    cleanup_cmds = manager.build_docker_cleanup_commands()
    assert any("phonefarm-virtual" in " ".join(cmd) for cmd in cleanup_cmds)
    assert any("com.phonefarm.managed=true" in " ".join(cmd) for cmd in cleanup_cmds)


async def test_virtual_android_driver_batches_bezier_trajectory_and_streams_pfvf() -> None:
    registry = DeviceRegistry()
    transport = _FakeGuestTransport()
    profile = VirtualProfile.preset_pixel_10()
    driver = VirtualAndroidDriver(
        instance_id="virt-01",
        endpoint="127.0.0.1:5555",
        profile=profile,
        transport=transport,
        registry=registry,
    )
    registry.register(driver)

    frame = await driver.capture_pfvf_frame()
    decoded = decode_pfvf_frame(frame)
    assert decoded.codec == PfvfCodec.PNG
    assert decoded.width == 1080
    assert decoded.height == 2424

    hierarchy = await driver.request_hierarchy()
    assert len(hierarchy.nodes) == 1
    assert hierarchy.nodes[0].text == "Создать аккаунт"

    bezier_swipe = TouchPathCommandPayload(
        gesture_kind="swipe",
        points=[
            TouchPoint(t_offset_ms=0, x=540, y=1800, pressure=0.5),
            TouchPoint(t_offset_ms=40, x=548, y=1500, pressure=0.8),
            TouchPoint(t_offset_ms=95, x=536, y=1100, pressure=0.7),
            TouchPoint(t_offset_ms=140, x=540, y=900, pressure=0.0),
        ],
    )
    ack = await driver.send_touch_path(bezier_swipe)
    assert ack.status == "ok"
    touch_cmds = [c for c in transport.commands if "motionevent" in c]
    assert len(touch_cmds) == 1

    type_ack = await driver.send_type_sequence(
        TypeSequenceCommandPayload(
            keystrokes=[
                KeystrokeItem(char="A", delay_before_ms=0, hold_ms=40),
                KeystrokeItem(char="i", delay_before_ms=0, hold_ms=40),
            ]
        )
    )
    assert type_ack.status == "ok"
