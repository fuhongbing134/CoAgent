/* Real page/DOM over a finite private fixture server; no model or main service. */
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');

async function main() {
  const python = process.argv[2] || process.env.PYTHON || 'python';
  const stopMode = process.argv[3] === '--stop';
  const child = spawn(python, ['-I', '-X', 'utf8', '-B', path.join(__dirname, 'r6_r7_joint_server.py'),
    ...(stopMode ? ['--stop'] : [])],
    {cwd:path.resolve(__dirname, '../..'), windowsHide:true, stdio:['ignore','pipe','pipe']});
  let log = '', ready, context;
  child.stderr.on('data', data => { log += data.toString(); });
  try {
    ready = await new Promise((resolve, reject) => {
      let buffer = '';
      const timer = setTimeout(() => reject(new Error('Fixture startup timeout: ' + log)), 20000);
      child.once('exit', code => { clearTimeout(timer); reject(new Error('Fixture exited ' + code + ': ' + log)); });
      child.stdout.on('data', data => {
        buffer += data.toString();
        for (;;) {
          const end = buffer.indexOf('\n');
          if (end < 0) break;
          const line = buffer.slice(0, end); buffer = buffer.slice(end+1);
          try { const value = JSON.parse(line); if (value.url) {clearTimeout(timer); resolve(value);} } catch (_) {}
        }
      });
    });
    fs.writeFileSync(path.join(ready.case_dir, 'server-ready.json'), JSON.stringify(ready, null, 2));
    // The bundled waitForFunction polls truthiness synchronously. An async
    // predicate returns a truthy Promise, even when its eventual result is false.
    // Poll asynchronous HTTP state here, and reserve waitForFunction for DOM-only checks.
    const waitJson = async (endpoint, predicate, timeout, label) => {
      const deadline = Date.now() + timeout, observations = [];
      let last;
      while (Date.now() < deadline) {
        const response = await fetch(ready.url + endpoint, {signal:AbortSignal.timeout(3000)});
        assert.equal(response.status, 200, label + ': HTTP ' + response.status);
        last = await response.json();
        const accepted = predicate(last);
        assert.equal(typeof accepted, 'boolean', label + ': polling predicate must be synchronous boolean');
        observations.push({observed_at_ms:Date.now(), accepted,
          phase:last.lifecycle?.[0]?.phase, used:last.lifecycle?.[0]?.used,
          calls:last.calls?.length});
        if (accepted) {
          fs.writeFileSync(path.join(ready.case_dir, label + '.json'), JSON.stringify({observations, last}, null, 2));
          return last;
        }
        if (observations.length > 128) observations.shift();
        await new Promise(resolve => setTimeout(resolve, 100));
      }
      fs.writeFileSync(path.join(ready.case_dir, label + '-timeout.json'), JSON.stringify({observations, last}, null, 2));
      throw new Error(label + ': timed out; see retained last state and polling observations');
    };
    context = await chromium.launchPersistentContext(path.join(ready.case_dir, 'chrome-profile'),
      {...(process.env.COAGENT_BROWSER_EXECUTABLE ? {executablePath:process.env.COAGENT_BROWSER_EXECUTABLE} : {}), headless:true,
       env:{...process.env, TMP:path.join(ready.case_dir,'tmp'), TEMP:path.join(ready.case_dir,'tmp')},
       viewport:{width:1500,height:1100}});
    const page = context.pages()[0] || await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(ready.url, {waitUntil:'domcontentloaded'});
    await page.waitForFunction(() => document.querySelector('#messages'));
    const sent = await page.evaluate(async nonce => {
      const response = await fetch('/api/messages', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({conversation_id:'default', recipients:['codex'],
          content:'@Codex controlled joint R6 R7 ' + nonce})});
      return {status:response.status, body:await response.json()};
    }, ready.token);
    assert.equal(sent.status, 202, JSON.stringify(sent));
    await page.waitForFunction(nonce => ['codex','grok'].every(agent => {
      const node = document.querySelector('pre[data-preview-task="joint-' + agent + '"]');
      if (!node || !node.getClientRects().length) return false;
      const rect = node.getBoundingClientRect(), clip = document.querySelector('#stream').getBoundingClientRect();
      return Math.min(rect.bottom, clip.bottom, innerHeight) > Math.max(rect.top, clip.top, 0) &&
        node.textContent.includes('JOINT_PREVIEW_' + agent + '_' + nonce);
    }), ready.token, {timeout:30000});
    await waitJson('/api/messages?conversation_id=default&limit=100', data => {
      return ['joint-codex','joint-grok'].every(task => data.messages.some(message =>
        message.status === 'pending' && message.execution_progress?.task_id === task &&
        Boolean(message.execution_progress.first_visible)));
    }, 15000, 'visible-receipts-observed');
    const visible = await page.locator('pre[data-preview-task^="joint-"]').evaluateAll(nodes => nodes.map(node => {
      const rect=node.getBoundingClientRect(),clip=document.querySelector('#stream').getBoundingClientRect();
      return {run_id:node.dataset.previewRun, task_id:node.dataset.previewTask, seq:node.dataset.previewSeq,
        visible:!!node.getClientRects().length && Math.min(rect.bottom,clip.bottom,innerHeight)>Math.max(rect.top,clip.top,0),
        text:node.textContent};
    }));
    assert.equal(visible.length, 2);
    assert.equal(new Set(visible.map(item => item.run_id)).size, 2);
    assert(visible.every(item => item.visible));
    assert(!(await page.locator('body').innerText()).includes('RAW_STDERR_SECRET'));
    fs.writeFileSync(path.join(ready.case_dir, 'dom-before-release.json'), JSON.stringify(visible, null, 2));
    await page.screenshot({path:path.join(ready.case_dir, 'two-visible-before-release.png'), fullPage:true});
    const post = async endpoint => {
      const response = await fetch(ready.url + endpoint, {method:'POST', headers:{'X-Test-Token':ready.token}});
      const data = await response.json();
      assert.equal(response.status, 200, endpoint + ': ' + JSON.stringify(data));
      return data;
    };
    let checked;
    if (stopMode) {
      assert.equal(ready.stop_mode, true);
      await page.locator('.job-stop').click();
      await page.getByRole('button', {name:'结束这项协作', exact:true}).click();
      await waitJson('/test/state', data => {
        const original = new Set(data.attempts.filter(attempt => attempt.role === 'collaborator').map(attempt => attempt.run_id));
        const runs = data.runs.filter(run => original.has(run.run_id));
        const job = data.jobs[0], life = data.lifecycle[0];
        const stopEvents = data.events.filter(event => event.job_id === job?.job_id && event.kind === 'cancel_then_stop');
        return data.jobs.length === 1 && job.stopped === 1 &&
          data.lifecycle.length === 1 && life.job_id === job.job_id && ['quiescing', 'stopped'].includes(life.phase) &&
          stopEvents.length === 1 && stopEvents[0].state === 'done' &&
          data.views.length === 1 && data.views[0].job_id === job.job_id && data.views[0].state.phase === 'stopped' &&
          data.calls.length === 3 && runs.length === 2 &&
          runs.every(run => run.state === 'cancelled' && run.exit_confirmed) &&
          data.domains.every(domain => domain.state === 'idle' && !domain.owner_run_id);
      }, 30000, 'stop-terminal-observed-before-check');
      checked = await post('/test/check-stop');
      await page.locator('.job-stop').waitFor({state:'detached', timeout:10000});
      // Hiding the action proves neither release nor the next poll's visible outcome.
      await page.getByText('停止已核实，原执行已退出或未启动。', {exact:true}).waitFor({timeout:15000});
      await page.waitForFunction(() =>
        [...document.querySelectorAll('#messages .stop-status')].filter(
          item => item.textContent === '已确认退出。').length === 2, null, {timeout:15000});
      await page.screenshot({path:path.join(ready.case_dir, 'stopped-terminal.png'), fullPage:true});
    } else {
      await post('/test/release');
      const terminal = await waitJson('/test/state', data =>
        data.lifecycle.length === 1 && data.lifecycle[0].phase === 'completed' &&
        data.calls.length === 5 && data.runs.length === 5 &&
        data.runs.every(run => run.state === 'completed' && run.exit_confirmed) &&
        data.domains.every(domain => domain.state === 'idle' && !domain.owner_run_id),
        30000, 'terminal-observed-before-check');
      assert.equal(terminal.lifecycle[0].phase, 'completed', 'Never check or shut down a working owner');
      checked = await post('/test/check');
    }
    assert.equal(checked.passed, true);
    assert.equal(errors.length, 0, JSON.stringify(errors));
    fs.writeFileSync(path.join(ready.case_dir, 'browser-result.json'), JSON.stringify({passed:true, visible,
      check:checked, page_errors:errors, model_calls:0}, null, 2));
    console.log(JSON.stringify({passed:true, case_dir:ready.case_dir,
      check:stopMode ? 'joint-stop-check.json' : 'joint-check.json'}));
  } catch (error) {
    if (ready) {
      let state_before_shutdown, snapshot_error;
      try {
        const response = await fetch(ready.url + '/test/state', {signal:AbortSignal.timeout(3000)});
        state_before_shutdown = await response.json();
      } catch (failure) { snapshot_error = String(failure); }
      fs.writeFileSync(path.join(ready.case_dir, 'browser-failure.json'), JSON.stringify({
        passed:false, error:error.stack || String(error), state_before_shutdown, snapshot_error, model_calls:0}, null, 2));
    }
    throw error;
  } finally {
    if (context) await context.close();
    if (ready) {
      fs.writeFileSync(path.join(ready.case_dir, 'stop-fixture'), ready.token);
      try { await fetch(ready.url + '/test/shutdown', {method:'POST', headers:{'X-Test-Token':ready.token}, signal:AbortSignal.timeout(3000)}); } catch (_) {}
    }
    await new Promise(resolve => { if (child.exitCode !== null) resolve(); else child.once('exit', resolve); });
    if (ready) fs.writeFileSync(path.join(ready.case_dir, 'server.log'), log);
  }
}
main().catch(error => { console.error(error.stack || String(error)); process.exitCode = 1; });
