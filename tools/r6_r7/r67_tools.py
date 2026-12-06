"""Isolated delivery tools, never an alternate production dispatcher.

prepare is the only initializer. start/collect require its fresh token-guarded DB.
No imports of workbench modules occur until a new target and empty DB are created.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import uuid
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler

PACKAGE_ID = 'REQ004_R6_R7_ISOLATED_V1'
MARKER = '_r6_r7_isolation.json'
GUARD = 'r6_r7_isolation_guard'
SIDECARS = ('', '-wal', '-shm', '-journal', '.migration.lock', '.service.lock')


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def reject_links(path, *, regular=False):
    for item in (path, *path.parents):
        if os.path.lexists(item):
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('Links/reparse points are refused: ' + str(item))
    if regular:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Expected a non-linked regular file: ' + str(path))


def safe_relative(value):
    if not isinstance(value, str) or '\\' in value or ':' in value:
        raise ValueError('Manifest paths must be relative forward-slash paths')
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(p in ('', '.', '..') for p in value.split('/')):
        raise ValueError('Invalid manifest path')
    if any(p.lower() in ('.git', '.codex', '.grok', '__pycache__') for p in path.parts):
        raise ValueError('Private/generated directory is forbidden in package')
    name = path.name.lower()
    if (name in ('auth.json', 'credentials.json', 'config.toml', '.env')
            or name.endswith(('.db', '.db-wal', '.db-shm', '.sqlite', '.sqlite3', '.exe', '.cmd', '.bat'))):
        raise ValueError('Database, private configuration, or CLI binary in package')
    return path


def source_files(root):
    found = set()
    for directory, subdirs, names in os.walk(root / 'source', followlinks=False):
        for name in subdirs:
            reject_links(Path(directory) / name)
        for name in names:
            path = Path(directory) / name
            reject_links(path, regular=True)
            found.add(path.relative_to(root).as_posix())
    return found


def package(value):
    root = Path(value).expanduser().absolute()
    reject_links(root)
    if root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError('PackageRoot must be a real directory')
    manifest_path = root / 'manifest.json'
    reject_links(manifest_path, regular=True)
    manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
    if (not isinstance(manifest,dict) or manifest.get('package_id') != PACKAGE_ID
            or not isinstance(manifest.get('files'), list)):
        raise ValueError('Wrong package identity or file manifest')
    files = {}
    for item in manifest['files']:
        if not isinstance(item,dict):
            raise ValueError('Manifest file entry must be an object')
        relative = str(safe_relative(item.get('path')))
        expected = item.get('sha256', '').lower()
        if relative in files or not re.fullmatch('[0-9a-f]{64}', expected):
            raise ValueError('Duplicate path or invalid hash in manifest')
        path = root / relative
        reject_links(path, regular=True)
        if digest(path) != expected:
            raise ValueError('Package hash mismatch: ' + relative)
        files[relative] = expected
    for required in ('source/web_chat.py', 'source/agent_bridge.py',
                     'source/workbench/storage/database_schema.py',
                     'source/workbench/adapters/parallel_policy.py'):
        if required not in files:
            raise ValueError('Incomplete source manifest: ' + required)
    if source_files(root) != {name for name in files if name.startswith('source/')}:
        raise ValueError('Source contains missing or unmanifested files')
    helper = Path(__file__).resolve()
    try:
        helper_relative = helper.relative_to(root).as_posix()
    except ValueError:
        raise ValueError('Run the helper from inside the verified package') from None
    if helper_relative not in files or digest(helper) != files[helper_relative]:
        raise ValueError('The running helper is not bound by the package manifest')
    return root, files, digest(manifest_path)


def target_path(value, *, new=False):
    raw = Path(value).expanduser()
    if not raw.is_absolute():
        raise ValueError('TargetRoot must be absolute')
    target = raw.absolute()
    allowed = (Path.home() / 'Documents' / 'Codex').resolve(strict=True)
    if (target.resolve(strict=False) != target or target.parent != allowed
            or not re.fullmatch(r'agent-lab-r6-r7-test-[A-Za-z0-9][A-Za-z0-9_-]{0,63}', target.name)):
        raise ValueError('Use a NEW direct child Documents/Codex/agent-lab-r6-r7-test-<id>')
    reject_links(target)
    if new and os.path.lexists(target):
        raise ValueError('Target already exists; preserve it and choose a new name')
    return target


def write_new(path, data):
    reject_links(path)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)


def validate_database_leaves(path):
    for suffix in SIDECARS:
        leaf = path.with_name(path.name + suffix)
        reject_links(leaf)
        if os.path.lexists(leaf):
            reject_links(leaf, regular=True)


def private_database(target, marker):
    path = target / 'runtime' / 'workbench.db'
    validate_database_leaves(path)
    reject_links(path, regular=True)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        if db.execute('PRAGMA user_version').fetchone()[0] != 4:
            raise ValueError('Private DB is not schema4; do not migrate it')
        if db.execute('SELECT token,package_id FROM ' + GUARD).fetchall() != [(marker['token'], PACKAGE_ID)]:
            raise ValueError('Private database guard mismatch; no repair attempted')
    return path


def prepared_target(value, files, manifest_sha):
    target = target_path(value)
    marker_file = target / MARKER
    reject_links(marker_file, regular=True)
    marker = json.loads(marker_file.read_text(encoding='utf-8-sig'))
    if (marker.get('package_id') != PACKAGE_ID or marker.get('target_root') != str(target)
            or marker.get('manifest_sha256') != manifest_sha):
        raise ValueError('Target marker does not match this package')
    for name in ('source', 'runtime', 'logs'):
        child = target / name
        reject_links(child)
        if not child.is_dir():
            raise ValueError('Missing private target directory')
    if source_files(target) != {name for name in files if name.startswith('source/')}:
        raise ValueError('Isolated source contains missing or unmanifested files')
    for relative, expected in files.items():
        if relative.startswith('source/'):
            path = target / relative
            reject_links(path, regular=True)
            if digest(path) != expected:
                raise ValueError('Isolated source changed: ' + relative)
    return target, marker, private_database(target, marker)


def port_available(port):
    if not 8800 <= port <= 8999 or port == 8877:
        raise ValueError('Use an isolated loopback port8800..8999 except8877')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', port))


def prepare(args, files, manifest_sha):
    target = target_path(args.target, new=True)
    port_available(args.port)
    target.mkdir()
    for name in ('source', 'runtime', 'logs'):
        (target / name).mkdir()
    (target / 'runtime' / 'temp').mkdir()
    marker = dict(package_id=PACKAGE_ID, target_root=str(target), token=uuid.uuid4().hex,
                  manifest_sha256=manifest_sha, prepared_at=datetime.now(timezone.utc).isoformat())
    write_new(target / MARKER, marker)
    for relative, expected in files.items():
        if not relative.startswith('source/'):
            continue
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        with (args.package / relative).open('rb') as source, destination.open('xb') as output:
            while chunk := source.read(1024 * 1024):
                output.write(chunk)
        if digest(destination) != expected:
            raise ValueError('Source copy verification failed; preserve partial target')
    db_path = target / 'runtime' / 'workbench.db'
    validate_database_leaves(db_path)
    with db_path.open('xb'):
        pass
    # Only this newly reserved empty leaf can reach the schema initializer.
    sys.path.insert(0, str(target / 'source'))
    from workbench.storage.database_schema import ensure_schema
    ensure_schema(db_path)
    with closing(sqlite3.connect(db_path)) as db:
        with db:
            db.execute('CREATE TABLE ' + GUARD + '(token TEXT NOT NULL, package_id TEXT NOT NULL)')
            db.execute('INSERT INTO ' + GUARD + ' VALUES (?,?)', (marker['token'], PACKAGE_ID))
            for aid, label, vendor in (('codex','Codex','OpenAI'), ('grok','Grok','xAI'),
                                       ('deepseek-harness','DeepSeek Harness','DeepSeek')):
                db.execute('INSERT INTO agents(agent_id,name,vendor,model,role,registered_at,last_seen) '
                           "VALUES (?,?,?,'local-cli','agent',datetime('now'),datetime('now'))", (aid,label,vendor))
            db.execute('INSERT INTO workbench_conversation_settings(conversation_id,working_directory,updated_at) '
                       "VALUES ('default',?,datetime('now'))", (str(target / 'source'),))
    private_database(target, marker)
    print('R67_PREPARE_OK=1')
    print('R67_TARGET=' + str(target))
    print('R67_PRIVATE_DB=' + str(db_path))
    print('Only reviewed package source and a new private DB are used; no main/old DB was imported or migrated.')


def child_environment(target, db_path, wait):
    env = os.environ.copy()
    for key in ('PYTHONPATH','PYTHONHOME','RUN_LIVE_AGENT_TESTS'):
        env.pop(key, None)
    env.update(AGENT_BRIDGE_DB=str(db_path), AGENT_R6_READONLY_PARALLEL='1',
               AGENT_R6_PARALLEL_WIDTH='2', AGENT_A4_DEADLINE='1', AGENT_A4_WAIT_SECONDS=wait,
               PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1',
               TEMP=str(target / 'runtime' / 'temp'), TMP=str(target / 'runtime' / 'temp'))
    return env


def installed_codex_candidates(environment):
    """One bounded read-only Appx metadata query; never an install/update command."""
    if os.name != 'nt':
        return []
    powershell = Path(environment.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    if not powershell.is_file():
        return []
    script = ("[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
              "@(Get-AppxPackage -Name 'OpenAI.Codex' -ErrorAction Stop | "
              "ForEach-Object { $_.InstallLocation }) | ConvertTo-Json -Compress")
    try:
        result = subprocess.run([str(powershell),'-NoProfile','-NonInteractive','-Command',script],
                                env=environment,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12)
    except (OSError,subprocess.TimeoutExpired):
        return []
    if result.returncode:
        return []  # Discovery failure cannot authorize an unsupported executable.
    try:
        locations = json.loads(result.stdout.decode('utf-8-sig'))
    except (ValueError,UnicodeError):
        return []
    if isinstance(locations,str):
        locations = [locations]
    return [Path(location) / 'app/resources/codex.exe' for location in locations[:4]
            if isinstance(location,str)] if isinstance(locations,list) else []


def choose_native(agent, explicit, resolver, expected_sha, environment):
    def matching(candidate):
        if not candidate:
            return None
        try:
            path = Path(shutil.which(str(candidate)) or candidate).expanduser().resolve(strict=True)
            return path if path.is_file() and digest(path) == expected_sha else None
        except OSError:
            return None
    if explicit:
        chosen = matching(explicit)
        if chosen is None:
            raise ValueError('Explicit ' + agent + ' CLI does not match the verified binary SHA; no replacement attempted')
        return chosen
    chosen = matching(resolver())
    if chosen is not None:
        return chosen
    candidates = (installed_codex_candidates(environment) if agent == 'codex'
                  else [Path(environment.get('USERPROFILE',str(Path.home()))) / '.grok/bin/grok.exe'])
    for candidate in candidates:
        chosen = matching(candidate)
        if chosen is not None:
            return chosen
    raise ValueError('No already-installed ' + agent + ' CLI matches the verified SHA; no install/update or model call attempted')


def native_preflight(args, target, environment):
    """Publish hashes/fingerprints only; CLI metadata/configuration stays in memory."""
    sys.path.insert(0,str(target / 'source'))
    from workbench.adapters.parallel_policy import prepare_text_policy, VERIFIED_BINARIES
    from workbench.adapters.web_backends import resolve_codex_command, resolve_grok_command
    records, chosen = [], {}
    for agent, explicit, resolver in (('codex',args.codex_cli,resolve_codex_command),
                                      ('grok',args.grok_cli,resolve_grok_command)):
        executable = choose_native(agent,explicit,resolver,VERIFIED_BINARIES[agent],environment)
        print('R67_NATIVE_SELECTED=' + json.dumps(dict(agent_id=agent,executable=str(executable),
              verified_sha256=VERIFIED_BINARIES[agent]),ensure_ascii=False),flush=True)
        try:
            policy = prepare_text_policy(agent,str(executable),str(target / 'source'),environment)
        except Exception as error:
            # Raw inspect/MCP output or environment values must not reach a log.
            raise RuntimeError('Native metadata policy verification failed for ' + agent + ' ('
                               + type(error).__name__ + '); configuration output was withheld') from None
        chosen[agent] = str(executable)
        records.append(dict(agent_id=agent,executable=str(executable),verified_sha256=VERIFIED_BINARIES[agent],
                            policy='readonly_parallel_v1',fingerprint=policy.fingerprint,
                            scope='local_native_metadata_only_no_model'))
    return chosen,records


def start(args, files, manifest_sha):
    port_available(args.port)
    target, marker, db_path = prepared_target(args.target, files, manifest_sha)
    wait = os.environ.get('AGENT_A4_WAIT_SECONDS', '').strip() or '180'
    if not re.fullmatch('[0-9]+', wait) or int(wait) <= 0:
        raise ValueError('AGENT_A4_WAIT_SECONDS must be a positive integer; value was not overwritten')
    if os.path.lexists(target / 'runtime' / 'launch.json'):
        raise ValueError('This target already has a launch record; preserve it and prepare a fresh target')
    env = child_environment(target,db_path,wait)
    # Verify both installed native policies before consuming launch-once state.
    chosen,policies = native_preflight(args,target,env)
    env.update(CODEX_CLI=chosen['codex'],GROK_CLI=chosen['grok'])
    launch = dict(package_id=PACKAGE_ID, manifest_sha256=manifest_sha, port=args.port,
                  database=str(db_path), target_root=str(target), mode='two-real-agents',
                  native_policies=policies,started_at=datetime.now(timezone.utc).isoformat())
    write_new(target / 'runtime' / 'launch.json', launch)
    for item in policies:
        print('R67_NATIVE_POLICY=' + json.dumps(item,ensure_ascii=False),flush=True)
    print('R67_MODE=two-real-agents; no fixture replacement installed', flush=True)
    print('R67_URL=http://127.0.0.1:' + str(args.port), flush=True)
    print('R67_PRIVATE_DB=' + str(db_path), flush=True)
    print('R67_SOURCE=' + str(target / 'source'), flush=True)
    print('R67_ENV=AGENT_R6_READONLY_PARALLEL=1;AGENT_R6_PARALLEL_WIDTH=2;'
          'AGENT_A4_DEADLINE=1;AGENT_A4_WAIT_SECONDS=' + wait, flush=True)
    child = subprocess.Popen([sys.executable, '-X', 'utf8', '-B', str(target / 'source' / 'web_chat.py'),
                              '--port', str(args.port)], cwd=target / 'source', env=env)
    try:
        return child.wait()
    except KeyboardInterrupt:
        print('Waiting for original isolated service Ctrl+C cleanup; no force kill.', flush=True)
        return child.wait()


def subset(value, fields):
    return {key:value[key] for key in fields if key in value}


def public_progress(value):
    if not isinstance(value, dict):
        return {}
    output = subset(value, ('next_seq','dropped','closed'))
    for name in ('first_visible','last_visible'):
        if isinstance(value.get(name),dict):
            output[name] = subset(value[name], ('seq','alive_ns'))
    events = value.get('events', [])
    if not isinstance(events, list):
        return dict(error='invalid_event_list')
    output['events'] = [subset(e, ('seq','text','observed_ns','source_type','source_id',
                                  'source_sha256','preview_truncated'))
                        for e in events[:512] if isinstance(e,dict)]
    output['export_truncated'] = len(events) > 512
    return output


def public_run(row):
    output = subset(row, ('run_id','agent_id','conversation_id','state','exit_confirmed','source_kind',
                           'source_job_id','source_call_id','source_message_id','instance_id','fence',
                           'created_at','updated_at','finished_at'))
    try:
        snapshot = json.loads(row.get('config_snapshot') or '{}')
    except (ValueError,TypeError):
        output['snapshot_error'] = 'invalid_json'
        return output
    if not isinstance(snapshot,dict):
        output['snapshot_error'] = 'not_an_object'
        return output
    timing = snapshot.get('r6_timing')
    output['r6_timing'] = subset(timing, ('resumed_after_ns','last_alive_ns','exit_observed_ns','clock')) if isinstance(timing,dict) else {}
    output['r6_policy'] = snapshot.get('r6_policy') if snapshot.get('r6_policy') == 'readonly_parallel_v1' else None
    for name in ('r6_policy_fingerprint','r6_command_sha256'):
        if isinstance(snapshot.get(name),str) and re.fullmatch('[0-9a-fA-F]{64}',snapshot[name]):
            output[name] = snapshot[name]
    output['r7_progress'] = public_progress(snapshot.get('r7_progress'))
    startup = snapshot.get('collaboration_startup')
    output['collaboration_startup'] = subset(startup, ('version','planning_entry','job_id','call_id',
        'message_id','role','original_task_id','logical_task_key','target_attempt','attempt_semantic_version',
        'run_id','instance_id','fence','pid','created_filetime','exit_evidence')) if isinstance(startup,dict) else {}
    return output


def public_message(row):
    result = subset(row, ('id','conversation_id','sender_id','recipient_id','agent_id','role','status',
                           'content','created_at','updated_at','job_id','call_id','run_id','task_id'))
    if isinstance(row.get('execution_progress'),dict):
        progress = row['execution_progress']
        result['execution_progress'] = {**subset(progress,('run_id','job_id','call_id','agent_id','task_id','attempt')),
                                        **public_progress(progress)}
    return result


def joint_summary(job, conversation, attempts, calls, tasks, runs, messages, lifecycle, domains):
    """Evaluate the finite joint-live subset, never infer history from final rows."""
    checks, details = {}, {}
    def check(name, value, detail=''):
        checks[name] = bool(value)
        if detail:
            details[name] = detail
    def positive(value):
        return type(value) is int and value > 0
    def completed_payload(call):
        try:
            value = json.loads(call.get('payload') or '{}')
        except (ValueError,TypeError):
            return False
        return isinstance(value,dict) and value.get('status') == 'completed' and value.get('questions') == []
    collaborators = [a for a in attempts if a.get('role') == 'collaborator']
    check('original_binding',bool(conversation))
    check('two_original_different_agents',len(collaborators) == 2
          and {a.get('agent_id') for a in collaborators} == {'codex','grok'}
          and len({a.get('original_task_id') for a in collaborators}) == 2
          and all(a.get('original_task_id') and a.get('target_attempt') == 1 for a in collaborators))
    call_map = {c['call_id']:c for c in calls}
    run_map = {r['run_id']:r for r in runs}
    message_map = {m['id']:m for m in messages}
    task_map = {t['task_id']:t for t in tasks}
    routes, identity, completed, policy, visible, provenance = [], True, True, True, True, True
    for attempt in collaborators:
        call = call_map.get(attempt.get('call_id'),{})
        run = run_map.get(attempt.get('run_id'),{})
        message = message_map.get(attempt.get('message_id'),{})
        task = task_map.get(attempt.get('original_task_id'),{})
        startup = run.get('collaboration_startup',{})
        try:
            original_key = json.loads(startup.get('logical_task_key') or 'null')
        except (ValueError,TypeError):
            original_key = None
        identity &= bool(call and run and message and task and conversation
            and call.get('job_id') == attempt.get('job_id') == job.get('job_id') == run.get('source_job_id')
            and call.get('call_id') == run.get('source_call_id') == attempt.get('call_id')
            and run.get('source_message_id') == attempt.get('message_id') == message.get('id')
            and run.get('source_kind') == 'collaboration'
            and call.get('role') == attempt.get('role') == 'collaborator'
            and call.get('agent_id') == attempt.get('agent_id') == task.get('agent_id') == run.get('agent_id') == message.get('sender_id')
            and run.get('conversation_id') == message.get('conversation_id') == conversation
            and startup.get('job_id') == job.get('job_id') and startup.get('call_id') == attempt.get('call_id')
            and startup.get('message_id') == attempt.get('message_id')
            and startup.get('run_id') == attempt.get('run_id') and startup.get('target_attempt') == 1
            and startup.get('planning_entry') is False
            and original_key == ['task',attempt.get('original_task_id')]
            and startup.get('logical_task_key') == attempt.get('logical_task_key')
            and positive(startup.get('attempt_semantic_version'))
            and startup.get('attempt_semantic_version') == attempt.get('semantic_version')
            and startup.get('instance_id') == run.get('instance_id')
            and ('role' not in startup or startup['role'] == attempt.get('role'))
            and ('original_task_id' not in startup or startup['original_task_id'] == attempt.get('original_task_id')))
        completed &= bool(task.get('state') == call.get('state') == run.get('state') == message.get('status') == 'completed'
                          and run.get('exit_confirmed') == 1 and completed_payload(call))
        policy &= (run.get('r6_policy') == 'readonly_parallel_v1' and all(
            isinstance(run.get(key),str) and re.fullmatch('[0-9a-fA-F]{64}',run[key])
            for key in ('r6_policy_fingerprint','r6_command_sha256')))
        timing = run.get('r6_timing',{})
        progress = run.get('r7_progress',{})
        first = progress.get('first_visible',{})
        receipt = first
        events = {e.get('seq'):e for e in progress.get('events',[]) if isinstance(e,dict)}
        # The bounded ring can evict the first event. A retained last-visible
        # receipt still proves an actual painted event while this run was alive.
        if receipt.get('seq') not in events:
            receipt = progress.get('last_visible',{})
        event = events.get(receipt.get('seq'),{})
        provenance &= bool(event.get('source_type') == ('item.completed' if attempt.get('agent_id') == 'codex' else 'text')
            and 'source_id' in event and (event['source_id'] is None or isinstance(event['source_id'],str)
                and re.fullmatch('[a-zA-Z0-9._-]{1,128}',event['source_id']))
            and isinstance(event.get('source_sha256'),str) and re.fullmatch('[0-9a-fA-F]{64}',event['source_sha256'])
            and type(event.get('preview_truncated')) is bool)
        observed, alive = event.get('observed_ns'), receipt.get('alive_ns')
        start, last, end = (timing.get(k) for k in ('resumed_after_ns','last_alive_ns','exit_observed_ns'))
        before_exit = (positive(end) and positive(alive) and alive <= end
                       or end is None and run.get('exit_confirmed') == 1 and progress.get('closed') is True)
        witnessed = bool(positive(first.get('seq')) and positive(first.get('alive_ns'))
            and positive(receipt.get('seq')) and positive(observed) and positive(alive)
            and positive(start) and positive(last) and start <= observed <= alive <= last
            and before_exit and progress.get('closed') is True and not progress.get('export_truncated'))
        visible &= witnessed
        routes.append(dict(agent_id=attempt.get('agent_id'),task_id=attempt.get('original_task_id'),
                           run_id=attempt.get('run_id'),clock=timing.get('clock'),
                           instance_id=run.get('instance_id'),resumed_after_ns=start,last_alive_ns=last,
                           exit_observed_ns=end,visible_receipt=receipt,visible_event_observed_ns=observed,
                           visible_while_alive=witnessed))
    check('call_message_run_original_identity',len(collaborators) == 2 and identity)
    check('effective_readonly_policy',len(collaborators) == 2 and policy)
    check('source_event_provenance',len(collaborators) == 2 and provenance)
    check('both_tasks_validly_completed',len(collaborators) == 2 and completed)
    check('two_painted_progress_alive_receipts',len(collaborators) == 2 and visible)
    clock_ok = (len(routes) == 2 and all(r['clock'] == 'monotonic_ns' for r in routes)
                and bool(routes[0]['instance_id']) and routes[0]['instance_id'] == routes[1]['instance_id']
                and all(positive(r['resumed_after_ns']) and positive(r['last_alive_ns'])
                        and r['resumed_after_ns'] <= r['last_alive_ns'] for r in routes))
    overlap = min(r['last_alive_ns'] for r in routes) - max(r['resumed_after_ns'] for r in routes) if clock_ok else None
    check('same_clock_conservative_positive_overlap',clock_ok and overlap > 0)
    check('all_tasks_completed',bool(tasks) and all(t.get('state') == 'completed' for t in tasks))
    final_text = lifecycle[0].get('final_text') if len(lifecycle) == 1 else None
    try:
        plan = json.loads(job.get('plan') or '{}')
    except (ValueError,TypeError):
        plan = {}
    final_calls = [c for c in calls if c.get('role') == 'final' and c.get('state') == 'completed']
    if not final_calls and isinstance(plan,dict) and plan.get('owner_id') == plan.get('final_responder_id'):
        final_calls = [c for c in calls if c.get('role') == 'owner' and c.get('state') == 'completed' and completed_payload(c)]
    final_messages = []
    for call in final_calls:
        corresponding = [a for a in attempts if a.get('call_id') == call.get('call_id')]
        if len(corresponding) == 1:
            final_messages.append(message_map.get(corresponding[0].get('message_id'),{}))
    final_ok = (len(final_calls) == len(final_messages) == 1 and len(lifecycle) == 1
                and lifecycle[0].get('phase') == 'completed' and bool(final_text)
                and completed_payload(final_calls[0]) and final_messages[0].get('status') == 'completed'
                and final_messages[0].get('content') == final_text)
    check('one_final_delivery',final_ok)
    check('original_domains_idle',bool(domains) and all(d.get('state') == 'idle'
          and d.get('owner_run_id') is None and d.get('instance_id') is None for d in domains))
    return dict(status='accepted' if all(checks.values()) else 'not_accepted',
                scope='finite_joint_live_subset_only',checks=checks,
                missing=[name for name,passed in checks.items() if not passed],details=details,
                conservative_overlap_ns=overlap,routes=routes,
                not_inferred_from_final_snapshot=[
                    'No intermediate payload was ever accepted: requires the separate controlled boundary test.',
                    'No cancelled late output ever overwrote terminal state: requires the separate controlled stop/late test.',
                    'All dependency/write-conflict/budget negatives passed: requires matching controlled suite evidence.'],
                acceptance_boundary='This snapshot decision does not replace separate controlled evidence or the actual user UI observation/screenshots.')


def collect(args, files, manifest_sha):
    target, marker, db_path = prepared_target(args.target, files, manifest_sha)
    with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        jobs = [dict(row) for row in db.execute('SELECT * FROM collab_jobs ORDER BY rowid')]
        selected = [job for job in jobs if job['job_id'] == args.job] if args.job else jobs
        if len(selected) != 1:
            raise ValueError('Select exactly one existing job with -JobId; no repair/latest-job guessing')
        job = selected[0];job_id = job['job_id']
        bindings = db.execute('SELECT conversation_id FROM collab_bindings WHERE job_id=?',(job_id,)).fetchall()
        conversation = bindings[0][0] if len(bindings) == 1 and bindings[0][0] else None
        attempts = [dict(row) for row in db.execute('SELECT * FROM collab_attempts WHERE job_id=? ORDER BY rowid',(job_id,))]
        calls = [dict(row) for row in db.execute('SELECT * FROM collab_calls WHERE job_id=? ORDER BY rowid',(job_id,))]
        tasks = [dict(row) for row in db.execute('SELECT * FROM collab_tasks WHERE job_id=? ORDER BY rowid',(job_id,))]
        lifecycle = [dict(row) for row in db.execute('SELECT * FROM collab_lifecycle WHERE job_id=?',(job_id,))]
        run_ids = {a['run_id'] for a in attempts if a.get('run_id')}
        runs = [public_run(dict(row)) for row in db.execute('SELECT * FROM execution_runs ORDER BY rowid')
                if row['run_id'] in run_ids]
        message_ids = {a['message_id'] for a in attempts if a.get('message_id') is not None}
        messages = [public_message(dict(row)) for row in db.execute('SELECT * FROM workbench_messages ORDER BY id')
                    if row['id'] in message_ids]
        agents = {run.get('agent_id') for run in runs}
        domains = [subset(dict(row),('agent_id','conversation_id','state','owner_run_id','instance_id'))
                   for row in db.execute('SELECT * FROM execution_domains WHERE conversation_id=?',(conversation,))
                   if row['agent_id'] in agents]
        db.rollback()
    summary = joint_summary(job,conversation,attempts,calls,tasks,runs,messages,lifecycle,domains)
    export = target / 'logs' / ('evidence-' + uuid.uuid4().hex)
    export.mkdir()
    data = dict(package_id=PACKAGE_ID,manifest_sha256=manifest_sha,job_id=job_id,
                conversation_id=conversation,collected_at=datetime.now(timezone.utc).isoformat(),
                collection_kind='private_readonly_snapshot_with_finite_joint_live_summary',
                job={**subset(job,('job_id','request','plan','stopped','state','created_at','updated_at')),
                     'conversation_id':conversation},
                attempts=[subset(a,('job_id','agent_id','role','original_task_id','logical_task_key','target_attempt',
                    'call_id','message_id','run_id','dispatch_stage','semantic_version')) for a in attempts],
                calls=[subset(c,('call_id','job_id','agent_id','role','state','text','payload','message_id',
                                 'created_at','updated_at')) for c in calls],
                tasks=[subset(t,('job_id','task_id','agent_id','instruction','deps','state','result',
                                 'created_at','updated_at')) for t in tasks],
                lifecycle=[subset(row,('job_id','phase','used','round_limit','questions','reason',
                                       'final_text','updated_at')) for row in lifecycle],
                execution_runs=runs,execution_domains=domains)
    write_new(export / 'evidence.json', data)
    write_new(export / 'messages.json', messages)
    write_new(export / 'summary.json',summary)
    if args.include_api:
        launch_path = target / 'runtime' / 'launch.json'
        reject_links(launch_path, regular=True)
        launch = json.loads(launch_path.read_text(encoding='utf-8-sig'))
        if launch.get('target_root') != str(target) or launch.get('manifest_sha256') != manifest_sha:
            raise ValueError('Launch/API identity mismatch; database export preserved')
        port = launch['port']
        if not 8800 <= port <= 8999 or port == 8877:
            raise ValueError('API port outside the isolated range')
        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        url = 'http://127.0.0.1:' + str(port) + '/api/messages?' + urlencode(dict(conversation_id=conversation,limit=500))
        with build_opener(ProxyHandler({}),NoRedirect()).open(url,timeout=5) as response:
            payload = json.loads(response.read(8*1024*1024).decode('utf-8'))
        if payload.get('conversation_id') != conversation or not isinstance(payload.get('messages'),list):
            raise ValueError('API conversation mismatch; database export preserved')
        # API projection must identify the exact private run; a reused loopback
        # port or another conversation cannot contribute evidence by numeric ID.
        allowed_runs = {run['run_id']:run for run in runs}
        live = []
        for row in payload['messages']:
            if not isinstance(row,dict) or row.get('id') not in message_ids:
                continue
            progress = row.get('execution_progress')
            if not isinstance(progress,dict):
                continue
            associated = allowed_runs.get(progress.get('run_id'))
            if (not associated or progress.get('job_id') != job_id
                    or progress.get('call_id') != associated.get('source_call_id')
                    or progress.get('agent_id') != associated.get('agent_id')):
                raise ValueError('API projection does not match the selected private run')
            live.append(dict(id=row['id'],execution_progress={
                **subset(progress,('run_id','job_id','call_id','agent_id','task_id','attempt')),
                **public_progress(progress)}))
        write_new(export / 'api-messages.json',live)
    manifest = {p.name:digest(p) for p in export.iterdir() if p.is_file()}
    write_new(export / 'export-manifest.json',manifest)
    print('R67_COLLECT_OK=1')
    print('R67_EVIDENCE=' + str(export))
    print('R67_JOINT_LIVE_STATUS=' + summary['status'])
    if summary['missing']:
        print('R67_MISSING=' + ','.join(summary['missing']))
    print('Joint-live subset only; separate controlled boundary/stop evidence and user screenshots remain applicable.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=('prepare','start','collect'))
    parser.add_argument('--package',required=True,type=Path)
    parser.add_argument('--target',required=True)
    parser.add_argument('--port',type=int,default=8898)
    parser.add_argument('--job',default='')
    parser.add_argument('--include-api',action='store_true')
    parser.add_argument('--codex-cli',default='')
    parser.add_argument('--grok-cli',default='')
    args = parser.parse_args()
    args.package,files,manifest_sha = package(args.package)
    if args.operation == 'prepare':
        prepare(args,files,manifest_sha)
    elif args.operation == 'start':
        return start(args,files,manifest_sha)
    else:
        collect(args,files,manifest_sha)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError,OSError,sqlite3.Error,KeyError,RuntimeError) as error:
        print('R67_ERROR=' + str(error),file=sys.stderr)
        sys.exit(1)
