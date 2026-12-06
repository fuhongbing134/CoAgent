"""Bounded, injected pre-adapter facts and non-executable U2 diagnostics.

Only a freshly allocated internal fixture can produce the positive fact. This
does not classify natural CLI failures or enable another attempt. Its manifest
is historical evidence for that workspace, not a live filesystem permission.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import threading
import time
import uuid

from workbench.collaboration.attempt_identity import (
    SEMANTIC_VERSION, attempt_for_call, canonical, current_attempt,
    protected_attempt_run, require_job_identity)

EVIDENCE_VERSION = 1
POLICY_VERSION = 1
PRODUCER = 'execution_tracker.pre_adapter.v1'
FACT_STAGE = 'pre_adapter:v1'
QUALIFICATION_STAGE = 'u2_reception:v1'
FAULT_KIND = 'controlled_resource_unavailable_v1'
MAX_ENTRIES = 256
MAX_BYTES = 16 * 1024 * 1024
MAX_SECONDS = 2.0


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def receipt_identity(attempt, protected):
    return {**{key: protected[key] for key in (
        'job_id', 'logical_task_key', 'target_attempt', 'call_id', 'message_id',
        'run_id', 'instance_id', 'fence', 'database_identity', 'attempt_semantic_version')},
        'agent_id': attempt['agent_id'], 'conversation_id': attempt['conversation_id']}


def _metadata(info):
    return dict(device=info.st_dev, inode=info.st_ino, mode=info.st_mode,
                size=info.st_size, mtime_ns=info.st_mtime_ns,
                ctime_ns=info.st_ctime_ns, links=info.st_nlink,
                attributes=getattr(info, 'st_file_attributes', 0))


def _same_file(path_info, descriptor_info):
    # Windows Python path stat and fstat can represent ctime/permission bits
    # differently. Compare cross-source identity/content metadata, then require
    # full stability within each source separately. Keep both actual records.
    return (stat.S_IFMT(path_info.st_mode) == stat.S_IFMT(descriptor_info.st_mode)
            and all(getattr(path_info, key, 0) == getattr(descriptor_info, key, 0) for key in
                    ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_nlink', 'st_file_attributes')))


def _safe_info(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ValueError('link_or_reparse_point')
    if not info.st_ino:
        raise ValueError('file_identity_unavailable')
    if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise ValueError('nonregular_entry')
    if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
        raise ValueError('file_hardlink')
    return info


def _identity(path, *, directory):
    info = _safe_info(path)
    if stat.S_ISDIR(info.st_mode) != directory:
        raise ValueError('scope_type_mismatch')
    return [info.st_dev, info.st_ino]


def capture_manifest(root):
    """Read real files with bounded work and path/FD/directory stability checks.

    Errors are evidence of unknown coverage, never an empty clean directory.
    No exclusions (including .git or caches) are applied inside this scope.
    """
    root = Path(root)
    started = time.monotonic()
    entries = []
    byte_count = 0

    def limit():
        if len(entries) >= MAX_ENTRIES or time.monotonic() - started > MAX_SECONDS:
            raise ValueError('manifest_limit')

    def visit(path, relative):
        nonlocal byte_count
        limit()
        before = _safe_info(path)
        metadata = _metadata(before)
        entry = dict(path=relative, kind='directory' if stat.S_ISDIR(before.st_mode) else 'file', **metadata)
        if stat.S_ISDIR(before.st_mode):
            entries.append(entry)
            # scandir is closed before recursion; the directory is checked again
            # after every child has been read, including its mtime/ctime.
            with os.scandir(path) as iterator:
                children = []
                for item in iterator:
                    limit()
                    if len(entries) + len(children) >= MAX_ENTRIES:
                        raise ValueError('manifest_limit')
                    children.append(item.name)
                children.sort()
            for name in children:
                visit(path / name, name if relative == '.' else relative + '/' + name)
        else:
            if byte_count + before.st_size > MAX_BYTES:
                raise ValueError('manifest_limit')
            flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
            descriptor = os.open(path, flags)
            try:
                opened = os.fstat(descriptor)
                if not _same_file(before, opened):
                    raise ValueError('manifest_race')
                descriptor_metadata = _metadata(opened)
                hasher = hashlib.sha256()
                while True:
                    limit()
                    chunk = os.read(descriptor, 65536)
                    if not chunk:
                        break
                    byte_count += len(chunk)
                    if byte_count > MAX_BYTES:
                        raise ValueError('manifest_limit')
                    hasher.update(chunk)
                if _metadata(os.fstat(descriptor)) != descriptor_metadata:
                    raise ValueError('manifest_race')
                entry['sha256'] = hasher.hexdigest()
                entry['descriptor_metadata'] = descriptor_metadata
            finally:
                os.close(descriptor)
            entries.append(entry)
        if _metadata(_safe_info(path)) != metadata:
            raise ValueError('manifest_race')

    try:
        if not stat.S_ISDIR(_safe_info(root).st_mode):
            raise ValueError('scope_type_mismatch')
        visit(root, '.')
        if time.monotonic() - started > MAX_SECONDS:
            raise ValueError('manifest_limit')
        status, reason = 'complete', ''
    except (OSError, ValueError) as error:
        status = 'unknown'
        reason = str(error) if isinstance(error, ValueError) else type(error).__name__
    return dict(version=1, captured_at=now(), status=status, reason=reason,
                entries=entries, sha256=digest(entries), bytes_read=byte_count)


class ControlledPreflightFailure(RuntimeError):
    """A fixed injected fault, independent of Execution.dispatch_error."""


class ControlledPreflight:
    """Internal single-use driver; no Web, prompt, callback or environment hook.

    create() owns allocation, so a caller cannot designate an existing project
    or database as a clean fixture. Trusted Python code is the boundary here;
    arbitrary code/DB modification by the host is not a supported adversary.
    """
    def __init__(self):
        raise TypeError('Use ControlledPreflight.create with a new directory')

    @classmethod
    def create(cls, new_root):
        if cls is not ControlledPreflight:
            raise TypeError('Controlled preflight does not accept subclasses')
        root = Path(new_root).expanduser().absolute()
        root.mkdir(mode=0o700, exist_ok=False)
        workspace, managed = root / 'workspace', root / 'managed'
        workspace.mkdir(mode=0o700)
        managed.mkdir(mode=0o700)
        database = managed / 'controlled.db'
        database.touch(mode=0o600, exist_ok=False)
        self = object.__new__(cls)
        self.root, self.workspace, self.managed, self.database = root, workspace, managed, database
        self._identities = tuple(_identity(path, directory=kind) for path, kind in
                                 ((root, True), (workspace, True), (managed, True), (database, False)))
        self._lock = threading.Lock()
        self._consumed = False
        self._fixture_id = uuid.uuid4().hex
        return self

    def _check_scope(self, database, working_directory):
        # Retain and lstat the original paths, before resolving the execution's
        # cwd. A replaced root/junction must not be hidden by Path.resolve().
        paths = ((self.root, True), (self.workspace, True), (self.managed, True), (self.database, False))
        if tuple(_identity(path, directory=kind) for path, kind in paths) != self._identities:
            raise ValueError('Controlled scope identity changed')
        if (Path(database).resolve(strict=True) != self.database.resolve(strict=True)
                or Path(working_directory).resolve(strict=True) != self.workspace.resolve(strict=True)
                or _identity(Path(working_directory), directory=True) != self._identities[1]):
            raise ValueError('Controlled database or actual working directory mismatch')

    def consume(self, database, working_directory, identity, arbitration_resource):
        """Tracker calls this outside job/SQL locks, then verifies identity again."""
        with self._lock:
            if self._consumed:
                raise ValueError('Controlled preflight already consumed; no replay')
            self._consumed = True
            self._check_scope(database, working_directory)
            if (arbitration_resource['kind'] == 'posix_file_lock'
                    and Path(arbitration_resource['path']).resolve().is_relative_to(self.workspace.resolve())):
                raise ValueError('Framework arbitration lock overlaps controlled workspace')
            before = capture_manifest(self.workspace)
            # The fixed temporary failure happens here. No user callback,
            # resolver, adapter, process, session, network or file write runs.
            after = capture_manifest(self.workspace)
            self._check_scope(database, working_directory)
        old = {item['path']: item for item in before['entries']}
        new = {item['path']: item for item in after['entries']}
        changed = sorted(path for path in old.keys() | new.keys() if old.get(path) != new.get(path))
        complete = before['status'] == after['status'] == 'complete'
        clean = complete and not changed
        scope = dict(fixture_id=self._fixture_id, root=str(self.root),
            root_identity=self._identities[0], working_directory=str(self.workspace),
            workspace_identity=self._identities[1], database=str(self.database),
            database_identity=self._identities[3], managed_directory=str(self.managed),
            management_identity=self._identities[2],
            management_scope=dict(sqlite_paths_may_write=[str(self.database) + suffix for suffix in
                ('', '-wal', '-shm', '-journal', '.migration.lock')],
                paths_are_candidates_not_existence_claims=True,
                job_arbitration=arbitration_resource,
                driver_output=dict(created_by_this_attempt=False, later_export_is_separate_driver_action=True)),
            ownership='new_internal_single_use_fixture')
        return dict(evidence_version=EVIDENCE_VERSION, policy_version=POLICY_VERSION,
            producer=PRODUCER, injected=True, collected_at=now(), identity=identity,
            classification=FAULT_KIND, scope=scope,
            file_changes='absent' if clean else 'unknown',
            file_evidence=dict(before=before, after=after, changed_paths=changed,
                attribution='no_change_in_complete_scope' if clean else 'unknown',
                coverage='controlled_workspace_only'),
            external_effects='absent',
            external_basis='fixed_failure_before_adapter_session_resolver_or_cli',
            retry_allowed=False, automatic_retry_enabled=False, rollback=False)


def append_fact(db, attempt, details):
    """Called only in the tracker's protected boundary transaction."""
    db.execute('''INSERT INTO collab_attempt_evidence
        (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
        VALUES (?,?,?,?,?,?,?,?,?)''', (attempt['job_id'], attempt['logical_task_key'], attempt['target_attempt'],
        FACT_STAGE, PRODUCER, FAULT_KIND, 'Injected failure before adapter entry', now(), canonical(details)))


