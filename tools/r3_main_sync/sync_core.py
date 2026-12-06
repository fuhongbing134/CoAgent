"""Allowlisted source deployment. No database writes, migration or Git mutation."""
from contextlib import contextmanager, closing
import hashlib,json,os,socket,sqlite3,subprocess,sys,uuid
from datetime import datetime,timezone
from pathlib import Path

PACKAGE=Path(__file__).resolve().parents[1]
MAIN=Path.home()/'Documents/Codex/agent-lab/step1'
ID='REQ004_R3_MAIN_SYNC_V1'
BASE_CLOSEOUT_SHA='79d8f02bfcedcb61b1e035d3a91b9d15d39b6c73330939a4cdca3376eff4a3d5'

def stamp():return datetime.now(timezone.utc).isoformat()
def regular(path, *, missing=False):
    path=Path(path).absolute()
    for part in (path,*path.parents):
        if part.is_symlink() or part.is_junction() or (part.exists() and getattr(part.lstat(), 'st_file_attributes', 0) & 0x400):raise ValueError('Linked path refused: '+str(part))
    if os.path.lexists(path):
        if not path.is_file() or path.stat().st_nlink!=1:raise ValueError('Nonregular/hardlinked file refused: '+str(path))
    elif not missing:raise FileNotFoundError(path)
    return path
def sha(path):
    path=regular(path,missing=True)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
def directory(path):
    path=Path(path).absolute()
    for part in (path,*path.parents):
        if part.is_symlink() or part.is_junction() or (part.exists() and getattr(part.lstat(), 'st_file_attributes', 0) & 0x400):raise ValueError('Linked directory refused: '+str(part))
    if os.path.lexists(path) and not path.is_dir():raise ValueError('Expected directory: '+str(path))
    return path
def load(path):return json.loads(regular(path).read_text(encoding='utf-8-sig'))
def save(path,value):
    regular(path,missing=True)
    with path.open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2)
def safe_relative(value):
    if not isinstance(value,str) or not value or any(c in value for c in ('\\',':','\x00')):
        raise ValueError('Unsafe relative path')
    p=Path(value)
    if p.anchor or p.drive or any(s in ('..','.') for s in value.split('/')) or p.as_posix()!=value:
        raise ValueError('Unsafe relative path')
    if any(s.rstrip(' .')!=s or s.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]} for s in p.parts):
        raise ValueError('Unsafe Windows filename')
    return p

def forbidden_payload(value):
    parts=Path(value).parts;lower=value.lower()
    return (any(x.lower() in {'.git','.codex','.aws','.grok','.env','.venv','venv','__pycache__'} or x.lower().startswith('.env.') for x in parts)
            or any(x in lower for x in ('agent_bridge.db','workbench.db','-wal','-shm','-journal','.service.lock','.migration.lock'))
            or Path(value).suffix.lower() in {'.db','.db3','.sqlite','.sqlite3','.pem','.key','.exe','.dll','.pyd','.so','.dylib','.pyc','.pyo'})

