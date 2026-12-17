// Offline contract tests. No profile, model, credentials, or database is loaded.
const assert = require('node:assert/strict');
const { test } = require('node:test');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { spawnSync } = require('node:child_process');
const bridgePath = path.resolve(__dirname, '../../workbench/adapters/dsh_progress_bridge.mjs');
const bridge = import(pathToFileURL(bridgePath).href);

function harness(apply, sessionId, registryMethod = 'roots') {
  const listeners = new Map();
  const effects = [];
  const roots = [];
  const output = [];
  const diagnostics = [];
  let failWrite = false;
  const capture = (run) => {
    const stdout = process.stdout.write;
    const stderr = process.stderr.write;
    process.stdout.write = (line) => {
      if (failWrite) throw new Error('sink unavailable');
      output.push(line);
      return true;
    };
    process.stderr.write = (line) => { diagnostics.push(line); return true; };
    try { return run(); } finally { process.stdout.write = stdout; process.stderr.write = stderr; }
  };
  const ctx = {
    get(key) { return key === 'agents' ? { [registryMethod]: () => roots.slice() } : { sessionId }; },
    on(name, listener, options) {
      assert.equal(options.global, true);
      if (!listeners.has(name)) listeners.set(name, []);
      listeners.get(name).push(listener);
    },
    effect(setup) { effects.push(setup()); },
  };
  capture(() => apply(ctx));
  const emit = (name, event) => capture(() => {
    for (const callback of listeners.get(name) ?? []) callback(event);
  });
  return {
    output, diagnostics, roots, ctx,
    events: () => output.map((line) => JSON.parse(line)),
    create(agent, isRoot = true) {
      if (isRoot) roots.push(agent);
      emit('agent/created', { agent });
    },
    stream: (agent, frame) => emit('agent/assistant-stream', { agent, frame }),
    remove: (agent) => emit('agent/disposed', { agent }),
    dispose() { for (const effect of effects.reverse()) effect(); },
    breakSink() { failWrite = true; },
  };
}
const agent = (id = 'root-session', header = {}) => ({ session: { id, header } });
const start = (attemptId = 'root-session:1') => ({ type: 'start', attemptId, turn: 1, step: 1 });
const chunk = (type, text, index = 0, attemptId = 'root-session:1') =>
  ({ type: 'chunk', attemptId, index, chunk: { type, text } });
const end = (kind = 'committed', attemptId = 'root-session:1') =>
  ({ type: 'end', attemptId, index: 99, outcome: { kind, eventType: 'assistant/message', seq: 3 } });

test('binds the main Agent at creation, before its first live event', async () => {
  const { apply, inject } = await bridge;
  assert.deepEqual(inject, ['agents', 'headlessStartup']);
  const h = harness(apply);
  const main = agent();
  const child = agent('child', { origin: 'subagent', parentSession: main.session.id });
  h.create(child, false);
  h.stream(child, start('child:1'));
  const owned = agent('runtime-child');
  h.create(owned, false);
  h.stream(owned, start('runtime-child:1'));
  h.create(main);
  h.stream(main, start());
  h.stream(child, chunk('reasoning-delta', 'CHILD_SECRET', 0, 'child:1'));
  h.stream(main, chunk('reasoning-delta', 'checking'));
  h.stream(main, end());
  assert.deepEqual(h.events().map((e) => e.phase), ['start', 'chunk', 'end']);
  assert.equal(h.events()[1].text, 'checking');
  assert.equal(h.events()[1].kind, 'reasoning');
  assert.ok(h.events().every((e) => e.session_id === main.session.id));
  assert.equal(h.diagnostics.length, 0);
});

