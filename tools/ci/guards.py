"""Boundaries for the fixed audited C1 tests, not an OS sandbox for hostile code."""
import ast
from collections import Counter
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
from urllib.parse import parse_qsl, urlsplit
from urllib.request import url2pathname

from tools.ci.manifest import SELECTED, STDIO_SOURCE


class GuardRejected(PermissionError):
    pass


class ToolUnavailable(RuntimeError):
    pass


def require_executable(value, label):
    path = Path(value)
    if not path.is_absolute() or not path.is_file() or path.is_symlink():
        raise ToolUnavailable(label + "_unavailable")
    return path.resolve()


def minimal_environment(owned, node, powershell):
    # No HOME/CODEX_HOME, model credentials, proxy settings, or login state.
    environment = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
                   if key in os.environ}
    system = Path(environment.get("SystemRoot", environment.get("SYSTEMROOT", r"C:\Windows")))
    environment.update(PATH=os.pathsep.join(dict.fromkeys(map(str, (
        Path(sys.executable).parent, Path(node).parent, Path(powershell).parent, system / "System32")))),
        TEMP=str(owned), TMP=str(owned), AGENT_BRIDGE_DB=str(Path(owned) / "unopened-default.db"),
        RUN_LIVE_AGENT_TESTS="0", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        PSMODULEPATH=os.pathsep.join(str(Path(powershell).parent / "Modules" / name) for name in
            ("Microsoft.PowerShell.Management", "Microsoft.PowerShell.Utility")),
        PSMODULEANALYSISCACHEPATH=str(Path(owned) / "powershell-module-analysis.cache"))
    return environment


