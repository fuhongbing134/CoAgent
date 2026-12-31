"""Ordinary tool counters are facts about the host, independent of answer text."""
import json
import os
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

from tests.unit import test_req020_file_permissions as fixture
from tests.unit import test_a5_stop_start as stop_fixture
from workbench.adapters import member_files
from workbench.execution.execution_runtime import Execution
from workbench.execution.execution_tracking import _tool_activity
from workbench.storage.database_schema import ensure_schema


class ActivityTests(unittest.TestCase):
    def test_only_validated_and_exited_observations_count(self):
        fields = dict(member_files_mode='read', r6_timing={'resumed_after_ns': 1})
        for snapshot, evidence, events in [
            (fields, 'unknown', ()), (fields, 'not_started', ()),
            (fields, 'confirmed', None), (fields, 'confirmed', (('edit_file', 'unknown'),)),
            (dict(member_files_mode='write'), 'confirmed', ()),
            (dict(fields, member_files_mode='none'), 'confirmed', ()),
        ]:
            with self.subTest(snapshot=snapshot, evidence=evidence, events=events):
                self.assertEqual(_tool_activity(snapshot, evidence, events), dict(version=1, state='unknown'))
        for timing in (None, {}, *({'resumed_after_ns': n} for n in (None, -1, False, '0'))):
            self.assertEqual(_tool_activity(dict(fields, r6_timing=timing), 'confirmed', ()),
                             dict(version=1, state='unknown'))
        disabled = dict(fields, member_files_mode='none')
        self.assertEqual(_tool_activity(disabled, 'confirmed', None), dict(version=1, state='disabled'))


@unittest.skipUnless(os.name == 'nt', 'Windows desktop only')
class ActivityLedgerTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.LiveToolTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.ledger = self.fx.project.parent / 'ledger.db'
        ensure_schema(self.ledger)
        self.opts = dict(instance_id='sample', agent_id='codex', conversation_id='room',
                         working_directory=self.fx.project, source_kind='workbench', message_id=1)

    def snapshot(self, execution):
        with closing(sqlite3.connect(self.ledger)) as db:
            raw, = db.execute('SELECT config_snapshot FROM execution_runs WHERE run_id=?',
                              (execution.token.run_id,)).fetchone()
        return json.loads(raw)

    def exercise(self, actions, tamper=None, *, finish=None):
        ex = Execution(self.ledger, **self.opts)
        self.addCleanup(ex.finish, 'failed')
        for key, value in vars(self.fx.execution).items():
            if key.startswith('member_') or key == 'session_configuration':
                setattr(ex, key, value)
        self.fx.run_info['execution'] = ex
        requests = [dict(jsonrpc='2.0', id=i, method='tools/call',
                         params=dict(name=name, arguments={'path': 'a.txt', **args}))
                    for i, (name, args) in enumerate(actions)]
        with patch('workbench.desktop.member_command.restrict',
                   side_effect=lambda agent, cmd, env, project, mode, broker: broker), \
                self.fx.host.command(self.fx.run_info, [], {'env': {}}) as command:
            result = ex.launch(command, snapshot=dict(member_role='ordinary', member_files_mode='write'),
                               cwd=self.fx.project, timeout=10, private_output=True,
                               input=''.join(json.dumps(req) + '\n' for req in requests))
            self.assertEqual(result.outcome, 'completed')
            if tamper:
                tamper(ex)
        self.assertNotIn('member_tool_activity', self.snapshot(ex))
        if finish:
            return finish(ex)
        self.assertTrue(ex.finish('completed'))
        saved = self.snapshot(ex)['member_tool_activity']
        self.assertTrue(ex.finish('failed'))
        self.assertEqual(saved, self.snapshot(ex)['member_tool_activity'])
        return saved

    def test_verified_empty_channel(self):
        report = self.exercise([])
        self.assertEqual((report['state'], report['calls']), ('complete', 0))
        self.assertFalse(any(report['results'].values()) or any(report['requests'].values()))

    def test_read_edit_reread_refusal_persists_only_counts(self):
        report = self.exercise([('read_file', {}), ('edit_file', dict(text='replacement')),
                                ('read_file', {}), ('edit_file', dict(text='rejected'))])
        self.assertEqual(report, dict(version=1, state='complete', calls=4,
            requests=dict(read_file=2, edit_file=2, create_file=0, invalid=0),
            results=dict(read=2, edited=1, created=0, refused=1, unchanged=0)))
        self.assertEqual(self.fx.file.read_bytes(), b'replacement')

    def test_create_and_unchanged(self):
        report = self.exercise([('read_file', {}), ('edit_file', dict(text='original')),
                                ('create_file', dict(path='new.txt', text='other'))])
        self.assertEqual((report['calls'], report['results']['unchanged'], report['results']['created']),
                         (3, 1, 1))

    def test_missing_manifest_cannot_mean_zero(self):
        def remove(ex):
            (ex.member_grant.temp / 'receipts' / '000000.json').unlink()
        self.assertEqual(self.exercise([], remove), dict(version=1, state='unknown'))

    def test_replaced_manifest_cannot_hide_actual_calls(self):
        def replace(ex):
            folder = ex.member_grant.temp / 'receipts'
            (folder / '000001.json').unlink()
            (folder / '000000.json').write_text('{"version":1,"count":0}', encoding='utf8')
        report = self.exercise([('read_file', {})], replace)
        self.assertEqual(report, dict(version=1, state='unknown'))
        self.assertTrue(self.fx.run_info['execution'].member_write_uncertain)

    def test_same_kind_but_changed_target_is_not_accepted(self):
        def replace(ex):
            path = ex.member_grant.temp / 'receipts' / '000002.json'
            row = json.loads(path.read_bytes())
            row['path'] = 'other.txt'
            path.write_text(json.dumps(row), encoding='utf8')
        report = self.exercise([('read_file', {}), ('edit_file', dict(text='changed'))], replace)
        self.assertEqual(self.fx.file.read_bytes(), b'changed')
        self.assertEqual(report, dict(version=1, state='unknown'))
        execution = self.fx.run_info['execution']
        self.assertTrue(execution.member_write_uncertain)
        text, status = fixture.access.file_outcome(execution, 'done', 'completed')
        self.assertEqual(status, 'failed')
        self.assertNotIn('other.txt', text)

    def test_caller_cannot_set_activity(self):
        forged = dict(member_tool_activity=dict(version=1, state='complete', calls=0))
        with self.assertRaises(ValueError):
            Execution(self.ledger, **self.opts, initial_snapshot=forged)
        ex = Execution(self.ledger, **self.opts)
        self.addCleanup(ex.finish, 'failed')
        with self.assertRaises(ValueError):
            ex.tracker.set_launch_snapshot(ex.token, forged)
        ex.finish('failed')
        self.assertNotIn('member_tool_activity', self.snapshot(ex))