def manifest():
    m=load(PACKAGE/'manifest.json')
    if m['package_id']!=ID:raise ValueError('Wrong package identity')
    if type(m.get('fixture_only')) is not bool:raise ValueError('Explicit boolean fixture_only required')
    required=Path.home()/'Documents/Codex/REQ004_R3_MAIN_SYNC_V1'
    if not m['fixture_only'] and PACKAGE!=required:
        raise ValueError('Wrong production package root: actual='+str(PACKAGE)+'; required='+str(required)+
                         '. Extract the one package directory exactly there; do not run a deep copy or retry from it.')
    INSTALL_PATHS=load(PACKAGE/'tooling/install-contract.json')
    if sha(PACKAGE/'tooling/install-contract.json')!=m['install_contract_sha256']:raise ValueError('Frozen path contract changed')
    if not INSTALL_PATHS:raise ValueError('Final payload contract has not been frozen')
    entries=m['install'];names=[e['path'] for e in entries]
    if len(names)!=len(set(x.casefold() for x in names)) or set(names)!=set(INSTALL_PATHS):
        raise ValueError('Install manifest differs from frozen allowlist')
    for e in entries:
        safe_relative(e['path'])
        if forbidden_payload(e['path']):raise ValueError('Database/private path cannot be installed')
        if not isinstance(e['after'],str) or len(e['after'])!=64 or (e['before'] is not None and len(e['before'])!=64):
            raise ValueError('Malformed install digest')
        if sha(PACKAGE/'payload'/e['path'])!=e['after']:raise ValueError('Payload digest mismatch: '+e['path'])
    context=[e['path'] for e in m['context']]
    if len(context)!=len(set(x.casefold() for x in context)) or set(context)&set(names):raise ValueError('Context identity conflict')
    for e in m['context']:
        safe_relative(e['path'])
        if forbidden_payload(e['path']):raise ValueError('Database/private context forbidden')
    if sha(PACKAGE/'tooling/parent/closeout-binding.json')!=BASE_CLOSEOUT_SHA:raise ValueError('Actual closeout baseline changed')
    base=load(PACKAGE/'tooling/parent/closeout-binding.json')
    if (m['main_head'],m['main_branch'])!=(base['main_head'],base['main_branch']):raise ValueError('Original Git baseline changed')
    expected={e['path']:e['after'] for e in base['install']}
    expected.update({e['path']:e['sha256'] for e in base['context']})
    if len(expected)!=509 or any(e['before']!=expected.get(e['path']) for e in entries):raise ValueError('R3 before-source differs from deployed509 baseline')
    if {e['path']:e['sha256'] for e in m['context']}!={p:h for p,h in expected.items() if p not in names}:raise ValueError('Complete unchanged source context required')
    listed=[]
    for e in m['package_files']:
        p=safe_relative(e['path'])
        if not p.parts or (p.parts[0] not in {'payload','tooling'} and str(p)!='r3_main.ps1'):raise ValueError('Unexpected package member')
        if p.parts[0]=='payload' and p.relative_to('payload').as_posix() not in INSTALL_PATHS:raise ValueError('Unexpected payload')
        if forbidden_payload(e['path']):raise ValueError('Database/private package member')
        listed.append(e['path'])
        if sha(PACKAGE/p)!=e['sha256']:raise ValueError('Package hash mismatch: '+e['path'])
    if len(listed)!=len(set(x.casefold() for x in listed)):raise ValueError('Duplicate package file')
    actual=[]
    for top in ('payload','tooling'):
        directory(PACKAGE/top)
        for p in (PACKAGE/top).rglob('*'):
            if p.is_dir():directory(p)
            else:regular(p);actual.append(p.relative_to(PACKAGE).as_posix())
    actual.append('r3_main.ps1')
    if set(actual)!=set(listed):raise ValueError('Unlisted or missing package member')
    if not {'r3_main.ps1','tooling/sync_core.py','tooling/sync_cli.py','tooling/bootstrap_main.py','tooling/native_preflight.py','tooling/writers.ps1','tooling/startup_checks.py','tooling/parent_chain.py','tooling/integration.py','tooling/install-contract.json'} <=set(listed):
        raise ValueError('Incomplete tool inventory')
    if any(p.name not in {'manifest.json','r3_main.ps1','payload','tooling','runs'} for p in PACKAGE.iterdir()):raise ValueError('Unexpected package root member')
    return m
def bind_target(target,m):
    target=Path(target).absolute()
    if target.resolve(strict=True)!=target:raise ValueError('Target links refused')
    if target==MAIN:
        if m.get('fixture_only'):raise ValueError('Rehearsal packages cannot open the main project')
        for command,key in [('rev-parse HEAD','main_head'),('branch --show-current','main_branch')]:
            value=subprocess.check_output(['git','--no-optional-locks','-C',str(target),*command.split()],text=True).strip()
            if value!=m[key] or (key=='main_branch' and value=='main'):raise ValueError('Main Git identity changed')
        return False
    allowed=Path.home()/'Documents/Codex'
    if target.parent!=allowed or not target.name.startswith('agent-lab-r3-sync-rehearsal-'):
        raise ValueError('Only the named main project or a new marked rehearsal is supported')
    marker=load(target/'.r3_main_sync_fixture.json')
    if marker['package_id']!=ID or marker['target']!=str(target):raise ValueError('Rehearsal identity mismatch')
    return True
