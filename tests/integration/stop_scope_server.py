"""Finite local page fixture for stop_scope.cjs. No agent or account processes."""
import json
from pathlib import Path
import sys
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import web_chat as web
from tests.unit.test_req020_members import enrollment, request
from tests.unit.test_stop_scope import StopFixture, AGENTS
from workbench.storage import shared_rooms
from workbench.storage.database_schema import ensure_schema


class PageFixture(StopFixture):
    managed = False

    def desktop(self):
        if not self.managed:
            return None
        from workbench.desktop.child import Desktop
        from workbench.desktop.continuity import checkpoint
        from workbench.desktop.existing import guard_existing, identity
        project = self.directory / 'project'
        project.mkdir()
        ensure_schema(self.path)
        self.enterContext(guard_existing(self.path, identity(self.path), project, identity(project)))
        current = dict(enrollment(list(AGENTS)), files=dict.fromkeys(AGENTS, 'write'), project_files='write')
        self.enterContext(patch.object(web, 'DESKTOP_MEMBERS', current))
        self.enterContext(patch.object(shared_rooms, '_binding', 'stop-fixture'))
        desktop = Desktop()
        desktop.expected_checkpoint = checkpoint(self.path)
        return desktop

    def question(self, room, text, agents=('codex',), *, entry=False):
        payload = request(list(agents), text)
        payload['conversation_id'] = room
        if self.managed:
            payload.update(room_title=room, room_revision=1, room_mode='none')
        else:
            payload.pop('member_revision')
        if entry:
            payload.update(intent='collaboration', collaboration_scope=list(agents if self.managed else AGENTS))
        code, receipt = self.http('/api/messages', payload)
        self.assertEqual(code, 202, receipt)
        return receipt['assistant_message_ids']

    def prepare(self):
        self.sql("""INSERT OR IGNORE INTO agents VALUES
                    ('deepseek-harness','DeepSeek Harness','DeepSeek','','','','')""")
        group = self.question('A', '请各自给出一条改进建议。', AGENTS)
        peer = self.question('B', '请继续核对另一份方案。')['codex']
        entry = self.question('E', '@codex 请先安排分工。', entry=True)['codex']
        self.plan('P-1', 'C', reserve=True, waiting=True)
        worker = self.bind_call('P-1', 'C')
        self.plan('P-2', 'D', reserve=True)
        self.bind_call('P-2', 'D')
        self.sql("UPDATE collab_lifecycle SET phase='failed',reason='原任务未交付' WHERE job_id='P-2'")
        self.plan('P-3', 'F', waiting=True)
        self.plan('P-4', 'G', reserve=True, waiting=True)
        self.plan('P-5', 'H', waiting=True)
        self.sql("UPDATE collab_lifecycle SET used=2,round_limit=2 WHERE job_id='P-5'")
        self.sql("""INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status)
                    VALUES ('F','user','codex','请等待我的答复。','2027-01-01T04:30:00Z','completed'),
                           ('G','user','codex','请先处理独立任务。','2027-01-01T04:30:00Z','completed'),
                           ('H','user','codex','请核对剩余轮次。','2027-01-01T04:30:00Z','completed')""")
        self.sql("UPDATE collab_jobs SET request='核对样本并整理摘要。'")
        self.now = 12000
        self.store.operate('P-4','G','reply','answer','继续', question_generation='question')
        self.store.operate('P-5','H','reply','answer','继续', question_generation='question')
        self.assertEqual(self.store.process_deadline('P-5'), 'budget_blocked')
        self.store.presentation_clock = lambda: self.now
        return dict(url=f'http://127.0.0.1:{self.server.server_port}', group=group,
                    peer=peer, entry=entry, worker=worker)

    def check(self, seed):
        self.assertEqual(self.sql("SELECT count(*) FROM collab_operations"), [(5,)])
        self.assertEqual(self.sql("SELECT job_id,stopped FROM collab_jobs ORDER BY 1"),
                         [('P-1', 1), ('P-2', 0), ('P-3', 1), ('P-4', 0), ('P-5', 0)])
        self.assertEqual(self.sql("SELECT phase,reason FROM collab_lifecycle WHERE job_id='P-2'"),
                         [('failed', '原任务未交付')])
        self.assertEqual(self.sql("SELECT job_id,decision FROM collab_deadline_questions ORDER BY job_id"),
                         [('P-1','stopped'), ('P-3','stopped'), ('P-4','pending'), ('P-5','pending')])
        self.assertEqual(self.sql("SELECT state FROM collab_calls WHERE job_id='P-4'"), [('reserved',)])
        self.assertEqual(self.sql("SELECT timing FROM collab_deadline_receipts WHERE job_id='P-4'"),
                         [('on_time',)])
        self.assertTrue(web.is_run_cancelled(seed['group']['codex']))
        self.assertTrue(web.is_run_cancelled(seed['entry']))
        self.assertTrue(web.is_run_cancelled(seed['worker']))
        self.assertFalse(web.is_run_cancelled(seed['peer']))
        for agent in ('deepseek-harness', 'grok'):
            self.assertFalse(web.is_run_cancelled(seed['group'][agent]))
        self.service.invoke.assert_not_called()
        self.assertEqual(self.service.cancel.call_count, 3)


def main():
    case = PageFixture()
    case.managed = '--desktop' in sys.argv
    try:
        case.setUp()
        seed = case.prepare()
        print(json.dumps(seed), flush=True)
        closed, command = threading.Event(), []
        def read():
            command.append(sys.stdin.readline().strip())
            closed.set()
        threading.Thread(target=read, daemon=True).start()
        if not closed.wait(90):
            raise RuntimeError('Fixture control timed out')
        if command == ['check']:
            case.check(seed)
            print('CHECKED', flush=True)
    finally:
        case.doCleanups()


if __name__ == '__main__':
    main()
