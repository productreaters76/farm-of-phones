"""TDD tests for Track 07: Closed-Loop Control System (САР), EntityVaultDB,
Modular JSON Blocks (./blocks/*.json), Adaptive Multi-Service Login,
Strict 3-Tier Cascade (Algorithm -> Algorithm+AI -> Operator), CAPTCHA Safety Interlock,
Missing-Credential Operator Prompt -> DB Persistence, and 3-Level Correctness Report.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx

from phonefarm.ai.advisor import AiSupervisorAdvisor
from phonefarm.ai.modules import RuntimeModuleController
from phonefarm.api.app import create_app
from phonefarm.config import CoreSettings
from phonefarm.dal.base import DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.entity_vault import (
    EntityVaultDB,
    normalize_service_domain,
)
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
from phonefarm.domain.scenario import (
    HumanTypeStep,
    StepPostCheck,
    parse_scenario_text,
)
from phonefarm.domain.service_blocks import (
    BlockCompileRequest,
    JsonBlockCatalog,
    PipelineBlock,
    ServiceRegistry,
    compile_block_pipeline,
)
from phonefarm.engine.incidents import (
    detect_active_security_widget,
    is_protected_security_widget,
)
from phonefarm.engine.runner import RunManager


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id="ack-t07", status="ok", duration_ms=2)


class _Track07MockDriver(DeviceDriver):
    """Controllable mock smartphone driver simulating dynamic web DOMs, disabled inputs,
    shifted Submit buttons, and multi-service login screens.
    """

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
        self.activity_name = "org.chromium.chrome.browser.ChromeTabbedActivity"
        self.current_url = ""
        self.nodes: list[UiNode] = []
        self.typed_texts: list[str] = []
        self.tapped_points: list[tuple[float, float]] = []
        self.launched_urls: list[str] = []
        self.pressed_keys: list[str] = []
        self.on_launch: Any = None
        self.on_tap: Any = None
        self.on_type: Any = None

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self.package_name = package
        self.current_url = screen_hint
        self.launched_urls.append(screen_hint or package)
        if self.on_launch is not None:
            self.on_launch(package, screen_hint)
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        snap = ScreenHierarchyPayload(
            package_name=self.package_name,
            activity_name=self.activity_name,
            nodes=list(self.nodes),
        )
        self.latest_hierarchy = snap
        return snap

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        self.tapped_points.append((pt.x, pt.y))
        if self.on_tap is not None:
            self.on_tap(pt.x, pt.y, touch_path)
        return _ok_ack()

    async def send_type_sequence(self, sequence: TypeSequenceCommandPayload) -> AckResponsePayload:
        text = "".join(k.char for k in sequence.keystrokes)
        self.typed_texts.append(text)
        if self.on_type is not None:
            self.on_type(text)
        return _ok_ack()

    async def press_key(self, key: SystemKeyName) -> AckResponsePayload:
        self.pressed_keys.append(key)
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self.nodes.clear()
        return _ok_ack()

    async def close(self) -> None:
        return None


class _ScriptedAiClient:
    """Offline structured AI mock recording prompts and returning scripted responses."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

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
                "has_frame": pfvf_frame is not None,
            }
        )
        if not self._responses:
            return {"action": "escalate_human", "reason": "No scripted AI responses left"}
        return self._responses.pop(0)


