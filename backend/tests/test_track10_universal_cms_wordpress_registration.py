"""TDD tests for Task 3 (Track 10):
Universal Website & CMS Assistive Registration (`universal_cms_register` / WordPress benchmark):
1. `EntityVaultDB.resolve_preferred_email_for_device` auto-selects the device's verified email
   (`google.com -> ya.ru -> proton.me`) and pre-saves credentials for external CMS sites.
2. Classic WordPress `/wp-login.php?action=register` flow (`user_login`, `user_email`, `wp-submit`,
   email-confirmation banner `Registration complete. Please check your email`) + `skip_if_active`.
3. Extended CMS / WooCommerce flow (optional `reg_password` + GDPR consent checkbox + strict HITL
   `paused_operator` handoff when a security challenge appears).
4. Parallel 3-CMS multi-process closed-loop self-learning calibration across 3 distinct CMS DOMs
   (`wp-classic.example.org`, `wp-shop.example.org`, `cms-portal.example.org`) over strictly 10
   iterations with monotonic non-decreasing score reaching `1.0` (`3/3`).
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
from phonefarm.domain.cms_onboarding_blocks import build_universal_cms_register_steps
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
from phonefarm.engine.cms_calibration import ParallelCmsCalibrationEngine
from phonefarm.engine.incidents import IncidentStore
from phonefarm.engine.runner import RunManager


def _ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-10", status="ok", duration_ms=2)


class _WordPressMockDriver(DeviceDriver):
    def __init__(self, device_id: str = "pixel10a-wp") -> None:
        hello = DeviceHelloPayload(
            model="Pixel 10a",
            android_version="17",
            screen=ScreenInfo(width=1080, height=2424, density_dpi=420),
            capabilities=["uinput_native", "uinput_touch", "gboard_uinput_tap", "ui_hierarchy"],
            root_provider="KernelSU-Next+SUSFS",
            battery_level=84,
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
async def test_wordpress_auto_email_binding_classic_register_and_skip_active(
    tmp_path: Path,
) -> None:
    assert callable(build_universal_cms_register_steps)
    vault = EntityVaultDB(
        tmp_path / "entities_10.db",
        domain_profiles_path=tmp_path / "profiles_10.json",
    )
    persona = OnboardingPersona(
        first_name="Алексей",
        last_name="Смирнов",
        username_seed="alexey.assist.2026",
    )
    vault.prepare_onboarding_credentials(
        device_id="pixel10a-wp",
        service_domain="proton.me",
        persona=persona,
    )
    resolved_email = vault.resolve_preferred_email_for_device("pixel10a-wp")
    assert resolved_email == "alexey.assist.2026@proton.me"

    block_cat = JsonBlockCatalog.load_default()
    assert block_cat.get_block("universal_cms_register") is not None

    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="wp_classic_onboarding",
            name="WordPress Assistive Registration",
            blocks=[
                PipelineBlock(
                    block_id="wp1",
                    kind="service_action",
                    service_id="universal_cms_register",
                    action_id="cms_register",
                    session_policy="skip_if_active",
                    params={
                        "site_url": "https://demo-wp-blog.org/wp-login.php?action=register",
                        "cms_hint": "wordpress",
                        "username": "alexey_wp_2026",
                        "email": "auto",
                        "password": "",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=vault,
    )

    # Verify auto-resolved email from EntityVaultDB was injected & pre-saved for demo-wp-blog.org
    assert compiled.scenario.variables["wp1__email"] == "alexey.assist.2026@proton.me"
    wp_cred = vault.get_credentials("*", "demo-wp-blog.org")
    assert wp_cred is not None
    assert wp_cred.extra_fields.get("registered_email") == "alexey.assist.2026@proton.me"

    reg = DeviceRegistry()
    driver = _WordPressMockDriver()
    reg.register(driver)
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        entity_vault=vault,
        delay_scale=0.0,
    )

    # 1. Active WordPress session (`wp-admin-bar` / `Log out`) -> instant skip (`0` keystrokes)
    driver.nodes = [
        UiNode(
            node_id="url",
            class_name="android.widget.EditText",
            resource_id="com.android.chrome:id/url_bar",
            text="https://demo-wp-blog.org/wp-admin/",
            bounds=UiBounds(left=80, top=72, right=1000, bottom=148),
        ),
        UiNode(
            node_id="wp_bar",
            class_name="android.view.View",
            resource_id="wp-admin-bar-my-account",
            text="Howdy, alexey_wp_2026",
            bounds=UiBounds(left=60, top=160, right=600, bottom=230),
        ),
    ]
    run_skip = await manager.start_run(driver.device_id, compiled.scenario)
    done_skip = await manager.wait_for_run(run_skip.run_id, timeout_sec=4.0)
    assert done_skip.status == "completed"
    assert driver.typed_texts == []

    # 2. Classic WordPress `/wp-login.php?action=register` flow
    url_node = UiNode(
        node_id="url",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text="https://demo-wp-blog.org/wp-login.php?action=register",
        bounds=UiBounds(left=80, top=72, right=1000, bottom=148),
    )
    user_login_node = UiNode(
        node_id="wp_user",
        class_name="android.widget.EditText",
        resource_id="user_login",
        content_desc="Username",
        text="",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=90, top=460, right=990, bottom=570),
    )
    user_email_node = UiNode(
        node_id="wp_mail",
        class_name="android.widget.EditText",
        resource_id="user_email",
        content_desc="Email",
        text="",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=90, top=620, right=990, bottom=730),
    )
    wp_submit_node = UiNode(
        node_id="wp_sub",
        class_name="android.widget.Button",
        resource_id="wp-submit",
        text="Register",
        clickable=True,
        bounds=UiBounds(left=580, top=820, right=990, bottom=930),
    )
    driver.nodes = [url_node, user_login_node, user_email_node, wp_submit_node]

    def _on_type(val: str) -> None:
        if "@" in val:
            user_email_node.text = val
        else:
            user_login_node.text = val

    def _on_tap(_x: float, y: float) -> None:
        if y >= 800 and user_login_node.text and user_email_node.text:
            driver.nodes = [
                UiNode(
                    node_id="url2",
                    class_name="android.widget.EditText",
                    resource_id="com.android.chrome:id/url_bar",
                    text="https://demo-wp-blog.org/wp-login.php?checkemail=registered",
                    bounds=UiBounds(left=80, top=72, right=1000, bottom=148),
                ),
                UiNode(
                    node_id="wp_done_msg",
                    class_name="android.widget.TextView",
                    resource_id="login_error_or_message",
                    text=(
                        "Registration complete. Please check your email, "
                        "then visit the login page."
                    ),
                    bounds=UiBounds(left=80, top=320, right=1000, bottom=460),
                ),
            ]

    driver.on_type = _on_type
    driver.on_tap = _on_tap

    run_wp = await manager.start_run(driver.device_id, compiled.scenario)
    done_wp = await manager.wait_for_run(run_wp.run_id, timeout_sec=5.0)
    assert done_wp.status == "completed"
    assert "alexey_wp_2026" in driver.typed_texts
    assert "alexey.assist.2026@proton.me" in driver.typed_texts
    vault.close()


@pytest.mark.asyncio
async def test_woocommerce_cms_password_gdpr_and_hitl_security_gate(tmp_path: Path) -> None:
    vault = EntityVaultDB(
        tmp_path / "entities_woo.db",
        domain_profiles_path=tmp_path / "profiles_woo.json",
    )
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="woo_cms_onboarding",
            name="WooCommerce Registration",
            blocks=[
                PipelineBlock(
                    block_id="woo1",
                    kind="service_action",
                    service_id="universal_cms_register",
                    action_id="cms_register",
                    session_policy="skip_if_active",
                    params={
                        "site_url": "https://shop-wp.example.org/my-account/",
                        "cms_hint": "woocommerce",
                        "username": "alexey_shop",
                        "email": "alexey.shop@gmail.com",
                        "password": "PfWoo!Password2026",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=vault,
    )

    reg = DeviceRegistry()
    driver = _WordPressMockDriver(device_id="pixel10a-woo")
    url_node = UiNode(
        node_id="url",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text="https://shop-wp.example.org/my-account/",
        bounds=UiBounds(left=80, top=72, right=1000, bottom=148),
    )
    reg_user = UiNode(
        node_id="ru",
        class_name="android.widget.EditText",
        resource_id="reg_username",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=90, top=420, right=990, bottom=520),
    )
    reg_email = UiNode(
        node_id="re",
        class_name="android.widget.EditText",
        resource_id="reg_email",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=90, top=550, right=990, bottom=650),
    )
    reg_pwd = UiNode(
        node_id="rp",
        class_name="android.widget.EditText",
        resource_id="reg_password",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=90, top=680, right=990, bottom=780),
    )
    gdpr_box = UiNode(
        node_id="gdpr",
        class_name="android.widget.CheckBox",
        resource_id="privacy_policy_checkbox",
        text="Я согласен с политикой конфиденциальности",
        clickable=True,
        checked=False,
        bounds=UiBounds(left=90, top=820, right=990, bottom=900),
    )
    sub_btn = UiNode(
        node_id="sub",
        class_name="android.widget.Button",
        text="Зарегистрироваться",
        clickable=True,
        bounds=UiBounds(left=90, top=940, right=990, bottom=1050),
    )
    driver.nodes = [url_node, reg_user, reg_email, reg_pwd, gdpr_box, sub_btn]

    def _on_type(val: str) -> None:
        if "@" in val:
            reg_email.text = val
        elif "PfWoo" in val:
            reg_pwd.text = "•" * len(val)
        else:
            reg_user.text = val

    def _on_tap(_x: float, y: float) -> None:
        if 810 <= y <= 910:
            gdpr_box.checked = True
        elif y >= 930 and gdpr_box.checked:
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="cf_gate",
                    class_name="android.view.View",
                    resource_id="turnstile-widget",
                    text="Verify you are human",
                    bounds=UiBounds(left=90, top=460, right=990, bottom=580),
                ),
            ]

    driver.on_type = _on_type
    driver.on_tap = _on_tap
    reg.register(driver)

    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        entity_vault=vault,
        delay_scale=0.0,
    )
    run_woo = await manager.start_run(driver.device_id, compiled.scenario)
    for _ in range(120):
        cur = manager.get_run(run_woo.run_id)
        if cur is not None and cur.status == "paused_operator":
            break
        await asyncio.sleep(0.02)

    paused = manager.get_run(run_woo.run_id)
    assert paused is not None
    assert paused.status == "paused_operator"
    assert gdpr_box.checked is True

    driver.nodes = [
        url_node,
        UiNode(
            node_id="my_acc",
            class_name="android.widget.TextView",
            text="Log out",
            bounds=UiBounds(left=90, top=320, right=500, bottom=400),
        ),
    ]
    await manager.resume_run(run_woo.run_id)
    done_woo = await manager.wait_for_run(run_woo.run_id, timeout_sec=4.0)
    assert done_woo.status == "completed"
    vault.close()


@pytest.mark.asyncio
async def test_parallel_3cms_10_iterations_self_learning_monotonic(tmp_path: Path) -> None:
    class _OfflineCmsAiClient:
        async def complete_json(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            pfvf_frame: bytes | None = None,
        ) -> dict[str, Any]:
            _ = (system_prompt, user_prompt, pfvf_frame)
            return {"patches": []}

    engine = ParallelCmsCalibrationEngine(
        vault_db_path=tmp_path / "cms_vault.db",
        domain_profiles_path=tmp_path / "cms_profiles.json",
        experience_db_path=tmp_path / "cms_exp.db",
        ai_client=_OfflineCmsAiClient(),
        strict_iterations=10,
        max_workers=3,
    )
    report = await engine.run_calibration()
    assert len(report.iterations) == 10
    assert len(report.distinct_worker_pids) >= 2
    scores = [it.effective_score for it in report.iterations]
    for idx in range(1, len(scores)):
        assert scores[idx] >= scores[idx - 1] - 1e-9
    assert scores[-1] == pytest.approx(1.0)
    assert report.all_services_passed is True

    exp = LlmExperienceStore(tmp_path / "cms_exp.db")
    summary = exp.summary()
    assert summary.total_successes > 0
    assert summary.total_failures > 0
    exp.close()
