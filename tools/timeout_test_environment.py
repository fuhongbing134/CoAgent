"""Dedicated local test launcher; never invokes an agent automatically."""
import argparse
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
from urllib.request import urlopen

SOURCE = Path(__file__).resolve().parents[1]


def prepare_workspace_policy(workspace):
    """Populate policy files without changing user edits or following redirects."""
    if workspace.resolve() != workspace:
        raise RuntimeError('Test workspace must not redirect')
    specs = workspace / 'specs'
    specs.mkdir(exist_ok=True)
    manifest = workspace / '.timeout-test-policy.json'
    sources = [SOURCE / 'AGENTS.md', *sorted((SOURCE / 'specs').glob('*.md'))]
    if not (SOURCE / 'specs' / 'README.md').is_file():
        raise RuntimeError('Source policy index is missing')

    def checked(path):
        if path.resolve() != path or (path.exists() and
                (not path.is_file() or path.stat().st_nlink != 1)):
            raise RuntimeError(f'Policy file must not redirect or share storage: {path}')

    if specs.resolve() != specs:
        raise RuntimeError('Test policy directory must not redirect')
    checked(manifest)
    previous = json.loads(manifest.read_text(encoding='utf-8')) if manifest.exists() else {}
    pending, hashes = [], {}
    for source in sources:
        relative = source.relative_to(SOURCE)
        target = workspace / relative
        checked(target)
        body = source.read_text(encoding='utf-8')

        def absolute_link(match):
            link = match.group(1)
            if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', link) or link.startswith(('#', '/')):
                return match.group(0)
            filename, sep, anchor = link.partition('#')
            return '](' + (source.parent / filename).resolve().as_posix() + (sep + anchor) + ')'

        body = re.sub(r'\]\(([^\s)]+)\)', absolute_link, body)
        data = (f'<!-- Managed test policy snapshot; source: {source.as_posix()} -->\n' + body).encode('utf-8')
        key = relative.as_posix()
        hashes[key] = hashlib.sha256(data).hexdigest()
        if target.exists():
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
            if actual != hashes[key] and actual != previous.get(key):
                raise RuntimeError(f'Refusing to overwrite user policy file: {target}')
            if actual == hashes[key]:
                continue
        pending.append((target, data))
    pending.append((manifest, json.dumps(hashes, indent=2).encode('utf-8')))
    for target, data in pending:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            os.replace(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


class Tee:
    def __init__(self, terminal, log):
        self.terminal, self.log = terminal, log

    def write(self, value):
        self.terminal.write(value)
        self.log.write(value)
        self.log.flush()
        return len(value)

    def flush(self):
        self.terminal.flush()
        self.log.flush()


def check_host(expected):
    """Check the running interpreter before creating any test resources."""
    from importlib.metadata import version

    if sys.stdout is None or sys.stderr is None:
        raise ValueError('Missing console output streams')
    if Path(sys.executable).resolve(strict=True) != expected.resolve(strict=True):
        raise ValueError('Selected executable differs from the running interpreter')
    if sys.prefix != sys.base_prefix or hasattr(sys, 'real_prefix'):
        raise ValueError('Virtual environment detected; use the verified base interpreter')
    import ctypes, msvcrt, sqlite3, ssl
    from mcp.server.fastmcp import FastMCP
    installed = version('mcp')
    # requirements.txt currently supports stable mcp>=1.9,<2.
    release = re.fullmatch(r'1\.(\d+)(?:\.\d+)*(?:\.post\d+)?(?:\+[\w.]+)?', installed)
    if not release or int(release[1]) < 9:
        raise ValueError(f'Found mcp {installed}, expected mcp>=1.9,<2')


def check_smoke_response(response, get_directory, workspace):
    """These checks must also run when Python optimization is enabled."""
    if response.status != 200:
        raise RuntimeError(f'Unexpected HTTP status: {response.status}')
    if not response.read():
        raise RuntimeError('Empty page')
    if get_directory('test-unconfigured') != str(workspace):
        raise RuntimeError('Unexpected default task directory')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-python', type=Path, default=Path(sys.executable))
    parser.add_argument('--port', type=int, default=18765)
    parser.add_argument('--smoke-test', action='store_true', help='GET / then close; no model calls')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('port must be between 1024 and 65535')
    try:
        check_host(args.expected_python)
    except (ImportError, OSError, ValueError) as error:
        parser.error(f'{error}. Check dependencies and specify -Python with a verified base interpreter.')
    root = SOURCE / 'local-artifacts' / 'timeout-test'
    root.mkdir(parents=True, exist_ok=True)
    if root.resolve() != root:
        raise RuntimeError('Test resource directory must not redirect outside its declared location')
    database = root / 'agent_bridge.db'
    marker = root / 'environment.json'
    expected = {'format': 1, 'source': str(SOURCE), 'database': str(database)}
    if marker.exists():
        if json.loads(marker.read_text(encoding='utf-8')) != expected:
            raise RuntimeError('Test environment marker does not match this source/database')
    else:
        if database.exists():
            raise RuntimeError('Refusing an existing database without a test environment marker')
        with marker.open('x', encoding='utf-8') as stream:
            json.dump(expected, stream, indent=2)
    workspace = root / 'workspace'
    logs = root / 'logs'
    workspace.mkdir(exist_ok=True)
    logs.mkdir(exist_ok=True)
    for path in (database, workspace, logs, marker):
        if path.resolve() != path:
            raise RuntimeError(f'Test resource must not be redirected: {path}')
    prepare_workspace_policy(workspace)
    os.environ.update({
        'AGENT_BRIDGE_DB': str(database),
        'AGENT_CODEX_TIMEOUT_SECONDS': '0',
        'AGENT_DEEPSEEK_TIMEOUT_SECONDS': '0',
        'AGENT_GROK_TIMEOUT_SECONDS': '0',
        'AGENT_A4_DEADLINE': '1',
        'AGENT_A4_WAIT_SECONDS': '180',
        'AGENT_EXECUTION_RECOVERY': '1',
    })
    sys.path.insert(0, str(SOURCE))
    os.chdir(workspace)
    log_path = logs / (datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.log')
    with log_path.open('w', encoding='utf-8') as log:
        with redirect_stdout(Tee(sys.stdout, log)), redirect_stderr(Tee(sys.stderr, log)):
            import web_chat
            # Task-directory consumers also require the policy bundle prepared above.
            web_chat.PROJECT_DIR = workspace
            if any(getattr(web_chat, name) is not None for name in (
                'AGENT_CODEX_TIMEOUT_SECONDS', 'AGENT_DEEPSEEK_TIMEOUT_SECONDS',
                'AGENT_GROK_TIMEOUT_SECONDS',
            )) or web_chat.AGENT_A4_WAIT_SECONDS != 180:
                raise RuntimeError('Candidate does not implement the expected test timeout configuration')
            print(f'Source: {SOURCE}\nPython: {sys.executable}\nDatabase: {database}')
            print(f'Default task directory: {workspace}\nURL: http://127.0.0.1:{args.port}\nLog: {log_path}')
            print('CLI total deadlines: disabled; user answer deadline: 180 seconds')
            print('Native CLI login/cache may be shared. This directory is not a security sandbox.')
            with web_chat.startup_server(args.port, docs_enabled=False) as server:
                if args.smoke_test:
                    thread = threading.Thread(target=server.serve_forever)
                    thread.start()
                    try:
                        with urlopen(f'http://127.0.0.1:{args.port}/', timeout=10) as response:
                            check_smoke_response(response, web_chat.get_working_directory_text, workspace)
                        print('SMOKE PASS: HTTP 200; isolated default directory; no agent invoked')
                    finally:
                        server.shutdown()
                        thread.join(timeout=10)
                        if thread.is_alive():
                            raise RuntimeError('HTTP thread did not exit')
                else:
                    web_chat.serve(server, args.port)
            print('Test server closed; database lock and listening socket released.')


if __name__ == '__main__':
    main()
