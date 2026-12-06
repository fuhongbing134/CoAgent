"""Marked new sources/private DB only. No main DB, models or historical scene."""
from contextlib import closing
from pathlib import Path
import hashlib,json,os,subprocess,sys,uuid
sys.path.insert(0,str(Path(__file__).resolve().parent))
from build_package import build,save,sha,load

REPO=Path(__file__).resolve().parents[2]
ROOT=REPO.parents[1]
OUT=ROOT/'outputs/REQ004_R3_MAIN_SYNC_PREP'
PARENT=ROOT/'outputs/REQ004_R6_R7_CLOSEOUT/startup'
PYTHON=Path(sys.executable)
PS=Path(os.environ['WINDIR'])/'System32/WindowsPowerShell/v1.0/powershell.exe'


def blobs(names):
    # Query path -> OID separately, then only feed OIDs to cat-file --batch.
    raw=subprocess.check_output(['git','ls-tree','-rz','--full-tree','c0513c38614c52f0586e4406a58afa74b26d10b7'],cwd=REPO)
    mapping={}
    for entry in raw.split(b'\0'):
        if not entry:continue
        head,name=entry.split(b'\t',1);mapping[name.decode('utf-8')]=head.split()[2].decode('ascii')
    ids=list(dict.fromkeys(mapping[name] for name in names));raw=subprocess.check_output(
        ['git','cat-file','--batch'],cwd=REPO,input=('\n'.join(ids)+'\n').encode())
    values={};position=0
    for oid in ids:
        end=raw.index(b'\n',position);header=raw[position:end].split();size=int(header[2]);position=end+1
        assert header[0].decode()==oid and header[1]==b'blob'
        values[oid]=raw[position:position+size];position+=size+1
    return {name:values[mapping[name]] for name in names}