def test_entity_vault_db_device_entities_credentials_and_domain_profiles(
    tmp_path: Path,
) -> None:
    """1. Unified Entity DB stores phone entities, per-phone credentials, and domain memory."""
    assert normalize_service_domain("https://accounts.google.com/AddSession?hl=ru") == "google.com"
    assert normalize_service_domain("https://passport.yandex.ru/auth") == "ya.ru"
    assert normalize_service_domain("https://ya.ru/") == "ya.ru"
    assert normalize_service_domain("https://mail.proton.com/u/0/inbox") == "proton.me"
    assert normalize_service_domain("https://account.proton.me/login") == "proton.me"
    assert (
        normalize_service_domain("https://www.automationexercise.com/login")
        == "automationexercise.com"
    )

    db_file = tmp_path / "entities.db"
    profiles_file = tmp_path / "domain_profiles.json"
    vault = EntityVaultDB(
        db_path=db_file,
        domain_profiles_path=profiles_file,
        seed_defaults=True,
    )

    vault.upsert_device_entity(
        device_id="67031JEA321773",
        display_name="Pixel 10a Основной",
        model="Pixel 10a",
        driver_kind="physical",
    )
    vault.upsert_device_entity(
        device_id="virtual-phone-02",
        display_name="Виртуальный телефон #2",
        model="Virtual Chromium",
        driver_kind="virtual",
    )
    entities = vault.list_device_entities()
    assert {e.device_id for e in entities} >= {"67031JEA321773", "virtual-phone-02"}

    seeded_ae = vault.get_credentials("67031JEA321773", "https://automationexercise.com/login")
    assert seeded_ae is not None
    assert seeded_ae.login == "phonefarm.verified.20261220@mailinator.com"
    assert seeded_ae.password == "PfLive!Pass2026"

    vault.upsert_credentials(
        device_id="67031JEA321773",
        service_domain="https://ya.ru",
        login="pixel10a.user@yandex.ru",
        password="YaSecret!10a",
    )
    c_p10 = vault.get_credentials("67031JEA321773", "passport.yandex.ru")
    assert c_p10 is not None
    assert c_p10.login == "pixel10a.user@yandex.ru"
    assert vault.get_credentials("virtual-phone-02", "ya.ru") is None

    vault.save_domain_step_override(
        "https://passport.yandex.ru/auth",
        "type_login",
        {"selector": {"resource_id": "passp-field-login-v2"}},
    )
    assert profiles_file.is_file()

    reloaded = EntityVaultDB(
        db_path=db_file,
        domain_profiles_path=profiles_file,
        seed_defaults=False,
    )
    ya_prof = reloaded.get_domain_profile("https://ya.ru")
    assert ya_prof.domain == "ya.ru"
    assert ya_prof.step_overrides["type_login"]["selector"] == {
        "resource_id": "passp-field-login-v2"
    }


def test_json_blocks_catalog_and_adaptive_web_login_compilation() -> None:
    """2. Modular JSON blocks load from ./blocks/*.json and compile multi-service chains."""
    catalog = JsonBlockCatalog.load_default()
    block_ids = {b.id for b in catalog.list_blocks()}
    assert {
        "adaptive_web_login",
        "automationexercise",
        "google_search",
        "google_account",
        "google_recaptcha_demo",
        "fossify_notes",
        "android_settings",
        "condition_branch",
        "operator_pause",
    } <= block_ids

    svc_reg = ServiceRegistry.load_default()
    adaptive_svc = svc_reg.get_service("adaptive_web_login")
    assert adaptive_svc is not None
    assert adaptive_svc.get_action("adaptive_login") is not None

    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="multi_service_adaptive_chain",
            name="Цепочка адаптивного входа (Google -> Яндекс -> Proton)",
            blocks=[
                PipelineBlock(
                    block_id="b1_google",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    params={
                        "login_url": "https://accounts.google.com/AddSession?hl=ru",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "probe.zia@gmail.com",
                    },
                ),
                PipelineBlock(
                    block_id="b2_yandex",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    params={
                        "login_url": "https://passport.yandex.ru/auth",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "probe.zia@yandex.ru",
                    },
                ),
                PipelineBlock(
                    block_id="b3_proton",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    params={
                        "login_url": "https://account.proton.me/login",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "probe.zia@proton.me",
                    },
                ),
            ],
        ),
        registry=svc_reg,
    )
    step_ids = [s.id for s in compiled.scenario.steps]
    assert any(sid.startswith("b1_google__") for sid in step_ids)
    assert any(sid.startswith("b2_yandex__") for sid in step_ids)
    assert any(sid.startswith("b3_proton__") for sid in step_ids)


