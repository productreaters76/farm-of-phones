"""Track 16 TDD Suite: Conversational Scenario Architect (`ChatScenarioArchitect`) with
PostgreSQL Dialogue Persistence, Multi-Turn `create -> refine -> recreate`, and On-the-Fly
Hot Run Replacement (`auto_start_run=True`).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.ai.scenario_chat import ScenarioChatStore
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.entity_vault import EntityVaultDB
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    ScreenHierarchyPayload,
    ScreenInfo,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
)

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)

PgChatFixture = tuple[str, str, EntityVaultDB, LlmExperienceStore, ScenarioChatStore]


class _MockAiChatClient:
    """Deterministic structured AI client verifying Knowledge Base prompts & returning blocks."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        image_jpeg_bytes: bytes | None = None,
    ) -> dict[str, Any]:
        self.calls.append((system_prompt, user_prompt))
        if "25" in user_prompt and "выключи" in user_prompt.lower():
            return {
                "name": "TikTok: 25 рилсов (без лайков)",
                "description": (
                    "Обновленный в чате поток TikTok на 25 рилсов с выключенными лайками."
                ),
                "summary_ru": "Готово! Уменьшил поток до 25 рилсов и выключил лайки.",
                "changes_ru": [
                    "Количество рилсов изменено: 100 -> 25",
                    "Переключатель лайков переведен в ВЫКЛ (off)",
                ],
                "blocks": [
                    {
                        "kind": "service_action",
                        "service_id": "universal_interaction",
                        "action_id": "watch_stream_loop",
                        "ai_enabled": True,
                        "params": {
                            "platform_or_url": "tiktok",
                            "repeat_count": "25",
                            "like_each": "off",
                            "watch_pause_ms": "0",
                        },
                    }
                ],
            }
        return {
            "name": "TikTok: 100 рилсов + Лайк каждого",
            "description": "Просмотр 100 рилсов в TikTok с лайком каждого.",
            "summary_ru": "Собрал сценарий просмотра 100 рилсов в TikTok с лайком каждого.",
            "changes_ru": ["Добавлен поток TikTok: 100 рилсов, лайк каждого = ВКЛ"],
            "blocks": [
                {
                    "kind": "service_action",
                    "service_id": "universal_interaction",
                    "action_id": "watch_stream_loop",
                    "ai_enabled": True,
                    "params": {
                        "platform_or_url": "tiktok",
                        "repeat_count": "100",
                        "like_each": "on",
                        "watch_pause_ms": "0",
                    },
                }
            ],
        }


class _QuickFlyDriver(DeviceDriver):
    def __init__(self, device_id: str = "67031JEA321773") -> None:
        super().__init__(
            device_id=device_id,
            driver_kind="physical",
            hello=DeviceHelloPayload(
                model="Pixel 10a",
                android_version="17",
                screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
                capabilities=["uinput_native", "ui_tree", "pfvf_stream"],
                current_package="com.android.chrome",
            ),
        )
        self.swipes = 0

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        return ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="Main",
            nodes=[
                UiNode(
                    node_id="like_btn",
                    class_name="android.widget.ImageView",
                    resource_id="tiktok_like_icon",
                    content_desc="Like",
                    clickable=True,
                    bounds=UiBounds(left=900, top=1200, right=1020, bottom=1320),
                )
            ],
        )

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        if len(touch_path.points) >= 2:
            dy = abs(touch_path.points[-1].y - touch_path.points[0].y)
            if dy > 120:
                self.swipes += 1
        return AckResponsePayload(correlation_id="ok", status="ok", duration_ms=3)

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="type", status="ok", duration_ms=3)

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        return AckResponsePayload(correlation_id="launch", status="ok", duration_ms=3)

    async def reset_state(self) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="reset", status="ok", duration_ms=3)

    async def close(self) -> None:
        return None


