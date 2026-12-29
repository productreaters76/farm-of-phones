"""Modular JSON Block Catalog (`./blocks/*.json`), Scratch Service Registry,
Adaptive Multi-Service Login Compiler, and Flow Graph Extractor.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from phonefarm.domain.cms_onboarding_blocks import build_universal_cms_register_steps
from phonefarm.domain.configurable_action_blocks import build_configurable_interaction_steps
from phonefarm.domain.entity_vault import (
    DomainProfileSpec,
    EntityVaultDB,
    _generic_domain_profile,
    load_builtin_domain_profiles,
    normalize_service_domain,
)
from phonefarm.domain.onboarding_blocks import build_adaptive_web_register_steps
from phonefarm.domain.scenario import (
    COMPLETE_STEP_ID,
    AiBranchStep,
    AssertElementStep,
    BlockFaultPolicy,
    BranchOnElementStep,
    EnsureAppStep,
    HumanLongPressStep,
    HumanProfile,
    HumanSwipeStep,
    HumanTapStep,
    HumanTypeStep,
    LaunchAppStep,
    LoopGateStep,
    PauseForOperatorStep,
    PressKeyStep,
    ScenarioDefinition,
    ScenarioStep,
    ScenarioValidationError,
    ScrollToElementStep,
    StopAppStep,
    WaitForElementStep,
)
from phonefarm.domain.social_interaction_blocks import build_hands_free_social_action_steps
from phonefarm.domain.universal_auth_blocks import build_universal_web_auth_steps

ServiceCategory = Literal["web", "app", "system"]
SessionPolicyKind = Literal["relogin", "skip_if_active"]
BlockKind = Literal[
    "service_action",
    "ai_branch",
    "condition_branch",
    "operator_pause",
    "atomic_step",
]
ConditionKind = Literal[
    "text_contains",
    "text_not_contains",
    "resource_id_exists",
    "package_is",
    "ocr_text_contains",
    "ai_context_check",
]
GraphNodeKind = Literal["action", "branch", "ai_branch", "pause", "terminal"]
GraphEdgeKind = Literal[
    "linear",
    "explicit",
    "branch_match",
    "branch_default",
    "ai_branch",
    "ai_fallback",
]

_BLOCK_EXIT = "__block_exit__"


class ActionParameterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1)
    label_ru: str = Field(min_length=1)
    default_value: str = ""
    secret: bool = False
    placeholder: str = ""


class ServiceActionSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    intent: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    supports_ai_branch: bool = False
    supports_session_policy: bool = False
    default_session_policy: SessionPolicyKind = "relogin"
    parameters: list[ActionParameterSpec] = Field(default_factory=list)
    steps_template: list[dict[str, Any]] | None = None
    verification: dict[str, Any] | None = None


class ServiceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    icon: str = "🌐"
    category: ServiceCategory = "web"
    package: str = "com.android.chrome"
    description: str = ""
    actions: list[ServiceActionSpec] = Field(min_length=1)

    def get_action(self, action_id: str) -> ServiceActionSpec | None:
        for act in self.actions:
            if act.id == action_id:
                return act
        return None


class JsonBlockModuleSpec(BaseModel):
    """Declarative modular block manifest loaded from `./blocks/*.json`."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.5"
    id: str = Field(min_length=1)
    kind: BlockKind = "service_action"
    name: str = Field(min_length=1)
    icon: str = "🧩"
    category: ServiceCategory = "web"
    package: str = ""
    description: str = ""
    default_fault_policy: BlockFaultPolicy = "stop_on_error"
    actions: list[ServiceActionSpec] = Field(default_factory=list)

    def to_service_spec(self) -> ServiceSpec | None:
        if self.kind != "service_action" or not self.actions:
            return None
        return ServiceSpec(
            id=self.id,
            name=self.name,
            icon=self.icon,
            category=self.category,
            package=self.package or "com.android.chrome",
            description=self.description,
            actions=self.actions,
        )


class JsonBlockCatalog:
    """Loads modular JSON blocks from `./blocks/*.json`."""

    def __init__(self, blocks: list[JsonBlockModuleSpec]) -> None:
        self._blocks: dict[str, JsonBlockModuleSpec] = {b.id: b for b in blocks}

    @classmethod
    def load_default(cls, blocks_dir: Path | None = None) -> JsonBlockCatalog:
        target_dir = (
            blocks_dir if blocks_dir is not None else Path(__file__).resolve().parents[4] / "blocks"
        )
        loaded: list[JsonBlockModuleSpec] = []
        if target_dir.is_dir():
            for path in sorted(target_dir.glob("*.json")):
                if path.name == "domain_profiles.json":
                    continue
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if isinstance(raw, dict) and "id" in raw:
                    loaded.append(JsonBlockModuleSpec.model_validate(raw))
        return cls(loaded)

    def list_blocks(self) -> list[JsonBlockModuleSpec]:
        return list(self._blocks.values())

    def get_block(self, block_id: str) -> JsonBlockModuleSpec | None:
        return self._blocks.get(block_id)


class PipelineBlock(BaseModel):
    """Single composable Scratch/JSON block inside a visual scenario pipeline."""

    model_config = ConfigDict(extra="forbid")

    block_id: str = Field(min_length=1)
    kind: BlockKind = "service_action"
    title: str = ""
    service_id: str = ""
    action_id: str = ""
    session_policy: SessionPolicyKind = "relogin"
    fault_policy: BlockFaultPolicy = "stop_on_error"
    ai_enabled: bool = False
    params: dict[str, str] = Field(default_factory=dict)
    goal: str = ""
    branches: dict[str, str] = Field(default_factory=dict)
    branch_labels: dict[str, str] = Field(default_factory=dict)
    fallback_target: str = "__next__"
    if_found_target: str = "__next__"
    else_target: str = COMPLETE_STEP_ID
    atomic_action: str = "human_tap"


class BlockCompileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default="scratch_assembled_scenario", min_length=1)
    name: str = Field(default="Собранный сценарий (Scratch)", min_length=1)
    description: str = ""
    blocks: list[PipelineBlock] = Field(min_length=1)
    save_to_catalog: bool = False


class GraphNodeDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    index: int
    title: str
    action: str
    kind: GraphNodeKind
    block_id: str = ""
    block_title: str = ""
    service_id: str = ""
    branch_only: bool = False
    ai_connected: bool = False
    summary_ru: str = ""


class GraphEdgeDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    from_step_id: str
    to_step_id: str
    kind: GraphEdgeKind
    label: str = ""
    branch_key: str | None = None


class GraphBlockGroupDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: str
    block_title: str
    service_id: str = ""
    step_ids: list[str]
    has_branch: bool = False
    has_ai_branch: bool = False


