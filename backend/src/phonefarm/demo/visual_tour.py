"""On-demand visual cursor & click simulation tour over Chrome DevTools Protocol (CDP).

SAFETY & GOVERNANCE INVARIANTS:
1. NEVER launches automatically: `ensure_manual_trigger_confirmed` raises `VisualTourSafetyError`
   unless explicit owner confirmation (`--confirm-live-display`) is supplied at runtime.
2. NEVER solves, clicks, or bypasses CAPTCHA / anti-bot challenges; any HITL pause step hands
   control strictly to the human operator sitting at the display.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Any

import httpx
import websockets
from pydantic import BaseModel, ConfigDict


class VisualTourSafetyError(RuntimeError):
    """Raised when attempting to run the live display visual tour without owner confirmation."""


class VisualTourStepSpec(BaseModel):
    """Metadata describing a visual walkthrough stage."""

    model_config = ConfigDict(extra="forbid")

    step_id: str
    title_ru: str
    subtitle_ru: str
    selector: str = ""


DEFAULT_VISUAL_TOUR_STEPS: tuple[VisualTourStepSpec, ...] = (
    VisualTourStepSpec(
        step_id="login_gate",
        title_ru="Шаг 1 / 10 — Вход в защищённый офисный Веб-дашборд",
        subtitle_ru="Вводим пароль офисного стенда и открываем Make Studio v4.0.",
        selector='[data-testid="dashboard-login-submit"]',
    ),
    VisualTourStepSpec(
        step_id="postgres_vault",
        title_ru="Шаг 2 / 10 — Единая БД PostgreSQL (устройства и доступы)",
        subtitle_ru="Проверяем Google Pixel 10a и перенесённые в PostgreSQL аккаунты сервисов.",
        selector='[data-testid="rail-entities-btn"]',
    ),
    VisualTourStepSpec(
        step_id="llm_telemetry",
        title_ru="Шаг 3 / 10 — AI-супервизор, кеш-префикс v4.0 и квоты LLM",
        subtitle_ru="Проверяем статистику токенов/кеша в PostgreSQL и живой статус шлюза Grok.",
        selector='[data-testid="open-settings-btn"]',
    ),
    VisualTourStepSpec(
        step_id="chat_architect_create",
        title_ru="Шаг 4 / 10 — Чат-архитектор сценариев налету (9 LLM Skills)",
        subtitle_ru="Строим из промпта компактный циклический граф «TikTok: 100 рилсов + лайк».",
        selector='[data-testid="open-ai-generator-btn"]',
    ),
    VisualTourStepSpec(
        step_id="chat_architect_refine",
        title_ru="Шаг 5 / 10 — Живая доработка сценария в том же диалоге",
        subtitle_ru="Меняем параметры сценария налету текстовой командой: 15 повторов, лайки ВЫКЛ.",
        selector='[data-testid="submit-ai-generate-btn"]',
    ),
    VisualTourStepSpec(
        step_id="v3_pg_action_presets",
        title_ru="Шаг 6 / 10 — v3.0: Выученные JSON-пресеты действий (PostgreSQL)",
        subtitle_ru="Добавляем атомарный проверенный JSON-пресет напрямую из ActionPresetVault.",
        selector='[data-testid="pg-presets-and-trees-panel"]',
    ),
    VisualTourStepSpec(
        step_id="v4_explore_interface",
        title_ru="Шаг 7 / 10 — v4.0: Живой обход «🔍 Изучить интерфейс» на Pixel 10a",
        subtitle_ru=(
            "Изучаем мобильный сайт на смартфоне с безопасным раскрытием бургер-меню ☰ "
            "и записью документации сервиса в PostgreSQL."
        ),
        selector='[data-testid="chat-explore-interface-btn"]',
    ),
    VisualTourStepSpec(
        step_id="v4_compile_linear_blocks",
        title_ru="Шаг 8 / 10 — v4.0: Сборка «🧱 Линейный сценарий» из обычных блоков",
        subtitle_ru=(
            "В 1 клик компилируем изученную память сервиса в готовый линейный сценарий "
            "из обычных блоков Make Studio."
        ),
        selector='[data-testid^="compile-linear-blocks-btn-"]',
    ),
    VisualTourStepSpec(
        step_id="live_pixel_run",
        title_ru="Шаг 9 / 10 — Боевой вход на Pixel 10a + проверка сессии skip_if_active",
        subtitle_ru=(
            "Выполняем живой вход с аккаунтом из PostgreSQL (/dev/uinput по Gboard) "
            "и повторный запуск с мгновенным переиспользованием активной сессии."
        ),
        selector=".make-bottom-dock .make-run-btn",
    ),
    VisualTourStepSpec(
        step_id="p2_captcha_hitl_handoff",
        title_ru="Шаг 10 / 10 — Приёмка P2: Подвод к паузе оператора (HITL)",
        subtitle_ru=(
            "Выполняем живой поиск в Google на Pixel 10a, открываем демо-форму и передаём "
            "управление оператору на штатной паузе paused_operator."
        ),
        selector="#scenario-select",
    ),
)


def ensure_manual_trigger_confirmed(*, confirmed: bool) -> None:
    """Block execution unless `--confirm-live-display` was explicitly passed on owner command."""
    if not confirmed:
        raise VisualTourSafetyError(
            "Запуск визуальной демонстрации заблокирован предохранителем: "
            "скрипт разрешено запускать ТОЛЬКО по прямой команде владельца "
            "с явным флагом --confirm-live-display."
        )


def build_cursor_glide_points(
    *,
    start: tuple[float, float],
    end: tuple[float, float],
    steps: int = 20,
) -> list[tuple[float, float]]:
    """Compute smooth cubic-eased cursor waypoints with slight natural arc between two UI points."""
    count = max(2, steps)
    sx, sy = start
    ex, ey = end
    dx = ex - sx
    dy = ey - sy
    arc_x = -dy * 0.08
    arc_y = dx * 0.08

    points: list[tuple[float, float]] = []
    for idx in range(count):
        if idx == 0:
            points.append((sx, sy))
            continue
        if idx == count - 1:
            points.append((ex, ey))
            continue
        t = idx / (count - 1)
        eased = t * t * (3.0 - 2.0 * t)
        bell = 4.0 * t * (1.0 - t)
        px = round(sx + dx * eased + arc_x * bell, 2)
        py = round(sy + dy * eased + arc_y * bell, 2)
        points.append((px, py))
    return points


def build_visual_overlay_bootstrap_js() -> str:
    """Return idempotent DOM overlay JS rendering cursor, target outline, click ripples, and HUD."""
    return r"""
