"""Project-scoped shared chat. Store the accepted audience with the message transaction."""
from dataclasses import dataclass
import hashlib
import json
import re

from workbench.agents.agent_registry import AgentRegistry, DEFAULT_AGENTS
from workbench.collaboration.collaboration_entry import route_message
from workbench.documents.common import strict_json


_IDS = tuple(a['agent_id'] for a in DEFAULT_AGENTS)
EXTRA = {'member_revision', 'request_id', 'collaboration_scope', 'history_confirmation', 'files_mode',
         'room_mode', 'room_revision', 'room_title'}
_MARK = re.compile(
    r'(?<![A-Za-z0-9_@\\])@(?:(?:codex|openai|deepseek-harness|deepseek harness|deepseekharness|'
    r'deepseek|grok-build|grok|xai|all|everyone|所有|全部)(?![A-Za-z0-9_-]|\.[A-Za-z])|[\w-]+)', re.I)


def _names(value):
    if (not isinstance(value, list) or any(x not in _IDS for x in value)
            or len(set(value)) != len(value)):
        raise ValueError('请重新核对接收人。')
    return tuple(value)


def targets(text):
    """Inspect all names before narrowing the existing first-mention route."""
    masked = re.sub(r'```[\s\S]*?(?:```|$)|`[^`\r\n]*`|https?://\S+',
                    lambda m: ' ' * len(m.group()), text)
    mentions = []
    everyone = False
    for name in _MARK.findall(masked):
        if name[1:].lower() in ('all', 'everyone', '所有', '全部'):
            everyone = True
        else:
            who, targeted = route_message(name)
            if not targeted or name[1:].lower() not in {
                    n.lower() for row in DEFAULT_AGENTS
                    for n in (row['agent_id'], row['name'], *row['aliases'])}:
                raise ValueError('未识别的点名，请核对成员或用反斜杠转义 @。')
            mentions.append(who[0])
    if everyone and mentions:
        raise ValueError('全体与具体成员不能混合点名。')
    if bool(mentions) != route_message(text)[1]:
        raise ValueError('点名有歧义，请使用空格分隔后再发送。')
    return mentions, everyone


@dataclass(frozen=True)
class Scope:
    revision: str
    members: tuple
    generations: tuple
    files_mode: str = 'none'
    room_mode: str | None = None
    room_revision: int | None = None
    project_specs: bool = False

    @property
    def on_demand(self):
        return self.room_mode is not None

    def mode_for(self, agent):
        return self.files_mode if agent in self.members else 'none'

    def registry(self):
        registry = AgentRegistry([{**a, 'enabled': a['agent_id'] in self.members} for a in DEFAULT_AGENTS])
        registry.member_files_mode = self.files_mode
        registry.on_demand = self.on_demand
        registry.member_file_targets = {who: self.mode_for(who) for who in self.members}
        registry.mode_for = self.mode_for
        registry.project_specs = self.project_specs
        return registry


def scope(current, names, revision, files_mode='none', *, room_mode=None, room_revision=None):
    if (not current or not names or not isinstance(revision, str) or not revision
            or revision != current['revision'] or not set(names) <= set(_names(current['members']))):
        raise ValueError('成员或权限有变化，本次未派发。请核对后再发送。')
    if room_mode is not None:
        if (room_mode not in ('project', 'read', 'none') or type(room_revision) is not int
                or not 0 <= room_revision < 2**63 or (room_revision == 0 and room_mode != 'none')):
            raise ValueError('请重新核对本对话的文件权限。')
        # One project policy. During upgrade never infer a stronger grant from
        # another participant, an unsupported capability or a missing record.
        levels = ('none', 'read', 'write')
        ceilings = [current.get('files', {}).get(who, 'none') for who in names]
        if 'project_files' in current:
            ceilings.append(current['project_files'])
        if room_mode != 'project':
            ceilings.append(room_mode)
        if not all(level in levels for level in ceilings):
            raise ValueError('无法核实项目文件权限。')
        files_mode = min(ceilings, key=levels.index)
    elif files_mode not in ('none', 'read', 'write') or room_revision is not None:
        raise ValueError('请核对本次文件权限。')
    elif files_mode != 'none':
        valid = ('write', 'read') if files_mode == 'read' else ('write',)
        if any(current.get('files', {}).get(a) not in valid for a in names):
            raise ValueError('所选成员未全部获准本次文件操作，请调整名单或权限。')
    identities = tuple(current.get('generations', {}).get(a) for a in names)
    if not all(isinstance(v, str) and v for v in identities):
        raise ValueError('成员授权待核实。')
    specs = (room_mode is not None and files_mode != 'none'
             and current.get('project_specs') is True)
    return Scope(revision, names, identities, files_mode, room_mode, room_revision, specs)


