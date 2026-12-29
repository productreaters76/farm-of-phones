"""Track 22 TDD Suite: Single 100% Immutable Cached Foundation Prompt Artifact
(`CachedPromptFoundation`), PostgreSQL + Markdown `ServiceDocVault` for new software/websites,
and on-demand «Изучи интерфейс» (`InterfaceExplorer` + REST + Chat Architect).
"""

from __future__ import annotations

import json
import os
import struct
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from phonefarm.ai.cached_foundation import (
    build_cached_task_envelope,
    load_universal_cached_foundation,
)
from phonefarm.ai.client import HttpAiGatewayClient
from phonefarm.ai.telemetry import AiTokenUsage, LlmTelemetryStore
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings, load_dotenv_into_environ
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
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
from phonefarm.domain.scenario import parse_scenario_text
from phonefarm.domain.service_docs import (
    ServiceCapabilityDocSpec,
    ServiceDocVault,
    ServiceScreenDocSpec,
    normalize_service_key,
)
from phonefarm.engine.interface_explorer import InterfaceExplorer
from phonefarm.engine.runner import RunManager
from phonefarm.engine.service_map import ServiceMapStore

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    """Create an isolated PostgreSQL schema on `127.0.0.1:5439` and drop it on teardown."""
    schema_name = f"test_pf22_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def _make_fake_pfvf_jpeg(seed: bytes = b"nordel-screen-1") -> bytes:
    header = b"PFVF" + bytes([0x01]) + struct.pack(">HHQ", 1080, 2424, 123456789)
    assert len(header) == 17
    return header + b"\xff\xd8\xff\xe0" + seed + b"\xff\xd9"


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id=str(uuid.uuid4()), status="ok", duration_ms=5)


class _RecordingAiClient:
    """Mock structured LLM client recording exact `(system_prompt, user_prompt, pfvf_frame)`."""

    def __init__(self, canned_response: dict[str, Any]) -> None:
        self.canned_response = canned_response
        self.calls: list[dict[str, Any]] = []
        self.last_call_usage = AiTokenUsage(
            input_tokens=1500,
            output_tokens=220,
            total_tokens=1720,
            cached_tokens=1280,
        )
        self.last_rate_limits = None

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
        return dict(self.canned_response)


