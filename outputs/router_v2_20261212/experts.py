"""Routing and review use only visible task inputs and the initial candidate."""
import copy
import re
from decimal import Decimal

PROMPTS = {
    "coverage": "List dimensions silently. Distinguish all combinations from respective pairs, shared constraints, exclusions and independent requests. Compare required tuples with the draft. Restore missing calls and remove duplicates.",
    "data": "Bind every literal to its role. Preserve exact pickup and delivery addresses including apartment and leading zeros in IDs. Recompute quantities with the supplied arithmetic evidence only where the target schema requires those units. Check direction and type.",
    "format": "Check target syntax, date/time, enum and expression format against the tool descriptions. Convert only explicitly required representations. Preserve meaning, spacing and quantities.",
    "constraint": "Audit each call against local scope, negations, explicit constraints, exceptions and defaults. User-specified values override defaults. Do not transfer a sibling's parameters.",
    "state": "Reconstruct the current state from the supplied history. Apply revisions in order, discard cancelled items, resolve references only from observed results and honor availability. Output only currently requested calls.",
    "review": "Check this candidate carefully against the task and tools. Correct any errors."
}
ARMS = ("direct","schema",*PROMPTS)


def validate(calls, tools):
    catalog = {t["name"]:t["parameter_schema"] for t in tools}
    issues = []
    for n, call in enumerate(calls):
        schema = catalog.get(call["tool"])
        if schema is None:
            issues.append([n,"unknown tool"])
            continue
        args = call["args"]
        props = schema.get("properties",{})
        for key in set(schema.get("required") or []) - args.keys():
            issues.append([n,"missing",key])
        for k,v in args.items():
            if k not in props:
                issues.append([n,"unknown field",k])
                continue
            spec = props[k]
            types = {"integer":(int,), "number":(int,float), "float":(int,float),
                     "string":(str,), "boolean":(bool,), "array":(list,), "object":(dict,), "dict":(dict,)}
            allowed = types.get(str(spec.get("type")))
            if allowed and type(v) not in allowed:
                issues.append([n,"type",k])
            if spec.get("enum") and v not in spec["enum"]:
                issues.append([n,"enum",k])
    return sorted(issues) if calls else [[-1,"no calls"]]


def repair(calls, tools):
    result = copy.deepcopy(calls)
    names = {t["name"] for t in tools}
    for call in result:
        name = call["tool"]
        if name not in names:
            normalized = re.sub(r"[,\s]", "", name)
            if normalized in names:
                call["tool"] = normalized
    return result


def arithmetic(query):
    facts = []
    for m in re.finditer(r"(\d+)\s*(?:feet|ft)\s*(\d+)\s*(?:inches|inch|in)\b",query,re.I):
        facts.append([m.group(),int(m[1])*12+int(m[2]),"inches"])
    for m in re.finditer(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)\s*(%|basis points?\b)",query,re.I):
        facts.append([m.group(),str(Decimal(m[1])/(100 if m[2]=="%" else 10000)),"fraction"])
    return facts


def pre_route(task):
    q = task["query"].lower()
    if task.get("history"):
        return "state","history supplied"
    if arithmetic(q) or re.search(r"\b(?:address|apt|street|unit \d|postal|zip code|0\d{3,})\b",q):
        return "data","unit conversion or exact literal"
    if re.search(r"\^|\b\d{1,2}:\d{2}\s*(am|pm)\b|\b(?:format as|iso 8601)\b",q):
        return "format","explicit representation"
    if re.search(r"\b(?:except|unless|instead|only|without|exclude|ignore|do not)\b",q):
        return "constraint","exception or restriction"
    if re.search(r"\b(?:each|respectively|both|all combinations|every|as well as)\b",q):
        return "coverage","multiple dimensions"
    return "direct","no specialist trigger"


def route(task, calls):
    arm, reason = pre_route(task)
    tools = task["available_tools"]
    fixed = repair(calls,tools)
    if fixed != calls and not validate(fixed,tools):
        return "schema","registered tool name restored"
    if validate(fixed,tools) and arm == "direct":
        return "constraint","schema conflict"
    if arm == "direct" and len({str((c["tool"],sorted(c["args"].items()))) for c in calls}) < len(calls):
        return "coverage","duplicate call"
    return arm,reason
