"""Track 18 TDD Suite: Reconfigurable Atomic JSON Action Presets (`AtomicActionPreset`),
Causal Capability Links (`requires_capability` / `unlocks_capabilities`), Bidirectional Scenario
JSON Compilation, PostgreSQL `ActionPresetVault`, and Automatic Persistence of Verified Presets.
"""

from __future__ import annotations

import json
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
from phonefarm.domain.action_presets import (
    ActionPresetVault,
    AtomicActionPreset,
    PresetPostCheckSpec,
    PresetPreCheckSpec,
    compile_presets_to_steps,
    extract_presets_from_scenario,
    load_builtin_atomic_presets,
)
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
from phonefarm.engine.runner import RunManager

load_dotenv_into_environ(Path(__file__).resolve().parents[2] / ".env")
DEFAULT_TEST_PG_DSN = os.environ.get(
    "PHONEFARM_DATABASE_URL",
    "postgresql://phonefarm:changeme@127.0.0.1:5439/phonefarm",
)


@pytest.fixture
def pg_test_schema() -> Iterator[tuple[str, str]]:
    """Create an isolated PostgreSQL schema on `127.0.0.1:5439` and drop it on teardown."""
    schema_name = f"test_pf18_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema_name}"')
    try:
        yield DEFAULT_TEST_PG_DSN, schema_name
    finally:
        with psycopg.connect(DEFAULT_TEST_PG_DSN, autocommit=True) as conn:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')


def _ok_ack() -> AckResponsePayload:
    return AckResponsePayload(correlation_id=str(uuid.uuid4()), status="ok", duration_ms=5)


class _PresetDemoDriver(DeviceDriver):
    """Deterministic driver simulating mobile `nordelvpn.com` burger menu -> register form."""

    def __init__(self, device_id: str = "preset-sim-01", *, fail_submit: bool = False) -> None:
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
        self._fail_submit = fail_submit
        self._stage: str = "landing"
        self._email_val: str = ""
        self.taps: list[tuple[float, float]] = []

    async def launch_app(self, package: str, screen_hint: str = "") -> AckResponsePayload:
        self._stage = "landing"
        return _ok_ack()

    async def request_hierarchy(self) -> ScreenHierarchyPayload:
        url_map = {
            "landing": "https://nordelvpn.com/",
            "drawer": "https://nordelvpn.com/",
            "register": "https://nordelvpn.com/create-account.html",
            "account": "https://nordelvpn.com/account.html",
        }
        nodes: list[UiNode] = [
            UiNode(
                node_id="url",
                class_name="android.widget.EditText",
                resource_id="com.android.chrome:id/url_bar",
                text=url_map[self._stage],
                editable=True,
                bounds=UiBounds(left=80, top=40, right=1000, bottom=110),
            )
        ]
        if self._stage == "landing":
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
        elif self._stage == "drawer":
            nodes.extend(
                [
                    UiNode(
                        node_id="nav_signin",
                        class_name="android.widget.Button",
                        text="Sign in",
                        clickable=True,
                        bounds=UiBounds(left=120, top=320, right=960, bottom=420),
                    ),
                    UiNode(
                        node_id="nav_register",
                        class_name="android.widget.Button",
                        text="Create account",
                        clickable=True,
                        bounds=UiBounds(left=120, top=450, right=960, bottom=560),
                    ),
                ]
            )
        elif self._stage == "register":
            nodes.extend(
                [
                    UiNode(
                        node_id="email_inp",
                        class_name="android.widget.EditText",
                        resource_id="email",
                        text=self._email_val,
                        content_desc="Email",
                        editable=True,
                        clickable=True,
                        bounds=UiBounds(left=100, top=520, right=980, bottom=640),
                    ),
                    UiNode(
                        node_id="terms_cb",
                        class_name="android.widget.CheckBox",
                        resource_id="accept_terms",
                        text="I agree to the Terms of Use",
                        clickable=True,
                        checked=False,
                        bounds=UiBounds(left=100, top=820, right=980, bottom=910),
                    ),
                    UiNode(
                        node_id="submit_btn",
                        class_name="android.widget.Button",
                        text="Create Account ↗",
                        clickable=True,
                        bounds=UiBounds(left=100, top=960, right=980, bottom=1080),
                    ),
                ]
            )
        elif self._stage == "account":
            nodes.append(
                UiNode(
                    node_id="acc_title",
                    class_name="android.widget.TextView",
                    text="Account Dashboard",
                    bounds=UiBounds(left=80, top=220, right=980, bottom=320),
                )
            )
        h = ScreenHierarchyPayload(
            package_name="com.android.chrome",
            activity_name=url_map[self._stage],
            nodes=nodes,
        )
        self.latest_hierarchy = h
        return h

    async def send_touch_path(self, touch_path: TouchPathCommandPayload) -> AckResponsePayload:
        pt = touch_path.points[-1]
        self.taps.append((pt.x, pt.y))
        if self._stage == "landing" and 900 <= pt.x <= 1040 and 120 <= pt.y <= 230:
            self._stage = "drawer"
        elif self._stage == "drawer" and 440 <= pt.y <= 570:
            self._stage = "register"
        elif self._stage == "register" and 950 <= pt.y <= 1090 and not self._fail_submit:
            self._stage = "account"
        return _ok_ack()

    async def send_type_sequence(
        self,
        sequence: TypeSequenceCommandPayload,
    ) -> AckResponsePayload:
        self._email_val = "".join(k.char for k in sequence.keystrokes)
        return _ok_ack()

    async def reset_state(self) -> AckResponsePayload:
        self._stage = "landing"
        self._email_val = ""
        return _ok_ack()

    async def close(self) -> None:
        return None


