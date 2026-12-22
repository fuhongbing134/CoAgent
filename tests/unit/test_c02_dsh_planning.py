"""C02 transport tests. Only synthetic children, throwaway SQLite and a fake login directory."""

from functools import partial
import hashlib
import json
from pathlib import Path
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.unit.test_a5_stop_start import Fixture
from tests.unit.test_req013_native_policy import codex_command
from workbench.adapters import dsh_planning as dsh, parallel_policy
from workbench.adapters.grok_adapter import command as grok_command
from workbench.agents.model_settings import defaults
from workbench.collaboration.attempt_identity import bind_message
from workbench.execution import web_runs
from workbench.execution.managed_process import ProcessResult


class CorrectionSwitchTests(unittest.TestCase):
    def test_pinned_lookup_without_overriding_user_opt_out(self):
        import web_chat as web
        with patch.dict(os.environ):
            os.environ.pop('AGENT_C02_CORRECTION', None)
            self.assertTrue(web._correction_enabled())
            for value in ('0', '', 'true', 'unexpected'):
                os.environ['AGENT_C02_CORRECTION'] = value
                self.assertFalse(web._correction_enabled())
                self.assertFalse(web._correction_probe(None, 'unused'))
            os.environ['AGENT_C02_CORRECTION'] = '1'
            self.assertTrue(web._correction_enabled())
        self.assertFalse(dsh.supported('unverified', defaults()['agents'][dsh.AGENT]))


def events(cwd, sid='unique'):
    bridge = dict(type='coagent.progress', session_id=sid, attempt_id='one', version=1)
    return [
        dict(type='session', sessionId=sid, cwd=str(cwd)),
        dict(type='status', phase='turn_start', turn=1),
        dict(type='status', phase='step_start', turn=1, step=1),
        dict(bridge, phase='start', index=0),
        dict(bridge, phase='chunk', kind='reasoning', index=0, text='process only'),
        dict(bridge, phase='chunk', kind='text', index=1, text='PRIVATE'),
        dict(bridge, phase='end', state='committed', index=2),
        dict(type='text', text='answer'),
        dict(type='status', phase='step_end', turn=1, step=1, usage=dict(inputTokens=8, secret='PRIVATE')),
        dict(type='status', phase='turn_end', turn=1, reason=dict(kind='completed')),
        dict(type='final', text='answer', sessionId=sid, reason=dict(kind='completed')),
    ]


def lines(items):
    return b''.join(json.dumps(e).encode() + b'\n' for e in items)


class HeadlessEvents(unittest.TestCase):
    def test_one_committed_step_consistent_identity_and_no_tool_or_retry(self):
        cwd = Path.cwd()
        source = events(cwd)
        self.assertEqual(dsh._answer(lines(source), cwd), ('answer', {'inputTokens': 8}))
        self.assertEqual(dsh._answer(lines(source[:3] + source[7:]), cwd)[0], 'answer')
        for pos, item in [
                (0, {'cwd': 'old'}), (0, {'sessionId': '../escape'}), (3, {'session_id': 'other'}),
                (4, {'attempt_id': 'other'}), (5, {'kind': 'tool'}), (6, {'state': 'abandoned'}),
                (7, {'type': 'tool_call'}), (7, {'type': 'tool_result'}), (7, {'type': 'error'}),
                (7, {'nested': {'toolCalls': ['bash']}}), (8, {'step': 2}), (9, {'turn': 2}),
                (9, {'reason': {'kind': 'failed'}}), (-1, {'text': ' '}), (-1, {'sessionId': 'other'}),
                (-1, {'error': 'secret'}), (-1, {'text': '\ud800'})]:
            with self.subTest(pos=pos, item=item), self.assertRaises(ValueError):
                altered = source.copy()
                altered[pos] = dict(source[pos], **item)
                dsh._answer(lines(altered), cwd)
        for output in [
                lines(source[1:]), lines(source[:-1]), lines(source + source[-1:]),
                lines(source[:1] + source), lines(source[:7] + source[3:]), lines(source[:3] + source[2:]),
                lines(source[:6] + source[7:]), lines(source) + b'\xff',
                lines(source).replace(b'"text": "answer"', b'"text":"duplicate", "text":"answer"'),
                lines(source).replace(b'"inputTokens": 8', b'"inputTokens": NaN')]:
            with self.subTest(case=output[-80:]), self.assertRaises(ValueError):
                dsh._answer(output, cwd)