class ScenarioGraphDto(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[GraphNodeDto]
    edges: list[GraphEdgeDto]
    blocks: list[GraphBlockGroupDto]


class CompiledPipelineResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: ScenarioDefinition
    raw_text: str
    graph: ScenarioGraphDto


class ServiceRegistry:
    """Loads declarative service adapters (`./blocks/*.json` + `./services/*.yaml`)."""

    def __init__(self, services: list[ServiceSpec]) -> None:
        self._services: dict[str, ServiceSpec] = {s.id: s for s in services}

    @classmethod
    def load_default(
        cls,
        services_dir: Path | None = None,
        blocks_dir: Path | None = None,
    ) -> ServiceRegistry:
        target_services_dir = (
            services_dir
            if services_dir is not None
            else Path(__file__).resolve().parents[4] / "services"
        )
        by_id: dict[str, ServiceSpec] = {}
        if target_services_dir.is_dir():
            for path in sorted(target_services_dir.glob("*.y*ml")):
                raw = yaml.safe_load(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    spec = ServiceSpec.model_validate(raw)
                    by_id[spec.id] = spec

        # Merge modular JSON blocks (`./blocks/*.json`) as authoritative definitions
        json_catalog = JsonBlockCatalog.load_default(blocks_dir=blocks_dir)
        for jblk in json_catalog.list_blocks():
            as_svc = jblk.to_service_spec()
            if as_svc is not None:
                by_id[as_svc.id] = as_svc

        return cls(list(by_id.values()))

    def list_services(self) -> list[ServiceSpec]:
        return list(self._services.values())

    def get_service(self, service_id: str) -> ServiceSpec | None:
        return self._services.get(service_id)

    def find_services_by_intent(self, intent: str) -> list[ServiceSpec]:
        needle = intent.strip().lower()
        return [
            svc
            for svc in self._services.values()
            if any(act.intent.lower() == needle for act in svc.actions)
        ]


def _allocate_var(
    variables: dict[str, str],
    block_prefix: str,
    base_key: str,
    value: str,
    *,
    force_namespace: bool = False,
) -> str:
    if not force_namespace and base_key not in variables:
        variables[base_key] = value
        return base_key
    namespaced = f"{block_prefix}__{base_key}"
    variables[namespaced] = value
    return namespaced


def _resolve_domain_profile(
    url_or_domain: str,
    entity_vault: EntityVaultDB | None,
) -> DomainProfileSpec:
    norm = normalize_service_domain(url_or_domain)
    if entity_vault is not None:
        return entity_vault.get_domain_profile(norm)
    builtin = load_builtin_domain_profiles()
    return builtin.get(norm) or _generic_domain_profile(norm)


def _apply_domain_overrides_to_steps(
    steps: list[dict[str, Any]],
    block_prefix: str,
    profile: DomainProfileSpec,
) -> list[dict[str, Any]]:
    if not profile.step_overrides:
        return steps
    patched: list[dict[str, Any]] = []
    for st in steps:
        st_id = str(st.get("id", ""))
        suffix = st_id[len(block_prefix) + 2 :] if st_id.startswith(f"{block_prefix}__") else st_id
        ov = profile.step_overrides.get(suffix)
        if isinstance(ov, dict):
            merged = dict(st)
            if "selector" in ov and isinstance(ov["selector"], dict):
                merged["selector"] = dict(ov["selector"])
            if "timeout_ms" in ov and isinstance(ov["timeout_ms"], int):
                merged["timeout_ms"] = ov["timeout_ms"]
            patched.append(merged)
        else:
            patched.append(st)
    return patched


def _build_adaptive_web_login_steps(
    *,
    block: PipelineBlock,
    svc: ServiceSpec,
    variables: dict[str, str],
    shared_param_keys: frozenset[str],
    entity_vault: EntityVaultDB | None = None,
) -> list[dict[str, Any]]:
    p = block.block_id
    raw_url = (
        block.params.get("login_url") or "https://accounts.google.com/AddSession?hl=ru"
    ).strip() or "https://accounts.google.com/AddSession?hl=ru"
    domain = normalize_service_domain(raw_url)
    profile = _resolve_domain_profile(raw_url, entity_vault)
    auth_mode = (block.params.get("auth_mode") or "safe_adaptive_probe").strip()
    raw_password = block.params.get("password", "")
    has_explicit_password = raw_password.strip().lower() not in (
        "",
        "введитепарольвдашборде",
        "changeme",
        "<password>",
    )
    is_full_auth = auth_mode == "full_or_ask_operator" or (
        auth_mode == "safe_adaptive_probe" and has_explicit_password
    )

    raw_login = block.params.get("login", "").strip()
    if not is_full_auth and not raw_login:
        raw_login = f"zia.probe@{domain}"

    url_var = _allocate_var(
        variables,
        p,
        "login_url",
        raw_url,
        force_namespace=("login_url" in shared_param_keys or True),
    )
    login_var = _allocate_var(
        variables,
        p,
        "login",
        raw_login,
        force_namespace=True,
    )
    pass_var = _allocate_var(
        variables,
        p,
        "password",
        raw_password,
        force_namespace=True,
    )
    url_ref = f"{{{{{url_var}}}}}"
    login_ref = f"{{{{{login_var}}}}}"
    pass_ref = f"{{{{{pass_var}}}}}"

    b_title = block.title.strip() or f"{svc.icon} Адаптивный вход ({domain})"

    def _meta(title: str, *, with_verification: bool = False) -> dict[str, Any]:
        meta_obj: dict[str, Any] = {
            "title": title,
            "block_id": p,
            "block_title": b_title,
            "service_id": svc.id,
            "service_domain": domain,
            "fault_policy": block.fault_policy,
        }
        if with_verification:
            goal_txt = (
                f"Проверить успешную авторизацию на сервисе {domain} ({raw_url})"
                if is_full_auth
                else (
                    f"Безопасный адаптивный тест входа ({domain}, URL {raw_url}): "
                    "подтвердить, что открыта форма авторизации этого сервиса (включая "
                    "единый SSO вроде Google Accounts / Yandex ID / Proton) и форма "
                    "приняла тестовый логин либо перешла к шагу пароля/проверки"
                )
            )
            meta_obj["block_verification"] = {
                "kind": "deterministic_and_ai" if block.ai_enabled else "deterministic",
                "goal_ru": goal_txt,
            }
        return meta_obj

    open_step: dict[str, Any] = {
        **_meta(f"Открыть сервис {domain}"),
        "id": f"{p}__open_login",
        "action": "launch_app",
        "package": "com.android.chrome",
        "screen_hint": url_ref,
    }
    if is_full_auth:
        open_step["credential_binding"] = {
            "service_domain": domain,
            "login_url": raw_url,
            "login_var": login_var,
            "password_var": pass_var,
            "require_login": True,
            "require_password": True,
        }

    steps: list[dict[str, Any]] = [open_step]

    # Entry branch: handles active session, direct login input, Account Chooser saved card,
    # Account Chooser "Use another account", and portal homepage "Войти / Sign in" button.
    entry_cases: list[dict[str, Any]] = []
    need_logout_step = False
    saved_account_next_step = (
        (f"{p}__wait_password" if profile.two_step_flow else f"{p}__type_password")
        if is_full_auth
        else f"{p}__verify_probe_stage"
    )
    saved_account_selector: dict[str, Any] = {
        "any_of": [
            {"text_contains": login_ref},
            {"content_desc": login_ref},
        ]
    }
    use_another_account_selector: dict[str, Any] = {
        "any_of": [
            {"text_contains": "Использовать другой аккаунт"},
            {"text_contains": "Use another account"},
            {"text_contains": "Войти в другой аккаунт"},
            {"text_contains": "Другой аккаунт"},
            {"text_contains": "Сменить аккаунт"},
        ]
    }

    if is_full_auth and profile.logged_in_selectors:
        if block.session_policy == "skip_if_active":
            entry_cases.append(
                {
                    "label": "Сессия уже активна -> Подтвердить вход",
                    "selector": {"any_of": profile.logged_in_selectors},
                    "goto": f"{p}__verify_logged_in",
                }
            )
        else:
            need_logout_step = True
            entry_cases.append(
                {
                    "label": "Сессия уже активна -> Выйти и перезайти",
                    "selector": {"any_of": profile.logged_in_selectors},
                    "goto": f"{p}__tap_logout",
                }
            )
    if profile.login_input_selectors:
        entry_cases.append(
            {
                "label": "Поле логина уже открыто",
                "selector": {"any_of": profile.login_input_selectors},
                "goto": f"{p}__type_login",
            }
        )
    entry_cases.append(
        {
            "label": "Аккаунт уже в списке выбора -> Выбрать карточку",
            "selector": saved_account_selector,
            "goto": f"{p}__tap_saved_account",
        }
    )
    entry_cases.append(
        {
            "label": "Список других аккаунтов -> «Использовать другой аккаунт»",
            "selector": use_another_account_selector,
            "goto": f"{p}__tap_use_another_account",
        }
    )
    if profile.entry_login_button_selectors:
        entry_cases.append(
            {
                "label": "Перейти к форме входа («Войти / Sign in»)",
                "selector": {"any_of": profile.entry_login_button_selectors},
                "goto": f"{p}__tap_entry_login",
            }
        )

    if entry_cases:
        steps.append(
            {
                **_meta(f"Развилка экрана {domain}"),
                "id": f"{p}__branch_entry",
                "action": "branch_on_element",
                "timeout_ms": 2600,
                "cases": entry_cases,
                "default_goto": f"{p}__wait_login_input",
                "default_label": "Ожидание поля логина",
            }
        )
        if need_logout_step:
            steps.append(
                {
                    **_meta("Выйти из текущей активной сессии"),
                    "id": f"{p}__tap_logout",
                    "action": "human_tap",
                    "branch_only": True,
                    "next_step_id": f"{p}__wait_login_input",
                    "timeout_ms": 6000,
                    "selector": {
                        "any_of": [
                            {"text_contains": "Logout"},
                            {"text_contains": "Log out"},
                            {"text_contains": "Выйти"},
                            {"content_desc": "Logout"},
                        ]
                    },
                }
            )
        steps.extend(
            [
                {
                    **_meta("Выбрать сохранённую карточку аккаунта"),
                    "id": f"{p}__tap_saved_account",
                    "action": "human_tap",
                    "branch_only": True,
                    "next_step_id": saved_account_next_step,
                    "timeout_ms": 6000,
                    "selector": saved_account_selector,
                },
                {
                    **_meta("Нажать «Использовать другой аккаунт»"),
                    "id": f"{p}__tap_use_another_account",
                    "action": "human_tap",
                    "branch_only": True,
                    "next_step_id": f"{p}__wait_login_input",
                    "timeout_ms": 6000,
                    "selector": use_another_account_selector,
                },
            ]
        )
        if profile.entry_login_button_selectors:
            steps.append(
                {
                    **_meta("Нажать кнопку перехода ко входу"),
                    "id": f"{p}__tap_entry_login",
                    "action": "human_tap",
                    "branch_only": True,
                    "next_step_id": f"{p}__wait_login_input",
                    "timeout_ms": 6000,
                    "selector": {"any_of": profile.entry_login_button_selectors},
                }
            )

    steps.extend(
        [
            {
                **_meta(f"Дождаться поля логина ({domain})"),
                "id": f"{p}__wait_login_input",
                "action": "wait_for_element",
                "timeout_ms": 14000,
                "selector": {"any_of": profile.login_input_selectors},
            },
            {
                **_meta("Ввести логин по кнопкам Gboard"),
                "id": f"{p}__type_login",
                "action": "human_type",
                "timeout_ms": 12000,
                "selector": {"any_of": profile.login_input_selectors},
                "text": login_ref,
                "post_check": {"require_editable": True},
            },
            {
                **_meta("Скрыть клавиатуру Gboard"),
                "id": f"{p}__hide_kbd_login",
                "action": "press_key",
                "key": "back",
            },
        ]
    )

    if not is_full_auth:
        # Safe Adaptive Probe Mode: verifies login form & transition to Password/CAPTCHA/2FA
        if profile.two_step_flow:
            steps.append(
                {
                    **_meta("Нажать «Далее / Войти» к следующему шагу"),
                    "id": f"{p}__tap_next",
                    "action": "human_tap",
                    "optional": True,
                    "timeout_ms": 5000,
                    "selector": {"any_of": profile.next_button_selectors},
                }
            )
            probe_pwd_selectors = [
                sel
                for sel in profile.password_input_selectors
                if sel != {"class_name": "android.widget.EditText"}
            ]
            probe_verify_candidates = probe_pwd_selectors + [
                {"text_contains": "Введите пароль"},
                {"text_contains": "Enter your password"},
                {"text_contains": "Показывать пароль"},
                {"text_contains": "Show password"},
                {"text_contains": "Пароль"},
                {"text_contains": "Password"},
                {"text_contains": "Код"},
                {"text_contains": "Подтвердите"},
                {"text_contains": "Verify"},
                {"text_contains": "Не удалось"},
                {"text_contains": "Couldn't find"},
                {"text_contains": "Такого аккаунта"},
                {"text_contains": "Создать"},
            ]
        else:
            probe_verify_candidates = list(profile.password_input_selectors) + list(
                profile.submit_button_selectors
            )
        steps.append(
            {
                **_meta(
                    f"Проверить этап авторизации ({domain})",
                    with_verification=True,
                ),
                "id": f"{p}__verify_probe_stage",
                "action": "assert_element",
                "timeout_ms": 12000,
                "next_step_id": _BLOCK_EXIT,
                "selector": {"any_of": probe_verify_candidates},
            }
        )
    else:
        if profile.two_step_flow:
            steps.extend(
                [
                    {
                        **_meta("Нажать «Далее / Войти»"),
                        "id": f"{p}__tap_next",
                        "action": "human_tap",
                        "timeout_ms": 8000,
                        "selector": {"any_of": profile.next_button_selectors},
                    },
                    {
                        **_meta("Дождаться поля пароля"),
                        "id": f"{p}__wait_password",
                        "action": "wait_for_element",
                        "timeout_ms": 14000,
                        "selector": {"any_of": profile.password_input_selectors},
                    },
                ]
            )
        type_password_selectors = list(profile.password_input_selectors)
        if (
            profile.two_step_flow
            and {"class_name": "android.widget.EditText"} not in type_password_selectors
        ):
            type_password_selectors.append({"class_name": "android.widget.EditText"})
        steps.extend(
            [
                {
                    **_meta("Ввести пароль по кнопкам Gboard"),
                    "id": f"{p}__type_password",
                    "action": "human_type",
                    "timeout_ms": 12000,
                    "selector": {"any_of": type_password_selectors},
                    "text": pass_ref,
                    "post_check": {"require_editable": True},
                },
                {
                    **_meta("Скрыть клавиатуру перед входом"),
                    "id": f"{p}__hide_kbd_pwd",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Прокрутить к кнопке входа"),
                    "id": f"{p}__scroll_to_submit",
                    "action": "scroll_to_element",
                    "optional": True,
                    "direction": "up",
                    "max_swipes": 2,
                    "distance_ratio": 0.34,
                    "selector": {"any_of": profile.submit_button_selectors},
                },
                {
                    **_meta("Нажать кнопку входа"),
                    "id": f"{p}__tap_submit",
                    "action": "human_tap",
                    "timeout_ms": 8000,
                    "selector": {"any_of": profile.submit_button_selectors},
                },
                {
                    **_meta(
                        f"Проверить успешный вход ({domain})",
                        with_verification=True,
                    ),
                    "id": f"{p}__verify_logged_in",
                    "action": "assert_element",
                    "timeout_ms": 18000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {"any_of": profile.logged_in_selectors},
                },
            ]
        )

    return _apply_domain_overrides_to_steps(steps, p, profile)


def _build_service_action_steps(
    *,
    block: PipelineBlock,
    svc: ServiceSpec,
    act: ServiceActionSpec,
    variables: dict[str, str],
    shared_param_keys: frozenset[str] = frozenset(),
    entity_vault: EntityVaultDB | None = None,
) -> list[dict[str, Any]]:
    if svc.id == "adaptive_web_login" and act.id == "adaptive_login":
        return _build_adaptive_web_login_steps(
            block=block,
            svc=svc,
            variables=variables,
            shared_param_keys=shared_param_keys,
            entity_vault=entity_vault,
        )
    if svc.id == "adaptive_web_register" and act.id == "adaptive_register":
        return build_adaptive_web_register_steps(
            block_id=block.block_id,
            block_title=block.title,
            service_id=svc.id,
            service_icon=svc.icon,
            session_policy=block.session_policy,
            fault_policy=block.fault_policy,
            ai_enabled=block.ai_enabled,
            params=block.params,
            variables=variables,
            allocate_var=_allocate_var,
            apply_domain_overrides=_apply_domain_overrides_to_steps,
            entity_vault=entity_vault,
        )
    if svc.id == "universal_web_auth":
        return build_universal_web_auth_steps(
            action_id=act.id,
            block_id=block.block_id,
            block_title=block.title,
            service_id=svc.id,
            service_icon=svc.icon,
            session_policy=block.session_policy,
            fault_policy=block.fault_policy,
            ai_enabled=block.ai_enabled,
            params=block.params,
            variables=variables,
            allocate_var=_allocate_var,
            apply_domain_overrides=_apply_domain_overrides_to_steps,
            entity_vault=entity_vault,
        )
    if svc.id == "universal_cms_register" and act.id == "cms_register":
        return build_universal_cms_register_steps(
            block_id=block.block_id,
            block_title=block.title,
            service_id=svc.id,
            service_icon=svc.icon,
            session_policy=block.session_policy,
            fault_policy=block.fault_policy,
            ai_enabled=block.ai_enabled,
            params=block.params,
            variables=variables,
            allocate_var=_allocate_var,
            apply_domain_overrides=_apply_domain_overrides_to_steps,
            entity_vault=entity_vault,
        )
    if svc.id == "universal_interaction":
        return build_configurable_interaction_steps(
            action_id=act.id,
            block_id=block.block_id,
            block_title=block.title,
            service_id=svc.id,
            service_icon=svc.icon,
            fault_policy=block.fault_policy,
            ai_enabled=block.ai_enabled,
            params=block.params,
            variables=variables,
            allocate_var=_allocate_var,
            apply_domain_overrides=_apply_domain_overrides_to_steps,
            entity_vault=entity_vault,
        )
    if svc.id == "hands_free_web_actions":
        return build_hands_free_social_action_steps(
            action_id=act.id,
            block_id=block.block_id,
            block_title=block.title,
            service_id=svc.id,
            service_icon=svc.icon,
            fault_policy=block.fault_policy,
            ai_enabled=block.ai_enabled,
            params=block.params,
            variables=variables,
            allocate_var=_allocate_var,
            apply_domain_overrides=_apply_domain_overrides_to_steps,
            entity_vault=entity_vault,
        )

    p = block.block_id
    b_title = block.title.strip() or f"{svc.icon} {svc.name} • {act.name}"

    resolved_vars: dict[str, str] = {}
    resolved_var_names: dict[str, str] = {}
    for param in act.parameters:
        val = block.params.get(param.key, param.default_value)
        var_name = _allocate_var(
            variables,
            p,
            param.key,
            val,
            force_namespace=(param.key in shared_param_keys),
        )
        resolved_var_names[param.key] = var_name
        resolved_vars[param.key] = f"{{{{{var_name}}}}}"

    def _meta(
        title: str,
        *,
        domain: str = "",
        verification_goal: str = "",
    ) -> dict[str, Any]:
        m: dict[str, Any] = {
            "title": title,
            "block_id": p,
            "block_title": b_title,
            "service_id": svc.id,
            "fault_policy": block.fault_policy,
        }
        if domain:
            m["service_domain"] = domain
        if verification_goal:
            m["block_verification"] = {
                "kind": "deterministic_and_ai" if block.ai_enabled else "deterministic",
                "goal_ru": verification_goal,
            }
        return m

    # Custom YAML/JSON steps_template support for user-added services
    if act.steps_template:
        custom_steps: list[dict[str, Any]] = []
        for idx, raw_st in enumerate(act.steps_template):
            st_copy = dict(raw_st)
            orig_id = str(st_copy.get("id", f"step_{idx + 1}"))
            st_copy["id"] = f"{p}__{orig_id}"
            st_copy.update(_meta(str(st_copy.get("title") or orig_id)))
            custom_steps.append(st_copy)
        return custom_steps

    # 1. automationexercise.com
    if svc.id == "automationexercise":
        if act.id == "login":
            login_url = resolved_vars["login_url"]
            email_ref = resolved_vars["email"]
            pass_ref = resolved_vars["password"]
            logout_var = _allocate_var(
                variables, p, "logout_url", "https://automationexercise.com/logout"
            )
            logout_url = f"{{{{{logout_var}}}}}"
            active_target = (
                f"{p}__confirm_existing_session"
                if block.session_policy == "skip_if_active"
                else f"{p}__logout_active_session"
            )
            active_label = (
                "Уже вошли -> Пропустить вход"
                if block.session_policy == "skip_if_active"
                else "Сессия активна -> Выйти и войти заново"
            )

            active_session_selectors: list[dict[str, Any]] = [
                {"text_contains": "Logout"},
                {"content_desc": "Logout"},
                {"text_contains": "Logged in as"},
            ]
            if block.session_policy == "relogin":
                active_session_selectors.append({"resource_id": "slider"})

            steps: list[dict[str, Any]] = [
                {
                    **_meta("Открыть страницу входа", domain="automationexercise.com"),
                    "id": f"{p}__open_login",
                    "action": "launch_app",
                    "package": "com.android.chrome",
                    "screen_hint": login_url,
                    "credential_binding": {
                        "service_domain": "automationexercise.com",
                        "login_url": block.params.get(
                            "login_url", "https://automationexercise.com/login"
                        ),
                        "login_var": resolved_var_names["email"],
                        "password_var": resolved_var_names["password"],
                        "require_login": True,
                        "require_password": True,
                    },
                },
                {
                    **_meta("Дождаться загрузки сайта", domain="automationexercise.com"),
                    "id": f"{p}__wait_site_ready",
                    "action": "wait_for_element",
                    "timeout_ms": 18000,
                    "selector": {
                        "any_of": [
                            {"text_contains": "Automation Exercise"},
                            {"content_desc": "Website for automation practice"},
                            {"text_contains": "Logged in as"},
                            {"text_contains": "Logout"},
                            {"text_contains": "Login to your account"},
                            {"resource_id": "slider"},
                            {"text_contains": "CATEGORY"},
                        ]
                    },
                },
                {
                    **_meta("Закрыть баннер Cookie (если есть)", domain="automationexercise.com"),
                    "id": f"{p}__accept_cookies",
                    "action": "human_tap",
                    "optional": True,
                    "timeout_ms": 1100,
                    "selector": {
                        "any_of": [
                            {"text": "Consent"},
                            {"text_contains": "Accept"},
                        ]
                    },
                },
            ]

            if block.ai_enabled:
                steps.append(
                    {
                        **_meta(
                            "🤖 AI-Развилка: Проверка активной сессии",
                            domain="automationexercise.com",
                        ),
                        "id": f"{p}__ai_route_session",
                        "action": "ai_branch",
                        "goal": (
                            f"Определи состояние экрана после открытия {login_url}: если "
                            "пользователь УЖЕ вошел в аккаунт (видна кнопка Logout, надпись "
                            "Logged in as, либо вместо формы Login to your account произошел "
                            "редирект на главную страницу с каталогом товаров) — выбери "
                            "active_session; если на экране открыта страница входа (заголовок "
                            "Signup / Login или поля Email / Password) — выбери login_form."
                        ),
                        "branches": {
                            "active_session": active_target,
                            "login_form": f"{p}__scroll_to_login",
                        },
                        "branch_labels": {
                            "active_session": f"🤖 AI: {active_label}",
                            "login_form": "🤖 AI: Форма входа открыта",
                        },
                        "fallback_goto": f"{p}__check_active_session",
                        "fallback_label": "🛡️ Резерв без AI -> Проверка UI",
                    }
                )

            steps.append(
                {
                    **_meta(
                        "Развилка: Уже выполнен вход в аккаунт?",
                        domain="automationexercise.com",
                    ),
                    "id": f"{p}__check_active_session",
                    "action": "branch_on_element",
                    "timeout_ms": 1800,
                    "cases": [
                        {
                            "label": active_label,
                            "selector": {"any_of": active_session_selectors},
                            "goto": active_target,
                        }
                    ],
                    "default_goto": f"{p}__scroll_to_login",
                    "default_label": "Сессии нет -> К форме входа",
                }
            )

            if block.session_policy == "skip_if_active":
                steps.append(
                    {
                        **_meta(
                            "Подтвердить активную сессию (без перезахода)",
                            domain="automationexercise.com",
                            verification_goal=(
                                "Подтвердить активную сессию на automationexercise.com"
                            ),
                        ),
                        "id": f"{p}__confirm_existing_session",
                        "action": "assert_element",
                        "branch_only": True,
                        "next_step_id": _BLOCK_EXIT,
                        "timeout_ms": 6000,
                        "selector": {
                            "any_of": [
                                {"text_contains": "Logged in as"},
                                {"text_contains": "Logout"},
                            ]
                        },
                    }
                )
            else:
                steps.extend(
                    [
                        {
                            **_meta(
                                "Выход из прошлой сессии (/logout)",
                                domain="automationexercise.com",
                            ),
                            "id": f"{p}__logout_active_session",
                            "action": "launch_app",
                            "branch_only": True,
                            "next_step_id": f"{p}__wait_login_after_logout",
                            "package": "com.android.chrome",
                            "screen_hint": logout_url,
                        },
                        {
                            **_meta(
                                "Дождаться формы входа после выхода",
                                domain="automationexercise.com",
                            ),
                            "id": f"{p}__wait_login_after_logout",
                            "action": "wait_for_element",
                            "branch_only": True,
                            "next_step_id": f"{p}__scroll_to_login",
                            "timeout_ms": 15000,
                            "selector": {
                                "any_of": [
                                    {"text_contains": "Signup / Login"},
                                    {"text_contains": "Login to your account"},
                                    {"resource_id": "login-email"},
                                ]
                            },
                        },
                    ]
                )

            steps.extend(
                [
                    {
                        **_meta("Прокрутить к кнопке Login", domain="automationexercise.com"),
                        "id": f"{p}__scroll_to_login",
                        "action": "scroll_to_element",
                        "direction": "up",
                        "max_swipes": 5,
                        "distance_ratio": 0.36,
                        "selector": {
                            "any_of": [
                                {"class_name": "android.widget.Button", "text": "Login"},
                                {"resource_id": "login-button"},
                            ]
                        },
                    },
                    {
                        **_meta("Ввести Email по кнопкам Gboard", domain="automationexercise.com"),
                        "id": f"{p}__type_email",
                        "action": "human_type",
                        "timeout_ms": 10000,
                        "selector": {
                            "any_of": [
                                {"resource_id": "login-email"},
                                {
                                    "class_name": "android.widget.EditText",
                                    "content_desc": "Email Address",
                                },
                            ]
                        },
                        "text": email_ref,
                        "post_check": {"require_editable": True},
                    },
                    {
                        **_meta("Ввести Пароль по кнопкам Gboard", domain="automationexercise.com"),
                        "id": f"{p}__type_password",
                        "action": "human_type",
                        "timeout_ms": 10000,
                        "selector": {
                            "any_of": [
                                {"resource_id": "login-password"},
                                {
                                    "class_name": "android.widget.EditText",
                                    "content_desc": "Password",
                                },
                            ]
                        },
                        "text": pass_ref,
                        "post_check": {"require_editable": True},
                    },
                    {
                        **_meta("Скрыть клавиатуру Gboard", domain="automationexercise.com"),
                        "id": f"{p}__hide_keyboard",
                        "action": "press_key",
                        "key": "back",
                    },
                    {
                        **_meta("Нажать кнопку Login", domain="automationexercise.com"),
                        "id": f"{p}__tap_login",
                        "action": "human_tap",
                        "timeout_ms": 8000,
                        "selector": {
                            "any_of": [
                                {"class_name": "android.widget.Button", "text": "Login"},
                                {"resource_id": "login-button"},
                            ]
                        },
                    },
                    {
                        **_meta(
                            "Проверить успешный вход в аккаунт",
                            domain="automationexercise.com",
                            verification_goal=(
                                "Подтвердить вход в аккаунт на automationexercise.com "
                                "(Logged in as / Logout)"
                            ),
                        ),
                        "id": f"{p}__verify_logged_in",
                        "action": "assert_element",
                        "timeout_ms": 18000,
                        "next_step_id": _BLOCK_EXIT,
                        "selector": {
                            "any_of": [
                                {"text_contains": "Logged in as"},
                                {"text_contains": "Logout"},
                            ]
                        },
                    },
                ]
            )
            return steps

        if act.id == "logout":
            logout_url = resolved_vars["logout_url"]
            return [
                {
                    **_meta("Развилка: Есть активная сессия для выхода?"),
                    "id": f"{p}__check_need_logout",
                    "action": "branch_on_element",
                    "timeout_ms": 1800,
                    "cases": [
                        {
                            "label": "Сессия активна -> Выполнить выход",
                            "selector": {
                                "any_of": [
                                    {"text_contains": "Logout"},
                                    {"text_contains": "Logged in as"},
                                ]
                            },
                            "goto": f"{p}__open_logout",
                        }
                    ],
                    "default_goto": _BLOCK_EXIT,
                    "default_label": "Уже вышли -> Пропустить",
                },
                {
                    **_meta("Перейти на страницу /logout"),
                    "id": f"{p}__open_logout",
                    "action": "launch_app",
                    "branch_only": True,
                    "next_step_id": f"{p}__verify_logged_out",
                    "package": "com.android.chrome",
                    "screen_hint": logout_url,
                },
                {
                    **_meta("Проверить возврат к форме входа"),
                    "id": f"{p}__verify_logged_out",
                    "action": "assert_element",
                    "branch_only": True,
                    "next_step_id": _BLOCK_EXIT,
                    "timeout_ms": 15000,
                    "selector": {
                        "any_of": [
                            {"text_contains": "Login to your account"},
                            {"text_contains": "Signup / Login"},
                        ]
                    },
                },
            ]

        if act.id == "register":
            signup_url_var = _allocate_var(
                variables, p, "signup_url", "https://automationexercise.com/login"
            )
            logout_url_var = _allocate_var(
                variables, p, "logout_url", "https://automationexercise.com/logout"
            )
            home_url_var = _allocate_var(
                variables, p, "home_url", "https://automationexercise.com/"
            )
            reg_steps: list[dict[str, Any]] = [
                {
                    **_meta("Открыть страницу регистрации"),
                    "id": f"{p}__open_signup",
                    "action": "launch_app",
                    "package": "com.android.chrome",
                    "screen_hint": f"{{{{{signup_url_var}}}}}",
                },
                {
                    **_meta("Дождаться загрузки сайта"),
                    "id": f"{p}__wait_header",
                    "action": "wait_for_element",
                    "timeout_ms": 18000,
                    "selector": {
                        "any_of": [
                            {"text_contains": "Automation Exercise"},
                            {"content_desc": "Website for automation practice"},
                            {"text_contains": "Logged in as"},
                            {"resource_id": "slider"},
                        ]
                    },
                },
                {
                    **_meta("Закрыть баннер Cookie (если есть)"),
                    "id": f"{p}__accept_cookies",
                    "action": "human_tap",
                    "optional": True,
                    "timeout_ms": 1100,
                    "selector": {"any_of": [{"text": "Consent"}, {"text_contains": "Accept"}]},
                },
                {
                    **_meta("Развилка: Выйти из старого аккаунта перед регистрацией?"),
                    "id": f"{p}__check_signed_in",
                    "action": "branch_on_element",
                    "timeout_ms": 1600,
                    "cases": [
                        {
                            "label": "Вход активен -> Выйти перед регистрацией",
                            "selector": {
                                "any_of": [
                                    {"text_contains": "Logout"},
                                    {"text_contains": "Logged in as"},
                                    {"resource_id": "slider"},
                                ]
                            },
                            "goto": f"{p}__logout_first",
                        }
                    ],
                    "default_goto": f"{p}__scroll_to_signup_btn",
                    "default_label": "Чистая сессия -> К форме New User Signup",
                },
                {
                    **_meta("Выйти из старого аккаунта (/logout)"),
                    "id": f"{p}__logout_first",
                    "action": "launch_app",
                    "branch_only": True,
                    "next_step_id": f"{p}__wait_after_logout",
                    "package": "com.android.chrome",
                    "screen_hint": f"{{{{{logout_url_var}}}}}",
                },
                {
                    **_meta("Дождаться экрана Signup / Login"),
                    "id": f"{p}__wait_after_logout",
                    "action": "wait_for_element",
                    "branch_only": True,
                    "next_step_id": f"{p}__scroll_to_signup_btn",
                    "timeout_ms": 15000,
                    "selector": {"text_contains": "New User Signup"},
                },
                {
                    **_meta("Прокрутить к секции New User Signup"),
                    "id": f"{p}__scroll_to_signup_btn",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 7,
                    "distance_ratio": 0.38,
                    "selector": {
                        "any_of": [
                            {"class_name": "android.widget.Button", "text": "Signup"},
                            {"resource_id": "signup-button"},
                        ]
                    },
                },
                {
                    **_meta("Сдвинуть форму Login выше экрана"),
                    "id": f"{p}__push_login_above",
                    "action": "human_swipe",
                    "direction": "up",
                    "distance_ratio": 0.44,
                },
                {
                    **_meta("Ввести Имя (Name) по Gboard"),
                    "id": f"{p}__type_signup_name",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {
                        "any_of": [
                            {"resource_id": "signup-name"},
                            {"class_name": "android.widget.EditText", "content_desc": "Name"},
                        ]
                    },
                    "text": resolved_vars["account_name"],
                },
                {
                    **_meta("Скрыть клавиатуру после имени"),
                    "id": f"{p}__hide_kbd_name",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Ввести Email регистрации по Gboard"),
                    "id": f"{p}__type_signup_email",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {
                        "any_of": [
                            {"resource_id": "signup-email"},
                            {
                                "class_name": "android.widget.EditText",
                                "content_desc": "Email Address",
                            },
                        ]
                    },
                    "text": resolved_vars["email"],
                },
                {
                    **_meta("Скрыть клавиатуру перед кнопкой Signup"),
                    "id": f"{p}__hide_kbd_email",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Нажать кнопку Signup"),
                    "id": f"{p}__tap_signup_btn",
                    "action": "human_tap",
                    "timeout_ms": 8000,
                    "selector": {
                        "any_of": [
                            {"class_name": "android.widget.Button", "text": "Signup"},
                            {"resource_id": "signup-button"},
                        ]
                    },
                },
                {
                    **_meta("Развилка: Email свободен или уже зарегистрирован?"),
                    "id": f"{p}__branch_email_taken_or_form",
                    "action": "branch_on_element",
                    "timeout_ms": 5000,
                    "cases": [
                        {
                            "label": "Email уже занят -> Пауза оператора",
                            "selector": {"text_contains": "Email Address already exist"},
                            "goto": f"{p}__pause_email_taken",
                        }
                    ],
                    "default_goto": f"{p}__wait_full_form",
                    "default_label": "Email свободен -> Заполнение анкеты",
                },
                {
                    **_meta("Пауза: Email уже зарегистрирован на сайте"),
                    "id": f"{p}__pause_email_taken",
                    "action": "pause_for_operator",
                    "branch_only": True,
                    "next_step_id": f"{p}__wait_full_form",
                    "message": (
                        "Этот Email уже зарегистрирован на automationexercise.com! "
                        "Нажмите «🎲 Новый Email» в блоке или введите другой адрес на экране "
                        "смартфона и нажмите Signup, затем «▶ Повторить шаг и продолжить»."
                    ),
                },
                {
                    **_meta("Дождаться полной анкеты аккаунта"),
                    "id": f"{p}__wait_full_form",
                    "action": "wait_for_element",
                    "timeout_ms": 20000,
                    "selector": {
                        "any_of": [
                            {"resource_id": "password"},
                            {"text_contains": "ENTER ACCOUNT INFORMATION"},
                            {"text_contains": "Enter Account Information"},
                        ]
                    },
                },
                {
                    **_meta("Прокрутить к полю Пароля"),
                    "id": f"{p}__scroll_pwd",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 5,
                    "distance_ratio": 0.38,
                    "selector": {"resource_id": "password"},
                },
                {
                    **_meta("Ввести Пароль анкеты"),
                    "id": f"{p}__type_pwd",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"resource_id": "password"},
                    "text": resolved_vars["password"],
                },
                {
                    **_meta("Скрыть клавиатуру"),
                    "id": f"{p}__hide_kbd_pwd",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Прокрутить к Имени и Фамилии"),
                    "id": f"{p}__scroll_fname",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 5,
                    "distance_ratio": 0.40,
                    "selector": {"resource_id": "first_name"},
                },
                {
                    **_meta("Ввести Имя (First Name)"),
                    "id": f"{p}__type_fname",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"resource_id": "first_name"},
                    "text": resolved_vars["first_name"],
                },
                {
                    **_meta("Скрыть клавиатуру"),
                    "id": f"{p}__hide_kbd_fname",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Прокрутить к Фамилии"),
                    "id": f"{p}__scroll_lname",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 3,
                    "distance_ratio": 0.35,
                    "selector": {"resource_id": "last_name"},
                },
                {
                    **_meta("Ввести Фамилию (Last Name)"),
                    "id": f"{p}__type_lname",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"resource_id": "last_name"},
                    "text": resolved_vars["last_name"],
                },
                {
                    **_meta("Скрыть клавиатуру"),
                    "id": f"{p}__hide_kbd_lname",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Прокрутить к Адресу"),
                    "id": f"{p}__scroll_addr",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 4,
                    "distance_ratio": 0.38,
                    "selector": {
                        "any_of": [{"resource_id": "address1"}, {"resource_id": "address"}]
                    },
                },
                {
                    **_meta("Ввести Адрес"),
                    "id": f"{p}__type_addr",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {
                        "any_of": [{"resource_id": "address1"}, {"resource_id": "address"}]
                    },
                    "text": resolved_vars["address"],
                },
                {
                    **_meta("Скрыть клавиатуру"),
                    "id": f"{p}__hide_kbd_addr",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Прокрутить к Региону / Штату"),
                    "id": f"{p}__scroll_state",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 5,
                    "distance_ratio": 0.38,
                    "selector": {"resource_id": "state"},
                },
                {
                    **_meta("Ввести Регион / Штат"),
                    "id": f"{p}__type_state",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"resource_id": "state"},
                    "text": resolved_vars["state"],
                },
                {
                    **_meta("Скрыть клавиатуру"),
                    "id": f"{p}__hide_kbd_state",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Прокрутить к Городу"),
                    "id": f"{p}__scroll_city",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 3,
                    "distance_ratio": 0.35,
                    "selector": {"resource_id": "city"},
                },
                {
                    **_meta("Ввести Город"),
                    "id": f"{p}__type_city",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"resource_id": "city"},
                    "text": resolved_vars["city"],
                },
                {
                    **_meta("Скрыть клавиатуру"),
                    "id": f"{p}__hide_kbd_city",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Прокрутить к Индексу"),
                    "id": f"{p}__scroll_zip",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 3,
                    "distance_ratio": 0.35,
                    "selector": {"resource_id": "zipcode"},
                },
                {
                    **_meta("Ввести Индекс"),
                    "id": f"{p}__type_zip",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"resource_id": "zipcode"},
                    "text": resolved_vars["zipcode"],
                },
                {
                    **_meta("Скрыть клавиатуру"),
                    "id": f"{p}__hide_kbd_zip",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Прокрутить к Телефону"),
                    "id": f"{p}__scroll_phone",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 3,
                    "distance_ratio": 0.35,
                    "selector": {"resource_id": "mobile_number"},
                },
                {
                    **_meta("Ввести Мобильный телефон"),
                    "id": f"{p}__type_phone",
                    "action": "human_type",
                    "timeout_ms": 10000,
                    "selector": {"resource_id": "mobile_number"},
                    "text": resolved_vars["mobile_number"],
                },
                {
                    **_meta("Скрыть клавиатуру"),
                    "id": f"{p}__hide_kbd_phone",
                    "action": "press_key",
                    "key": "back",
                },
                {
                    **_meta("Найти и нажать Create Account"),
                    "id": f"{p}__tap_create_account",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 4,
                    "distance_ratio": 0.36,
                    "tap_when_found": True,
                    "selector": {
                        "any_of": [
                            {
                                "class_name": "android.widget.Button",
                                "text_contains": "Create Account",
                            },
                            {"resource_id": "create-account"},
                        ]
                    },
                },
                {
                    **_meta("Проверить создание аккаунта"),
                    "id": f"{p}__assert_created",
                    "action": "assert_element",
                    "timeout_ms": 20000,
                    "selector": {
                        "any_of": [
                            {"text_contains": "ACCOUNT CREATED"},
                            {"text_contains": "Account Created"},
                        ]
                    },
                },
                {
                    **_meta("Перейти в профиль аккаунта"),
                    "id": f"{p}__open_home",
                    "action": "launch_app",
                    "package": "com.android.chrome",
                    "screen_hint": f"{{{{{home_url_var}}}}}",
                },
                {
                    **_meta(
                        "Проверить авторизацию нового аккаунта",
                        verification_goal="Подтвердить вход после регистрации нового аккаунта",
                    ),
                    "id": f"{p}__assert_signed_in",
                    "action": "assert_element",
                    "timeout_ms": 18000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {
                        "any_of": [
                            {"text_contains": "Logged in as"},
                            {"text_contains": "Logout"},
                        ]
                    },
                },
            ]
            return reg_steps

        if act.id == "verify_session":
            return [
                {
                    **_meta("Проверить активную авторизацию"),
                    "id": f"{p}__verify_session",
                    "action": "assert_element",
                    "timeout_ms": 15000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {
                        "any_of": [
                            {"text_contains": resolved_vars["expected_text"]},
                            {"text_contains": "Logout"},
                        ]
                    },
                }
            ]

    # 2. Google Account (accounts.google.com)
    if svc.id == "google_account" and act.id == "login":
        g_after_email_step = (
            f"{p}__ai_check_pwd_or_gate" if block.ai_enabled else f"{p}__branch_pwd_or_captcha"
        )
        g_email_input_sel: list[dict[str, Any]] = [
            {"resource_id": "identifierId"},
            {
                "class_name": "android.widget.EditText",
                "content_desc": "Телефон или адрес эл. почты",
            },
            {"content_desc": "Телефон или электронный адрес"},
            {"content_desc": "Email or phone"},
        ]
        g_saved_card_sel: dict[str, Any] = {
            "any_of": [
                {"text_contains": resolved_vars["google_email"]},
                {"content_desc": resolved_vars["google_email"]},
            ]
        }
        g_use_another_sel: dict[str, Any] = {
            "any_of": [
                {"text_contains": "Использовать другой аккаунт"},
                {"text_contains": "Use another account"},
                {"text_contains": "Другой аккаунт"},
            ]
        }
        g_entry_cases: list[dict[str, Any]] = []
        if block.session_policy == "skip_if_active":
            g_entry_cases.append(
                {
                    "label": "Сессия Google уже активна -> Пропустить вход",
                    "selector": {
                        "any_of": [
                            {"text_contains": "Добро пожаловать"},
                            {"text_contains": "Welcome"},
                            {"text_contains": "Аккаунт Google"},
                            {"text_contains": "Google Account"},
                        ]
                    },
                    "goto": f"{p}__verify_google",
                }
            )
        g_entry_cases.extend(
            [
                {
                    "label": "Поле Email уже открыто",
                    "selector": {"any_of": g_email_input_sel},
                    "goto": f"{p}__type_identifier",
                },
                {
                    "label": "Карточка аккаунта в списке выбора -> Выбрать",
                    "selector": g_saved_card_sel,
                    "goto": f"{p}__tap_saved_google_account",
                },
                {
                    "label": "Список чужих аккаунтов -> «Использовать другой аккаунт»",
                    "selector": g_use_another_sel,
                    "goto": f"{p}__tap_use_another_google_account",
                },
            ]
        )
        g_steps: list[dict[str, Any]] = [
            {
                **_meta("Открыть Google Вход (AddSession)", domain="google.com"),
                "id": f"{p}__open_google",
                "action": "launch_app",
                "package": "com.android.chrome",
                "screen_hint": resolved_vars["google_login_url"],
            },
            {
                **_meta("Развилка экрана входа / выбора аккаунта Google", domain="google.com"),
                "id": f"{p}__branch_google_entry",
                "action": "branch_on_element",
                "timeout_ms": 2800,
                "cases": g_entry_cases,
                "default_goto": f"{p}__wait_identifier",
                "default_label": "Ожидание поля Email",
            },
            {
                **_meta("Выбрать сохранённый аккаунт Google из списка", domain="google.com"),
                "id": f"{p}__tap_saved_google_account",
                "action": "human_tap",
                "branch_only": True,
                "next_step_id": g_after_email_step,
                "timeout_ms": 6000,
                "selector": g_saved_card_sel,
            },
            {
                **_meta("Нажать «Использовать другой аккаунт»", domain="google.com"),
                "id": f"{p}__tap_use_another_google_account",
                "action": "human_tap",
                "branch_only": True,
                "next_step_id": f"{p}__wait_identifier",
                "timeout_ms": 6000,
                "selector": g_use_another_sel,
            },
            {
                **_meta("Дождаться поля Email / Телефона", domain="google.com"),
                "id": f"{p}__wait_identifier",
                "action": "wait_for_element",
                "timeout_ms": 20000,
                "selector": {"any_of": g_email_input_sel},
            },
            {
                **_meta("Ввести Email Google по Gboard", domain="google.com"),
                "id": f"{p}__type_identifier",
                "action": "human_type",
                "timeout_ms": 12000,
                "selector": {
                    "any_of": [
                        {"resource_id": "identifierId"},
                        {"content_desc": "Телефон или электронный адрес"},
                        {"content_desc": "Email or phone"},
                    ]
                },
                "text": resolved_vars["google_email"],
                "post_check": {"require_editable": True},
            },
            {
                **_meta("Отправить логин клавишей Enter", domain="google.com"),
                "id": f"{p}__submit_identifier",
                "action": "press_key",
                "key": "enter",
            },
        ]
        if block.ai_enabled:
            g_steps.append(
                {
                    **_meta("🤖 AI-Развилка: Экран пароля или проверка?", domain="google.com"),
                    "id": f"{p}__ai_check_pwd_or_gate",
                    "action": "ai_branch",
                    "goal": (
                        "Проверь экран Google после ввода логина: если открыто поле ввода "
                        "пароля — выбери password_ready; иначе выбери human_gate."
                    ),
                    "branches": {
                        "password_ready": f"{p}__type_password",
                        "human_gate": f"{p}__pause_captcha_gate",
                    },
                    "branch_labels": {
                        "password_ready": "🤖 AI: Открыто поле пароля",
                        "human_gate": "🤖 AI: Требуется человек (CAPTCHA)",
                    },
                    "fallback_goto": f"{p}__branch_pwd_or_captcha",
                    "fallback_label": "🛡️ Защита / Без AI -> Проверка поля пароля",
                }
            )
        g_steps.extend(
            [
                {
                    **_meta("Развилка: Поле пароля или CAPTCHA?", domain="google.com"),
                    "id": f"{p}__branch_pwd_or_captcha",
                    "action": "branch_on_element",
                    "timeout_ms": 4500,
                    "cases": [
                        {
                            "label": "Поле пароля открыто -> Ввод пароля",
                            "selector": {
                                "any_of": [
                                    {"resource_id": "Passwd"},
                                    {"content_desc": "Введите пароль"},
                                    {"content_desc": "Enter your password"},
                                ]
                            },
                            "goto": f"{p}__type_password",
                        }
                    ],
                    "default_goto": f"{p}__pause_captcha_gate",
                    "default_label": "Показана CAPTCHA -> Пауза оператора (HITL)",
                },
                {
                    **_meta("👤 Пауза оператора: Ручной ввод CAPTCHA", domain="google.com"),
                    "id": f"{p}__pause_captcha_gate",
                    "action": "pause_for_operator",
                    "branch_only": True,
                    "next_step_id": f"{p}__wait_pwd_after_captcha",
                    "message": (
                        "Google показал проверку CAPTCHA. Решите капчу вручную на экране "
                        "смартфона (или мышкой в дашборде) и нажмите «Далее», затем "
                        "«▶ Повторить шаг и продолжить»."
                    ),
                },
                {
                    **_meta("Дождаться поля пароля после CAPTCHA", domain="google.com"),
                    "id": f"{p}__wait_pwd_after_captcha",
                    "action": "wait_for_element",
                    "branch_only": True,
                    "next_step_id": f"{p}__type_password",
                    "timeout_ms": 15000,
                    "selector": {
                        "any_of": [
                            {"resource_id": "Passwd"},
                            {"content_desc": "Введите пароль"},
                            {"content_desc": "Enter your password"},
                        ]
                    },
                },
                {
                    **_meta("Ввести Пароль Google по Gboard", domain="google.com"),
                    "id": f"{p}__type_password",
                    "action": "human_type",
                    "timeout_ms": 12000,
                    "selector": {
                        "any_of": [
                            {"resource_id": "Passwd"},
                            {
                                "class_name": "android.widget.EditText",
                                "content_desc": "Введите пароль",
                            },
                            {
                                "class_name": "android.widget.EditText",
                                "content_desc": "Enter your password",
                            },
                            {
                                "class_name": "android.widget.EditText",
                                "text_contains": "Введите пароль",
                            },
                            {
                                "class_name": "android.widget.EditText",
                                "text_contains": "Enter your password",
                            },
                            {"content_desc": "Введите пароль"},
                            {"content_desc": "Enter your password"},
                            {"text_contains": "Введите пароль"},
                            {"text_contains": "Enter your password"},
                            {"class_name": "android.widget.EditText"},
                        ]
                    },
                    "text": resolved_vars["google_password"],
                    "post_check": {"require_editable": True},
                },
                {
                    **_meta("Отправить пароль клавишей Enter", domain="google.com"),
                    "id": f"{p}__submit_password",
                    "action": "press_key",
                    "key": "enter",
                },
                {
                    **_meta("👤 Пауза оператора: Подтверждение 2FA", domain="google.com"),
                    "id": f"{p}__pause_2fa",
                    "action": "pause_for_operator",
                    "message": (
                        "Если Google запросил подтверждение 2FA — подтвердите вход на "
                        "смартфоне и нажмите «▶ Повторить шаг и продолжить»."
                    ),
                },
                {
                    **_meta("Пропустить предложение привязки (если есть)", domain="google.com"),
                    "id": f"{p}__dismiss_prompt",
                    "action": "human_tap",
                    "optional": True,
                    "timeout_ms": 2500,
                    "selector": {
                        "any_of": [
                            {"text_contains": "Не сейчас"},
                            {"text_contains": "Not now"},
                            {"text_contains": "Пропустить"},
                        ]
                    },
                },
                {
                    **_meta(
                        "Проверить вход в Google Аккаунт",
                        domain="google.com",
                        verification_goal="Подтвердить вход в профиль Google Аккаунта",
                    ),
                    "id": f"{p}__verify_google",
                    "action": "assert_element",
                    "timeout_ms": 18000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {
                        "any_of": [
                            {"text_contains": "Добро пожаловать"},
                            {"text_contains": "Welcome"},
                            {"text_contains": "Аккаунт Google"},
                            {"text_contains": "Google Account"},
                            {"text_contains": "Главная"},
                        ]
                    },
                },
            ]
        )
        return g_steps

    # 3. Google Search (google.com)
    if svc.id == "google_search" and act.id == "search":
        s_steps: list[dict[str, Any]] = [
            {
                **_meta("Открыть Google.com в Chrome", domain="google.com"),
                "id": f"{p}__open_google_search",
                "action": "launch_app",
                "package": "com.android.chrome",
                "screen_hint": "https://www.google.com/?hl=ru",
            },
            {
                **_meta("Развилка: Показан баннер Cookie Google?", domain="google.com"),
                "id": f"{p}__branch_cookie_consent",
                "action": "branch_on_element",
                "timeout_ms": 2000,
                "cases": [
                    {
                        "label": "Баннер Cookie -> Принять",
                        "selector": {
                            "any_of": [
                                {"text_contains": "Принять все"},
                                {"text_contains": "Accept all"},
                            ]
                        },
                        "goto": f"{p}__tap_accept_google_cookies",
                    }
                ],
                "default_goto": f"{p}__type_query",
                "default_label": "Сразу к строке поиска",
            },
            {
                **_meta("Нажать «Принять все»", domain="google.com"),
                "id": f"{p}__tap_accept_google_cookies",
                "action": "human_tap",
                "branch_only": True,
                "next_step_id": f"{p}__type_query",
                "timeout_ms": 5000,
                "selector": {
                    "any_of": [
                        {"text_contains": "Принять все"},
                        {"text_contains": "Accept all"},
                    ]
                },
            },
            {
                **_meta("Набрать поисковый запрос по Gboard", domain="google.com"),
                "id": f"{p}__type_query",
                "action": "human_type",
                "timeout_ms": 14000,
                "selector": {
                    "any_of": [
                        {"class_name": "android.widget.EditText"},
                        {"text_contains": "Поиск"},
                        {"content_desc": "Поиск"},
                        {"content_desc": "Search"},
                    ]
                },
                "text": resolved_vars["query"],
            },
            {
                **_meta("Нажать Поиск / Enter на Gboard", domain="google.com"),
                "id": f"{p}__press_search_enter",
                "action": "press_key",
                "key": "enter",
            },
        ]
        if block.ai_enabled:
            s_steps.append(
                {
                    **_meta("🤖 AI-Развилка: Проверка поисковой выдачи", domain="google.com"),
                    "id": f"{p}__ai_verify_serp",
                    "action": "ai_branch",
                    "goal": (
                        "Проверь экран Google после отправки запроса: если открыта "
                        "поисковая выдача с результатами — выбери results_ready; если "
                        "нужно прокрутить страницу — выбери scroll_more."
                    ),
                    "branches": {
                        "results_ready": f"{p}__scroll_results",
                        "scroll_more": f"{p}__scroll_results",
                    },
                    "branch_labels": {
                        "results_ready": "🤖 AI: Выдача загружена",
                        "scroll_more": "🤖 AI: Прокрутить выдачу",
                    },
                    "fallback_goto": f"{p}__scroll_results",
                    "fallback_label": "🛡️ Без AI -> Прокрутка выдачи",
                }
            )
        s_steps.extend(
            [
                {
                    **_meta("Плавный просмотр результатов (Безье)", domain="google.com"),
                    "id": f"{p}__scroll_results",
                    "action": "human_swipe",
                    "direction": "up",
                    "distance_ratio": 0.42,
                },
                {
                    **_meta(
                        "Проверить наличие результатов поиска",
                        domain="google.com",
                        verification_goal=(
                            "Проверить корректность поисковой выдачи Google "
                            f"по запросу {resolved_vars['query']}"
                        ),
                    ),
                    "id": f"{p}__verify_results",
                    "action": "assert_element",
                    "timeout_ms": 15000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {
                        "any_of": [
                            {"text_contains": resolved_vars["query"]},
                            {"resource_id": "rso"},
                            {"resource_id": "center_col"},
                            {"text_contains": "Результаты"},
                            {"text_contains": "Все"},
                            {"text_contains": "Картинки"},
                            {"class_name": "android.widget.EditText"},
                        ]
                    },
                },
            ]
        )
        return s_steps

    # 4. Google reCAPTCHA Demo Form (HITL — selects live interactive option, NEVER touches CAPTCHA,
    #    re-reads Submit coordinates with post_check after operator completes CAPTCHA)
    if svc.id == "google_recaptcha_demo" and act.id == "captcha_form_hitl":
        fav_color = resolved_vars.get("favorite_color")
        if not fav_color:
            color_var = _allocate_var(
                variables,
                p,
                "favorite_color",
                block.params.get("favorite_color", "Green") or "Green",
            )
            fav_color = f"{{{{{color_var}}}}}"
        form_url = resolved_vars.get("form_url")
        if not form_url:
            url_var = _allocate_var(
                variables,
                p,
                "form_url",
                block.params.get("form_url", "https://www.google.com/recaptcha/api2/demo"),
            )
            form_url = f"{{{{{url_var}}}}}"

        return [
            {
                **_meta("Открыть форму Google с reCAPTCHA", domain="google.com"),
                "id": f"{p}__open_form",
                "action": "launch_app",
                "package": "com.android.chrome",
                "screen_hint": form_url,
            },
            {
                **_meta("Дождаться загрузки интерактивной формы", domain="google.com"),
                "id": f"{p}__wait_form",
                "action": "wait_for_element",
                "timeout_ms": 18000,
                "selector": {
                    "any_of": [
                        {"resource_id": "recaptcha-demo-submit"},
                        {"text_contains": "ReCAPTCHA demo"},
                        {"text_contains": "Sample Form"},
                    ]
                },
            },
            {
                **_meta("Выбрать живую опцию формы (без disabled-полей)", domain="google.com"),
                "id": f"{p}__select_live_option",
                "action": "human_tap",
                "optional": True,
                "timeout_ms": 600,
                "selector": {
                    "any_of": [
                        {"text_contains": fav_color},
                        {"content_desc": fav_color},
                        {"text": "Green"},
                        {"text": "Red"},
                    ]
                },
            },
            {
                **_meta("👤 Пауза оператора: Ручное прохождение CAPTCHA", domain="google.com"),
                "id": f"{p}__pause_for_captcha",
                "action": "pause_for_operator",
                "message": (
                    "На форме Google активна проверка reCAPTCHA (текстовые поля First/Last/Email "
                    "на этом демо-стенде заблокированы самим Google как disabled, выбрана живая "
                    "опция формы). Пройдите CAPTCHA вручную в окне смартфона, НЕ нажимая Submit — "
                    "затем нажмите «▶ Продолжить», и система сама дожмёт Submit."
                ),
            },
            {
                **_meta(
                    "Прокрутить и дожать Submit (с пост-проверкой сдвига)", domain="google.com"
                ),
                "id": f"{p}__tap_submit",
                "action": "scroll_to_element",
                "direction": "up",
                "max_swipes": 4,
                "distance_ratio": 0.35,
                "tap_when_found": True,
                "selector": {
                    "any_of": [
                        {"resource_id": "recaptcha-demo-submit"},
                        {
                            "class_name": "android.widget.Button",
                            "text_contains": "Submit",
                        },
                    ]
                },
                "post_check": {
                    "settle_ms": 450,
                    "retry_tap_on_mismatch": True,
                    "expect_any_selector": {
                        "any_of": [
                            {"text_contains": "Verification Success"},
                            {"text_contains": "Hooray"},
                        ]
                    },
                },
            },
            {
                **_meta(
                    "Проверить успешное прохождение формы",
                    domain="google.com",
                    verification_goal=(
                        "Подтвердить отправку формы после ручной CAPTCHA "
                        "(Verification Success... Hooray!)"
                    ),
                ),
                "id": f"{p}__verify_success",
                "action": "assert_element",
                "timeout_ms": 15000,
                "next_step_id": _BLOCK_EXIT,
                "selector": {
                    "any_of": [
                        {"text_contains": "Verification Success"},
                        {"text_contains": "Hooray"},
                    ]
                },
            },
        ]

    # 5. Fossify Notes APK
    if svc.id == "fossify_notes" and act.id == "create_note":
        return [
            {
                **_meta("Проверить / Установить fossify-notes.apk"),
                "id": f"{p}__ensure_apk",
                "action": "ensure_app",
                "package": "org.fossify.notes",
                "apk_file": "fossify-notes.apk",
                "grant_permissions": True,
            },
            {
                **_meta("Чистый сброс приложения заметок"),
                "id": f"{p}__reset_notes",
                "action": "stop_app",
                "package": "org.fossify.notes",
                "clear_data": True,
            },
            {
                **_meta("Запустить Fossify Notes"),
                "id": f"{p}__launch_notes",
                "action": "launch_app",
                "package": "org.fossify.notes",
            },
            {
                **_meta("Набрать текст заметки по кнопкам Gboard (RU/EN)"),
                "id": f"{p}__type_note",
                "action": "human_type",
                "timeout_ms": 14000,
                "selector": {"class_name": "android.widget.EditText"},
                "text": resolved_vars["note_text"],
                "post_check": {"require_editable": True},
            },
            {
                **_meta("Проверить набранный текст в заметке"),
                "id": f"{p}__verify_note",
                "action": "assert_element",
                "timeout_ms": 8000,
                "selector": {"text_contains": resolved_vars["note_text"]},
            },
            {
                **_meta(
                    "Долгое удержание заметки (/dev/uinput)",
                    verification_goal=(
                        "Подтвердить создание и сохранение текста заметки в Fossify Notes"
                    ),
                ),
                "id": f"{p}__long_press_note",
                "action": "human_long_press",
                "duration_ms": 750,
                "next_step_id": _BLOCK_EXIT,
                "selector": {"text_contains": resolved_vars["note_text"]},
            },
        ]

    # 6. Android Settings
    if svc.id == "android_settings" and act.id == "navigate_section":
        nav_steps: list[dict[str, Any]] = [
            {
                **_meta("Сбросить Настройки к началу списка"),
                "id": f"{p}__stop_settings",
                "action": "stop_app",
                "package": "com.android.settings",
            },
            {
                **_meta("Открыть системные Настройки Android"),
                "id": f"{p}__launch_settings",
                "action": "launch_app",
                "package": "com.android.settings",
            },
        ]
        if block.ai_enabled:
            nav_steps.append(
                {
                    **_meta("🤖 AI-Развилка: Виден ли нужный раздел сразу?"),
                    "id": f"{p}__ai_check_section",
                    "action": "ai_branch",
                    "goal": (
                        f"Проверь экран Настроек Android: если пункт "
                        f"{resolved_vars['section_title']} уже виден на экране — выбери "
                        "visible_now; иначе выбери scroll_down."
                    ),
                    "branches": {
                        "visible_now": f"{p}__scroll_and_tap",
                        "scroll_down": f"{p}__scroll_and_tap",
                    },
                    "branch_labels": {
                        "visible_now": "🤖 AI: Пункт уже на экране",
                        "scroll_down": "🤖 AI: Нужна прокрутка вниз",
                    },
                    "fallback_goto": f"{p}__scroll_and_tap",
                    "fallback_label": "🛡️ Без AI -> Поиск прокруткой",
                }
            )
        nav_steps.extend(
            [
                {
                    **_meta("Прокрутить и открыть выбранный раздел"),
                    "id": f"{p}__scroll_and_tap",
                    "action": "scroll_to_element",
                    "direction": "up",
                    "max_swipes": 6,
                    "distance_ratio": 0.48,
                    "tap_when_found": True,
                    "selector": {
                        "any_of": [
                            {"text_contains": resolved_vars["section_title"]},
                            {"text_contains": "О телефоне"},
                        ]
                    },
                },
                {
                    **_meta(
                        "Проверить открытый экран раздела",
                        verification_goal=(
                            "Подтвердить открытие целевого раздела системных Настроек"
                        ),
                    ),
                    "id": f"{p}__verify_section",
                    "action": "assert_element",
                    "timeout_ms": 8000,
                    "next_step_id": _BLOCK_EXIT,
                    "selector": {"text_contains": resolved_vars["expected_text"]},
                },
            ]
        )
        return nav_steps

    raise ScenarioValidationError(f"Неизвестное действие «{act.id}» для сервиса «{svc.id}»")


