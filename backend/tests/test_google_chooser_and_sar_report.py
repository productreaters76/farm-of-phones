"""TDD tests for Track 07.D (Priority 1):
1. Google `accountchooser` selects saved account card (signed out) -> straight to password.
2. Google `accountchooser` taps "Использовать другой аккаунт" when target login is not listed.
3. Auto full-auth when explicit password is set + editable EditText preferred over TextView label
   + Gboard focus retry when Chrome delays keyboard visibility.
4. Non-premature `verify_probe_stage` (no false match on stale `identifierId` EditText)
   + honest САР `RunVerificationReport` summary (`подтверждено блоков 0/1, с предупреждением — 1`).
"""

from __future__ import annotations

from typing import Any

from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.modules import RuntimeModuleController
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
from phonefarm.domain.scenario import ElementSelector
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.engine.runner import RunManager


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-07d", status="ok", duration_ms=2)


class _GoogleFlowMockDriver(DeviceDriver):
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
        self.nodes: list[UiNode] = []
        self.typed_texts: list[str] = []
        self.tapped_points: list[tuple[float, float]] = []
        self.pressed_keys: list[str] = []
        self.on_launch: Any = None
        self.on_tap: Any = None
        self.on_type: Any = None

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        if self.on_launch is not None:
            self.on_launch(package, screen_hint)
        return _ok_ack()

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
        return _ok_ack()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        if self.on_type is not None:
            self.on_type(text)
        self.typed_texts.append(text)
        return _ok_ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        self.pressed_keys.append(key)
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self.nodes.clear()
        return _ok_ack()

    async def close(self) -> None:
        return None


class _WarningVerifierAiClient:
    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        pfvf_frame: bytes | None = None,
    ) -> dict[str, Any]:
        _ = (system_prompt, user_prompt, pfvf_frame)
        return {
            "verified": False,
            "summary_ru": "Форма входа Google открыта, но переход к паролю ещё не завершён.",
        }


def test_empty_template_variable_in_selector_renders_safely_without_matching_everything() -> None:
    sel = ElementSelector(
        any_of=[
            ElementSelector(text_contains="{{b1__login}}"),
            ElementSelector(content_desc="{{b1__login}}"),
        ]
    )
    rendered = sel.render({"b1__login": ""})
    sample_node = UiNode(
        node_id="n1",
        class_name="android.view.View",
        text="Выберите аккаунт",
        content_desc="Выберите аккаунт",
        clickable=True,
        bounds=UiBounds(left=40, top=200, right=900, bottom=300),
    )
    assert rendered.matches(sample_node) is False


async def test_google_accountchooser_selects_saved_signed_out_account_and_types_password() -> None:
    """Saved `ZiA@caminosdejubilacion.com` card on Google accountchooser is tapped directly,
    explicit password upgrades block to full login, editable EditText wins over floating label,
    and delayed Gboard visibility recovers via automatic focus re-tap.
    """
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="google_saved_chooser_login",
            name="Вход Google через карточку ZiA в списке аккаунтов",
            blocks=[
                PipelineBlock(
                    block_id="b1_google",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    ai_enabled=False,
                    params={
                        "login_url": "https://accounts.google.com/AddSession?hl=ru",
                        # Operator left default `safe_adaptive_probe` but entered a real password!
                        "auth_mode": "safe_adaptive_probe",
                        "login": "ZiA@caminosdejubilacion.com",
                        "password": "Test!GooglePass99",
                    },
                )
            ],
        ),
        registry=svc_reg,
    )

    dev_reg = DeviceRegistry()
    driver = _GoogleFlowMockDriver()
    used_another_account = False
    gboard_ready = False
    focus_taps_on_password = 0

    def _set_chooser_dom() -> None:
        driver.nodes = [
            UiNode(
                node_id="url_bar",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text="accounts.google.com/v3/signin/accountchooser",
                editable=True,
                bounds=UiBounds(left=120, top=80, right=960, bottom=170),
            ),
            UiNode(
                node_id="h1",
                class_name="android.widget.TextView",
                text="Выберите аккаунт",
                bounds=UiBounds(left=80, top=320, right=980, bottom=420),
            ),
            UiNode(
                node_id="saved_zia",
                class_name="android.view.View",
                text="ZiA ZiA@caminosdejubilacion.com Вы вышли из аккаунта",
                clickable=True,
                editable=False,
                bounds=UiBounds(left=60, top=520, right=1020, bottom=680),
            ),
            UiNode(
                node_id="use_another",
                class_name="android.view.View",
                text="Использовать другой аккаунт",
                clickable=True,
                editable=False,
                bounds=UiBounds(left=60, top=720, right=1020, bottom=840),
            ),
        ]

    def _set_password_dom() -> None:
        # Note: non-editable floating label appears BEFORE the editable <input> in DOM!
        driver.nodes = [
            UiNode(
                node_id="url_bar",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text="accounts.google.com/v3/signin/challenge/pwd",
                editable=True,
                bounds=UiBounds(left=120, top=80, right=960, bottom=170),
            ),
            UiNode(
                node_id="pwd_floating_label",
                class_name="android.widget.TextView",
                text="Введите пароль",
                editable=False,
                clickable=False,
                bounds=UiBounds(left=90, top=610, right=500, bottom=660),
            ),
            UiNode(
                node_id="pwd_input_real",
                class_name="android.widget.EditText",
                resource_id="",
                content_desc="Введите пароль",
                text="",
                editable=True,
                clickable=True,
                bounds=UiBounds(left=80, top=600, right=1000, bottom=730),
            ),
            UiNode(
                node_id="pwd_next_btn",
                class_name="android.widget.Button",
                text="Далее",
                clickable=True,
                bounds=UiBounds(left=680, top=1120, right=1000, bottom=1230),
            ),
        ]

    driver.on_launch = lambda _pkg, _url: _set_chooser_dom()

    def _on_tap(_x: float, y: float) -> None:
        nonlocal used_another_account, gboard_ready, focus_taps_on_password
        if 720 <= y <= 840:
            used_another_account = True
        elif 520 <= y <= 680 and any(n.node_id == "saved_zia" for n in driver.nodes):
            _set_password_dom()
        elif 600 <= y <= 730 and any(n.node_id == "pwd_input_real" for n in driver.nodes):
            focus_taps_on_password += 1
            if focus_taps_on_password >= 2:
                gboard_ready = True
        elif 1120 <= y <= 1230 and "Test!GooglePass99" in driver.typed_texts:
            driver.nodes = [
                UiNode(
                    node_id="welcome_hdr",
                    class_name="android.widget.TextView",
                    text="Добро пожаловать, ZiA",
                    bounds=UiBounds(left=80, top=360, right=1000, bottom=480),
                )
            ]

    def _on_type(_txt: str) -> None:
        if not gboard_ready:
            raise RuntimeError(
                "gboard typing failed: Gboard soft keyboard is not currently visible"
            )

    driver.on_tap = _on_tap
    driver.on_type = _on_type
    dev_reg.register(driver)

    ctrl = RuntimeModuleController(ai_configured=False, graph_fsm_enabled=True)
    mgr = RunManager(registry=dev_reg, module_controller=ctrl)

    run = await mgr.start_run(
        device_id=driver.device_id,
        scenario=compiled.scenario,
        delay_scale=0.0,
    )
    done = await mgr.wait_for_run(run.run_id, timeout_sec=5.0)

    assert done.status == "completed", done.error_message
    assert used_another_account is False
    assert driver.typed_texts == ["Test!GooglePass99"]
    assert focus_taps_on_password == 2
    assert done.verification_report is not None
    assert done.verification_report.overall_status == "verified"


