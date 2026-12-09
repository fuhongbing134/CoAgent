"""DSH-shaped native output through Execution and private SQLite, not a live model."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest

from tests.fixtures.deepseek_progress_output import TEXT, FINAL
from workbench.execution.execution_runtime import Execution
from workbench.storage.database_schema import ensure_schema
from workbench.storage.web_store import fetch_messages


FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'deepseek_progress_output.py'


@unittest.skipUnless(os.name == 'nt', 'Real Windows Job API required')
class DeepSeekProgressRuntimeTests(unittest.TestCase):
    def test_live_progress_is_persisted_before_exit_without_settling_the_message(self):
        for exit_code in (0, 73):
            with self.subTest(exit_code=exit_code), tempfile.TemporaryDirectory(prefix='dsh-progress-') as temp:
                directory = Path(temp)
                path, release = directory / 'private.db', directory / 'release'
                (directory / '.deepseek-progress-fixture').write_text('owned', encoding='ascii')
                ensure_schema(path)

                def database():
                    connection = sqlite3.connect(path)
                    connection.row_factory = sqlite3.Row
                    return connection

                with closing(database()) as db, db:
                    db.execute("""INSERT INTO workbench_messages
                        (id,conversation_id,sender_id,recipient_id,content,created_at,status)
                        VALUES (7,'dsh-room','deepseek-harness','user','canonical body','fixture','pending')""")
                execution = Execution(path, instance_id='dsh-fixture', agent_id='deepseek-harness',
                    conversation_id='dsh-room', working_directory=directory,
                    source_kind='workbench', message_id=7)
                observations = []
                try:
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        future = pool.submit(execution.launch,
                            [sys.executable, '-I', '-B', str(FIXTURE), '--release', str(release),
                             '--exit-code', str(exit_code)],
                            snapshot={'controlled_fixture': True}, cwd=directory,
                            timeout=20, cleanup_timeout=2,
                            on_observation=lambda kind, instant: observations.append((kind, instant)))
                        try:
                            deadline = time.monotonic() + 10
                            message = None
                            while time.monotonic() < deadline:
                                message = fetch_messages('dsh-room', 10, open_database=database)[0]
                                progress = message.get('execution_progress')
                                if progress and progress['events']:
                                    break
                                if future.done():
                                    self.fail('Child exited before the live-progress release barrier')
                                time.sleep(.01)
                            self.assertTrue(message.get('execution_progress', {}).get('events'))
                            self.assertFalse(future.done())
                            self.assertFalse(release.exists())
                            with closing(database()) as db:
                                run = db.execute('SELECT * FROM execution_runs WHERE run_id=?',
                                                 (execution.token.run_id,)).fetchone()
                            self.assertEqual(run['state'], 'running')
                            self.assertEqual((message['content'], message['status']), ('canonical body', 'pending'))
                            progress = message['execution_progress']
                            self.assertEqual(progress['agent_id'], 'deepseek-harness')
                            self.assertEqual(progress['run_id'], execution.token.run_id)
                            self.assertIsNone(progress['job_id'])  # Ordinary workbench invocation.
                            self.assertIsNone(progress['call_id'])
                            self.assertEqual(len(progress['events']), 1)
                            event = progress['events'][0]
                            self.assertEqual((event['seq'], event['text'], event['source_type']), (1, TEXT, 'text'))
                            self.assertIsNone(event['source_id'])
                            self.assertFalse(event['preview_truncated'])
                            line = json.dumps({'type': 'text', 'text': TEXT}, ensure_ascii=False).encode('utf-8')
                            self.assertEqual(event['source_sha256'], hashlib.sha256(line).hexdigest())
                            released_at = time.monotonic_ns()
                            self.assertLess(event['observed_ns'], released_at)
                        finally:
                            release.touch()
                        result = future.result(timeout=10)
                    self.assertEqual((result.returncode, result.exit_evidence), (exit_code, 'confirmed'))
                    self.assertEqual(result.outcome, 'completed' if exit_code == 0 else 'failed')
                    self.assertIn(FINAL.encode(), result.stdout)
                    self.assertIn(b'NEVER_SHOW_STDERR', result.stderr)
                    exit_observed = next(instant for kind, instant in observations if kind == 'exit_observed')
                    self.assertGreaterEqual(exit_observed, released_at)
                    self.assertFalse(execution.tracker.record_progress(execution.token, 'LATE_AFTER_EXIT'))
                finally:
                    release.touch()
                    outcome = execution.result.outcome if execution.result else 'failed'
                    released = execution.finish(outcome)
                self.assertTrue(released)
                message = fetch_messages('dsh-room', 10, open_database=database)[0]
                self.assertEqual([e['text'] for e in message['execution_progress']['events']], [TEXT])
                self.assertTrue(message['execution_progress']['closed'])
                self.assertEqual((message['content'], message['status']), ('canonical body', 'pending'))
                self.assertFalse(execution.tracker.record_progress(execution.token, 'LATE_AFTER_FINISH'))
                with closing(database()) as db:
                    self.assertEqual(db.execute('SELECT state FROM execution_runs WHERE run_id=?',
                        (execution.token.run_id,)).fetchone()[0], result.outcome)
