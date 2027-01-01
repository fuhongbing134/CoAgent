"""Shared sends: interpret the complete, unchanged text before checking authority."""
from dataclasses import dataclass
import re

from workbench.agents.agent_registry import DEFAULT_AGENTS
from workbench.collaboration.collaboration_entry import route_message

VERSION = 1
IDS = tuple(row['agent_id'] for row in DEFAULT_AGENTS if row['enabled'])
FIELDS = frozenset(('routing_version', 'intent', 'literal_marks', 'broadcast_marks'))
BROADCAST = ('all', 'everyone', '所有', '全部')
WORDS = {word.lower(): row['agent_id'] for row in DEFAULT_AGENTS
         for word in (row['agent_id'], row['name'], *row['aliases'])}
RESERVED = (*WORDS, *BROADCAST)
_REFRESH = '发送规则已变化，请刷新页面并核对收件人。'
_SIGNS = re.compile(r'[@＠]+')
_PROTECTED = re.compile(r'```[\s\S]*?(?:```|\Z)|`[^`\r\n]*`|(?ai:https?)://[^\s\ufeff]+')
_FULL = re.compile('|'.join(re.escape(w).replace(r'\ ', '[ \t]+')
                           for w in sorted(RESERVED, key=len, reverse=True)), re.ASCII | re.I)
_END = re.compile(r'[A-Za-z0-9_/-]|\.[A-Za-z0-9]')
_LEFT = re.compile(r'[A-Za-z0-9_\\]')
_WORD = re.compile(r'[\w-]+(?:[./][\w-]+)*')
_PACKAGE = re.compile(
    r'([a-z0-9][a-z0-9_-]*(?:\.[a-z0-9_-]+)*)/([a-z0-9][a-z0-9_-]*(?:\.[a-z0-9_-]+)*)'
    r'(?:@(?:[~^]?[0-9]+(?:\.[0-9]+)*(?:-[a-z0-9.-]+)?|latest|next))?(?![\w@＠/-]|\.[a-z0-9])', re.I)
_SECOND_WORD = re.compile(r'[ \t]+([A-Za-z]+)(?=[\s\ufeff]*\Z)')
_SPACE = re.compile(r'[ \t]+')


class Conflict(ValueError):
    """A syntax-valid request does not match its preview or this server."""


def contract():
    # Do not publish commands, credentials or even disabled member generations.
    return dict(routing_version=VERSION, words=WORDS, everyone=BROADCAST, registry=IDS)


@dataclass(frozen=True)
class Intent:
    kind: str
    mentions: tuple[str, ...]

    @property
    def collaboration(self):
        return self.kind == 'collaboration'

    @property
    def targets(self):
        return [self.mentions[0]] if self.collaboration else list(IDS)


def _decisions(items, decisions, purpose):
    last = 0
    if not isinstance(items, list):
        raise ValueError('请逐处核对点名。')
    for item in items:
        if (not isinstance(item, dict) or item.keys() != {'ordinal', 'token'}
                or type(item['ordinal']) is not int or item['ordinal'] <= last
                or item['ordinal'] in decisions or not isinstance(item['token'], str)):
            raise ValueError('正文选择已变化，请逐处重新核对。')
        last = item['ordinal']
        decisions[last] = (purpose, item['token'])


def _protected(text):
    # Offsets are local to this process. Only sign ordinals cross the wire.
    protected = bytearray(len(text))
    for span in _PROTECTED.finditer(text):
        protected[span.start():span.end()] = b'\1' * len(span[0])
    return protected


def _package(text, start):
    match = _PACKAGE.match(text, start)
    if not match or not match[0].isascii():
        return None
    if any(word.startswith(part.lower()) for part in match.groups() for word in RESERVED):
        return None
    return match.end()


def _choice(text, start, end, ordinal, decisions, *, broadcast=False):
    token = text[start:end]
    decision = decisions.pop(ordinal, None)
    if decision == ('text', token):
        return False
    if broadcast and decision == ('all', token):
        return True
    raise ValueError(f'第 {ordinal} 处点名未识别，请核对名字或按正文保留。')


