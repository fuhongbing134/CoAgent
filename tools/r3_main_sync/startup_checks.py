"""Read-only startup classification; the product alone performs recovery."""
from contextlib import closing
import copy,json
import sync_core as core


def rows(db,sql,args=()):
    return [dict(r) for r in db.execute(sql,args)]


def plan(db,epoch):
    from workbench.collaboration.attempt_identity import attempt_for_call
    from workbench.collaboration.retry_coordinator import (
        NaturalRetryCoordinator,NATURAL_CLOSE,_unadmitted_ledger)
    from workbench.execution.admission_retry import FACT_STAGE,fact_for
    allowed={key:set() for key in ('calls','tasks','messages')};changes=[]
    originals=rows(db,'''SELECT a.* FROM collab_attempts a
        JOIN collab_attempt_evidence e ON e.job_id=a.job_id AND e.logical_task_key=a.logical_task_key
        AND e.target_attempt=a.target_attempt WHERE e.stage=? AND NOT EXISTS
        (SELECT 1 FROM collab_attempt_evidence n WHERE n.job_id=e.job_id AND n.logical_task_key=e.logical_task_key
        AND n.stage=e.stage AND n.target_attempt>e.target_attempt)''',(FACT_STAGE,))
    for original in originals:
        life=db.execute('SELECT phase FROM collab_lifecycle WHERE job_id=?',(original['job_id'],)).fetchone()
        job=db.execute('SELECT stopped FROM collab_jobs WHERE job_id=?',(original['job_id'],)).fetchone()
        if job['stopped'] or life['phase']!='working':continue
        fact=fact_for(db,original)
        closed=db.execute('SELECT 1 FROM collab_attempt_evidence WHERE job_id=? AND logical_task_key=? AND target_attempt=? AND stage=?',
            (original['job_id'],original['logical_task_key'],original['target_attempt'],NATURAL_CLOSE)).fetchone()
        if fact is None or closed:continue
        if fact['epoch']==epoch:raise ValueError('Current-host opportunity is not a restart orphan')
        latest=dict(db.execute('SELECT * FROM collab_attempts WHERE job_id=? AND logical_task_key=? ORDER BY target_attempt DESC LIMIT 1',
                               (original['job_id'],original['logical_task_key'])).fetchone())
        for attempt in (original,latest):
            if attempt['run_id'] is not None or db.execute('''SELECT 1 FROM execution_runs
                WHERE (source_job_id=? AND source_call_id=?) OR source_message_id=? LIMIT 1''',
                (attempt['job_id'],attempt['call_id'],attempt['message_id'])).fetchone():
                raise ValueError('Natural restart candidate has an original or reverse-associated run; review required')
        claimed=None
        if latest['call_id']!=original['call_id']:
            # This fixed-version method is a pure SQL predicate; no store is constructed.
            prior=NaturalRetryCoordinator._claimed_fact(None,db,latest)
            if prior is None or prior['call_id']!=original['call_id'] or not _unadmitted_ledger(db,latest):
                raise ValueError('Exact unadmitted natural claim is unverified')
            claimed=latest
            allowed['calls'].add((latest['job_id'],latest['call_id']))
            allowed['tasks'].add((latest['job_id'],latest['original_task_id']))
            if latest['message_id'] is not None:allowed['messages'].add((latest['message_id'],))
        else:
            call=db.execute('SELECT state FROM collab_calls WHERE job_id=? AND call_id=?',
                            (original['job_id'],original['call_id'])).fetchone()
            task=db.execute('SELECT state FROM collab_tasks WHERE job_id=? AND task_id=?',
                            (original['job_id'],original['original_task_id'])).fetchone()
            message=db.execute('SELECT status FROM workbench_messages WHERE id=?',(original['message_id'],)).fetchone()
            if call['state']!='failed' or task['state']!='failed' or message is None or message['status']!='failed':
                raise ValueError('Unclaimed natural original is not the exact settled failure')
        changes.append(dict(original=original,claimed=claimed))
    return allowed,changes


def capture(db):
    """Transient row values only; exported records contain digests, never this object."""
    schema=rows(db,"SELECT name,sql FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    return dict(schema=schema,tables={s['name']:rows(db,'SELECT * FROM "'+s['name'].replace('"','""')+'"') for s in schema})


def digest(value):
    import hashlib
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        default=lambda b:{'bytes':b.hex()}).encode()).hexdigest()


def normalized(snapshot):
    return dict(schema=snapshot['schema'],tables={t:sorted(digest(r) for r in values)
                for t,values in snapshot['tables'].items()})