async def test_step_post_check_rejects_disabled_and_refreshes_submit_coords() -> None:
    """3. StepPostCheck catches disabled fields and re-taps shifted Submit button."""
    dev_reg = DeviceRegistry()
    driver = _Track07MockDriver()
    driver.nodes = [
        UiNode(
            node_id="n_disabled",
            class_name="android.widget.EditText",
            resource_id="input-1",
            text="Jane",
            editable=False,
            clickable=False,
            bounds=UiBounds(left=60, top=400, right=980, bottom=510),
        )
    ]
    dev_reg.register(driver)

    ctrl_no_ai = RuntimeModuleController(ai_configured=False, ai_healing_enabled=False)
    mgr = RunManager(registry=dev_reg, module_controller=ctrl_no_ai)
    scen_disabled = parse_scenario_text(
        """
schema_version: "1.5"
id: "disabled_input_guard"
name: "Запрет ложного зелёного на disabled поле"
steps:
  - id: "fill_first_name"
    action: "human_type"
    optional: true
    selector:
      resource_id: "input-1"
    text: "PhoneFarm"
    post_check:
      require_editable: true
"""
    )
    first_step = scen_disabled.steps[0]
    assert isinstance(first_step, HumanTypeStep)
    assert first_step.post_check == StepPostCheck(require_editable=True)

    r1 = await mgr.start_run(device_id=driver.device_id, scenario=scen_disabled, delay_scale=0.0)
    done1 = await mgr.wait_for_run(r1.run_id, timeout_sec=3.0)
    assert done1.status == "failed"
    err_low = (done1.error_message or "").lower()
    assert "disabled" in err_low or "недоступно" in err_low

    tap_count = 0

    def _on_tap_shift(_x: float, y: float, _tp: TouchPathCommandPayload) -> None:
        nonlocal tap_count
        tap_count += 1
        if y < 1320:
            driver.nodes = [
                UiNode(
                    node_id="submit_shifted",
                    class_name="android.widget.Button",
                    resource_id="recaptcha-demo-submit",
                    text="Submit",
                    clickable=True,
                    bounds=UiBounds(left=80, top=1390, right=420, bottom=1490),
                )
            ]
        else:
            driver.nodes = [
                UiNode(
                    node_id="success_banner",
                    class_name="android.widget.TextView",
                    text="Verification Success... Hooray!",
                    bounds=UiBounds(left=60, top=300, right=960, bottom=420),
                )
            ]

    driver.on_tap = _on_tap_shift
    driver.nodes = [
        UiNode(
            node_id="submit_initial",
            class_name="android.widget.Button",
            resource_id="recaptcha-demo-submit",
            text="Submit",
            clickable=True,
            bounds=UiBounds(left=80, top=1160, right=420, bottom=1260),
        )
    ]
    scen_submit = parse_scenario_text(
        """
schema_version: "1.5"
id: "submit_post_check_reclick"
name: "Пост-проверка клика Submit при сдвиге координат"
steps:
  - id: "tap_submit"
    action: "human_tap"
    selector:
      resource_id: "recaptcha-demo-submit"
    post_check:
      settle_ms: 50
      retry_tap_on_mismatch: true
      expect_any_selector:
        text_contains: "Verification Success"
"""
    )
    r2 = await mgr.start_run(device_id=driver.device_id, scenario=scen_submit, delay_scale=0.0)
    done2 = await mgr.wait_for_run(r2.run_id, timeout_sec=3.0)
    assert done2.status == "completed", done2.error_message
    assert tap_count == 2