async def test_google_accountchooser_uses_another_account_and_honest_sar_warning_report() -> None:
    """When target login is NOT in `accountchooser`, block deterministically clicks
    `Использовать другой аккаунт`, does NOT match stale `identifierId` prematurely on
    `verify_probe_stage`, and reports `подтверждено блоков 0/1, с предупреждением — 1`.
    """
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="google_other_account_probe",
            name="Проба нового аккаунта Google через экран выбора",
            blocks=[
                PipelineBlock(
                    block_id="b1_google_probe",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    ai_enabled=True,
                    params={
                        "login_url": "https://accounts.google.com/AddSession?hl=ru",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "fresh.assistive@gmail.com",
                    },
                )
            ],
        ),
        registry=svc_reg,
    )

    # Verify `verify_probe_stage` excludes bare `android.widget.EditText`
    verify_step = next(
        s for s in compiled.scenario.steps if s.id == "b1_google_probe__verify_probe_stage"
    )
    raw_verify_dump = verify_step.model_dump(exclude_none=True)
    any_of_list = raw_verify_dump["selector"]["any_of"]
    assert {"class_name": "android.widget.EditText"} not in any_of_list

    dev_reg = DeviceRegistry()
    driver = _GoogleFlowMockDriver()

    driver.on_launch = lambda _pkg, _url: setattr(
        driver,
        "nodes",
        [
            UiNode(
                node_id="other_acc",
                class_name="android.view.View",
                text="someone.else@gmail.com",
                clickable=True,
                bounds=UiBounds(left=60, top=520, right=1020, bottom=660),
            ),
            UiNode(
                node_id="use_another",
                class_name="android.view.View",
                text="Использовать другой аккаунт",
                clickable=True,
                bounds=UiBounds(left=60, top=700, right=1020, bottom=820),
            ),
        ],
    )

    def _on_tap(_x: float, y: float) -> None:
        if 700 <= y <= 820:
            driver.nodes = [
                UiNode(
                    node_id="email_box",
                    class_name="android.widget.EditText",
                    resource_id="identifierId",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=580, right=1000, bottom=700),
                ),
                UiNode(
                    node_id="next_btn",
                    class_name="android.widget.Button",
                    resource_id="identifierNext",
                    text="Далее",
                    clickable=True,
                    bounds=UiBounds(left=680, top=1100, right=1000, bottom=1210),
                ),
            ]
        elif 1100 <= y <= 1210:
            driver.nodes = [
                UiNode(
                    node_id="pwd_prompt",
                    class_name="android.widget.TextView",
                    text="Введите пароль",
                    bounds=UiBounds(left=80, top=560, right=600, bottom=640),
                )
            ]

    driver.on_tap = _on_tap
    dev_reg.register(driver)

    mod_ctrl = RuntimeModuleController(
        ai_configured=True,
        ai_model="grok-4.7",
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
    )
    advisor = AiSupervisorAdvisor(client=_WarningVerifierAiClient(), module_controller=mod_ctrl)
    mgr = RunManager(registry=dev_reg, incident_advisor=advisor, module_controller=mod_ctrl)

    run = await mgr.start_run(
        device_id=driver.device_id,
        scenario=compiled.scenario,
        delay_scale=0.0,
    )
    done = await mgr.wait_for_run(run.run_id, timeout_sec=5.0)

    assert done.status == "completed", done.error_message
    assert driver.typed_texts == ["fresh.assistive@gmail.com"]
    assert done.verification_report is not None
    assert done.verification_report.overall_status == "partial"
    summary = done.verification_report.summary_ru
    assert "0/1" in summary
    assert "предупреждением — 1" in summary
    assert "подтверждено блоков 1/1" not in summary
