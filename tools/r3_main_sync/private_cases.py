"""Remaining finite negative/recovery cases on an existing marked private fixture."""
from contextlib import closing
from pathlib import Path
import json,os,sys,threading,time,uuid
sys.path.insert(0,str(Path(__file__).resolve().parent))
import rehearsal
from build_package import load,save,sha


def existing():
    value=load(rehearsal.OUT/'CURRENT_FIXTURE.json');f=rehearsal.Fixture.__new__(rehearsal.Fixture)
    f.target=Path(value['target']);f.package=Path(value['package']);f.work=Path(value['work'])
    assert f.target.parent==Path.home()/'Documents/Codex' and f.target.name.startswith('agent-lab-r3-sync-rehearsal-')
    f.run=Path((f.package/'runs/latest-run.txt').read_text(encoding='utf-8').strip())
    f.count=max(int(p.name.split('-')[0]) for p in f.work.glob('[0-9][0-9]-*.log'))
    sys.path.insert(0,str(rehearsal.REPO));return f


def run_python(f,code,label,timeout=40):
    from workbench.execution.managed_process import ManagedProcess
    script=f.work/(label+'.py');script.write_text(code,encoding='utf-8')
    result=ManagedProcess().run([str(rehearsal.PYTHON),'-I','-B','-X','utf8','-u',str(script)],
                                cwd=str(rehearsal.REPO),timeout=timeout)
    (f.work/(label+'.log')).write_bytes(result.stdout+result.stderr)
    return result