async def test_captcha_safety_interlock_hints_when_active_and_unblocks_ai_after_solve() -> None:
    """4. Safety Interlock blocks any click on active CAPTCHA & gives Russian hint to Tier 3,
    but does NOT block Tier 2 AI on `id=recaptcha-demo-submit` after human already solved CAPTCHA.
    """
    active_captcha_node = UiNode(
        node_id="rc_anchor",
        class_name="android.widget.CheckBox",
        resource_id="recaptcha-anchor",
        text="I'm not a robot",
        clickable=True,
        checked=False,
        bounds=UiBounds(left=80, top=900, right=620, bottom=1040),
    )
    normal_submit_node = UiNode(
        node_id="rc_submit",
        class_name="android.widget.Button",
        resource_id="recaptcha-demo-submit",
        text="Submit",
        clickable=True,
        bounds=UiBounds(left=80, top=1390, right=420, bottom=1490),
    )
    page_heading_node = UiNode(
        node_id="rc_heading",
        class_name="android.widget.TextView",
        text="ReCAPTCHA demo",
        bounds=UiBounds(left=60, top=160, right=700, bottom=240),
    )

    assert is_protected_security_widget(active_captcha_node) is True
    assert is_protected_security_widget(normal_submit_node) is False

    gate_active = detect_active_security_widget(
        ScreenHierarchyPayload(
            package_name="com.android.chrome",
            nodes=[page_heading_node, active_captcha_node, normal_submit_node],
        ),
        [],
    )
    assert gate_active is not None
    assert "captcha" in gate_active.lower() or "капч" in gate_active.lower()

    solved_captcha_node = active_captcha_node.model_copy(update={"checked": True})
    gate_after_solve = detect_active_security_widget(
        ScreenHierarchyPayload(
            package_name="com.android.chrome",
            nodes=[page_heading_node, solved_captcha_node, normal_submit_node],
        ),
        [],
    )
    assert gate_after_solve is None

    dev_reg = DeviceRegistry()
    driver = _Track07MockDriver()
    driver.nodes = [page_heading_node, solved_captcha_node, normal_submit_node]

    def _on_submit_tap(_x: float, y: float, _tp: TouchPathCommandPayload) -> None:
        assert y > 1300
        driver.nodes = [
            UiNode(
                node_id="ok_msg",
                class_name="android.widget.TextView",
                text="Verification Success... Hooray!",
                bounds=UiBounds(left=60, top=300, right=960, bottom=420),
            )
        ]

    driver.on_tap = _on_submit_tap
    dev_reg.register(driver)

    scripted_ai = _ScriptedAiClient(
        [
            {
                "action": "patch_step_and_retry",
                "patched_selector": {"resource_id": "recaptcha-demo-submit"},
                "reason": "Капча уже пройдена человеком; обновил селектор кнопки Submit.",
            }
        ]
    )
    mod_ctrl = RuntimeModuleController(
        ai_configured=True,
        ai_model="grok-4.7",
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
    )
    advisor = AiSupervisorAdvisor(client=scripted_ai, module_controller=mod_ctrl)
    mgr = RunManager(
        registry=dev_reg,
        incident_advisor=advisor,
        module_controller=mod_ctrl,
    )
    scen = parse_scenario_text(
        """
schema_version: "1.5"
id: "post_captcha_ai_submit"
name: "AI дожимает Submit после ручной капчи"
steps:
  - id: "tap_submit"
    action: "human_tap"
    timeout_ms: 80
    selector:
      resource_id: "wrong-submit-id"
  - id: "verify_hooray"
    action: "assert_element"
    timeout_ms: 400
    selector:
      text_contains: "Verification Success"
"""
    )
    run = await mgr.start_run(
        device_id=driver.device_id,
        scenario=scen,
        delay_scale=0.0,
        pause_on_error=False,
    )
    done = await mgr.wait_for_run(run.run_id, timeout_sec=4.0)
    assert done.status == "completed", done.error_message
    assert len(scripted_ai.calls) == 1
    assert len(done.config_overrides) == 1
    ov = done.config_overrides[0]
    assert ov.step_id == "tap_submit"
    assert ov.previous_config["selector"]["resource_id"] == "wrong-submit-id"
    assert ov.new_config["selector"]["resource_id"] == "recaptcha-demo-submit"


