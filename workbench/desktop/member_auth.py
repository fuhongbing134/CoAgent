"""Official program entry points. Never import an ambient model key or a user's CLI home."""
from contextlib import contextmanager
from contextvars import ContextVar
import ctypes
from pathlib import Path
import json
import os
import secrets
import tempfile
import re
import subprocess
import threading
import time
from urllib.parse import urlsplit

from workbench.documents.common import atomic_json, checked_path, digest, read_json
from workbench.execution.managed_process import ManagedProcess
from .diagnostics import _folder, _FORMATS
from .existing import identity
from .member_packages import DEEPSEEK, MemberError, RELEASES


_CLI = {"codex": "CODEX_HOME", "grok": "GROK_HOME", DEEPSEEK: "DSH_HOME"}
_CONFIG = {
    "codex": """cli_auth_credentials_store = "file"
check_for_update_on_startup = false
web_search = "disabled"
[analytics]
enabled = false
[feedback]
enabled = false
[features]
shell_snapshot = false
multi_agent = false
hooks = false
plugins = false
apps = false
browser_use = false
computer_use = false
daemon_auto_start = false
unbounded_connection_retries = false
""",
    "grok": """[cli]
auto_update=false
[features]
telemetry=false
feedback=false
""",
}


def check_home(agent, home):
    # 0.3.0-rc.2 expands one native module into a 143-unit cache suffix and
    # includes the full cwd again in a session file with a ~92-unit suffix.
    if agent == DEEPSEEK and len(os.fspath(home).encode("utf-16-le")) // 2 > 80:
        raise MemberError("DeepSeek 专用目录太长，可能无法加载依赖或保留会话。请改用较短的本地用户数据路径。")


def environment(agent, home):
    """Allowlist rather than mutating process-global settings. home is one login generation."""
    root = checked_path(home)
    windows = _folder(0x24)
    system = windows / "System32"
    paths = {
        "HOME": root, "USERPROFILE": root, "APPDATA": root / "Roaming",
        "LOCALAPPDATA": root / "Local", "TEMP": root / "tmp", "TMP": root / "tmp",
        "TMPDIR": root / "tmp", "XDG_CONFIG_HOME": root / "cfg",
        "XDG_DATA_HOME": root / "data", "XDG_CACHE_HOME": root / "cache",
        _CLI[agent]: root / "client",
    }
    if agent == DEEPSEEK:
        paths.update(DSH_RESOURCE_CACHE=root / "resources", DSH_AGENTS_HOME=root / "agents")
    for directory in set(paths.values()):
        checked_path(directory).mkdir(exist_ok=True)
    env = {key: str(value) for key, value in paths.items()}
    env.update(SYSTEMROOT=str(windows), WINDIR=str(windows), SYSTEMDRIVE=windows.drive,
               PATH=os.pathsep.join(map(str, (system, windows, system / "WindowsPowerShell/v1.0"))),
               COMSPEC=str(system / "cmd.exe"), PATHEXT=".EXE;.COM;.CMD;.BAT",
               HOMEDRIVE=root.drive, HOMEPATH=str(root)[2:], OS="Windows_NT",
               PROCESSOR_ARCHITECTURE="AMD64", USERDOMAIN="LOCAL", USERNAME="CoAgent",
               LANG="en_US.UTF-8", NO_COLOR="1", DO_NOT_TRACK="1",
               GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               DSH_TELEMETRY_DISABLED="1", GROK_DISABLE_AUTOUPDATER="1")
    return env


# Bound to the caller holding the project's per-agent identity lock. A durable
# marker must precede launch: a crash can skip both finally and process.wait.
_pending = ContextVar("member_management_exit", default=None)


def _boot():
    # Windows x64 SYSTEM_BOOT_ENVIRONMENT_INFORMATION. Do not infer a reboot
    # from process IDs, wall time or a new service instance.
    try:
        data = ctypes.create_string_buffer(32)
        used = ctypes.c_ulong()
        query = ctypes.WinDLL("ntdll").NtQuerySystemInformation
        if (query(90, ctypes.byref(data), ctypes.sizeof(data), ctypes.byref(used)) == 0
                and used.value == ctypes.sizeof(data) and any(data.raw[:16])):
            return digest(data.raw[:16])
    except (AttributeError, OSError):
        pass
    raise MemberError("无法核对 Windows 启动信息，暂不能更换成员身份。")