class Fixture:
    def __init__(self):
        self.target=Path.home()/'Documents/Codex'/('agent-lab-r3-sync-rehearsal-'+uuid.uuid4().hex+'-中文')
        self.target.mkdir();self.id=uuid.uuid4().hex
        self.work=OUT/('fixture-'+self.id);self.work.mkdir(parents=True)
        self.package=Path.home()/'Documents/Codex'/('r3-pkg-'+self.id[:8])
        base=load(PARENT/'source-binding.json')
        expected={e['path']:e['after'] for e in base['install']};expected.update({e['path']:e['sha256'] for e in base['context']})
        for name,data in blobs(expected).items():
            assert hashlib.sha256(data).hexdigest()==expected[name]
            path=self.target/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
        save(self.target/'.r3_main_sync_fixture.json',dict(package_id='REQ004_R3_MAIN_SYNC_V1',target=str(self.target),token=self.id))
        sys.path.insert(0,str(REPO));import agent_bridge
        agent_bridge.initialize_db(db_path=self.target/'agent_bridge.db')
        from workbench.collaboration.collaboration_actions import ActionStore
        from workbench.execution.service_instance import ServiceInstanceLock
        from workbench.execution.migration_barrier import MigrationBarrier
        import sync_core as core
        store=ActionStore(self.target/'agent_bridge.db')
        historical=dict(owner_id='codex',final_responder_id='codex',tasks=[dict(task_id='old-task',agent_id='codex',instruction='Synthetic settled history',depends_on=[])])
        store.create('fixture-historical','Synthetic history only',historical);store.initialize('fixture-historical');store.bind('fixture-historical','fixture-history');store.stop('fixture-historical')
        with store.transaction() as db:
            db.execute('CREATE TABLE r3_main_rehearsal_guard(token TEXT NOT NULL)');db.execute('INSERT INTO r3_main_rehearsal_guard VALUES (?)',(self.id,))
            db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('fixture-history','codex','user','Synthetic settled history','now','completed')")
            history=core.history(db)
        with ServiceInstanceLock(self.target/'agent_bridge.db'),MigrationBarrier(self.target/'agent_bridge.db',exclusive=True):pass
        old=self.work/'parent-http';run=old/'runs'/('httpfix-'+self.id);run.mkdir(parents=True)
        (old/'manifest.json').write_bytes((PARENT/'tooling/http-baseline.json').read_bytes())
        state=dict(MainProject=str(self.target),Entry=str(old/'http_fix.ps1'),RunDirectory=str(run))
        save(self.work/'http-state.json',state)
        session=dict(package_id='REQ004_HTTP_DISCONNECT_FIX_V1',manifest_hash=sha(old/'manifest.json'),target=str(self.target),nonce=self.id,
                     before=dict(history=history),origin='synthetic_author_fixture_not_main')
        save(run/'session.json',session);save(run/'sync-result.json',dict(result='passed',origin='synthetic_author_fixture_not_main'))
        save(run/'startup-fixture.json',dict(target=str(self.target),manifest_hash=session['manifest_hash'],nonce=self.id,
            a4_enabled=True,readonly_parallel=True,parallel_width=2,automatic_production_retry_enabled=False,origin='synthetic_author_fixture_not_main'))
        wanted=dict(state_sha256=sha(self.work/'http-state.json'),run_dir=str(run),session_sha256=sha(run/'session.json'),session_nonce=self.id,
            sync_result_sha256=sha(run/'sync-result.json'),startup_file='startup-fixture.json',startup_sha256=sha(run/'startup-fixture.json'))
        save(self.work/'parent.json',wanted)
        raw=subprocess.check_output(['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=REPO)
        names=sorted({n.decode('utf-8') for n in raw.split(b'\0') if n and (REPO/n.decode('utf-8')).is_file()})
        changed=[name for name in names if sha(REPO/name)!=expected.get(name)]
        save(self.work/'paths.json',changed)
        build(self.package,REPO,self.work/'paths.json',PARENT/'source-binding.json',self.work/'http-state.json',fixture_parent=self.work/'parent.json')
        self.run=None;self.count=0

    def call(self,mode, *, expected=0,python=PYTHON,env=None):
        self.count+=1
        args=[str(PS),'-NoProfile','-ExecutionPolicy','Bypass','-File',str(self.package/'r3_main.ps1'),'-Mode',mode,
              '-TargetRoot',str(self.target),'-PyExe',str(python)]
        if self.run is not None and mode not in {'Check','Preflight','Apply'}:args+=['-RunDirectory',str(self.run)]
        from workbench.execution.managed_process import ManagedProcess
        result=ManagedProcess().run(args,timeout=40,cwd=str(REPO),env=env)
        output=(result.stdout+result.stderr).decode('utf-8-sig',errors='replace')
        (self.work/('%02d-%s.log'%(self.count,mode))).write_text(output,encoding='utf-8')
        if result.returncode!=expected or result.exit_evidence!='confirmed':raise AssertionError((mode,result.outcome,result.returncode,result.exit_evidence,output[-5000:]))
        if mode=='Apply' and result.returncode==0:self.run=Path((self.package/'runs/latest-run.txt').read_text(encoding='utf-8').strip())
        return output

    def shim(self):
        script=self.work/'native_metadata_fixture.py'
        script.write_text('''import sys,runpy,threading,urllib.request
from pathlib import Path
args=sys.argv[1:]
assert args[:5]==['-I','-B','-X','utf8','-u'],args
entry=Path(args[5]);sys.path.insert(0,str(entry.parent))
import native_preflight
def metadata(*_a,**_k):
    return {'codex':'fixture-no-cli','grok':'fixture-no-cli'},[{'origin':'author_metadata_standin_no_cli_no_model'}]
native_preflight.native_preflight=metadata
import bootstrap_main
original=bootstrap_main.prepared
def prepared(*a,**k):
    values=original(*a,**k);web=values[-1]
    def serve(server,port):
        thread=threading.Thread(target=server.serve_forever);thread.start()
        try:
            with urllib.request.urlopen('http://127.0.0.1:'+str(port)+'/api/messages?conversation_id=fixture-history',timeout=5) as response:
                assert response.status==200
        finally:
            server.shutdown();thread.join(5)
    web.serve=serve
    return values
bootstrap_main.prepared=prepared
sys.argv=[str(entry),*args[6:]]
runpy.run_path(str(entry),run_name='__main__')
''',encoding='utf-8')
        command=self.work/'metadata-fixture.cmd'
        command.write_text('@echo off\r\n"'+str(PYTHON)+'" -I -B -X utf8 "'+str(script)+'" %*\r\nexit /b %errorlevel%\r\n',encoding='utf-8')
        return command


def main():
    OUT.mkdir(parents=True,exist_ok=True);fixture=Fixture()
    save(OUT/'CURRENT_FIXTURE.json',dict(target=str(fixture.target),package=str(fixture.package),work=str(fixture.work)))
    before=sha(fixture.target/'agent_bridge.db')
    fixture.call('Check');fixture.call('Preflight');fixture.call('Apply');fixture.call('Verify')
    assert sha(fixture.target/'agent_bridge.db')==before
    original_pointer=(fixture.package/'runs/latest-run.txt').read_bytes()
    original_runs=sorted(p.name for p in (fixture.package/'runs').iterdir())
    fixture.call('Apply',expected=1)
    assert (fixture.package/'runs/latest-run.txt').read_bytes()==original_pointer
    assert sorted(p.name for p in (fixture.package/'runs').iterdir())==original_runs
    status=json.loads(fixture.call('Status'));assert status['sync']['result']=='passed'
    fixture.call('Start',python=fixture.shim());fixture.call('Integrate')
    status=json.loads(fixture.call('Status'));assert status['integration'][0]['record']['result']=='passed'
    fixture.call('Rollback')
    baseline=load(PARENT/'source-binding.json');expected={e['path']:e['after'] for e in baseline['install']}
    expected.update({e['path']:e['sha256'] for e in baseline['context']})
    assert all(sha(fixture.target/name)==value for name,value in expected.items())
    save(fixture.work/'POSITIVE_RESULT.json',dict(result='passed',source_before_restored=True,
        database_not_restored=True,controlled_integration=True,main_touched=False,scope='private_marked_fixture_only'))
    print('R3_PRIVATE_REHEARSAL_OK='+str(fixture.work))


if __name__=='__main__':main()