def _build_atomic_selector(params: dict[str, str], default_text: str) -> dict[str, Any]:
    rid = params.get("resource_id", "").strip()
    txt = params.get("target_text", "").strip()
    ocr = params.get("ocr_contains", "").strip()

    if rid and txt:
        return {
            "any_of": [
                {"resource_id": rid},
                {"text_contains": txt},
                {"content_desc": txt},
            ]
        }
    if rid:
        return {"resource_id": rid}
    if ocr:
        return {"ocr_contains": ocr}
    fallback = txt or default_text
    return {
        "any_of": [
            {"text_contains": fallback},
            {"content_desc": fallback},
            {"resource_id": fallback},
        ]
    }


def _build_control_or_atomic_block_steps(
    *,
    block: PipelineBlock,
    variables: dict[str, str],
    entity_vault: EntityVaultDB | None = None,
) -> list[dict[str, Any]]:
    p = block.block_id

    if block.kind == "ai_branch":
        b_title = block.title.strip() or "🤖 AI-Развилка (Принятие решения ИИ)"
        goal = (
            block.goal.strip()
            or block.params.get("goal", "").strip()
            or "Проанализируй экран смартфона и выбери подходящую ветку сценария."
        )
        raw_branches = (
            dict(block.branches)
            if block.branches
            else {
                "continue_main": "__next__",
                "complete_early": COMPLETE_STEP_ID,
            }
        )
        labels = dict(block.branch_labels)
        return [
            {
                "title": b_title,
                "block_id": p,
                "block_title": b_title,
                "service_id": "ai_supervisor",
                "fault_policy": block.fault_policy,
                "id": f"{p}__ai_decision",
                "action": "ai_branch",
                "goal": goal,
                "branches": raw_branches,
                "branch_labels": labels,
                "fallback_goto": block.fallback_target or _BLOCK_EXIT,
                "fallback_label": "🛡️ Резервный маршрут без AI",
            }
        ]

    if block.kind == "condition_branch":
        cond_type = (
            block.params.get("condition_type") or "text_contains"
        ).strip() or "text_contains"
        raw_val = (
            block.params.get("condition_value")
            or block.params.get("text_contains")
            or "Logged in as"
        ).strip() or "Logged in as"
        if_target = block.if_found_target or _BLOCK_EXIT
        else_target = block.else_target or COMPLETE_STEP_ID
        ai_assist = block.ai_enabled or block.params.get("ai_assist", "").strip().lower() in (
            "true",
            "1",
            "yes",
        )

        if cond_type == "ai_context_check":
            b_title = block.title.strip() or f"🟠 Условие AI: {raw_val[:32]}"
            ai_goal = (
                block.goal.strip()
                or f"Проверь строго экран смартфона по условию: «{raw_val}». "
                "Если условие выполняется — выбери condition_met, иначе condition_not_met."
            )
            return [
                {
                    "title": b_title,
                    "block_id": p,
                    "block_title": b_title,
                    "service_id": "logic",
                    "fault_policy": block.fault_policy,
                    "id": f"{p}__condition",
                    "action": "ai_branch",
                    "goal": ai_goal,
                    "branches": {
                        "condition_met": if_target,
                        "condition_not_met": else_target,
                    },
                    "branch_labels": {
                        "condition_met": f"🤖 Да: {raw_val[:22]}",
                        "condition_not_met": "🤖 Нет",
                    },
                    "fallback_goto": else_target,
                    "fallback_label": "🛡️ Без AI -> Нет",
                }
            ]

        var_name = _allocate_var(
            variables,
            p,
            "condition_text",
            raw_val,
            force_namespace=True,
        )
        var_ref = f"{{{{{var_name}}}}}"

        if cond_type == "text_not_contains":
            b_title = block.title.strip() or f"🟠 Условие: Текста «{raw_val[:22]}» НЕТ"
            selector: dict[str, Any] = {"text_contains": var_ref}
            case_goto = f"{p}__ai_assist" if ai_assist else else_target
            def_goto = if_target
            case_lbl = f"Нет: текст «{raw_val}» найден"
            def_lbl = f"Да: текста «{raw_val}» нет"
        elif cond_type == "resource_id_exists":
            b_title = block.title.strip() or f"🟠 Условие: Элемент id={raw_val[:22]}"
            selector = {"resource_id": var_ref}
            case_goto = if_target
            def_goto = f"{p}__ai_assist" if ai_assist else else_target
            case_lbl = f"Да: найден id «{raw_val}»"
            def_lbl = f"Нет: id «{raw_val}» не найден"
        elif cond_type == "package_is":
            b_title = block.title.strip() or f"🟠 Условие: Пакет {raw_val[:24]}"
            selector = {"package_name": var_ref}
            case_goto = if_target
            def_goto = f"{p}__ai_assist" if ai_assist else else_target
            case_lbl = f"Да: пакет «{raw_val}»"
            def_lbl = "Нет: другой пакет"
        elif cond_type == "ocr_text_contains":
            b_title = block.title.strip() or f"🟠 Условие OCR: «{raw_val[:22]}»"
            selector = {"ocr_contains": var_ref}
            case_goto = if_target
            def_goto = f"{p}__ai_assist" if ai_assist else else_target
            case_lbl = f"Да: OCR «{raw_val}»"
            def_lbl = f"Нет: OCR без «{raw_val}»"
        else:
            b_title = block.title.strip() or "🟠 Условие: Проверка текста/элемента на экране"
            selector = {"text_contains": var_ref}
            case_goto = if_target
            def_goto = f"{p}__ai_assist" if ai_assist else else_target
            case_lbl = f"Да: найден «{raw_val}»"
            def_lbl = f"Нет: «{raw_val}» не найден"

        cond_steps: list[dict[str, Any]] = [
            {
                "title": b_title,
                "block_id": p,
                "block_title": b_title,
                "service_id": "logic",
                "fault_policy": block.fault_policy,
                "id": f"{p}__condition",
                "action": "branch_on_element",
                "timeout_ms": 2000,
                "cases": [
                    {
                        "label": case_lbl,
                        "selector": selector,
                        "goto": case_goto,
                    }
                ],
                "default_goto": def_goto,
                "default_label": "🤖 Проверить через AI"
                if ai_assist and cond_type != "text_not_contains"
                else def_lbl,
            }
        ]
        if ai_assist:
            cond_steps.append(
                {
                    "title": f"🤖 AI-проверка условия ({cond_type})",
                    "block_id": p,
                    "block_title": b_title,
                    "service_id": "logic",
                    "fault_policy": block.fault_policy,
                    "id": f"{p}__ai_assist",
                    "action": "ai_branch",
                    "branch_only": True,
                    "goal": (
                        f"Детерминированный поиск ({cond_type}: «{raw_val}») не совпал. "
                        "Проверь строго по элементам экрана: если условие семантически "
                        "ВЫПОЛНЯЕТСЯ — выбери condition_met; иначе — condition_not_met."
                    ),
                    "branches": {
                        "condition_met": if_target,
                        "condition_not_met": else_target,
                    },
                    "branch_labels": {
                        "condition_met": "🤖 AI: Да (условие выполнено)",
                        "condition_not_met": "🤖 AI: Нет",
                    },
                    "fallback_goto": else_target,
                    "fallback_label": "🛡️ Без AI -> Нет",
                }
            )
        return cond_steps

    if block.kind == "operator_pause":
        b_title = block.title.strip() or "👤 Пауза оператора (CAPTCHA / 2FA / Проверка)"
        msg = (
            block.params.get("message", "").strip()
            or "Выполните ручное действие (например, CAPTCHA или 2FA) и нажмите «Продолжить»."
        )
        return [
            {
                "title": b_title,
                "block_id": p,
                "block_title": b_title,
                "service_id": "hitl",
                "fault_policy": block.fault_policy,
                "id": f"{p}__operator_pause",
                "action": "pause_for_operator",
                "message": msg,
                "next_step_id": _BLOCK_EXIT,
            }
        ]

    # atomic_step
    act_kind = block.atomic_action or "human_tap"
    b_title = block.title.strip() or f"👆 Базовый шаг ({act_kind})"
    raw_dom = block.params.get("service_domain", "").strip()
    norm_dom = normalize_service_domain(raw_dom) if raw_dom else ""
    if norm_dom == "generic":
        norm_dom = ""
    is_optional = block.params.get("optional", "").strip().lower() == "true"
    base_meta: dict[str, Any] = {
        "title": b_title,
        "block_id": p,
        "block_title": b_title,
        "fault_policy": block.fault_policy,
        "id": f"{p}__atomic",
        "next_step_id": _BLOCK_EXIT,
    }
    if norm_dom:
        base_meta["service_domain"] = norm_dom

    if act_kind == "launch_app":
        pkg = block.params.get("package", "com.android.chrome").strip() or "com.android.chrome"
        url = block.params.get("screen_hint", "https://www.google.com").strip()
        return [
            {
                **base_meta,
                "action": "launch_app",
                "package": pkg,
                "screen_hint": url,
            }
        ]
    if act_kind == "press_key":
        key_val = block.params.get("key", "enter").strip() or "enter"
        return [
            {
                **base_meta,
                "action": "press_key",
                "key": key_val,
            }
        ]
    if act_kind == "human_type":
        typed = block.params.get("text", "PhoneFarm").strip() or "PhoneFarm"
        cred_role = block.params.get("credential_role", "").strip().lower()
        step_dict: dict[str, Any] = {
            **base_meta,
            "action": "human_type",
            "selector": _build_atomic_selector(block.params, "Search"),
            "text": typed,
            "optional": is_optional,
        }
        if norm_dom and (cred_role in ("login", "password") or "{{account_" in typed):
            stored_cred = (
                entity_vault.get_credentials("*", norm_dom) if entity_vault is not None else None
            )
            if cred_role == "login" or "{{account_login}}" in typed:
                variables.setdefault(
                    "account_login",
                    stored_cred.login if stored_cred is not None else "",
                )
                step_dict["text"] = "{{account_login}}"
                step_dict["credential_binding"] = {
                    "service_domain": norm_dom,
                    "login_var": "account_login",
                    "require_login": True,
                    "require_password": False,
                }
            elif cred_role == "password" or "{{account_password}}" in typed:
                variables.setdefault("account_password", "")
                step_dict["text"] = "{{account_password}}"
                step_dict["credential_binding"] = {
                    "service_domain": norm_dom,
                    "password_var": "account_password",
                    "require_login": False,
                    "require_password": True,
                }
        return [step_dict]
    if act_kind == "scroll_to_element":
        return [
            {
                **base_meta,
                "action": "scroll_to_element",
                "direction": "up",
                "tap_when_found": True,
                "optional": is_optional,
                "selector": _build_atomic_selector(block.params, "Submit"),
            }
        ]
    if act_kind == "assert_element":
        return [
            {
                **base_meta,
                "action": "assert_element",
                "optional": is_optional,
                "selector": _build_atomic_selector(block.params, "Success"),
            }
        ]
    return [
        {
            **base_meta,
            "action": "human_tap",
            "optional": is_optional,
            "selector": _build_atomic_selector(block.params, "OK"),
        }
    ]


