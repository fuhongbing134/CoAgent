"""Windows host for the existing CoAgent UI. Control stays out of page scripts."""
from contextlib import ExitStack
import ctypes
import os
from pathlib import Path
import subprocess
import tempfile
import threading

from .activation import SingleInstance, installation_gate
from .controller import Controller, DeadlineBlocked, PortConflict
from .navigation import Navigation
from .profile import Profile
from .readout import fit_startup_window

TITLE = "CoAgent · 本地工作台"


def notify(text, *, question=False):
    # Native fallback stays available even when the rendering engine is missing.
    flags = 0x10000 | (0x124 if question else 0x30)
    return ctypes.windll.user32.MessageBoxW(None, str(text), TITLE, flags) == 6


def _start_service(session, staged):
    """Keep one native window. Each new bind needs a fresh user decision."""
    from .first_run import check_workspace, select_port, stage, verify_stage
    from .upgrade import begin_writes

    failed = set()
    while not session.done.is_set():
        if staged:
            begin_writes(Path(__file__).resolve().parents[2], session.directory)
        if session.done.is_set():
            return None
        owner = session.owner
        try:
            return owner.start()
        except PortConflict:
            failed.add(owner.profile.port)

        if session.done.is_set():
            return None
        session._startup_status("端口无法使用，请确认是否更换。")
        profile = select_port(owner.profile, session._ask_port, failed=failed)
        if session.done.is_set() or profile is None:
            return None

        if staged:
            verify_stage(session.directory, owner.profile, owner.opening)
        else:
            check_workspace(session.directory, profile)
        owner.dispose()
        replacement = Controller(profile)
        if staged:
            replacement.opening = stage(session.directory, profile)
        session.owner = replacement
        session._startup_status("正在核对原数据库并连接服务…")
    return None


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
        self.cancelled = False
        self.title = TITLE
        self.workspace = None
        self._startup_label = None

    def _before_show(self):
        """Keep the initial status outside WebView2. Inline data: pages are blocked."""
        from System.Drawing import Color, ContentAlignment, Font
        from System.Windows.Forms import DockStyle, Label
        self.navigation.attach(self.window)
        form = self.window.native
        fit_startup_window(form)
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

    def _ask_native(self, text):
        """The native form owns the prompt, with No as the default."""
        from System import Action
        import System.Windows.Forms as ui

        form = self.window.native
        approved = False

        def ask():
            nonlocal approved
            if self.done.is_set() or form.IsDisposed or not form.Enabled:
                return
            form.Activate()
            approved = ui.MessageBox.Show(
                form, text, TITLE, ui.MessageBoxButtons.YesNo, ui.MessageBoxIcon.Question,
                ui.MessageBoxDefaultButton.Button2) == ui.DialogResult.Yes

        form.Invoke(Action(ask))
        return approved

    def _ask_port(self, text):
        try:
            return self._ask_native(text)
        except Exception as exc:
            raise RuntimeError("无法显示端口选择，未更换端口。请重新打开工作台。") from exc

    def _ask_exit(self, text):
        try:
            return self._ask_native(text)
        except Exception:
            # The window handle can disappear between checking the service and Invoke.
            # A failed prompt must not retry the same disconnected exit or imply consent.
            self.warn("无法显示退出确认，未确认退出。请核对窗口和后台状态。")
            return False

    def _close_disconnected(self):
        if not self.navigation.visited or self._ask_exit(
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
        return self._ask_exit("\n".join([*reasons, "退出本地工作台？"]))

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
        staged = isinstance(getattr(self.owner, "opening", None), str)
        published = False
        try:
            if not self.window.events.loaded.wait(20) or not self.navigation.installed:
                raise RuntimeError("WebView2 无法完成安全初始化。请核对运行时和桌面组件。")
            if self.done.is_set():
                return
            # pywebview logs before_show exceptions and may still signal loaded.
            if getattr(self, "native_shell", False) and self._startup_label is None:
                raise RuntimeError("启动提示未能显示，未打开工作台数据库。请关闭窗口后重试。")
            self._startup_status("正在核对原数据库并连接服务…")
            origin = _start_service(self, staged)
            if origin is None:
                if not self.done.is_set():
                    self.cancelled = True
                    self.done.set()
                    self.window.destroy()
                return
            self.navigation.origin = origin
            profile = self.owner.profile
            configured = profile.features is not None
            if configured:
                if profile.features.docs_source and not self.owner.docs_enabled:
                    self.warn("本次未启用资料问答，请核对原资料源与运行数据目录。")
                if profile.features.delivery and not self.owner.delivery_enabled:
                    self.warn("本次未启用 GitHub 交付，请核对原工作树、仓库和账号。")
            elif (os.environ.get("AGENT_DOCS_SOURCE_ROOT")
                  and Path(os.environ["AGENT_DOCS_SOURCE_ROOT"]) != Path(profile.project)):
                self.warn("资料源与所选项目不一致。本次未启用资料问答，共享对话可继续使用。")
            if (profile.history if configured else os.environ.get("AGENT_TEXT_CHAT") == "1") and not self.owner.api_enabled:
                if (staged and profile.origin == "managed" and self.save_to and not self.save_to.exists()):
                    raise RuntimeError("本次未能打开独立文本历史，未完成首次启动。请核对历史目录和权限。")
                self.warn("本次未启用 API 对话。请核对文本历史目录、占用情况和工作台设置。")
            if self.save_to and not staged:
                profile.save(self.save_to)
                self._mark_saved()
            if staged and getattr(self, "native_shell", False):
                self._set_input(False)
            self.window.load_url(origin + "/")
            self.connected()
            if self.save_to and staged:
                if self.done.is_set() or self.owner.disconnected.is_set():
                    raise RuntimeError("工作台连接已中断，未确认启动设置。")
                from .first_run import promote
                from .upgrade import complete
                promote(self.directory, profile, self.owner.opening)
                self._mark_saved()
                complete(Path(__file__).resolve().parents[2], self.directory)
                self.owner.publish()
                published = True
            if getattr(self, "native_shell", False):
                self._install_workspace()
                if staged:
                    self._set_input(True)
            self.started.set()
            self._startup_status()
        except Exception as exc:
            # New profiles remain read-only until the child acknowledges publication.
            blocked = staged and not published
            self._startup_status(None if self.navigation.visited and not blocked else "启动未完成，请核对运行状态。")
            if self.done.is_set():
                return
            self.failed = True
            if not self.navigation.visited or blocked:
                self.navigation.origin = None
            message = (str(exc) if isinstance(exc, (ValueError, RuntimeError)) else
                       "启动或连接失败。请检查运行环境、端口和原数据，未自动重试。")
            if isinstance(exc, DeadlineBlocked):
                try:
                    (self.directory / "deadline-blocked").mkdir(exist_ok=True)
                except OSError:
                    message += " 无法记录待处理状态，请用 --settings 打开启动设置。"
            if blocked:
                self._cleanup_failed_start()
                self.warn(message)
            elif self.navigation.origin:
                # A modal timeout warning must not delay revoking a lost service.
                threading.Thread(target=self.warn, args=(message,), daemon=True).start()
            else:
                self.warn(message)
            if not self.navigation.visited and not blocked:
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

    def _mark_saved(self):
        self.owner.settings_path = self.save_to
        try:
            (self.directory / "deadline-blocked").rmdir()
        except OSError:
            pass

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
        return 0 if self.cancelled or (self.owner.clean and not self.failed) else 1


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
            from .first_run import provision, select_port, stage, migrate, check_workspace
            from workbench.documents.common import read_json
            app = Path(__file__).resolve().parents[2]
            packaged = (app / "runtime").is_dir()
            previous = None
            if packaged:
                from .components import ensure_webview
                if not ensure_webview():
                    return 1
                from .upgrade import previous_python
                previous = previous_python(app, directory)
            if settings.exists() and previous:
                from .setup import summary
                from .profile import CheckpointConflict
                reviewed = False
                try:
                    raw = read_json(settings, max_bytes=65536)
                    try:
                        profile = migrate(raw, previous)
                    except CheckpointConflict as exc:
                        profile = migrate(raw, previous, recheck=True)
                        if not notify(str(exc) + "\n\n" + summary(profile)
                                      + "\n\n确认原库状态，使用内置运行环境继续启动？", question=True):
                            return 0
                        reviewed = True
                except (ValueError, RuntimeError, OSError, TypeError):
                    notify("未能核对旧版来源、工作台配置与原库，请保留原件并通过安装程序修复。")
                    return 1
                if raw["version"] < 4 and not reviewed and not notify("升级只更换工作台运行环境。请核对原设置。\n\n" + summary(profile)
                              + "\n\n使用内置运行环境启动？取消后可用安装程序恢复上一版。", question=True):
                    return 0
            elif settings.exists() and not edit and not blocked:
                try:
                    profile = Profile.load(settings)
                except StartupConflict:
                    pass  # The setup form displays the saved values and the conflict.
                except (ValueError, RuntimeError, OSError, RecursionError):
                    notify("启动设置、原库或文件变化，无法确认归属。请重新核对原库、资料与文本历史。原设置暂时保留。")
            if not settings.exists() and not edit and not blocked:
                from .welcome import choose_start
                restore = (directory / "workspace.json").exists()
                if not restore and ((directory / "opening.json").exists()
                                    or (directory.parent / "workspaces").exists()):
                    # A stale candidate is never an authorization to reopen or create.
                    if not notify("上次启动未完成。是否打开启动设置，重新选择已有项目和原数据库？"
                                  "取消会保留现场，不会新建工作台。", question=True):
                        return 0
                    action = "existing"
                else:
                    action = choose_start(wake, restore)
                if not action:
                    return 0
                if action == "new":
                    try:
                        profile = provision(directory, confirm_restore=lambda text: notify(text, question=True))
                        if profile is None:
                            return 0
                    except (ValueError, OSError, RuntimeError):
                        notify("无法核实新建工作台的目录或文件。已保留现场，请核对存储位置和权限。")
                        return 1
            if not profile:
                from .setup import choose
                profile = choose(wake, settings, deadline_conflict=True) if blocked else choose(wake, settings)
                if not profile:
                    return 0
            owner = Controller(profile)
            if isinstance(profile, Profile):
                check_workspace(directory, profile)
                profile = select_port(profile, lambda text: notify(text, question=True))
                if profile is None:
                    return 0
                owner.profile = profile
                if profile.version == 4 or packaged:
                    owner.opening = stage(directory, profile)
            session = Session(owner, wake, directory, settings)
            return session.run()
    except ImportError:
        notify("缺少桌面组件，请检查 pywebview、pythonnet、WinForms 和 WebView2。")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        notify("工作台未正常打开或退出未确认。请检查 WebView2、启动设置与原实例状态。")
    except Exception:
        notify("无法打开桌面窗口，请检查 Windows 图形环境和 WebView2 组件。")
    return 1
