"""Track 25 TDD Suite: Automatic Full Rerun from Step 0 on Learned-Step Layout Drift
(`DriftFullRerunOrchestrator` via AI + Operator), 100% Prefix-Cached `PhoneFarmKnowledgeBase v4.0`
(`9 LLM Skills` across all AI modules with O(1) scoped service context), and Re-Verification.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest

from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.cached_foundation import load_universal_cached_foundation
from phonefarm.ai.knowledge_base import PhoneFarmKnowledgeBase
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.ai.skills import LlmSkillsRegistry
from phonefarm.config import load_dotenv_into_environ
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import ActionPresetVault, AtomicActionPreset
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
from phonefarm.domain.procedural_memory import ServiceProceduralMemory
from phonefarm.domain.scenario import parse_scenario_text
from phonefarm.domain.service_blocks import ServiceRegistry
from phonefarm.domain.service_docs import ServiceDocVault
from phonefarm.engine.runner import RunManager
from phonefarm.engine.service_map import ServiceMapStore

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    schema_name = f"test_pf25_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id=str(uuid.uuid4()), status="ok", duration_ms=5)


class _RedesignedSiteDriftDriver(DeviceDriver):
    """Simulates a previously learned website whose UI changed: old `#legacy_login_btn` vanished
    and was replaced by `#new_v2_auth_gate` -> `#email_v2`. Tracks launches from Step 0!
    """

    def __init__(self, device_id: str = "drift-sim-01") -> None:
        super().__init__(
            device_id=device_id,
            driver_kind="virtual",
            hello=DeviceHelloPayload(
                model="Pixel 10a Virtual",
                android_version="17",
                screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
                capabilities=["uinput_native"],
                current_package="com.android.chrome",
            ),
        )
        self.launch_count = 0
        self.gate_opened = False
        self.typed_email = ""

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.launch_count += 1
        self.gate_opened = False
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        nodes: list[UiNode] = [
            UiNode(
                node_id="url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text="https://driftshop.example.com/",
                editable=True,
                bounds=UiBounds(left=80, top=40, right=1000, bottom=110),
            )
        ]
        if not self.gate_opened:
            nodes.append(
                UiNode(
                    node_id="new_btn",
                    class_name="android.widget.Button",
                    resource_id="new_v2_auth_gate",
                    text="Sign In v2",
                    clickable=True,
                    bounds=UiBounds(left=120, top=420, right=960, bottom=530),
                )
            )
        else:
            nodes.append(
                UiNode(
                    node_id="email_v2",
                    class_name="android.widget.EditText",
                    resource_id="email",
                    text=self.typed_email,
                    content_desc="Email",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=120, top=520, right=960, bottom=630),
                )
            )
        h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="https://driftshop.example.com/",
            nodes=nodes,
        )
        self.latest_hierarchy = h
        return h

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        if not self.gate_opened and 410 <= pt.y <= 540:
            self.gate_opened = True
        return _ok_ack()

    async def send_type_sequence(
        self,
        sequence: TypeSequenceCommandPayload,
    ) -> AckResponsePayload:
        self.typed_email = "".join(k.char for k in sequence.keystrokes)
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self.gate_opened = False
        self.typed_email = ""
        return _ok_ack()

    async def close(self) -> None:
        return None


class _EscalatingAiClient:
    """AI sees redesigned screen and escalates to Operator during full rerun."""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        parsed = json.loads(user_prompt)
        if parsed.get("task_role") == "operator_diagnosis":
            return {
                "ai_visual_diagnosis_ru": (
                    "Старая кнопка #legacy_login_btn исчезла, на экране кнопка «Sign In v2»."
                ),
                "operator_question_ru": "Интерфейс обновился. Нажать «Sign In v2»?",
            }
        return {
            "action": "escalate_human",
            "reason": "Интерфейс изменился: нужна верификация нового маршрута с оператором",
        }


@pytest.mark.asyncio
async def test_learned_step_failure_automatically_invalidates_memory_and_reruns_from_step_0(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    doc_vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "docs")
    proc_mem = ServiceProceduralMemory(dsn=dsn, schema=schema)
    map_store = ServiceMapStore(dsn=dsn, schema=schema)
    preset_vault = ActionPresetVault(dsn=dsn, schema=schema)

    try:
        # Pre-populate previously learned memory for `driftshop.example.com`
        doc_vault.upsert_service_doc(
            target="https://driftshop.example.com",
            display_name="DriftShop",
            trust_status="verified",
        )
        proc_mem.remember_procedure(
            target="driftshop.example.com",
            action_intent="login",
            title_ru="Старый вход DriftShop v1",
            presets=[
                AtomicActionPreset(
                    preset_id="old_tap",
                    kind="find_and_tap",
                    intent="open_login",
                    title_ru="Нажать старую кнопку",
                    service_domain="driftshop.example.com",
                    params={"resource_id": "legacy_login_btn"},
                )
            ],
            source="operator_verified",
        )

        driver = _RedesignedSiteDriftDriver(device_id="drift-dev-01")
        registry = DeviceRegistry()
        registry.register(driver)

        mod_ctrl = RuntimeModuleController(
            ai_configured=True,
            ai_model="grok-4.7",
            graph_fsm_enabled=True,
            ai_branching_enabled=True,
            ai_healing_enabled=True,
        )
        advisor = AiSupervisorAdvisor(
            client=_EscalatingAiClient(),
            module_controller=mod_ctrl,
        )
        run_mgr = RunManager(
            registry=registry,
            incident_advisor=advisor,
            module_controller=mod_ctrl,
            preset_vault=preset_vault,
            service_map_store=map_store,
            service_doc_vault=doc_vault,
            procedural_memory=proc_mem,
            delay_scale=0.0,
        )

        # Notice `pause_on_error=False` initially (normal fast automated run),
        # yet on drift at learned step 2, runner MUST automatically invalidate old memory,
        # reset to Step 0 (`launch_count == 2`!), switch to `full_rerun_ai_and_operator`,
        # enable `pause_on_error=True`, and consult AI + Operator!
        scen = parse_scenario_text(
            json.dumps(
                {
                    "id": "driftshop_login",
                    "name": "Вход на driftshop.example.com",
                    "steps": [
                        {
                            "id": "step0_open",
                            "title": "Открыть сайт",
                            "action": "launch_app",
                            "package": "com.android.chrome",
                            "screen_hint": "https://driftshop.example.com/",
                            "service_domain": "driftshop.example.com",
                        },
                        {
                            "id": "step1_open_login",
                            "title": "Открыть форму входа",
                            "action": "human_tap",
                            "service_domain": "driftshop.example.com",
                            "timeout_ms": 100,
                            "selector": {"resource_id": "legacy_login_btn"},
                        },
                        {
                            "id": "step2_type_email",
                            "title": "Ввести Email",
                            "action": "human_type",
                            "service_domain": "driftshop.example.com",
                            "timeout_ms": 300,
                            "selector": {"resource_id": "email"},
                            "text": "relearned.v2@example.com",
                        },
                    ],
                }
            )
        )

        st = await run_mgr.start_run("drift-dev-01", scen, pause_on_error=False)
        for _ in range(100):
            cur = run_mgr.get_run(st.run_id)
            if cur is not None and cur.status == "paused_operator":
                break
            await asyncio.sleep(0.03)

        paused = run_mgr.get_run(st.run_id)
        assert paused is not None
        assert paused.status == "paused_operator"
        assert paused.execution_strategy == "full_rerun_ai_and_operator"
        assert paused.drift_full_rerun_count == 1
        # Proves scenario was restarted from Step 0 (launch_app ran TWICE: initial + full rerun)!
        assert driver.launch_count == 2

        # Old memory was invalidated & service doc marked `needs_revalidation` with drift_count == 1
        invalidated_list = proc_mem.list_procedures(
            service_key="driftshop.example.com",
            status="invalidated_drift",
        )
        assert len(invalidated_list) == 1
        doc_drifted = doc_vault.get_service_doc("driftshop.example.com")
        assert doc_drifted is not None
        assert doc_drifted.trust_status == "needs_revalidation"
        assert doc_drifted.drift_count == 1

        # Operator teaches new selector `#new_v2_auth_gate` during full rerun -> verified & saved!
        await run_mgr.resolve_run(
            st.run_id,
            decision="retry_step",
            patched_selector={"resource_id": "new_v2_auth_gate"},
            operator_guidance='Используй поле id=new_v2_auth_gate ("Sign In v2")',
        )
        done = await run_mgr.wait_for_run(st.run_id, timeout_sec=5.0)
        assert done.status == "completed", done.error_message
        assert driver.typed_email == "relearned.v2@example.com"

        # Service doc & procedural memory are now re-verified at new version!
        doc_reverified = doc_vault.get_service_doc("driftshop.example.com")
        assert doc_reverified is not None
        assert doc_reverified.trust_status == "verified"
        relearned_proc = proc_mem.recall_procedure("driftshop.example.com", "login")
        assert relearned_proc is not None
        assert relearned_proc.status == "active"
        assert relearned_proc.source == "operator_verified"
    finally:
        preset_vault.close()
        map_store.close()
        proc_mem.close()
        doc_vault.close()


def test_knowledge_base_v4_9_skills_and_100pct_shared_cached_prefix_across_all_modules(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    doc_vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "docs")
    proc_mem = ServiceProceduralMemory(dsn=dsn, schema=schema)

    try:
        for idx in range(20):
            doc_vault.upsert_service_doc(
                target=f"https://svc-{idx:02d}.example.org",
                display_name=f"Svc {idx:02d}",
                trust_status="explored",
            )

        skills_reg = LlmSkillsRegistry.load_default()
        assert len(skills_reg.list_skills()) == 9
        assert skills_reg.get_skill("service_documentation_and_interface_explorer") is not None
        assert skills_reg.get_skill("verified_operator_teaching_and_drift_rerun") is not None
        assert skills_reg.get_skill("cached_foundation_and_linear_ordinary_blocks") is not None

        kb = PhoneFarmKnowledgeBase(
            registry=ServiceRegistry.load_default(),
            service_doc_vault=doc_vault,
            procedural_memory=proc_mem,
            skills_registry=skills_reg,
        )
        snap = kb.snapshot()
        assert snap.knowledge_version == "4.0"
        assert len(snap.llm_skills) == 9
        assert snap.cached_foundation_cache_key.startswith("pf_foundation_v4_")

        foundation = load_universal_cached_foundation()
        sys_1, usr_1 = kb.build_scenario_architect_prompts(
            user_prompt="Сделай вход на сайт https://svc-03.example.org",
            mode="create",
        )
        sys_2, usr_2 = kb.build_scenario_architect_prompts(
            user_prompt="Сделай регистрацию на сайте https://svc-18.example.org",
            mode="create",
        )
        assert sys_1 == foundation.system_prompt
        assert sys_2 == foundation.system_prompt
        assert "svc-03.example.org" in usr_1
        assert "svc-18.example.org" not in usr_1
        assert "svc-18.example.org" in usr_2
        assert "svc-03.example.org" not in usr_2
    finally:
        proc_mem.close()
        doc_vault.close()
