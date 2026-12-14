"""V3 independent success/failure cases; no gold or repaired answers."""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import os
import random
import sys
import time
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path('E:/langchain/MUSE/tmp/evotool_latest_audit')
sys.dont_write_bytecode = True
sys.path.insert(0,str(ROOT))
from run import build_config
from scripts import run_bfcl_case_injection as old
from src.benchmarks import load_instances
from src.llm.client import LLMClient
from src.policy import agent, modules
from src.policy.modules import Policy
from src.prompts import INITIAL_PLANNER, INITIAL_SELECTOR, INITIAL_SYNTHESIZER

CONDITIONS = ['D_combined']
TARGETS = list(old.CASE_IDS)
CONTROLS = list(old.CONTROL_CASE_MAP)

def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def dump(path,obj): Path(path).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
def append(path,obj):
 with Path(path).open('a',encoding='utf-8') as f:
  f.write(json.dumps(obj,ensure_ascii=False)+'\n'); f.flush()

def select(rows,case,condition):
 if condition != 'D_combined': raise ValueError(condition)
 target=old.CONTROL_CASE_MAP.get(case,case)
 return [r for r in rows if target in r['routing']['target_cases']]

def render(rows,condition,module):
 if condition != 'D_combined': raise ValueError(condition)
 sections=[]
 for outcome in ('success','failure'):
  selected=[r for r in rows if r['outcome']==outcome]
  visible=[]
  for r in selected:
   item={'case_id':r['case_id'],'outcome':outcome,'provenance':r['provenance'], 'module_context':r['module_contexts'][module]}
   if outcome=='failure':item['failure_analysis']=r['failure_analysis']
   visible.append(item)
  sections.append('INDEPENDENT_'+outcome.upper()+'_CASES_FOR_'+module.upper()+':\n'+json.dumps(visible,ensure_ascii=False,separators=(',',':')))
 return '\n\nThese are separate authored synthetic examples, not current-task observations or answers. Preserve each example\'s own output as evidence of its outcome. Do not copy example entities, tools or results. Use only current task tools, task values, and actual observations. Do not add operations beyond the current request.\n'+'\n\n'.join(sections)

class AuditClient(LLMClient):
 def __init__(self,cfg,path):
  super().__init__(cfg)
  self.client=self.client.with_options(timeout=180,max_retries=0)
  self.path=path; self.episode_key=None; self.stage='unknown'; self.logs=[]
 def generate(self,messages,temperature=None,max_tokens=None,json_mode=False):
  kwargs={'model':self.config.model_name,'messages':messages,'temperature':self.config.temperature if temperature is None else temperature,'max_tokens':self.config.max_tokens if max_tokens is None else max_tokens,'reasoning_effort':'none'}
  if json_mode: kwargs['response_format']={'type':'json_object'}
  t=time.perf_counter()
  log={'episode_key':self.episode_key,'stage':self.stage,'request':copy.deepcopy(kwargs)}
  try:
   resp=self.client.chat.completions.create(**kwargs)
   choice=resp.choices[0]
   log.update(response=choice.message.content or '',finish_reason=choice.finish_reason,usage=resp.usage.model_dump() if resp.usage else None)
   self.total_tokens += resp.usage.total_tokens if resp.usage else 0
   return choice.message.content or ''
  except Exception as exc:
   log['error']=f'{type(exc).__name__}: {exc}'
   raise
  finally:
   log['elapsed_seconds']=time.perf_counter()-t
   self.logs.append(log); append(self.path,log)
   if (log.get('usage') or {}).get('prompt_tokens',0) + kwargs['max_tokens'] > 8192:
    raise RuntimeError('Context budget exceeded; stop instead of accepting possible truncation')

def summarize(records):
 result={}
 for r in records:
  d=result.setdefault(r['sample_id'],{}).setdefault(r['condition'],{'successes':0,'attempts':0,'infra_errors':0,'truncated_calls':0,'tokens':0,'seconds':0})
  if r.get('infra_error'): d['infra_errors']+=1; continue
  d['attempts']+=1; d['successes']+=int(r['success']); d['truncated_calls']+=r['truncated_calls']; d['tokens']+=r['tokens']; d['seconds']+=r['elapsed_seconds']
 return result

