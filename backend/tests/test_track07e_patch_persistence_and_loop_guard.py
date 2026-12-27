"""TDD tests for Task 1 (Track 07.E):
1. `LlmExperienceStore` + `MonotonicImprovementRatchet`: records successes and failures in
   SQLite WAL, injects `verified_successes` & `forbidden_failures` into `AiSupervisorAdvisor`
   prompts, rejects known-failed selectors, and ensures `effective[k] >= effective[k-1]`.
2. Verified Selector Patch Persistence & Rollback: successful `patch_step_and_retry` transitions
   override status to `"persisted"`, writes `step_overrides` into `EntityVaultDB`, and next
   compilation uses the learned selector with 0 AI calls; failed patches roll back cleanly.
3. Proactive `Stuck Screen / Loop Guard` (`compute_screen_signature`): stops repeated healing
   attempts on an unchanged stuck screen without burning extra LLM quota.
4. `Post-Type Field Verification` (`verify_text_applied=True`): retries focus + typing once when
   an editable `EditText` stays empty after initial keystrokes, while accepting masked password.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.experience import LlmExperienceStore, MonotonicImprovementRatchet
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.entity_vault import EntityVaultDB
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
from phonefarm.domain.scenario import parse_scenario_text
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.engine.incidents import (
    IncidentStore,
    ScenarioIncident,
    compute_screen_signature,
)
from phonefarm.engine.runner import RunManager


def _ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-07e", status="ok", duration_ms=2)


class _ConfigurableMockDriver(DeviceDriver):
    def __init__(self, device_id: str = "pixel10a-07e") -> None:
        hello = DeviceHelloPayload(
            model="Pixel 10a",
            android_version="17",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap", "ui_hierarchy"],
            root_provider="KernelSU-Next+SUSFS",
            battery_level=80,
            current_package="com.android.chrome",
        )
        super().__init__(device_id=device_id, driver_kind="physical", hello=hello)
        self.nodes: list[UiNode] = []
        self.typed_texts: list[str] = []
        self.tapped_points: list[tuple[float, float]] = []
        self.on_tap: Any = None
        self.on_type: Any = None

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        _ = (package, screen_hint)
        return _ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        snap = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
            nodes=list(self.nodes),
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        self.tapped_points.append((pt.x, pt.y))
        if self.on_tap is not None:
            self.on_tap(pt.x, pt.y)
        return _ack()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        if self.on_type is not None:
            self.on_type(text)
        return _ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        _ = key
        return _ack()

    async def reset_state(self) -> AckResponsePayload:
        self.nodes.clear()
        return _ack()

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_experience_store_prompt_injection_known_bad_rejection_and_monotonic_ratchet(
    tmp_path: Path,
) -> None:
    store = LlmExperienceStore(tmp_path / "ai_experience.db")
    store.record_outcome(
        service_domain="ya.ru",
        step_suffix="tap_next",
        action_kind="patch_step_and_retry",
        outcome="failure",
        selector={"resource_id": "broken-ghost-btn"},
        screen_signature="sig-ya-1",
        detail_ru="Кнопка broken-ghost-btn отсутствует и не кликабельна",
        iteration=1,
    )
    store.record_outcome(
        service_domain="ya.ru",
        step_suffix="tap_next",
        action_kind="patch_step_and_retry",
        outcome="success",
        selector={"resource_id": "passp:sign-in"},
        screen_signature="sig-ya-1",
        detail_ru="Успешный переход ко вводу пароля Яндекс ID",
        iteration=2,
    )

    summary = store.summary()
    assert summary.total_records == 2
    assert summary.total_successes == 1
    assert summary.total_failures == 1
    assert store.is_selector_known_failed("ya.ru", "tap_next", {"resource_id": "broken-ghost-btn"})
    assert not store.is_selector_known_failed("ya.ru", "tap_next", {"resource_id": "passp:sign-in"})

    captured_prompts: list[dict[str, Any]] = []

    class _InspectingAiClient:
        def __init__(self, reply: dict[str, Any]) -> None:
            self.reply = reply

        async def complete_json(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            pfvf_frame: bytes | None = None,
        ) -> dict[str, Any]:
            _ = (system_prompt, pfvf_frame)
            captured_prompts.append(json.loads(user_prompt))
            return self.reply

    settings = CoreSettings(ai_api_key="test-key-07e", ai_model="grok-4.7")
    modules = RuntimeModuleController.from_settings(settings)

    bad_client = _InspectingAiClient(
        {
            "action": "patch_step_and_retry",
            "patched_selector": {"resource_id": "broken-ghost-btn"},
            "reason": "Попытка старого провального селектора",
        }
    )
    advisor = AiSupervisorAdvisor(
        client=bad_client,
        module_controller=modules,
        experience_store=store,
    )
    inc = ScenarioIncident(
        incident_id="inc-exp-1",
        created_at_ms=1700000000000,
        run_id="run-exp-1",
        device_id="pixel10a-07e",
        scenario_id="sc-ya",
        scenario_name="Yandex Test",
        step_index=2,
        total_steps=4,
        step_id="b2_ya__tap_next",
        step_action="human_tap",
        error_type="TimeoutError",
        error_message="Element not found",
        screen_package="com.android.chrome",
        service_domain="ya.ru",
        current_url_bar="https://passport.yandex.ru/auth",
        visible_elements_sample=['[Button] id=passp:sign-in «Продолжить» @(540,1100)'],
    )
    advice = await advisor.advise_with_context(inc)
    assert len(captured_prompts) == 1
    mem = captured_prompts[0]["experience_memory"]
    assert len(mem["verified_successes"]) == 1
    assert len(mem["forbidden_failures"]) == 1
    assert advice.action != "patch_step_and_retry"

    ratchet = MonotonicImprovementRatchet()
    d1 = ratchet.evaluate(iteration=1, candidate_score=0.45, state_snapshot={"v": 1})
    assert d1.accepted is True
    assert d1.effective_score == pytest.approx(0.45)

    d2 = ratchet.evaluate(iteration=2, candidate_score=0.30, state_snapshot={"v": 2})
    assert d2.accepted is False
    assert d2.rolled_back is True
    assert d2.effective_score == pytest.approx(0.45)
    assert d2.active_snapshot == {"v": 1}

    d3 = ratchet.evaluate(iteration=3, candidate_score=0.80, state_snapshot={"v": 3})
    assert d3.accepted is True
    assert d3.effective_score == pytest.approx(0.80)
    assert d3.active_snapshot == {"v": 3}


@pytest.mark.asyncio
async def test_verified_patch_persists_to_domain_profile_and_failed_patch_rolls_back(
    tmp_path: Path,
) -> None:
    vault = EntityVaultDB(
        tmp_path / "entities.db",
        domain_profiles_path=tmp_path / "domain_profiles.json",
    )
    exp_store = LlmExperienceStore(tmp_path / "experience.db")
    reg = DeviceRegistry()
    driver = _ConfigurableMockDriver()
    driver.nodes = [
        UiNode(
            node_id="url",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/url_bar",
            text="https://passport.yandex.ru/auth",
            bounds=UiBounds(left=80, top=80, right=1000, bottom=150),
        ),
        UiNode(
            node_id="btn_ya_new",
            class_name="android.widget.Button",
            resource_id="ya-continue-v2",
            text="Продолжить вход",
            clickable=True,
            bounds=UiBounds(left=120, top=900, right=960, bottom=1040),
        ),
    ]
    reg.register(driver)

    calls = 0

    class _PatchingAiClient:
        async def complete_json(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            pfvf_frame: bytes | None = None,
        ) -> dict[str, Any]:
            nonlocal calls
            _ = (system_prompt, user_prompt, pfvf_frame)
            calls += 1
            if calls == 1:
                return {
                    "action": "patch_step_and_retry",
                    "patched_selector": {"resource_id": "non-existent-btn"},
                    "reason": "Первая гипотеза селектора",
                }
            return {
                "action": "patch_step_and_retry",
                "patched_selector": {"resource_id": "ya-continue-v2"},
                "reason": "Точный селектор кнопки Яндекс ID v2",
            }

    settings = CoreSettings(ai_api_key="test-key-07e", ai_model="grok-4.7")
    modules = RuntimeModuleController.from_settings(settings)
    advisor = AiSupervisorAdvisor(
        client=_PatchingAiClient(),
        module_controller=modules,
        experience_store=exp_store,
    )
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        incident_advisor=advisor,
        module_controller=modules,
        entity_vault=vault,
        experience_store=exp_store,
        delay_scale=0.0,
    )

    scenario = parse_scenario_text(
        """