def scan(text, *, managed=False, literals=(), broadcasts=()):
    """No narrowing on the first valid name. Later markers can invalidate it."""
    decisions = {}
    if literals != ():
        _decisions(literals, decisions, 'text')
    if broadcasts != ():
        _decisions(broadcasts, decisions, 'all')
    protected = _protected(text)
    mentions, everyone = [], False
    ordinal, consumed = 0, -1
    for signs in _SIGNS.finditer(text):
        start, after = signs.span()
        first = ordinal + 1
        ordinal += len(signs[0])
        before = text[start - 1] if start else ''
        if start < consumed or protected[start] or before == '\\':
            continue
        single = len(signs[0]) == 1
        embedded = single and start != consumed and _LEFT.fullmatch(before)
        if single and (package_end := _package(text, after)):
            consumed = package_end
            continue
        match = _FULL.match(text, after) if single else None
        key = _SPACE.sub(' ', match[0].lower()) if match else ''
        boundary = managed or not before.isalnum() and before != '_'
        if match and not _END.match(text, match.end()):
            if embedded:
                continue
            consumed = match.end()
            # An alias can also start a multi-word name. Do not submit a
            # partly typed display name as an alias plus a one-letter task.
            tail = _SECOND_WORD.match(text, consumed)
            if tail and any(name.startswith(key + ' ' + tail[1].lower()) for name in WORDS):
                raise ValueError(f'请补全第 {first} 处点名。')
            if key in BROADCAST:
                if text[start] == '＠':
                    raise ValueError(f'请在第 {first} 处选择 @all，确认发给全体。')
                everyone |= boundary
            elif WORDS[key] not in mentions:
                mentions.append(WORDS[key])
            continue
        word = _WORD.match(text, after)
        # Keep embedded addresses as text. A left neighbour alone cannot
        # authorize an empty, partial or unrecognized mark to broadcast.
        if embedded and word and '.' in word[0]:
            continue
        if not word or (single and any(w.startswith(word[0].lower()) for w in RESERVED)):
            raise ValueError(f'请补全第 {first} 处点名，或删除、转义该符号。')
        consumed = word.end()
        # The previous web parser treated a domain-like @all.com as broadcast.
        # Preserve that interpretation only after an explicit, exact choice.
        ambiguous = (not managed and boundary and key in BROADCAST and text[start] == '@'
                     and text[match.end():match.end()+1] == '.')
        everyone |= _choice(text, start, consumed, first, decisions, broadcast=ambiguous)
    if decisions:
        raise ValueError('正文选择与当前文字不符，请重新核对。')
    if managed and everyone and mentions:
        raise Conflict('全体与具体成员不能混合点名。')
    return Intent('all' if everyone else 'collaboration' if mentions else 'plain', tuple(mentions))


def check_envelope(payload, managed):
    if type(payload.get('routing_version')) is not int or payload['routing_version'] != VERSION:
        raise Conflict(_REFRESH)
    if not isinstance(payload.get('request_id'), str) or not re.fullmatch(
            r'[a-zA-Z0-9_-]{16,96}', payload['request_id']):
        raise ValueError('缺少有效的发送编号。')
    if ('conversation_id' not in payload or not isinstance(payload.get('recipients'), list)
            or managed and 'broadcast_marks' in payload):
        raise ValueError('请核对发送范围。')


def check_receipt_fields(fields, managed):
    """Only routing metadata may cross this read boundary. No text or grant tokens."""
    check_envelope(fields, managed)
    keys = {'conversation_id', 'request_id', 'recipients', 'collaboration_scope'} | FIELDS
    room = fields['conversation_id']
    if managed:
        keys |= {'member_revision', 'room_mode', 'room_revision', 'room_title'}
        revision = fields.get('member_revision')
        number = fields.get('room_revision')
        title = fields.get('room_title', '')
        if (not isinstance(revision, str) or not revision or fields.get('room_mode') not in ('project', 'read', 'none')
                or type(number) is not int or not 0 <= number < 2**63
                or not isinstance(title, str) or len(title) > 80):
            raise ValueError(_REFRESH)
    if (not fields.keys() <= keys or not isinstance(room, str) or not 1 <= len(room) <= 200
            or not room.isprintable() or fields.get('intent') not in ('plain', 'all', 'collaboration')
            or ('collaboration_scope' in fields) != (fields['intent'] == 'collaboration')):
        raise ValueError(_REFRESH)
    for name in ('recipients', 'collaboration_scope'):
        if name in fields:
            people = fields[name]
            if (not isinstance(people, list) or not people or any(p not in IDS for p in people)
                    or len(people) != len(set(people))):
                raise ValueError(_REFRESH)
    decisions = {}
    _decisions(fields.get('literal_marks', []), decisions, 'text')
    _decisions(fields.get('broadcast_marks', []), decisions, 'all')


def parse(payload, text, *, managed=False):
    """Legacy web requests need agreement with both interpretations."""
    if not (FIELDS & payload.keys()):
        if not managed and {'request_id', 'collaboration_scope'} & payload.keys():
            raise Conflict(_REFRESH)
        result = scan(text, managed=managed)
        if (result.targets, result.collaboration) != route_message(text):
            raise Conflict(_REFRESH)
        return result
    check_envelope(payload, managed)
    result = scan(text, managed=managed, literals=payload.get('literal_marks', []),
                  broadcasts=payload.get('broadcast_marks', []))
    if result.kind != payload.get('intent'):
        raise Conflict(_REFRESH)
    if not managed:
        if result.collaboration:
            if payload.get('collaboration_scope') != list(IDS):
                raise Conflict('可协作名单已变化，请重新核对。')
        elif 'collaboration_scope' in payload:
            raise Conflict('普通发送不包含协作范围。')
    return result
