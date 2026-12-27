"""Full-stack E2E test of all 3 live web scenarios over PFDP/1.0 + real Headless Chromium."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import uvicorn
from phonefarm.api.app import create_app
from phonefarm.domain.pfdp import PfvfCodec, decode_pfvf_frame
from phonefarm.domain.scenario import parse_scenario_text
from phonefarm.simulator.agent import SimulatorWsAgent
from phonefarm.simulator.mobile_browser import find_chromium_binary

SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "legacy_scenarios"
_HEAD = (
    '<!doctype html><html><head>'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
    "</head>"
)


def _has_chromium() -> bool:
    try:
        find_chromium_binary()
        return True
    except RuntimeError:
        return False


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        addr = s.getsockname()
        return int(addr[1])


class _LocalAuthWebServer:
    """Mini stateful mobile website emulating automationexercise.com & accounts.google.com forms."""

    def __init__(self) -> None:
        self.accounts: dict[str, tuple[str, str]] = {}  # email -> (password, display_name)
        self.logged_in_name: str | None = None
        self.pending_signup_name: str = ""
        self.pending_signup_email: str = ""
        self.pending_google_email: str = ""
        self.port = _free_port()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def _send_html(self, body: str) -> None:
                raw = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path.startswith("/logout"):
                    outer.logged_in_name = None
                    self.send_response(302)
                    self.send_header("Location", "/login")
                    self.end_headers()
                    return

                if self.path.startswith("/home") and outer.logged_in_name:
                    self._send_html(
                        f"""{_HEAD}<body style="font-family:sans-serif;padding:16px">
                        <a href="/logout">Logout</a>
                        <h3>Logged in as <b>{outer.logged_in_name}</b></h3>
                        </body></html>"""
                    )
                    return

                if self.path.startswith("/google"):
                    self._send_html(
                        f"""{_HEAD}<body style="font-family:sans-serif;padding:24px">
                        <h1 id="headingText">Вход</h1>
                        <form method="POST" action="/google-step2">
                          <input id="identifierId" name="identifier"
                                 placeholder="Телефон или электронный адрес"
                                 style="width:100%;height:44px;margin:20px 0" />
                          <div id="identifierNext" style="height:48px">
                            <button type="submit" style="height:44px;padding:0 24px">Далее</button>
                          </div>
                        </form>
                        </body></html>"""
                    )
                    return

                header_nav = (
                    f'<a href="/logout">Logout</a> <span>Logged in as {outer.logged_in_name}</span>'
                    if outer.logged_in_name
                    else "<span>Guest</span>"
                )
                self._send_html(
                    f"""{_HEAD}<body style="font-family:sans-serif;padding:16px">
                    <div>{header_nav}</div>
                    <div style="margin-top:240px">
                      <h2>Login to your account</h2>
                      <form method="POST" action="/do-login">
                        <input type="email" data-qa="login-email" name="email"
                               placeholder="Email Address"
                               style="width:100%;height:40px;margin:8px 0" />
                        <input type="password" data-qa="login-password" name="password"
                               placeholder="Password"
                               style="width:100%;height:40px;margin:8px 0" />
                        <button type="submit" data-qa="login-button"
                                style="height:38px;padding:0 20px">Login</button>
                      </form>
                    </div>
                    <div style="margin-top:200px;padding-bottom:320px">
                      <h2>New User Signup!</h2>
                      <form method="POST" action="/signup">
                        <input type="text" data-qa="signup-name" name="name"
                               placeholder="Name" style="width:100%;height:40px;margin:8px 0" />
                        <input type="email" data-qa="signup-email" name="email"
                               placeholder="Email Address"
                               style="width:100%;height:40px;margin:8px 0" />
                        <button type="submit" data-qa="signup-button"
                                style="height:38px;padding:0 20px">Signup</button>
                      </form>
                    </div>
                    </body></html>"""
                )

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw_form = self.rfile.read(length).decode("utf-8")
                form = {k: v[0] for k, v in urllib.parse.parse_qs(raw_form).items()}

                if self.path == "/signup":
                    outer.pending_signup_name = form.get("name", "User")
                    outer.pending_signup_email = form.get("email", "")
                    self._send_html(
                        f"""{_HEAD}<body style="font-family:sans-serif;padding:16px">
                        <div style="margin-top:320px">
                          <h2>Enter Account Information</h2>
                          <form method="POST" action="/create-account">
                            <label>
                              <input type="radio" id="id_gender1" name="title" value="Mr"/>Mr
                            </label>
                            <input type="password" data-qa="password" id="password" name="password"
                                   style="width:100%;height:40px;margin:24px 0" />
                            <div style="height:280px"></div>
                            <input type="text" data-qa="first_name" name="first_name"
                                   style="width:100%;height:40px;margin:18px 0" />
                            <input type="text" data-qa="last_name" name="last_name"
                                   style="width:100%;height:40px;margin:18px 0" />
                            <div style="height:280px"></div>
                            <input type="text" data-qa="address" name="address"
                                   style="width:100%;height:40px;margin:18px 0" />
                            <input type="text" data-qa="state" name="state"
                                   style="width:100%;height:40px;margin:18px 0" />
                            <input type="text" data-qa="city" name="city"
                                   style="width:100%;height:40px;margin:18px 0" />
                            <div style="height:240px"></div>
                            <input type="text" data-qa="zipcode" name="zipcode"
                                   style="width:100%;height:40px;margin:18px 0" />
                            <input type="text" data-qa="mobile_number" name="mobile_number"
                                   style="width:100%;height:40px;margin:18px 0" />
                            <button type="submit" data-qa="create-account"
                                    style="height:42px;padding:0 24px">Create Account</button>
                            <div style="height:360px"></div>
                          </form>
                        </div>
                        </body></html>"""
                    )
                    return

                if self.path == "/create-account":
                    pwd = form.get("password", "")
                    outer.accounts[outer.pending_signup_email] = (pwd, outer.pending_signup_name)
                    outer.logged_in_name = outer.pending_signup_name
                    self._send_html(
                        f"""{_HEAD}<body style="font-family:sans-serif;padding:24px">
                        <h2 data-qa="account-created">Account Created!</h2>
                        <a href="/home" data-qa="continue-button"
                           style="display:inline-block;padding:12px 24px;background:#06c">
                           Continue
                        </a>
                        </body></html>"""
                    )
                    return

                if self.path == "/do-login":
                    email = form.get("email", "")
                    pwd = form.get("password", "")
                    rec = outer.accounts.get(email)
                    if rec and rec[0] == pwd:
                        outer.logged_in_name = rec[1]
                        self.send_response(302)
                        self.send_header("Location", "/home")
                        self.end_headers()
                    else:
                        self._send_html(
                            f"{_HEAD}<body><p>Incorrect email or password</p></body></html>"
                        )
                    return

                if self.path == "/google-step2":
                    outer.pending_google_email = form.get("identifier", "")
                    self._send_html(
                        f"""{_HEAD}<body style="font-family:sans-serif;padding:24px">
                        <h1>Добро пожаловать</h1>
                        <form method="POST" action="/google-finish">
                          <input type="password" name="Passwd" placeholder="Введите пароль"
                                 style="width:100%;height:44px;margin:20px 0" />
                          <div id="passwordNext" style="height:48px">
                            <button type="submit" style="height:44px;padding:0 24px">Далее</button>
                          </div>
                        </form>
                        </body></html>"""
                    )
                    return

                if self.path == "/google-finish":
                    self._send_html(
                        f"""{_HEAD}<body style="font-family:sans-serif;padding:24px">
                        <h1>Аккаунт Google</h1>
                        <p>Добро пожаловать, {outer.pending_google_email}</p>
                        </body></html>"""
                    )
                    return

        self._httpd = HTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self) -> str:
        self._thread.start()
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def test_all_three_live_web_yaml_scenarios_parse_cleanly() -> None:
    for fname in (
        "live_web_automationexercise_signup.yaml",
        "live_web_account_login.yaml",
        "live_web_google_account_login.yaml",
    ):
        raw = (SCENARIOS_DIR / fname).read_text(encoding="utf-8")
        scen = parse_scenario_text(raw)
        assert scen.schema_version == "1.1"
        assert len(scen.steps) >= 7


@pytest.mark.skipif(not _has_chromium(), reason="Headless Chromium binary not installed")
async def test_e2e_real_chromium_executes_signup_login_and_google_flows() -> None:
    web = _LocalAuthWebServer()
    base_url = web.start()

    core_port = _free_port()
    app = create_app(scenarios_dir=SCENARIOS_DIR)
    config = uvicorn.Config(app, host="127.0.0.1", port=core_port, log_level="error")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())

    while not server.started:
        await asyncio.sleep(0.05)

    agent = SimulatorWsAgent(
        server_ws_url=f"ws://127.0.0.1:{core_port}/ws/device",
        device_id="virtual-pixel10-web",
        realtime_delays=False,
        delay_scale=0.0,
    )
    agent_task = asyncio.create_task(agent.run_forever(reconnect_delay_sec=0.2))

    try:
        for _ in range(50):
            if app.state.registry.get("virtual-pixel10-web") is not None:
                break
            await asyncio.sleep(0.05)
        driver = app.state.registry.get("virtual-pixel10-web")
        assert driver is not None

        # 1. Execute Scenario #1: Full Registration
        signup_scen, _ = app.state.catalog.get("live_web_automationexercise_signup")
        run1 = await app.state.run_manager.start_run(
            device_id="virtual-pixel10-web",
            scenario=signup_scen,
            variables={
                "signup_url": f"{base_url}/login",
                "account_name": "KArtem Live",
                "email": "kartem.e2e@example.com",
                "password": "Secret!Password99",
            },
            delay_scale=0.0,
        )
        res1 = await app.state.run_manager.wait_for_run(run1.run_id, timeout_sec=35.0)
        assert res1.status == "completed", res1.error_message
        assert "kartem.e2e@example.com" in web.accounts

        # Verify real 1080x2400 JPEG PFVF frame arrived at Core
        assert driver.latest_frame is not None
        pfvf = decode_pfvf_frame(driver.latest_frame)
        assert pfvf.codec == PfvfCodec.JPEG
        assert (pfvf.width, pfvf.height) == (1080, 2400)

        # 2. Execute Scenario #2: Logout + Login into the newly created account
        login_scen, _ = app.state.catalog.get("live_web_account_login")
        run2 = await app.state.run_manager.start_run(
            device_id="virtual-pixel10-web",
            scenario=login_scen,
            variables={
                "login_url": f"{base_url}/login",
                "email": "kartem.e2e@example.com",
                "password": "Secret!Password99",
                "expected_logged_in_text": "Logged in as KArtem Live",
            },
            delay_scale=0.0,
        )
        res2 = await app.state.run_manager.wait_for_run(run2.run_id, timeout_sec=25.0)
        assert res2.status == "completed", res2.error_message

        # 3. Execute Scenario #3: Google two-step login + operator 2FA pause/resume
        google_scen, _ = app.state.catalog.get("live_web_google_account_login")
        run3 = await app.state.run_manager.start_run(
            device_id="virtual-pixel10-web",
            scenario=google_scen,
            variables={
                "google_login_url": f"{base_url}/google",
                "google_email": "kartem.test@gmail.com",
                "google_password": "Google!Password1",
            },
            delay_scale=0.0,
        )
        for _ in range(80):
            cur = app.state.run_manager.get_run(run3.run_id)
            if cur is not None and cur.status in ("paused_operator", "failed", "completed"):
                break
            await asyncio.sleep(0.1)
        paused_state = app.state.run_manager.get_run(run3.run_id)
        assert paused_state is not None
        assert paused_state.status == "paused_operator"

        await app.state.run_manager.resume_run(run3.run_id)
        res3 = await app.state.run_manager.wait_for_run(run3.run_id, timeout_sec=20.0)
        assert res3.status == "completed", res3.error_message
    finally:
        agent.stop()
        agent_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await agent_task
        await agent.browser.close()
        server.should_exit = True
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await server_task
        web.stop()
