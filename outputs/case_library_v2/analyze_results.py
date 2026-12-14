"""Recompute all tables from saved episodes; generate a browsable audit bundle."""
import collections
import html
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
CONDS=['A_no_case','B_cases_both','C_plus_schema','D_plus_guidance']
TARGETS=['bfcl_55','bfcl_109','bfcl_149','bfcl_29','bfcl_56']
CONTROLS=['bfcl_44','bfcl_63','bfcl_58','bfcl_145','bfcl_27']

def read(path): return [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines() if s.strip()]
def main():
 records=[]; calls=[]; protocols=[]
 for dirname in ('smoke_r1','repeat_r2_r3','controls_r1_r3'):
  directory=HERE/dirname
  if not (directory/'episodes.jsonl').exists(): continue
  for row in read(directory/'episodes.jsonl'):
   row['evidence_directory']=dirname; records.append(row)
  calls+=read(directory/'llm_calls.jsonl')
  protocols.append(json.loads((directory/'protocol.json').read_text(encoding='utf-8')))
 keys=[(r['sample_id'],r['condition'],r['repeat']) for r in records]
 assert len(keys)==len(set(keys)), 'Duplicate episode keys'
 if protocols:
  assert all(p['source_sha256']==protocols[0]['source_sha256'] for p in protocols), 'Inputs changed between batches'
 groups=collections.defaultdict(list)
 for row in records: groups[row['sample_id'],row['condition']].append(row)
 summary={}
 for (case,cond),rows in groups.items():
  valid=[r for r in rows if not r.get('infra_error')]
  summary.setdefault(case,{})[cond]={'successes':sum(r['success'] for r in valid),'attempts':len(valid),'errors':len(rows)-len(valid),'tokens':sum(r['tokens'] for r in valid),'seconds':round(sum(r['elapsed_seconds'] for r in valid),2)}
 audits=[]
 for row in records:
  key=f"{row['sample_id']}:{row['condition']}:r{row['repeat']}"
  rc=[c for c in calls if c['episode_key']==key]
  for stage in ('planner','caller'):
   sc=[c for c in rc if c['stage']==stage]
   has_marker=[('RETRIEVED_ANALOGOUS_CASES_FOR_'+stage.upper()) in json.dumps(c['request']['messages']) for c in sc]
   expected=row['condition']!='A_no_case'
   assert all(x==expected for x in has_marker), (key,stage,'visibility mismatch')
   if row['condition']=='D_plus_guidance':
    assert all('module_guidance' in json.dumps(c['request']['messages']) for c in sc)
   audits.append({'episode_key':key,'stage':stage,'calls':len(sc),'case_context_present':sum(has_marker)})
 indexed={(r['sample_id'],r['condition'],r['repeat']):r for r in records if not r.get('infra_error')}
 paired={}
 costs={}
 for condition in CONDS:
  costs[condition]={'tokens':sum(r['tokens'] for r in records if r['condition']==condition),'seconds':round(sum(r['elapsed_seconds'] for r in records if r['condition']==condition),2)}
  if condition=='A_no_case': continue
  paired[condition]={}
  for label,cases in [('targets',TARGETS),('controls',CONTROLS)]:
   fixes=regressions=matched=0
   for (case,cond,repeat),r in indexed.items():
    if cond!=condition or case not in cases: continue
    base=indexed.get((case,'A_no_case',repeat))
    if base is None: continue
    matched+=1; fixes+=int(r['success'] and not base['success']); regressions+=int(base['success'] and not r['success'])
   paired[condition][label]={'matched_task_repeats':matched,'fixes_vs_A':fixes,'regressions_vs_A':regressions}
 overview={'episodes':len(records),'infrastructure_errors':sum(bool(r.get('infra_error')) for r in records),'llm_calls':len(calls),'truncated_calls':sum(c.get('finish_reason')=='length' for c in calls),'max_prompt_tokens':max((c.get('usage') or {}).get('prompt_tokens',0) for c in calls) if calls else 0,'source_hashes_identical':True,'prompt_visibility_verified':True,'paired_outcomes':paired,'costs':costs,'results':summary}
 (HERE/'combined_summary.json').write_text(json.dumps(overview,ensure_ascii=False,indent=2),encoding='utf-8')
 (HERE/'prompt_visibility_audit.json').write_text(json.dumps(audits,ensure_ascii=False,indent=2),encoding='utf-8')
 def table(cases):
  text='<table><tr><th>任务</th>'+''.join(f'<th>{c}</th>' for c in CONDS)+'</tr>'
  for case in cases:
   text+=f'<tr><td>{case}</td>'
   for cond in CONDS:
    s=summary.get(case,{}).get(cond,{})
    text+=f"<td>{s.get('successes',0)}/{s.get('attempts',0)}</td>"
   text+='</tr>'
  return text+'</table>'
 page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>案例库 V2 实验审查</title><style>body{font:16px/1.65 system-ui,sans-serif;max-width:1180px;margin:40px auto;padding:0 24px;color:#172333}table{border-collapse:collapse;width:100%;margin:20px 0}td,th{border:1px solid #ccd4de;padding:9px;text-align:left}th{background:#eaf0f7}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f7fa;padding:16px;font:13px/1.6 monospace}summary{cursor:pointer;padding:10px;background:#eef2f7;margin-top:6px}h1,h2{color:#163c66}.note{background:#fff4d8;padding:18px}</style><h1>案例库 V2：双模块可见与逐层信息对照</h1>'''
 page+='<p>日期：2026-12-05。人工路由；Qwen3-8B；temperature=0；模型 seed=42。重复用于同配置复跑检查，不代表跨 seed 稳定性或泛化。</p>'
 page+='<p>A：无案例；B：原简洁案例双模块可见；C：B 加示例 Schema；D：C 加错误分析、修复过程、模块指导及有语义的示例计划。B/C/D 同题使用相同条目。基础策略与输出上限不变，无运行时答案修正。</p>'
 page+='<p class="note">所有题均为已知诊断题或原回归控制；没有独立测试集泛化声明。Schema 为人工定义的合成示例接口，不是实际外部 API 文档。D 同时增加解释内容与文本长度，不能单独归因于“错误原因”字段。56 的示例只保留无具体返回的案例，故本实验不验证真实 ToolResult 学习。</p>'
 page+='<h2>目标五题</h2>'+table(TARGETS)+'<h2>匹配成功题回归</h2>'+table(CONTROLS)
 findings=HERE/'TARGET_FINDINGS_ZH.txt'
 if findings.exists(): page+='<h2>目标题机制分析</h2><pre>'+html.escape(findings.read_text(encoding='utf-8'))+'</pre>'
 regressions=HERE/'REGRESSION_FINDINGS_ZH.txt'
 if regressions.exists(): page+='<h2>回归与最终判断</h2><pre>'+html.escape(regressions.read_text(encoding='utf-8'))+'</pre>'
 page+='<h2>执行审计</h2><pre>'+html.escape(json.dumps({k:v for k,v in overview.items() if k!='results'},ensure_ascii=False,indent=2))+'</pre>'
 page+='<h2>每次执行的计划与参数</h2>'
 for r in sorted(records,key=lambda r:(TARGETS+CONTROLS).index(r['sample_id'])*100+CONDS.index(r['condition'])*10+r['repeat']):
  page+=f"<details><summary>{r['sample_id']} / {r['condition']} / r{r['repeat']} — {'成功' if r.get('success') else '失败'}</summary><pre>"+html.escape(json.dumps(r,ensure_ascii=False,indent=2))+'</pre></details>'
 page+='<h2>完整增强案例库（25 条）</h2>'
 for r in read(HERE/'case_library_enriched.jsonl'):
  page+='<details><summary>'+html.escape(r['case_id'])+'</summary><pre>'+html.escape(json.dumps(r,ensure_ascii=False,indent=2))+'</pre></details>'
 page+='<h2>原始证据</h2><ul>'
 for name in ('smoke_r1','repeat_r2_r3','controls_r1_r3'):
  for f in ('protocol.json','episodes.jsonl','llm_calls.jsonl','case_prompt_previews.json'):
   if (HERE/name/f).exists(): page+=f'<li><a href="{name}/{f}">{name}/{f}</a></li>'
 page+='</ul></html>'
 (HERE/'review.html').write_text(page,encoding='utf-8')
 print(json.dumps(overview,ensure_ascii=False))

if __name__=='__main__': main()
