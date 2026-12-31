"""Own the native window controls. No privileged action is callable from a web page."""
from dataclasses import replace
import threading

from .notices import CLOSE, Notices, Preferences


class Workspace:
    def __init__(self, session):
        self.session = session
        self.form = session.window.native
        self.tray = None
        self.inbox = Notices()
        self.buttons = {}
        self.handling = False
        self.locating = False
        self.diagnosing = threading.Lock()
        self.prefs = Preferences()

    def attach(self):
        from System.Windows.Forms import MenuStrip, ToolStripLabel, ToolStripSeparator
        from .tray import Tray
        self.form.FormClosed += self.close
        bar = self.menu = MenuStrip()

        def item(name, label, parent=bar):
            button = parent.Items.Add(label) if parent is bar else parent.DropDownItems.Add(label)
            button.Name = name
            button.Click += lambda *_: self.handle(name)
            self.buttons[name] = button
            return button

        item("settings", "启动设置")
        item("members", "Agent 管理")
        item("permissions", "项目权限控制")
        choices = item("options", "窗口与提醒")
        for key, label in CLOSE.items():
            item("close-" + key, "点 × 时" + label, choices)
        choices.DropDownItems.Add(ToolStripSeparator())
        item("alerts", "后台系统通知", choices)
        choices.DropDownItems.Add(ToolStripSeparator())
        for note in ("隐藏后任务继续，回答倒计时不会暂停。", "右击系统托盘中的 CoAgent 图标可退出。"):
            choices.DropDownItems.Add(ToolStripLabel(note))
        choices.DropDownItems.Add(ToolStripSeparator())
        item("exit", "退出工作台", choices)
        item("notices", "通知")
        item("diagnostics", "运行状态与诊断")
        self.form.Controls.Add(bar)
        bar.SendToBack()  # Reserve the top band before the WebView fills the rest.
        self.form.MainMenuStrip = bar
        try:
            self.tray = Tray(self.form, self.handle)
        except Exception:
            self.tray = None
        try:
            self.prefs = Preferences.read(self.session.directory)
        except ValueError as exc:
            self.prefs = Preferences(close="ask")
            self.message(str(exc))
        self.update_badge()
        self._preferences()
        threading.Thread(target=self._poll, daemon=True).start()

    def message(self, text):
        from System.Windows.Forms import MessageBox
        MessageBox.Show(self.form, text, "CoAgent")

    def _preferences(self):
        for key in CLOSE:
            self.buttons["close-" + key].Checked = self.prefs.close == key
        self.buttons["alerts"].Checked = self.prefs.alerts

    def save(self, **changes):
        candidate = replace(self.prefs, **changes)
        try:
            candidate.save(self.session.directory)
        except (OSError, ValueError):
            self.message("窗口设置未保存，保留原选择。请检查本机配置目录。")
            return
        self.prefs = candidate
        self._preferences()

    def update_badge(self):
        text = "通知"
        if self.inbox.unread:
            text += f" ({self.inbox.unread})"
        if self.inbox.gap:
            text += " · 可能遗漏"
        self.buttons["notices"].Text = text

    def connected(self):
        return (not self.session.done.is_set() and not self.session.owner.disconnected.is_set()
                and self.session.navigation.origin is not None)

    def can_hide(self):
        return bool(self.connected() and self.tray and self.tray.available())

    def restore(self):
        from System.Windows.Forms import FormWindowState
        self.form.Show()
        if self.form.WindowState == FormWindowState.Minimized:
            self.form.WindowState = FormWindowState.Normal
        self.form.Activate()

    def hide(self):
        if self.can_hide():
            self.form.Hide()
            if self.can_hide():
                return
        self.restore()
        self.message("托盘或服务不可用。窗口已保留，可最小化到任务栏。")

    def _choose(self):
        if not self.connected():
            return "exit"
        if self.prefs.close == "exit":
            return "exit"
        if not self.can_hide():
            if self.session.confirm("暂时无法隐藏到托盘。是否改为请求退出？取消可保留窗口。"):
                return "exit"
            return None
        if self.prefs.close == "hide":
            return "hide"
        from .dialogs import choose_close
        action, remember = choose_close(self.form)
        if action and remember:
            self.save(close=action)
        return action

    def handle(self, action, event=None):
        """Only the UI thread mutates visible state, including Shell callbacks."""
        if self.session.done.is_set() or self.form.IsDisposed:
            return
        if action == "lost":
            if not self.form.Visible:
                self.restore()
            return
        if (action == "options" or self.handling or self.session.closing.locked() or not self.form.Enabled
                or (self.locating and action not in ("show", "exit", "close"))):
            return
        self.handling = True
        try:
            if action != "hide" and not self.form.Visible:
                self.restore()
            editor = getattr(self.session, "settings_window", None)
            if editor is not None and not editor.IsDisposed:
                editor.Activate()
                return
            if action == "show":
                self.restore()
                return
            if action == "close":
                action = self._choose()
            if action == "exit":
                self.restore()
                self.session.request_close()
            elif action == "hide":
                self.hide()
            elif action in ("members", "permissions"):
                if not self.connected():
                    self.message("尚未连接工作台，暂时不能管理成员。")
                    return
                from .member_ui import show_members, show_policy
                from .members import MemberStore
                owner = self.session.owner

                def changed():
                    if owner.refresh_members():
                        return False
                    return True

                store = MemberStore(self.session.directory, owner.profile, publish=owner.publish_member)
                if not changed():
                    self.message("服务尚未确认最新设置。任务结束后请重新打开菜单核对。")
                if action == "permissions":
                    show_policy(self.form, store, changed)
                else:
                    show_members(self.form, store, busy=owner.member_busy, changed=changed)
            elif action == "settings":
                from .settings_ui import show_settings
                if self.connected():
                    show_settings(self.session)
                else:
                    self.message("服务已断开。本次不修改启动设置，请核对运行状态。")
            elif action == "diagnostics":
                from .dialogs import show_status
                show_status(self)
            elif action in ("notices", "click"):
                from .dialogs import show_inbox
                self.restore()
                if action == "notices":
                    event = show_inbox(self)
                if event:
                    self.open_event(event)
            elif action == "alerts":
                self.save(alerts=not self.prefs.alerts)
            elif action and action.startswith("close-"):
                self.save(close=action[6:])
        except Exception:
            self.restore()
            self.message("未能完成窗口操作，已保留工作台。请检查运行状态。")
        finally:
            self.handling = False

    def _dispatch(self, fn):
        from System import Action
        try:
            def apply():
                if not self.session.done.is_set() and not self.form.IsDisposed:
                    fn()
            self.form.BeginInvoke(Action(apply))
        except Exception:
            pass  # The form may have been destroyed during a background read.

    def _poll(self):
        from System import Action

        def deliver(packet):
            self.form.Invoke(Action(lambda: self.receive(packet)))

        while self.connected() and not self.session.done.wait(1.5):
            if not self.connected() or self.session.closing.locked():
                continue
            try:
                self.session.owner.notices(deliver=deliver)
            except Exception:
                self._dispatch(lambda: self.receive({"gap": True, "events": []}))

    def receive(self, packet):
        from System.Windows.Forms import Form, FormWindowState
        background = (not self.form.Visible or self.form.WindowState == FormWindowState.Minimized
                      or Form.ActiveForm is None)
        alert = None
        if self.prefs.alerts and background and self.connected() and not self.session.closing.locked():
            alert = self.tray.alert if self.tray else lambda _: False
        self.inbox.receive(packet, alert)
        self.update_badge()

    def open_event(self, event):
        if self.locating:
            return
        if not self.connected() or not any(previous == event for previous, _ in self.inbox.rows):
            self.message("提醒已过期或服务已断开，请直接核对会话。")
            return
        self.locating = True

        def locate():
            result = "missing"
            try:
                from .focus import reveal
                result = reveal(self.session, event)
            except Exception:
                pass
            self._dispatch(lambda: self._located(result))
        threading.Thread(target=locate, daemon=True).start()

    def _located(self, result):
        self.locating = False
        if result not in ("ok", "cancel") and not self.session.closing.locked():
            self.restore()
            self.message({"busy": "请先处理当前对话框或等待发送结束。",
                          "draft": "当前输入框有未发送的草稿。请先保留或清空草稿，再前往其他会话。"}
                         .get(result, "目标已变化或无法定位。请在工作台核对最新状态，未代你执行操作。"))

    def close(self, *_):
        if self.tray:
            self.tray.close()