def test_builtin_atomic_presets_reconfiguration_and_bidirectional_json_compilation() -> None:
    builtin = load_builtin_atomic_presets()
    kinds = {p.kind for p in builtin}
    assert {
        "inspect_snapshot",
        "wait_page_ready",
        "open_navigation_drawer",
        "find_and_tap",
        "focus_and_type",
        "toggle_control",
        "scroll_and_scan",
        "submit_and_verify",
        "operator_gate",
    }.issubset(kinds)

    drawer_preset = AtomicActionPreset(
        preset_id="nordel_open_burger",
        kind="open_navigation_drawer",
        intent="open_burger_menu",
        title_ru="Открыть бургер-меню ☰ на nordelvpn.com",
        service_domain="nordelvpn.com",
        unlocks_capabilities=["nav_drawer_open"],
        postcheck=PresetPostCheckSpec(
            expect_selector={"text_contains": "Create account"},
            settle_ms=120,
        ),
    )
    tap_reg_preset = AtomicActionPreset(
        preset_id="nordel_tap_create_account",
        kind="find_and_tap",
        intent="open_register_form",
        title_ru="Нажать Create account в раскрытом меню",
        service_domain="nordelvpn.com",
        parent_preset_id="nordel_open_burger",
        requires_capability="nav_drawer_open",
        unlocks_capabilities=["register_form_open"],
        params={"target_text": "Sign up"},
        precheck=PresetPreCheckSpec(fallback_if_missing="open_navigation_drawer"),
    ).reconfigure(target_text="Create account")

    assert tap_reg_preset.params["target_text"] == "Create account"
    assert tap_reg_preset.requires_capability == "nav_drawer_open"

    compiled_steps = compile_presets_to_steps(
        [drawer_preset, tap_reg_preset],
        block_id="b1_nordel",
    )
    assert len(compiled_steps) >= 2

    raw_json_scenario = json.dumps(
        {
            "schema_version": "1.5",
            "id": "nordel_preset_only_json",
            "name": "NordelVPN JSON Presets Scenario",
            "variables": {"user_email": "alexey@proton.me"},
            "presets": [
                drawer_preset.model_dump(mode="json"),
                tap_reg_preset.model_dump(mode="json"),
                AtomicActionPreset(
                    preset_id="nordel_type_email",
                    kind="focus_and_type",
                    intent="fill_email",
                    title_ru="Ввести Email",
                    service_domain="nordelvpn.com",
                    requires_capability="register_form_open",
                    params={
                        "selector": {"resource_id": "email"},
                        "input_text": "{{user_email}}",
                    },
                ).model_dump(mode="json"),
            ],
        },
        ensure_ascii=False,
    )
    parsed = parse_scenario_text(raw_json_scenario)
    assert len(parsed.steps) == 3
    extracted = extract_presets_from_scenario(parsed)
    assert [p.preset_id for p in extracted] == [
        "nordel_open_burger",
        "nordel_tap_create_account",
        "nordel_type_email",
    ]

    bad_captcha_preset = AtomicActionPreset(
        preset_id="illegal_captcha_tap",
        kind="find_and_tap",
        intent="illegal",
        title_ru="Forbidden",
        params={"selector": {"resource_id": "recaptcha-anchor"}},
    )
    with pytest.raises(ValueError, match="Safety|CAPTCHA|защит"):
        compile_presets_to_steps([bad_captcha_preset])


