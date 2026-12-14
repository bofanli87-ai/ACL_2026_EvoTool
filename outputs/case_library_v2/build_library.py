"""Author synthetic example schemas and explanations; never load target answers."""
import copy
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = Path('E:/langchain/MUSE/tmp/evotool_latest_audit/experiments/case_injection/case_library_seed.jsonl')

GUIDANCE = {
 'step_entity_parameter_binding': {
  'error_causes': ['A repeated tool name was mistaken for an identical operation.', 'Entity-specific constraints were lost in the plan or copied from a sibling call.'],
  'planner_guidance': ['Write one executable subgoal per requested operation, retaining its entity and local qualifiers.', 'Propagate a constraint to multiple steps only when the request explicitly shares it.'],
  'caller_guidance': ['Locate the current entity in USER_TASK using CURRENT_SUBGOAL; do not inherit the previous call wholesale.', 'For each optional field, check whether its evidence belongs to this entity. Preserve explicitly shared values.'],
  'checks': ['All requested entities covered?', 'Each local qualifier bound to its own entity?', 'Any accidental sibling-argument copying?'],
  'boundary': ['The same entity or constraint may intentionally recur; uniqueness means a distinct requested operation, not forcing every argument to differ.']},
 'explicit_numeric_value_preservation': {
  'error_causes': ['The middle requested value was overwritten by a later sibling value.', 'Avoiding duplicates was confused with changing user-specified argument values.'],
  'planner_guidance': ['Enumerate the requested variants and preserve the exact value and unit in each subgoal.', 'Retain common inputs across variants; do not merge distinct requested calculations.'],
  'caller_guidance': ['Bind the current subgoal to one requested variant and copy its numerical value faithfully.', 'Convert units only when the current tool schema requires it; do not round or replace values merely to make calls look distinct.'],
  'checks': ['Requested and planned variant counts match?', 'Every requested value represented?', 'Any repeated last value replacing a middle value?'],
  'boundary': ['Unit conversions required by the interface are valid; explicit shared inputs must remain shared.']},
 'category_coverage_and_source_span': {
  'error_causes': ['Category coverage failed: the first category was repeated and another omitted.', 'A qualified location string was shortened without permission. These are separate errors.'],
  'planner_guidance': ['Determine whether the user wants all requested categories or any one alternative.', 'Inspect whether the tool accepts one category or a category list; split only when the request and interface require separate calls.', 'Retain the complete shared location and each category in the relevant subgoal.'],
  'caller_guidance': ['Use the category of the current subgoal, not the previous call.', 'Preserve the full location span including qualifiers unless the interface explicitly requires normalization.'],
  'checks': ['User coverage requirement satisfied?', 'Scalar versus list interface respected?', 'Qualified entity preserved?'],
  'boundary': ['Do not expand any-one requests into mandatory all-category calls.', 'Do not split a single list-accepting operation unnecessarily.']},
 'optional_default_evidence_gate': {
  'error_causes': ['Schema availability was mistaken for user intent to activate an optional behavior.', 'A second requested attribute was confused with a need to repeat an already completed status lookup.'],
  'planner_guidance': ['Map each requested information item to a necessary operation; avoid repeating a lookup just because a later item mentions the same entity.', 'Preserve explicitly requested extended behavior in its own subgoal.'],
  'caller_guidance': ['Read the optional parameter description and omission/default semantics.', 'Enable an optional behavior only when requested or mandated by the interface; do not infer true from mere field availability.', 'Do not apply a blanket omit rule when the user explicitly requests the behavior.'],
  'checks': ['Any redundant operation?', 'Evidence for each optional behavior?', 'Explicit user request accidentally omitted?'],
  'boundary': ['Required fields must be supplied.', 'Explicitly requested optional behavior must be enabled.']},
 'tool_result_reference_or_explicit_fallback': {
  'error_causes': ['A descriptive query was substituted for the identity actually returned by a tool.', 'Unavailable execution results were confused with observed results.'],
  'planner_guidance': ['Separate search from dependent operations and preserve their dependency.', 'Check the downstream interface: an opaque result ID requires an actual result; a directly accepted task name may be usable without execution.', 'Never describe an example output as a current observation.'],
  'caller_guidance': ['Use actual OBSERVATIONS when a successful upstream output supplies the required identity.', 'If the current interface explicitly accepts a task-provided name, use that name without adding descriptive qualifiers; label its source as task rather than tool output in reasoning.', 'If a required opaque ID is missing, do not invent one. Example IDs and placeholders are never actual current arguments.'],
  'checks': ['Identity from actual state or permitted task name?', 'Interface permits direct-name input?', 'Any invented output or copied example identifier?'],
  'boundary': ['A task-supplied exact identifier needs no upstream search.', 'A tool-specific task-name fallback does not transfer to APIs requiring returned opaque IDs.']}
}

