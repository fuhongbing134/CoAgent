"""Selection is a capability of a particular installed client, not of a chat message."""
from contextlib import contextmanager
import json
import re
import shutil
from pathlib import Path
import tempfile

from .deepseek_command import resolve_dsh_desktop_runtime, standard_dsh_shim
from . import chat_runtime
from .model_catalog import codex_menu, discover, require_choice, unavailable
from .parallel_policy import CODEX_01773_SHA256, VERIFIED_BINARIES, _binary_digest, offline_codex_menu
from workbench.agents.model_settings import DEFAULT, validate_snapshot

DSH_SHELL = 'bad50d18a3cf42621ac03aeaf1dc527ee20384ca4c0b7eee64512954ddb9a76e'
DSH_ASAR = '5fa8a6b21bceb8f3e99e30efa2270efd0cc773a11e42aa0488f804a64b34e637'
# One row per tested Electron + plugin pair. Never admit a mix of builds.
DSH_BUILDS = {
    (DSH_SHELL, DSH_ASAR): '0.2.2-rc.1',
    ('d04b9c2beb688e08ecc6807f00fa756bd758b8152912e10cac22782aca35dcb2',
     'ce00d0e1460985f56dabd61379c3997f2399947754c09be13dfbbf2548153917'): '0.3.0-rc.3',
}


def _dsh_notice(command):
    if not command:
        shim = standard_dsh_shim()
        if shim and shim.is_file():
            return '标准目录存在 dsh，但安装不完整或版本未核验。请检查安装并刷新可用模型。'
        return '未找到 dsh 命令。请安装 DeepSeek Harness 或检查 DSH_CLI，然后刷新可用模型。'
    return ('已找到 dsh，但程序、插件或入口不属于已核验的配套版本。'
            '请检查安装和 DSH_CLI。可保留原设置，或为新任务恢复默认。')


def _digest(path):
    file = Path(path).resolve(strict=True)
    stat = file.stat()
    return _binary_digest(str(file), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def capability(agent, command, *, launch_entry=None):
    """Do not run an unknown executable or shim just to identify its version."""
    try:
        if command and agent == 'deepseek-harness':
            runtime = resolve_dsh_desktop_runtime(command)
            # The launch boundary sees the resolved Electron executable, not dsh.cmd.
            shell = Path(runtime[0] if runtime else command)
            archive = shell.parent / 'resources/app.asar'
            entry = runtime[1] if runtime else launch_entry
            if (entry and shell.name.lower() == 'deepseek harness.exe'
                    and Path(entry) == archive / 'dsh/node_modules/@deepseek-ai/dsh/lib/bin.js'):
                version = DSH_BUILDS.get((_digest(shell), _digest(archive)))
                if version:
                    return version, True
        elif command and agent == 'codex':
            desktop = chat_runtime.registered_desktop()
            if desktop:
                return (desktop.version, True) if desktop.matches(command) else ('未知', False)
            digest = _digest(command)
            if digest == CODEX_01773_SHA256:
                return '0.177.3', True
            if digest == VERIFIED_BINARIES['codex']:
                return '0.173.0-alpha.4.1', False
        elif command and agent == 'grok' and _digest(command) == VERIFIED_BINARIES['grok']:
            return '1.0.77', True
    except (OSError, ValueError, RuntimeError):
        pass
    return ('未知' if command else '未检测到'), False


def client_menu(agent, command, version, available, *, env=None, restricted_catalog=None):
    if not available:
        if agent == 'deepseek-harness':
            return unavailable(_dsh_notice(command), source='版本未验证' if command else '客户端不可用')
        return unavailable(chat_runtime.picker_issue(command) if agent == 'codex' else '')
    desktop = chat_runtime.registered_desktop() if agent == 'codex' else None
    if desktop:
        if restricted_catalog is not None or desktop.version != version or not desktop.matches(command):
            return unavailable(chat_runtime.picker_issue(command))
        # A prerelease may publish only the numeric part in models_cache.json.
        return discover(agent, desktop.version, bundled=lambda: desktop.bundled, env=env,
                        cache_version=desktop.cache_version)

    def bundled():
        if restricted_catalog is not None:
            return codex_menu(json.loads(restricted_catalog)['models'])
        return offline_codex_menu(command)

    fallback = bundled if agent == 'codex' and version == '0.177.3' else None
    return discover(agent, version, bundled=fallback, env=env)


def selection(execution, agent, command, *, env=None, launch_entry=None, restricted_catalog=None):
    snapshot = getattr(execution, 'model_settings', None)
    choice = DEFAULT.copy() if snapshot is None else validate_snapshot(snapshot)['agents'][agent]
    if choice == DEFAULT:
        # A standard installation found outside PATH must still match at actual launch.
        if agent == 'deepseek-harness' and launch_entry and not shutil.which('dsh'):
            shim = standard_dsh_shim()
            if shim and Path(command).parent == shim.parents[4] and (
                    not shim.is_file() or not capability(agent, command, launch_entry=launch_entry)[1]):
                raise RuntimeError('DeepSeek Harness 安装已变化。请刷新可用模型，本次未启动，保留原会话。')
        return choice
    if getattr(execution, 'member_grant', None) is not None:
        raise RuntimeError('独立程序暂只接受默认模型，请在新对话中使用默认设置。')
    version, available = capability(agent, command, launch_entry=launch_entry)
    if not available:
        if agent == 'deepseek-harness':
            raise RuntimeError(_dsh_notice(command) + '本次未启动，保留原会话。')
        raise RuntimeError('原任务指定的模型或强度在当前客户端版本上未经验证。'
                           '本次未启动，保留原会话。请检查客户端版本或为新任务恢复默认。')
    try:
        menu = client_menu(agent, command, version, available, env=env, restricted_catalog=restricted_catalog)
        require_choice(menu, **choice)
    except ValueError as error:
        raise RuntimeError(f'{error} 本次未启动，原任务设置及会话不变。') from None
    return choice


@contextmanager
def dsh_model_patch(model, effort='default'):
    if model == 'default':
        if effort != 'default':
            raise ValueError('请先指定 DeepSeek 模型。')
        yield None
        return
    config = {'provider': 'deepseek-account', 'model': model}
    if effort != 'default':
        config['reasoningEffort'] = effort
    with tempfile.TemporaryDirectory(prefix='agent-model-') as folder:
        path = Path(folder) / 'selection.json'
        path.write_text(json.dumps([{'id': 'agent-default-model', 'config': config}]), encoding='utf-8')
        yield str(path)


def check_session(output, expected, event_type, field):
    """Both new and resumed sessions must announce one unambiguous, reusable ID."""
    ids = set()
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict) or event.get('type') != event_type:
            continue
        sid = event.get(field)
        if not isinstance(sid, str) or not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9._-]{0,255}', sid):
            raise RuntimeError('客户端会话 ID 无效，未更改原会话绑定。')
        ids.add(sid)
    if len(ids) != 1 or (expected is not None and ids != {expected}):
        raise RuntimeError('客户端未确认唯一的会话 ID。原绑定已保留，请检查模型或在模型设置中确认开启新上下文。')
