"""TDD tests for Track 07.D (Priority 2):
1. Token usage & rate-limit header extraction from `/v1/responses` and `/v1/chat/completions`.
2. Persistent `LlmTelemetryStore` (totals, today counters, per-model & per-operation stats,
   `429` quota exhaustion tracking, budget utilization %, disk reload, and reset).
3. REST API `/api/ai/status`, `/api/ai/usage`, `/api/ai/usage/probe` (both Grok `404` on
   `/codex/usage` + `200` on `/models` and Codex `200` remote quota), and `/api/ai/usage/reset`.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from phonefarm.ai.client import HttpAiGatewayClient
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.ai.telemetry import (
    LlmTelemetryStore,
    probe_gateway_quota,
)
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings


async def test_http_ai_gateway_client_extracts_responses_and_chat_token_usage() -> None:
    def _responses_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "x-ratelimit-limit-requests": "200",
                "x-ratelimit-remaining-requests": "193",
                "x-ratelimit-limit-tokens": "500000",
                "x-ratelimit-remaining-tokens": "480219",
            },
            json={
                "id": "resp_usage_01",
                "model": "grok-4.7",
                "output_text": '{"branch": "active_session", "confidence": 0.99}',
                "usage": {
                    "input_tokens": 19232,
                    "output_tokens": 549,
                    "total_tokens": 19781,
                    "input_tokens_details": {"cached_tokens": 1792},
                    "output_tokens_details": {"reasoning_tokens": 544},
                },
            },
        )

    resp_client = HttpAiGatewayClient(
        base_url="https://apiai.cods.live/v1",
        api_key="agk_test_usage",
        model="grok-4.7",
        protocol="responses",
        transport=httpx.MockTransport(_responses_handler),
    )
    out1 = await resp_client.complete_json(system_prompt="sys", user_prompt="usr")
    assert out1["branch"] == "active_session"
    assert resp_client.last_call_usage is not None
    assert resp_client.last_call_usage.input_tokens == 19232
    assert resp_client.last_call_usage.output_tokens == 549
    assert resp_client.last_call_usage.total_tokens == 19781
    assert resp_client.last_call_usage.cached_tokens == 1792
    assert resp_client.last_call_usage.reasoning_tokens == 544
    assert resp_client.last_rate_limits is not None
    assert resp_client.last_rate_limits.remaining_requests == 193
    assert resp_client.last_rate_limits.limit_requests == 200
    assert resp_client.last_rate_limits.remaining_tokens == 480219

    def _chat_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {
                    "prompt_tokens": 420,
                    "completion_tokens": 80,
                    "total_tokens": 500,
                    "prompt_tokens_details": {"cached_tokens": 100},
                    "completion_tokens_details": {"reasoning_tokens": 30},
                },
            },
        )

    chat_client = HttpAiGatewayClient(
        base_url="https://apiai.cods.live/v1",
        api_key="agk_test_usage",
        model="grok-4.7",
        protocol="chat_completions",
        transport=httpx.MockTransport(_chat_handler),
    )
    out2 = await chat_client.complete_json(system_prompt="sys", user_prompt="usr")
    assert out2 == {"ok": True}
    assert chat_client.last_call_usage is not None
    assert chat_client.last_call_usage.input_tokens == 420
    assert chat_client.last_call_usage.output_tokens == 80
    assert chat_client.last_call_usage.total_tokens == 500
    assert chat_client.last_call_usage.cached_tokens == 100
    assert chat_client.last_call_usage.reasoning_tokens == 30


def test_llm_telemetry_store_persists_across_restarts_and_tracks_budgets(
    tmp_path: Path,
) -> None:
    telemetry_file = tmp_path / "llm_usage_telemetry.json"
    store = LlmTelemetryStore(
        storage_path=telemetry_file,
        daily_call_budget=10,
        daily_token_budget=10000,
    )
    ctrl = RuntimeModuleController(
        ai_configured=True,
        ai_model="grok-4.7",
        telemetry_store=store,
    )

    ctrl.record_ai_success(
        340,
        operation="ai_branch",
        model="grok-4.7",
        input_tokens=1500,
        output_tokens=120,
        total_tokens=1620,
        cached_tokens=400,
        reasoning_tokens=90,
    )
    ctrl.record_ai_success(
        610,
        operation="ai_healing",
        model="grok-4.7",
        input_tokens=2400,
        output_tokens=260,
        total_tokens=2660,
        cached_tokens=0,
        reasoning_tokens=180,
    )
    ctrl.record_ai_failure(
        "quota_exhausted",
        "HTTP 429: rate limit exceeded",
        operation="ai_verification",
        model="grok-4.7",
    )

    assert telemetry_file.is_file()

    # Reload from disk to confirm persistence across stand restarts
    reloaded_store = LlmTelemetryStore(
        storage_path=telemetry_file,
        daily_call_budget=10,
        daily_token_budget=10000,
    )
    snap = reloaded_store.snapshot()
    assert snap.total_calls == 3
    assert snap.success_calls == 2
    assert snap.failed_calls == 1
    assert snap.quota_exhausted_calls == 1
    assert snap.today_calls == 3
    assert snap.total_tokens == 4280
    assert snap.today_total_tokens == 4280
    assert snap.input_tokens == 3900
    assert snap.output_tokens == 380
    assert snap.cached_tokens == 400
    assert snap.reasoning_tokens == 270
    assert snap.by_operation["ai_branch"].calls == 1
    assert snap.by_operation["ai_branch"].total_tokens == 1620
    assert snap.by_operation["ai_healing"].calls == 1
    assert snap.by_operation["ai_verification"].quota_exhausted_calls == 1
    assert snap.by_model["grok-4.7"].total_tokens == 4280
    assert snap.daily_call_utilization_pct == pytest.approx(30.0)
    assert snap.daily_token_utilization_pct == pytest.approx(42.8)
    assert len(snap.recent_calls) == 3


async def test_gateway_quota_probe_and_api_usage_endpoints(tmp_path: Path) -> None:
    # 1. Probe against Grok-style connector (`/models` -> 200, `/codex/usage` -> 404)
    def _grok_probe_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "grok-4.7"},
                        {"id": "grok-4.7-build-fast"},
                    ]
                },
            )
        if req.url.path.endswith("/codex/usage") or req.url.path.endswith("/usage"):
            return httpx.Response(
                404,
                json={
                    "error": {
                        "message": "This route is not exposed by the assigned connector",
                        "code": "not_found",
                    }
                },
            )
        return httpx.Response(404, json={"error": {"message": "not found"}})

    grok_settings = CoreSettings(
        ai_base_url="https://apiai.cods.live/v1",
        ai_api_key="agk_test_probe_key",
        ai_model="grok-4.7",
    )
    probe_grok = await probe_gateway_quota(
        grok_settings,
        transport=httpx.MockTransport(_grok_probe_handler),
    )
    assert probe_grok.reachable is True
    assert probe_grok.key_valid is True
    assert probe_grok.supports_remote_quota is False
    assert "grok-4.7" in probe_grok.available_models
    assert "429" in probe_grok.message_ru or "коннектор" in probe_grok.message_ru.lower()

    # 2. Probe against Codex-style connector (`/models` -> 200, `/codex/usage` -> 200)
    def _codex_probe_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gpt-6-luna"}]})
        if req.url.path.endswith("/codex/usage"):
            return httpx.Response(
                200,
                json={"remaining_requests": 485, "limit_requests": 500, "plan": "codex-pro"},
            )
        return httpx.Response(404)

    codex_settings = CoreSettings(
        ai_base_url="https://apiai.cods.live/v1",
        ai_api_key="agk_test_codex_key",
        ai_model="gpt-6-luna",
    )
    probe_codex = await probe_gateway_quota(
        codex_settings,
        transport=httpx.MockTransport(_codex_probe_handler),
    )
    assert probe_codex.reachable is True
    assert probe_codex.key_valid is True
    assert probe_codex.supports_remote_quota is True
    assert probe_codex.remote_quota is not None
    assert probe_codex.remote_quota["remaining_requests"] == 485

    # 3. Verify FastAPI `/api/ai/status`, `/api/ai/usage`, `/probe`, `/reset`
    telemetry_store = LlmTelemetryStore(
        storage_path=tmp_path / "api_llm_telemetry.json",
        daily_call_budget=50,
        daily_token_budget=250000,
    )
    mod_ctrl = RuntimeModuleController.from_settings(
        grok_settings,
        telemetry_store=telemetry_store,
    )
    app = create_app(
        settings=grok_settings,
        module_controller=mod_ctrl,
        quota_probe_transport=httpx.MockTransport(_grok_probe_handler),
    )

    # Simulate an AI Coach call via real HttpAiGatewayClient mock to ensure tokens flow end-to-end
    def _coach_llm_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "output_text": json.dumps(
                    {
                        "summary_ru": "Сценарий оптимален.",
                        "tips": ["Используйте reuse_session для сохранения входа."],
                    },
                    ensure_ascii=False,
                ),
                "usage": {
                    "input_tokens": 800,
                    "output_tokens": 95,
                    "total_tokens": 895,
                    "input_tokens_details": {"cached_tokens": 200},
                    "output_tokens_details": {"reasoning_tokens": 40},
                },
            },
        )

    app.state.coach_supervisor._client = HttpAiGatewayClient(
        base_url="https://apiai.cods.live/v1",
        api_key="agk_test_probe_key",
        model="grok-4.7",
        protocol="responses",
        transport=httpx.MockTransport(_coach_llm_handler),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        coach_resp = await client.post(
            "/api/ai/coach",
            json={
                "raw_scenario_text": (
                    'schema_version: "1.5"\n'
                    'id: "coach_test"\n'
                    'name: "Тест коуча"\n'
                    "steps:\n"
                    '  - id: "s1"\n'
                    '    action: "press_key"\n'
                    '    key: "home"\n'
                )
            },
        )
        assert coach_resp.status_code == 200
        assert coach_resp.json()["used_ai"] is True

        status_resp = await client.get("/api/ai/status")
        assert status_resp.status_code == 200
        status_json = status_resp.json()
        assert status_json["llm_usage"]["total_calls"] == 1
        assert status_json["llm_usage"]["total_tokens"] == 895
        assert status_json["llm_usage"]["by_operation"]["ai_coach"]["total_tokens"] == 895

        probe_resp = await client.post("/api/ai/usage/probe")
        assert probe_resp.status_code == 200
        assert probe_resp.json()["key_valid"] is True
        assert "grok-4.7" in probe_resp.json()["available_models"]

        usage_resp = await client.get("/api/ai/usage")
        assert usage_resp.status_code == 200
        usage_json = usage_resp.json()
        assert usage_json["total_tokens"] == 895
        assert usage_json["last_quota_probe"]["key_valid"] is True

        reset_resp = await client.post("/api/ai/usage/reset")
        assert reset_resp.status_code == 200
        assert reset_resp.json()["total_calls"] == 0
        assert reset_resp.json()["total_tokens"] == 0
