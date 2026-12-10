/* One controlled native process supplies the actual SQLite-backed page in each case. */
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

async function main() {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'unified-progress-'));
  const python = process.argv[2] || process.env.PYTHON || 'python';
  const child = spawn(python, ['-I', '-X', 'utf8', '-B', path.join(__dirname, 'unified_progress_server.py'),
    '--root', directory], {cwd:path.resolve(__dirname, '../..'), windowsHide:true,
      env:{...process.env, TEMP:directory, TMP:directory, AGENT_BRIDGE_DB:path.join(directory, 'import-only.db'),
        PYTHONDONTWRITEBYTECODE:'1', RUN_LIVE_AGENT_TESTS:'0'}, stdio:['ignore','pipe','pipe']});
  let stderr = '', ready, context;
  child.stderr.on('data', data => { stderr = (stderr + data.toString()).slice(-16000); });
  const exited = new Promise(resolve => child.once('exit', (code, signal) => resolve({code, signal})));
  const evidence = [];
  try {
    ready = await new Promise((resolve, reject) => {
      let buffer = '';
      const timer = setTimeout(() => reject(new Error('Fixture startup timeout: ' + stderr)), 20000);
      child.once('error', error => {clearTimeout(timer); reject(error);});
      child.once('exit', code => {clearTimeout(timer); reject(new Error('Fixture exited ' + code + ': ' + stderr));});
      child.stdout.on('data', data => {
        buffer += data.toString();
        for (;;) {
          const end = buffer.indexOf('\n');
          if (end < 0) break;
          const line = buffer.slice(0, end); buffer = buffer.slice(end + 1);
          try { const value = JSON.parse(line); if (value.url) {clearTimeout(timer); resolve(value);} } catch (_) {}
        }
      });
    });
    const request = async (endpoint, body) => {
      const response = await fetch(ready.url + endpoint, {method:body === undefined ? 'GET' : 'POST',
        headers:{'Content-Type':'application/json', 'X-Test-Token':ready.token},
        body:body === undefined ? undefined : JSON.stringify(body), signal:AbortSignal.timeout(5000)});
      const result = await response.json();
      assert.equal(response.status, 200, endpoint + ': ' + JSON.stringify(result));
      return result;
    };
    const waitState = async (predicate, label, timeout=15000) => {
      const deadline = Date.now() + timeout;
      let state;
      while (Date.now() < deadline) {
        state = await request('/test/state');
        assert.equal(state.error, null, label + ': ' + state.error);
        if (predicate(state)) return state;
        await sleep(80);
      }
      throw new Error(label + ' timed out: ' + JSON.stringify(state));
    };
    context = await chromium.launchPersistentContext(path.join(directory, 'chrome-profile'),
      {executablePath:process.env.COAGENT_BROWSER_EXECUTABLE, headless:true,
        viewport:{width:1100,height:950}, args:['--no-first-run','--no-default-browser-check']});
    const page = context.pages()[0] || await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(ready.url, {waitUntil:'domcontentloaded'});
    for (const [agent, exitCode] of [['codex',0], ['grok',0], ['deepseek-harness',0], ['grok',73]]) {
      const identity = await request('/test/start', {agent, exit_code:exitCode});
      const row = '[data-message-key="workbench:' + identity.message_id + '"]';
      await page.waitForFunction(({row,agent}) => {
        const node = document.querySelector(row + ' [data-part="process"]');
        return node?.tagName === 'SECTION' && node.textContent.includes('PROCESS_' + agent + '_ONE');
      }, {row,agent}, {timeout:15000});
      await page.locator(row + ' [data-part="process"]').scrollIntoViewIfNeeded();
      let before = await waitState(state => Boolean(state.progress?.first_visible), agent + ' first paint');
      assert.equal(before.message.content, '');
      assert.equal(before.message.status, 'pending');
      assert.equal(before.run.state, 'running');
      assert.equal(before.done, false);
      assert.equal(before.message.execution_progress.run_id, identity.run_id);
      assert(before.receipts.every(receipt => receipt.run_id === identity.run_id && receipt.alive_ns > 0));
      assert.equal(await page.locator(row + ' [data-part="process"] b').count(), 0, 'Process HTML must remain text');
      assert(!(await page.locator(row + ' [data-part="body"]').innerText()).includes('PROCESS_'));
      await request('/test/advance', {});
      await page.waitForFunction(({row,agent}) => {
        const process = document.querySelector(row + ' [data-part="process"]');
        const body = document.querySelector(row + ' [data-part="body"]');
        return process?.textContent.includes('PROCESS_' + agent + '_TWO') &&
          body?.textContent.includes('答复生成中') && body.textContent.includes('FINAL_' + agent + '_RESULT');
      }, {row,agent}, {timeout:15000});
      before = await waitState(state => {
        const events = state.progress?.events || [];
        return ['process','answer_preview'].every(lane => {
          const event = events.find(item => item.lane === lane);
          return event && state.receipts.some(receipt => receipt.seq === event.seq && receipt.run_id === identity.run_id);
        });
      }, agent + ' both lane paint receipts');
      assert.equal(before.message.content, '', 'Observed text must never settle the canonical body');
      assert.equal(before.message.status, 'pending');
      assert.equal(before.run.state, 'running');
      assert.equal(before.done, false);
      assert.equal(before.progress.events.find(event => event.lane === 'process').content_kind,
        agent === 'codex' ? 'summary' : 'reasoning');
      assert(before.progress.events.every(event => event.display_mode === 'replace'));
      assert(!(await page.locator(row + ' [data-part="process"]').innerText()).includes('FINAL_'));
      assert(!(await page.locator('body').innerText()).includes('FIXTURE_STDERR_MUST_NOT_APPEAR'));
      await page.screenshot({path:path.join(directory, agent + '-' + exitCode + '-pending.png')});
      await request('/test/release', {});
      const after = await waitState(state => state.done, agent + ' native terminal');
      const expectedStatus = exitCode ? 'failed' : 'completed';
      assert.equal(after.run.state, expectedStatus);
      assert.equal(after.run.exit_confirmed, 1);
      assert.equal(after.message.status, expectedStatus);
      assert.equal(after.progress.closed, true);
      assert.equal(after.message.content, exitCode ? 'CONTROLLED_FAILED_73' : 'FINAL_' + agent + '_RESULT');
      assert(after.timing.exit_observed_ns > Math.max(...before.receipts.map(receipt => receipt.alive_ns)));
      await page.waitForFunction(({row,content}) => {
        const process = document.querySelector(row + ' [data-part="process"]');
        const body = document.querySelector(row + ' [data-part="body"]');
        return process?.tagName === 'DETAILS' && !process.open && body?.textContent === content &&
          !document.querySelector(row + ' [data-preview-lane="answer_preview"]');
      }, {row,content:after.message.content}, {timeout:15000});
      await page.locator(row + ' [data-part="process"] > summary').click();
      assert((await page.locator(row + ' [data-part="process"]').innerText()).includes('PROCESS_' + agent + '_TWO'));
      await page.screenshot({path:path.join(directory, agent + '-' + exitCode + '-terminal.png')});
      evidence.push({agent, exit_code:exitCode, identity, before, after});
    }
    assert.deepEqual(errors, []);
    fs.writeFileSync(path.join(directory, 'results.json'), JSON.stringify({passed:true, model_calls:0,
      chain:'controlled native process -> AssistantStream -> temporary SQLite -> fetch_messages -> actual PAGE -> browser paint receipt -> original handle alive',
      cases:evidence}, null, 2));
    await request('/test/shutdown', {});
    const end = await Promise.race([exited, sleep(10000).then(() => {throw new Error('Fixture shutdown timeout');})]);
    assert.equal(end.code, 0, stderr);
    console.log(JSON.stringify({passed:true, native_cases:evidence.length, model_calls:0, evidence:directory,
      agents:evidence.map(item => ({agent:item.agent, exit_code:item.exit_code, run_id:item.identity.run_id,
        receipts:item.before.receipts.map(receipt => receipt.seq)}))}));
  } finally {
    if (context) await context.close();
    if (child.exitCode === null && child.signalCode === null) {
      if (ready) {
        try {await fetch(ready.url + '/test/shutdown', {method:'POST', headers:{'X-Test-Token':ready.token},
          body:'{}', signal:AbortSignal.timeout(3000)});} catch (_) {}
      }
      const ended = await Promise.race([exited, sleep(10000).then(() => null)]);
      if (!ended) child.kill();
    }
  }
}

main().catch(error => { console.error(error.stack || error); process.exitCode = 1; });
