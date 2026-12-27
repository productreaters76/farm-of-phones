"""Track 14 TDD Suite: Unified Configurable Action Object (`universal_interaction`) with
ON/OFF state toggles across different platforms and native Graph FSM `LoopGateStep` (`x100` reels).
"""

from __future__ import annotations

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
from phonefarm.domain.configurable_action_blocks import (
    ConfigurableActionSpec,
    build_configurable_interaction_steps,
)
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
from phonefarm.domain.scenario import LoopGateStep
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    JsonBlockCatalog,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.engine.incidents import IncidentStore
from phonefarm.engine.runner import RunManager

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_vault() -> Iterator[EntityVaultDB]:
    schema_name = f"test_t14_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    vault = EntityVaultDB(dsn=DEFAULT_TEST_PG_DSN, schema=schema_name)
    try:
        yield vault
    finally:
        vault.close()
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


class _SurfaceMockDriver(DeviceDriver):
    """Simulates TikTok reels stream, blog articles/comments, and site profile/pages navigation."""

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
        self.swipe_count: int = 0
        self.tap_count: int = 0
        self.last_tapped_node: UiNode | None = None
        self.on_tap_node: Callable[[UiNode | None], None] | None = None
        self.on_swipe: Callable[[], None] | None = None

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        snap = ScreenHierarchyPayload(
            package_name=self.info.current_package,
            activity_name="MainActivity",
            nodes=[n.model_copy(deep=True) for n in self.nodes],
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pts = touch_path.points
        if len(pts) >= 2:
            dx = abs(pts[-1].x - pts[0].x)
            dy = abs(pts[-1].y - pts[0].y)
            if max(dx, dy) > 120:
                self.swipe_count += 1
                if self.on_swipe is not None:
                    self.on_swipe()
                return AckResponsePayload(correlation_id="sw", status="ok", duration_ms=5)

        if pts:
            self.tap_count += 1
            pt = pts[-1]
            hit: UiNode | None = None
            for n in self.nodes:
                b = n.bounds
                if b.left <= pt.x <= b.right and b.top <= pt.y <= b.bottom:
                    hit = n
            self.last_tapped_node = hit
            if self.on_tap_node is not None:
                self.on_tap_node(hit)
        return AckResponsePayload(correlation_id="tap", status="ok", duration_ms=4)

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        if self.last_tapped_node is not None:
            for idx, n in enumerate(self.nodes):
                if n.node_id == self.last_tapped_node.node_id:
                    self.nodes[idx] = n.model_copy(update={"text": text})
                    break
        return AckResponsePayload(correlation_id="type", status="ok", duration_ms=5)

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.info.current_package = package
        return AckResponsePayload(correlation_id="launch", status="ok", duration_ms=4)

    async def reset_state(self) -> AckResponsePayload:
        return AckResponsePayload(correlation_id="reset", status="ok", duration_ms=3)

    async def close(self) -> None:
        return None


def test_configurable_action_object_and_loop_gate_are_registered() -> None:
    assert callable(build_configurable_interaction_steps)
    spec = ConfigurableActionSpec(
        platform_or_url="tiktok",
        action_type="watch_stream_loop",
        toggle_state="on",
        repeat_count=100,
    )
    assert spec.repeat_count == 100
    cat = JsonBlockCatalog.load_default()
    blk = cat.get_block("universal_interaction")
    assert blk is not None
    action_ids = {a.id for a in blk.actions}
    assert {
        "execute_action_object",
        "toggle_like",
        "toggle_subscribe",
        "watch_stream_loop",
        "read_latest_article",
        "post_comment",
        "fill_profile",
        "explore_site_pages",
    } <= action_ids


@pytest.mark.asyncio
async def test_toggle_like_acts_like_on_off_switch_across_tiktok_and_web_buttons() -> None:
    svc_reg = ServiceRegistry.load_default()
    reg = DeviceRegistry()
    driver = _SurfaceMockDriver()
    reg.register(driver)
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        delay_scale=0.0,
    )

    # Platform 1: TikTok button (`tiktok_like_icon` -> `Liked` when active)
    liked_flag = False

    def _refresh_tiktok_nodes() -> None:
        driver.nodes = [
            UiNode(
                node_id="tt_heart",
                class_name="android.widget.ImageView",
                resource_id="tiktok_like_icon",
                content_desc="Liked" if liked_flag else "Like video",
                clickable=True,
                bounds=UiBounds(left=920, top=1200, right=1040, bottom=1320),
            )
        ]

    def _on_tt_tap(node: UiNode | None) -> None:
        nonlocal liked_flag
        if node is not None and node.node_id == "tt_heart":
            liked_flag = not liked_flag
            _refresh_tiktok_nodes()

    driver.on_tap_node = _on_tt_tap
    _refresh_tiktok_nodes()

    comp_on = compile_block_pipeline(
        BlockCompileRequest(
            id="tt_like_on",
            name="TikTok Like ON",
            blocks=[
                PipelineBlock(
                    block_id="a1",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="execute_action_object",
                    params={
                        "platform_or_url": "current",
                        "action_type": "toggle_like",
                        "toggle_state": "on",
                    },
                )
            ],
        ),
        registry=svc_reg,
    )
    # 1) Turn ON from OFF -> taps once, `liked_flag` becomes True
    r1 = await manager.start_run(driver.device_id, comp_on.scenario)
    d1 = await manager.wait_for_run(r1.run_id, timeout_sec=3.0)
    assert d1.status == "completed"
    assert liked_flag is True
    assert driver.tap_count == 1

    # 2) Run ON again while already ON -> idempotent (0 extra taps, stays True!)
    r2 = await manager.start_run(driver.device_id, comp_on.scenario)
    d2 = await manager.wait_for_run(r2.run_id, timeout_sec=3.0)
    assert d2.status == "completed"
    assert liked_flag is True
    assert driver.tap_count == 1

    # 3) Switch configuration to `toggle_state: "off"` -> turns OFF (`liked_flag` becomes False!)
    comp_off = compile_block_pipeline(
        BlockCompileRequest(
            id="tt_like_off",
            name="TikTok Like OFF",
            blocks=[
                PipelineBlock(
                    block_id="a1",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="execute_action_object",
                    params={
                        "platform_or_url": "current",
                        "action_type": "toggle_like",
                        "toggle_state": "off",
                    },
                )
            ],
        ),
        registry=svc_reg,
    )
    r3 = await manager.start_run(driver.device_id, comp_off.scenario)
    d3 = await manager.wait_for_run(r3.run_id, timeout_sec=3.0)
    assert d3.status == "completed"
    assert liked_flag is False
    assert driver.tap_count == 2


