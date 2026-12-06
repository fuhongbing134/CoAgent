"""Exact-source R3 daily entry; only explicit Start opens the existing database."""
import hashlib,os,re,sys,uuid
from types import SimpleNamespace
import sync_core as core
import parent_chain
from startup_checks import StartupChecks
from native_preflight import native_preflight


def resolve_wait(value=None):
    wait=(str(value) if value is not None else os.environ.get('AGENT_A4_WAIT_SECONDS','')).strip() or '180'
    if not re.fullmatch('[0-9]+',wait) or not 0<int(wait)<=2147483647:
        raise ValueError('Positive A4 wait required; nonempty configuration was not overwritten')
    return wait


def prepared(run,wait=None, *, metadata=True,codex_cli=None,grok_cli=None):
    m=core.manifest();run,session,target=core.session(run,m);core.source_state(target,m,after=True)
    if core.load(run/'sync-result.json')['result']!='passed':raise ValueError('Completed source synchronization required')
    parent=parent_chain.check(m,target)
    for path in run.glob('startup-*.json'):
        record=core.load(path)
        if (record['manifest_hash']!=session['manifest_hash'] or record['nonce']!=session['nonce']
            or record['target']!=str(target) or record['retry_policy']!='same_host_live_domain_admission_refused_v1'):
            raise ValueError('Runtime record differs from this source/run/target')
    session={**session,'run_path':str(run)};wait=resolve_wait(wait)
    temp=run/('runtime-temp-'+uuid.uuid4().hex);core.directory(temp).mkdir()
    env=os.environ.copy()
    for key in ('PYTHONPATH','PYTHONHOME','RUN_LIVE_AGENT_TESTS'):env.pop(key,None)
    env.update(AGENT_BRIDGE_DB=str(target/'agent_bridge.db'),AGENT_A4_DEADLINE='1',AGENT_A4_WAIT_SECONDS=wait,
        AGENT_R6_READONLY_PARALLEL='1',AGENT_R6_PARALLEL_WIDTH='2',AGENT_R3_SAFE_RETRY='1',
        PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',TEMP=str(temp),TMP=str(temp))
    policies=[]
    if metadata:
        chosen,policies=native_preflight(SimpleNamespace(codex_cli=codex_cli,grok_cli=grok_cli),target,env)
        env.update(CODEX_CLI=chosen['codex'],GROK_CLI=chosen['grok'])
    core.manifest();core.source_state(target,m,after=True);core.bind_target(target,m)
    os.environ.clear();os.environ.update(env);sys.path.insert(0,str(target))
    import web_chat as web
    if not web.DB_PATH.samefile(target/'agent_bridge.db') or web.SESSION_CONFIGURATION_RESOLVER is not None:
        raise ValueError('Runtime database or native configuration differs from the reviewed entry')
    return m,run,session,target,parent,wait,policies,web


def configuration(web,wait):
    service=web.collaboration_service();store=service.store
    if (not service.readonly_parallel or not store.deadline_enabled or store.deadline_wait_seconds!=int(wait)
        or service.retry is None or service.retry.epoch!=web.SERVICE_INSTANCE_ID):
        raise ValueError('Actual R3/A4/R6 runtime differs from printed configuration')
    return service


def start(run,wait=None,codex_cli=None,grok_cli=None):
    m,run,session,target,parent,wait,policies,web=prepared(run,wait,codex_cli=codex_cli,grok_cli=grok_cli)
    checks=StartupChecks(m,session,target,parent);fixture=core.bind_target(target,m);port=8899 if fixture else 8765
    with web.startup_server(port,_startup_check=checks) as server:
        configuration(web,wait)
        record=dict(recorded_at=core.stamp(),manifest_hash=session['manifest_hash'],nonce=session['nonce'],
            target=str(target),service_instance_id=web.SERVICE_INSTANCE_ID,product_commit=m['product_commit'],
            a4_enabled=True,wait_seconds=int(wait),readonly_parallel=True,parallel_width=2,
            automatic_production_retry_enabled=True,retry_policy='same_host_live_domain_admission_refused_v1',
            retry_backoff_ms=[1000,2000],maximum_attempt=3,native_policies=policies,recovery=checks.report,
            capability_hash=hashlib.sha256(web.CAPABILITY_TOKEN.encode()).hexdigest(),
            operation='Ordinary schema4 start with limited natural no-run interruption; no migration or replay')
        path=run/('startup-'+uuid.uuid4().hex+'.json');core.save(path,record)
        print('R3_MAIN_RUNTIME_OK=1\nR3_MAIN_RUNTIME_RECORD='+str(path),flush=True)
        print('R3_SAFE_RETRY_ENABLED=1\nR3_RUNTIME_PARALLEL_ENABLED=1\nR3_RUNTIME_PARALLEL_WIDTH=2\nA4_RUNTIME_ENABLED=1\nA4_RUNTIME_WAIT_SECONDS='+wait,flush=True)
        print('R3_MAIN_URL=http://127.0.0.1:'+str(port),flush=True)
        web.serve(server,port)
    print('R3_MAIN_SERVICE_CONTEXT_CLOSED=1',flush=True)
