"""A6/A7/A15: public history, out-of-window desktop focus and notification envelopes."""
from contextlib import closing
from functools import partial
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from tests.unit import test_c02_correction as fixtures
from workbench.collaboration import correction
from workbench.collaboration.attempt_identity import bind_message, register_entry_attempt
from workbench.desktop.events import EventSource
from workbench.desktop.focus import include_reply
from workbench.desktop.notices import Notices
from workbench.desktop.tray import _TEXT
from workbench.storage import web_store
from workbench.storage.database_schema import ensure_schema


class HistoryTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "fixture.db"
        ensure_schema(path)
        self.connect = partial(web_store.connect_workbench, DB_PATH=path)
        self.read = partial(web_store.open_database, DB_PATH=path)

    def message(self, db, content, status, mode="attempt"):
        mid = db.execute("""INSERT INTO workbench_messages
            (conversation_id,sender_id,recipient_id,content,created_at,status)
            VALUES ('room','codex','user',?,'now','pending')""", (content,)).lastrowid
        if mode == "attempt":
            register_entry_attempt(db, mid, "codex", "room", "test")
        if mode == "legacy":
            progress = dict(format_version=2, events=[
                dict(seq=1, lane="process", text="独立过程"),
                dict(seq=2, lane="answer_preview", text="PRIVATE_PREVIEW")])
            db.execute("""INSERT INTO execution_runs
                (run_id,agent_id,conversation_id,source_kind,source_message_id,instance_id,config_snapshot,state)
                VALUES (?, 'codex','room','collaboration',?,'fixture',?,?)""",
                       (str(mid), mid, json.dumps(dict(r7_progress=progress)), status))
        db.execute("UPDATE workbench_messages SET status=? WHERE id=?", (status, mid))
        return mid

    def test_history_and_focus_do_not_expose_rejected_material(self):
        raw = "PRIVATE_ERROR\nC:\\secret\n@Grok"
        accepted = fixtures.answer("completed")[1]
        ordinary = '{"protocol_version":1,"text":"ordinary"}'
        with closing(self.connect()) as db, db:
            hidden = [self.message(db, raw, "failed", mode) for mode in ("attempt", "legacy")]
            pending = self.message(db, raw, "pending")
            cancelled = self.message(db, raw, "cancelled")
            old = self.message(db, accepted, "completed")
            chat = self.message(db, ordinary, "failed", mode="chat")
        for _ in range(2):
            messages = web_store.fetch_messages("room", 500, open_database=self.read)
            self.assertNotIn("PRIVATE", json.dumps(messages))
            rows = {item["id"]: item for item in messages}
            self.assertEqual(rows[pending]["content"], "")
            self.assertIn("停止或失效", rows[cancelled]["content"])
            self.assertEqual(rows[old]["content"], accepted)
            self.assertEqual(rows[chat]["content"], ordinary)
            self.assertEqual([e["text"] for e in rows[hidden[-1]]["execution_progress"]["events"]], ["独立过程"])
            for mid in hidden:
                self.assertIn("只补充剩余工作", rows[mid]["content"])
            for mid in [*hidden, old, chat]:
                separate = []
                include_reply(separate, self.connect, dict(conversation="room", target=str(mid)))
                self.assertEqual(separate[0]["content"], rows[mid]["content"])
                self.assertNotIn("PRIVATE", json.dumps(separate))
        with closing(self.read()) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT content FROM workbench_messages ORDER BY id")],
                             [raw] * 4 + [accepted, ordinary])
            self.assertIn("PRIVATE_PREVIEW", db.execute("SELECT config_snapshot FROM execution_runs").fetchone()[0])


