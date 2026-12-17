"""Local picker metadata. Catalogs can narrow known client capabilities, never supply flags."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

# Build-specific fallbacks. Use only when metadata is missing, not when a
# client has published an empty or restricted menu.
BASE_MODELS = {
    'codex': ('gpt-6.1-sol', 'gpt-6-sol'),
    'grok': ('grok-4.7', 'grok-4.6'),
    'deepseek-harness': ('deepseek-v4-pro', 'deepseek-flash'),
}
LEVELS = {
    'codex': ('low', 'medium', 'high', 'xhigh', 'max', 'ultra'),
    'grok': ('low', 'medium', 'high', 'xhigh'),
    'deepseek-harness': ('off', 'low', 'high', 'max'),
}
_COMMON = ('low', 'medium', 'high')
_MAX_BYTES = 4 * 1024 * 1024


def model_id(agent, value):
    if not isinstance(value, str) or len(value) > 80:
        return False
    if agent == 'deepseek-harness':
        return value in BASE_MODELS[agent]
    prefix = {'codex': 'gpt-', 'grok': 'grok-'}[agent]
    return bool(re.fullmatch(prefix + r'[0-9]+(?:\.[0-9]+)?(?:-[a-z0-9]+)*', value))


def valid_shape(agent, model, effort):
    """Check stored identity without consulting today's menu or changing an old job."""
    if model == 'default':
        return effort == 'default' or (agent != 'deepseek-harness' and effort in _COMMON)
    return model_id(agent, model) and (effort == 'default' or effort in LEVELS[agent])


@dataclass(frozen=True)
class Catalog:
    levels: dict
    source: str
    notice: str = ''

    def allows(self, model, effort):
        return model in self.levels and (effort == 'default' or effort in self.levels[model])

    def public(self):
        return dict(models=[key for key in self.levels if key != 'default'],
                    efforts_by_model=self.levels, source=self.source, notice=self.notice)


def _menu(agent, levels, source, notice=''):
    # An unspecified model can be different for each resumed session.
    common = tuple(e for e in _COMMON if levels and agent != 'deepseek-harness'
                   and all(e in values for values in levels.values()))
    return Catalog({'default': common, **levels}, source, notice)


def _levels(agent, entries, key):
    if not isinstance(entries, list):
        return ()
    values = [e.get(key) if isinstance(e, dict) else e for e in entries]
    return tuple(v for v in LEVELS[agent] if v in values)


def codex_menu(rows):
    if not isinstance(rows, list) or len(rows) > 512:
        raise ValueError('invalid Codex menu')
    result = {}
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('invalid Codex row')
        name = row.get('slug')
        if not model_id('codex', name):
            continue
        if name in seen:
            raise ValueError('ambiguous Codex model')
        seen.add(name)
        if row.get('visibility') == 'list':
            result[name] = _levels('codex', row.get('supported_reasoning_levels'), 'effort')
    return result


def _grok_menu(rows):
    if not isinstance(rows, dict) or len(rows) > 512:
        raise ValueError('invalid Grok menu')
    result = {}
    for name, entry in rows.items():
        # 1.0.77 nests public picker metadata under info. The surrounding
        # provider settings must never be forwarded to the browser.
        if not isinstance(entry, dict) or not isinstance(entry.get('info'), dict):
            raise ValueError('invalid Grok row')
        row = entry['info']
        if (not model_id('grok', name) or row.get('hidden') is not False
                or row.get('id') != name or row.get('model', name) != name):
            continue
        result[name] = (_levels('grok', row.get('reasoning_efforts'), 'value')
                        if row.get('supports_reasoning_effort') is True else ())
    return result


def _unique(items):
    data = dict(items)
    if len(data) != len(items):
        raise ValueError('duplicate metadata')
    return data


def _local(agent, version, env, cache_version=None):
    home = Path(env.get(agent.upper() + '_HOME') or
                Path(env.get('USERPROFILE') or Path.home()) / ('.' + agent))
    path = home / 'models_cache.json'
    if not home.is_absolute() or path.is_symlink():
        raise ValueError('invalid catalog location')
    with path.open('rb') as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError('oversized catalog')
    value = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique)
    field = 'client_version' if agent == 'codex' else 'grok_version'
    versions = (version, cache_version) if agent == 'codex' and cache_version else (version,)
    if not isinstance(value, dict) or value.get(field) not in versions:
        raise ValueError('catalog version mismatch')
    parse = codex_menu if agent == 'codex' else _grok_menu
    return parse(value.get('models'))


def discover(agent, version, *, bundled=None, env=None, cache_version=None):
    """Read on demand. Never start a logged-in client, fetch URLs or expose raw metadata."""
    if agent == 'deepseek-harness':
        return _menu(agent, dict.fromkeys(BASE_MODELS[agent], LEVELS[agent]), '已核验的客户端版本',
                     '账号可用范围以客户端为准。')
    try:
        try:
            models = _local(agent, version, os.environ if env is None else env, cache_version)
        except FileNotFoundError:
            if agent == 'codex' and bundled is not None:
                return _menu(agent, bundled(), '客户端内置目录', '缺少本机缓存，账号可用性待确认。')
            return _menu(agent, dict.fromkeys(BASE_MODELS[agent], _COMMON), '版本兼容清单',
                         '缺少本机缓存，仅列出已适配的基础选项。')
        return _menu(agent, models, '本机模型缓存',
                     '' if models else '客户端未列出可选模型，请检查客户端后刷新。')
    except (OSError, ValueError, RuntimeError, RecursionError):
        return _menu(agent, {}, '目录暂不可用', '无法核对本机模型目录或版本。请更新客户端目录后刷新，或恢复默认。')


def unavailable(notice='', *, source='版本未验证'):
    return Catalog({'default': ()}, source, notice)


def require_choice(menu, model, effort):
    if not menu.allows(model, effort):
        raise ValueError('当前客户端目录不支持指定的模型或推理强度。请刷新模型列表并为新任务重新选择。')
