"""Frozen, query/schema-only routing rules. No benchmark identifiers or labels."""
import json
import re


ARMS = ("base", "case", "state", "data", "state_case")
EXACT_FIELD = re.compile(r"(?:^|_)(?:address|street|zip|postal|id|code|date|time|amount|price|rate|latitude|longitude|email)(?:_|$)", re.I)
LITERAL = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w+\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}\b|\b\w*\d[\w.-]*\b|[\"“]([^\"”]+)[\"”]")


def inspect(query, tools):
    fields = {name for tool in tools for name in tool["parameters"]}
    literals = [{"text": m.group(), "offset": m.start()} for m in LITERAL.finditer(query)]
    clauses = [part.strip() for part in re.split(r"(?<=[.!?;])\s+|\s+and then\s+|\s+also\s+", query, flags=re.I) if part.strip()]
    dependent = bool(re.search(r"\b(using (?:that|the result)|returned by|the resulting|based on (?:that|the result))\b", query, re.I))
    paired = bool(re.search(r"\b(respectively|for each|both|each of)\b", query, re.I))
    multi = paired or dependent or len(clauses) > 1
    precise = sorted(f for f in fields if EXACT_FIELD.search(f))
    data = bool(precise and (literals or re.search(r"\b(address|street|avenue|postal|email)\b", query, re.I)))
    mechanism = None
    if dependent:
        mechanism = "tool_result_reference_or_explicit_fallback"
    elif paired:
        mechanism = "step_entity_parameter_binding"
    elif re.search(r"\b(default|unless specified|optional|unspecified)\b", query, re.I):
        mechanism = "optional_default_evidence_gate"
    elif len(literals) >= 3 and any(re.search(r"rate|amount|count|duration", f, re.I) for f in fields):
        mechanism = "explicit_numeric_value_preservation"
    if data:
        route = "data"
    elif mechanism:
        route = "state_case" if multi else "case"
    else:
        route = "state" if multi else "base"
    return dict(route=route, mechanism=mechanism, clauses=clauses, literals=literals,
                exact_fields=precise, multi=multi, dependent=dependent, data_signal=data)


def context(arm, features, library):
    state = None
    if arm in ("state", "state_case"):
        state = dict(request_segments=features["clauses"], result_dependency_cue=features["dependent"],
                     observation="no_execution", binding_instruction="Bind each requested entity and constraint to its own step. Keep unresolved references explicit.")
    if arm == "data":
        state = dict(source_literals=features["literals"], schema_field_candidates=features["exact_fields"],
                     binding_instruction="For each exact field, bind its role and entity to its own verbatim source span. Normalize only to the specified unit, format and schema type.")
    examples = []
    if arm in ("case", "state_case") and features["mechanism"]:
        examples = [r for r in library if r["routing"]["mechanism"] == features["mechanism"]]
    return state, examples


def example_prompt(rows, stage):
    if not rows:
        return ""
    examples = []
    for r in rows:
        ctx = r["module_contexts"][stage]
        if stage == "planner":
            task = ctx["inputs"]["user_task"]
            evidence = ctx.get("example_execution_trace") or ctx.get("module_output")
        else:
            task = ctx["steps"][0]["inputs"]["user_task"]
            evidence = [s["module_output"] for s in ctx["steps"]]
        examples.append(dict(outcome=r["outcome"], example_task=task, example_output=evidence,
                             failure_analysis=r.get("failure_analysis")))
    return "\nIndependent synthetic examples. Use only present-task facts and tools.\n" + json.dumps(examples, ensure_ascii=False)


def verify_data(query, steps, calls, tools):
    """Restore identity strings and numeric literals only under unambiguous, typed bindings."""
    events = []
    schemas = {t["name"]: t["parameter_schema"]["properties"] for t in tools}
    for step, call in zip(steps, calls, strict=True):
        for field, span in step.source_spans.items():
            if not EXACT_FIELD.search(field) or span not in query or field not in call["args"]:
                continue
            actual = call["args"][field]
            typ = schemas[step.tool].get(field, {}).get("type")
            expected = None
            # Only a literal identity field, never a date/unit requiring normalization.
            if typ == "string" and re.search(r"(?:^|_)(id|email|postal|zip|code)(?:_|$)", field, re.I) and re.fullmatch(r"[\w@.+-]+", span) and any(c.isdigit() or c == "@" for c in span):
                expected = span
            elif typ in ("integer", "number", "float") and re.fullmatch(r"-?\d+(?:\.\d+)?", span) and str(step.locked_args.get(field)) == span:
                expected = float(span) if "." in span else int(span)
            if expected is not None:
                call["args"][field] = expected
            events.append(dict(tool=step.tool, field=field, source_span=span, before=actual,
                               after=call["args"][field], checked=expected is not None))
    return events
