"""Scenario DSL v1.0-v1.5 parser, templating, UI/OCR selectors, Graph FSM,
StepPostCheck, Credential Binding & Closed-Loop Verification Contracts.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from phonefarm.domain.pfdp import SystemKeyName, UiNode

COMPLETE_STEP_ID = "__complete__"
BlockFaultPolicy = Literal["stop_on_error", "isolate_and_continue"]
VerificationKind = Literal["deterministic", "ai_semantic", "deterministic_and_ai"]

_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_BROWSER_OMNIBOX_IDS: tuple[str, ...] = ("url_bar", "search_box_text")


def _is_browser_chrome_omnibox(node: UiNode) -> bool:
    """Return True if `node` is the top browser address bar (`com.android.chrome:id/url_bar`)."""
    rid = node.resource_id.strip().lower()
    if not rid:
        return False
    return any(rid == key or rid.endswith(f":id/{key}") for key in _BROWSER_OMNIBOX_IDS)


class ScenarioValidationError(ValueError):
    """Raised when a YAML/JSON scenario fails syntax, schema, graph, or variable validation."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        super().__init__(message)
        self.errors: list[str] = errors if errors is not None else [message]


def render_template(template: str, variables: dict[str, str]) -> str:
    """Substitute {{var_name}} placeholders using scenario/runtime variables."""

    missing: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        var_name = match.group(1)
        if var_name not in variables:
            missing.append(var_name)
            return match.group(0)
        return str(variables[var_name])

    result = _TEMPLATE_VAR_RE.sub(_replace, template)
    if missing:
        unique_missing = ", ".join(sorted(set(missing)))
        raise ScenarioValidationError(
            f"Ошибка шаблона сценария: не объявлены переменные: {unique_missing}"
        )
    return result


