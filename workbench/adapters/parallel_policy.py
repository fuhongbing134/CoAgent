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
import tempfile
import threading
import time
import tomllib

from workbench.execution.managed_process import ManagedProcess
from .model_catalog import codex_menu, discover, require_choice, valid_shape

POLICY = 'readonly_parallel_v1'
VERIFIED_BINARIES = {
    'codex': '6c6b97a54db72d435dad217f7a428add2b40318f4cb077409ad1945bd7923541',
    'grok': '6b757512d240a6439535ca75aad039e581d00f17ba8e937112fd0dbaadf1bc81',
}
# Keep the original hash for historical acceptance tools. Every additional
# image requires its own permission evidence and exact digest.
CODEX_01773_SHA256 = '592e4116302d6db45eebcdabd1fc7d264e28f6fb68a26a8b1d75bbc8022766b6'
CODEX_01773_BUNDLED_SHA256 = 'da6e4033be5787dc11c75b230a4d99bf8e2d89c0f93cba470da0455b3caed8a0'
CODEX_01773_CATALOG_SHA256 = '0e31214abd821966d902d582fd8dd6f5614df573f7e4b48783eb3374cc9fcb87'
CODEX_01773_CONFIG = (
    'project_doc_max_bytes=0', 'skills.include_instructions=false', 'analytics.enabled=false', 'notify=[]',
    'features.multi_agent_v2={enabled=false,disable_native_tools=true}', 'agents.enabled=false',
    'tools.experimental_request_user_input.enabled=false', 'tools.update_plan.enabled=false',
)
CODEX_REMAINING = {'daemon_updates', 'item_ids', 'realtime_conversation', 'resize_all_images',
                   'terminal_resize_reflow', 'tool_search_always_defer_mcp_tools',
                   'tui_app_server', 'unified_exec', 'worktrees'}


class ParallelLaunchGate:
    """Both arrive, finish slow probes, confirm local choices, then release together.

    A probe can return a final local check. Each participant runs its own
    check outside the lock so errors stay with the originating agent.
    """
    def __init__(self):
        self.condition = threading.Condition()
        self.arrived = self.checked = self.confirmed = 0
        self.released = self.aborted = False
        self._cancelled = []
        self._deadline = None

    def _check(self):
        if self.aborted or any(cancelled() for cancelled in self._cancelled) or time.monotonic() >= self._deadline:
            raise RuntimeError('R6 parallel preparation cancelled or unavailable')

    def wait(self, cancelled, *, revalidate=None):
        try:
            with self.condition:
                if self.arrived >= 2:
                    raise RuntimeError('R6 launch group already used')
                if self.arrived == 0:
                    self._deadline = time.monotonic() + 30
                self.arrived += 1
                self._cancelled.append(cancelled)
                self.condition.notify_all()
                while self.arrived < 2:
                    self._check()
                    self.condition.wait(.05)
                self._check()

            # CLI inspections must run outside the condition and all execution
            # locks, so the peer can inspect concurrently and either can abort.
            confirm = revalidate() if revalidate is not None else None
            with self.condition:
                self._check()
                self.checked += 1
                self.condition.notify_all()
                while self.checked < 2:
                    self._check()
                    self.condition.wait(.05)
                self._check()

            if confirm is not None:
                confirm()

            with self.condition:
                self._check()
                self.confirmed += 1
                if self.confirmed == 2:
                    self.released = True
                self.condition.notify_all()
                while not self.released:
                    self._check()
                    self.condition.wait(.05)
        except BaseException:
            self.abort()
            raise

    def abort(self):
        with self.condition:
            if not self.released:
                self.aborted = True
                self.condition.notify_all()


