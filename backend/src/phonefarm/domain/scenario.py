"""Scenario DSL v1 / v1.1 parser, variable templating, OCR/any_of selectors, and Russian diagnostics."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from phonefarm.domain.pfdp import SystemKeyName, UiNode

_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


class ScenarioValidationError(ValueError):
    """Raised when a YAML/JSON scenario fails syntax, schema, or variable validation."""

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
    """Declarative UI node & OCR selector supporting native Android attributes, OCR, and `any_of`."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    text_contains: str | None = None
    resource_id: str | None = None
    class_name: str | None = None
    content_desc: str | None = None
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
                self.ocr_text,
                self.ocr_contains,
            )
        )
        has_any_of = bool(self.any_of and len(self.any_of) > 0)
        if not has_direct and not has_any_of:
            raise ValueError("Селектор элемента должен содержать хотя бы одно условие поиска")
        return self

    def render(self, variables: dict[str, str]) -> ElementSelector:
        return ElementSelector(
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
                render_template(self.class_name, variables)
                if self.class_name is not None
                else None
            ),
            content_desc=(
                render_template(self.content_desc, variables)
                if self.content_desc is not None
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
            )
        )

    def uses_ocr(self) -> bool:
        if self.ocr_text is not None or self.ocr_contains is not None:
            return True
        if self.any_of:
            return any(child.uses_ocr() for child in self.any_of)
        return False

    def matches(self, node: UiNode) -> bool:
        if self.any_of:
            if any(child.matches(node) for child in self.any_of):
                return True
            if not self._has_native_conditions():
                return False

        if not self._has_native_conditions():
            return False

        if self.text is not None and node.text != self.text:
            return False
        if self.text_contains is not None and self.text_contains.lower() not in node.text.lower():
            return False
        if self.resource_id is not None:
            if not (
                node.resource_id == self.resource_id
                or node.resource_id.endswith(f":id/{self.resource_id}")
            ):
                return False
        if self.class_name is not None and node.class_name != self.class_name:
            return False
        if (
            self.content_desc is not None
            and self.content_desc.lower() not in node.content_desc.lower()
        ):
            return False
        return True

    def matches_ocr_text(self, recognized_text: str) -> bool:
        if self.any_of and any(child.matches_ocr_text(recognized_text) for child in self.any_of):
            return True
        if self.ocr_text is None and self.ocr_contains is None:
            return False
        if self.ocr_text is not None and recognized_text.strip() != self.ocr_text.strip():
            return False
        if (
            self.ocr_contains is not None
            and self.ocr_contains.lower() not in recognized_text.lower()
        ):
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
        if self.ocr_text is not None:
            parts.append(f'ocr="{self.ocr_text}"')
        if self.ocr_contains is not None:
            parts.append(f'ocr_содержит="{self.ocr_contains}"')
        if self.any_of:
            nested = " ИЛИ ".join(f"({c.describe_ru()})" for c in self.any_of)
            parts.append(f"любой_из=[{nested}]")
        return ", ".join(parts)


ElementSelector.model_rebuild()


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


class LaunchAppStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    action: Literal["launch_app"]
    package: str = Field(min_length=1)
    screen_hint: str = ""


class WaitForElementStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    action: Literal["wait_for_element"]
    selector: ElementSelector
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False


class HumanTapStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    action: Literal["human_tap"]
    selector: ElementSelector
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False


class HumanTypeStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    action: Literal["human_type"]
    selector: ElementSelector
    text: str = Field(min_length=1)
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False


class HumanSwipeStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    action: Literal["human_swipe"]
    direction: Literal["up", "down", "left", "right"]
    distance_ratio: float = Field(default=0.55, gt=0.1, le=0.9)


class PressKeyStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    action: Literal["press_key"]
    key: SystemKeyName


class AssertElementStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    action: Literal["assert_element"]
    selector: ElementSelector
    timeout_ms: int = Field(default=8000, gt=0, le=120000)
    optional: bool = False


class PauseForOperatorStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    action: Literal["pause_for_operator"]
    message: str = "Требуется действие оператора (нажмите «Продолжить» после завершения)"


ScenarioStep = Annotated[
    LaunchAppStep
    | WaitForElementStep
    | HumanTapStep
    | HumanTypeStep
    | HumanSwipeStep
    | PressKeyStep
    | AssertElementStep
    | PauseForOperatorStep,
    Field(discriminator="action"),
]


class ScenarioDefinition(BaseModel):
    """Root Scenario DSL v1 / v1.1 model."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0", "1.1"] = "1.0"
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    variables: dict[str, str] = Field(default_factory=dict)
    human_profile: HumanProfile = Field(default_factory=HumanProfile)
    steps: list[ScenarioStep] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_unique_ids_and_variables(self) -> ScenarioDefinition:
        seen_ids: set[str] = set()
        duplicates: list[str] = []
        for step in self.steps:
            if step.id in seen_ids:
                duplicates.append(step.id)
            seen_ids.add(step.id)
        if duplicates:
            dup_list = ", ".join(duplicates)
            raise ValueError(f"Обнаружены повторяющиеся идентификаторы шагов (id): {dup_list}")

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
        if isinstance(step, LaunchAppStep):
            referenced.update(_TEMPLATE_VAR_RE.findall(step.package))
            referenced.update(_TEMPLATE_VAR_RE.findall(step.screen_hint))
        elif isinstance(step, (WaitForElementStep, HumanTapStep, AssertElementStep)):
            referenced.update(_collect_vars_from_selector(step.selector))
        elif isinstance(step, HumanTypeStep):
            referenced.update(_collect_vars_from_selector(step.selector))
            referenced.update(_TEMPLATE_VAR_RE.findall(step.text))
        elif isinstance(step, PauseForOperatorStep):
            referenced.update(_TEMPLATE_VAR_RE.findall(step.message))
    return referenced


def parse_scenario_text(raw_text: str) -> ScenarioDefinition:
    """Parse YAML or JSON scenario text and return validated ScenarioDefinition."""

    if not raw_text or not raw_text.strip():
        raise ScenarioValidationError("Ошибка формата сценария: передан пустой файл сценария.")

    try:
        loaded: Any = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise ScenarioValidationError(
            f"Ошибка синтаксиса YAML/JSON в сценарии: {exc}"
        ) from exc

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
