import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_experiment as exp
from jsonschema import Draft202012Validator

rows=exp.old._load_cases(exp.HERE/'case_library_enriched.jsonl')
validated=0
for row in rows:
 schemas={s['name']:s['parameter_schema'] for s in row['example_tool_schemas']}
 for schema in schemas.values(): Draft202012Validator.check_schema(schema)
 for key in ('trace','corrected_trace'):
  for call in (row.get(key) or {}).get('calls',[]):
   Draft202012Validator(schemas[call['tool']]).validate(call['args']); validated+=1
for case in exp.TARGETS+exp.CONTROLS:
 chosen=exp.select(rows,case,'B_cases_both')
 assert chosen and all(r['target_modules']==['planner','caller'] for r in chosen)
 assert chosen==exp.select(rows,case,'C_plus_schema')==exp.select(rows,case,'D_plus_guidance')
 for module in ('planner','caller'):
  b=exp.render(chosen,'B_cases_both',module)
  c=exp.render(chosen,'C_plus_schema',module)
  d=exp.render(chosen,'D_plus_guidance',module)
  assert 'example_tool_schemas' not in b
  assert 'example_tool_schemas' in c and 'error_causes' not in c
  assert 'error_causes' in d and 'module_guidance' in d
  assert exp.render(exp.select(rows,case,'A_no_case'),'A_no_case',module)==''
  print(case,module,'selected',len(chosen),'chars',len(b),len(c),len(d))
print(f'PASS: {len(rows)} cases; {validated} successful/corrected calls satisfy authored schemas; nested ablations and dual visibility verified.')