def source_state(target,m, *, after=False):
    for e in m['install']:
        value=sha(target/safe_relative(e['path']))
        allowed={e['after']} if after else {e['before'],e['after']}
        if value not in allowed:raise ValueError('Unknown target content; preserve changes: '+e['path'])
    for e in m['context']:
        if sha(target/safe_relative(e['path']))!=e['sha256']:raise ValueError('Reviewed context changed: '+e['path'])
def db_leaves(target):
    path=regular(target/'agent_bridge.db')
    for suffix in ('-wal','-shm','-journal','.migration.lock','.service.lock'):
        regular(path.with_name(path.name+suffix),missing=True)
    return path
def stopped_os(target,is_fixture):
    port=8899 if is_fixture else 8765
    with socket.socket() as probe:probe.bind(('127.0.0.1',port))
    # CIM query is read-only. Unknown process command lines do not prove quiescence.
    ps=Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        result=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(PACKAGE/'tooling/writers.ps1'),'-ProjectRoot',str(target),'-ExcludeProcessId',str(os.getpid())],capture_output=True,timeout=20)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError('Writer status unavailable within the bounded check; no startup or source change allowed') from error
    if result.returncode:raise RuntimeError('Main writer check failed; preserve output: '+result.stdout.decode(errors='replace')+result.stderr.decode(errors='replace'))
@contextmanager
def offline(target,m):
    fixture=bind_target(target,m);source_state(target,m);database=db_leaves(target);stopped_os(target,fixture)
    sys.path.insert(0,str(target))
    from workbench.execution.service_instance import ServiceInstanceLock
    from workbench.execution.migration_barrier import MigrationBarrier
    # Preview may lock existing sidecars but must not create target files.
    for suffix in ('.service.lock','.migration.lock'):
        regular(database.with_name(database.name+suffix))
    with ServiceInstanceLock(database),MigrationBarrier(database,exclusive=True):
        stopped_os(target,fixture);db_leaves(target)
        if any(sha(database.with_name(database.name+s)) is not None and database.with_name(database.name+s).stat().st_size
               for s in ('-wal','-journal')):raise RuntimeError('Transaction sidecar remains; stop writers normally, do not delete sidecars')
        yield database,fixture
def read_db(database):
    regular(database)
    return sqlite3.connect(database.as_uri()+'?mode=ro&immutable=1',uri=True,timeout=5)
def digest_row(row):return hashlib.sha256(json.dumps(list(row),ensure_ascii=False,default=lambda b:{'bytes':b.hex()}).encode()).hexdigest()
def history(db):
    result={}
    for table,keys in [('workbench_messages',['id']),('collab_jobs',['job_id']),('collab_tasks',['job_id','task_id'])]:
        cursor=db.execute('SELECT * FROM '+table);columns=[c[0] for c in cursor.description]
        result[table]=dict(keys=keys,rows=[[ [row[columns.index(k)] for k in keys],digest_row(row)] for row in cursor])
    return result
def history_contains(current,prior):
    return all({tuple(k):v for k,v in current[t]['rows']}.get(tuple(k))==v for t in prior for k,v in prior[t]['rows'])
