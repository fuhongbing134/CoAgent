// Offline only. Exercise the real page, loopback HTTP and a fresh pair of databases.
const { chromium } = require('playwright');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const { createInterface } = require('node:readline');
const path = require('node:path');
const assert = require('node:assert/strict');

(async () => {
  const fixture = spawn(process.env.PYTHON || 'python', ['-I', '-B', '-X', 'utf8', '-u',
    path.join(__dirname, 'text_chat_server.py')], { windowsHide: true, stdio: ['pipe', 'pipe', 'inherit'] });
  const ended = once(fixture, 'exit');
  let browser, page;
  try {
    const input = createInterface({ input: fixture.stdout });
    const lines = input[Symbol.asyncIterator]();
    assert.equal((await lines.next()).value, 'OFFLINE_DEMO');
    const origin = (await lines.next()).value;
    assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
    browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_EXE });
    page = await browser.newPage({viewport: {width: 1440, height: 940}});
    page.setDefaultTimeout(8500);
    const problems = [], calls = [], cliRooms = [];
    let dropNextSend = false;
    page.on('pageerror', e => problems.push(e.message));
    await page.route('**/*', async route => {
      const r = route.request(), u = new URL(r.url());
      if (u.origin !== origin) {
        problems.push('external request blocked');
        return route.abort();
      }
      if (r.method() === 'POST') calls.push(u.pathname);
      if (r.method() === 'GET' && u.pathname === '/api/model-settings') {
        cliRooms.push(u.searchParams.get('conversation_id'));
      }
      if (dropNextSend && u.pathname === '/api/text-chat/send') {
        dropNextSend = false;
        const response = await route.fetch({maxRetries:0, maxRedirects:0});
        assert.ok(response.ok());
        return route.abort('connectionreset');
      }
      return route.continue();
    });
    const click = id => page.locator('#' + id).click();
    const connect = async (reuse = false) => {
      await click('api-config');
      if (reuse) {
        await page.locator('#api-reuse').waitFor();
        assert.equal(await page.inputValue('#api-key'), '');
        await click('api-reuse');
      } else {
        await page.locator('#api-remember').waitFor();
        assert.equal(await page.isChecked('#api-remember'), false);
        await page.fill('#api-key', 'offline-synthetic-only');
        await page.check('#api-remember');
        await click('api-connect');
      }
      await page.locator('#api-model').waitFor();
      assert.equal(await page.inputValue('#api-key'), '');
      await page.selectOption('#api-effort','low');
      await click('model-close');
    };
    const send = async value => {
      await page.fill('#message-input', value);
      await page.locator('#api-preview').waitFor();
      await click('send-button');
    };
    const pick = async id => page.selectOption('#conversation', id);
    const answer = text => page.locator('#messages strong').filter({hasText:text}).last().waitFor();
    await page.goto(origin);
    await page.fill('#message-input', 'private draft');
    await click('api-new');
    await page.fill('#api-title','default');
    await click('api-create-button');
    await page.locator('#api-config').waitFor();
    const cid = await page.inputValue('#conversation');
    assert.match(cid, /^api:[a-f0-9]{32}$/);
    // Opening shared settings from an API conversation must not target its ID.
    await click('api-config');
    await click('api-cli');
    await page.locator('#model-cards .model-card').nth(2).waitFor();
    assert.deepEqual(cliRooms, ['default']);
    assert.match(await page.innerText('#model-cards'), /客户端不可用/);
    await click('api-tab');
    await page.locator('#api-remember').waitFor();
    await click('model-close');
    assert.equal(await page.inputValue('#conversation'), cid);
    await connect();
    await send('@all 你好');
    await page.locator('#messages details.api-process[open]').waitFor();
    await answer('已记住');
    assert.equal(await page.locator('#messages details.api-process[open]').count(),0);
    await pick('default');
    assert.equal(await page.locator('#text-stop').isVisible(),false);
    assert.equal(await page.inputValue('#message-input'), 'private draft');
    await pick(cid);
    await answer('已记住');
    dropNextSend = true;
    await send('markup');
    await answer('蓝桥');
    assert.equal(dropNextSend, false);
    assert.equal(await page.inputValue('#message-input'), '');
    assert.ok(!(await page.innerText('body')).includes('正在核对原请求'));
    assert.ok((await page.innerText('#messages')).includes('{"status":"example"}'));
    assert.equal(await page.locator('#messages img').count(),0);
    await send('stop');
    await page.locator('#messages details.api-process[open]').waitFor();
    await click('text-stop');
    await page.locator('#messages').getByText(/已停止/).first().waitFor();
    assert.ok(!(await page.innerText('#messages')).includes('。。'));
    assert.ok(!(await page.innerText('#composer')).includes('已请求停止'));
    if (process.env.CHAT_SCREEN) await page.screenshot({path:process.env.CHAT_SCREEN});
    await pick('default');
    assert.equal(await page.locator('#text-stop').isVisible(),false);
    assert.equal(await page.locator('#stop-all,#stop-button').count(),0);
    await page.reload();
    await pick(cid);
    await answer('蓝桥');
    assert.equal(await page.locator('#messages details.api-process').count(),0);
    assert.equal(await page.locator('#send-button').isDisabled(),true);
    await connect(true);
    await send('重开后追问');
    await page.locator('#api-confirm').waitFor();
    assert.ok(!(await page.innerText('#api-confirm-text')).includes('stop'));
    await click('api-refuse');
    await click('send-button');
    await click('api-accept');
    await page.waitForFunction(() => [...document.querySelectorAll('#messages strong')]
      .filter(el => el.textContent === '蓝桥').length === 2);
    await click('api-config');
    await click('api-disconnect');
    await page.locator('#api-replace').waitFor();
    await page.fill('#api-key', 'offline-replacement-only');
    page.once('dialog', dialog => dialog.accept());
    await click('api-replace');
    await page.locator('#api-model').waitFor();
    assert.equal(await page.inputValue('#api-key'), '');
    await click('api-disconnect');
    page.once('dialog', dialog => dialog.accept());
    await click('api-forget');
    await page.locator('#api-remember').waitFor();
    assert.equal(await page.isChecked('#api-remember'), false);
    assert.equal(await page.locator('#api-reuse').isVisible(), false);
    await click('model-close');
    await answer('蓝桥');
    await page.click('#api-more summary');
    page.once('dialog', dialog => dialog.accept());
    await click('api-delete');
    await page.waitForFunction(() => ![...document.querySelectorAll('#conversation option')]
      .some(opt=>opt.textContent.includes('DeepSeek API') && opt.textContent.includes('default')));
    assert.equal(calls.filter(p=>p.endsWith('/send')).length,4);
    assert.deepEqual(calls.filter(p=>/\/(connect|remember|reuse|forget|disconnect)$/.test(p))
      .map(p=>p.split('/').at(-1)), ['remember','reuse','disconnect','remember','disconnect','forget']);
    assert.equal(calls.filter(p=>p.endsWith('/stop')).length,1);
    assert.ok(calls.every(p=>p.startsWith('/api/text-chat/')), 'Unexpected non-text POST');
    assert.deepEqual(problems,[]);
    console.log('PASS unified list, consent, drafts, process, lost reply, Markdown, stop, reload, follow-up, delete, save/reuse/replace/forget');
  } catch (error) {
    if (page && process.env.CHAT_SCREEN) await page.screenshot({path: process.env.CHAT_SCREEN});
    throw error;
  } finally {
    if (browser) await browser.close();
    fixture.stdin.end('\n');
    await ended;
  }
})().catch(e=>{console.error(e);process.exitCode=1;});
