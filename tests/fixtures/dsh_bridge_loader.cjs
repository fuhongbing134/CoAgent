// This probe loads only Cordis, Loader, the local bridge and fake provider services.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

(async () => {
  const [asar, source] = process.argv.slice(2);
  const temporaryBase = path.resolve(os.tmpdir());
  const local = fs.mkdtempSync(path.join(temporaryBase, 'dsh-bridge-空 格-'));
  let root;
  try {
    const moduleURL = (name) => pathToFileURL(path.join(asar, 'dsh/node_modules/@deepseek-ai', name, 'lib/index.js')).href;
    const { Context } = await import(moduleURL('cordis'));
    const { default: Loader } = await import(moduleURL('cordis-plugin-loader'));
    const { loadOverlayPatches } = await import(moduleURL('dsh-app-boot'));
    const plugin = path.join(local, 'dsh_progress_bridge.mjs');
    const overlay = path.join(local, 'dsh_progress.patch.json');
    fs.copyFileSync(source, plugin);
    fs.copyFileSync(path.join(path.dirname(source), 'dsh_progress.patch.json'), overlay);
    const patches = loadOverlayPatches('dsh-bridge-offline-probe', overlay);
    assert.equal(patches[0].insert[0].name, pathToFileURL(plugin).href);
    root = new Context();
    const roots = [];
    root.provide('agents', { roots: () => roots.slice() });
    root.provide('headlessStartup', {});
    await root.plugin(Loader, { baseUrl: pathToFileURL(overlay).href });
    await root.loader.await();
    await root.loader.create(patches[0].insert[0]);
    await root.loader.await();
    const output = [];
    const original = process.stdout.write;
    process.stdout.write = (line) => { output.push(JSON.parse(line)); return true; };
    try {
      const agent = { session: { id: 'offline-root', header: { parentSession: 'fork-parent' } } };
      roots.push(agent);
      await root.serial('agent/created', { agent });
      const liveContext = root;
      const event = (frame) => liveContext.emit('agent/assistant-stream', { agent, frame });
      event({ type: 'start', attemptId: 'offline-root:1', turn: 1, step: 1 });
      event({ type: 'chunk', attemptId: 'offline-root:1', index: 0,
        chunk: { type: 'reasoning-delta', text: '受控过程🙂' } });
      event({ type: 'chunk', attemptId: 'offline-root:1', index: 1,
        chunk: { type: 'text-delta', text: '受控答复预览' } });
      event({ type: 'end', attemptId: 'offline-root:1', index: 2,
        outcome: { kind: 'committed', eventType: 'assistant/message', seq: 1 } });
      assert.deepEqual(output.map((e) => e.phase), ['start', 'chunk', 'chunk', 'end']);
      await root.fiber.dispose();
      root = undefined;
      event({ type: 'start', attemptId: 'offline-root:2' });
      assert.equal(output.length, 4);
    } finally { process.stdout.write = original; }
    console.log(JSON.stringify({ phases: output.map((e) => e.phase), injected: true, disposed: true }));
  } finally {
    if (root) await root.fiber.dispose();
    // The target is the exact fresh directory allocated above, never an input path.
    assert.equal(path.dirname(local), temporaryBase);
    fs.rmSync(local, { recursive: true, force: true });
  }
})().catch((error) => { console.error(error.stack); process.exitCode = 1; });
