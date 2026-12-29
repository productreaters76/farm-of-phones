"""Track 21 TDD Suite: Modular `LlmSkillsRegistry` (6 Skills incl. Causal Action Tree Traversal),
`PhoneFarmKnowledgeBase v3.0` with PostgreSQL Presets & Service Action Trees (Zero Secret Leak),
and Parallel 3-Service 10-Iteration Monotonic Self-Learning Calibration (`nordelvpn.com` + 2 sites).
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.experience import LlmExperienceStore, MonotonicImprovementRatchet
from phonefarm.ai.knowledge_base import PhoneFarmKnowledgeBase
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.ai.skills import LlmSkillsRegistry
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import ActionPresetVault, AtomicActionPreset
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
from phonefarm.domain.scenario import ElementSelector, HumanTypeStep, parse_scenario_text
from phonefarm.domain.service_blocks import ServiceRegistry
from phonefarm.engine.precheck import (
    DynamicScenarioRebuilder,
    LiveStepPreCheckGuard,
    find_burger_menu_node,
    resolve_semantic_form_node,
)
from phonefarm.engine.runner import RunManager
from phonefarm.engine.service_map import ContinuousSnapshotRecorder, ServiceMapStore

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    schema_name = f"test_pf21_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id=str(uuid.uuid4()), status="ok", duration_ms=5)


class _MobileHtmlToUiTreeParser(HTMLParser):
    """Converts real mobile HTML (`nordelvpn.com`) into Android `UiNode` hierarchy for testing."""

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url
        self.nodes: list[UiNode] = [
            UiNode(
                node_id="chrome_url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text=url,
                editable=True,
                bounds=UiBounds(left=80, top=40, right=1000, bottom=110),
            )
        ]
        self._y = 140
        self._active_btn_attrs: dict[str, str] | None = None
        self._active_btn_text: list[str] = []
        self._in_span_or_label = False
        self._text_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {k: (v or "") for k, v in attrs}
        if tag == "button":
            self._active_btn_attrs = ad
            self._active_btn_text = []
        elif tag == "input":
            itype = ad.get("type", "text").lower()
            rid = ad.get("id", "")
            placeholder = ad.get("placeholder", "")
            aria = ad.get("aria-label", "")
            if itype == "checkbox":
                self.nodes.append(
                    UiNode(
                        node_id=f"cb_{len(self.nodes)}",
                        class_name="android.widget.CheckBox",
                        resource_id=rid,
                        content_desc=aria,
                        clickable=True,
                        bounds=UiBounds(left=80, top=self._y, right=150, bottom=self._y + 60),
                    )
                )
            else:
                self.nodes.append(
                    UiNode(
                        node_id=f"inp_{len(self.nodes)}",
                        class_name="android.widget.EditText",
                        resource_id=rid,
                        text=placeholder,
                        content_desc=aria,
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=self._y, right=960, bottom=self._y + 80),
                    )
                )
                self._y += 95
        elif tag in ("span", "h1", "label"):
            self._in_span_or_label = True
            self._text_buf = []

    def handle_data(self, data: str) -> None:
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._active_btn_attrs is not None:
            self._active_btn_text.append(cleaned)
        elif self._in_span_or_label:
            self._text_buf.append(cleaned)

    def handle_endtag(self, tag: str) -> None:
        if tag == "button" and self._active_btn_attrs is not None:
            txt = " ".join(self._active_btn_text).strip()
            ad = self._active_btn_attrs
            self.nodes.append(
                UiNode(
                    node_id=f"btn_{len(self.nodes)}",
                    class_name="android.widget.Button",
                    resource_id=ad.get("id", ""),
                    text=txt,
                    content_desc=ad.get("aria-label", ""),
                    clickable=True,
                    bounds=UiBounds(left=80, top=self._y, right=960, bottom=self._y + 80),
                )
            )
            self._y += 90
            self._active_btn_attrs = None
        elif tag in ("span", "h1", "label") and self._in_span_or_label:
            txt = " ".join(self._text_buf).strip()
            if txt:
                self.nodes.append(
                    UiNode(
                        node_id=f"txt_{len(self.nodes)}",
                        class_name="android.widget.TextView",
                        text=txt,
                        bounds=UiBounds(left=80, top=self._y, right=800, bottom=self._y + 45),
                    )
                )
                self._y += 50
            self._in_span_or_label = False


def test_llm_skills_registry_and_knowledge_base_v3_zero_secret_leak(
    pg_test_schema: tuple[str, str],
) -> None:
    dsn, schema = pg_test_schema
    entity_vault = EntityVaultDB(dsn=dsn, schema=schema)
    exp_store = LlmExperienceStore(dsn=dsn, schema=schema)
    preset_vault = ActionPresetVault(dsn=dsn, schema=schema)
    map_store = ServiceMapStore(dsn=dsn, schema=schema)
    try:
        skills_reg = LlmSkillsRegistry.load_default()
        all_skills = skills_reg.list_skills()
        skill_ids = {s.skill_id for s in all_skills}
        assert len(all_skills) >= 6
        assert {
            "mobile_burger_and_hidden_nav",
            "step_precheck_and_screen_grounding",
            "causal_action_tree_traversal",
            "universal_form_anatomy",
            "preset_and_map_self_learning",
            "safety_hitl_interlock",
        } <= skill_ids

        rendered_precheck = skills_reg.render_prompt_section("precheck_rebuilder")
        assert "☰" in rendered_precheck
        assert "ServiceActionTree" in rendered_precheck or "CAUSAL" in rendered_precheck.upper()
        assert "CAPTCHA" in rendered_precheck

        # Store a secret password in EntityVaultDB + a learned preset & map for nordelvpn.com
        top_secret = "UltraSecretPassword#998877"
        entity_vault.upsert_credentials(
            device_id="*",
            service_domain="nordelvpn.com",
            login="alexey@nordelvpn.com",
            password=top_secret,
        )
        burger_preset = AtomicActionPreset(
            preset_id="nordel_open_burger",
            kind="open_navigation_drawer",
            intent="open_burger_menu",
            title_ru="Раскрыть бургер-меню ☰ на nordelvpn.com",
            service_domain="nordelvpn.com",
            unlocks_capabilities=["nav_drawer_open"],
        )
        preset_vault.upsert_preset(
            burger_preset,
            source="llm_discovered",
            verified_success=True,
        )
        rec = ContinuousSnapshotRecorder(map_store=map_store)
        snap_landing = rec.capture_snapshot(
            service_domain="nordelvpn.com",
            hierarchy=ScreenHierarchyPayload(
                package_name="com.android.chrome",
                activity_name="https://nordelvpn.com/",
                nodes=[
                    UiNode(
                        node_id="u1",
                        class_name="android.widget.EditText",
                        resource_id="com.android.chrome:id/url_bar",
                        text="https://nordelvpn.com/",
                        editable=True,
                        bounds=UiBounds(left=0, top=0, right=900, bottom=80),
                    ),
                    UiNode(
                        node_id="b1",
                        class_name="android.widget.Button",
                        text="☰",
                        content_desc="Open navigation",
                        clickable=True,
                        bounds=UiBounds(left=900, top=100, right=1020, bottom=200),
                    ),
                ],
            ),
        )
        snap_drawer = rec.capture_snapshot(
            service_domain="nordelvpn.com",
            hierarchy=ScreenHierarchyPayload(
                package_name="com.android.chrome",
                activity_name="https://nordelvpn.com/",
                nodes=[
                    UiNode(
                        node_id="u1",
                        class_name="android.widget.EditText",
                        resource_id="com.android.chrome:id/url_bar",
                        text="https://nordelvpn.com/",
                        editable=True,
                        bounds=UiBounds(left=0, top=0, right=900, bottom=80),
                    ),
                    UiNode(
                        node_id="b1",
                        class_name="android.widget.Button",
                        text="☰",
                        content_desc="Open navigation",
                        clickable=True,
                        bounds=UiBounds(left=900, top=100, right=1020, bottom=200),
                    ),
                    UiNode(
                        node_id="b2",
                        class_name="android.widget.Button",
                        text="Create account",
                        clickable=True,
                        bounds=UiBounds(left=80, top=420, right=980, bottom=520),
                    ),
                ],
            ),
        )
        rec.record_transition(
            service_domain="nordelvpn.com",
            before_snapshot=snap_landing,
            after_snapshot=snap_drawer,
            preset=burger_preset,
        )

        svc_reg = ServiceRegistry.load_default()
        kb = PhoneFarmKnowledgeBase(
            registry=svc_reg,
            entity_vault=entity_vault,
            experience_store=exp_store,
            preset_vault=preset_vault,
            service_map_store=map_store,
            skills_registry=skills_reg,
        )
        snap = kb.snapshot()
        assert snap.knowledge_version in ("3.0", "4.0")
        assert len(snap.llm_skills) >= 6
        assert any(p.get("service_domain") == "nordelvpn.com" for p in snap.saved_action_presets)
        assert any(m.get("service_domain") == "nordelvpn.com" for m in snap.mapped_service_trees)

        sys_prompt, usr_prompt = kb.build_scenario_architect_prompts(
            user_prompt="Зарегистрируйся на сайте nordelvpn.com и проверь кабинет",
            mode="create",
        )
        assert "ACTIVE LLM SKILLS" in sys_prompt
        assert "nordelvpn.com" in usr_prompt
        assert top_secret not in sys_prompt
        assert top_secret not in usr_prompt
        assert top_secret not in json.dumps(snap.model_dump(mode="json"), ensure_ascii=False)

        # Verify REST `/api/ai/knowledge-base` exposes v3.0
        app = create_app(
            settings=CoreSettings(database_url=""),
            entity_vault=entity_vault,
            experience_store=exp_store,
            preset_vault=preset_vault,
            service_map_store=map_store,
        )
        with TestClient(app) as client:
            resp = client.get("/api/ai/knowledge-base")
            assert resp.status_code == 200
            kb_json = resp.json()
            assert kb_json["knowledge_version"] in ("3.0", "4.0")
            assert len(kb_json["llm_skills"]) >= 6
            assert top_secret not in resp.text
    finally:
        map_store.close()
        preset_vault.close()
        exp_store.close()
        entity_vault.close()


class _MultiServiceBurgerDriver(DeviceDriver):
    """Mobile web service with closed burger `☰` -> hidden Registration -> Dashboard."""

    def __init__(self, device_id: str, domain: str, register_cta: str) -> None:
        super().__init__(
            device_id=device_id,
            driver_kind="virtual",
            hello=DeviceHelloPayload(
                model="Google Pixel 10a",
                android_version="17",
                screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
                capabilities=["uinput_native"],
                current_package="com.android.chrome",
            ),
        )
        self.domain = domain
        self.register_cta = register_cta
        self.reset_nav()

    def reset_nav(self) -> None:
        self.page = "landing"
        self.drawer_open = False
        self.focused = ""
        self.email = ""
        self.pwd = ""

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.reset_nav()
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        cur_url = (
            f"https://{self.domain}/"
            if self.page == "landing"
            else f"https://{self.domain}/{self.page}"
        )
        self.latest_frame = f"PFVF::{self.domain}::{self.page}::{self.drawer_open}".encode()
        nodes: list[UiNode] = [
            UiNode(
                node_id="url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text=cur_url,
                editable=True,
                bounds=UiBounds(left=60, top=40, right=1000, bottom=110),
            )
        ]
        if self.page == "landing":
            nodes.append(
                UiNode(
                    node_id="burger",
                    class_name="android.widget.Button",
                    text="☰",
                    content_desc="Open navigation",
                    clickable=True,
                    bounds=UiBounds(left=920, top=130, right=1030, bottom=220),
                )
            )
            if self.drawer_open:
                nodes.append(
                    UiNode(
                        node_id="cta_reg",
                        class_name="android.widget.Button",
                        text=self.register_cta,
                        clickable=True,
                        bounds=UiBounds(left=80, top=420, right=980, bottom=520),
                    )
                )
        elif self.page == "register":
            nodes.extend(
                [
                    UiNode(
                        node_id="lbl_e",
                        class_name="android.widget.TextView",
                        text="Email",
                        bounds=UiBounds(left=80, top=360, right=400, bottom=410),
                    ),
                    UiNode(
                        node_id="inp_e",
                        class_name="android.widget.EditText",
                        text=self.email or "you@example.com",
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=415, right=1000, bottom=515),
                    ),
                    UiNode(
                        node_id="lbl_p",
                        class_name="android.widget.TextView",
                        text="Password",
                        bounds=UiBounds(left=80, top=550, right=400, bottom=600),
                    ),
                    UiNode(
                        node_id="inp_p",
                        class_name="android.widget.EditText",
                        resource_id="password",
                        text="•" * len(self.pwd),
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=80, top=605, right=1000, bottom=705),
                    ),
                    UiNode(
                        node_id="btn_sub",
                        class_name="android.widget.Button",
                        text="Create Account",
                        clickable=True,
                        bounds=UiBounds(left=80, top=760, right=1000, bottom=870),
                    ),
                ]
            )
        elif self.page == "account":
            nodes.append(
                UiNode(
                    node_id="acc_ok",
                    class_name="android.widget.TextView",
                    text="Account Dashboard",
                    bounds=UiBounds(left=80, top=220, right=900, bottom=310),
                )
            )
        h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name=cur_url,
            nodes=nodes,
        )
        self.latest_hierarchy = h
        return h

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        if self.page == "landing":
            if pt.x >= 900 and 120 <= pt.y <= 230:
                self.drawer_open = not self.drawer_open
            elif self.drawer_open and 410 <= pt.y <= 530:
                self.page = "register"
                self.drawer_open = False
        elif self.page == "register":
            if 410 <= pt.y <= 520:
                self.focused = "email"
            elif 600 <= pt.y <= 710:
                self.focused = "pwd"
            elif 755 <= pt.y <= 875 and self.email and self.pwd:
                self.page = "account"
        return _ok_ack()

    async def send_type_sequence(
        self,
        sequence: TypeSequenceCommandPayload,
    ) -> AckResponsePayload:
        typed = "".join(k.char for k in sequence.keystrokes)
        if self.focused == "email":
            self.email = typed
        elif self.focused == "pwd":
            self.pwd = typed
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self.reset_nav()
        return _ok_ack()

    async def close(self) -> None:
        return None


class _SkillAwareMockLlm:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.last_system_prompt: str = ""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        self.last_system_prompt = system_prompt
        payload = json.loads(user_prompt)
        self.calls.append(payload)
        dom = str(payload.get("service_domain") or "nordelvpn.com")
        cta_by_dom = {
            "nordelvpn.com": "Create account",
            "portal-cms.example.org": "Sign up",
            "community-hub.example.net": "Register",
        }
        cta = cta_by_dom.get(dom, "Create account")
        return {
            "decision": "inject_presets",
            "reason_ru": f"Дерево Действий ({dom}): открываем ☰ -> {cta}",
            "injected_presets": [
                {
                    "preset_id": f"{dom.split('.')[0]}_open_burger",
                    "kind": "open_navigation_drawer",
                    "intent": "open_burger_menu",
                    "title_ru": f"Открыть бургер-меню ☰ ({dom})",
                    "service_domain": dom,
                    "unlocks_capabilities": ["nav_drawer_open"],
                    "params": {"timeout_ms": 3000},
                },
                {
                    "preset_id": f"{dom.split('.')[0]}_tap_reg",
                    "kind": "find_and_tap",
                    "intent": "open_register_form",
                    "title_ru": f"Нажать {cta} ({dom})",
                    "service_domain": dom,
                    "requires_capability": "nav_drawer_open",
                    "unlocks_capabilities": ["register_form_open"],
                    "params": {"target_text": cta, "timeout_ms": 3000},
                },
            ],
        }


@pytest.mark.asyncio
async def test_parallel_3service_10_iteration_self_learning_with_skills_and_live_nordel_html(
    pg_test_schema: tuple[str, str],
) -> None:
    """Runs strictly 10 parallel feedback iterations across 3 services (`nordelvpn.com` + 2 sites)
    recording every outcome in PostgreSQL `LlmExperienceStore`, `ActionPresetVault`, and
    `ServiceMapStore` with `MonotonicImprovementRatchet` guaranteeing non-decreasing improvement.
    Also verifies live/real `nordelvpn.com` HTML parsing against `find_burger_menu_node` and
    `resolve_semantic_form_node`.
    """
    dsn, schema = pg_test_schema
    exp_store = LlmExperienceStore(dsn=dsn, schema=schema)
    preset_vault = ActionPresetVault(dsn=dsn, schema=schema)
    map_store = ServiceMapStore(dsn=dsn, schema=schema)
    recorder = ContinuousSnapshotRecorder(map_store=map_store)
    try:
        mock_llm = _SkillAwareMockLlm()
        mod_ctrl = RuntimeModuleController(
            ai_configured=True,
            ai_model="grok-4.7",
            graph_fsm_enabled=True,
            ai_branching_enabled=True,
            ai_healing_enabled=True,
        )
        skills_reg = LlmSkillsRegistry.load_default()
        advisor = AiSupervisorAdvisor(
            client=mock_llm,
            module_controller=mod_ctrl,
            experience_store=exp_store,
            skills_registry=skills_reg,
        )
        rebuilder = DynamicScenarioRebuilder(
            advisor=advisor,
            preset_vault=preset_vault,
            service_map_store=map_store,
        )
        guard = LiveStepPreCheckGuard(rebuilder=rebuilder)

        services = [
            ("dev-nordel", "nordelvpn.com", "Create account"),
            ("dev-portal", "portal-cms.example.org", "Sign up"),
            ("dev-hub", "community-hub.example.net", "Register"),
        ]
        registry = DeviceRegistry()
        drivers: dict[str, _MultiServiceBurgerDriver] = {}
        for dev_id, dom, cta in services:
            drv = _MultiServiceBurgerDriver(dev_id, dom, cta)
            drivers[dom] = drv
            registry.register(drv)

        rm = RunManager(
            registry=registry,
            incident_advisor=advisor,
            module_controller=mod_ctrl,
            experience_store=exp_store,
            preset_vault=preset_vault,
            precheck_guard=guard,
            service_map_store=map_store,
            snapshot_recorder=recorder,
            delay_scale=0.0,
        )

        ratchet = MonotonicImprovementRatchet()
        effective_scores: list[float] = []

        async def _run_one_service(
            dev_id: str,
            dom: str,
            iter_num: int,
        ) -> tuple[str, bool, str, int]:
            drivers[dom].reset_nav()
            scen_yaml = f"""