async def test_3tier_ai_hot_override_persist_to_scenario_and_domain_profile_and_rollback(
    tmp_path: Path,
) -> None:
    """5. Hot JSON override keeps successful steps intact, and REST API persists or rolls back."""
    db_file = tmp_path / "vault.db"
    profiles_file = tmp_path / "domain_profiles.json"
    vault = EntityVaultDB(db_path=db_file, domain_profiles_path=profiles_file)

    scripted_ai = _ScriptedAiClient(
        [
            {
                "action": "patch_step_and_retry",
                "patched_selector": {"resource_id": "passp-field-login"},
                "reason": "На странице Яндекс ID поле логина имеет resource_id=passp-field-login.",
            }
        ]
    )
    settings = CoreSettings(ai_api_key="agk_test_key_track07", ai_model="grok-4.7")
    mod_ctrl = RuntimeModuleController.from_settings(settings)
    advisor = AiSupervisorAdvisor(client=scripted_ai, module_controller=mod_ctrl)

    app = create_app(
        settings=settings,
        module_controller=mod_ctrl,
        incident_advisor=advisor,
        entity_vault=vault,
    )
    driver = _Track07MockDriver()
    driver.nodes = [
        UiNode(
            node_id="ya_login_input",
            class_name="android.widget.EditText",
            resource_id="passp-field-login",
            text="",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=620, right=1000, bottom=740),
        )
    ]
    app.state.registry.register(driver)

    scen_yaml = """
schema_version: "1.5"
id: "yandex_hot_patch_demo"
name: "Адаптация входа Яндекс ID"
variables:
  login_url: "https://passport.yandex.ru/auth"
  user_login: "zia.adaptive@yandex.ru"
steps:
  - id: "b1_ya__open"
    block_id: "b1_ya"
    service_id: "adaptive_web_login"
    action: "launch_app"
    package: "com.android.chrome"
    screen_hint: "{{login_url}}"
  - id: "b1_ya__type_login"
    block_id: "b1_ya"
    service_id: "adaptive_web_login"
    action: "human_type"
    timeout_ms: 80
    selector:
      resource_id: "legacy-nonexistent-login-id"
    text: "{{user_login}}"
"""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        up = await client.post("/api/scenarios", json={"raw_text": scen_yaml})
        assert up.status_code == 200

        start = await client.post(
            "/api/runs",
            json={
                "device_id": driver.device_id,
                "scenario_id": "yandex_hot_patch_demo",
                "variables": {},
                "delay_scale": 0.0,
                "pause_on_error": True,
            },
        )
        assert start.status_code == 200
        run_id = start.json()["run_id"]

        done = await app.state.run_manager.wait_for_run(run_id, timeout_sec=4.0)
        assert done.status == "completed"
        assert driver.typed_texts == ["zia.adaptive@yandex.ru"]
        assert len(done.config_overrides) == 1
        ov = done.config_overrides[0]
        assert ov.status == "active"
        assert all(item.step_id != "b1_ya__open" for item in done.config_overrides)

        p_resp = await client.post(f"/api/runs/{run_id}/overrides/{ov.override_id}/persist")
        assert p_resp.status_code == 200
        assert p_resp.json()["override"]["status"] == "persisted"

        updated_scen = await client.get("/api/scenarios/yandex_hot_patch_demo")
        assert updated_scen.status_code == 200
        step2 = next(s for s in updated_scen.json()["steps"] if s["id"] == "b1_ya__type_login")
        assert step2["selector"]["resource_id"] == "passp-field-login"

        ya_profile = vault.get_domain_profile("https://ya.ru")
        assert ya_profile.step_overrides["type_login"]["selector"] == {
            "resource_id": "passp-field-login"
        }

        rb_resp = await client.post(f"/api/runs/{run_id}/overrides/{ov.override_id}/rollback")
        assert rb_resp.status_code == 200
        assert rb_resp.json()["override"]["status"] == "rolled_back"

        reverted_scen = await client.get("/api/scenarios/yandex_hot_patch_demo")
        step2_rev = next(s for s in reverted_scen.json()["steps"] if s["id"] == "b1_ya__type_login")
        assert step2_rev["selector"]["resource_id"] == "legacy-nonexistent-login-id"


