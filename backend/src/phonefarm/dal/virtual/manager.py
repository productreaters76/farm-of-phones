"""Portable VirtualDeviceManager and HostVirtualizationProbe for Track A (Phone-Free Android)."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.dal.registry import DeviceRegistry
from phonefarm.dal.virtual.driver import (
    AdbTcpGuestTransport,
    GuestCommandTransport,
    VirtualAndroidDriver,
)

VirtualBackendKind = Literal["kvm_qemu", "redroid_binder", "fast_sim"]


@dataclass(frozen=True, slots=True)
class HostVirtualizationProbe:
    """Host-agnostic capability snapshot for selecting the best virtual Android runtime."""

    kvm_available: bool
    dri_gpu_available: bool
    binderfs_available: bool
    preferred_backend: VirtualBackendKind

    @classmethod
    def detect(
        cls,
        *,
        kvm_path: Path = Path("/dev/kvm"),
        dri_dir: Path = Path("/dev/dri"),
        proc_filesystems: str | None = None,
    ) -> HostVirtualizationProbe:
        kvm_ok = kvm_path.exists() and os.access(kvm_path, os.R_OK | os.W_OK)
        dri_ok = dri_dir.is_dir() and any(
            os.access(p, os.R_OK | os.W_OK) for p in dri_dir.glob("renderD*")
        )
        if proc_filesystems is None:
            try:
                proc_filesystems = Path("/proc/filesystems").read_text(encoding="utf-8")
            except OSError:
                proc_filesystems = ""

        binder_ok = any(
            line.strip().endswith("\tbinder") or line.strip() == "binder"
            for line in proc_filesystems.splitlines()
        )
        if kvm_ok:
            preferred: VirtualBackendKind = "kvm_qemu"
        elif binder_ok:
            preferred = "redroid_binder"
        else:
            preferred = "fast_sim"

        return cls(
            kvm_available=kvm_ok,
            dri_gpu_available=dri_ok,
            binderfs_available=binder_ok,
            preferred_backend=preferred,
        )


class VirtualProfile(BaseModel):
    """Hardware & network identity profile injected into a virtual Android phone."""

    model_config = ConfigDict(extra="forbid")

    model: str = Field(default="Google Pixel 10", min_length=1)
    brand: str = "google"
    android_version: str = "16"
    width: int = Field(default=1080, gt=0)
    height: int = Field(default=2424, gt=0)
    density_dpi: int = Field(default=420, gt=0)
    locale: str = "ru-RU"
    timezone: str = "Europe/Moscow"
    battery_level: int = Field(default=85, ge=5, le=100)
    proxy_url: str = ""

    @classmethod
    def preset_pixel_10(cls, *, proxy_url: str = "") -> VirtualProfile:
        return cls(
            model="Google Pixel 10",
            android_version="16",
            width=1080,
            height=2424,
            density_dpi=420,
            proxy_url=proxy_url,
        )

    @classmethod
    def preset_pixel_7(cls, *, proxy_url: str = "") -> VirtualProfile:
        return cls(
            model="Google Pixel 7",
            android_version="15",
            width=1080,
            height=2400,
            density_dpi=420,
            proxy_url=proxy_url,
        )


class VirtualRuntimeExecutor(Protocol):
    """Abstract container/VM lifecycle executor (Docker Compose / QEMU / ReDroid)."""

    async def start_container(
        self,
        *,
        instance_id: str,
        backend_kind: str,
        profile: VirtualProfile,
        overlay_path: Path,
    ) -> str: ...

    async def wipe_overlay(self, *, instance_id: str, overlay_path: Path) -> None: ...

    async def push_and_install_apk(self, *, endpoint: str, apk_path: Path) -> None: ...

    async def destroy_container(self, *, instance_id: str, overlay_path: Path) -> None: ...


class DockerVirtualRuntimeExecutor:
    """Portable Docker executor enforcing `-p phonefarm-virtual` and `com.phonefarm.managed=true`."""

    def __init__(self, image_tag: str = "phonefarm-virtual-android:local") -> None:
        self.image_tag = image_tag

    async def _run_cmd(self, *args: str) -> bytes:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Virtual runtime command failed ({args}): {err}")
        return stdout

    async def start_container(
        self,
        *,
        instance_id: str,
        backend_kind: str,
        profile: VirtualProfile,
        overlay_path: Path,
    ) -> str:
        overlay_path.parent.mkdir(parents=True, exist_ok=True)
        container_name = f"phonefarm-virt-{instance_id}"
        cmd = [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            container_name,
            "--label",
            "com.phonefarm.managed=true",
            "--label",
            "com.phonefarm.track=phone_free",
            "-e",
            f"PF_VIRTUAL_BACKEND={backend_kind}",
            "-e",
            f"PF_MODEL={profile.model}",
            "-e",
            f"PF_SCREEN={profile.width}x{profile.height}x{profile.density_dpi}",
            "-e",
            f"PF_LOCALE={profile.locale}",
            "-e",
            f"PF_TZ={profile.timezone}",
            "-e",
            f"PF_PROXY_URL={profile.proxy_url}",
            "-v",
            f"{overlay_path.parent}:/data/overlays",
            "-p",
            "0:5555",
        ]
        if backend_kind == "kvm_qemu" and Path("/dev/kvm").exists():
            cmd.extend(["--device", "/dev/kvm"])
        if Path("/dev/dri").is_dir():
            cmd.extend(["--device", "/dev/dri"])
        cmd.append(self.image_tag)

        await self._run_cmd(*cmd)
        port_out = await self._run_cmd("docker", "port", container_name, "5555/tcp")
        endpoint = port_out.decode("utf-8").strip().splitlines()[0]
        await self._run_cmd("adb", "connect", endpoint)
        return endpoint

    async def wipe_overlay(self, *, instance_id: str, overlay_path: Path) -> None:
        if overlay_path.exists():
            overlay_path.unlink()

    async def push_and_install_apk(self, *, endpoint: str, apk_path: Path) -> None:
        await self._run_cmd("adb", "-s", endpoint, "install", "-r", str(apk_path))

    async def destroy_container(self, *, instance_id: str, overlay_path: Path) -> None:
        container_name = f"phonefarm-virt-{instance_id}"
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "rm",
            "-f",
            container_name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.communicate()
        if overlay_path.exists():
            overlay_path.unlink()


@dataclass
class _ManagedVirtualInstance:
    instance_id: str
    endpoint: str
    overlay_path: Path
    profile: VirtualProfile
    driver: VirtualAndroidDriver


class VirtualDeviceManager:
    """DeviceProvider managing autonomous Phone-Free virtual Android instances (Track A)."""

    def __init__(
        self,
        *,
        registry: DeviceRegistry,
        storage_dir: Path,
        executor: VirtualRuntimeExecutor | None = None,
        transport_factory: Callable[[str], GuestCommandTransport] | None = None,
        forced_backend: VirtualBackendKind | None = None,
    ) -> None:
        self._registry = registry
        self._storage_dir = storage_dir
        self._executor: VirtualRuntimeExecutor = executor or DockerVirtualRuntimeExecutor()
        self._transport_factory: Callable[[str], GuestCommandTransport] = (
            transport_factory or (lambda ep: AdbTcpGuestTransport(endpoint=ep))
        )
        self._forced_backend = forced_backend
        self._instances: dict[str, _ManagedVirtualInstance] = {}

    @property
    def provider_kind(self) -> Literal["virtual", "physical"]:
        return "virtual"

    def list_managed_device_ids(self) -> list[str]:
        return [inst.driver.device_id for inst in self._instances.values()]

    def resolve_backend(self) -> VirtualBackendKind:
        if self._forced_backend is not None:
            return self._forced_backend
        return HostVirtualizationProbe.detect().preferred_backend

    async def create_and_start(
        self,
        *,
        instance_id: str,
        profile: VirtualProfile | None = None,
    ) -> VirtualAndroidDriver:
        active_profile = profile or VirtualProfile.preset_pixel_10()
        backend_kind = self.resolve_backend()
        self._storage_dir.mkdir(parents=True, exist_ok=True)
        overlay_path = self._storage_dir / f"{instance_id}.qcow2"

        endpoint = await self._executor.start_container(
            instance_id=instance_id,
            backend_kind=backend_kind,
            profile=active_profile,
            overlay_path=overlay_path,
        )
        transport = self._transport_factory(endpoint)
        driver = VirtualAndroidDriver(
            instance_id=instance_id,
            endpoint=endpoint,
            profile=active_profile,
            transport=transport,
            registry=self._registry,
        )
        self._instances[instance_id] = _ManagedVirtualInstance(
            instance_id=instance_id,
            endpoint=endpoint,
            overlay_path=overlay_path,
            profile=active_profile,
            driver=driver,
        )
        self._registry.register(driver)
        return driver

    async def install_apk(self, instance_id: str, apk_path: Path) -> None:
        inst = self._instances.get(instance_id)
        if inst is None:
            raise KeyError(f"Виртуальное устройство «{instance_id}» не найдено")
        if not apk_path.is_file():
            raise FileNotFoundError(f"APK-файл не найден: {apk_path}")
        await self._executor.push_and_install_apk(endpoint=inst.endpoint, apk_path=apk_path)

    async def reset_snapshot(self, instance_id: str) -> VirtualAndroidDriver:
        """Fast factory wipe: destroy ephemeral qcow2 overlay and boot clean snapshot."""
        inst = self._instances.get(instance_id)
        if inst is None:
            raise KeyError(f"Виртуальное устройство «{instance_id}» не найдено")
        saved_profile = inst.profile
        await self.destroy(instance_id)
        await self._executor.wipe_overlay(instance_id=instance_id, overlay_path=inst.overlay_path)
        return await self.create_and_start(instance_id=instance_id, profile=saved_profile)

    async def destroy(self, instance_id: str) -> None:
        inst = self._instances.pop(instance_id, None)
        if inst is None:
            return
        await self._registry.unregister(inst.driver.device_id)
        await self._executor.destroy_container(
            instance_id=instance_id,
            overlay_path=inst.overlay_path,
        )

    async def shutdown(self) -> None:
        for inst_id in list(self._instances.keys()):
            await self.destroy(inst_id)

    @staticmethod
    def build_docker_cleanup_commands() -> list[list[str]]:
        """Mandatory project Docker cleanup sequence isolated to PhoneFarm labels/prefix."""
        return [
            [
                "docker",
                "compose",
                "-p",
                "phonefarm-virtual",
                "-f",
                "docker-compose.phone-free.yml",
                "down",
                "-v",
                "--rmi",
                "local",
                "--remove-orphans",
            ],
            [
                "docker",
                "container",
                "prune",
                "-f",
                "--filter",
                "label=com.phonefarm.managed=true",
            ],
            [
                "docker",
                "image",
                "prune",
                "-f",
                "--filter",
                "label=com.phonefarm.managed=true",
            ],
            [
                "docker",
                "volume",
                "prune",
                "-f",
                "--filter",
                "label=com.phonefarm.managed=true",
            ],
            ["docker", "builder", "prune", "-f"],
        ]
