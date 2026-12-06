"""Real isolated files/Git/SQLite only; never main DB, services or models."""
import ast
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

from tools.req005_main_sync import req005_sync as tool

REPO = Path(__file__).resolve().parents[2]
SOURCE = tool.git(REPO,'rev-parse','--verify','HEAD^{commit}').decode().strip()


class DeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent = tool.ROOT / 'req005-test-temp'
        parent.mkdir(exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix='delivery-', dir=parent)
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.base_target = cls.root / 'req005-delivery-fixture-base'
        cls.make_target(cls.base_target)
        reference = {'result':'verified', 'files':[]}
        for name in tool.DOCS:
            value = ('Already synchronized before Git tracking: ' + name + '\n').encode()
            dest = cls.base_target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(value)
            reference['files'].append({'path':name,'after_sha256':tool.sha(value)})
        cls.reference = cls.root / 'document-sync.json'
        tool.save(cls.reference, reference)
        cls.base_package = cls.root / 'req005-package-fixture-base'
        built = tool.build(cls.base_package, REPO, SOURCE, cls.reference, fixture=True, target=cls.base_target)
        cls.manifest = tool.load(cls.base_package / 'manifest.json')
        for entry in cls.manifest['install']:
            if entry['path'] not in tool.DOCS and entry['before'] is not None:
                cls.write(cls.base_target / entry['path'], tool.git(REPO,'show',tool.BASE+':'+entry['path']))
        for entry in cls.manifest['context']:
            cls.write(cls.base_target / entry['path'], (cls.base_package/'payload'/entry['path']).read_bytes())
        assert tool.preflight(cls.base_package,built['manifest_sha256'],fixture=True)['database_opened'] is False

    @staticmethod
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)

    @classmethod
    def make_target(cls, target):
        target.mkdir()
        tool.save(target/'REQ005_FIXTURE.json',{'target':str(target),'nonce':uuid.uuid4().hex})
        subprocess.check_call(['git','init','-q',str(target)])
        common = Path(tool.git(REPO,'rev-parse','--git-common-dir').decode().strip())
        if not common.is_absolute():
            common = REPO / common
        (target/'.git'/'objects'/'info'/'alternates').write_bytes((common.resolve()/'objects').as_posix().encode('utf-8')+b'\n')
        tool.git(target,'symbolic-ref','HEAD','refs/heads/'+tool.BRANCH)
        tool.git(target,'update-ref','HEAD',tool.BASE)

    def setUp(self):
        token = uuid.uuid4().hex
        self.target = self.root / ('req005-delivery-fixture-'+token)
        self.make_target(self.target)
        self.package = self.root / ('req005-package-fixture-'+token)
        shutil.copytree(self.base_package,self.package)
        m = tool.load(self.package/'manifest.json')
        m['target'] = str(self.target)
        m['fixture_marker_sha256'] = tool.target_identity(self.target,True)
        tool.save(self.package/'manifest.json',m)
        self.hash = tool.file_hash(self.package/'manifest.json')
        for e in [*m['install'],*m['context']]:
            source = self.base_target/e['path']
            if source.exists():
                self.write(self.target/e['path'],source.read_bytes())
        self.m = m
        self.kw = {'fixture':True,'writers_stopped':True}

    def seed_v4(self):
        source = tool.git(REPO,'show',tool.BASE+':workbench/storage/schema_definition.py').decode('utf-8')
        constants = {}
        for node in ast.parse(source).body:
            if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name) and node.targets[0].id.endswith('_SQL'):
                constants[node.targets[0].id] = ast.literal_eval(node.value)
        migration = ast.parse(tool.git(REPO,'show',tool.BASE+':workbench/storage/database_schema.py').decode('utf-8'))
        legacy_ddl = next(node.value for node in ast.walk(migration) if isinstance(node,ast.Constant)
                          and isinstance(node.value,str) and node.value.startswith('CREATE TABLE legacy_session_imports'))
        with closing(sqlite3.connect(self.target/'agent_bridge.db')) as db,db:
            db.executescript(''.join(constants[name] for name in ('SCHEMA_SQL','EXECUTION_SCHEMA_SQL','ATTEMPT_SCHEMA_SQL','DEADLINE_SCHEMA_SQL')))
            db.execute(legacy_ddl)
            db.execute('PRAGMA user_version=4')
            db.execute("INSERT INTO workbench_messages VALUES(1,'room','codex','user','Original partial result','seed','pending')")
            db.execute("INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,source_message_id,instance_id,config_snapshot,state) VALUES('old','codex','room','workbench',1,'history','{}','failed')")
            db.execute("INSERT INTO execution_domains VALUES('codex','room','old','history',7,'quiescing')")

    def sql(self, statement):
        with closing(sqlite3.connect(self.target/'agent_bridge.db')) as db,db:
            return db.execute(statement).fetchall()

    def packaged_command(self, command, *flags):
        output = subprocess.check_output([sys.executable,'-I','-B',str(self.package/'tooling'/'req005_sync.py'),
            command,'--package',str(self.package),'--manifest-sha256',self.hash,'--fixture',
            '--writers-stopped',*flags],cwd=self.root)
        return json.loads(output)

    def test_document_before_includes_existing_untracked_topics_and_preflight_never_opens_db(self):
        topics = [e for e in self.m['install'] if e['path'] in tool.DOCS and Path(e['path']).name!='README.md']
        self.assertEqual(len(topics),4)
        for entry in topics:
            self.assertIsNotNone(entry['before'])
            self.assertEqual(tool.file_hash(self.target/entry['path']),entry['before'])
        with patch.object(tool.sqlite3,'connect',side_effect=AssertionError('No preflight DB open')):
            result = tool.preflight(self.package,self.hash,fixture=True)
        self.assertFalse(result['database_opened'])
        self.assertFalse((self.target/'agent_bridge.db').exists())
        self.assertFalse((self.package/'run').exists())
        with self.assertRaises(ValueError):
            tool.preflight(self.package,self.hash,fixture=False)

    def test_conflicting_source_package_base_and_paths_stop_before_overwrite(self):
        first = self.m['install'][0]
        self.write(self.target/first['path'],b'Unexpected local edit')
        with self.assertRaisesRegex(ValueError,'Target source conflict'):
            tool.sync(self.package,self.hash,**self.kw)
        self.assertEqual((self.target/first['path']).read_bytes(),b'Unexpected local edit')
        self.assertFalse((self.package/'run'/'source-before').exists())
        with self.assertRaises(ValueError):
            tool.preflight(self.package,'0'*64,fixture=True)
        tool.git(self.target,'update-ref','HEAD',SOURCE)
        with self.assertRaisesRegex(ValueError,'Git base/branch'):
            tool.preflight(self.package,self.hash,fixture=True)
        for value in ('../outside','/absolute','.git/config','dsh-headless-auth.patch.yml','store.db'):
            with self.subTest(path=value),self.assertRaises(ValueError):
                tool.relative(value)
        unsafe = self.root/'fake-production'
        unsafe.mkdir()
        with patch.object(tool,'MAIN',unsafe),self.assertRaises(ValueError):
            tool.package_identity(unsafe/'req005-package-fixture-bad',True,missing=True)
        self.assertFalse((unsafe/'req005-package-fixture-bad').exists())
        old_package = self.root/('req005-package-fixture-old-'+uuid.uuid4().hex)
        with self.assertRaises(ValueError):
            tool.build(old_package,REPO,tool.BASE,self.reference,fixture=True,target=self.target)
        self.assertFalse(old_package.exists())

    def test_context_tamper_package_member_and_hardlink_are_rejected(self):
        context = self.m['context'][0]
        original = (self.target/context['path']).read_bytes()
        (self.target/context['path']).write_bytes(b'Changed context')
        with self.assertRaisesRegex(ValueError,'context changed'):
            tool.preflight(self.package,self.hash,fixture=True)
        (self.target/context['path']).write_bytes(original)
        payload = self.package/'payload'/self.m['install'][0]['path']
        saved = payload.read_bytes()
        payload.write_bytes(b'Tampered payload')
        with self.assertRaisesRegex(ValueError,'Package source bytes'):
            tool.preflight(self.package,self.hash,fixture=True)
        payload.write_bytes(saved)
        os.link(payload,self.package/'linked-extra')
        with self.assertRaisesRegex(ValueError,'Hard-linked'):
            tool.preflight(self.package,self.hash,fixture=True)

    def test_writer_ack_and_live_service_lock_block_sync(self):
        with self.assertRaisesRegex(ValueError,'writers are stopped'):
            tool.sync(self.package,self.hash,fixture=True)
        with tool.application(self.package) as (_schema,ServiceLock),ServiceLock(self.target/'agent_bridge.db'):
            with self.assertRaisesRegex(RuntimeError,'Cannot acquire'):
                tool.sync(self.package,self.hash,**self.kw)
        self.assertFalse((self.package/'run'/'source-before').exists())

    def test_partial_sync_keeps_complete_backups_and_can_only_continue_forward(self):
        actual, calls = tool.atomic_replace, []
        def second_failure(*args):
            calls.append(args)
            if len(calls)==2:
                raise OSError('Controlled second replacement fault')
            return actual(*args)
        with patch.object(tool,'atomic_replace',side_effect=second_failure),self.assertRaises(OSError):
            tool.sync(self.package,self.hash,**self.kw)
        j = tool.load(self.package/'run'/'journal.json')
        self.assertTrue(j['backup_ready'])
        self.assertEqual(j['stage'],'source_partial')
        for e in self.m['install']:
            if e['before'] is not None:
                self.assertEqual(tool.file_hash(self.package/'run'/'source-before'/e['path']),e['before'])
        self.assertEqual(tool.sync(self.package,self.hash,**self.kw)['status'],'source_synced')
        tool.check_sources(self.m,self.target,after=True)
        self.assertFalse(hasattr(tool,'rollback'))

    def test_v4_unknown_rows_upgrade_and_first_proof_is_reused_after_legitimate_work(self):
        self.seed_v4()
        tool.sync(self.package,self.hash,**self.kw)
        with self.assertRaisesRegex(ValueError,'legacy-upgrade'):
            tool.migrate(self.package,self.hash,**self.kw)
        result = self.packaged_command('migrate','--allow-legacy-upgrade')
        self.assertTrue(Path(result['database_backup']).is_file())
        self.assertEqual(self.sql('SELECT exit_confirmed,state FROM execution_runs'),[(0,'failed')])
        self.assertEqual(self.sql('SELECT owner_run_id,fence,state,fresh_required FROM execution_domains'),[('old',7,'quiescing',0)])
        first = self.packaged_command('verify')
        self.assertEqual(first['first_data_preservation'],'proved_now')
        evidence = (self.package/'run'/'first-verification.json').read_bytes()
        self.sql("UPDATE workbench_messages SET content='Legitimate later business update'")
        repeated = tool.verify(self.package,self.hash,**self.kw)
        self.assertEqual(repeated['first_data_preservation'],'reused')
        self.assertEqual(repeated['current_data_comparison'],'not_repeated')
        self.assertEqual((self.package/'run'/'first-verification.json').read_bytes(),evidence)
        self.assertFalse(first['source_restore_supported'])
        database = self.target/'agent_bridge.db'
        replacement = self.target/'replacement.db'
        replacement.write_bytes(database.read_bytes())
        os.replace(replacement,database)
        with self.assertRaisesRegex(ValueError,'identity'):
            tool.verify(self.package,self.hash,**self.kw)

    def test_schema5_commit_survives_lost_journal_without_source_or_db_restore(self):
        self.seed_v4()
        tool.sync(self.package,self.hash,**self.kw)
        actual = tool.save
        def lost_commit_journal(path,value,**kwargs):
            if path.name=='journal.json' and value.get('stage') in ('migration_committed','migration_committed_needs_verify'):
                raise OSError('Controlled journal loss after database commit')
            return actual(path,value,**kwargs)
        with patch.object(tool,'save',side_effect=lost_commit_journal),self.assertRaises(OSError):
            tool.migrate(self.package,self.hash,allow_legacy_upgrade=True,**self.kw)
        self.assertEqual(self.sql('PRAGMA user_version'),[(5,)])
        self.assertEqual(tool.load(self.package/'run'/'journal.json')['stage'],'migrating')
        self.assertEqual(tool.verify(self.package,self.hash,**self.kw)['schema'],5)
        tool.check_sources(self.m,self.target,after=True)
        self.assertFalse(hasattr(tool,'restore_backup'))

    def test_actual_migration_failure_preserves_logical_v4_and_backup(self):
        self.seed_v4()
        tool.sync(self.package,self.hash,**self.kw)
        original = tool.application
        @contextmanager
        def failing_application(package):
            with original(package) as (schema,lock):
                ensure = schema.ensure_schema
                with patch.object(schema,'ensure_schema',side_effect=lambda path,**kw:ensure(path,fail_at='data',**kw)):
                    yield schema,lock
        with patch.object(tool,'application',failing_application),self.assertRaisesRegex(RuntimeError,'injected data failure'):
            tool.migrate(self.package,self.hash,allow_legacy_upgrade=True,**self.kw)
        self.assertEqual(self.sql('PRAGMA user_version'),[(4,)])
        self.assertEqual(self.sql('SELECT owner_run_id,fence,state FROM execution_domains'),[('old',7,'quiescing')])
        self.assertTrue(list(self.target.glob('agent_bridge.db.pre-v5-*.backup')))
        self.assertEqual(tool.load(self.package/'run'/'journal.json')['stage'],'migration_failed')

    def crlf_boundary(self):
        def eligible(entry):
            path = self.target/entry['path']
            return entry['path'] not in tool.DOCS and path.is_file() and b'\n' in path.read_bytes() and b'\r' not in path.read_bytes()
        install = [entry for entry in self.m['install'] if eligible(entry)][-1]
        context = next(entry for entry in self.m['context'] if eligible(entry))
        originals = {}
        for entry in (install,context):
            path = self.target/entry['path']
            originals[entry['path']] = path.read_bytes().replace(b'\n',b'\r\n')
            path.write_bytes(originals[entry['path']])
        return install,context,originals

    def test_crlf_before_and_context_keep_actual_partial_backups_and_resume(self):
        selected,context,originals = self.crlf_boundary()
        tool.preflight(self.package,self.hash,fixture=True)
        self.assertNotEqual(tool.file_hash(self.target/context['path']),context['sha256'])
        self.assertEqual(tool.file_hash(self.package/'payload'/context['path']),context['sha256'])
        actual, applied = tool.atomic_replace, []
        def stop_before_selected(source,destination,*args):
            if destination == self.target/selected['path']:
                raise OSError('Controlled partial sync before the CRLF source')
            applied.append(destination)
            return actual(source,destination,*args)
        with patch.object(tool,'atomic_replace',side_effect=stop_before_selected),self.assertRaises(OSError):
            tool.sync(self.package,self.hash,**self.kw)
        self.assertTrue(applied)
        j = tool.load(self.package/'run'/'journal.json')
        backup = self.package/'run'/'source-before'/selected['path']
        self.assertEqual(j['actual_before'][selected['path']],tool.sha(originals[selected['path']]))
        self.assertEqual(backup.read_bytes(),originals[selected['path']])
        # Both newline forms are valid initially; only the frozen raw one may resume.
        (self.target/selected['path']).write_bytes(originals[selected['path']].replace(b'\r\n',b'\n'))
        with self.assertRaisesRegex(ValueError,'Target source conflict'):
            tool.sync(self.package,self.hash,**self.kw)
        self.assertEqual(backup.read_bytes(),originals[selected['path']])
        (self.target/selected['path']).write_bytes(originals[selected['path']])
        tool.sync(self.package,self.hash,**self.kw)
        tool.check_sources(self.m,self.target,after=True)
        self.assertEqual(backup.read_bytes(),originals[selected['path']])
        self.assertEqual(tool.load(self.package/'run'/'journal.json')['actual_before'],j['actual_before'])
        self.assertEqual(tool.file_hash(self.target/selected['path']),selected['after'])

    def test_eol_boundary_does_not_accept_content_mixed_or_synced_document_changes(self):
        selected,context,originals = self.crlf_boundary()
        tool.preflight(self.package,self.hash,fixture=True)
        for entry in (selected,context):
            path = self.target/entry['path']
            path.write_bytes(originals[entry['path']]+b'Actual content edit')
            with self.assertRaises(ValueError):
                tool.preflight(self.package,self.hash,fixture=True)
            path.write_bytes(originals[entry['path']])
        document = next(e for e in self.m['install'] if e['path'] in tool.DOCS)
        path = self.target/document['path']
        original = path.read_bytes()
        path.write_bytes(original.replace(b'\n',b'\r\n'))
        self.assertEqual(document['before_allowed'],[document['before']])
        with self.assertRaisesRegex(ValueError,'Target source conflict'):
            tool.preflight(self.package,self.hash,fixture=True)
        self.assertFalse((self.package/'run').exists())
        for invalid in (b'a\r\nb\n', b'a\rb\n', b'a\0b\n'):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                tool.git_text_hashes(invalid)


if __name__ == '__main__':
    unittest.main()