OPTIONAL = {'table.reserve': set(), 'route.search': {'condition','category'},
            'license.infraction': {'include_archived'}, 'order.cause': {'verbose'}}
DESCRIPTIONS = {
 'condition': 'Optional weather filter; omitted means no weather restriction.',
 'category': 'Requested category. For route.search only: optional audience/category filter; omitted means unrestricted.',
 'include_archived': 'Include archived records when true; omission behaves as false.',
 'verbose': 'Request extended detail when true; omission behaves as false.',
 'hours': 'Duration in hours. Convert a request in minutes by dividing by 60.',
 'recipe': 'A recipe name or an explicitly supplied recipe identifier. This synthetic interface permits the exact task dish name when no result exists; do not add descriptive qualifiers.',
 'product_id': 'Opaque product identifier obtained from an actual product search result or explicitly supplied by the task.',
 'book_id': 'Opaque book identifier obtained from an actual book search result or explicitly supplied by the task.',
 'sku': 'Opaque item SKU obtained from actual search output or explicitly supplied by the task.',
 'city': 'Full location name, including any state or regional qualifier supplied by the task.',
 'rate': 'Fractional rate; convert a percentage to a fraction by dividing by 100.'}

def typ(v):
 if isinstance(v, bool): return {'type':'boolean'}
 if isinstance(v, int): return {'type':'integer'}
 if isinstance(v, float): return {'type':'number'}
 if isinstance(v, list): return {'type':'array','items':typ(v[0]) if v else {'type':'string'}}
 return {'type':'string'}

def all_calls(row):
 for key in ('trace','bad_trace','corrected_trace'):
  yield from (row.get(key) or {}).get('calls', [])

def describe(call):
 parts = [f'{k} = {json.dumps(v, ensure_ascii=False)}' for k,v in call.get('args',{}).items()]
 return f"Use {call['tool']} for " + '; '.join(parts) + '.'

def build():
 rows = [json.loads(s) for s in SOURCE.read_text(encoding='utf-8').splitlines() if s.strip()]
 catalog = {}
 for row in rows:
  for call in all_calls(row):
   name = call['tool']
   card = catalog.setdefault(name, {'name':name, 'description':f'Synthetic example tool {name}. Performs one operation for the supplied entity and constraints.', 'parameter_schema':{'type':'object','properties':{},'required':[], 'additionalProperties':False}})
   schema = card['parameter_schema']
   for key, value in call.get('args',{}).items():
    prop = typ(value)
    prop['description'] = DESCRIPTIONS.get(key, f'{key} for this operation, taken from the example task.')
    if key in ('include_archived','verbose'): prop['default'] = False
    schema['properties'][key] = prop
    if key not in OPTIONAL.get(name,set()) and key not in schema['required']: schema['required'].append(key)
   if call.get('output') is not None:
    card['output_schema'] = {'type':'object','properties':{k:typ(v) for k,v in call['output'].items()}, 'required':list(call['output'])}
 for row in rows:
  row['original_target_modules'] = row['target_modules']
  row['target_modules'] = ['planner','caller']
  names = list(dict.fromkeys(c['tool'] for c in all_calls(row)))
  row['example_tool_schemas'] = [copy.deepcopy(catalog[n]) for n in names]
  row['schema_provenance'] = 'Authored specifications for synthetic example tools, not schemas recovered from real APIs.'
  row['guidance'] = copy.deepcopy(GUIDANCE[row['mechanism']])
  row['example_plans'] = {key:[describe(c) for c in (row.get(key) or {}).get('calls',[])] for key in ('trace','bad_trace','corrected_trace') if key in row}
  row['guidance']['repair_procedure'] = ['Read the example task and the applicable tool interface.', 'Identify each violated constraint in the bad trace; keep already-correct fields.', 'Apply the module-specific guidance to construct the corrected trace.', 'For a new task, rederive all entities, values and tools from that task; never copy the example solution.']
 path = HERE / 'case_library_enriched.jsonl'
 if path.exists(): raise SystemExit('Refusing to overwrite library')
 path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
 print(f'Wrote {len(rows)} examples and {len(catalog)} synthetic tool specifications.')

if __name__ == '__main__': build()
