"""Track 23 TDD Suite: Permanent Procedural Memory («Как выполнять действия»,
`ServiceProceduralMemory` on PostgreSQL 17) and Service-to-Service Ready-Made Linear Ordinary-Block
Scenario Compilation (`LinearBlockScenarioCompiler`).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.action_presets import AtomicActionPreset
from phonefarm.domain.entity_vault import EntityVaultDB
from phonefarm.domain.linear_scenario_compiler import LinearBlockScenarioCompiler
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
from phonefarm.domain.service_docs import (
    ServiceCapabilityDocSpec,
    ServiceDocVault,
    ServiceScreenDocSpec,
)
from phonefarm.engine.runner import RunManager

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    schema_name = f"test_pf23_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id=str(uuid.uuid4()), status="ok", duration_ms=5)


class _LinearLoginVerificationDriver(DeviceDriver):
    """Simulates studied `nordelvpn.com` (`landing -> ☰ -> Sign in -> Email/Pass -> Account`)."""

    def __init__(self, device_id: str = "linear-sim-01") -> None:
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
        self.stage = "landing"
        self.focused_field = ""
        self.typed_email = ""
        self.typed_password = ""

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.stage = "landing"
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        url_map = {
            "landing": "https://nordelvpn.com/",
            "drawer": "https://nordelvpn.com/",
            "login_form": "https://nordelvpn.com/login",
            "account": "https://nordelvpn.com/account",
        }
        nodes: list[UiNode] = [
            UiNode(
                node_id="url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text=url_map[self.stage],
                editable=True,
                bounds=UiBounds(left=80, top=40, right=1000, bottom=110),
            )
        ]
        if self.stage == "landing":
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
        elif self.stage == "drawer":
            nodes.append(
                UiNode(
                    node_id="signin_nav",
                    class_name="android.widget.Button",
                    text="Sign in",
                    clickable=True,
                    bounds=UiBounds(left=120, top=340, right=960, bottom=430),
                )
            )
        elif self.stage == "login_form":
            nodes.extend(
                [
                    UiNode(
                        node_id="email_inp",
                        class_name="android.widget.EditText",
                        resource_id="email",
                        text=self.typed_email,
                        content_desc="Email",
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=100, top=420, right=980, bottom=530),
                    ),
                    UiNode(
                        node_id="pass_inp",
                        class_name="android.widget.EditText",
                        resource_id="password",
                        text="•" * len(self.typed_password),
                        content_desc="Password",
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=100, top=580, right=980, bottom=690),
                    ),
                    UiNode(
                        node_id="submit_login",
                        class_name="android.widget.Button",
                        resource_id="login-submit",
                        text="Sign In ↗",
                        clickable=True,
                        bounds=UiBounds(left=100, top=760, right=980, bottom=880),
                    ),
                ]
            )
        elif self.stage == "account":
            nodes.append(
                UiNode(
                    node_id="acc_hdr",
                    class_name="android.widget.TextView",
                    text="Account Dashboard",
                    bounds=UiBounds(left=80, top=240, right=980, bottom=330),
                )
            )
        h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name=url_map[self.stage],
            nodes=nodes,
        )
        self.latest_hierarchy = h
        return h

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        if self.stage == "landing" and 900 <= pt.x <= 1040 and 120 <= pt.y <= 230:
            self.stage = "drawer"
        elif self.stage == "drawer" and 330 <= pt.y <= 440:
            self.stage = "login_form"
        elif self.stage == "login_form":
            if 410 <= pt.y <= 540:
                self.focused_field = "email"
            elif 570 <= pt.y <= 700:
                self.focused_field = "password"
            elif 750 <= pt.y <= 890 and self.typed_email and self.typed_password:
                self.stage = "account"
        return _ok_ack()

    async def send_type_sequence(
        self,
        sequence: TypeSequenceCommandPayload,
    ) -> AckResponsePayload:
        typed = "".join(k.char for k in sequence.keystrokes)
        if self.focused_field == "email":
            self.typed_email = typed
        elif self.focused_field == "password":
            self.typed_password = typed
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self.stage = "landing"
        self.typed_email = ""
        self.typed_password = ""
        return _ok_ack()

    async def close(self) -> None:
        return None


def test_procedural_memory_secret_scrubbing_operator_priority_and_recall(
    pg_test_schema: tuple[str, str],
) -> None:
    dsn, schema = pg_test_schema
    mem = ServiceProceduralMemory(dsn=dsn, schema=schema)
    try:
        saved = mem.remember_procedure(
            target="https://nordelvpn.com",
            action_intent="login",
            title_ru="Как войти в аккаунт NordelVPN через бургер-меню ☰",
            trigger_queries=["войди на nordelvpn.com", "вход в аккаунт nordelvpn"],
            presets=[
                AtomicActionPreset(
                    preset_id="p1_burger",
                    kind="open_navigation_drawer",
                    intent="open_navigation",
                    title_ru="Открыть бургер-меню ☰",
                    service_domain="nordelvpn.com",
                    params={"target_text": "☰"},
                ),
                AtomicActionPreset(
                    preset_id="p2_tap_signin",
                    kind="find_and_tap",
                    intent="open_login",
                    title_ru="Нажать Sign in",
                    service_domain="nordelvpn.com",
                    params={"target_text": "Sign in"},
                ),
                AtomicActionPreset(
                    preset_id="p3_type_email",
                    kind="focus_and_type",
                    intent="type_email",
                    title_ru="Ввести Email",
                    service_domain="nordelvpn.com",
                    params={"resource_id": "email", "target_text": "Email", "text": "user@test.io"},
                ),
                AtomicActionPreset(
                    preset_id="p4_type_password",
                    kind="focus_and_type",
                    intent="type_password",
                    title_ru="Ввести Пароль",
                    service_domain="nordelvpn.com",
                    params={
                        "resource_id": "password",
                        "target_text": "Password",
                        "text": "SuperSecret!Pass999",
                    },
                ),
                AtomicActionPreset(
                    preset_id="p5_submit",
                    kind="find_and_tap",
                    intent="submit_login",
                    title_ru="Нажать Sign In ↗",
                    service_domain="nordelvpn.com",
                    params={"resource_id": "login-submit", "target_text": "Sign In ↗"},
                ),
            ],
            expected_outcome_ru="Account Dashboard",
            postcheck_markers=["Account Dashboard"],
            source="operator_verified",
        )

        # Zero plaintext secret leakage in stored presets OR linear blocks!
        raw_dump = saved.model_dump_json()
        assert "SuperSecret!Pass999" not in raw_dump
        assert "{{account_password}}" in raw_dump
        assert len(saved.linear_blocks) >= 6

        # Lower-priority `interface_exploration` MUST NOT overwrite `operator_verified`!
        after_low = mem.remember_procedure(
            target="nordelvpn.com",
            action_intent="login",
            title_ru="Черновой маршрут изучения",
            presets=[
                AtomicActionPreset(
                    preset_id="p_draft",
                    kind="find_and_tap",
                    intent="open_login",
                    title_ru="Черновик",
                    service_domain="nordelvpn.com",
                    params={"target_text": "Login"},
                )
            ],
            source="interface_exploration",
        )
        assert after_low.source == "operator_verified"
        assert len(after_low.presets) == 5

        recalled = mem.recall_procedure(
            target="https://nordelvpn.com",
            query="Войди в мой аккаунт на сайте nordelvpn.com",
        )
        assert recalled is not None
        assert recalled.action_intent == "login"
        assert recalled.source == "operator_verified"
    finally:
        mem.close()


@pytest.mark.asyncio
async def test_service_to_service_linear_ordinary_blocks_compilation_and_zero_llm_execution(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    doc_vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "docs")
    proc_mem = ServiceProceduralMemory(dsn=dsn, schema=schema)
    entity_vault = EntityVaultDB(dsn=dsn, schema=schema)

    try:
        # Store account credentials in PostgreSQL EntityVaultDB
        entity_vault.upsert_credentials(
            device_id="*",
            service_domain="nordelvpn.com",
            login="alexey.vpn@example.com",
            password="PfVaultPassword!2026",
        )

        # Service A: nordelvpn.com (studied with burger_drawer ☰)
        doc_nordel = doc_vault.upsert_service_doc(
            target="https://nordelvpn.com",
            display_name="NordelVPN",
            entry_point="https://nordelvpn.com/",
            navigation_pattern="burger_drawer",
            screens=[
                ServiceScreenDocSpec(
                    screen_role="landing",
                    title_ru="Главная",
                    key_elements=["☰"],
                ),
                ServiceScreenDocSpec(
                    screen_role="nav_drawer",
                    title_ru="Меню ☰",
                    key_elements=["Sign in", "Create account"],
                ),
            ],
            capabilities=[
                ServiceCapabilityDocSpec(
                    intent="login",
                    title_ru="Вход в аккаунт",
                    navigation_steps_ru=["Нажать ☰", "Нажать Sign in"],
                    target_selectors=[{"text": "☰"}, {"text": "Sign in"}],
                )
            ],
            trust_status="explored",
        )

        # Service B: app:org.fossify.notes (studied Android app WITHOUT burger menu!)
        doc_notes = doc_vault.upsert_service_doc(
            target="app:org.fossify.notes",
            display_name="Fossify Notes",
            entry_point="org.fossify.notes",
            navigation_pattern="native_screens",
            capabilities=[
                ServiceCapabilityDocSpec(
                    intent="create_item",
                    title_ru="Создать заметку",
                    navigation_steps_ru=["Нажать Новая заметка"],
                    target_selectors=[{"text": "New note"}],
                )
            ],
            trust_status="explored",
        )

        compiler = LinearBlockScenarioCompiler(
            doc_vault=doc_vault,
            procedural_memory=proc_mem,
            entity_vault=entity_vault,
        )

        # Compile Service A -> pure linear ordinary blocks INCLUDING burger menu ☰ + login form!
        compiled_nordel = compiler.compile_for_service(
            target=doc_nordel.service_key,
            intent="login",
        )
        assert all(b.kind in ("atomic_step", "operator_pause") for b in compiled_nordel.blocks)
        titles_a = " | ".join(b.title for b in compiled_nordel.blocks)
        assert "☰" in titles_a
        assert "Sign in" in titles_a

        # Compile Service B -> pure linear ordinary blocks for Android app WITHOUT burger menu!
        compiled_notes = compiler.compile_for_service(
            target=doc_notes.service_key,
            intent="create_item",
            custom_text="Список покупок",
        )
        titles_b = " | ".join(b.title for b in compiled_notes.blocks)
        assert "☰" not in titles_b
        assert compiled_notes.blocks[0].params["package"] == "org.fossify.notes"

        # Execute Service A's compiled linear ordinary-block scenario on simulated driver (0 LLM!)
        driver = _LinearLoginVerificationDriver(device_id="linear-dev-01")
        registry = DeviceRegistry()
        registry.register(driver)
        run_mgr = RunManager(
            registry=registry,
            entity_vault=entity_vault,
            service_doc_vault=doc_vault,
            procedural_memory=proc_mem,
            delay_scale=0.0,
        )
        st = await run_mgr.start_run("linear-dev-01", compiled_nordel.compiled.scenario)
        final_st = await run_mgr.wait_for_run(st.run_id, timeout_sec=5.0)
        assert final_st.status == "completed", final_st.error_message
        assert driver.stage == "account"
        assert driver.typed_email == "alexey.vpn@example.com"
        assert driver.typed_password == "PfVaultPassword!2026"
        assert len(final_st.ai_decisions) == 0

        # And verified execution automatically persisted/incremented procedural memory!
        recalled_after = proc_mem.recall_procedure("nordelvpn.com", "login")
        assert recalled_after is not None
        assert recalled_after.success_count >= 1
    finally:
        entity_vault.close()
        proc_mem.close()
        doc_vault.close()


def test_rest_api_procedural_memory_and_compile_linear_scenario_endpoint(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    doc_vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "docs")
    proc_mem = ServiceProceduralMemory(dsn=dsn, schema=schema)
    entity_vault = EntityVaultDB(dsn=dsn, schema=schema)

    doc_vault.upsert_service_doc(
        target="https://nordelvpn.com",
        display_name="NordelVPN",
        navigation_pattern="burger_drawer",
        capabilities=[
            ServiceCapabilityDocSpec(
                intent="register",
                title_ru="Регистрация аккаунта",
                navigation_steps_ru=["Нажать ☰", "Нажать Create account"],
                target_selectors=[{"text": "☰"}, {"text": "Create account"}],
            )
        ],
        trust_status="explored",
    )

    app = create_app(
        settings=CoreSettings(database_url="", ai_api_key=""),
        entity_vault=entity_vault,
        service_doc_vault=doc_vault,
        procedural_memory=proc_mem,
        scenarios_dir=tmp_path / "scenarios",
    )
    try:
        with TestClient(app) as client:
            # 1. Compile ready-made linear scenario with ordinary blocks from studied service
            comp_resp = client.post(
                "/api/service-docs/nordelvpn.com/compile-linear-scenario",
                json={"intent": "register", "save_to_catalog": True},
            )
            assert comp_resp.status_code == 200, comp_resp.text
            comp_data = comp_resp.json()
            assert comp_data["service_key"] == "nordelvpn.com"
            assert comp_data["detail"]["block_count"] >= 6
            assert all(
                b["kind"] in ("atomic_step", "operator_pause")
                for b in comp_data["detail"]["blocks"]
            )

            # 2. Procedural memory list & recall endpoints
            list_resp = client.get("/api/procedural-memory?service_key=nordelvpn.com")
            assert list_resp.status_code == 200
            assert len(list_resp.json()) >= 1

            recall_resp = client.post(
                "/api/procedural-memory/recall",
                json={"target": "nordelvpn.com", "query": "как зарегистрироваться"},
            )
            assert recall_resp.status_code == 200
            assert recall_resp.json()["found"] is True
            assert recall_resp.json()["record"]["action_intent"] == "register"

            # 3. Chat Scenario Architect automatically recalls studied linear blocks!
            chat_resp = client.post(
                "/api/ai/scenario-chat",
                json={
                    "prompt": (
                        "Собери готовый линейный сценарий регистрации "
                        "на сайте nordelvpn.com по изученному интерфейсу"
                    ),
                    "save_to_catalog": False,
                },
            )
            assert chat_resp.status_code == 200, chat_resp.text
            chat_blocks = chat_resp.json()["detail"]["blocks"]
            assert all(b["kind"] in ("atomic_step", "operator_pause") for b in chat_blocks)
            assert any("☰" in (b.get("title") or "") for b in chat_blocks)
    finally:
        entity_vault.close()
        proc_mem.close()
        doc_vault.close()