@unittest.skipUnless(os.name == 'nt', 'Windows desktop only')
class ActiveStopTests(stop_fixture.Fixture, unittest.TestCase):
    """Only the vendor and background cancellation poll are replaced."""

    def exercise(self, next_call, *, interrupt='stop'):
        room = fixture.LiveToolTests()
        self.addCleanup(room.doCleanups)
        room.setUp()
        self.directory = room.project
        ex = self.execution('room')
        self.addCleanup(ex.finish, 'cancelled')
        for key, value in vars(room.execution).items():
            if key.startswith('member_') or key == 'session_configuration':
                setattr(ex, key, value)
        ex.member_role = 'collaborator'
        ex.member_file_targets = ('a.txt',)
        room.run_info['execution'] = ex
        ex.before_adapter()
        requests = [dict(jsonrpc='2.0', id=i, method='tools/call',
                         params=dict(name=name, arguments={'path': 'a.txt', **args}))
                    for i, (name, args) in enumerate([('read_file', {}), next_call])]
        save = member_files._save
        committed = []

        def record(path, data):
            save(path, data)
            if path.name == '000001.json':
                if interrupt == 'stop':
                    committed.append(self.store.operate('room', 'room', 'stop-file', 'stop'))
                elif interrupt == 'source':
                    # Simulate loss of the original pending source without cancel_requested.
                    with self.store.job_transaction('room') as db:
                        committed.append(db.execute(
                            "UPDATE workbench_messages SET status='cancelled' WHERE status='pending'"
                        ).rowcount == 1)

        with patch('workbench.desktop.member_command.restrict',
                   side_effect=lambda agent, cmd, env, project, mode, broker: broker), \
                patch.object(member_files, '_save', record), \
                patch.object(ex.tracker, 'stop_requested', return_value=False), \
                room.host.command(room.run_info, [], {'env': {}}) as command:
            result = ex.launch(command, snapshot=dict(member_role='collaborator', member_files_mode='write'),
                               cwd=room.project, timeout=10, private_output=True,
                               input=''.join(json.dumps(req) + '\n' for req in requests))
        self.assertEqual(result.exit_evidence, 'confirmed')
        self.assertEqual(committed, [True] if interrupt else [])
        self.assertFalse(ex.cancelled.is_set())
        self.assertEqual(self.record(ex)[0]['cancel_requested'], int(interrupt == 'stop'))
        self.assertTrue(ex.finish('cancelled' if interrupt else 'completed'))
        self.assertEqual(self.record(ex)[1]['resume'], 'succeeded')
        return [r['status'] for r in ex.member_files], room.file.read_bytes()

    def test_commit_stop_before_async_cancel_denies_edit(self):
        self.assertEqual(self.exercise(('edit_file', dict(text='blocked'))),
                         (['read', 'refused'], b'original'))

    def test_commit_stop_before_async_cancel_denies_read(self):
        self.assertEqual(self.exercise(('read_file', {})), (['read', 'refused'], b'original'))

    def test_lost_source_without_memory_or_run_cancellation_denies_edit(self):
        self.assertEqual(self.exercise(('edit_file', dict(text='blocked')), interrupt='source'),
                         (['read', 'refused'], b'original'))

    def test_authorized_collaboration_can_edit(self):
        self.assertEqual(self.exercise(('edit_file', dict(text='changed')), interrupt=False),
                         (['read', 'edited'], b'changed'))