def main():
 p=argparse.ArgumentParser()
 p.add_argument('--out',required=True)
 p.add_argument('--cases',nargs='+',default=TARGETS,choices=TARGETS+CONTROLS)
 p.add_argument('--repeats',type=int,default=1)
 p.add_argument('--repeat-start',type=int,default=1)
 p.add_argument('--conditions',nargs='+',default=CONDITIONS,choices=CONDITIONS)
 p.add_argument('--dry-run',action='store_true')
 args=p.parse_args()
 os.chdir(ROOT)
 cfg=build_config('configs/bfcl_aligned_evolution.yaml')
 rows=[json.loads(line) for name in ('failure_cases.jsonl','success_cases.jsonl') for line in (HERE/name).read_text(encoding='utf-8').splitlines() if line.strip()]
 output=Path(args.out).resolve(); output.mkdir(parents=True,exist_ok=True)
 if (output/'protocol.json').exists(): raise SystemExit('Refusing to overwrite existing experiment; use a new output directory.')
 # Freeze inputs before the first model request; no target gold is used to build prompts.
 sources=[Path(__file__),HERE/'failure_cases.jsonl',HERE/'success_cases.jsonl',HERE/'selection_manifest.json',ROOT/'scripts/run_bfcl_case_injection.py',ROOT/'src/policy/agent.py',ROOT/'src/policy/modules.py',ROOT/'src/prompts.py',ROOT/'configs/base.yaml',ROOT/'configs/bfcl_aligned_evolution.yaml']
 protocol={'version':'independent-case-library-v4-combined-pilot','conditions':args.conditions,'cases':args.cases,'repeats':args.repeats,'repeat_start':args.repeat_start,'model':cfg.llm.model_name,'temperature':cfg.llm.temperature,'max_tokens_all_modules':cfg.llm.max_tokens,'manual_oracle_routing':True,'held_out_claim':False,'both_modules_receive_same_case_ids':True,'base_policy':'initial planner/selector/synthesizer + g15 caller','caller_schema':True,'caller_repair':False,'planner_tool_context':True,'structured_history':True,'state_mode':'no_execution','case_selection':'one independent success and one independent failure per mechanism; no corrected or gold answers','example_state':'synthetic example outputs are shown only as example history, never current observations','order':'deterministically shuffled within each case/repeat, seed 20261205','context_overflow':'stop; no client truncation','comparability':'single combined condition; compare descriptively with V3, no paired contemporaneous baseline','source_sha256':{str(x):digest(x) for x in sources}}
 for folder in ('src','scripts'):
  for file in (ROOT/folder).rglob('*.py'): protocol['source_sha256'][str(file)]=digest(file)
 protocol['source_sha256'][str(ROOT/'run.py')]=digest(ROOT/'run.py')

 for file in (ROOT/cfg.data_path).rglob('*'):
  if file.is_file() and file.suffix in ('.json','.jsonl'): protocol['source_sha256'][str(file)]=digest(file)
 dump(output/'protocol.json',protocol)
 prompt_previews={}
 for case in args.cases:
  prompt_previews[case]={c:{'selected_case_ids':[r['case_id'] for r in select(rows,case,c)],'planner':render(select(rows,case,c),c,'planner'),'caller':render(select(rows,case,c),c,'caller')} for c in args.conditions}
 dump(output/'case_prompt_previews.json',prompt_previews)
 if args.dry_run:
  print('Dry-run complete',flush=True); return
 instances={x['id']:x for x in load_instances('bfcl',cfg.data_path)}
 client=AuditClient(cfg.llm,output/'llm_calls.jsonl')
 originals={name:getattr(modules,name) for name in ('run_planner','run_selector','run_caller','run_synthesizer')}
 current_caller_context=''
 def wrap(name):
  def call(*a,**kw):
   client.stage=name.removeprefix('run_')
   if name=='run_caller':
    a=list(a); a[4]=a[4]+current_caller_context
   return originals[name](*a,**kw)
  return call
 for name in originals: setattr(modules,name,wrap(name))
 records=[]
 try:
  for repeat in range(args.repeat_start,args.repeat_start+args.repeats):
   for case in args.cases:
    conditions=list(args.conditions)
    random.Random(f'20261205:{case}:{repeat}').shuffle(conditions)
    for condition in conditions:
     selected=select(rows,case,condition)
     current_caller_context=render(selected,condition,'caller')
     key=f'{case}:{condition}:r{repeat}'
     policy=Policy(planner=INITIAL_PLANNER+render(selected,condition,'planner'),selector=INITIAL_SELECTOR,caller=old.G15_CALLER,synthesizer=INITIAL_SYNTHESIZER,policy_id=key)
     client.episode_key=key; client.logs=[]
     agent._EPISODE_CACHE.clear()
     t=time.perf_counter(); tokens_before=client.total_tokens
     print('RUN '+key,flush=True)
     record={'sample_id':case,'condition':condition,'repeat':repeat,'selected_case_ids':[r['case_id'] for r in selected]}
     try:
      ep=agent.run_episode(client,policy,instances[case],max_steps=8,caller_schema=True,caller_repair=False,planner_tool_context=True,structured_history=True)
      record.update(success=bool(ep.success),reward=ep.reward,plan=ep.plan,predicted_calls=ep.predicted_plan,caller_traces=[s.caller_trace for s in ep.steps],answer=ep.answer)
     except Exception as exc:
      record['infra_error']=f'{type(exc).__name__}: {exc}'
     record.update(elapsed_seconds=time.perf_counter()-t,tokens=client.total_tokens-tokens_before,truncated_calls=sum(x.get('finish_reason')=='length' for x in client.logs),llm_calls=len(client.logs))
     append(output/'episodes.jsonl',record); records.append(record)
     dump(output/'summary.json',summarize(records))
     print('DONE '+key+' '+str(record.get('success',record.get('infra_error')))+f" {record['elapsed_seconds']:.1f}s",flush=True)
     if record.get('infra_error'): raise RuntimeError(record['infra_error'])
 finally:
  for name,fn in originals.items(): setattr(modules,name,fn)
 print(json.dumps(summarize(records),ensure_ascii=False),flush=True)

if __name__=='__main__': main()
