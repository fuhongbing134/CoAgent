"""Durable initial recipients for user messages, never a source of authority."""
from contextlib import contextmanager
import sqlite3
import threading

from workbench.agents.agent_registry import DEFAULT_AGENTS
from workbench.documents.common import canonical, digest, strict_json


LABELS = {a['agent_id']: a['name'] for a in DEFAULT_AGENTS}
_DDL = {
    'workbench_send_boundary': """CREATE TABLE workbench_send_boundary (
        version INTEGER PRIMARY KEY CHECK (version=1), old_max INTEGER NOT NULL, seal TEXT NOT NULL)""",
    'workbench_send_facts': """CREATE TABLE workbench_send_facts (
        user_message_id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL,
        version INTEGER NOT NULL, channel TEXT NOT NULL, request_id TEXT,
        fingerprint TEXT NOT NULL, intent TEXT NOT NULL, web_receipt TEXT,
        seal TEXT NOT NULL, UNIQUE (channel, request_id))""",
}
_INVALID = '发送记录无法核实，请检查数据库后再使用共享发送。'


def _boundary(db, *, create=False):
    # Called before inserting the user row. Two concurrent first writers are
    # serialized by the same BEGIN IMMEDIATE as the message transaction.
    schema = dict(db.execute(
        "SELECT name,sql FROM sqlite_master WHERE name IN (?,?)", tuple(_DDL)))
    if not schema:
        if not create:
            return None
        high = db.execute('SELECT COALESCE(MAX(id),0) FROM workbench_messages').fetchone()[0]
        for sql in _DDL.values():
            db.execute(sql)
        db.execute('INSERT INTO workbench_send_boundary VALUES (1,?,?)',
                   (high, digest([1, high])))
        return high
    if schema != _DDL:
        raise ValueError(_INVALID)
    row = db.execute('SELECT old_max,seal FROM workbench_send_boundary WHERE version=1').fetchone()
    if not row or type(row[0]) is not int or row[0] < 0 or row[1] != digest([1, row[0]]):
        raise ValueError(_INVALID)
    return row[0]


def prepare(db, channel, request_id, fingerprint, room, content):
    """Verify compatibility and return an exact prior acceptance, or None."""
    high = _boundary(db, create=True)
    if channel == 'desktop':
        # Historical receipts have no user-id column. Never add to or rewrite
        # their six fields. This index is created only from a new writer.
        db.execute('CREATE INDEX IF NOT EXISTS idx_shared_request_room ON shared_requests(room)')
    if not request_id:
        return None
    prior = _prior(db, channel, request_id)
    if not prior:
        # A late acceptance can land between the read and this transaction.
        # Managed submissions already compare the independent shared_requests row.
        if channel == 'web':
            _verify_miss(db, room, high, content)
        return None
    if prior[1] != fingerprint:
        raise ValueError('请求标识已用于其他内容或范围。')
    return _verified(db, high, prior)


def _prior(db, channel, request_id):
    return db.execute(
        """SELECT f.user_message_id,f.fingerprint,m.conversation_id,m.recipient_id,
           m.content,m.status FROM workbench_send_facts f LEFT JOIN workbench_messages m
           ON m.id=f.user_message_id AND m.sender_id='user'
           WHERE f.channel=? AND f.request_id=?""", (channel, request_id)).fetchone()


def _verified(db, high, prior):
    uid, _, room, recipient, content, status = prior
    accepted = _resolve(db, room, {uid: (recipient, content, status)}, high).get(uid)
    if not accepted or uid <= high:
        raise ValueError(_INVALID)
    return accepted[0]


def _verify_miss(db, room, high, content=None):
    # A damaged request ID or channel defeats the unique-key lookup but also
    # breaks the existing seal. Check only this room after the cutover. On
    # admission only a matching original text can be this exact submission.
    rows = db.execute("""SELECT id,recipient_id,content,status FROM workbench_messages
                         WHERE conversation_id=? AND id>? AND sender_id='user'
                           AND (? IS NULL OR content=?)""", (room, high, content, content))
    while batch := rows.fetchmany(64):
        users = {uid: (target, text, status) for uid, target, text, status in batch}
        facts, _ = _facts(db, room, users, high)
        if len(facts) != len(users):
            raise ValueError(_INVALID)