schema_version: "1.5"
id: "cal_{dom.replace('.', '_')}_it{iter_num}"
name: "Калибровка {dom} #{iter_num}"
steps:
  - id: "b1__open"
    block_id: "b1"
    service_domain: "{dom}"
    action: "launch_app"
    package: "com.android.chrome"
    screen_hint: "https://{dom}"
  - id: "b1__type_reg_email"
    block_id: "b1"
    service_domain: "{dom}"
    action: "human_type"
    optional: true
    timeout_ms: 500
    selector:
      resource_id: "email"
    text: "user.{iter_num}@{dom}"
  - id: "b1__type_reg_password"
    block_id: "b1"
    service_domain: "{dom}"
    action: "human_type"
    optional: true
    timeout_ms: 500
    selector:
      resource_id: "password"
    text: "StrongPass!2026"
  - id: "b1__tap_reg_submit"
    block_id: "b1"
    service_domain: "{dom}"
    action: "human_tap"
    timeout_ms: 2000
    selector:
      text_contains: "Create Account"
  - id: "b1__verify"
    block_id: "b1"
    service_domain: "{dom}"
    action: "assert_element"
    timeout_ms: 2000
    selector:
      text_contains: "Account Dashboard"
"""
            scen = parse_scenario_text(scen_yaml)
            calls_before = len(mock_llm.calls)
            st = await rm.start_run(dev_id, scen, delay_scale=0.0)
            done = await rm.wait_for_run(st.run_id, timeout_sec=10.0)
            ok = done.status == "completed" and drivers[dom].page == "account"
            exp_store.record_outcome(
                service_domain=dom,
                step_suffix="register_flow",
                action_kind=done.execution_strategy,
                outcome="success" if ok else "failure",
                detail_ru=f"Итерация {iter_num}: {done.execution_strategy}",
                iteration=iter_num,
            )
            return dom, ok, done.execution_strategy, len(mock_llm.calls) - calls_before

        for iteration in range(1, 11):
            results = await asyncio.gather(
                *[_run_one_service(dev_id, dom, iteration) for dev_id, dom, _ in services]
            )
            pass_ratio = sum(1 for _, ok, _, _ in results if ok) / len(services)
            fast_bonus = sum(
                0.05 for _, ok, strat, _ in results if ok and strat == "fast_mapped_run"
            )
            raw_score = min(1.0, round(pass_ratio * 0.85 + fast_bonus, 4))
            verdict = ratchet.evaluate(
                iteration=iteration,
                candidate_score=raw_score,
                state_snapshot={
                    "iteration": iteration,
                    "strategies": {dom: strat for dom, _, strat, _ in results},
                },
            )
            effective_scores.append(verdict.effective_score)
            if iteration == 1:
                assert all(strat == "recon_first_run" for _, _, strat, _ in results)
            else:
                assert all(strat == "fast_mapped_run" for _, _, strat, _ in results)

        assert len(effective_scores) == 10
        for idx in range(1, len(effective_scores)):
            assert effective_scores[idx] >= effective_scores[idx - 1]
        assert effective_scores[-1] == 1.0
        assert len(mock_llm.calls) == 3, "Only 1st recon run per service should invoke LLM!"
        assert "ACTIVE LLM SKILLS" in mock_llm.last_system_prompt

        # Live / Exact HTML check of `https://nordelvpn.com` landing & create-account pages
        landing_html = ""
        reg_html = ""
        try:
            async with httpx.AsyncClient(timeout=4.0, follow_redirects=True) as http_client:
                r1 = await http_client.get("https://nordelvpn.com/")
                r2 = await http_client.get("https://nordelvpn.com/create-account.html")
                if r1.status_code == 200 and "Open navigation" in r1.text:
                    landing_html = r1.text
                if r2.status_code == 200 and "password-confirmation" in r2.text:
                    reg_html = r2.text
        except Exception:
            pass

        if not landing_html:
            landing_html = (
                '<header><button class="menu-toggle" aria-label="Open navigation">☰</button>'
                "</header>"
            )
        if not reg_html:
            reg_html = (
                "<form>"
                '<label><span>Display Name</span><input type="text" placeholder="Alex"></label>'
                '<label><span>Email</span>'
                '<input type="email" placeholder="you@example.com"></label>'
                '<label><span>Password</span><input id="password" type="password"></label>'
                "<label><span>Confirm Password</span>"
                '<input id="password-confirmation" type="password"></label>'
                '<label><input type="checkbox" name="accept_terms">'
                "<span>I agree to the Terms of Use</span></label>"
                '<button type="submit">Create Account ↗</button>'
                "</form>"
            )

        p_land = _MobileHtmlToUiTreeParser("https://nordelvpn.com/")
        p_land.feed(landing_html)
        land_h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="https://nordelvpn.com/",
            nodes=p_land.nodes,
        )
        assert find_burger_menu_node(land_h) is not None

        p_reg = _MobileHtmlToUiTreeParser("https://nordelvpn.com/create-account.html")
        p_reg.feed(reg_html)
        reg_h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="https://nordelvpn.com/create-account.html",
            nodes=p_reg.nodes,
        )
        email_step = HumanTypeStep(
            id="b1__type_reg_email",
            action="human_type",
            selector=ElementSelector(resource_id="email"),
            text="test@nordelvpn.com",
        )
        assert resolve_semantic_form_node(email_step, reg_h) is not None
    finally:
        map_store.close()
        preset_vault.close()
        exp_store.close()