def assert_recovery(before,after,changes,epoch):
    from workbench.collaboration.retry_coordinator import NATURAL_CLOSE,NATURAL_STOP_TEXT
    expected=copy.deepcopy(before);close_keys=set();jobs=set()
    def one(table,**keys):
        found=[r for r in expected['tables'][table] if all(r[k]==v for k,v in keys.items())]
        if len(found)!=1:raise ValueError('Recovery source row identity is ambiguous')
        return found[0]
    for change in changes:
        original,claimed=change['original'],change['claimed'];job=original['job_id'];jobs.add(job)
        close_keys.add((job,original['logical_task_key'],original['target_attempt']))
        if claimed:
            close_keys.add((job,claimed['logical_task_key'],claimed['target_attempt']))
            one('collab_calls',job_id=job,call_id=claimed['call_id']).update(state='failed',text=NATURAL_STOP_TEXT)
            one('collab_tasks',job_id=job,task_id=claimed['original_task_id']).update(state='failed',result=NATURAL_STOP_TEXT)
            if claimed['message_id'] is not None:
                message=one('workbench_messages',id=claimed['message_id'])
                message.update(status='failed',content=message['content']+'\n'+NATURAL_STOP_TEXT)
    for job in jobs:
        actual=next(r for r in after['tables']['collab_lifecycle'] if r['job_id']==job)
        if actual['phase']!='failed' or not actual['reason'].startswith('服务已重启，原自动重试机会已停止；'):
            raise ValueError('Recovered natural lifecycle must report an honest interruption')
        one('collab_lifecycle',job_id=job).update(phase='failed',reason=actual['reason'])
    previous={digest(r) for r in before['tables']['collab_attempt_evidence']}
    additions=[r for r in after['tables']['collab_attempt_evidence'] if digest(r) not in previous]
    actual_keys=set()
    for row in additions:
        key=(row['job_id'],row['logical_task_key'],row['target_attempt']);details=json.loads(row['details_json'])
        if (key not in close_keys or row['stage']!=NATURAL_CLOSE or row['source']!='retry_coordinator.natural.v1'
            or row['classification']!='interrupted' or details!=dict(epoch=epoch,replay_permitted=False,rollback=False)
            or row['reason']!='Host restart interrupted this natural retry opportunity; exit/effects unknown, no replay or refund.'):
            raise ValueError('Unexpected recovery evidence mutation')
        actual_keys.add(key)
    if actual_keys!=close_keys or len(additions)!=len(close_keys):raise ValueError('Expected natural recovery evidence missing')
    expected['tables']['collab_attempt_evidence'].extend(additions)
    if normalized(expected)!=normalized(after):raise ValueError('Recovery changed records outside its exact finite disposition')


class StartupChecks:
    def __init__(self,m,session,target,parent):
        self.m,self.session,self.target,self.parent=m,session,target,parent
        self.before=None;self.changes=[];self.report=None

    def __call__(self,point,instance):
        from workbench.execution.service_instance import ServiceInstanceLock
        from workbench.execution.migration_barrier import MigrationBarrier
        import sqlite3,web_chat
        database=core.db_leaves(self.target)
        if (type(instance) is not ServiceInstanceLock or instance._file is None or instance._file.closed
            or not instance.database_path.samefile(database)):
            raise ValueError('Actual same-database held service lock required')
        fixture=core.bind_target(self.target,self.m);core.source_state(self.target,self.m,after=True)
        if point=='before_initialize':core.stopped_os(self.target,fixture)
        elif point!='after_retry_recovery':raise ValueError('Unknown private startup checkpoint')
        with MigrationBarrier(database,exclusive=True):
            if any(p.exists() and p.stat().st_size for p in
                   (database.with_name(database.name+s) for s in ('-wal','-journal'))):
                raise ValueError('Unsettled transaction sidecar; do not delete it')
            with closing(core.read_db(database)) as db:
                db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                if point=='before_initialize':
                    allowed,self.changes=plan(db,web_chat.SERVICE_INSTANCE_ID)
                    self.before=capture(db)
                else:
                    if self.before is None:raise ValueError('Missing prior locked startup checkpoint')
                    assert_recovery(self.before,capture(db),self.changes,web_chat.SERVICE_INSTANCE_ID)
                    allowed=None
            current=core.db_snapshot(database,fixture,allowed=allowed)
            for prior in (self.parent['before']['history'],self.session['before']['history']):
                if not core.history_contains(current['history'],prior):raise ValueError('Preexisting settled deployment history changed')
            if point=='before_initialize' and not list(core.run_root(self.session['run_path']).glob('startup-*.json')):
                if current['sha256']!=self.session['before']['sha256']:
                    raise ValueError('Before first runtime the database must match source-sync baseline')
            if point=='after_retry_recovery':
                self.report=dict(result='passed',jobs=sorted({c['original']['job_id'] for c in self.changes}),
                    natural_records=len(self.changes),unrelated_rows_preserved=True,used_and_attempts_preserved=True,
                    database_sha256_after=current['sha256'])