class _ExplorerMobileSiteDriver(DeviceDriver):
    """Simulates mobile `nordelvpn.com` with collapsed `☰` menu + optional CAPTCHA widget."""

    def __init__(
        self,
        device_id: str = "explore-sim-01",
        *,
        include_captcha: bool = False,
    ) -> None:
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
        self._include_captcha = include_captcha
        self._drawer_open = False
        self.current_url = "https://nordelvpn.com/"
        self.taps: list[tuple[float, float]] = []
        self.latest_frame = _make_fake_pfvf_jpeg(b"landing-frame")

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        if screen_hint:
            self.current_url = screen_hint
        self._drawer_open = False
        self.latest_frame = _make_fake_pfvf_jpeg(b"launched-frame")
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        nodes: list[UiNode] = [
            UiNode(
                node_id="url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text=self.current_url,
                editable=True,
                bounds=UiBounds(left=80, top=40, right=1000, bottom=110),
            ),
            UiNode(
                node_id="hero_title",
                class_name="android.widget.TextView",
                text="NordelVPN — Fast & Private VPN",
                bounds=UiBounds(left=80, top=260, right=980, bottom=340),
            ),
            UiNode(
                node_id="burger_btn",
                class_name="android.widget.Button",
                text="☰",
                content_desc="Open navigation",
                clickable=True,
                bounds=UiBounds(left=920, top=130, right=1030, bottom=220),
            ),
        ]
        if self._include_captcha:
            nodes.append(
                UiNode(
                    node_id="captcha_anchor",
                    class_name="android.widget.CheckBox",
                    resource_id="recaptcha-anchor",
                    text="I'm not a robot",
                    clickable=True,
                    bounds=UiBounds(left=120, top=700, right=520, bottom=800),
                )
            )
        if self._drawer_open:
            nodes.extend(
                [
                    UiNode(
                        node_id="drawer_signin",
                        class_name="android.widget.Button",
                        text="Sign in",
                        clickable=True,
                        bounds=UiBounds(left=120, top=340, right=960, bottom=430),
                    ),
                    UiNode(
                        node_id="drawer_register",
                        class_name="android.widget.Button",
                        text="Create account",
                        clickable=True,
                        bounds=UiBounds(left=120, top=450, right=960, bottom=540),
                    ),
                    UiNode(
                        node_id="drawer_pricing",
                        class_name="android.widget.Button",
                        text="Pricing & Plans",
                        clickable=True,
                        bounds=UiBounds(left=120, top=560, right=960, bottom=650),
                    ),
                ]
            )
        h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name=self.current_url,
            nodes=nodes,
        )
        self.latest_hierarchy = h
        return h

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        self.taps.append((pt.x, pt.y))
        if 120 <= pt.x <= 520 and 700 <= pt.y <= 800:
            raise AssertionError("Safety Interlock violated: explorer tapped CAPTCHA widget!")
        if 900 <= pt.x <= 1040 and 120 <= pt.y <= 230:
            self._drawer_open = True
            self.latest_frame = _make_fake_pfvf_jpeg(b"drawer-open-frame")
        return _ok_ack()

    async def send_type_sequence(
        self,
        sequence: TypeSequenceCommandPayload,
    ) -> AckResponsePayload:
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self._drawer_open = False
        return _ok_ack()

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_universal_cached_foundation_immutable_across_50_services_and_telemetry(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    foundation = load_universal_cached_foundation()
    assert foundation.version == "4.0"
    assert foundation.artifact_path.is_file()
    assert foundation.artifact_path.name == "30_UNIVERSAL_CACHED_LLM_FOUNDATION_PROMPT.md"
    assert foundation.estimated_tokens >= 1100
    assert foundation.prompt_cache_key.startswith("pf_foundation_v4_")

    vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "service_docs")
    try:
        # Populate 50 distinct services in PostgreSQL to prove 0% system_prompt drift & 0 bloat
        for i in range(50):
            vault.upsert_service_doc(
                target=f"https://service-{i:02d}.example.com",
                display_name=f"Service {i:02d}",
                overview_ru=f"Тестовый сервис №{i:02d}",
                navigation_pattern="burger_drawer",
            )

        ctx_01 = vault.build_scoped_prompt_context("service-01.example.com")
        ctx_49 = vault.build_scoped_prompt_context("service-49.example.com")

        sys_a, usr_a = build_cached_task_envelope(
            task_role="explore_interface",
            response_schema_hint='{"overview_ru": "..."}',
            service_context=ctx_01,
            task_payload={"goal": "Изучи интерфейс"},
        )
        sys_b, usr_b = build_cached_task_envelope(
            task_role="compile_linear_blocks",
            response_schema_hint='{"blocks": []}',
            service_context=ctx_49,
            task_payload={"goal": "Собери линейный сценарий"},
        )

        # 100% byte-for-byte identical cached prefix regardless of service count or task_role!
        assert sys_a == foundation.system_prompt
        assert sys_b == foundation.system_prompt
        assert sys_a == sys_b

        # Scoped context contains ONLY the target service, never the other 49 services
        assert "service-01.example.com" in usr_a
        assert "service-49.example.com" not in usr_a
        assert "service-49.example.com" in usr_b
        assert "service-01.example.com" not in usr_b
    finally:
        vault.close()

    # Verify HttpAiGatewayClient sends `prompt_cache_key` and retries cleanly if unsupported,
    # and LlmTelemetryStore computes `cache_hit_rate_pct`
    seen_bodies: list[dict[str, Any]] = []

    async def _mock_gateway(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_bodies.append(body)
        if len(seen_bodies) == 1 and "prompt_cache_key" in body:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "code": "unsupported_parameter",
                        "param": "prompt_cache_key",
                        "message": "Unsupported parameter: prompt_cache_key",
                    }
                },
            )
        return httpx.Response(
            200,
            json={
                "output_text": '{"ok": true}',
                "usage": {
                    "input_tokens": 1600,
                    "output_tokens": 120,
                    "total_tokens": 1720,
                    "input_tokens_details": {"cached_tokens": 1280},
                },
            },
        )

    client = HttpAiGatewayClient(
        base_url="https://mock.gateway/v1",
        api_key="test-key",
        model="grok-4.7",
        protocol="responses",
        transport=httpx.MockTransport(_mock_gateway),
    )
    parsed = await client.complete_json(
        system_prompt=foundation.system_prompt,
        user_prompt='{"task_role": "explore_interface"}',
    )
    assert parsed == {"ok": True}
    assert len(seen_bodies) == 2
    assert seen_bodies[0]["prompt_cache_key"] == foundation.prompt_cache_key
    assert "prompt_cache_key" not in seen_bodies[1]
    assert client.last_call_usage is not None
    assert client.last_call_usage.cached_tokens == 1280

    telemetry = LlmTelemetryStore(dsn=dsn, schema=schema)
    telemetry.record_call(
        operation="ai_chat",
        model="grok-4.7",
        status="ok",
        latency_ms=310,
        usage=client.last_call_usage,
    )
    snap = telemetry.snapshot()
    assert snap.cached_tokens == 1280
    assert snap.cache_hit_rate_pct == 80.0