class IsolatedCalls(Fixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.home = self.directory / 'fixture-login'
        self.home.mkdir()
        self.enterContext(patch.dict(os.environ, DSH_HOME=str(self.home),
                                     DSH_HEADLESS_PATCH=str(dsh._AUTH), NODE_OPTIONS='PRIVATE',
                                     DSH_PATCH='PRIVATE', DEEPSEEK_API_KEY='PRIVATE', DSH_SESSION_ID='old'))
        self.exe = str(self.directory / 'fixture.exe')
        self.settings = defaults()
        self.settings['agents'][dsh.AGENT]['model'] = 'deepseek-flash'
        # Direct jobs have no Web model picker. Inject the original selection only at admission.
        self.enterContext(patch('workbench.execution.execution_tracking._job_model_settings',
                                return_value=self.settings))
        self.image = self.enterContext(patch.object(dsh, 'capability', return_value=(dsh.VERSION, True)))
        self.enterContext(patch('workbench.adapters.model_selection.capability', self.image))
        self.enterContext(patch.object(dsh, 'build_dsh_command', side_effect=lambda cmd, args:
                                       ([cmd, '--expose-internals', 'entry.js', *args], False, True)))
        self.enterContext(patch.object(dsh, '_CONFIG_SHA256', hashlib.sha256(b'fixture').hexdigest()))
        self.probe = self.enterContext(patch.object(dsh, 'ManagedProcess')).return_value.run
        self.probe.side_effect = self.inspect
        self.worker = self.enterContext(patch('workbench.execution.execution_runtime.ManagedProcess')).return_value
        self.worker.run.side_effect = self.native
        self.worker.pid = 123
        self.worker.creation_filetime.return_value = 456
        self.prepare = partial(web_runs.prepare_execution_session, active_run=lambda _: self.run_info,
                               DSH_SESSION_KEY='deepseek-harness-headless', GROK_SESSION_KEY='grok-headless',
                               SESSION_CONFIGURATION_RESOLVER=None)
        self.launch = partial(web_runs.run_managed_process, active_run=lambda _: self.run_info)
        self.sid, self.outcome, self.exit = 'unique', 'completed', 'confirmed'
        self.config = b'fixture'

    def start(self, policy='c02_repair_v1', agent=dsh.AGENT, job='job'):
        if agent == dsh.AGENT and policy != 'corrected_text_v1':
            self.store.create(job, 'fixture', dict(owner_id=agent, final_responder_id='codex', tasks=[
                dict(task_id='old', agent_id=agent, instruction='old', depends_on=[])]))
            self.store.initialize(job)
            self.store.bind(job, job)
            self.store.reserve_attempt(job, 'call', agent, 'owner', 'work')
            number = self.message(job, agent)
            with self.store.job_transaction(job) as db:
                bind_message(db, job, 'call', number)
        else:
            number = self.job(job, agent=agent)
        self.exec = self.execution(job, message=number, agent=agent)
        self.exec.execution_policy = policy
        self.run_info = dict(execution=self.exec, agent_id=agent, collaboration=(job, 'call'))
        self.message_id = number

    def inspect(self, command, *, cwd, env, **kwargs):
        self.probe_args = (command, cwd, env, kwargs)
        (cwd.parent / 'data' / 'profiles' / 'headless').mkdir(parents=True)
        return ProcessResult('completed', 0, self.config, b'', 'confirmed')

    def native(self, command, **kw):
        kw['on_created'](self.worker)
        kw['on_running'](self.worker)
        with kw['resume_guard']() as allowed:
            if not allowed:
                return ProcessResult('cancelled', 1, b'', b'', 'confirmed')
            kw['on_stage']('resume_succeeded', self.worker)
        if self.exec.agent_id == dsh.AGENT:
            output = lines(events(kw['cwd'], self.sid))
        elif self.exec.agent_id == 'codex':
            output = lines([dict(type='thread.started', thread_id=self.sid), dict(type='turn.started'),
                            dict(type='item.completed', item=dict(type='agent_message', text='answer')),
                            dict(type='turn.completed')])
        else:
            output = lines([dict(type='text', data='answer'),
                            dict(type='end', sessionId=self.sid, stopReason='end_turn')])
        kw['on_output']('stdout', output)
        return ProcessResult(self.outcome, 0, output, b'PRIVATE', self.exit)

    def invoke(self, prompt='filtered', resolver=None):
        return dsh.run_if_isolated(
            self.message_id, prompt, active_run=lambda _: self.run_info,
            resolve_dsh_command=lambda: self.exe, prepare_execution_session=self.prepare,
            run_managed_process=self.launch, timeout=45, touch_agent_last_seen=lambda _: None,
            worker_reply=lambda _, text, status: (status, text), resolver=resolver)

    def test_guard_binds_image_pair_login_scope_and_strategy_without_starting_anything(self):
        Path(self.exe).touch()
        pair = next(pair for pair, version in dsh.DSH_BUILDS.items() if version == dsh.VERSION)
        choice = self.settings['agents'][dsh.AGENT]
        with patch.object(dsh, 'image_digest', side_effect=lambda p: pair[p.name == 'app.asar']):
            guard = dsh.guard_signature(self.exe, choice)
            self.assertRegex(guard, '^[a-f0-9]{64}$')
            self.assertEqual(guard, dsh.guard_signature(self.exe, choice))
            with patch.dict(os.environ, DSH_HOME=str(self.directory)):
                self.assertNotEqual(guard, dsh.guard_signature(self.exe, choice))
            with patch.object(dsh, 'POLICY', 'changed'):
                self.assertNotEqual(guard, dsh.guard_signature(self.exe, choice))
        self.assertIsNone(dsh.guard_signature(self.exe, dict(choice, effort='high')))
        with patch.object(dsh, 'image_digest', side_effect=[pair[0], 'other']):
            self.assertIsNone(dsh.guard_signature(self.exe, choice))
        self.probe.assert_not_called()
        self.worker.run.assert_not_called()

    def test_fresh_no_tools_one_managed_call_no_bind_or_preview(self):
        for policy in ('c02_owner_v1', 'c02_repair_v1', 'corrected_text_v1'):
            with self.subTest(policy=policy):
                self.sid = 'unique-' + policy
                self.start(policy, job=policy)
                self.write('INSERT INTO workbench_agent_sessions VALUES (?,?,?,?)',
                           (policy, 'deepseek-harness-headless', 'old-' + policy, 'old'))
                self.assertEqual(self.invoke(), ('completed', 'answer'))
                self.assertTrue(self.exec.c02_isolated)
                self.assertEqual(self.exec.c02_usage, {'inputTokens': 8})
                self.assertTrue(self.exec.finish('completed'))
                probe, cwd, env, kwargs = self.probe_args
                command, options = self.worker.run.call_args.args[0], self.worker.run.call_args.kwargs
                self.assertNotIn('input', kwargs)
                self.assertEqual(probe[:-1], command[:-6])
                self.assertEqual(probe[-1], '--dump-config')
                self.assertEqual(command[-6:], ['--permission-mode', 'read-only', '--approval-policy',
                                               'never', '--json', '-'])
                self.assertNotIn('--session-id', command)
                self.assertEqual(options['input'], 'filtered')
                self.assertEqual(options['env'], env)
                self.assertNotIn('PRIVATE', str(env))
                self.assertFalse(cwd.parent.exists())
                row, startup = self.record(self.exec)
                snapshot = json.loads(row['config_snapshot'])
                self.assertEqual(startup['resume'], 'succeeded')
                self.assertEqual(snapshot['c02_policy'], policy)
                self.assertFalse(snapshot['legacy_selection']['persist_binding'])
                self.assertEqual(snapshot['session_observation']['actual_id'], self.sid)
                self.assertEqual(snapshot['c02_usage'], {'inputTokens': 8})
                self.assertTrue(snapshot['tools_denied'])
                self.assertNotIn('PRIVATE', str(snapshot))
                self.assertEqual([e['lane'] for e in snapshot['r7_progress']['events']], ['process'])
        self.assertEqual((self.probe.call_count, self.worker.run.call_count), (3, 3))
        self.assertEqual(len(self.query("SELECT * FROM workbench_agent_sessions WHERE updated_at='old'")), 3)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_fresh_rejects_an_unbound_session_from_another_completed_job(self):
        self.start(job='first')
        self.assertEqual(self.invoke()[0], 'completed')
        self.assertTrue(self.exec.finish('completed'))
        self.start(job='next')
        self.assertEqual(self.invoke()[0], 'failed')
        self.assertTrue(self.exec.finish('failed'))

    def test_preflight_and_configuration_are_enforced_before_user_input(self):
        self.start('c02_owner_v1')
        self.config = b'unexpected plugin'
        self.assertEqual(self.invoke()[0], 'failed')
        self.worker.run.assert_not_called()
        self.assertTrue(self.exec.finish('failed'))
        self.assertFalse(self.exec.c02_isolated)

    def test_unknown_client_optional_owner_falls_back_but_repair_and_tasks_fail_closed(self):
        self.settings['agents'][dsh.AGENT]['model'] = 'default'
        for policy in ('c02_owner_v1', 'c02_repair_v1', 'corrected_text_v1'):
            self.start(policy, job=policy)
            if policy == 'c02_owner_v1':
                self.assertIsNone(self.invoke())
            else:
                self.assertEqual(self.invoke()[0], 'failed')
            self.assertTrue(self.exec.finish('failed'))
        self.probe.assert_not_called()
        self.worker.run.assert_not_called()

    def test_reject_sensitive_or_unsupported_inputs_before_probe(self):
        self.start()
        for text in ('Bearer private', r'C:\Users\private', '/home/name', 'https://private',
                     'sk-test0123456789', 'password: secret'):
            self.assertEqual(self.invoke(text)[0], 'failed')
        self.assertEqual(self.invoke(resolver=object())[0], 'failed')
        self.assertTrue(self.exec.finish('failed'))
        self.probe.assert_not_called()
        self.worker.run.assert_not_called()

    def test_no_retry_or_promotion_when_identity_or_exit_is_uncertain(self):
        for job, outcome, evidence, expected in [('old', 'completed', 'confirmed', 'failed'),
                                                ('timeout', 'timeout', 'confirmed', 'failed'),
                                                ('stop', 'cancelled', 'confirmed', 'cancelled'),
                                                ('unknown', 'completed', 'unknown', 'failed')]:
            self.start(job=job)
            if job == 'old':
                self.write('INSERT INTO workbench_agent_sessions VALUES (?,?,?,?)',
                           (job, 'deepseek-harness-headless', self.sid, 'old'))
            self.outcome, self.exit = outcome, evidence
            status, text = self.invoke()
            self.assertEqual(status, expected)
            self.assertNotIn('PRIVATE', text)
            self.assertFalse(self.exec.c02_isolated)
            self.assertEqual(self.exec.finish(status), evidence == 'confirmed')
        self.assertEqual(self.worker.run.call_count, 4)

    def test_observed_tool_process_rejects_the_restricted_codex_result(self):
        observer = self.enterContext(patch('workbench.adapters.codex_diagnostics.MxcProcessObservation'))
        observer.return_value.__enter__.return_value.collect.return_value = {'tool_pid': 123}
        self.enterContext(patch.object(parallel_policy.NativeTextPolicy, 'check'))
        self.enterContext(patch.object(parallel_policy.NativeTextPolicy, 'check_files', return_value=None))
        self.start('corrected_text_v1', agent='codex', job='tool')
        cwd = self.directory / 'tool'
        cwd.mkdir()
        self.prepare(self.message_id, 'codex', self.exe, {}, fresh=True)
        native = parallel_policy.NativeTextPolicy('codex', self.exe, (), 'verified', str(cwd), {}, lambda: False)
        with self.assertRaisesRegex(RuntimeError, '工具进程'):
            self.launch(self.message_id, codex_command(native, self.directory),
                        cwd=cwd, env={}, native_text_policy=native)
        self.assertTrue(self.exec.finish('failed'))

    def test_single_native_policy_rechecks_without_a_parallel_launch_gate(self):
        self.enterContext(patch('workbench.adapters.codex_diagnostics.cli_version', return_value='fixture'))
        observer = self.enterContext(patch('workbench.adapters.codex_diagnostics.MxcProcessObservation'))
        observer.return_value.__enter__.return_value.collect.return_value = None
        check = self.enterContext(patch.object(parallel_policy.NativeTextPolicy, 'check'))
        self.enterContext(patch.object(parallel_policy.NativeTextPolicy, 'check_files', return_value=None))
        for agent in ('grok', 'codex'):
            self.start('corrected_text_v1', agent=agent, job=agent)
            cwd = self.directory / agent
            cwd.mkdir()
            self.assertIsNone(self.prepare(self.message_id, agent, self.exe, {}, fresh=True))
            native = parallel_policy.NativeTextPolicy(agent, self.exe, (), 'verified', str(cwd), {}, lambda: False)
            args = (codex_command(native, self.directory) if agent == 'codex' else
                    grok_command(self.exe, self.directory / 'prompt', cwd, None, True))
            kwargs = dict(cwd=cwd, env={}, native_text_policy=native)
            with self.assertRaises(RuntimeError):
                self.launch(self.message_id, args, cwd=cwd, env={})
            with self.assertRaises(RuntimeError):
                self.launch(self.message_id, args + ['--resume', 'old'], **kwargs)
            self.assertIsNone(self.exec.process)
            self.launch(self.message_id, args, **kwargs)
            self.assertTrue(self.exec.finish('completed'))
            self.assertFalse(json.loads(self.record(self.exec)[0]['config_snapshot'])['legacy_selection']['persist_binding'])
        self.assertEqual(check.call_count, 6)  # Config at preparation, launch, after confirmed exit.
        self.assertEqual(self.worker.run.call_count, 2)
