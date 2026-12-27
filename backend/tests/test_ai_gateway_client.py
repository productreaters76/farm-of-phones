"""TDD Phase 1 tests for CoreSettings AI env, RuntimeModuleController, and HttpAiGatewayClient."""

from __future__ import annotations

import base64
import json
import struct
from typing import Any

import httpx
import pytest
from phonefarm.ai.client import (
    AiGatewayError,
    HttpAiGatewayClient,
    extract_pfvf_raster_image,
)
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.config import CoreSettings


def _make_pfvf_frame(codec: int, payload: bytes, width: int = 1080, height: int = 2400) -> bytes:
    header = struct.pack(">4sBHHQ", b"PFVF", codec, width, height, 1797790000000)
    return header + payload


def test_core_settings_loads_ai_and_module_flags_and_masks_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHONEFARM_AI_BASE_URL", "https://apiai.cods.live/v1")
    monkeypatch.setenv("PHONEFARM_AI_API_KEY", "agk_01000000deadbeef0000000000000000_secret")
    monkeypatch.setenv("PHONEFARM_AI_MODEL", "gpt-6-luna")
    monkeypatch.setenv("PHONEFARM_AI_PROTOCOL", "responses")
    monkeypatch.setenv("PHONEFARM_AI_EFFORT", "low")
    monkeypatch.setenv("PHONEFARM_MODULE_GRAPH_FSM", "true")
    monkeypatch.setenv("PHONEFARM_MODULE_AI_BRANCHING", "false")
    monkeypatch.setenv("PHONEFARM_MODULE_AI_HEALING", "true")
    monkeypatch.setenv("PHONEFARM_MODULE_AI_VISION", "true")
    monkeypatch.setenv("PHONEFARM_AI_AUTO_FALLBACK_SEQUENTIAL", "true")

    settings = CoreSettings.from_env()
    assert settings.ai_base_url == "https://apiai.cods.live/v1"
    assert settings.ai_model == "gpt-6-luna"
    assert settings.ai_protocol == "responses"
    assert settings.ai_effort == "low"
    assert settings.module_graph_fsm is True
    assert settings.module_ai_branching is False
    assert settings.module_ai_healing is True
    assert settings.module_ai_vision is True
    assert settings.ai_auto_fallback_sequential is True

    masked = settings.masked_ai_key()
    assert masked.startswith("agk_01")
    assert "secret" in masked
    assert "deadbeef00000000" not in masked


def test_runtime_module_controller_presets_and_quota_circuit_breaker() -> None:
    settings = CoreSettings(
        ai_api_key="agk_test_key_1234567890",
        ai_model="grok-4.7",
        module_graph_fsm=True,
        module_ai_branching=True,
        module_ai_healing=True,
        module_ai_vision=False,
        ai_auto_fallback_sequential=True,
    )
    ctrl = RuntimeModuleController.from_settings(settings)
    assert ctrl.effective_ai_branching is True
    assert ctrl.effective_ai_healing is True

    # Simulate Grok quota exhaustion (HTTP 429) -> Circuit Breaker opens immediately!
    ctrl.record_ai_failure("quota_exhausted", "HTTP 429: rate limit / quota exceeded")
    snap = ctrl.snapshot()
    assert snap.circuit_open is True
    assert snap.auto_fallback_count == 1
    assert ctrl.effective_ai_branching is False
    assert ctrl.effective_ai_healing is False
    assert "429" in (snap.degraded_reason or "")

    # Switch to pure sequential scenario preset -> disables graph FSM and AI cleanly
    ctrl.apply_preset("sequential_only")
    seq_snap = ctrl.snapshot()
    assert seq_snap.graph_fsm_enabled is False
    assert seq_snap.ai_branching_enabled is False
    assert seq_snap.ai_healing_enabled is False
    assert "последовательный" in seq_snap.effective_mode_label_ru.lower()

    # Re-enable full hybrid preset -> resets circuit breaker
    ctrl.apply_preset("hybrid_full")
    hyb_snap = ctrl.snapshot()
    assert hyb_snap.graph_fsm_enabled is True
    assert hyb_snap.ai_branching_enabled is True
    assert hyb_snap.ai_healing_enabled is True
    assert hyb_snap.circuit_open is False
    assert ctrl.effective_ai_branching is True


async def test_http_ai_gateway_client_responses_protocol_with_effort() -> None:
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "resp_01",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": '```json\n{"branch": "logged_in", "confidence": 0.96}\n```',
                            }
                        ],
                    }
                ],
            },
        )

    transport = httpx.MockTransport(_handler)
    client = HttpAiGatewayClient(
        base_url="https://apiai.cods.live/v1",
        api_key="agk_unit_test",
        model="gpt-6-luna",
        protocol="responses",
        effort="low",
        transport=transport,
    )

    result = await client.complete_json(
        system_prompt="Return strict JSON.",
        user_prompt="Choose branch.",
    )
    assert result["branch"] == "logged_in"
    assert result["confidence"] == pytest.approx(0.96)
    assert captured["url"] == "https://apiai.cods.live/v1/responses"
    assert captured["auth"] == "Bearer agk_unit_test"
    assert captured["body"]["model"] == "gpt-6-luna"
    assert captured["body"]["reasoning"] == {"effort": "low"}
    assert "temperature" not in captured["body"]


