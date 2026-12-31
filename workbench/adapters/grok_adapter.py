"""Conservative Grok NDJSON boundary; no CLI, configuration or DB side effects."""
import json
import re

from workbench.adapters import cli_permissions as permissions


def diagnostic(text):
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', str(text))
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)
    text = re.sub(r'https?://\S+', '[url]', text, flags=re.IGNORECASE)
    text = re.sub(
        r'''(?ix)(["']?(?:proxy-)?authorization["']?\s*[=:]\s*)'''
        r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\r\n,;}]+)''',
        r'\1[redacted]', text)
    text = re.sub(
        r'''(?ix)(\b(?:bearer|basic)\s+)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s"',;]+)''',
        r'\1[redacted]', text)
    text = re.sub(
        r'''(?ix)(["']?(?:api[_-]?key|(?:access[_-]?|refresh[_-]?)?token|password|(?:client[_-]?)?secret)["']?\s*[=:]\s*)'''
        r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;}\]]+)''',
        r'\1[redacted]', text)
    return text[:500]


def _observe_file_event(event, observed):
    """Positive signals only. CLI events are not host file receipts."""
    if event.get('type') == 'tool_call':
        if event.get('toolName') == 'search_tool':
            observed['grok_search'] = True
        elif event.get('toolName') == 'use_tool':
            observed['grok_use'] = True
    elif event.get('type') == 'tool_call_update':
        raw = event.get('rawOutput')
        if not isinstance(raw, dict) or raw.get('type') != 'SearchTool':
            return
        content = raw.get('content')
        if not isinstance(content, str) or len(content) > 16384:
            return
        try:
            result = json.loads(content)
        except (ValueError, RecursionError):
            return
        if isinstance(result, dict) and result.get('status') == 'partial':
            observed['grok_partial'] = True


def parse_output(stdout, *, completion_evidence=None):
    texts, errors, notes, ids, reasons = [], [], [], set(), []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            if len(notes) < 10:
                notes.append(diagnostic(line))
            continue
        if not isinstance(event, dict):
            continue
        if completion_evidence is not None and 'file_events' in completion_evidence:
            _observe_file_event(event, completion_evidence['file_events'])
        kind = event.get('type')
        if kind == 'text' and isinstance(event.get('data'), str):
            texts.append(event['data'])
        elif kind == 'end':
            sid = event.get('sessionId')
            if isinstance(sid, str) and sid.strip() and all(c.isalnum() or c in '._-' for c in sid):
                ids.add(sid)
            else:
                errors.append('Invalid Grok session ID')
            reasons.append(event.get('stopReason'))
        elif kind == 'error':
            errors.append(diagnostic(event.get('message') or 'Grok CLI error'))
    completion = 'supported'
    if not reasons:
        completion = 'missing_end'
    elif any(reason is None for reason in reasons):
        completion = 'missing_stop_reason'
    elif any(reason not in ('end_turn', 'EndTurn', 'cancelled') for reason in reasons):
        completion = 'unsupported_stop_reason'
    elif 'cancelled' in reasons:
        completion = 'cli_cancelled'
    if completion_evidence is not None:
        completion_evidence['end_evidence'] = completion
    if not errors and completion != 'supported':
        errors.append('Grok normal completion evidence rejected '
                      f'(end_evidence={completion})')
    if not errors and len(ids) != 1:
        errors.append('Grok session ID missing or conflicting')
    return ''.join(texts).strip(), next(iter(ids)) if len(ids) == 1 else None, errors, notes


def command(executable, prompt_path, cwd, session_id, final_delivery, *,
            file_profile=None, allow_git=False):
    args = [executable, '--prompt-file', str(prompt_path), '--output-format', 'streaming-json',
            '--cwd', str(cwd), '--permission-mode', permissions.GROK_MODE]
    if not final_delivery:
        for tool in permissions.GROK_TOOLS:
            args += ['--allow', tool]
        if allow_git:
            args += ['--allow', permissions.GROK_GIT_TOOL]
        if file_profile:
            args += ['--agent', str(file_profile), '--allow', permissions.GROK_FILE_TOOL]
    args.append(permissions.GROK_NO_SUBAGENTS)
    if session_id:
        args += ['--resume', session_id]
    if final_delivery:
        args.extend(permissions.GROK_RESTRICTIONS)
    return args


def requested_recipients(content_targets, requested, collaboration):
    """A client may narrow a broadcast, never redirect a targeted request."""
    if requested is None:
        return content_targets
    if (not isinstance(requested, list) or not requested
            or any(not isinstance(x, str) for x in requested)
            or len(set(requested)) != len(requested)
            or not set(requested) <= set(content_targets)
            or (collaboration and requested != content_targets)):
        raise ValueError('Invalid recipients: refresh availability and retry')
    return [x for x in content_targets if x in requested]
