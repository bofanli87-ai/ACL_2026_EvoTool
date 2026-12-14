from __future__ import annotations

from scripts.run_bfcl_multilevel_interventions import (
    _canonicalize_generated_step,
    _generate_structured_plan,
)


class FakeClient:
    def __init__(self, parsed):
        self.parsed = parsed
        self.messages = None
        self.max_tokens = None

    def generate_json_with_trace(self, messages, max_tokens=None):
        self.messages = messages
        self.max_tokens = max_tokens
        return self.parsed, {"raw_output": "{}", "parse_success": True}


class SequenceClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def generate_json_with_trace(self, messages, max_tokens=None):
        parsed = self.responses[self.calls]
        self.calls += 1
        return parsed, {"raw_output": "{}", "parse_success": True}


INSTANCE = {
    "id": "case",
    "query": "Find music in San Diego, CA.",
    "available_tools": [{
        "name": "find_events",
        "description": "Find events",
        "parameter_schema": {
            "type": "dict",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    }],
}


def test_generator_accepts_valid_query_grounded_plan():
    client = FakeClient({"plan": [{
        "step_id": "step_1",
        "goal": "find music",
        "tool": "find_events",
        "locked_args": {"city": "San Diego, CA"},
        "source_spans": {"city": "San Diego, CA"},
    }]})
    steps, trace = _generate_structured_plan(client, INSTANCE)
    assert steps[0].tool == "find_events"
    assert steps[0].locked_args == {"city": "San Diego, CA"}
    prompt = "\n".join(item["content"] for item in client.messages)
    assert "AVAILABLE_TOOLS_WITH_FULL_PARAMETER_SCHEMA" in prompt
    assert "gold" in prompt.lower()
    assert trace["parse_success"] is True
    assert client.max_tokens == 1536


def test_generator_rejects_unknown_tool():
    client = FakeClient({"plan": [{
        "step_id": "step_1",
        "goal": "find music",
        "tool": "invented_tool",
    }]})
    try:
        _generate_structured_plan(client, INSTANCE)
    except ValueError as exc:
        assert "unknown tool" in str(exc)
    else:
        raise AssertionError("expected unknown tool rejection")


def test_generator_rejects_non_query_source_span_and_simulated_output():
    invalid_span = FakeClient({"plan": [{
        "step_id": "step_1",
        "goal": "find music",
        "tool": "find_events",
        "locked_args": {"city": "Los Angeles, CA"},
        "source_spans": {"city": "Los Angeles, CA"},
    }]})
    try:
        _generate_structured_plan(invalid_span, INSTANCE)
    except ValueError as exc:
        assert "source_span" in str(exc)
    else:
        raise AssertionError("expected source span rejection")

    fake_state = FakeClient({"plan": [{
        "step_id": "step_1",
        "goal": "find music",
        "tool": "find_events",
        "simulated_output": {"name": "invented"},
    }]})
    try:
        _generate_structured_plan(fake_state, INSTANCE)
    except ValueError as exc:
        assert "simulated_output" in str(exc)
    else:
        raise AssertionError("expected simulated output rejection")


def test_generator_retries_once_with_validation_feedback():
    client = SequenceClient([
        {"plan": []},
        {"plan": [{
            "step_id": "step_1",
            "goal": "find music",
            "tool": "find_events",
            "locked_args": {"city": "San Diego, CA"},
            "source_spans": {"city": "San Diego, CA"},
        }]},
    ])
    steps, trace = _generate_structured_plan(client, INSTANCE, max_retries=1)
    assert client.calls == 2
    assert steps[0].locked_args == {"city": "San Diego, CA"}
    assert trace["attempts"][0]["validation_error"]
    assert len(trace["attempts"]) == 2


def test_generator_rejects_unknown_contract_field():
    client = FakeClient({"plan": [{
        "step_id": "step_1",
        "goal": "find music",
        "tool": "find_events",
        "locked_args": {"invented_city": "San Diego, CA"},
    }]})
    try:
        _generate_structured_plan(client, INSTANCE)
    except ValueError as exc:
        assert "schema bindings" in str(exc)
        assert "unknown_contract_field" in str(exc)
    else:
        raise AssertionError("expected unknown binding rejection")


def test_generator_requires_all_query_enum_alternatives():
    instance = {
        "id": "events",
        "query": "Find Music or Theater events in San Diego, CA.",
        "available_tools": [{
            "name": "find_events",
            "description": "Find events",
            "parameter_schema": {
                "type": "dict",
                "properties": {
                    "event_type": {"type": "string", "enum": ["Music", "Theater"]},
                    "city": {"type": "string"},
                },
                "required": ["event_type", "city"],
            },
        }],
    }
    client = FakeClient({"plan": [{
        "step_id": "step_1",
        "goal": "find music",
        "tool": "find_events",
        "locked_args": {"event_type": "Music", "city": "San Diego, CA"},
    }]})
    try:
        _generate_structured_plan(client, instance)
    except ValueError as exc:
        assert "enum coverage" in str(exc)
        assert "Theater" in str(exc)
    else:
        raise AssertionError("expected enum coverage rejection")


def test_generated_step_canonicalization_keeps_one_authoritative_source():
    normalized, edits = _canonicalize_generated_step({
        "locked_args": {"city": "San Diego", "item": "placeholder"},
        "omitted_args": ["city"],
        "source_spans": {"city": "San Diego", "item": "item"},
        "argument_refs": {
            "item": {"step_id": "step_1", "path": "output.item"},
        },
    })
    assert normalized["omitted_args"] == []
    assert normalized["locked_args"] == {"city": "San Diego"}
    assert normalized["source_spans"] == {"city": "San Diego"}
    assert {item["action"] for item in edits} == {
        "prefer_locked_over_omitted",
        "prefer_reference_over_locked",
    }