class ReminderTests(unittest.TestCase):
    def fixture(self, timed):
        case = fixtures.CorrectionTests()
        case.timed = timed
        self.addCleanup(case.doCleanups)
        case.setUp()
        workbench = SimpleNamespace(COLLAB_SERVICE=case.s, ACTIVE_RUNS_LOCK=threading.Lock(), ACTIVE_RUNS={},
                                    connect_workbench=partial(web_store.connect_workbench, DB_PATH=case.path))
        return case, EventSource(workbench, SimpleNamespace())

    def test_only_the_repair_placeholder_shows_a_partial_closeout(self):
        placeholder = "已收到一次分工补充，是否生效请查看任务卡。"
        for outcome in ("rejected", "expired", "applied"):
            with self.subTest(outcome=outcome):
                case, _ = self.fixture(outcome == "expired")
                case.begin()
                read = partial(web_store.open_database, DB_PATH=case.path)
                connect = partial(web_store.connect_workbench, DB_PATH=case.path)
                with case.store.transaction() as db:
                    # The scripted transport omits the worker's bound chat rows.
                    previous = db.execute("""SELECT call_id FROM collab_attempts
                        WHERE job_id=? AND role='owner' ORDER BY rowid LIMIT 1""", (fixtures.J,)).fetchone()[0]
                    for call in (previous, case.card["generation"], None):
                        mid = db.execute("""INSERT INTO workbench_messages
                            (conversation_id,sender_id,recipient_id,content,created_at,status)
                            VALUES (?,?,'user',?,'now','pending')""",
                            (fixtures.CONV, correction.OWNER, placeholder)).lastrowid
                        if call:
                            bind_message(db, fixtures.J, call, mid)
                        db.execute("UPDATE workbench_messages SET status='completed' WHERE id=?", (mid,))
                        if call == case.card["generation"]:
                            repair = mid

                def history():
                    messages = web_store.fetch_messages(fixtures.CONV, 500, open_database=read)
                    self.assertNotRegex(str(messages), "BAD_ORIGINAL|CANDIDATE_SECRET")
                    return [m["content"] for m in messages]

                self.assertEqual(history(), [placeholder] * 3)
                if outcome == "expired":
                    case.now = case.view()["deadline"]["deadline_ms"]
                    case.store.process_deadline(fixtures.J)
                elif outcome == "rejected":
                    case.choose(action="reject_correction")
                else:
                    case.choose()
                    case.s.drive(fixtures.J)
                view = case.view()
                self.assertEqual(view["state"]["phase"], "completed")
                self.assertEqual(view["correction"]["status"], outcome)
                expected = placeholder if outcome == "applied" else view["state"]["final_text"]
                if outcome != "applied":
                    self.assertIn("到期" if outcome == "expired" else "放弃", expected)
                    self.assertIn("未执行补充任务", expected)
                    self.assertIn("已完成并保留：old", expected)
                for _ in range(2):
                    self.assertEqual(history(), [placeholder, expected, placeholder])
                separate = []
                include_reply(separate, connect, dict(conversation=fixtures.CONV, target=str(repair)))
                self.assertEqual(separate[0]["content"], expected)
                with closing(read()) as db:
                    self.assertEqual(db.execute("SELECT content FROM workbench_messages WHERE id=?",
                                                (repair,)).fetchone()[0], placeholder)

    def receive(self, source, kind, text):
        packet = source.poll()
        self.assertFalse(packet["gap"])
        event, = packet["events"]
        self.assertEqual((event["area"], event["kind"]), ("collab", kind))
        self.assertTrue(source.current(event))
        alerts, notices = [], Notices()
        notices.receive(packet, lambda item: alerts.append(_TEXT[item["kind"]]) or True)
        self.assertIn(text, alerts[0])
        self.assertIn(text, notices.rows[0][1])
        for marker in ("BAD_ORIGINAL", "CANDIDATE_SECRET", "Grok", "相加", "任务已完成"):
            self.assertNotIn(marker, str((event, alerts, notices.rows)))
        self.assertEqual(source.poll(), {"gap": False, "events": []})
        return event

    def test_deferred_confirmation_then_partial_delivery(self):
        for timed, expired in ((False, False), (True, False), (True, True)):
            with self.subTest(timed=timed, expired=expired):
                case, source = self.fixture(timed)
                case.begin()
                pending = self.receive(source, "confirmation", "确认")
                if expired:
                    case.now = case.view()["deadline"]["deadline_ms"]
                    self.assertFalse(source.current(pending))
                    case.store.process_deadline(fixtures.J)
                else:
                    case.choose(action="reject_correction")
                self.assertFalse(source.current(pending))
                self.receive(source, "partial", "仅保留已有成果")
                self.assertEqual(len(case.calls), 4)

    def test_failed_and_frozen_never_prompt_an_answer(self):
        case, source = self.fixture(False)
        case.tasks = []
        case.begin()
        self.receive(source, "failed", "需要处理")
        case, source = self.fixture(True)
        case.begin()
        with case.store.transaction() as db:
            db.execute("UPDATE collab_deadline_questions SET clock_untrusted=1 WHERE decision='pending'")
        self.receive(source, "failed", "需要处理")
