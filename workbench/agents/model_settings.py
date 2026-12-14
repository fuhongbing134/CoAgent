"""Local non-secret chat preferences. The service already owns the per-DB instance lock."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading

from workbench.adapters.model_catalog import BASE_MODELS as MODELS, require_choice, valid_shape

DEFAULT = {'model': 'default', 'effort': 'default'}
_LOCK = threading.RLock()


class SettingsConflict(ValueError):
    pass


def defaults():
    return {'version': 1, 'revision': 0, 'agents': {agent: DEFAULT.copy() for agent in MODELS}}


def validate_choice(agent, choice):
    if (not isinstance(choice, dict) or set(choice) != {'model', 'effort'}
            or not valid_shape(agent, choice['model'], choice['effort'])):
        raise ValueError('请选择该 Agent 支持的模型和推理强度。')
    return dict(choice)


def validate_snapshot(value):
    """Check persisted data and untrusted input independently at each boundary."""
    if (not isinstance(value, dict) or set(value) != {'version', 'revision', 'agents'}
            or type(value['version']) is not int or value['version'] != 1
            or type(value['revision']) is not int or not 0 <= value['revision'] < 2**53
            or not isinstance(value['agents'], dict) or value['agents'].keys() != MODELS.keys()):
        raise ValueError('模型设置版本或格式不正确，请检查设置。')
    return {'version': 1, 'revision': value['revision'], 'agents': {
        agent: validate_choice(agent, value['agents'][agent]) for agent in MODELS}}


def settings_path(database):
    name = hashlib.sha256(os.path.normcase(str(Path(database).resolve())).encode()).hexdigest()
    root = Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.local' / 'share')
    override = os.environ.get('AGENT_MODEL_SETTINGS_DIR')
    directory = Path(override) if override else root / 'CoAgent' / 'model-settings'
    if not directory.is_absolute():
        raise ValueError('本地模型设置目录需使用绝对路径。')
    return directory / (name + '.json')


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('模型设置字段重复。')
    return result


def load(database):
    with _LOCK:
        path = settings_path(database)
        try:
            with path.open('rb') as stream:
                data = stream.read(8193)
        except FileNotFoundError:
            return defaults()
        if len(data) > 8192:
            raise ValueError('模型设置文件过大。')
        try:
            return validate_snapshot(json.loads(data.decode('utf-8'), object_pairs_hook=unique_keys))
        except (ValueError, RecursionError):
            raise ValueError('已有模型设置损坏，已停止派发，请先恢复设置文件。') from None


@contextmanager
def current_revision(database, revision):
    with _LOCK:
        snapshot = load(database)
        if type(revision) is not int or snapshot['revision'] != revision:
            raise SettingsConflict('设置已变化，请重新加载后再操作。')
        yield snapshot


def save(database, value, *, catalog_for):
    updated = validate_snapshot(value)
    with current_revision(database, updated['revision']) as old:
        for agent, choice in updated['agents'].items():
            if choice not in (old['agents'][agent], DEFAULT):
                require_choice(catalog_for(agent), **choice)
        updated['revision'] += 1
        validate_snapshot(updated)
        path = settings_path(database)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False)
        try:
            with tmp:
                json.dump(updated, tmp, sort_keys=True)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        return updated