def _marker(path, boot):
    return dict(boot=boot, check=digest([path.parent.name, path.name, boot]))


@contextmanager
def identity_guard(root, agent):
    path = checked_path(root / (agent + ".process.json"))
    try:
        previous = read_json(path, max_bytes=256)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        raise MemberError("无法核对该成员程序的退出记录，已暂停身份操作。") from None
    else:
        boot = previous.get("boot") if isinstance(previous, dict) else None
        if (not isinstance(boot, str) or not re.fullmatch("[0-9a-f]{64}", boot)
                or previous != _marker(path, boot)):
            raise MemberError("该成员程序的退出记录异常，请先核对。")
        if boot == _boot():
            raise MemberError("该成员的管理程序退出未确认。可先停用，保存工作后重启 Windows 再核对。")
        path.unlink()
    token = _pending.set(path)
    try:
        yield
    finally:
        _pending.reset(token)


def _starting():
    path = _pending.get()
    if path is not None:
        atomic_json(path, _marker(path, _boot()))


def _exited():
    path = _pending.get()
    if path is not None:
        checked_path(path).unlink()


def _interactive(*args, **kwargs):
    _starting()
    try:
        return subprocess.Popen(*args, **kwargs)
    except OSError:
        _exited()  # Interactive CreateProcess did not start.
        raise


def _run(command, args, home, env, stop):
    _starting()
    result = ManagedProcess().run([str(command), *args], cwd=home, env=env,
                                  cancelled=stop, timeout=15, capture_limit=4096)
    if result.exit_evidence in ("confirmed", "not_started"):
        _exited()
    if result.exit_evidence != "confirmed":
        raise MemberError("无法确认程序退出，请先核对本次操作。")
    return result


def probe(agent, command, home, stop):
    result = _run(command, ["--version"], home, environment(agent, home), stop)
    fmt = _FORMATS["dsh" if agent == DEEPSEEK else agent]
    version = re.fullmatch(fmt, result.stdout.decode("ascii", "replace").strip(), re.I | re.ASCII)
    if (result.outcome != "completed" or result.returncode != 0 or not version
            or version[1] != RELEASES[agent].version):
        raise MemberError("无法确认程序版本，请核对版本、依赖与系统环境。")


# Official DeepSeekAccount public state, never a token, user id, or question.
# Only a completed attempt in this new client plus a current profile receipt
# can complete the handshake. Nothing from the profile leaves this callback.
_SIGNIN = r"""export const name = 'workbench-signin';
export const inject = ['deepseekAccount'];
export function apply(ctx) {
  const account = ctx.get('deepseekAccount');
  let done = false;
  let pending = false;
  async function poll() {
    if (done || pending) return;
    pending = true;
    try {
      const state = await account.getState();
      if (state.status !== 'credential-stored' || state.attempt?.phase !== 'succeeded') return;
      done = true;
      const client = { version: '0.3.0-rc.2', locale: 'zh-CN',
                       timezoneOffsetSeconds: -new Date().getTimezoneOffset() * 60 };
      const profile = await account.getProfile(client);
      const current = await account.getState();
      if (profile?.status === 'ready' && current.status === 'credential-stored' &&
          current.attempt?.id && current.attempt.id === state.attempt.id &&
          current.attempt.phase === 'succeeded')
        process.stdout.write('\nCOAGENT_OK_NONCE\n');
      else process.stdout.write('\nCOAGENT_FAILED_NONCE\n');
    } catch {
      done = true;
      process.stdout.write('\nCOAGENT_FAILED_NONCE\n');
    } finally {
      pending = false;
    }
  }
  ctx.effect(() => {
    const timer = setInterval(poll, 600);
    return () => { done = true; clearInterval(timer); };
  });
}
"""