def lookup(db, channel, key, room):
    """Read an original acceptance and the inputs to its fingerprint in one snapshot."""
    high = _boundary(db)
    prior = _prior(db, channel, key) if high is not None else None
    grant = None
    if channel == 'desktop' and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='shared_requests'").fetchone():
        grant = db.execute('SELECT audience FROM shared_requests WHERE request_id=?', (key,)).fetchone()
    if not prior:
        if grant:
            raise ValueError(_INVALID)
        if high is not None:
            _verify_miss(db, room, high)
        return None
    ack = _verified(db, high, prior)
    return ack, prior[1], prior[4], strict_json(grant[0]) if grant else None


def receipt(room, uid, ids):
    return dict(conversation_id=room, user_message_id=uid, assistant_message_ids=ids,
                recipients=list(ids), status='accepted')


def _seal(channel, key, fingerprint, content, intent, ack):
    return digest([1, channel, key, fingerprint, content, intent, ack])


def record(db, channel, key, fingerprint, content, intent, ack):
    # Only web sends need their own mapping. Managed sends join the receipt
    # already written by member_scope.record. Never copy a prompt into this table.
    db.execute("""INSERT INTO workbench_send_facts
        (user_message_id,conversation_id,version,channel,request_id,fingerprint,intent,web_receipt,seal)
        VALUES (?,?,1,?,?,?,?,?,?)""", (
            ack['user_message_id'], ack['conversation_id'], channel, key, fingerprint, intent,
            canonical(ack) if channel == 'web' else None,
            _seal(channel, key, fingerprint, content, intent, ack)))


def _positive(value):
    return type(value) is int and 0 < value < 2**63


def _ack(raw):
    ack = strict_json(raw)
    if (not isinstance(ack, dict) or set(ack) != {
            'user_message_id', 'recipients', 'assistant_message_ids', 'conversation_id', 'status'}
            or not _positive(ack['user_message_id']) or ack['status'] != 'accepted'):
        raise ValueError(_INVALID)
    ids, targets = ack['assistant_message_ids'], ack['recipients']
    if (not isinstance(ids, dict) or not ids or not ids.keys() <= LABELS.keys()
            or not isinstance(targets, list) or len(ids) != len(targets)
            or any(not isinstance(name, str) for name in targets) or set(targets) != ids.keys()
            or not all(_positive(mid) and mid > ack['user_message_id'] for mid in ids.values())
            or len(set(ids.values())) != len(ids)):
        raise ValueError(_INVALID)
    return ack


def _many(db, query, values):
    # At most three children per user row. Stay below older SQLite bind limits.
    values = list(values)
    for i in range(0, len(values), 500):
        batch = values[i:i+500]
        yield from db.execute(query.format(','.join('?' for _ in batch)), batch)


def _agrees(ack, audience, job):
    """An original grant can contradict a receipt, never supply missing recipients."""
    try:
        scope = strict_json(audience)
    except (ValueError, TypeError, RecursionError):
        return False
    members = scope.get('members') if isinstance(scope, dict) else None
    if (not isinstance(members, list)
            or any(not isinstance(m, str) or m not in LABELS for m in members)
            or len(set(members)) != len(members)):
        return False
    recipients = ack['recipients']
    if job is None:
        return members == recipients
    return len(recipients) == 1 and recipients[0] in members