test('0.3 list filters subagents and still requires a unique, matching session', async () => {
  const { apply } = await bridge;
  const h = harness(apply, 'root-session', 'list');
  const child = agent('child', { origin: 'subagent' });
  const main = agent();
  h.create(child);
  h.stream(child, start());
  h.create(main);
  h.stream(main, start());
  h.stream(child, chunk('text-delta', 'private child'));
  h.stream(main, chunk('text-delta', 'parent'));
  assert.deepEqual(h.events().map(e => e.phase), ['start', 'chunk']);
  assert.equal(h.events()[1].text, 'parent');
  h.create(agent('ambiguous'));
  h.stream(main, end());
  assert.equal(h.output.length, 2);
  assert.equal(h.diagnostics.length, 1);
  const mismatch = harness(apply, 'different', 'list');
  mismatch.create(main);
  mismatch.stream(main, start());
  assert.equal(mismatch.output.length, 0);
  assert.equal(mismatch.diagnostics.length, 1);
});

test('fork ancestry is accepted; exact Agent identity excludes reused session IDs', async () => {
  const { apply } = await bridge;
  const h = harness(apply);
  const fork = agent('root-session', { parentSession: 'old-parent' });
  h.create(fork);
  h.stream(agent('root-session'), start());
  assert.equal(h.output.length, 0);
  h.stream(fork, start());
  assert.equal(h.events()[0].session_id, 'root-session');
});

test('resume matches the requested session without changing fresh/resume inputs', async () => {
  const { apply } = await bridge;
  const h = harness(apply, 'resume-session');
  const main = agent('resume-session');
  h.create(main);
  h.stream(main, start('resume-session:1'));
  assert.equal(h.events()[0].session_id, 'resume-session');
  const wrong = harness(apply, 'requested');
  const other = agent('other');
  wrong.create(other);
  wrong.stream(other, start('other:1'));
  assert.equal(wrong.output.length, 0);
  assert.equal(wrong.diagnostics.length, 1);
});

test('multiple roots disable preview once without changing the Agent', async () => {
  const { apply } = await bridge;
  const h = harness(apply);
  const main = agent();
  h.create(main);
  h.stream(main, start());
  h.create(agent('other-root'));
  h.stream(main, chunk('text-delta', 'hidden'));
  h.stream(main, end());
  assert.equal(h.output.length, 1);
  assert.equal(h.diagnostics.length, 1);
  assert.equal(h.diagnostics[0].includes('other-root'), false);
});

test('only text deltas advance dense bridge indexes; retries stay separate', async () => {
  const { apply } = await bridge;
  const h = harness(apply);
  const main = agent();
  h.create(main);
  h.stream(main, start());
  h.stream(main, chunk('tool-call-delta', 'tool', 0));
  h.stream(main, chunk('reasoning-delta', '', 1));
  h.stream(main, chunk('reasoning-delta', 'first', 2));
  h.stream(main, chunk('usage', 'metadata', 3));
  h.stream(main, chunk('text-delta', 'candidate', 4));
  h.stream(main, end('abandoned'));
  h.stream(main, start('root-session:2'));
  h.stream(main, chunk('text-delta', 'final candidate', 11, 'root-session:2'));
  h.stream(main, end('committed', 'root-session:2'));
  const events = h.events();
  assert.deepEqual(events.map((e) => e.index), [0, 0, 1, 2, 0, 0, 1]);
  assert.deepEqual(events.filter((e) => e.phase === 'end').map((e) => e.state), ['abandoned', 'committed']);
  assert.deepEqual(events.filter((e) => e.phase === 'chunk').map((e) => e.kind), ['reasoning', 'text', 'text']);
});

test('long escaped Unicode stays intact and every wire line is bounded', async () => {
  const { apply } = await bridge;
  const h = harness(apply);
  const main = agent('session-' + '\u0001'.repeat(5000));
  const attemptId = 'attempt-' + '\u0002'.repeat(4000);
  const value = '汉🙂\\\n\u0003'.repeat(10000);
  h.create(main);
  h.stream(main, start(attemptId));
  h.stream(main, chunk('text-delta', value, 0, attemptId));
  h.stream(main, end('committed', attemptId));
  assert.equal(h.diagnostics.length, 0);
  assert.ok(h.output.every((line) => line.length <= 65536));
  const pieces = h.events().filter((e) => e.phase === 'chunk');
  assert.equal(pieces.map((e) => e.text).join(''), value);
  assert.ok(pieces.every((e) => !/[\uD800-\uDBFF]$/.test(e.text) && !/^[\uDC00-\uDFFF]/.test(e.text)));
  assert.equal(h.events().at(-1).index, pieces.length);
});