class Login:
    """One-shot operation. No URL or vendor response is returned to the page."""
    def __init__(self):
        self.stop = threading.Event()
        self.finish = threading.Event()
        self.reopen = threading.Event()
        self.ready = threading.Event()

    def _wait(self, process):
        until = time.monotonic() + 600
        while process.poll() is None:
            if self.stop.wait(.15) or time.monotonic() >= until:
                raise MemberError("登录已取消或超时，本次未启用。")
            if self.ready.is_set() and (self.finish.is_set() or self._receipt.is_set()):
                return
            if self.reopen.is_set() and self.ready.is_set():
                self.reopen.clear()
                os.startfile(self._local_url)
        if self.stop.is_set() or process.returncode:
            raise MemberError("登录未完成，本次未启用。")

    @staticmethod
    def _close(process):
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=8)
            _exited()
        except subprocess.TimeoutExpired:
            raise MemberError("尚未确认登录程序退出，请先检查该程序。") from None

    def authorize(self, agent, command, home):
        check_home(agent, home)
        env = environment(agent, home)
        if agent == DEEPSEEK:
            return self._web(command, home, env)
        client = Path(env[_CLI[agent]])
        with (client / "config.toml").open("x", encoding="utf-8") as stream:
            stream.write(_CONFIG[agent])
        args = [str(command), "login"] + (["--oauth"] if agent == "grok" else [])
        # The vendor owns the interactive window. Login output is never captured or logged.
        process = _interactive(args, cwd=home, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
        try:
            self._wait(process)
        finally:
            self._close(process)
        identity(client / "auth.json")  # Local file ownership only, never read its contents.
        if agent == "codex":
            result = _run(command, ["login", "status"], home, env, self.stop.is_set)
            status = (result.stdout + b"\n" + result.stderr).lower()
            if (result.outcome != "completed" or b"logged in using chatgpt" not in status
                    or b"api key" in status or b"not logged" in status):
                raise MemberError("未能确认 ChatGPT 账号登录，请检查官方登录窗口。")
        return not self.stop.is_set()

    def _web(self, command, home, env):
        with tempfile.TemporaryDirectory(dir=env["TEMP"]) as folder:
            nonce = secrets.token_hex(16)
            plugin = Path(folder) / "workbench-signin.mjs"
            plugin.write_text(_SIGNIN.replace("NONCE", nonce), encoding="utf-8")
            patch = Path(folder) / "signin.json"
            entry = {"id": "workbench-signin", "name": "./" + plugin.name}
            patch.write_text(json.dumps([{"insert": [entry]}]), encoding="utf-8")
            return self._web_login(command, home, env, patch, nonce)

    def _web_login(self, command, home, env, patch, nonce):
        env["DSH_PERMISSION_MODE"] = "read-only"
        self._receipt = threading.Event()
        success = threading.Event()
        ok = ("COAGENT_OK_" + nonce).encode()
        failed = ("COAGENT_FAILED_" + nonce).encode()
        args = [str(command), "web", "--patch", str(patch), "--host", "127.0.0.1", "--port", "0", "--no-open"]
        process = _interactive(args,
                                   cwd=home, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        found = threading.Event()
        lock = threading.Lock()

        def drain(pipe):
            with pipe:
                for line in iter(lambda: pipe.readline(4096), b""):
                    if pipe is process.stdout and self.ready.is_set() and line.strip() in (ok, failed):
                        if line.strip() == ok:
                            success.set()
                        self._receipt.set()
                    if found.is_set():
                        continue
                    for token in line.split():
                        if not re.fullmatch(rb'http://127\.0\.0\.1:[1-9][0-9]{3,4}/[!-~]{0,1800}', token):
                            continue
                        address = token.decode("ascii")
                        if any(c in address for c in '"<>\\'):
                            continue
                        if not 1024 <= int(urlsplit(address).netloc.partition(":")[2]) <= 65535:
                            continue
                        with lock:
                            if not found.is_set():
                                self._local_url = address
                                found.set()

        readers = [threading.Thread(target=drain, args=(p,), daemon=True)
                   for p in (process.stdout, process.stderr)]
        try:
            for reader in readers:
                reader.start()
            deadline = time.monotonic() + 25
            while not found.wait(.15):
                if self.stop.is_set() or time.monotonic() >= deadline or process.poll() is not None:
                    raise MemberError("登录页面未准备好，本次未启用。")
            if not self.stop.is_set():
                os.startfile(self._local_url)
                self.ready.set()
                self._wait(process)
        finally:
            self.ready.clear()
            self._close(process)
            for reader in readers:
                reader.join(1)
            self._local_url = None
        return success.is_set() and not self.stop.is_set() and not self.finish.is_set()


def logout(agent, command, home, stop):
    if agent != "codex":
        return False  # No verified logout receipt in these releases.
    result = _run(command, ["logout"], home, environment(agent, home), stop)
    return result.outcome == "completed" and result.returncode == 0