@pytest.mark.asyncio
async def test_service_doc_vault_postgresql_websites_android_apps_and_markdown_export(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    export_dir = tmp_path / "service_docs"

    assert normalize_service_key("https://www.NordelVPN.com/create-account") == (
        "nordelvpn.com",
        "website",
    )
    assert normalize_service_key("org.fossify.notes") == (
        "app:org.fossify.notes",
        "android_app",
    )
    assert normalize_service_key("app:com.zhiliaoapp.musically") == (
        "app:com.zhiliaoapp.musically",
        "android_app",
    )

    vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=export_dir)
    try:
        web_doc = vault.upsert_service_doc(
            target="https://nordelvpn.com",
            display_name="NordelVPN",
            entry_point="https://nordelvpn.com/",
            overview_ru="Мобильный сайт VPN-сервиса со скрытым бургер-меню ☰.",
            navigation_pattern="burger_drawer",
            screens=[
                ServiceScreenDocSpec(
                    screen_role="landing",
                    title_ru="Главная страница",
                    url_or_activity="https://nordelvpn.com/",
                    key_elements=["☰ (Open navigation)"],
                    notes_ru="Кнопки входа и регистрации скрыты за ☰",
                ),
                ServiceScreenDocSpec(
                    screen_role="nav_drawer",
                    title_ru="Боковое меню навигации",
                    url_or_activity="https://nordelvpn.com/",
                    key_elements=["Sign in", "Create account", "Pricing & Plans"],
                ),
            ],
            capabilities=[
                ServiceCapabilityDocSpec(
                    intent="register",
                    title_ru="Регистрация нового аккаунта",
                    navigation_steps_ru=["Открыть ☰", "Нажать Create account"],
                    target_selectors=[{"text": "☰"}, {"text": "Create account"}],
                )
            ],
            trust_status="explored",
        )
        assert web_doc.service_key == "nordelvpn.com"
        assert web_doc.service_kind == "website"
        assert web_doc.doc_version == 1
        md_file = export_dir / "nordelvpn.com.md"
        assert md_file.is_file()
        md_text = md_file.read_text(encoding="utf-8")
        assert "NordelVPN" in md_text
        assert "burger_drawer" in md_text
        assert "Create account" in md_text

        # Verify ScenarioRunner auto-creates documentation on first contact with an Android app!
        app_driver = _ExplorerMobileSiteDriver(device_id="app-sim-01")
        registry = DeviceRegistry()
        registry.register(app_driver)

        run_mgr = RunManager(
            registry=registry,
            service_doc_vault=vault,
            delay_scale=0.0,
        )
        app_scen = parse_scenario_text(
            json.dumps(
                {
                    "id": "test_new_android_app_doc",
                    "name": "Запуск Fossify Notes",
                    "steps": [
                        {
                            "id": "launch_notes",
                            "title": "Открыть заметки",
                            "action": "launch_app",
                            "package": "org.fossify.notes",
                        }
                    ],
                }
            )
        )
        st = await run_mgr.start_run("app-sim-01", app_scen)
        final_st = await run_mgr.wait_for_run(st.run_id, timeout_sec=5.0)
        assert final_st.status == "completed"

        auto_app_doc = vault.get_service_doc("app:org.fossify.notes")
        assert auto_app_doc is not None
        assert auto_app_doc.service_kind == "android_app"
        assert (export_dir / "app__org.fossify.notes.md").is_file()
    finally:
        vault.close()


