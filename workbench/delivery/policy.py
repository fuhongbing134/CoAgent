"""Per-launch Codex policy. Ordinary conversations and R6 have separate policies."""
import hashlib
import json
import os
from pathlib import Path
import sys

from workbench.adapters.parallel_policy import (
    CODEX_REMAINING, _features, _probe, _restricted_catalog, _servers,
)
from workbench.delivery.channel import ADDRESS
from workbench.delivery.reader import Unavailable, require

SERVER = 'delivery_probe'
TOOL = 'read_delivery_snapshot'
# Only the dedicated read path is gated by the tested Windows CLI image (0.178.0-alpha.5).
CLI_SHA256 = '99abe8e68b162c0fea1b4ebd536bd71d15bfb573f5fd884bc1782c8b2cbc1a44'
CLI_VERSION = '0.178.0-alpha.5'
# Limit this invocation only. Retain the selected thread, never append project instructions.
EXEC_FLAGS = ('--ignore-user-config', '--ignore-rules')
CONFIG = ('model_provider="openai"', 'project_doc_max_bytes=0', 'skills.include_instructions=false',
          'developer_instructions=""', 'web_search="disabled"', 'approval_policy="never"',
          'analytics.enabled=false', 'notify=[]', 'agents.enabled=false',
          'tools.experimental_request_user_input.enabled=false', 'tools.update_plan.enabled=false')
DISABLE = ('apps', 'plugins', 'hooks', 'shell_tool', 'multi_agent', 'multi_agent_v2',
           'browser_use', 'computer_use', 'in_app_local_automation', 'mcp_connection_sharing',
           'image_generation')
INSTRUCTION = ('本次仅向工作台查询交付状态。请仅调用一次 delivery_probe 的 read_delivery_snapshot，'
               '必要时先查找该工具。不要执行命令，不要推测仓库内容或写入结果。'
               '只依据这一次返回的摘要回答，遇到未知或无权如实说明。')


def environment():
    allowed = {'PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'OS', 'SYSTEMDRIVE', 'PROGRAMDATA',
               'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'TEMP', 'TMP', 'HOMEDRIVE', 'HOMEPATH', 'HOME',
               'USERNAME', 'USERDOMAIN', 'PROGRAMFILES', 'PROGRAMFILES(X86)', 'PROGRAMW6432',
               'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS', 'CODEX_HOME', 'LANG', 'PYTHONDONTWRITEBYTECODE'}
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def check_instructions(env):
    # project_doc_max_bytes alone does not disable the client's global file.
    home = Path(env['CODEX_HOME']) if env.get('CODEX_HOME') else Path(env['USERPROFILE']) / '.codex'
    require(home.is_absolute(), 'home')
    for name in ('AGENTS.override.md', 'AGENTS.md'):
        try:
            (home / name).lstat()
        except FileNotFoundError:
            continue
        raise Unavailable('instructions')


def arguments(exe, cwd, env, cancelled, *, policy_dir, model=None, effort=None, probe_tool=True):
    check_instructions(env)
    path = Path(exe)
    require(os.name == 'nt' and path.is_absolute() and path.name.lower() == 'codex.exe', 'client')
    with path.open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha256').hexdigest() == CLI_SHA256, 'client')
    args = [item for name in DISABLE for item in ('--disable', name)]
    args.extend(item for option in CONFIG for item in ('-c', option))

    # Metadata commands lack exec's ignore switches. Keep them away from the
    # project, real login, session store and user-configured MCP endpoints.
    directory = Path(policy_dir).resolve(strict=True)
    metadata_home = directory / 'metadata'
    metadata_home.mkdir()
    isolated = dict(env, CODEX_HOME=str(metadata_home))

    def probe(*cmd):
        return _probe(exe, [*args, *cmd], directory, isolated, cancelled)

    require(not _servers(probe('mcp', 'list', '--json')), 'catalog')
    if probe_tool:
        settings = dict(command=sys.executable, args=['-I', '-B', '-u', '-X', 'utf8', str(
            Path(__file__).resolve().with_name('stdio_tool.py'))],
            env_vars=[ADDRESS, ADDRESS + '_PID'], enabled=True, enabled_tools=[TOOL], required=True,
            startup_readiness='connection', startup_timeout_sec=30, tool_timeout_sec=55)
        for key, value in settings.items():
            args.extend(['-c', f'mcp_servers.{SERVER}.{key}=' + json.dumps(value)])
    # The pinned CLI derives additional tools from the bundled model catalog,
    # independently of shell_tool. Keep its native thread store for resume.
    args.extend(['-c', 'features.multi_agent_v2={enabled=false,disable_native_tools=true}'])
    allowed = CODEX_REMAINING | {'sqlite'}
    for name, enabled in _features(probe('features', 'list')).items():
        if enabled and name not in allowed:
            require(name.replace('_', '').isalnum(), 'features')
            args.extend(['--disable', name])
    effective = _features(probe('features', 'list'))
    require(all(effective.get(name) is False for name in DISABLE)
            and all(not enabled or name in allowed for name, enabled in effective.items()), 'features')
    catalog = _restricted_catalog(path, directory, isolated, cancelled, directory, model, effort)
    args.extend(['-c', 'model_catalog_json=' + json.dumps(str(catalog))])
    raw = probe('mcp', 'list', '--json')
    if not probe_tool:
        require(not _servers(raw), 'catalog')
        return args
    require({k for k, v in _servers(raw).items() if v} == {SERVER}, 'catalog')
    transport = next(row['transport'] for row in json.loads(raw) if row['name'] == SERVER)
    require(transport['type'] == 'stdio' and not transport.get('env') and
            all(transport[k] == settings[k] for k in ('command', 'args', 'env_vars')), 'transport')
    return args


def verified(output, receipt):
    """Accept one ordered read followed by a single terminal turn."""
    if not receipt:
        return False
    call_id = None
    completed = ended = False
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            return False
        if ended or not isinstance(event, dict):
            return False
        kind = event.get('type')
        if kind == 'turn.completed' and 'item' not in event:
            if not completed:
                return False
            ended = True
            continue
        if kind in ('thread.started', 'turn.started') and 'item' not in event:
            if call_id is not None:
                return False
            continue
        item = event.get('item')
        if kind not in ('item.started', 'item.updated', 'item.completed') or not isinstance(item, dict):
            return False
        if item.get('type') in ('reasoning', 'agent_message'):
            continue
        if (item.get('type') != 'mcp_tool_call' or item.get('server') != SERVER
                or item.get('tool') != TOOL or item.get('arguments') not in ({}, None, '{}')
                or not isinstance(item.get('id'), str) or not item['id']):
            return False
        if kind == 'item.started' and call_id is None:
            call_id = item['id']
        elif (kind == 'item.completed' and not completed and item['id'] == call_id
              and item.get('status') == 'completed' and not item.get('error')
              and receipt in json.dumps(item.get('result'))):
            completed = True
        else:
            return False
    return ended