async def test_missing_entity_credentials_prompts_operator_saves_to_db_and_reruns(
    tmp_path: Path,
) -> None:
    """6. When phone entity lacks credentials in EntityVaultDB, runner immediately signals Operator
    (without calling AI), accepts credentials via API, persists to DB, and reruns!
    """
    vault = EntityVaultDB(db_path=tmp_path / "entities_prompt.db", seed_defaults=False)
    scripted_ai = _ScriptedAiClient([])
    settings = CoreSettings(ai_api_key="agk_test_key_track07", ai_model="grok-4.7")
    mod_ctrl = RuntimeModuleController.from_settings(settings)
    advisor = AiSupervisorAdvisor(client=scripted_ai, module_controller=mod_ctrl)

    app = create_app(
        settings=settings,
        module_controller=mod_ctrl,
        incident_advisor=advisor,
        entity_vault=vault,
    )
    driver = _Track07MockDriver(device_id="67031JEA321773")

    def _setup_proton_dom() -> None:
        driver.nodes = [
            UiNode(
                node_id="p_user",
                class_name="android.widget.EditText",
                resource_id="username",
                content_desc="Email or username",
                editable=True,
                clickable=True,
                bounds=UiBounds(left=80, top=520, right=1000, bottom=630),
            ),
            UiNode(
                node_id="p_pass",
                class_name="android.widget.EditText",
                resource_id="password",
                content_desc="Password",
                editable=True,
                clickable=True,
                bounds=UiBounds(left=80, top=680, right=1000, bottom=790),
            ),
            UiNode(
                node_id="p_submit",
                class_name="android.widget.Button",
                text="Sign in",
                clickable=True,
                bounds=UiBounds(left=80, top=860, right=1000, bottom=970),
            ),
        ]

    _setup_proton_dom()
    driver.on_tap = lambda _x, y, _tp: (
        setattr(
            driver,
            "nodes",
            [
                UiNode(
                    node_id="p_inbox",
                    class_name="android.widget.TextView",
                    text="Inbox",
                    bounds=UiBounds(left=40, top=160, right=400, bottom=240),
                )
            ],
        )
        if y > 820
        else None
    )
    app.state.registry.register(driver)

    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="proton_vault_login",
            name="Вход в Proton из БД сущностей",
            blocks=[
                PipelineBlock(
                    block_id="b1_proton",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    params={
                        "login_url": "https://account.proton.me/login",
                        "auth_mode": "full_or_ask_operator",
                        "login": "",
                        "password": "",
                    },
                )
            ],
        ),
        registry=app.state.service_registry,
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            "/api/runs",
            json={
                "device_id": driver.device_id,
                "raw_scenario_text": compiled.raw_text,
                "variables": {},
                "delay_scale": 0.0,
                "pause_on_error": True,
            },
        )
        assert r1.status_code == 200
        run1_id = r1.json()["run_id"]

        for _ in range(80):
            cur = app.state.run_manager.get_run(run1_id)
            if cur is not None and cur.status == "paused_operator":
                break
            await asyncio.sleep(0.015)

        paused = app.state.run_manager.get_run(run1_id)
        assert paused is not None
        assert paused.status == "paused_operator"
        assert paused.pause_reason == "missing_credentials"
        assert paused.credential_request is not None
        assert paused.credential_request.device_id == "67031JEA321773"
        assert paused.credential_request.service_domain == "proton.me"
        assert "login" in paused.credential_request.missing_fields
        assert "password" in paused.credential_request.missing_fields
        assert len(scripted_ai.calls) == 0

        cred_resp = await client.post(
            f"/api/runs/{run1_id}/credentials",
            json={
                "login": "zia.pixel10a@proton.me",
                "password": "Proton!VaultPass2026",
            },
        )
        assert cred_resp.status_code == 200
        for response in (
            cred_resp,
            await client.get(f"/api/runs/{run1_id}"),
            await client.get("/api/runs"),
        ):
            assert response.status_code == 200
            assert "Proton!VaultPass2026" not in response.text
            assert "zia.pixel10a@proton.me" not in response.text

        done1 = await app.state.run_manager.wait_for_run(run1_id, timeout_sec=5.0)
        assert done1.status == "completed", done1.error_message
        assert "zia.pixel10a@proton.me" in driver.typed_texts
        assert "Proton!VaultPass2026" in driver.typed_texts

        saved = vault.get_credentials(
            "67031JEA321773", "proton.me", include_wildcard_fallback=False
        )
        assert saved is not None
        assert saved.login == "zia.pixel10a@proton.me"

        driver.typed_texts.clear()
        _setup_proton_dom()
        r2 = await client.post(
            "/api/runs",
            json={
                "device_id": driver.device_id,
                "raw_scenario_text": compiled.raw_text,
                "variables": {},
                "delay_scale": 0.0,
                "pause_on_error": True,
            },
        )
        assert r2.status_code == 200
        done2 = await app.state.run_manager.wait_for_run(r2.json()["run_id"], timeout_sec=5.0)
        assert done2.status == "completed", done2.error_message
        assert "zia.pixel10a@proton.me" in driver.typed_texts
        assert "Proton!VaultPass2026" in driver.typed_texts


