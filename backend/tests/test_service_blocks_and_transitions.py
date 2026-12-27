"""TDD tests for Scratch Service Blocks, Graph extraction, and Live Transition/AI telemetry."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.api.app import create_app
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    ScreenHierarchyPayload,
    ScreenInfo,
    SystemKeyName,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
)
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
    extract_scenario_graph,
)
from phonefarm.engine.incidents import (
    AiBranchOutcome,
    HybridSupervisorAdvisor,
    IncidentAdvice,
    ScenarioIncident,
)
from phonefarm.engine.runner import RunManager


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-1", status="ok", duration_ms=4)


class _AlreadyLoggedInWebDriver(DeviceDriver):
    """Simulates Chrome on Pixel 10a when user is ALREADY signed into automationexercise.com."""

    def __init__(self, device_id: str = "pixel10a-auth-test") -> None:
        info = DeviceHelloPayload(
            model="Pixel 10a",
            android_version="17",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap", "ui_hierarchy"],
            root_provider="KernelSU-Next+SUSFS",
            battery_level=80,
            current_package="com.android.chrome",
        )
        super().__init__(device_id=device_id, driver_kind="physical", hello=info)
        self.logged_in = True
        self.visited_urls: list[str] = []
        self.typed_texts: list[str] = []
        self.tapped_points: list[tuple[float, float]] = []

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.visited_urls.append(screen_hint)
        if "/logout" in screen_hint:
            self.logged_in = False
        return _ok_ack()

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        self.tapped_points.append((pt.x, pt.y))
        if not self.logged_in and 100 <= pt.x <= 560 and 1150 <= pt.y <= 1320:
            self.logged_in = True
        return _ok_ack()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        self.typed_texts.append("".join(e.char for e in sequence.keystrokes))
        return _ok_ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        if self.logged_in:
            return ScreenHierarchyPayload(
                package_name="com.android.chrome",
                activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
                nodes=[
                    UiNode(
                        node_id="hdr",
                        class_name="android.widget.TextView",
                        text="Automation Exercise",
                        bounds=UiBounds(left=40, top=160, right=640, bottom=240),
                    ),
                    UiNode(
                        node_id="logout_link",
                        class_name="android.widget.TextView",
                        text="Logout",
                        clickable=True,
                        bounds=UiBounds(left=420, top=260, right=620, bottom=330),
                    ),
                    UiNode(
                        node_id="user_badge",
                        class_name="android.widget.TextView",
                        text="Logged in as Alexey",
                        bounds=UiBounds(left=640, top=260, right=1020, bottom=330),
                    ),
                ],
            )
        return ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
            nodes=[
                UiNode(
                    node_id="hdr_login",
                    class_name="android.widget.TextView",
                    text="Automation Exercise - Signup / Login",
                    bounds=UiBounds(left=40, top=160, right=820, bottom=240),
                ),
                UiNode(
                    node_id="form_hdr",
                    class_name="android.widget.TextView",
                    text="Login to your account",
                    bounds=UiBounds(left=80, top=520, right=720, bottom=600),
                ),
                UiNode(
                    node_id="email_in",
                    class_name="android.widget.EditText",
                    resource_id="login-email",
                    content_desc="Email Address",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=680, right=980, bottom=790),
                ),
                UiNode(
                    node_id="pass_in",
                    class_name="android.widget.EditText",
                    resource_id="login-password",
                    content_desc="Password",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=840, right=980, bottom=950),
                ),
                UiNode(
                    node_id="login_btn",
                    class_name="android.widget.Button",
                    resource_id="login-button",
                    text="Login",
                    clickable=True,
                    bounds=UiBounds(left=120, top=1180, right=520, bottom=1290),
                ),
            ],
        )

    async def reset_state(self) -> AckResponsePayload:
        return _ok_ack()

    async def close(self) -> None:
        return None


class _StubAiBranchAdvisor(HybridSupervisorAdvisor):
    """Deterministic stub for HybridSupervisorAdvisor verifying AI branch telemetry."""

    async def advise(self, incident: ScenarioIncident) -> IncidentAdvice:
        return IncidentAdvice(action="escalate_human", reason="human")

    async def advise_with_context(
        self,
        incident: ScenarioIncident,
        *,
        allowed_step_ids: list[str] | None = None,
        pfvf_frame: bytes | None = None,
    ) -> IncidentAdvice:
        return IncidentAdvice(action="escalate_human", reason="human")

    async def choose_branch(
        self,
        *,
        step_id: str,
        goal: str,
        branches: dict[str, str],
        visible_elements: list[str],
        screen_package: str = "",
        screen_activity: str = "",
        pfvf_frame: bytes | None = None,
    ) -> AiBranchOutcome:
        if any("Logout" in el or "Logged in as" in el for el in visible_elements):
            key = "active_session"
            return AiBranchOutcome(
                used_ai=True,
                branch_key=key,
                target_step_id=branches[key],
                reason="На экране обнаружена активная сессия (Logout / Logged in as)",
                latency_ms=412,
            )
        key = "login_form"
        return AiBranchOutcome(
            used_ai=True,
            branch_key=key,
            target_step_id=branches[key],
            reason="На экране открыта форма входа с полями Email и Password",
            latency_ms=385,
        )


def test_service_registry_exposes_services_and_intent_mappings() -> None:
    registry = ServiceRegistry.load_default()
    services = registry.list_services()
    service_ids = {s.id for s in services}
    assert {
        "adaptive_web_login",
        "automationexercise",
        "google_account",
        "google_search",
        "google_recaptcha_demo",
        "fossify_notes",
        "android_settings",
    } <= service_ids

    login_services = registry.find_services_by_intent("login")
    login_ids = {s.id for s in login_services}
    assert {"adaptive_web_login", "automationexercise", "google_account"} <= login_ids

    ae = registry.get_service("automationexercise")
    assert ae is not None
    login_act = ae.get_action("login")
    assert login_act is not None
    assert login_act.supports_session_policy is True
    assert login_act.default_session_policy == "relogin"
    assert login_act.supports_ai_branch is True


def test_compile_scratch_pipeline_chains_multiple_services_and_extracts_full_graph() -> None:
    registry = ServiceRegistry.load_default()
    req = BlockCompileRequest(
        id="custom_scratch_combo",
        name="Сборка: Вход на сайт + Поиск в Google",
        description="Сценарий, собранный из Scratch-блоков разных сервисов",
        blocks=[
            PipelineBlock(
                block_id="b1_login",
                kind="service_action",
                service_id="automationexercise",
                action_id="login",
                session_policy="relogin",
                ai_enabled=True,
                params={
                    "email": "phonefarm.verified.20261220@mailinator.com",
                    "password": "PfLive!Pass2026",
                },
            ),
            PipelineBlock(
                block_id="b2_search",
                kind="service_action",
                service_id="google_search",
                action_id="search",
                params={"query": "PhoneFarm Scratch Граф"},
            ),
        ],
    )
    compiled = compile_block_pipeline(req, registry=registry)
    assert compiled.scenario.schema_version == "1.4"
    assert compiled.scenario.blocks is not None
    assert len(compiled.scenario.blocks) == 2

    graph = extract_scenario_graph(compiled.scenario)
    edge_kinds = {e.kind for e in graph.edges}
    assert "ai_branch" in edge_kinds
    assert "ai_fallback" in edge_kinds
    assert "branch_match" in edge_kinds
    assert "branch_default" in edge_kinds
    assert any(n.id == "__complete__" for n in graph.nodes)

    b2_steps = [s.id for s in compiled.scenario.steps if s.block_id == "b2_search"]
    assert len(b2_steps) >= 3
    b2_entry = b2_steps[0]
    assert any(
        e.from_step_id.startswith("b1_login") and e.to_step_id == b2_entry for e in graph.edges
    )


async def test_login_block_handles_active_session_and_emits_transitions() -> None:
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="test_relogin_when_active",
            name="Тест повторного входа при активной сессии",
            blocks=[
                PipelineBlock(
                    block_id="b1_ae_login",
                    kind="service_action",
                    service_id="automationexercise",
                    action_id="login",
                    session_policy="relogin",
                    ai_enabled=True,
                    params={
                        "email": "phonefarm.verified.20261220@mailinator.com",
                        "password": "PfLive!Pass2026",
                    },
                )
            ],
        ),
        registry=svc_reg,
    )

    dev_reg = DeviceRegistry()
    driver = _AlreadyLoggedInWebDriver()
    dev_reg.register(driver)
    events_q = dev_reg.subscribe_events()

    mod_ctrl = RuntimeModuleController(
        ai_configured=True,
        ai_model="grok-4.7",
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
    )
    run_mgr = RunManager(
        registry=dev_reg,
        incident_advisor=_StubAiBranchAdvisor(),
        module_controller=mod_ctrl,
    )

    state = await run_mgr.start_run(
        device_id=driver.device_id,
        scenario=compiled.scenario,
        delay_scale=0.0,
    )
    final = await run_mgr.wait_for_run(state.run_id, timeout_sec=10.0)
    assert final.status == "completed", final.error_message

    assert any("/logout" in u for u in driver.visited_urls)
    assert "phonefarm.verified.20261220@mailinator.com" in driver.typed_texts
    assert "PfLive!Pass2026" in driver.typed_texts

    assert len(final.ai_decisions) == 1
    assert final.ai_decisions[0].used_ai is True
    assert final.ai_decisions[0].chosen_branch == "active_session"
    assert final.ai_decisions[0].latency_ms == 412
    assert any(t.transition_kind == "ai_branch" for t in final.transitions)
    assert any(t.to_step_id == "__complete__" for t in final.transitions)

    ws_events: list[dict[str, Any]] = []
    while not events_q.empty():
        ws_events.append(events_q.get_nowait())
    assert any(e.get("event") == "run.step.transition" for e in ws_events)
    assert any(e.get("event") == "run.ai.decision" for e in ws_events)


async def test_rest_api_services_and_compile_endpoints_and_clean_4_blueprints() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    app = create_app(scenarios_dir=repo_root / "scenarios")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        svc_resp = await client.get("/api/services")
        assert svc_resp.status_code == 200
        svcs = svc_resp.json()
        assert len(svcs) >= 7

        comp_resp = await client.post(
            "/api/blocks/compile",
            json={
                "id": "api_compiled_flow",
                "name": "API Сборка",
                "blocks": [
                    {
                        "block_id": "blk_1",
                        "kind": "service_action",
                        "service_id": "automationexercise",
                        "action_id": "login",
                        "session_policy": "skip_if_active",
                        "ai_enabled": False,
                        "params": {},
                    }
                ],
            },
        )
        assert comp_resp.status_code == 200
        body = comp_resp.json()
        assert "raw_text" in body
        assert "graph" in body
        assert len(body["graph"]["nodes"]) >= 5
        assert len(body["graph"]["edges"]) >= 5

        scens_resp = await client.get("/api/scenarios")
        assert scens_resp.status_code == 200
        scens = scens_resp.json()
        assert len(scens) >= 4
