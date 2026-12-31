"""No personal database, live backend, native desktop or system notification required."""
import json
from contextlib import closing
from functools import partial
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.desktop.child import _notices
from workbench.desktop.controller import Controller
from workbench.desktop.focus import include_reply, reveal
from workbench.desktop.notices import Notices, Preferences
from workbench.desktop.workspace import Workspace


def event(target="1"):
    return dict(area="chat", conversation="default", target=target, revision=f"{int(target):032x}", kind="done")


class Notifications(unittest.TestCase):
    def test_repeat_disabled_and_rejected(self):
        notes = Notices()
        alert = Mock(return_value=False)
        item = event("123456")
        notes.receive({"gap": False, "events": [item]})
        notes.receive({"gap": False, "events": [item, event("2"), event("2")]}, alert)
        alert.assert_called_once_with(event("2"))
        self.assertEqual(notes.unread, 2)
        self.assertIn("系统未接收", notes.rows[0][1])
        self.assertIn("应用内", notes.rows[1][1])
        self.assertNotIn("123456", notes.rows[1][1])
        self.assertFalse(notes.gap)

    def test_bounded_redacted_and_bad_input(self):
        notes = Notices()
        alert = Mock(return_value=True)
        notes.receive({"gap": False, "events": [dict(event(), body="secret"), None, event()]}, alert)
        self.assertTrue(notes.gap)
        alert.assert_called_once_with(event())
        self.assertIn("已交给系统", notes.rows[0][1])
        for n in range(2, 67):
            notes.receive(dict(gap=False, events=[event(str(n))]))
        self.assertEqual(notes.unread, 60)
        self.assertEqual(len(notes.rows), 60)
        self.assertEqual(notes.rows[-1][0], event("7"))
        notes.receive(dict(gap=True, events=[event(),event("2")]), alert)
        alert.assert_called_once_with(event())

    def test_lost_batch_revalidated_even_across_a_check(self):
        from tests.unit.test_desktop_events import DesktopEvents
        sample = DesktopEvents()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        sample.question("pending", "alpha")
        sample.question("expired", "beta")
        host = Controller(None)
        host.open_requested = True
        host.instance = "service"
        server = SimpleNamespace(desktop_events=sample.events)
        queue = []
        def send(**message):
            status = dict(message, busy=[], notices=[])
            if message["op"] == "events":
                status["result"] = _notices(server, "events", message)
            queue.append(status)
        host._send = send
        def receive(*_, **kwargs):
            if host.sequence == 1:
                raise RuntimeError("late")
            return queue.pop(0)
        host._receive = receive
        with self.assertRaises(RuntimeError):
            host.notices()
        self.assertEqual(len(queue[0]["result"]["events"]), 2)
        sample.db.execute("UPDATE collab_deadline_questions SET deadline_ms=0 WHERE job_id='expired'")
        self.assertEqual(host.check(), ([], []))
        def rejected(packet):
            self.assertFalse(host.lock.locked())
            self.assertEqual([e["target"] for e in packet["events"]], ["pending"])
            raise RuntimeError("window temporarily unavailable")
        with self.assertRaisesRegex(RuntimeError, "window temporarily"):
            host.notices(deliver=rejected)
        self.assertEqual(host.events_ack, 0)
        result = host.notices()
        self.assertTrue(result["gap"])
        self.assertEqual([e["target"] for e in result["events"]], ["pending"])
        self.assertEqual(host.notices()["events"], [])
        self.assertFalse(host.clean)

    def test_late_or_wrong_operation_is_never_an_exit(self):
        owner = Controller(None)
        owner.instance = "sample"
        owner._send = Mock()
        owner.open_requested = True
        reply = dict(instance="sample", op="events", result={"gap": False, "events": []})
        owner._receive = Mock(side_effect=[RuntimeError(), dict(reply, seq=1), dict(reply, seq=2)])
        with self.assertRaises(RuntimeError):
            owner.notices()
        with self.assertRaises(RuntimeError):
            owner.check(commit=True)
        self.assertFalse(owner.clean)

    def test_no_optional_source_and_stale_target(self):
        server = Mock(desktop_events=None, desktop_focus=None)
        self.assertEqual(_notices(server, "events", {}), {"gap": True, "events": []})
        server.desktop_events = Mock()
        server.desktop_events.current.return_value = False
        self.assertFalse(_notices(server, "locate", {"event": event()}))
        self.assertIsNone(server.desktop_focus)
        server.desktop_events.current.return_value = True
        self.assertTrue(_notices(server, "locate", {"event": event()}))
        self.assertIsNone(server.desktop_focus)
        self.assertTrue(_notices(server, "locate", {"event": event(), "pin": True}))
        self.assertEqual(server.desktop_focus, event())

    def test_out_of_window_requires_room_id_and_terminal_state(self):
        from workbench.storage import web_store
        from workbench.storage.database_schema import ensure_schema
        db = Path(self.enterContext(tempfile.TemporaryDirectory())) / "fixture.db"
        ensure_schema(db)
        connect = partial(web_store.connect_workbench, DB_PATH=db)
        with closing(connect()) as con, con:
            con.executemany("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,"
                            "content,created_at,status) VALUES (?, 'agent','user','demo','now',?)",
                            [("default","completed"), ("other","completed"), ("default","pending")]
                            + [("default","completed")] * 500)
        for _ in range(2):
            messages = web_store.fetch_messages("default", 500,
                open_database=partial(web_store.open_database, DB_PATH=db))
            self.assertEqual(len(messages), 500)
            for i in ("1", "1", "2", "3"):
                include_reply(messages, connect, event(i))
            self.assertEqual(len(messages), 501)
            self.assertEqual(messages[0]["id"], 1)
            self.assertNotIn("execution_progress", messages[0])


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.session = Mock(done=threading.Event(), closing=threading.Lock(), directory=Path(temp.name).resolve(),
                            settings_window=None)
        self.session.navigation.origin = "http://127.0.0.1:12345"
        self.session.owner.disconnected = threading.Event()
        self.workspace = ui = Workspace(self.session)
        ui.form.IsDisposed = False
        ui.form.Enabled = ui.form.Visible = True
        ui.form.Hide.side_effect = lambda: setattr(ui.form, "Visible", False)
        ui.restore = Mock(side_effect=lambda: setattr(ui.form, "Visible", True))
        ui.message = Mock()
        ui.tray = Mock()

    def attach(self):
        """Exercise menu wiring and preference loading without WinForms or a polling thread."""
        class Event:
            def __iadd__(self, handler):
                return handler

        class Items(list):
            def Add(self, entry):
                if isinstance(entry, str):
                    entry = SimpleNamespace(Text=entry, Click=Event(), DropDownItems=Items())
                self.append(entry)
                return entry

        ui = self.workspace
        ui.form.FormClosed = Event()
        forms = Mock()
        forms.MenuStrip.return_value.Items = Items()
        forms.ToolStripSeparator.return_value = SimpleNamespace(Text="")
        forms.ToolStripLabel.side_effect = lambda text: SimpleNamespace(Text=text)
        with (patch.dict(sys.modules, {"System.Windows.Forms": forms}),
              patch("workbench.desktop.tray.Tray", return_value=ui.tray),
              patch("workbench.desktop.workspace.threading.Thread")):
            ui.attach()

    def test_first_close_hides_without_writing_preferences(self):
        self.attach()
        ui = self.workspace
        self.assertTrue(ui.buttons["close-hide"].Checked)
        self.assertFalse(ui.buttons["alerts"].Checked)
        ui.handle("close")
        self.assertFalse(ui.form.Visible)
        self.session.confirm.assert_not_called()
        self.session.request_close.assert_not_called()
        self.assertFalse((self.session.directory / "window.json").exists())

    def test_window_menu_keeps_guarded_exit_without_a_tray(self):
        ui = self.workspace
        ui.tray = None
        self.attach()
        self.assertEqual([item.Name for item in ui.menu.Items],
                         ["settings", "members", "permissions", "options", "notices", "diagnostics"])
        options = ui.buttons["options"].DropDownItems
        self.assertIn(ui.buttons["exit"], options)
        self.assertTrue(any("任务继续" in item.Text and "倒计时不会暂停" in item.Text for item in options))
        self.assertTrue(any("右击" in item.Text and "托盘" in item.Text and "退出" in item.Text
                            for item in options))
        ui.buttons["exit"].Click()
        self.session.request_close.assert_called_once()
        self.session.window.destroy.assert_not_called()

    def test_saved_ask_can_cancel(self):
        ui = self.workspace
        Preferences("ask", True).save(self.session.directory)
        self.attach()
        self.assertTrue(ui.buttons["close-ask"].Checked)
        self.assertTrue(ui.buttons["alerts"].Checked)
        choose = Mock(return_value=(None, False))
        with patch.dict(sys.modules, {"workbench.desktop.dialogs": SimpleNamespace(choose_close=choose)}):
            ui.handle("close")
        choose.assert_called_once_with(ui.form)
        ui.form.Hide.assert_not_called()
        self.session.request_close.assert_not_called()

    def test_saved_exit_uses_guard(self):
        ui = self.workspace
        Preferences("exit", True).save(self.session.directory)
        self.attach()
        self.assertTrue(ui.buttons["close-exit"].Checked)
        ui.handle("close")
        ui.form.Hide.assert_not_called()
        self.session.request_close.assert_called_once()
        self.session.window.destroy.assert_not_called()

    def test_hide_rechecks_and_restores_when_icon_disappears(self):
        ui = self.workspace
        Preferences("hide").save(self.session.directory)
        self.attach()
        ui.tray.available.side_effect = [True, True, False]
        ui.handle("close")
        ui.form.Hide.assert_called_once()
        ui.restore.assert_called_once()
        self.session.request_close.assert_not_called()
        self.assertTrue(ui.form.Visible)

    def test_hidden_loss_and_exit_use_existing_guard(self):
        ui = self.workspace
        ui.handle("hide")
        self.assertFalse(ui.form.Visible)
        ui.handle("lost")
        self.assertTrue(ui.form.Visible)
        ui.handle("exit")
        self.session.request_close.assert_called_once()
        self.session.owner.check.assert_not_called()
        self.session.window.destroy.assert_not_called()

    def test_no_tray_no_implicit_exit(self):
        ui = self.workspace
        ui.tray = None
        self.session.confirm.return_value = False
        ui.handle("close")
        ui.form.Hide.assert_not_called()
        self.session.request_close.assert_not_called()
        self.session.confirm.assert_called_once()
        self.workspace.message.assert_not_called()

    def test_privacy_defaults_survive_damaged_preferences(self):
        directory = self.session.directory
        for raw in ['{"alerts":false,"close":"ask","alerts":true}', '['*8000+']'*8000,
                    '{"close": "hide", "alerts": 1}', 'null']:
            path = directory / "window.json"
            path.write_text(raw)
            ui = self.workspace
            with self.assertRaises(ValueError):
                Preferences.read(directory)
            ui.message.reset_mock()
            self.attach()
            self.assertEqual(ui.prefs, Preferences("ask", False))
            self.assertTrue(ui.buttons["close-ask"].Checked)
            self.assertIn("每次询问", ui.message.call_args.args[0])
            self.assertEqual(path.read_text(), raw)

    def test_window_choices_survive_only_successful_writes(self):
        ui = self.workspace
        Preferences("ask").save(self.session.directory)
        self.attach()
        path = self.session.directory / "window.json"
        ui.buttons["close-hide"].Click()
        ui.buttons["alerts"].Click()
        self.assertEqual(Preferences.read(path.parent), Preferences("hide", True))
        self.assertEqual(set(json.loads(path.read_text())), {"close", "alerts"})
        with patch("workbench.desktop.notices.atomic_json", side_effect=OSError):
            ui.handle("close-exit")
        self.assertEqual(Preferences.read(path.parent), ui.prefs)
        self.assertEqual(ui.prefs.close, "hide")
        path.write_text('{"alerts":1,"close":"exit"}')
        with self.assertRaises(ValueError):
            Preferences.read(path.parent)

    def test_confirmation_rechecks_after_user_decision(self):
        for decision in ("cancel", "expired", "exit", "accepted"):
            self.session.owner.notices.reset_mock()
            self.session.owner.notices.side_effect = [True,decision != "expired"]
            def confirm(_):
                if decision == "exit":
                    self.session.done.set()
                return decision != "cancel"
            self.session.done.clear()
            self.session.confirm = confirm
            with patch("workbench.desktop.focus.evaluate", side_effect=["confirm","ok"]) as view:
                self.assertEqual(reveal(self.session,event()),
                                 dict(cancel="cancel", expired="missing", exit="missing", accepted="ok")[decision])
                self.assertEqual(view.call_count, 2 if decision == "accepted" else 1)
                self.assertEqual(self.session.owner.notices.call_count, 2 if decision in ("accepted","expired") else 1)

    def test_old_or_unknown_click_never_selects(self):
        ui = self.workspace
        ui.open_event(event())
        self.session.owner.notices.assert_not_called()
        ui.inbox.receive(dict(events=[event()], gap=False))
        self.session.owner.notices.return_value = False
        finished = threading.Event()
        def dispatch(fn):
            fn()
            finished.set()
        ui._dispatch = dispatch
        with patch("workbench.desktop.focus.evaluate") as select:
            ui.open_event(event())
            self.assertTrue(finished.wait(1))
            self.assertFalse(ui.locating)
            select.assert_not_called()
        self.session.closing.acquire()
        with patch("workbench.desktop.focus.evaluate") as evaluate:
            self.assertEqual(reveal(self.session, event()), "missing")
            evaluate.assert_not_called()
