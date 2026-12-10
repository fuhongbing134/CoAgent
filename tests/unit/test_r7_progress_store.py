"""Private SQLite progress/terminal behavior; no real process/exit claims."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from workbench.execution.execution_tracking import ExecutionTracker
from workbench.storage.database_schema import ensure_schema


class ProgressStoreTests(unittest.TestCase):
    def test_typed_snapshots_keep_both_lanes_and_allow_explicit_clear(self):
        token = self.begin()
        self.tracker.mark_running(token)
        process = dict(lane='process', display_mode='replace', content_kind='summary')
        answer = dict(lane='answer_preview', display_mode='replace', content_kind='assistant_text')
        self.assertTrue(self.tracker.record_progress(token, 'summary kept', source=process))
        for n in range(60):
            self.assertTrue(self.tracker.record_progress(token, 'answer-' + str(n), source=answer))
        progress = self.snapshot(token)['r7_progress']
        self.assertEqual(progress['format_version'], 2)
        self.assertEqual([(e['lane'], e['text']) for e in progress['events']],
                         [('process', 'summary kept'), ('answer_preview', 'answer-59')])
        self.assertEqual(progress['next_seq'], 62)
        self.assertTrue(self.tracker.record_progress(token, '', source=process))
        cleared = self.snapshot(token)['r7_progress']['events']
        self.assertEqual(cleared[-1]['text'], '')
        self.assertEqual(cleared[-1]['seq'], 62)
        self.assertEqual(self.rows('workbench_messages')[0]['content'], 'canonical body unchanged')

    def test_legacy_read_normalization_does_not_rewrite_database(self):
        from workbench.storage.web_store import fetch_messages
        token = self.begin(agent_id='grok')
        self.tracker.mark_running(token)
        for text in ('first', 'first and second'):
            self.tracker.record_progress(token, text)
        before = self.snapshot(token)
        def database():
            db = sqlite3.connect(self.path)
            db.row_factory = sqlite3.Row
            return db
        progress = fetch_messages('room', 10, open_database=database)[0]['execution_progress']
        self.assertEqual([e['display_mode'] for e in progress['events']], ['replace', 'replace'])
        self.assertEqual([e['lane'] for e in progress['events']], ['legacy', 'legacy'])
        self.assertEqual(self.snapshot(token), before)

    def test_invalid_typed_observation_is_rejected_without_mutation(self):
        token = self.begin()
        self.tracker.mark_running(token)
        before = self.snapshot(token)
        for changes in (dict(lane='legacy'), dict(display_mode='append'), dict(content_kind='assistant_text')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.tracker.record_progress(token, 'invalid', source={
                    'lane':'process', 'display_mode':'replace', 'content_kind':'summary', **changes})
        self.assertEqual(self.snapshot(token), before)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r7-store-')
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / 'private.db'
        ensure_schema(self.path)
        self.tracker = ExecutionTracker(self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""INSERT INTO workbench_messages
                (id,conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES (7,'room','codex','user','canonical body unchanged','original time','pending')""")

    def begin(self, **changes):
        args = dict(agent_id='codex', conversation_id='room', instance_id='test-instance',
                    source_kind='workbench', source_message_id=7,
                    config_snapshot={'mode': 'owned configuration'})
        args.update(changes)
        return self.tracker.begin_run(**args)

    def rows(self, table):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute('SELECT * FROM ' + table)]

    def snapshot(self, token):
        row = next(row for row in self.rows('execution_runs') if row['run_id'] == token.run_id)
        return json.loads(row['config_snapshot'])

    def test_bounded_tail_retains_sequence_and_discloses_discarded_prefix(self):
        token = self.begin()
        self.tracker.mark_running(token)
        for number in range(40):
            self.assertTrue(self.tracker.record_progress(token, f'update-{number}: ' + 'x' * 700))
        progress = self.snapshot(token)['r7_progress']
        events = progress['events']
        sequences = [event['seq'] for event in events]
        self.assertTrue(events)
        self.assertLessEqual(len(events), 24)
        self.assertLessEqual(sum(len(event['text']) for event in events), 16000)
        self.assertEqual(sequences, sorted(set(sequences)))
        self.assertEqual(sequences[-1], 40)
        self.assertGreater(sequences[0], 1)
        self.assertGreater(progress['dropped'], 0)
        self.assertEqual(progress['next_seq'], 41)
        self.assertIn('update-39:', events[-1]['text'])

    def test_finished_run_rejects_late_text_and_timing_without_mutation(self):
        token = self.begin()
        self.tracker.mark_running(token)
        self.assertTrue(self.tracker.record_progress(token, 'accepted while running'))
        self.tracker.finish_run(token, outcome='completed', exit_evidence='confirmed')
        before = self.rows('execution_runs'), self.rows('workbench_messages')
        self.assertTrue(self.snapshot(token)['r7_progress']['closed'])
        self.assertFalse(self.tracker.record_progress(token, 'late must be rejected'))
        self.assertFalse(self.tracker.record_observation(token, 'alive', 999))
        self.assertEqual((self.rows('execution_runs'), self.rows('workbench_messages')), before)

    def test_persisted_cancel_blocks_new_text_before_run_finish(self):
        token = self.begin()
        self.tracker.mark_running(token)
        self.assertTrue(self.tracker.record_progress(token, 'before cancel'))
        self.tracker.request_cancel(token)
        before = self.rows('execution_runs'), self.rows('workbench_messages')
        self.assertFalse(self.tracker.record_progress(token, 'after cancel'))
        self.assertEqual((self.rows('execution_runs'), self.rows('workbench_messages')), before)

    def test_configuration_cannot_forge_timing_or_progress_observations(self):
        for key in ('r6_timing', 'r7_progress'):
            with self.subTest(boundary='admission', key=key), self.assertRaises(ValueError):
                self.begin(config_snapshot={key: {'forged': True}})
        self.assertEqual(self.rows('execution_runs'), [])
        token = self.begin()
        before = self.rows('execution_runs')
        for key in ('r6_timing', 'r7_progress'):
            with self.subTest(boundary='launch', key=key), self.assertRaises(ValueError):
                self.tracker.set_launch_snapshot(token, {key: {'forged': True}})
            self.assertEqual(self.rows('execution_runs'), before)

    def test_native_observation_fields_close_stream_without_retrograde_time(self):
        token = self.begin()
        self.tracker.mark_running(token)
        for kind, instant in [('resumed_after', 100), ('resumed_after', 80),
                              ('alive', 150), ('alive', 140)]:
            self.assertTrue(self.tracker.record_observation(token, kind, instant))
        self.assertTrue(self.tracker.record_progress(token, 'before exit observation'))
        self.assertTrue(self.tracker.record_observation(token, 'exit_observed', 180))
        snapshot = self.snapshot(token)
        self.assertEqual(snapshot['r6_timing'], {
            'clock': 'monotonic_ns', 'resumed_after_ns': 100,
            'last_alive_ns': 150, 'exit_observed_ns': 180})
        self.assertTrue(snapshot['r7_progress']['closed'])
        self.assertFalse(self.tracker.record_progress(token, 'after original exit'))
        self.assertEqual(self.snapshot(token), snapshot)

    def test_progress_never_changes_canonical_message_or_creates_chat_context(self):
        token = self.begin()
        self.tracker.mark_running(token)
        before = self.rows('workbench_messages')
        self.assertTrue(self.tracker.record_progress(token, 'preview is separate'))
        self.assertEqual(self.rows('workbench_messages'), before)
        self.assertEqual(self.rows('collab_calls'), [])
        self.assertEqual(self.rows('collab_tasks'), [])
        row = self.rows('execution_runs')[0]
        self.assertEqual(row['source_message_id'], 7)
        self.assertEqual(row['conversation_id'], 'room')
        self.assertEqual(self.snapshot(token)['mode'], 'owned configuration')
        self.assertIn('preview is separate', self.snapshot(token)['r7_progress']['events'][0]['text'])
