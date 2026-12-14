from __future__ import annotations

from src.policy.structured_contract import (
    PlanStepContract,
    enforce_plan_step,
    validate_plan_step_schema,
)


def test_locks_and_omissions_override_caller_output():
    step = PlanStepContract.from_dict({
        "step_id": "step_2",
        "goal": "calculate for five years",
        "tool": "future_value",
        "locked_args": {"years": 5},
        "omitted_args": ["verbose"],
    })
    schema = {
        "type": "dict",
        "properties": {
            "years": {"type": "integer"},
            "verbose": {"type": "boolean"},
        },
        "required": ["years"],
    }
    result = enforce_plan_step(step, {"years": 10, "verbose": True}, schema)
    assert result.accepted
    assert result.arguments == {"years": 5}
    assert {edit["action"] for edit in result.edits} == {"omit", "enforce_lock"}


def test_reference_prefers_state_and_records_provenance():
    step = PlanStepContract.from_dict({
        "step_id": "step_2",
        "goal": "use prior recipe",
        "tool": "recipe_time",
        "argument_refs": {
            "recipe": {"step_id": "step_1", "path": "output.name", "fallback": "spaghetti"}
        },
    })
    schema = {
        "type": "dict",
        "properties": {"recipe": {"type": "string"}},
        "required": ["recipe"],
    }
    state = {"step_1": {"output": {"name": "recipe-42"}}}
    result = enforce_plan_step(step, {"recipe": "invented name"}, schema, state)
    assert result.accepted
    assert result.arguments == {"recipe": "recipe-42"}
    assert result.reference_sources == {"recipe": "state"}


def test_reference_fallback_is_explicit():
    step = PlanStepContract.from_dict({
        "step_id": "step_2",
        "goal": "use query anchor when BFCL has no output",
        "tool": "recipe_time",
        "argument_refs": {
            "recipe": {"step_id": "step_1", "path": "output.name", "fallback": "spaghetti"}
        },
    })
    schema = {
        "type": "dict",
        "properties": {"recipe": {"type": "string"}},
        "required": ["recipe"],
    }
    result = enforce_plan_step(step, {}, schema, {"step_1": {"output": None}})
    assert result.accepted
    assert result.arguments == {"recipe": "spaghetti"}
    assert result.reference_sources == {"recipe": "fallback"}


def test_missing_reference_fallback_remains_missing():
    step = PlanStepContract.from_dict({
        "step_id": "step_2",
        "goal": "require prior object",
        "tool": "recipe_time",
        "argument_refs": {"recipe": {"step_id": "step_1", "path": "output.name"}},
    })
    assert not step.argument_refs["recipe"].has_fallback


def test_schema_violations_are_rejected_without_confusing_provenance_with_value():
    step = PlanStepContract.from_dict({
        "step_id": "step_1",
        "goal": "preserve city",
        "tool": "events",
        "source_spans": {"city": "San Diego, CA"},
    })
    schema = {
        "type": "dict",
        "properties": {
            "city": {"type": "string"},
            "count": {"type": "integer"},
        },
        "required": ["city", "count"],
        "additionalProperties": False,
    }
    result = enforce_plan_step(
        step,
        {"city": "San Diego", "count": "2", "extra": True},
        schema,
    )
    assert not result.accepted
    issues = {item["issue"] for item in result.errors}
    assert issues == {"undeclared_property", "type_mismatch"}


def test_invalid_contract_rejects_lock_omit_overlap():
    try:
        PlanStepContract.from_dict({
            "step_id": "step_1",
            "goal": "invalid",
            "tool": "tool",
            "locked_args": {"x": 1},
            "omitted_args": ["x"],
        })
    except ValueError as exc:
        assert "overlap" in str(exc)
    else:
        raise AssertionError("expected overlap validation error")


def test_invalid_contract_rejects_lock_reference_overlap():
    try:
        PlanStepContract.from_dict({
            "step_id": "step_2",
            "goal": "use prior result",
            "tool": "tool",
            "locked_args": {"item": "placeholder"},
            "argument_refs": {
                "item": {"step_id": "step_1", "path": "output.item"},
            },
        })
    except ValueError as exc:
        assert "locked_args and argument_refs overlap" in str(exc)
    else:
        raise AssertionError("expected source conflict validation error")


def test_missing_simulated_output_keeps_missing_sentinel():
    without_output = PlanStepContract.from_dict({
        "step_id": "step_1",
        "goal": "no simulated result",
        "tool": "tool",
    })
    with_output = PlanStepContract.from_dict({
        "step_id": "step_1",
        "goal": "simulated result",
        "tool": "tool",
        "simulated_output": {"id": "object-1"},
    })
    assert not without_output.has_simulated_output
    assert with_output.has_simulated_output
    assert with_output.simulated_output == {"id": "object-1"}


def test_plan_step_schema_validation_rejects_unknown_and_bad_locked_fields():
    step = PlanStepContract.from_dict({
        "step_id": "step_1",
        "goal": "set level",
        "tool": "set_level",
        "locked_args": {"level": "five", "invented": 1},
    })
    errors = validate_plan_step_schema(step, {
        "properties": {"level": {"type": "integer"}},
        "required": ["level"],
    })
    assert {item["issue"] for item in errors} == {
        "unknown_contract_field",
        "locked_type_mismatch",
    }

