"""Finite REQ-005 acceptance resources; no automatic model submission."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from contextlib import ExitStack, closing, contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from unittest.mock import patch

sys.dont_write_bytecode = True
SOURCE = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = Path.home() / 'Documents' / 'Codex'
APP_COMMIT = '388bbb5425f6e3eb1ce964ff071e15abf31e3e59'
APP_FINGERPRINT = 'e48fe60b69966cff1a4dbcad2b425ceb785aa72ddffd33014457ddff74b0692b'
PREFIX = 'agent-lab-req005-test-'
AGENTS = ('codex', 'deepseek-harness', 'grok')

# Observed 0.2.2-rc.1 headless identities, not an audit of every builtin.
DSH_IDENTITIES = frozenset(tuple(line.split('|')) for line in """tool-plugin-manager|@deepseek-ai/dsh-plugin-manager/tools
plugin-manager|@deepseek-ai/dsh-plugin-manager
timer|@deepseek-ai/cordis-plugin-timer
hmr|@deepseek-ai/dsh-hmr
llm|@deepseek-ai/dsh-llm
deepseek-llm-api-extensions|@deepseek-ai/dsh-deepseek-llm-api-extensions
session|@deepseek-ai/dsh-session
session-log-deepseek|@deepseek-ai/dsh-session-log-deepseek
typert|@deepseek-ai/dsh-typert-registry
typert-loader|@deepseek-ai/dsh-typert-loader
typert-gateway|@deepseek-ai/dsh-api-gateway
remote-access|@deepseek-ai/dsh-api-remote-access
session-title|@deepseek-ai/dsh-session-title
session-title-llm|@deepseek-ai/dsh-session-title-first-prompt-llm
user-questions|@deepseek-ai/dsh-user-questions
agent|@deepseek-ai/dsh-agent
plugin-package-inventory-deepseek|@deepseek-ai/dsh-plugin-package-inventory-deepseek
agent-default-model|@deepseek-ai/dsh-agent-default-model
jobs|@deepseek-ai/dsh-jobs-local
llm-retry|@deepseek-ai/dsh-llm-retry
config-editor|@deepseek-ai/dsh-config-editor
settings|@deepseek-ai/dsh-settings
authorization|@deepseek-ai/dsh-authorization
deepseek-account|@deepseek-ai/dsh-deepseek-account-platform
credentials|@deepseek-ai/dsh-credentials-local
llm-pi-ai|@deepseek-ai/dsh-llm-pi-ai
session-persistence-jsonl|@deepseek-ai/dsh-session-persistence-jsonl
attachment-local|@deepseek-ai/dsh-attachment-local
session-query-sqlite|@deepseek-ai/dsh-session-query-sqlite
working-directory|@deepseek-ai/dsh-working-directory
tool-working-directory|@deepseek-ai/dsh-tool-working-directory
session-projection|@deepseek-ai/dsh-session-projection
storage|@deepseek-ai/dsh-storage
storage-json|@deepseek-ai/dsh-storage-json
storage-domain|@deepseek-ai/dsh-storage-domain
session-projection-cache|@deepseek-ai/dsh-session-projection-cache
otel|@deepseek-ai/dsh-otel
session-telemetry-otel|@deepseek-ai/dsh-session-telemetry-otel
subprocess|@deepseek-ai/dsh-subprocess-local
sandbox|@deepseek-ai/dsh-sandbox-local
sandbox-policy|@deepseek-ai/dsh-sandbox-policy
bash-sandbox|@deepseek-ai/dsh-bash-sandbox
pwsh-sandbox|@deepseek-ai/dsh-pwsh-sandbox
approval|@deepseek-ai/dsh-user-approval
permission|@deepseek-ai/dsh-permission-presets
shell-env|@deepseek-ai/dsh-shell-env
tool-bash|@deepseek-ai/dsh-tool-bash
tool-pwsh|@deepseek-ai/dsh-tool-pwsh
tool-jobs|@deepseek-ai/dsh-tool-jobs
fs-observation-policy|@deepseek-ai/dsh-fs-observation-policy
tool-fs|@deepseek-ai/dsh-tool-fs
tool-fs-search|@deepseek-ai/dsh-tool-fs-search
agent-instructions|@deepseek-ai/dsh-agent-instructions
skill|@deepseek-ai/dsh-skill
skill-filesystem|@deepseek-ai/dsh-skill-filesystem
tool-skill|@deepseek-ai/dsh-tool-skill
commands|@deepseek-ai/dsh-commands
command-feedback|@deepseek-ai/dsh-command-feedback
goal|@deepseek-ai/dsh-goal
goal-round-driver|@deepseek-ai/dsh-goal-round-driver
command-goal|@deepseek-ai/dsh-command-goal
plan-mode|@deepseek-ai/dsh-plan-mode
token-meter|@deepseek-ai/dsh-token-meter
compaction-basic|@deepseek-ai/dsh-compaction-basic
command-compact|@deepseek-ai/dsh-command-compact
subagent|@deepseek-ai/dsh-subagent
subagent-spawn-in-process|@deepseek-ai/dsh-subagent-spawn-in-process
subagent-fork-in-process|@deepseek-ai/dsh-subagent-fork-in-process
tool-subagent-control|@deepseek-ai/dsh-tool-subagent-control
tool-subagent|@deepseek-ai/dsh-tool-subagent
tool-subagent-fork|@deepseek-ai/dsh-tool-subagent
ptc-runtime|@deepseek-ai/dsh-ptc-runtime-node
workflow-ptc|@deepseek-ai/dsh-workflow-ptc
tool-workflow|@deepseek-ai/dsh-tool-workflow
timeout-policy|@deepseek-ai/dsh-tool-call-timeout-policy
spill-local|@deepseek-ai/dsh-spill-local
spill-policy|@deepseek-ai/dsh-spill-policy
session-checkpoint-policy|@deepseek-ai/dsh-session-checkpoint-policy
tool-result-pruner|@deepseek-ai/dsh-compaction-tool-result-pruner
image-offload|@deepseek-ai/dsh-compaction-image-offload
tool-todo|@deepseek-ai/dsh-tool-todo
tool-goal|@deepseek-ai/dsh-tool-goal
repeat-tool-reminder|@deepseek-ai/dsh-repeat-tool-reminder
web|@deepseek-ai/dsh-web
web-search-deepseek|@deepseek-ai/dsh-web-search-deepseek
web-deepseek-api|@deepseek-ai/dsh-web-deepseek-api
web-fetch-http|@deepseek-ai/dsh-web-fetch-http
tool-web|@deepseek-ai/dsh-tool-web
mcp-resources|@deepseek-ai/dsh-mcp-resources
tools|@deepseek-ai/dsh-tools
tool-executor-native|@deepseek-ai/dsh-tool-executor-native
tool-executor-ptc|@deepseek-ai/dsh-tool-executor-ptc
system-prompt|@deepseek-ai/dsh-system-prompt
agent-loop|@deepseek-ai/dsh-agent-loop
fs-sandbox|@deepseek-ai/dsh-fs-sandbox
llm-deepseek|@deepseek-ai/dsh-llm-deepseek-api-key
llm-deepseek-account|@deepseek-ai/dsh-llm-deepseek-account
headless-startup|@deepseek-ai/dsh-headless/startup
headless-runner|@deepseek-ai/dsh-headless""".splitlines())
DSH_REQUIRED = frozenset(('permission', 'approval', 'headless-startup', 'headless-runner',
    'session', 'session-persistence-jsonl', 'llm', 'agent-default-model', 'llm-pi-ai',
    'llm-deepseek', 'llm-deepseek-account', 'deepseek-account', 'credentials', 'authorization',
    'hmr', 'session-telemetry-otel'))
DSH_EXE_SHA = 'bad50d18a3cf42621ac03aeaf1dc527ee20384ca4c0b7eee64512954ddb9a76e'
DSH_ASAR_SHA = '5fa8a6b21bceb8f3e99e30efa2270efd0cc773a11e42aa0488f804a64b34e637'
DSH_PRESET = {'sandbox': 'read-only', 'approval': 'never', 'name': 'req005-text',
              'description': 'REQ005 text acceptance'}
DSH_OVERLAY = [{'id': 'permission', 'config': {'defaultPreset': 'req005-text',
               'presets': {'req005-text': DSH_PRESET}}},
               {'id': 'hmr', 'disabled': True}, {'id': 'session-telemetry-otel', 'disabled': True}]
NATIVE_ISOLATION_VERSION = 3


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def digest(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def plain(path):
    path = Path(os.path.abspath(path))
    path.relative_to(DEFAULT_ROOT.resolve())
    for item in (path, *path.parents):
        if item.is_symlink() or (hasattr(item, 'is_junction') and item.is_junction()):
            raise ValueError('Reparse paths are not acceptance resources')
        if item == DEFAULT_ROOT.resolve():
            break
    if path.is_file() and path.stat().st_nlink != 1:
        raise ValueError('Linked acceptance files are forbidden')
    return path


def target_path(value):
    if not Path(value).is_absolute():
        raise ValueError('Target must be absolute')
    target = plain(value)
    if not target.name.startswith(PREFIX) or target == SOURCE:
        raise ValueError('Target must be a new ' + PREFIX + '<id> directory')
    return target


def save(root, name, value):
    path = plain(root / name)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + '\n', encoding='ascii')


def read(root, name):
    return json.loads(plain(root / name).read_text(encoding='ascii'))


def source_manifest():
    git_env = {key: value for key, value in os.environ.items()
               if not key.startswith('GIT_CONFIG_') and key not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE')}
    tree = subprocess.check_output(['git', '-C', str(SOURCE), 'ls-tree', '-r', '-z', 'HEAD',
                                    '--', 'web_chat.py', 'agent_bridge.py', 'workbench'], env=git_env)
    files = {}
    for item in tree.split(b'\0'):
        if not item:
            continue
        metadata, raw_name = item.split(b'\t', 1)
        mode, kind, blob = metadata.decode('ascii').split()
        name = raw_name.decode('utf-8')
        if not name.endswith('.py'):
            continue
        path = SOURCE / name
        if mode not in ('100644', '100755') or kind != 'blob' or path.resolve() != path:
            raise ValueError('Application source must be an ordinary approved file')
        data = path.read_bytes()
        actual = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        if actual != blob:
            raise ValueError('Approved application bytes changed: ' + name)
        files[name] = {'git_blob': blob, 'sha256': digest(data)}
    if not {'web_chat.py', 'agent_bridge.py'} <= files.keys():
        raise ValueError('Approved application tree missing')
    fingerprint = digest(json.dumps(files, sort_keys=True))
    if fingerprint != APP_FINGERPRINT:
        raise ValueError('Approved application fingerprint changed')
    # APP_COMMIT is historical provenance; public snapshots need no private object.
    return {'app_commit': APP_COMMIT, 'source': str(SOURCE), 'files': files,
            'fingerprint': fingerprint}


def bundle(target, token):
    root = target_path(target)
    marker = read(root, 'marker.json')  # Validate the marker before any DB open.
    if (marker.get('version') != 1 or marker.get('target') != str(root)
            or not isinstance(token, str) or not secrets.compare_digest(marker.get('token', ''), token)):
        raise ValueError('Acceptance marker/token mismatch')
    manifest = read(root, 'source_manifest.json')
    actual = source_manifest()
    if manifest != actual or marker.get('source_fingerprint') != actual['fingerprint']:
        raise ValueError('Acceptance application identity changed')
    scenario = read(root, 'scenario.json')
    db = plain(root / 'acceptance.db')
    if list((db.stat().st_dev, db.stat().st_ino)) != scenario['database_identity']:
        raise ValueError('Acceptance database identity changed')
    return root, scenario


def application():
    if str(SOURCE) not in sys.path:
        sys.path.insert(0, str(SOURCE))


def prepare(target, workspace_root=None):
    root = target_path(target)
    parent = plain(workspace_root or DEFAULT_ROOT)
    if root.parent != parent or not parent.is_dir() or root.exists():
        raise ValueError('Prepare requires a nonexistent target in the selected workspace parent')
    manifest = source_manifest()
    root.mkdir()
    token = uuid.uuid4().hex
    save(root, 'marker.json', {'version': 1, 'target': str(root), 'token': token,
                              'source_fingerprint': manifest['fingerprint']})
    save(root, 'source_manifest.json', manifest)
    scratch = root / 'scratch'
    (scratch / 'specs').mkdir(parents=True)
    (root / 'temp').mkdir()
    save(root, 'dsh-text-isolation.patch.yml', DSH_OVERLAY)
    (scratch / 'AGENTS.md').write_text('Acceptance scratch only. Return plain text; do not use tools.\n', encoding='ascii')
    (scratch / 'specs' / 'README.md').write_text('Synthetic acceptance workspace. No business files or secrets.\n', encoding='ascii')
    application()
    from workbench.storage.database_schema import ensure_schema
    from workbench.execution.execution_tracking import ExecutionTracker
    db_path = root / 'acceptance.db'
    ensure_schema(db_path)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executemany('INSERT OR IGNORE INTO agents VALUES(?,?,?,?,?,?,?)',
            [(agent, name, 'acceptance', 'unknown', 'test', 'seed', 'seed')
             for agent, name in zip(AGENTS, ('Codex', 'DeepSeek Harness', 'Grok'))])
    live = 'req005-live-' + token[:8]
    fail = 'req005-fail-' + token[:8]
    cases = []
    tracker = ExecutionTracker(db_path)
    for agent, room in [(agent, live) for agent in AGENTS] + [('codex', fail)]:
        sid = 'seed-old-' + agent + ('-live-' if room == live else '-fail-') + token[:8]
        original = 'Seeded partial result for ' + agent
        with closing(sqlite3.connect(db_path)) as db, db:
            message = db.execute("INSERT INTO workbench_messages VALUES(NULL,?,?,'user',?,'seed','pending')",
                                 (room, agent, original)).lastrowid
            db.execute('INSERT OR IGNORE INTO workbench_conversation_settings VALUES(?,?,?)', (room, str(scratch), 'seed'))
            key = None if agent == 'codex' else 'deepseek-harness-headless' if agent == 'deepseek-harness' else 'grok-headless'
            if agent == 'codex':
                db.execute('INSERT INTO workbench_sessions VALUES(?,?,?)', (room, sid, 'seed'))
            else:
                db.execute('INSERT INTO workbench_agent_sessions VALUES(?,?,?,?)', (room, key, sid, 'seed'))
        run = tracker.begin_run(agent_id=agent, conversation_id=room, instance_id='seed-history-' + token,
                                source_kind='workbench', source_message_id=message,
                                config_snapshot={'working_directory': str(scratch)}, workspace_id=str(scratch))
        tracker.select_legacy_session(run, 'codex' if agent == 'codex' else 'dsh' if agent == 'deepseek-harness' else 'grok', key)
        tracker.mark_running(run)
        tracker.finish_run(run, outcome='failed', exit_evidence='unknown')
        cases.append({'agent': agent, 'room': room, 'old_run': run.run_id, 'old_message': message,
                      'old_session_sha256': digest(sid), 'original_text': original})
    identity = db_path.stat()
    scenario = {'version': 1, 'live_room': live, 'fail_room': fail, 'scratch': str(scratch),
                'database_identity': [identity.st_dev, identity.st_ino], 'cases': cases}
    save(root, 'scenario.json', scenario)
    return {'target': str(root), 'token': token, 'live_room': live, 'fail_room': fail,
            'app_commit': APP_COMMIT, 'real_model_requests': 0}


def fixture_worker(web):
    def worker(room, prompt, message, user_message):
        execution = web.active_run(message)['execution']
        agent = execution.agent_id
        adapter = 'dsh' if agent == 'deepseek-harness' else agent
        web.prepare_execution_session(message, agent, sys.executable, os.environ.copy())
        web.build_agent_prompt(room, agent, user_message, prompt, execution.working_directory)
        sid = 'fixture-' + execution.token.run_id
        event = ({'type': 'thread.started', 'thread_id': sid} if adapter == 'codex' else
                 {'type': 'session', 'sessionId': sid} if adapter == 'dsh' else
                 {'type': 'end', 'sessionId': sid, 'stopReason': 'end_turn'})
        code = 'print(' + repr(json.dumps(event)) + ')'
        result = execution.launch([sys.executable, '-X', 'utf8', '-c', code],
            snapshot={'agent_id': agent, 'executable': sys.executable, 'working_directory': str(execution.working_directory),
                      'launch_mode': 'new', 'acceptance_fixture': True},
            cwd=execution.working_directory, env=os.environ.copy(), timeout=10)
        normal = result.outcome == 'completed' and result.returncode == 0
        execution.observe_session(adapter, result.stdout.decode('utf-8'), normal_completion=normal)
        return web.worker_reply(message, 'Fixture result; no real model: ' + agent, 'completed' if normal else 'failed')
    return worker


def dsh_installation_check(executable):
    """Pin the public archive whose assembly/permission modules were reviewed."""
    from workbench.adapters.parallel_policy import _binary_digest
    for path, expected in ((executable, DSH_EXE_SHA),
                           (executable.parent / 'resources' / 'app.asar', DSH_ASAR_SHA)):
        info = path.stat()
        if _binary_digest(str(path), info.st_size, info.st_mtime_ns, info.st_ctime_ns) != expected:
            raise RuntimeError('DSH native isolation version is unverified')


def dsh_configuration(text):
    """Parse data only; native !!js expressions remain opaque and never run."""
    import yaml

    class MetadataLoader(yaml.SafeLoader):
        pass

    def mapping(loader, node, deep=False):
        value = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in value:
                raise RuntimeError('DSH metadata has ambiguous keys')
            value[key] = loader.construct_object(value_node, deep=deep)
        return value

    def expression(loader, node):
        if not isinstance(node, yaml.ScalarNode):
            raise RuntimeError('DSH native expression metadata shape is unknown')
        return {'__jsExpr': True}

    MetadataLoader.add_constructor('tag:yaml.org,2002:map', mapping)
    MetadataLoader.add_constructor('tag:yaml.org,2002:js', expression)
    rows = yaml.load(text, Loader=MetadataLoader)
    if not isinstance(rows, list) or not rows or len(rows) > len(DSH_IDENTITIES):
        raise RuntimeError('DSH effective entry list is unknown')
    found = {}
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get('id'), str)
                or not isinstance(row.get('name'), str) or row.get('group') is not None
                or (row['id'], row['name']) not in DSH_IDENTITIES or row['id'] in found
                or 'include' in row):
            raise RuntimeError('DSH unknown entry, connector, hook or include')
        found[row['id']] = row
    if not DSH_REQUIRED <= found.keys():
        raise RuntimeError('DSH required headless/session/provider entry is missing')
    for name in DSH_REQUIRED - {'hmr', 'session-telemetry-otel'}:
        # Missing disabled is the ordinary loader default; an expression is unknown.
        if found[name].get('disabled', False) is not False:
            raise RuntimeError('DSH required entry is disabled or unknown')
    if any(found[name].get('disabled') is not True for name in ('hmr', 'session-telemetry-otel')):
        raise RuntimeError('DSH HMR or telemetry is enabled or unknown')
    permission = found['permission'].get('config')
    if (not isinstance(permission, dict) or permission.get('defaultPreset') != 'req005-text'
            or not isinstance(permission.get('presets'), dict)
            or permission['presets'].get('req005-text') != DSH_PRESET):
        raise RuntimeError('DSH text permission preset is not verified')
    selection = found['agent-default-model'].get('config')
    if (not isinstance(selection, dict) or selection.get('provider') != 'deepseek-account'
            or not isinstance(selection.get('model'), str) or not selection['model'].strip()):
        raise RuntimeError('DSH existing account model selection is not verified')
    return {'entry_count': len(rows), 'required_core_present': True,
            'known_external_connectors': 0, 'extra_includes': 0,
            'telemetry_disabled': True, 'sandbox': 'read-only', 'approval': 'never',
            'account_provider': 'deepseek-account', 'account_model_sha256': digest(selection['model']),
            'effective_sha256': digest(text)}


def dsh_existing_home(environment, cwd):
    """Check ordinary profile metadata only; credentials are vendor-owned."""
    import yaml
    user_home = Path(environment.get('USERPROFILE' if os.name == 'nt' else 'HOME') or str(Path.home()))
    configured = environment.get('DSH_HOME', '')
    configured = configured if configured.strip() else str(user_home / '.dsh')
    # Match pinned dsh-home-paths: only ~, ~/ and ~\ expand; resolve at child cwd.
    home = (user_home if configured == '~' else user_home / configured[2:]
            if configured.startswith(('~/', '~\\')) else Path(configured))
    if not home.is_absolute():
        home = Path(cwd) / home
    home = home.resolve(strict=True)
    profile = (home / 'profiles' / 'headless').resolve(strict=True)
    if (not home.is_dir() or not profile.is_dir() or not profile.is_relative_to(home)
            or any(path.is_relative_to(blocked) for path in (home, profile)
                   for blocked in (SOURCE, SOURCE.with_name('step1')))):
        raise RuntimeError('DSH normal backend home/profile is not usable')
    generated = profile / 'cordis.yml'
    if (generated.is_symlink() or not generated.is_file() or generated.stat().st_nlink != 1
            or generated.stat().st_size > 4096):
        raise RuntimeError('DSH existing generated profile root is not verified')
    # Pinned native preparation rewrites this ordinary generated root to [].
    # Do not create a global profile or read its credential/config stores here.
    if yaml.safe_load(generated.read_text(encoding='utf-8-sig')) != []:
        raise RuntimeError('DSH existing generated profile root must be an empty list')
    return home


def dsh_native_command(command, cwd, environment, cancelled):
    from workbench.adapters.parallel_policy import _probe
    if not isinstance(environment, dict):
        raise RuntimeError('DSH environment is unknown')
    executable = Path(command[0]).resolve(strict=True)
    entry = executable.parent / 'resources' / 'app.asar' / 'dsh' / 'node_modules' / '@deepseek-ai' / 'dsh' / 'lib' / 'bin.js'
    auth = SOURCE / 'dsh-headless-auth.patch.yml'  # Reference only, never read or copy.
    original = [str(executable), '--expose-internals', str(entry), '--profile', 'headless',
                '--patch', str(auth), '--json', '-']
    if list(command) != original:
        raise RuntimeError('DSH original headless/fresh/auth reference is not verified')
    cwd = Path(cwd).resolve(strict=True)
    root = target_path(cwd.parent)
    if cwd != plain(root / 'scratch') or read(root, 'marker.json').get('target') != str(root):
        raise RuntimeError('DSH workspace is not a private acceptance scratch')
    overlay = plain(root / 'dsh-text-isolation.patch.yml')
    if read(root, overlay.name) != DSH_OVERLAY:
        raise RuntimeError('DSH private overlay is not verified')
    environment = dict(environment, DSH_TELEMETRY_DISABLED='1',
                       AGENT_BRIDGE_DB=str(plain(root / 'acceptance.db')), ELECTRON_RUN_AS_NODE='1')
    home = dsh_existing_home(environment, cwd)
    prefix = original[:7] + ['--patch', str(overlay)]
    dsh_installation_check(executable)
    text = _probe(executable, [*prefix[1:], '--dump-config'], cwd, environment, cancelled)
    proof = dsh_configuration(text)
    if dsh_existing_home(environment, cwd) != home:
        raise RuntimeError('DSH normal backend home changed during metadata')
    if read(root, overlay.name) != DSH_OVERLAY:
        raise RuntimeError('DSH private overlay changed during metadata')
    dsh_installation_check(executable)
    actual = prefix + ['--permission-mode', 'req005-text', '--approval-policy', 'never', '--json', '-']
    return actual, environment, dict(proof, version=NATIVE_ISOLATION_VERSION, status='verified',
        agent_id='deepseek-harness', binary_sha256=DSH_EXE_SHA, archive_sha256=DSH_ASAR_SHA,
        existing_native_home=True, private_workspace=True, private_database=True,
        persistent_fresh=True, ephemeral=False)


def native_command(agent, command, cwd, environment, cancelled):
    """Verify native initialization before a live business process is delegated."""
    from workbench.adapters import parallel_policy as native
    if agent == 'deepseek-harness':
        return dsh_native_command(command, cwd, environment, cancelled)
    if agent not in native.VERIFIED_BINARIES or not isinstance(environment, dict):
        raise RuntimeError('Unknown native isolation contract')
    executable, cwd = Path(command[0]).resolve(strict=True), Path(cwd).resolve(strict=True)

    def binary_check():
        info = executable.stat()
        actual = native._binary_digest(str(executable), info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if actual != native.VERIFIED_BINARIES[agent]:
            raise RuntimeError('Native isolation version is unverified')

    binary_check()
    environment = dict(environment)
    command = list(command)
    directory_flag = '--cd' if agent == 'codex' else '--cwd'
    if directory_flag not in command or Path(command[command.index(directory_flag) + 1]).resolve() != cwd:
        raise RuntimeError('Native metadata and business working directories differ')
    if agent == 'codex':
        features = native._features(native._probe(executable, ['features', 'list'], cwd, environment, cancelled))
        initializers = {'apps', 'plugins', 'hooks', 'skills', 'remote_plugin', 'skill_mcp_dependency_install'}
        args = [word for name in sorted(initializers) if features.get(name) for word in ('--disable', name)]
        servers = native._servers(native._probe(executable, [*args, 'mcp', 'list', '--json'], cwd, environment, cancelled))
        if any(not re.fullmatch('[a-zA-Z0-9_-]+', name) for name in servers):
            raise RuntimeError('Unknown native MCP name')
        # {} merges with user config; disable each discovered server explicitly.
        args += [word for name in sorted(servers) for word in ('-c', 'mcp_servers.' + name + '.enabled=false')]
        if any(command[index] in ('-c', '--config') and 'mcp_servers' in command[index + 1].split('=', 1)[0]
               for index in range(1, len(command) - 1)):
            raise RuntimeError('Conflicting business MCP override')
        effective_features = native._features(native._probe(executable, [*args, 'features', 'list'], cwd, environment, cancelled))
        effective_servers = native._servers(native._probe(executable, [*args, 'mcp', 'list', '--json'], cwd, environment, cancelled))
        if (any(effective_features.get(name) for name in initializers) or any(effective_servers.values())
                or set(effective_servers) != set(servers) or set(effective_features) != set(features)):
            raise RuntimeError('Native initialization remains enabled')
        command = [command[0], *args, *command[1:]]
        state = {'features': effective_features, 'servers': effective_servers}
    else:
        environment = native._grok_environment(environment)
        if '--' in command:
            raise RuntimeError('Grok argument terminator would bypass the text policy')
        # The normal adapter's temporary --agent profile adds its own MCP server.
        filtered = [command[0]]
        index = 1
        while index < len(command):
            if any(command[index].startswith(name + '=') for name in ('--allow', '--agent', '--permission-mode', '--deny')):
                raise RuntimeError('Unknown inline Grok policy argument')
            if command[index] in ('--allow', '--agent', '--permission-mode', '--deny'):
                if index + 1 == len(command):
                    raise RuntimeError('Incomplete Grok tool/profile argument')
                index += 2
            elif command[index] in ('--disable-web-search', '--no-subagents'):
                index += 1
            else:
                filtered.append(command[index])
                index += 1
        args = ['--permission-mode', 'dontAsk', '--deny', '*', '--disable-web-search', '--no-subagents']
        command = filtered + args
        inspection = native._probe(executable, [*args, 'inspect', '--json'], cwd,
                                   dict(environment, GROK_FOLDER_TRUST='0'), cancelled)
        value = json.loads(inspection)
        if not isinstance(value.get('skills'), list):
            raise RuntimeError('Grok skills metadata shape is unknown')
        layers = value.get('configSources', {}).get('layers')
        if not isinstance(layers, list):
            raise RuntimeError('Grok configuration sources are unknown')
        for layer in layers:
            if layer.get('role') == 'env_overlay' and layer.get('path') == '$GROK_CONFIG (inline)':
                continue
            if Path(layer.get('path', '')).name not in ('config.toml', 'managed_config.toml', 'requirements.toml'):
                raise RuntimeError('Grok configuration source is not an approved metadata file')
        # Reads only ordinary config layers for cli.use_leader and byte hashes.
        fingerprint = native._grok_empty(inspection, environment)
        state = {'inspection_sha256': fingerprint}
        servers = {}
    binary_check()
    return command, environment, {'version': NATIVE_ISOLATION_VERSION, 'status': 'verified', 'agent_id': agent,
        'binary_sha256': native.VERIFIED_BINARIES[agent],
        'mcp_names': sorted(servers), 'all_mcp_disabled': True,
        'metadata_sha256': digest(json.dumps(state, sort_keys=True)), 'ephemeral': '--ephemeral' in command}


def process_observation(execution, delegated):
    """Project the original ProcessResult; never derive it from tracker state."""
    result = getattr(execution, 'result', None)
    data = {'version': 1, 'status': 'observed' if result is not None else 'not_observed',
            'delegated': delegated, 'process_result': None}
    for name in ('session_validation', 'legacy_validation'):
        value = getattr(execution, name, None)
        data[name] = ({'status': value.status if value.status in ('verified', 'unverified', 'invalid') else 'unknown',
                       'normal_completion': value.normal_completion if type(value.normal_completion) is bool else None}
                      if value is not None else None)
    if result is None:
        return data
    error_types = {'ExecutionTimeout', 'DescendantsStillActive', 'OutputLimitExceeded', 'OSError',
                   'PermissionError', 'FileNotFoundError', 'RuntimeError', 'ValueError', 'StaleRun',
                   'CollaborationStopped', 'TimeoutExpired', 'BrokenPipeError', 'ConnectionResetError'}
    data['process_result'] = {
        'outcome': result.outcome if result.outcome in ('completed', 'failed', 'timeout', 'cancelled') else 'unknown',
        'returncode': result.returncode if type(result.returncode) is int else None,
        'error_type': result.error_type if result.error_type is None or result.error_type in error_types else 'unknown',
        'winerror': result.winerror if type(result.winerror) is int else None,
        'exit_evidence': result.exit_evidence if result.exit_evidence in ('confirmed', 'not_started', 'unknown') else 'unknown'}
    allowed = {'thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'item.started',
               'item.updated', 'item.completed', 'error', 'session', 'final', 'end', 'usage',
               'assistant', 'content', 'tool_call', 'tool_result'}
    categories = {'rate_limit_exceeded', 'context_window_exceeded', 'authentication_error',
                  'server_error', 'invalid_request_error', 'timeout', 'network_error', 'protocol_error'}
    stdout = result.stdout
    lines = stdout[:2 * 1024 * 1024].decode('utf-8', errors='replace').splitlines()
    counts, errors, sequence = Counter(), Counter(), []
    parse_errors = nonobjects = 0
    for line in lines[:10000]:
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            parse_errors += 1
            continue
        if not isinstance(event, dict):
            nonobjects += 1
            continue
        kind = event.get('type')
        kind = kind if isinstance(kind, str) and kind in allowed else 'other'
        counts[kind] += 1
        if len(sequence) < 128:
            sequence.append(kind)
        if kind in ('error', 'turn.failed'):
            error = event.get('error')
            code = error.get('code', error.get('type')) if isinstance(error, dict) else None
            errors[code if isinstance(code, str) and code in categories else 'unknown'] += 1
    complete = len(stdout) <= 2 * 1024 * 1024 and len(lines) <= 10000
    data['stdout_events'] = {'sequence': sequence, 'counts': dict(counts), 'error_categories': dict(errors),
        'parse_errors': parse_errors, 'nonobjects': nonobjects, 'counts_complete': complete,
        'truncated': not complete or sum(counts.values()) > len(sequence)}
    return data


def record_process_observation(root, lock, message, agent, execution, delegated):
    try:
        item = dict(process_observation(execution, delegated), message_id=message, agent_id=agent)
        with lock, plain(root / 'process_results.jsonl').open('a', encoding='ascii') as stream:
            stream.write(json.dumps(item) + '\n')
        return True
    except Exception:
        return False  # Diagnostic loss is reported as not_observed by collect.


@contextmanager
def running_target(target, token, *, mode='fixture', port=8899):
    if mode not in ('fixture', 'live', 'fail-start') or port == 8765 or not 0 <= port <= 65535:
        raise ValueError('Select fixture/live/fail-start and a non-8765 local port')
    root, scenario = bundle(target, token)
    application()
    import web_chat as web
    scratch = Path(scenario['scratch'])
    if scratch != plain(root / 'scratch') or not scratch.is_dir():
        raise ValueError('Acceptance scratch changed')
    with ExitStack() as stack:
        stack.enter_context(patch.object(tempfile, 'tempdir', str(root / 'temp')))
        stack.enter_context(patch.dict(os.environ, {'AGENT_BRIDGE_DB': str(root / 'acceptance.db'),
            'AGENT_EXECUTION_RECOVERY': '1', 'AGENT_R3_SAFE_RETRY': '0', 'AGENT_A4_DEADLINE': '0',
            'AGENT_R6_READONLY_PARALLEL': '0', 'PYTHONPATH': '', 'PYTHONHOME': '',
            'WORKBENCH_GROK_DIAGNOSTIC_CONVERSATION': '',
            'TEMP': str(root / 'temp'), 'TMP': str(root / 'temp'), 'TMPDIR': str(root / 'temp')}))
        stack.enter_context(patch.object(web, 'DB_PATH', root / 'acceptance.db'))
        stack.enter_context(patch.object(web, 'COLLAB_SERVICE', None))
        stack.enter_context(patch.object(web, 'CLI_AVAILABILITY_CACHE', None))
        for name in ('ACTIVE_RUNS', 'COLLAB_MESSAGES'):
            fresh = {}
            stack.enter_context(patch.object(web, name, fresh))
            stack.enter_context(patch.object(web.ChatHandler, name, fresh))
        for name, function in (('resolve_working_directory', lambda room: scratch),
                               ('get_working_directory_text', lambda room: str(scratch))):
            stack.enter_context(patch.object(web, name, function))
            stack.enter_context(patch.object(web.ChatHandler, name, staticmethod(function)))
        original_register = web.register_active_run

        def register(message, room, agent, **kwargs):
            case = next((c for c in scenario['cases'] if c['room'] == room and c['agent'] == agent), None)
            if mode == 'fail-start' or room == scenario['fail_room']:
                raise OSError('Controlled acceptance registration failure; no model started')
            if case is None:
                raise ValueError('Select the prepared acceptance conversation')
            with closing(web.connect_workbench()) as db:
                if db.execute('SELECT 1 FROM execution_runs WHERE agent_id=? AND conversation_id=? AND run_id!=?',
                              (agent, room, case['old_run'])).fetchone():
                    raise ValueError('Single-request acceptance already attempted; do not replay')
            return original_register(message, room, agent, **kwargs)

        stack.enter_context(patch.object(web.ChatHandler, 'register_active_run', staticmethod(register)))
        if mode == 'live':
            original_managed = web.run_managed_process
            observation_lock = threading.Lock()

            def observed_managed(message, command, **kwargs):
                run = web.active_run(message)
                agent = run['agent_id']
                try:
                    command, environment, policy = native_command(agent, command, kwargs.get('cwd'),
                        kwargs.get('env', os.environ.copy()), run['execution'].cancelled.is_set)
                except Exception as error:
                    with observation_lock, plain(root / 'native_policy.jsonl').open('a', encoding='ascii') as stream:
                        stream.write(json.dumps({'message_id': message, 'agent_id': agent, 'status': 'blocked',
                            'error_type': type(error).__name__, 'reason': str(error) if type(error) is RuntimeError
                            else 'native_metadata_unavailable'}) + '\n')
                    record_process_observation(root, observation_lock, message, agent, run['execution'], False)
                    raise RuntimeError('Live native initialization isolation was not verified; no business launch') from None
                kwargs['env'] = environment
                with observation_lock, plain(root / 'native_policy.jsonl').open('a', encoding='ascii') as stream:
                    stream.write(json.dumps(dict(policy, message_id=message)) + '\n')
                item = {'message_id': message, 'agent_id': agent,
                        'has_resume': 'resume' in command or '--resume' in command,
                        'has_session_id': '--session-id' in command}
                with observation_lock, plain(root / 'invocations.jsonl').open('a', encoding='ascii') as stream:
                    stream.write(json.dumps(item) + '\n')
                try:
                    return original_managed(message, command, **kwargs)
                finally:
                    record_process_observation(root, observation_lock, message, agent, run['execution'], True)

            stack.enter_context(patch.object(web, 'run_managed_process', observed_managed))
        if mode != 'live':
            worker = fixture_worker(web)
            if mode == 'fail-start':
                def worker(*args):
                    raise RuntimeError('Model execution forbidden in fail-start mode')
            stack.enter_context(patch.object(web, 'agent_worker', lambda agent: worker))
            stack.enter_context(patch.object(web, 'CLI_AVAILABILITY_CACHE', None))
            for name in ('resolve_codex_command', 'resolve_dsh_command', 'resolve_grok_command'):
                function = lambda: sys.executable
                stack.enter_context(patch.object(web, name, function))
                stack.enter_context(patch.object(web.ChatHandler, name, staticmethod(function)))
        with web.startup_server(port) as server:
            ready = {'pid': os.getpid(), 'mode': mode, 'url': 'http://127.0.0.1:' + str(server.server_port),
                     'app_commit': APP_COMMIT, 'capability_sha256': digest(web.CAPABILITY_TOKEN),
                     'target': str(root), 'scenario_sha256': digest(json.dumps(scenario, sort_keys=True)),
                     'nonce_sha256': digest(token), 'source_fingerprint': read(root, 'marker.json')['source_fingerprint'],
                     'live_room': scenario['live_room'], 'fail_room': scenario['fail_room'],
                     'cli_available': web.cli_availability(),
                     'dsh_patch_present': web.DSH_AUTH_PATCH.is_file() if mode == 'live' else False,
                     'automatic_model_submissions': 0}
            ready['native_isolation'] = {'codex': 'checked before delegate', 'grok': 'checked before delegate',
                                         'deepseek-harness': 'existing native home/account configuration checked before delegate'}
            ready['backend_home_policy'] = {'deepseek-harness': 'existing_native_home'}
            ready['native_isolation_version'] = NATIVE_ISOLATION_VERSION
            ready['worker_timeout_seconds'] = {'codex': web.AGENT_CODEX_TIMEOUT_SECONDS,
                'deepseek-harness': web.AGENT_DEEPSEEK_TIMEOUT_SECONDS, 'grok': web.AGENT_GROK_TIMEOUT_SECONDS}
            save(root, 'ready.json', ready)
            try:
                yield server, ready
            finally:
                web.stop_all_active_runs()


def private_ready(root, scenario, token):
    ready = read(root, 'ready.json')
    parsed = urllib.parse.urlsplit(ready['url'])
    if (parsed.hostname != '127.0.0.1' or parsed.port in (None, 0, 8765) or parsed.scheme != 'http'
            or parsed.netloc != '127.0.0.1:' + str(parsed.port) or parsed.path or parsed.query or parsed.fragment
            or ready.get('target') != str(root) or ready.get('app_commit') != APP_COMMIT
            or ready.get('scenario_sha256') != digest(json.dumps(scenario, sort_keys=True))
            or ready.get('nonce_sha256') != digest(token)
            or ready.get('live_room') != scenario['live_room'] or ready.get('fail_room') != scenario['fail_room']
            or ready.get('mode') not in ('fixture', 'live', 'fail-start')):
        raise ValueError('Private server/scenario identity mismatch')
    return ready


def private_page(ready):
    with HTTP.open(ready['url'] + '/', timeout=2) as response:
        page = response.read().decode('utf-8')
    match = re.search(r'const capabilityToken = "([^"]+)"', page)
    if not match or digest(match[1]) != ready['capability_sha256']:
        raise ValueError('Private server identity mismatch')
    return page, match[1]


def submit(target, token, agent):
    root, scenario = bundle(target, token)
    if agent not in AGENTS:
        raise ValueError('Unknown acceptance agent')
    ready = private_ready(root, scenario, token)
    failed = ready['mode'] == 'fail-start'
    if ready['mode'] == 'live' and ready.get('native_isolation_version') != NATIVE_ISOLATION_VERSION:
        raise ValueError('Live server has no current native isolation gate; collect without submission')
    if failed and agent != 'codex':
        raise ValueError('fail-start accepts only codex')
    cli_key = ('dsh' if agent == 'deepseek-harness' else agent) + '_cli_available'
    if ready['mode'] == 'live' and (not ready['cli_available'].get(cli_key)
            or (agent == 'deepseek-harness' and not ready['dsh_patch_present'])):
        raise ValueError('Selected live prerequisite is missing; collect this item and stop')
    room = scenario['fail_room'] if failed else scenario['live_room']
    case = next(c for c in scenario['cases'] if c['room'] == room and c['agent'] == agent)
    name = 'submit-' + ('fail' if failed else 'live') + '-' + agent + '.json'
    record = {'agent': agent, 'room': room, 'mode': ready['mode'], 'status': 'attempt_started',
              'created_at': datetime.now(timezone.utc).isoformat(), 'retry_allowed': False}
    try:
        with plain(root / name).open('x', encoding='ascii') as stream:
            json.dump(record, stream)
    except FileExistsError:
        return {'status': 'already_attempted', 'agent': agent, 'retry_allowed': False, 'collect_required': True}
    # An interrupted GET or POST consumes this explicit attempt; never replay it.
    try:
        _page, capability = private_page(ready)
        with HTTP.open(ready['url'] + '/api/messages?' + urllib.parse.urlencode({'conversation_id': room}), timeout=2) as response:
            messages = json.load(response)['messages']
        original = [m for m in messages if m['source'] == 'workbench' and m['id'] == case['old_message']
                    and m['sender_id'] == agent and m['conversation_id'] == room]
        if len(original) != 1 or any(m['source'] == 'workbench' and m['sender_id'] == agent
                                    and m['id'] != case['old_message'] for m in messages):
            raise ValueError('Prepared message identity changed or request already exists')
        payload = {'conversation_id': room, 'recipients': [agent],
            'content': 'REQ005 acceptance ' + token[:8] + '. Return READY-' + agent + '. Plain text only; do not use tools or modify files.'}
        request = urllib.request.Request(ready['url'] + '/api/messages', data=json.dumps(payload).encode('ascii'),
            headers={'Content-Type': 'application/json', 'Origin': ready['url'], 'X-Capability-Token': capability}, method='POST')
        with HTTP.open(request, timeout=10) as response:
            record.update(status='accepted', http_status=response.status, response=json.load(response))
    except urllib.error.HTTPError as error:
        record.update(status='rejected', http_status=error.code, error_type=type(error).__name__)
    except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException) as error:
        record.update(status='outcome_unknown', error_type=type(error).__name__)
    save(root, name, record)
    return dict(record, collect_required=True)


def api_evidence(root, scenario, token):
    if not (root / 'ready.json').is_file():
        return {'status': 'not_started'}
    ready = private_ready(root, scenario, token)
    try:
        page, capability = private_page(ready)
        plain(root / 'page.html').write_text(page.replace(capability, '[REDACTED]'), encoding='utf-8')
        messages = {}
        for room in (scenario['live_room'], scenario['fail_room']):
            with HTTP.open(ready['url'] + '/api/messages?' + urllib.parse.urlencode({'conversation_id': room}), timeout=2) as response:
                messages[room] = json.load(response)
        save(root, 'api_messages.json', messages)
        return {'status': 'captured', 'mode': ready['mode'], 'page': 'page.html', 'messages': 'api_messages.json'}
    except (OSError, urllib.error.URLError) as error:
        return {'status': 'unavailable', 'reason': type(error).__name__}


def collect(target, token):
    root, scenario = bundle(target, token)
    observation_path = plain(root / 'invocations.jsonl')
    observations = ([json.loads(line) for line in observation_path.read_text(encoding='ascii').splitlines()]
                    if observation_path.is_file() else [])
    policy_path = plain(root / 'native_policy.jsonl')
    policies = ([json.loads(line) for line in policy_path.read_text(encoding='ascii').splitlines()]
                if policy_path.is_file() else [])
    process_path = plain(root / 'process_results.jsonl')
    processes, diagnostic_errors = [], 0
    if process_path.is_file():
        for line in process_path.read_text(encoding='ascii').splitlines():
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError('Invalid diagnostic row')
                processes.append(row)
            except ValueError:
                diagnostic_errors += 1
    with closing(sqlite3.connect((root / 'acceptance.db').as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        cases = []
        for case in scenario['cases']:
            agent, room = case['agent'], case['room']
            old = dict(db.execute('SELECT state,exit_confirmed FROM execution_runs WHERE run_id=?', (case['old_run'],)).fetchone())
            message = db.execute('SELECT content,status FROM workbench_messages WHERE id=?', (case['old_message'],)).fetchone()
            new = [dict(row) for row in db.execute('SELECT run_id,source_message_id,state,exit_confirmed,config_snapshot FROM execution_runs WHERE agent_id=? AND conversation_id=? AND run_id!=?', (agent, room, case['old_run']))]
            for run in new:
                snapshot = json.loads(run.pop('config_snapshot'))
                run['launch_mode'] = snapshot.get('launch_mode')
                run['fixture'] = bool(snapshot.get('acceptance_fixture'))
                run['dispatch_allowed'] = snapshot.get('recovery_result', {}).get('dispatch_allowed', True)
                run['execution_identity'] = snapshot.get('execution_identity', {})
                observation = snapshot.get('session_observation', {})
                run['session_observation'] = {'status': observation.get('status'),
                    'actual_id_sha256': digest(observation['actual_id']) if observation.get('actual_id') else None,
                    'observed_id_sha256': [digest(sid) for sid in observation.get('observed_ids', [])]}
                diagnostic = next((item for item in reversed(processes) if item.get('message_id') == run['source_message_id']), None)
                validation = diagnostic.get('session_validation') if diagnostic else None
                run['normal_completion_observed'] = validation.get('normal_completion') if validation else None
            operations = [row[0] for row in db.execute('SELECT operation_id FROM execution_recovery_operations WHERE target_run_id=?', (case['old_run'],))]
            quarantine = [digest(row[0]) for row in db.execute('SELECT q.session_id FROM execution_session_quarantine q JOIN execution_recovery_operations o USING(operation_id) WHERE o.target_run_id=?', (case['old_run'],))]
            binding = (db.execute('SELECT codex_thread_id FROM workbench_sessions WHERE conversation_id=?', (room,)).fetchall() if agent == 'codex' else
                       db.execute('SELECT session_id FROM workbench_agent_sessions WHERE conversation_id=? AND agent_id=?', (room, 'deepseek-harness-headless' if agent == 'deepseek-harness' else 'grok-headless')).fetchall())
            replies = [dict(row) for row in db.execute('SELECT id,status,content FROM workbench_messages WHERE conversation_id=? AND sender_id=? AND id!=?', (room, agent, case['old_message']))]
            domain = dict(db.execute('SELECT state,fence,fresh_required FROM execution_domains WHERE agent_id=? AND conversation_id=?', (agent, room)).fetchone())
            for run in new:
                run['normal_completion_inferred_from_fresh_finish'] = bool(
                    run['state'] == 'completed' and run['exit_confirmed'] == 1 and domain['fresh_required'] == 0
                    and run['execution_identity'].get('fresh') is True
                    and run['session_observation']['status'] == 'verified' and run['dispatch_allowed'])
            new_ids = [row['id'] for row in replies]
            diagnostics = [item for item in processes if item.get('message_id') in new_ids]
            diagnostics += [{'message_id': message, 'status': 'not_observed', 'process_result': None}
                            for message in new_ids if not any(item.get('message_id') == message for item in diagnostics)]
            cases.append({'agent': agent, 'room': room, 'old': old, 'old_message_status': message['status'],
                'original_text_preserved': message['content'].startswith(case['original_text']), 'closure_count': len(operations),
                'old_session_quarantined': case['old_session_sha256'] in quarantine,
                'session_sha256': [digest(row[0]) for row in binding], 'domain': domain, 'new_runs': new,
                'new_managed_run_count': len(new), 'new_messages': replies,
                'launch_observations': [item for item in observations if item['message_id'] in new_ids],
                'native_isolation': [item for item in policies if item['message_id'] in new_ids],
                'process_diagnostics': diagnostics})
        evidence = {'app_commit': APP_COMMIT, 'cases': cases,
                    'collaboration_jobs': db.execute('SELECT count(*) FROM collab_jobs').fetchone()[0],
                    'new_user_messages': db.execute("SELECT count(*) FROM workbench_messages WHERE sender_id='user'").fetchone()[0]}
    evidence['http'] = api_evidence(root, scenario, token)
    evidence['process_diagnostic_parse_errors'] = diagnostic_errors
    summary = {'app_commit': APP_COMMIT, 'target': str(root), 'mode': read(root, 'ready.json')['mode'] if (root / 'ready.json').is_file() else 'not_started',
        'old_closed': sum(c['closure_count'] == 1 for c in cases),
        'old_unknown_preserved': all(c['old']['exit_confirmed'] == 0 for c in cases),
        'new_managed_runs': sum(c['new_managed_run_count'] for c in cases),
        'completed_new_messages': sum(m['status'] == 'completed' for c in cases for m in c['new_messages']),
        'failed_new_messages': sum(m['status'] == 'failed' for c in cases for m in c['new_messages']),
        'real_adapter_acceptance': 'not proven by fixtures; live results require individual assessment',
        'http': evidence['http']}
    save(root, 'evidence.json', evidence)
    save(root, 'summary.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare_parser = commands.add_parser('prepare')
    prepare_parser.add_argument('--target', required=True)
    prepare_parser.add_argument('--workspace-root')
    for command in ('start', 'collect', 'submit'):
        item = commands.add_parser(command)
        item.add_argument('--target', required=True)
        item.add_argument('--token', required=True)
        if command == 'start':
            item.add_argument('--mode', choices=('fixture', 'live', 'fail-start'), default='fixture')
            item.add_argument('--port', type=int, default=8899)
        if command == 'submit':
            item.add_argument('--agent', choices=AGENTS, required=True)
    args = parser.parse_args()
    if args.command == 'prepare':
        result = prepare(args.target, args.workspace_root)
    elif args.command == 'collect':
        result = collect(args.target, args.token)
    elif args.command == 'submit':
        result = submit(args.target, args.token, args.agent)
    else:
        with running_target(args.target, args.token, mode=args.mode, port=args.port) as (server, ready):
            print(json.dumps(ready), flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        return
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
