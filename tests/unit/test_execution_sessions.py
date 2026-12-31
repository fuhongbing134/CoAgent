"""Task-5 isolated tests; synthetic identities/results are not backend acceptance."""
from contextlib import closing
from dataclasses import replace
import json
from itertools import count
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from workbench.adapters.model_selection import check_session
from workbench.adapters.web_backends import _review_end
from workbench.storage.database_schema import ensure_schema
from workbench.execution.execution_tracking import (ExecutionTracker, SessionIdentity, SessionReviewRequired,
                                SessionValidation, StaleRun, DomainBusy, invalidate_sessions)
from workbench.execution.execution_runtime import Execution
from workbench.execution.managed_process import ProcessResult
from workbench.agents.session_configuration import ResolvedSessionConfiguration
import web_chat as web


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'test.db'
        ensure_schema(self.path)
        self.tracker = ExecutionTracker(self.path)
        self.message_ids = count(123)
        self.identity = SessionIdentity('codex', 'synthetic:root', 'config', str(self.root), 0)

    def sql(self, statement, args=()):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute(statement, args)]

    def session(self):
        return self.sql('SELECT * FROM execution_sessions')[0]

    def begin(self, room='room', instance='instance'):
        return self.tracker.begin_run(agent_id='codex', conversation_id=room, instance_id=instance,
            source_kind='workbench', source_job_id=None, source_call_id=None,
            source_message_id=next(self.message_ids), config_snapshot={})

    def finish(self, token, claim, sid='id', outcome='completed', evidence='confirmed', **kw):
        return self.tracker.finish_run(token, outcome=outcome, exit_evidence=evidence,
            session_claim=claim, session_validation=SessionValidation('verified', sid, **({'normal_completion': True} | kw)))

    def ready(self):
        token = self.begin()
        claim = self.tracker.claim_session(token, self.identity)
        self.tracker.mark_running(token)
        self.finish(token, claim)
        return token, claim

    def test_new_resume_single_authority_and_restart(self):
        self.ready()
        self.assertEqual((self.session()['state'], self.session()['generation']), ('ready', 1))
        token = self.begin(instance='new-instance')
        claim = self.tracker.claim_session(token, self.identity)
        self.assertEqual((claim.expected_id, claim.generation), ('id', 2))
        self.assertEqual(self.session()['state'], 'needs_validation')
        self.tracker.mark_running(token)
        self.finish(token, claim)
        self.assertEqual(self.sql('SELECT * FROM workbench_sessions'), [])
        self.assertIsNone(self.sql('SELECT source_call_id FROM execution_runs')[0]['source_call_id'])

    def test_shared_history_consent_never_adopts_another_login_session(self):
        self.ready()
        token = self.begin()
        other = replace(self.identity, backend_scope='new-generation')
        self.sql('CREATE TABLE shared_history_confirmations(room TEXT,agent TEXT,generation TEXT)')
        self.sql("INSERT INTO shared_history_confirmations VALUES ('room','codex','another')")
        with self.assertRaises(SessionReviewRequired):
            self.tracker.claim_session(token, other, new_member_session=True)
        self.sql("INSERT INTO shared_history_confirmations VALUES ('room','codex','new-generation')")
        claim = self.tracker.claim_session(token, other, new_member_session=True)
        self.assertIsNone(claim.expected_id)
        self.assertEqual(json.loads(self.session()['legacy_candidates_json'])[0]['session_id'], 'id')
        self.tracker.mark_running(token)
        self.finish(token, claim, sid='different')
        following = self.tracker.claim_session(self.begin(), other, new_member_session=True)
        self.assertEqual(following.expected_id, 'different')

    def test_cancel_timeout_unknown_and_abnormal_do_not_write_ready(self):
        for scenario in ('cancel','timeout','unknown','abnormal'):
            with self.subTest(scenario=scenario):
                token = self.begin(scenario)
                claim = self.tracker.claim_session(token, self.identity)
                self.tracker.mark_running(token)
                if scenario == 'cancel':
                    self.tracker.request_cancel(token)
                self.finish(token, claim, sid=scenario, outcome='failed',
                            evidence='unknown' if scenario == 'unknown' else 'confirmed',
                            normal_completion=scenario == 'cancel')
                row = self.sql('SELECT * FROM execution_sessions WHERE conversation_id=?',(scenario,))[0]
                self.assertEqual(row['state'], 'needs_validation')
                self.assertIn(scenario, row['legacy_candidates_json'])
        self.assertEqual(self.sql("SELECT state FROM execution_domains WHERE conversation_id='unknown'")[0]['state'], 'quiescing')

    def test_managed_session_follows_effective_rights_and_isolates_collaboration(self):
        from types import SimpleNamespace as NS
        from workbench.collaboration.member_scope import Scope
        from workbench.desktop.project_access import Grant, task_access

        self.sql('CREATE TABLE shared_history_access(room TEXT,agent TEXT,generation TEXT)')
        self.sql("INSERT INTO shared_history_access VALUES ('room','codex','account')")
        access = NS(store=NS(binding='project'))
        single = Scope('v', ('codex',), ('account',), 'write', 'project', 1)
        group = Scope('v', ('codex', 'grok'), ('account', 'other'), 'write', 'project', 1)

        def turn(audience, role, reply, expected=None, read=()):
            token = self.begin()
            actual, _, _ = task_access(audience, 'codex', role, NS(member_read_targets=read))
            grant = Grant(access, 'codex', 'v', dict(generation='account'), self.root)
            grant.bind_session(NS(member_audience=audience, token=token,
                                  member_role=role, member_files_mode=actual))
            claim = self.tracker.claim_session(token, grant.identity, room_permissions=True)
            self.assertEqual(claim.expected_id, expected, (role, reply))
            self.tracker.mark_running(token)
            self.finish(token, claim, sid=reply)

        turn(single, 'ordinary', 'one')
        turn(single, 'ordinary', 'one', 'one')
        turn(group, 'ordinary', 'broadcast')
        turn(group, 'ordinary', 'broadcast', 'broadcast')
        turn(group, 'entry', 'entry')
        turn(group, 'collaborator', 'a', read=('a.txt',))
        turn(group, 'collaborator', 'b', read=('b.txt',))
        turn(group, 'collaborator', 'again', read=('b.txt',))
        turn(group, 'owner', 'owner')
        turn(group, 'final', 'summary')
        turn(single, 'ordinary', 'after')
        turn(single, 'ordinary', 'after', 'after')

    def test_permission_change_starts_fresh_for_same_authorized_room_identity(self):
        token = self.begin()
        initial = self.tracker.claim_session(token, self.identity, room_permissions=True)
        self.assertIsNone(initial.expected_id)
        self.tracker.mark_running(token)
        self.finish(token, initial)
        token = self.begin()
        tightened = replace(self.identity, config_fingerprint='no-files')
        self.sql('CREATE TABLE shared_history_access(room TEXT,agent TEXT,generation TEXT)')
        self.sql("INSERT INTO shared_history_access VALUES ('elsewhere','codex','synthetic:root')")
        with self.assertRaises(SessionReviewRequired):
            self.tracker.claim_session(token, tightened, room_permissions=True)
        self.sql("INSERT INTO shared_history_access VALUES ('room','codex','synthetic:root')")
        fresh = self.tracker.claim_session(token, tightened, room_permissions=True)
        self.assertIsNone(fresh.expected_id)
        self.assertEqual(json.loads(self.session()['legacy_candidates_json'])[0]['session_id'], 'id')

    def test_claim_crash_and_directory_change_preserve_binding(self):
        self.ready()
        token = self.begin()
        self.tracker.claim_session(token, self.identity)
        self.assertEqual(self.session()['state'], 'needs_validation')
        with self.assertRaises(DomainBusy):
            with self.tracker._transaction() as db:
                invalidate_sessions(db, 'room')
        with self.assertRaises(DomainBusy):
            self.begin(instance='restart')

    def test_unique_scope_conflict_rolls_back_run_session_and_release(self):
        self.ready()
        token = self.begin('other')
        claim = self.tracker.claim_session(token, self.identity)
        self.tracker.mark_running(token)
        with self.assertRaises(sqlite3.IntegrityError):
            self.finish(token, claim)
        self.assertEqual(self.sql("SELECT state FROM execution_runs WHERE run_id=?",(token.run_id,))[0]['state'], 'running')
        self.assertEqual(self.sql("SELECT state FROM execution_domains WHERE conversation_id='other'")[0]['state'], 'running')
        self.assertEqual(self.sql("SELECT state FROM execution_sessions WHERE conversation_id='other'")[0]['state'], 'needs_validation')
        third = self.begin('separate')
        other = self.tracker.claim_session(third, replace(self.identity, backend_scope='another:root'))
        self.tracker.mark_running(third)
        self.finish(third, other)

    def test_old_generation_fence_and_instance_rejected(self):
        for component in ('generation','fence','instance'):
            with self.subTest(component=component):
                token = self.begin(component)
                claim = self.tracker.claim_session(token, self.identity)
                self.tracker.mark_running(token)
                bad_token = replace(token, **({'fence': token.fence + 1} if component=='fence'
                                              else {'instance_id':'old'} if component=='instance' else {}))
                bad_claim = replace(claim, generation=claim.generation-1) if component=='generation' else claim
                with self.assertRaises(StaleRun):
                    self.finish(bad_token, bad_claim, sid=component)

    def test_conflicting_handoff_cannot_publish_a_ready_session(self):
        token = self.begin()
        claim = self.tracker.claim_session(token, self.identity)
        self.tracker.mark_running(token)
        self.finish(token, claim)
        ex = Execution(self.path, instance_id='instance', agent_id='codex', conversation_id='room',
                       working_directory=self.root, source_kind='workbench', message_id=next(self.message_ids))
        self.assertEqual(ex.claim_session(self.identity), 'id')
        ex.member_grant = object()
        ex.receipt_trace = {}
        self.tracker.mark_running(ex.token)
        raw = '\n'.join(json.dumps(v) for v in [
            dict(type='thread.started', thread_id='id'), dict(type='turn.started'),
            dict(type='turn.completed'), dict(type='turn.completed')])
        ex.result = ProcessResult('completed', 0, raw.encode(), b'', 'confirmed')
        observed = ex.observe_session('codex', raw, normal_completion=True)
        self.assertTrue(observed.normal_completion)
        try:
            with self.assertRaises(RuntimeError):
                _review_end(ex, raw, 'turn.completed', answer='part')
        finally:
            ex.finish('failed')
        self.assertFalse(ex.session_validation.normal_completion)
        self.assertEqual(ex.session_validation.observed_ids, ('id',))
        self.assertEqual((self.session()['state'], self.session()['session_id']), ('needs_validation', 'id'))
        self.assertIsNone(self.session()['owner_run_id'])

    def handoff(self, adapter, lines, *, ordinary=False):
        room = f'room-{next(self.message_ids)}'
        agent = 'deepseek-harness' if adapter == 'dsh' else adapter
        ex = Execution(self.path, instance_id='instance', agent_id=agent, conversation_id=room,
                       working_directory=self.root, source_kind='workbench', message_id=next(self.message_ids))
        ex.member_grant = object()
        ex.member_role = 'ordinary' if ordinary else 'collaborator'
        if not ordinary:
            ex.receipt_trace = dict(finals=None)
        self.assertIsNone(ex.claim_session(replace(self.identity, adapter_id=adapter,
                                                   backend_scope=f'synthetic:{room}')))
        self.tracker.mark_running(ex.token)
        data = b'\n'.join(row if isinstance(row, bytes) else json.dumps(row).encode() for row in lines)
        ex.result = ProcessResult('completed', 0, data, b'', 'confirmed')
        wire = data.decode('utf-8', 'replace')
        observation = ex.observe_session(adapter, wire, normal_completion=True)
        return room, ex, wire, observation

    def finish_handoff(self, room, ex, *, ready=False):
        self.assertTrue(ex.finish('failed'))
        bound, = self.sql('SELECT * FROM execution_sessions WHERE conversation_id=?', (room,))
        self.assertEqual(bound['state'], 'ready' if ready else 'needs_validation')
        self.assertIsNone(bound['owner_run_id'])
        run, = self.sql('SELECT state FROM execution_runs WHERE conversation_id=?', (room,))
        self.assertEqual(run['state'], 'failed')
        domain, = self.sql('SELECT state FROM execution_domains WHERE conversation_id=?', (room,))
        self.assertEqual(domain['state'], 'idle')
        return bound['session_id']

    def test_early_identity_rejection_never_publishes_a_new_binding(self):
        for adapter, kind, key in (('codex', 'thread.started', 'thread_id'), ('dsh', 'session', 'sessionId')):
            for fault in ('invalid', 'encoding', 'missing', 'interrupted'):
                with self.subTest(adapter=adapter, fault=fault):
                    anchor = {'type': kind, key: 'valid'}
                    lines = [anchor]
                    if fault == 'invalid':
                        anchor[key] = 'sid/illegal'
                    elif fault == 'encoding':
                        lines = [json.dumps(anchor).encode().replace(b'valid', b'sid\xff')]
                    elif fault == 'missing':
                        lines.append({'type': kind})
                    else:
                        lines.append(b'{"type":' + b'[' * 5000 + b']' * 5000 + b'}')
                    room, ex, wire, observation = self.handoff(adapter, lines)
                    self.assertTrue(observation.normal_completion)
                    if fault != 'interrupted':
                        with self.assertRaises(RuntimeError):
                            check_session(wire, None, kind, key)
                    self.assertIsNone(self.finish_handoff(room, ex))
                    self.assertFalse(ex.session_validation.normal_completion)
                    self.assertEqual(ex.session_validation.observed_ids, observation.observed_ids)

    def test_invalid_member_anchors_do_not_block_cleanup(self):
        for adapter, kind, key in (('codex', 'thread.started', 'thread_id'), ('dsh', 'session', 'sessionId'),
                                   ('grok', 'end', 'sessionId')):
            for sid in (['\ud800'] if adapter == 'dsh' else ['\ud800', '_legacy', '首位']):
                with self.subTest(adapter=adapter, sid=repr(sid)):
                    line = {'type': kind, key: sid, 'stopReason': 'end_turn'}
                    room, ex, _, observed = self.handoff(adapter, [line])
                    self.assertIsNone(self.finish_handoff(room, ex))
                    self.assertEqual(observed.status, 'invalid')
                    self.assertEqual(observed.observed_ids, () if sid == '\ud800' else (sid,))

    def test_valid_repeated_announcement_and_business_refusal_can_keep_a_session(self):
        for i, (adapter, kind, key, last) in enumerate((
            ('codex', 'thread.started', 'thread_id', 'turn.completed'), ('dsh', 'session', 'sessionId', 'final')
        )):
            with self.subTest(adapter=adapter):
                sid = f'new-{i}'
                line = {'type': kind, key: sid}
                room, ex, wire, observed = self.handoff(adapter, [line, line, dict(type=last, text='bad protocol')])
                self.assertTrue(observed.normal_completion)
                self.assertFalse(ex.session_validation.normal_completion)
                check_session(wire, None, kind, key)
                _review_end(ex, wire, last, answer='bad protocol')
                self.assertEqual(self.finish_handoff(room, ex, ready=True), sid)

    def following(self, room, execution, expected):
        token = self.tracker.begin_run(
            agent_id=execution.agent_id, conversation_id=room, instance_id='instance',
            source_kind='workbench', source_job_id=None, source_call_id=None,
            source_message_id=next(self.message_ids), config_snapshot={})
        claim = None
        try:
            identity = execution.session_claim.identity
            if expected is None:
                with self.assertRaises(SessionReviewRequired):
                    self.tracker.claim_session(token, identity, room_permissions=True)
            else:
                claim = self.tracker.claim_session(token, identity, room_permissions=True)
                self.assertEqual(claim.expected_id, expected)
        finally:
            self.tracker.finish_run(token, outcome='failed', exit_evidence='not_started', session_claim=claim)

    def test_ordinary_failed_identity_is_not_resumed_by_the_next_turn(self):
        for adapter, kind, key in (('codex', 'thread.started', 'thread_id'), ('dsh', 'session', 'sessionId')):
            for bad in ('sid/illegal', 'x' * 257, '-bad', 'malformed_bytes', 'missing'):
                with self.subTest(adapter=adapter, bad=bad):
                    item = {'type': kind, key: bad}
                    lines = [item]
                    if bad == 'malformed_bytes':
                        lines = [json.dumps(item).encode().replace(b'malformed_bytes', b'sid\xff')]
                    if bad == 'missing':
                        lines = [item, {'type': kind}]
                    room, ex, wire, observation = self.handoff(adapter, lines, ordinary=True)
                    self.assertTrue(observation.normal_completion)
                    with self.assertRaises(RuntimeError):
                        check_session(wire, None, kind, key)
                    self.assertIsNone(self.finish_handoff(room, ex))
                    self.following(room, ex, None)

    def test_ordinary_valid_id_resumes_without_a_collaboration_terminal(self):
        for adapter, kind, key, sid in (
                ('codex', 'thread.started', 'thread_id', 'old.ok-2'),
                ('dsh', 'session', 'sessionId', '_leading'),
                ('grok', 'end', 'sessionId', 'g' * 257)):
            with self.subTest(adapter=adapter):
                item = {'type': kind, key: sid}
                lines = ([dict(type='text', text='ok'), dict(item, stopReason='end_turn')]
                         if adapter == 'grok' else [item, item])
                room, ex, wire, observation = self.handoff(adapter, lines, ordinary=True)
                self.assertTrue(observation.normal_completion)
                self.assertFalse(ex.session_validation.normal_completion)
                if adapter != 'grok':
                    check_session(wire, None, kind, key)
                _review_end(ex, wire, {'codex': 'turn.completed', 'dsh': 'final', 'grok': 'end'}[adapter])
                self.assertTrue(ex.finish('completed'))
                self.following(room, ex, sid)

    def test_protocol_failure_can_keep_verified_session(self):
        token = self.begin()
        claim = self.tracker.claim_session(token, self.identity)
        self.tracker.mark_running(token)
        self.finish(token, claim, outcome='failed')
        self.assertEqual(self.session()['state'], 'ready')
        self.assertEqual(self.sql('SELECT state FROM execution_runs')[0]['state'], 'failed')

    def test_missing_or_mismatch_does_not_replace_binding(self):
        self.ready()
        token = self.begin()
        claim = self.tracker.claim_session(token, self.identity)
        self.tracker.mark_running(token)
        self.finish(token, claim, sid='wrong')
        self.assertEqual(self.session()['session_id'], 'id')
        self.assertEqual(self.session()['state'], 'needs_validation')

    def test_v2_later_legacy_records_merge_without_selecting_newest(self):
        self.sql("INSERT INTO execution_sessions(agent_id,conversation_id,legacy_candidates_json) VALUES ('codex','room',?)",
                 (json.dumps([dict(session_id='old',source_table='migration')]),))
        self.sql("INSERT INTO workbench_sessions VALUES ('room','new','9999')")
        token = self.begin()
        with self.assertRaises(SessionReviewRequired):
            self.tracker.claim_session(token, self.identity)
        row = self.session()
        self.assertEqual({c['session_id'] for c in json.loads(row['legacy_candidates_json'])}, {'old','new'})
        self.assertIsNone(row['session_id'])
        self.assertEqual(row['generation'], 0)

    def test_candidate_adoption_requires_selection_identity_and_tool_capability(self):
        candidate = dict(session_id='old', conversation_id='room', source_table='review',
                         backend_scope='wrong-scope')
        self.sql("INSERT INTO execution_sessions(agent_id,conversation_id,legacy_candidates_json) VALUES ('codex','room',?)",
                 (json.dumps([candidate]),))
        token = self.begin()
        adoption = dict(candidate=candidate, identity=self.identity, confirmed=True)
        for options in ({}, dict(adoption=adoption), dict(adoption=adoption, tools_disabled=True)):
            with self.assertRaises(SessionReviewRequired):
                self.tracker.claim_session(token, self.identity, **options)
        candidate['backend_scope'] = self.identity.backend_scope
        self.sql('UPDATE execution_sessions SET legacy_candidates_json=?',(json.dumps([candidate]),))
        claim = self.tracker.claim_session(token, self.identity, adoption=adoption, tools_disabled=True)
        self.assertTrue(claim.validation_only)
        self.assertEqual(claim.expected_id, 'old')

    def test_atomic_release_fault_rolls_back_session_ready(self):
        token = self.begin()
        claim = self.tracker.claim_session(token, self.identity)
        self.tracker.mark_running(token)
        self.sql("CREATE TRIGGER fail_release BEFORE UPDATE OF state ON execution_domains WHEN NEW.state='idle' BEGIN SELECT RAISE(ABORT,'fault'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.finish(token, claim)
        self.assertEqual(self.session()['state'], 'needs_validation')
        self.assertEqual(self.sql('SELECT state FROM execution_runs')[0]['state'], 'running')

    def test_config_change_invalidates_without_guessing_new(self):
        self.ready()
        token = self.begin()
        with self.assertRaises(SessionReviewRequired):
            self.tracker.claim_session(token, replace(self.identity, config_fingerprint='changed'))
        self.assertEqual((self.session()['state'], self.session()['session_id']), ('needs_validation','id'))

    def test_result_parser_all_adapters_and_ambiguous_ids(self):
        execution = Execution(self.path, instance_id='i', agent_id='codex', conversation_id='room',
                              working_directory=self.root, source_kind='workbench', message_id=1)
        execution.claim_session(self.identity)
        for adapter, key, typ in [('codex','thread_id','thread.started'), ('dsh','sessionId','session')]:
            def output(ids):
                return '\n'.join(json.dumps(dict(type=typ, **{key: value})) for value in ids)
            for ids, expected in [([], 'unverified'), (['a','a'],'verified'), (['a','b'],'invalid')]:
                result = execution.observe_session(adapter, output(ids), normal_completion=True)
                self.assertEqual(result.status, expected)

    def test_configuration_scope_and_secret_whitelist(self):
        kwargs = dict(adapter_id='dsh', storage_root=self.root, workspace=self.root,
                      executable=sys.executable, effective_config={'model':'m'}, evidence_reference='isolated-test')
        a = ResolvedSessionConfiguration.verified(**kwargs, profile='one')
        b = ResolvedSessionConfiguration.verified(**kwargs, profile='two')
        self.assertEqual(a.identity.backend_scope, b.identity.backend_scope)
        self.assertNotEqual(a.identity.config_fingerprint, b.identity.config_fingerprint)
        c = ResolvedSessionConfiguration.verified(**kwargs, profile='one', profile_isolates_storage=True)
        self.assertNotEqual(a.identity.backend_scope, c.identity.backend_scope)
        with self.assertRaises(ValueError):
            ResolvedSessionConfiguration.verified(**(kwargs | {'effective_config':{'api_key':'secret'}}))

    def test_candidate_validation_cannot_launch_business_command(self):
        candidate = dict(session_id='old', source_table='review', conversation_id='room')
        self.sql("INSERT INTO execution_sessions(agent_id,conversation_id,legacy_candidates_json) VALUES ('codex','room',?)",
                 (json.dumps([candidate]),))
        execution = Execution(self.path, instance_id='i', agent_id='codex', conversation_id='room',
                              working_directory=self.root, source_kind='workbench', message_id=1)
        execution.claim_session(self.identity, adoption=dict(candidate=candidate, identity=self.identity, confirmed=True),
                                tools_disabled=True)
        with patch('workbench.execution.execution_runtime.ManagedProcess') as process:
            with self.assertRaisesRegex(RuntimeError, 'Restricted'):
                execution.launch([sys.executable, '-c', 'raise Exception()'], snapshot={})
        process.assert_not_called()
        self.assertTrue(execution.finish('failed'))
        self.assertEqual(self.session()['state'], 'needs_validation')
        self.assertEqual(self.session()['session_id'], 'old')

    def test_cancelled_outcome_without_intent_does_not_mark_ready(self):
        token = self.begin()
        claim = self.tracker.claim_session(token, self.identity)
        self.tracker.mark_running(token)
        self.finish(token, claim, outcome='cancelled')
        self.assertEqual(self.session()['state'], 'needs_validation')

    def test_patch_mutation_detected_without_persisting_credentials(self):
        patch_file = self.root / 'patch.yml'
        patch_file.write_text('secret: first', encoding='utf-8')
        config = ResolvedSessionConfiguration.verified(adapter_id='dsh', storage_root=self.root,
            workspace=self.root, executable=sys.executable, effective_config={}, evidence_reference='test',
            profile='headless', patch_path=patch_file)
        command = [sys.executable, '--profile', 'headless', '--patch', str(patch_file)]
        config.check_launch(command, self.root, {})
        patch_file.write_text('secret: changed', encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'content changed'):
            config.check_launch(command, self.root, {})
        self.assertNotIn('secret', repr(config))


class SessionWiringTests(unittest.TestCase):
    # Reuse only fixture helpers, not the 4B test methods.
    from tests.unit.test_execution_wiring import WiringTests as _Fixture
    setUp = _Fixture.setUp
    clear_registry = _Fixture.clear_registry
    query = _Fixture.query
    message = _Fixture.message

    def configuration(self, agent, directory, executable, environment):
        return ResolvedSessionConfiguration.verified(
            adapter_id='codex' if agent == 'codex' else 'dsh', storage_root=self.root,
            workspace=directory, executable=executable, effective_config={'model':'fixture'},
            evidence_reference='ISOLATED FIXTURE ONLY',
            profile=web.DSH_PROFILE if agent != 'codex' else None,
            patch_path=web.DSH_AUTH_PATCH if agent != 'codex' else None)

    def test_enabled_workers_new_resume_never_call_old_accessors(self):
        commands = []
        def native_run(owner, command, **kwargs):
            kwargs['on_running'](owner)
            commands.append(command)
            if '--output-last-message' in command:
                Path(command[command.index('--output-last-message')+1]).write_text('answer', encoding='utf-8')
                output = b'{"type":"thread.started","thread_id":"fixture-codex"}\n'
            else:
                output = b'{"type":"session","sessionId":"fixture-dsh"}\n{"type":"final","text":"answer"}\n'
            return ProcessResult('completed', 0, output, b'', 'confirmed')
        patch_file = self.root / 'patch.yml'
        patch_file.write_text('fixture: true', encoding='utf-8')
        with patch.object(web, 'SESSION_CONFIGURATION_RESOLVER', self.configuration), \
             patch.object(web, 'resolve_codex_command', return_value=sys.executable), \
             patch.object(web, 'resolve_dsh_command', return_value=sys.executable), \
             patch.object(web, 'DSH_AUTH_PATCH', patch_file), \
             patch.object(web, 'get_codex_thread_id', side_effect=AssertionError('legacy read')), \
             patch.object(web, 'get_agent_session_id', side_effect=AssertionError('legacy read')), \
             patch.object(web, 'save_codex_thread_id', side_effect=AssertionError('legacy write')), \
             patch.object(web, 'save_agent_session_id', side_effect=AssertionError('legacy write')), \
             patch('workbench.execution.execution_runtime.ManagedProcess.run', native_run):
            for number, agent in enumerate(('codex','codex','deepseek-harness','deepseek-harness'), 1):
                self.message(number, agent)
                web.run_agent_task(agent, 'chat', 'hello', number, 0)
        self.assertEqual([r['state'] for r in self.query('SELECT * FROM execution_sessions')], ['ready','ready'])
        self.assertEqual([r['generation'] for r in self.query('SELECT * FROM execution_sessions')], [2,2])
        self.assertEqual(len(self.query('SELECT * FROM execution_runs')), 4)
        self.assertIn('resume', commands[1])
        self.assertIn('--session-id', commands[3])
        self.assertEqual(self.query('SELECT * FROM workbench_sessions'), [])
        self.assertEqual(self.query('SELECT * FROM workbench_agent_sessions'), [])

    def test_enabled_directory_update_never_deletes_legacy(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO workbench_sessions VALUES ('chat','retained','')")
            db.execute("CREATE TRIGGER deny_legacy_delete BEFORE DELETE ON workbench_sessions BEGIN SELECT RAISE(ABORT,'legacy delete'); END")
            db.execute("INSERT INTO execution_sessions(agent_id,conversation_id,session_id) VALUES ('codex','chat','retained')")
        with patch.object(web, 'SESSION_CONFIGURATION_RESOLVER', self.configuration):
            web.save_working_directory('chat', str(self.root))
        self.assertEqual(self.query('SELECT * FROM workbench_sessions')[0]['codex_thread_id'], 'retained')
        self.assertEqual(self.query('SELECT * FROM execution_sessions')[0]['generation'], 1)

    def test_unverified_resolver_fails_closed_no_cli_no_fallback(self):
        self.message()
        with patch.object(web, 'SESSION_CONFIGURATION_RESOLVER', return_value=None), \
             patch.object(web, 'resolve_codex_command', return_value=sys.executable), \
             patch('workbench.execution.execution_runtime.ManagedProcess.run') as launch:
            web.run_agent_task('codex', 'chat', 'hello', 1, 0)
        launch.assert_not_called()
        self.assertEqual(self.query('SELECT status FROM workbench_messages')[0]['status'], 'failed')

    def test_enabled_roles_and_replan_share_session_path(self):
        from workbench.collaboration.collaboration_service import CollaborationService
        from tests.unit.test_collaboration_foundation import payload
        from tests.unit.test_direct_answer import envelope, answer
        service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
        item = payload()
        item['status'] = 'continue_work'
        item['plan']['final_responder_id'] = 'codex'
        service.register_entry('job','chat','codex','work',item,'Plan')
        def native_run(owner, command, **kwargs):
            kwargs['on_running'](owner)
            Path(command[command.index('--output-last-message')+1]).write_text(envelope(answer()), encoding='utf-8')
            return ProcessResult('completed',0,b'{"type":"thread.started","thread_id":"role-session"}\n',b'','confirmed')
        with patch.object(web, 'SESSION_CONFIGURATION_RESOLVER', self.configuration), \
             patch.object(web, 'resolve_codex_command', return_value=sys.executable), \
             patch.object(web, 'collaboration_service', return_value=service), \
             patch('workbench.execution.execution_runtime.ManagedProcess.run', native_run):
            for number, (role, replan) in enumerate((('collaborator',False),('owner',False),
                                                   ('final',False),('owner',True))):
                from tests.unit.test_direct_answer import question
                job = 'role-' + str(number)
                entry = question() if replan else item
                service.register_entry(job,'chat','codex','work',entry,envelope(entry))
                if replan:
                    service.store.operate(job,'chat','answer','answer','Scope')
                if role == 'final':
                    service.store.prepare_final(job,'Deliver controlled material')
                service.store.reserve_attempt(job,str(number),'codex',role,
                    'Research' if role == 'collaborator' else 'work',
                    task_id='research' if role == 'collaborator' else None,
                    continuation_kind='clarify' if replan else 'owner')
                reply = web.invoke_collaboration(job,'codex',role,'work',call_id=str(number),entry_mode=replan)
                self.assertTrue(reply.dispatch_allowed)
        self.assertEqual(self.query('SELECT generation FROM execution_sessions')[0]['generation'], 4)
        self.assertEqual([r['source_call_id'] for r in self.query('SELECT * FROM execution_runs')], ['0','1','2','3'])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows Job integration')
    def test_native_process_session_parsing_and_atomic_finish(self):
        execution = Execution(self.path, instance_id='fixture', agent_id='codex', conversation_id='native',
                              working_directory=self.root, source_kind='workbench', message_id=99)
        identity = SessionIdentity('codex','fixture:native','config',str(self.root),0)
        execution.claim_session(identity)
        result = execution.launch([sys.executable,'-c',
            'print(\'{"type":"thread.started","thread_id":"native-id"}\')'], snapshot={}, timeout=10)
        self.assertEqual(result.exit_evidence, 'confirmed')
        execution.observe_session('codex', result.stdout.decode(), normal_completion=result.returncode==0)
        self.assertTrue(execution.finish('completed'))
        row = self.query("SELECT * FROM execution_sessions WHERE conversation_id='native'")[0]
        self.assertEqual((row['state'],row['session_id']), ('ready','native-id'))


class CodexTerminalTests(unittest.TestCase):
    def stream(self, events):
        import json
        return '\n'.join(json.dumps(item) if isinstance(item, dict) else item for item in events)

    def observe(self, events, *, normal=True, adapter='codex'):
        import threading
        from workbench.execution.execution_runtime import Execution
        execution = Execution.__new__(Execution)
        execution.lock = threading.RLock()
        execution.session_claim = None
        execution.selected_session_id = None
        execution.fresh_after_recovery = True
        return execution.observe_session(adapter, self.stream(events), normal_completion=normal)

    def prefix(self):
        return [{'type':'thread.started','thread_id':'new-id'}, {'type':'turn.started'}]

    def terminal(self):
        return {'type':'turn.completed','usage':{'input_tokens':1,'cached_input_tokens':0,'output_tokens':1,'reasoning_output_tokens':0}}

    def test_recovered_error_notifications_require_explicit_success(self):
        errors = [{'type':'error','message':'intermediate notification'}] * 4
        items = [{'type':'item.completed','item':{'id':'i','type':'agent_message','text':'READY'}},
                 {'type':'item.completed','item':{'id':'warning','type':'error','message':'nonfatal item'}}]
        result = self.observe(self.prefix() + errors + items + [self.terminal()])
        self.assertEqual((result.status,result.actual_id,result.normal_completion), ('verified','new-id',True))
        self.assertFalse(self.observe(self.prefix() + errors + [self.terminal()],normal=False).normal_completion)

    def test_terminal_failure_and_ambiguous_streams_stay_failed(self):
        error = {'type':'error','message':'unknown error'}
        prefix, end = self.prefix(), self.terminal()
        variants = {
            'missing_terminal': prefix + [error],
            'missing_start': [prefix[0],error,end],
            'failed_then_completed': prefix + [error,{'type':'turn.failed'},end],
            'multiple_turns': prefix + [error,end,{'type':'turn.started'},end],
            'duplicate_terminal': prefix + [error,end,end],
            'duplicate_thread': [prefix[0],prefix[0],prefix[1],error,end],
            'duplicate_turn': prefix + [prefix[1],error,end],
            'error_after_terminal': prefix + [end,error],
            'error_before_turn': [prefix[0],error,prefix[1],end],
            'malformed_json': prefix + [error,'not-json',end],
            'nonobject': prefix + [error,'[]',end],
            'unknown_event': prefix + [error,{'type':'future.event'},end],
            'serialization_error': prefix + [{'type':'error','message':'failed to serialize exec json event: detail'},end],
            'malformed_error': prefix + [{'type':'error'},end],
            'malformed_terminal': prefix + [error,{'type':'turn.completed'}],
            'malformed_thread': [{'type':'thread.started','thread_id':1},prefix[1],error,end],
            'malformed_item': prefix + [error,{'type':'item.completed','item':{}},end],
            'unknown_item': prefix + [error,{'type':'item.completed','item':{'id':'i','type':'future_item'}},end],
            'malformed_text_item': prefix + [error,{'type':'item.completed','item':{'id':'i','type':'reasoning','text':True}},end],
            'malformed_error_item': prefix + [error,{'type':'item.completed','item':{'id':'i','type':'error'}},end],
            'malformed_usage': prefix + [error,{'type':'turn.completed','usage':{
                'input_tokens':True,'cached_input_tokens':0,'output_tokens':1,'reasoning_output_tokens':0}}],
        }
        for name, events in variants.items():
            with self.subTest(name=name):
                self.assertFalse(self.observe(events).normal_completion)

    def test_required_and_defaulted_usage_fields_are_nonnegative_i64(self):
        error = {'type':'error','message':'intermediate notification'}
        valid = self.terminal()['usage']
        for name in (*valid, 'cache_write_input_tokens'):
            for value in (True, '1', 1.0, None, -1, 2**63):
                with self.subTest(name=name,value=value):
                    terminal = {'type':'turn.completed','usage':dict(valid,**{name:value})}
                    self.assertFalse(self.observe(self.prefix()+[error,terminal]).normal_completion)
        for name in valid:
            with self.subTest(missing=name):
                terminal = {'type':'turn.completed','usage':{key:value for key,value in valid.items() if key!=name}}
                self.assertFalse(self.observe(self.prefix()+[error,terminal]).normal_completion)
        for value in (0, 2**63-1):
            terminal = {'type':'turn.completed','usage':dict.fromkeys((*valid,'cache_write_input_tokens'),value)}
            self.assertTrue(self.observe(self.prefix()+[error,terminal]).normal_completion)

    def test_no_error_and_other_adapters_keep_previous_contract(self):
        self.assertTrue(self.observe([self.prefix()[0]]).normal_completion)
        result = self.observe([{'type':'session','sessionId':'new-id'}, {'type':'turn.started'},
                              {'type':'error','message':'backend error'},self.terminal()],adapter='dsh')
        self.assertFalse(result.normal_completion)


if __name__ == '__main__':
    unittest.main()
