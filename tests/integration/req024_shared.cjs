// REQ-024 A01–A04. Real local HTTP, temporary workbench and counted stub workers.
'use strict';
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const path = require('node:path');
const {createInterface} = require('node:readline');
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');

const team = ['codex','deepseek-harness','grok'];
async function exercise(browser, managed) {
  const mode = managed ? 'desktop' : 'web';
  const child = spawn(process.env.PYTHON || 'python', ['-I','-X','utf8','-B','-u',
    path.join(__dirname,'req020_members_server.py'), '--three','--no-api',managed ? '--all' : '--web'],
    {windowsHide:true, stdio:['pipe','pipe','inherit']});
  const ended = once(child,'exit');
  const lines = createInterface({input:child.stdout})[Symbol.asyncIterator]();
  const context = await browser.newContext({viewport:{width:1280,height:760},deviceScaleFactor:1.25});
  const page = await context.newPage();
  const box = page.locator('#message-input'), send = page.locator('#send-button');
  const hint = page.locator('#compose-hint'), actions = page.locator('#send-queries button');
  const errors = [], posts = [], checks = [], accepted = [], held = [];
  const shot = async name => {
    if (process.env.REQ024_SCREENSHOTS)
      await page.screenshot({path:path.join(process.env.REQ024_SCREENSHOTS,mode+'-'+name+'.png')});
  };
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(16000);
  let arrived, first, blockChecks = false, action, origin;
  const count = async () => {
    child.stdin.write('counts\n');
    return JSON.parse((await lines.next()).value);
  };
  const move = async id => {
    await page.selectOption('#conversation',id);
    await page.waitForFunction(id => selectedConversation === id && sendReady(), id);
  };
  const create = async (letter, index) => {
    if (!managed) {
      await move('Review-'+letter);
      return 'Review-'+letter;
    }
    await page.click('#shared-new');
    await page.waitForFunction(() => sendReady() && !messageRows.size);
    await page.click('#room-rename');
    await page.fill('#room-title', '同名');
    await page.click('#room-name-save');
    const choices = page.locator('#member-picker input');
    for (let i=0; i<3; i++) if (i !== index) await choices.nth(i).uncheck();
    return page.evaluate(() => selectedConversation);
  };
  async function submit(text, operation) {
    const n = posts.length;
    if (text) await box.fill(text);
    action = operation;
    const sent = new Promise(resolve=>{ arrived = resolve; });
    await send.click();
    let timer;
    try {
      await Promise.race([sent, new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('No matching POST for ' + operation)),5000);
      })]);
    } finally { clearTimeout(timer); }
    assert.equal(posts.length,n+1);
    if (operation !== 'hold') await settle();
  }
  async function settle() {
    await page.waitForFunction(() => !sendingHere() && sendReady() &&
      !pendingFor(selectedConversation).some(item => item.state === 'checking'));
  }
  async function finishHeld(index) {
    held[index]();
    await page.waitForFunction(id => !submissions.has(id), posts[index].conversation_id);
  }
  async function audit() {
    const {rows, starts} = await count();
    const expected = accepted.flatMap(a => a.recipients.map(who =>
      [a.conversation_id,a.user_message_id,a.assistant_message_ids[who],who]));
    assert.deepEqual(starts.sort(), expected.sort());
    const messages = accepted.flatMap(a => [[a.conversation_id,a.user_message_id,'user','completed'],
      ...a.recipients.map(who => [a.conversation_id,a.assistant_message_ids[who],who,'completed'])]);
    assert.deepEqual(rows, messages.sort((a,b)=>a[1]-b[1]));
    return [rows.length, starts.length];
  }

  try {
    origin = (await lines.next()).value;
    assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
    await context.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url());
      if (url.origin !== origin) {
        errors.push('external');
        return route.abort();
      }
      if (req.method() !== 'POST') return route.continue();
      const body = req.postDataJSON();
      if (url.pathname === '/api/shared-receipt') {
        checks.push(body);
        if (blockChecks) return route.fulfill({status:503,json:{error:'unavailable'}});
        return route.continue();
      }
      if (url.pathname !== '/api/messages') {
        errors.push(url.pathname);
        return route.abort();
      }
      posts.push(body);
      const operation = action;
      action = null;
      if (operation !== 'hold') arrived();
      if (operation === 'reject') return route.fulfill({status:409,json:{error:'测试拒绝，保留本次原稿。'}});
      if (operation === 'old') return route.fulfill({status:202,json:first});
      if (operation === 'drop') return route.abort();
      const response = await route.fetch();
      assert.equal(response.status(),202);
      const receipt = await response.json();
      assert.equal(receipt.request_id,body.request_id);
      if (!first) first = receipt;
      if (operation !== 'replay') accepted.push(receipt);
      if (operation === 'hold') await new Promise(resolve=>{held.push(resolve); arrived();});
      if (operation === 'lost') return route.abort();
      return route.fulfill({response});
    });
    await page.goto(origin);
    await page.waitForFunction(() => sendReady() && routingReady && initialized);

    // C is new on desktop. The two desktop titles are identical by design.
    await submit('甲室等待回执','hold');
    assert.equal(held.length,1);
    await page.evaluate(()=>composerNode.requestSubmit());
    assert.ok(await box.isDisabled());
    const b = await create('B',1);
    await submit('乙室等待回执','hold');
    assert.equal(held.length,2);
    const c = await create('C',2);
    assert.notEqual(b,c);
    await box.fill('丙室先发先看结果');
    assert.ok(await send.isEnabled());
    await shot('A01-before-C');
    await submit(null,'accept');
    await page.waitForFunction(()=>!inputNode.value && submissions.size === 2);
    assert.equal(posts.length,3);
    assert.deepEqual(posts.map(p=>p.conversation_id),['default',b,c]);
    assert.deepEqual(posts.map(p=>p.recipients), managed ? [team,[team[1]],[team[2]]] : [team,team,team]);
    assert.equal(new Set(posts.map(p=>p.request_id)).size,3);
    await box.fill('丙室未发送');
    await finishHeld(1);
    await move('default');
    assert.ok(await box.isDisabled());
    assert.equal(await box.inputValue(),'甲室等待回执');
    await move(c);
    if (managed) await page.locator('#member-picker input').first().uncheck();
    await finishHeld(0);
    assert.equal(await box.inputValue(),'丙室未发送');
    if (managed) assert.ok(!await page.locator('#member-picker input').first().isChecked());
    await move(b);
    assert.equal(await box.inputValue(),'');
    await move('default');
    assert.equal(await box.inputValue(),'');
    assert.equal(checks.length,0);
    console.log('PASS',mode,'A01 C/B/A rows and starts',await audit());

    // Deliver the first room's real, valid but obsolete 202 to the next send.
    await submit('旧回执不能清掉这条草稿','old');
    assert.equal(await box.inputValue(),'旧回执不能清掉这条草稿');
    assert.equal(await actions.count(),1);
    assert.equal(checks.length,1);
    assert.match(await page.innerText('#send-queries'), /暂未查到/);
    const original = posts.at(-1);
    await shot('A03-old-receipt');
    if (managed) {
      const firstMember = page.locator('#member-picker input').first();
      await firstMember.uncheck();
      assert.ok(await send.isDisabled());
      await page.evaluate(()=>composerNode.requestSubmit());
      assert.equal(posts.length,4);
      await firstMember.check();
    }
    // Retyping that draft cannot mint a second id. A direct 409 cannot
    // disprove acceptance of an earlier copy of the same submission.
    await box.fill('暂时换稿');
    await submit(original.content,'reject');
    assert.deepEqual(posts.at(-1), original);
    await page.evaluate(()=>refreshAll());
    assert.match(await hint.innerText(),/测试拒绝/);
    assert.ok(await send.isDisabled());
    assert.equal(await actions.count(),1);
    await shot('A04-still-unknown');
    blockChecks = true;
    const candidate = '另一笔待核 · 😃\n请\x85核对';
    await submit('\x1c\x1d\x1e\x1f ' + candidate + ' \x85','lost');
    assert.equal(posts.at(-1).content,candidate);
    assert.equal(await box.inputValue(),'\x1c\x1d\x1e\x1f ' + candidate + ' \x85');
    assert.equal(await actions.count(),2);
    await page.waitForFunction(()=>messageRows.size >= 8 && !pendingAgents.size);
    await box.fill('保留的新版本');
    blockChecks = false;
    await actions.last().click();
    await settle();
    assert.equal(await actions.count(),1);
    assert.equal(await box.inputValue(),'保留的新版本');
    await submit('第三题已受理','accept');
    await page.waitForFunction(()=>messageRows.size >= 12 && !pendingAgents.size);
    assert.equal(await actions.count(),1);
    await box.fill(original.content);
    assert.ok(await send.isDisabled());

    // Simulate delayed delivery of the held original AFTER rejection of a
    // second attempt. Use this loopback context only. No new page submission.
    const forward = async request => {
      const result = await context.request.post(origin+'/api/messages',{headers:{
        Origin:origin,'X-Capability-Token':await page.evaluate(()=>capabilityToken)}, data:request});
      assert.equal(result.status(),202);
      const receipt = await result.json();
      assert.equal(receipt.request_id,request.request_id);
      accepted.push(receipt);
    };
    await forward(original);
    await actions.click();
    await settle();
    assert.equal(await actions.count(),0);
    assert.equal(await box.inputValue(),original.content,'old acceptance must preserve retyped text');
    await page.evaluate(()=>refreshAll());
    await page.waitForFunction(()=>messageRows.size >= 16 && !pendingAgents.size);
    await submit('同号重试与迟到受理','drop');
    const retry = posts.at(-1);
    await forward(retry);
    await submit(null,'replay');
    assert.deepEqual(posts.at(-1),retry);
    assert.equal(await box.inputValue(),'');
    assert.equal(await actions.count(),0);
    assert.equal(posts.length,9);
    assert.equal(checks.length,5);
    for (const check of checks) {
      assert.equal(check.channel,mode);
      assert.equal(check.receipt_version,1);
      assert.ok(!('content' in check || 'history_confirmation' in check));
      assert.ok(posts.some(p=>p.request_id===check.request_id));
    }
    await page.evaluate(()=>refreshAll());
    await page.waitForFunction(()=>messageRows.size >= 20 && !pendingAgents.size);
    console.log('PASS',mode,'A02–A04 page posts/checks, rows and starts',posts.length,checks.length,await audit());
    if (managed) await defaultRoomGap(page, box, send, shot);
    await partial(page,managed,shot);

    // Until the very first roster reply even a managed view may have no team.
    const offline = route => route.fulfill({status:503,json:{error:'temporarily offline'}});
    await page.route('**/api/agents',offline);
    await page.reload();
    await page.waitForFunction(b => initialized && ready('rooms') && !ready('agents') &&
      [...conversationNode.options].some(item=>item.value===b), b);
    await box.fill('先写甲室草稿');
    assert.ok(await send.isDisabled());
    await page.selectOption('#conversation',b);
    await page.waitForFunction(b => selectedConversation === b && ready('rooms') && !ready('agents'), b);
    await box.fill('再写乙室草稿');
    assert.ok(await send.isDisabled());
    if (managed) {
      // Return the malformed room *before* the first successful roster.
      await page.evaluate(() => {
        const original = getJson;
        let release;
        const gate = new Promise(resolve=>{release = resolve;});
        getJson = async (...args) => {
          const data = await original(...args);
          if (args[0] === '/api/agents') await gate;
          if (args[0] === '/api/conversations')
            delete data.conversations.find(x=>x.conversation_id === selectedConversation).room_revision;
          return data;
        };
        window.firstRoster = () => release();
        window.normalReads = () => {getJson = original;};
      });
    }
    await page.unroute('**/api/agents',offline);
    if (managed) {
      await page.evaluate(()=>{window.firstBatch = refreshAll();});
      await page.waitForFunction(()=>!membership && ready('rooms') &&
        snapshots.get('rooms').data.conversations.some(r=>r.conversation_id===selectedConversation &&
          r.room_mode && !('room_revision' in r)));
      await page.evaluate(async ()=>{firstRoster(); await firstBatch;});
      assert.ok(await page.evaluate(()=>ready('agents') && !ready('rooms') && !sendReady()));
      assert.ok(await send.isDisabled() && await page.isDisabled('#room-mode'));
      assert.match(await page.evaluate(()=>errorNode.textContent), /尚未成功更新/);
      await page.evaluate(()=>{composerNode.requestSubmit(); normalReads();});
    }
    await page.evaluate(()=>refreshAll());
    assert.ok(await page.evaluate(()=>sendReady()));
    assert.equal(await box.inputValue(),'再写乙室草稿');
    await move('default');
    assert.equal(await box.inputValue(),'先写甲室草稿');
    await shot('A08-first-roster');
    await move(b);
    assert.equal(await box.inputValue(),'再写乙室草稿');
    console.log('PASS',mode,'A08 drafts entered before initial roster');
    assert.equal(posts.length,9);
    assert.equal(checks.length,5);
    assert.deepEqual(errors,[]);
  } catch (error) {
    console.error(mode, posts.length, checks.length, errors, await hint.innerText());
    await shot('diagnostic');
    throw error;
  } finally {
    for (const release of held) release();
    await context.close();
    child.stdin.end('\n');
    assert.equal((await ended)[0],0);
  }
}
// The server already knows this room. Omit only its row, first on startup
// and then after a verified permission. All other data is the actual reply.
async function defaultRoomGap(page, box, send, shot) {
  let omit = true;
  const path = '**/api/conversations';
  const filter = async route => {
    const response = await route.fetch();
    const data = await response.json();
    if (omit) data.conversations = data.conversations.filter(c=>c.conversation_id !== 'default');
    return route.fulfill({response,json:data});
  };
  await page.route(path,filter);
  await page.reload();
  await page.waitForFunction(()=>ready('agents') && snapshots.get('rooms')?.ok &&
    ready('messages') && messageRows.size >= 20);
  const mode = page.locator('#room-mode');
  assert.equal(await page.evaluate(()=>selectedConversation),'default');
  assert.ok(await mode.isDisabled() && await send.isDisabled());
  assert.match(await page.innerText('#error'),/对话和权限未更新.*尚未成功更新/);
  omit = false;
  await page.evaluate(()=>refreshAll());
  await box.fill('恢复后暂存');
  assert.ok(await send.isEnabled());
  const value = await mode.inputValue();
  omit = true;
  await page.evaluate(()=>refreshAll());
  assert.ok(await mode.isDisabled() && await send.isDisabled());
  assert.equal(await mode.inputValue(),value);
  assert.ok(await page.evaluate(()=>!pendingRooms.has('default')));
  await page.evaluate(()=>composerNode.requestSubmit());
  await shot('A07-default-gap');
  await page.unroute(path,filter);
  await page.evaluate(()=>refreshAll());
  assert.equal(await box.inputValue(),'恢复后暂存');
  assert.ok(await send.isEnabled() && await mode.isEnabled());
  assert.ok(await page.evaluate(()=>!roomReviews.has('default')));
  await box.fill('');
}