async def test_multi_service_chain_isolates_failing_block_and_builds_verification_report() -> None:
    """7. Multi-service chain with fault_policy=isolate_and_continue isolates a failing site,
    proceeds to remaining sites, and produces a structured 3-level RunVerificationReport.
    """
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="isolated_chain_test",
            name="Конвейер с изоляцией сбоев",
            blocks=[
                PipelineBlock(
                    block_id="b1_broken_site",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    params={
                        "login_url": "https://accounts.google.com/AddSession",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "test.user@gmail.com",
                    },
                ),
                PipelineBlock(
                    block_id="b2_working_yandex",
                    kind="service_action",
                    service_id="adaptive_web_login",
                    action_id="adaptive_login",
                    fault_policy="isolate_and_continue",
                    params={
                        "login_url": "https://passport.yandex.ru/auth",
                        "auth_mode": "safe_adaptive_probe",
                        "login": "test.user@yandex.ru",
                    },
                ),
            ],
        ),
        registry=svc_reg,
    )

    dev_reg = DeviceRegistry()
    driver = _Track07MockDriver()

    def _on_launch(_pkg: str, url: str) -> None:
        if "google.com" in url:
            driver.nodes = []
        elif "yandex.ru" in url:
            driver.nodes = [
                UiNode(
                    node_id="ya_inp",
                    class_name="android.widget.EditText",
                    resource_id="passp-field-login",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=600, right=1000, bottom=720),
                ),
                UiNode(
                    node_id="ya_next",
                    class_name="android.widget.Button",
                    resource_id="passp:sign-in",
                    text="Войти",
                    clickable=True,
                    bounds=UiBounds(left=80, top=780, right=1000, bottom=900),
                ),
            ]

    def _on_tap_ya(_x: float, y: float, _tp: TouchPathCommandPayload) -> None:
        if y > 750 and "yandex.ru" in driver.current_url:
            driver.nodes = [
                UiNode(
                    node_id="ya_pwd",
                    class_name="android.widget.EditText",
                    resource_id="passp-field-passwd",
                    content_desc="Введите пароль",
                    editable=True,
                    clickable=True,
                    bounds=UiBounds(left=80, top=600, right=1000, bottom=720),
                )
            ]

    driver.on_launch = _on_launch
    driver.on_tap = _on_tap_ya
    dev_reg.register(driver)

    for st in compiled.scenario.steps:
        if hasattr(st, "timeout_ms"):
            st.timeout_ms = 60

    ctrl = RuntimeModuleController(ai_configured=False, graph_fsm_enabled=True)
    mgr = RunManager(registry=dev_reg, module_controller=ctrl)

    run = await mgr.start_run(
        device_id=driver.device_id,
        scenario=compiled.scenario,
        delay_scale=0.0,
        pause_on_error=True,
    )
    done = await mgr.wait_for_run(run.run_id, timeout_sec=5.0)
    assert done.status == "completed", done.error_message
    assert "test.user@yandex.ru" in driver.typed_texts
    assert done.verification_report is not None
    assert done.verification_report.overall_status == "partial"
    by_block = {b.block_id: b for b in done.verification_report.blocks}
    assert by_block["b1_broken_site"].status == "failed"
    assert by_block["b1_broken_site"].isolated is True
    assert by_block["b2_working_yandex"].status == "verified"


