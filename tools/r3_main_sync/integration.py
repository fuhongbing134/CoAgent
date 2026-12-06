"""One nonce-scoped controlled native integration, not a model/HTTP field scene."""
from collections import Counter
from contextlib import closing,ExitStack
import json,sys,threading,time,uuid
import sync_core as core
from bootstrap_main import prepared,configuration
from startup_checks import StartupChecks,capture,normalized


def payload(status='completed'):
    return dict(protocol_version=1,status=status,questions=[],handoff={key:'Controlled native R3 integration'
        for key in ('original_question','response_or_changes','evidence','rejected_alternatives','uncertainties','expected_action')})


def text(value):return 'R3受控原生集成结果\n```agent-collaboration\n'+json.dumps(value,ensure_ascii=False)+'\n```'


def until(predicate,timeout=20):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        value=predicate()
        if value:return value
        time.sleep(.03)
    raise TimeoutError('Bounded controlled integration did not reach its expected state; records retained')


def export(store,job,conversation):
    from workbench.execution.admission_retry import FACT_STAGE
    with store.transaction() as db:
        get=lambda sql,args=():[dict(r) for r in db.execute(sql,args)]
        result={table:get('SELECT * FROM '+table+' WHERE job_id=?',(job,)) for table in
            ('collab_jobs','collab_tasks','collab_calls','collab_lifecycle','collab_attempts','collab_attempt_evidence')}
        result['messages']=get('SELECT * FROM workbench_messages WHERE conversation_id=?',(conversation,))
        columns={r[1] for r in db.execute('PRAGMA table_info(execution_runs)')}
        keys=[k for k in ('run_id','agent_id','conversation_id','source_kind','source_job_id','source_call_id',
                          'source_message_id','instance_id','state','exit_confirmed','cancel_requested') if k in columns]
        result['execution_runs']=get('SELECT '+','.join(keys)+' FROM execution_runs WHERE conversation_id=?',(conversation,))
        result['domains']=get('SELECT * FROM execution_domains WHERE conversation_id=?',(conversation,))
        expected=[a for a in result['collab_attempts'] if a['original_task_id']=='r3-original']
        first,second=sorted(expected,key=lambda a:a['target_attempt']) if len(expected)==2 else (None,None)
        calls=result['collab_calls'];tasks=result['collab_tasks'];life=result['collab_lifecycle'][0]
        checks=dict(attempts_exactly1_and2=bool(first and [first['target_attempt'],second['target_attempt']]==[1,2]),
            genuine_original_runless_failure=bool(first and first['run_id'] is None and any(e['stage']==FACT_STAGE and e['target_attempt']==1 for e in result['collab_attempt_evidence'])),
            retry_completed_confirmed=bool(second and any(r['run_id']==second['run_id'] and r['state']=='completed' and r['exit_confirmed']==1 for r in result['execution_runs'])),
            five_calls_charged=life['used']==5 and len(calls)==5,
            downstream_and_owner_once=sum(c['role']=='owner' for c in calls)==1 and sum(a['original_task_id']=='r3-dependent' for a in result['collab_attempts'])==1,
            all_original_tasks_completed=all(t['state']=='completed' for t in tasks),
            unique_final_delivery=life['phase']=='completed' and bool(life['final_text']) and sum(c['role'] in {'owner','final'} for c in calls)==1,
            domains_idle=all(d['state']=='idle' and d['owner_run_id'] is None for d in result['domains']))
        result['checks']=checks
        return result


