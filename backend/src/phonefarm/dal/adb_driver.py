"""AdbDeviceDriver bridging KVM/QEMU Android Emulators and physical USB/Root phones to PFDP/1.0."""

from __future__ import annotations

import asyncio
import re
import shlex
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Protocol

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

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
_WM_SIZE_RE = re.compile(r"(\d+)x(\d+)")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_KEYCODE_MAP: dict[SystemKeyName, str] = {
    "back": "KEYCODE_BACK",
    "enter": "KEYCODE_ENTER",
    "home": "KEYCODE_HOME",
    "backspace": "KEYCODE_DEL",
}


class AdbExecutor(Protocol):
    """Protocol abstracting async ADB subprocess execution for testability."""

    async def run_adb(self, serial: str, *args: str) -> bytes: ...


class SubprocessAdbExecutor:
    """Production async ADB CLI executor."""

    def __init__(self, adb_binary: str = "adb") -> None:
        self._adb_binary = adb_binary

    async def run_adb(self, serial: str, *args: str) -> bytes:
        proc = await asyncio.create_subprocess_exec(
            self._adb_binary,
            "-s",
            serial,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            err_text = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ADB command failed ({args}): {err_text}")
        return stdout


def parse_uiautomator_xml(xml_text: str, package_override: str = "") -> ScreenHierarchyPayload:
    """Parse Android `uiautomator dump` XML into PFDP/1.0 ScreenHierarchyPayload."""
    start_idx = xml_text.find("<?xml")
    if start_idx == -1:
        start_idx = xml_text.find("<hierarchy")
    if start_idx > 0:
        xml_text = xml_text[start_idx:]

    root = ET.fromstring(xml_text)
    nodes: list[UiNode] = []
    detected_pkg = package_override

    for idx, elem in enumerate(root.iter("node")):
        bounds_raw = elem.attrib.get("bounds", "[0,0][0,0]")
        match = _BOUNDS_RE.search(bounds_raw)
        if not match:
            continue
        left, top, right, bottom = (int(g) for g in match.groups())
        if (right - left) < 2 or (bottom - top) < 2:
            continue

        pkg = elem.attrib.get("package", "")
        if not detected_pkg and pkg:
            detected_pkg = pkg

        class_name = elem.attrib.get("class", "android.view.View")
        editable = "EditText" in class_name or elem.attrib.get("editable") == "true"
        content_desc = elem.attrib.get("content-desc", "") or elem.attrib.get("hint", "")

        nodes.append(
            UiNode(
                node_id=f"adb_n_{idx}",
                class_name=class_name,
                resource_id=elem.attrib.get("resource-id", ""),
                text=elem.attrib.get("text", ""),
                content_desc=content_desc,
                clickable=elem.attrib.get("clickable") == "true",
                editable=editable,
                focused=elem.attrib.get("focused") == "true",
                bounds=UiBounds(left=left, top=top, right=right, bottom=bottom),
            )
        )

    return ScreenHierarchyPayload(package_name=detected_pkg, nodes=nodes)


class AdbDeviceDriver(DeviceDriver):
    """PFDP/1.0-compatible driver executing commands over ADB (emulator or physical Android)."""

    def __init__(
        self,
        *,
        serial: str,
        hello: DeviceHelloPayload,
        executor: AdbExecutor,
        has_root: bool = False,
        registry: DeviceRegistry | None = None,
    ) -> None:
        safe_id = re.sub(r"[^a-zA-Z0-9_.-]", "_", serial)
        super().__init__(device_id=f"adb-{safe_id}", driver_kind="adb", hello=hello)
        self.serial = serial
        self._executor = executor
        self.has_root = has_root
        self._registry = registry
        self._stream_task: asyncio.Task[None] | None = None

    @classmethod
    async def connect(
        cls,
        *,
        serial: str,
        executor: AdbExecutor | None = None,
        registry: DeviceRegistry | None = None,
    ) -> AdbDeviceDriver:
        exec_impl = executor or SubprocessAdbExecutor()
        model_raw = await exec_impl.run_adb(serial, "shell", "getprop", "ro.product.model")
        ver_raw = await exec_impl.run_adb(serial, "shell", "getprop", "ro.build.version.release")
        size_raw = await exec_impl.run_adb(serial, "shell", "wm", "size")

        model = model_raw.decode("utf-8", errors="replace").strip() or serial
        android_ver = ver_raw.decode("utf-8", errors="replace").strip() or "14"

        width, height = 1080, 2400
        size_match = _WM_SIZE_RE.search(size_raw.decode("utf-8", errors="replace"))
        if size_match:
            width, height = int(size_match.group(1)), int(size_match.group(2))

        has_root = False
        try:
            root_out = await exec_impl.run_adb(serial, "shell", "su -c id")
            has_root = b"uid=0" in root_out
        except Exception:
            has_root = False

        caps = ["ui_hierarchy", "png_stream", "adb_input"]
        if has_root:
            caps.append("root_shell")

        hello = DeviceHelloPayload(
            model=model,
            android_version=android_ver,
            screen=ScreenInfo(width=width, height=height),
            capabilities=caps,
            root_provider="su" if has_root else None,
        )
        return cls(
            serial=serial,
            hello=hello,
            executor=exec_impl,
            has_root=has_root,
            registry=registry,
        )

    async def capture_pfvf_frame(self) -> bytes:
        raw_png = await self._executor.run_adb(self.serial, "exec-out", "screencap", "-p")
        sig_idx = raw_png.find(_PNG_SIGNATURE)
        if sig_idx > 0:
            raw_png = raw_png[sig_idx:]
        if not raw_png.startswith(_PNG_SIGNATURE):
            raise RuntimeError("ADB screencap did not return a valid PNG stream")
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

    def start_screen_polling(self, interval_sec: float = 0.6) -> None:
        if self._stream_task is not None:
            return

        async def _loop() -> None:
            while True:
                try:
                    await self.capture_pfvf_frame()
                except asyncio.CancelledError:
                    break
                except Exception:
                    pass
                await asyncio.sleep(interval_sec)

        self._stream_task = asyncio.create_task(_loop())

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        t0 = time.monotonic()
        if screen_hint.startswith(("http://", "https://")):
            await self._executor.run_adb(
                self.serial,
                "shell",
                "am",
                "start",
                "-a",
                "android.intent.action.VIEW",
                "-d",
                screen_hint,
            )
        elif package == "com.android.settings" and screen_hint == "accounts_add_google":
            await self._executor.run_adb(
                self.serial,
                "shell",
                "am",
                "start",
                "-a",
                "android.settings.ADD_ACCOUNT_SETTINGS",
            )
        else:
            await self._executor.run_adb(
                self.serial,
                "shell",
                "monkey",
                "-p",
                package,
                "-c",
                "android.intent.category.LAUNCHER",
                "1",
            )
        dur = int((time.monotonic() - t0) * 1000)
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=dur,
        )

    async def stop_app(self, package: str, clear_data: bool = False) -> AckResponsePayload:
        t0 = time.monotonic()
        if clear_data:
            await self._executor.run_adb(self.serial, "shell", "pm", "clear", package)
        else:
            await self._executor.run_adb(self.serial, "shell", "am", "force-stop", package)
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=int((time.monotonic() - t0) * 1000),
        )

    async def check_app_installed(self, package: str) -> bool:
        try:
            out = await self._executor.run_adb(self.serial, "shell", "pm", "path", package)
            return b"package:" in out
        except Exception:
            return False

    async def install_apk(self, apk_path: Path, *, grant_permissions: bool = True) -> str:
        args: list[str] = ["install", "-r"]
        if grant_permissions:
            args.append("-g")
        args.append(str(apk_path))
        out = await self._executor.run_adb(self.serial, *args)
        return out.decode("utf-8", errors="replace").strip()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        raw_out = await self._executor.run_adb(
            self.serial,
            "exec-out",
            "uiautomator dump /dev/tty",
        )
        xml_text = raw_out.decode("utf-8", errors="replace")
        if "<hierarchy" not in xml_text:
            await self._executor.run_adb(
                self.serial,
                "shell",
                "uiautomator",
                "dump",
                "/sdcard/pf_window_dump.xml",
            )
            file_out = await self._executor.run_adb(
                self.serial,
                "shell",
                "cat",
                "/sdcard/pf_window_dump.xml",
            )
            xml_text = file_out.decode("utf-8", errors="replace")

        hierarchy = parse_uiautomator_xml(xml_text)
        self.latest_hierarchy = hierarchy
        self.touch_seen()
        return hierarchy

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        t0 = time.monotonic()
        p0 = touch_path.points[0]
        pn = touch_path.points[-1]
        dur_ms = max(45, pn.t_offset_ms - p0.t_offset_ms)

        cmd = (
            f"input swipe {int(round(p0.x))} {int(round(p0.y))} "
            f"{int(round(pn.x))} {int(round(pn.y))} {dur_ms}"
        )
        if self.has_root:
            await self._executor.run_adb(self.serial, "shell", f"su -c {shlex.quote(cmd)}")
        else:
            await self._executor.run_adb(self.serial, "shell", cmd)

        elapsed = int((time.monotonic() - t0) * 1000)
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=elapsed,
        )

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        t0 = time.monotonic()
        for item in sequence.keystrokes:
            if item.delay_before_ms > 0:
                await asyncio.sleep(min(item.delay_before_ms, 500) / 1000.0)
            ch = "%s" if item.char == " " else item.char
            await self._executor.run_adb(
                self.serial,
                "shell",
                f"input text {shlex.quote(ch)}",
            )
        elapsed = int((time.monotonic() - t0) * 1000)
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=elapsed,
        )

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        t0 = time.monotonic()
        keycode = _KEYCODE_MAP[key]
        await self._executor.run_adb(self.serial, "shell", "input", "keyevent", keycode)
        elapsed = int((time.monotonic() - t0) * 1000)
        return AckResponsePayload(
            correlation_id=str(uuid.uuid4()),
            status="ok",
            duration_ms=elapsed,
        )

    async def reset_state(self) -> AckResponsePayload:
        return await self.press_key("home")

    async def close(self) -> None:
        if self._stream_task is not None:
            self._stream_task.cancel()
            self._stream_task = None
