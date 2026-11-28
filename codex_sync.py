#!/usr/bin/env python3
"""Experimental, offline, single-thread Codex rollout transfer. Python 3.9+."""
import argparse
import contextlib
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

VERSION = '0.1.0'
FORMAT = 'codex-sync-poc/1'
ROOT = '__CODEX_SYNC_PROJECT_ROOT__'
MAX_BYTES = 64 * 1024 * 1024


class SyncError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise SyncError(message)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def path_style(value):
    return PureWindowsPath if PureWindowsPath(value).drive else PurePosixPath


def map_path(value, source, target):
    """Map only complete path components, with source-platform case semantics."""
    if not isinstance(value, str):
        return value
    style = path_style(source)
    try:
        relative = style(value).relative_to(style(source))
    except ValueError:
        return value
    parts = relative.parts
    if target == ROOT:
        return ROOT + ('/' + '/'.join(parts) if parts else '')
    return str(path_style(target)(target).joinpath(*parts))


def map_tree(value, source, target):
    if isinstance(value, str):
        return map_path(value, source, target)
    if isinstance(value, list):
        return [map_tree(v, source, target) for v in value]
    if isinstance(value, dict):
        return {k: map_tree(v, source, target) for k, v in value.items()}
    return value


def mapped(records, source, target):
    result = copy.deepcopy(records)
    for record in result:
        payload = record['payload']
        if record['type'] == 'session_meta':
            keys = ('cwd', 'runtime_workspace_roots')
        elif record['type'] == 'turn_context':
            keys = ('cwd', 'runtime_workspace_roots', 'sandbox_policy',
                    'file_system_sandbox_policy', 'permission_profile')
        else:
            keys = ()
        for key in keys:
            if key in payload:
                payload[key] = map_tree(payload[key], source, target)
    # Historical messages, tool arguments, world_state and tool results are evidence:
    # never global-search-and-replace them. Resume explicitly supplies the new cwd.
    return result


def stable_read(path):
    require(path.is_file() and not path.is_symlink(), 'Expected a regular, non-symlink file: ' + str(path))
    before = path.stat()
    require(before.st_size <= MAX_BYTES, 'PoC file size limit is 64 MiB.')
    data = path.read_bytes()
    after = path.stat()
    require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
            'File changed while reading; stop Codex writers and retry.')
    return data


def thread_id(value):
    try:
        require(str(uuid.UUID(value)) == value, 'Thread ID must be a canonical UUID.')
    except (ValueError, TypeError, AttributeError):
        raise SyncError('Thread ID must be a canonical UUID.')
    return value


def validate_records(records, expected=None):
    require(isinstance(records, list) and len(records) > 1, 'Empty or incomplete rollout.')
    require(all(isinstance(r, dict) and isinstance(r.get('payload'), dict)
                and isinstance(r.get('type'), str) for r in records), 'Invalid rollout record.')
    require(records[0]['type'] == 'session_meta', 'Rollout must start with session_meta.')
    meta = records[0]['payload']
    tid = thread_id(meta.get('id'))
    require(expected is None or expected == tid, 'Thread ID mismatch.')
    require(isinstance(meta.get('cwd'), str) and meta['cwd'], 'Missing project cwd.')
    mode = meta.get('history_mode', 'legacy')
    require(mode in ('legacy', 'paginated'), 'Unsupported history mode: ' + str(mode))
    require(not any(meta.get(k) for k in ('parent_thread_id', 'forked_from_id', 'attached_thread_parent_id')),
            'PoC supports standalone root threads only, not forks/subagents/attached threads.')
    require(meta.get('source') in ('cli', 'vscode', 'exec'), 'Unsupported thread source for this PoC.')
    require(meta.get('thread_source') in (None, 'user'), 'Only user-created threads are supported.')
    require(sum(r['type'] == 'session_meta' for r in records) == 1, 'Multiple session_meta records are unsupported.')
    if mode == 'paginated':
        ordinals = [r.get('ordinal') for r in records]
        require(all(type(n) is int and n >= 0 for n in ordinals), 'Missing/invalid paginated ordinal.')
        require(all(a < b for a, b in zip(ordinals, ordinals[1:])), 'Non-increasing paginated ordinals.')
    active = set()
    for r in records:
        p = r['payload']
        if r['type'] == 'event_msg':
            if p.get('type') == 'task_started':
                active.add(p.get('turn_id', 'legacy'))
            elif p.get('type') in ('task_complete', 'turn_aborted'):
                active.discard(p.get('turn_id', 'legacy'))
    require(not active, 'Thread contains an unfinished turn; finish/stop it in Codex before exporting.')
    return meta


