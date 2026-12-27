"""Track 13 TDD Suite: CMS-Agnostic Universal Web Registration & Login Block (`universal_web_auth`)
backed by PostgreSQL `EntityVaultDB` with autonomous post-submit system decision-making.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import pytest
from phonefarm.ai.modules import RuntimeModuleController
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
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    JsonBlockCatalog,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.domain.universal_auth_blocks import build_universal_web_auth_steps
from phonefarm.engine.incidents import IncidentStore
from phonefarm.engine.runner import RunManager

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_vault() -> Iterator[EntityVaultDB]:
    schema_name = f"test_t13_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    vault = EntityVaultDB(dsn=DEFAULT_TEST_PG_DSN, schema=schema_name)
    try:
        yield vault
    finally:
        vault.close()
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


class _UniversalFormMockDriver(DeviceDriver):
    """Mock smartphone browser simulating single-page, wizard, and HITL forms."""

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
        self.nodes: list[UiNode] = []
        self.typed_texts: list[str] = []
        self.tapped_points: list[tuple[float, float]] = []
        self.launched_urls: list[str] = []
        self.last_tapped_node: UiNode | None = None
        self.on_tap_node: Callable[[UiNode | None], None] | None = None
        self.on_type_text: Callable[[UiNode | None, str], None] | None = None

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        snap = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name="ChromeTabbedActivity",
            nodes=[n.model_copy(deep=True) for n in self.nodes],
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        if touch_path.points:
            pt = touch_path.points[-1]
            self.tapped_points.append((pt.x, pt.y))
            hit: UiNode | None = None
            for n in self.nodes:
                b = n.bounds
                if b.left <= pt.x <= b.right and b.top <= pt.y <= b.bottom:
                    hit = n
            self.last_tapped_node = hit
            if self.on_tap_node is not None:
                self.on_tap_node(hit)
        return AckResponsePayload(correlation_id="tap", status="ok", duration_ms=5)

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        if self.on_type_text is not None:
            self.on_type_text(self.last_tapped_node, text)
        elif self.last_tapped_node is not None:
            for idx, n in enumerate(self.nodes):
                if n.node_id == self.last_tapped_node.node_id:
                    is_pwd = "pass" in (n.resource_id + n.content_desc).lower() or "парол" in (
                        n.resource_id + n.content_desc
                    ).lower()
                    self.nodes[idx] = n.model_copy(
                        update={"text": "•" * len(text) if is_pwd else text}
                    )
                    break
        return AckResponsePayload(correlation_id="type", status="ok", duration_ms=8)

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.launched_urls.append(screen_hint)
        return AckResponsePayload(correlation_id="launch", status="ok", duration_ms=5)

    async def reset_state(self) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="reset", status="ok", duration_ms=3)

    async def close(self) -> None:
        return None


def test_universal_web_auth_manifest_is_cms_agnostic_and_registered() -> None:
    assert callable(build_universal_web_auth_steps)
    cat = JsonBlockCatalog.load_default()
    blk = cat.get_block("universal_web_auth")
    assert blk is not None
    action_ids = {a.id for a in blk.actions}
    assert {"universal_register", "universal_login", "universal_auth_auto"} <= action_ids
    for act in blk.actions:
        param_keys = {p.key for p in act.parameters}
        assert "cms_hint" not in param_keys


@pytest.mark.asyncio
async def test_universal_register_handles_spa_single_form_and_wizard_form_with_postgres_vault(
    pg_vault: EntityVaultDB,
) -> None:
    pg_vault.upsert_credentials(
        device_id="67031JEA321773",
        service_domain="proton.me",
        login="alexey.handsfree@proton.me",
        password="Pf!9PrimaryMail2026Aa",
        extra_fields={"onboarding_status": "verified"},
    )
    svc_reg = ServiceRegistry.load_default()

    # Case 1: Custom React/SPA website (`custom-spa.io`) with ONLY Email + Password + Sign Up button
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="spa_any_form_reg",
            name="SPA Registration",
            blocks=[
                PipelineBlock(
                    block_id="u1",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_register",
                    session_policy="skip_if_active",
                    ai_enabled=False,
                    params={
                        "site_url": "custom-spa.io/signup",
                        "email": "auto",
                        "username": "alexey_spa",
                        "password": "",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=pg_vault,
    )
    assert compiled.scenario.variables["u1__password"] == ""
    saved_spa = pg_vault.get_credentials("*", "custom-spa.io", include_wildcard_fallback=False)
    assert saved_spa is not None
    assert len(saved_spa.password) >= 12

    reg = DeviceRegistry()
    driver = _UniversalFormMockDriver()
    reg.register(driver)
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        entity_vault=pg_vault,
        delay_scale=0.0,
    )

    url_node = UiNode(
        node_id="url",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text="https://custom-spa.io/signup",
        bounds=UiBounds(left=80, top=70, right=1000, bottom=145),
    )
    driver.nodes = [
        url_node,
        UiNode(
            node_id="spa_email",
            class_name="android.widget.EditText",
            content_desc="Ваш E-mail",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=420, right=1000, bottom=530),
        ),
        UiNode(
            node_id="spa_pwd",
            class_name="android.widget.EditText",
            content_desc="Придумайте пароль",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=580, right=1000, bottom=690),
        ),
        UiNode(
            node_id="spa_submit",
            class_name="android.widget.Button",
            text="Создать профиль",
            clickable=True,
            bounds=UiBounds(left=80, top=760, right=1000, bottom=880),
        ),
    ]

    def _on_spa_tap(node: UiNode | None) -> None:
        if node is not None and node.node_id == "spa_submit":
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="welcome",
                    class_name="android.widget.TextView",
                    text="Добро пожаловать, ваш аккаунт создан!",
                    bounds=UiBounds(left=80, top=300, right=1000, bottom=420),
                ),
                UiNode(
                    node_id="logout_link",
                    class_name="android.widget.Button",
                    text="Выйти",
                    clickable=True,
                    bounds=UiBounds(left=800, top=180, right=1020, bottom=250),
                ),
            ]

    driver.on_tap_node = _on_spa_tap
    run1 = await manager.start_run(driver.device_id, compiled.scenario)
    done1 = await manager.wait_for_run(run1.run_id, timeout_sec=5.0)
    assert done1.status == "completed"
    assert "alexey.handsfree@proton.me" in driver.typed_texts
    assert saved_spa.password in driver.typed_texts


@pytest.mark.asyncio
async def test_universal_auth_auto_switches_to_login_when_already_registered_and_pauses_on_captcha(
    pg_vault: EntityVaultDB,
) -> None:
    pg_vault.upsert_credentials(
        device_id="67031JEA321773",
        service_domain="community-forum.net",
        login="alexey@proton.me",
        password="Pf!9ForumSavedPass2026Aa",
        extra_fields={"onboarding_status": "pending_verification"},
    )
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="forum_auto_auth",
            name="Forum Universal Auto Auth",
            blocks=[
                PipelineBlock(
                    block_id="auth1",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_register",
                    session_policy="relogin",
                    ai_enabled=False,
                    params={
                        "site_url": "https://community-forum.net/auth",
                        "email": "alexey@proton.me",
                        "username": "alexey_forum",
                        "password": "",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=pg_vault,
    )

    reg = DeviceRegistry()
    driver = _UniversalFormMockDriver()
    reg.register(driver)
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        entity_vault=pg_vault,
        delay_scale=0.0,
    )

    url_node = UiNode(
        node_id="url",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text="https://community-forum.net/auth",
        bounds=UiBounds(left=80, top=70, right=1000, bottom=145),
    )
    driver.nodes = [
        url_node,
        UiNode(
            node_id="f_email",
            class_name="android.widget.EditText",
            resource_id="email",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=400, right=1000, bottom=510),
        ),
        UiNode(
            node_id="f_pwd",
            class_name="android.widget.EditText",
            resource_id="password",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=550, right=1000, bottom=660),
        ),
        UiNode(
            node_id="f_reg_btn",
            class_name="android.widget.Button",
            text="Зарегистрироваться",
            clickable=True,
            bounds=UiBounds(left=80, top=740, right=1000, bottom=850),
        ),
    ]

    def _on_forum_tap(node: UiNode | None) -> None:
        if node is None:
            return
        if node.node_id == "f_reg_btn":
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="err_exists",
                    class_name="android.widget.TextView",
                    text="Этот Email уже зарегистрирован",
                    bounds=UiBounds(left=80, top=280, right=1000, bottom=360),
                ),
                UiNode(
                    node_id="switch_login_btn",
                    class_name="android.widget.Button",
                    text="Войти",
                    clickable=True,
                    bounds=UiBounds(left=80, top=400, right=500, bottom=500),
                ),
            ]
        elif node.node_id == "switch_login_btn":
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="l_email",
                    class_name="android.widget.EditText",
                    resource_id="login-email",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=420, right=1000, bottom=530),
                ),
                UiNode(
                    node_id="l_pwd",
                    class_name="android.widget.EditText",
                    resource_id="login-password",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=570, right=1000, bottom=680),
                ),
                UiNode(
                    node_id="l_submit",
                    class_name="android.widget.Button",
                    text="Войти в аккаунт",
                    clickable=True,
                    bounds=UiBounds(left=80, top=740, right=1000, bottom=850),
                ),
            ]
        elif node.node_id == "l_submit":
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="profile_badge",
                    class_name="android.widget.TextView",
                    text="Личный кабинет: alexey_forum",
                    bounds=UiBounds(left=80, top=260, right=900, bottom=350),
                ),
            ]

    driver.on_tap_node = _on_forum_tap
    run_auto_switch = await manager.start_run(driver.device_id, compiled.scenario)
    done_switch = await manager.wait_for_run(run_auto_switch.run_id, timeout_sec=6.0)
    assert done_switch.status == "completed"
    assert "Pf!9ForumSavedPass2026Aa" in driver.typed_texts

    # Two-step `universal_login` hitting a CAPTCHA -> must pause cleanly for human (HITL)
    compiled_login = compile_block_pipeline(
        BlockCompileRequest(
            id="twostep_universal_login",
            name="Two-Step Universal Login",
            blocks=[
                PipelineBlock(
                    block_id="ul1",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_login",
                    session_policy="relogin",
                    ai_enabled=False,
                    params={
                        "site_url": "https://community-forum.net/login",
                        "login": "",
                        "password": "",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=pg_vault,
    )
    driver2 = _UniversalFormMockDriver()
    reg.register(driver2)
    driver2.nodes = [
        url_node,
        UiNode(
            node_id="step1_login",
            class_name="android.widget.EditText",
            content_desc="Логин или Email",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=440, right=1000, bottom=550),
        ),
        UiNode(
            node_id="step1_next",
            class_name="android.widget.Button",
            text="Далее",
            clickable=True,
            bounds=UiBounds(left=80, top=620, right=1000, bottom=730),
        ),
    ]

    def _on_twostep_tap(node: UiNode | None) -> None:
        if node is None:
            return
        if node.node_id == "step1_next":
            driver2.nodes = [
                url_node,
                UiNode(
                    node_id="step2_pwd",
                    class_name="android.widget.EditText",
                    content_desc="Пароль",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=440, right=1000, bottom=550),
                ),
                UiNode(
                    node_id="step2_submit",
                    class_name="android.widget.Button",
                    text="Войти",
                    clickable=True,
                    bounds=UiBounds(left=80, top=620, right=1000, bottom=730),
                ),
            ]
        elif node.node_id == "step2_submit":
            driver2.nodes = [
                url_node,
                UiNode(
                    node_id="turnstile_gate",
                    class_name="android.view.View",
                    resource_id="turnstile-widget",
                    text="Verify you are human",
                    bounds=UiBounds(left=80, top=420, right=1000, bottom=560),
                ),
            ]

    driver2.on_tap_node = _on_twostep_tap
    run_hitl = await manager.start_run(driver2.device_id, compiled_login.scenario)
    for _ in range(100):
        st = manager.get_run(run_hitl.run_id)
        if st is not None and st.status == "paused_operator":
            break
        await asyncio.sleep(0.02)

    paused_st = manager.get_run(run_hitl.run_id)
    assert paused_st is not None
    assert paused_st.status == "paused_operator"
    await manager.stop_run(run_hitl.run_id)


@pytest.mark.asyncio
async def test_universal_auth_auto_chooses_login_vs_register_from_postgres_and_handles_wizard(
    pg_vault: EntityVaultDB,
) -> None:
    svc_reg = ServiceRegistry.load_default()

    # 1. Domain ALREADY verified in PostgreSQL -> universal_auth_auto compiles Login flow
    pg_vault.upsert_credentials(
        device_id="*",
        service_domain="known-portal.org",
        login="alexey@proton.me",
        password="Pf!9KnownPortal2026Aa",
        extra_fields={"onboarding_status": "verified"},
    )
    comp_known = compile_block_pipeline(
        BlockCompileRequest(
            id="auto_known",
            name="Known Portal Auto",
            blocks=[
                PipelineBlock(
                    block_id="k1",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_auth_auto",
                    params={"site_url": "https://known-portal.org/account"},
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=pg_vault,
    )
    step_ids_known = {s.id for s in comp_known.scenario.steps}
    assert "k1__type_login_identifier" in step_ids_known

    # 2. Brand-new domain in PostgreSQL -> universal_auth_auto compiles Wizard Registration flow
    comp_new = compile_block_pipeline(
        BlockCompileRequest(
            id="auto_new_wizard",
            name="New Wizard Site Auto",
            blocks=[
                PipelineBlock(
                    block_id="n1",
                    kind="service_action",
                    service_id="universal_web_auth",
                    action_id="universal_auth_auto",
                    ai_enabled=False,
                    params={
                        "site_url": "https://new-wizard-app.dev/join",
                        "email": "alexey@proton.me",
                        "username": "alexey_wiz",
                    },
                )
            ],
        ),
        registry=svc_reg,
        entity_vault=pg_vault,
    )
    saved_new = pg_vault.get_credentials("*", "new-wizard-app.dev", include_wildcard_fallback=False)
    assert saved_new is not None
    assert len(saved_new.password) >= 12

    reg = DeviceRegistry()
    driver = _UniversalFormMockDriver()
    reg.register(driver)
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        entity_vault=pg_vault,
        delay_scale=0.0,
    )
    url_node = UiNode(
        node_id="url",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text="https://new-wizard-app.dev/join",
        bounds=UiBounds(left=80, top=70, right=1000, bottom=145),
    )
    driver.nodes = [
        url_node,
        UiNode(
            node_id="wiz_email",
            class_name="android.widget.EditText",
            resource_id="email",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=420, right=1000, bottom=530),
        ),
        UiNode(
            node_id="wiz_next",
            class_name="android.widget.Button",
            text="Далее",
            clickable=True,
            bounds=UiBounds(left=80, top=600, right=1000, bottom=710),
        ),
    ]

    def _on_wiz_tap(node: UiNode | None) -> None:
        if node is None:
            return
        if node.node_id == "wiz_next":
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="wiz_pwd",
                    class_name="android.widget.EditText",
                    resource_id="password",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=420, right=1000, bottom=530),
                ),
                UiNode(
                    node_id="wiz_pwd2",
                    class_name="android.widget.EditText",
                    resource_id="confirm_password",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=570, right=1000, bottom=680),
                ),
                UiNode(
                    node_id="wiz_terms",
                    class_name="android.widget.CheckBox",
                    text="Я согласен с правилами",
                    clickable=True,
                    bounds=UiBounds(left=80, top=710, right=900, bottom=790),
                ),
                UiNode(
                    node_id="wiz_submit",
                    class_name="android.widget.Button",
                    text="Зарегистрироваться",
                    clickable=True,
                    bounds=UiBounds(left=80, top=830, right=1000, bottom=940),
                ),
            ]
        elif node.node_id == "wiz_submit":
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="wiz_done",
                    class_name="android.widget.TextView",
                    text="Проверьте почту: письмо отправлено!",
                    bounds=UiBounds(left=80, top=320, right=1000, bottom=440),
                ),
            ]

    driver.on_tap_node = _on_wiz_tap
    run_w = await manager.start_run(driver.device_id, comp_new.scenario)
    done_w = await manager.wait_for_run(run_w.run_id, timeout_sec=6.0)
    assert done_w.status == "completed"
    assert driver.typed_texts.count(saved_new.password) == 2
