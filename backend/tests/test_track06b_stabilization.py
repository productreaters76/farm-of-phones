"""TDD Phase 1 tests for Track 06.B: Paused-Run Auto-Replace, Extensible Condition Block,
Browser `url_bar` Guard, Active-Session Redirect, JPEG OCR Scaling, and AI Scenario Coach.
"""

from __future__ import annotations

import asyncio
import json
import struct
from pathlib import Path
from typing import Any

import httpx
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.pfdp import (
    AckResponsePayload,
    DeviceHelloPayload,
    PfvfCodec,
    ScreenHierarchyPayload,
    ScreenInfo,
    SystemKeyName,
    TouchPathCommandPayload,
    TypeSequenceCommandPayload,
    UiBounds,
    UiNode,
    encode_pfvf_frame,
)
from phonefarm.domain.scenario import ElementSelector
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.engine.incidents import IncidentStore
from phonefarm.engine.runner import RunManager
from phonefarm.vision.ocr import _probe_raster_dimensions, _scale_ocr_box


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-06b", status="ok", duration_ms=3)


class _Track06bMockDriver(DeviceDriver):
    """Controllable mock device driver for Track 06.B backend stabilization tests."""

    def __init__(self, device_id: str = "67031JEA321773") -> None:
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
        self.package_name = "com.android.chrome"
        self.nodes: list[UiNode] = []
        self.typed_texts: list[str] = []
        self.tapped_points: list[tuple[float, float]] = []
        self.launched_urls: list[str] = []
        self.pressed_keys: list[str] = []

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.package_name = package
        self.launched_urls.append(screen_hint or package)
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        snap = ScreenHierarchyPayload(
            package_name=self.package_name,
            activity_name="org.chromium.chrome.browser.ChromeTabbedActivity",
            nodes=list(self.nodes),
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        self.tapped_points.append((pt.x, pt.y))
        return _ok_ack()

    async def send_type_sequence(
        self, sequence: TypeSequenceCommandPayload
    ) -> AckResponsePayload:
        self.typed_texts.append("".join(k.char for k in sequence.keystrokes))
        return _ok_ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        self.pressed_keys.append(key)
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        return _ok_ack()

    async def close(self) -> None:
        return None


async def test_condition_block_missing_text_stops_even_in_sequential_preset() -> None:
    """Problem #6 & User Feedback: A `condition_branch` block on Canvas searching for
    absent text must take the 'Нет' (`__complete__`) route and NEVER run the next block,
    even if `sequential_only` preset was previously selected!
    """
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="cond_false_stops_test",
            name="Тест условия на отсутствующий текст",
            blocks=[
                PipelineBlock(
                    block_id="b1_cond",
                    kind="condition_branch",
                    params={"text_contains": "ДУРАЦКИЙ_ТЕКСТ_КОТОРОГО_ТОЧНО_НЕТ_999"},
                ),
                PipelineBlock(
                    block_id="b2_should_not_run",
                    kind="atomic_step",
                    atomic_action="launch_app",
                    params={
                        "package": "org.fossify.notes",
                        "screen_hint": "https://example.com/should-never-open",
                    },
                ),
            ],
        ),
        registry=svc_reg,
    )

    dev_reg = DeviceRegistry()
    driver = _Track06bMockDriver()
    driver.nodes = [
        UiNode(
            node_id="n1",
            class_name="android.widget.TextView",
            text="Обычная страница магазина",
            bounds=UiBounds(left=40, top=200, right=800, bottom=280),
        )
    ]
    dev_reg.register(driver)

    # Even if user accidentally left RuntimeModuleController in `sequential_only`!
    mod_ctrl = RuntimeModuleController(ai_configured=False)
    mod_ctrl.apply_preset("sequential_only")
    manager = RunManager(registry=dev_reg, module_controller=mod_ctrl)

    run = await manager.start_run(
        device_id=driver.device_id,
        scenario=compiled.scenario,
        delay_scale=0.0,
    )
    done = await manager.wait_for_run(run.run_id, timeout_sec=5.0)
    assert done.status == "completed"
    # Second block MUST NOT have executed!
    assert driver.launched_urls == []
    assert any(
        tr.from_step_id == "b1_cond__condition"
        and tr.to_step_id == "__complete__"
        and tr.transition_kind == "branch_default"
        for tr in done.transitions
    )