class ElementSelector(BaseModel):
    """Declarative UI node & OCR selector supporting Android attributes, OCR, and `any_of`."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    text_contains: str | None = None
    resource_id: str | None = None
    class_name: str | None = None
    content_desc: str | None = None
    package_name: str | None = None
    ocr_text: str | None = None
    ocr_contains: str | None = None
    any_of: list[ElementSelector] | None = None

    @model_validator(mode="after")
    def _ensure_non_empty(self) -> ElementSelector:
        has_direct = any(
            v is not None and v != ""
            for v in (
                self.text,
                self.text_contains,
                self.resource_id,
                self.class_name,
                self.content_desc,
                self.package_name,
                self.ocr_text,
                self.ocr_contains,
            )
        )
        has_any_of = bool(self.any_of and len(self.any_of) > 0)
        if not has_direct and not has_any_of:
            raise ValueError("Селектор элемента должен содержать хотя бы одно условие поиска")
        return self

    def render(self, variables: dict[str, str]) -> ElementSelector:
        return ElementSelector.model_construct(
            text=render_template(self.text, variables) if self.text is not None else None,
            text_contains=(
                render_template(self.text_contains, variables)
                if self.text_contains is not None
                else None
            ),
            resource_id=(
                render_template(self.resource_id, variables)
                if self.resource_id is not None
                else None
            ),
            class_name=(
                render_template(self.class_name, variables) if self.class_name is not None else None
            ),
            content_desc=(
                render_template(self.content_desc, variables)
                if self.content_desc is not None
                else None
            ),
            package_name=(
                render_template(self.package_name, variables)
                if self.package_name is not None
                else None
            ),
            ocr_text=(
                render_template(self.ocr_text, variables) if self.ocr_text is not None else None
            ),
            ocr_contains=(
                render_template(self.ocr_contains, variables)
                if self.ocr_contains is not None
                else None
            ),
            any_of=[child.render(variables) for child in self.any_of] if self.any_of else None,
        )

    def _has_native_conditions(self) -> bool:
        return any(
            v is not None
            for v in (
                self.text,
                self.text_contains,
                self.resource_id,
                self.class_name,
                self.content_desc,
                self.package_name,
            )
        )

    def _has_node_level_conditions(self) -> bool:
        return any(
            v is not None
            for v in (
                self.text,
                self.text_contains,
                self.resource_id,
                self.class_name,
                self.content_desc,
            )
        )

    def uses_ocr(self) -> bool:
        if self.ocr_text is not None or self.ocr_contains is not None:
            return True
        if self.any_of:
            return any(child.uses_ocr() for child in self.any_of)
        return False

    def matches_package_only(self, screen_package: str) -> bool:
        if self.any_of and any(child.matches_package_only(screen_package) for child in self.any_of):
            return True
        if (
            self.package_name is not None
            and not self._has_node_level_conditions()
            and not self.uses_ocr()
        ):
            target_pkg = self.package_name.strip().lower()
            if not target_pkg:
                return False
            return screen_package.strip().lower() == target_pkg
        return False

    def matches(self, node: UiNode, *, screen_package: str = "") -> bool:
        has_direct = self._has_native_conditions()
        has_any = bool(self.any_of)
        if not has_direct and not has_any:
            return False

        if has_direct:
            # Never match Chrome's system address bar (`url_bar`) via generic `EditText` selectors
            if _is_browser_chrome_omnibox(node):
                req_rid = (self.resource_id or "").strip().lower()
                if not any(key in req_rid for key in _BROWSER_OMNIBOX_IDS):
                    return False

            if self.package_name is not None:
                target_pkg = self.package_name.strip().lower()
                if not target_pkg or screen_package.strip().lower() != target_pkg:
                    return False
            if self.text is not None:
                if self.text == "" and not any(
                    v is not None and v != ""
                    for v in (
                        self.resource_id,
                        self.class_name,
                        self.content_desc,
                        self.package_name,
                    )
                ):
                    return False
                if node.text != self.text:
                    return False
            if self.text_contains is not None:
                if not self.text_contains:
                    return False
                needle = self.text_contains.lower()
                in_text = needle in node.text.lower()
                in_fallback_desc = not node.text and needle in node.content_desc.lower()
                if not (in_text or in_fallback_desc):
                    return False
            if self.resource_id is not None:
                if not self.resource_id or not (
                    node.resource_id == self.resource_id
                    or node.resource_id.endswith(f":id/{self.resource_id}")
                ):
                    return False
            if self.class_name is not None:
                if not self.class_name or node.class_name != self.class_name:
                    return False
            if self.content_desc is not None:
                if (
                    not self.content_desc
                    or self.content_desc.lower() not in node.content_desc.lower()
                ):
                    return False

        if has_any and self.any_of is not None:
            if not any(child.matches(node, screen_package=screen_package) for child in self.any_of):
                return False

        return True

    def matches_ocr_text(self, recognized_text: str) -> bool:
        if self.any_of and any(child.matches_ocr_text(recognized_text) for child in self.any_of):
            return True
        if self.ocr_text is None and self.ocr_contains is None:
            return False
        if self.ocr_text is not None:
            if not self.ocr_text.strip() or recognized_text.strip() != self.ocr_text.strip():
                return False
        if self.ocr_contains is not None:
            if not self.ocr_contains or self.ocr_contains.lower() not in recognized_text.lower():
                return False
        return True

    def describe_ru(self) -> str:
        parts: list[str] = []
        if self.text is not None:
            parts.append(f'текст="{self.text}"')
        if self.text_contains is not None:
            parts.append(f'содержит="{self.text_contains}"')
        if self.resource_id is not None:
            parts.append(f'id="{self.resource_id}"')
        if self.class_name is not None:
            parts.append(f'класс="{self.class_name}"')
        if self.content_desc is not None:
            parts.append(f'описание="{self.content_desc}"')
        if self.package_name is not None:
            parts.append(f'пакет="{self.package_name}"')
        if self.ocr_text is not None:
            parts.append(f'ocr="{self.ocr_text}"')
        if self.ocr_contains is not None:
            parts.append(f'ocr_содержит="{self.ocr_contains}"')
        if self.any_of:
            nested = " ИЛИ ".join(f"({c.describe_ru()})" for c in self.any_of)
            parts.append(f"любой_из=[{nested}]")
        return ", ".join(parts)


ElementSelector.model_rebuild()


class StepPostCheck(BaseModel):
    """Closed-Loop Step Correctness Sensor (`y_k` measurement against setpoint `r_k`)."""

    model_config = ConfigDict(extra="forbid")

    require_editable: bool = False
    verify_text_applied: bool = False
    settle_ms: int = Field(default=280, ge=0, le=10000)
    retry_tap_on_mismatch: bool = False
    expect_disappear: bool = False
    expect_any_selector: ElementSelector | None = None


class StepCredentialBinding(BaseModel):
    """Binds a step/block to `EntityVaultDB` credentials for `(device_id, service_domain)`."""

    model_config = ConfigDict(extra="forbid")

    service_domain: str = Field(min_length=1)
    login_url: str = ""
    login_var: str = ""
    password_var: str = ""
    require_login: bool = True
    require_password: bool = True


class BlockVerificationSpec(BaseModel):
    """Block-level correctness contract (`deterministic`, `ai_semantic`, or both)."""

    model_config = ConfigDict(extra="forbid")

    kind: VerificationKind = "deterministic"
    goal_ru: str = ""
    must_see_selector: ElementSelector | None = None


class ScenarioCorrectnessContract(BaseModel):
    """Scenario-level overall goal & verification policy (`Scenario DSL v1.5`)."""

    model_config = ConfigDict(extra="forbid")

    goal_ru: str = ""
    ai_final_audit: bool = False
    allow_partial_in_isolated_chains: bool = True


class HumanProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reading_pause_ms: tuple[int, int] = (450, 1100)
    typing_wpm_range: tuple[int, int] = (38, 58)
    tap_gaussian_sigma: float = Field(default=0.18, gt=0.01, le=0.45)
    swipe_curvature: tuple[float, float] = (0.06, 0.16)

    @model_validator(mode="after")
    def _validate_ranges(self) -> HumanProfile:
        if self.reading_pause_ms[0] < 0 or self.reading_pause_ms[1] < self.reading_pause_ms[0]:
            raise ValueError("Некорректный диапазон reading_pause_ms")
        if self.typing_wpm_range[0] <= 0 or self.typing_wpm_range[1] < self.typing_wpm_range[0]:
            raise ValueError("Некорректный диапазон typing_wpm_range")
        if self.swipe_curvature[0] < 0 or self.swipe_curvature[1] < self.swipe_curvature[0]:
            raise ValueError("Некорректный диапазон swipe_curvature")
        return self


class StepVisualMeta(BaseModel):
    """Scratch-block, Flow-Canvas & Closed-Loop Control metadata (`Scenario DSL v1.4-v1.5`)."""

    model_config = ConfigDict(extra="forbid")

    title: str = ""
    block_id: str = ""
    block_title: str = ""
    service_id: str = ""
    service_domain: str = ""
    fault_policy: BlockFaultPolicy = "stop_on_error"
    credential_binding: StepCredentialBinding | None = None
    block_verification: BlockVerificationSpec | None = None


class EnsureAppStep(StepVisualMeta):
    """Ensure Android package is installed, auto-installing from `./apps/<apk_file>` if missing."""

    id: str = Field(min_length=1)
    action: Literal["ensure_app"]
    package: str = Field(min_length=1)
    apk_file: str = ""
    grant_permissions: bool = True
    reinstall: bool = False
    next_step_id: str | None = None
    branch_only: bool = False


class StopAppStep(StepVisualMeta):
    """Force-stop an Android package (and optionally clear its state) for clean scenario runs."""

    id: str = Field(min_length=1)
    action: Literal["stop_app"]
    package: str = Field(min_length=1)
    clear_data: bool = False
    next_step_id: str | None = None
    branch_only: bool = False


class LaunchAppStep(StepVisualMeta):
    id: str = Field(min_length=1)
    action: Literal["launch_app"]
    package: str = Field(min_length=1)
    screen_hint: str = ""
    next_step_id: str | None = None
    branch_only: bool = False


class WaitForElementStep(StepVisualMeta):
    id: str = Field(min_length=1)
    action: Literal["wait_for_element"]
    selector: ElementSelector
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False
    next_step_id: str | None = None
    branch_only: bool = False


class ScrollToElementStep(StepVisualMeta):
    """Repeatedly perform Bezier finger swipes until target selector becomes visible."""

    id: str = Field(min_length=1)
    action: Literal["scroll_to_element"]
    selector: ElementSelector
    direction: Literal["up", "down", "left", "right"] = "up"
    max_swipes: int = Field(default=8, ge=1, le=30)
    distance_ratio: float = Field(default=0.45, gt=0.1, le=0.9)
    settle_ms: int = Field(default=550, ge=50, le=10000)
    tap_when_found: bool = False
    optional: bool = False
    post_check: StepPostCheck | None = None
    next_step_id: str | None = None
    branch_only: bool = False


class HumanTapStep(StepVisualMeta):
    id: str = Field(min_length=1)
    action: Literal["human_tap"]
    selector: ElementSelector
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False
    post_check: StepPostCheck | None = None
    next_step_id: str | None = None
    branch_only: bool = False


class HumanLongPressStep(StepVisualMeta):
    """Biometric sustained finger press on target element (`gesture_kind="long_press"`)."""

    id: str = Field(min_length=1)
    action: Literal["human_long_press"]
    selector: ElementSelector
    duration_ms: int = Field(default=750, ge=350, le=5000)
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False
    next_step_id: str | None = None
    branch_only: bool = False


class HumanTypeStep(StepVisualMeta):
    id: str = Field(min_length=1)
    action: Literal["human_type"]
    selector: ElementSelector
    text: str = Field(min_length=1)
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False
    post_check: StepPostCheck | None = None
    next_step_id: str | None = None
    branch_only: bool = False


class HumanSwipeStep(StepVisualMeta):
    id: str = Field(min_length=1)
    action: Literal["human_swipe"]
    direction: Literal["up", "down", "left", "right"]
    distance_ratio: float = Field(default=0.55, gt=0.1, le=0.9)
    next_step_id: str | None = None
    branch_only: bool = False


class PressKeyStep(StepVisualMeta):
    id: str = Field(min_length=1)
    action: Literal["press_key"]
    key: SystemKeyName
    next_step_id: str | None = None
    branch_only: bool = False


class AssertElementStep(StepVisualMeta):
    id: str = Field(min_length=1)
    action: Literal["assert_element"]
    selector: ElementSelector
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False
    next_step_id: str | None = None
    branch_only: bool = False


class PauseForOperatorStep(StepVisualMeta):
    id: str = Field(min_length=1)
    action: Literal["pause_for_operator"]
    message: str = "Требуется действие оператора (нажмите «Продолжить» после завершения)"
    next_step_id: str | None = None
    branch_only: bool = False


class BranchConditionCase(BaseModel):
    """Single deterministic selector condition -> target step jump inside `branch_on_element`."""

    model_config = ConfigDict(extra="forbid")

    selector: ElementSelector
    goto: str = Field(min_length=1)
    label: str = ""


class BranchOnElementStep(StepVisualMeta):
    """Deterministic zero-token UI/OCR branching step (`Scenario DSL v1.2-v1.5`)."""

    id: str = Field(min_length=1)
    action: Literal["branch_on_element"]
    cases: list[BranchConditionCase] = Field(min_length=1)
    timeout_ms: int = Field(default=1200, gt=0, le=120000)
    default_goto: str | None = None
    default_label: str = ""
    branch_only: bool = False


class AiBranchStep(StepVisualMeta):
    """Bounded AI decision node selecting strictly from `branches` with sequential fallback."""

    id: str = Field(min_length=1)
    action: Literal["ai_branch"]
    goal: str = Field(min_length=1)
    branches: dict[str, str] = Field(min_length=1)
    branch_labels: dict[str, str] = Field(default_factory=dict)
    fallback_goto: str | None = None
    fallback_label: str = ""
    branch_only: bool = False


class LoopGateStep(StepVisualMeta):
    """Bounded Graph FSM loop counter step (`1..2000` iterations or `{{var}}` template)."""

    id: str = Field(min_length=1)
    action: Literal["loop_gate"]
    iterations: int | str = Field(default=1)
    loop_goto: str = Field(min_length=1)
    exit_goto: str | None = None
    watch_pause_ms: int = Field(default=0, ge=0, le=60000)
    branch_only: bool = False


ScenarioStep = Annotated[
    EnsureAppStep
    | StopAppStep
    | LaunchAppStep
    | WaitForElementStep
    | ScrollToElementStep
    | HumanTapStep
    | HumanLongPressStep
    | HumanTypeStep
    | HumanSwipeStep
    | PressKeyStep
    | AssertElementStep
    | PauseForOperatorStep
    | BranchOnElementStep
    | AiBranchStep
    | LoopGateStep,
    Field(discriminator="action"),
]


def _iter_step_jump_targets(step: ScenarioStep) -> list[str]:
    targets: list[str] = []
    if isinstance(step, BranchOnElementStep):
        for case in step.cases:
            targets.append(case.goto)
        if step.default_goto is not None:
            targets.append(step.default_goto)
    elif isinstance(step, AiBranchStep):
        for target_id in step.branches.values():
            targets.append(target_id)
        if step.fallback_goto is not None:
            targets.append(step.fallback_goto)
    elif isinstance(step, LoopGateStep):
        targets.append(step.loop_goto)
        if step.exit_goto is not None:
            targets.append(step.exit_goto)
    else:
        if step.next_step_id is not None:
            targets.append(step.next_step_id)
    return targets


class ScenarioDefinition(BaseModel):
    """Root Scenario DSL v1.0..v1.5 model supporting linear, Graph FSM, and JSON Action Presets."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0", "1.1", "1.2", "1.3", "1.4", "1.5"] = "1.0"
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    max_transitions: int | None = Field(default=None, gt=0, le=50000)
    variables: dict[str, str] = Field(default_factory=dict)
    human_profile: HumanProfile = Field(default_factory=HumanProfile)
    correctness: ScenarioCorrectnessContract | None = None
    blocks: list[dict[str, Any]] | None = None
    presets: list[dict[str, Any]] | None = None
    steps: list[ScenarioStep] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _compile_presets_when_steps_omitted(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        raw_presets = data.get("presets")
        if raw_presets is None:
            return data
        if not isinstance(raw_presets, list):
            raise ValueError("Поле «presets» должно быть массивом JSON-пресетов")

        from phonefarm.domain.action_presets import (
            AtomicActionPreset,
            compile_presets_to_steps,
        )

        validated_presets = [AtomicActionPreset.model_validate(it) for it in raw_presets]
        copied = dict(data)
        copied["presets"] = [p.model_dump(mode="json") for p in validated_presets]
        if not copied.get("steps") and validated_presets:
            compiled = compile_presets_to_steps(validated_presets)
            copied["steps"] = [
                st.model_dump(mode="json", exclude_none=True) for st in compiled
            ]
        return copied

    @model_validator(mode="after")
    def _validate_unique_ids_graph_and_variables(self) -> ScenarioDefinition:
        seen_ids: set[str] = set()
        duplicates: list[str] = []
        for step in self.steps:
            if step.id == COMPLETE_STEP_ID:
                raise ValueError(f"Идентификатор шага «{COMPLETE_STEP_ID}» зарезервирован системой")
            if step.id in seen_ids:
                duplicates.append(step.id)
            seen_ids.add(step.id)
        if duplicates:
            dup_list = ", ".join(duplicates)
            raise ValueError(f"Обнаружены повторяющиеся идентификаторы шагов (id): {dup_list}")

        for step in self.steps:
            for target in _iter_step_jump_targets(step):
                if target == step.id:
                    raise ValueError(
                        f"Обнаружен прямой самоцикл на шаге «{step.id}» "
                        "(переход сам на себя запрещен)"
                    )
                if target != COMPLETE_STEP_ID and target not in seen_ids:
                    raise ValueError(
                        f"Шаг «{step.id}» ссылается на несуществующий шаг перехода: «{target}»"
                    )

        referenced = extract_referenced_variables(self)
        undeclared = sorted(referenced - set(self.variables.keys()))
        if undeclared:
            missing_str = ", ".join(undeclared)
            raise ValueError(
                f"В шагах сценария используются необъявленные переменные: {missing_str}"
            )
        return self


def _collect_vars_from_selector(sel: ElementSelector) -> set[str]:
    found: set[str] = set()
    for val in (
        sel.text,
        sel.text_contains,
        sel.resource_id,
        sel.class_name,
        sel.content_desc,
        sel.package_name,
        sel.ocr_text,
        sel.ocr_contains,
    ):
        if val:
            found.update(_TEMPLATE_VAR_RE.findall(val))
    if sel.any_of:
        for child in sel.any_of:
            found.update(_collect_vars_from_selector(child))
    return found


def extract_referenced_variables(scenario: ScenarioDefinition) -> set[str]:
    """Return all {{variable}} names referenced across steps of a scenario."""

    referenced: set[str] = set()
    for step in scenario.steps:
        if step.block_verification and step.block_verification.goal_ru:
            referenced.update(_TEMPLATE_VAR_RE.findall(step.block_verification.goal_ru))
        if step.block_verification and step.block_verification.must_see_selector:
            referenced.update(
                _collect_vars_from_selector(step.block_verification.must_see_selector)
            )

        if isinstance(step, EnsureAppStep):
            referenced.update(_TEMPLATE_VAR_RE.findall(step.package))
            referenced.update(_TEMPLATE_VAR_RE.findall(step.apk_file))
        elif isinstance(step, StopAppStep):
            referenced.update(_TEMPLATE_VAR_RE.findall(step.package))
        elif isinstance(step, LaunchAppStep):
            referenced.update(_TEMPLATE_VAR_RE.findall(step.package))
            referenced.update(_TEMPLATE_VAR_RE.findall(step.screen_hint))
        elif isinstance(
            step,
            (
                WaitForElementStep,
                ScrollToElementStep,
                HumanTapStep,
                HumanLongPressStep,
                AssertElementStep,
            ),
        ):
            referenced.update(_collect_vars_from_selector(step.selector))
            if (
                isinstance(step, (ScrollToElementStep, HumanTapStep))
                and step.post_check is not None
                and step.post_check.expect_any_selector is not None
            ):
                referenced.update(_collect_vars_from_selector(step.post_check.expect_any_selector))
        elif isinstance(step, HumanTypeStep):
            referenced.update(_collect_vars_from_selector(step.selector))
            referenced.update(_TEMPLATE_VAR_RE.findall(step.text))
            if step.post_check is not None and step.post_check.expect_any_selector is not None:
                referenced.update(_collect_vars_from_selector(step.post_check.expect_any_selector))
        elif isinstance(step, PauseForOperatorStep):
            referenced.update(_TEMPLATE_VAR_RE.findall(step.message))
        elif isinstance(step, BranchOnElementStep):
            for case in step.cases:
                referenced.update(_collect_vars_from_selector(case.selector))
        elif isinstance(step, AiBranchStep):
            referenced.update(_TEMPLATE_VAR_RE.findall(step.goal))
        elif isinstance(step, LoopGateStep):
            if isinstance(step.iterations, str):
                referenced.update(_TEMPLATE_VAR_RE.findall(step.iterations))
    return referenced


def validate_scenario_step_dict(step_data: dict[str, Any]) -> ScenarioStep:
    """Validate an individual step dictionary (used by runtime JSON hot-override)."""
    wrapper = {
        "schema_version": "1.5",
        "id": "__single_step_validate__",
        "name": "Single Step Validate",
        "variables": {},
        "steps": [step_data],
    }
    # Ignore variable declaration check when validating a single step patch in isolation
    referenced: set[str] = set()
    raw_str = yaml.safe_dump(step_data, allow_unicode=True)
    for var_match in _TEMPLATE_VAR_RE.findall(raw_str):
        referenced.add(var_match)
    wrapper["variables"] = {k: "" for k in referenced}
    scen = ScenarioDefinition.model_validate(wrapper)
    return scen.steps[0]


def parse_scenario_text(raw_text: str) -> ScenarioDefinition:
    """Parse YAML or JSON scenario text and return validated ScenarioDefinition."""

    if not raw_text or not raw_text.strip():
        raise ScenarioValidationError("Ошибка формата сценария: передан пустой файл сценария.")

    try:
        loaded: Any = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ScenarioValidationError(f"Ошибка синтаксиса YAML/JSON в сценарии: {exc}") from exc

    if not isinstance(loaded, dict):
        raise ScenarioValidationError(
            "Ошибка формата сценария: корневой элемент должен быть объектом YAML/JSON."
        )

    try:
        return ScenarioDefinition.model_validate(loaded)
    except ValidationError as exc:
        ru_errors: list[str] = []
        for err in exc.errors():
            loc = " -> ".join(str(p) for p in err.get("loc", ()))
            msg = err.get("msg", "Некорректное значение")
            ru_errors.append(f"Поле [{loc}]: {msg}")
        summary = "Ошибка проверки схемы сценария:\n" + "\n".join(ru_errors)
        raise ScenarioValidationError(summary, errors=ru_errors) from exc
