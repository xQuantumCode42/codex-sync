import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

import codex_sync as sync


def turn_records(tid, turn, text):
    return [
        {'type': 'event_msg', 'payload': {'type': 'task_started', 'turn_id': turn, 'model_context_window': 200000}},
        {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': text}]}},
        {'type': 'event_msg', 'payload': {'type': 'item_completed', 'thread_id': tid, 'turn_id': turn,
            'item': {'type': 'UserMessage', 'id': 'user-' + turn, 'content': [{'type': 'text', 'text': text, 'text_elements': []}]}}},
        {'type': 'response_item', 'payload': {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'Remembered: ' + text}]}},
        {'type': 'event_msg', 'payload': {'type': 'item_completed', 'thread_id': tid, 'turn_id': turn,
            'item': {'type': 'AgentMessage', 'id': 'agent-' + turn, 'content': [{'type': 'Text', 'text': 'Remembered: ' + text}], 'phase': 'final_answer'}}},
        {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': turn, 'last_agent_message': 'Remembered: ' + text}},
    ]


def fixture(tid, project):
    records = [{'type': 'session_meta', 'payload': {
        'id': tid, 'timestamp': '2026-11-28T12:00:00.000Z', 'cwd': str(project),
        'runtime_workspace_roots': [str(project)], 'originator': 'codex_cli_rs',
        'cli_version': '0.171.0-alpha.13.2', 'source': 'cli', 'thread_source': 'user',
        'model_provider': 'openai', 'history_mode': 'paginated',
        'base_instructions': {'text': 'You are a coding assistant.'}}}]
    records += turn_records(tid, 'turn-a', 'orchid-47')
    return numbered(records)


def numbered(records, start=0):
    return [{'timestamp': '2026-11-28T12:00:00.000Z', 'ordinal': i, **r}
            for i, r in enumerate(records, start=start)]


