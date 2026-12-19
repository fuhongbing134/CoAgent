"""Restricted B1 delivery runs use synthetic native output and temporary databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.delivery import repair_agent as native, watch, watch_store
from workbench.delivery.actions import Actions
from workbench.delivery.reader import Unavailable
from workbench.delivery.service import DeliveryService
from workbench.execution import web_runs
from workbench.execution.managed_process import ManagedProcess, ProcessResult
from workbench.storage.database_schema import ensure_schema

P = 'workbench/sample.py'
REPLY = dict(path=P, line=2, replacement='answer = f(7)')
SECRET = 'private source placeholder'


def codex_response():
    return [dict(type='thread.started', thread_id='new_thread'),
            dict(type='turn.started'),
            dict(type='item.completed', item=dict(type='reasoning', text=SECRET)),
            dict(type='item.completed', item=dict(type='agent_message', text=json.dumps(REPLY))),
            dict(type='turn.completed')]


def encoded(records):
    return b'\n'.join(native._encode(record) for record in records)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.database = self.folder / 'fixture.db'
        self.service = SimpleNamespace(target=SimpleNamespace(root=self.folder / 'repo'), instance='test-host')
        self.agent = native.RepairAgent(self.service, self.database)

    def test_model_output_is_never_a_command(self):
        for change in [
                dict(path='../notallowed', line=2, replacement='abc'),
                dict(REPLY, command='do something'),
                dict(REPLY, line=True),
                dict(REPLY, replacement='line\nanother'),
                dict(REPLY, line=0)]:
            with patch.object(self.agent, '_ask', return_value=change), self.assertRaises(Unavailable):
                self.agent.fix('room', {P: 'a\nb'}, 'why', lambda: True, Mock())

    def test_tool_events_and_ambiguous_outputs_stop(self):
        records = codex_response()
        self.assertEqual(native._output('codex', encoded(records)), REPLY)
        for event in [dict(type='item.started', item={'type': 'command_execution'}),
                      dict(type='item.completed', item={'type': 'mcp_tool_call'}), records[-2]]:
            with self.assertRaises(Unavailable):
                native._output('codex', encoded([*records[:-1], event, records[-1]]))
        with self.assertRaises(ValueError):
            native._parse('{"approve":false,"approve":true}')
        end = dict(type='end', sessionId='abc', stopReason='end_turn')
        rec = dict(type='text', data='{"approve":true}')
        valid = [dict(type='thought', data=SECRET), rec, dict(type='usage'), end]
        self.assertEqual(native._output('grok', encoded(valid)), dict(approve=True))
        with self.assertRaises(Unavailable):
            native._output('grok', encoded([rec, dict(type='tool'), end]))

    def test_review_bound_to_material(self):
        def reply(room, agent, instruction, scope, current, started):
            seen.append(scope)
            return dict(approve=True, digest=seen[0]['digest'])
        seen = []
        with patch.object(self.agent, '_ask', side_effect=reply):
            self.assertTrue(self.agent.review('room', {}, {P: 'a'}, 'diff', lambda: True))
            self.assertFalse(self.agent.review('room', {}, {P: 'b'}, 'diff', lambda: True))
            self.assertFalse(self.agent.review('room', {}, {P: 'a'}, 'diff2', lambda: True))

    def test_no_grant_shared_credentials_or_resume(self):
        with patch.dict(os.environ, {'GH_TOKEN': SECRET, 'GITHUB_TOKEN': SECRET,
                                     'OPENAI_API_KEY': SECRET, 'GIT_ASKPASS': SECRET}), \
                patch.object(native.web_backends, 'resolve_codex_command', return_value='codex.exe'), \
                patch.object(native.policy, 'check_instructions'), \
                patch.object(native.policy, 'arguments', return_value=[]) as policy:
            cmd, env, stdin = native._prepare('codex', str(self.folder), b'fixture', lambda: True)
        self.assertFalse(policy.call_args.kwargs['probe_tool'])
        self.assertNotIn(SECRET, env.values())
        self.assertNotIn('resume', cmd)
        self.assertTrue({'--ignore-user-config', '--ephemeral', 'read-only'} <= set(cmd))
        self.assertEqual(stdin, b'fixture')

    def initialize(self):
        ensure_schema(self.database)
        with closing(sqlite3.connect(self.database)) as db:
            self.service.identity = native.database_identity(db)

    def _registry(self):
        registry = dict(ACTIVE_RUNS={}, ACTIVE_RUNS_LOCK=threading.Lock())
        lookup = partial(web_runs.active_run, **registry)
        runs = (partial(web_runs.register_active_run, utc_now=lambda: 'start', **registry), lookup,
                partial(web_runs.unregister_active_run, **registry))
        stop = partial(web_runs.stop_active_run, active_run=lookup, DB_PATH=self.database,
                       connect_workbench=partial(sqlite3.connect, self.database), utc_now=lambda: 'end')
        return registry, runs, stop

    def _stop_at_finish(self, agent, *, stop_all=False):
        self.initialize()
        registry, runs, stop = self._registry()
        active = registry['ACTIVE_RUNS']
        target = SimpleNamespace(root=self.folder / 'repo', repo='owner/repo', account='owner', identity=(1, 2))
        service = DeliveryService(target, 'fixture', self.service.identity)
        actions = Actions(service, allowed=['commit', 'push'], merge_check=True, directory=self.folder / 'journal')
        actions.enable_watch(self.database, runs=runs)
        worker = actions.watch
        pin = dict(account_id=1, repo_id=2, visibility='private', number=24, branch='feat/example',
                   head='a' * 40, source='a' * 40, base='b' * 40, candidate='c' * 40, tree='d' * 40,
                   run_id=601, attempt=1, job_id=201, failure_step='offline')
        broken = 'def f(n): return n\nanswer = f()\n'
        snapshot = SimpleNamespace(files={P: broken}, base={P: broken.replace('f()', 'f(0)')}, eligible=[P])
        task = worker.task = watch.Task('room', service.view('room')['version'], pin, (P,), (P,),
                                        'grok', True, snapshot, None)
        pool = self.enterContext(ThreadPoolExecutor(max_workers=1))
        requested = threading.Event()
        stops = []

        def run(command, *, input, on_running, on_stage, **kwargs):
            entry, = active.values()
            execution = entry['execution']
            with actions.journal.acquire() as db:
                self.assertEqual(watch_store.pending_run(actions.journal, db)['run'], execution.token.run_id)
            on_running(None)
            on_stage('resume_succeeded', None)
            if command[0] == agent:
                cancel, finish = execution.cancel, execution.tracker.finish_run

                def signal():
                    # The ordinary stop now holds state_lock and has set cancel_requested.
                    requested.set()
                    cancel()

                def race(*args, **kwargs):
                    # Execution.finish holds its own lock until it has set done.
                    if stop_all:
                        future = pool.submit(web_runs.stop_all_active_runs, stop_active_run=stop, **registry)
                    else:
                        future = pool.submit(stop, entry['message_id'])
                    stops.append((future, execution))
                    self.assertTrue(requested.wait(3))
                    return finish(*args, **kwargs)

                self.enterContext(patch.object(execution, 'cancel', side_effect=signal))
                self.enterContext(patch.object(execution.tracker, 'finish_run', side_effect=race))
            if command[0] == 'codex':
                records = codex_response()
            else:
                digest = json.loads(input.split(b'\n', 1)[1])['digest']
                records = [dict(type='text', data=json.dumps(dict(approve=True, digest=digest))),
                           dict(type='end', sessionId='fixture', stopReason='end_turn')]
            return ProcessResult('completed', 0, encoded(records), b'', 'confirmed')

        with patch.object(native, '_prepare', side_effect=lambda a, d, p, c: ([a], {}, p)), \
                patch.object(ManagedProcess, 'run', side_effect=run), \
                patch.object(watch.repair_imports, 'require_import'), patch.object(worker, '_clean'), \
                patch.object(worker, '_install') as install:
            with self.assertRaisesRegex(Unavailable, '^expired$'):
                worker._repair(task)
        future, execution = stops[0]
        self.assertEqual(future.result(timeout=3), 1)
        self.assertFalse(execution.cancelled.is_set())
        self.assertFalse(active)
        self.assertEqual(task.rounds, 1)
        self.assertEqual(task.edits, {} if agent == 'codex' else {P: broken.replace('f()', 'f(7)')})
        self.assertEqual([r['approved'] for r in task.reviews], [] if agent == 'codex' else [False])
        install.assert_not_called()
        with actions.journal.acquire() as db:
            self.assertIsNone(watch_store.pending_run(actions.journal, db))
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT sender_id,status FROM workbench_messages ORDER BY id').fetchall(),
                             [('codex', 'cancelled')] if agent == 'codex' else
                             [('codex', 'completed'), ('grok', 'cancelled')])

    def test_stop_at_repair_finish_discards_candidate(self):
        self._stop_at_finish('codex')

    def test_stop_at_review_finish_prevents_preauthorized_writeback(self):
        self._stop_at_finish('grok')

    def test_stop_all_at_review_finish_prevents_preauthorized_writeback(self):
        self._stop_at_finish('grok', stop_all=True)

    def _fix_with_result(self, result):
        def run(command, *, on_running, on_stage, **kwargs):
            on_running(None)
            on_stage('resume_succeeded', None)
            return result

        with patch.object(native, '_prepare', return_value=(['unused'], {}, b'')), \
                patch.object(ManagedProcess, 'run', side_effect=run):
            return self.agent.fix('room', {P: 'a\nb'}, 'hint', lambda: True, Mock())

    def test_stop_after_confirmed_finish_is_rejected(self):
        self.initialize()
        registry, self.agent.runs, stop = self._registry()
        self.agent.bind_run = Mock()

        def release(run_id):
            entry, = registry['ACTIVE_RUNS'].values()
            self.assertEqual(entry['execution'].token.run_id, run_id)
            self.assertFalse(stop(entry['message_id']))

        self.agent.release_run = Mock(side_effect=release)
        result = self._fix_with_result(ProcessResult('completed', 0, encoded(codex_response()), b'', 'confirmed'))
        self.agent.release_run.assert_called_once_with(self.agent.bind_run.call_args.args[0])
        self.assertEqual(result, {P: 'a\nanswer = f(7)'})

    def test_execution_cancellation_alone_discards_completed_output(self):
        self.initialize()
        registry, self.agent.runs, _ = self._registry()
        parse = native._output

        def cancel(agent, raw):
            entry, = registry['ACTIVE_RUNS'].values()
            entry['execution'].cancel()
            return parse(agent, raw)

        with patch.object(native, '_output', side_effect=cancel), self.assertRaisesRegex(Unavailable, '^expired$'):
            self._fix_with_result(ProcessResult('completed', 0, encoded(codex_response()), b'', 'confirmed'))
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT state FROM execution_runs').fetchall(), [('cancelled',)])

    @unittest.skipUnless(os.name == 'nt', 'Windows managed process')
    def test_server_b1_original_pin_to_local_review(self):
        import time
        import web_chat as web
        from tests.unit.test_req018_watch_reader import Fixture
        from tests.unit.test_req018_repair_imports import source
        from workbench.delivery import local, repair_files, repair_imports
        path = 'workbench/execution/managed_process.py'
        fixture = Fixture()
        target = SimpleNamespace(root=str(self.folder / 'repo'), repo=fixture.target.repo, account='owner',
                                 identity=(123, 456), check=Mock())
        broken = 'def f(n): return n\nanswer = f()\n'
        base = broken.replace('f()', 'f(0)')
        snapshot = SimpleNamespace(target=target, head=fixture.pr['sha'], tree='d' * 40, branch=fixture.pr['head'],
                                   files={path: broken}, base={path: base}, eligible=[path],
                                   sources={path: SimpleNamespace(mode='100644', blob_eol='\n')})
        entries = {p: ['100644', local._blob(source(p))] for p in repair_imports._pinned('offline', path)}
        entries[path] = ['100644', local._blob(broken.encode())]
        git = Mock()
        git.head.return_value = (snapshot.branch, snapshot.head)
        git.run.return_value = snapshot.tree.encode()
        records = codex_response()
        records[-2]['item']['text'] = json.dumps(dict(REPLY, path=path))
        cmd = [sys.executable, '-I', '-B', '-c',
               'import sys; sys.stdout.buffer.write(' + repr(encoded(records)) + ')']
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.folder), AGENT_MODEL_SETTINGS_DIR=str(self.folder),
                                    AGENT_R3_SAFE_RETRY='0', AGENT_EXECUTION_RECOVERY='0', AGENT_TEXT_CHAT='0'))
        self.enterContext(patch.multiple(web, DB_PATH=self.database, PROJECT_DIR=self.folder, COLLAB_SERVICE=None,
                                         DOCS_SERVICE=None, SERVICE_INSTANCE_ID=None, SERVICE_DATABASE_IDENTITY=None))
        self.enterContext(patch('workbench.delivery.merge_check.MergeCheck', return_value=fixture))
        self.enterContext(patch('workbench.delivery.watch.WatchReader', return_value=fixture))
        self.enterContext(patch.object(repair_files, 'capture', return_value=snapshot))
        self.enterContext(patch.object(repair_imports, 'Git', return_value=git))
        self.enterContext(patch.object(repair_files, '_entry_table', return_value=entries))
        self.enterContext(patch.object(native, '_prepare', return_value=(cmd, native.policy.environment(), b'')))
        apply = self.enterContext(patch.object(repair_files, 'apply_files'))
        with web.startup_server(0, delivery=target, delivery_actions=('commit', 'push'), merge_check=True,
                                delivery_b1=True, docs_enabled=False) as server:
            context = dict(conversation_id='default', delivery_version=server.delivery.view('default')['version'],
                           panel_id='1' * 32)

            def action(name, **body):
                return server.delivery_actions.handle(name, dict(context, **body), lambda _: target.root)

            check = action('check')
            plan = action('watch-plan', number=check['number'])
            action('watch-start', plan_id=plan['plan_id'], reviewer='human', paths=[path], writeback=False)
            until = time.monotonic() + 8
            while time.monotonic() < until:
                task = action('watch-status')
                if task['phase'] not in ('waiting', 'repairing'):
                    break
                time.sleep(0.02)
            self.assertEqual(task['phase'], 'review', task)
            self.assertIn('answer = f(7)', task['diff'])
            self.assertEqual(task['rounds'], 1)
            action('watch-reject', task_id=task['task_id'], revision=task['revision'])
        apply.assert_not_called()
        self.assertFalse(web.ACTIVE_RUNS)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertFalse(db.execute('SELECT * FROM workbench_agent_sessions').fetchall())
            self.assertNotIn('answer = f(7)', '\n'.join(db.iterdump()))

    def test_failed_registration_never_launches_or_clears_another_run(self):
        self.initialize()
        self.agent.bind_run = Mock(side_effect=Unavailable('storage'))
        self.agent.release_run = Mock()
        with patch.object(native, '_prepare', return_value=(['unused'], {}, b'')), \
                patch.object(ManagedProcess, 'run') as launch, self.assertRaisesRegex(Unavailable, '^storage$'):
            self.agent.fix('room', {P: 'a\nb'}, 'hint', lambda: True, Mock())
        launch.assert_not_called()
        self.agent.release_run.assert_not_called()
        with closing(sqlite3.connect(self.database)) as db:
            run_id, state, snapshot = db.execute('SELECT run_id,state,config_snapshot FROM execution_runs').fetchone()
            self.agent.bind_run.assert_called_once_with(run_id)
            self.assertEqual(state, 'failed')
            self.assertEqual(json.loads(snapshot)['execution_identity']['exit_evidence'], 'not_started')

    def test_release_failure_after_confirmed_exit_discards_the_result(self):
        self.initialize()
        self.agent.bind_run = Mock()
        self.agent.release_run = Mock(side_effect=Unavailable('storage'))
        process = ProcessResult('completed', 0, encoded(codex_response()), b'', 'confirmed')
        with self.assertRaisesRegex(Unavailable, '^storage$'):
            self._fix_with_result(process)
        with closing(sqlite3.connect(self.database)) as db:
            run_id, state, confirmed = db.execute('SELECT run_id,state,exit_confirmed FROM execution_runs').fetchone()
            self.agent.bind_run.assert_called_once_with(run_id)
            self.agent.release_run.assert_called_once_with(run_id)
            self.assertEqual((state, confirmed), ('completed', 1))
            self.assertEqual(db.execute('SELECT status FROM workbench_messages').fetchall(), [('failed',)])

    def test_failure_preserves_unknown_exit(self):
        self.initialize()
        self.agent.bind_run = Mock()
        self.agent.release_run = Mock()
        process = ProcessResult('failed', 1, b'', b'', 'unknown')
        with self.assertRaisesRegex(Unavailable, '^exit_unknown$'):
            self._fix_with_result(process)
        with closing(sqlite3.connect(self.database)) as db:
            run_id, state = db.execute('SELECT run_id,state FROM execution_runs').fetchone()
            self.agent.bind_run.assert_called_once_with(run_id)
            self.agent.release_run.assert_not_called()
            self.assertEqual(state, 'quiescing')

    def _busy_directory(self, result):
        cleanup = tempfile.TemporaryDirectory.cleanup

        def busy(directory):
            cleanup(directory)
            raise PermissionError('synthetic directory lock')

        with patch.object(tempfile.TemporaryDirectory, 'cleanup', busy):
            self._fix_with_result(result)

    def test_cleanup_failures_cannot_mask_unknown_exit(self):
        self.initialize()
        self.agent.bind_run = Mock()
        self.agent.release_run = Mock()
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("""CREATE TRIGGER busy BEFORE UPDATE OF status ON workbench_messages
                          BEGIN SELECT RAISE(ABORT, 'synthetic storage error'); END""")
        with self.assertRaisesRegex(Unavailable, '^exit_unknown$'):
            self._busy_directory(ProcessResult('failed', 1, b'', b'', 'unknown'))
        self.agent.bind_run.assert_called_once()
        self.agent.release_run.assert_not_called()
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT status FROM workbench_messages').fetchall(), [('pending',)])

    def test_cleanup_failure_alone_discards_the_candidate(self):
        self.initialize()
        with self.assertRaisesRegex(Unavailable, '^agent$'):
            self._busy_directory(ProcessResult('completed', 0, encoded(codex_response()), b'', 'confirmed'))
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT state FROM execution_runs').fetchall(), [('completed',)])

    @unittest.skipUnless(os.name == 'nt', 'Windows managed process')
    def test_real_job_domain_no_shared_output_no_session(self):
        self.initialize()
        started = Mock()
        command = [sys.executable, '-I', '-B', '-c',
                   'import sys; sys.stdout.buffer.write(' + repr(encoded(codex_response())) + ')']
        with patch.object(native, '_prepare', return_value=(command, native.policy.environment(), b'')):
            result = self.agent.fix('room', {P: SECRET + '\nanswer = f()'}, 'hint', lambda: True, started)
        started.assert_called_once()
        self.assertEqual(result, {P: SECRET + '\nanswer = f(7)'})
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT state FROM execution_domains').fetchall(), [('idle',)])
            self.assertEqual(db.execute('SELECT status FROM workbench_messages').fetchall(), [('completed',)])
            self.assertFalse(db.execute('SELECT * FROM workbench_agent_sessions').fetchall())
            dump = '\n'.join(db.iterdump())
            for value in (SECRET, P, 'answer = f(7)'):
                self.assertNotIn(value, dump)