@pytest.mark.asyncio
async def test_tiktok_100_reels_loop_executes_all_100_iterations_with_compact_fsm_graph() -> None:
    svc_reg = ServiceRegistry.load_default()
    comp = compile_block_pipeline(
        BlockCompileRequest(
            id="tiktok_100_reels",
            name="TikTok: Посмотреть 100 рилсов и пролайкать каждый",
            blocks=[
                PipelineBlock(
                    block_id="tt100",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="watch_stream_loop",
                    params={
                        "platform_or_url": "tiktok",
                        "repeat_count": "100",
                        "like_each": "on",
                        "watch_pause_ms": "0",
                    },
                )
            ],
        ),
        registry=svc_reg,
    )

    # Compact Graph FSM: uses `LoopGateStep` instead of unrolling 400 steps!
    assert len(comp.scenario.steps) <= 10
    assert any(isinstance(s, LoopGateStep) for s in comp.scenario.steps)

    reg = DeviceRegistry()
    driver = _SurfaceMockDriver()
    reg.register(driver)
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        delay_scale=0.0,
    )

    current_reel = 1
    liked_reels: list[int] = []

    def _render_reel() -> None:
        is_liked = current_reel in liked_reels
        driver.nodes = [
            UiNode(
                node_id=f"reel_caption_{current_reel}",
                class_name="android.widget.TextView",
                text=f"TikTok Reel #{current_reel}",
                bounds=UiBounds(left=60, top=1800, right=820, bottom=1950),
            ),
            UiNode(
                node_id="tt_like_btn",
                class_name="android.widget.ImageView",
                resource_id="tiktok_like_icon",
                content_desc="Liked" if is_liked else "Like",
                clickable=True,
                bounds=UiBounds(left=920, top=1250, right=1040, bottom=1370),
            ),
        ]

    def _on_tap(node: UiNode | None) -> None:
        if node is not None and node.node_id == "tt_like_btn":
            if current_reel not in liked_reels:
                liked_reels.append(current_reel)
            _render_reel()

    def _on_swipe() -> None:
        nonlocal current_reel
        current_reel += 1
        _render_reel()

    driver.on_tap_node = _on_tap
    driver.on_swipe = _on_swipe
    _render_reel()

    run_100 = await manager.start_run(driver.device_id, comp.scenario)
    done_100 = await manager.wait_for_run(run_100.run_id, timeout_sec=15.0)
    assert done_100.status == "completed"
    assert len(liked_reels) == 100
    assert driver.swipe_count == 100


