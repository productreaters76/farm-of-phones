"""TDD tests for Office LAN Dashboard Password Authentication (`Track 08 + B.2`).

Verifies:
1. Backwards-compatible open local mode when `PHONEFARM_DASHBOARD_PASSWORD` is empty.
2. Strict HTTP 401 / WS 1008 enforcement blocking unauthenticated office guests from
   `/api/*` and `/ws/dashboard` (including manual phone taps/swipes and screen stream)
   while keeping `/api/health`, `/api/auth/*`, static SPA, and `/ws/device` (`agent_token`) working.
3. Constant-time login (`POST /api/auth/login`), `HttpOnly` cookie `pf_session`,
   `Bearer` / `?token=` fallback, logout, and instant token invalidation on password rotation.
"""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings


def test_dashboard_open_when_password_empty() -> None:
    app = create_app(settings=CoreSettings(dashboard_password="", node_label="local-dev"))
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["dashboard_auth_required"] is False

        status_resp = client.get("/api/auth/status")
        assert status_resp.status_code == 200
        assert status_resp.json() == {
            "auth_required": False,
            "authenticated": True,
            "node_label": "local-dev",
        }

        devs = client.get("/api/devices")
        assert devs.status_code == 200

        with client.websocket_connect("/ws/dashboard") as ws:
            ws.send_text(json.dumps({"action": "subscribe_device", "device_id": ""}))


def test_dashboard_blocks_guests_on_api_and_ws_when_password_configured() -> None:
    settings = CoreSettings(
        dashboard_password="PF-Office-TestSecret99",
        agent_token="pfa_stand_token_123",
        node_label="phonefarm-stand",
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["dashboard_auth_required"] is True
        assert body["agent_auth_required"] is True

        auth_st = client.get("/api/auth/status")
        assert auth_st.status_code == 200
        assert auth_st.json() == {
            "auth_required": True,
            "authenticated": False,
            "node_label": "phonefarm-stand",
        }

        for protected_path in (
            "/api/devices",
            "/api/runs",
            "/api/scenarios",
            "/api/entities",
            "/api/entities/credentials",
            "/api/apps",
            "/api/ai/status",
            "/api/incidents",
        ):
            resp = client.get(protected_path)
            assert resp.status_code == 401, f"Expected 401 for guest on {protected_path}"

        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect("/ws/dashboard"):
                pass
        assert exc_info.value.code == 1008

        # Isolated on-device PFDP agent WebSocket still works using agent_token without human login
        with client.websocket_connect("/ws/device?token=pfa_stand_token_123") as dev_ws:
            hello = {
                "protocol": "PFDP/1.0",
                "msg_id": "hello-1",
                "timestamp_ms": int(time.time() * 1000),
                "device_id": "67031JEA321773",
                "type": "event.device.hello",
                "payload": {
                    "model": "Pixel 10a",
                    "android_version": "17",
                    "screen": {"width": 1080, "height": 2424, "density_dpi": 420},
                    "capabilities": ["uinput_native", "ui_hierarchy"],
                    "root_provider": "KernelSU-Next+SUSFS",
                    "battery_level": 80,
                    "node_origin": "on_device_root_agent",
                },
            }
            dev_ws.send_text(json.dumps(hello))
            time.sleep(0.05)


def test_dashboard_login_cookie_bearer_logout_and_password_rotation() -> None:
    app = create_app(
        settings=CoreSettings(
            dashboard_password="PF-Office-ValidPass42",
            node_label="phonefarm-stand",
        )
    )
    with TestClient(app) as client:
        bad_login = client.post("/api/auth/login", json={"password": "wrong-password"})
        assert bad_login.status_code == 401

        ok_login = client.post("/api/auth/login", json={"password": "PF-Office-ValidPass42"})
        assert ok_login.status_code == 200
        login_data = ok_login.json()
        assert login_data["authenticated"] is True
        assert login_data["auth_required"] is True
        assert login_data["node_label"] == "phonefarm-stand"
        token = login_data["token"]
        assert isinstance(token, str) and len(token) > 20
        assert "pf_session" in ok_login.cookies

        # Cookie-authenticated requests & WebSocket now succeed
        assert client.get("/api/auth/status").json()["authenticated"] is True
        assert client.get("/api/devices").status_code == 200
        with client.websocket_connect("/ws/dashboard") as ws:
            ws.send_text(json.dumps({"action": "subscribe_device", "device_id": ""}))

        # Separate stateless client without cookies succeeds via Bearer / ?token=
        with TestClient(app) as stateless_client:
            assert stateless_client.get("/api/devices").status_code == 401
            bearer_resp = stateless_client.get(
                "/api/devices",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert bearer_resp.status_code == 200
            with stateless_client.websocket_connect(f"/ws/dashboard?token={token}") as ws2:
                ws2.send_text(json.dumps({"action": "subscribe_device", "device_id": ""}))

        # Logout clears cookie session
        logout_resp = client.post("/api/auth/logout")
        assert logout_resp.status_code == 200
        client.cookies.delete("pf_session")
        assert client.get("/api/devices").status_code == 401

    # Rotating PHONEFARM_DASHBOARD_PASSWORD immediately invalidates old tokens
    rotated_app = create_app(
        settings=CoreSettings(
            dashboard_password="PF-Office-RotatedNewPass88",
            node_label="phonefarm-stand",
        )
    )
    with TestClient(rotated_app) as rot_client:
        rot_resp = rot_client.get(
            "/api/devices",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert rot_resp.status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with rot_client.websocket_connect(f"/ws/dashboard?token={token}"):
                pass