@lru_cache(maxsize=8)
def _binary_digest(path, size, modified, changed):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _verified_digest(agent_id, executable):
    if agent_id not in VERIFIED_BINARIES:
        raise RuntimeError('R6 unsupported parallel backend')
    path = Path(executable).resolve(strict=True)
    info = path.stat()
    digest = _binary_digest(str(path), info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    if digest == VERIFIED_BINARIES[agent_id] or (agent_id == 'codex' and digest == CODEX_01773_SHA256):
        return digest
    raise RuntimeError('R6 native CLI version has no matching permission evidence; parallel launch blocked')


def verified_binary(agent_id, executable):
    """Preflight only. Recheck the exact prepared image before launching."""
    try:
        _verified_digest(agent_id, executable)
    except (OSError, RuntimeError, TypeError, ValueError):
        return False
    return True


def model_arguments(agent_id, model=None, effort=None):
    """Encode an admitted selection as fixed flags, never interpolate model metadata."""
    if agent_id not in ('codex', 'grok'):
        raise ValueError('Unsupported model backend')
    if not valid_shape(agent_id, 'default' if model is None else model,
                       'default' if effort is None else effort):
        raise ValueError('Unsupported model or reasoning effort')
    args = ()
    if model not in (None, 'default'):
        args = ('--model', model)
    if effort not in (None, 'default'):
        if agent_id == 'codex':
            args += ('-c', 'model_reasoning_effort=' + json.dumps(effort))
        else:
            args += ('--reasoning-effort', effort)
    return args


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
    flags = {row[0]: row[-1] == 'true' for row in rows}
    if len(flags) != len(rows):
        raise RuntimeError('R6 ambiguous native feature list; parallel launch blocked')
    return flags


def _servers(text):
    value = json.loads(text)
    if (not isinstance(value, list) or any(not isinstance(row, dict)
            or not isinstance(row.get('name'), str) or not row['name']
            or type(row.get('enabled')) is not bool for row in value)):
        raise RuntimeError('R6 unknown MCP configuration format; parallel launch blocked')
    servers = {row['name']: row['enabled'] for row in value}
    if len(servers) != len(value):
        raise RuntimeError('R6 ambiguous MCP list; parallel launch blocked')
    return servers


def _bundled(executable, cwd, environment, cancelled):
    bundled = json.loads(_probe(executable, ['debug', 'models', '--bundled'], cwd, environment, cancelled))
    source = json.dumps(bundled, sort_keys=True, separators=(',', ':')).encode()
    if hashlib.sha256(source).hexdigest() != CODEX_01773_BUNDLED_SHA256:
        raise RuntimeError('R6 unknown Codex model catalog; parallel launch blocked')
    return bundled


def offline_codex_menu(executable):
    """Missing cache only. Leave the user's home untouched during discovery."""
    if _verified_digest('codex', executable) != CODEX_01773_SHA256:
        raise RuntimeError('Unsupported catalog source')
    with tempfile.TemporaryDirectory(prefix='workbench-models-') as folder:
        env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'COMSPEC', 'OS',
                                         'PROCESSOR_ARCHITECTURE', 'SYSTEMDRIVE') if k in os.environ}
        env.update({key: folder for key in ('CODEX_HOME', 'TEMP', 'TMP', 'USERPROFILE', 'HOME',
                                           'LOCALAPPDATA', 'APPDATA')})
        data = _bundled(Path(executable).resolve(strict=True), folder, env, lambda: False)
        return codex_menu(data['models'])


def _restricted_catalog(executable, cwd, environment, cancelled, policy_dir, model=None, effort=None):
    """0.177.3 sends input.additional_tools even with all optional features off.

    Preserve bundled ordering/defaults. Only the tool fields are changed, in a
    per-call temporary directory owned and cleaned up by the web adapter.
    """
    if policy_dir is None:
        raise RuntimeError('R6 Codex requires a private policy directory')
    path = Path(policy_dir).resolve(strict=True) / 'r6-model-catalog.json'
    bundled = _bundled(executable, cwd, environment, cancelled)
    if model not in (None, 'default'):
        levels = codex_menu(bundled['models']).get(model)
        if levels is None or (effort not in (None, 'default') and effort not in levels):
            raise RuntimeError('受限双路的内置目录不支持指定模型或强度。请为新任务选择兼容选项。')
    for item in bundled['models']:
        item.update(tool_mode='direct', multi_agent_version='disabled', supports_search_tool=False,
                    experimental_supported_tools=[], apply_patch_tool_type=None)
    raw = json.dumps(bundled, sort_keys=True, separators=(',', ':')).encode()
    if hashlib.sha256(raw).hexdigest() != CODEX_01773_CATALOG_SHA256:
        raise RuntimeError('R6 unverified Codex model catalog; parallel launch blocked')
    with path.open('xb') as stream:
        stream.write(raw)
    return path