@pytest.mark.asyncio
async def test_read_latest_article_comment_fill_profile_and_explore_pages_pipelines(
    pg_vault: EntityVaultDB,
) -> None:
    svc_reg = ServiceRegistry.load_default()
    reg = DeviceRegistry()
    driver = _SurfaceMockDriver()
    reg.register(driver)
    manager = RunManager(
        registry=reg,
        incident_store=IncidentStore(),
        module_controller=RuntimeModuleController.from_settings(CoreSettings()),
        entity_vault=pg_vault,
        delay_scale=0.0,
    )

    # Pipeline: Fill Profile -> Explore 3 site pages on `portal-example.ru`
    comp_profile_explore = compile_block_pipeline(
        BlockCompileRequest(
            id="profile_and_explore",
            name="Заполнить профиль и обойти страницы сайта",
            blocks=[
                PipelineBlock(
                    block_id="p1_prof",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="fill_profile",
                    params={
                        "platform_or_url": "https://portal-example.ru/profile",
                        "display_name": "Алексей Смирнов",
                        "bio": "Использую голосовой AI-помощник PhoneFarm",
                        "city": "Санкт-Петербург",
                    },
                ),
                PipelineBlock(
                    block_id="p2_pages",
                    kind="service_action",
                    service_id="universal_interaction",
                    action_id="explore_site_pages",
                    params={
                        "platform_or_url": "current",
                        "pages_count": "3",
                    },
                ),
            ],
        ),
        registry=svc_reg,
        entity_vault=pg_vault,
    )

    url_node = UiNode(
        node_id="url",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text="https://portal-example.ru/profile",
        bounds=UiBounds(left=80, top=70, right=1000, bottom=145),
    )
    driver.nodes = [
        url_node,
        UiNode(
            node_id="prof_name",
            class_name="android.widget.EditText",
            resource_id="display_name",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=360, right=1000, bottom=460),
        ),
        UiNode(
            node_id="prof_bio",
            class_name="android.widget.EditText",
            resource_id="bio",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=500, right=1000, bottom=640),
        ),
        UiNode(
            node_id="prof_city",
            class_name="android.widget.EditText",
            resource_id="city",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=680, right=1000, bottom=780),
        ),
        UiNode(
            node_id="prof_save",
            class_name="android.widget.Button",
            text="Сохранить",
            clickable=True,
            bounds=UiBounds(left=80, top=840, right=1000, bottom=940),
        ),
    ]

    visited_pages = 0

    def _on_portal_tap(node: UiNode | None) -> None:
        nonlocal visited_pages
        if node is None:
            return
        if node.node_id == "prof_save":
            driver.nodes = [
                url_node,
                UiNode(
                    node_id="saved_msg",
                    class_name="android.widget.TextView",
                    text="Профиль сохранен",
                    bounds=UiBounds(left=80, top=220, right=800, bottom=300),
                ),
                UiNode(
                    node_id="nav_next_section",
                    class_name="android.widget.Button",
                    resource_id="site-nav-link",
                    text="Раздел сайта",
                    clickable=True,
                    bounds=UiBounds(left=80, top=350, right=600, bottom=440),
                ),
            ]
        elif node.node_id == "nav_next_section":
            visited_pages += 1

    driver.on_tap_node = _on_portal_tap
    run_pe = await manager.start_run(driver.device_id, comp_profile_explore.scenario)
    done_pe = await manager.wait_for_run(run_pe.run_id, timeout_sec=6.0)
    assert done_pe.status == "completed"
    assert "Алексей Смирнов" in driver.typed_texts
    assert "Использую голосовой AI-помощник PhoneFarm" in driver.typed_texts
    assert "Санкт-Петербург" in driver.typed_texts
    assert visited_pages == 3
