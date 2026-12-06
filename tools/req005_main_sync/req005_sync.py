"""Finite REQ-005 source delivery and explicit schema upgrade; no service startup."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import subprocess
import sys
import uuid

sys.dont_write_bytecode = True
BASE = '036154ff2e4236aa255ce8bba63b8f9709bc2160'
BRANCH = 'release/req004-routing-delivery'
ROOT = Path.home() / 'Documents' / 'Codex'
MAIN = ROOT / 'agent-lab' / 'step1'
RECOVERY = MAIN.with_name('step1-recovery')
PACKAGE_ID = 'REQ005_MAIN_SYNC_V2'
PACKAGE = ROOT / PACKAGE_ID
TOOL_PATH = 'tools/req005_main_sync/req005_sync.py'
DOC_SYNC_SHA = '309774fc0143f73f42ccf3b9d2f15362fe473cf511caf93797bab6a557117de6'
DOCS = frozenset('''docs/design/EXECUTION_OCCUPANCY_RECOVERY_DESIGN.md
docs/design/README.md
docs/drafts/EXECUTION_OCCUPANCY_RECOVERY.md
docs/drafts/README.md
docs/requirements/EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md
docs/requirements/README.md
docs/requirements/tracking/README.md
docs/requirements/tracking/REQ-005.md'''.splitlines())
INSTALL = frozenset('''README.md
docs/architecture/ARCHITECTURE.md
docs/architecture/README.md
docs/architecture/WORKBENCH_CALL_FLOW.md
docs/design/EXECUTION_OCCUPANCY_RECOVERY_DESIGN.md
docs/design/README.md
docs/drafts/EXECUTION_OCCUPANCY_RECOVERY.md
docs/drafts/README.md
docs/requirements/EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md
docs/requirements/README.md
docs/requirements/tracking/README.md
docs/requirements/tracking/REQ-005.md
docs/verification/README.md
docs/verification/REQ-005_ACCEPTANCE.md
tests/unit/test_attempt_migration.py
tests/unit/test_execution_recovery.py
tests/unit/test_execution_schema.py
tests/unit/test_execution_sessions.py
tests/unit/test_execution_tracking.py
tests/unit/test_production_deadline.py
tests/unit/test_req005_acceptance.py
tests/unit/test_req005_delivery.py
tools/req005_acceptance/README.md
tools/req005_acceptance/acceptance.py
tools/req005_main_sync/README.md
tools/req005_main_sync/req005_sync.py
web_chat.py
workbench/adapters/web_backends.py
workbench/collaboration/attempt_identity.py
workbench/collaboration/collaboration_actions.py
workbench/collaboration/collaboration_batches.py
workbench/collaboration/collaboration_lifecycle.py
workbench/collaboration/collaboration_service.py
workbench/collaboration/production_deadline.py
workbench/collaboration/retry_coordinator.py
workbench/execution/execution_runtime.py
workbench/execution/execution_tracking.py
workbench/execution/recovery.py
workbench/execution/stop_start_arbitration.py
workbench/execution/web_runs.py
workbench/storage/database_schema.py
workbench/storage/schema_definition.py
workbench/storage/web_store.py
workbench/web/page.py
workbench/web/routes.py
workbench/workers/dispatch.py'''.splitlines())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stamp():
    return datetime.now(timezone.utc).isoformat()


def ordinary(path, *, missing=False):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction()):
            raise ValueError('Reparse paths are forbidden')
    if not path.exists():
        if missing:
            return path
        raise ValueError('Required path is missing')
    if path.is_file() and path.stat().st_nlink != 1:
        raise ValueError('Hard-linked files are forbidden')
    return path


def relative(name):
    if not isinstance(name, str):
        raise ValueError('Source path must be literal text')
    parts = PurePosixPath(name).parts
    if (not parts or str(PurePosixPath(name)) != name
            or '\\' in name or ':' in name or PurePosixPath(name).is_absolute()
            or any(p in ('.', '..', '.git', '.codex', '__pycache__') or p.startswith('.') for p in parts)
            or name.lower().endswith(('.db', '.sqlite', '.sqlite3', '.backup'))
            or name.lower().endswith(('auth.patch.yml', 'credentials.yaml', 'credentials.yml'))):
        raise ValueError('Path is outside the delivery allowlist')
    return name


def file_hash(path):
    path = ordinary(path, missing=True)
    return sha(path.read_bytes()) if path.exists() else None


def load(path):
    return json.loads(ordinary(path).read_text(encoding='utf-8-sig'))


def save(path, value, *, exclusive=False):
    path = ordinary(path, missing=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=True) + '\n').encode('ascii')
    if exclusive:
        with path.open('xb') as stream:
            stream.write(data)
        return
    temp = path.with_name(path.name + '.stage-' + uuid.uuid4().hex)
    try:
        with temp.open('xb') as stream:
            stream.write(data)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def git(repo, *args):
    env = {k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0')
    return subprocess.check_output(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false',
                                    '-C', str(repo), *args], env=env, stderr=subprocess.PIPE)


def tree(repo, commit):
    result = {}
    for item in git(repo, 'ls-tree', '-r', '-z', commit).split(b'\0'):
        if item:
            meta, name = item.split(b'\t', 1)
            mode, kind, blob = meta.decode('ascii').split()
            result[name.decode('utf-8')] = (mode, kind, blob)
    return result


def blob(repo, commit, name, entries):
    mode, kind, _hash = entries[name]
    if mode not in ('100644', '100755') or kind != 'blob':
        raise ValueError('Only ordinary committed source files can be exported')
    return git(repo, 'show', commit + ':' + name)


def git_text_hashes(data):
    """Two exact whole-file newline encodings of ordinary BASE text only."""
    data.decode('utf-8', errors='strict')
    lf = data.replace(b'\r\n', b'\n')
    if b'\0' in data or b'\r' in lf or b'\r\n' in data and b'\n' in data.replace(b'\r\n', b''):
        raise ValueError('Git baseline text has unsupported binary or mixed line endings')
    return sorted({sha(lf), sha(lf.replace(b'\n', b'\r\n'))})


def target_identity(path, fixture):
    path = ordinary(path)
    if not path.is_dir():
        raise ValueError('Target directory is required')
    if fixture:
        if (not path.is_relative_to(ROOT) or not path.name.startswith('req005-delivery-fixture-')
                or any(path.is_relative_to(p) for p in (MAIN, RECOVERY, MAIN.with_name('step1-delivery')))):
            raise ValueError('Fixture target cannot address a production project')
        marker = load(path / 'REQ005_FIXTURE.json')
        if marker.get('target') != str(path) or not re.fullmatch('[a-f0-9]{32}', marker.get('nonce', '')):
            raise ValueError('Explicit fixture marker is required')
        return sha(json.dumps(marker, sort_keys=True).encode())
    if path != MAIN:
        raise ValueError('Production target is fixed to step1')
    return None


def package_identity(path, fixture, *, missing=False):
    path = ordinary(path, missing=missing)
    if fixture:
        if (not path.is_relative_to(ROOT) or not path.name.startswith('req005-package-fixture-')
                or any(path.is_relative_to(p) for p in (MAIN, RECOVERY, MAIN.with_name('step1-delivery')))):
            raise ValueError('Fixture package must stay outside every production project')
    elif path != PACKAGE:
        raise ValueError('Production package directory is fixed')
    return path


def build(package, source_repo, commit, doc_sync_manifest, *, fixture=False, target=None):
    package = package_identity(package, fixture, missing=True)
    if package.exists():
        raise ValueError('Use a new permitted package directory')
    if fixture and target is None or not fixture and target is not None:
        raise ValueError('Only explicit fixture packages take a target argument')
    target = ordinary(target if fixture else MAIN)
    marker = target_identity(target, fixture)
    source_repo = ordinary(source_repo)
    commit = git(source_repo, 'rev-parse', '--verify', commit + '^{commit}').decode().strip()
    git(source_repo, 'merge-base', '--is-ancestor', BASE, commit)
    old, new = tree(source_repo, BASE), tree(source_repo, commit)
    reference_path = ordinary(doc_sync_manifest)
    reference_bytes = reference_path.read_bytes()
    if not fixture and sha(reference_bytes) != DOC_SYNC_SHA:
        raise ValueError('Approved document synchronization reference changed')
    reference = json.loads(reference_bytes)
    before_docs = {e['path']:e['after_sha256'] for e in reference['files']}
    if (reference.get('result') != 'verified' or set(before_docs) != DOCS
            or any(not re.fullmatch('[a-f0-9]{64}', h or '') for h in before_docs.values())):
        raise ValueError('The eight already-synchronized documents must have frozen before hashes')
    changed = {p for p in set(old) | set(new) if old.get(p) != new.get(p)}
    if not changed <= INSTALL or changed - set(new) or not DOCS <= new.keys():
        raise ValueError('Unlisted changes or source deletions are not a REQ-005 delivery')
    app = {p for p in new if p in ('web_chat.py', 'agent_bridge.py') or p.startswith('workbench/') and p.endswith('.py')}
    selected = changed | DOCS
    payload, install, context = {}, [], []
    for name in sorted(selected | app):
        relative(name)
        data = blob(source_repo, commit, name, new)
        payload[name] = data
        if name in selected:
            original = blob(source_repo, BASE, name, old) if name in old and name not in DOCS else None
            prior = before_docs[name] if name in DOCS else sha(original) if original is not None else None
            allowed = [prior] if name in DOCS or original is None else git_text_hashes(original)
            install.append({'path':name, 'before':prior, 'before_allowed':allowed, 'after':sha(data)})
        else:
            if name not in old or old[name] != new[name]:
                raise ValueError('Unlisted application context changed')
            context.append({'path':name, 'sha256':sha(data), 'target_allowed_sha256':git_text_hashes(data)})
    if (not re.search(rb'^SCHEMA_VERSION = 5\s*$', payload['workbench/storage/database_schema.py'], re.M)
            or 'workbench/execution/recovery.py' not in payload):
        raise ValueError('Only the reviewed schema5 REQ-005 application can be delivered')
    tool_bytes = Path(__file__).read_bytes()
    if not fixture and (TOOL_PATH not in new or blob(source_repo, commit, TOOL_PATH, new) != tool_bytes):
        raise ValueError('Production builder must match the approved committed tool')
    package.mkdir(parents=True)
    for name, data in payload.items():
        dest = package / 'payload' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    (package / 'tooling').mkdir()
    (package / 'tooling' / 'req005_sync.py').write_bytes(tool_bytes)
    manifest = {'version':2, 'package_id':PACKAGE_ID, 'source_commit':commit,
        'base':BASE, 'branch':BRANCH, 'schema_after':5, 'fixture_only':fixture, 'target':str(target),
        'fixture_marker_sha256':marker, 'doc_sync_sha256':sha(reference_bytes),
        'document_before':before_docs, 'install':install, 'context':context,
        'tool_sha256':sha(tool_bytes), 'created_at':stamp()}
    save(package / 'manifest.json', manifest, exclusive=True)
    return {'package':str(package), 'manifest_sha256':file_hash(package / 'manifest.json'),
            'source_commit':commit, 'fixture_only':fixture, 'install_files':len(install), 'context_files':len(context)}


def open_package(package, manifest_sha256, fixture):
    package = package_identity(package, fixture)
    if not re.fullmatch('[a-f0-9]{64}', manifest_sha256 or '') or file_hash(package / 'manifest.json') != manifest_sha256:
        raise ValueError('External manifest hash does not match')
    m = load(package / 'manifest.json')
    if (m.get('version') != 2 or m.get('package_id') != PACKAGE_ID or m.get('base') != BASE
            or m.get('branch') != BRANCH or m.get('schema_after') != 5 or m.get('fixture_only') is not fixture
            or not fixture and package != PACKAGE):
        raise ValueError('Package identity or explicit fixture mode mismatch')
    target = ordinary(m['target'])
    if target_identity(target, fixture) != m['fixture_marker_sha256']:
        raise ValueError('Target marker changed')
    if git(target, 'rev-parse', 'HEAD').decode().strip() != BASE or git(target, 'branch', '--show-current').decode().strip() != BRANCH:
        raise ValueError('Target Git base/branch changed; no checkout or reset is performed')
    if Path(git(target, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != target:
        raise ValueError('Target Git working tree identity mismatch')
    expected = {'manifest.json', 'tooling/req005_sync.py'}
    seen = set()
    for group in ('install', 'context'):
        for entry in m[group]:
            name = relative(entry['path'])
            if name in seen or group == 'install' and name not in INSTALL:
                raise ValueError('Duplicate or unlisted package source')
            if group == 'context' and name not in ('web_chat.py', 'agent_bridge.py') and not (name.startswith('workbench/') and name.endswith('.py')):
                raise ValueError('Unlisted application context')
            allowed = entry['before_allowed' if group == 'install' else 'target_allowed_sha256']
            if (not isinstance(allowed, list) or not 1 <= len(allowed) <= 2 or len(set(allowed)) != len(allowed)
                    or any(h is None and (group != 'install' or entry['before'] is not None)
                           or h is not None and not re.fullmatch('[a-f0-9]{64}', h) for h in allowed)
                    or group == 'install' and entry['before'] not in allowed
                    or name in DOCS and allowed != [m['document_before'][name]]):
                raise ValueError('Frozen raw source-boundary hashes are invalid')
            seen.add(name)
            expected.add('payload/' + name)
            if file_hash(package / 'payload' / name) != entry['after' if group == 'install' else 'sha256']:
                raise ValueError('Package source bytes changed')
    actual = set()
    for path in package.rglob('*'):
        ordinary(path)
        if path.is_file() and not path.is_relative_to(package / 'run'):
            actual.add(path.relative_to(package).as_posix())
    if actual != expected or file_hash(package / 'tooling/req005_sync.py') != m['tool_sha256'] or sha(Path(__file__).read_bytes()) != m['tool_sha256']:
        raise ValueError('Package members or executable tool changed')
    return package, m, target


def check_sources(m, target, *, after=False, resume=False, actual_before=None):
    for entry in m['context']:
        if file_hash(target / entry['path']) not in entry['target_allowed_sha256']:
            raise ValueError('Unmodified application context changed: ' + entry['path'])
    observed = {}
    if actual_before is not None and set(actual_before) != {e['path'] for e in m['install']}:
        raise ValueError('Actual source backup identity is incomplete')
    for entry in m['install']:
        frozen = actual_before[entry['path']] if actual_before is not None else None
        if actual_before is not None and frozen not in entry['before_allowed']:
            raise ValueError('Actual source backup hash is outside the BASE boundary')
        if after:
            allowed = {entry['after']}
        elif actual_before is None:
            allowed = set(entry['before_allowed'])
        else:
            allowed = {frozen, entry['after']} if resume else {frozen}
        observed[entry['path']] = file_hash(target / entry['path'])
        if observed[entry['path']] not in allowed:
            raise ValueError('Target source conflict: ' + entry['path'])
    return observed


def preflight(package, manifest_sha256, *, fixture=False):
    _package, m, target = open_package(package, manifest_sha256, fixture)
    check_sources(m, target)
    return {'status':'source_preflight_passed', 'database_opened':False, 'target_files_changed':False}


@contextmanager
def application(package):
    # Commands are standalone; isolate imports also when tests use several packages.
    old = {k:v for k,v in sys.modules.items() if k == 'workbench' or k.startswith('workbench.')}
    for key in old:
        del sys.modules[key]
    sys.path.insert(0, str(package / 'payload'))
    try:
        schema = importlib.import_module('workbench.storage.database_schema')
        service = importlib.import_module('workbench.execution.service_instance')
        yield schema, service.ServiceInstanceLock
    finally:
        sys.path.pop(0)
        for key in list(sys.modules):
            if key == 'workbench' or key.startswith('workbench.'):
                del sys.modules[key]
        sys.modules.update(old)


@contextmanager
def action(package, manifest_sha256, fixture, writers_stopped):
    if not writers_stopped:
        raise ValueError('Confirm the workbench and old MCP writers are stopped')
    package, m, target = open_package(package, manifest_sha256, fixture)
    run = ordinary(package / 'run', missing=True)
    run.mkdir(exist_ok=True)
    lock = run / 'action.lock'
    with application(package) as (schema, ServiceLock), ServiceLock(target / 'agent_bridge.db'), ServiceLock(lock):
        yield package, m, target, run, schema


def journal(run, m, manifest_sha256):
    path = run / 'journal.json'
    if path.exists():
        j = load(path)
        if j.get('manifest_sha256') != manifest_sha256 or j.get('target') != m['target']:
            raise ValueError('Delivery journal identity mismatch')
        return j
    return {'manifest_sha256':manifest_sha256, 'target':m['target'], 'stage':'new', 'backup_ready':False, 'applied':[]}


def atomic_replace(source, destination, before, after):
    if file_hash(source) != after or file_hash(destination) != before:
        raise ValueError('Source/target changed before staging')
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = ordinary(destination.with_name(destination.name + '.req005-' + uuid.uuid4().hex), missing=True)
    try:
        with staged.open('xb') as stream:
            stream.write(source.read_bytes())
        if file_hash(staged) != after or file_hash(destination) != before:
            raise ValueError('Source/target changed during staging')
        ordinary(destination, missing=True)
        os.replace(staged, destination)  # Atomic per file under delivery/offline writer coordination.
    finally:
        if staged.exists():
            staged.unlink()


def sync(package, manifest_sha256, *, fixture=False, writers_stopped=False):
    with action(package, manifest_sha256, fixture, writers_stopped) as (package, m, target, run, _schema):
        j = journal(run, m, manifest_sha256)
        if 'actual_before' not in j:
            if j['backup_ready']:
                raise ValueError('Actual source backup hashes are missing')
            j['actual_before'] = check_sources(m, target)
            save(run / 'journal.json', j)
        check_sources(m, target, resume=j['backup_ready'], actual_before=j['actual_before'])
        try:
            for e in m['install']:
                original_hash = j['actual_before'][e['path']]
                if original_hash is not None:
                    backup = ordinary(run / 'source-before' / e['path'], missing=True)
                    if not backup.exists():
                        if j['backup_ready']:
                            raise ValueError('Completed source backup is missing')
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        with backup.open('xb') as stream:
                            stream.write(ordinary(target / e['path']).read_bytes())
                    if file_hash(backup) != original_hash:
                        raise ValueError('Source backup changed')
            j['backup_ready'] = True
            save(run / 'journal.json', j)
            for e in m['install']:
                if file_hash(target / e['path']) != e['after']:
                    atomic_replace(package / 'payload' / e['path'], target / e['path'], j['actual_before'][e['path']], e['after'])
                if e['path'] not in j['applied']:
                    j['applied'].append(e['path'])
                    save(run / 'journal.json', j)
            check_sources(m, target, after=True)
            j['stage'] = 'source_synced'
            save(run / 'journal.json', j)
        except BaseException as error:
            j.update(stage='source_partial', error_type=type(error).__name__)
            save(run / 'journal.json', j)
            raise
        return {'status':'source_synced', 'source_backup':str(run / 'source-before'), 'database_opened':False}


def identity(path):
    stat = ordinary(path).stat()
    return [stat.st_dev, stat.st_ino]


def readonly(path):
    db = sqlite3.connect(ordinary(path).as_uri() + '?mode=ro', uri=True)
    db.execute('PRAGMA query_only=ON')
    return db


def data_digest(db, baseline=None):
    quote = lambda name: '"' + name.replace('"', '""') + '"'
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    if baseline is not None and not baseline.keys() <= tables:
        raise ValueError('Original table is missing')
    result = {}
    for table in sorted(tables if baseline is None else baseline):
        columns = [r[1] for r in db.execute('PRAGMA table_info(' + quote(table) + ')')]
        wanted = columns if baseline is None else baseline[table]['columns']
        if not set(wanted) <= set(columns):
            raise ValueError('Original column is missing')
        names = ','.join(map(quote, wanted))
        digest, count = hashlib.sha256(), 0
        for row in db.execute('SELECT ' + names + ' FROM ' + quote(table) + ' ORDER BY ' + names):
            digest.update(json.dumps(tuple(row), ensure_ascii=True, default=lambda b:{'bytes':b.hex()}).encode() + b'\n')
            count += 1
        result[table] = {'columns':wanted, 'rows':count, 'sha256':digest.hexdigest()}
    return result


def migrate(package, manifest_sha256, *, fixture=False, writers_stopped=False, allow_legacy_upgrade=False):
    if not allow_legacy_upgrade:
        raise ValueError('Explicit legacy-upgrade acknowledgement is required')
    with action(package, manifest_sha256, fixture, writers_stopped) as (package, m, target, run, schema):
        j = journal(run, m, manifest_sha256)
        if not j['backup_ready']:
            raise ValueError('Complete source synchronization first')
        check_sources(m, target, after=True)
        db_path = target / 'agent_bridge.db'
        current_identity = identity(db_path)
        if 'database_identity' in j and j['database_identity'] != current_identity:
            raise ValueError('Database physical identity changed')
        with closing(readonly(db_path)) as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version not in (4, 5):
                raise ValueError('Only v4 upgrade or v5 verification is supported; no downgrade')
            if 'before_data' not in j:
                j.update(before_data=data_digest(db), before_version=version, database_identity=current_identity)
        j['stage'] = 'migrating'
        save(run / 'journal.json', j)
        try:
            backup = schema.ensure_schema(db_path, allow_legacy=True)
            if identity(db_path) != current_identity:
                raise ValueError('Database physical identity changed during migration')
            with closing(readonly(db_path)) as db:
                if data_digest(db, j['before_data']) != j['before_data']:
                    raise ValueError('Original table/column data changed')
            j.update(stage='migration_committed', database_backup=str(backup) if backup else j.get('database_backup'), schema=5)
            save(run / 'journal.json', j)
        except BaseException as error:
            try:
                with closing(readonly(db_path)) as db:
                    actual = db.execute('PRAGMA user_version').fetchone()[0]
            except Exception:
                actual = None
            j.update(stage='migration_committed_needs_verify' if actual == 5 else 'migration_failed',
                     actual_schema=actual, error_type=type(error).__name__)
            save(run / 'journal.json', j)
            raise
        return {'status':'migration_committed', 'schema':5, 'database_backup':j['database_backup'], 'database_restored':False}


def verify(package, manifest_sha256, *, fixture=False, writers_stopped=False):
    with action(package, manifest_sha256, fixture, writers_stopped) as (package, m, target, run, schema):
        j = journal(run, m, manifest_sha256)
        check_sources(m, target, after=True)
        db_path = target / 'agent_bridge.db'
        if identity(db_path) != j.get('database_identity') or 'before_data' not in j:
            raise ValueError('Migration baseline/database identity is unavailable')
        first = run / 'first-verification.json'
        with closing(readonly(db_path)) as db:
            schema.require_current(db)
            schema._check_tables(db)
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Database integrity check failed')
            if first.exists():
                evidence = load(first)
                if (evidence.get('manifest_sha256') != manifest_sha256 or evidence.get('database_identity') != j['database_identity']
                        or evidence.get('baseline_sha256') != sha(json.dumps(j['before_data'], sort_keys=True).encode())
                        or evidence.get('original_data_preserved') is not True):
                    raise ValueError('Immutable first-verification evidence changed')
                reused = True
            else:
                if data_digest(db, j['before_data']) != j['before_data']:
                    raise ValueError('Original data is not preserved; no automatic source/database restoration')
                save(first, {'manifest_sha256':manifest_sha256, 'database_identity':j['database_identity'],
                    'baseline_sha256':sha(json.dumps(j['before_data'], sort_keys=True).encode()),
                    'original_data_preserved':True, 'recorded_at':stamp()}, exclusive=True)
                reused = False
        if j.get('first_verification_sha256') not in (None, file_hash(first)):
            raise ValueError('Immutable first-verification evidence bytes changed')
        j.update(stage='verified', first_verification_sha256=file_hash(first))
        save(run / 'journal.json', j)
        return {'status':'verified', 'schema':5, 'first_data_preservation':'reused' if reused else 'proved_now',
                'current_data_comparison':'not_repeated' if reused else 'original_columns_equal', 'source_restore_supported':False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('build', 'preflight', 'sync', 'migrate', 'verify'):
        part = commands.add_parser(name)
        part.add_argument('--package', required=True, type=Path)
        part.add_argument('--fixture', action='store_true')
        if name == 'build':
            part.add_argument('--source-repo', required=True, type=Path)
            part.add_argument('--commit', required=True)
            part.add_argument('--doc-sync-manifest', required=True, type=Path)
            part.add_argument('--target', type=Path)
        else:
            part.add_argument('--manifest-sha256', required=True)
            if name != 'preflight':
                part.add_argument('--writers-stopped', action='store_true')
            if name == 'migrate':
                part.add_argument('--allow-legacy-upgrade', action='store_true')
    args = vars(parser.parse_args())
    command = args.pop('command')
    try:
        print(json.dumps(globals()[command](**args), sort_keys=True))
    except Exception as error:
        print(json.dumps({'status':'stopped', 'error_type':type(error).__name__, 'reason':str(error)}))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
