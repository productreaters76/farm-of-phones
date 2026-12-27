"""Headless Chromium CDP mobile browser (360x800@3x = 1080x2400) for Track A (Phone-Free)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import shutil
import socket
import tempfile
import time
import urllib.request
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Protocol

import websockets
from websockets.asyncio.client import ClientConnection

from phonefarm.domain.pfdp import (
    PfvfCodec,
    ScreenHierarchyPayload,
    SystemKeyName,
    TouchPathCommandPayload,
    UiBounds,
    UiNode,
    encode_pfvf_frame,
)

logger = logging.getLogger(__name__)

CSS_VIEWPORT_WIDTH = 360
CSS_VIEWPORT_HEIGHT = 800
DEVICE_SCALE_FACTOR = 3.0
PHYSICAL_SCREEN_WIDTH = 1080
PHYSICAL_SCREEN_HEIGHT = 2400

PIXEL_10_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 16; Pixel 10) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/134.0.6998.135 Mobile Safari/537.36"
)

BLOCKED_AD_URL_PATTERNS: list[str] = [
    "*doubleclick.net*",
    "*googlesyndication.com*",
    "*googleadservices.com*",
    "*adservice.google.*",
    "*fundingchoicesmessages.google.com*",
]

_STEALTH_INIT_SCRIPT = """
(() => {
  Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
  Object.defineProperty(navigator, 'maxTouchPoints', { get: () => 5 });
  Object.defineProperty(navigator, 'platform', { get: () => 'Linux armv8l' });
})();
"""

_DOM_EXTRACTION_SCRIPT = """
(() => {
  function __pfExtractDomHierarchy() {
    const vw = window.innerWidth || 360;
    const vh = window.innerHeight || 800;
    const selector = [
      'input:not([type="hidden"])',
      'textarea',
      'select',
      'button',
      'a[href]',
      '[role="button"]',
      '[role="link"]',
      '[role="checkbox"]',
      'label',
      'h1', 'h2', 'h3', 'h4',
      'b', 'strong', 'p', 'li',
      '.btn', '.alert', '[data-qa]'
    ].join(',');

    const rawElements = Array.from(document.querySelectorAll(selector));
    const items = [];
    const seen = new Set();

    for (const el of rawElements) {
      if (seen.has(el)) continue;
      seen.add(el);

      const tag = el.tagName.toLowerCase();
      if (tag === 'li' && el.querySelector('a[href], button, input')) {
        continue;
      }

      const style = window.getComputedStyle(el);
      if (
        style.display === 'none' ||
        style.visibility === 'hidden' ||
        parseFloat(style.opacity || '1') < 0.05
      ) {
        continue;
      }

      const clientRects = typeof el.getClientRects === 'function' ? el.getClientRects() : [];
      const rect =
        tag === 'a' && clientRects.length > 1
          ? clientRects[clientRects.length - 1]
          : el.getBoundingClientRect();
      if (rect.width < 4 || rect.height < 4) continue;
      if (rect.bottom <= 2 || rect.top >= vh - 2 || rect.right <= 2 || rect.left >= vw - 2) {
        continue;
      }

      const inputType = (el.getAttribute('type') || 'text').toLowerCase();
      const editable =
        tag === 'textarea' ||
        (tag === 'input' &&
          !['submit', 'button', 'checkbox', 'radio', 'file', 'image', 'reset', 'hidden'].includes(
            inputType
          )) ||
        Boolean(el.isContentEditable);

      const role = (el.getAttribute('role') || '').toLowerCase();
      const clickable =
        editable ||
        ['button', 'a', 'select', 'label'].includes(tag) ||
        ['submit', 'button', 'checkbox', 'radio'].includes(inputType) ||
        ['button', 'link', 'checkbox', 'option'].includes(role) ||
        style.cursor === 'pointer';

      if (!clickable && el.children.length > 3 && (el.innerText || '').length > 180) {
        continue;
      }

      let rawId =
        el.getAttribute('data-qa') ||
        el.id ||
        el.getAttribute('name') ||
        el.getAttribute('data-testid') ||
        '';

      if (!rawId && (tag === 'button' || tag === 'a' || role === 'button')) {
        const wrapper = el.closest('[data-qa],[id]');
        if (wrapper && wrapper !== document.body && wrapper !== document.documentElement) {
          const wRect = wrapper.getBoundingClientRect();
          if (wRect.height > 0 && wRect.height < 140) {
            rawId = wrapper.getAttribute('data-qa') || wrapper.id || '';
          }
        }
      }

      let text = '';
      if (editable) {
        const val = String(el.value || '');
        text = inputType === 'password' ? (val ? '•'.repeat(val.length) : '') : val.trim();
      } else if (tag === 'select') {
        const idx = el.selectedIndex;
        text = idx >= 0 && el.options[idx] ? String(el.options[idx].text || '').trim() : '';
      } else if (tag === 'input') {
        text = String(el.value || '').trim();
      } else {
        text = String(el.innerText || el.textContent || '')
          .replace(/\\s+/g, ' ')
          .trim()
          .slice(0, 200);
      }

      let desc =
        el.getAttribute('placeholder') ||
        el.getAttribute('aria-label') ||
        el.getAttribute('title') ||
        '';

      if (!desc && el.id) {
        try {
          const lbl = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
          if (lbl) {
            desc = String(lbl.innerText || lbl.textContent || '').replace(/\\s+/g, ' ').trim();
          }
        } catch (_) {}
      }

      if (!rawId && !text && !desc && !clickable && !editable) continue;

      items.push({
        tag,
        rawId: String(rawId).trim(),
        text,
        desc: String(desc).trim().slice(0, 160),
        clickable,
        editable,
        focused: document.activeElement === el,
        left: rect.left,
        top: rect.top,
        right: rect.right,
        bottom: rect.bottom,
      });
      if (items.length >= 160) break;
    }

    return {
      url: String(window.location.href || ''),
      vw,
      vh,
      nodes: items,
    };
  }
  return __pfExtractDomHierarchy();
})()
"""


class CdpSession(Protocol):
    """Minimal async Chrome DevTools Protocol client session."""

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]: ...

    async def close(self) -> None: ...


def css_rect_to_device_bounds(
    left_css: float,
    top_css: float,
    right_css: float,
    bottom_css: float,
    *,
    viewport_w: float = float(CSS_VIEWPORT_WIDTH),
    viewport_h: float = float(CSS_VIEWPORT_HEIGHT),
) -> UiBounds | None:
    """Scale CSS viewport rectangle into 1080x2400 physical device UiBounds."""
    sx = PHYSICAL_SCREEN_WIDTH / max(1.0, viewport_w)
    sy = PHYSICAL_SCREEN_HEIGHT / max(1.0, viewport_h)
    left = max(0, min(PHYSICAL_SCREEN_WIDTH, int(round(left_css * sx))))
    top = max(0, min(PHYSICAL_SCREEN_HEIGHT, int(round(top_css * sy))))
    right = max(0, min(PHYSICAL_SCREEN_WIDTH, int(round(right_css * sx))))
    bottom = max(0, min(PHYSICAL_SCREEN_HEIGHT, int(round(bottom_css * sy))))
    if right - left < 6 or bottom - top < 6:
        return None
    return UiBounds(left=left, top=top, right=right, bottom=bottom)


def device_point_to_css(
    x_device: float,
    y_device: float,
    *,
    viewport_w: float = float(CSS_VIEWPORT_WIDTH),
    viewport_h: float = float(CSS_VIEWPORT_HEIGHT),
) -> tuple[float, float]:
    """Convert 1080x2400 physical touch coordinates into CSS viewport coordinates."""
    sx = PHYSICAL_SCREEN_WIDTH / max(1.0, viewport_w)
    sy = PHYSICAL_SCREEN_HEIGHT / max(1.0, viewport_h)
    css_x = max(1.0, min(max(1.0, viewport_w - 1.0), x_device / sx))
    css_y = max(1.0, min(max(1.0, viewport_h - 1.0), y_device / sy))
    return (css_x, css_y)


def find_chromium_binary() -> str:
    """Locate Chromium or Google Chrome executable on any Linux host or container."""
    env_bin = os.environ.get("PHONEFARM_CHROMIUM_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    for candidate in ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome"):
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    raise RuntimeError(
        "Headless browser binary not found (install `chromium` or set PHONEFARM_CHROMIUM_BIN)"
    )


def _pick_free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        addr = sock.getsockname()
        return int(addr[1])


def _tag_to_android_class(tag: str, *, editable: bool, clickable: bool) -> str:
    if editable:
        return "android.widget.EditText"
    if tag == "select":
        return "android.widget.Spinner"
    if tag in ("button", "a") or clickable:
        return "android.widget.Button"
    return "android.widget.TextView"


class LiveCdpWebSocketSession:
    """Manages a spawned headless Chromium process and multiplexed CDP WebSocket connection."""

    def __init__(
        self,
        *,
        process: asyncio.subprocess.Process,
        ws: ClientConnection,
        profile_dir: Path,
    ) -> None:
        self._process = process
        self._ws = ws
        self._profile_dir = profile_dir
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._reader_task = asyncio.create_task(self._reader_loop())
        self._closed = False

    @classmethod
    async def launch(cls, binary_path: str | None = None) -> LiveCdpWebSocketSession:
        chrome_bin = binary_path or find_chromium_binary()
        debug_port = _pick_free_local_port()
        profile_dir = Path(tempfile.mkdtemp(prefix="pf_mobile_chrome_"))

        args = [
            chrome_bin,
            "--headless=new",
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled",
            "--disable-infobars",
            "--disable-popup-blocking",
            "--disable-background-networking",
            "--lang=ru-RU",
            f"--window-size={CSS_VIEWPORT_WIDTH},{CSS_VIEWPORT_HEIGHT}",
            f"--remote-debugging-port={debug_port}",
            f"--user-data-dir={profile_dir}",
            "about:blank",
        ]
        process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

        ws_url = await cls._wait_for_page_ws_url(debug_port, timeout_sec=12.0)
        ws = await websockets.connect(ws_url, max_size=16 * 1024 * 1024)
        return cls(process=process, ws=ws, profile_dir=profile_dir)

    @staticmethod
    async def _wait_for_page_ws_url(port: int, timeout_sec: float) -> str:
        deadline = time.monotonic() + timeout_sec
        list_url = f"http://127.0.0.1:{port}/json/list"
        while time.monotonic() < deadline:
            try:
                raw = await asyncio.to_thread(_http_get_bytes, list_url)
                targets = json.loads(raw.decode("utf-8"))
                if isinstance(targets, list):
                    for target in targets:
                        if (
                            isinstance(target, dict)
                            and target.get("type") == "page"
                            and target.get("webSocketDebuggerUrl")
                        ):
                            return str(target["webSocketDebuggerUrl"])
            except Exception:
                pass
            await asyncio.sleep(0.12)
        raise TimeoutError(f"Chromium CDP endpoint on port {port} did not become ready")

    async def _reader_loop(self) -> None:
        try:
            async for raw_msg in self._ws:
                if not isinstance(raw_msg, str):
                    continue
                data = json.loads(raw_msg)
                msg_id = data.get("id")
                if isinstance(msg_id, int):
                    fut = self._pending.pop(msg_id, None)
                    if fut is not None and not fut.done():
                        if "error" in data:
                            fut.set_exception(RuntimeError(f"CDP error: {data['error']}"))
                        else:
                            res = data.get("result")
                            fut.set_result(res if isinstance(res, dict) else {})
        except Exception as exc:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(exc)
            self._pending.clear()

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut
        envelope = {"id": req_id, "method": method, "params": params or {}}
        try:
            await self._ws.send(json.dumps(envelope))
            return await asyncio.wait_for(fut, timeout=25.0)
        except Exception:
            self._pending.pop(req_id, None)
            raise

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._reader_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._reader_task
        with contextlib.suppress(Exception):
            await self._ws.close()
        if self._process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self._process.terminate()
            try:
                await asyncio.wait_for(self._process.wait(), timeout=3.0)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    self._process.kill()
        shutil.rmtree(self._profile_dir, ignore_errors=True)


def _http_get_bytes(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=1.5) as resp:
        return bytes(resp.read())


class ChromiumCdpMobileBrowser:
    """Real mobile web browser runtime outputting 1080x2400 PFVF JPEG frames and UiNodes."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Awaitable[CdpSession]] | None = None,
    ) -> None:
        self._session_factory = session_factory or LiveCdpWebSocketSession.launch
        self._session: CdpSession | None = None
        self._initialized = False
        self._op_lock = asyncio.Lock()
        self.current_url: str = "about:blank"
        self._layout_vw: float = float(CSS_VIEWPORT_WIDTH)
        self._layout_vh: float = float(CSS_VIEWPORT_HEIGHT)

    @property
    def is_active(self) -> bool:
        return self._session is not None

    async def _ensure_session(self) -> CdpSession:
        if self._session is None:
            self._session = await self._session_factory()
            self._initialized = False

        if not self._initialized:
            sess = self._session
            await sess.send("Page.enable")
            await sess.send("Runtime.enable")
            await sess.send("Network.enable")
            await sess.send("Network.setBlockedURLs", {"urls": BLOCKED_AD_URL_PATTERNS})
            await sess.send(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": CSS_VIEWPORT_WIDTH,
                    "height": CSS_VIEWPORT_HEIGHT,
                    "deviceScaleFactor": DEVICE_SCALE_FACTOR,
                    "mobile": True,
                    "screenWidth": CSS_VIEWPORT_WIDTH,
                    "screenHeight": CSS_VIEWPORT_HEIGHT,
                },
            )
            await sess.send(
                "Emulation.setTouchEmulationEnabled",
                {"enabled": True, "maxTouchPoints": 5},
            )
            await sess.send(
                "Emulation.setUserAgentOverride",
                {
                    "userAgent": PIXEL_10_MOBILE_UA,
                    "acceptLanguage": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
                    "platform": "Linux armv8l",
                    "userAgentMetadata": {
                        "brands": [
                            {"brand": "Chromium", "version": "134"},
                            {"brand": "Not:A-Brand", "version": "24"},
                            {"brand": "Google Chrome", "version": "134"},
                        ],
                        "fullVersionList": [
                            {"brand": "Chromium", "version": "134.0.6998.135"},
                            {"brand": "Not:A-Brand", "version": "24.0.0.0"},
                            {"brand": "Google Chrome", "version": "134.0.6998.135"},
                        ],
                        "platform": "Android",
                        "platformVersion": "16.0.0",
                        "architecture": "",
                        "model": "Pixel 10",
                        "mobile": True,
                    },
                },
            )
            await sess.send(
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": _STEALTH_INIT_SCRIPT},
            )
            self._initialized = True
        return self._session

    async def _wait_for_dom_ready(
        self,
        timeout_sec: float = 12.0,
        *,
        require_fresh_doc: bool = False,
    ) -> None:
        """Wait for stylesheets, images, and layout (`document.readyState === 'complete'`)."""
        if self._session is None:
            return
        expr = (
            "(!window.__pfOldDoc && document.readyState === 'complete') ? 'complete' : 'loading'"
            if require_fresh_doc
            else "document.readyState"
        )
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            try:
                res = await self._session.send(
                    "Runtime.evaluate",
                    {"expression": expr, "returnByValue": True},
                )
                state = str(res.get("result", {}).get("value", ""))
                if state == "complete":
                    return
            except Exception:
                pass
            await asyncio.sleep(0.10)

    async def open_url(self, url: str) -> None:
        async with self._op_lock:
            target_url = url.strip() or "https://automationexercise.com/login"
            if not target_url.startswith(("http://", "https://", "about:")):
                target_url = f"https://{target_url}"
            sess = await self._ensure_session()
            with contextlib.suppress(Exception):
                await sess.send(
                    "Runtime.evaluate",
                    {"expression": "window.__pfOldDoc = true;", "returnByValue": True},
                )
            self.current_url = target_url
            await sess.send("Page.navigate", {"url": target_url})
            await self._wait_for_dom_ready(timeout_sec=14.0, require_fresh_doc=True)

    async def get_hierarchy(self) -> ScreenHierarchyPayload:
        async with self._op_lock:
            sess = await self._ensure_session()
            res = await sess.send(
                "Runtime.evaluate",
                {"expression": _DOM_EXTRACTION_SCRIPT, "returnByValue": True},
            )
            raw_val = res.get("result", {}).get("value")
            if not isinstance(raw_val, dict):
                return ScreenHierarchyPayload(
                    package_name="com.android.chrome",
                    activity_name=self.current_url,
                    nodes=[],
                )

            page_url = str(raw_val.get("url") or self.current_url)
            self.current_url = page_url
            self._layout_vw = float(raw_val.get("vw") or CSS_VIEWPORT_WIDTH)
            self._layout_vh = float(raw_val.get("vh") or CSS_VIEWPORT_HEIGHT)
            raw_nodes = raw_val.get("nodes", [])
            ui_nodes: list[UiNode] = []

            if isinstance(raw_nodes, list):
                for idx, item in enumerate(raw_nodes):
                    if not isinstance(item, dict):
                        continue
                    bounds = css_rect_to_device_bounds(
                        float(item.get("left", 0.0)),
                        float(item.get("top", 0.0)),
                        float(item.get("right", 0.0)),
                        float(item.get("bottom", 0.0)),
                        viewport_w=self._layout_vw,
                        viewport_h=self._layout_vh,
                    )
                    if bounds is None:
                        continue
                    tag = str(item.get("tag", "div"))
                    editable = bool(item.get("editable", False))
                    clickable = bool(item.get("clickable", False))
                    raw_id = str(item.get("rawId", "")).strip()
                    res_id = f"com.android.chrome:id/{raw_id}" if raw_id else ""

                    ui_nodes.append(
                        UiNode(
                            node_id=f"web_{idx}",
                            class_name=_tag_to_android_class(
                                tag, editable=editable, clickable=clickable
                            ),
                            resource_id=res_id,
                            text=str(item.get("text", "")),
                            content_desc=str(item.get("desc", "")),
                            clickable=clickable,
                            editable=editable,
                            focused=bool(item.get("focused", False)),
                            bounds=bounds,
                        )
                    )

            return ScreenHierarchyPayload(
                package_name="com.android.chrome",
                activity_name=page_url,
                nodes=ui_nodes,
            )

    async def apply_touch_path(self, touch: TouchPathCommandPayload) -> None:
        async with self._op_lock:
            sess = await self._ensure_session()

            if touch.gesture_kind == "swipe" and len(touch.points) >= 2:
                p_start = touch.points[0]
                p_end = touch.points[-1]
                sx = PHYSICAL_SCREEN_WIDTH / max(1.0, self._layout_vw)
                sy = PHYSICAL_SCREEN_HEIGHT / max(1.0, self._layout_vh)
                dx_css = (p_start.x - p_end.x) / sx
                dy_css = (p_start.y - p_end.y) / sy
                await sess.send(
                    "Runtime.evaluate",
                    {
                        "expression": (
                            f"window.scrollBy({dx_css:.2f}, {dy_css:.2f}); window.scrollY;"
                        ),
                        "returnByValue": True,
                    },
                )
                await asyncio.sleep(0.08)
                return

            pt = touch.points[-1]
            css_x, css_y = device_point_to_css(
                pt.x,
                pt.y,
                viewport_w=self._layout_vw,
                viewport_h=self._layout_vh,
            )
            arm_click_tracker_js = """
            (() => {
              window.__pfTapTarget = null;
              window.addEventListener(
                'click',
                (ev) => { window.__pfTapTarget = ev.target; },
                { capture: true, once: true }
              );
              return true;
            })()
            """
            with contextlib.suppress(Exception):
                await sess.send(
                    "Runtime.evaluate",
                    {"expression": arm_click_tracker_js, "returnByValue": True},
                )

            await sess.send(
                "Input.dispatchMouseEvent",
                {"type": "mouseMoved", "x": css_x, "y": css_y, "button": "none"},
            )
            await sess.send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mousePressed",
                    "x": css_x,
                    "y": css_y,
                    "button": "left",
                    "clickCount": 1,
                },
            )
            await sess.send(
                "Input.dispatchMouseEvent",
                {
                    "type": "mouseReleased",
                    "x": css_x,
                    "y": css_y,
                    "button": "left",
                    "clickCount": 1,
                },
            )
            tap_dom_js = f"""
            (() => {{
              const hit = document.elementFromPoint({css_x:.1f}, {css_y:.1f});
              if (!hit) return false;
              const tag = hit.tagName.toLowerCase();
              if (tag === 'iframe') return true;
              const inpType = (hit.getAttribute('type') || 'text').toLowerCase();
              const isTextInput =
                tag === 'textarea' ||
                (tag === 'input' &&
                  !['submit', 'button', 'checkbox', 'radio', 'reset', 'image'].includes(inpType));
              if (isTextInput) {{
                hit.focus();
                return true;
              }}
              const childLink = tag === 'li' ? hit.querySelector('a[href], button') : null;
              const clickable =
                hit.closest('button, a, select, [role="button"], input') || childLink || hit;
              const firedOnTarget =
                window.__pfTapTarget &&
                (window.__pfTapTarget === clickable || clickable.contains(window.__pfTapTarget));
              if (!firedOnTarget) {{
                if (typeof clickable.focus === 'function') clickable.focus();
                if (typeof clickable.click === 'function') clickable.click();
              }}
              return true;
            }})()
            """
            with contextlib.suppress(Exception):
                await sess.send(
                    "Runtime.evaluate", {"expression": tap_dom_js, "returnByValue": True}
                )
            await asyncio.sleep(0.25)
            await self._wait_for_dom_ready(timeout_sec=10.0)

    async def type_char(self, char: str) -> None:
        async with self._op_lock:
            sess = await self._ensure_session()
            await sess.send("Input.insertText", {"text": char})

    async def press_key(self, key: SystemKeyName) -> bool:
        """Handle `enter`, `backspace`, `back`, `home`. Return False when yielding to Home."""
        if key == "home":
            return False
        async with self._op_lock:
            sess = await self._ensure_session()
            if key == "backspace":
                await sess.send(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "rawKeyDown",
                        "key": "Backspace",
                        "code": "Backspace",
                        "windowsVirtualKeyCode": 8,
                        "nativeVirtualKeyCode": 8,
                    },
                )
                await sess.send(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "key": "Backspace",
                        "code": "Backspace",
                        "windowsVirtualKeyCode": 8,
                        "nativeVirtualKeyCode": 8,
                    },
                )
                return True

            if key == "enter":
                await sess.send(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "rawKeyDown",
                        "key": "Enter",
                        "code": "Enter",
                        "windowsVirtualKeyCode": 13,
                        "nativeVirtualKeyCode": 13,
                        "text": "\r",
                    },
                )
                await sess.send(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "key": "Enter",
                        "code": "Enter",
                        "windowsVirtualKeyCode": 13,
                        "nativeVirtualKeyCode": 13,
                    },
                )
                await asyncio.sleep(0.18)
                await self._wait_for_dom_ready(timeout_sec=10.0)
                return True

            res = await sess.send(
                "Runtime.evaluate",
                {
                    "expression": (
                        "window.history.length > 1 ? (window.history.back(), true) : false"
                    ),
                    "returnByValue": True,
                },
            )
            navigated_back = bool(res.get("result", {}).get("value", False))
            if navigated_back:
                await asyncio.sleep(0.18)
                await self._wait_for_dom_ready(timeout_sec=10.0)
            return navigated_back

    async def render_pfvf_frame(self) -> bytes:
        async with self._op_lock:
            sess = await self._ensure_session()
            shot = await sess.send(
                "Page.captureScreenshot",
                {"format": "jpeg", "quality": 80, "captureBeyondViewport": False},
            )
            raw_b64 = str(shot.get("data", ""))
            jpeg_bytes = base64.b64decode(raw_b64)
            return encode_pfvf_frame(
                codec=PfvfCodec.JPEG,
                width=PHYSICAL_SCREEN_WIDTH,
                height=PHYSICAL_SCREEN_HEIGHT,
                payload=jpeg_bytes,
            )

    async def close(self) -> None:
        async with self._op_lock:
            if self._session is not None:
                sess = self._session
                self._session = None
                self._initialized = False
                await sess.close()
