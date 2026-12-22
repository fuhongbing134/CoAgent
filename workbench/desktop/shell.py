"""Windows host for the existing CoAgent UI. Control stays out of page scripts."""
from contextlib import ExitStack
import ctypes
import os
from pathlib import Path
import subprocess
import tempfile
import threading

from .activation import SingleInstance, installation_gate
from .controller import Controller, DeadlineBlocked
from .navigation import Navigation
from .profile import Profile

TITLE = "CoAgent · 本地工作台"


def notify(text, *, question=False):
    # Native fallback stays available even when the rendering engine is missing.
    flags = 0x10000 | (0x124 if question else 0x30)
    return ctypes.windll.user32.MessageBoxW(None, str(text), TITLE, flags) == 6


class Session:
    def __init__(self, controller, activate, directory, save_to=None):
        self.owner = controller
        self.activate = activate
        self.directory = directory
        self.save_to = save_to
        self.navigation = Navigation(self.confirm)
        self.closing = threading.Lock()
        self.done = threading.Event()
        self.started = threading.Event()
        self.failed = False
        self.title = TITLE
        self.workspace = None
        self._startup_label = None

    def _before_show(self):
        """Keep the initial status outside WebView2. Inline data: pages are blocked."""
        from System.Drawing import Color, ContentAlignment, Font
        from System.Windows.Forms import DockStyle, Label
        self.navigation.attach(self.window)
        form = self.window.native
        label = Label()
        label.Dock = DockStyle.Fill
        label.BackColor = Color.FromArgb(16, 19, 23)
        label.ForeColor = Color.FromArgb(223, 234, 248)
        label.TextAlign = ContentAlignment.MiddleCenter
        label.Text = "CoAgent\n\n正在启动本地工作台…"
        font = Font("Microsoft YaHei UI", 15.0)
        label.Font = font
        label.Disposed += lambda *_: font.Dispose()
        form.Controls.Add(label)
        label.BringToFront()
        self._startup_label = label

    def _startup_status(self, message=None):
        label = self._startup_label
        if label is None or self.done.is_set():
            return
        from System import Action

        def update():
            if label.IsDisposed:
                return
            if message:
                label.Text = "CoAgent\n\n" + message
            else:
                label.Dispose()
                self._startup_label = None

        try:
            self.window.native.BeginInvoke(Action(update))
        except Exception:
            # The form also disposes its children if closed during startup.
            # A failed display update must not interrupt error reporting or shutdown.
            return

    def _close_window(self):
        if self.done.is_set() or self.workspace is None:
            return self.request_close()
        self.workspace._dispatch(lambda: self.workspace.handle("close"))
        return False

    def _install_workspace(self):
        from System import Action
        from .workspace import Workspace

        def install():
            if not self.done.is_set():
                ui = Workspace(self)
                ui.attach()
                self.workspace = ui

        self.window.native.Invoke(Action(install))

    def confirm(self, text):
        return notify(text, question=True)

    def warn(self, text):
        notify(text)

    def wake(self):
        if self.done.is_set() or self.closing.locked():
            return False
        self.activate.set()
        return True

    def _close_disconnected(self):
        if not self.navigation.visited or self.confirm(
                "本地服务已断开，任务状态需另行核实。关闭会丢失未发送草稿，是否关闭窗口？"):
            self.done.set()

    def request_close(self):
        if self.done.is_set():
            return True
        if self.closing.acquire(blocking=False):
            threading.Thread(target=self._exit, daemon=True).start()
        return False

    def _confirm_exit(self, notices, draft):
        reasons = list(notices)
        if draft:
            reasons.append("退出后会丢失未发送的草稿。")
        elif draft is None:
            reasons.append("无法核对草稿。退出会丢失未发送的内容，请先确认是否需要保留。")
        return self.confirm("\n".join([*reasons, "退出本地工作台？"]))

    def _set_input(self, enabled):
        # The native control covers both documents, including a loading frame.
        # Invoke returns only after the UI thread applies the change.
        from System import Action
        native = self.window.native
        native.Invoke(Action(lambda: setattr(native.webview, "Enabled", enabled)))

    def _commit_exit(self, draft):
        freeze = self.navigation.visited or self.navigation.origin is not None
        try:
            if freeze:
                self._set_input(False)
            latest = self.navigation.has_draft(self.window)
            if latest is not False and latest is not draft:
                if not self._confirm_exit([], latest):
                    return
            busy, _ = self.owner.check(commit=True)
            if not busy:
                self.done.set()
                return
        finally:
            if freeze and not self.done.is_set() and not self.owner.clean:
                self._set_input(True)
        self.warn("状态已变化，本次未退出。\n" + "\n".join(busy))

    def _settings_failed_after_exit(self):
        self.failed = True
        self.navigation.origin = None
        self.warn("服务已退出，但未能更新启动设置。下次打开请重新核对原库及历史。")

    def _exit(self):
        try:
            if not self.started.wait(1):
                self.warn("正在确认启动状态，请稍候再退出。")
                return
            if self.failed and not self.owner.open_requested and not self.navigation.visited:
                # A close requested during startup may own the cleanup lock.
                # The preflight child still waits for open or EOF, never status.
                self.done.set()
            elif not self.owner.process or self.owner.process.poll() is not None:
                self.failed = True
                self.navigation.origin = None
                self._close_disconnected()
            else:
                busy, notices = self.owner.check()
                if busy:
                    self.warn("工作台仍有任务，请先等待或在原页面处理。\n" + "\n".join(busy))
                    return
                draft = self.navigation.has_draft(self.window)
                if self._confirm_exit(notices, draft):
                    self._commit_exit(draft)
        except Exception:
            if self.owner.clean:
                self._settings_failed_after_exit()
                self.done.set()
                return
            self.warn("退出尚未确认。请核对后台状态，不要重复启动或重发请求。")
            if self.owner.process and self.owner.process.poll() is not None:
                self.failed = True
                self.navigation.origin = None
                self._close_disconnected()
        finally:
            if self.done.is_set():
                self.window.destroy()
            self.closing.release()

    def _activate(self):
        if self.activate.is_set():
            self.activate.clear()
            from System import Action
            from System.Windows.Forms import FormWindowState
            native = self.window.native

            def show():
                if self.done.is_set() or native.IsDisposed:
                    return
                native.Show()
                if native.WindowState == FormWindowState.Minimized:
                    native.WindowState = FormWindowState.Normal
                native.Activate()
                if not native.ContainsFocus:
                    ctypes.windll.user32.FlashWindow(ctypes.c_void_p(native.Handle.ToInt64()), True)

            native.BeginInvoke(Action(show))

    def _work(self):
        try:
            if not self.window.events.loaded.wait(20) or not self.navigation.installed:
                raise RuntimeError("WebView2 无法完成安全初始化。请核对运行时和桌面组件。")
            if self.done.is_set():
                return
            # pywebview logs before_show exceptions and may still signal loaded.
            if getattr(self, "native_shell", False) and self._startup_label is None:
                raise RuntimeError("启动提示未能显示，未打开工作台数据库。请关闭窗口后重试。")
            self._startup_status("正在核对原数据库并连接服务…")
            origin = self.owner.start()
            self.navigation.origin = origin
            if self.save_to:
                self.owner.profile.save(self.save_to)
                self.owner.settings_path = self.save_to
                try:
                    (self.directory / "deadline-blocked").rmdir()
                except OSError:
                    pass
            profile = self.owner.profile
            configured = profile.version == 3
            if configured:
                if profile.features.docs_source and not self.owner.docs_enabled:
                    self.warn("本次未启用资料问答，请核对原资料源与运行数据目录。")
                if profile.features.delivery and not self.owner.delivery_enabled:
                    self.warn("本次未启用 GitHub 交付，请核对原工作树、仓库和账号。")
            elif (os.environ.get("AGENT_DOCS_SOURCE_ROOT")
                  and Path(os.environ["AGENT_DOCS_SOURCE_ROOT"]) != Path(profile.project)):
                self.warn("资料源与所选项目不一致。本次未启用资料问答，共享对话可继续使用。")
            if (profile.history if configured else os.environ.get("AGENT_TEXT_CHAT") == "1") and not self.owner.api_enabled:
                self.warn("本次未启用 API 对话。请核对文本历史目录、占用情况和工作台设置。")
            self.window.load_url(origin + "/")
            if getattr(self, "native_shell", False):
                self._install_workspace()
            self.started.set()
            self.connected()
            self._startup_status()
        except Exception as exc:
            # Leave a loaded workbench accessible after a connection timeout.
            self._startup_status(None if self.navigation.visited else "启动未完成，请核对运行状态。")
            if self.done.is_set():
                return
            self.failed = True
            if not self.navigation.visited:
                self.navigation.origin = None
            message = (str(exc) if isinstance(exc, (ValueError, RuntimeError)) else
                       "启动或连接失败。请检查运行环境、端口和原数据，未自动重试。")
            if isinstance(exc, DeadlineBlocked):
                try:
                    (self.directory / "deadline-blocked").mkdir(exist_ok=True)
                except OSError:
                    message += " 无法记录待处理状态，请用 --settings 打开启动设置。"
            if self.navigation.origin:
                # A modal timeout warning must not delay revoking a lost service.
                threading.Thread(target=self.warn, args=(message,), daemon=True).start()
            else:
                self.warn(message)
            if not self.navigation.visited:
                self._cleanup_failed_start()
            self.started.set()
        lost = False
        while not self.done.wait(.2):
            if self.navigation.origin and self.owner.disconnected.is_set():
                self.navigation.origin = None
                lost = True
            if lost and not self.closing.locked():
                lost = False
                self.failed = True
                if self.workspace:
                    self.activate.set()
                    self._activate()
                self.warn("服务已断开。请复制草稿并核对上次任务状态，不会自动重发。")
            self._activate()

    def connected(self):
        """Verify the page actually read the backend, beyond the startup handshake."""
        import time
        for _ in range(150):
            if self.done.is_set() or self.owner.disconnected.is_set():
                return
            if self.window.evaluate_js("!!document.querySelector('#status.connected')"):
                return
            time.sleep(.1)
        raise RuntimeError("服务已启动，但首页未连接成功。请核对启动状态。")

    def _cleanup_failed_start(self):
        if self.closing.locked():
            return
        try:
            if not self.owner.open_requested:
                # The preparatory process is waiting on stdin, with no service.
                pass
            elif self.owner.instance and not self.owner.disconnected.is_set():
                busy, notices = self.owner.check()
                if busy or notices or self.owner.check(commit=True)[0]:
                    self.warn("后台仍有待处理事项。关闭窗口前请再次核对。\n" + "\n".join(busy + notices))
                    return
            elif self.owner.process and not self.owner.disconnected.wait(3):
                self.warn("服务归属未确认，保留状态窗口。请勿重复启动。")
                return
        except Exception:
            if not self.owner.clean:
                self.warn("启动未完成，后台退出尚未确认。")
                return
            self._settings_failed_after_exit()
        self.done.set()
        self.window.destroy()

    def run(self):
        for key in list(os.environ):
            if key.startswith(("WEBVIEW2_", "PYWEBVIEW_", "PYTHONNET_")):
                del os.environ[key]
        import webview
        webview.settings.update(ALLOW_DOWNLOADS=False, ALLOW_FILE_URLS=False,
                                OPEN_EXTERNAL_LINKS_IN_BROWSER=False)
        self.window = win = webview.create_window(self.title, width=1280, height=820,
                                                 min_size=(780, 560), background_color="#101317",
                                                 text_select=True)
        win.events.initialized += lambda renderer: renderer == "edgechromium"
        win.events.before_show += self._before_show
        self.native_shell = True
        win.events.closing += self._close_window
        win.events.closed += self.done.set
        self.directory.mkdir(parents=True, exist_ok=True)
        profile = tempfile.mkdtemp(prefix="view-", dir=self.directory)
        try:
            self.owner.prepare()
            webview.start(self._work, gui="edgechromium", private_mode=True, storage_path=profile,
                          icon=str(Path(__file__).with_name("coagent.ico")))
            if not self.started.is_set() and not self.done.is_set():
                raise RuntimeError("未能初始化 WebView2。")
        finally:
            self.done.set()
            self.navigation.origin = None
            self.owner.dispose()
        return 0 if self.owner.clean and not self.failed else 1