def integrate(run):
    m,run,session,target,parent,wait,_policies,web=prepared(run,metadata=False)
    if not list(run.glob('startup-*.json')):raise ValueError('Record one ordinary verified Start before controlled integration')
    result_path=run/'integration-result.json'
    intent_path=run/'integration-intent.json'
    if result_path.exists() or intent_path.exists():raise ValueError('This run already has an integration intent/result; never replay an unknown outcome')
    nonce='r3-main-'+uuid.uuid4().hex;workspace=run/('integration-'+uuid.uuid4().hex);core.directory(workspace).mkdir()
    core.save(intent_path,dict(nonce=nonce,manifest_hash=session['manifest_hash'],run=str(run),target=str(target),
        recorded_at=core.stamp(),operation='one explicit controlled native integration; unknown outcome forbids replay'))
    checks=StartupChecks(m,session,target,parent);outcome=dict(result='failed',nonce=nonce,scope='controlled_native_no_model_no_http')
    release=workspace/'release-native-owner';thread=None;original_worker=None;owner=None;ordinary=None
    def cleanup():
        release.touch(exist_ok=True)
        if thread is not None:thread.join(8)
        web.collaboration_service().stop_deadline_scanner()
        with web.ACTIVE_RUNS_LOCK:
            own=[mid for mid,active in web.ACTIVE_RUNS.items() if active['conversation_id']==nonce]
        for mid in own:web.stop_active_run(mid)
        if thread is not None:thread.join(8)
        if thread is not None and thread.is_alive():
            outcome.update(result='failed',cleanup='Original managed exit remains unconfirmed; original records retained')
    try:
        with web.startup_server(0,_startup_check=checks),ExitStack() as resources:
            resources.callback(cleanup)  # Runs while the actual host SIL is still held.
            service=configuration(web,wait);store=service.store
            with store.transaction() as db:prior=capture(db)
            if not web.save_working_directory(nonce,str(workspace)):raise ValueError('Could not create nonce-only working directory')
            plan=dict(owner_id='grok',final_responder_id='grok',tasks=[
                dict(task_id='r3-original',agent_id='codex',instruction='R3受控原生成果',depends_on=[]),
                dict(task_id='r3-dependent',agent_id='grok',instruction='R3受控后继',depends_on=['r3-original'])])
            entry_payload={**payload('request_collaboration'),'plan':plan}
            executed=[];original_worker=web.agent_worker
            def choose(agent):
                if agent not in {'codex','grok'}:raise ValueError('Controlled nonce does not permit this backend')
                def worker(conversation,prompt,message,user):
                    if conversation!=nonce:raise ValueError('Controlled backend is restricted to its exact new nonce')
                    active=web.active_run(message)
                    if active['agent_id']!=agent:raise ValueError('Nonce backend identity mismatch')
                    is_entry=bool(getattr(web.COLLAB_CONTEXT,'validating_entry',False))
                    value=entry_payload if is_entry else payload();reply=text(value)+('\n@Codex' if is_entry else '')
                    executed.append('entry' if is_entry else active['collaboration'][1])
                    execution=active['execution']
                    native=execution.launch([sys.executable,'-I','-B','-X','utf8','-c','print('+repr(reply)+')'],
                        snapshot={'controlled_r3_nonce':nonce},cwd=str(workspace),timeout=8)
                    if native.outcome!='completed' or native.exit_evidence!='confirmed':raise RuntimeError('Controlled native response did not exit confirmed')
                    return web.worker_reply(message,native.stdout.decode('utf-8'),'completed')
                return worker
            web.agent_worker=choose
            with store.transaction() as db:
                ordinary=db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,'codex','user','R3受控原占用',?,'pending')",(nonce,web.utc_now())).lastrowid
            web.register_active_run(ordinary,nonce,'codex');owner=web.begin_execution(ordinary,source_kind='workbench')
            started=threading.Event();native_errors=[]
            command='import time;from pathlib import Path;p=Path('+repr(str(release))+')\nwhile not p.exists(): time.sleep(.01)'
            def occupy():
                try:
                    native=owner.launch([sys.executable,'-I','-B','-X','utf8','-c',command],snapshot={'controlled_r3_nonce':nonce},cwd=str(workspace),timeout=30,
                        on_observation=lambda kind,_stamp:started.set() if kind=='resumed_after' else None)
                    if native.exit_evidence!='confirmed':raise RuntimeError('Original controlled native exit unconfirmed')
                    web.update_workbench_message(ordinary,'受控原占用正常释放','completed');web.finish_execution(ordinary,outcome='completed')
                except Exception as error:native_errors.append(type(error).__name__)
                finally:web.unregister_active_run(ordinary)
            thread=threading.Thread(target=occupy);thread.start()
            if not started.wait(4):raise RuntimeError('Original native process never reached its actual resumed boundary')
            request='@Grok R3单次受控原生集成 '+nonce
            from workbench.collaboration.attempt_identity import register_entry_attempt
            with store.transaction() as db:
                user=db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,'user','grok',?,?,'completed')",(nonce,request,web.utc_now())).lastrowid
                entry=db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,'grok','user','',?,'pending')",(nonce,web.utc_now())).lastrowid
                register_entry_attempt(db,entry,'grok',nonce,request)
            job='entry-'+str(entry);outcome['job_id']=job
            web.register_active_run(entry,nonce,'grok');web.run_agent_task('grok',nonce,request,entry,user)
            def scheduled():
                with store.transaction() as db:
                    return db.execute("SELECT details_json FROM collab_attempt_evidence WHERE job_id=? AND stage='natural_retry_schedule:v1'",(job,)).fetchone()
            schedule=json.loads(until(scheduled)[0]);remaining=(schedule['due_ns']-time.monotonic_ns())/1e9
            if remaining>0:time.sleep(min(remaining+.06,2))
            alive=owner.process.alive_observation()
            if alive is None or store.snapshot(job)['used']!=2:raise ValueError('Retry ran before original domain release')
            outcome['original_alive_after_due_ns']=alive
            release.touch();thread.join(8)
            if thread.is_alive() or native_errors:raise RuntimeError('Original controlled owner did not release normally')
            until(lambda:store.snapshot(job)['phase']=='completed')
            service.drive(job)  # Idempotence check only; never authorizes another attempt.
            data=export(store,job,nonce)
            if not all(data['checks'].values()):raise ValueError('Controlled integration acceptance failed')
            with store.transaction() as db:after=capture(db)
            old,new=normalized(prior),normalized(after)
            if old['schema']!=new['schema'] or any(Counter(values)-Counter(new['tables'].get(table,[])) for table,values in old['tables'].items()):
                raise ValueError('Controlled integration altered unrelated existing records')
            core.save(run/'integration-evidence.json',data)
            core.source_state(target,m,after=True)
            outcome.update(result='passed',checks=data['checks'],old_rows_preserved=True,executed_backend_calls=len(executed),
                source_after_verified=True,evidence_sha256=core.sha(run/'integration-evidence.json'))
    except BaseException as error:
        outcome.update(result='failed',failure_type=type(error).__name__)
        raise
    finally:
        if original_worker is not None:web.agent_worker=original_worker
        outcome['recorded_at']=core.stamp();core.save(result_path,outcome)
    if outcome['result']!='passed':raise RuntimeError('Controlled integration did not finish safely; preserve its result')
    print('R3_MAIN_INTEGRATION_OK=1\nR3_MAIN_INTEGRATION_RESULT='+str(result_path),flush=True)