class Guard:
    def __init__(self, repository, owned, node, powershell, method=""):
        self.repository, self.owned = Path(repository).resolve(), Path(owned).resolve()
        self.node, self.powershell = Path(node).resolve(), Path(powershell).resolve()
        self.method = method
        self.environment = dict(os.environ)
        self.counts = Counter()
        self.launch = threading.local()

    def reject(self, reason):
        self.counts[reason] += 1
        raise GuardRejected(reason)

    def own_path(self, value):
        path = Path(value).resolve()
        if not path.is_relative_to(self.owned):
            self.reject("path_outside_owned_root")
        if path.exists() and path.is_file() and path.stat().st_nlink != 1:
            self.reject("hard_link_rejected")
        return path

    def database(self, value):
        name = os.fsdecode(value)
        if name == ":memory:":
            return
        if not name:
            self.reject("unnamed_database_rejected")
        if name.startswith("file:"):
            uri = urlsplit(name)
            options = dict(parse_qsl(uri.query, strict_parsing=True))
            if uri.netloc or uri.fragment or set(options) - {"mode", "cache"}:
                self.reject("database_uri_rejected")
            if options.get("mode", "rw") not in {"ro", "rw", "rwc", "memory"}:
                self.reject("database_uri_rejected")
            if options.get("cache", "private") not in {"private", "shared"}:
                self.reject("database_uri_rejected")
            if uri.path == ":memory:":
                return
            name = url2pathname(uri.path)
        self.own_path(name)

    def environment_for_child(self, env, *, native=False):
        if env is None:
            return
        allowed_removed = {"AGENT_BRIDGE_DB", "AGENT_EXECUTION_RECOVERY", "AGENT_A4_DEADLINE",
                           "AGENT_A4_WAIT_SECONDS"}
        for key, value in env.items():
            if native and key == "JOB_TEST" and value == "value":
                continue
            if self.environment.get(key) != value:
                self.reject("child_environment_rejected")
        if set(self.environment) - set(env) - allowed_removed:
            self.reject("child_environment_rejected")

    def working_directory(self, cwd):
        self.own_path(Path.cwd() if cwd is None else cwd)

    def capture(self, script):
        script = self.own_path(script)
        record = str(script.parent / "captured.json").replace("'", "''")
        expected = (
            "[pscustomobject]@{arguments=@($args | ForEach-Object { [string]$_ });database=$env:AGENT_BRIDGE_DB;"
            "recovery=$env:AGENT_EXECUTION_RECOVERY;deadline=$env:AGENT_A4_DEADLINE;"
            "seconds=$env:AGENT_A4_WAIT_SECONDS;version=$PSVersionTable.PSVersion.ToString()} "
            "| ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath '" + record + "'\nexit 0\n")
        if script.name != "capture.ps1" or script.read_text(encoding="ascii") != expected:
            self.reject("capture_fixture_rejected")
        return script

    def ordinary(self, command, *, cwd=None, env=None, shell=False, executable=None):
        self.working_directory(cwd)
        self.environment_for_child(env)
        if shell or executable is not None or not isinstance(command, (list, tuple)):
            self.reject("ordinary_process_rejected")
        args = list(map(os.fspath, command))
        node_command = [str(self.node), str(self.repository / "tests/unit/test_frontend.cjs")]
        if args and args[0] == "node":
            args[0] = str(self.node)
        if args == node_command and self.method == SELECTED[11]:
            self.counts["node_allowed"] += 1
            return args
        if (self.method in SELECTED[12:14] and len(args) == 13 and
                Path(args[0]).resolve() == self.powershell and args[1:6] ==
                ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"] and
                Path(args[6]).resolve() == self.repository / "start_workbench.ps1" and
                args[7] == "-Python" and args[9] == "-Database" and args[11:] == ["-Port", "8879"]):
            self.capture(args[8])
            database = self.own_path(args[10])
            if database.name not in {"existing database.db", "missing.db"} or database.parent != Path(args[8]).parent:
                self.reject("capture_database_rejected")
            self.counts["powershell_allowed"] += 1
            return args
        self.reject("ordinary_process_rejected")

    def native(self, command, cwd=None, env=None):
        self.working_directory(cwd)
        self.environment_for_child(env, native=True)
        if (not isinstance(command, (list, tuple)) or len(command) != 4 or
                Path(command[0]).resolve() != Path(sys.executable).resolve() or list(command[1:3]) != ["-B", "-c"]):
            self.reject("native_process_rejected")
        source = command[3]
        if self.method == SELECTED[14] and source == STDIO_SOURCE:
            self.counts["native_allowed"] += 1
            return
        if self.method == SELECTED[15]:
            try:
                tree = ast.parse(source)
                path = ast.literal_eval(tree.body[0].value.func.value.args[0])
                marker = self.own_path(path)
                expected = ast.parse(f"open({str(marker)!r},'w').write('ran')")
                if marker.name == "ran" and ast.dump(tree) == ast.dump(expected):
                    self.counts["native_allowed"] += 1
                    return
            except (SyntaxError, ValueError, TypeError, IndexError, AttributeError):
                pass
        self.reject("native_process_rejected")

    def audit_process(self, executable, commandline, cwd, env):
        expected = getattr(self.launch, "command", None)
        if expected is None:
            self.reject("unregistered_process_alias_rejected")
        canonical = subprocess.list2cmdline(expected) if os.name == "nt" else expected
        if commandline != canonical or executable is None or Path(executable).resolve() != Path(expected[0]).resolve():
            self.reject("process_audit_identity_rejected")
        self.ordinary(expected, cwd=cwd, env=env)

    def install(self):
        guard = self
        connect = sqlite3.connect

        def guarded_connect(database, *args, **kwargs):
            guard.database(database)
            return connect(database, *args, **kwargs)

        # Also covers pre-saved aliases and sqlite3.Connection direct entry.
        def audit(event, args):
            if event == "sqlite3.connect":
                guard.database(args[0])
                guard.counts["sqlite_allowed"] += 1
            elif event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname"}:
                guard.reject("business_network_rejected")
            elif event in {"os.system", "os.startfile", "os.exec", "os.posix_spawn", "os.spawn"}:
                guard.reject("shell_process_rejected")
            elif event == "subprocess.Popen":
                # Windows supplies a commandline string here, not the original argv list.
                guard.audit_process(*args)

        sys.addaudithook(audit)
        sqlite3.connect = sqlite3.dbapi2.connect = guarded_connect
        popen = subprocess.Popen

        class GuardedPopen(popen):
            # Keep the public class contract: asyncio.windows_utils subclasses Popen.
            def __init__(self, command, *args, **kwargs):
                if args:
                    guard.reject("positional_process_options_rejected")
                if (kwargs.get("creationflags", 0) != 0 or kwargs.get("startupinfo") is not None or
                        kwargs.get("close_fds", True) is not True or kwargs.get("preexec_fn") is not None):
                    guard.reject("process_startup_options_rejected")
                command = guard.ordinary(command, cwd=kwargs.get("cwd"), env=kwargs.get("env"),
                                         shell=kwargs.get("shell", False), executable=kwargs.get("executable"))
                kwargs.pop("executable", None)  # An explicitly passed None is the normal API default.
                guard.launch.command = command
                try:
                    # Pin the application path instead of letting Windows re-resolve argv[0].
                    super().__init__(command, executable=command[0], **kwargs)
                finally:
                    guard.launch.command = None

        subprocess.Popen = GuardedPopen
        from workbench.execution.managed_process import ManagedProcess
        native_run, native_create = ManagedProcess.run, ManagedProcess._create

        def guarded_native_run(owner, command, **kwargs):
            guard.native(command, kwargs.get("cwd"), kwargs.get("env"))
            return native_run(owner, command, **kwargs)

        def guarded_native_create(owner, command, cwd, env, files):
            guard.native(command, cwd, env)
            return native_create(owner, command, cwd, env, files)

        ManagedProcess.run, ManagedProcess._create = guarded_native_run, guarded_native_create
        return self