(() => {
  if (window.__pfVisualTourReady) return true;
  window.__pfVisualTourReady = true;

  const ensureRoot = () => {
    if (document.getElementById("pf-visual-tour-style")) return;
    const style = document.createElement("style");
    style.id = "pf-visual-tour-style";
    style.textContent = `
      #pf-visual-tour-banner {
        position: fixed;
        top: 14px;
        left: 50%;
        transform: translateX(-50%);
        z-index: 2147483645;
        max-width: min(880px, 94vw);
        background: rgba(10, 17, 30, 0.94);
        color: #f8fafc;
        border: 2px solid #22d3ee;
        border-radius: 14px;
        padding: 12px 18px;
        box-shadow: 0 14px 38px rgba(0, 0, 0, 0.55), 0 0 22px rgba(34, 211, 238, 0.35);
        font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
        pointer-events: auto;
        transition: all 0.25s ease;
      }
      #pf-visual-tour-banner .pf-tour-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 14px;
        font-size: 16px;
        font-weight: 700;
        color: #67e8f9;
        margin-bottom: 4px;
      }
      #pf-visual-tour-banner .pf-tour-sub {
        font-size: 14px;
        line-height: 1.4;
        color: #e2e8f0;
      }
      #pf-visual-tour-banner .pf-tour-close {
        background: rgba(255, 255, 255, 0.12);
        color: #f8fafc;
        border: 1px solid rgba(255, 255, 255, 0.25);
        border-radius: 8px;
        padding: 3px 9px;
        cursor: pointer;
        font-size: 12px;
      }
      #pf-visual-tour-cursor {
        position: fixed;
        top: 0;
        left: 0;
        width: 38px;
        height: 38px;
        z-index: 2147483647;
        pointer-events: none;
        transform: translate(60px, 60px);
        filter: drop-shadow(0 4px 10px rgba(0,0,0,0.65)) drop-shadow(0 0 10px #22d3ee);
      }
      #pf-visual-tour-highlight {
        position: fixed;
        z-index: 2147483644;
        pointer-events: none;
        border: 3px solid #f59e0b;
        border-radius: 10px;
        box-shadow: 0 0 0 4px rgba(245, 158, 11, 0.28), 0 0 22px rgba(34, 211, 238, 0.55);
        transition: all 0.18s ease-out;
        display: none;
      }
      .pf-tour-ripple {
        position: fixed;
        width: 22px;
        height: 22px;
        margin-left: -11px;
        margin-top: -11px;
        border-radius: 50%;
        border: 3px solid #f59e0b;
        background: rgba(34, 211, 238, 0.28);
        z-index: 2147483646;
        pointer-events: none;
        animation: pfTourRippleAnim 0.72s ease-out forwards;
      }
      @keyframes pfTourRippleAnim {
        0% { transform: scale(0.4); opacity: 1; }
        100% { transform: scale(3.6); opacity: 0; }
      }
    `;
    document.head.appendChild(style);

    const banner = document.createElement("div");
    banner.id = "pf-visual-tour-banner";
    banner.innerHTML = [
      '<div class="pf-tour-head">',
      '  <span id="pf-tour-title">🤖 Живая авто-демонстрация PhoneFarm v4.0</span>',
      '  <button type="button" class="pf-tour-close" id="pf-tour-close-btn">✕ Скрыть</button>',
      '</div>',
      '<div class="pf-tour-sub" id="pf-tour-sub">Подготовка интерфейса...</div>'
    ].join("");
    document.body.appendChild(banner);
    const closeBtn = document.getElementById("pf-tour-close-btn");
    if (closeBtn) {
      closeBtn.addEventListener("click", () => { banner.style.display = "none"; });
    }

    const hl = document.createElement("div");
    hl.id = "pf-visual-tour-highlight";
    document.body.appendChild(hl);

    const cursor = document.createElement("div");
    cursor.id = "pf-visual-tour-cursor";
    cursor.innerHTML = [
      '<svg width="38" height="38" viewBox="0 0 38 38" fill="none"',
      ' xmlns="http://www.w3.org/2000/svg">',
      '  <circle cx="8" cy="8" r="7" fill="rgba(245, 158, 11, 0.38)"',
      '   stroke="#22d3ee" stroke-width="2"/>',
      '  <path d="M7 6L30 17L19.5 20.5L15.5 31L7 6Z" fill="#22d3ee"',
      '   stroke="#0f172a" stroke-width="2.4" stroke-linejoin="round"/>',
      '</svg>'
    ].join("");
    document.body.appendChild(cursor);
  };

  window.__pfTourBanner = (title, sub) => {
    ensureRoot();
    const b = document.getElementById("pf-visual-tour-banner");
    if (b) b.style.display = "block";
    const tEl = document.getElementById("pf-tour-title");
    const sEl = document.getElementById("pf-tour-sub");
    if (tEl) tEl.textContent = title;
    if (sEl) sEl.textContent = sub;
  };

  window.__pfTourMove = (x, y) => {
    ensureRoot();
    const c = document.getElementById("pf-visual-tour-cursor");
    if (c) {
      c.style.transform = `translate(${Math.round(x - 7)}px, ${Math.round(y - 6)}px)`;
    }
  };

  window.__pfTourHighlightRect = (left, top, width, height, visible) => {
    ensureRoot();
    const hl = document.getElementById("pf-visual-tour-highlight");
    if (!hl) return;
    if (!visible) {
      hl.style.display = "none";
      return;
    }
    hl.style.display = "block";
    hl.style.left = `${Math.round(left - 5)}px`;
    hl.style.top = `${Math.round(top - 5)}px`;
    hl.style.width = `${Math.round(width + 10)}px`;
    hl.style.height = `${Math.round(height + 10)}px`;
  };

  window.__pfTourRipple = (x, y) => {
    ensureRoot();
    const r = document.createElement("div");
    r.className = "pf-tour-ripple";
    r.style.left = `${Math.round(x)}px`;
    r.style.top = `${Math.round(y)}px`;
    document.body.appendChild(r);
    setTimeout(() => r.remove(), 800);
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", ensureRoot);
  } else {
    ensureRoot();
  }
  return true;
})();
"""


def _pick_free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        addr = sock.getsockname()
        return int(addr[1])


def _find_chrome_executable() -> str:
    for candidate in (
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which("google-chrome") or shutil.which("chromium")
    if not found:
        raise RuntimeError("На стенде не найден браузер Google Chrome / Chromium.")
    return found


@dataclass
class _CdpSession:
    ws: Any
    _msg_id: int = 0
    _cursor_pos: tuple[float, float] = (140.0, 120.0)

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._msg_id += 1
        req_id = self._msg_id
        payload = {"id": req_id, "method": method, "params": params or {}}
        await self.ws.send(json.dumps(payload))
        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=45.0)
            msg = json.loads(raw)
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} error: {msg['error']}")
                res = msg.get("result")
                return dict(res) if isinstance(res, dict) else {}

    async def eval_js(self, expression: str) -> Any:
        res = await self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        remote_obj = res.get("result", {})
        if isinstance(remote_obj, dict):
            return remote_obj.get("value")
        return None

    async def set_banner(self, title_ru: str, sub_ru: str) -> None:
        await self.eval_js(build_visual_overlay_bootstrap_js())
        await self.eval_js(
            f"window.__pfTourBanner({json.dumps(title_ru)}, {json.dumps(sub_ru)});"
        )

    async def wait_for_selector_box(
        self,
        selector: str,
        *,
        timeout_sec: float = 12.0,
        text_contains: str = "",
    ) -> dict[str, float] | None:
        deadline = time.monotonic() + timeout_sec
        sel_js = json.dumps(selector)
        txt_js = json.dumps(text_contains)
        while time.monotonic() < deadline:
            box = await self.eval_js(
                f"""
                (() => {{
                  const nodes = Array.from(document.querySelectorAll({sel_js}));
                  const needle = {txt_js};
                  const el = nodes.find((n) => {{
                    if (needle && !(n.textContent || "").includes(needle)) return false;
                    const r = n.getBoundingClientRect();
                    return r.width > 2 && r.height > 2;
                  }});
                  if (!el) return null;
                  el.scrollIntoView({{ block: "nearest", inline: "nearest" }});
                  const r = el.getBoundingClientRect();
                  return {{
                    left: r.left,
                    top: r.top,
                    width: r.width,
                    height: r.height,
                    cx: r.left + r.width / 2,
                    cy: r.top + r.height / 2
                  }};
                }})()
                """
            )
            if isinstance(box, dict) and "cx" in box:
                return {k: float(v) for k, v in box.items()}
            await asyncio.sleep(0.25)
        return None

    async def glide_and_click(
        self,
        selector: str,
        *,
        text_contains: str = "",
        dwell_before_click_sec: float = 0.42,
        dwell_after_click_sec: float = 0.85,
        timeout_sec: float = 12.0,
    ) -> bool:
        box = await self.wait_for_selector_box(
            selector,
            timeout_sec=timeout_sec,
            text_contains=text_contains,
        )
        if box is None:
            return False

        await self.eval_js(build_visual_overlay_bootstrap_js())
        await self.eval_js(
            f"window.__pfTourHighlightRect({box['left']}, {box['top']}, "
            f"{box['width']}, {box['height']}, true);"
        )

        target = (box["cx"], box["cy"])
        waypoints = build_cursor_glide_points(start=self._cursor_pos, end=target, steps=22)
        for px, py in waypoints:
            await self.eval_js(f"window.__pfTourMove({px}, {py});")
            await self.call(
                "Input.dispatchMouseEvent",
                {"type": "mouseMoved", "x": px, "y": py, "button": "none"},
            )
            await asyncio.sleep(0.03)
        self._cursor_pos = target

        await asyncio.sleep(dwell_before_click_sec)
        await self.eval_js(f"window.__pfTourRipple({target[0]}, {target[1]});")

        sel_js = json.dumps(selector)
        txt_js = json.dumps(text_contains)
        await self.eval_js(
            f"""
            (() => {{
              const nodes = Array.from(document.querySelectorAll({sel_js}));
              const needle = {txt_js};
              const el = nodes.find((n) => !needle || (n.textContent || "").includes(needle));
              if (el) {{
                el.focus();
                el.click();
              }}
            }})()
            """
        )
        await asyncio.sleep(dwell_after_click_sec)
        return True

    async def fill_react_input(
        self,
        selector: str,
        value: str,
        *,
        char_delay_sec: float = 0.035,
    ) -> bool:
        clicked = await self.glide_and_click(selector, dwell_after_click_sec=0.28)
        if not clicked:
            return False
        sel_js = json.dumps(selector)
        await self.eval_js(
            f"""
            (() => {{
              const el = document.querySelector({sel_js});
              if (!el) return;
              const proto = el.tagName === "TEXTAREA"
                ? window.HTMLTextAreaElement.prototype
                : window.HTMLInputElement.prototype;
              const desc = Object.getOwnPropertyDescriptor(proto, "value");
              if (desc && desc.set) {{
                desc.set.call(el, "");
              }} else {{
                el.value = "";
              }}
              el.dispatchEvent(new Event("input", {{ bubbles: true }}));
            }})()
            """
        )
        progressive = ""
        for ch in value:
            progressive += ch
            val_js = json.dumps(progressive)
            await self.eval_js(
                f"""
                (() => {{
                  const el = document.querySelector({sel_js});
                  if (!el) return;
                  const proto = el.tagName === "TEXTAREA"
                    ? window.HTMLTextAreaElement.prototype
                    : window.HTMLInputElement.prototype;
                  const desc = Object.getOwnPropertyDescriptor(proto, "value");
                  if (desc && desc.set) {{
                    desc.set.call(el, {val_js});
                  }} else {{
                    el.value = {val_js};
                  }}
                  el.dispatchEvent(new Event("input", {{ bubbles: true }}));
                  el.dispatchEvent(new Event("change", {{ bubbles: true }}));
                }})()
                """
            )
            await asyncio.sleep(char_delay_sec)
        return True


async def _wait_chat_busy_finished(cdp: _CdpSession, *, max_ticks: int = 80) -> None:
    for _ in range(max_ticks):
        busy = await cdp.eval_js(
            """
            (() => {
              const btn = document.querySelector('[data-testid="submit-ai-generate-btn"]');
              const expBtn = document.querySelector('[data-testid="chat-explore-interface-btn"]');
              return Boolean((btn && btn.disabled) || (expBtn && expBtn.disabled));
            })()
            """
        )
        if not busy:
            break
        await asyncio.sleep(0.5)


async def _select_scenario_option(cdp: _CdpSession, needle_a: str, needle_b: str) -> bool:
    await cdp.glide_and_click("#scenario-select", dwell_after_click_sec=0.45)
    na = json.dumps(needle_a)
    nb = json.dumps(needle_b)
    ok = await cdp.eval_js(
        f"""
        (() => {{
          const sel = document.querySelector("#scenario-select");
          if (!sel) return false;
          const opt = Array.from(sel.options).find(
            (o) => o.value.includes({na}) || o.value.includes({nb})
          );
          if (!opt) return false;
          sel.value = opt.value;
          sel.dispatchEvent(new Event("change", {{ bubbles: true }}));
          return true;
        }})()
        """
    )
    await asyncio.sleep(1.2)
    return bool(ok)


async def _wait_for_run_outcome(
    cdp: _CdpSession,
    *,
    banner_prefix: str,
    banner_sub: str,
    max_sec: int = 115,
    stop_on_operator_pause: bool = True,
    expect_fresh_start: bool = False,
) -> str:
    if expect_fresh_start:
        for _ in range(10):
            cls_now = str(
                await cdp.eval_js(
                    """
                    (() => {
                      const pill = document.querySelector(".run-progress-pill");
                      return pill ? pill.className : "";
                    })()
                    """
                )
                or ""
            )
            if "status-running" in cls_now:
                break
            await asyncio.sleep(0.35)

    for tick in range(max_sec):
        info = await cdp.eval_js(
            """
            (() => {
              const pill = document.querySelector(".run-progress-pill");
              if (!pill) return { cls: "", txt: "" };
              return {
                cls: pill.className || "",
                txt: (pill.textContent || "").trim()
              };
            })()
            """
        )
        cls_str = str(info.get("cls", "")) if isinstance(info, dict) else ""
        s_txt = str(info.get("txt", "")) if isinstance(info, dict) else ""

        if stop_on_operator_pause and (
            "status-paused_operator" in cls_str or "Пауза оператора" in s_txt
        ):
            return "paused_operator"
        if "status-completed" in cls_str or "Завершен" in s_txt:
            return "completed"
        if "status-failed" in cls_str or "status-stopped" in cls_str or "Ошибка" in s_txt:
            return "failed"
        if s_txt:
            await cdp.set_banner(f"{banner_prefix} · {s_txt}", banner_sub)
        if tick > 10 and not s_txt:
            break
        await asyncio.sleep(1.0)
    return "timeout"


async def run_live_ubuntu_visual_tour(
    *,
    confirmed: bool,
    dashboard_url: str = "http://127.0.0.1:8765",
    dashboard_password: str = "",
    run_live_phone_scenario: bool = True,
    prepare_p2_captcha_handoff: bool = False,
    explore_target_url: str = "https://nordelvpn.com",
    keep_browser_open: bool = True,
) -> dict[str, Any]:
    """Launch visible Chrome on Ubuntu desktop and walk through Make Studio v4.0."""
    ensure_manual_trigger_confirmed(confirmed=confirmed)

    chrome_bin = _find_chrome_executable()
    cdp_port = _pick_free_local_port()
    profile_dir = tempfile.mkdtemp(prefix="phonefarm-visual-tour-")

    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    uid = os.getuid()
    runtime_dir = f"/run/user/{uid}"
    if os.path.isdir(runtime_dir):
        env.setdefault("XDG_RUNTIME_DIR", runtime_dir)
        if "XAUTHORITY" not in env:
            for entry in os.listdir(runtime_dir):
                if entry.startswith(".mutter-Xwaylandauth."):
                    env["XAUTHORITY"] = os.path.join(runtime_dir, entry)
                    break

    chrome_args = [
        chrome_bin,
        f"--remote-debugging-port={cdp_port}",
        "--remote-allow-origins=*",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "--start-maximized",
        "--window-size=1600,960",
        dashboard_url,
    ]
    proc = subprocess.Popen(
        chrome_args,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    ws_url = ""
    async with httpx.AsyncClient(timeout=3.0) as client:
        for _ in range(45):
            try:
                resp = await client.get(f"http://127.0.0.1:{cdp_port}/json/list")
                if resp.status_code == 200:
                    tabs = resp.json()
                    for tab in tabs:
                        if tab.get("type") == "page" and tab.get("webSocketDebuggerUrl"):
                            ws_url = str(tab["webSocketDebuggerUrl"])
                            break
                    if ws_url:
                        break
            except Exception:
                pass
            await asyncio.sleep(0.35)

    if not ws_url:
        proc.terminate()
        raise RuntimeError("Не удалось подключиться к окну Google Chrome по CDP на DISPLAY=:0.")

    completed_steps: list[str] = []
    outcomes: dict[str, str] = {}
    async with websockets.connect(ws_url, max_size=16 * 1024 * 1024) as ws:
        cdp = _CdpSession(ws=ws)
        await cdp.call("Page.enable")
        await cdp.call("Runtime.enable")
        await cdp.call(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": build_visual_overlay_bootstrap_js()},
        )
        await asyncio.sleep(1.2)
        await cdp.eval_js(build_visual_overlay_bootstrap_js())

        # Step 1: Login gate
        s1 = DEFAULT_VISUAL_TOUR_STEPS[0]
        await cdp.set_banner(s1.title_ru, s1.subtitle_ru)
        gate_box = await cdp.wait_for_selector_box(
            '[data-testid="dashboard-password-input"]',
            timeout_sec=3.5,
        )
        if gate_box is not None and dashboard_password:
            await cdp.fill_react_input(
                '[data-testid="dashboard-password-input"]',
                dashboard_password,
                char_delay_sec=0.045,
            )
            await cdp.glide_and_click(
                '[data-testid="dashboard-login-submit"]',
                dwell_after_click_sec=1.6,
            )
            completed_steps.append(s1.step_id)

        # Step 2: PostgreSQL EntityVaultDB
        s2 = DEFAULT_VISUAL_TOUR_STEPS[1]
        await cdp.set_banner(s2.title_ru, s2.subtitle_ru)
        if await cdp.glide_and_click(
            '[data-testid="rail-entities-btn"]',
            dwell_after_click_sec=3.4,
        ):
            completed_steps.append(s2.step_id)
            await cdp.glide_and_click(
                ".make-slide-drawer .mini-action-btn",
                dwell_after_click_sec=0.8,
            )

        # Step 3: LLM telemetry & quota probe
        s3 = DEFAULT_VISUAL_TOUR_STEPS[2]
        await cdp.set_banner(s3.title_ru, s3.subtitle_ru)
        if await cdp.glide_and_click(
            '[data-testid="open-settings-btn"]',
            dwell_after_click_sec=1.1,
        ):
            await cdp.glide_and_click(
                ".settings-modal button",
                text_contains="AI",
                dwell_after_click_sec=1.1,
                timeout_sec=4.0,
            )
            await cdp.glide_and_click(
                '[data-testid="probe-ai-quota-btn"]',
                dwell_after_click_sec=2.4,
                timeout_sec=4.0,
            )
            await cdp.glide_and_click(
                '[data-testid="close-settings-btn"]',
                dwell_after_click_sec=0.8,
            )
            completed_steps.append(s3.step_id)

        # Step 4: Chat Architect creation
        s4 = DEFAULT_VISUAL_TOUR_STEPS[3]
        await cdp.set_banner(s4.title_ru, s4.subtitle_ru)
        if await cdp.glide_and_click(
            '[data-testid="open-ai-generator-btn"]',
            dwell_after_click_sec=1.1,
        ):
            await cdp.glide_and_click(
                ".chat-quick-chip",
                text_contains="TikTok",
                dwell_after_click_sec=0.7,
            )
            await cdp.glide_and_click(
                '[data-testid="submit-ai-generate-btn"]',
                dwell_after_click_sec=1.2,
            )
            await _wait_chat_busy_finished(cdp, max_ticks=70)
            completed_steps.append(s4.step_id)
            await asyncio.sleep(2.2)

            # Step 5: Live refinement in same chat dialog
            s5 = DEFAULT_VISUAL_TOUR_STEPS[4]
            await cdp.set_banner(s5.title_ru, s5.subtitle_ru)
            if await cdp.fill_react_input(
                '[data-testid="scenario-chat-dialog"] textarea',
                "Измени на 15 рилсов и выключи лайки",
                char_delay_sec=0.032,
            ):
                await cdp.glide_and_click(
                    '[data-testid="submit-ai-generate-btn"]',
                    dwell_after_click_sec=1.2,
                )
                await _wait_chat_busy_finished(cdp, max_ticks=70)
                completed_steps.append(s5.step_id)
                await asyncio.sleep(2.0)

            # Step 6 (v3.0): PostgreSQL ActionPresetVault JSON preset
            s6 = DEFAULT_VISUAL_TOUR_STEPS[5]
            await cdp.set_banner(s6.title_ru, s6.subtitle_ru)
            if await cdp.glide_and_click(
                '[data-testid^="apply-pg-preset-btn-"]',
                dwell_after_click_sec=1.8,
                timeout_sec=5.0,
            ):
                completed_steps.append(s6.step_id)

            # Step 7 (v4.0): Live "🔍 Изучить интерфейс" on Google Pixel 10a
            if explore_target_url.strip():
                s7 = DEFAULT_VISUAL_TOUR_STEPS[6]
                await cdp.set_banner(
                    s7.title_ru,
                    (
                        f"Обходим {explore_target_url} на Google Pixel 10a "
                        "(раскрытие меню ☰ -> паспорт в PostgreSQL)..."
                    ),
                )
                if await cdp.fill_react_input(
                    '[data-testid="scenario-chat-dialog"] textarea',
                    explore_target_url.strip(),
                    char_delay_sec=0.032,
                ):
                    if await cdp.glide_and_click(
                        '[data-testid="chat-explore-interface-btn"]',
                        dwell_after_click_sec=1.2,
                    ):
                        await _wait_chat_busy_finished(cdp, max_ticks=150)
                        completed_steps.append(s7.step_id)
                        await asyncio.sleep(1.8)

                # Step 8 (v4.0): Compile ready-made LINEAR ordinary-block scenario
                s8 = DEFAULT_VISUAL_TOUR_STEPS[7]
                await cdp.set_banner(s8.title_ru, s8.subtitle_ru)
                linear_box = await cdp.wait_for_selector_box(
                    '[data-testid^="compile-linear-blocks-btn-"]',
                    timeout_sec=4.0,
                )
                if linear_box is None:
                    await cdp.glide_and_click(
                        '[aria-label="Закрыть чат-архитектор"]',
                        dwell_after_click_sec=0.5,
                    )
                    await cdp.glide_and_click(
                        '[data-testid="open-ai-generator-btn"]',
                        dwell_after_click_sec=1.0,
                    )
                if await cdp.glide_and_click(
                    '[data-testid^="compile-linear-blocks-btn-"]',
                    dwell_after_click_sec=2.6,
                    timeout_sec=6.0,
                ):
                    completed_steps.append(s8.step_id)

            # Ensure chat popover is closed before Canvas & phone runs
            if (
                await cdp.wait_for_selector_box(
                    '[aria-label="Закрыть чат-архитектор"]',
                    timeout_sec=1.0,
                )
                is not None
            ):
                await cdp.glide_and_click(
                    '[aria-label="Закрыть чат-архитектор"]',
                    dwell_after_click_sec=0.8,
                )

        # Step 9: Live run on Google Pixel 10a + second pass skip_if_active session reuse
        if run_live_phone_scenario:
            s9 = DEFAULT_VISUAL_TOUR_STEPS[8]
            await cdp.set_banner(s9.title_ru, s9.subtitle_ru)
            if await _select_scenario_option(cdp, "account_auth", "01_"):
                if await cdp.glide_and_click(
                    ".make-bottom-dock .make-run-btn",
                    dwell_after_click_sec=1.4,
                ):
                    res_run1 = await _wait_for_run_outcome(
                        cdp,
                        banner_prefix="📱 Прогон 1/2 (Вход с аккаунтом из PostgreSQL)",
                        banner_sub=(
                            "Слева на экране Pixel 10a — физические касания /dev/uinput по Gboard, "
                            "справа — активные узлы графа Make Studio."
                        ),
                        max_sec=115,
                    )
                    outcomes["account_auth_run1"] = res_run1
                    completed_steps.append(s9.step_id)

                    if res_run1 == "completed":
                        await asyncio.sleep(2.0)
                        await cdp.set_banner(
                            (
                                "Шаг 9 / 10 (Повтор) — Проверка сохранения "
                                "живой сессии (skip_if_active)"
                            ),
                            (
                                "Повторно запускаем тот же сценарий: САР видит активный вход "
                                "и проходит по короткой ветке без повторного ввода пароля."
                            ),
                        )
                        if await cdp.glide_and_click(
                            ".make-bottom-dock .make-run-btn",
                            dwell_after_click_sec=1.2,
                        ):
                            res_run2 = await _wait_for_run_outcome(
                                cdp,
                                banner_prefix=(
                                    "⚡ Прогон 2/2 (Переиспользование сессии skip_if_active)"
                                ),
                                banner_sub=(
                                    "Быстрый проход по активной авторизованной сессии "
                                    "без повторного логина."
                                ),
                                max_sec=75,
                                expect_fresh_start=True,
                            )
                            outcomes["account_auth_skip_if_active"] = res_run2
                            await asyncio.sleep(2.0)

        # Step 10: P2 HITL operator handoff (stops at paused_operator, NEVER touches CAPTCHA)
        if prepare_p2_captcha_handoff:
            s10 = DEFAULT_VISUAL_TOUR_STEPS[9]
            await cdp.set_banner(s10.title_ru, s10.subtitle_ru)
            if await _select_scenario_option(cdp, "captcha_hitl", "02_"):
                if await cdp.glide_and_click(
                    ".make-bottom-dock .make-run-btn",
                    dwell_after_click_sec=1.4,
                ):
                    res_p2 = await _wait_for_run_outcome(
                        cdp,
                        banner_prefix="🛡️ Приёмка P2 (Поиск в Google -> Форма HITL)",
                        banner_sub=(
                            "Pixel 10a выполняет поиск в Google и открывает демо-форму до штатной "
                            "паузы оператора paused_operator."
                        ),
                        max_sec=140,
                        stop_on_operator_pause=True,
                        expect_fresh_start=True,
                    )
                    outcomes["p2_handoff_state"] = res_p2
                    completed_steps.append(s10.step_id)

            await cdp.eval_js("window.__pfTourHighlightRect(0, 0, 0, 0, false);")
            await cdp.set_banner(
                "🖐️ Приёмка P2 (HITL): Смартфон на паузе оператора — ход за вами!",
                "1) Кликните мышкой чекбокс на живом экране Pixel 10a слева "
                "(НЕ нажимая Submit). "
                "2) Нажмите зелёную кнопку «▶ Продолжить» внизу — САР сама дожмёт Submit "
                "и проверит Verification Success!",
            )
        else:
            await cdp.eval_js("window.__pfTourHighlightRect(0, 0, 0, 0, false);")
            await cdp.set_banner(
                "✅ Авто-демонстрация PhoneFarm v4.0 завершена — управление передано вам!",
                (
                    "Окно остаётся открытым: изученная документация, линейные блоки "
                    "и аккаунты в PostgreSQL готовы к работе."
                ),
            )

    if not keep_browser_open:
        proc.terminate()

    return {
        "chrome_pid": proc.pid,
        "cdp_port": cdp_port,
        "completed_steps": completed_steps,
        "outcomes": outcomes,
        "kept_open": keep_browser_open,
    }
