"""TDD Phase 1 tests for Per-Block Scoped Parameters and Grok AI Scenario Generator (Track 06)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
from phonefarm.domain.scenario import AssertElementStep, HumanTypeStep
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)


def test_compile_multiple_search_blocks_keeps_isolated_query_per_block() -> None:
    """Two search blocks must NEVER collapse onto a single shared `query` variable."""
    registry = ServiceRegistry.load_default()

    # Case A: Two search blocks added with identical initial default text, then edited independently
    req_same_initial = BlockCompileRequest(
        id="two_searches_same_init",
        name="Два поиска подряд",
        blocks=[
            PipelineBlock(
                block_id="b1_search",
                kind="service_action",
                service_id="google_search",
                action_id="search",
                params={"query": "Привет PhoneFarm"},
            ),
            PipelineBlock(
                block_id="b2_search",
                kind="service_action",
                service_id="google_search",
                action_id="search",
                params={"query": "Привет PhoneFarm"},
            ),
        ],
    )
    compiled_same = compile_block_pipeline(req_same_initial, registry=registry)
    assert "b1_search__query" in compiled_same.scenario.variables
    assert "b2_search__query" in compiled_same.scenario.variables

    # Case B: Two search blocks with distinct queries -> isolated per-block vars
    req_distinct = BlockCompileRequest(
        id="two_searches_distinct",
        name="Два разных поиска в Google",
        blocks=[
            PipelineBlock(
                block_id="b1_btc",
                kind="service_action",
                service_id="google_search",
                action_id="search",
                params={"query": "Курс биткоина сегодня"},
            ),
            PipelineBlock(
                block_id="b2_weather",
                kind="service_action",
                service_id="google_search",
                action_id="search",
                params={"query": "Погода в Санкт-Петербурге"},
            ),
        ],
    )
    compiled = compile_block_pipeline(req_distinct, registry=registry)
    vars_map = compiled.scenario.variables
    assert vars_map["b1_btc__query"] == "Курс биткоина сегодня"
    assert vars_map["b2_weather__query"] == "Погода в Санкт-Петербурге"

    b1_type = next(
        s for s in compiled.scenario.steps if s.id == "b1_btc__type_query"
    )
    b2_type = next(
        s for s in compiled.scenario.steps if s.id == "b2_weather__type_query"
    )
    assert isinstance(b1_type, HumanTypeStep)
    assert isinstance(b2_type, HumanTypeStep)
    assert b1_type.text == "{{b1_btc__query}}"
    assert b2_type.text == "{{b2_weather__query}}"

    b1_verify = next(
        s for s in compiled.scenario.steps if s.id == "b1_btc__verify_results"
    )
    b2_verify = next(
        s for s in compiled.scenario.steps if s.id == "b2_weather__verify_results"
    )
    assert isinstance(b1_verify, AssertElementStep)
    assert isinstance(b2_verify, AssertElementStep)
    b1_any = b1_verify.selector.any_of or []
    b2_any = b2_verify.selector.any_of or []
    assert any(c.text_contains == "{{b1_btc__query}}" for c in b1_any)
    assert any(c.resource_id == "rso" for c in b1_any)
    assert any(c.text_contains == "{{b2_weather__query}}" for c in b2_any)


class _StubGeneratorAiClient:
    """Mock Grok-4.7 structured JSON client for AI scenario generation tests."""

    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        self.calls.append({"system": system_prompt, "user": user_prompt})
        parsed_user = json.loads(user_prompt)
        assert "available_services" in parsed_user
        return {
            "name": "AI Сборка: Два поиска + Заметка",
            "description": "Сгенерировано по промпту пользователя через Grok",
            "summary_ru": (
                "Собрал 2 независимых поиска в Google и сохранение заметки в Fossify Notes."
            ),
            "blocks": [
                {
                    "kind": "service_action",
                    "service_id": "google_search",
                    "action_id": "search",
                    "ai_enabled": True,
                    "params": {"query": "Курс BTC к доллару"},
                },
                {
                    "kind": "service_action",
                    "service_id": "google_search",
                    "action_id": "search",
                    "ai_enabled": True,
                    "params": {"query": "Погода в Москве"},
                },
                {
                    "kind": "service_action",
                    "service_id": "fossify_notes",
                    "action_id": "create_note",
                    "params": {"note_text": "Дайджест BTC и погоды собран"},
                },
                {
                    "kind": "service_action",
                    "service_id": "non_existent_hallucinated_service",
                    "action_id": "unknown",
                    "params": {},
                },
            ],
        }


async def test_api_presets_and_ai_scenario_generation_with_grok_and_fallback() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    settings = CoreSettings(
        ai_api_key="agk_test_mock_key_123456",
        ai_model="grok-4.7",
    )
    mod_ctrl = RuntimeModuleController.from_settings(settings)
    stub_ai = _StubGeneratorAiClient()

    app = create_app(
        scenarios_dir=repo_root / "scenarios",
        services_dir=repo_root / "services",
        settings=settings,
        module_controller=mod_ctrl,
        ai_generator_client=stub_ai,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. List built-in Make-style scenario presets
        presets_resp = await client.get("/api/blocks/presets")
        assert presets_resp.status_code == 200
        presets = presets_resp.json()
        assert len(presets) >= 4
        assert any(p["id"] == "preset_multi_search_and_note" for p in presets)

        # 2. Generate custom multi-block scenario via AI prompt (hallucinated block auto-filtered)
        gen_resp = await client.post(
            "/api/blocks/generate-ai",
            json={
                "prompt": "Найди курс BTC в Google, затем погоду в Москве и запиши заметку",
            },
        )
        assert gen_resp.status_code == 200, gen_resp.text
        data = gen_resp.json()
        assert data["used_ai"] is True
        assert data["ai_model"] == "grok-4.7"
        assert "2 независимых поиска" in data["summary_ru"]

        detail = data["detail"]
        assert len(detail["blocks"]) == 3
        assert detail["blocks"][0]["params"]["query"] == "Курс BTC к доллару"
        assert detail["blocks"][1]["params"]["query"] == "Погода в Москве"
        assert detail["blocks"][2]["params"]["note_text"] == "Дайджест BTC и погоды собран"
        assert len(detail["graph"]["nodes"]) >= 10

        # 3. Fallback preset generation when AI circuit breaker is open / AI disabled
        mod_ctrl.update_modules(ai_branching_enabled=False, ai_healing_enabled=False)
        mod_ctrl.record_ai_failure("quota_exhausted", "Simulated quota limit")
        fb_resp = await client.post(
            "/api/blocks/generate-ai",
            json={
                "preset_id": "preset_multi_search_and_note",
                "prompt": "",
            },
        )
        assert fb_resp.status_code == 200
        fb_data = fb_resp.json()
        assert fb_data["used_ai"] is False
        assert len(fb_data["detail"]["blocks"]) >= 2
