"""Host-owned, version-bound restricted text policy for two native backends.

No task-provided permission claims. Capability commands are bounded, local-only
metadata probes in their own Windows Jobs; their output is never published.
The business launch still belongs to its one original production Execution.
"""
from dataclasses import dataclass, field
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
import tomllib

from workbench.execution.managed_process import ManagedProcess

POLICY = 'readonly_parallel_v1'
VERIFIED_BINARIES = {
    'codex': '6c6b97a54db72d435dad217f7a428add2b40318f4cb077409ad1945bd7923541',
    'grok': '6b757512d240a6439535ca75aad039e581d00f17ba8e937112fd0dbaadf1bc81',
}
CODEX_REMAINING = {'daemon_updates', 'item_ids', 'realtime_conversation', 'resize_all_images',
                   'terminal_resize_reflow', 'tool_search_always_defer_mcp_tools',
                   'tui_app_server', 'unified_exec', 'worktrees'}


class ParallelLaunchGate:
    """Both routes finish safe preparation before either business process starts."""
    def __init__(self):
        self.condition = threading.Condition()
        self.arrived, self.released, self.aborted = 0, False, False

    def wait(self, cancelled):
        with self.condition:
            self.arrived += 1
            deadline = time.monotonic() + 30
            while not self.released:
                if self.aborted or cancelled() or time.monotonic() >= deadline:
                    self.aborted = True
                    self.condition.notify_all()
                    raise RuntimeError('R6 parallel preparation cancelled or unavailable')
                if self.arrived == 2:
                    self.released = True
                    self.condition.notify_all()
                    return
                self.condition.wait(.05)

    def abort(self):
        with self.condition:
            if not self.released:
                self.aborted = True
                self.condition.notify_all()


@lru_cache(maxsize=8)
def _binary_digest(path, size, modified, changed):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _probe(executable, arguments, cwd, env, cancelled):
    result = ManagedProcess().run([str(executable), *arguments], cwd=cwd, env=env,
                                  timeout=12, cleanup_timeout=5, capture_limit=2 * 1024 * 1024,
                                  cancelled=cancelled)
    if result.outcome != 'completed' or result.returncode != 0 or result.exit_evidence != 'confirmed':
        raise RuntimeError('R6 native policy metadata could not be verified; parallel launch blocked')
    return result.stdout.decode('utf-8', errors='strict')


def _features(text):
    rows = [line.split() for line in text.splitlines() if line.strip()]
    if not rows or any(len(row) < 3 or ' '.join(row[1:-1]) not in
                       {'stable', 'experimental', 'under development', 'deprecated', 'removed'}
                       or row[-1] not in {'true', 'false'}
                       or not re.fullmatch('[a-z0-9_.]+', row[0]) for row in rows):
        raise RuntimeError('R6 unknown native feature format; parallel launch blocked')
    return {row[0]: row[-1] == 'true' for row in rows}


def _servers(text):
    value = json.loads(text)
    if (not isinstance(value, list) or any(not isinstance(row, dict)
            or not isinstance(row.get('name'), str) or not row['name']
            or type(row.get('enabled')) is not bool for row in value)):
        raise RuntimeError('R6 unknown MCP configuration format; parallel launch blocked')
    return {row['name']: row['enabled'] for row in value}


def _grok_environment(environment):
    env = dict(environment)
    try:
        overlay = json.loads(env.get('GROK_CONFIG') or '{}')
        if not isinstance(overlay, dict) or not isinstance(overlay.get('features', {}), dict):
            raise ValueError()
    except (ValueError, TypeError):
        raise RuntimeError('R6 Grok inline configuration is unknown; parallel launch blocked') from None
    overlay.setdefault('features', {})['managed_config'] = False
    env.update(GROK_CONFIG=json.dumps(overlay), GROK_MANAGED_MCPS_ENABLED='0', GROK_DISABLE_EXPERIMENTS='1')
    return env