@pytest.fixture
def pg_chat_env() -> Iterator[PgChatFixture]:
    schema_name = f"test_t16_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    vault = EntityVaultDB(dsn=DEFAULT_TEST_PG_DSN, schema=schema_name)
    exp = LlmExperienceStore(dsn=DEFAULT_TEST_PG_DSN, schema=schema_name)
    chat_store = ScenarioChatStore(dsn=DEFAULT_TEST_PG_DSN, schema=schema_name)
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name, vault, exp, chat_store
    finally:
        chat_store.close()
        vault.close()
        exp.close()
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def test_multi_turn_scenario_chat_persists_in_postgres_and_supports_recreate_on_the_fly(
    pg_chat_env: PgChatFixture,
) -> None:
    dsn, _schema, vault, exp, chat_store = pg_chat_env
    assert chat_store.backend_kind == "postgresql"

    mock_ai = _MockAiChatClient()
    reg = DeviceRegistry()
    driver = _QuickFlyDriver()
    reg.register(driver)

    settings = CoreSettings(
        database_url=dsn,
        ai_api_key="agk_test_mock_key_1234567890",
        ai_model="grok-4.7",
    )
    app = create_app(
        settings=settings,
        entity_vault=vault,
        experience_store=exp,
        ai_generator_client=mock_ai,
        registry=reg,
        scenario_chat_store=chat_store,
    )

    with TestClient(app) as client:
        # Turn 1 (`create`): Create 100 TikTok reels + like each
        r1 = client.post(
            "/api/ai/scenario-chat",
            json={
                "prompt": "Зайди в TikTok, хочу посмотреть 100 рилсов и пролайкать каждый",
                "mode": "create",
                "device_id": "67031JEA321773",
            },
        )
        assert r1.status_code == 200
        b1 = r1.json()
        session_id = b1["session_id"]
        assert b1["used_ai"] is True
        assert b1["mode_used"] == "create"
        assert b1["detail"]["blocks"][0]["params"]["repeat_count"] == "100"
        assert b1["detail"]["blocks"][0]["params"]["like_each"] == "on"
        assert len(b1["messages"]) == 2

        # Verify Knowledge Base rules were injected into system_prompt
        sys_prompt_0, _ = mock_ai.calls[0]
        assert "universal_web_auth" in sys_prompt_0
        assert "universal_interaction" in sys_prompt_0
        assert "current" in sys_prompt_0

        # Turn 2 (`auto` -> `refine` in same session): Modify to 25 reels and turn likes OFF
        r2 = client.post(
            "/api/ai/scenario-chat",
            json={
                "session_id": session_id,
                "prompt": "Измени на 25 рилсов и выключи лайки",
                "mode": "auto",
                "current_blocks": b1["detail"]["blocks"],
                "device_id": "67031JEA321773",
            },
        )
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["session_id"] == session_id
        assert b2["mode_used"] == "refine"
        assert b2["detail"]["blocks"][0]["params"]["repeat_count"] == "25"
        assert b2["detail"]["blocks"][0]["params"]["like_each"] == "off"
        assert len(b2["messages"]) == 4

        # Verify session & all 4 messages persisted in PostgreSQL
        sessions_resp = client.get("/api/ai/scenario-chat")
        assert sessions_resp.status_code == 200
        assert any(s["session_id"] == session_id for s in sessions_resp.json())

        hist_resp = client.get(f"/api/ai/scenario-chat/{session_id}")
        assert hist_resp.status_code == 200
        assert len(hist_resp.json()["messages"]) == 4

        # Turn 3 (`recreate` + `auto_start_run=True`): Recreate & immediately launch on device!
        r3 = client.post(
            "/api/ai/scenario-chat",
            json={
                "session_id": session_id,
                "prompt": "Пересоздай: посмотри 3 рилса в TikTok",
                "mode": "recreate",
                "device_id": "67031JEA321773",
                "auto_start_run": True,
                "delay_scale": 0.0,
            },
        )
        assert r3.status_code == 200
        b3 = r3.json()
        assert b3["mode_used"] == "recreate"
        assert b3["started_run"] is not None
        assert b3["started_run"]["device_id"] == "67031JEA321773"

        # Delete chat session cleanly
        del_resp = client.delete(f"/api/ai/scenario-chat/{session_id}")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True


def test_knowledge_base_fallback_handles_owner_benchmark_scenarios_and_presets(
    pg_chat_env: PgChatFixture,
) -> None:
    dsn, _schema, vault, exp, chat_store = pg_chat_env
    settings = CoreSettings(database_url=dsn, ai_api_key="")
    app = create_app(
        settings=settings,
        entity_vault=vault,
        experience_store=exp,
        scenario_chat_store=chat_store,
    )

    with TestClient(app) as client:
        # Benchmark A: Register on site + read latest article + leave comment
        ra = client.post(
            "/api/ai/scenario-chat",
            json={
                "prompt": (
                    "Хочу зарегистрироваться на сайте https://blog.example.org "
                    "и прочитать статью последнюю и оставить комментарий: Отличный пост!"
                ),
            },
        )
        assert ra.status_code == 200
        blks_a = ra.json()["detail"]["blocks"]
        assert [b["action_id"] for b in blks_a] == [
            "universal_register",
            "read_latest_article",
            "post_comment",
        ]
        assert blks_a[1]["params"]["platform_or_url"] == "current"
        assert blks_a[2]["params"]["platform_or_url"] == "current"

        # Benchmark B: Enter site + fill profile + explore pages
        rb = client.post(
            "/api/ai/scenario-chat",
            json={
                "prompt": (
                    "Я хочу зайти на сайт https://portal.example.org и заполнить свой профиль, "
                    "а затем пройтись по страницам и посмотреть что есть на сайте"
                ),
            },
        )
        assert rb.status_code == 200
        blks_b = rb.json()["detail"]["blocks"]
        assert [b["action_id"] for b in blks_b] == [
            "universal_auth_auto",
            "fill_profile",
            "explore_site_pages",
        ]

        # Preset insertion via chat
        rp = client.post(
            "/api/ai/scenario-chat",
            json={
                "prompt": "",
                "preset_id": "preset_adaptive_multi_service_login",
            },
        )
        assert rp.status_code == 200
        assert len(rp.json()["detail"]["blocks"]) >= 2