// A held action must not pin an old version of the card or disable a different job.
async function whileTaskActionPending(page, managed, shot) {
  // Hold before network I/O. The context also rejects any real task change.
  await page.evaluate(async () => {
    await cycle(41,[]);
    const original = window.fetch;
    const hold = new Promise(resolve=>{window.releaseLimit = resolve;});
    window.taskActions = [];
    window.fetch = async (url, init) => {
      if (url !== '/api/collaboration/action') return original(url,init);
      taskActions.push(JSON.parse(init.body));
      if (taskActions.length === 1) await hold;
      return Response.json({ok:true});
    };
    window.restoreActions = ()=>{window.fetch = original;};
  });
  const cards = page.locator('#collaboration-tasks article');
  const first = cards.first();
  const click = async (card,label) => card.getByText(label,{exact:true}).evaluate(b=>b.onclick());
  try {
    const old = await first.getByText('提交回答并继续',{exact:true}).elementHandle();
    await first.locator('input').fill('47');
    await first.getByText('调整上限',{exact:true}).evaluate(b=>{window.limitCall = b.onclick();});
    await page.waitForFunction(()=>taskActions.length === 1);
    await page.evaluate(()=>cycle(42,['tasks']));
    assert.ok(await first.getByText('提交回答并继续',{exact:true}).isDisabled());
    await page.evaluate(()=>cycle(43,[]));
    await old.evaluate(b=>b.onclick());
    assert.match(await first.innerText(), /已交付/);
    assert.equal(await first.locator('button:not(.job-stop)').count(),0);
    await shot('A07-late-action');
    assert.ok(await cards.last().getByText('提交回答并继续',{exact:true}).isEnabled());
    await cards.last().locator('textarea').fill('独立任务');
    await click(cards.last(),'提交回答并继续');
    assert.deepEqual(await page.evaluate(()=>taskActions.map(x=>[x.job_id,x.action])),
        [['sample','set_limit'],['other','answer']]);
    await page.evaluate(async ()=>{releaseLimit(); await limitCall;});
    assert.match(await first.innerText(), /已交付/);
    assert.equal(await page.evaluate(()=>taskActions.length),2);
  } finally {
    await page.evaluate(async ()=>{releaseLimit(); await limitCall; restoreActions();});
  }
}
// Both timed and untimed decisions share a job with the limit control.
async function checkChoices(page, read, shot) {
  const {proposal} = require('../unit/test_c02_ui.cjs');
  const card = page.locator('#collaboration-tasks article').first();
  const choose = card.getByText('确认这份分工',{exact:true});
  const reject = card.getByText('不执行，按已有成果结束',{exact:true});
  const save = card.getByText('调整上限',{exact:true});
  for (const timed of [false,true]) {
    const task = proposal();
    task.correction.timed = timed;
    if (!timed) delete task.deadline;
    await page.evaluate(task=>{window.proposed = task;}, task);
    await read(55);
    assert.ok(await choose.isEnabled() && await reject.isEnabled());
    await read(55,'tasks');
    assert.ok(await choose.isDisabled() && await reject.isDisabled() && await save.isDisabled());
    await read(55);
    await page.evaluate(()=>{
      const original = window.fetch;
      const hold = new Promise(resolve=>{window.releaseChoice = resolve;});
      window.choiceActions = [];
      window.fetch = async (url, init)=>{
        if (url !== '/api/collaboration/action') return original(url,init);
        choiceActions.push(JSON.parse(init.body).action);
        if (choiceActions.length === 1) await hold;
        return Response.json({ok:true});
      };
      window.restoreChoice = ()=>{window.fetch = original;};
    });
    try {
      await save.click();
      await page.waitForFunction(()=>choiceActions.length === 1);
      await page.evaluate(()=>{proposed.state.used++;});
      await read(55);
      assert.ok(await choose.isDisabled() && await reject.isDisabled() && await save.isDisabled());
      await choose.evaluate(b=>b.onclick());
      await reject.evaluate(b=>b.onclick());
      assert.deepEqual(await page.evaluate(()=>choiceActions),['set_limit']);
      if (!timed) await shot('A07-untimed');
      await page.evaluate(()=>releaseChoice());
      await choose.click();
      await page.waitForFunction(()=>choiceActions.length === 2 && actionsInFlight.size === 0);
      assert.deepEqual(await page.evaluate(()=>choiceActions),['set_limit','confirm_correction']);
      assert.ok(await reject.isDisabled());
    } finally {
      await page.evaluate(()=>{releaseChoice(); restoreChoice();});
    }
  }
}