def _grok_empty(text, environment):
    value = json.loads(text)
    if not isinstance(value, dict):
        raise RuntimeError('R6 unknown Grok inspection format')
    for name in ('hooks', 'plugins', 'mcpServers', 'lspServers'):
        if name not in value or not isinstance(value[name], list) or value[name]:
            raise RuntimeError('R6 Grok hooks/plugins/MCP/LSP are not empty; parallel launch blocked')
    permissions = value.get('permissions')
    if (not isinstance(permissions, dict)
            or permissions.get('managedSettingsExists') is not False
            or permissions.get('managedSettingsActive') is not False):
        raise RuntimeError('R6 managed policy is unknown; parallel launch blocked')
    sources = value.get('configSources', {}).get('layers')
    if not isinstance(sources, list):
        raise RuntimeError('R6 Grok configuration sources are unknown')
    hashes = []
    for layer in sources:
        if not isinstance(layer, dict) or not isinstance(layer.get('path'), str):
            raise RuntimeError('R6 unknown Grok configuration layer')
        if layer.get('role') == 'env_overlay' and layer['path'] == '$GROK_CONFIG (inline)':
            raw = environment['GROK_CONFIG'].encode()
            data = json.loads(raw)
        else:
            path = Path(layer['path'])
            if not path.is_absolute() or path.is_symlink() or not path.is_file():
                raise RuntimeError('R6 Grok configuration layer cannot be frozen')
            raw = path.read_bytes()
            data = tomllib.loads(raw.decode('utf-8-sig'))
        cli = data.get('cli', {})
        if not isinstance(cli, dict) or cli.get('use_leader', False) is not False:
            raise RuntimeError('R6 external Grok leader is enabled or unknown; parallel launch blocked')
        hashes.append(hashlib.sha256(raw).hexdigest())
    # Hash only; never persist user configuration/provider credentials.
    return hashlib.sha256(json.dumps([value, hashes], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class NativeTextPolicy:
    agent_id: str
    executable: str
    args: tuple
    fingerprint: str
    cwd: str
    environment: dict = field(repr=False)
    cancelled: object = field(repr=False)

    def check_command(self, command):
        """Freeze the actual native invocation, not just an advisory policy label."""
        if not command or str(Path(command[0]).resolve()) != self.executable:
            raise RuntimeError('R6 native executable changed')
        if self.agent_id == 'codex':
            prefix = [self.executable, *self.args]
            tail = command[len(prefix):]
            if (command[1:len(prefix)] != list(self.args) or len(tail) != 11
                    or tail != ['exec', '--sandbox', 'read-only', '--cd', self.cwd,
                                '--ephemeral', '--json', '--skip-git-repo-check',
                                '--output-last-message', tail[-2], '-']
                    or not Path(tail[-2]).is_absolute()):
                raise RuntimeError('R6 Codex requires the frozen fresh ephemeral readonly command')
        else:
            from workbench.adapters.grok_adapter import command as grok_command
            try:
                prompt = Path(command[command.index('--prompt-file') + 1])
                session = command[command.index('--resume') + 1] if '--resume' in command else None
            except (ValueError, IndexError):
                raise RuntimeError('R6 invalid Grok text command') from None
            if (not prompt.is_absolute() or [self.executable, *command[1:]] != grok_command(self.executable, prompt,
                    Path(self.cwd), session, True)):
                raise RuntimeError('R6 Grok requires the frozen deny-all text command')
        return hashlib.sha256(json.dumps(command, ensure_ascii=False).encode()).hexdigest()

    def check(self):
        info = Path(self.executable).stat()
        if _binary_digest(self.executable, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != VERIFIED_BINARIES[self.agent_id]:
            raise RuntimeError('R6 native CLI changed after policy preparation')
        if self.agent_id == 'codex':
            effective = _features(_probe(self.executable, [*self.args, 'features', 'list'],
                                        self.cwd, self.environment, self.cancelled))
            servers = _servers(_probe(self.executable, [*self.args, 'mcp', 'list', '--json'],
                                     self.cwd, self.environment, self.cancelled))
            if any(enabled and name not in CODEX_REMAINING for name, enabled in effective.items()) or any(servers.values()):
                raise RuntimeError('R6 effective Codex tools changed; parallel launch blocked')
            state = dict(features=effective, servers=servers)
            actual = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
        else:
            inspection_env = dict(self.environment, GROK_FOLDER_TRUST='0')
            actual = _grok_empty(_probe(self.executable, [*self.args, 'inspect', '--json'],
                                      self.cwd, inspection_env, self.cancelled), self.environment)
        if actual != self.fingerprint:
            raise RuntimeError('R6 native configuration changed; restart after review')


def prepare_text_policy(agent_id, executable, cwd, environment, *, cancelled=lambda: False):
    if agent_id not in VERIFIED_BINARIES:
        raise RuntimeError('R6 unsupported parallel backend')
    executable, cwd = Path(executable).resolve(strict=True), Path(cwd).resolve(strict=True)
    info = executable.stat()
    if _binary_digest(str(executable), info.st_size, info.st_mtime_ns, info.st_ctime_ns) != VERIFIED_BINARIES[agent_id]:
        raise RuntimeError('R6 native CLI version has no matching permission evidence; parallel launch blocked')
    home = Path(environment.get('USERPROFILE', str(Path.home())))
    codex_home = Path(environment.get('CODEX_HOME', str(home / '.codex'))).resolve()
    grok_home = Path(environment.get('GROK_HOME', str(home / '.grok'))).resolve()
    if codex_home == grok_home or codex_home in grok_home.parents or grok_home in codex_home.parents:
        raise RuntimeError('R6 backend configuration/cache directories overlap; parallel launch blocked')
    if agent_id == 'codex':
        features = _features(_probe(executable, ['features', 'list'], cwd, environment, cancelled))
        if any(enabled and not re.fullmatch('[a-z0-9_]+', name) for name, enabled in features.items()):
            raise RuntimeError('R6 unsupported native feature name')
        args = [word for name in sorted(features) if features[name] for word in ('--disable', name)]
        # Empty mcp_servers={} merges configuration; explicitly disable every server.
        servers = _servers(_probe(executable, [*args, 'mcp', 'list', '--json'], cwd, environment, cancelled))
        if any(not re.fullmatch('[a-zA-Z0-9_-]+', name) for name in servers):
            raise RuntimeError('R6 unsupported MCP name; parallel launch blocked')
        args += [word for name in sorted(servers) if servers[name] for word in
                 ('-c', 'mcp_servers.' + name + '.enabled=false')]
        args += ['-c', 'approval_policy="never"', '-c', 'web_search="disabled"',
                 '-c', 'sandbox_mode="read-only"']
        effective = _features(_probe(executable, [*args, 'features', 'list'], cwd, environment, cancelled))
        servers = _servers(_probe(executable, [*args, 'mcp', 'list', '--json'], cwd, environment, cancelled))
        if any(enabled and name not in CODEX_REMAINING for name, enabled in effective.items()) or any(servers.values()):
            raise RuntimeError('R6 effective Codex restrictions could not be verified')
        fingerprint = hashlib.sha256(json.dumps(dict(features=effective, servers=servers), sort_keys=True).encode()).hexdigest()
    else:
        environment = _grok_environment(environment)
        args = ['--permission-mode', 'dontAsk', '--deny', '*', '--disable-web-search', '--no-subagents']
        # Ordinary inspect hides untrusted project hooks which headless execution
        # can activate. Disable that filter ONLY in the read-only inspection child.
        inspection_env = dict(environment, GROK_FOLDER_TRUST='0')
        fingerprint = _grok_empty(_probe(executable, [*args, 'inspect', '--json'], cwd, inspection_env, cancelled), environment)
    return NativeTextPolicy(agent_id, str(executable), tuple(args), fingerprint, str(cwd), dict(environment), cancelled)
