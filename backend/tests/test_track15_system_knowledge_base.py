"""Track 15 TDD Suite: Comprehensive System Knowledge Base (`PhoneFarmKnowledgeBase`) for
LLM Scenario Prompt Engineering, Zero-Secret Vault Context Injection, and Golden Blueprints.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.ai.knowledge_base import PhoneFarmKnowledgeBase
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.domain.entity_vault import EntityVaultDB
from phonefarm.domain.scenario import LoopGateStep
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    ServiceRegistry,
    compile_block_pipeline,
)

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_kb_context() -> Iterator[tuple[EntityVaultDB, LlmExperienceStore]]:
    schema_name = f"test_t15_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    vault = EntityVaultDB(dsn=DEFAULT_TEST_PG_DSN, schema=schema_name)
    exp = LlmExperienceStore(dsn=DEFAULT_TEST_PG_DSN, schema=schema_name)
    try:
        yield vault, exp
    finally:
        vault.close()
        exp.close()
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def test_knowledge_base_snapshot_and_prompts_contain_full_architecture_with_zero_secret_leaks(
    pg_kb_context: tuple[EntityVaultDB, LlmExperienceStore],
) -> None:
    vault, exp = pg_kb_context
    top_secret_pwd = "Pf!9UltraTopSecretVaultPass2026Aa"
    vault.upsert_credentials(
        device_id="67031JEA321773",
        service_domain="habr.com",
        login="alexey.assist@proton.me",
        password=top_secret_pwd,
        extra_fields={"onboarding_status": "verified"},
    )
    exp.record_outcome(
        service_domain="habr.com",
        step_suffix="tap_latest_article",
        action_kind="step_verified",
        outcome="success",
        selector={"resource_id": "habr_post_title"},
        detail_ru="Проверенный селектор статьи",
    )

    svc_reg = ServiceRegistry.load_default()
    kb = PhoneFarmKnowledgeBase(
        registry=svc_reg,
        entity_vault=vault,
        experience_store=exp,
    )
    snap = kb.snapshot(device_id="67031JEA321773")

    assert snap.knowledge_version.startswith(("2.", "3.", "4."))
    service_ids = {m.service_id for m in snap.service_modules}
    assert {"universal_web_auth", "universal_interaction", "google_search"} <= service_ids
    assert len(snap.safety_invariants) >= 4
    assert len(snap.composition_rules) >= 5
    assert len(snap.golden_recipes) >= 4
    assert "habr.com" in snap.saved_account_domains
    assert "habr.com" in snap.learned_experience_domains

    # Hard security check: plaintext password must NEVER appear in snapshot or LLM prompts!
    snap_json = snap.model_dump_json()
    assert top_secret_pwd not in snap_json

    sys_prompt, usr_prompt = kb.build_scenario_architect_prompts(
        user_prompt="Зайди на habr.com, заполни профиль и пройдись по страницам",
        mode="create",
        device_id="67031JEA321773",
    )
    assert top_secret_pwd not in sys_prompt
    assert top_secret_pwd not in usr_prompt
    assert "universal_web_auth" in sys_prompt
    assert "universal_interaction" in sys_prompt
    assert "current" in sys_prompt
    assert "LoopGateStep" in sys_prompt or "watch_stream_loop" in sys_prompt
    parsed_usr = json.loads(usr_prompt)
    assert "habr.com" in parsed_usr["postgres_context"]["saved_account_domains"]


def test_knowledge_base_synthesizes_all_three_benchmark_user_prompts_and_refinements(
    pg_kb_context: tuple[EntityVaultDB, LlmExperienceStore],
) -> None:
    vault, exp = pg_kb_context
    svc_reg = ServiceRegistry.load_default()
    kb = PhoneFarmKnowledgeBase(
        registry=svc_reg,
        entity_vault=vault,
        experience_store=exp,
    )

    # Benchmark 1: TikTok 100 reels + Like each
    name1, _sum1, blocks1, _chg1 = kb.synthesize_blocks_from_knowledge(
        user_prompt=(
            "Мне нужно зайти в сервис TikTok и посмотреть рилсы, хочу посмотреть 100 рилсов "
            "и пролайкать каждый из них"
        ),
        mode="create",
    )
    assert "TikTok" in name1 or "рилс" in name1.lower()
    assert any(
        b.service_id == "universal_interaction"
        and b.action_id == "watch_stream_loop"
        and b.params.get("repeat_count") == "100"
        and b.params.get("like_each") == "on"
        for b in blocks1
    )
    comp1 = compile_block_pipeline(
        BlockCompileRequest(id="kb_b1", name=name1, blocks=blocks1),
        registry=svc_reg,
        entity_vault=vault,
    )
    assert any(isinstance(s, LoopGateStep) for s in comp1.scenario.steps)

    # Refine Benchmark 1 in chat: change 100 reels -> 25 and turn likes OFF
    _name1b, _sum1b, blocks1_refined, changes1b = kb.synthesize_blocks_from_knowledge(
        user_prompt="Измени на 25 рилсов и выключи лайки",
        mode="refine",
        current_blocks=blocks1,
    )
    assert len(changes1b) >= 1
    assert blocks1_refined[0].params.get("repeat_count") == "25"
    assert blocks1_refined[0].params.get("like_each") == "off"

    # Benchmark 2: Register on website [tech-portal.ru] + Read latest article + Post comment
    name2, _sum2, blocks2, _chg2 = kb.synthesize_blocks_from_knowledge(
        user_prompt=(
            "Я хочу зарегистрироваться на сайте tech-portal.ru и прочитать статью последнюю "
            "и оставить комментарий «Очень полезный обзор!»"
        ),
        mode="create",
    )
    assert [b.action_id for b in blocks2] == [
        "universal_register",
        "read_latest_article",
        "post_comment",
    ]
    assert "tech-portal.ru" in blocks2[0].params.get("site_url", "")
    assert blocks2[1].params.get("platform_or_url") == "current"
    assert blocks2[2].params.get("platform_or_url") == "current"
    assert "Очень полезный обзор!" in blocks2[2].params.get("comment_text", "")
    comp2 = compile_block_pipeline(
        BlockCompileRequest(id="kb_b2", name=name2, blocks=blocks2),
        registry=svc_reg,
        entity_vault=vault,
    )
    assert len(comp2.scenario.steps) >= 10

    # Benchmark 3: Enter site [my-community.org] + Fill profile + Explore site pages
    name3, _sum3, blocks3, _chg3 = kb.synthesize_blocks_from_knowledge(
        user_prompt=(
            "Я хочу зайти на сайт my-community.org и заполнить свой профиль, "
            "а затем пройтись по страницам и посмотреть что есть на сайте"
        ),
        mode="create",
    )
    assert [b.action_id for b in blocks3] == [
        "universal_auth_auto",
        "fill_profile",
        "explore_site_pages",
    ]
    assert "my-community.org" in blocks3[0].params.get("site_url", "")
    assert blocks3[1].params.get("platform_or_url") == "current"
    assert blocks3[2].params.get("platform_or_url") == "current"
    comp3 = compile_block_pipeline(
        BlockCompileRequest(id="kb_b3", name=name3, blocks=blocks3),
        registry=svc_reg,
        entity_vault=vault,
    )
    assert any(isinstance(s, LoopGateStep) for s in comp3.scenario.steps)


def test_knowledge_base_artifact_exists_and_rest_endpoint_serves_snapshot(
    pg_kb_context: tuple[EntityVaultDB, LlmExperienceStore],
) -> None:
    vault, exp = pg_kb_context
    repo_root = Path(__file__).resolve().parents[2]
    doc_path = repo_root / "artifacts" / "25_SYSTEM_KNOWLEDGE_BASE_FOR_LLM_SCENARIOS.md"
    assert doc_path.is_file()
    doc_text = doc_path.read_text(encoding="utf-8")
    assert "universal_web_auth" in doc_text
    assert "universal_interaction" in doc_text
    assert "LoopGateStep" in doc_text
    assert "PostgreSQL" in doc_text

    app = create_app(
        settings=CoreSettings(),
        entity_vault=vault,
        experience_store=exp,
    )
    with TestClient(app) as client:
        resp = client.get("/api/ai/knowledge-base")
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["knowledge_version"].startswith(("2.", "3.", "4."))
        assert len(payload["golden_recipes"]) >= 4
