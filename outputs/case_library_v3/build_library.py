"""Build separate, answer-free synthetic outcome libraries from frozen V2."""
import hashlib
import html
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'case_library_v2' / 'case_library_enriched.jsonl'
TARGETS = ['bfcl_55', 'bfcl_109', 'bfcl_149', 'bfcl_29', 'bfcl_56']


def render(records, target, module, outcome):
    """One outcome per prompt. Routing metadata is never shown to the model."""
    if module not in ('planner', 'caller') or outcome not in ('failure', 'success'):
        raise ValueError('Unsupported module or outcome')
    visible = []
    for record in records:
        if target not in record['routing']['target_cases']:
            continue
        if record['outcome'] != outcome:
            raise ValueError('Do not mix success and failure records')
        item = {
            'case_id': record['case_id'],
            'outcome': outcome,
            'provenance': record['provenance'],
            'module_context': record['module_contexts'][module],
        }
        if outcome == 'failure':
            item['failure_analysis'] = record['failure_analysis']
        visible.append(item)
    return (
        '\n\nINDEPENDENT_' + outcome.upper() + '_CASES_FOR_' + module.upper() + ':\n'
        'These are authored synthetic examples, not executions of the current task. '
        'Each example contains its own inputs and recorded example behavior, not a gold answer or a repaired alternative. '
        'Example tools, entities, arguments and tool results belong only to that example. '
        'Use only current-task tools and current-task observations for your output. '
        'Missing original module inputs are explicitly marked; do not treat them as observed state.\n'
        + json.dumps(visible, ensure_ascii=False, indent=2)
    )


def build_records(rows):
    failures, successes, excluded = [], [], []
    failure_tasks = {r['task'] for r in rows if r['kind'] == 'failure_correction'}
    for row in rows:
        if row['kind'] not in ('failure_correction', 'success'):
            excluded.append({'case_id': row['case_id'], 'reason': 'Boundary example; no independent outcome label'})
            continue
        outcome = 'failure' if row['kind'] == 'failure_correction' else 'success'
        if outcome == 'success' and row['task'] in failure_tasks:
            excluded.append({'case_id': row['case_id'], 'reason': 'Same task as a failure; exclude implicit answer pair'})
            continue
        trace_key = 'bad_trace' if outcome == 'failure' else 'trace'
        calls = row[trace_key]['calls']
        tools = {s['name']: s for s in row['example_tool_schemas']}
        steps = []
        for index, call in enumerate(calls):
            steps.append({
                'step_index': index,
                'inputs': {
                    'user_task': row['task'],
                    'current_subgoal': None,
                    'current_subgoal_status': 'Not recorded in synthetic source; not reconstructed from output arguments',
                    'selected_tool': tools[call['tool']],
                    'prior_example_calls': calls[:index],
                    'history_provenance': 'Prefix of authored example trace, not captured runtime messages',
                },
                'module_output': {'arguments': call['args']},
                'tool_execution': {k: v for k, v in call.items() if k not in ('tool', 'args')},
            })
        record = {
            'case_id': row['case_id'].replace('_correction_', '_failure_'),
            'outcome': outcome,
            'provenance': {
                'type': 'authored_synthetic_example',
                'source_case_id': row['case_id'],
                'source_trace_field': trace_key,
                'outcome_basis': 'Source author label; not independently executed or validated as a real episode',
                'schema_provenance': row['schema_provenance'],
            },
            'routing': {'target_cases': row['target_cases'], 'mechanism': row['mechanism'], 'method': 'manual_task_id'},
            'module_contexts': {
                'planner': {
                    'inputs': {'user_task': row['task'], 'available_tools': list(tools.values())},
                    'module_output': None,
                    'module_output_status': 'Original Planner output not recorded; no fabricated plan',
                    'example_execution_trace': row[trace_key],
                },
                'caller': {'steps': steps},
            },
        }
        if outcome == 'failure':
            record['failure_analysis'] = {
                'reasons': row['guidance']['error_causes'],
                'basis': 'Authored mechanism-level explanation; not a verified module-level causal attribution',
            }
        (failures if outcome == 'failure' else successes).append(record)
    return failures, successes, excluded


