"""Exercise the Python host's A4 wiring on disposable databases, without HTTP or Agents."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
PROBE = r'''
import contextlib
import io
import json
import os
import web_chat as web
from tests.unit.test_collaboration_foundation import payload

service = web.collaboration_service()
entry = payload()
entry.update(status='waiting_user', questions=['Choose a report language'])
entry['plan'] = dict(owner_id='codex', final_responder_id='codex', tasks=[
    dict(task_id='report', agent_id='codex', instruction='Write after the answer', depends_on=[])])
service.register_entry('config-check', 'room', 'codex', 'Question check', entry, 'Controlled entry')
view = service.store.view('config-check', 'room')
with service.store.transaction() as db:
    deadlines = [dict(row) for row in db.execute('SELECT issued_ms,deadline_ms FROM collab_deadline_questions')]

class NoHttpServer:
    def serve_forever(self):
        pass

# Later environment edits are not a hot switch; log the already assembled service.
os.environ['AGENT_A4_DEADLINE'] = '0' if service.store.deadline_enabled else '1'
os.environ['AGENT_A4_WAIT_SECONDS'] = '999'
output = io.StringIO()
with contextlib.redirect_stdout(output):
    web.serve(NoHttpServer(), 0)
print(json.dumps(dict(enabled=service.store.deadline_enabled, wait=web.AGENT_A4_WAIT_SECONDS,
    deadlines=deadlines, view_deadline=view.get('deadline'), startup=output.getvalue()), ensure_ascii=False))
'''


class A4StartupConfigTests(unittest.TestCase):
    def probe(self, flag=None, seconds=None):
        with tempfile.TemporaryDirectory(prefix='a4-startup-') as directory:
            env = os.environ.copy()
            for name in ('AGENT_A4_DEADLINE', 'AGENT_A4_WAIT_SECONDS'):
                env.pop(name, None)
            env.update(AGENT_BRIDGE_DB=str(Path(directory) / 'isolated.db'),
                       AGENT_R3_SAFE_RETRY='0', AGENT_R6_READONLY_PARALLEL='0',
                       PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
            if flag is not None:
                env['AGENT_A4_DEADLINE'] = flag
            if seconds is not None:
                env['AGENT_A4_WAIT_SECONDS'] = seconds
            result = subprocess.run([sys.executable, '-B', '-c', PROBE], cwd=ROOT, env=env,
                                    capture_output=True, text=True, encoding='utf-8', timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def assert_enabled_window(self, record, seconds):
        self.assertTrue(record['enabled'])
        self.assertEqual(record['wait'], seconds)
        self.assertEqual(len(record['deadlines']), 1)
        question = record['deadlines'][0]
        self.assertEqual(question['deadline_ms'] - question['issued_ms'], seconds * 1000)
        self.assertIsNotNone(record['view_deadline'])
        self.assertIn('A4 回答期限：已启用', record['startup'])
        self.assertIn(f'等待配置：{seconds} 秒', record['startup'])

    def test_direct_python_defaults_publish_180_second_question(self):
        self.assert_enabled_window(self.probe(), 180)

    def test_blank_flag_uses_the_same_default_as_daily_entry(self):
        self.assert_enabled_window(self.probe('  '), 180)

    def test_explicit_one_and_300_seconds_are_used_by_actual_service(self):
        self.assert_enabled_window(self.probe('1', '300'), 300)

    def test_custom_seconds_do_not_require_an_explicit_enable_flag(self):
        self.assert_enabled_window(self.probe(seconds='300'), 300)

    def test_explicit_zero_creates_no_deadline_and_logs_disabled(self):
        record = self.probe('0', '300')
        self.assertFalse(record['enabled'])
        self.assertEqual(record['wait'], 300)
        self.assertEqual(record['deadlines'], [])
        self.assertIsNone(record['view_deadline'])
        self.assertIn('A4 回答期限：已关闭', record['startup'])
        self.assertIn('等待配置：300 秒', record['startup'])

    def test_other_nonempty_flag_keeps_legacy_disabled_behavior(self):
        record = self.probe('false')
        self.assertFalse(record['enabled'])
        self.assertEqual(record['deadlines'], [])


if __name__ == '__main__':
    unittest.main()
