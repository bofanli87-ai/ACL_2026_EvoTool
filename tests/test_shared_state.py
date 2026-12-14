from __future__ import annotations

from src.policy.shared_state import SharedAgentState
from src.policy.structured_contract import PlanStepContract


def _step() -> PlanStepContract:
    return PlanStepContract.from_dict({
        "step_id": "step_1",
        "goal": "find a recipe",
        "tool": "recipe_search",
        "locked_args": {"ingredient": "spaghetti"},
    })


def test_shared_state_records_plan_call_result_and_provenance():
    state = SharedAgentState(task="Find spaghetti")
    state.register_plan_step(_step(), written_by="planner", source="generated_planner")
    state.record_tool_call(
        "step_1",
        tool="recipe_search",
        arguments={"ingredient": "spaghetti"},
    )
    state.record_tool_result(
        "step_1",
        status="success",
        output={"name": "Spaghetti"},
    )

    contract_view = state.contract_view()
    assert contract_view["step_1"]["output"]["name"] == "Spaghetti"
    snapshot = state.snapshot()
    assert snapshot["schema_version"] == "shared-agent-state-v1"
    assert snapshot["plan_steps"]["step_1"]["written_by"] == "planner"
    assert snapshot["executions"]["step_1"]["tool_call"]["written_by"] == "caller"
    assert snapshot["executions"]["step_1"]["tool_result"]["written_by"] == "tool_runtime"
    assert snapshot["version"] == 3


def test_shared_state_rejects_execution_for_unknown_step():
    state = SharedAgentState(task="Find spaghetti")
    try:
        state.record_tool_call("missing", tool="recipe_search", arguments={})
    except ValueError as exc:
        assert "unknown shared-state step" in str(exc)
    else:
        raise AssertionError("expected unknown step rejection")
