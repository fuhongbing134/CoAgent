/* REQ-021. Real loopback pages and HTTP mutations with controlled registrations.
   The optional output directory receives synthetic page images only. */
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const readline = require('node:readline');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');

const python = process.env.PYTHON || 'python';
const captures = process.env.COAGENT_STOP_EVIDENCE;
const out = captures ? fs.mkdtempSync(path.join(captures, 'stop-pages-')) : null;
const message = mid => '[data-stop-message-id="' + mid + '"]';
const dialog = 'dialog.stop-confirm';
const confirm = dialog + ' button.stop-button';

async function run(browser, desktop) {
  const label = desktop ? 'desktop' : 'web';
  const child = spawn(python, ['-I','-B','-X','utf8',path.join(__dirname,'stop_scope_server.py'),
    ...(desktop ? ['--desktop'] : [])], {windowsHide:true, stdio:['pipe','pipe','pipe']});
  const exited = once(child, 'exit');
  let page, trace = '', checked = false;
  const lines = readline.createInterface({input:child.stdout});
  child.stderr.on('data', chunk => { trace += chunk.toString(); });
  const shot = async name => {
    if (out && page) await page.screenshot({path:path.join(out, label + '-' + name + '.png')});
  };
  let unblock;
  try {
    const seed = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('No loopback page')), 20000);
      child.once('exit', () => {clearTimeout(timer); reject(new Error(trace));});
      lines.on('line', line => {
        if (line === 'CHECKED') checked = true;
        if (line.startsWith('{"url":')) {clearTimeout(timer); resolve(JSON.parse(line));}
      });
    });
    page = await browser.newPage({viewport:{width:1460,height:960},deviceScaleFactor:1.5});
    page.setDefaultTimeout(8000);
    const errors = [], sent = [], forbidden = [];
    page.on('pageerror', e => errors.push(e.message));
    let delay = '', delivered, incompatible = false, broken = false;
    let taskFault = '';
    await page.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url());
      if (url.origin !== seed.url || url.pathname === '/api/runs') {
        forbidden.push(url.pathname);
        return route.abort();
      }
      if (taskFault && url.pathname === '/api/collaboration/tasks') {
        if (taskFault === 'missing') return route.fulfill({status:503,json:{}});
        const res = await route.fetch(), json = await res.json();
        // An inconsistent snapshot maps one running answer to two jobs.
        const other = structuredClone(json.tasks.find(t => t.state.job_id === 'P-1'));
        other.state.job_id = 'inconsistent';
        other.stop_control.proof += '-other';
        json.tasks.push(other);
        return route.fulfill({json});
      }
      if (broken && url.pathname === '/api/messages' && req.method() === 'GET')
        return route.fulfill({status:503,json:{}});
      if (incompatible && ['/api/messages','/api/collaboration/tasks'].includes(url.pathname)) {
        const res = await route.fetch(), json = await res.json();
        delete json.stop_supported;
        for (const row of json.tasks || json.messages) delete row.stop_control;
        return route.fulfill({json});
      }
      if (req.method() !== 'POST') return route.continue();
      const body = req.postDataJSON();
      if (url.pathname !== '/api/stop' && !['stop','cleanup'].includes(body.action)) {
        forbidden.push(url.pathname);
        return route.abort();
      }
      sent.push(body);
      if (!delay) return route.continue();
      const mode = delay;
      delay = '';
      const result = mode !== 'reject' && await route.fetch();
      const held = new Promise(resolve => {unblock = resolve;});
      delivered();
      await held;
      if (mode === 'lost') return route.abort();
      // Delay the original HTTP request until the service has seen B. Require
      // a real 409 instead of returning a synthetic rejection from the browser.
      if (mode === 'reject') return route.fulfill({response:await route.fetch()});
      return route.fulfill({response:result});
    });
    await page.goto(seed.url,{waitUntil:'domcontentloaded'});
    const select = async room => {
      await page.selectOption('#conversation',room);
      await page.evaluate(() => refreshAll());
      assert.equal(await page.inputValue('#conversation'),room);
      assert.equal(await page.locator('#text-stop').isVisible(),false);
      assert.equal(await page.locator('#stop-all,#stop-button,[data-stop-all]').count(),0);
    };
    const wait = selector => page.waitForSelector(selector, {state:'visible'});
    const refresh = () => page.evaluate(() => refreshAll());
    const count = async (selector, n) => {
      await page.waitForFunction(([sel,total]) => document.querySelectorAll(sel).length === total,[selector,n]);
    };
    await page.waitForSelector('#conversation option[value="F"]',{state:'attached'});
    // The room list and the managed-member state load independently.
    await page.waitForFunction(() => ready('agents'));
    assert.equal(await page.locator('#shared-new').isVisible(),desktop);
    await select('default'); // Only other rooms are active.
    assert.equal(await page.locator('.message-stop,.job-stop').count(),0);
    await select('A');
    await count('.message-stop',3);
    await shot('01-three-answers');
    const first = message(seed.group.codex);
    const detached = await page.locator(first).elementHandle();
    await select('C');
    await wait('.job-stop');
    await detached.evaluate(node => node.click());
    assert.equal(sent.length,0);
    await page.click(message(seed.worker));
    await wait(dialog);
    assert.equal(await page.evaluate(() => document.activeElement.textContent),'返回');
    const explanation = await page.innerText(dialog);
    for (const phrase of ['P-1','Codex','将请求停止','1 个待办','本轮问题将不能再回答','其他任务和对话不受影响'])
      assert.ok(explanation.includes(phrase),phrase);
    await shot('02-plan-impact');
    await page.keyboard.press('Escape');
    await count(dialog,0);
    await page.click('.job-stop');
    assert.equal(await page.innerText(dialog),explanation);
    await page.click(dialog + ' button.api-btn');
    await count(dialog,0);
    await page.click('.job-stop');
    const old = await page.locator(confirm).elementHandle();
    // Simulate navigation by a second UI control while the modal is open.
    await page.evaluate(() => selectShared('B'));
    await refresh();
    await count(dialog,0);
    await old.evaluate(node => node.click());
    await select('C');
    await old.evaluate(node => node.click());
    await page.click('.job-stop');
    const staleConfirm = await page.locator(confirm).elementHandle();
    taskFault = 'missing';
    await refresh();
    await count(dialog,0);
    await staleConfirm.evaluate(n => n.click());
    assert.equal(await page.locator('.job-stop').isDisabled(),true);
    assert.equal(await page.locator(message(seed.worker)).isDisabled(),true);
    await shot('02a-tasks-stale');
    taskFault = 'overlap';
    await refresh();
    assert.equal(await page.locator('.job-stop').count(),2);
    assert.equal(await page.locator('.job-stop:enabled,.message-stop:enabled').count(),0);
    assert.match(await page.innerText('#stop-feedback'),/核对停止范围/);
    assert.equal(sent.length,0);
    taskFault = '';
    await refresh();
    await count('.job-stop',1);
    await page.click(message(seed.worker));
    await wait(dialog);
    broken = true;
    await refresh();
    await count(dialog,0);
    assert.equal(await page.locator('.job-stop').isDisabled(),true);
    broken = false;
    await refresh();
    assert.equal(sent.length,0);
    await page.click('.job-stop');
    await page.locator(confirm).evaluate(n => {n.click();n.click();});
    await count('.job-stop',0);
    await page.getByText(/停止已核实/).waitFor();
    assert.deepEqual(sent.map(s => s.job_id),['P-1']);
    await shot('03-plan-end');
    await select('A');
    await detached.evaluate(node => node.click());
    assert.equal(sent.length,1);
    incompatible = true;
    await refresh();
    await count('.message-stop',0);
    assert.match(await page.innerText('#stop-feedback'),/更新服务/);
    incompatible = false;
    await refresh();

    // A target response arrives after B already has its own notification.
    const switchDuring = async (mode, target) => {
      delay = mode;
      const arrived = new Promise(resolve => {delivered = resolve;});
      await page.locator(target).evaluate(n => {n.click();n.click();});
      let timer;
      try {
        await Promise.race([arrived,new Promise((_,reject) => {
          timer = setTimeout(() => reject(new Error('No click: '+mode)),6500);
        })]);
      } finally { clearTimeout(timer); }
      await select('B');
      await wait(message(seed.peer));
      await page.evaluate(() => sharedStops.note('fixture','B 原提示，继续当前任务。'));
      const ended = page.waitForEvent(mode === 'lost' ? 'requestfailed' : 'requestfinished',
        req => req.method() === 'POST' && req.url().endsWith(
          target === confirm ? '/api/collaboration/action' : '/api/stop'));
      unblock();
      const request = await ended;
      if (mode !== 'lost') assert.equal((await request.response()).status(),mode === 'reject' ? 409 : 200);
      await refresh();
      assert.equal(await page.innerText('#stop-feedback'),'B 原提示，继续当前任务。');
      assert.equal(await page.locator(message(seed.peer)).isEnabled(),true);
    };
    await switchDuring('lost',first);
    await shot('04-other-room');
    await select('A');
    await count('.message-stop',2);
    await page.getByText(/已在启动前停止/).first().waitFor();
    await shot('05-only-one');
    await switchDuring('reject',message(seed.group.grok));
    await select('A');
    assert.match(await page.innerText('#stop-feedback'),/未执行，请刷新并核对原对象/);
    assert.equal(await page.locator(message(seed.group.grok)).isEnabled(),true);
    await select('E');
    assert.equal(await page.innerText(message(seed.entry)),'停止本次分工');
    await switchDuring('success',message(seed.entry));
    await select('D');
    await page.click('.job-stop');
    assert.match(await page.innerText(dialog),/不改写失败原因/);
    await shot('06-residual');
    await switchDuring('success',confirm);
    await select('D');
    await page.getByText(/清理已核实/).waitFor();
    assert.match(await page.innerText('#collaboration-tasks'),/失败/);
    await select('G');
    await page.click('.job-stop');
    const answered = await page.innerText(dialog);
    assert.match(answered,/本轮答复已收到并保留/);
    assert.doesNotMatch(answered,/本轮问题将不能再回答/);
    assert.match(await page.innerText('#collaboration-tasks'), /已收到答复，等待本项执行结束/);
    await shot('07-timely-answer');
    await page.keyboard.press('Escape');
    await count(dialog,0);
    await select('H');
    await page.click('.job-stop');
    assert.match(await page.innerText(dialog), /本轮答复已收到并保留/);
    assert.doesNotMatch(await page.innerText(dialog), /本轮问题将不能再回答|将请求停止/);
    assert.match(await page.innerText('#collaboration-tasks'), /已收到答复，等待处理/);
    assert.match(await page.innerText('#collaboration-tasks'), /预算不足/);
    await shot('08-budget-hold');
    await page.keyboard.press('Escape');
    await count(dialog,0);
    await select('F');
    assert.equal(await page.locator('.message-stop').count(),0);
    await page.click('.job-stop');
    assert.match(await page.innerText(dialog),/本轮问题将不能再回答/);
    await page.click(confirm);
    await page.getByText(/停止已核实/).waitFor();
    await page.reload({waitUntil:'domcontentloaded'});
    await select('A');
    await count('.message-stop',2);
    assert.equal(await page.locator(first).count(),0);
    await select('B');
    await wait(message(seed.peer));
    assert.deepEqual(sent.map(s => s.job_id || s.message_id),
      ['P-1',seed.group.codex,seed.group.grok,seed.entry,'P-2','P-3']);
    assert.deepEqual(sent.filter(s=>s.job_id).map(s=>s.action),['stop','cleanup','stop']);
    assert.deepEqual(forbidden,[]);
    assert.deepEqual(errors,[]);
    child.stdin.end('check\n');
    const [status] = await exited;
    assert.equal(status,0,trace);
    assert.ok(checked);
    console.log('PASS',label,'single, entry, cancel/confirm, wait, cleanup, no global, stale, 409, lost ACK, late success, B unchanged, saved replies during reserved work and budget hold');
  } catch (error) {
    await shot('error').catch(() => {});
    console.error(label,trace,error);
    throw error;
  } finally {
    if (unblock) unblock();
    if (page) await page.close();
    if (child.stdin.writable) child.stdin.end('abort\n');
    await exited;
    lines.close();
  }
}

(async () => {
  if (out) console.log(out);
  const browser = await chromium.launch({headless:true,executablePath:process.env.COAGENT_BROWSER_EXECUTABLE});
  try {
    await run(browser,false);
    await run(browser,true);
  } finally {await browser.close();}
})().catch(error => {console.error(error); process.exitCode=1;});
