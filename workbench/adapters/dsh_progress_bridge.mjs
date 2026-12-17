// Observe the public DSH plugin stream; durable --json output remains authoritative.
export const name = 'workbench-progress-bridge';
export const inject = ['agents', 'headlessStartup'];

const MAX_LINE = 65536;
const DIAGNOSTIC = '[workbench progress] DeepSeek live preview unavailable; formal output unchanged.\n';

export function apply(ctx) {
  const agents = ctx.get('agents');
  const requestedSession = ctx.get('headlessStartup').sessionId;
  let bound;
  let attempt;
  let stopped = false;

  const stop = () => {
    if (stopped) return;
    stopped = true;
    attempt = undefined;
    try { process.stderr.write(DIAGNOSTIC); } catch { /* Preview must not fail the Agent. */ }
  };
  const observe = (callback) => (event) => {
    if (stopped) return;
    try { callback(event); } catch { stop(); }
  };
  const envelope = (phase, extra = {}) => ({
    type: 'coagent.progress', version: 1, phase,
    session_id: bound.session.id, attempt_id: attempt.id,
    index: attempt.index, ...extra,
  });
  const write = (event) => {
    const line = JSON.stringify(event) + '\n';
    if (line.length > MAX_LINE) throw new Error('progress line too large');
    process.stdout.write(line);
  };
  const text = (kind, value) => {
    let offset = 0;
    while (offset < value.length) {
      let end = Math.min(offset + 8192, value.length);
      let event;
      for (;;) {
        // Never introduce a split inside a UTF-16 surrogate pair.
        if (end < value.length && end > offset &&
            value.charCodeAt(end - 1) >= 0xd800 && value.charCodeAt(end - 1) <= 0xdbff &&
            value.charCodeAt(end) >= 0xdc00 && value.charCodeAt(end) <= 0xdfff) end--;
        if (end <= offset) throw new Error('progress envelope too large');
        event = envelope('chunk', { kind, text: value.slice(offset, end) });
        if (JSON.stringify(event).length + 1 <= MAX_LINE) break;
        end = offset + Math.floor((end - offset) / 2);
      }
      write(event);
      attempt.index++;
      offset = end;
    }
  };

  ctx.on('agent/created', observe(({ agent }) => {
    if (agent.session.header.origin === 'subagent') return;
    // 0.3 exposes all live agents through list(), including subagents.
    const live = typeof agents.roots === 'function' ? agents.roots() : agents.list();
    const roots = live.filter((root) => root.session.header.origin !== 'subagent');
    if (roots.length > 1) return stop();
    if (roots[0] !== agent) return;
    if ((requestedSession !== undefined && agent.session.id !== requestedSession) ||
        (bound !== undefined && bound !== agent)) return stop();
    bound = agent;
  }), { global: true });

  ctx.on('agent/assistant-stream', observe(({ agent, frame }) => {
    if (agent !== bound) return;
    if (frame.type === 'start') {
      if (attempt !== undefined || typeof frame.attemptId !== 'string' || frame.attemptId === '') {
        return stop();
      }
      attempt = { id: frame.attemptId, index: 0 };
      write(envelope('start'));
      return;
    }
    if (attempt === undefined) return;
    if (frame.attemptId !== attempt.id) return stop();
    if (frame.type === 'chunk') {
      const { chunk } = frame;
      if (chunk.type !== 'reasoning-delta' && chunk.type !== 'text-delta') return;
      if (typeof chunk.text !== 'string') return stop();
      text(chunk.type === 'reasoning-delta' ? 'reasoning' : 'text', chunk.text);
    } else if (frame.type === 'end') {
      const state = frame.outcome.kind;
      if (state !== 'committed' && state !== 'abandoned') return stop();
      write(envelope('end', { state }));
      attempt = undefined;
    }
  }), { global: true });

  ctx.on('agent/disposed', observe(({ agent }) => {
    if (agent === bound) {
      stopped = true;
      attempt = undefined;
    }
  }), { global: true });
  ctx.effect(() => () => { stopped = true; attempt = undefined; });
}
