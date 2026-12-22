"""Install WebView2 restrictions before any business page loads."""
import os
import threading
from urllib.parse import urlsplit

from .panels import HAS_DRAFT, INSTALL


def external(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme in {"http", "https"} and bool(parts.hostname)
                and not (parts.username or parts.password)
                and not any(c in url for c in '\r\n\t"\\'))
    except ValueError:
        return False


class Navigation:
    def __init__(self, confirm):
        self.origin = None
        self.installed = False
        self.visited = False
        self.confirm = confirm
        self._shown = lambda: False
        self._last_shown = None

    def allowed(self, url):
        origin = self.origin
        return bool(origin and url.startswith(origin + "/"))

    def _outside(self, url, args):
        origin = self.origin
        if origin and not url.startswith(origin + "/") and args.IsUserInitiated and external(url):
            if self.confirm("使用系统浏览器打开外部网页？\n" + urlsplit(url).hostname) and self.origin == origin:
                os.startfile(url)

    def _navigate(self, sender, args):
        url = str(args.Uri)
        if url == "about:blank" and not self.visited:
            return
        args.Cancel = True
        origin = self.origin
        if not origin:
            return
        # /docs is a retained frame. It must never replace the chat document.
        if url != origin + "/":
            self._outside(url, args)
            return
        if self.visited and not self.confirm("刷新会丢失两个页面的未发送草稿。如已连接 DeepSeek API，需重新连接。继续刷新吗？"):
            return
        if self.origin != origin:
            return
        self.visited = True
        args.Cancel = False

    def _frame(self, sender, args):
        url = str(args.Uri)
        origin = self.origin
        args.Cancel = not (origin and url in (origin + "/docs", origin + "/mermaid/frame.html"))

    def _loaded(self, sender, args):
        origin = self.origin
        if origin and str(sender.Source) == origin + "/":
            self._sync_visibility(sender, loaded=True)

    def _sync_visibility(self, core, *, loaded=False):
        # A hidden WinForms parent can leave document.visibilityState visible.
        # Invalidate pending paint callbacks on both edges, even on fast restore.
        shown = self._shown()
        if not loaded and shown == self._last_shown:
            return
        paused = "false" if shown else "true"
        script = (f"globalThis.__coagentHidden = {paused};"
                  "if (typeof previewVisibility !== 'undefined') previewVisibility++;\n")
        core.ExecuteScriptAsync(script + (INSTALL if loaded else ""))
        self._last_shown = shown

    def has_draft(self, window):
        """Bound the wait on the exit worker. A dead renderer means unknown."""
        if not self.visited:
            return False
        try:
            from System import Action
            started = threading.Event()
            jobs = []

            def query():
                try:
                    jobs.append(window.native.webview.CoreWebView2.ExecuteScriptAsync(HAS_DRAFT))
                except Exception:
                    pass
                finally:
                    started.set()

            window.native.BeginInvoke(Action(query))
            if started.wait(1) and jobs and jobs[0].Wait(1000):
                return {"true": True, "false": False}.get(str(jobs[0].Result))
        except Exception:
            pass
        return None

    def _popup(self, sender, args):
        args.Handled = True
        self._outside(str(args.Uri), args)

    def _request(self, sender, args):
        url = str(args.Request.Uri)
        if not self.allowed(url):
            args.Response = sender.Environment.CreateWebResourceResponse(None, 403, "Blocked", "")
        elif urlsplit(url).path == "/api/progress/seen" and not self._shown():
            # Authoritative guard even if a paint callback races the script above.
            args.Response = sender.Environment.CreateWebResourceResponse(None, 409, "Hidden", "")

    def attach(self, window):
        from System.Windows.Forms import FormWindowState
        form = window.native
        control = form.webview
        self._shown = lambda: (form.Visible and not form.IsDisposed and
                               form.WindowState != FormWindowState.Minimized)
        control.NavigationStarting += self._navigate

        def ready(sender, args):
            if not args.IsSuccess:
                return
            core = sender.CoreWebView2
            # pywebview normally forwards popups without consulting our policy.
            core.NewWindowRequested -= window.native.browser.on_new_window_request
            core.NewWindowRequested += self._popup
            core.FrameNavigationStarting += self._frame
            core.DOMContentLoaded += self._loaded
            core.WebResourceRequested += self._request
            def changed(*_):
                if self.origin and not form.IsDisposed:
                    try:
                        self._sync_visibility(core)
                    except Exception:
                        self._last_shown = None  # The native request guard stays in force.
            form.VisibleChanged += changed
            form.Resize += changed
            core.Settings.AreHostObjectsAllowed = False
            self.installed = True

        control.CoreWebView2InitializationCompleted += ready