def orphan_setup(f,unknown=False):
    # This helper cannot run against Main: the explicit fixture marker and guard are checked first.
    code='''import os,sys,json,time,threading,uuid
from pathlib import Path
from contextlib import closing
sys.path.insert(0,PACKAGE_TOOLING)
import sync_core as core
m=core.manifest();target=Path(TARGET)
assert m['fixture_only'] is True and core.bind_target(target,m) is True
with core.offline(target,m) as (database,fixture): core.db_snapshot(database,fixture)
os.environ.update(AGENT_BRIDGE_DB=str(target/'agent_bridge.db'),AGENT_R3_SAFE_RETRY='1',AGENT_A4_DEADLINE='1',AGENT_R6_READONLY_PARALLEL='1',AGENT_R6_PARALLEL_WIDTH='2')
sys.path.insert(0,str(target));import web_chat as web
web.agent_worker=lambda _agent: (_ for _ in ()).throw(AssertionError('No backend may be called by orphan setup'))
from workbench.collaboration.attempt_identity import validate_attempt,bind_message
with web.startup_server(0):
    service=web.collaboration_service();service.stop_deadline_scanner();store=service.store
    nonce='r3-orphan-'+uuid.uuid4().hex;workspace=Path(WORKSPACE);workspace.mkdir()
    assert web.save_working_directory(nonce,str(workspace))
    def message(content=''):
        with store.transaction() as db:
            return db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,'codex','user',?,?,'pending')",(nonce,content,web.utc_now())).lastrowid
    ordinary=message('Private original native owner');web.register_active_run(ordinary,nonce,'codex')
    owner=web.begin_execution(ordinary,source_kind='workbench')
    if UNKNOWN:
        Path(RESULT).write_text(json.dumps(dict(unknown_original_run=owner.token.run_id,conversation=nonce)),encoding='utf-8')
    else:
        release=workspace/'release';started=threading.Event();errors=[]
        command='import time;from pathlib import Path;p=Path('+repr(str(release))+')\\nwhile not p.exists():time.sleep(.01)'
        def native():
            try:
                result=owner.launch([sys.executable,'-I','-B','-X','utf8','-c',command],snapshot={'private_orphan_fixture':True},cwd=str(workspace),timeout=15,
                    on_observation=lambda kind,_ns:started.set() if kind=='resumed_after' else None)
                assert result.exit_evidence=='confirmed'
                web.update_workbench_message(ordinary,'Original fixture owner normally ended','completed');assert web.finish_execution(ordinary,outcome='completed')
            except Exception as error:errors.append(type(error).__name__)
            finally:web.unregister_active_run(ordinary)
        thread=threading.Thread(target=native);thread.start()
        try:
            assert started.wait(4)
            def protocol(status):
                return dict(protocol_version=1,status=status,questions=[],handoff={k:'Private orphan boundary' for k in ('original_question','response_or_changes','evidence','rejected_alternatives','uncertainties','expected_action')})
            plan=dict(owner_id='grok',final_responder_id='grok',tasks=[dict(task_id='orphan-task',agent_id='codex',instruction='Private registered task',depends_on=[]),dict(task_id='still-pending',agent_id='grok',instruction='Preserved downstream definition',depends_on=['orphan-task'])])
            payload={**protocol('request_collaboration'),'plan':plan}
            raw='Private fixture\\n```agent-collaboration\\n'+json.dumps(payload)+'\\n```\\n@Codex'
            job='r3-orphan-job-'+uuid.uuid4().hex;service.register_entry(job,nonce,'grok','Private orphan setup',payload,raw)
            assert service.call(job,'codex','collaborator','Private registered task',task_id='orphan-task') is None
            service.retry.advance(job)
        finally:
            release.touch();thread.join(5)
        assert not thread.is_alive() and not errors
        time.sleep(1.06)
        reservation=service.retry.advance(job)['reservation'];assert reservation
        permit=service.retry.authorize_dispatch_start(job,reservation['call_id']);assert permit
        with store.job_transaction(job) as db:
            attempt=validate_attempt(db,job_id=job,call_id=reservation['call_id'],agent_id='codex',conversation_id=nonce,role='collaborator',retry_permit=permit)
            attempt.pop('_retry_consumption')
            mid=db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,'codex','user','Original pending fixture registration',?,'pending')",(nonce,web.utc_now())).lastrowid
            bind_message(db,job,reservation['call_id'],mid)
        assert store.snapshot(job)['used']==3
        Path(RESULT).write_text(json.dumps(dict(job_id=job,call_id=reservation['call_id'],message_id=mid,used=3,conversation=nonce)),encoding='utf-8')
'''
    replacements={'PACKAGE_TOOLING':repr(str(f.package/'tooling')),'TARGET':repr(str(f.target)),
        'WORKSPACE':repr(str(f.package/'runs'/('orphan-work-'+uuid.uuid4().hex))),
        'RESULT':repr(str(f.work/('unknown-original.json' if unknown else 'orphan-original.json'))),'UNKNOWN':repr(unknown)}
    for key,value in replacements.items():code=code.replace(key,value)
    result=run_python(f,code,'unknown-setup' if unknown else 'orphan-setup')
    assert result.outcome=='completed' and result.exit_evidence=='confirmed',(result.outcome,result.stdout,result.stderr)


