"""Bounded, non-authoritative assistant previews; never a protocol receiver."""
import codecs
import hashlib
import json
import re


def safe_preview(text, *, limit=4000):
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
    text = ''.join(c for c in text if c in '\n\t' or ord(c) >= 32)
    text = re.sub(r'''(?i)((?:api[_-]?key|(?:access[_-]?)?token|password|secret|authorization)["']?\s*[=:]\s*)(?:"[^"]*(?:"|$)|'[^']*(?:'|$)|[^\s,;]+)''',
                  r'\1[redacted]', text)
    text = re.sub(r'(?i)\bBearer\s+[^\s,;]+|\bsk-[A-Za-z0-9_-]{12,}', '[redacted]', text)
    text = re.sub(r'https?://[^\s<>]+', '[url]', text)
    # Protocol blocks are staged final output, not ongoing human-readable prose.
    text = text.split('```', 1)[0]
    return (text[:limit] if limit else text).strip()


class AssistantStream:
    """Decode only proven backend event types, including split UTF-8/JSON lines.

    Stderr, tool output, session metadata and malformed/oversize lines are ignored.
    The emit callback receives bounded text and has no completion authority.
    """
    def __init__(self, agent_id, emit, *, event_emit=None):
        self.agent_id, self.emit = agent_id, emit
        self.event_emit = event_emit
        self.decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self.buffer, self.discarding, self.closed = '', False, False
        self.fenced = False
        self.grok_raw, self.grok_last, self.capped = '', '', False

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

    def _line(self, line):
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            return
        if not isinstance(event, dict):
            return
        text = None
        if self.agent_id == 'codex' and event.get('type') == 'item.completed':
            item = event.get('item')
            if isinstance(item, dict) and item.get('type') == 'agent_message':
                text = item.get('text')
        elif self.agent_id == 'grok' and event.get('type') == 'text':
            text = event.get('data')
        elif self.agent_id == 'deepseek-harness' and event.get('type') == 'text':
            text = event.get('text')
        if isinstance(text, str):
            truncated = False
            if self.agent_id == 'grok':
                if self.fenced or self.capped:
                    return
                # Grok text/data are deltas. Scrub the bounded accumulated text
                # before publishing a replacement preview, including split keys,
                # quoted values, bearer tokens, URLs and protocol fences.
                combined = self.grok_raw + text
                self.capped = len(combined) > 65536
                self.grok_raw = combined[:65536]
                if '```' in self.grok_raw:
                    self.fenced = True
                readable = self.grok_raw.split('```', 1)[0].rstrip('`')
                preview = safe_preview(readable, limit=None)
                if self.capped:
                    preview += '\n[过程较长，后续文字已省略]'
                preview = preview[-4000:]
                if preview == self.grok_last:
                    return
                self.grok_last = preview
            elif self.agent_id == 'deepseek-harness':
                # DSH emits complete committed text blocks, not Grok deltas.
                readable = safe_preview(text, limit=None)
                truncated = event.get('truncated') is True or len(readable) > 4000
                preview = readable[:4000].strip()
            else:
                preview = safe_preview(text)
            if preview:
                if self.event_emit:
                    source_id = (event.get('item', {}).get('id') if self.agent_id == 'codex'
                                 else event.get('id') if self.agent_id == 'grok' else None)
                    if not isinstance(source_id, str) or not re.fullmatch('[a-zA-Z0-9._-]{1,128}', source_id):
                        source_id = None
                    self.event_emit(preview, dict(source_type=event['type'], source_id=source_id,
                        source_sha256=hashlib.sha256(line.encode('utf-8')).hexdigest(),
                        preview_truncated=self.capped or truncated))
                else:
                    self.emit(preview)

    def finish(self):
        # No terminal tail can retroactively become a pre-exit observation.
        self.closed, self.buffer = True, ''
        self.grok_raw = ''
