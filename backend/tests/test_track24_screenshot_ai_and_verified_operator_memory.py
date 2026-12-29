"""Track 24 TDD Suite: Screenshot -> Cached AI Self-Solve First -> Context-Rich Operator Question ->
Replay & Double-Check Operator Guidance -> Commit to Service Memory ONLY When Operator Is Right
(+ Strict CAPTCHA Safety Interlock).
"""

from __future__ import annotations

import asyncio
import json
import os
import struct
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.cached_foundation import load_universal_cached_foundation
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import ActionPresetVault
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
from phonefarm.domain.service_docs import ServiceDocVault
from phonefarm.engine.incidents import IncidentStore
from phonefarm.engine.operator_teaching import compile_operator_guidance
from phonefarm.engine.runner import RunManager

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    schema_name = f"test_pf24_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id=str(uuid.uuid4()), status="ok", duration_ms=5)


def _make_pfvf(seed: bytes) -> bytes:
    hdr = b"PFVF" + bytes([0x01]) + struct.pack(">HHQ", 1080, 2424, 987654321)
    return hdr + b"\xff\xd8\xff\xe0" + seed + b"\xff\xd9"


class _OperatorTeachingDriver(DeviceDriver):
    """Simulates a login screen where email input is hidden behind «Continue with Email»."""

    def __init__(self, device_id: str = "teach-sim-01") -> None:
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
        self.email_revealed = False
        self.typed_email = ""
        self.latest_frame = _make_pfvf(b"gate-chooser-screen")

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.email_revealed = False
        self.latest_frame = _make_pfvf(b"gate-chooser-screen")
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        nodes: list[UiNode] = [
            UiNode(
                node_id="url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text="https://portal.example.com/auth",
                editable=True,
                bounds=UiBounds(left=80, top=40, right=1000, bottom=110),
            ),
            UiNode(
                node_id="title",
                class_name="android.widget.TextView",
                text="Choose sign-in method",
                bounds=UiBounds(left=80, top=220, right=980, bottom=300),
            ),
        ]
        if not self.email_revealed:
            nodes.extend(
                [
                    UiNode(
                        node_id="btn_sso",
                        class_name="android.widget.Button",
                        text="Enterprise Passkey",
                        clickable=True,
                        bounds=UiBounds(left=100, top=400, right=980, bottom=500),
                    ),
                    UiNode(
                        node_id="btn_reveal_email",
                        class_name="android.widget.Button",
                        resource_id="reveal-email-login",
                        text="Continue with Email",
                        clickable=True,
                        bounds=UiBounds(left=100, top=540, right=980, bottom=640),
                    ),
                ]
            )
        else:
            nodes.append(
                UiNode(
                    node_id="email_field",
                    class_name="android.widget.EditText",
                    resource_id="email_input",
                    text=self.typed_email,
                    content_desc="Email",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=100, top=440, right=980, bottom=560),
                )
            )
        h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="https://portal.example.com/auth",
            nodes=nodes,
        )
        self.latest_hierarchy = h
        return h

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        if not self.email_revealed and 530 <= pt.y <= 650:
            self.email_revealed = True
            self.latest_frame = _make_pfvf(b"email-revealed-screen")
        return _ok_ack()

    async def send_type_sequence(
        self,
        sequence: TypeSequenceCommandPayload,
    ) -> AckResponsePayload:
        self.typed_email = "".join(k.char for k in sequence.keystrokes)
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self.email_revealed = False
        self.typed_email = ""
        return _ok_ack()

    async def close(self) -> None:
        return None


