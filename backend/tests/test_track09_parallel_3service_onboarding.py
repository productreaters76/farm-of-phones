"""TDD tests for Task 2 (Track 09):
1. Unified `adaptive_web_register` JSON block & `OnboardingPersona` credential pre-persistence
   in `EntityVaultDB` across `google.com`, `ya.ru`, and `proton.me`, including `skip_if_active`
   fast session reuse and strict HITL `paused_operator` handoff on security/OTP gates.
2. Parallel 3-service closed-loop calibration engine (`ParallelServiceCalibrationEngine`) running
   `google.com`, `ya.ru`, and `proton.me` concurrently in 3 parallel worker processes for
   STRICTLY 10 iterations, recording successes and failures in `LlmExperienceStore`, feeding
   problems back to the start of the loop, rejecting regressive patches via
   `MonotonicImprovementRatchet`, and achieving monotonic improvement up to `1.0` (`3/3`).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from phonefarm.ai.experience import LlmExperienceStore
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.config import CoreSettings
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.entity_vault import EntityVaultDB, OnboardingPersona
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
    JsonBlockCatalog,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.engine.incidents import IncidentStore
from phonefarm.engine.parallel_calibration import ParallelServiceCalibrationEngine
from phonefarm.engine.runner import RunManager


def _ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-09", status="ok", duration_ms=2)


class _OnboardingMockDriver(DeviceDriver):
    def __init__(self, device_id: str = "pixel10a-09") -> None:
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
async def test_onboarding_persona_vault_presave_and_adaptive_register_hitl_and_skip_active(
    tmp_path: Path,
) -> None:
    vault = EntityVaultDB(
        tmp_path / "entities_09.db",
        domain_profiles_path=tmp_path / "domain_profiles.json",
    )
    persona = OnboardingPersona(
        first_name="Алексей",
        last_name="Смирнов",
        username_seed="alexey.assist.2026",
    )

    for domain, expected_suffix in (
        ("google.com", "@gmail.com"),
        ("ya.ru", "@yandex.ru"),
        ("proton.me", "@proton.me"),
    ):
        cred = vault.prepare_onboarding_credentials(
            device_id="67031JEA321773",
            service_domain=domain,
            persona=persona,
        )
        assert cred.login.endswith(expected_suffix)
        assert len(cred.password) >= 12
        assert cred.extra_fields["onboarding_status"] == "pending_verification"

    verified_google = vault.mark_onboarding_verified("67031JEA321773", "google.com")
    assert verified_google is not None
    assert verified_google.extra_fields["onboarding_status"] == "verified"

    block_cat = JsonBlockCatalog.load_default()
    assert block_cat.get_block("adaptive_web_register") is not None

    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="test_proton_register",
            name="Proton Assistive Register",
            blocks=[
                PipelineBlock(
                    block_id="reg_p1",
                    kind="service_action",
                    service_id="adaptive_web_register",
                    action_id="adaptive_register",
                    session_policy="skip_if_active",
                    params={
                        "register_url": "https://account.proton.me/mail/signup",
                        "first_name": persona.first_name,
                        "last_name": persona.last_name,
                        "username": "alexey.assist.2026",
                        "password": "PfAssist!Password2026",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=vault,
    )

    # 1. Verify skip_if_active fast path when Proton session is already active (`Inbox` visible)
    reg = DeviceRegistry()
    driver = _OnboardingMockDriver()
    driver.nodes = [
        UiNode(
            node_id="url",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/url_bar",
            text="https://mail.proton.me/u/0/inbox",
            bounds=UiBounds(left=80, top=80, right=1000, bottom=150),
        ),
        UiNode(
            node_id="inbox_hdr",
            class_name="android.widget.TextView",
            text="Inbox",
            bounds=UiBounds(left=60, top=220, right=500, bottom=320),
        ),
    ]
    reg.register(driver)

    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        entity_vault=vault,
        delay_scale=0.0,
    )
    run_skip = await manager.start_run(driver.device_id, compiled.scenario)
    done_skip = await manager.wait_for_run(run_skip.run_id, timeout_sec=4.0)
    assert done_skip.status == "completed"
    assert driver.typed_texts == []

    # 2. Verify full registration pauses cleanly at HITL (`paused_operator`) on verification gate
    username_node = UiNode(
        node_id="u_in",
        class_name="android.widget.EditText",
        resource_id="username",
        text="",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=80, top=500, right=1000, bottom=610),
    )
    pwd_node = UiNode(
        node_id="p_in",
        class_name="android.widget.EditText",
        resource_id="password",
        text="",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=80, top=650, right=1000, bottom=760),
    )
    pwd2_node = UiNode(
        node_id="p2_in",
        class_name="android.widget.EditText",
        resource_id="repeat-password",
        text="",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=80, top=800, right=1000, bottom=910),
    )
    submit_btn = UiNode(
        node_id="sub_btn",
        class_name="android.widget.Button",
        text="Create account",
        clickable=True,
        bounds=UiBounds(left=80, top=980, right=1000, bottom=1100),
    )
    url_node = UiNode(
        node_id="url",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text="https://account.proton.me/mail/signup",
        bounds=UiBounds(left=80, top=80, right=1000, bottom=150),
    )
    driver.nodes = [url_node, username_node, pwd_node, pwd2_node, submit_btn]

    def _on_type(val: str) -> None:
        if "alexey" in val:
            username_node.text = val
        elif not pwd_node.text:
            pwd_node.text = "•" * len(val)
        else:
            pwd2_node.text = "•" * len(val)

    def _on_tap(_x: float, y: float) -> None:
        if y >= 950:
            # Transition to Human Verification gate -> must hit clean `paused_operator`!
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="hv_gate",
                    class_name="android.widget.TextView",
                    text="Verify you are human",
                    bounds=UiBounds(left=80, top=400, right=1000, bottom=520),
                ),
            ]

    driver.on_type = _on_type
    driver.on_tap = _on_tap

    run_full = await manager.start_run(driver.device_id, compiled.scenario)
    for _ in range(80):
        cur = manager.get_run(run_full.run_id)
        if cur is not None and cur.status == "paused_operator":
            break
        await asyncio.sleep(0.02)

    paused = manager.get_run(run_full.run_id)
    assert paused is not None
    assert paused.status == "paused_operator"

    # Simulate human operator completing verification in Dashboard UI and clicking Resume
    driver.nodes = [
        UiNode(
            node_id="url_done",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/url_bar",
            text="https://mail.proton.me/u/0/inbox",
            bounds=UiBounds(left=80, top=80, right=1000, bottom=150),
        ),
        UiNode(
            node_id="inbox_ready",
            class_name="android.widget.TextView",
            text="Inbox",
            bounds=UiBounds(left=60, top=220, right=500, bottom=320),
        ),
    ]
    await manager.resume_run(run_full.run_id)
    done_full = await manager.wait_for_run(run_full.run_id, timeout_sec=4.0)
    assert done_full.status == "completed"


@pytest.mark.asyncio
async def test_parallel_3service_10_iterations_self_learning_and_monotonic_ratchet(
    tmp_path: Path,
) -> None:
    vault_path = tmp_path / "cal_entities.db"
    profiles_path = tmp_path / "cal_domain_profiles.json"
    exp_path = tmp_path / "cal_experience.db"

    # Deliberately inject a regressive/broken suggestion on iteration 4 for one call to verify
    # that `MonotonicImprovementRatchet` rolls back regressions and records failures!
    call_counter = 0

    class _SelfLearningCalibrationAiClient:
        async def complete_json(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            pfvf_frame: bytes | None = None,
        ) -> dict[str, Any]:
            nonlocal call_counter
            _ = (system_prompt, pfvf_frame)
            call_counter += 1
            if call_counter == 4 and "google.com" in user_prompt:
                # Deliberate bad selector hypothesis -> must be caught, rolled back & blacklisted!
                return {
                    "patches": [
                        {
                            "service_domain": "google.com",
                            "step_suffix": "tap_entry_register",
                            "selector": {"resource_id": "regressive-broken-selector-id"},
                            "reason": "Проверка отката регрессионной гипотезы",
                        }
                    ]
                }
            # Return empty so closed-loop analyzer + LLM memory synthesizes verified fix
            return {"patches": [], "use_deterministic_synthesis": True}

    engine = ParallelServiceCalibrationEngine(
        vault_db_path=vault_path,
        domain_profiles_path=profiles_path,
        experience_db_path=exp_path,
        ai_client=_SelfLearningCalibrationAiClient(),
        strict_iterations=10,
        max_workers=3,
    )
    report = await engine.run_calibration()

    # 1. Strictly 10 iterations executed across all 3 services (`google.com`, `ya.ru`, `proton.me`)
    assert len(report.iterations) == 10
    assert set(report.target_services) == {"google.com", "ya.ru", "proton.me"}

    # 2. Verify true multi-process execution (distinct worker PIDs observed)
    all_pids = {
        svc_res.worker_pid
        for it in report.iterations
        for svc_res in it.services.values()
        if svc_res.worker_pid > 0
    }
    assert len(all_pids) >= 2

    # 3. Strictly monotonic non-decreasing effective_score across all 10 iterations!
    scores = [it.effective_score for it in report.iterations]
    for idx in range(1, len(scores)):
        assert scores[idx] >= scores[idx - 1] - 1e-9, (
            f"Нарушена монотонность на шаге {idx + 1}: {scores}"
        )
    assert scores[-1] > scores[0]
    assert scores[-1] == pytest.approx(1.0)

    # 4. Final iteration passes 3/3 services including HITL boundary & skip_if_active
    final_it = report.iterations[-1]
    for dom in ("google.com", "ya.ru", "proton.me"):
        assert final_it.services[dom].passed is True
        assert final_it.services[dom].hitl_clean_handoff is True
        assert final_it.services[dom].session_skip_verified is True

    # 5. Experience memory recorded BOTH failures and successes for LLM self-learning
    exp_store = LlmExperienceStore(exp_path)
    summary = exp_store.summary()
    assert summary.total_failures > 0
    assert summary.total_successes > 0
    for dom in ("google.com", "ya.ru", "proton.me"):
        assert dom in summary.by_domain
        assert summary.by_domain[dom].successes > 0
    exp_store.close()