async def test_google_search_block_ai_semantic_verification_and_rogue_captcha_tap_interlock() -> (
    None
):
    """8. Google Search runs semantic AI block verification; CAPTCHA tap is blocked."""
    svc_reg = ServiceRegistry.load_default()
    compiled = compile_block_pipeline(
        BlockCompileRequest(
            id="google_search_ai_verified",
            name="Google Поиск с AI-контролем корректности",
            blocks=[
                PipelineBlock(
                    block_id="b1_gsearch",
                    kind="service_action",
                    service_id="google_search",
                    action_id="search",
                    ai_enabled=True,
                    params={"query": "САР автоматизация"},
                )
            ],
        ),
        registry=svc_reg,
    )
    dev_reg = DeviceRegistry()
    driver = _Track07MockDriver()
    driver.nodes = [
        UiNode(
            node_id="q_box",
            class_name="android.widget.EditText",
            text="",
            content_desc="Поиск",
            editable=True,
            clickable=True,
            bounds=UiBounds(left=80, top=420, right=1000, bottom=520),
        ),
        UiNode(
            node_id="serp_rso",
            class_name="android.view.View",
            resource_id="rso",
            text="САР автоматизация — результаты поиска",
            bounds=UiBounds(left=40, top=600, right=1040, bottom=1600),
        ),
    ]
    dev_reg.register(driver)

    scripted_ai = _ScriptedAiClient(
        [
            {"branch": "results_ready", "reason": "Открыта поисковая выдача"},
            {
                "verified": True,
                "summary_ru": "Поисковая выдача Google содержит релевантные результаты по САР.",
            },
        ]
    )
    mod_ctrl = RuntimeModuleController(
        ai_configured=True,
        ai_model="grok-4.7",
        graph_fsm_enabled=True,
        ai_branching_enabled=True,
        ai_healing_enabled=True,
    )
    advisor = AiSupervisorAdvisor(client=scripted_ai, module_controller=mod_ctrl)
    mgr = RunManager(
        registry=dev_reg,
        incident_advisor=advisor,
        module_controller=mod_ctrl,
    )
    run = await mgr.start_run(
        device_id=driver.device_id,
        scenario=compiled.scenario,
        delay_scale=0.0,
    )
    done = await mgr.wait_for_run(run.run_id, timeout_sec=5.0)
    assert done.status == "completed", done.error_message
    assert done.verification_report is not None
    assert done.verification_report.overall_status == "verified"
    assert done.verification_report.blocks[0].used_ai_check is True
    assert "САР" in done.verification_report.blocks[0].summary_ru

    # Direct step trying to tap `recaptcha-anchor` MUST be rejected by Safety Interlock!
    driver.nodes = [
        UiNode(
            node_id="cap_box",
            class_name="android.widget.CheckBox",
            resource_id="recaptcha-anchor",
            text="I'm not a robot",
            clickable=True,
            bounds=UiBounds(left=80, top=900, right=620, bottom=1040),
        )
    ]
    ctrl_off = RuntimeModuleController(ai_configured=False, ai_healing_enabled=False)
    mgr_off = RunManager(registry=dev_reg, module_controller=ctrl_off)
    forbidden_scen = parse_scenario_text(
        """
schema_version: "1.5"
id: "forbidden_captcha_tap"
name: "Проверка запрета клика по капче"
steps:
  - id: "illegal_tap"
    action: "human_tap"
    selector:
      resource_id: "recaptcha-anchor"
"""
    )
    r_bad = await mgr_off.start_run(
        device_id=driver.device_id,
        scenario=forbidden_scen,
        delay_scale=0.0,
    )
    done_bad = await mgr_off.wait_for_run(r_bad.run_id, timeout_sec=3.0)
    assert done_bad.status == "failed"
    assert "safety interlock" in (done_bad.error_message or "").lower()
