"""Operational recovery only; frozen run.py and all model inputs stay unchanged."""
import hashlib
import importlib.util
import json
import msvcrt
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("frozen_router_run", HERE / "run.py")
frozen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(frozen)
from openai import APIConnectionError, APIStatusError, APITimeoutError


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_once(path, value):
    """Retry publication of the SAME bytes, never rerun inference for a file lock."""
    if path.exists():
        raise FileExistsError(path)
    temp = path.with_suffix('.partial')
    if temp.exists():
        evidence = HERE / 'interruption_evidence'
        evidence.mkdir(exist_ok=True)
        backup = evidence / (str(time.time_ns()) + '_' + temp.name)
        backup.write_bytes(temp.read_bytes())
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
    for attempt in range(20):
        try:
            if path.exists():
                raise FileExistsError(path)
            temp.replace(path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)


def main():
    protocol, tasks, library, gold = frozen.prepare()
    protocol = json.loads(json.dumps(protocol))
    if frozen.read(frozen.MANIFEST) != protocol:
        raise SystemExit('Frozen inputs or decisions changed.')
    manifest_hash = digest(frozen.MANIFEST)
    tags = json.load(urlopen('http://127.0.0.1:11434/api/tags', timeout=5))['models']
    assert any(r['name'] == frozen.MODEL and r['digest'] == frozen.DIGEST for r in tags)
    cfg = frozen.build_config(str(frozen.CFG))
    assert cfg.llm.model_name == frozen.MODEL and cfg.llm.temperature == 0
    assert cfg.llm.base_url == 'http://127.0.0.1:11434/v1'
    out = HERE / 'results'
    out.mkdir(exist_ok=True)
    with (out / 'runner.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        existing = {p.name: digest(p) for p in out.glob('*.json')}
        journal = HERE / 'interruption_evidence' / 'recovery_events.jsonl'
        journal.parent.mkdir(exist_ok=True)

        def event(kind, **data):
            with journal.open('a', encoding='utf8') as stream:
                stream.write(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),
                    kind=kind, **data), ensure_ascii=False) + '\n')

        event('start', protocol_sha256=manifest_hash, recovery_runner_sha256=digest(Path(__file__)),
              existing_sha256=existing, policy='two passes; defer request errors; no error counted as result')
        client = frozen.Client(cfg.llm, out / 'requests.jsonl')
        schedule = []
        for split in ('dev', 'test'):
            for task_id in protocol[split]:
                arms = list(frozen.ARMS_ALL)
                random.Random('20261212:' + task_id).shuffle(arms)
                schedule.extend((split, task_id, arm) for arm in arms)
        for pass_number in (1, 2):
            pending = []
            for split, task_id, arm in schedule:
                dest = out / f'{task_id}.{arm}.json'
                if dest.exists():
                    row = frozen.read(dest)
                    assert row['protocol_sha256'] == manifest_hash
                    assert (row['split'], row['id'], row['arm']) == (split, task_id, arm)
                    continue
                client.logs = []
                client.episode_key = f'{task_id}:{arm}'
                try:
                    result = frozen.solve(client, tasks[task_id], protocol['routes'][task_id], arm, library)
                except (APIConnectionError, APITimeoutError, APIStatusError) as exc:
                    if isinstance(exc, APIStatusError) and exc.status_code < 500 and exc.status_code != 429:
                        raise
                    event('request_error', episode_key=client.episode_key, pass_number=pass_number,
                          error=f'{type(exc).__name__}: {exc}', request_count=len(client.logs))
                    pending.append((split, task_id, arm))
                    print('DEFERRED', client.episode_key, type(exc).__name__, flush=True)
                    continue
                save_once(dest, dict(id=task_id, arm=arm, split=split, protocol_sha256=manifest_hash,
                    success=frozen.bfcl_ast_success({'gold_match':gold[task_id]}, result['calls']),
                    request_count=len(client.logs),
                    tokens=sum((r.get('usage') or {}).get('total_tokens', 0) for r in client.logs),
                    truncated=sum(r.get('finish_reason') == 'length' for r in client.logs),
                    seconds=sum(r['elapsed_seconds'] for r in client.logs), **result))
                print('SAVED', split, task_id, arm, flush=True)
            schedule = pending
            if not schedule:
                break
        assert digest(frozen.MANIFEST) == manifest_hash
        assert all(digest(out / name) == old_hash for name, old_hash in existing.items())
        current, *_ = frozen.prepare()
        assert json.loads(json.dumps(current)) == protocol
        count = len(list(out.glob('*.json')))
        event('finished', saved=count, expected=660, pending=schedule, existing_unchanged=True,
              frozen_check_passed=True)
        print(f'Finished recovery: {count}/660 saved; {len(schedule)} unresolved.', flush=True)
        return 0 if count == 660 and not schedule else 2


if __name__ == '__main__':
    raise SystemExit(main())
