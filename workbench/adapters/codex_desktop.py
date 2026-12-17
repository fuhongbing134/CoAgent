"""Offline capabilities of the registered desktop package, for ordinary chat only."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import tempfile

from workbench.execution.managed_process import ManagedProcess
from .model_catalog import codex_menu, _unique


def _identity(path):
    info = path.stat()
    return path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@dataclass(frozen=True)
class Desktop:
    identity: tuple
    version: str
    cache_version: str
    bundled: dict

    def matches(self, command):
        try:
            return bool(command) and self.identity == _identity(Path(command).resolve(strict=True))
        except (OSError, RuntimeError, ValueError):
            return False


def _metadata(executable, args, cwd, env):
    result = ManagedProcess().run([str(executable), *args], cwd=cwd, env=env,
                                  timeout=4, cleanup_timeout=2, capture_limit=4 * 1024 * 1024)
    if result.outcome != 'completed' or result.returncode != 0 or result.exit_evidence != 'confirmed':
        raise ValueError('incomplete Codex metadata')
    return result.stdout.decode('utf-8', errors='strict')


def _check_help(text, *, resume):
    # Match option declarations, not examples and references in prose.
    options = set(re.findall(r'(?m)^\s*(?:-[A-Za-z],\s+)?(--[\w-]+)(?=\s|$)', text))
    required = {'--model', '--json', '--output-last-message', '--skip-git-repo-check'}
    if not resume:
        required.update(('--sandbox', '--cd'))
    if not required <= options or not re.search(r'(?m)^\s*-c,\s+--config\s', text):
        raise ValueError('incompatible Codex exec options')


def inspect_registered(executable):
    """Caller has verified the package origin. Never invoke a PATH or user-supplied candidate here."""
    path = Path(executable).resolve(strict=True)
    identity = _identity(path)
    with tempfile.TemporaryDirectory(prefix='workbench-codex-check-') as folder:
        env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR', 'COMSPEC', 'OS',
                                         'PROCESSOR_ARCHITECTURE', 'SYSTEMDRIVE') if k in os.environ}
        env.update(dict.fromkeys(('CODEX_HOME', 'TEMP', 'TMP', 'USERPROFILE', 'HOME',
                                  'LOCALAPPDATA', 'APPDATA'), folder))
        version = _metadata(path, ['--version'], folder, env).strip()
        match = re.fullmatch(r'codex-cli (([0-9]+\.[0-9]+\.[0-9]+)(?:-(?:alpha|beta|rc)(?:\.[0-9]+)+)?)', version)
        if not match:
            raise ValueError('unknown Codex version format')
        _check_help(_metadata(path, ['exec', '--help'], folder, env), resume=False)
        _check_help(_metadata(path, ['exec', 'resume', '--help'], folder, env), resume=True)
        raw = _metadata(path, ['debug', 'models', '--bundled'], folder, env)
        data = json.loads(raw, object_pairs_hook=_unique)
        models = codex_menu(data.get('models') if isinstance(data, dict) else None)
        if not models or identity != _identity(path):
            raise ValueError('missing catalog or changed Codex executable')
        return Desktop(identity, match[1], match[2], models)
