"""Unit tests for Scenario DSL v1 parsing, validation (in Russian), and templating."""

from __future__ import annotations

from pathlib import Path

import pytest

from phonefarm.domain.pfdp import UiBounds, UiNode
from phonefarm.domain.scenario import (
    ElementSelector,
    ScenarioValidationError,
    extract_referenced_variables,
    parse_scenario_text,
    render_template,
)


def test_parse_reference_google_registration_yaml() -> None:
    yaml_path = Path(__file__).resolve().parent / "fixtures" / "legacy_scenarios" / "google_account_registration.yaml"
    raw_yaml = yaml_path.read_text(encoding="utf-8")

    scenario = parse_scenario_text(raw_yaml)
    assert scenario.id == "google_account_registration"
    assert scenario.schema_version == "1.0"
    assert len(scenario.steps) == 21
    assert scenario.variables["first_name"] == "Alexey"

    referenced = extract_referenced_variables(scenario)
    assert {"first_name", "last_name", "birth_day", "birth_month", "birth_year", "gender", "desired_username", "password"} <= referenced


def test_template_rendering_and_missing_variable_error_in_russian() -> None:
    rendered = render_template("Hello, {{first_name}} {{last_name}}!", {"first_name": "Ivan", "last_name": "Petrov"})
    assert rendered == "Hello, Ivan Petrov!"

    with pytest.raises(ScenarioValidationError) as exc_info:
        render_template("Login: {{unknown_var}}", {"first_name": "Ivan"})
    assert "unknown_var" in str(exc_info.value)
    assert "переменн" in str(exc_info.value).lower()


def test_element_selector_matching_with_android_resource_id_prefix() -> None:
    node = UiNode(
        node_id="n_1",
        class_name="android.widget.EditText",
        resource_id="com.google.android.gms:id/firstName",
        text="",
        content_desc="Имя",
        editable=True,
        clickable=True,
        bounds=UiBounds(left=50, top=400, right=1030, bottom=540),
    )

    short_sel = ElementSelector(resource_id="firstName")
    full_sel = ElementSelector(resource_id="com.google.android.gms:id/firstName")
    wrong_sel = ElementSelector(resource_id="lastName")

    assert short_sel.matches(node)
    assert full_sel.matches(node)
    assert not wrong_sel.matches(node)

    templated_sel = ElementSelector(text="{{birth_month}}").render({"birth_month": "Май"})
    month_node = node.model_copy(update={"text": "Май"})
    assert templated_sel.matches(month_node)


def test_invalid_yaml_and_duplicate_step_ids_produce_russian_errors() -> None:
    with pytest.raises(ScenarioValidationError) as bad_syntax:
        parse_scenario_text("steps: [unclosed_bracket")
    assert "синтаксис" in str(bad_syntax.value).lower() or "формат" in str(bad_syntax.value).lower()

    duplicate_steps_yaml = """
schema_version: "1.0"
id: "dup_test"
name: "Тест дубликатов"
steps:
  - id: "step_1"
    action: "human_swipe"
    direction: "up"
  - id: "step_1"
    action: "human_swipe"
    direction: "down"
"""
    with pytest.raises(ScenarioValidationError) as dup_err:
        parse_scenario_text(duplicate_steps_yaml)
    assert "step_1" in str(dup_err.value)

    missing_var_yaml = """
schema_version: "1.0"
id: "missing_var_test"
name: "Тест неизвестной переменной"
variables:
  known: "ok"
steps:
  - id: "type_1"
    action: "human_type"
    selector:
      resource_id: "field"
    text: "{{not_declared}}"
"""
    with pytest.raises(ScenarioValidationError) as var_err:
        parse_scenario_text(missing_var_yaml)
    assert "not_declared" in str(var_err.value)
