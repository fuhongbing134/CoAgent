"""Isolated Grok boundaries; these tests never start a model or use the real DB."""
from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import web_chat as web
from workbench.adapters.grok_adapter import command, diagnostic, parse_output, requested_recipients
from workbench.execution.execution_tracking import SessionIdentity
from workbench.execution.managed_process import ProcessResult
import tests.unit.test_execution_wiring as wiring
import tests.unit.test_database_schema as migration


def output(sid='session-1', reason='end_turn', text='answer'):
    return '\n'.join(json.dumps(e) for e in [dict(type='text', data=text),
        dict(type='end', sessionId=sid, stopReason=reason)])


class Boundaries(unittest.TestCase):
    def test_permissions_are_explicit(self):
        normal = command('grok', 'prompt', 'cwd', None, False, file_profile='files.md')
        final = command('grok', 'prompt', 'cwd', 'id', True,
                        file_profile='files.md', allow_git=True)
        self.assertNotIn('--always-approve', normal + final)
        self.assertEqual(normal[normal.index('--permission-mode')+1], 'dontAsk')
        self.assertEqual([normal[i + 1] for i, arg in enumerate(normal) if arg == '--allow'],
                         ['Read', 'Grep', 'Bash', 'Write(./**)', 'MCPTool(workbench_files__*)'])
        self.assertNotIn('--agent', final)
        self.assertNotIn('--allow', final)
        self.assertEqual(final[final.index('--permission-mode')+1], 'dontAsk')
        self.assertEqual(final[final.index('--deny')+1], '*')
        self.assertIn('--no-subagents', final)
        self.assertIn('--disable-web-search', final)

    def test_workspace_write_permission_matrix(self):
        for final in (False, True):
            for profile in (None, 'files.md'):
                for allow_git in (False, True):
                    for session in (None, 'existing-session'):
                        with self.subTest(final=final, profile=profile,
                                          allow_git=allow_git, session=session):
                            args = command('grok', 'prompt', 'workspace', session, final,
                                           file_profile=profile, allow_git=allow_git)
                            allows = [args[i+1] for i, x in enumerate(args) if x == '--allow']
                            self.assertEqual(allows.count('Write(./**)'), int(not final))
                            self.assertNotIn('Write', allows)
                            self.assertNotIn('Write(**)', allows)
                            self.assertNotIn('Edit', allows)
                            self.assertEqual(args[args.index('--cwd')+1], 'workspace')
                            self.assertEqual('--resume' in args, session is not None)
                            if final:
                                self.assertEqual(allows, [])
                                self.assertEqual(args[args.index('--deny')+1], '*')
                            else:
                                self.assertIn('Bash', allows)
                                self.assertEqual('Bash(git *)' in allows, allow_git)
                                self.assertEqual('MCPTool(workbench_files__*)' in allows,
                                                 profile is not None)

    def test_completion_and_ambiguous_ids(self):
        self.assertEqual(parse_output(output())[:3], ('answer', 'session-1', []))
        for data in [json.dumps(dict(type='text',data='partial')), output(reason='unknown'),
                     output(sid=''), output()+'\n'+output('other')]:
            with self.subTest(data=data):
                self.assertTrue(parse_output(data)[2])
        self.assertFalse(parse_output(output()+'\n'+output())[2])

    def test_documented_end_aliases_and_abnormal_reasons(self):
        usage = json.dumps(dict(type='usage', stopReason='tool_use'))+'\n'
        for reason in ('end_turn', 'EndTurn'):
            self.assertFalse(parse_output(usage+output(reason=reason))[2])
        for reason in ('max_tokens', 'max_turn_requests', 'refusal', 'cancelled', 'unknown', 'END_TURN', None, []):
            with self.subTest(reason=reason):
                self.assertTrue(parse_output(output(reason=reason))[2])

    def test_diagnostics_are_bounded_and_redacted(self):
        result = parse_output('warning token=secret https://host/key\n'+output())
        self.assertFalse(result[2])
        self.assertNotIn('secret', str(result[3]))
        self.assertNotIn('https://', str(result[3]))

    def test_completion_failures_expose_only_safe_classifications(self):
        cases = [
            ('', 'missing_end'),
            (output(reason=None), 'missing_stop_reason'),
            (output(reason='cancelled'), 'cli_cancelled'),
            (output() + '\n' + output(reason='cancelled'), 'cli_cancelled'),
            (output(reason='cancelled') + '\n' + output(reason=None), 'missing_stop_reason'),
            (output(reason='cancelled') + '\n' + output(reason='unknown'), 'unsupported_stop_reason'),
            (output(reason='credential-not-for-display'), 'unsupported_stop_reason'),
        ]
        for stdout, expected in cases:
            with self.subTest(expected=expected):
                evidence = {}
                errors = parse_output(stdout, completion_evidence=evidence)[2]
                self.assertIn(f'end_evidence={expected}', errors[0])
                self.assertNotIn('credential-not-for-display', str(errors))
                self.assertEqual(evidence['end_evidence'], expected)

    def test_quoted_credentials_and_terminal_controls_are_redacted(self):
        cases = [
            'Authorization: Bearer fixture-credential',
            'Authorization: Basic fixture-credential',
            '{"Authorization": "fixture-credential"}',
            'Authorization: Bearer "fixture credential"',
            'Proxy-Authorization: fixture-credential',
            'authentication failed: Bearer "fixture credential"',
            '{"api_key": "fixture credential", "error": "denied"}',
            "password='fixture credential' command failed",
            'access_token=fixture-credential; refresh_token=fixture-credential',
            'client_secret: "fixture credential"',
            'token=\x1b[31mfixture-credential\x1b[0m',
            'failed https://host/?token=fixture-credential',
        ]
        for raw in cases:
            with self.subTest(raw=raw):
                result = diagnostic(raw)
                self.assertNotIn('fixture', result)
                self.assertNotIn('\x1b', result)
        self.assertEqual(diagnostic('failed\x00' + 'x' * 600)[:6], 'failed')
        self.assertLessEqual(len(diagnostic('x' * 600)), 500)

    def test_client_cannot_redirect_a_target(self):
        all_ids = ['codex','deepseek-harness','grok']
        self.assertEqual(requested_recipients(all_ids, all_ids[:2], False), all_ids[:2])
        for request in [[], ['unknown'], ['grok','grok'], 'grok']:
            with self.assertRaises(ValueError):
                requested_recipients(all_ids, request, False)
        with self.assertRaises(ValueError):
            requested_recipients(['grok'], ['codex'], True)
        with self.assertRaises(ValueError):
            web.agent_worker('unknown')