test('observer and sink exceptions only disable preview with a fixed diagnostic', async () => {
  const { apply } = await bridge;
  const h = harness(apply);
  const main = agent();
  h.create(main);
  h.breakSink();
  assert.doesNotThrow(() => h.stream(main, start()));
  assert.doesNotThrow(() => h.stream(main, chunk('text-delta', 'later')));
  assert.equal(h.diagnostics.length, 1);
  assert.equal(h.diagnostics[0].includes('sink unavailable'), false);
  const malformed = harness(apply);
  malformed.create(main);
  malformed.stream(main, start());
  assert.doesNotThrow(() => malformed.stream(main, { type: 'chunk', attemptId: 'root-session:1' }));
  assert.equal(malformed.diagnostics.length, 1);
});

test('missing starts, disposed Agents and unloaded plugins produce no late output', async () => {
  const { apply } = await bridge;
  for (const action of ['remove', 'dispose']) {
    const h = harness(apply);
    const main = agent();
    h.create(main);
    h.stream(main, chunk('text-delta', 'before start'));
    h.stream(main, end());
    assert.equal(h.output.length, 0);
    h.stream(main, start());
    action === 'remove' ? h.remove(main) : h.dispose();
    h.stream(main, chunk('text-delta', 'after disposal'));
    assert.equal(h.output.length, 1);
    assert.equal(h.diagnostics.length, 0);
  }
});

test('overlapping or mismatched attempts disable preview rather than mixing text', async () => {
  const { apply } = await bridge;
  for (const bad of [start('other'), chunk('text-delta', 'other', 0, 'other'),
                     { ...end(), outcome: { kind: 'invented' } }]) {
    const h = harness(apply);
    const main = agent();
    h.create(main);
    h.stream(main, start());
    h.stream(main, bad);
    h.stream(main, chunk('text-delta', 'late'));
    assert.equal(h.output.length, 1);
    assert.equal(h.diagnostics.length, 1);
  }
});

test('invalid text, attempt IDs and oversized envelopes cannot break formal execution', async () => {
  const { apply } = await bridge;
  for (const bad of [start(''), chunk('text-delta', 123), start('x'.repeat(70000))]) {
    const h = harness(apply);
    const main = agent();
    h.create(main);
    if (bad.type === 'chunk') h.stream(main, start());
    assert.doesNotThrow(() => h.stream(main, bad));
    assert.equal(h.diagnostics.length, 1);
    assert.ok(h.output.every((line) => line.length <= 65536));
  }
});

test('installed Electron/Cordis loads the file overlay without a profile or model', {
  skip: !process.env.DSH_BRIDGE_ELECTRON || !process.env.DSH_BRIDGE_ASAR,
}, () => {
  const result = spawnSync(process.env.DSH_BRIDGE_ELECTRON,
    ['--expose-internals', path.resolve(__dirname, '../fixtures/dsh_bridge_loader.cjs'),
      process.env.DSH_BRIDGE_ASAR, bridgePath],
    { env: { ...process.env, ELECTRON_RUN_AS_NODE: '1' }, encoding: 'utf8', timeout: 20000 });
  assert.ifError(result.error);
  assert.equal(result.status, 0, result.stderr);
  const summary = JSON.parse(result.stdout.trim());
  assert.deepEqual(summary.phases, ['start', 'chunk', 'chunk', 'end']);
  assert.equal(summary.injected, true);
  assert.equal(summary.disposed, true);
});
