"""Single-target management closure. Never discovers or kills historical PIDs.

All SQL helpers participate in the caller's write transaction. Physical exit,
management authorization and acceptance of a new backend identity stay separate.
"""
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
import json
import hashlib
import sqlite3
import threading
import uuid
from functools import wraps

from workbench.execution.execution_inspection import canonical_adapter
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.execution.stop_start_arbitration import JobArbitration, quarantine_abandoned
from workbench.storage.database_schema import require_current


class RecoveryConflict(RuntimeError):
    pass


def rows(db, sql, args=()):
    cursor = db.execute(sql, args)
    names = [c[0] for c in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def one(db, sql, args=()):
    found = rows(db, sql, args)
    return found[0] if found else None


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def revoked(db, *, run_id=None, job_id=None, message_id=None):
    return bool(db.execute('''SELECT 1 FROM execution_recovery_operations
        WHERE target_run_id=? OR source_job_id=? OR source_message_id=? LIMIT 1''',
        (run_id, job_id, message_id)).fetchone())


def require_job_open(db, job_id):
    if revoked(db, job_id=job_id):
        raise RecoveryConflict('旧任务已异常关闭，不再接收写回或派发。')


def require_source_authority(db, message_id, *, token=None, mode='running_write', source=None):
    """Validate the immutable producer, on the SAME connection as its mutation."""
    message = one(db, 'SELECT * FROM workbench_messages WHERE id=?', (message_id,))
    if not message or revoked(db, message_id=message_id):
        raise RecoveryConflict('Original message is missing or management-closed')
    matches = rows(db, 'SELECT * FROM execution_runs WHERE source_message_id=?', (message_id,))
    if mode == 'admission_failure':
        if matches or message['status'] != 'pending' or source is None:
            raise RecoveryConflict('Admission failure requires the fixed unadmitted pending source')
        if tuple(message[k] for k in ('conversation_id', 'sender_id', 'recipient_id', 'created_at')) != tuple(source):
            raise RecoveryConflict('Original message creation identity changed')
        attempt = one(db, 'SELECT * FROM collab_attempts WHERE message_id=?', (message_id,))
        if attempt:
            require_job_open(db, attempt['job_id'])
            if attempt['run_id'] is not None:
                raise RecoveryConflict('Admitted attempt requires its run token')
        return None
    if mode not in {'running_write', 'terminal_receive'} or len(matches) != 1:
        raise RecoveryConflict('Unique original run required')
    run = matches[0]
    require_job_open(db, run['source_job_id'])
    if revoked(db, run_id=run['run_id']):
        raise RecoveryConflict('Run management authority was revoked')
    if (token is None or (token.run_id, token.instance_id) != (run['run_id'], run['instance_id'])
            or message['conversation_id'] != run['conversation_id'] or message['sender_id'] != run['agent_id']
            or message['recipient_id'] != 'user'):
        raise RecoveryConflict('Original run/source token required')
    if mode == 'running_write':
        domain = one(db, 'SELECT * FROM execution_domains WHERE agent_id=? AND conversation_id=?',
                     (run['agent_id'], run['conversation_id']))
        if (not domain or (domain['owner_run_id'], domain['instance_id'], domain['fence']) !=
                (token.run_id, token.instance_id, token.fence) or domain['state'] == 'idle'
                or run['state'] not in {'pending', 'running', 'quiescing'}):
            raise RecoveryConflict('Run no longer owns its execution domain')
    else:
        result = json.loads(run['config_snapshot']).get('recovery_result', {})
        if (run['state'] not in {'completed', 'failed', 'cancelled'} or result.get('identity_rejected')
                or result.get('dispatch_allowed') is False):
            raise RecoveryConflict('Original terminal result is not acceptable')
        producer = json.loads(run['config_snapshot']).get('execution_identity', {})
        if run['source_kind'] != 'collaboration' and (producer.get('fence') != token.fence
                or producer.get('exit_evidence') not in {'confirmed', 'not_started'}):
            raise RecoveryConflict('Original normal exit producer required')
        from workbench.execution.stop_start_arbitration import collaboration_runs_released
        if run['source_kind'] == 'collaboration' and not collaboration_runs_released(
                db, run['source_job_id'], run['source_call_id']):
            raise RecoveryConflict('Original execution exit remains unverified')
    return run


class RecoveryRegistry:
    """Short, process-local lifecycle bookkeeping. No lock crosses user code/SQL."""
    def __init__(self):
        self.lock = threading.RLock()
        self.runs = {}
        self.tails = {}
        self.claimed = set()

    def register(self, path, token, job_id, message_id):
        with self.lock:
            key = (str(Path(path).resolve()), token.run_id)
            if key in self.runs:
                raise RecoveryConflict('A run cannot re-enter ACTIVE')
            self.runs[key] = dict(token=token, job_id=job_id, message_id=message_id, state='ACTIVE')

    def finalizing(self, path, token):
        with self.lock:
            item = self.runs.get((str(Path(path).resolve()), token.run_id))
            if item and item['state'] == 'ACTIVE':
                item['state'] = 'FINALIZING'

    def detach_message(self, path, message_id):
        path = str(Path(path).resolve())
        with self.lock:
            for (database, _), item in self.runs.items():
                if database == path and item['message_id'] == message_id:
                    item['tail_finished'] = True
            self._publish(path)

    def _publish(self, path):
        for (database, _), item in self.runs.items():
            if (database == path and item.get('tail_finished') and item['state'] != 'CONSUMED'
                    and not self.tails.get((path, item['job_id']), 0)):
                item['state'] = 'DETACHED'

    @contextmanager
    def job_tail(self, path, job_id):
        key = (str(Path(path).resolve()), job_id)
        with self.lock:
            self.tails[key] = self.tails.get(key, 0) + 1
        try:
            yield
        finally:
            with self.lock:
                self.tails[key] -= 1
                self._publish(key[0])

    @contextmanager
    def claim(self, path, run, instance_id, related):
        path = str(Path(path).resolve())
        key = (path, run['run_id'])
        with self.lock:
            for candidate in related:
                if candidate['instance_id'] == instance_id:
                    item = self.runs.get((path, candidate['run_id']))
                    if not item or item['state'] != 'DETACHED':
                        raise RecoveryConflict('原任务仍在运行或正常收尾，不能抢占。')
            if self.tails.get((path, run['source_job_id']), 0) or key in self.claimed:
                raise RecoveryConflict('原任务仍在收尾或正在处理，请稍后重试。')
            self.claimed.add(key)
        try:
            yield
        finally:
            with self.lock:
                self.claimed.discard(key)


REGISTRY = RecoveryRegistry()


def job_tail_scope(path, job_id):
    def decorate(function):
        @wraps(function)
        def guarded(*args, **kwargs):
            with REGISTRY.job_tail(path, job_id):
                return function(*args, **kwargs)
        return guarded
    return decorate


def job_tail_method(function):
    @wraps(function)
    def guarded(self, job_id, *args, **kwargs):
        with REGISTRY.job_tail(self.store.path, job_id):
            return function(self, job_id, *args, **kwargs)
    return guarded


def terminal_source(db, job_id, call_id, message_id):
    """Recover the fixed original producer, never a current/replacement attempt."""
    from workbench.collaboration.attempt_identity import attempt_for_call, protected_attempt_run
    from workbench.execution.execution_tracking import RunToken
    attempt = attempt_for_call(db, job_id, call_id)
    if attempt is None or attempt['message_id'] != message_id:
        raise RecoveryConflict('Original reception attempt required')
    run, protected = protected_attempt_run(db, attempt)
    if not run or not protected:
        raise RecoveryConflict('Message/call association mismatch: original reception run required')
    return require_source_authority(db, message_id, token=RunToken(run['run_id'], run['instance_id'], protected['fence']),
                                    mode='terminal_receive')


def quarantined(db, adapter, session_id, scope=None):
    if not session_id:
        return False
    return bool(db.execute('''SELECT 1 FROM execution_session_quarantine
        WHERE adapter_id=? AND session_id=? AND (scope_kind='unknown' OR ? IS NULL OR scope_key=?) LIMIT 1''',
        (canonical_adapter(adapter), session_id, scope, scope)).fetchone())



def legacy_binding_snapshot(db, adapter, room):
    adapter = canonical_adapter(adapter)
    aliases = {'codex': ('codex',), 'dsh': ('dsh','deepseek-harness','deepseek-harness-headless'),
               'grok': ('grok','grok-headless')}[adapter]
    placeholders = ','.join('?' for _ in aliases)
    return dict(binding=[list(row) for row in db.execute(
        'SELECT agent_id,session_id,updated_at FROM workbench_agent_sessions WHERE conversation_id=? AND agent_id IN ('+placeholders+') ORDER BY agent_id',
        (room,*aliases))], codex=[list(row) for row in db.execute(
        'SELECT codex_thread_id,updated_at FROM workbench_sessions WHERE conversation_id=?', (room,))] if adapter == 'codex' else [])


def session_inventory(db):
    """Visible identities only; the absence of an unreported private ID proves nothing."""
    inventory = []
    for binding in rows(db, 'SELECT * FROM execution_sessions'):
        adapter = canonical_adapter(binding['adapter_id'] or binding['agent_id'])
        if binding['session_id']:
            inventory.append(dict(adapter=adapter, scope=binding['backend_scope'], sid=binding['session_id'],
                                  agent=binding['agent_id'], room=binding['conversation_id'], source='execution_sessions'))
        candidates = json.loads(binding['legacy_candidates_json'])
        if not isinstance(candidates, list) or any(not isinstance(c, dict) for c in candidates):
            raise RecoveryConflict('Invalid visible session inventory')
        for candidate in candidates:
            sid = candidate.get('session_id')
            if sid:
                inventory.append(dict(adapter=canonical_adapter(candidate.get('adapter_id') or
                    candidate.get('original_agent_key') or binding['agent_id']), scope=candidate.get('backend_scope'),
                    sid=sid, agent=binding['agent_id'], room=binding['conversation_id'], source='candidate'))
    for binding in rows(db, "SELECT 'codex' AS agent_id,conversation_id,codex_thread_id AS session_id,updated_at,'workbench_sessions' AS source_table FROM workbench_sessions") + rows(
            db, "SELECT agent_id,conversation_id,session_id,updated_at,'workbench_agent_sessions' AS source_table FROM workbench_agent_sessions"):
        inventory.append(dict(adapter=canonical_adapter(binding['agent_id']), scope=None, sid=binding['session_id'],
                              agent=canonical_agent(binding['agent_id']), room=binding['conversation_id'], source='legacy',
                              table=binding['source_table'], binding_key=binding['agent_id'], updated_at=binding['updated_at']))
    for run in rows(db, "SELECT * FROM execution_runs WHERE state IN ('pending','running','quiescing')"):
        snapshot = json.loads(run['config_snapshot'])
        selection = snapshot.get('legacy_selection', {})
        adapter = canonical_adapter(run['agent_id'])
        observed = []
        for binding in selection.get('binding', []):
            if isinstance(binding, list) and len(binding) == 3:
                observed.append((binding[1], None, 'original_selection'))
        for binding in selection.get('codex', []):
            if isinstance(binding, list) and len(binding) == 2:
                observed.append((binding[0], None, 'original_selection'))
        claim = snapshot.get('session_claim', {})
        session_identity = snapshot.get('session_identity', claim)
        session_id = claim.get('expected_id')
        if session_id:
            observed.append((session_id, session_identity.get('backend_scope'), 'original_claim'))
        observation = snapshot.get('session_observation', {})
        for sid in observation.get('observed_ids', []):
            observed.append((sid, session_identity.get('backend_scope'), 'observed_session'))
        for sid, scope, source in observed:
            inventory.append(dict(adapter=adapter, scope=scope, sid=sid, agent=run['agent_id'],
                                  room=run['conversation_id'], source=source, run_id=run['run_id']))
    for item in inventory:
        if not isinstance(item['sid'], str) or not item['sid'].strip():
            raise RecoveryConflict('Invalid visible backend session ID')
    return inventory


def canonical_agent(agent):
    return {'dsh': 'deepseek-harness'}.get(canonical_adapter(agent), canonical_adapter(agent))


def check_new_identity(db, run, adapter, sid, scope=None):
    if not isinstance(sid, str) or not sid.strip() or not all(c.isalnum() or c in '._-' for c in sid):
        raise RecoveryConflict('Missing or invalid fresh backend session ID')
    if quarantined(db, adapter, sid, scope):
        raise RecoveryConflict('Fresh session returned an isolated old identity')
    for item in session_inventory(db):
        if item.get('run_id') == run['run_id']:
            continue  # This producer's just-observed ID is the value under validation.
        if (item['adapter'] == canonical_adapter(adapter) and item['sid'] == sid
                and (scope is None or item['scope'] is None or scope == item['scope'])):
            own = (canonical_agent(item['agent']), item['room']) == (canonical_agent(run['agent_id']), run['conversation_id'])
            if not own or item['source'] != 'execution_sessions':
                raise RecoveryConflict('Fresh backend identity conflicts with a known binding')


@contextmanager
def bounded_event_lock(lock):
    if lock is None:
        yield
        return
    if not lock.acquire(timeout=5):
        raise RecoveryConflict('原任务事件仍在处理，本次未关闭，请稍后重试。')
    try:
        yield
    finally:
        lock.release()


class RecoveryCoordinator:
    def __init__(self, path, instance_id, *, event_lock=None, enabled=False, database_identity=None):
        self.path = Path(path).resolve()
        self.instance_id = instance_id
        self.event_lock = event_lock
        self.enabled = enabled
        self.database_identity = database_identity
        if enabled and database_identity is None:
            from workbench.collaboration.attempt_identity import database_identity as physical_identity
            with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True)) as db:
                self.database_identity = physical_identity(db)

    @contextmanager
    def connection(self, *, write=False):
        with MigrationBarrier(self.path), closing(sqlite3.connect(
                self.path.as_uri() + ('?mode=rw' if write else '?mode=ro'), uri=True, timeout=10)) as db:
            from workbench.collaboration.attempt_identity import database_identity
            require_current(db)
            if not self.database_identity or database_identity(db) != self.database_identity:
                raise RecoveryConflict('Database physical identity changed')
            db.execute('PRAGMA foreign_keys=ON')
            with db:
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                yield db
                if database_identity(db) != self.database_identity:
                    raise RecoveryConflict('Database physical identity changed during closure')

    def target(self, db, agent, room):
        domain = one(db, 'SELECT * FROM execution_domains WHERE agent_id=? AND conversation_id=?', (agent, room))
        unfinished = rows(db, "SELECT * FROM execution_runs WHERE agent_id=? AND conversation_id=? AND state IN ('pending','running','quiescing')", (agent, room))
        if not unfinished and (not domain or domain['state'] == 'idle'):
            return None
        if (not domain or len(unfinished) != 1 or domain['owner_run_id'] != unfinished[0]['run_id']
                or domain['instance_id'] != unfinished[0]['instance_id'] or domain['state'] == 'idle'):
            raise RecoveryConflict('旧占用身份不唯一或关联不一致，未关闭任何目标。')
        run = unfinished[0]
        collaboration = run['source_kind'] == 'collaboration'
        if (run['source_kind'] not in {'workbench','collaboration','docs_qa'}
                or (collaboration and not (run['source_job_id'] and run['source_call_id']))
                or (not collaboration and (run['source_job_id'] is not None or run['source_call_id'] is not None))):
            raise RecoveryConflict('Original collaboration association is ambiguous')
        if run['source_kind'] != 'collaboration' and (
                db.execute('SELECT 1 FROM collab_attempts WHERE message_id=? OR run_id=?', (run['source_message_id'],run['run_id'])).fetchone()
                or db.execute('SELECT 1 FROM collaboration_entry_results WHERE message_id=?', (run['source_message_id'],)).fetchone()
                or db.execute("SELECT 1 FROM collab_bindings WHERE job_id=?", ('entry-'+str(run['source_message_id']),)).fetchone()):
            raise RecoveryConflict('Collaboration source cannot be relabelled for recovery')
        message = one(db, 'SELECT * FROM workbench_messages WHERE id=?', (run['source_message_id'],))
        if not message or (message['conversation_id'], message['sender_id'], message['recipient_id']) != (room, agent, 'user'):
            raise RecoveryConflict('Original message association is ambiguous')
        if run['source_kind'] == 'docs_qa':
            from workbench.documents.source import validate_source_event
            try:
                validate_source_event(message, run)
            except ValueError as error:
                raise RecoveryConflict('Original docs source authority is invalid') from error
        elif room.startswith('docs:'):
            raise RecoveryConflict('Reserved docs source cannot be relabelled')
        if db.execute('SELECT count(*) FROM execution_runs WHERE source_message_id=?', (run['source_message_id'],)).fetchone()[0] != 1:
            raise RecoveryConflict('Original message has multiple execution associations')
        associated = rows(db, 'SELECT * FROM execution_runs WHERE source_job_id=?', (run['source_job_id'],)) if run['source_job_id'] else [run]
        attempts = rows(db, 'SELECT * FROM collab_attempts WHERE job_id=? ORDER BY rowid', (run['source_job_id'],))
        if run['source_kind'] == 'collaboration':
            exact = [a for a in attempts if a['run_id'] == run['run_id'] and a['message_id'] == run['source_message_id']
                     and a['call_id'] == run['source_call_id'] and a['agent_id'] == agent and a['conversation_id'] == room]
            if len(exact) != 1:
                raise RecoveryConflict('Original attempt association is incomplete')
            from workbench.collaboration.attempt_identity import protected_attempt_run
            original, protected = protected_attempt_run(db, exact[0])
            if original is None or protected is None or original['run_id'] != run['run_id']:
                raise RecoveryConflict('Original protected attempt/run identity is incomplete')
        inventory = session_inventory(db)
        own = [i for i in inventory if (canonical_agent(i['agent']), i['room']) == (canonical_agent(agent), room)]
        relevant = [i for i in inventory if i in own or any(i['adapter'] == original['adapter'] and i['sid'] == original['sid']
            and (i['scope'] is None or original['scope'] is None or i['scope'] == original['scope']) for original in own)]
        session = one(db, 'SELECT * FROM execution_sessions WHERE agent_id=? AND conversation_id=?', (agent, room))
        if session and session['owner_run_id'] is not None and (session['owner_run_id'], session['instance_id']) != (run['run_id'], run['instance_id']):
            raise RecoveryConflict('Related session owner does not match the selected old run')
        return dict(database_identity=self.database_identity, run=run, domain=domain, message=message, related=associated, attempts=attempts,
                    job_snapshot={table: rows(db, 'SELECT * FROM '+table+' WHERE job_id=? ORDER BY rowid', (run['source_job_id'],))
                                  for table in ('collab_jobs','collab_lifecycle','collab_calls','collab_tasks','collab_events')},
                    inventory=relevant, session=session)

    def pending_source(self, agent, room):
        if not self.eligible(agent, room):
            return None
        with self.connection() as db:
            snapshot = self.target(db, agent, room)
            return snapshot['run']['source_message_id'] if snapshot else None

    def eligible(self, agent, room):
        if not self.enabled or not self.instance_id:
            return False
        try:
            with self.connection() as db:
                snapshot = self.target(db, agent, room)
            if not snapshot:
                return False
            with REGISTRY.claim(self.path, snapshot['run'], self.instance_id, snapshot['related']):
                return True
        except (RecoveryConflict, sqlite3.Error, ValueError):
            return False

    def trigger_source(self, db, agent, room, message_id, user_message_id=None):
        message = one(db, 'SELECT * FROM workbench_messages WHERE id=?', (message_id,))
        if not message or (message['conversation_id'], message['sender_id'], message['recipient_id']) != (room, agent, 'user'):
            raise RecoveryConflict('New message identity does not match the closure request')
        source = dict(message_id=message_id, agent_id=agent, conversation_id=room)
        if room.startswith('docs:'):
            from workbench.documents.source import validate_source_event
            try:
                validate_source_event(message)
            except ValueError as error:
                raise RecoveryConflict('New docs request authority is invalid') from error
            if user_message_id is not None:
                raise RecoveryConflict('Docs requests do not borrow ordinary user messages')
            source['content_sha256'] = hashlib.sha256(message['content'].encode('utf-8')).hexdigest()
        if user_message_id is not None:
            user = one(db, 'SELECT * FROM workbench_messages WHERE id=?', (user_message_id,))
            if not user or user['conversation_id'] != room or user['sender_id'] != 'user' or user['recipient_id'] not in (agent, 'all'):
                raise RecoveryConflict('Original user request identity changed')
            source.update(user_message_id=user_message_id, user_created_at=user['created_at'],
                recipient_id=user['recipient_id'], content_sha256=hashlib.sha256(user['content'].encode('utf-8')).hexdigest())
        return source

    def close_for_request(self, agent, room, trigger_message_id, *, user_message_id=None, fail_at=None):
        if not self.enabled or not self.instance_id:
            return None
        with self.connection() as db:
            previous = one(db, 'SELECT before_json,result_json FROM execution_recovery_operations WHERE trigger_message_id=?', (trigger_message_id,))
            if previous:
                original_source = json.loads(previous['before_json'])['trigger_source']
                if user_message_id is not None and user_message_id != original_source.get('user_message_id'):
                    raise RecoveryConflict('New request identity was reused with a different user message')
                if self.trigger_source(db, agent, room, trigger_message_id, original_source.get('user_message_id')) != original_source:
                    raise RecoveryConflict('New request identity or content changed')
                return json.loads(previous['result_json'])
            trigger_source = self.trigger_source(db, agent, room, trigger_message_id, user_message_id)
            snapshot = self.target(db, agent, room)
        if not snapshot:
            return None
        run = snapshot['run']
        gate = JobArbitration(self.path, run['source_job_id']) if run['source_job_id'] else None
        with REGISTRY.claim(self.path, run, self.instance_id, snapshot['related']):
            lock = self.event_lock if gate else None
            if callable(lock):
                lock = lock(run['source_job_id'])
            with bounded_event_lock(lock):
                with gate.hold() if gate else nullcontext(False) as abandoned:
                    if abandoned:
                        with self.connection(write=True) as db:
                            gate.check_identity()
                            quarantine_abandoned(db, run['source_job_id'], entry_message_id=run['source_message_id']
                                if run['source_call_id'] == 'entry' else None)
                        raise RecoveryConflict('原任务仲裁异常，已保留保护状态，请重新提交新请求。')
                    with self.connection(write=True) as db:
                        if gate:
                            gate.check_identity()
                        if self.trigger_source(db, agent, room, trigger_message_id, user_message_id) != trigger_source:
                            raise RecoveryConflict('New request content changed before closure')
                        if self.target(db, agent, room) != snapshot:
                            raise RecoveryConflict('旧占用记录已变化，本次未关闭。')
                        trigger = one(db, 'SELECT * FROM workbench_messages WHERE id=?', (trigger_message_id,))
                        if not trigger or (trigger['conversation_id'], trigger['sender_id'], trigger['recipient_id'], trigger['status']) != (room, agent, 'user', 'pending'):
                            raise RecoveryConflict('Fixed new request source required')
                        if db.execute('SELECT 1 FROM execution_runs WHERE source_message_id=?', (trigger_message_id,)).fetchone():
                            raise RecoveryConflict('This new request already has an execution')
                        identities = [i for i in snapshot['inventory'] if
                            (canonical_agent(i['agent']), i['room']) == (canonical_agent(agent), room)]
                        for identity in identities:
                            for other in snapshot['inventory']:
                                if (other['adapter'] == identity['adapter'] and other['sid'] == identity['sid']
                                        and (other['scope'] is None or identity['scope'] is None or other['scope'] == identity['scope'])
                                        and (canonical_agent(other['agent']), other['room']) != (canonical_agent(agent), room)):
                                    raise RecoveryConflict('旧session与其他目标共享，本次未关闭。')
                        operation = uuid.uuid4().hex
                        result = dict(version=1, operation_id=operation, old_run_id=run['run_id'],
                            source_message_id=run['source_message_id'], trigger_message_id=trigger_message_id,
                            state='recovery_closed', exit_confirmed=bool(run['exit_confirmed']),
                            notice='旧任务已关闭；' + ('执行已停止，可能存在未完成修改。' if run['exit_confirmed'] else
                                '退出未确认，可能仍有文件或外部操作。'))
                        db.execute('''INSERT INTO execution_recovery_operations VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
                            (operation, run['run_id'], trigger_message_id, run['source_message_id'], run['source_job_id'],
                             run['source_call_id'], run['instance_id'], snapshot['domain']['fence'], 1,
                             encode(dict(snapshot, trigger_source=trigger_source)), encode(result), datetime.now(timezone.utc).isoformat(timespec='seconds')))
                        db.execute('UPDATE collab_jobs SET stopped=1 WHERE job_id=?', (run['source_job_id'],))
                        db.execute("UPDATE collab_events SET state='superseded' WHERE job_id=? AND state='pending'", (run['source_job_id'],))
                        db.execute("UPDATE workbench_messages SET status='failed' WHERE id=? AND status='pending'", (run['source_message_id'],))
                        if fail_at == 'job':
                            raise RuntimeError('injected recovery job failure')
                        changed = db.execute("UPDATE execution_runs SET state='recovery_closed' WHERE run_id=? AND instance_id=? AND state=? AND cancel_requested=?",
                            (run['run_id'], run['instance_id'], run['state'], run['cancel_requested'])).rowcount
                        domain = snapshot['domain']
                        changed_domain = db.execute('''UPDATE execution_domains SET owner_run_id=NULL,instance_id=NULL,
                            state='idle',fence=fence+1,fresh_required=1,recovery_operation_id=?
                            WHERE agent_id=? AND conversation_id=? AND owner_run_id=? AND instance_id=? AND fence=? AND state=?''',
                            (operation, agent, room, run['run_id'], run['instance_id'], domain['fence'], domain['state'])).rowcount
                        if changed != 1 or changed_domain != 1:
                            raise RecoveryConflict('Conditional old owner closure failed')
                        if fail_at == 'domain':
                            raise RuntimeError('injected recovery domain failure')
                        for identity in identities:
                            db.execute('INSERT OR IGNORE INTO execution_session_quarantine VALUES (?,?,?,?,?,?)',
                                (operation, identity['adapter'], 'unknown' if identity['scope'] is None else 'exact',
                                 identity['scope'] or '', identity['sid'], encode(identity)))
                        session = snapshot['session']
                        if session is not None:
                            changed_session = db.execute("""UPDATE execution_sessions SET session_id=NULL,owner_run_id=NULL,instance_id=NULL,
                                generation=generation+1,state='needs_validation',legacy_candidates_json='[]'
                                WHERE agent_id=? AND conversation_id=? AND generation=? AND owner_run_id IS ?
                                AND instance_id IS ? AND session_id IS ? AND state=?""",
                                (agent,room,session['generation'],session['owner_run_id'],session['instance_id'],session['session_id'],session['state'])).rowcount
                            if changed_session != 1:
                                raise RecoveryConflict('Conditional old session isolation failed')
                        for identity in identities:
                            if identity['source'] != 'legacy':
                                continue
                            if identity['table'] == 'workbench_sessions':
                                deleted = db.execute('DELETE FROM workbench_sessions WHERE conversation_id=? AND codex_thread_id=? AND updated_at=?',
                                    (room,identity['sid'],identity['updated_at'])).rowcount
                            else:
                                deleted = db.execute('DELETE FROM workbench_agent_sessions WHERE conversation_id=? AND agent_id=? AND session_id=? AND updated_at=?',
                                    (room,identity['binding_key'],identity['sid'],identity['updated_at'])).rowcount
                            if deleted != 1:
                                raise RecoveryConflict('Exact legacy binding removal failed')
                        if fail_at == 'session':
                            raise RuntimeError('injected recovery session failure')
        return result