def write_rollout(home, tid, records):
    path = home / 'sessions/2026/11/28' / ('rollout-2026-11-28T12-00-00-' + tid + '.jsonl')
    sync.atomic_write(path, b''.join(sync.encoded(r) + b'\n' for r in records))
    return path


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='codex-sync-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.a, self.b = self.root / 'home-a', self.root / 'home-b'
        self.pa, self.pb = self.root / 'project-a', self.root / 'project-b'
        self.pa.mkdir(); self.pb.mkdir()
        self.tid = str(uuid.uuid4())
        self.path = write_rollout(self.a, self.tid, fixture(self.tid, self.pa))
        self.snap = self.root / 'a.snapshot.json'
        sync.export_snapshot(self.a, self.tid, str(self.pa), self.snap)

    def apply_to(self, home, snapshot, project):
        plan, _, _ = sync.plan_import(home, snapshot, project)
        return sync.apply_import(home, snapshot, project, plan['plan_sha256'])

    def append_turn(self, home, turn, text):
        path = sync.find_rollout(home, self.tid)
        records, _ = sync.read_rollout(path)
        records += numbered(turn_records(self.tid, turn, text), records[-1]['ordinal'] + 1)
        sync.atomic_write(path, b''.join(sync.encoded(r) + b'\n' for r in records))

    def test_roundtrip_idempotency_stale_and_backup(self):
        initial = self.path.read_bytes()
        result = self.apply_to(self.b, self.snap, self.pb)
        self.assertEqual(result['action'], 'create')
        self.assertEqual(self.apply_to(self.b, self.snap, self.pb)['action'], 'unchanged')
        self.append_turn(self.b, 'turn-b', 'B added a turn')
        back = self.root / 'b.snapshot.json'
        sync.export_snapshot(self.b, self.tid, str(self.pb), back)
        result = self.apply_to(self.a, back, self.pa)
        self.assertEqual(result['action'], 'fast_forward')
        self.assertEqual(Path(result['backup']).read_bytes(), initial)
        records, _ = sync.read_rollout(self.path)
        self.assertEqual(records[0]['payload']['cwd'], str(self.pa))
        self.assertEqual(len(records), 13)
        self.assertEqual(self.apply_to(self.a, back, self.pa)['action'], 'unchanged')
        before = self.path.read_bytes()
        self.assertEqual(self.apply_to(self.a, self.snap, self.pa)['action'], 'stale')
        self.assertEqual(self.path.read_bytes(), before)

    def test_divergent_branches_preserved(self):
        self.apply_to(self.b, self.snap, self.pb)
        self.append_turn(self.a, 'turn-offline-a', 'branch A')
        self.append_turn(self.b, 'turn-offline-b', 'branch B')
        back = self.root / 'branch-b.snapshot.json'
        sync.export_snapshot(self.b, self.tid, str(self.pb), back)
        original = self.path.read_bytes()
        with self.assertRaisesRegex(sync.SyncError, 'Divergent'):
            self.apply_to(self.a, back, self.pa)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertTrue(back.exists())

    def test_changed_local_after_preview_is_rejected(self):
        self.apply_to(self.b, self.snap, self.pb)
        self.append_turn(self.b, 'turn-b', 'B')
        back = self.root / 'back.snapshot.json'
        sync.export_snapshot(self.b, self.tid, str(self.pb), back)
        plan, _, _ = sync.plan_import(self.a, back, self.pa)
        self.append_turn(self.a, 'turn-a2', 'A')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(sync.SyncError, 'Preview changed'):
            sync.apply_import(self.a, back, self.pa, plan['plan_sha256'])
        self.assertEqual(before, self.path.read_bytes())

    def test_corrupted_snapshot_fails_without_writes(self):
        snap = json.loads(self.snap.read_bytes())
        snap['records'][0]['payload']['id'] = str(uuid.uuid4())
        self.snap.write_bytes(sync.encoded(snap))
        with self.assertRaisesRegex(sync.SyncError, 'checksum'):
            sync.plan_import(self.b, self.snap, self.pb)
        self.assertFalse(self.b.exists())

    def test_cross_platform_path_mapping_preserves_messages(self):
        records = fixture(self.tid, r'C:\Work\Orchid')
        records.append({'type': 'turn_context', 'payload': {
            'cwd': r'C:\Work\Orchid', 'sandbox_policy': {'writable_roots': [r'C:\Work\Orchid\src']}}})
        text = r'Historical command used C:\Work\Orchid\src'
        records[2]['payload']['content'][0]['text'] = text
        canonical = sync.mapped(records, r'C:\Work\Orchid', sync.ROOT)
        linux = sync.mapped(canonical, sync.ROOT, '/home/test/orchid')
        self.assertEqual(linux[0]['payload']['cwd'], '/home/test/orchid')
        self.assertEqual(linux[-1]['payload']['sandbox_policy']['writable_roots'], ['/home/test/orchid/src'])
        self.assertEqual(linux[2]['payload']['content'][0]['text'], text)
        self.assertEqual(sync.mapped(linux, '/home/test/orchid', sync.ROOT), canonical)
        self.assertEqual(sync.map_path(r'C:\WORK\Orchid\src', r'C:\Work\Orchid', '/repo'), '/repo/src')
        self.assertEqual(sync.map_path('/Repo/src', '/repo', sync.ROOT), '/Repo/src')
        self.assertEqual(sync.map_path('/repo-other/file', '/repo', sync.ROOT), '/repo-other/file')

    def test_only_selected_project_is_exported(self):
        other = str(uuid.uuid4())
        records = fixture(other, '/private/project-y')
        records[2]['payload']['content'][0]['text'] = 'SECRET_PROJECT_Y'
        write_rollout(self.a, other, records)
        data = self.snap.read_text(encoding='utf-8')
        self.assertNotIn(other, data)
        self.assertNotIn('SECRET_PROJECT_Y', data)
        with self.assertRaisesRegex(sync.SyncError, 'selected project'):
            sync.export_snapshot(self.a, self.tid, '/wrong-project', self.root / 'bad.json')

    def test_incomplete_turn_and_partial_record_are_rejected(self):
        records, _ = sync.read_rollout(self.path)
        records.pop()
        write_rollout(self.a, self.tid, records)
        with self.assertRaisesRegex(sync.SyncError, 'unfinished turn'):
            sync.read_rollout(self.path)
        self.path.write_bytes(b'{"payload":')
        with self.assertRaisesRegex(sync.SyncError, 'partial final line'):
            sync.read_rollout(self.path)

    def test_unknown_mode_and_missing_ordinals_rejected(self):
        records = fixture(self.tid, self.pa)
        records[0]['payload']['history_mode'] = 'future-format'
        with self.assertRaisesRegex(sync.SyncError, 'Unsupported history'):
            sync.validate_records(records)
        records[0]['payload']['history_mode'] = 'paginated'
        records[-1].pop('ordinal')
        with self.assertRaisesRegex(sync.SyncError, 'ordinal'):
            sync.validate_records(records)

    def test_invalid_id_and_missing_project_rejected(self):
        with self.assertRaisesRegex(sync.SyncError, 'canonical UUID'):
            sync.find_rollout(self.a, '../../escape')
        with self.assertRaisesRegex(sync.SyncError, 'existing local directory'):
            sync.plan_import(self.b, self.snap, self.root / 'missing')

    def test_preview_does_not_write_and_apply_requires_assertion(self):
        plan, _, _ = sync.plan_import(self.b, self.snap, self.pb)
        self.assertEqual(plan['action'], 'create')
        self.assertFalse(self.b.exists())
        with self.assertRaisesRegex(sync.SyncError, '--closed'):
            sync.main(['import', str(self.snap), '--home', str(self.b), '--project', str(self.pb), '--apply'])

    def test_replace_failure_preserves_old_rollout(self):
        self.apply_to(self.b, self.snap, self.pb)
        self.append_turn(self.b, 'turn-b', 'B')
        back = self.root / 'back.snapshot.json'
        sync.export_snapshot(self.b, self.tid, str(self.pb), back)
        original = self.path.read_bytes()
        real_replace = os.replace
        def failing_replace(src, dest):
            if Path(dest) == self.path:
                raise OSError('simulated disk error')
            return real_replace(src, dest)
        with patch('codex_sync.os.replace', side_effect=failing_replace):
            with self.assertRaisesRegex(OSError, 'simulated disk error'):
                self.apply_to(self.a, back, self.pa)
        self.assertEqual(original, self.path.read_bytes())
        self.assertEqual(next((self.a / 'codex-sync-backups').rglob('*.jsonl')).read_bytes(), original)

    @unittest.skipUnless(os.environ.get('CODEX_SYNC_INTEGRATION') == '1', 'Set CODEX_SYNC_INTEGRATION=1 to run real App Server in isolated homes')
    def test_real_app_server_roundtrip_and_reopen(self):
        # Both homes are synthetic; no user auth, config or conversations are copied.
        a = sync.verify(self.a, self.tid, self.pa)
        self.assertEqual((a['turns'], a['items']), (1, 2))
        self.assertEqual(a['message_texts_checked'], 2)
        snap = self.root / 'a-verified.snapshot.json'
        sync.export_snapshot(self.a, self.tid, str(self.pa), snap)
        self.apply_to(self.b, snap, self.pb)
        b = sync.verify(self.b, self.tid, self.pb)
        self.assertEqual((b['turns'], b['items']), (1, 2))
        self.append_turn(self.b, 'turn-b', 'B added a turn')
        back = self.root / 'back.snapshot.json'
        sync.export_snapshot(self.b, self.tid, str(self.pb), back)
        self.assertEqual(self.apply_to(self.a, back, self.pa)['action'], 'fast_forward')
        a = sync.verify(self.a, self.tid, self.pa)
        self.assertEqual((a['turns'], a['items']), (2, 4))
        self.assertEqual(a['message_texts_checked'], 4)
        reopened = sync.verify(self.a, self.tid, self.pa)
        self.assertEqual((reopened['turns'], reopened['items']), (2, 4))


if __name__ == '__main__':
    unittest.main()
