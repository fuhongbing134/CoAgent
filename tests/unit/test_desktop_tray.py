"""Synthetic Windows Shell responses. No icon, notification, or workbench is opened."""
import ctypes as C
from ctypes import wintypes as W
import importlib.util
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from workbench.desktop import tray


class TrayTest(unittest.TestCase):
    def setUp(self):
        self.callback, self.disposed = Mock(), Mock()
        self.operations = []
        self.denied = set()

        def notify(operation, pointer):
            data = pointer._obj
            self.operations.append((operation, data))
            return operation not in self.denied

        def attach(icon, form):
            icon._hwnd, icon._icon, icon._menu = 100, 200, Mock()
            icon._notify = notify
            icon._resources.callback(self.disposed)

        self.enterContext(patch.object(tray.Tray, "_attach", attach))

    def start(self):
        self.icon = tray.Tray(None, self.callback)
        self.addCleanup(self.icon.close)

    def emit(self, code, uid=1, position=0):
        self.icon._dispatch(0x8001, position, (uid << 16) | code)

    def test_registration_failure_keeps_hide_disabled_and_retries(self):
        self.denied.add(0)  # NIM_ADD
        self.start()
        self.assertFalse(self.icon.available())
        self.assertFalse(self.icon.alert({"kind": "done"}))
        self.denied = {4}  # NIM_SETVERSION
        self.icon._refresh()
        self.assertEqual([op for op, _ in self.operations], [0, 0, 4, 2])
        self.assertFalse(self.icon.available())
        self.denied.clear()
        self.icon._refresh()
        self.assertTrue(self.icon.available())
        self.callback.assert_not_called()

    def test_icon_loss_detected_even_without_restart_message(self):
        self.start()
        self.assertTrue(self.icon.available())
        self.denied = {0, 1}
        self.icon._refresh()
        self.assertFalse(self.icon.available())
        self.icon._refresh()
        self.callback.assert_called_once_with("lost", None)
        self.denied.clear()
        self.icon._refresh()
        self.assertTrue(self.icon.available())

    def test_taskbar_restart_old_events_and_close(self):
        self.start()
        self.icon.alert({"kind": "done"})
        self.icon._dispatch(0xc000, 0, 0)
        self.emit(0x405)  # Old icon.
        self.emit(0x400, 2)
        self.emit(0x401, 2)
        self.emit(0x405, 2)  # Recreated icon has no matching notification.
        self.icon.close()
        self.icon.close()
        self.icon._refresh()
        self.icon._dispatch(0xc000, 0, 0)
        self.emit(0x400, 2)
        self.assertFalse(self.icon.available())
        self.assertEqual(self.callback.call_args_list, [
            call("lost", None), call("show", None), call("show", None), call("notices", None)])
        self.assertEqual([data.uID for op, data in self.operations if op == 2], [1, 2])
        self.disposed.assert_called_once_with()

    def test_shell_denial_is_not_a_delivery_or_a_lost_icon(self):
        self.start()
        original = self.icon._notify

        def deny_info(operation, pointer):
            if pointer._obj.uFlags == 16:
                raise OSError("denied")
            return original(operation, pointer)

        self.icon._notify = deny_info
        self.assertFalse(self.icon.alert({"kind": "question"}))
        self.assertTrue(self.icon.available())
        self.emit(0x405)
        self.callback.assert_called_once_with("notices", None)

    def test_only_category_sent_to_shell_and_ambiguous_click_opens_list(self):
        self.start()
        self.assertFalse(self.icon.alert({"kind": "private content"}))
        for kind in ("question", "done", "failed"):
            event = {"kind": kind, "body": "private content", "id": 777}
            self.assertTrue(self.icon.alert(event))
            self.emit(0x404)  # A timeout cannot disambiguate a later history click.
        submitted = [d for op, d in self.operations if op == 1]
        self.assertEqual([d.szInfo for d in submitted], ["有问题等待你回答", "任务已完成", "任务需要处理"])
        for data in submitted:
            self.assertEqual(data.uFlags, 16)
            self.assertEqual(data.szInfoTitle, "CoAgent")
            self.assertEqual(data.szTip, "")
        self.emit(0x405)
        self.emit(0x405)
        self.assertEqual(self.callback.call_args_list, [call("notices", None)] * 2)

    def test_click_uses_submitted_target_only_once(self):
        self.start()
        event = {"kind": "question", "id": 111}
        self.assertTrue(self.icon.alert(event))
        event["id"] = 222
        self.emit(0x405)
        self.emit(0x405)
        self.assertEqual(self.callback.call_args_list, [
            call("click", {"kind": "question", "id": 111}), call("notices", None)])

    def test_context_menu_supports_negative_monitor_coordinates(self):
        self.start()
        with patch.object(C, "windll", create=True):
            self.emit(0x7b, position=(300 << 16) | 0xff9c)
        self.icon._menu.Show.assert_called_once_with(-100, 300)

    def test_native_setup_failure_releases_partial_resources(self):
        def fail(icon, form):
            icon._resources.callback(self.disposed)
            raise OSError("unavailable")

        with patch.object(tray.Tray, "_attach", fail), self.assertRaises(OSError):
            self.start()
        self.disposed.assert_called_once_with()


@unittest.skipUnless(os.name == "nt" and importlib.util.find_spec("clr"), "needs Windows + pythonnet")
class NativeTrayTest(unittest.TestCase):
    def test_real_hidden_window_and_actions_with_simulated_shell(self):
        import clr
        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        from System.Drawing import SystemIcons

        class HiddenTray(tray.Tray):
            def _attach(self, form):
                super()._attach(form)
                self._notify = lambda operation, pointer: True

        self.assertEqual(C.sizeof(tray._IconData), 976)  # Target is Windows x64.
        form = SimpleNamespace(Icon=SystemIcons.Application, BeginInvoke=lambda fn: fn())
        received = []
        icon = HiddenTray(form, lambda action, event: received.append(action))
        hwnd = W.HWND(icon._hwnd)
        user = C.windll.user32
        try:
            self.assertTrue(user.IsWindow(hwnd))
            for item in icon._menu.Items:
                item.PerformClick()
            icon.alert({"kind": "done"})
            user.SendMessageW(hwnd, 0x8001, 0, 0x10405)
            user.SendMessageW(hwnd, user.RegisterWindowMessageW("TaskbarCreated"), 0, 0)
            self.assertEqual(received, ["show", "notices", "diagnostics", "settings",
                                        "exit", "click", "lost"])
        finally:
            icon.close()
        self.assertFalse(user.IsWindow(hwnd))
        self.assertTrue(icon._menu.IsDisposed)
