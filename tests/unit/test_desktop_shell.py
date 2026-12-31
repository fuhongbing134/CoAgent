"""No GUI, model or service necessary for these desktop failure paths."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from workbench.desktop.controller import Controller
from workbench.desktop.navigation import Navigation
from workbench.desktop.profile import Profile, StartupOptions
from workbench.desktop import shell
from workbench.desktop.shell import Session


class StartupWindowTest(unittest.TestCase):
    def fit(self, area, *, size=(1280, 820), minimum=(780, 560), owned=False):
        def native_size(w, h):
            return SimpleNamespace(Width=w, Height=h)

        x, y, w, h = area
        monitor = SimpleNamespace(WorkingArea=SimpleNamespace(X=x, Y=y, Width=w, Height=h))
        forms = SimpleNamespace(Cursor=SimpleNamespace(Position=object()),
                                Screen=SimpleNamespace(FromPoint=Mock(return_value=monitor)),
                                FormStartPosition=SimpleNamespace(Manual="manual"),
                                FormWindowState=SimpleNamespace(Maximized="maximized"))
        form = SimpleNamespace(Size=native_size(*size), MinimumSize=native_size(*minimum),
                               SetBounds=Mock(), WindowState="normal")
        with patch.dict(sys.modules, {"System.Drawing": SimpleNamespace(Size=native_size),
                                      "System.Windows.Forms": forms}):
            shell.fit_startup_window(form, monitor.WorkingArea if owned else None)
        if owned:
            forms.Screen.FromPoint.assert_not_called()
        else:
            forms.Screen.FromPoint.assert_called_once_with(forms.Cursor.Position)
        self.assertEqual(form.StartPosition, "manual")
        self.assertLessEqual(form.MinimumSize.Width, w)
        self.assertLessEqual(form.MinimumSize.Height, h)
        return form

    def test_small_screen_and_scaled_height_use_work_area(self):
        for area, size, minimum, bounds in (
                ((0, 0, 1024, 708), (1280, 820), (780, 560), (0, 0, 1024, 708)),
                ((0, 0, 1366, 708), (1600, 1025), (975, 700), (0, 0, 1366, 708)),
                ((0, 0, 1366, 680), (1600, 1025), (975, 700), (0, 0, 1366, 680)),
                ((0, 0, 1024, 708), (1920, 1230), (1170, 840), (0, 0, 1024, 708)),
                ((0, 40, 1920, 770), (1280, 820), (780, 560), (320, 40, 1280, 770)),
                ((-1000, 0, 960, 1080), (1280, 820), (780, 560), (-1000, 130, 960, 820))):
            with self.subTest(area=area):
                form = self.fit(area, size=size, minimum=minimum)
                form.SetBounds.assert_called_once_with(*bounds)
                self.assertEqual(form.WindowState, "maximized")
                self.assertEqual((form.MinimumSize.Width, form.MinimumSize.Height),
                                 (min(minimum[0], area[2]), min(minimum[1], area[3])))

    def test_center_in_current_work_area_without_scaling_twice(self):
        form = self.fit((-1920, 40, 1920, 1040), size=(1600, 1025), minimum=(975, 700))
        form.SetBounds.assert_called_once_with(-1760, 47, 1600, 1025)
        self.assertEqual(form.WindowState, "normal")
        self.assertEqual((form.MinimumSize.Width, form.MinimumSize.Height), (975, 700))

    def test_owned_settings_fit_the_owners_monitor_without_using_cursor(self):
        form = self.fit((0, 0, 1024, 708), size=(966, 637), owned=True)
        form.SetBounds.assert_called_once_with(29, 35, 966, 637)
        self.assertEqual(form.WindowState, "normal")
        form = self.fit((-1024, 36, 1024, 672), size=(1070, 690), owned=True)
        form.SetBounds.assert_called_once_with(-1024, 36, 1024, 672)
        self.assertEqual(form.WindowState, "maximized")

    def test_exact_fit_stays_normal(self):
        form = self.fit((0, 0, 1280, 820))
        form.SetBounds.assert_called_once_with(0, 0, 1280, 820)
        self.assertEqual(form.WindowState, "normal")


class ExitQuestionTest(unittest.TestCase):
    def setUp(self):
        self.view = Session(Mock(), threading.Event(), None)
        self.form = Mock(IsDisposed=False, Enabled=True)
        self.view.window = SimpleNamespace(native=self.form)
        self.form.Invoke.side_effect = lambda fn: fn()
        self.ui = ui = Mock()
        windows = SimpleNamespace(Forms=ui)
        system = SimpleNamespace(Action=lambda fn: fn, Windows=windows)
        self.enterContext(patch.dict(sys.modules, {
            "System": system, "System.Windows": windows, "System.Windows.Forms": ui}))

    def test_owner_and_default_no_on_ui_thread_only_explicit_yes_exits(self):
        ui = self.ui
        ui.MessageBox.Show.side_effect = [ui.DialogResult.No, ui.DialogResult.Cancel, ui.DialogResult.Yes]
        for result in (False, False, True):
            self.assertIs(self.view._confirm_exit([], False), result)
        self.assertEqual(self.form.Invoke.call_count, 3)
        self.assertEqual(self.form.Activate.call_count, 3)
        ui.MessageBox.Show.assert_called_with(
            self.form, "退出本地工作台？", shell.TITLE, ui.MessageBoxButtons.YesNo,
            ui.MessageBoxIcon.Question, ui.MessageBoxDefaultButton.Button2)

    def test_port_question_is_owned_default_no_and_never_confirms_dispatch_failure(self):
        ui = self.ui
        ui.MessageBox.Show.side_effect = [ui.DialogResult.No, ui.DialogResult.Yes]
        self.assertFalse(self.view._ask_port("confirm"))
        self.assertTrue(self.view._ask_port("confirm"))
        ui.MessageBox.Show.assert_called_with(
            self.form, "confirm", shell.TITLE, ui.MessageBoxButtons.YesNo,
            ui.MessageBoxIcon.Question, ui.MessageBoxDefaultButton.Button2)
        self.form.Invoke.side_effect = OSError()
        with self.assertRaisesRegex(RuntimeError, "未更换端口"):
            self.view._ask_port("confirm")

    def test_unavailable_owner_never_grants_exit(self):
        self.form.Enabled = False
        self.assertFalse(self.view._ask_exit("cancel"))
        self.form.Enabled, self.form.IsDisposed = True, True
        self.assertFalse(self.view._ask_exit("cancel"))
        self.form.IsDisposed = False
        self.view.done.set()
        self.assertFalse(self.view._ask_exit("cancel"))
        self.ui.MessageBox.Show.assert_not_called()

    def test_ui_dispatch_failure_keeps_the_workbench_open(self):
        view = self.view
        view.started.set()
        view.owner.clean = False
        view.owner.process.poll.return_value = None
        view.owner.check.return_value = ([], [])
        view.warn = Mock()
        view.navigation.has_draft = Mock(return_value=False)
        self.form.Invoke.side_effect = RuntimeError("window unavailable")
        view.closing.acquire()
        view._exit()
        self.assertFalse(view.done.is_set())
        self.assertFalse(view.closing.locked())
        view.owner.check.assert_called_once_with()
        view.warn.assert_called_once()

    def test_failed_disconnected_prompt_does_not_retry_or_escape_worker(self):
        view = self.view
        view.started.set()
        view.owner.process.poll.return_value = 1
        view.navigation.visited = True
        view.warn = Mock()
        view.window.destroy = Mock()
        self.form.Invoke.side_effect = RuntimeError("lost handle")
        view.closing.acquire()
        view._exit()
        self.form.Invoke.assert_called_once()
        view.warn.assert_called_once()
        view.owner.check.assert_not_called()
        view.window.destroy.assert_not_called()
        self.assertFalse(view.done.is_set())
        self.assertFalse(view.closing.locked())


class HostTest(unittest.TestCase):
    def setUp(self):
        self.host = host = Mock()
        host.clean = False
        host.process.poll.return_value = None
        host.disconnected = threading.Event()
        self.view = view = Session(host, threading.Event(), None)
        view.window, view._ask_exit, view.warn = Mock(), Mock(), Mock()
        view.started.set()

    def close(self):
        self.view.closing.acquire()
        self.view._exit()

    @patch.dict(sys.modules, System=SimpleNamespace(Action=lambda fn: fn))
    def test_native_startup_status_is_local_and_disposed_on_ready(self):
        view = self.view
        label = view._startup_label = Mock(IsDisposed=False)
        view.window.native.BeginInvoke.side_effect = lambda fn: fn()
        view._startup_status("正在核对原数据库并连接服务…")
        self.assertIn("连接服务", label.Text)
        view.window.evaluate_js.assert_not_called()
        view.window.load_url.assert_not_called()
        self.host.start.assert_not_called()
        view._startup_status()
        label.Dispose.assert_called_once()
        self.assertIsNone(view._startup_label)

    @patch.dict(sys.modules, System=SimpleNamespace(Action=lambda fn: fn))
    def test_startup_updates_after_close_do_not_touch_disposed_window(self):
        view = self.view
        label = view._startup_label = Mock(IsDisposed=False, Text="原提示")
        view._startup_status("迟到状态")
        callback = view.window.native.BeginInvoke.call_args.args[0]
        label.IsDisposed = True
        callback()
        self.assertEqual(label.Text, "原提示")
        view.done.set()
        view._startup_status()
        view.window.native.BeginInvoke.assert_called_once()
        label.Dispose.assert_not_called()

    def test_startup_still_blocks_inline_navigation_before_and_after_home(self):
        nav = self.view.navigation
        for origin in (None, "http://127.0.0.1:9100"):
            nav.origin = origin
            nav.visited = bool(origin)
            args = SimpleNamespace(Uri="data:text/html,local", IsUserInitiated=False, Cancel=False)
            nav._navigate(None, args)
            self.assertTrue(args.Cancel)
            self.assertEqual(nav.visited, bool(origin))

    @patch.dict(sys.modules, System=SimpleNamespace(Action=lambda fn: fn))
    def test_startup_failure_keeps_warning_and_cleanup_if_form_is_closing(self):
        view = self.view
        view._startup_label = Mock(IsDisposed=True)
        view.window.native.BeginInvoke.side_effect = RuntimeError("closed")
        view.navigation.installed = False
        self.host.open_requested = False
        view._work()
        view.warn.assert_called_once()
        self.host.start.assert_not_called()
        view.window.destroy.assert_called_once()

    def test_missing_native_prompt_stops_before_database_open(self):
        view = self.view
        view.native_shell = True
        view.navigation.installed = True
        self.host.open_requested = False
        view._work()
        view.warn.assert_called_once()
        self.assertIn("未打开工作台数据库", view.warn.call_args.args[0])
        self.host.start.assert_not_called()
        self.host.check.assert_not_called()
        view.window.load_url.assert_not_called()
        view.window.destroy.assert_called_once()

    def test_no_business_before_safe_webview(self):
        view = self.view
        view.started.clear()
        self.host.open_requested = False
        view.navigation.installed = False
        view._work()
        self.host.start.assert_not_called()
        self.host.check.assert_not_called()
        view.window.destroy.assert_called_once()
        self.assertTrue(view.failed)

    def test_close_while_webview_failed_and_child_waits_for_open(self):
        self.view.closing.acquire()
        self.view.failed = True
        self.host.open_requested = False
        self.view._cleanup_failed_start()
        self.view._exit()
        self.assertTrue(self.view.done.is_set())
        self.host.check.assert_not_called()
        self.view.window.destroy.assert_called_once()

    @patch.dict(sys.modules, System=SimpleNamespace(Action=lambda fn: fn))
    def test_settings_checkpoint_failed_after_service_stopped(self):
        self.view.navigation.visited = True
        self.view.navigation.has_draft = Mock(return_value=False)
        self.view.window.native.Invoke.side_effect = lambda action: action()

        def check(commit=False):
            if commit:
                self.host.clean = True
                raise OSError("write failed")
            return [], []
        self.host.check.side_effect = check
        self.close()
        self.assertTrue(self.view.failed)
        self.assertTrue(self.view.done.is_set())
        self.assertFalse(self.view.window.native.webview.Enabled)
        self.view.window.destroy.assert_called_once()
        self.view._ask_exit.assert_called_once()
        self.assertIn("服务已退出，但未能更新启动设置", self.view.warn.call_args.args[0])

    @unittest.skipUnless(os.name == "nt", "Windows launch path")
    def test_launch_maintains_checkpoint_on_reopen_and_warns_on_mismatch(self):
        with (tempfile.TemporaryDirectory() as local, patch.dict(os.environ, LOCALAPPDATA=local),
              patch.object(sys, "argv", ["desktop"]), patch.object(shell, "SingleInstance"),
              patch.object(shell.Profile, "load") as load, patch.object(shell, "notify") as notify,
              patch("workbench.desktop.first_run.check_workspace") as check,
              patch("workbench.desktop.first_run.available_port", side_effect=lambda p: p == 8766),
              patch("workbench.desktop.first_run.stage") as stage,
              patch("workbench.desktop.setup.choose") as choose, patch.object(shell, "Session") as session):
            settings = Path(local) / "CoAgent" / "desktop" / "startup.json"
            settings.parent.mkdir(parents=True)
            settings.touch()
            load.return_value = Profile(local, str(Path(local) / "data.db"), 8765, sys.executable,
                                        (1, 2), (1, 3), "checkpoint", StartupOptions(),
                                        version=4, origin="existing")
            session.return_value.run.return_value = 0
            notify.return_value = False
            self.assertEqual(shell.launch(), 0)
            load.assert_called_once_with(settings)
            check.assert_called_once_with(settings.parent, load.return_value)
            stage.assert_not_called()
            session.assert_not_called()
            notify.return_value = True
            self.assertEqual(shell.launch(), 0)
            choose.assert_not_called()
            self.assertEqual(session.call_args.args[-1], settings)
            owner = session.call_args.args[0]
            self.assertEqual(owner.profile.port, 8766)
            stage.assert_called_once_with(settings.parent, owner.profile)
            self.assertIs(owner.opening, stage.return_value)
            load.side_effect = ValueError("changed")
            choose.return_value = None
            shell.launch()
            self.assertIn("重新核对原库、资料与文本历史", notify.call_args.args[0])
            choose.assert_called_once()
            session.assert_called_once()

    def test_failed_start_cleanup_discloses_checkpoint_failure(self):
        self.host.clean = True
        self.host.check.side_effect = [([], []), OSError("write failed")]
        self.view._cleanup_failed_start()
        self.assertIn("服务已退出，但未能更新启动设置", self.view.warn.call_args.args[0])
        self.view.window.destroy.assert_called_once()

    @patch.dict(os.environ, {"AGENT_DOCS_SOURCE_ROOT":""})
    def test_settings_target_only_after_verified_profile_saved(self):
        for failure in (True, False):
            with self.subTest(failure=failure):
                self.host.settings_path = None
                self.host.profile.save.side_effect = OSError("write failed") if failure else None
                self.host.check.return_value = ([], [])
                self.host.start.return_value = "http://127.0.0.1:9876"
                directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
                marker = directory / "deadline-blocked"
                marker.mkdir()
                view = Session(self.host, threading.Event(), directory, "test-settings")
                view.window, view.warn = Mock(), Mock()
                view.navigation.installed = True
                view.connected = view.done.set
                view._work()
                self.host.profile.save.assert_called_with("test-settings")
                self.assertEqual(self.host.settings_path, None if failure else "test-settings")
                self.assertEqual(view.failed, failure)
                self.assertEqual(marker.exists(), failure)
                self.assertEqual(view.window.load_url.called, not failure)

    def test_connection_lost_draft_can_be_copied(self):
        self.host.process.poll.return_value = 1
        self.view.navigation.visited = True
        self.view._ask_exit.side_effect = [False, True]
        self.close()
        self.assertFalse(self.view.done.is_set())
        self.view.window.destroy.assert_not_called()
        self.close()
        self.assertTrue(self.view.done.is_set())
        self.host.check.assert_not_called()

    def test_closing_refuses_wake_and_initialization_cannot_compete(self):
        self.view.started = Mock()
        self.view.started.wait.return_value = False
        self.view.closing.acquire()
        self.assertFalse(self.view.wake())
        self.view._exit()
        self.host.check.assert_not_called()
        self.assertTrue(self.view.wake())
        self.assertTrue(self.view.activate.is_set())

    def test_exit_is_cancelable_and_checks_again(self):
        self.view._ask_exit.side_effect = [False, True]
        self.host.check.side_effect = [([], ["notice"]), ([], []), (["busy"], [])]
        self.close()
        self.close()
        self.assertEqual(self.host.check.call_args_list, [call(), call(), call(commit=True)])
        self.view.window.destroy.assert_not_called()

    def test_clean_exit_only_lists_actual_risks(self):
        self.view._ask_exit.return_value = False
        self.host.check.side_effect = [([], []), ([], ["DeepSeek API 需重新连接。"]), ([], [])]
        self.view.navigation.has_draft = Mock(side_effect=[False, True, None])
        self.close()
        self.view._ask_exit.assert_called_once_with("退出本地工作台？")
        self.close()
        self.assertEqual(self.view._ask_exit.call_args.args[0],
                         "DeepSeek API 需重新连接。\n退出后会丢失未发送的草稿。\n退出本地工作台？")
        self.close()
        self.assertIn("无法核对草稿", self.view._ask_exit.call_args.args[0])
        self.view.window.destroy.assert_not_called()

    @patch.dict(sys.modules, System=SimpleNamespace(Action=lambda fn: fn))
    def test_draft_changes_between_prompt_and_commit(self):
        view = self.view
        view.navigation.visited = True
        view.window.native.Invoke.side_effect = lambda action: action()
        control = view.window.native.webview
        control.Enabled = True
        for late, risk in ((True, "丢失"), (None, "无法核对草稿")):
            with self.subTest(late=late):
                prompts, checks = [], []

                def draft(window):
                    checks.append(control.Enabled)
                    return False if len(checks) == 1 else late

                def confirm(message):
                    prompts.append((control.Enabled, message))
                    return len(prompts) == 1

                view.navigation.has_draft = draft
                view._ask_exit.side_effect = confirm
                self.host.check.return_value = ([], [])
                self.close()
                self.assertEqual(checks, [True, False])
                self.assertEqual(prompts[0], (True, "退出本地工作台？"))
                self.assertFalse(prompts[1][0])
                self.assertIn(risk, prompts[1][1])
                self.assertTrue(control.Enabled)
                self.assertFalse(view.done.is_set())
                self.host.check.assert_called_once_with()
                self.host.check.reset_mock()

    @patch.dict(sys.modules, System=SimpleNamespace(Action=lambda fn: fn))
    def test_input_held_through_commit_and_restored_unless_closed(self):
        view = self.view
        view.navigation.visited = True
        view.navigation.has_draft = Mock(return_value=True)
        view.window.native.Invoke.side_effect = lambda action: action()
        control = view.window.native.webview
        control.Enabled = True
        view._ask_exit.return_value = True
        for result in ((["changed"], []), RuntimeError("check failed"), ([], [])):
            with self.subTest(result=result):
                states = []

                def check(commit=False):
                    states.append((commit, control.Enabled))
                    if commit and isinstance(result, Exception):
                        raise result
                    return result if commit else ([], ["notice"])

                self.host.check.side_effect = check
                self.close()
                self.assertEqual(states, [(False, True), (True, False)])
                self.assertEqual(control.Enabled, result != ([], []))
                self.assertEqual(view.done.is_set(), result == ([], []))
                view._ask_exit.assert_called_once()
                self.assertIn("notice", view._ask_exit.call_args.args[0])
                view._ask_exit.reset_mock()
        view.window.destroy.assert_called_once()

    @patch.dict(os.environ, {"AGENT_TEXT_CHAT":"1", "AGENT_DOCS_SOURCE_ROOT":""})
    def test_connection_timeout_and_normal_start_both_monitor_disconnect(self):
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                view = Session(self.host, threading.Event(), None)
                view.window = Mock()
                view.navigation.visited = view.navigation.installed = True
                self.host.start.return_value = "http://127.0.0.1:9876"
                self.host.api_enabled = not timeout
                self.host.disconnected.clear()
                timeout_shown = threading.Event()

                def connected():
                    if timeout:
                        raise RuntimeError("首页未连接成功")

                def warn(message):
                    if "首页未连接" in message:
                        timeout_shown.set()
                        view.done.wait(3)
                    if "服务已断开" in message:
                        view.done.set()

                view.connected, view.warn = connected, Mock(side_effect=warn)
                view._startup_status = Mock()
                worker = threading.Thread(target=view._work, daemon=True)
                worker.start()
                try:
                    self.assertTrue(view.started.wait(2))
                    if timeout:
                        self.assertTrue(timeout_shown.wait(2))
                    self.host.disconnected.set()
                    worker.join(2)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(view._startup_status.call_args, call(None) if timeout else call())
                    self.assertIsNone(view.navigation.origin)
                    self.assertTrue(view.failed)
                    self.assertFalse(view.navigation.allowed(self.host.start.return_value + "/api"))
                    warnings = [item.args[0] for item in view.warn.call_args_list]
                    self.assertEqual(any("未启用 API" in w for w in warnings), timeout)
                    self.assertEqual(any("首页未连接" in w for w in warnings), timeout)
                    self.assertEqual(sum("服务已断开" in w for w in warnings), 1)
                    self.host.profile.environment.assert_not_called()
                    view.window.destroy.assert_not_called()
                finally:
                    view.done.set()
                    worker.join(2)

    def test_post_handshake_ui_failure_leaves_busy_service_visible(self):
        self.host.check.return_value = (["busy"], [])
        self.view._cleanup_failed_start()
        self.view.window.destroy.assert_not_called()
        self.assertFalse(self.view.done.is_set())
        self.host.check.return_value = ([], [])
        self.view._cleanup_failed_start()
        self.view.window.destroy.assert_called_once()

    @patch.dict(os.environ, {"AGENT_DOCS_SOURCE_ROOT":"", "AGENT_TEXT_CHAT":""})
    def test_disconnect_during_close_revokes_access_before_warning(self):
        view = self.view
        view.navigation.visited = view.navigation.installed = True
        self.host.start.return_value = "http://127.0.0.1:9876"
        self.host.disconnected.set()
        view.closing.acquire()
        ticks = iter((1, 2, 3))

        def wait(delay):
            tick = next(ticks)
            if tick == 2:
                self.assertIsNone(view.navigation.origin)
                view.warn.assert_not_called()
                view.closing.release()
            return tick == 3

        view.done.wait = wait
        view._work()
        view.window.evaluate_js.assert_not_called()
        view.warn.assert_called_once()
        self.assertIn("服务已断开", view.warn.call_args.args[0])

    def test_stale_read_cannot_confirm_next_exit(self):
        owner = Controller(None)
        owner.instance = "mine"
        owner.open_requested = True
        owner._send = Mock()
        def status(seq, busy):
            return dict(instance="mine", seq=seq, op="exit" if seq == 2 else "check", busy=busy, notices=[])
        owner._receive = Mock(side_effect=[RuntimeError("timeout"), status(1, []), status(2, ["busy"]),
                                           status(4, []), dict(status(4, []), instance="other")])
        with self.assertRaises(RuntimeError):
            owner.check()
        self.assertEqual(owner.check(commit=True), (["busy"], []))
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                owner.check()
        self.assertFalse(owner.clean)

    def test_docs_never_replaces_home_or_opens_a_foreign_frame(self):
        confirm = Mock(return_value=True)
        nav = Navigation(confirm)
        nav.origin = "http://127.0.0.1:9876"
        nav.visited = True
        args = Mock(Uri=nav.origin + "/docs")
        nav._navigate(None, args)
        self.assertTrue(args.Cancel)
        confirm.assert_not_called()
        for uri in ("/docs", "/mermaid/frame.html"):
            args.Uri = nav.origin + uri
            nav._frame(None, args)
            self.assertFalse(args.Cancel)
        for uri in ("/", "/api/docs/collection", "/docs?url=other", "@elsewhere/docs"):
            args.Uri = nav.origin + uri
            nav._frame(None, args)
            self.assertTrue(args.Cancel)
        core = Mock(Source=nav.origin + "/")
        nav._loaded(core, None)
        core.ExecuteScriptAsync.assert_called_once()
        nav.origin = None
        nav._loaded(core, None)
        core.ExecuteScriptAsync.assert_called_once()
        nav._frame(None, args)
        self.assertTrue(args.Cancel)

    def test_hidden_form_blocks_only_paint_receipts_and_invalidates_both_edges(self):
        nav = Navigation(Mock())
        nav.origin = "http://127.0.0.1:9876"
        core = Mock(Source=nav.origin + "/")
        nav._loaded(core, None)
        self.assertIn("__coagentHidden = true", core.ExecuteScriptAsync.call_args.args[0])
        args = Mock()
        args.Request.Uri = nav.origin + "/api/messages"
        nav._request(core, args)
        core.Environment.CreateWebResourceResponse.assert_not_called()
        args.Request.Uri = nav.origin + "/api/progress/seen?seq=1"
        nav._request(core, args)
        core.Environment.CreateWebResourceResponse.assert_called_once_with(None, 409, "Hidden", "")
        nav._shown = lambda: True
        nav._sync_visibility(core)
        nav._sync_visibility(core)
        self.assertEqual(core.ExecuteScriptAsync.call_count, 2)
        script = core.ExecuteScriptAsync.call_args.args[0]
        self.assertIn("__coagentHidden = false", script)
        self.assertIn("previewVisibility++", script)
        nav._request(core, args)
        core.Environment.CreateWebResourceResponse.assert_called_once()

    def test_navigation_rejects_reload_and_outside_resources(self):
        nav = Navigation(lambda message: False)
        nav.origin = "http://127.0.0.1:9876"
        args = Mock(Uri=nav.origin + "/", IsUserInitiated=True)
        nav._navigate(None, args)
        self.assertFalse(args.Cancel)
        nav._navigate(None, args)
        self.assertTrue(args.Cancel)
        nav._popup(None, args)
        self.assertTrue(args.Handled)
        sender = Mock()
        args.Request.Uri = "https://example.com/img"
        nav._request(sender, args)
        sender.Environment.CreateWebResourceResponse.assert_called_once_with(None, 403, "Blocked", "")

    @patch.object(os, "startfile", create=True)
    def test_disconnect_blocks_navigation_and_popups_even_during_confirmation(self, startfile):
        origin = "http://127.0.0.1:9876"
        outside = "https://example.invalid/help"
        confirm = Mock(return_value=True)
        nav = Navigation(confirm)
        nav.visited = True

        def disconnect(message):
            nav.origin = None
            return True

        for handler, field in ((nav._navigate, "Cancel"), (nav._popup, "Handled")):
            with self.subTest(handler=handler.__name__):
                for url in (origin + "/", origin + "/docs", outside):
                    args = SimpleNamespace(Uri=url, IsUserInitiated=True)
                    handler(None, args)
                    self.assertTrue(getattr(args, field))
                confirm.assert_not_called()
                startfile.assert_not_called()
                nav.origin = origin
                confirm.side_effect = disconnect
                args = SimpleNamespace(Uri=outside, IsUserInitiated=True)
                handler(None, args)
                confirm.assert_called_once()
                self.assertTrue(getattr(args, field))
                startfile.assert_not_called()
                nav.origin = origin
                confirm.side_effect = None
                handler(None, args)
                startfile.assert_called_once_with(outside)
                startfile.reset_mock()
                confirm.reset_mock()
                nav.origin = None
        nav.origin = origin
        confirm.side_effect = disconnect
        args = SimpleNamespace(Uri=origin + "/", IsUserInitiated=True)
        nav._navigate(None, args)
        self.assertTrue(args.Cancel)
        startfile.assert_not_called()