@pytest.mark.asyncio
async def test_interface_explorer_reveals_burger_menu_uses_cached_foundation_and_blocks_captcha(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "docs")
    map_store = ServiceMapStore(dsn=dsn, schema=schema)
    driver = _ExplorerMobileSiteDriver(include_captcha=True)

    ai_client = _RecordingAiClient(
        {
            "display_name": "NordelVPN Mobile",
            "overview_ru": "Сайт VPN со скрытой за бургер-меню ☰ авторизацией и регистрацией.",
            "navigation_pattern": "burger_drawer",
            "screens": [
                {
                    "screen_role": "landing",
                    "title_ru": "Главная страница",
                    "url_or_activity": "https://nordelvpn.com/",
                    "key_elements": ["☰", "NordelVPN — Fast & Private VPN"],
                    "notes_ru": "Требуется открыть бургер-меню ☰",
                },
                {
                    "screen_role": "nav_drawer",
                    "title_ru": "Раскрытое бургер-меню",
                    "url_or_activity": "https://nordelvpn.com/",
                    "key_elements": ["Sign in", "Create account", "Pricing & Plans"],
                    "notes_ru": "Открывает переходы на вход и регистрацию",
                },
            ],
            "capabilities": [
                {
                    "intent": "login",
                    "title_ru": "Вход в аккаунт",
                    "navigation_steps_ru": ["Нажать ☰ (Open navigation)", "Нажать Sign in"],
                    "target_selectors": [{"text": "☰"}, {"text": "Sign in"}],
                },
                {
                    "intent": "register",
                    "title_ru": "Создание аккаунта",
                    "navigation_steps_ru": ["Нажать ☰ (Open navigation)", "Нажать Create account"],
                    "target_selectors": [{"text": "☰"}, {"text": "Create account"}],
                },
            ],
        }
    )

    try:
        explorer = InterfaceExplorer(
            doc_vault=vault,
            service_map_store=map_store,
            ai_client=ai_client,
        )
        result = await explorer.explore(
            target="https://nordelvpn.com",
            driver=driver,
            task_hint_ru="Изучи интерфейс, пойми куда нажимать для входа и регистрации",
        )

        # Burger menu ☰ was safely tapped, CAPTCHA was NEVER tapped
        assert len(driver.taps) == 1
        assert result.revealed_hidden_navigation is True
        assert result.doc.service_key == "nordelvpn.com"
        assert result.doc.navigation_pattern == "burger_drawer"
        assert result.doc.trust_status == "explored"
        intents = {c.intent for c in result.doc.capabilities}
        assert {"login", "register"} <= intents

        # Exact 100% immutable cached foundation prefix was sent to LLM with live PFVF frame!
        foundation = load_universal_cached_foundation()
        assert len(ai_client.calls) == 1
        assert ai_client.calls[0]["system_prompt"] == foundation.system_prompt
        assert ai_client.calls[0]["pfvf_frame"] is not None
    finally:
        map_store.close()
        vault.close()


def test_rest_api_service_docs_and_chat_architect_explore_interface_command(
    pg_test_schema: tuple[str, str],
    tmp_path: Path,
) -> None:
    dsn, schema = pg_test_schema
    vault = ServiceDocVault(dsn=dsn, schema=schema, docs_export_dir=tmp_path / "docs_api")
    map_store = ServiceMapStore(dsn=dsn, schema=schema)
    driver = _ExplorerMobileSiteDriver(device_id="stand-pixel-01")
    registry = DeviceRegistry()
    registry.register(driver)

    settings = CoreSettings(
        database_url="",
        ai_api_key="",
    )
    app = create_app(
        settings=settings,
        registry=registry,
        service_map_store=map_store,
        service_doc_vault=vault,
        scenarios_dir=tmp_path / "scenarios",
    )
    try:
        with TestClient(app) as client:
            # 1. Direct REST exploration endpoint
            resp = client.post(
                "/api/service-docs/explore",
                json={
                    "target": "https://nordelvpn.com",
                    "device_id": "stand-pixel-01",
                    "task_hint_ru": "Изучи интерфейс для авторизации",
                },
            )
            assert resp.status_code == 200, resp.text
            payload = resp.json()
            assert payload["doc"]["service_key"] == "nordelvpn.com"
            assert payload["revealed_hidden_navigation"] is True

            # 2. List & Get endpoints
            list_resp = client.get("/api/service-docs")
            assert list_resp.status_code == 200
            items = list_resp.json()
            assert len(items) == 1
            assert items[0]["service_key"] == "nordelvpn.com"

            detail_resp = client.get("/api/service-docs/nordelvpn.com")
            assert detail_resp.status_code == 200
            assert "markdown_ru" in detail_resp.json()
            assert "Sign in" in detail_resp.json()["markdown_ru"]

            # 3. Chat Scenario Architect command: «Изучи интерфейс ...»
            chat_resp = client.post(
                "/api/scenarios/chat",
                json={
                    "prompt": (
                        "Изучи интерфейс сайта https://nordelvpn.com "
                        "и сохрани документацию в память"
                    ),
                    "device_id": "stand-pixel-01",
                    "save_to_catalog": False,
                },
            )
            assert chat_resp.status_code == 200, chat_resp.text
            chat_data = chat_resp.json()
            assert "nordelvpn.com" in chat_data["reply_ru"].lower()
            assert (
                "документац" in chat_data["reply_ru"].lower()
                or "изуч" in chat_data["reply_ru"].lower()
            )
    finally:
        map_store.close()
        vault.close()