def compile_block_pipeline(
    req: BlockCompileRequest,
    registry: ServiceRegistry | None = None,
    entity_vault: EntityVaultDB | None = None,
) -> CompiledPipelineResult:
    """Compile a Scratch/JSON `PipelineBlock` sequence into a validated `ScenarioDefinition`."""

    active_reg = registry or ServiceRegistry.load_default()
    variables: dict[str, str] = {}
    per_block_steps: list[list[dict[str, Any]]] = []
    block_entry_step_id: dict[str, str] = {}

    param_key_counts: dict[str, int] = {}
    for raw_blk in req.blocks:
        if raw_blk.kind == "service_action":
            svc_pre = active_reg.get_service(raw_blk.service_id)
            act_pre = svc_pre.get_action(raw_blk.action_id) if svc_pre else None
            if act_pre is not None:
                for p_spec in act_pre.parameters:
                    param_key_counts[p_spec.key] = param_key_counts.get(p_spec.key, 0) + 1
    shared_param_keys = frozenset(k for k, cnt in param_key_counts.items() if cnt > 1)

    seen_block_ids: set[str] = set()
    normalized_blocks: list[PipelineBlock] = []
    for idx, raw_blk in enumerate(req.blocks):
        b_id = raw_blk.block_id.strip() or f"b{idx + 1}"
        if b_id in seen_block_ids:
            b_id = f"{b_id}_{idx + 1}"
        seen_block_ids.add(b_id)
        blk = raw_blk.model_copy(update={"block_id": b_id})
        normalized_blocks.append(blk)

        if blk.kind == "service_action":
            svc = active_reg.get_service(blk.service_id)
            if svc is None:
                raise ScenarioValidationError(
                    f"Блок «{blk.block_id}»: сервис «{blk.service_id}» не найден в реестре"
                )
            act = svc.get_action(blk.action_id)
            if act is None:
                raise ScenarioValidationError(
                    f"Блок «{blk.block_id}»: действие «{blk.action_id}» не найдено "
                    f"в сервисе «{svc.name}»"
                )
            built = _build_service_action_steps(
                block=blk,
                svc=svc,
                act=act,
                variables=variables,
                shared_param_keys=shared_param_keys,
                entity_vault=entity_vault,
            )
        else:
            built = _build_control_or_atomic_block_steps(
                block=blk,
                variables=variables,
                entity_vault=entity_vault,
            )

        per_block_steps.append(built)
        block_entry_step_id[blk.block_id] = str(built[0]["id"])

    def _resolve_target(raw_target: str, current_step_id: str, next_block_entry: str) -> str:
        cleaned = raw_target.strip()
        if cleaned in (_BLOCK_EXIT, "__next__", ""):
            resolved = next_block_entry
        elif cleaned.startswith("block:"):
            blk_key = cleaned.split(":", 1)[1]
            resolved = block_entry_step_id.get(blk_key, next_block_entry)
        elif cleaned in block_entry_step_id:
            resolved = block_entry_step_id[cleaned]
        else:
            resolved = cleaned

        if resolved == current_step_id:
            return next_block_entry if next_block_entry != current_step_id else COMPLETE_STEP_ID
        return resolved

    flat_steps: list[dict[str, Any]] = []
    for b_idx, step_list in enumerate(per_block_steps):
        next_entry = (
            str(per_block_steps[b_idx + 1][0]["id"])
            if b_idx + 1 < len(per_block_steps)
            else COMPLETE_STEP_ID
        )
        for st in step_list:
            st_id = str(st["id"])
            action = st.get("action")
            if action == "branch_on_element":
                for case in st.get("cases", []):
                    case["goto"] = _resolve_target(str(case["goto"]), st_id, next_entry)
                if st.get("default_goto") is not None:
                    st["default_goto"] = _resolve_target(str(st["default_goto"]), st_id, next_entry)
            elif action == "ai_branch":
                raw_br = st.get("branches", {})
                st["branches"] = {
                    k: _resolve_target(str(v), st_id, next_entry) for k, v in raw_br.items()
                }
                if st.get("fallback_goto") is not None:
                    st["fallback_goto"] = _resolve_target(
                        str(st["fallback_goto"]), st_id, next_entry
                    )
            elif action == "loop_gate":
                st["loop_goto"] = _resolve_target(str(st["loop_goto"]), st_id, next_entry)
                if st.get("exit_goto") is not None:
                    st["exit_goto"] = _resolve_target(str(st["exit_goto"]), st_id, next_entry)
            else:
                if st.get("next_step_id") is not None:
                    resolved_nxt = _resolve_target(str(st["next_step_id"]), st_id, next_entry)
                    if (
                        resolved_nxt == COMPLETE_STEP_ID
                        and not st.get("branch_only", False)
                        and (b_idx == len(per_block_steps) - 1 and st is step_list[-1])
                    ):
                        st.pop("next_step_id", None)
                    else:
                        st["next_step_id"] = resolved_nxt
            flat_steps.append(st)

    payload_dict: dict[str, Any] = {
        "schema_version": "1.4",
        "id": req.id,
        "name": req.name,
        "description": req.description
        or "Собрано в визуальном конструкторе модульных JSON-блоков САР",
        "variables": variables,
        "human_profile": HumanProfile(
            reading_pause_ms=(260, 540),
            typing_wpm_range=(64, 86),
            tap_gaussian_sigma=0.16,
            swipe_curvature=(0.06, 0.14),
        ).model_dump(mode="json"),
        "blocks": [blk.model_dump(exclude_defaults=False) for blk in normalized_blocks],
        "steps": flat_steps,
    }

    scenario = ScenarioDefinition.model_validate(payload_dict)
    raw_yaml = yaml.safe_dump(
        payload_dict,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )
    graph = extract_scenario_graph(scenario)
    return CompiledPipelineResult(
        scenario=scenario,
        raw_text=raw_yaml,
        graph=graph,
    )