async def test_http_ai_gateway_client_grok_responses_vision_and_no_temperature_in_chat() -> None:
    fake_png = b"\x89PNG\r\n\x1a\nFAKE_PNG"
    pfvf_png = _make_pfvf_frame(0x03, fake_png)

    captured_resp: dict[str, Any] = {}

    def _resp_vision_handler(request: httpx.Request) -> httpx.Response:
        captured_resp["url"] = str(request.url)
        captured_resp["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "resp_vis_01",
                "output_text": '{"branch": "active_session", "reason": "Видна кнопка Logout"}',
            },
        )

    grok_resp_client = HttpAiGatewayClient(
        base_url="https://apiai.cods.live/v1",
        api_key="agk_grok_key",
        model="grok-4.7",
        protocol="responses",
        effort="low",
        transport=httpx.MockTransport(_resp_vision_handler),
    )
    res = await grok_resp_client.complete_json(
        system_prompt="Router",
        user_prompt="Check frame",
        pfvf_frame=pfvf_png,
    )
    assert res["branch"] == "active_session"
    assert captured_resp["url"] == "https://apiai.cods.live/v1/responses"
    assert "temperature" not in captured_resp["body"]
    assert captured_resp["body"]["reasoning"] == {"effort": "low"}
    content_items = captured_resp["body"]["input"][0]["content"]
    assert content_items[1]["type"] == "input_image"
    assert content_items[1]["image_url"].startswith("data:image/png;base64,")


async def test_http_ai_gateway_client_chat_completions_multimodal_pfvf_and_quota_errors() -> None:
    fake_jpeg = b"\xff\xd8\xff\xe0FAKE_JPEG_DATA\xff\xd9"
    pfvf_jpeg = _make_pfvf_frame(0x01, fake_jpeg)
    pfvf_svg = _make_pfvf_frame(0x04, b"<svg></svg>")

    extracted = extract_pfvf_raster_image(pfvf_jpeg)
    assert extracted is not None
    assert extracted == (fake_jpeg, "image/jpeg")
    assert extract_pfvf_raster_image(pfvf_svg) is None

    captured_chat: dict[str, Any] = {}

    def _chat_ok_handler(request: httpx.Request) -> httpx.Response:
        captured_chat["url"] = str(request.url)
        captured_chat["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"action": "swipe_and_retry", "swipe_direction": "up"}'
                        }
                    }
                ]
            },
        )

    chat_client = HttpAiGatewayClient(
        base_url="https://apiai.cods.live/v1",
        api_key="agk_grok_key",
        model="grok-4.7",
        protocol="chat_completions",
        effort="low",
        transport=httpx.MockTransport(_chat_ok_handler),
    )
    parsed = await chat_client.complete_json(
        system_prompt="Advisor prompt",
        user_prompt="Inspect screen",
        pfvf_frame=pfvf_jpeg,
    )
    assert parsed["action"] == "swipe_and_retry"
    assert captured_chat["url"] == "https://apiai.cods.live/v1/chat/completions"
    assert "temperature" not in captured_chat["body"]
    assert captured_chat["body"]["reasoning_effort"] == "low"
    user_content = captured_chat["body"]["messages"][1]["content"]
    assert isinstance(user_content, list)
    expected_b64 = base64.b64encode(fake_jpeg).decode("ascii")
    assert user_content[1]["image_url"]["url"] == f"data:image/jpeg;base64,{expected_b64}"

    # Verify auto-retry stripping unsupported optional parameter on HTTP 400
    attempts: list[dict[str, Any]] = []

    def _unsupported_param_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        attempts.append(body)
        if "reasoning_effort" in body:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "message": "reasoning_effort has no verified mapping.",
                        "code": "unsupported_parameter",
                        "type": "invalid_request_error",
                        "param": "reasoning_effort",
                    }
                },
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"ok": true}'}}]},
        )

    retry_client = HttpAiGatewayClient(
        base_url="https://apiai.cods.live/v1",
        api_key="agk_grok_key",
        model="custom-model",
        protocol="chat_completions",
        effort="low",
        transport=httpx.MockTransport(_unsupported_param_handler),
    )
    retried = await retry_client.complete_json(system_prompt="sys", user_prompt="usr")
    assert retried == {"ok": True}
    assert len(attempts) == 2
    assert "reasoning_effort" not in attempts[1]

    # Verify HTTP 429 quota exhaustion classification
    def _quota_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={"error": {"message": "Quota exceeded for grok-4.7", "code": "rate_limit"}},
        )

    quota_client = HttpAiGatewayClient(
        base_url="https://apiai.cods.live/v1",
        api_key="agk_grok_key",
        model="grok-4.7",
        protocol="responses",
        transport=httpx.MockTransport(_quota_handler),
    )
    with pytest.raises(AiGatewayError) as exc_info:
        await quota_client.complete_json(system_prompt="sys", user_prompt="usr")
    assert exc_info.value.error_kind == "quota_exhausted"
    assert exc_info.value.status_code == 429