schema_version: "1.4"
id: test_patch_persist_yandex
name: "Test Verified Patch Persistence"
steps:
  - id: b1_ya__tap_next
    title: "Нажать кнопку входа Яндекс ID"
    block_id: b1_ya
    block_title: "Yandex Login"
    service_domain: ya.ru
    action: human_tap
    timeout_ms: 80
    selector:
      resource_id: legacy-missing-btn
"""
    )

    state = await manager.start_run(driver.device_id, scenario)
    final = await manager.wait_for_run(state.run_id, timeout_sec=5.0)
    assert final.status == "completed"

    statuses = [ov.status for ov in final.config_overrides]
    assert "rolled_back" in statuses
    assert "persisted" in statuses

    prof = vault.get_domain_profile("ya.ru")
    assert "tap_next" in prof.step_overrides
    assert prof.step_overrides["tap_next"]["selector"] == {"resource_id": "ya-continue-v2"}

    exp_summary = exp_store.summary()
    assert exp_summary.total_failures >= 1
    assert exp_summary.total_successes >= 1

    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="recompiled_yandex",
            name="Recompiled Yandex",
            blocks=[
                PipelineBlock(
                    block_id="y1",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    params={
                        "login_url": "https://passport.yandex.ru/auth",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "probe@yandex.ru",
                    },
                )
            ],
        ),
        svc_reg,
        entity_vault=vault,
    )
    tap_next_steps = [s for s in compiled.scenario.steps if s.id == "y1__tap_next"]
    assert len(tap_next_steps) == 1
    assert tap_next_steps[0].selector.resource_id == "ya-continue-v2"


@pytest.mark.asyncio
async def test_stuck_screen_loop_guard_stops_unchanged_screen_without_burning_llm_calls(
    tmp_path: Path,
) -> None:
    exp_store = LlmExperienceStore(tmp_path / "loop_exp.db")
    reg = DeviceRegistry()
    driver = _ConfigurableMockDriver()
    driver.nodes = [
        UiNode(
            node_id="url",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/url_bar",
            text="https://accounts.google.com/signup",
            bounds=UiBounds(left=80, top=80, right=1000, bottom=150),
        ),
        UiNode(
            node_id="frozen_banner",
            class_name="android.widget.TextView",
            text="Сервис временно перегружен",
            bounds=UiBounds(left=100, top=600, right=980, bottom=700),
        ),
    ]
    reg.register(driver)

    sig1 = compute_screen_signature(await driver.request_hierarchy())
    sig2 = compute_screen_signature(await driver.request_hierarchy())
    assert sig1 == sig2 and len(sig1) >= 12

    ai_calls = 0

    class _EndlessRetryAiClient:
        async def complete_json(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            pfvf_frame: bytes | None = None,
        ) -> dict[str, Any]:
            nonlocal ai_calls
            _ = (system_prompt, user_prompt, pfvf_frame)
            ai_calls += 1
            return {
                "action": "retry_step",
                "reason": "Подождать и повторить на том же экране",
            }

    settings = CoreSettings(ai_api_key="test-key-07e", ai_model="grok-4.7")
    modules = RuntimeModuleController.from_settings(settings)
    advisor = AiSupervisorAdvisor(
        client=_EndlessRetryAiClient(),
        module_controller=modules,
        experience_store=exp_store,
    )
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        incident_advisor=advisor,
        module_controller=modules,
        experience_store=exp_store,
        delay_scale=0.0,
    )

    scenario = parse_scenario_text(
        """
