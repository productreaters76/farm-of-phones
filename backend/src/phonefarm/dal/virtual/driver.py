"""VirtualAndroidDriver delivering multi-point Bezier trajectories to KVM/ReDroid guests."""

from __future__ import annotations

import asyncio
import re
import shlex
import time
import uuid
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Protocol

from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    PfvfCodec,
    ScreenHierarchyPayload,
    ScreenInfo,
    SystemKeyName,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
    encode_pfvf_frame,
)

if TYPE_CHECKING:
    from phonefarm.dal.virtual.manager import VirtualProfile

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_GUEST_KEYCODES: dict[SystemKeyName, str] = {
    "back": "KEYCODE_BACK",
    "enter": "KEYCODE_ENTER",
    "home": "KEYCODE_HOME",
}


class GuestCommandTransport(Protocol):
    """Transport executing batched shell commands inside a virtual Android guest."""

    async def exec_guest_shell(self, script: str) -> bytes: ...


class AdbTcpGuestTransport:
    """Default TCP transport talking to a containerized KVM/ReDroid Android guest."""

    def __init__(self, endpoint: str, adb_binary: str = "adb") -> None:
        self.endpoint = endpoint
        self._adb_binary = adb_binary

    async def exec_guest_shell(self, script: str) -> bytes:
        proc = await asyncio.create_subprocess_exec(
            self._adb_binary,
            "-s",
            self.endpoint,
            "exec-out",
            script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Virtual guest command failed ({self.endpoint}): {err}")
        return stdout


def _parse_guest_hierarchy_xml(xml_text: str) -> ScreenHierarchyPayload:
    idx_start = xml_text.find("<?xml")
    if idx_start == -1:
        idx_start = xml_text.find("<hierarchy")
    if idx_start > 0:
        xml_text = xml_text[idx_start:]

    root = ET.fromstring(xml_text)
    nodes: list[UiNode] = []
    pkg_name = ""

    for idx, elem in enumerate(root.iter("node")):
        raw_bounds = elem.attrib.get("bounds", "[0,0][0,0]")
        m = _BOUNDS_RE.search(raw_bounds)
        if not m:
            continue
        left, top, right, bottom = (int(v) for v in m.groups())
        if right < left or bottom < top:
            continue
        pkg = elem.attrib.get("package", "")
        if not pkg_name and pkg:
            pkg_name = pkg
        cls_name = elem.attrib.get("class", "android.view.View")
        nodes.append(
            UiNode(
                node_id=f"virt_n_{idx}",
                class_name=cls_name,
                resource_id=elem.attrib.get("resource-id", ""),
                text=elem.attrib.get("text", ""),
                content_desc=elem.attrib.get("content-desc", ""),
                clickable=elem.attrib.get("clickable") == "true",
                editable="EditText" in cls_name or elem.attrib.get("editable") == "true",
                focused=elem.attrib.get("focused") == "true",
                bounds=UiBounds(left=left, top=top, right=right, bottom=bottom),
            )
        )
    return ScreenHierarchyPayload(package_name=pkg_name, nodes=nodes)


class VirtualAndroidDriver(DeviceDriver):
    """DAL v1.1 driver for autonomous Phone-Free virtual Android instances (Track A)."""

    def __init__(
        self,
        *,
        instance_id: str,
        endpoint: str,
        profile: VirtualProfile,
        transport: GuestCommandTransport,
        registry: DeviceRegistry | None = None,
    ) -> None:
        hello = DeviceHelloPayload(
            model=f"{profile.model} (Virtual OS)",
            android_version=profile.android_version,
            screen=ScreenInfo(
                width=profile.width,
                height=profile.height,
                density_dpi=profile.density_dpi,
            ),
            capabilities=["ui_hierarchy", "png_stream", "snapshot_reset", "apk_install"],
            root_provider="virtual_guest_su",
            battery_level=profile.battery_level,
            node_origin=endpoint,
        )
        super().__init__(
            device_id=f"virtual-{instance_id}",
            driver_kind="virtual",
            hello=hello,
        )
        self.instance_id = instance_id
        self.endpoint = endpoint
        self.profile = profile
        self._transport = transport
        self._registry = registry
        self._poll_task: asyncio.Task[None] | None = None

    async def capture_pfvf_frame(self) -> bytes:
        raw_png = await self._transport.exec_guest_shell("screencap -p")
        sig = raw_png.find(_PNG_SIGNATURE)
        if sig > 0:
            raw_png = raw_png[sig:]
        if not raw_png.startswith(_PNG_SIGNATURE):
            raise RuntimeError("Virtual Android guest did not return a PNG stream")
        frame = encode_pfvf_frame(
            codec=PfvfCodec.PNG,
            width=self.info.screen.width,
            height=self.info.screen.height,
            payload=raw_png,
        )
        if self._registry is not None:
            self._registry.publish_frame(self.device_id, frame)
        else:
            self.latest_frame = frame
        return frame

    def start_screen_polling(self, interval_sec: float = 0.5) -> None:
        if self._poll_task is not None:
            return

        async def _poll() -> None:
            while True:
                try:
                    await self.capture_pfvf_frame()
                except asyncio.CancelledError:
                    break
                except Exception:
                    pass
                await asyncio.sleep(interval_sec)

        self._poll_task = asyncio.create_task(_poll())

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        t0 = time.monotonic()
        if package == "com.android.settings" and screen_hint == "accounts_add_google":
            cmd = "am start -a android.settings.ADD_ACCOUNT_SETTINGS"
        else:
            cmd = f"monkey -p {shlex.quote(package)} -c android.intent.category.LAUNCHER 1"
        await self._transport.exec_guest_shell(cmd)
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=int((time.monotonic() - t0) * 1000),
        )

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        raw = await self._transport.exec_guest_shell("uiautomator dump /dev/tty")
        hierarchy = _parse_guest_hierarchy_xml(raw.decode("utf-8", errors="replace"))
        self.latest_hierarchy = hierarchy
        self.touch_seen()
        return hierarchy

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        """Batch all intermediate Bezier / Gaussian points into a single guest motion pipeline."""
        t0 = time.monotonic()
        pts = touch_path.points
        parts: list[str] = []
        p_first = pts[0]
        parts.append(f"input motionevent DOWN {int(round(p_first.x))} {int(round(p_first.y))}")
        prev_t = p_first.t_offset_ms

        for pt in pts[1:-1]:
            dt_sec = max(0.0, (pt.t_offset_ms - prev_t) / 1000.0)
            if dt_sec >= 0.005:
                parts.append(f"sleep {dt_sec:.3f}")
            parts.append(f"input motionevent MOVE {int(round(pt.x))} {int(round(pt.y))}")
            prev_t = pt.t_offset_ms

        p_last = pts[-1]
        dt_end = max(0.0, (p_last.t_offset_ms - prev_t) / 1000.0)
        if dt_end >= 0.005:
            parts.append(f"sleep {dt_end:.3f}")
        parts.append(f"input motionevent UP {int(round(p_last.x))} {int(round(p_last.y))}")

        batched_script = " && ".join(parts)
        await self._transport.exec_guest_shell(batched_script)
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=int((time.monotonic() - t0) * 1000),
        )

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        t0 = time.monotonic()
        parts: list[str] = []
        for item in sequence.keystrokes:
            if item.delay_before_ms >= 10:
                parts.append(f"sleep {min(item.delay_before_ms, 500) / 1000.0:.3f}")
            ch = "%s" if item.char == " " else item.char
            parts.append(f"input text {shlex.quote(ch)}")
        await self._transport.exec_guest_shell(" && ".join(parts))
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=int((time.monotonic() - t0) * 1000),
        )

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        t0 = time.monotonic()
        await self._transport.exec_guest_shell(f"input keyevent {_GUEST_KEYCODES[key]}")
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=int((time.monotonic() - t0) * 1000),
        )

    async def reset_state(self) -> AckResponsePayload:
        return await self.press_key("home")

    async def close(self) -> None:
        if self._poll_task is not None:
            self._poll_task.cancel()
            self._poll_task = None