async def test_extensible_condition_block_types_resource_id_negation_and_package() -> None:
    """Extensible `condition_branch` supports `text_not_contains`, `resource_id_exists`,
    and `package_is` cleanly.
    """
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="extensible_cond_pipeline",
            name="Расширенный конфиг условий",
            blocks=[
                PipelineBlock(
                    block_id="c1_pkg",
                    kind="condition_branch",
                    params={
                        "condition_type": "package_is",
                        "condition_value": "com.android.chrome",
                    },
                ),
                PipelineBlock(
                    block_id="c2_res",
                    kind="condition_branch",
                    params={
                        "condition_type": "resource_id_exists",
                        "condition_value": "input-1",
                    },
                ),
                PipelineBlock(
                    block_id="c3_not_txt",
                    kind="condition_branch",
                    params={
                        "condition_type": "text_not_contains",
                        "condition_value": "Ошибка 500",
                    },
                ),
                PipelineBlock(
                    block_id="b4_success_launch",
                    kind="atomic_step",
                    atomic_action="launch_app",
                    params={
                        "package": "com.android.chrome",
                        "screen_hint": "https://example.com/passed-all-3-conditions",
                    },
                ),
            ],
        ),
        registry=svc_reg,
    )

    dev_reg = DeviceRegistry()
    driver = _Track06bMockDriver()
    driver.package_name = "com.android.chrome"
    driver.nodes = [
        UiNode(
            node_id="form_first_name",
            class_name="android.widget.EditText",
            resource_id="input-1",
            bounds=UiBounds(left=60, top=420, right=980, bottom=520),
        )
    ]
    dev_reg.register(driver)

    manager = RunManager(registry=dev_reg)
    run = await manager.start_run(
        device_id=driver.device_id,
        scenario=compiled.scenario,
        delay_scale=0.0,
    )
    done = await manager.wait_for_run(run.run_id, timeout_sec=5.0)
    assert done.status == "completed"
    assert driver.launched_urls == ["https://example.com/passed-all-3-conditions"]


async def test_start_run_auto_replaces_stale_paused_operator_run_without_409() -> None:
    """Problem #1: If a previous run is sitting in `paused_operator` or `paused`,
    starting a new run automatically stops the paused run, resolves its pending incident,
    and starts the new scenario without HTTP 409.
    """
    svc_reg = ServiceRegistry.load_default()
    pause_scen = compile_block_pipeline(
        BlockCompileRequest(
            id="pause_first",
            name="Сценарий с паузой",
            blocks=[
                PipelineBlock(
                    block_id="b1_pause",
                    kind="operator_pause",
                    params={"message": "Тестовая пауза оператора"},
                )
            ],
        ),
        registry=svc_reg,
    ).scenario

    quick_scen = compile_block_pipeline(
        BlockCompileRequest(
            id="quick_second",
            name="Быстрый второй запуск",
            blocks=[
                PipelineBlock(
                    block_id="b1_launch",
                    kind="atomic_step",
                    atomic_action="launch_app",
                    params={
                        "package": "com.android.chrome",
                        "screen_hint": "https://automationexercise.com/login",
                    },
                )
            ],
        ),
        registry=svc_reg,
    ).scenario

    dev_reg = DeviceRegistry()
    driver = _Track06bMockDriver()
    dev_reg.register(driver)
    inc_store = IncidentStore()
    manager = RunManager(registry=dev_reg, incident_store=inc_store)

    first = await manager.start_run(
        device_id=driver.device_id,
        scenario=pause_scen,
        delay_scale=0.0,
    )
    for _ in range(40):
        st = manager.get_run(first.run_id)
        if st is not None and st.status == "paused_operator":
            break
        await asyncio.sleep(0.02)
    first_paused = manager.get_run(first.run_id)
    assert first_paused is not None
    assert first_paused.status == "paused_operator"

    second = await manager.start_run(
        device_id=driver.device_id,
        scenario=quick_scen,
        delay_scale=0.0,
    )
    done_second = await manager.wait_for_run(second.run_id, timeout_sec=5.0)
    assert done_second.status == "completed"
    first_after = manager.get_run(first.run_id)
    assert first_after is not None
    assert first_after.status == "stopped"


def test_element_selector_excludes_chrome_url_bar_unless_explicitly_requested() -> None:
    """Problem #3: `class_name: android.widget.EditText` must NEVER accidentally select
    `com.android.chrome:id/url_bar` when searching for a web form input!
    """
    chrome_url_bar = UiNode(
        node_id="omnibox",
        class_name="android.widget.EditText",
        resource_id="com.android.chrome:id/url_bar",
        text="https://www.google.com/recaptcha/api2/demo",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=140, top=110, right=920, bottom=210),
    )
    web_form_input = UiNode(
        node_id="dom_input_1",
        class_name="android.widget.EditText",
        resource_id="input-1",
        text="",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=72, top=560, right=1008, bottom=660),
    )

    generic_edit_selector = ElementSelector(
        any_of=[
            ElementSelector(resource_id="input-1"),
            ElementSelector(class_name="android.widget.EditText"),
        ]
    )
    assert generic_edit_selector.matches(chrome_url_bar) is False
    assert generic_edit_selector.matches(web_form_input) is True

    explicit_omnibox = ElementSelector(resource_id="url_bar")
    assert explicit_omnibox.matches(chrome_url_bar) is True


