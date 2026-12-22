"""One fresh, tool-free DSH headless invocation. Never select or save a chat thread."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from workbench.execution.managed_process import ManagedProcess
from workbench.execution.web_runs import AgentRunCancelled
from .deepseek_command import build_dsh_command
from .model_selection import DSH_BUILDS, _digest as image_digest, capability, selection


AGENT = 'deepseek-harness'
POLICY = 'dsh_no_tools_v1'
VERSION = '0.3.0-rc.3'
_MODEL = 'deepseek-flash'
_BRIDGE = Path(__file__).with_name('dsh_progress_bridge.mjs')
_AUTH = Path(__file__).resolve().parents[2] / 'dsh-headless-auth.patch.yml'
_BRIDGE_SHA256 = 'f5a620665860b659ec43cf468eda91e1900a19636b145b5763814f459d3740f4'
_AUTH_SHA256 = '57959e1fbbe55ebebfe0becfe9b1abdd54e72732b5d990deba4b25fbb6910d98'
# Effective --dump-config on the verified Electron + app.asar pair. Pin all
# 107 entries (including the unevaluated !!js fields), not just tool names.
_CONFIG_SHA256 = '89b3ed427bd0cc60680a160fae1e5a2bbf99108c50ad3d43239be6b119e03542'
_DISABLED = """
tool-result-pruner tool-plugin-manager plugin-manager plugin-package-inventory-deepseek
tool-registry-ptc ptc-runtime workflow-ptc tool-workflow subagent agent-team
subagent-spawn-in-process subagent-fork-in-process tool-agent-team tool-subagent-control
tool-subagent tool-subagent-fork tool-bash tool-pwsh tool-jobs tool-fs tool-fs-search
tool-skill tool-todo tool-goal tool-web mcp-resources plan-mode session-log-deepseek hmr
session-telemetry-otel agent-instructions working-directory-context skill-filesystem
upstream-skills session-title-llm llm-retry config-editor settings remote-access goal-round-driver
""".split()
_UNSAFE = re.compile(
    r'(?i)[a-z]:[\\/]|\\\\[^\\\s]+\\|(?:https?|file)://|(?:^|[\s"=])(?:~/|/(?:home|users|mnt|tmp|var|etc)/)'
    r'|sk-[a-z0-9_-]{8,}|bearer\s+|-----BEGIN|(?:api[_-]?key|password|access[_-]?token)\s*["\x27]?\s*[:=]'
)
_POLICY_FAILED = '无法核验 DeepSeek Harness 的只读隔离配置，已停止本次调用。'
_INVALID = 'DeepSeek Harness 未能确认独立会话和唯一的正常答复，本次结果未采用。'
_POLICIES = ('c02_owner_v1', 'c02_repair_v1', 'corrected_text_v1')


class _Unavailable(RuntimeError):
    """Only an optional owner may fall back, before preparing any session."""


class _Failed(RuntimeError):
    """Sanitized failure after committing to isolated execution."""


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _home():
    return Path(os.environ.get('DSH_HOME') or Path.home() / '.dsh')


def supported(command, choice):
    """Local eligibility only. Default provider/effort overrides have no policy evidence."""
    if choice != {'model': _MODEL, 'effort': 'default'} or not command:
        return False
    try:
        return (Path(command).is_absolute()
                and capability(AGENT, command) == (VERSION, True)
                and _home().is_absolute() and _home().is_dir()
                and Path(os.environ.get('DSH_HEADLESS_PATCH', _AUTH)).resolve() == _AUTH
                and _digest(_AUTH.read_text(encoding='utf-8').encode()) == _AUTH_SHA256
                and _digest(_BRIDGE.read_text(encoding='utf-8').encode()) == _BRIDGE_SHA256)
    except (OSError, ValueError, RuntimeError):
        return False


def guard_signature(command, choice):
    """Recheck the installed client without launching anything in a job transaction."""
    if not supported(command, choice):
        return None
    try:
        base, shell, electron = build_dsh_command(command, [])
        if shell or not electron:
            return None
        exe = Path(base[0]).resolve(strict=True)
        pair = image_digest(exe), image_digest(exe.parent / 'resources' / 'app.asar')
        if DSH_BUILDS.get(pair) != VERSION:
            return None
        # The account scope identifies the credential directory, never its contents.
        basis = [AGENT, VERSION, os.path.normcase(str(exe)), pair, choice, POLICY,
                 _AUTH_SHA256, _BRIDGE_SHA256, _CONFIG_SHA256, os.path.normcase(str(_home().resolve(strict=True)))]
        return _digest(json.dumps(basis, sort_keys=True).encode())
    except (OSError, ValueError, RuntimeError):
        return None


def _environment(root):
    # No inherited NODE_OPTIONS, DSH overrides, API keys, user profile or project environment.
    env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'OS', 'PROCESSOR_ARCHITECTURE',
                                      'SYSTEMDRIVE') if k in os.environ}
    scratch = root / 'scratch'
    scratch.mkdir()
    env.update({k: str(scratch) for k in ('TEMP', 'TMP', 'TMPDIR', 'HOME', 'USERPROFILE',
                                         'APPDATA', 'LOCALAPPDATA')})
    env.update(ELECTRON_RUN_AS_NODE='1', DSH_PERMISSION_MODE='read-only', DSH_TELEMETRY_DISABLED='1',
               DSH_HOME=str(root / 'data'), DSH_AGENTS_HOME=str(root / 'agents'))
    return env


def _policy_files(root, home):
    # Only the stock credential plugin sees the existing login directory.
    # Session storage, settings and profile discovery all use the temporary home.
    settings = [
        {'id': 'credentials', 'disabled': False, 'config': {'dshHome': str(home), 'watch': False}},
        {'id': 'authorization', 'disabled': False}, {'id': 'deepseek-account', 'disabled': False},
        {'insert': [{'id': 'workbench-progress-bridge', 'name': './' + _BRIDGE.name}]},
        {'id': 'tool-registry-native', 'disabled': False, 'config': {'allow': []}},
        {'id': 'spill-local', 'config': {'root': str(root / 'spill'), 'cleanupPeriodDays': 0}},
        *({'id': name, 'disabled': True} for name in _DISABLED),
        {'id': 'agent-default-model', 'config': {'provider': 'deepseek-account', 'model': _MODEL}},
    ]
    bridge = _BRIDGE.read_text(encoding='utf-8').encode()
    if _digest(bridge) != _BRIDGE_SHA256:
        raise RuntimeError(_POLICY_FAILED)
    files = {root / _BRIDGE.name: bridge, root / 'policy.json': json.dumps(settings).encode()}
    for path, data in files.items():
        with path.open('xb') as stream:
            stream.write(data)
    return files


def _probe(base, cwd, env, home, cancelled):
    # One bounded local inspection, no user input, no session, no shared output.
    result = ManagedProcess().run([*base, '--dump-config'], cwd=cwd, env=env, timeout=25,
                                  capture_limit=2 * 1024 * 1024, cancelled=cancelled)
    if cancelled() or result.outcome == 'cancelled':
        raise AgentRunCancelled()
    if (result.outcome != 'completed' or result.returncode != 0
            or result.exit_evidence != 'confirmed' or result.stderr.strip()):
        raise RuntimeError(_POLICY_FAILED)
    root = cwd.parent
    # Replace only this invocation's exact paths; never load or execute client YAML.
    normalized = (result.stdout.decode('utf-8').replace(str(home), '<AUTH>')
                  .replace(str(root), '<ROOT>').replace(root.as_uri(), '<ROOTURI>'))
    if _digest(normalized.encode()) != _CONFIG_SHA256:
        raise RuntimeError(_POLICY_FAILED)


@dataclass(frozen=True, repr=False)
class IsolatedDsh:
    """A checked invocation, including the plugin files used by its metadata probe."""
    command: tuple
    cwd: Path
    environment: dict
    home: Path
    files: dict

    def verify(self, command, cwd, environment, choice):
        if (self.command != tuple(command) or self.cwd != cwd or environment != self.environment
                or any(self.cwd.iterdir()) or self.home != _home().resolve(strict=True)
                or choice != {'model': _MODEL, 'effort': 'default'}
                or capability(AGENT, command[0], launch_entry=command[2]) != (VERSION, True)
                or any(p.is_symlink() or p.read_bytes() != data for p, data in self.files.items())):
            raise RuntimeError(_POLICY_FAILED)

    def evidence(self):
        return dict(permission_mode='read-only', dsh_isolated=POLICY, tools_denied=True,
                    cli_version=VERSION, dsh_account_scope=_digest(os.path.normcase(str(self.home)).encode()))


def _event_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value or (item and key in {'toolCalls', 'toolCall', 'tool_calls', 'tool_call', 'error'}):
            raise ValueError()
        value[key] = item
    return value


def _invalid_number(value):
    raise ValueError()


def _answer(raw, cwd):
    """Read the managed byte capture. No repair of partial UTF-8 or fallback to preview."""
    sid = answer = attempt = None
    committed = False
    status = []
    usage = {}
    for line in raw.decode('utf-8').split('\n'):
        if not line.strip():
            continue
        e = json.loads(line, object_pairs_hook=_event_object, parse_constant=_invalid_number)
        if not isinstance(e, dict) or answer is not None:
            raise ValueError()
        kind = e.get('type')
        if kind == 'session':
            if (sid is not None or Path(e['cwd']) != cwd
                    or not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9._-]{0,255}', e['sessionId'])):
                raise ValueError()
            sid = e['sessionId']
        if sid is None or any(e.get(key, sid) != sid for key in ('sessionId', 'session_id')):
            raise ValueError()
        if kind == 'status':
            status.append(e)
        elif kind == 'coagent.progress':
            # Reject retries even when a later attempt claims success.
            phase = e['phase']
            if phase == 'start' and attempt is None:
                attempt = e['attempt_id']
            elif phase == 'end' and not committed and e['state'] == 'committed':
                committed = True
            elif phase != 'chunk' or committed or e['kind'] not in ('reasoning', 'text'):
                raise ValueError()
            if not isinstance(attempt, str) or not attempt or e['attempt_id'] != attempt or e['session_id'] != sid:
                raise ValueError()
        elif kind == 'final':
            # The pinned headless runner reports the durable turn and the same
            # terminal reason in final. Reject extra steps, not just tool events.
            if ([s['phase'] for s in status] != ['turn_start', 'step_start', 'step_end', 'turn_end']
                    or any(s['turn'] != status[0]['turn'] for s in status[1:])
                    or status[1]['step'] != status[2]['step'] or status[-1]['reason'] != e['reason']
                    or e['sessionId'] != sid or e['reason']['kind'] != 'completed'):
                raise ValueError()
            answer = e['text'].strip()
            sample = status[2].get('usage')
            if isinstance(sample, dict):
                usage = {k: sample[k] for k in ('inputTokens', 'outputTokens', 'totalTokens',
                         'cacheReadTokens', 'cacheWriteTokens', 'reasoningTokens')
                         if type(sample.get(k)) is int and 0 <= sample[k] <= 2**63 - 1}
        elif kind not in ('session', 'thinking', 'text'):
            raise ValueError()
    if not answer or (attempt and not committed):
        raise ValueError()
    answer.encode('utf-8')  # Reject unpaired surrogates in escaped JSON.
    return answer, usage


def run_isolated(message_id, prompt, *, execution, command, choice, prepare_execution_session,
                 run_managed_process, timeout):
    """Use only the supplied, host-filtered prompt. Never retry or fall back to a chat session."""
    if not supported(command, choice) or not prompt.strip() or _UNSAFE.search(prompt):
        raise _Unavailable(_POLICY_FAILED)
    failure = _POLICY_FAILED
    try:
        home = _home().resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix='dsh-isolated-') as folder:
            root = Path(folder).resolve(strict=True)
            cwd = root / 'blank'
            cwd.mkdir()
            env = _environment(root)
            base, shell, electron = build_dsh_command(
                command, ['--profile', 'headless', '--patch', str(root / 'policy.json')])
            if shell or not electron or capability(AGENT, base[0], launch_entry=base[2]) != (VERSION, True):
                raise RuntimeError(failure)
            prepare_execution_session(message_id, AGENT, base[0], env, fresh=True)
            files = _policy_files(root, home)
            _probe(base, cwd, env, home, execution.cancelled.is_set)
            # --dump-config creates the built-in headless profile. Freeze it too.
            profile = root / 'data' / 'profiles' / 'headless'
            files.update((p, p.read_bytes()) for p in profile.iterdir() if p.is_file())

            args = [*base, '--permission-mode', 'read-only', '--approval-policy', 'never', '--json', '-']
            policy = IsolatedDsh(tuple(args), cwd, env.copy(), home, files)
            failure = _INVALID
            run_managed_process(message_id, args, cwd=cwd, env=env, input=prompt, timeout=timeout,
                                dsh_policy=policy, on_created=lambda _: policy.verify(args, cwd, env, choice))
            if execution.cancelled.is_set():
                raise AgentRunCancelled()
            policy.verify(args, cwd, env, choice)
            # The launcher enforces confirmed Job exit and fresh identity before returning.
            answer, usage = _answer(execution.result.stdout, cwd)
        execution.c02_usage = usage
        execution.c02_isolated = True
        return answer
    except (AgentRunCancelled, subprocess.TimeoutExpired):
        raise
    except Exception:
        # Native diagnostics, paths, configuration and malformed payloads are private.
        if execution.cancelled.is_set():
            raise AgentRunCancelled() from None
        raise _Failed(failure) from None


def run_if_isolated(message_id, prompt, *, active_run, resolve_dsh_command, prepare_execution_session,
                    run_managed_process, touch_agent_last_seen, worker_reply, timeout, resolver):
    """None permits the original worker only before an optional owner path was selected."""
    run = active_run(message_id)
    execution = run.get('execution') if run else None
    mode = getattr(execution, 'execution_policy', None)
    if mode not in _POLICIES:
        return None
    try:
        if resolver is not None:
            raise _Unavailable(_POLICY_FAILED)
        command = resolve_dsh_command()
        choice = selection(execution, AGENT, command)
        touch_agent_last_seen(AGENT)
        answer = run_isolated(message_id, prompt, execution=execution, command=command, choice=choice,
                              prepare_execution_session=prepare_execution_session,
                              run_managed_process=run_managed_process, timeout=timeout)
    except AgentRunCancelled:
        return worker_reply(message_id, '已停止。', 'cancelled')
    except subprocess.TimeoutExpired:
        return worker_reply(message_id, 'DeepSeek Harness 隔离调用超时，未自动重发。', 'failed')
    except Exception as error:
        if execution.cancelled.is_set():
            return worker_reply(message_id, '已停止。', 'cancelled')
        if isinstance(error, _Unavailable) and mode == 'c02_owner_v1':
            return None
        message = str(error) if isinstance(error, _Failed) else _POLICY_FAILED
        return worker_reply(message_id, message, 'failed')
    return worker_reply(message_id, answer, 'completed')