def _codex_fingerprint(executable, args, cwd, environment, cancelled):
    effective = _features(_probe(executable, [*args, 'features', 'list'], cwd, environment, cancelled))
    servers = _servers(_probe(executable, [*args, 'mcp', 'list', '--json'], cwd, environment, cancelled))
    if any(enabled and name not in CODEX_REMAINING for name, enabled in effective.items()) or any(servers.values()):
        raise RuntimeError('R6 effective Codex restrictions could not be verified')
    state = dict(features=effective, servers=servers)
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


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
    model_args: tuple = ()
    binary_sha256: str = ''
    catalog_path: Path | None = None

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
                    Path(self.cwd), session, True) + list(self.model_args)):
                raise RuntimeError('R6 Grok requires the frozen deny-all text command')
        return hashlib.sha256(json.dumps(command, ensure_ascii=False).encode()).hexdigest()

    def check_files(self):
        """Return the verified local catalog for a no-probe fallback at joint release."""
        if _verified_digest(self.agent_id, self.executable) != self.binary_sha256:
            raise RuntimeError('R6 native CLI changed after policy preparation')
        if self.agent_id == 'codex' and self.binary_sha256 == CODEX_01773_SHA256:
            path = self.catalog_path
            if not path or path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
                raise RuntimeError('R6 restricted Codex catalog changed after policy preparation')
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != CODEX_01773_CATALOG_SHA256:
                raise RuntimeError('R6 restricted Codex catalog changed after policy preparation')
            return raw
        return None

    def check(self):
        self.check_files()
        if self.agent_id == 'codex':
            actual = _codex_fingerprint(self.executable, self.args, self.cwd, self.environment, self.cancelled)
        else:
            inspection_env = dict(self.environment, GROK_FOLDER_TRUST='0')
            actual = _grok_empty(_probe(self.executable, [*self.args, 'inspect', '--json'],
                                      self.cwd, inspection_env, self.cancelled), self.environment)
        if actual != self.fingerprint:
            raise RuntimeError('R6 native configuration changed; restart after review')


def prepare_text_policy(agent_id, executable, cwd, environment, *, cancelled=lambda: False,
                        model=None, effort=None, policy_dir=None):
    digest = _verified_digest(agent_id, executable)
    model_args = model_arguments(agent_id, model, effort)
    if agent_id == 'codex' and effort == 'ultra':
        raise RuntimeError('受限双路不允许 Ultra 委派子任务。两路均未启动，请为新任务选择 Max 或其他兼容档位。')
    executable, cwd = Path(executable).resolve(strict=True), Path(cwd).resolve(strict=True)
    home = Path(environment.get('USERPROFILE', str(Path.home())))
    codex_home = Path(environment.get('CODEX_HOME', str(home / '.codex'))).resolve()
    grok_home = Path(environment.get('GROK_HOME', str(home / '.grok'))).resolve()
    if codex_home == grok_home or codex_home in grok_home.parents or grok_home in codex_home.parents:
        raise RuntimeError('R6 backend configuration/cache directories overlap; parallel launch blocked')
    catalog_path = None
    if agent_id == 'codex':
        if model_args and digest != CODEX_01773_SHA256:
            raise RuntimeError('R6 original Codex build is verified only for its default model and effort')
        features = _features(_probe(executable, [*model_args, 'features', 'list'], cwd, environment, cancelled))
        if any(enabled and not re.fullmatch('[a-z0-9_]+', name) for name, enabled in features.items()):
            raise RuntimeError('R6 unsupported native feature name')
        args = list(model_args) + [word for name in sorted(features) if features[name] for word in ('--disable', name)]
        if digest == CODEX_01773_SHA256:
            catalog_path = _restricted_catalog(executable, cwd, environment, cancelled, policy_dir, model, effort)
            args += [word for setting in CODEX_01773_CONFIG for word in ('-c', setting)]
            args += ['-c', 'model_catalog_json=' + json.dumps(str(catalog_path))]
        # Empty mcp_servers={} merges configuration; explicitly disable every server.
        servers = _servers(_probe(executable, [*args, 'mcp', 'list', '--json'], cwd, environment, cancelled))
        if any(not re.fullmatch('[a-zA-Z0-9_-]+', name) for name in servers):
            raise RuntimeError('R6 unsupported MCP name; parallel launch blocked')
        args += [word for name in sorted(servers) if servers[name] for word in
                 ('-c', 'mcp_servers.' + name + '.enabled=false')]
        args += ['-c', 'approval_policy="never"', '-c', 'web_search="disabled"',
                 '-c', 'sandbox_mode="read-only"']
        fingerprint = _codex_fingerprint(executable, args, cwd, environment, cancelled)
    else:
        if model_args:
            require_choice(discover('grok', '1.0.77', env=environment), model or 'default', effort or 'default')
        environment = _grok_environment(environment)
        args = ['--permission-mode', 'dontAsk', '--deny', '*', '--disable-web-search', '--no-subagents', *model_args]
        # Ordinary inspect hides untrusted project hooks which headless execution
        # can activate. Disable that filter ONLY in the read-only inspection child.
        inspection_env = dict(environment, GROK_FOLDER_TRUST='0')
        fingerprint = _grok_empty(_probe(executable, [*args, 'inspect', '--json'], cwd, inspection_env, cancelled), environment)
    return NativeTextPolicy(agent_id, str(executable), tuple(args), fingerprint, str(cwd), dict(environment),
                            cancelled, model_args, digest, catalog_path)