async function partial(page, managed, shot) {
  // Project the next complete read of each area independently. Keep real DOM,
  // scheduling and submission handlers. No synthetic rows go to the server.
  await page.evaluate(async () => {
    await refreshAll();
    const original = refreshAll;
    refreshAll = periodic => periodic ? Promise.resolve() : original();
    const baseline = Object.fromEntries([...snapshots].map(([key,item])=>[key,item.data]));
    let seq = 0, broken = [];
    getJson = async path => {
      const key = path.startsWith('/api/messages') ? 'messages' : path.startsWith('/api/collaboration/')
        ? 'tasks' : path === '/api/agents' ? 'agents' : 'rooms';
      if (broken.includes(key)) throw new Error('private-storage-detail');
      const data = structuredClone(baseline[key]);
      if (key === 'messages') data.conversation_id = selectedConversation;
      if (key === 'agents') data.grok_cli_available = seq > 8 || seq % 2 === 0;
      if (key === 'rooms') data.conversations.find(c=>c.conversation_id===selectedConversation).message_count = seq;
      if (key === 'tasks') data.tasks = [{state:{job_id:'sample',phase:'waiting_user',used:seq,
        round_limit:30,questions:'["确认样本"]',reason:''},request:'合成任务',
        plan:{owner_id:'codex',final_responder_id:'codex',tasks:[]}}];
      if (key === 'messages') data.messages = [{conversation_id:selectedConversation,source:'workbench',
        id:501,sender_id:'codex',recipient_id:'user',content:'合成回答 '+seq,status:'completed'}];
      if (key === 'tasks' && seq >= 41 && seq <= 43) {
        data.tasks[0].state.used = 2;
        const second = structuredClone(data.tasks[0]);
        second.state.job_id = 'other';
        data.tasks.push(second);
        if (seq === 43) data.tasks[0].state.phase = 'completed';
      }
      if (key === 'tasks' && seq === 55) {
        data.tasks = [structuredClone(proposed)];
        data.server_now_ms = 100000;
      }
      if (key === 'rooms' && seq === 56)
        data.conversations = data.conversations.filter(c=>c.conversation_id !== selectedConversation);
      if (key === 'rooms' && seq >= 44 && seq <= 54) {
        const row = data.conversations.find(c=>c.conversation_id===selectedConversation);
        if (seq === 44) delete row.room_revision;
        if (seq === 45) row.room_revision = '1';
        if (seq === 46) row.room_mode = 'unexpected';
        if (seq === 47) row.room_revision = 0;
        if (seq === 48) delete row.title_revision;
        if (seq === 49) row.room_unconfirmed = 'false';
        if (seq === 50) delete data.conversations.find(c=>c!==row).room_revision;
        if (seq === 51) Object.assign(row,{room_invalid:true,room_mode:'none'});
        if (seq === 52) Object.assign(row,{room_unconfirmed:true,room_mode:'none'});
        if (seq >= 53) {
          for (const name of ['room_revision','title_revision','room_mode','room_title']) delete row[name];
          if (seq === 54) Object.assign(row,{room_mode:'none',room_unconfirmed:true});
        }
      }
      if (seq === 18) {
        if (key === 'messages') data.messages[0].conversation_id = 'wrong-room';
        if (key === 'tasks') data.tasks[0].plan = null;
        if (key === 'agents') data.grok_cli_available = 'false';
      }
      if (key === 'messages' && seq >= 32 && seq <= 38) {
        const m = data.messages[0];
        m.status = 'pending';
        if (seq === 33) delete m.status;
        if (seq === 34) m.recovery_available = 'false';
        if (seq === 35) delete m.sender_id;
        if (seq === 36) m.status = 'unknown';
        if (seq === 37) m.recovery_available = true;
        if (seq === 38) Object.assign(m,{source:'bridge',status:'completed'});
      }
      if (key === 'agents' && data.membership) {
        const team = data.membership;
        if (seq === 25) delete team.files;
        if (seq === 26) delete team.files[team.members[0]];
        if (seq === 27) team.files[team.members[0]] = 'enabled';
        if (seq === 28) team.project_files = false;
        if (seq === 29) team.files = [];
        if (seq === 31) delete data.membership;
        if (seq === 39 || seq === 40) {
          team.files = Object.fromEntries(team.members.map(id=>[id,seq===39?'read':'none']));
        }
        if (seq === 30) delete team.project_files; // Pre-project-policy fixture.
      }
      // Fail midway through redrawing an already displayed card, not just at preflight.
      if (key === 'tasks' && seq === 23) data.tasks[0].deadline = {receipts:[null]};
      if (key === 'tasks' && seq === 24) {
        data.tasks[0].state.phase = 'completed';
        data.tasks.unshift({state:{job_id:'bad',phase:'working'},plan:{tasks:[null]}});
      }
      if (seq === 20 && key === 'messages') data.conversation_id = 'wrong-room';
      return data;
    };
    window.cycle = async (n, failures) => {
      broken = failures;
      seq = n;
      await refreshAll();
      return {
        messages:messagesNode.innerText, tasks:collaborationRoot.innerText,
        rooms:conversationNode.selectedOptions[0].text, agents:agentsNode.textContent,
        send:!sendButton.disabled, settings:membership && !roomNode("mode").disabled,
        task:collaborationRoot.querySelector(".task-controls button")?.disabled === false,
        status:statusNode.textContent, error:errorNode.textContent
      };
    };
  });
  const read = (index,...keys) => page.evaluate(([n,keys])=>cycle(n,keys),[index,keys]);
  const box = page.locator('#message-input');
  const names = {agents:'成员和发送规则',rooms:'对话和权限',tasks:'任务',messages:'消息和运行状态'};
  await box.fill('核对期间保留的草稿');
  let seq = 0;
  for (const [area,label] of Object.entries(names)) {
    const before = await read(++seq);
    const result = await read(++seq,area);
    assert.equal(result.status,'部分未更新');
    assert.ok(result.error.includes(label+'未更新（上次成功'),result.error);
    assert.doesNotMatch(result.error,/数据库|private/);
    for (const key of Object.keys(names)) {
      if (key === area) assert.equal(result[key],before[key],area);
      else assert.notEqual(result[key],before[key],area+' blocked '+key);
    }
    assert.equal(result.send,area==='tasks');
    assert.equal(result.task,area!=='tasks');
    if (managed) assert.equal(result.settings,!['agents','rooms'].includes(area));
    if (!result.send) {
      await box.press('Enter');
      await page.evaluate(()=>composerNode.requestSubmit());
    } else {
      await page.evaluate(()=>{
        updateCountdowns();
        for (const button of collaborationRoot.querySelectorAll('.task-controls button')) button.onclick();
      });
      await shot('A05-task');
    }
    assert.equal(await box.inputValue(),'核对期间保留的草稿');
    const recovered = await read(seq);
    assert.equal(recovered.error,'');
    assert.equal(recovered.status,'本机已连接');
    assert.ok(recovered.send && recovered.task);
  }
  const simultaneous = await read(10,'agents','tasks');
  assert.match(simultaneous.error,/成员和发送规则.*任务/);
  const single = await read(12,'agents');
  assert.doesNotMatch(single.error,/任务/);
  assert.ok(!single.send && single.task);
  await read(14,'tasks','messages');
  await page.selectOption('#conversation',managed ? {label:await page.evaluate(()=>
    [...conversationNode.options].find(o=>o.value!=='default').text)} : 'Review-B');
  await page.evaluate(()=>refreshPromise);
  assert.match(await page.innerText('#error'),/消息和运行状态未更新（尚未成功更新）/);
  assert.equal(await page.innerText('#messages'),'');
  assert.match(await page.innerText('#task-count'),/待核对/);
  await box.fill('新视图');
  assert.ok(await page.isDisabled('#send-button'));
  await box.press('Enter');
  await shot('A06-first');
  const recovered = await read(16);
  assert.equal(recovered.error,'');
  assert.match(recovered.messages,/合成回答 16/);
  const invalid = await read(18);
  assert.equal(invalid.messages,recovered.messages);
  assert.equal(invalid.tasks,recovered.tasks);
  for (const bad of ['agents','tasks','messages']) assert.ok(invalid.error.includes(names[bad]));
  assert.ok(!invalid.send && !invalid.task);
  const wrong = await read(20);
  assert.equal(wrong.messages, recovered.messages);
  assert.ok(!wrong.send && wrong.task);
  const good = await read(22);
  assert.equal(good.error,'');
  const old = await page.locator('.task-controls button').first().elementHandle();
  for (let i = 0; i < 2; i++) {
    const again = await read(24);
    assert.match(again.error,/任务未更新/);
    assert.ok(!again.task && again.send);
    await old.evaluate(button=>button.onclick());
  }
  for (let i = 0; i < 2; i++) {
    const interrupted = await read(23);
    assert.match(interrupted.error,/任务未更新/);
    assert.ok(!interrupted.task && interrupted.send);
    await old.evaluate(button=>button.onclick());
  }
  const restored = await read(22);
  assert.equal(restored.tasks,good.tasks);
  assert.ok(restored.task && !restored.error);
  if (managed) {
    for (const n of [25,26,27,28,29,31]) {
      const invalid = await read(n);
      assert.match(invalid.error,/成员和发送规则未更新/);
      assert.ok(!invalid.send && !invalid.settings);
      await page.evaluate(()=>composerNode.requestSubmit());
      if (n === 25) await shot('A07-missing-files');
    }
    for (const n of [39,40]) {
      const valid = await read(n);
      assert.ok(valid.send && valid.settings && !valid.error);
      assert.match(await page.innerText('#compose-hint'), n===39 ? /只读/ : /无文件工具/);
    }
    const legacy = await read(30);
    assert.ok(legacy.send && legacy.settings && !legacy.error);
    const codex = page.locator('#member-picker input').first();
    await codex.uncheck();
    const other = await read(32);
    assert.ok(other.send && !other.error);
    await read(30);
    await codex.check();
  }
  const pending = await read(32);
  assert.equal(pending.error,'');
  assert.ok(!pending.send);
  for (let n = 33; n <= 36; n++) {
    const invalid = await read(n);
    assert.match(invalid.error,/消息和运行状态未更新/);
    assert.equal(invalid.messages,pending.messages);
    assert.ok(!invalid.send);
    await page.evaluate(()=>composerNode.requestSubmit());
  }
  for (const n of [37,38]) {
    const valid = await read(n);
    assert.ok(valid.send && !valid.error);
  }
  if (managed) {
    const title = page.locator('#room-rename');
    const retained = await title.textContent();
    const stamp = () => page.evaluate(()=>snapshots.get('rooms').at);
    const mode = await page.inputValue('#room-mode');
    for (const n of [56,44,45,46,47,48,49]) {
      const validAt = await stamp();
      const invalid = await read(n);
      assert.ok(!invalid.settings && !invalid.send && invalid.task,'bad room '+n);
      assert.match(invalid.error,/对话和权限未更新/);
      assert.equal(await title.textContent(),retained);
      await page.evaluate(async ()=>{
        composerNode.requestSubmit();
        await roomNode('mode').onchange({target:{value:'none'}});
      });
      assert.equal(await box.inputValue(),'新视图');
      assert.equal(await page.inputValue('#room-mode'),mode);
      assert.equal(await stamp(),validAt);
      if (n === 45) await shot('A07-revision');
      if (n === 56) {
        assert.ok(await page.evaluate(()=>!pendingRooms.has(selectedConversation)));
        await shot('A07-room-missing');
        const after = await read(22,'rooms');
        assert.match(after.error,/上次成功/);
        assert.equal(await stamp(),validAt);
      }
      const good = await read(22);
      assert.ok(good.send && good.settings && !good.error);
    }
    const adjacent = await read(50);
    assert.ok(adjacent.settings && adjacent.send && !adjacent.error);
    await box.fill('');
    for (const n of [51,52,54,53]) {
      const result = await read(n);
      assert.equal(result.error,'');
      assert.equal(result.settings,n!==51);
      await box.fill('检查旧室');
      assert.equal(await page.isEnabled('#send-button'),n===53);
      await box.fill('');
    }
    assert.equal(await page.inputValue('#room-mode'),'none');
  }
  await whileTaskActionPending(page, managed, shot);
  await checkChoices(page, read, shot);
  console.log('PASS',managed?'desktop':'web','A05–A08 four individual failures, combined failure, fresh view, recovery');
}

async function main() {
  const browser = await chromium.launch({headless:true,executablePath:process.env.COAGENT_BROWSER_EXECUTABLE});
  try {
    console.log('browser',browser.version());
    for (const managed of [true,false]) await exercise(browser,managed);
  } finally { await browser.close(); }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
