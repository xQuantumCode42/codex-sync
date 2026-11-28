"""Synthetic Windows -> Linux -> Windows transfer, without user conversations."""
import argparse
import json
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codex_sync as sync
from test_sync import fixture, numbered, turn_records, write_rollout


def run():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=['prepare', 'receive', 'finish'])
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--verify', action='store_true')
    args = p.parse_args()
    root = args.root.resolve()
    if args.stage == 'prepare':
        root.mkdir(parents=True, exist_ok=False)
        project = root / 'project-windows'
        project.mkdir()
        tid = str(uuid.uuid4())
        write_rollout(root / 'home-a', tid, fixture(tid, project))
        report = {'thread_id': tid, 'source_platform': sys.platform}
        if args.verify:
            report['verify_a'] = sync.verify(root / 'home-a', tid, project)
        report['export_a'] = sync.export_snapshot(root / 'home-a', tid, str(project), root / 'a.snapshot.json')
        sync.atomic_write(root / 'prepare.json', sync.encoded(report))
    elif args.stage == 'receive':
        project = root / 'project-linux'
        project.mkdir(exist_ok=True)
        plan, snap, _ = sync.plan_import(root / 'home-b', root / 'a.snapshot.json', project)
        report = {'receiver_platform': sys.platform,
                  'import_b': sync.apply_import(root / 'home-b', root / 'a.snapshot.json', project, plan['plan_sha256'])}
        tid = snap['thread_id']
        path = sync.find_rollout(root / 'home-b', tid)
        records, _ = sync.read_rollout(path)
        records += numbered(turn_records(tid, 'turn-linux', 'Linux says orchid-47 received'), records[-1]['ordinal'] + 1)
        sync.atomic_write(path, b''.join(sync.encoded(r) + b'\n' for r in records))
        report['export_b'] = sync.export_snapshot(root / 'home-b', tid, str(project), root / 'b.snapshot.json')
        sync.atomic_write(root / 'receive.json', sync.encoded(report))
    else:
        project = root / 'project-windows'
        plan, snap, _ = sync.plan_import(root / 'home-a', root / 'b.snapshot.json', project)
        report = {'return_platform': sys.platform,
                  'import_a': sync.apply_import(root / 'home-a', root / 'b.snapshot.json', project, plan['plan_sha256'])}
        sync.require(plan['action'] == 'fast_forward', 'Expected fast-forward.')
        if args.verify:
            report['verify_a'] = sync.verify(root / 'home-a', snap['thread_id'], project)
            sync.require(report['verify_a']['turns'] == 2 and report['verify_a']['items'] == 4,
                         'Expected two turns and four items.')
        sync.atomic_write(root / 'finish.json', sync.encoded(report))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    run()