def launch():
    if os.name != "nt":
        raise SystemExit("CoAgent Desktop requires Windows.")
    try:
        for key in list(os.environ):
            if key.startswith(("WEBVIEW2_", "PYWEBVIEW_", "PYTHONNET_")):
                del os.environ[key]
        directory = Path(os.environ["LOCALAPPDATA"]) / "CoAgent" / "desktop"
        if not directory.is_absolute():
            raise ValueError("本机应用配置目录不可用。")
        settings = directory / "startup.json"
        wake = threading.Event()
        with SingleInstance("CoAgentDesktop") as instance, ExitStack() as guards:
            if not instance.primary:
                if instance.activate(timeout=5):
                    return 0
                notify("已有窗口正在退出或尚未响应，请检查原窗口。未启动第二个工作台。")
                return 1
            try:
                guards.enter_context(installation_gate(Path(__file__).resolve().parents[3]))
            except (ValueError, OSError):
                notify("安装目录正在使用或无法核实。请检查其他 Windows 会话和更新窗口。")
                return 1
            session = None
            instance.listen(lambda: session.wake() if session else wake.set() or True)
            import sys
            from .profile import StartupConflict
            blocked = (directory / "deadline-blocked").is_dir()
            edit = "--settings" in sys.argv[1:]
            profile = None
            if settings.exists() and not edit and not blocked:
                try:
                    profile = Profile.load(settings)
                except StartupConflict:
                    pass  # The setup form displays the saved values and the conflict.
                except (ValueError, RuntimeError, OSError, RecursionError):
                    notify("启动设置、原库或文件变化，无法确认归属。请重新核对原库、资料与文本历史。原设置暂时保留。")
            if not profile:
                from .setup import choose
                profile = choose(wake, settings, deadline_conflict=True) if blocked else choose(wake, settings)
                if not profile:
                    return 0
            session = Session(Controller(profile), wake, directory, settings)
            return session.run()
    except ImportError:
        notify("缺少桌面组件，请检查 pywebview、pythonnet、WinForms 和 WebView2。")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        notify("工作台未正常打开或退出未确认。请检查 WebView2、启动设置与原实例状态。")
    except Exception:
        notify("无法打开桌面窗口，请检查 Windows 图形环境和 WebView2 组件。")
    return 1