schema_version: "1.4"
id: test_loop_guard_isolation
name: "Test Stuck Screen Loop Guard"
max_transitions: 40
steps:
  - id: b1_google__wait_missing
    title: "Ожидание поля на зависшем экране"
    block_id: b1_google
    block_title: "Google Signup"
    service_domain: google.com
    fault_policy: isolate_and_continue
    action: wait_for_element
    timeout_ms: 50
    selector:
      resource_id: firstName
  - id: b2_done__check
    title: "Следующий блок после изоляции зацикливания"
    block_id: b2_done
    block_title: "Next Healthy Block"
    action: assert_element
    timeout_ms: 100
    selector:
      text_contains: "Сервис временно перегружен"
"""
    )

    state = await manager.start_run(driver.device_id, scenario)
    final = await manager.wait_for_run(state.run_id, timeout_sec=5.0)
    assert final.status == "completed"
    assert ai_calls == 1
    assert any(
        "Loop Guard" in entry.message or "зациклив" in entry.message.lower()
        for entry in final.logs
    )
    assert final.verification_report is not None
    assert final.verification_report.overall_status == "partial"


@pytest.mark.asyncio
async def test_post_type_field_verification_retries_focus_once_and_api_exposes_experience(
    tmp_path: Path,
) -> None:
    exp_store = LlmExperienceStore(tmp_path / "type_exp.db")
    reg = DeviceRegistry()
    driver = _ConfigurableMockDriver()
    input_node = UiNode(
        node_id="email_input",
        class_name="android.widget.EditText",
        resource_id="identifierId",
        text="",
        content_desc="Email or phone",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=100, top=700, right=980, bottom=820),
    )
    pwd_node = UiNode(
        node_id="pwd_input",
        class_name="android.widget.EditText",
        resource_id="Passwd",
        text="",
        content_desc="Enter your password",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=100, top=900, right=980, bottom=1020),
    )
    driver.nodes = [input_node, pwd_node]

    type_attempt = 0

    def _handle_type(typed_str: str) -> None:
        nonlocal type_attempt
        type_attempt += 1
        if typed_str == "user.assist@gmail.com":
            if type_attempt >= 2:
                input_node.text = typed_str
        else:
            pwd_node.text = "•" * len(typed_str)

    driver.on_type = _handle_type
    reg.register(driver)

    settings = CoreSettings()
    modules = RuntimeModuleController.from_settings(settings)
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=modules,
        experience_store=exp_store,
        delay_scale=0.0,
    )

    scenario = parse_scenario_text(
        """
schema_version: "1.4"
id: test_post_type_check
name: "Test Post-Type Field Verification"
steps:
  - id: type_email
    action: human_type
    selector:
      resource_id: identifierId
    text: "user.assist@gmail.com"
    post_check:
      require_editable: true
      verify_text_applied: true
      settle_ms: 10
  - id: type_pwd
    action: human_type
    selector:
      resource_id: Passwd
    text: "SafePass!2026"
    post_check:
      require_editable: true
      verify_text_applied: true
      settle_ms: 10
"""
    )

    state = await manager.start_run(driver.device_id, scenario)
    final = await manager.wait_for_run(state.run_id, timeout_sec=5.0)
    assert final.status == "completed"
    assert driver.typed_texts == [
        "user.assist@gmail.com",
        "user.assist@gmail.com",
        "SafePass!2026",
    ]

    app = create_app(
        registry=reg,
        run_manager=manager,
        settings=settings,
        module_controller=modules,
        experience_store=exp_store,
    )
    with TestClient(app) as client:
        resp = client.get("/api/ai/experience")
        assert resp.status_code == 200
        body = resp.json()
        assert "total_records" in body
        assert "total_successes" in body
        assert "total_failures" in body
