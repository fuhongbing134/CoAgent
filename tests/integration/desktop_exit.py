"""Run directly on Windows with the desktop dependencies. No server or database."""
import ctypes
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import Mock

HTML = """<!doctype html><body><main class="app"><textarea id="message-input"></textarea>
<iframe id="desktop-docs" srcdoc="<textarea id=question></textarea>"></iframe></main>
<script>const collaborationDrafts = new Map(), textChat = null;</script></body>"""


def verify(session):
    from System import Action
    window = session.window
    if not window.events.loaded.wait(15):
        raise TimeoutError("WebView2 fixture did not load")
    handles = []
    window.native.Invoke(Action(lambda: handles.append(window.native.webview.Handle.ToInt64())))

    def enabled():
        return bool(ctypes.windll.user32.IsWindowEnabled(ctypes.c_void_p(handles[0])))

    session.started.set()
    session.navigation.visited = True
    session.warn = Mock()
    for field in ("document.getElementById('message-input')",
                  "document.getElementById('desktop-docs').contentDocument.getElementById('question')"):
        prompts = []

        def confirm(message):
            prompts.append((message, enabled()))
            if len(prompts) == 1:
                window.evaluate_js(field + ".value = 'sample'")
                return True
            return False

        # Model just the native answer. Keep the production exit checks and input freeze.
        session._ask_native = confirm
        session.request_close()
        if not session.closing.acquire(timeout=10):
            raise TimeoutError("Close did not finish")
        session.closing.release()
        session.warn.assert_not_called()
        if (len(prompts) != 2 or prompts[0] != ("退出本地工作台？", True)
                or "丢失未发送的草稿" not in prompts[1][0] or prompts[1][1]):
            raise AssertionError(prompts)
        if not enabled() or window.evaluate_js(field + ".value") != "sample":
            raise AssertionError("Cancellation did not restore the original draft and control")
        window.evaluate_js(field + ".value = ''")
    if session.owner.check.call_count != 2 or session.done.is_set():
        raise AssertionError("Unconfirmed shutdown")


def run(folder):
    from workbench.desktop.shell import Session
    import webview
    owner = Mock(clean=False)
    owner.process.poll.return_value = None
    owner.check.return_value = ([], [])
    session = Session(owner, threading.Event(), folder)
    session.window = webview.create_window("Offline draft check", html=HTML, hidden=True)
    result = []

    def worker():
        try:
            verify(session)
            result.append(None)
        except Exception as exc:
            result.append(exc)
        finally:
            if not session.done.is_set():
                session.window.destroy()

    webview.start(worker, gui="edgechromium", private_mode=True, storage_path=str(folder / "view"))
    if not result:
        raise RuntimeError("WebView2 exited without running the checks")
    if result[0]:
        raise result[0]
    print("PASS WebView2: two live documents, native input disabled on recheck, cancel restored both")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    with tempfile.TemporaryDirectory(prefix="desktop-exit-") as temp:
        root = Path(temp)
        for key in list(os.environ):
            if key.startswith(("WEBVIEW2_", "PYWEBVIEW_", "PYTHONNET_")):
                del os.environ[key]
        for key in ("HOME", "USERPROFILE", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA"):
            os.environ[key] = temp
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
            '--disable-background-networking --host-resolver-rules="MAP * ~NOTFOUND"')
        run(root)