def main():
    f=existing();sys.path.insert(0,str(f.package/'tooling'));import sync_core as core
    assert core.manifest()['fixture_only'] is True and core.bind_target(f.target,core.manifest()) is True
    before=sha(f.target/'agent_bridge.db')
    # F2: unknown source and package member, then actual kernel-lock contention.
    path=f.target/'web_chat.py';original=path.read_bytes();changed=original+b'\n# fixture-owned unknown edit\n'
    path.write_bytes(changed)
    try:f.call('Preflight',expected=1)
    finally:
        assert path.read_bytes()==changed;path.write_bytes(original)
    extra=f.package/'payload/unlisted.txt';extra.write_text('fixture-owned extra member',encoding='utf-8')
    try:f.call('Check',expected=1)
    finally:extra.unlink()
    from workbench.execution.service_instance import ServiceInstanceLock
    from workbench.execution.migration_barrier import MigrationBarrier
    with ServiceInstanceLock(f.target/'agent_bridge.db'):
        output=f.call('Preflight',expected=1);assert '中文' in output and '\ufffd' not in output
    with MigrationBarrier(f.target/'agent_bridge.db',exclusive=True):f.call('Preflight',expected=1)
    assert sha(f.target/'agent_bridge.db')==before
    # F3: one replacement succeeds, the next fails; complete backups and old pointer remain.
    latest=(f.package/'runs/latest-run.txt').read_bytes()
    code='''import sys,json
from pathlib import Path
sys.path.insert(0,TOOLING)
import sync_core as core,parent_chain
target=Path(TARGET);m=core.manifest();assert m['fixture_only'] and core.bind_target(target,m)
parent_chain.check(m,target)
old={p.name for p in (core.PACKAGE/'runs').iterdir()};replace=core.replace;count=0
def failed(*args):
    global count
    count+=1
    if count==2:raise RuntimeError('Controlled second source replacement failure')
    return replace(*args)
core.replace=failed
try:core.deploy(target,apply=True)
except RuntimeError as error:
    assert 'Controlled second' in str(error)
else:raise AssertionError('Controlled source fault never reached')
new=[p for p in (core.PACKAGE/'runs').iterdir() if p.name not in old];assert len(new)==1
Path(RESULT).write_text(str(new[0]),encoding='utf-8')
'''.replace('TOOLING',repr(str(f.package/'tooling'))).replace('TARGET',repr(str(f.target))).replace('RESULT',repr(str(f.work/'fault-run.txt')))
    result=run_python(f,code,'partial-apply');assert result.outcome=='completed'
    assert (f.package/'runs/latest-run.txt').read_bytes()==latest
    f.run=Path((f.work/'fault-run.txt').read_text(encoding='utf-8'));f.call('Rollback')
    assert sha(f.target/'agent_bridge.db')==before
    f.call('Apply');f.call('Verify')
    f.call('Start',python=f.shim(),env={**os.environ,'AGENT_A4_WAIT_SECONDS':'300'})
    status=json.loads(f.call('Status'));assert status['startups'][0]['record']['wait_seconds']==300
    # F5: exact old no-run claim is allowed only at Start, then idempotent; unknown run never allowed.
    orphan_setup(f);state=load(f.work/'orphan-original.json');orphan_before=sha(f.target/'agent_bridge.db')
    f.call('Preflight',expected=1);assert sha(f.target/'agent_bridge.db')==orphan_before
    f.call('Start',python=f.shim())
    import sqlite3
    with closing(sqlite3.connect(f.target/'agent_bridge.db')) as db:
        assert db.execute('SELECT status FROM workbench_messages WHERE id=?',(state['message_id'],)).fetchone()[0]=='failed'
        assert db.execute('SELECT state FROM collab_tasks WHERE job_id=? AND task_id=?',(state['job_id'],'still-pending')).fetchone()[0]=='pending'
        assert db.execute('SELECT used FROM collab_lifecycle WHERE job_id=?',(state['job_id'],)).fetchone()[0]==3
        closed=db.execute("SELECT count(*) FROM collab_attempt_evidence WHERE job_id=? AND stage='natural_retry_close:v1'",(state['job_id'],)).fetchone()[0]
    f.call('Start',python=f.shim())
    with closing(sqlite3.connect(f.target/'agent_bridge.db')) as db:
        assert db.execute("SELECT count(*) FROM collab_attempt_evidence WHERE job_id=? AND stage='natural_retry_close:v1'",(state['job_id'],)).fetchone()[0]==closed
    orphan_setup(f,unknown=True);unknown_before=sha(f.target/'agent_bridge.db')
    f.call('Start',expected=1,python=f.shim());assert sha(f.target/'agent_bridge.db')==unknown_before
    save(f.work/'ADDITIONAL_CASES_RESULT.json',dict(result='passed',source_fault_preserved=True,unknown_edits_refused=True,
        real_locks_refused=True,wait300_preserved=True,natural_no_run_recovered=True,idempotent=True,
        unknown_original_run_refused_database_bytes_unchanged=True,main_touched=False))
    print('R3_REMAINING_PRIVATE_CASES_OK='+str(f.work),flush=True)


if __name__=='__main__':main()
