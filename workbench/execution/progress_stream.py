"""Bounded, non-authoritative process and answer previews, never protocol input."""
import codecs
from collections import OrderedDict
import hashlib
import json
import re

from workbench.collaboration.collaboration_protocol import strict_object
from workbench.collaboration.structured_entry import readable_prefix


def safe_preview(text, *, limit=4000):
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
    text = ''.join(c for c in text if c in '\n\t' or ord(c) >= 32)
    text = re.sub(r'''(?i)((?:api[_-]?key|(?:access[_-]?)?token|password|secret|authorization)["']?\s*[=:]\s*)(?:"[^"]*(?:"|$)|'[^']*(?:'|$)|[^\s,;]+)''',
                  r'\1[redacted]', text)
    text = re.sub(r'(?i)\bBearer\s+[^\s,;]+|\bsk-[A-Za-z0-9_-]{12,}', '[redacted]', text)
    text = re.sub(r'https?://[^\s<>]+', '[url]', text)
    text = text.split(chr(96) * 3, 1)[0]
    return (text[:limit] if limit else text).strip()


class _Lane:
    """Clean an accumulated lane before clipping, including split secrets/fences."""
    def __init__(self):
        self.blocks = OrderedDict()
        self.omitted = False

    def put(self, key, text, *, delta=False, only=False, truncated=False):
        if only and key not in self.blocks:
            self.blocks.clear()
            self.omitted = False
        previous, old_cut = self.blocks.get(key, ('', False))
        value = previous + text if delta else text
        room = max(0, 65536 - sum(len(v[0]) for k, v in self.blocks.items() if k != key))
        self.blocks[key] = (value[:room], truncated or len(value) > room or (delta and old_cut))
        while len(self.blocks) > 24:
            self.blocks.popitem(last=False)
            self.omitted = True

    def preview(self, *, protected=False, partial=False):
        # Fences belong to a content block, not every future step/attempt.
        # Delta fragments within that block are still scrubbed together.
        blocks = (safe_preview(text.split(chr(96) * 3, 1)[0].rstrip(chr(96)), limit=None)
                  for text, _ in self.blocks.values())
        if protected:
            blocks = (readable_prefix(text, partial=partial) for text in blocks)
        readable = '\n'.join(blocks).strip()
        cut = self.omitted or any(flag for _, flag in self.blocks.values()) or len(readable) > 4000
        return readable[-4000:], cut


