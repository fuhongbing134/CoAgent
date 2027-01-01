// Private HTTP + original page and database. No Agent/model or project file I/O.
'use strict';
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createInterface} = require('node:readline');
const path = require('node:path');
const assert = require('node:assert/strict');

// Rendering the option depends on the list only. The title and limit
// need the roster as well. Never wait for the expected title or limit.
async function savedRoom(page, id) {
  await page.selectOption('#conversation',id);
  await page.waitForFunction(room => selectedConversation === room && roomReady() && !pendingRooms.has(room), id);
}

async function crossWindow(context, origin, posts, problems) {
  const a = await context.newPage(), b = await context.newPage();
  const late = await context.newPage();
  const input = '#message-input', mode = '#room-mode', select = '#conversation';
  const title = '文件　核对';
  const nameRoom = async page => {
    await page.click('#room-rename');
    await page.fill('#room-title', title);
    await page.press('#room-title', 'Enter');
    await page.locator('#room-name').waitFor({state:'hidden'});
  };
  const submit = async (page, text, level) => {
    await page.fill(input,text);
    await page.click('#send-button');
    await page.locator('#messages').getByText(new RegExp('offline-[0-9]+-codex-' + level)).first().waitFor();
    // History can arrive before the POST acknowledgment.
    await page.waitForFunction(() => !sendingHere());
    assert.equal(await page.inputValue(input),'');
  };
  const blocked = async (text, count) => {
    assert.equal(await a.inputValue(input),text);
    assert.ok(await a.isDisabled('#send-button'));
    await a.evaluate(() => document.getElementById('composer').requestSubmit());
    assert.ok(await a.isDisabled('#send-button'));
    assert.equal(posts.length,count);
  };
  for (const page of [a,b,late]) {
    page.setDefaultTimeout(9000);
    page.on('pageerror', error => problems.push(error.message));
    await page.goto(origin);
    await page.locator('#member-picker input').nth(2).waitFor();
    await page.waitForFunction(() => sendReady());
  }
  // Keep this tab on its original valid but stale snapshot. Holding a
  // request past the 10 s network timeout disables sending by design.
  // Both reads must be stale. A new message with its room missing is
  // a visible contradiction and must block the POST (REQ-024 A07).
  await late.evaluate(async () => {
    await refreshAll();
    const original = getJson;
    const rooms = snapshots.get('rooms').data;
    const history = snapshots.get('messages').data;
    if (history.messages.length || rooms.conversations.some(c=>c.conversation_id === 'default'))
      throw new Error('expected a fresh default room');
    getJson = async (...args) => {
      const data = await original(...args);
      if (args[0] === '/api/conversations') return structuredClone(rooms);
      return args[0].startsWith('/api/messages?') ? structuredClone(history) : data;
    };
    window.restoreListAndHistory = () => { getJson = original; return refreshAll(); };
  });
  await late.fill(input, '同一草稿重试');
  await nameRoom(a);
  await a.selectOption(mode,'none');
  for (const i of [1,2]) await a.locator('#member-picker input').nth(i).uncheck();
  await a.fill(input,'默认对话的未发草稿');
  await submit(b,'另一窗口首发','write');
  const keep = a.getByRole('button',{name:'按原设置另开'});
  await keep.waitFor();
  await blocked('默认对话的未发草稿',1);
  await keep.click();
  const id = await a.inputValue(select);
  assert.notEqual(id,'default');
  assert.equal(await a.textContent('#room-rename'),title);
  assert.equal(await a.inputValue(input),'默认对话的未发草稿');
  assert.equal(await a.inputValue(mode),'none');
  assert.equal(await a.locator('#member-picker input:checked').count(),1);
  assert.equal(posts.length,1);
  await b.click('#shared-new');
  const other = await b.inputValue(select);
  assert.notEqual(id,other);
  assert.equal(id.split('-')[1],other.split('-')[1]);
  await nameRoom(b);
  for (const i of [1,2]) await b.locator('#member-picker input').nth(i).uncheck();
  await submit(a,'原稿另开','none');
  await submit(b,'同名同号','write');
  await a.waitForFunction(other => !!document.querySelector('#conversation option[value="' + other + '"]'),other);
  const labels = await a.locator('#conversation option').filter({hasText:title}).allTextContents();
  assert.equal(new Set(labels).size,2);
  await savedRoom(b,id);
  assert.equal(await b.inputValue(mode),'none');
  await a.fill(input,'草稿不能默默升权');
  for (const i of [1,2]) await a.locator('#member-picker input').nth(i).uncheck();
  // Hold the real GET result in the page. A cancelled poll must not
  // fall through a second Playwright route while the tab is closing.
  await a.evaluate(id => {
    const original = getJson;
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    window.releaseReads = () => { getJson = original; release(); };
    getJson = async (...args) => {
      const result = await original(...args);
      if (args[0].startsWith('/api/messages?') && roomInfo.get(id)?.room_mode === 'project') {
        window.messagesHeld = true;
        await gate;
      }
      return result;
    };
  }, id);
  try {
    await b.selectOption(mode,'project');
    await a.getByRole('button',{name:'确认当前权限'}).waitFor();
    await a.waitForFunction(() => window.messagesHeld);
    assert.equal(await a.inputValue(mode),'project');
    await blocked('草稿不能默默升权',3);
  } finally {
    await a.evaluate(() => releaseReads());
  }
  await a.getByRole('button',{name:'确认当前权限'}).click();
  assert.equal(posts.length,3);
  await a.selectOption(mode,'read');
  await submit(a,'草稿不能默默升权','read');
  assert.equal(posts.length,4);
  assert.equal(posts.at(-1).room_mode,'read');
  assert.deepEqual(posts.at(-1).recipients,['codex']);
  // Only this tab still sees a blank default room. Its first POST is
  // definitely rejected, so adopting the saved room must drop room_title.
  const post = async (page, selector, status) => {
    const response = page.waitForResponse(r => r.url() === origin + '/api/messages' && r.request().method() === 'POST');
    await page.click(selector);
    assert.equal((await response).status(),status);
  };
  try {
    await post(late,'#send-button',409);
    assert.equal(posts.at(-1).room_title,'');
  } finally {
    await late.evaluate(()=>restoreListAndHistory());
  }
  await late.getByRole('button',{name:'采用当前设置'}).click();
  assert.equal(await late.inputValue(input),'同一草稿重试');
  await post(late,'#send-button',202);
  assert.equal(posts.at(-1).room_title,undefined);
  assert.notEqual(posts.at(-1).request_id,posts.at(-2).request_id);
  await late.close();
  // Both tabs offer the same history expansion. The second approval loses
  // the race. A manual retry must never replay its single-use confirmation.
  await a.click('#shared-new');
  const fresh = await a.inputValue(select);
  for (const i of [1,2]) await a.locator('#member-picker input').nth(i).uncheck();
  await submit(a,'只发给首位','write');
  await b.waitForFunction(id => !!document.querySelector('#conversation option[value="' + id + '"]'),fresh);
  await b.selectOption(select,fresh);
  const allow = '#shared-history [value="allow"]';
  for (const page of [a,b]) {
    await page.fill(input,page === a ? '保留历史确认稿' : '先许可');
    await post(page,'#send-button',409);
    await page.locator(allow).waitFor();
  }
  await post(b,allow,202);
  await post(a,allow,409);
  assert.ok(posts.at(-1).history_confirmation);
  assert.equal(await a.inputValue(input),'保留历史确认稿');
  await post(a,'#send-button',202);
  assert.equal(posts.at(-1).history_confirmation,undefined);
  assert.equal(posts.at(-1).request_id,posts.at(-2).request_id);
  console.log('PASS retry after a competing first send and after another tab consents to shared history');
  assert.deepEqual(problems,[]);
  await a.close();
  await b.close();
  console.log('PASS two windows, first send preserves local choices, duplicate serials, wide spaces, delayed permission refresh');
}