def validate(failures, successes, previews):
    forbidden = {'corrected_trace', 'corrected_plan', 'bad_plan', 'gold', 'gold_answer',
                 'expected_answer', 'repair_procedure', 'explained_example_plans', 'lesson'}
    def walk(value):
        if isinstance(value, dict):
            assert not forbidden.intersection(value), forbidden.intersection(value)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
    walk(failures + successes)
    failure_tasks = {r['module_contexts']['planner']['inputs']['user_task'] for r in failures}
    success_tasks = {r['module_contexts']['planner']['inputs']['user_task'] for r in successes}
    assert failure_tasks.isdisjoint(success_tasks)
    assert all('failure_analysis' in r for r in failures)
    assert all('failure_analysis' not in r for r in successes)
    for records, outcome in ((failures, 'failure'), (successes, 'success')):
        assert len({r['case_id'] for r in records}) == len(records)
        for target in TARGETS:
            assert any(target in r['routing']['target_cases'] for r in records)
            for module in ('planner', 'caller'):
                assert previews[target][outcome][module] == render(records, target, module, outcome)


def main():
    rows = [json.loads(line) for line in SOURCE.read_text(encoding='utf-8').splitlines() if line.strip()]
    failures, successes, excluded = build_records(rows)
    previews = {t: {o: {m: render(rs, t, m, o) for m in ('planner', 'caller')}
                    for o, rs in (('failure', failures), ('success', successes))} for t in TARGETS}
    validate(failures, successes, previews)
    source_by_id = {r['case_id']: r for r in rows}
    for record in failures + successes:
        source = source_by_id[record['provenance']['source_case_id']]
        assert record['module_contexts']['planner']['example_execution_trace'] == source[record['provenance']['source_trace_field']]
    payloads = {
        'failure_cases.jsonl': ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in failures),
        'success_cases.jsonl': ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in successes),
        'prompt_previews.json': json.dumps(previews, ensure_ascii=False, indent=2),
        'build_manifest.json': json.dumps({'source': str(SOURCE), 'source_sha256': hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
            'failure_count': len(failures), 'success_count': len(successes), 'excluded': excluded,
            'validation': 'PASS: separate outcomes; no paired answers; exact source traces; five-task coverage',
            'model_experiment_run': False}, ensure_ascii=False, indent=2),
    }
    page = '<!doctype html><meta charset="utf-8"><title>案例库 V3 审阅</title><style>body{max-width:1100px;margin:40px auto;font-family:system-ui}pre{white-space:pre-wrap;background:#f5f5f5;padding:16px}summary{cursor:pointer;padding:10px}</style><h1>案例库 V3：独立失败 / 成功案例</h1><p>人工合成示例；保留自身输出，无标准答案、修正轨迹或成对比较。未运行模型实验。</p>'
    for target, conditions in previews.items():
        page += '<h2>' + target + '</h2>'
        for outcome, modules in conditions.items():
            for module, prompt in modules.items():
                page += '<details><summary>' + outcome + ' / ' + module + '</summary><pre>' + html.escape(prompt) + '</pre></details>'
    payloads['review.html'] = page
    for name, content in payloads.items():
        path = HERE / name
        if path.exists() and path.read_text(encoding='utf-8') != content:
            raise RuntimeError(f'Refusing to overwrite changed artifact: {path}')
    for name, content in payloads.items():
        path = HERE / name
        if not path.exists():
            path.write_text(content, encoding='utf-8')
    print(f'PASS: {len(failures)} failure cases, {len(successes)} independent success cases; 20 module prompt previews.')


if __name__ == '__main__':
    main()