def _step_title_and_summary(step: ScenarioStep) -> tuple[str, str, GraphNodeKind, bool]:
    base_title = step.title.strip()
    if isinstance(step, AiBranchStep):
        return (
            base_title or f"🤖 AI-Развилка ({step.id})",
            step.goal,
            "ai_branch",
            True,
        )
    if isinstance(step, LoopGateStep):
        return (
            base_title or f"🔁 Цикл ({step.iterations})",
            f"Повторов: {step.iterations} -> {step.loop_goto}",
            "branch",
            False,
        )
    if isinstance(step, BranchOnElementStep):
        conds = "; ".join(c.label or c.selector.describe_ru() for c in step.cases)
        return (
            base_title or f"🔀 Развилка ({step.id})",
            conds,
            "branch",
            False,
        )
    if isinstance(step, PauseForOperatorStep):
        return (
            base_title or f"👤 Пауза оператора ({step.id})",
            step.message,
            "pause",
            False,
        )
    if isinstance(step, LaunchAppStep):
        summary = f"{step.package}" + (f" -> {step.screen_hint}" if step.screen_hint else "")
        return (base_title or f"🚀 Запуск {step.package}", summary, "action", False)
    if isinstance(step, EnsureAppStep):
        return (
            base_title or f"📦 APK {step.package}",
            step.apk_file or step.package,
            "action",
            False,
        )
    if isinstance(step, StopAppStep):
        return (
            base_title or f"⏹ Стоп {step.package}",
            "Очистка данных" if step.clear_data else step.package,
            "action",
            False,
        )
    if isinstance(step, HumanTypeStep):
        return (
            base_title or f"⌨️ Ввод Gboard ({step.id})",
            f"Текст: {step.text}",
            "action",
            False,
        )
    if isinstance(step, HumanTapStep):
        return (
            base_title or f"👆 Касание ({step.id})",
            step.selector.describe_ru(),
            "action",
            False,
        )
    if isinstance(step, HumanLongPressStep):
        return (
            base_title or f"👇 Удержание {step.duration_ms} мс",
            step.selector.describe_ru(),
            "action",
            False,
        )
    if isinstance(step, ScrollToElementStep):
        return (
            base_title or f"📜 Прокрутка ({step.id})",
            step.selector.describe_ru(),
            "action",
            False,
        )
    if isinstance(step, HumanSwipeStep):
        return (
            base_title or f"👋 Свайп ({step.direction})",
            f"Дистанция {step.distance_ratio:.2f}",
            "action",
            False,
        )
    if isinstance(step, PressKeyStep):
        return (
            base_title or f"🔘 Клавиша «{step.key}»",
            f"Системная клавиша {step.key}",
            "action",
            False,
        )
    if isinstance(step, WaitForElementStep):
        return (
            base_title or f"⏳ Ожидание ({step.id})",
            step.selector.describe_ru(),
            "action",
            False,
        )
    if isinstance(step, AssertElementStep):
        return (
            base_title or f"✅ Проверка ({step.id})",
            step.selector.describe_ru(),
            "action",
            False,
        )
    return (base_title or step.id, step.action, "action", False)