async function main() {
  const fixture = spawn(process.env.PYTHON || 'python', ['-I', '-B', '-u', '-X', 'utf8',
    path.join(__dirname, 'req020_members_server.py'), ...process.argv.slice(2)], {windowsHide:true, stdio:['pipe', 'pipe', 'inherit']});
  const ended = once(fixture, 'exit');
  let browser, page;
  const problems = [], posts = [];
  try {
    const lines = createInterface({input:fixture.stdout})[Symbol.asyncIterator]();
    const origin = (await lines.next()).value;
    assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
    browser = await chromium.launch({headless:true, executablePath:process.env.COAGENT_BROWSER_EXECUTABLE});
    const context = await browser.newContext({viewport:{width:1280,height:800}});
    page = await context.newPage();
    page.setDefaultTimeout(9000);
    page.on('pageerror', e => problems.push(e.message));
    let changeInFlight = false, loseResponse = false, loseRequest = false, loseSetting = false;
    await context.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url());
      if (url.origin !== origin) {
        problems.push('external request blocked');
        return route.abort();
      }
      if (url.pathname === '/api/shared-room' && loseSetting) {
        loseSetting = false;
        return route.abort();
      }
      if (url.pathname === '/api/messages' && req.method() === 'POST') {
        posts.push(req.postDataJSON());
        if (loseRequest) {
          loseRequest = false;
          return route.abort();
        }
        if (loseResponse) {
          loseResponse = false;
          const accepted = await route.fetch();
          assert.equal(accepted.status(),202);
          return route.abort();
        }
        if (changeInFlight) {
          changeInFlight = false;
          await configure('lost');
        }
      }
      return route.continue();
    });
    const mode = page.locator('#room-mode');
    const start = page.locator('#shared-new');
    const title = page.locator('#room-rename');
    const select = page.locator('#conversation');
    const rename = async name => {
      await title.click();
      await page.fill('#room-title', name);
      await page.press('#room-title', 'Enter');
      await page.locator('#room-name').waitFor({state:'hidden'});
    };
    const boxes = page.locator('#member-picker input');
    const send = page.locator('#send-button');
    const hint = page.locator('#compose-hint');
    const draft = page.locator('#message-input');
    const history = page.locator('#shared-history');
    const choose = value => history.locator('[value="' + value + '"]').click();
    const configure = async name => {
      fixture.stdin.write(name + '\n');
      assert.equal((await lines.next()).value, name);
    };
    const complete = async (action, expectedMode, beforeSettings) => {
      const pending = page.waitForResponse(r => r.url() === origin + '/api/messages' && r.request().method() === 'POST');
      await action();
      const response = await pending;
      const ack = await response.json();
      assert.equal(response.status(), 202, ack.error);
      assert.equal(posts.at(-1).files_mode, undefined);
      assert.ok(['project','read','none'].includes(posts.at(-1).room_mode));
      for (const id of ack.recipients) {
        await page.locator('#messages').getByText('offline-' + ack.user_message_id + '-' + id + '-' + expectedMode,
          {exact:true}).first().waitFor();
      }
      await page.waitForFunction(()=>!sendingHere());
      assert.equal(await draft.inputValue(), '');
      if (beforeSettings) await beforeSettings();
      // Message and room updates are independent. Do not use the contents
      // of the selector as the readiness condition for its own assertion.
      await page.waitForFunction(()=>ready('rooms') && !pendingRooms.has(selectedConversation));
      assert.equal(await mode.inputValue(), posts.at(-1).room_mode);
      return ack;
    };

    await page.goto(origin);
    await start.waitFor();
    if (process.argv.includes('--no-api')) {
      // Entering an API chat clears shared snapshots. Only the shared
      // startup path should wait on the shared room's settings.
      await page.waitForFunction(() => roomReady());
      assert.ok(await page.locator('#api-new').isHidden());
      await draft.fill('保留旧稿');
      await start.click();
      assert.ok(await send.isDisabled());
      assert.equal(await draft.inputValue(),'');
      await rename('无 API 对话');
      const room = await select.inputValue();
      await draft.fill('新稿');
      await select.selectOption('default');
      assert.equal(await draft.inputValue(),'保留旧稿');
      await select.selectOption(room);
      assert.equal(await draft.inputValue(),'新稿');
      assert.equal(await title.textContent(),'无 API 对话');
      assert.equal(posts.length,0);
      assert.deepEqual(problems,[]);
      console.log('PASS API disabled, shared draft isolation and naming');
      await configure('full');
      await crossWindow(context, origin, posts, problems);
      return;
    }
    await page.waitForFunction(() => /^api:/.test(document.querySelector('#conversation').value));
    assert.equal(await page.locator('#member-picker').isHidden(), true);
    const api = await select.inputValue();
    await page.setViewportSize({width:1024,height:768});
    await draft.fill('API 原稿');
    await start.click();
    const first = await select.inputValue();
    assert.equal(await draft.inputValue(),'');
    assert.match(await title.textContent(),/^共享对话 1$/);
    assert.equal(await mode.inputValue(), 'project');
    await page.locator('#room-note').filter({hasText:'首次发送'}).waitFor();
    await title.click();
    await page.fill('#room-title', '长'.repeat(81));
    await page.press('#room-title', 'Enter');
    assert.match(await page.innerText('#room-name-error'), /80/);
    assert.equal(await page.inputValue('#room-title'), '长'.repeat(81));
    await page.click('#room-name-cancel');
    assert.equal(await title.textContent(), '共享对话 1');
    await rename('长'.repeat(80));
    assert.equal(await title.textContent(), '长'.repeat(80));
    await rename('   ');
    assert.equal(await title.textContent(), '共享对话 1');
    await rename('   同名   ');
    await draft.fill('第一份草稿');
    await start.click();
    const second = await select.inputValue();
    assert.notEqual(first,second);
    await rename('同名');
    await draft.fill('第二份草稿');
    await mode.selectOption('none');
    await select.selectOption(api);
    assert.equal(await draft.inputValue(),'API 原稿');
    await page.waitForResponse(r => r.url() === origin + '/api/conversations');
    await select.selectOption(first);
    assert.equal(await title.textContent(),'同名');
    assert.equal(await draft.inputValue(),'第一份草稿');
    await select.selectOption(second);
    assert.equal(await draft.inputValue(),'第二份草稿');
    assert.equal(await mode.inputValue(),'none');
    assert.equal(posts.length,0);
    assert.ok(await page.evaluate(() => ['shared-new','api-new','room-mode','room-rename','message-input'].every(id => {
      const box = document.getElementById(id).getBoundingClientRect();
      return box.width > 0 && box.left >= 0 && box.right <= innerWidth && box.bottom <= innerHeight;
    })));
    console.log('PASS 1024x768 two new rooms, API switch, draft, empty/duplicate/80/81-character names');
    await page.selectOption('#conversation', 'default');
    await hint.filter({hasText:'Agent 管理'}).waitFor();
    const empty = page.locator('#messages .empty');
    await empty.filter({hasText:'暂无可用成员'}).waitFor();
    assert.match(await empty.textContent(), /Agent 管理.*普通文本对话/);
    assert.ok(await send.isDisabled());
    assert.equal(posts.length, 0);
    console.log('PASS empty membership, API default, switch to disabled shared chat');

    await configure('full');
    await boxes.nth(2).waitFor();
    await empty.filter({hasText:'选择接收成员'}).waitFor();
    await draft.fill('@');
    assert.deepEqual(await page.locator('.mention-option-name').allTextContents(), ['Codex','Grok','所有 Agent']);
    await draft.fill('首次共享');
    assert.match(await hint.textContent(), /单选成员/);
    await mode.selectOption('read');
    assert.equal(await page.locator('#member-picker select').count(),0);
    assert.ok(await send.isEnabled());
    assert.match(await hint.textContent(), /本次文件只读/);
    await boxes.nth(1).uncheck();
    // First acceptance and both replies arrive before the saved settings.
    // Hold delivery of the actual list, not the POST or the server.
    await page.evaluate(async () => {
      await refreshAll();
      const original = getJson;
      let release;
      const gate = new Promise(resolve=>{release = resolve;});
      window.restoreFirstRoom = () => { getJson = original; release(); };
      getJson = async (...args) => {
        const data = await original(...args);
        if (args[0] === '/api/conversations' &&
            data.conversations.some(c=>c.conversation_id === 'default')) {
          window.firstSettingsHeld = true;
          await gate;
        }
        return data;
      };
    });
    let pair;
    try {
      pair = await complete(() => send.click(), 'read', async () => {
        await page.waitForFunction(()=>window.firstSettingsHeld && messageRows.size === 3);
        assert.ok(await mode.isDisabled());
        assert.equal(await mode.locator('option:checked').textContent(),'权限待核对');
        assert.match(await page.innerText('#room-note'),/等待核对/);
        await draft.fill('等待列表期间的后稿');
        assert.ok(await send.isDisabled());
        await page.evaluate(()=>composerNode.requestSubmit());
        assert.equal(posts.length,1);
        if (process.env.REQ024_SCREENSHOTS)
          await page.screenshot({path:path.join(process.env.REQ024_SCREENSHOTS,'first-ack.png')});
        await page.evaluate(()=>restoreFirstRoom());
      });
    } finally {
      await page.evaluate(()=>restoreFirstRoom());
    }
    assert.equal(await draft.inputValue(),'等待列表期间的后稿');
    assert.ok(await mode.isEnabled() && await send.isEnabled());
    assert.equal(posts.length,1);
    if (process.env.REQ024_SCREENSHOTS)
      await page.screenshot({path:path.join(process.env.REQ024_SCREENSHOTS,'first-settings.png')});
    assert.deepEqual(pair.recipients, ['codex','grok']);
    assert.equal(posts.at(-1).room_mode, 'read');
    assert.deepEqual(await boxes.evaluateAll(list => list.map(x => x.checked)),[true,true,true]);
    for (const invalid of ['@未知 核对', '@DeepSeek 协作', '@all @Codex 核对']) {
      await draft.fill(invalid);
      assert.ok(await send.isDisabled(), invalid);
    }
    await draft.fill('@OpenAI 请邀请\n@xAI 两人核对');
    const picker = page.locator('#member-picker');
    assert.equal(await picker.locator('strong').innerText(),'可协作');
    assert.match(await picker.locator('label').nth(0).innerText(),/Codex\s*先接手/);
    assert.match(await picker.locator('label').nth(1).innerText(),/DeepSeek Harness\s*不可协作/);
    assert.equal((await picker.locator('label').nth(2).innerText()).trim(),'Grok');
    assert.equal(await send.innerText(),'发送');
    assert.match(await page.locator('#send-description').textContent(),/可协作 Codex、Grok/);
    const entry = await complete(() => send.click(), 'read');
    assert.deepEqual(entry.recipients, ['codex']);
    assert.deepEqual(posts.at(-1).collaboration_scope, ['codex','grok']);
    console.log('PASS manual subset, capability filtering, 2 replies, explicit and rejected invitations');

    await draft.fill('三方共享');
    await send.click();
    await history.waitFor();
    assert.match(await history.innerText(), /DeepSeek Harness/);
    assert.doesNotMatch(await history.innerText(), /Codex|Grok/);
    const original = posts.at(-1);
    await choose('cancel');
    assert.equal(await draft.inputValue(), '三方共享');
    await send.click();
    await history.waitFor();
    assert.deepEqual(posts.at(-1), original);
    const all = await complete(() => choose('allow'), 'read');
    assert.deepEqual(all.recipients, ['codex','deepseek-harness','grok']);
    assert.deepEqual(posts.at(-1), {...original, history_confirmation:posts.at(-1).history_confirmation});
    assert.ok(posts.at(-1).history_confirmation);
    console.log('PASS new member history, cancel, same request, confirm, three replies');

    await draft.fill('名单变化');
    await boxes.nth(1).uncheck();
    await boxes.nth(2).uncheck();
    await configure('revised');
    const review = page.getByRole('button', {name:'重新核对名单'});
    await review.waitFor();
    assert.ok(await send.isDisabled());
    assert.equal(await draft.inputValue(), '名单变化');
    await review.click();
    assert.deepEqual(await boxes.evaluateAll(list => list.map(x => x.checked)), [true,false,false]);
    assert.equal(await mode.inputValue(), 'read');
    assert.deepEqual((await complete(() => send.click(), 'read')).recipients, ['codex']);
    assert.equal(posts.at(-1).member_revision, 'revised');
    assert.equal(posts.at(-1).room_mode, 'read');
    console.log('PASS stale draft, reconfirm membership, same identity needs no new history consent');

    await configure('account');
    await page.waitForFunction(() => document.querySelector('#member-picker').dataset.key.includes('account'));
    await draft.fill('更换账号');
    await send.click();
    await history.waitFor();
    assert.match(await history.innerText(), /Codex/);
    assert.doesNotMatch(await history.innerText(), /DeepSeek|Grok/);
    await choose('blank');
    await page.waitForFunction(() => /^shared-/.test(document.querySelector('#conversation').value));
    assert.equal(await draft.inputValue(), '更换账号');
    assert.doesNotMatch(await page.innerText('#messages'), /offline-/);
    assert.equal(await mode.inputValue(), 'read');
    const blank = await complete(() => send.click(), 'read');
    assert.match(blank.conversation_id, /^shared-/);
    assert.equal(posts.at(-1).history_confirmation, undefined);
    assert.equal(posts.length, 8);
    console.log('PASS account changed, blank conversation, no prior history or automatic send');

    await page.setViewportSize({width:860, height:660});
    await draft.fill('提交时名单变化');
    changeInFlight = true;
    const refused = page.waitForResponse(r => r.url() === origin + '/api/messages' && r.request().method() === 'POST');
    await send.click();
    const changed = await refused;
    assert.equal(changed.status(), 409);
    assert.match((await changed.json()).error, /未派发/);
    await review.waitFor();
    assert.ok(await send.isDisabled());
    assert.equal(await draft.inputValue(), '提交时名单变化');
    assert.doesNotMatch(await page.innerText('#messages'), /提交时名单变化/);
    assert.equal(posts.length, 9);
    assert.deepEqual(problems, []);
    console.log('PASS in-flight revision change returns HTTP 409 without a new message');

    await configure('account');
    await page.waitForFunction(() => document.querySelector('#member-picker').dataset.key.includes('account'));
    await select.selectOption(first);
    await review.waitFor();
    await review.click();
    await boxes.first().check();
    await complete(() => send.click(), 'read');
    await rename('开发');
    await select.selectOption(second);
    await review.waitFor();
    await review.click();
    await boxes.first().check();
    await complete(() => send.click(), 'none');
    await rename('讨论');
    await select.selectOption(blank.conversation_id);
    await rename('检查');
    const savedRooms = [[first,'开发','project'],[second,'讨论','none'],[blank.conversation_id,'检查','read']];
    const reloaded = await context.newPage();
    reloaded.setDefaultTimeout(9000);
    reloaded.on('pageerror', e => problems.push(e.message));
    await reloaded.goto(origin);
    for (const [room,name,limit] of savedRooms) {
      await savedRoom(reloaded,room);
      assert.equal(await reloaded.textContent('#room-rename'),name);
      assert.equal(await reloaded.inputValue('#room-mode'),limit);
      assert.equal(await reloaded.locator('#conversation option[value="' + room + '"]').count(),1);
    }
    await savedRoom(reloaded,first);
    await reloaded.selectOption('#room-mode','none');
    await reloaded.waitForFunction(() => !document.getElementById('room-mode').disabled);
    await select.selectOption(first);
    await page.waitForFunction(() => document.getElementById('room-mode').value === 'none');
    assert.equal(await title.textContent(),'开发');
    assert.equal(posts.length,11);
    assert.deepEqual(problems,[]);
    await reloaded.close();
    console.log('PASS three persisted rooms, independent title and permission revisions, cross-window refresh');

    await start.click();
    await rename('回执核对');
    await draft.fill('仅投递一次');
    const receipt = () => page.waitForResponse(r => r.url() === origin + '/api/shared-receipt');
    const receiptRoom = await select.inputValue();
    loseRequest = true;
    const failed = receipt();
    await send.click();
    // A click may finish before the route records the attempted POST.
    const missing = await (await failed).json();
    assert.equal(posts.length,12);
    const attempt = posts.at(-1);
    assert.equal(attempt.conversation_id,receiptRoom);
    assert.equal(attempt.content,'仅投递一次');
    const identity = {receipt_version:1, channel:'desktop', conversation_id:receiptRoom,
      request_id:attempt.request_id};
    assert.deepEqual(missing,{...identity,accepted:false});
    await page.waitForFunction(() => !sendingHere());
    assert.ok(await draft.isEnabled());
    assert.equal(await draft.inputValue(),'仅投递一次');
    assert.equal(await title.textContent(),'回执核对');
    assert.equal(posts.length,12);
    const check = receipt();
    loseResponse = true;
    await send.click();
    const {receipt:confirmed, ...status} = await (await check).json();
    assert.deepEqual(status, {...identity,accepted:true});
    assert.equal(confirmed.request_id, identity.request_id);
    assert.match(confirmed.request_tag,/^[0-9a-f]{64}$/);
    assert.ok(!('content' in confirmed));
    await page.waitForFunction(() => document.getElementById('message-input').value === '');
    await page.locator('#messages').getByText('仅投递一次',{exact:true}).waitFor();
    assert.equal(posts.length,13);
    assert.deepEqual(posts.at(-1),posts.at(-2));
    assert.deepEqual(problems,[]);
    console.log('PASS first send failure keeps draft, lost response checks original receipt without resubmission');

    await select.selectOption(first);
    loseSetting = true;
    await mode.selectOption('read');
    await page.locator('#room-note').filter({hasText:'重新选择权限'}).waitFor();
    assert.equal(await mode.inputValue(),'');
    assert.ok(await send.isDisabled());
    assert.equal(posts.length,13);
    console.log('PASS unknown settings response blocks sending until an explicit choice');
    await mode.selectOption('read');
    await page.waitForFunction(() => !document.getElementById('room-mode').disabled);
    await draft.fill('历史待确认草稿');
    await send.click();
    await history.waitFor();
    const other = await context.newPage();
    await other.goto(origin);
    await savedRoom(other,first);
    assert.equal(await other.inputValue('#room-mode'),'read');
    await other.selectOption('#room-mode','none');
    await other.waitForFunction(() => !document.getElementById('room-mode').disabled);
    await choose('allow');
    await page.waitForFunction(() => document.getElementById('room-mode').value === 'none'
      && !document.getElementById('message-input').disabled);
    assert.equal(await draft.inputValue(),'历史待确认草稿');
    assert.equal(posts.length,14);
    assert.ok(await send.isDisabled());
    await page.getByRole('button',{name:'确认当前权限'}).click();
    await send.click();
    await history.waitFor();
    await choose('blank');
    await page.waitForFunction(id => document.querySelector('#conversation').value !== id, first);
    assert.equal(await draft.inputValue(),'历史待确认草稿');
    assert.equal(await mode.inputValue(),'none');
    assert.equal(posts.length,15);
    assert.deepEqual(problems,[]);
    await other.close();
    console.log('PASS tightening from another window invalidates pending confirmation and limits the copied draft');

    // Hold the actual 202 until the API text editor owns the shared textarea.
    await start.click();
    const shared = await select.inputValue();
    await draft.fill('跨入口回执');
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    await page.route('**/api/messages', async route => {
      posts.push(route.request().postDataJSON());
      const response = await route.fetch();
      assert.equal(response.status(),202);
      await gate;
      return route.fulfill({response});
    }, {times:1});
    await send.click();
    await page.waitForFunction(() => sendingHere());
    await select.selectOption(api);
    assert.equal(await draft.inputValue(),'API 原稿');
    await draft.fill('更新后的普通文本草稿');
    release();
    await page.waitForFunction(id => !submissions.has(id),shared);
    assert.equal(await select.inputValue(),api);
    assert.equal(await draft.inputValue(),'更新后的普通文本草稿');
    assert.ok(await page.locator('#send-queries').isHidden());
    await select.selectOption(shared);
    await page.waitForFunction(()=>sendReady());
    assert.equal(await draft.inputValue(),'');
    assert.match(await page.innerText('#messages'),/跨入口回执/);
    await select.selectOption(api);
    assert.equal(await draft.inputValue(),'更新后的普通文本草稿');
    assert.equal(posts.length,16);
    assert.deepEqual(problems,[]);
    console.log('PASS delayed shared acceptance while editing an API text draft');
  } catch (error) {
    if (page && !page.isClosed()) console.log('Diagnostics:', await page.innerText('#composer'),
      await page.innerText('#messages'), problems, posts.length);
    throw error;
  } finally {
    if (browser) await browser.close();
    fixture.stdin.end('\n');
    assert.equal((await ended)[0], 0);
  }
}
main().catch(e => {console.error(e);process.exitCode=1;});
