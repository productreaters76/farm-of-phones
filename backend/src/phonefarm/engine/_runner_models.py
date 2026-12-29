"""Core Pydantic state models, types, errors, and APK helpers for `ScenarioRunner`."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_serializer

from phonefarm.ai.experience import canonical_selector_key
from phonefarm.dal.adb_driver import AdbDeviceDriver
from phonefarm.dal.base import ApkInstallerProvider, DeviceDriver
from phonefarm.dal.registry import DeviceRegistry
from phonefarm.domain.entity_vault import CredentialPromptRequest
from phonefarm.domain.scenario import ElementSelector, ScenarioStep
from phonefarm.engine.incidents import DomainHijackVerdict

RunStatus = Literal[
    "running",
    "paused",
    "paused_operator",
    "completed",
    "failed",
    "stopped",
]

ExecutionStrategyName = Literal[
    "standard",
    "recon_first_run",
    "fast_mapped_run",
    "full_rerun_ai_and_operator",
]

ControlTierKind = Literal["tier1_algorithm", "tier2_ai", "tier3_operator"]
PauseReasonKind = Literal[
    "manual_pause",
    "operator_step",
    "security_gate",
    "missing_credentials",
    "incident_escalation",
]

TransitionKind = Literal[
    "linear",
    "explicit",
    "branch_match",
    "branch_default",
    "ai_branch",
    "ai_fallback",
    "ai_healing_jump",
    "operator_skip",
    "block_fault_isolated",
]

_VAR_REF_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_MAX_DOMAIN_GUARD_RETRIES = 2

_PLACEHOLDER_SECRETS: frozenset[str] = frozenset(
    {
        "",
        "введитепарольвдашборде",
        "changeme",
        "<password>",
    }
)


class StepVerificationError(RuntimeError):
    """Raised when `StepPostCheck` or Safety Interlock detects a step mismatch (`e_k != 0`)."""


class DomainHijackError(StepVerificationError):
    """Raised when `Domain Guard` detects an ad redirect or foreign domain in `id=url_bar`."""

    def __init__(self, verdict: DomainHijackVerdict, step_id: str) -> None:
        self.verdict = verdict
        self.step_id = step_id
        super().__init__(
            f"Domain Guard САР на шаге «{step_id}»: открыт «{verdict.actual_url}» "
            f"({verdict.reason_ru})"
        )


def _is_missing_credential_value(raw_val: str) -> bool:
    return raw_val.strip().lower() in _PLACEHOLDER_SECRETS


def _extract_step_suffix(step_id: str, block_id: str) -> str:
    if block_id and step_id.startswith(f"{block_id}__"):
        return step_id[len(block_id) + 2 :]
    if "__" in step_id:
        return step_id.split("__", 1)[1]
    return step_id


def _step_selector_signature(step: ScenarioStep) -> str:
    sel = getattr(step, "selector", None)
    if isinstance(sel, ElementSelector):
        return canonical_selector_key(sel.model_dump(exclude_none=True))
    return step.action


def resolve_safe_apk_path(apps_dir: Path, filename: str) -> Path:
    """Validate `.apk` basename and ensure it stays strictly inside `apps_dir`."""
    cleaned = filename.strip()
    if (
        not cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or Path(cleaned).name != cleaned
        or not cleaned.lower().endswith(".apk")
    ):
        raise ValueError(f"Недопустимое имя APK-файла: «{filename}»")
    base_resolved = apps_dir.resolve()
    target = (base_resolved / cleaned).resolve()
    if target.parent != base_resolved:
        raise ValueError(f"Выход за пределы каталога приложений запрещен: «{filename}»")
    return target


async def install_apk_on_registered_device(
    *,
    registry: DeviceRegistry,
    driver: DeviceDriver,
    apk_path: Path,
    grant_permissions: bool = True,
) -> str:
    """Install a local `.apk` onto `driver` via DAL ApkInstallerProvider or AdbDeviceDriver."""
    if not apk_path.is_file():
        raise FileNotFoundError(
            f"APK-файл «{apk_path.name}» не найден в каталоге ./apps/ "
            "(загрузите его через Веб-дашборд или положите в папку ./apps/)"
        )
    if isinstance(driver, AdbDeviceDriver):
        return await driver.install_apk(apk_path, grant_permissions=grant_permissions)

    for kind in ("physical", "virtual"):
        prov = registry.get_provider(kind)
        if isinstance(prov, ApkInstallerProvider):
            managed = prov.list_managed_device_ids()
            if not managed or driver.device_id in managed or driver.driver_kind == kind:
                return await prov.install_apk(
                    driver.device_id,
                    apk_path,
                    grant_permissions=grant_permissions,
                )
    raise RuntimeError(
        f"Драйвер устройства «{driver.device_id}» ({driver.driver_kind}) "
        "не поддерживает прямую установку APK"
    )


class RunLogEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp_ms: int
    level: Literal["info", "success", "warning", "error"]
    step_id: str | None = None
    message: str


class StepTransitionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp_ms: int
    from_step_id: str
    to_step_id: str
    transition_kind: TransitionKind
    label: str = ""


class AiDecisionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp_ms: int
    step_id: str
    decision_kind: Literal[
        "ai_branch",
        "ai_healing",
        "ai_override",
        "ai_security_hint",
        "ai_verification",
    ]
    used_ai: bool
    ai_model: str
    chosen_branch: str | None = None
    target_step_id: str | None = None
    action: str | None = None
    reason: str
    latency_ms: int | None = None
    fallback_used: bool = False


class ConfigOverrideRecord(BaseModel):
    """Negative-feedback runtime JSON step patch with `previous_config` history."""

    model_config = ConfigDict(extra="forbid")

    override_id: str
    timestamp_ms: int
    step_id: str
    block_id: str = ""
    service_domain: str = ""
    step_suffix: str = ""
    previous_config: dict[str, Any]
    new_config: dict[str, Any]
    reason: str = ""
    status: Literal["active", "persisted", "rolled_back"] = "active"


class BlockVerificationItem(BaseModel):
    """Per-block correctness verdict inside `RunVerificationReport`."""

    model_config = ConfigDict(extra="forbid")

    block_id: str
    block_title: str = ""
    service_domain: str = ""
    status: Literal["verified", "warning", "failed"]
    isolated: bool = False
    used_ai_check: bool = False
    summary_ru: str = ""


class RunVerificationReport(BaseModel):
    """3-level closed-loop correctness report (Steps -> Blocks -> Overall Scenario)."""

    model_config = ConfigDict(extra="forbid")

    overall_status: Literal["verified", "partial", "failed"]
    summary_ru: str
    verified_steps_count: int = 0
    overridden_steps_count: int = 0
    blocks: list[BlockVerificationItem] = Field(default_factory=list)


def new_uuid_str() -> str:
    return str(uuid.uuid4())


class RunState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    device_id: str
    scenario_id: str
    scenario_name: str
    status: RunStatus
    execution_strategy: ExecutionStrategyName = "standard"
    recorded_snapshots_count: int = 0
    map_drift_recoveries: int = 0
    drift_full_rerun_count: int = 0
    active_tier: ControlTierKind = "tier1_algorithm"
    pause_reason: PauseReasonKind | None = None
    security_hint_ru: str | None = None
    credential_request: CredentialPromptRequest | None = None
    current_step_index: int = 0
    total_steps: int
    current_step_id: str | None = None
    started_at_ms: int
    finished_at_ms: int | None = None
    error_message: str | None = None
    pause_on_error: bool = False
    operator_message: str | None = None
    operator_question_ru: str | None = None
    ai_visual_diagnosis_ru: str | None = None
    ai_attempted_actions: list[str] = Field(default_factory=list)
    last_operator_guidance_verified: bool | None = None
    active_incident_id: str | None = None
    variables: dict[str, str] = Field(default_factory=dict)
    logs: list[RunLogEntry] = Field(default_factory=list)
    transitions: list[StepTransitionRecord] = Field(default_factory=list)
    ai_decisions: list[AiDecisionRecord] = Field(default_factory=list)
    config_overrides: list[ConfigOverrideRecord] = Field(default_factory=list)
    dynamic_rebuilds: list[dict[str, Any]] = Field(default_factory=list)
    verification_report: RunVerificationReport | None = None
    _credential_variable_names: set[str] = PrivateAttr(default_factory=set)

    @field_serializer("variables")
    def _serialize_variables(self, variables: dict[str, str]) -> dict[str, str]:
        return {
            key: value
            for key, value in variables.items()
            if key not in self._credential_variable_names
        }
