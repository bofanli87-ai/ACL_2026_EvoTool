from __future__ import annotations

from scripts.run_bfcl_multilevel_interventions import _run_contract
from src.policy.structured_contract import PlanStepContract


def test_real_tool_result_flows_to_downstream_argument_reference():
    instance = {
        "id": "runtime_case",
        "query": "Find spaghetti and inspect it.",
        "available_tools": [
            {
                "name": "recipe_search",
                "description": "Search recipes",
                "parameter_schema": {
                    "properties": {"ingredient": {"type": "string"}},
                    "required": ["ingredient"],
                },
            },
            {
                "name": "recipe_details",
                "description": "Inspect a recipe",
                "parameter_schema": {
                    "properties": {"recipe": {"type": "string"}},
                    "required": ["recipe"],
                },
            },
        ],
    }
    steps = [
        PlanStepContract.from_dict({
            "step_id": "step_1",
            "goal": "find spaghetti",
            "tool": "recipe_search",
            "locked_args": {"ingredient": "spaghetti"},
        }),
        PlanStepContract.from_dict({
            "step_id": "step_2",
            "goal": "inspect the returned recipe",
            "tool": "recipe_details",
            "argument_refs": {
                "recipe": {"step_id": "step_1", "path": "output.name"},
            },
            "depends_on": ["step_1"],
        }),
    ]

    def execute(tool, arguments):
        if tool == "recipe_search":
            return {"name": "Spaghetti"}
        return {"inspected": arguments["recipe"]}

    predicted, traces, runtime = _run_contract(
        instance,
        steps,
        "contract_deterministic",
        tool_executor=execute,
    )
    assert predicted[1]["args"] == {"recipe": "Spaghetti"}
    assert predicted[1]["status"] == "success"
    assert traces[1]["reference_sources"] == {"recipe": "state"}
    step_1_result = runtime["state"]["executions"]["step_1"]["tool_result"]
    assert step_1_result["status"] == "success"
    assert step_1_result["source"] == "runtime"