def _facts(db, room, users, high):
    facts = list(_many(db, """SELECT user_message_id,conversation_id,version,channel,
        request_id,fingerprint,intent,web_receipt,seal FROM workbench_send_facts
        WHERE user_message_id IN ({})""", users))
    keys = [row[4] for row in facts if row[3] == 'desktop' and row[7] is None]
    managed = {key: (origin, sign, job, raw, audience) for key, origin, sign, job, raw, audience in _many(db,
        'SELECT request_id,room,fingerprint,job,receipt,audience FROM shared_requests WHERE request_id IN ({})', keys)}
    result = {}
    for uid, origin, version, channel, key, sign, intent, data, seal in facts:
        if (uid <= high or version != 1 or origin != room
                or intent not in ('plain', 'all', 'collaboration')):
            continue
        if channel == 'desktop':
            source = managed.get(key)
            if data is not None or not source or source[:2] != (room, sign):
                continue
            job, data, audience = source[2:]
        elif channel != 'web':
            continue
        try:
            ack = _ack(data)
        except (ValueError, TypeError, RecursionError):
            continue
        if ack['user_message_id'] != uid or ack['conversation_id'] != room:
            continue
        if channel == 'desktop' and (job != _job(ack, intent) or not _agrees(ack, audience, job)):
            continue
        if seal == _seal(channel, key, sign, users[uid][1], intent, ack):
            result[uid] = (ack, intent)
    return result, {row[0] for row in facts}


def _job(ack, intent):
    if intent == 'collaboration':
        return 'entry-' + str(ack['assistant_message_ids'][ack['recipients'][0]])
    return None


def _legacy_receipts(db, room, users):
    users = set(users)
    # The old table only carries the user ID inside the receipt. A malformed
    # receipt may conceal a second match. Do not pick an arbitrary first one.
    found, owners = {}, {}
    for job, raw, scope in db.execute(
            'SELECT job,receipt,audience FROM shared_requests WHERE room=?', (room,)):
        try:
            ack = _ack(raw)
        except (ValueError, TypeError, RecursionError):
            return None
        uid = ack['user_message_id']
        for mid in ack['assistant_message_ids'].values():
            if mid in owners:
                if owners[mid] in users:
                    found[owners[mid]] = None
                if uid in users:
                    found[uid] = None
            owners[mid] = uid
        if uid not in users:
            continue
        intent = 'collaboration' if job is not None else None
        if (uid in found or ack['conversation_id'] != room or job != _job(ack, intent)
                or not _agrees(ack, scope, job)):
            found[uid] = None
        else:
            found[uid] = (ack, intent)
    return found


class HistoryReader:
    """One read-only polling connection per running server. Never holds a
    transaction across calls. PRAGMA data_version is connection-local."""
    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True,
                                  check_same_thread=False, timeout=5)
        self.db.row_factory = sqlite3.Row
        self.version = None
        self.cached = {}

    @contextmanager
    def snapshot(self):
        with self.lock, self.db:
            self.db.execute('BEGIN')
            yield self.db

    def legacy(self, room, users):
        version = self.db.execute('PRAGMA data_version').fetchone()[0]
        if version != self.version:
            self.cached.clear()
            self.version = version
        # Bound retained receipts to recent requested pages, including the
        # common case of alternating two tabs in different conversations.
        key = room, tuple(users)
        if key not in self.cached:
            if len(self.cached) >= 8:
                self.cached.pop(next(iter(self.cached)))
            self.cached[key] = _legacy_receipts(self.db, room, users)
        return self.cached[key]

    def close(self):
        with self.lock:
            self.db.close()
            self.cached.clear()


