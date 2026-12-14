"""Versioned shared state for Planner, Caller, and tool execution.

The state is deliberately small: it records the task, typed PlanStep contracts,
tool calls, tool results, and errors.  Every write carries a module and source so
experiments can distinguish Planner bindings from Caller output and runtime data.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from src.policy.structured_contract import PlanStepContract


@dataclass
class SharedAgentState:
    task: str
    constraints: list[dict[str, Any]] = field(default_factory=list)
    plan_steps: dict[str, dict[str, Any]] = field(default_factory=dict)
    executions: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: list[dict[str, Any]] = field(default_factory=list)
    version: int = 0

    def _next_version(self) -> int:
        self.version += 1
        return self.version

    def register_plan_step(
        self,
        step: PlanStepContract,
        *,
        written_by: str,
        source: str,
    ) -> None:
        if step.step_id in self.plan_steps:
            raise ValueError(f"duplicate shared-state step: {step.step_id}")
        self.plan_steps[step.step_id] = {
            "contract": step.prompt_context(),
            "written_by": written_by,
            "source": source,
            "version": self._next_version(),
        }

    def record_tool_call(
        self,
        step_id: str,
        *,
        tool: str,
        arguments: dict[str, Any],
        written_by: str = "caller",
        source: str = "model_output",
    ) -> None:
        self._require_step(step_id)
        record = self.executions.setdefault(step_id, {})
        record["tool_call"] = {
            "tool": tool,
            "arguments": copy.deepcopy(arguments),
            "written_by": written_by,
            "source": source,
            "version": self._next_version(),
        }

    def record_tool_result(
        self,
        step_id: str,
        *,
        status: str,
        output: Any,
        written_by: str = "tool_runtime",
        source: str = "runtime",
    ) -> None:
        self._require_step(step_id)
        record = self.executions.setdefault(step_id, {})
        record["tool_result"] = {
            "status": status,
            "output": copy.deepcopy(output),
            "written_by": written_by,
            "source": source,
            "version": self._next_version(),
        }

    def record_error(
        self,
        step_id: str,
        *,
        stage: str,
        details: Any,
        written_by: str,
    ) -> None:
        self._require_step(step_id)
        self.errors.append({
            "step_id": step_id,
            "stage": stage,
            "details": copy.deepcopy(details),
            "written_by": written_by,
            "version": self._next_version(),
        })

    def contract_view(self) -> dict[str, dict[str, Any]]:
        """Return the stable shape consumed by argument references."""
        view = {}
        for step_id, execution in self.executions.items():
            call = execution.get("tool_call") or {}
            result = execution.get("tool_result") or {}
            plan = self.plan_steps.get(step_id, {}).get("contract") or {}
            view[step_id] = {
                "subgoal": plan.get("goal"),
                "tool": call.get("tool") or plan.get("tool"),
                "arguments": copy.deepcopy(call.get("arguments") or {}),
                "status": result.get("status", "pending"),
                "output": copy.deepcopy(result.get("output")),
            }
        return view

    def caller_view(self) -> dict[str, dict[str, Any]]:
        """Expose completed execution state without internal provenance noise."""
        return self.contract_view()

    def snapshot(self) -> dict[str, Any]:
        return {
            "schema_version": "shared-agent-state-v1",
            "version": self.version,
            "task": self.task,
            "constraints": copy.deepcopy(self.constraints),
            "plan_steps": copy.deepcopy(self.plan_steps),
            "executions": copy.deepcopy(self.executions),
            "errors": copy.deepcopy(self.errors),
        }

    def _require_step(self, step_id: str) -> None:
        if step_id not in self.plan_steps:
            raise ValueError(f"unknown shared-state step: {step_id}")