async def test_google_captcha_hitl_skips_readonly_disabled_inputs_and_pauses_in_chrome() -> None:
    """Problem #3: On Google's official `recaptcha/api2/demo`, `<input id="input-1..3" disabled>`
    are prefilled and read-only (`editable=False`). The scenario must skip typing into read-only
    prefilled fields, skip `hide_kbd` `press_key("back")` so Chrome stays open, and transition
    cleanly to `paused_operator` for HITL handoff.
    """
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="google_captcha_readonly_demo",
            name="Google CAPTCHA HITL Demo",
            blocks=[
                PipelineBlock(
                    block_id="b1_google_captcha",
                    kind="service_action",
                    service_id="google_recaptcha_demo",
                    action_id="captcha_form_hitl",
                )
            ],
        ),
        registry=svc_reg,
    )

    dev_reg = DeviceRegistry()
    driver = _Track06bMockDriver()
    driver.nodes = [
        UiNode(
            node_id="title",
            class_name="android.widget.TextView",
            text="ReCAPTCHA demo",
            bounds=UiBounds(left=48, top=260, right=640, bottom=330),
        ),
        UiNode(
            node_id="n_in1",
            class_name="android.widget.EditText",
            resource_id="input-1",
            text="Jane",
            editable=False,
            bounds=UiBounds(left=60, top=520, right=980, bottom=610),
        ),
        UiNode(
            node_id="n_in2",
            class_name="android.widget.EditText",
            resource_id="input-2",
            text="Smith",
            editable=False,
            bounds=UiBounds(left=60, top=660, right=980, bottom=750),
        ),
        UiNode(
            node_id="n_in3",
            class_name="android.widget.EditText",
            resource_id="input-3",
            text="stopallbots@gmail.com",
            editable=False,
            bounds=UiBounds(left=60, top=800, right=980, bottom=890),
        ),
    ]
    dev_reg.register(driver)
    manager = RunManager(registry=dev_reg)

    run = await manager.start_run(
        device_id=driver.device_id,
        scenario=compiled.scenario,
        delay_scale=0.0,
    )
    for _ in range(50):
        st = manager.get_run(run.run_id)
        if st is not None and st.status == "paused_operator":
            break
        await asyncio.sleep(0.02)

    paused = manager.get_run(run.run_id)
    assert paused is not None
    assert paused.status == "paused_operator"
    assert paused.current_step_id == "b1_google_captcha__pause_for_captcha"
    assert driver.typed_texts == []
    assert driver.pressed_keys == []

    await manager.stop_run(run.run_id)
    stopped = await manager.wait_for_run(run.run_id, timeout_sec=3.0)
    assert stopped.status == "stopped"


def test_probe_jpeg_dimensions_and_scale_ocr_box_for_half_res_pfvf_stream() -> None:
    """Problem #5: Downscaled 540x1212 JPEG inside 1080x2424 PFVF scales OCR bounds 2x."""
    sof0_segment = struct.pack(">BHHB", 8, 1212, 540, 3)
    fake_jpeg = (
        b"\xff\xd8"
        + b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        + b"\xff\xc0"
        + struct.pack(">H", len(sof0_segment) + 2)
        + sof0_segment
        + b"\xff\xd9"
    )
    pfvf = encode_pfvf_frame(
        codec=PfvfCodec.JPEG,
        width=1080,
        height=2424,
        timestamp_ms=1000,
        payload=fake_jpeg,
    )
    assert len(pfvf) > 17
    dims = _probe_raster_dimensions(fake_jpeg)
    assert dims == (540, 1212)

    scaled = _scale_ocr_box(
        UiBounds(left=100, top=200, right=250, bottom=240),
        img_size=(540, 1212),
        frame_size=(1080, 2424),
    )
    assert scaled == UiBounds(left=200, top=400, right=500, bottom=480)


class _StubCoachAiClient:
    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        payload = json.loads(user_prompt)
        assert "steps_summary" in payload
        return {
            "summary_ru": "Сценарий стабилен, но можно ускорить проверку активной сессии.",
            "tips": [
                "Используйте точный resource_id (input-1, login-email) вместо общих EditText.",
                "После human_type скрывайте клавиатуру Gboard перед кликом по нижним кнопкам.",
            ],
            "suggested_condition_patch": {
                "condition_type": "resource_id_exists",
                "condition_value": "slider",
            },
        }


async def test_ai_coach_endpoint_returns_actionable_tips_with_and_without_ai() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    settings = CoreSettings(ai_api_key="agk_test_coach", ai_model="grok-4.7")
    mod_ctrl = RuntimeModuleController.from_settings(settings)
    app = create_app(
        scenarios_dir=repo_root / "scenarios",
        services_dir=repo_root / "services",
        settings=settings,
        module_controller=mod_ctrl,
        ai_generator_client=_StubCoachAiClient(),
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/ai/coach",
            json={"scenario_id": "blueprint_account_auth"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["used_ai"] is True
        assert len(body["tips"]) >= 2
        assert "resource_id" in body["tips"][0]

        mod_ctrl.apply_preset("graph_no_ai")
        fb_resp = await client.post(
            "/api/ai/coach",
            json={"scenario_id": "blueprint_google_and_captcha_hitl"},
        )
        assert fb_resp.status_code == 200
        fb_body = fb_resp.json()
        assert fb_body["used_ai"] is False
        assert len(fb_body["tips"]) >= 1