@pytest.mark.asyncio
async def test_postgresql_action_preset_vault_auto_persists_verified_and_blocks_failed_runs(
    pg_test_schema: tuple[str, str],
) -> None:
    dsn, schema = pg_test_schema
    vault = ActionPresetVault(dsn=dsn, schema=schema)
    try:
        assert vault.backend_kind == "postgresql"
        universal_list = vault.list_presets(scope="universal")
        assert len(universal_list) >= 9

        presets_payload = [
            AtomicActionPreset(
                preset_id="p1_open_burger",
                kind="open_navigation_drawer",
                intent="open_burger_menu",
                title_ru="Раскрыть бургер-меню ☰",
                service_domain="nordelvpn.com",
                unlocks_capabilities=["nav_drawer_open"],
            ).model_dump(mode="json"),
            AtomicActionPreset(
                preset_id="p2_tap_register",
                kind="find_and_tap",
                intent="open_register_form",
                title_ru="Перейти на Create account",
                service_domain="nordelvpn.com",
                requires_capability="nav_drawer_open",
                unlocks_capabilities=["register_form_open"],
                params={"target_text": "Create account"},
            ).model_dump(mode="json"),
            AtomicActionPreset(
                preset_id="p3_fill_email",
                kind="focus_and_type",
                intent="fill_email",
                title_ru="Ввести Email",
                service_domain="nordelvpn.com",
                requires_capability="register_form_open",
                params={"selector": {"resource_id": "email"}, "input_text": "alex@nordel.test"},
            ).model_dump(mode="json"),
            AtomicActionPreset(
                preset_id="p4_toggle_terms",
                kind="toggle_control",
                intent="accept_terms",
                title_ru="Отметить согласие с Terms",
                service_domain="nordelvpn.com",
                params={"selector": {"resource_id": "accept_terms"}, "target_state": "on"},
            ).model_dump(mode="json"),
            AtomicActionPreset(
                preset_id="p5_submit_reg",
                kind="submit_and_verify",
                intent="submit_registration",
                title_ru="Отправить регистрацию и проверить Account Dashboard",
                service_domain="nordelvpn.com",
                unlocks_capabilities=["authenticated_account"],
                params={
                    "selector": {"text_contains": "Create Account"},
                    "expect_selector": {"text_contains": "Account Dashboard"},
                },
            ).model_dump(mode="json"),
        ]
        scen = parse_scenario_text(
            json.dumps(
                {
                    "schema_version": "1.5",
                    "id": "nordel_e2e_presets",
                    "name": "NordelVPN Registration via Atomic Presets",
                    "presets": presets_payload,
                },
                ensure_ascii=False,
            )
        )

        # 1) Failed run MUST NOT save unverified bundle or mark domain presets verified
        reg_fail = DeviceRegistry()
        reg_fail.register(_PresetDemoDriver("dev-fail", fail_submit=True))
        rm_fail = RunManager(registry=reg_fail, preset_vault=vault, delay_scale=0.0)
        st_fail = await rm_fail.start_run("dev-fail", scen, delay_scale=0.0)
        done_fail = await rm_fail.wait_for_run(st_fail.run_id, timeout_sec=10.0)
        assert done_fail.status == "failed"
        assert vault.list_bundles(domain="nordelvpn.com") == []
        assert vault.list_presets(domain="nordelvpn.com", verified_only=True) == []

        # 2) Successful verified run automatically persists presets & bundle into PostgreSQL
        reg_ok = DeviceRegistry()
        reg_ok.register(_PresetDemoDriver("dev-ok", fail_submit=False))
        rm_ok = RunManager(registry=reg_ok, preset_vault=vault, delay_scale=0.0)
        st_ok = await rm_ok.start_run("dev-ok", scen, delay_scale=0.0)
        done_ok = await rm_ok.wait_for_run(st_ok.run_id, timeout_sec=10.0)
        assert done_ok.status == "completed"

        verified_domain_presets = vault.list_presets(domain="nordelvpn.com", verified_only=True)
        assert len(verified_domain_presets) == 5
        bundles = vault.list_bundles(domain="nordelvpn.com")
        assert len(bundles) == 1
        assert bundles[0].verified_runs_count == 1
        assert len(bundles[0].presets) == 5
    finally:
        vault.close()

    vault_reopened = ActionPresetVault(dsn=dsn, schema=schema)
    try:
        app = create_app(
            settings=CoreSettings(database_url=""),
            preset_vault=vault_reopened,
        )
        with TestClient(app) as client:
            resp = client.get("/api/presets", params={"domain": "nordelvpn.com"})
            assert resp.status_code == 200
            items = resp.json()
            assert any(it["intent"] == "open_burger_menu" for it in items)

            post_resp = client.post(
                "/api/presets",
                json={
                    "preset": {
                        "preset_id": "custom_nordel_profile_tap",
                        "kind": "find_and_tap",
                        "intent": "open_account_security",
                        "title_ru": "Открыть вкладку Security в личном кабинете",
                        "service_domain": "nordelvpn.com",
                        "requires_capability": "authenticated_account",
                        "params": {"target_text": "Security"},
                    },
                    "scope": "domain",
                },
            )
            assert post_resp.status_code == 200
            saved = post_resp.json()
            assert saved["preset"]["requires_capability"] == "authenticated_account"

            bundles_resp = client.get(
                "/api/presets/bundles",
                params={"domain": "nordelvpn.com"},
            )
            assert bundles_resp.status_code == 200
            assert len(bundles_resp.json()) == 1
    finally:
        vault_reopened.close()