def _next_linear_target(steps: list[ScenarioStep], idx: int) -> str:
    skip_branch_only = not steps[idx].branch_only
    nxt = idx + 1
    while skip_branch_only and nxt < len(steps):
        if not steps[nxt].branch_only:
            break
        nxt += 1
    if nxt >= len(steps):
        return COMPLETE_STEP_ID
    return steps[nxt].id


def extract_scenario_graph(scenario: ScenarioDefinition) -> ScenarioGraphDto:
    """Extract full directed graph (nodes, all branching/AI edges, and Scratch block groups)."""

    nodes: list[GraphNodeDto] = []
    edges: list[GraphEdgeDto] = []
    block_groups: dict[str, GraphBlockGroupDto] = {}

    steps = scenario.steps
    for idx, step in enumerate(steps):
        title, summary, kind, ai_conn = _step_title_and_summary(step)
        nodes.append(
            GraphNodeDto(
                id=step.id,
                index=idx + 1,
                title=title,
                action=step.action,
                kind=kind,
                block_id=step.block_id,
                block_title=step.block_title,
                service_id=step.service_id,
                branch_only=step.branch_only,
                ai_connected=ai_conn,
                summary_ru=summary,
            )
        )
        if step.block_id:
            grp = block_groups.get(step.block_id)
            if grp is None:
                grp = GraphBlockGroupDto(
                    block_id=step.block_id,
                    block_title=step.block_title or step.block_id,
                    service_id=step.service_id,
                    step_ids=[],
                )
                block_groups[step.block_id] = grp
            grp.step_ids.append(step.id)
            if kind in ("branch", "ai_branch"):
                grp.has_branch = True
            if kind == "ai_branch":
                grp.has_ai_branch = True

        if isinstance(step, BranchOnElementStep):
            for c_idx, case in enumerate(step.cases):
                edges.append(
                    GraphEdgeDto(
                        id=f"{step.id}__case_{c_idx}__{case.goto}",
                        from_step_id=step.id,
                        to_step_id=case.goto,
                        kind="branch_match",
                        label=case.label or f"Да: {case.selector.describe_ru()}",
                    )
                )
            def_target = (
                step.default_goto
                if step.default_goto is not None
                else _next_linear_target(steps, idx)
            )
            edges.append(
                GraphEdgeDto(
                    id=f"{step.id}__default__{def_target}",
                    from_step_id=step.id,
                    to_step_id=def_target,
                    kind="branch_default",
                    label=step.default_label or "Иначе (по умолчанию)",
                )
            )
        elif isinstance(step, LoopGateStep):
            edges.append(
                GraphEdgeDto(
                    id=f"{step.id}__loop__{step.loop_goto}",
                    from_step_id=step.id,
                    to_step_id=step.loop_goto,
                    kind="branch_match",
                    label=f"🔁 Повтор ({step.iterations})",
                )
            )
            ex_target = (
                step.exit_goto if step.exit_goto is not None else _next_linear_target(steps, idx)
            )
            edges.append(
                GraphEdgeDto(
                    id=f"{step.id}__exit__{ex_target}",
                    from_step_id=step.id,
                    to_step_id=ex_target,
                    kind="branch_default",
                    label="✅ Цикл завершен",
                )
            )
        elif isinstance(step, AiBranchStep):
            for b_key, b_target in step.branches.items():
                edges.append(
                    GraphEdgeDto(
                        id=f"{step.id}__ai_{b_key}__{b_target}",
                        from_step_id=step.id,
                        to_step_id=b_target,
                        kind="ai_branch",
                        label=step.branch_labels.get(b_key) or f"🤖 AI: {b_key}",
                        branch_key=b_key,
                    )
                )
            fb_target = (
                step.fallback_goto
                if step.fallback_goto is not None
                else _next_linear_target(steps, idx)
            )
            edges.append(
                GraphEdgeDto(
                    id=f"{step.id}__aifb__{fb_target}",
                    from_step_id=step.id,
                    to_step_id=fb_target,
                    kind="ai_fallback",
                    label=step.fallback_label or "🛡️ Резерв без AI",
                )
            )
        else:
            if step.next_step_id is not None:
                edges.append(
                    GraphEdgeDto(
                        id=f"{step.id}__explicit__{step.next_step_id}",
                        from_step_id=step.id,
                        to_step_id=step.next_step_id,
                        kind="explicit",
                        label="Переход",
                    )
                )
            else:
                lin_target = _next_linear_target(steps, idx)
                edges.append(
                    GraphEdgeDto(
                        id=f"{step.id}__linear__{lin_target}",
                        from_step_id=step.id,
                        to_step_id=lin_target,
                        kind="linear",
                        label="Завершение" if lin_target == COMPLETE_STEP_ID else "",
                    )
                )

    nodes.append(
        GraphNodeDto(
            id=COMPLETE_STEP_ID,
            index=len(steps) + 1,
            title="🏁 Сценарий завершен",
            action="complete",
            kind="terminal",
            summary_ru="Успешное завершение графа сценария",
        )
    )

    return ScenarioGraphDto(
        nodes=nodes,
        edges=edges,
        blocks=list(block_groups.values()),
    )