def _resolve(db, room, users, high, reader=None):
    """Read only a filtered batch from a single snapshot. No prompt/alias inference."""
    if not users:
        return {}
    tables = {row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('shared_requests','collab_attempts')")}
    linked, seen = ({}, set()) if high is None else _facts(db, room, users, high)
    older = [uid for uid in users if (high is None or uid <= high) and uid not in seen]
    legacy = {}
    if older and 'shared_requests' in tables:
        legacy = reader.legacy(room, older) if reader else _legacy_receipts(db, room, older)
    if legacy is not None:
        for uid in older:
            if uid in legacy:
                if legacy[uid] is not None and uid not in linked:
                    linked[uid] = legacy[uid]
            elif users[uid][0] in LABELS:
                linked[uid] = (dict(recipients=[users[uid][0]], assistant_message_ids={}), None)

    mids = [mid for ack, _ in linked.values() for mid in ack['assistant_message_ids'].values()]
    children = {mid: (origin, sender, recipient, status) for mid, origin, sender, recipient, status
                in _many(db, '''SELECT id,conversation_id,sender_id,recipient_id,status
                                FROM workbench_messages WHERE id IN ({})''', mids)}
    entries = {}
    if 'collab_attempts' in tables:
        entries = {row[0]: tuple(row)[1:] for row in _many(db,
            '''SELECT message_id,job_id,call_id,role,agent_id,conversation_id,instruction,
                      logical_task_key,target_attempt,semantic_version
               FROM collab_attempts WHERE message_id IN ({})''', mids)}

    result = {}
    for uid, (ack, intent) in linked.items():
        recipient, text, status = users[uid]
        people = ack['recipients']
        if (not _positive(uid) or status != 'completed' or not isinstance(text, str)
                or recipient != ('all' if len(people) > 1 else people[0])
                or (intent == 'collaboration' and len(people) != 1)):
            continue
        for agent, mid in ack['assistant_message_ids'].items():
            child = children.get(mid)
            if (not child or child[:3] != (room, agent, 'user')
                    or child[3] not in ('pending', 'completed', 'failed', 'cancelled', 'interrupted')):
                break
            expected = None
            if intent == 'collaboration':
                expected = (_job(ack, intent), 'entry', 'entry', agent, room, text, '["entry"]', 1, 1)
            if entries.get(mid) != expected:
                break
        else:
            result[uid] = (ack, intent)
    return result


def verify_legacy(db, room, text, recipients, ack):
    """Old clients may recover a matching, provable receipt, never create a send."""
    ack = _ack(canonical(ack))
    uid = ack['user_message_id']
    high = _boundary(db)
    user = db.execute("""SELECT recipient_id,content,status FROM workbench_messages
        WHERE id=? AND conversation_id=? AND sender_id='user'""", (uid, room)).fetchone()
    if (not user or user[1] != text or ack['conversation_id'] != room
            or ack['recipients'] != recipients or (high is not None and uid > high)):
        raise ValueError(_INVALID)
    pair = _resolve(db, room, {uid: tuple(user)}, high).get(uid)
    if not pair or pair[0] != ack:
        raise ValueError(_INVALID)


def verify_start(db, room, agent, uid, mid, text, intent):
    """A registered branch can only start on its own original pending row."""
    row = db.execute("""SELECT u.recipient_id,u.content,u.status FROM workbench_messages u
        JOIN workbench_messages a ON u.conversation_id=a.conversation_id
        WHERE u.id=? AND u.sender_id='user' AND u.conversation_id=? AND a.id=?
          AND a.sender_id=? AND a.recipient_id='user' AND a.status='pending'""",
        (uid, room, mid, agent)).fetchone()
    if not row or row[1] != text:
        raise ValueError(_INVALID)
    high = _boundary(db)
    if high is None or uid <= high:
        raise ValueError(_INVALID)
    pair = _resolve(db, room, {uid: tuple(row)}, high).get(uid)
    if not pair or pair[1] != intent or pair[0]['assistant_message_ids'].get(agent) != mid:
        raise ValueError(_INVALID)


def annotate(db, messages, room, reader=None):
    """Add labels only after authorization, filtering and source separation."""
    user_rows = [m for m in messages if m['source'] == 'workbench' and m['sender_id'] == 'user'
                 and m['conversation_id'] == room]
    if not user_rows:
        return
    users = {m['id']: (m['recipient_id'], m['content'], m['status']) for m in user_rows}
    try:
        resolved = _resolve(db, room, users, _boundary(db), reader)
    except (sqlite3.Error, ValueError, TypeError, RecursionError):
        # Optional evidence being unreadable is not evidence of a broadcast.
        resolved = {}
    for row in user_rows:
        pair = resolved.get(row['id'])
        if pair:
            ack, intent = pair
            people = list(ack['recipients'])
            row.update(recipient_state='known', initial_recipients=people, intent=intent,
                       recipient_name='、'.join(LABELS[k] for k in people))
        else:
            row.update(recipient_state='unknown', initial_recipients=None, intent=None,
                       recipient_name='当时收件人不详')