class GrokWiring(unittest.TestCase):
    def test_discovery_event_reaches_managed_trace_without_raw_fields(self):
        trace = {}
        event = json.dumps(dict(type='tool_call', toolName='search_tool', rawInput='private'))
        self.run_worker(event + '\n' + output(), trace=trace)
        self.assertEqual(trace, {'grok_search': True, 'finals': 1})
        self.assertIs(type(trace['finals']), int)

    def test_managed_text_rejects_invalid_utf8_before_staging(self):
        raw = output(text='DO_NOT_PUBLISH').encode().replace(b'PUBLISH', b'PUBLISH\xff')
        reply = self.run_worker(raw, trace={})
        self.assertEqual(reply.status, 'failed')
        self.assertNotIn('DO_NOT_PUBLISH', reply.text)
        self.assertFalse(reply.session_validation.normal_completion)
        self.assertFalse(self.query('SELECT session_id FROM workbench_agent_sessions'))
        row = self.query('SELECT session_id, state FROM execution_sessions')[0]
        self.assertEqual((row['session_id'], row['state']), (None, 'needs_validation'))

    setUp = wiring.WiringTests.setUp
    clear_registry = wiring.WiringTests.clear_registry
    query = wiring.WiringTests.query
    message = wiring.WiringTests.message

    def run_worker(self, stdout, code=0, outcome='completed', final=False, stop=False,
                   evidence='confirmed', stderr='', parallel=False, trace=None):
        self.message(1, 'grok')
        web.begin_execution(1, source_kind='workbench')
        resolver = web.SESSION_CONFIGURATION_RESOLVER
        if trace is not None:
            # Match a desktop worker. One grant owns both launch and session configuration.
            execution = web.active_run(1)['execution']
            identity = SessionIdentity('grok', 'test', 'config', str(self.root), 0)
            grant = SimpleNamespace(identity=identity, evidence_reference='fixture',
                                    check_launch=lambda *args: None)
            resolver = lambda *args: grant
            execution.member_grant = grant
            execution.member_history_confirmed = False
            execution.member_audience = SimpleNamespace(on_demand=True)
            execution.member_files_mode = 'read'
            execution.member_resume_gate = nullcontext
            execution.member_role = 'collaborator'
            execution.receipt_trace = trace
        (self.root/'AGENTS.md').write_text('fixture', encoding='utf-8')
        (self.root/'specs').mkdir(exist_ok=True)
        (self.root/'specs'/'README.md').write_text('fixture',encoding='utf-8')
        def capture_command(args):
            self.args = args
            self.profile = None
            if '--agent' in args:
                profile = Path(args[args.index('--agent') + 1])
                self.profile = profile.read_text(encoding='utf-8').split('\n---\n', 1)[1]

        def native(owner, args, **kwargs):
            kwargs['on_running'](owner)
            capture_command(args)
            if stop:
                web.stop_active_run(1)
            data = stdout if isinstance(stdout, bytes) else stdout.encode()
            return ProcessResult(outcome, code, data, stderr.encode(), evidence)

        run_managed_process = web.run_managed_process

        def run_process(message_id, args, **kwargs):
            if parallel:
                capture_command(args)
                return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)
            return run_managed_process(message_id, args, **kwargs)
        previous = getattr(web.COLLAB_CONTEXT,'final_delivery',False)
        web.COLLAB_CONTEXT.final_delivery = final
        previous_policy = getattr(web.COLLAB_CONTEXT, 'execution_policy', None)
        web.COLLAB_CONTEXT.execution_policy = 'readonly_parallel_v1' if parallel else None
        try:
            with patch.object(web, 'SESSION_CONFIGURATION_RESOLVER', resolver), \
                 patch.object(web,'resolve_grok_command',return_value=sys.executable), \
                 patch.object(web, 'run_managed_process', run_process), \
                 patch('workbench.adapters.parallel_policy.prepare_text_policy',
                       return_value=SimpleNamespace(environment=os.environ.copy())), \
                 patch('workbench.execution.execution_runtime.ManagedProcess.run',native):
                reply = web.run_grok('chat','hello',1,0)
            if trace is not None:
                self.assertIs(execution.session_configuration, grant)
                self.assertEqual(execution.session_claim.identity, identity)
            web.finish_execution(1,outcome=reply.status)
            return reply
        finally:
            web.COLLAB_CONTEXT.final_delivery = previous
            web.COLLAB_CONTEXT.execution_policy = previous_policy

    def test_worker_success_and_session_saved(self):
        reply = self.run_worker(output(), final=True)
        self.assertEqual(reply.status,'completed')
        self.assertEqual(self.query('SELECT session_id FROM workbench_agent_sessions')[0]['session_id'],'session-1')
        self.assertEqual(self.query('SELECT state FROM execution_domains')[0]['state'],'idle')
        self.assertIn('--deny', self.args)
        self.assertIsNone(self.profile)

    def test_parallel_worker_omits_tool_profile(self):
        reply = self.run_worker(output(), code=7, parallel=True)
        self.assertEqual(reply.status, 'failed')
        self.assertIn('returncode=7', reply.text)
        self.assertIsNone(self.profile)
        self.assertNotIn('--allow', self.args)
        self.assertEqual(self.args[self.args.index('--deny') + 1], '*')
        self.assertIn('--disable-web-search', self.args)

    def test_documented_alias_saves_legacy_binding_without_claiming_verification(self):
        reply = self.run_worker(output(reason='EndTurn'))
        self.assertEqual(reply.status, 'completed')
        self.assertEqual(self.query('SELECT session_id FROM workbench_agent_sessions')[0]['session_id'], 'session-1')
        self.assertEqual(reply.session_validation.status, 'unverified')
        snapshot = json.loads(self.query('SELECT config_snapshot FROM execution_runs')[0]['config_snapshot'])
        self.assertTrue(snapshot['bash_allow_requested'])
        self.assertTrue(snapshot['file_tools_allow_requested'])
        for text in ('Read', 'Grep', 'Bash', 'workbench_files', 'git status',
                     'git rev-parse --short HEAD && Get-FileHash README.md'):
            self.assertIn(text, self.profile)

    def test_nonzero_completion_reports_code_and_redacted_stderr(self):
        reply = self.run_worker(output(), code=7,
                                stderr='PowerShell failed {"token": "fixture secret"}')
        self.assertEqual(reply.status, 'failed')
        self.assertIn('returncode=7', reply.text)
        self.assertIn('end_evidence=supported', reply.text)
        self.assertIn('PowerShell failed', reply.text)
        self.assertNotIn('fixture secret', reply.text)
        self.assertEqual(self.query('SELECT * FROM workbench_agent_sessions'), [])

    def test_abnormal_end_never_saves_binding(self):
        reply = self.run_worker(output(reason='max_tokens'))
        self.assertEqual(reply.status, 'failed')
        self.assertIn('未知结束原因', reply.text)
        self.assertEqual(self.query('SELECT * FROM workbench_agent_sessions'), [])

    def test_cli_cancel_is_not_attributed_to_approval(self):
        reply = self.run_worker(output(reason='cancelled'), stderr='tool approval denied')
        self.assertEqual(reply.status, 'failed')
        self.assertIn('CLI 已取消，原因未确认', reply.text)
        self.assertNotIn('工具调用未获批准', reply.text)

    def test_missing_reason_has_own_message(self):
        reply = self.run_worker(output(reason=None))
        self.assertEqual(reply.status, 'failed')
        self.assertIn('缺少结束原因', reply.text)

    def test_tool_refusal_followed_by_normal_completion(self):
        events = [
            dict(type='tool_result', tool='Bash', status='denied'),
            dict(type='tool_result', tool='Read', status='completed'),
        ]
        stdout = '\n'.join([*(json.dumps(event) for event in events), output()])
        reply = self.run_worker(stdout)
        self.assertEqual(reply.status, 'completed')
        self.assertEqual(reply.text, 'answer')

    def test_auto_refusal_diagnostic_is_visible_and_not_bound(self):
        refusal = json.dumps(dict(type='error', message='Auto mode blocked this action token=secret'))
        reply = self.run_worker(refusal)
        self.assertEqual(reply.status, 'failed')
        self.assertIn('Auto mode blocked', reply.text)
        self.assertNotIn('secret', reply.text)
        self.assertEqual(self.query('SELECT * FROM workbench_agent_sessions'), [])

    def test_failure_never_saves_binding(self):
        reply = self.run_worker(output()+'\n'+json.dumps(dict(type='error',message='failed')))
        self.assertEqual(reply.status,'failed')
        self.assertEqual(self.query('SELECT * FROM workbench_agent_sessions'),[])

    def test_resume_mismatch_preserves_old_binding(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO workbench_agent_sessions VALUES ('chat','grok-headless','old','stamp')")
        self.assertEqual(self.run_worker(output()).status,'failed')
        self.assertEqual(self.query('SELECT session_id FROM workbench_agent_sessions')[0]['session_id'],'old')

    def test_partial_output_is_failed(self):
        reply = self.run_worker('{"type":"text","data":"partial"}')
        self.assertEqual(reply.status, 'failed')
        self.assertIn('end_evidence=missing_end', reply.text)
        self.assertIn('缺少结束事件', reply.text)
        self.assertEqual(self.query('SELECT * FROM workbench_agent_sessions'),[])

    def test_cancelled_reply_cannot_save_or_overwrite(self):
        reply = self.run_worker(output(reason='cancelled'), stop=True)
        self.assertEqual(reply.status, 'cancelled')
        self.assertEqual(reply.text, '已停止。')
        self.assertEqual(self.query('SELECT * FROM workbench_agent_sessions'),[])
        self.assertEqual(self.query('SELECT status FROM workbench_messages')[0]['status'],'cancelled')

    def test_timeout_is_failed_and_releases_domain(self):
        self.assertEqual(self.run_worker('',outcome='timeout').status,'failed')
        self.assertEqual(self.query('SELECT state FROM execution_domains')[0]['state'],'idle')

    def test_unknown_exit_retains_domain(self):
        self.assertEqual(self.run_worker(output(),evidence='unknown').status,'failed')
        self.assertEqual(self.query('SELECT state FROM execution_domains')[0]['state'],'quiescing')
        self.assertEqual(self.query('SELECT * FROM workbench_agent_sessions'),[])

    def test_session_observer_rejects_non_normal_end(self):
        self.message(1,'grok')
        execution=web.begin_execution(1,source_kind='workbench')
        result=execution.observe_session('grok',output(reason='unknown'),normal_completion=True)
        self.assertFalse(result.normal_completion)
        web.finish_execution(1,outcome='failed')

    def test_bridge_register_and_send_with_grok_identity(self):
        import agent_bridge as bridge
        with patch.object(bridge.bridge,'DB_PATH',self.path):
            with patch.object(bridge.bridge,'AGENT_ID','codex'):
                bridge.register_agent('Codex','fixture','fixture','fixture')
            with patch.object(bridge.bridge,'AGENT_ID','grok'):
                self.assertEqual(bridge.register_agent('Grok','fixture','fixture','fixture')['agent_id'],'grok')
                bridge.send_message('codex','isolated hello','chat')
        row=self.query('SELECT sender_id,recipient_id,content FROM messages')[0]
        self.assertEqual(tuple(row.values()),('grok','codex','isolated hello'))

    def test_actual_grok_transport_roles_and_duplicate(self):
        from workbench.collaboration.collaboration_service import CollaborationService
        from tests.unit.test_collaboration_foundation import payload
        from tests.unit.test_direct_answer import envelope
        service = CollaborationService(self.path,web.invoke_collaboration,web.cancel_collaboration,
                                       finalize_message=web.finalize_message)
        item=payload()
        item['status']='continue_work'
        item['plan'].update(owner_id='grok', final_responder_id='grok',tasks=[
            dict(task_id='grok-task',agent_id='grok',instruction='prompt',depends_on=[])])
        service.register_entry('job','chat','codex','work',item,'Plan')
        (self.root/'AGENTS.md').write_text('fixture',encoding='utf-8')
        (self.root/'specs').mkdir()
        (self.root/'specs'/'README.md').write_text('fixture',encoding='utf-8')
        reply_payload=payload()
        reply_payload.pop('plan')
        text=envelope(reply_payload)
        launches=[]
        def native(owner,args,**kwargs):
            kwargs['on_running'](owner)
            launches.append(args)
            return ProcessResult('completed',0,output(text=text).encode(),b'','confirmed')
        with patch.object(web,'collaboration_service',return_value=service), \
             patch.object(web,'resolve_grok_command',return_value=sys.executable), \
             patch.object(web,'resolve_working_directory',return_value=self.root), \
             patch('workbench.execution.execution_runtime.ManagedProcess.run',native):
            for role in ('collaborator','owner','final'):
                reply_payload['status']='continue_work' if role == 'owner' else 'completed'
                text=envelope(reply_payload)
                if role == 'final':
                    service.store.prepare_final('job','Controlled final delivery')
                service.store.reserve_attempt('job',role,'grok',role,'prompt',
                    task_id='grok-task' if role == 'collaborator' else None)
                reply=web.invoke_collaboration('job','grok',role,'prompt',call_id=role)
                self.assertTrue(reply.dispatch_allowed)
                duplicate=web.invoke_collaboration('job','grok',role,'prompt',call_id=role)
                self.assertEqual(duplicate.message_id,reply.message_id)
                receipt=service.store.accept_result('job',role,reply.text,reply_payload,message_id=reply.message_id)
                self.assertEqual(receipt.disposition,'accepted')
        self.assertEqual(len(launches),3)
        self.assertNotIn('--deny',launches[0])
        self.assertIn('--deny',launches[2])

    def test_isolated_collaboration_diagnostic(self):
        from workbench.collaboration.collaboration_service import CollaborationService
        from tests.unit.test_collaboration_foundation import payload
        from tests.unit.test_direct_answer import envelope

        service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration,
                                       finalize_message=web.finalize_message)
        item = payload()
        item['status'] = 'request_collaboration'
        item['plan']['tasks'] = [dict(task_id=str(i),agent_id='grok',instruction=instruction,depends_on=[])
            for i,instruction in enumerate(['default off','different database'] + ['fixture'] * 6)]
        service.register_entry('job', 'chat', 'codex', 'work', item, 'Plan\n@Grok')
        service.store.operate('job', 'chat', 'test-limit', 'set_limit', round_limit=20)
        (self.root / 'AGENTS.md').write_text('fixture', encoding='utf-8')
        (self.root / 'specs').mkdir()
        (self.root / 'specs' / 'README.md').write_text('fixture', encoding='utf-8')
        reply = payload()
        reply.pop('plan')
        valid = output(text=envelope(reply))
        marker = 'fixture-credential-do-not-record'
        text_only = json.dumps({'type': 'text', 'data': marker})
        missing_reason = json.dumps({'type': 'end', 'sessionId': 'session-1'})
        cases = [
            (7, valid, 'supported', 'not_reached'),
            (0, text_only, 'missing_end', 'not_reached'),
            (0, text_only + '\n' + missing_reason, 'missing_stop_reason', 'not_reached'),
            (0, output(reason=marker), 'unsupported_stop_reason', 'not_reached'),
            (0, output(text=marker), 'supported', 'failed'),
            (0, valid, 'supported', 'passed'),
        ]

        def native(owner, args, **kwargs):
            kwargs['on_running'](owner)
            self.assertNotIn('--debug-file', args)
            return ProcessResult('completed', code, stdout.encode(), marker.encode(), 'confirmed')

        def summaries():
            return {
                row['run_id']: (row['source_call_id'], json.loads(row['config_snapshot']).get('grok_diagnostic'))
                for row in self.query("SELECT * FROM execution_runs WHERE source_job_id='job'")
            }

        with patch.object(web, 'collaboration_service', return_value=service), \
             patch.object(web, 'resolve_grok_command', return_value=sys.executable), \
             patch.object(web, 'resolve_working_directory', return_value=self.root), \
             patch('workbench.execution.execution_runtime.ManagedProcess.run', native):
            code, stdout = 0, valid
            with patch.dict(os.environ, {'WORKBENCH_GROK_DIAGNOSTIC_JOB': '',
                                         'WORKBENCH_GROK_DIAGNOSTIC_DB': str(self.path)}):
                service.call('job', 'grok', 'collaborator', 'default off', task_id='0')
            with patch.dict(os.environ, {'WORKBENCH_GROK_DIAGNOSTIC_JOB': 'job',
                                         'WORKBENCH_GROK_DIAGNOSTIC_DB': str(self.root / 'other.db')}):
                service.call('job', 'grok', 'collaborator', 'different database', task_id='1')
            previous = summaries()
            self.assertEqual(len(previous), 2)
            self.assertTrue(all(summary is None for _, summary in previous.values()))
            with patch.dict(os.environ, {'WORKBENCH_GROK_DIAGNOSTIC_JOB': 'job',
                                         'WORKBENCH_GROK_DIAGNOSTIC_DB': str(self.path)}):
                for index, (code, stdout, end, protocol) in enumerate(cases,2):
                    with self.subTest(code=code, end=end, protocol=protocol):
                        accepted = service.call('job', 'grok', 'collaborator', 'fixture', task_id=str(index))
                        self.assertEqual(accepted is not None, protocol == 'passed')
                        current = summaries()
                        self.assertEqual({key: current[key] for key in previous}, previous)
                        new_run, = current.keys() - previous.keys()
                        call_id, summary = current[new_run]
                        call, = self.query('SELECT state FROM collab_calls WHERE job_id=? AND call_id=?',
                                           ('job', call_id))
                        self.assertEqual(call['state'], 'completed' if protocol == 'passed' else 'failed')
                        self.assertEqual(summary, {
                            'workbench_diagnostic_revision': 1, 'kind': 'collaboration',
                            'exit_code': code, 'end_evidence': end, 'protocol_validation': protocol,
                        })
                        self.assertNotIn(marker, json.dumps(summary))
                        previous = current


class GrokMigration(unittest.TestCase):
    setUp = migration.MigrationTests.setUp
    legacy = migration.MigrationTests.legacy

    def test_legacy_aliases_keep_candidates_in_one_domain(self):
        from workbench.storage.database_schema import ensure_schema
        with closing(self.legacy()) as db, db:
            db.executemany('INSERT INTO workbench_agent_sessions VALUES (?,?,?,?)',
                          [('g','grok-headless','s1','old'),('g','grok','s2','new')])
        ensure_schema(self.path, allow_legacy=True)
        with closing(sqlite3.connect(self.path)) as db:
            rows=db.execute("SELECT agent_id,state,legacy_candidates_json FROM execution_sessions WHERE conversation_id='g'").fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][:2],('grok','needs_validation'))
        self.assertEqual({x['original_agent_key'] for x in json.loads(rows[0][2])},{'grok','grok-headless'})
