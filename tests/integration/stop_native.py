"""Explicit Windows-only REQ-021 run. Uses only the local performance fixture CLI."""
from contextlib import closing
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]


class NativeChecks(unittest.TestCase):
    def exercise(self, root):
        sys.path[:0] = [str(ROOT / 'tools' / 'performance'), str(ROOT)]
        from runner import Budget, Driver, Harness
        harness = Harness(root)
        harness.budget = Budget(seconds=90, allocations={'C5': 2, 'trial': 2}, starts=6, active=4)
        web = harness.prepare()
        with web.startup_server(0, docs_enabled=False) as server:
            driver = Driver(harness, server.server_port)
            with closing(sqlite3.connect(harness.db)) as db, db:
                for agent in web.AGENT_IDS:
                    db.execute("INSERT OR IGNORE INTO agents VALUES (?,?,?,?,?,?,?)",
                               (agent, agent, 'fixture', 'fixture', 'fixture', web.utc_now(), web.utc_now()))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.concurrent(harness, driver)
                cancel = driver.one('C5', conversation='reuse', delay=30, fault='cancel')
                self.assertEqual(cancel['classification'], 'cancelled', cancel)
                self.assertEqual(cancel['cancel_response'][0], 200)
                again = driver.one('C5', conversation='reuse')
                self.assertEqual(again['classification'], 'completed', again)
                self.assertEqual((harness.budget.starts, harness.budget.unconfirmed), (6, 0))
                print('PASS C5: one scoped stop, explicit follow-up completed')
            finally:
                clean = harness.cleanup()
                server.shutdown()
                thread.join(5)
                self.assertTrue(clean and not thread.is_alive())

    def concurrent(self, harness, driver):
        # Align four native Jobs, outside any product lock. Never synthesize an
        # exit or override the worker response, cancellation or release path.
        before = threading.Barrier(4, timeout=12)
        after = threading.Barrier(5, timeout=12)
        release = threading.Event()
        original = harness.event

        def recorded(name, **fields):
            original(name, **fields)
            if name == 'process_before_resume':
                before.wait()
            if name == 'process_after_resume':
                after.wait()
                if not release.wait(10):
                    raise TimeoutError('test did not release the observers')

        def send(room, team):
            harness.budget.request('trial')
            code, ack = driver.http('/api/messages', dict(conversation_id=room, recipients=team, content='test'))
            self.assertEqual(code, 202, ack)
            return ack['assistant_message_ids']

        headers = {'X-Capability-Token':harness.web.CAPABILITY_TOKEN,
                   'X-Stop-View':secrets.token_hex(16) + '.1', 'Origin': driver.url}
        harness.event = recorded
        try:
            group = send('room-A', list(harness.web.AGENT_IDS))
            sibling = send('room-B', ['codex'])['codex']
            mid = group['codex']
            after.wait()
            code, data = driver.http('/api/messages?conversation_id=room-A', headers=headers)
            self.assertEqual(code, 200)
            controls = {m['id']:m['stop_control'] for m in data['messages'] if 'stop_control' in m}
            self.assertEqual(set(controls), set(group.values()))
            headers['X-Stop-Proof'] = controls[mid]['proof']
            self.assertEqual(driver.http('/api/stop', dict(message_id=mid), headers=headers)[0], 200)
            self.assertEqual({m for m in (*group.values(), sibling) if harness.web.is_run_cancelled(m)}, {mid})
        finally:
            harness.event = original
            release.set()
        until = time.monotonic() + 12
        while harness.web.list_active_runs() and time.monotonic() < until:
            time.sleep(.03)
        self.assertFalse(harness.web.list_active_runs())
        with closing(sqlite3.connect(harness.db)) as db:
            actual = list(db.execute("""SELECT r.source_message_id, r.state, m.status,
                r.cancel_requested, r.exit_confirmed, m.content FROM execution_runs r
                JOIN workbench_messages m ON r.source_message_id=m.id ORDER BY 1"""))
        self.assertEqual([row[0] for row in actual], sorted([*group.values(), sibling]))
        for message, state, status, cancelled, exited, content in actual:
            wanted = 'cancelled' if message == mid else 'completed'
            self.assertEqual((state, status, cancelled, exited), (wanted, wanted, int(message == mid), 1))
            if message != mid:
                self.assertIn('fixture-message-' + str(message), content)
        print('PASS A/B simultaneous CLI fixtures, source/status/cancel/exit',
              [row[:5] for row in actual])


if __name__ == '__main__':
    if sys.platform != 'win32':
        raise SystemExit('Windows required')
    with tempfile.TemporaryDirectory(prefix='req021-native-') as folder:
        NativeChecks().exercise(folder)