def read_rollout(path, expected=None):
    data = stable_read(path)
    require(data.endswith(b'\n'), 'Rollout has a partial final line.')
    try:
        records = [json.loads(line) for line in data.decode('utf-8').splitlines() if line.strip()]
    except (UnicodeError, ValueError) as exc:
        raise SyncError('Invalid rollout JSONL: ' + str(exc))
    validate_records(records, expected)
    return records, data


def find_rollout(home, tid):
    thread_id(tid)
    matches = []
    for directory in ('sessions', 'archived_sessions'):
        root = home / directory
        if root.exists():
            matches.extend(root.rglob('*' + tid + '.jsonl'))
    require(len(matches) <= 1, 'Multiple rollouts found for the same thread; resolve manually.')
    if matches:
        path = matches[0]
        require(path.resolve().is_relative_to(home.resolve()), 'Rollout escapes CODEX_HOME.')
        require('archived_sessions' not in path.relative_to(home).parts, 'Unarchive the thread in Codex first.')
        return path
    return None


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.is_symlink(), 'Refusing to replace a symlink.')
    fd, temporary = tempfile.mkstemp(prefix='.codex-sync-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextlib.contextmanager
def sync_lock(home):
    home.mkdir(parents=True, exist_ok=True)
    lock = home / '.codex-sync-poc.lock'
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise SyncError('Another sync operation or stale lock exists: ' + str(lock))
    try:
        os.write(fd, str(os.getpid()).encode('ascii'))
        os.close(fd)
        yield
    finally:
        lock.unlink()


def export_snapshot(home, tid, project, output):
    require(not output.exists(), 'Snapshot output already exists; choose a new filename.')
    path = find_rollout(home, tid)
    require(path is not None, 'Thread not found.')
    records, _ = read_rollout(path, tid)
    meta = records[0]['payload']
    require(map_path(meta['cwd'], project, ROOT) == ROOT, 'Thread cwd does not match the explicitly selected project.')
    for root in meta.get('runtime_workspace_roots', [meta['cwd']]):
        require(map_path(root, project, ROOT).startswith(ROOT), 'Multiple unrelated workspace roots are unsupported.')
    body = {'format': FORMAT, 'thread_id': tid, 'source_project': meta['cwd'],
            'source_platform': sys.platform, 'cli_version': meta.get('cli_version'),
            'records': mapped(records, meta['cwd'], ROOT)}
    snapshot = {**body, 'sha256': digest(body)}
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive create prevents accidentally overwriting another snapshot.
    with output.open('xb') as stream:
        stream.write(encoded(snapshot) + b'\n')
    return {'snapshot': str(output), 'thread_id': tid, 'records': len(records),
            'sha256': snapshot['sha256'], 'encrypted': False}


def load_snapshot(path):
    try:
        snap = json.loads(stable_read(path))
    except (UnicodeError, ValueError) as exc:
        raise SyncError('Invalid snapshot JSON: ' + str(exc))
    require(isinstance(snap, dict) and snap.get('format') == FORMAT, 'Unsupported snapshot format.')
    require(set(snap) == {'format', 'thread_id', 'source_project', 'source_platform', 'cli_version', 'records', 'sha256'},
            'Unexpected snapshot fields.')
    require(digest({k: v for k, v in snap.items() if k != 'sha256'}) == snap['sha256'], 'Snapshot checksum mismatch.')
    meta = validate_records(snap['records'], snap['thread_id'])
    require(meta['cwd'] == ROOT, 'Snapshot project mapping is invalid.')
    return snap


def plan_import(home, snapshot, project):
    require(project.is_dir(), 'Target project must be an existing local directory.')
    snap = load_snapshot(snapshot)
    path = find_rollout(home, snap['thread_id'])
    local, raw = ([], b'') if path is None else read_rollout(path, snap['thread_id'])
    if local:
        require(map_path(local[0]['payload']['cwd'], str(project), ROOT) == ROOT,
                'Existing thread belongs to another project; refusing to relocate it.')
    normalized = mapped(local, str(project), ROOT)
    incoming = snap['records']
    common = 0
    for left, right in zip(normalized, incoming):
        if left != right:
            break
        common += 1
    if not local:
        action = 'create'
    elif common == len(local) == len(incoming):
        action = 'unchanged'
    elif common == len(local):
        action = 'fast_forward'
    elif common == len(incoming):
        action = 'stale'
    else:
        action = 'conflict'
    if path is None:
        # Codex scans rollout-*.jsonl; the date is derived only from validated metadata.
        from datetime import datetime
        try:
            stamp = datetime.fromisoformat(incoming[0]['payload']['timestamp'].replace('Z', '+00:00'))
        except (KeyError, ValueError, TypeError):
            raise SyncError('Invalid session timestamp.')
        path = home / 'sessions' / stamp.strftime('%Y/%m/%d') / (
            'rollout-' + stamp.strftime('%Y-%m-%dT%H-%M-%S-') + snap['thread_id'] + '.jsonl')
    require(path.resolve().is_relative_to(home.resolve()), 'Target path escapes CODEX_HOME.')
    plan = {'action': action, 'thread_id': snap['thread_id'], 'source_project': snap['source_project'],
            'target_project': str(project), 'target': str(path), 'local_records': len(local),
            'incoming_records': len(incoming), 'common_records': common,
            'snapshot_sha256': snap['sha256'], 'local_sha256': hashlib.sha256(raw).hexdigest()}
    plan['plan_sha256'] = digest(plan)
    return plan, snap, raw


def apply_import(home, snapshot, project, expected):
    with sync_lock(home):
        plan, snap, original = plan_import(home, snapshot, project)
        require(plan['plan_sha256'] == expected, 'Preview changed; run import preview again before applying.')
        require(plan['action'] != 'conflict', 'Divergent histories. Both local rollout and incoming snapshot are preserved.')
        if plan['action'] in ('unchanged', 'stale'):
            return {**plan, 'applied': False}
        path = Path(plan['target'])
        backup = None
        if original:
            backup = home / 'codex-sync-backups' / (time.strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex) / path.name
            atomic_write(backup, original)
        # Recheck after backup. The separate --closed assertion is still required:
        # our lock coordinates sync processes, not a running Codex process.
        require((stable_read(path) if path.exists() else b'') == original, 'Local rollout changed before write.')
        data = b''.join(encoded(r) + b'\n' for r in mapped(snap['records'], ROOT, str(project)))
        atomic_write(path, data)
        return {**plan, 'applied': True, 'backup': str(backup) if backup else None,
                'next': 'Run verify with Codex closed; then check the desktop UI.'}


class AppServer:
    """Bounded JSON-RPC over stdio. Never sends turn/start or approves tools."""
    def __init__(self, home, executable='codex'):
        self.home, self.executable = home, executable

    def __enter__(self):
        exe = shutil.which(self.executable)
        require(exe is not None, 'Codex executable not found; use --codex with its path.')
        self.errors = tempfile.TemporaryFile()
        self.proc = subprocess.Popen([exe, 'app-server', '--stdio'],
                                     env={**os.environ, 'CODEX_HOME': str(self.home)},
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors,
                                     text=True, encoding='utf-8', errors='strict')
        self.q, self.counter = queue.Queue(), 0
        def read():
            try:
                for line in self.proc.stdout:
                    self.q.put(json.loads(line))
            except Exception as exc:
                self.q.put({'reader_error': str(exc)})
            finally:
                self.q.put({'reader_error': 'App Server closed stdout.'})
        threading.Thread(target=read, daemon=True).start()
        try:
            self.call('initialize', {'clientInfo': {'name': 'codex_sync_poc', 'version': VERSION},
                                     'capabilities': {'experimentalApi': True}})
            self.send({'method': 'initialized'})
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def send(self, value):
        self.proc.stdin.write(json.dumps(value) + '\n')
        self.proc.stdin.flush()

    def call(self, method, params):
        self.counter += 1
        request_id = self.counter
        self.send({'id': request_id, 'method': method, 'params': params})
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                response = self.q.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            require('reader_error' not in response, response.get('reader_error', 'Reader error'))
            if 'method' in response and 'id' in response:
                self.send({'id': response['id'], 'error': {'code': -32601, 'message': 'PoC never approves tools or prompts.'}})
            elif response.get('id') == request_id:
                require('error' not in response, method + ': ' + json.dumps(response.get('error')))
                return response['result']
        raise SyncError('App Server timeout: ' + method)

    def pages(self, method, params):
        result, cursor, seen = [], None, set()
        while True:
            page = self.call(method, {**params, 'limit': 100, **({'cursor': cursor} if cursor else {})})
            result.extend(page['data'])
            cursor = page.get('nextCursor')
            if not cursor:
                return result
            require(cursor not in seen, 'Repeated pagination cursor.')
            seen.add(cursor)

    def __exit__(self, *_):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.errors.close()


def verify(home, tid, project, executable='codex'):
    path = find_rollout(home, tid)
    require(path is not None, 'Thread not found.')
    records, raw = read_rollout(path, tid)
    require(map_path(records[0]['payload']['cwd'], str(project), ROOT) == ROOT, 'Target project does not match rollout cwd.')
    with sync_lock(home):
        backup = home / 'codex-sync-backups' / ('verify-' + uuid.uuid4().hex) / path.name
        atomic_write(backup, raw)
        with AppServer(home, executable) as server:
            # path is explicitly experimental; keep this adapter isolated.
            resumed = server.call('thread/resume', {'threadId': tid, 'path': str(path),
                                                   'cwd': str(project), 'excludeTurns': True})
            require(resumed['thread']['id'] == tid, 'Codex resumed a different thread.')
            require(map_path(resumed['cwd'], str(project), ROOT) == ROOT, 'Codex resumed with an unexpected cwd.')
            visible = server.pages('thread/list', {'cwd': str(project)})
            require(any(t['id'] == tid for t in visible), 'Thread is absent from App Server list.')
            turns = server.pages('thread/turns/list', {'threadId': tid})
            expected_turns = {r['payload']['turn_id'] for r in records if r['type'] == 'event_msg'
                              and r['payload'].get('type') == 'task_complete' and 'turn_id' in r['payload']}
            require(expected_turns <= {t['id'] for t in turns}, 'Codex did not reconstruct all completed turns.')
            items = server.pages('thread/items/list', {'threadId': tid})
            expected_items = {r['payload']['item']['id'] for r in records if r['type'] == 'event_msg'
                              and r['payload'].get('type') == 'item_completed'}
            require(expected_items <= {i['item']['id'] for i in items}, 'Codex did not reconstruct all completed items.')
            actual_items = {i['item']['id']: i['item'] for i in items}
            checked_messages = 0
            for r in records:
                if r['type'] != 'event_msg' or r['payload'].get('type') != 'item_completed':
                    continue
                item = r['payload']['item']
                if item.get('type') not in ('UserMessage', 'AgentMessage'):
                    continue
                expected_text = ''.join(c['text'] for c in item.get('content', []) if 'text' in c)
                actual = actual_items[item['id']]
                actual_text = actual.get('text') if item['type'] == 'AgentMessage' else ''.join(
                    c['text'] for c in actual.get('content', []) if 'text' in c)
                require(expected_text == actual_text, 'Reconstructed message text differs: ' + item['id'])
                checked_messages += 1
            return {'thread_id': tid, 'app_server_resume': True, 'app_server_list': True,
                    'turns': len(turns), 'items': len(items), 'message_texts_checked': checked_messages, 'cwd': resumed['cwd'],
                    'backup': str(backup), 'desktop_verified': False,
                    'note': 'Resume may append thread settings and update local indexes. No model turn was started.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version=VERSION)
    commands = parser.add_subparsers(dest='command', required=True)
    for command in ('doctor', 'list', 'export', 'import', 'inspect', 'verify'):
        p = commands.add_parser(command)
        if command != 'inspect':
            p.add_argument('--home', type=Path, default=Path(os.environ.get('CODEX_HOME', str(Path.home() / '.codex'))))
        if command in ('doctor', 'verify'):
            p.add_argument('--codex', default='codex')
        if command in ('export', 'verify'):
            p.add_argument('--thread', required=True)
        if command in ('export', 'import', 'verify'):
            p.add_argument('--project', required=True)
        if command == 'export':
            p.add_argument('--out', type=Path, required=True)
        if command in ('inspect', 'import'):
            p.add_argument('snapshot', type=Path)
        if command == 'import':
            p.add_argument('--apply', action='store_true')
            p.add_argument('--expect', help='plan_sha256 from the immediately preceding preview')
        if command in ('export', 'import', 'verify'):
            p.add_argument('--closed', action='store_true', help='Assert Codex desktop, CLI and other writers are stopped on this host')
    args = parser.parse_args(argv)
    if hasattr(args, 'home'):
        args.home = args.home.expanduser().resolve()
    if args.command == 'doctor':
        exe = shutil.which(args.codex)
        version = None
        if exe:
            proc = subprocess.run([exe, '--version'], capture_output=True, text=True, encoding='utf-8', timeout=15)
            version = proc.stdout.strip()
        return {'python': sys.version.split()[0], 'platform': sys.platform, 'codex': exe,
                'codex_version': version, 'home': str(args.home),
                'home_exists': args.home.is_dir(), 'desktop_verified': False}
    if args.command == 'list':
        result = []
        for path in sorted((args.home / 'sessions').rglob('rollout-*.jsonl')):
            if path.is_symlink() or not path.resolve().is_relative_to(args.home):
                continue
            try:
                with path.open(encoding='utf-8') as stream:
                    row = json.loads(stream.readline(MAX_BYTES))
                if row.get('type') == 'session_meta':
                    meta = row['payload']
                    result.append({k: meta.get(k) for k in ('id', 'cwd', 'history_mode', 'cli_version')})
            except (OSError, ValueError, KeyError):
                continue
        return result
    if args.command == 'inspect':
        snap = load_snapshot(args.snapshot)
        return {k: v for k, v in snap.items() if k != 'records'} | {'records': len(snap['records'])}
    if args.command == 'export':
        require(args.closed, 'Finish the turn and close Codex writers; then pass --closed.')
        return export_snapshot(args.home, args.thread, args.project, args.out.resolve())
    project = Path(args.project).expanduser().resolve()
    require(project.is_dir(), 'Target project must be an existing directory.')
    if args.command == 'import':
        if args.apply:
            require(args.closed and args.expect, 'Apply requires --closed and --expect from a preview.')
            return apply_import(args.home, args.snapshot, project, args.expect)
        return plan_import(args.home, args.snapshot, project)[0]
    require(args.closed, 'Verify starts App Server; close all other Codex processes and pass --closed.')
    return verify(args.home, args.thread, project, args.codex)


if __name__ == '__main__':
    # UTF-8 JSON works with PowerShell and POSIX terminals, including CJK paths.
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (SyncError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