def _row(db, sql, values):
    cursor = db.execute(sql, values)
    row = cursor.fetchone()
    return dict(zip((column[0] for column in cursor.description), row)) if row is not None else None


def _string_list(value):
    if (not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value)
            or len(set(value)) != len(value)):
        raise ValueError('Expected a list of unique nonempty strings')
    return value


def evaluate_u2(db, job_id, call_id):
    """Read current DB conditions against historical facts; never grant a permit.

    The caller supplies a consistent DB transaction. This does not rescan the
    workspace, allocate a candidate, change a task, or charge another call.
    """
    result = dict(evidence_version=EVIDENCE_VERSION, policy_version=POLICY_VERSION,
        evaluated_at=now(), eligible=False, reasons=[], retry_allowed=False,
        automatic_retry_enabled=False, rollback=False,
        file_changes='unknown', external_effects='unknown', injected=False,
        evaluation_scope='current_database_snapshot_with_historical_manifest',
        filesystem_rescanned=False, future_execution_requires_revalidation=True)
    reasons = result['reasons']
    attempt = attempt_for_call(db, job_id, call_id)
    if attempt is None:
        reasons.append('original_attempt_missing')
        return result
    from workbench.execution.admission_retry import fact_for, evaluate as evaluate_admission
    natural = fact_for(db, attempt)
    if natural is not None:
        result.update(evaluate_admission(db, job_id, call_id))
        result.update(job_id=job_id, logical_task_key=attempt['logical_task_key'],
            target_attempt=attempt['target_attempt'], call_id=call_id, message_id=attempt['message_id'], run_id=None,
            evaluation_scope='original_runless_admission_before_business_capability',
            observed_host_epoch=natural['epoch'], evidence_basis=natural['effect_basis'])
        return result
    result.update(job_id=job_id, logical_task_key=attempt['logical_task_key'],
                  target_attempt=attempt['target_attempt'], call_id=call_id,
                  message_id=attempt['message_id'], run_id=attempt['run_id'])
    if (attempt['role'] != 'collaborator' or attempt['original_task_id'] is None
            or attempt['logical_task_key'] != canonical(['task', attempt['original_task_id']])):
        reasons.append('role_not_supported')
        return result
    if attempt['semantic_version'] != SEMANTIC_VERSION or attempt['target_attempt'] not in (1, 2) or not current_attempt(db, attempt):
        reasons.append('attempt_not_current_or_supported')
    try:
        require_job_identity(db, job_id)
    except ValueError:
        reasons.append('job_identity_unverified')
    run, protected = protected_attempt_run(db, attempt)
    fact_row = _row(db, '''SELECT source,classification,details_json FROM collab_attempt_evidence
        WHERE job_id=? AND logical_task_key=? AND target_attempt=? AND stage=?''',
        (job_id, attempt['logical_task_key'], attempt['target_attempt'], FACT_STAGE))
    try:
        fact = json.loads(fact_row['details_json']) if fact_row else None
        boundary = protected.get('adapter_boundary') if protected else None
        valid = (isinstance(fact, dict) and fact_row['source'] == PRODUCER
            and fact_row['classification'] == FAULT_KIND and fact.get('classification') == FAULT_KIND
            and fact.get('evidence_version') == EVIDENCE_VERSION and fact.get('policy_version') == POLICY_VERSION
            and fact.get('producer') == PRODUCER and fact.get('injected') is True
            and isinstance(boundary, dict) and boundary.get('version') == 1
            and boundary.get('state') == 'blocked' and boundary.get('producer') == PRODUCER
            and boundary.get('receipt_sha256') == digest(fact)
            and fact.get('identity') == boundary.get('identity') == receipt_identity(attempt, protected)
            and isinstance(fact.get('scope'), dict))
    except (ValueError, TypeError, AttributeError, KeyError):
        fact, valid = None, False
    if not valid:
        reasons.append('trusted_pre_adapter_evidence_missing')
    else:
        result['injected'] = True
        result['manifest_collected_at'] = fact.get('collected_at')
        result['controlled_scope'] = fact['scope']
        result['file_changes'] = fact.get('file_changes', 'unknown')
        result['external_effects'] = fact.get('external_effects', 'unknown')
        if fact.get('file_changes') != 'absent' or fact.get('external_effects') != 'absent':
            reasons.append('effects_present_or_unknown')
        if db.execute("SELECT 1 FROM execution_runs WHERE run_id!=? AND state IN ('pending','running','quiescing')",
                      (attempt['run_id'],)).fetchone():
            reasons.append('controlled_scope_has_another_active_run')
    if (run is None or run['state'] != 'failed' or run['cancel_requested']
            or protected.get('exit_evidence') != 'not_started' or protected.get('pid') is not None
            or protected.get('created_filetime') is not None or protected.get('resume') != 'not_requested'):
        reasons.append('original_run_not_verified_unstarted_failure')
    call = _row(db, 'SELECT * FROM collab_calls WHERE job_id=? AND call_id=?', (job_id, call_id))
    task = _row(db, 'SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?', (job_id, attempt['original_task_id']))
    message = _row(db, 'SELECT * FROM workbench_messages WHERE id=?', (attempt['message_id'],))
    if (call is None or call['state'] != 'failed' or call['role'] != 'collaborator'
            or call['agent_id'] != attempt['agent_id'] or task is None or task['state'] != 'failed'
            or task['agent_id'] != attempt['agent_id'] or task['instruction'] != attempt['instruction']
            or message is None or message['status'] != 'failed'
            or message['sender_id'] != attempt['agent_id'] or message['recipient_id'] != 'user'
            or message['conversation_id'] != attempt['conversation_id']):
        reasons.append('original_failure_not_settled')
    job = _row(db, 'SELECT * FROM collab_jobs WHERE job_id=?', (job_id,))
    life = _row(db, 'SELECT * FROM collab_lifecycle WHERE job_id=?', (job_id,))
    binding = _row(db, 'SELECT * FROM collab_bindings WHERE job_id=?', (job_id,))
    if (job is None or job['stopped'] or life is None or life['phase'] != 'working'
            or binding is None or binding['conversation_id'] != attempt['conversation_id']):
        reasons.append('job_no_longer_permits_work')
    else:
        try:
            plan = json.loads(job['plan'])
            if not isinstance(plan, dict) or not isinstance(plan.get('tasks'), list) or not isinstance(plan.get('owner_id'), str):
                raise ValueError('Invalid current plan')
            planned = next((item for item in plan['tasks'] if item['task_id'] == attempt['original_task_id']), None)
            dependencies = _string_list(json.loads(task['deps'])) if task is not None else None
            if (planned is None or task is None or planned['agent_id'] != attempt['agent_id']
                    or planned['instruction'] != attempt['instruction']
                    or _string_list(planned['depends_on']) != dependencies):
                reasons.append('original_task_definition_changed')
            auth = db.execute('SELECT targets FROM collab_authorizations WHERE job_id=?', (job_id,)).fetchone()
            targets = _string_list(json.loads(auth[0])) if auth else []
            if attempt['agent_id'] != plan['owner_id'] and attempt['agent_id'] not in targets:
                reasons.append('current_authorization_missing')
            completed = {row[0] for row in db.execute("SELECT task_id FROM collab_tasks WHERE job_id=? AND state='completed'", (job_id,))}
            if dependencies is None or not set(dependencies) <= completed:
                reasons.append('dependencies_no_longer_ready')
        except (ValueError, KeyError, TypeError):
            reasons.append('current_plan_unverified')
        result['budget'] = dict(used=life['used'], round_limit=life['round_limit'], hypothetical_attempt_cost=1, retained_capacity=2)
        if type(life['used']) is not int or type(life['round_limit']) is not int or life['used'] < 1:
            reasons.append('budget_unverified')
        elif life['used'] + 1 + 2 > life['round_limit']:
            reasons.append('insufficient_budget_with_retained_capacity')
    if db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved'", (job_id,)).fetchone():
        reasons.append('another_call_pending')
    from workbench.execution.stop_start_arbitration import collaboration_runs_released
    domain = _row(db, 'SELECT * FROM execution_domains WHERE agent_id=? AND conversation_id=?',
                  (attempt['agent_id'], attempt['conversation_id']))
    if (domain is None or domain['state'] != 'idle' or domain['owner_run_id'] is not None
            or not collaboration_runs_released(db, job_id)):
        reasons.append('execution_occupancy_not_released')
    result['eligible'] = not reasons
    return result


def record_u2_reception(db, job_id, call_id):
    """Append once, after the real failed call/task/message have been settled."""
    attempt = attempt_for_call(db, job_id, call_id)
    if attempt is None:
        return False
    if not db.execute('''SELECT 1 FROM collab_attempt_evidence
        WHERE job_id=? AND logical_task_key=? AND target_attempt=? AND stage=?''',
        (job_id, attempt['logical_task_key'], attempt['target_attempt'], FACT_STAGE)).fetchone():
        from workbench.execution.admission_retry import record_reception
        return record_reception(db, job_id, call_id)
    result = evaluate_u2(db, job_id, call_id)
    cursor = db.execute('''INSERT OR IGNORE INTO collab_attempt_evidence
        (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
        VALUES (?,?,?,?,?,?,?,?,?)''', (job_id, attempt['logical_task_key'], attempt['target_attempt'],
        QUALIFICATION_STAGE, 'collaboration_lifecycle.u2.v1',
        'eligible_at_reception' if result['eligible'] else 'ineligible_at_reception',
        ','.join(result['reasons']), now(), canonical(result)))
    return cursor.rowcount == 1
