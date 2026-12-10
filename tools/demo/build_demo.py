"""Build a self-contained synthetic replay, without product imports or services."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STORY = ROOT / 'examples' / 'demo' / 'story.json'
TASKS = ('demo-note', 'demo-original', 'demo-dependent')
SEQUENCE = (
    ('plan', None, None, None),
    ('transition', 'demo-note', 'pending', 'running'),
    ('transition', 'demo-note', 'running', 'completed'),
    ('transition', 'demo-original', 'pending', 'running'),
    ('transition', 'demo-original', 'running', 'failed'),
    ('review', None, None, None),
    ('close_then_cancel', 'demo-dependent', 'pending', 'cancelled'),
    ('summary', None, None, None),
    ('final', None, None, None),
)


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 12000:
        raise ValueError(f'{label}: expected nonempty bounded text')


def validate_story(story):
    """Validate the single story contract, rather than accept arbitrary workflows."""
    top = {'schema_version', 'data_type', 'title', 'owner', 'delivery_agreement',
           'limits', 'tasks', 'events'}
    if not isinstance(story, dict) or set(story) != top:
        raise ValueError('story: unexpected or missing fields')
    if (type(story['schema_version']) is not int or story['schema_version'] != 1
            or story['data_type'] != '模拟'):
        raise ValueError('story: unsupported version or data type')
    if story['owner'] != 'demo-owner':
        raise ValueError('story: owner must be synthetic')
    for key in ('title', 'delivery_agreement', 'limits'):
        _text(story[key], key)
    if not isinstance(story['tasks'], list) or len(story['tasks']) != 3:
        raise ValueError('story: expected exactly three demo tasks')
    for index, task in enumerate(story['tasks']):
        if not isinstance(task, dict) or set(task) != {'id', 'title', 'depends_on'}:
            raise ValueError('task: unexpected or missing fields')
        dependency = ['demo-original'] if index == 2 else []
        if task['id'] != TASKS[index] or task['depends_on'] != dependency:
            raise ValueError('task: synthetic identity or original dependency changed')
        _text(task['title'], 'task title')
    events = story['events']
    if not isinstance(events, list) or len(events) != len(SEQUENCE):
        raise ValueError('story: expected exactly nine events')
    for number, (event, expected) in enumerate(zip(events, SEQUENCE), 1):
        if not isinstance(event, dict):
            raise ValueError('event: expected an object')
        kind, task, before, after = expected
        keys = {'id', 'seq', 'actor', 'kind', 'text'}
        if task:
            keys |= {'task_id', 'from_state', 'to_state'}
        if number in (3, 5, 7):
            keys |= {'result'} if number == 3 else {'reason'}
        if number == 7:
            keys |= {'decision', 'decision_ref'}
        if number == 9:
            keys |= {'delivery'}
        if set(event) != keys:
            raise ValueError(f'E{number}: unexpected or missing fields')
        identity = (event['id'], event['seq'], event['actor'], event['kind'])
        if identity != (f'E{number}', number, 'demo-owner', kind) or type(event['seq']) is not int:
            raise ValueError(f'E{number}: identity, order or event kind changed')
        _text(event['text'], f'E{number} text')
        if task and (event['task_id'], event['from_state'], event['to_state']) != (task, before, after):
            raise ValueError(f'E{number}: invalid state transition')
        if number == 3 and event['result'] != '独立工程说明已整理':
            raise ValueError('E3: independent result must remain attributable')
        if number == 5 and event['reason'] != '交接缺少必要依据':
            raise ValueError('E5: original failure must be retained')
        if number == 7:
            decision = event['decision']
            if (not isinstance(decision, dict) or set(decision) != {'id', 'text', 'reason'}
                    or decision['id'] != 'demo-close-dependent'
                    or event['decision_ref'] != decision['id']):
                raise ValueError('E7: explicit business closure is required before cancellation')
            for key in ('text', 'reason'):
                _text(decision[key], f'E7 decision {key}')
            _text(event['reason'], 'E7 cancellation reason')
            if event['reason'] != decision['reason']:
                raise ValueError('E7: cancellation must cite the closure reason')
        if number == 9:
            delivery = event['delivery']
            fields = {'kind', 'completed', 'failed', 'unexecuted',
                      'retained_result', 'uncertainty'}
            if (not isinstance(delivery, dict) or set(delivery) != fields
                    or delivery['kind'] != '部分交付'
                    or delivery['completed'] != ['demo-note']
                    or delivery['failed'] != ['demo-original']
                    or delivery['unexecuted'] != ['demo-dependent']
                    or delivery['retained_result'] != events[2]['result']):
                raise ValueError('E9: final must preserve partial delivery and original outcomes')
            _text(delivery['uncertainty'], 'E9 uncertainty')
    return story


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('duplicate JSON field')
        value[key] = item
    return value


def _new_output(output):
    output = Path(output)
    if not output.is_absolute() or '..' in output.parts:
        raise ValueError('output must be an explicit absolute path without parent traversal')
    if output.exists() or output.is_symlink():
        raise ValueError('output already exists; choose a new directory')
    parent = output.parent
    if not parent.is_dir():
        raise ValueError('output parent must already exist')
    for path in (parent, *parent.parents):
        info = path.lstat()
        if path.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('output parent contains a symlink or reparse alias')
    if os.path.normcase(str(output.resolve())) != os.path.normcase(str(output)):
        raise ValueError('output contains a path alias')
    return output, parent.stat()


def _safe_json(data):
    text = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    for code in (38, 60, 62, 0x2028, 0x2029):
        text = text.replace(chr(code), chr(92) + f'u{code:04x}')
    return text


def _digest(text):
    return base64.b64encode(hashlib.sha256(text.encode('utf-8')).digest()).decode('ascii')


def render_html(story, source_revision):
    template = (Path(__file__).parent / 'template.html').read_text(encoding='utf-8')
    style = template.split('<style>', 1)[1].split('</style>', 1)[0]
    script = template.split('<script>', 1)[1].split('</script>', 1)[0]
    return (template.replace('__STYLE_HASH__', _digest(style))
            .replace('__SCRIPT_HASH__', _digest(script))
            .replace('__STORY_DATA__', _safe_json({'source_revision': source_revision, 'story': story})))


def build_demo(output: Path, source_revision: str, story_path: Path | None = None) -> Path:
    if not isinstance(source_revision, str) or not re.fullmatch('[0-9a-f]{40}', source_revision):
        raise ValueError('source_revision must be a full lowercase 40-character Git SHA')
    source = Path(story_path) if story_path is not None else DEFAULT_STORY
    if source.stat().st_size > 131072:
        raise ValueError('story exceeds 128 KiB')
    story = validate_story(json.loads(source.read_text(encoding='utf-8'), object_pairs_hook=_unique_object))
    page = render_html(story, source_revision)
    destination, identity = _new_output(output)
    destination.mkdir()
    temporary = destination / '.index.html.tmp'
    try:
        current = destination.parent.stat()
        if (identity.st_dev, identity.st_ino) != (current.st_dev, current.st_ino):
            raise ValueError('output parent identity changed during creation')
        with temporary.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(page)
        result = destination / 'index.html'
        temporary.replace(result)
        return result
    except BaseException:
        temporary.unlink(missing_ok=True)
        destination.rmdir()  # Remove only this empty new directory; never recurse.
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--source-revision', required=True)
    parser.add_argument('--story', type=Path)
    args = parser.parse_args()
    try:
        result = build_demo(args.output, args.source_revision, args.story)
    except (OSError, ValueError, TypeError) as error:
        parser.exit(1, f'Demo build failed: {error}\n')
    print(f'Synthetic demo built: {result}')


if __name__ == '__main__':
    main()