def check_history(db,prior):return history_contains(history(db),prior)
def db_snapshot(database,fixture, *, allowed=None):
    before=sha(database)
    with closing(read_db(database)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        if db.execute('PRAGMA user_version').fetchone()[0]!=4:raise RuntimeError('Schema must already be 4; no migration is performed')
        if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise RuntimeError('Database integrity check failed')
        if fixture:
            token=load(database.parent/'.r3_main_sync_fixture.json')['token']
            if db.execute('SELECT token FROM r3_main_rehearsal_guard').fetchall()!=[(token,)]:raise ValueError('Rehearsal database guard mismatch')
        busy={}
        queries={
            'runs':"SELECT run_id,state FROM execution_runs WHERE state IN ('pending','running','quiescing')",
            'domains':"SELECT agent_id,state FROM execution_domains WHERE state!='idle' OR owner_run_id IS NOT NULL OR instance_id IS NOT NULL",
            'calls':"SELECT job_id,call_id,state FROM collab_calls WHERE state IN ('reserved','running')",
            'tasks':"SELECT job_id,task_id,state FROM collab_tasks WHERE state IN ('queued','running')",
            'messages':"SELECT id,status FROM workbench_messages WHERE status='pending'",
            'deadlines':"SELECT q.job_id,q.decision FROM collab_deadline_questions q JOIN collab_jobs j USING(job_id) WHERE j.stopped=0 AND q.decision='pending'"}
        for key,query in queries.items():
            rows=db.execute(query).fetchall()
            if allowed and key in {'calls','tasks','messages'}:
                rows=[r for r in rows if tuple(r[:-1]) not in allowed.get(key,set())]
            if rows:busy[key]=rows
        # Reuse the host's read-only candidate rules, without constructing a store
        # or invoking deadline/recovery actions. Ordinary historical blocked/pending
        # rows alone are not automatic dispatch authority.
        from workbench.collaboration import production_deadline,recovery_closure
        prior_factory=db.row_factory;db.row_factory=sqlite3.Row
        try:
            deadline_jobs=production_deadline.awaiting(db,production_deadline.utc_ms())
            candidates=[r[0]for r in db.execute("""SELECT DISTINCT l.job_id
                FROM collab_lifecycle l JOIN collab_events e ON e.job_id=l.job_id
                WHERE e.kind='recovery_closed' AND e.state='done'
                AND l.phase IN ('final_ready','failed')""")]
            recovery_jobs=[job for job in candidates if recovery_closure.decisions(db,job)]
        finally:
            db.row_factory=prior_factory
        if deadline_jobs:busy['deadline_automatic_candidates']=deadline_jobs
        if recovery_jobs:busy['recovery_automatic_candidates']=recovery_jobs
        if busy:raise RuntimeError('Unsettled existing work; do not clear records: '+json.dumps(busy))
        value=dict(sha256=before,schema=4,history=history(db))
        db.rollback()
    if sha(database)!=before:raise RuntimeError('Database changed during offline read')
    return value
def run_root(value):
    p=Path(value).absolute()
    allowed=PACKAGE/'runs'
    if p.parent!=allowed or not p.name.startswith('r3-') or p.resolve()!=p:raise ValueError('Use this package run directory')
    return p
def session(path,m,target=None):
    run=run_root(path);s=load(run/'session.json')
    if s['manifest_hash']!=sha(PACKAGE/'manifest.json') or s['package_id']!=ID:raise ValueError('Run/package identity mismatch')
    root=Path(s['target']);bind_target(root,m)
    if target is not None and root!=Path(target).absolute():raise ValueError('Run target mismatch')
    return run,s,root
def replace(source,destination,expected,expected_source):
    regular(source);regular(destination,missing=True)
    if sha(source)!=expected_source:raise ValueError('Replacement source changed')
    if sha(destination)!=expected:raise ValueError('Destination changed before replacement')
    destination.parent.mkdir(parents=True,exist_ok=True)
    temp=destination.with_name(destination.name+'.r3-stage-'+uuid.uuid4().hex)
    try:
        with temp.open('xb') as f:f.write(source.read_bytes())
        if sha(temp)!=expected_source or sha(destination)!=expected:raise ValueError('Changed during staging')
        regular(destination,missing=True);os.replace(temp,destination)
    finally:
        if temp.exists():temp.unlink()
def deploy(target, *, apply=False):
    m=manifest();target=Path(target).absolute()
    with offline(target,m) as (database,fixture):
        snapshot=db_snapshot(database,fixture)
        if not apply:
            print('R3_MAIN_PREFLIGHT_OK=1\nREAL_DATABASE_PRESERVED=1\nNO_TARGET_FILES_CHANGED=1');return None
        pending=[e for e in m['install'] if sha(target/e['path'])!=e['after']]
        if not pending:raise ValueError('All source files already match this release; use the original successful R3_MAIN_RUN, do not create a new session')
        run=PACKAGE/'runs'/('r3-'+uuid.uuid4().hex);directory(run.parent).mkdir(exist_ok=True);directory(run).mkdir()
        value=dict(package_id=ID,manifest_hash=sha(PACKAGE/'manifest.json'),target=str(target),nonce=uuid.uuid4().hex,
                   created_at=stamp(),before=snapshot,planned=[e['path'] for e in pending])
        save(run/'session.json',value)
        print('R3_MAIN_RUN='+str(run),flush=True)
        if not fixture:
            status=subprocess.check_output(['git','--no-optional-locks','-C',str(target),'status','--porcelain=v1','-uall'])
            with (run/'git-status.before.txt').open('xb') as f:f.write(status)
        applied=[];result='failed-or-partial'
        try:
            for e in pending:
                if e['before'] is not None:
                    dest=run/'original'/e['path'];directory(dest.parent).mkdir(parents=True,exist_ok=True);regular(dest,missing=True)
                    with dest.open('xb') as f:f.write(regular(target/e['path']).read_bytes())
                    if sha(dest)!=e['before']:raise ValueError('Backup hash mismatch')
            source_state(target,m)
            save(run/'backup-ready.json',dict(planned=value['planned'],manifest_hash=value['manifest_hash']))
            for e in pending:
                replace(PACKAGE/'payload'/e['path'],target/e['path'],e['before'],e['after'])
                applied.append(e['path'])
                save(run/('applied-'+str(len(applied))+'.json'),dict(path=e['path']))
            source_state(target,m,after=True)
            if sha(database)!=snapshot['sha256']:raise RuntimeError('Database changed during source sync')
            result='passed'
        finally:
            save(run/'sync-result.json',dict(result=result,applied=applied,database_sha256_before=snapshot['sha256'],database_sha256_after=sha(database),recorded_at=stamp()))
            print('R3_MAIN_RUN='+str(run),flush=True)
        print('R3_MAIN_SYNC_OK=1\nREAL_DATABASE_BYTES_UNCHANGED=1',flush=True)
        return run
def verify(run):
    m=manifest();run,s,target=session(run,m)
    with offline(target,m) as (database,fixture):
        source_state(target,m,after=True);current=db_snapshot(database,fixture)
        if current['sha256']!=s['before']['sha256']:raise ValueError('Database differs from sync baseline; do not restore it')
    print('R3_MAIN_VERIFY_OK=1\nREAL_DATABASE_BYTES_UNCHANGED=1')
def rollback(run):
    m=manifest();run,s,target=session(run,m)
    with offline(target,m) as (database,fixture):
        db_snapshot(database,fixture);before=sha(database)
        entries={e['path']:e for e in m['install']};ready=load(run/'backup-ready.json')
        if ready!={'planned':s['planned'],'manifest_hash':s['manifest_hash']}:raise ValueError('Backup-ready identity mismatch')
        applied=s['planned']
        if len(applied)!=len(set(applied)) or any(p not in entries for p in applied):raise ValueError('Rollback allowlist mismatch')
        for p in applied:
            e=entries[p]
            if sha(target/p) not in {e['before'],e['after']}:raise ValueError('Rollback conflict: '+p)
            if e['before'] is not None and sha(run/'original'/p)!=e['before']:raise ValueError('Backup changed: '+p)
        rolled=[]
        for p in reversed(applied):
            e=entries[p]
            if sha(target/p)==e['before']:continue  # Not replaced, or already restored before an interruption.
            if e['before'] is None:
                destination=run/'removed-new'/p;directory(destination.parent).mkdir(parents=True,exist_ok=True)
                regular(target/p)
                if destination.exists() or sha(target/p)!=e['after']:raise ValueError('New file rollback conflict')
                os.rename(target/p,destination)
            else:replace(run/'original'/p,target/p,e['after'],e['before'])
            rolled.append(p)
        if sha(database)!=before:raise RuntimeError('Database changed during source rollback')
        save(run/('rollback-'+uuid.uuid4().hex+'.json'),dict(rolled=rolled,database_unchanged=True,recorded_at=stamp()))
    print('R3_MAIN_SOURCE_ROLLBACK_OK=1\nREAL_DATABASE_NOT_RESTORED_OR_CHANGED=1')

def publish_latest(run):
    path=PACKAGE/'runs/latest-run.txt';regular(path,missing=True)
    temp=path.with_name('latest-'+uuid.uuid4().hex+'.txt')
    try:
        with temp.open('x',encoding='utf-8') as output:output.write(str(run)+'\n')
        regular(path,missing=True);os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()