class _UnsureAfterAttemptAiClient:
    """First tries a wrong button autonomously, then escalates to Operator with visual diagnosis."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "pfvf_frame": pfvf_frame,
            }
        )
        parsed_usr = json.loads(user_prompt)
        role = parsed_usr.get("task_role", "")
        if role == "operator_diagnosis":
            return {
                "ai_visual_diagnosis_ru": (
                    "На скриншоте открыт экран «Choose sign-in method» с кнопками "
                    "«Enterprise Passkey» и «Continue with Email», поле email_input скрыто."
                ),
                "operator_question_ru": (
                    "Какую кнопку нужно нажать на экране выбора входа, чтобы открыть поле Email?"
                ),
            }
        # First healing call tries tapping Enterprise Passkey (which doesn't reveal email),
        # second healing call escalates to human operator!
        healing_calls = [
            c for c in self.calls if '"task_role": "supervisor_advisor"' in c["user_prompt"]
        ]
        if len(healing_calls) == 1:
            return {
                "action": "tap_element_and_retry",
                "target_text": "Enterprise Passkey",
                "reason": "Пробую раскрыть форму через кнопку Enterprise Passkey",
            }
        return {
            "action": "escalate_human",
            "reason": "Самостоятельная попытка не открыла поле email_input — спрашиваю оператора",
        }


def test_operator_guidance_compiler_blocks_captcha_delegation() -> None:
    blocked = compile_operator_guidance(
        operator_guidance="Нажми чекбокс «Я не робот» (recaptcha-anchor)",
        service_domain="portal.example.com",
    )
    assert blocked.blocked_security_widget is True
    assert len(blocked.prerequisite_presets) == 0


@pytest.mark.asyncio
async def test_screenshot_ai_first_then_wrong_vs_right_operator_advice_verification_and_memory(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    doc_vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "docs")
    proc_mem = ServiceProceduralMemory(dsn=dsn, schema=schema)
    preset_vault = ActionPresetVault(dsn=dsn, schema=schema)
    incident_store = IncidentStore()

    driver = _OperatorTeachingDriver(device_id="teach-pixel-01")
    registry = DeviceRegistry()
    registry.register(driver)

    ai_client = _UnsureAfterAttemptAiClient()
    mod_ctrl = RuntimeModuleController(
        ai_configured=True,
        ai_model="grok-4.7",
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
        ai_vision_enabled=True,
    )
    advisor = AiSupervisorAdvisor(
        client=ai_client,
        module_controller=mod_ctrl,
    )
    run_mgr = RunManager(
        registry=registry,
        incident_store=incident_store,
        incident_advisor=advisor,
        module_controller=mod_ctrl,
        preset_vault=preset_vault,
        service_doc_vault=doc_vault,
        procedural_memory=proc_mem,
        delay_scale=0.0,
    )

    scen = parse_scenario_text(
        json.dumps(
            {
                "id": "portal_login_teach",
                "name": "Вход на portal.example.com",
                "steps": [
                    {
                        "id": "open_portal",
                        "title": "Открыть портал",
                        "action": "launch_app",
                        "package": "com.android.chrome",
                        "screen_hint": "https://portal.example.com/auth",
                        "service_domain": "portal.example.com",
                    },
                    {
                        "id": "type_email",
                        "title": "Ввести Email",
                        "action": "human_type",
                        "service_domain": "portal.example.com",
                        "timeout_ms": 120,
                        "selector": {"resource_id": "email_input"},
                        "text": "operator.taught@example.com",
                    },
                ],
            }
        )
    )

    try:
        st = await run_mgr.start_run(
            "teach-pixel-01",
            scen,
            pause_on_error=True,
        )

        # Wait until AI captures screenshot, tries self-solve first, and pauses to ask Operator
        for _ in range(80):
            cur = run_mgr.get_run(st.run_id)
            if cur is not None and cur.status == "paused_operator":
                break
            await asyncio.sleep(0.03)

        paused = run_mgr.get_run(st.run_id)
        assert paused is not None
        assert paused.status == "paused_operator"
        assert paused.active_incident_id is not None

        # Verify 100% cached foundation prompt + PFVF screenshot were sent to AI first!
        foundation = load_universal_cached_foundation()
        assert len(ai_client.calls) >= 2
        assert all(c["system_prompt"] == foundation.system_prompt for c in ai_client.calls)
        assert any(c["pfvf_frame"] is not None for c in ai_client.calls)

        inc = incident_store.get_incident(paused.active_incident_id)
        assert inc is not None
        assert inc.screenshot_captured is True
        assert len(inc.screenshot_digest) == 16
        assert len(inc.ai_attempted_actions) >= 1
        assert "Continue with Email" in inc.ai_visual_diagnosis_ru
        assert "?" in inc.operator_question_ru

        # STEP A: Operator gives WRONG advice -> agent replays & double-checks -> FAILS ->
        # MUST NOT save wrong advice to permanent memory and MUST re-pause for operator!
        await run_mgr.resolve_run(
            st.run_id,
            decision="retry_step",
            operator_guidance='Нажми кнопку "Несуществующая кнопка входа"',
        )
        for _ in range(80):
            cur = run_mgr.get_run(st.run_id)
            if cur is not None and cur.status == "paused_operator":
                break
            await asyncio.sleep(0.03)

        re_paused = run_mgr.get_run(st.run_id)
        assert re_paused is not None
        assert re_paused.status == "paused_operator"
        assert proc_mem.recall_procedure("portal.example.com", "login") is None
        doc_mid = doc_vault.get_service_doc("portal.example.com")
        assert doc_mid is not None
        assert doc_mid.operator_notes_ru == []

        # STEP B: Operator gives RIGHT advice -> agent replays «Continue with Email»,
        # double-checks `type_email` succeeds -> commits `operator_verified` to permanent memory!
        await run_mgr.resolve_run(
            st.run_id,
            decision="retry_step",
            operator_guidance='Нажми кнопку "Continue with Email"',
        )
        final_st = await run_mgr.wait_for_run(st.run_id, timeout_sec=5.0)
        assert final_st.status == "completed", final_st.error_message
        assert driver.typed_email == "operator.taught@example.com"

        # Permanent service memory now contains the verified operator rule!
        learned_proc = proc_mem.recall_procedure("portal.example.com", "login")
        assert learned_proc is not None
        assert learned_proc.source == "operator_verified"
        assert any(
            "Continue with Email" in json.dumps(p.params, ensure_ascii=False)
            for p in learned_proc.presets
        )
        doc_after = doc_vault.get_service_doc("portal.example.com")
        assert doc_after is not None
        assert doc_after.trust_status == "verified"
        assert any("Continue with Email" in n for n in doc_after.operator_notes_ru)
    finally:
        preset_vault.close()
        proc_mem.close()
        doc_vault.close()


def test_rest_api_resolve_with_operator_guidance_endpoint(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    doc_vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "docs")
    proc_mem = ServiceProceduralMemory(dsn=dsn, schema=schema)
    driver = _OperatorTeachingDriver(device_id="api-teach-01")
    registry = DeviceRegistry()
    registry.register(driver)

    app = create_app(
        settings=CoreSettings(database_url="", ai_api_key=""),
        registry=registry,
        service_doc_vault=doc_vault,
        procedural_memory=proc_mem,
        scenarios_dir=tmp_path / "scenarios",
    )
    try:
        with TestClient(app) as client:
            start_resp = client.post(
                "/api/runs",
                json={
                    "device_id": "api-teach-01",
                    "delay_scale": 0.0,
                    "pause_on_error": True,
                    "raw_scenario_text": json.dumps(
                        {
                            "id": "api_teach_scen",
                            "name": "Вход на portal.example.com",
                            "steps": [
                                {
                                    "id": "type_email",
                                    "title": "Ввести Email",
                                    "action": "human_type",
                                    "service_domain": "portal.example.com",
                                    "timeout_ms": 100,
                                    "selector": {"resource_id": "email_input"},
                                    "text": "rest.taught@example.com",
                                }
                            ],
                        }
                    ),
                },
            )
            assert start_resp.status_code == 200
            run_id = start_resp.json()["run_id"]

            import time as _t

            for _ in range(60):
                st_r = client.get(f"/api/runs/{run_id}").json()
                if st_r["status"] == "paused_operator":
                    break
                _t.sleep(0.03)

            res_resp = client.post(
                f"/api/runs/{run_id}/resolve",
                json={
                    "decision": "retry_step",
                    "operator_guidance": 'Нажми "Continue with Email"',
                },
            )
            assert res_resp.status_code == 200

            for _ in range(60):
                st_r = client.get(f"/api/runs/{run_id}").json()
                if st_r["status"] in ("completed", "failed"):
                    break
                _t.sleep(0.03)

            final_r = client.get(f"/api/runs/{run_id}").json()
            assert final_r["status"] == "completed"
            recalled = proc_mem.recall_procedure("portal.example.com", "login")
            assert recalled is not None
            assert recalled.source == "operator_verified"
    finally:
        proc_mem.close()
        doc_vault.close()