def collaboration_allowed(current, audience):
    enabled = _names(current.get('collaboration', []))
    if not set(audience.members) <= set(enabled):
        raise ValueError('成员未获协作授权，请核对可邀请范围。')
    return audience


def request_scope(current, payload, intent=None):
    if not current or 'delivery_version' in payload:
        raise ValueError('项目成员授权不包含 GitHub 交付，请核对当前模式。')
    requested = _names(payload.get('recipients'))
    rid = payload.get('request_id')
    if not isinstance(rid, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{16,96}', rid):
        raise ValueError('请使用当前页面发送。')
    if intent is None:  # Verify the fingerprint of a legacy receipt only.
        mentions, everyone = targets(payload['content'].strip())
    else:
        mentions, everyone = intent.mentions, intent.kind == 'all'
    if mentions:
        audience = _names(payload.get('collaboration_scope'))
        if requested != (mentions[0],) or not set(mentions) <= set(audience):
            raise ValueError('点名与已选成员不符，请核对本次协作范围。')
    else:
        audience = requested
        if 'collaboration_scope' in payload or everyone and set(requested) != set(current['members']):
            raise ValueError('请核对全体与手选范围。')
    if {'room_mode', 'room_revision', 'room_title'} & payload.keys():
        if payload.get('room_mode') is None or 'files_mode' in payload:
            raise ValueError('请刷新当前对话并核对文件权限。')
    result = scope(current, audience, payload.get('member_revision'), payload.get('files_mode', 'none'),
                   room_mode=payload.get('room_mode'), room_revision=payload.get('room_revision'))
    if not mentions and not result.on_demand and result.files_mode == 'write' and len(requested) > 1:
        raise ValueError('修改项目文件请单选执行人或发起协作。')
    return collaboration_allowed(current, result) if mentions else result


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fingerprint(request, audience):
    # A granted request can be replayed after losing either acknowledgement.
    fields = vars(audience)
    if not audience.on_demand:
        # Preserve receipt lookup for accepted requests from the previous UI.
        fields = {k: fields[k] for k in ('revision', 'members', 'generations', 'files_mode')}
    return _digest([{k: v for k, v in request.items() if k != 'history_confirmation'}, fields])


def _require_room_policy(current, audience):
    # A pre-upgrade page may retrieve its receipt, but cannot dispatch with a
    # per-message file grant, even on the first message of an empty room.
    if not current or ('project_files' in current and not audience.on_demand):
        raise ValueError('请刷新页面并核对本对话的文件权限，旧请求未派发。')


def prepare(db, room, request, audience, current, *, replay_only=False):
    """Run under BEGIN IMMEDIATE. Return a prior receipt or a history challenge before sending."""
    db.execute("""CREATE TABLE IF NOT EXISTS shared_requests (
        request_id TEXT PRIMARY KEY, room TEXT NOT NULL, fingerprint TEXT NOT NULL,
        job TEXT UNIQUE, audience TEXT NOT NULL, receipt TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS shared_history_access (
        room TEXT NOT NULL, agent TEXT NOT NULL, generation TEXT NOT NULL,
        PRIMARY KEY(room,agent))""")
    db.execute("""CREATE TABLE IF NOT EXISTS shared_history_confirmations (
        room TEXT NOT NULL, agent TEXT NOT NULL, generation TEXT NOT NULL,
        PRIMARY KEY(room,agent))""")
    key = request['request_id']
    sign = fingerprint(request, audience)
    old = db.execute('SELECT fingerprint,receipt FROM shared_requests WHERE request_id=?', (key,)).fetchone()
    if old:
        if old[0] != sign:
            raise ValueError('请求标识已用于其他内容或范围。')
        return 202, strict_json(old[1])
    if replay_only:
        raise ValueError('旧请求未受理，请刷新页面，核对发送范围。')
    _require_room_policy(current, audience)
    approved = dict(db.execute('SELECT agent,generation FROM shared_history_access WHERE room=?', (room,)))
    added = [a for a,v in zip(audience.members, audience.generations) if approved.get(a) != v]
    if added:
        last = db.execute('SELECT MAX(id) FROM workbench_messages WHERE conversation_id=?', (room,)).fetchone()[0]
        if last is not None:
            challenge = _digest([room, key, last, added, sign])
            if request.get('history_confirmation') != challenge:
                return 409, dict(error='新成员或新账号授权前未发送。', history_confirmation=challenge, added=added)
            # Same transaction as message creation. Only a validated answer can authorize a new
            # credentials generation to use this room's history, never the blank-room default.
            db.executemany('INSERT OR REPLACE INTO shared_history_confirmations VALUES (?,?,?)',
                           [(room, a, v) for a, v in zip(audience.members, audience.generations) if a in added])
            return None
    if 'history_confirmation' in request:
        raise ValueError('历史授权已变化，请重新核对本次发送。')
    return None


def history_confirmed(db, room, agent, audience):
    generation = audience.generations[audience.members.index(agent)]
    return history_confirmed_for_generation(db, room, agent, generation)


def history_confirmed_for_generation(db, room, agent, generation):
    return bool(db.execute(
        'SELECT 1 FROM shared_history_confirmations WHERE room=? AND agent=? AND generation=?',
        (room, agent, generation)).fetchone())


def history_allowed_for_generation(db, room, agent, generation):
    """Room access from a previously accepted send, including a fresh empty room."""
    return bool(db.execute(
        'SELECT 1 FROM shared_history_access WHERE room=? AND agent=? AND generation=?',
        (room, agent, generation)).fetchone())


def record(db, room, payload, audience, uid, ids, collaboration):
    ack = dict(conversation_id=room, user_message_id=uid, assistant_message_ids=ids,
               recipients=list(ids), status='accepted')
    job = 'entry-' + str(next(iter(ids.values()))) if collaboration else None
    db.execute('INSERT INTO shared_requests VALUES (?,?,?,?,?,?)',
               (payload['request_id'], room, fingerprint(payload, audience), job,
                json.dumps(vars(audience)), json.dumps(ack)))
    db.executemany('INSERT OR REPLACE INTO shared_history_access VALUES (?,?,?)',
                   [(room,a,v) for a,v in zip(audience.members, audience.generations)])


def recheck(db, room, current, audience):
    from workbench.storage.shared_rooms import permission
    _require_room_policy(current, audience)
    actual = scope(current, audience.members, audience.revision, audience.files_mode,
                   room_mode=audience.room_mode, room_revision=audience.room_revision)
    if actual != audience:
        raise ValueError('成员或项目权限已变化，已停止派发。')
    expected = (audience.room_mode, audience.room_revision) if audience.on_demand else ('none', 0)
    if permission(db, room) != expected:
        raise ValueError('对话文件权限已变化，已停止派发。')
    return actual


def for_job(db, current, job, *, expected_room=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shared_requests'").fetchone():
        raise ValueError('旧任务未核实协作授权，已停止派发。')
    row = db.execute('SELECT audience, room FROM shared_requests WHERE job=?', (job,)).fetchone()
    if not row or (expected_room is not None and row[1] != expected_room):
        raise ValueError('旧任务未核实协作授权，已停止派发。')
    stored = json.loads(row[0])
    saved = Scope(stored['revision'], _names(stored['members']), tuple(stored['generations']),
                  stored.get('files_mode', 'none'), stored.get('room_mode'),
                  stored.get('room_revision'), stored.get('project_specs', False))
    return collaboration_allowed(current, recheck(db, row[1], current, saved))