class AssistantStream:
    """Translate known backend contracts into independent replacement snapshots.

    Codex exec reasoning items are complete summaries, not token deltas. Grok
    thought and DSH reasoning-delta are upstream reasoning, not renamed summaries.
    Stderr/tools/final never become process text or gain completion authority.
    """
    def __init__(self, agent_id, emit, *, event_emit=None, structured_entry=False):
        self.structured_entry = structured_entry
        self.agent_id, self.emit = agent_id, emit
        self.event_emit = event_emit
        self.decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self.buffer, self.discarding, self.closed = '', False, False
        self.lanes = {name: _Lane() for name in ('process', 'answer_preview')}
        self.dirty, self.last = {}, {}
        self.counter = 0
        self.grok_response = 0
        self.bridge_seen, self.dsh_session, self.dsh_active = False, None, None
        self.dsh_finished = OrderedDict()

    def feed(self, stream, chunk):
        if self.closed or stream != 'stdout':
            return
        self.buffer += self.decoder.decode(chunk)
        while '\n' in self.buffer:
            line, self.buffer = self.buffer.split('\n', 1)
            if not self.discarding and len(line) <= 65536:
                self._line(line)
            self.discarding = False
        if len(self.buffer) > 65536:
            self.buffer, self.discarding = '', True
        # One spool read may contain hundreds of deltas: at most one write/lane.
        self._flush()

    @staticmethod
    def _identity(value):
        return isinstance(value, str) and bool(re.fullmatch(r'[a-zA-Z0-9._:-]{1,256}', value))

    def _put(self, lane, key, text, source, *, delta=False, only=False, truncated=False):
        # A native answer contains the full protocol, even in partial deltas.
        # Drop it before accumulating, persisting or publishing any preview.
        if self.structured_entry and lane == 'answer_preview':
            return
        self.lanes[lane].put(key, text, delta=delta, only=only, truncated=truncated)
        self.dirty[lane] = source

    def _discard_attempt(self, attempt, source):
        for name, lane in self.lanes.items():
            if lane.blocks.pop('dsh:' + attempt, None) is not None:
                self.dirty[name] = source

    def _bridge(self, event, source):
        if type(event.get('version')) is not int or event['version'] != 1:
            return
        sid, aid, phase, index = (event.get(k) for k in ('session_id', 'attempt_id', 'phase', 'index'))
        if not self._identity(sid) or not self._identity(aid) or type(index) is not int or index < 0:
            return
        if self.dsh_session is not None and sid != self.dsh_session:
            return
        if phase == 'start':
            if index != 0 or aid in self.dsh_finished or (self.dsh_active and self.dsh_active['id'] == aid):
                return
            if self.dsh_active:
                self._discard_attempt(self.dsh_active['id'], source)
            self.bridge_seen, self.dsh_session = True, sid
            self.dsh_active = dict(id=aid, next=0, invalid=False)
            return
        active = self.dsh_active
        if not active or active['id'] != aid or active['invalid']:
            return
        if index != active['next']:
            self._discard_attempt(aid, source)
            active['invalid'] = True
            return
        if phase == 'chunk':
            kind, text = event.get('kind'), event.get('text')
            if kind not in ('reasoning', 'text') or not isinstance(text, str):
                self._discard_attempt(aid, source)
                active['invalid'] = True
                return
            active['next'] += 1
            lane = 'process' if kind == 'reasoning' else 'answer_preview'
            source = dict(source, content_kind='reasoning' if kind == 'reasoning' else 'assistant_text', source_id=aid)
            self._put(lane, 'dsh:' + aid, text, source, delta=True, only=lane == 'answer_preview')
        elif phase == 'end':
            if event.get('state') != 'committed':
                self._discard_attempt(aid, source)
            self.dsh_finished[aid] = True
            while len(self.dsh_finished) > 24:
                self.dsh_finished.popitem(last=False)
            self.dsh_active = None

    def _line(self, line):
        try:
            event = strict_object(line) if self.structured_entry else json.loads(line)
        except (ValueError, TypeError, RecursionError):
            return
        if not isinstance(event, dict):
            return
        source = dict(source_type=event.get('type'), source_id=None,
                      source_sha256=hashlib.sha256(line.encode('utf-8', errors='replace')).hexdigest())
        if self.agent_id == 'deepseek-harness' and event.get('type') == 'coagent.progress':
            self._bridge(event, source)
            return
        if self.agent_id == 'codex' and event.get('type') == 'item.completed':
            item = event.get('item')
            if not isinstance(item, dict) or item.get('type') not in ('reasoning', 'agent_message') or not isinstance(item.get('text'), str):
                return
            self.counter += 1
            identity = item.get('id')
            identity = identity if self._identity(identity) else None
            source['source_id'] = identity
            summary = item['type'] == 'reasoning'
            source['content_kind'] = 'summary' if summary else 'assistant_text'
            self._put('process' if summary else 'answer_preview', identity or 'anonymous:' + str(self.counter),
                      item['text'], source, only=not summary)
        elif self.agent_id == 'grok' and event.get('type') == 'usage':
            # The documented per-response boundary starts a new reasoning block.
            self.grok_response += 1
        elif self.agent_id == 'grok' and event.get('type') in ('thought', 'text') and isinstance(event.get('data'), str):
            reasoning = event['type'] == 'thought'
            source['content_kind'] = 'reasoning' if reasoning else 'assistant_text'
            identity = event.get('id')
            source['source_id'] = identity if self._identity(identity) else None
            self._put('process' if reasoning else 'answer_preview',
                      'grok:' + str(self.grok_response) if reasoning else 'grok', event['data'], source, delta=True)
        elif (self.agent_id == 'deepseek-harness' and not self.bridge_seen and not self.structured_entry
              and event.get('type') == 'text' and isinstance(event.get('text'), str)):
            # Compatibility with the old committed-block contract: blocks are
            # independent, including duplicates and per-block fence/truncation.
            readable = safe_preview(event['text'], limit=None)
            preview = readable[:4000].strip()
            if preview:
                source['preview_truncated'] = event.get('truncated') is True or len(readable) > 4000
                if self.event_emit:
                    self.event_emit(preview, source)
                else:
                    self.emit(preview)

    def _flush(self):
        for lane, source in self.dirty.items():
            preview, cut = self.lanes[lane].preview(
                protected=self.structured_entry, partial=self.agent_id != 'codex')
            if not preview and lane not in self.last:
                continue
            kind = source.get('content_kind', 'reasoning' if lane == 'process' else 'assistant_text')
            current = preview, cut, kind
            if self.last.get(lane) == current:
                continue
            self.last[lane] = current
            source = dict(source, lane=lane, display_mode='replace', content_kind=kind, preview_truncated=cut)
            if self.event_emit:
                self.event_emit(preview, source)
            elif preview:
                self.emit(preview)
        self.dirty.clear()

    def finish(self):
        # A terminal tail cannot retroactively become a pre-exit observation.
        self.closed, self.buffer = True, ''
        self.lanes.clear()
        self.dirty.clear()
