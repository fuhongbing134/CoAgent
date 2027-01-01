// Real Edge page, temporary SQLite and loopback only. No vendor process.
'use strict';
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {createInterface} = require('node:readline');
const assert = require('node:assert/strict');
const path = require('node:path');

const sizes = [[780,560],[800,600],[960,600],[1093,614],[1280,720],[1440,938]];
const team = ['codex','deepseek-harness','grok'];
const input = '#message-input', list = '#mention-suggestions', hint = '#compose-hint';
const picker = '#member-picker', send = '#send-button';
const evidence = process.env.REQ023_SCREENSHOTS;
async function shot(page, name) {
  if (evidence) await page.screenshot({path:path.join(evidence, name + '.png')});
}

async function exercise(browser, managed) {
  const mode = managed ? 'desktop' : 'web';
  const fixture = spawn(process.env.PYTHON || 'python', ['-I','-B','-u','-X','utf8',
    path.join(__dirname, 'req020_members_server.py'), '--no-api', managed ? '--all' : '--web'],
    {windowsHide:true, stdio:['pipe','pipe','inherit']});
  const ended = once(fixture, 'exit');
  const context = await browser.newContext({viewport:{width:1280, height:720}});
  const page = await context.newPage();
  const errors = [], posts = [], receipts = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(12000);
  try {
    const lines = createInterface({input:fixture.stdout})[Symbol.asyncIterator]();
    const origin = (await lines.next()).value;
    assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
    await context.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url());
      if (url.origin !== origin) {
        errors.push('unexpected external request');
        return route.abort();
      }
      return route.continue();
    });
    page.on('request', req => {
      if (req.method() !== 'POST') return;
      const {pathname} = new URL(req.url());
      if (pathname === '/api/shared-receipt') receipts.push(req.postDataJSON());
      if (pathname === '/api/messages') posts.push(req.postDataJSON());
    });
    await page.goto(origin);
    // Routing and messages can precede the room list. Start the matrix
    // only after its inputs arrive, without assuming a valid recipient.
    await page.waitForFunction(() => routingReady && initialized && sendReady());
    assert.equal(await page.isVisible(picker), managed);
    const counts = await page.evaluate(previewMatrix);
    assert.deepEqual(counts, managed ? [19,27,30] : [0,0,30]);
    console.log(mode, 'previews', counts);
    await layout(page, mode);
    await keyboard(page, mode);
    assert.equal(posts.length, 0);
    await changedWhilePressed(page, mode, posts);
    await submits(page, mode, posts);
    if (!managed) {
      await webDrafts(page, posts);
      assert.equal(receipts.length, 2);
      for (const receipt of receipts) {
        assert.equal(receipt.channel, 'web');
        assert.ok(!('content' in receipt));
        assert.ok(posts.some(post => post.request_id === receipt.request_id));
      }
    }
    assert.deepEqual(errors, []);
    console.log('PASS', mode, posts.length, 'requests,', receipts.length, 'receipt queries');
  } catch (error) {
    console.log(mode, (await page.innerText('#composer')).slice(0,400), errors, posts.length);
    await shot(page, mode + '-diagnostic');
    throw error;
  } finally {
    await context.close();
    fixture.stdin.end('\n');
    assert.equal((await ended)[0], 0);
  }
}

function previewMatrix() {
  // All actions finish in one browser task so a poll cannot substitute
  // another roster between painting a checkbox and reading its preview.
  const base = membership, names = sharedIDs, output = [];
  const original = memberDrafts.get(selectedConversation);
  function fill(text) {
    inputNode.value = text;
    inputNode.dispatchEvent(new Event('input'));
  }
  function check(expected, lead) {
    const {route} = currentPreview;
    const same = (a,b) => JSON.stringify(a) === JSON.stringify(b);
    if (sendButton.textContent !== '发送' || sendButton.disabled !== !expected.length ||
        (expected.length && !same(route.recipients,expected))) throw Error('assigned range');
    if (lead) {
      const shown = membership ? pickerNotes.get(lead).textContent : composeHint.textContent;
      if (!same(route.collaboration_scope,names) || !shown.includes('先接手'))
        throw Error('missing first member');
    } else if (expected.length) {
      const selected = Array.from(document.querySelectorAll('#member-picker input:checked'));
      if (!same(selected.map(n => n.nextElementSibling.textContent.trim()),expected.map(agentLabel)))
        throw Error('displayed range');
    }
    output.push(expected.length);
  }
  if (base) {
    for (let mask=0;mask<8;mask++) {
      const members = names.filter((_,i) => mask & (1<<i));
      membership = {...base,members,collaboration:members};
      memberDrafts.delete(selectedConversation);
      document.getElementById('member-picker').dataset.key = '';
      fill('请核对结果');
      const boxes = Array.from(document.querySelectorAll('#member-picker input'));
      for (let subset=0;subset<(1<<members.length);subset++) {
        boxes.forEach((box,i) => { if (box.checked !== !!(subset & (1<<i))) box.click(); });
        check(members.filter((_,i) => subset & (1<<i)));
      }
    }
    membership = base;
    if (original) memberDrafts.set(selectedConversation, original);
    else memberDrafts.delete(selectedConversation);
    document.getElementById('member-picker').dataset.key = '';
  }
  const counts = output.splice(0);
  function orders(chosen, rest) {
    if (chosen.length) {
      for (const sign of ['@','＠']) {
        fill([...chosen,chosen[0]].map(id => sign + agentLabel(id)).join(' ') + ' 请核对说明');
        check([chosen[0]], chosen[0]);
      }
    }
    for (const id of rest) orders([...chosen,id], rest.filter(other => other!==id));
  }
  orders([],names);
  fill('');
  return [counts.filter(Boolean).length,counts.reduce((a,b)=>a+b,0),output.length];
}

function geometry() {
  const node = id => document.getElementById(id);
  const box = n => n.getBoundingClientRect();
  const list = node('mention-suggestions'), active = list.querySelector('[aria-selected=true]');
  const rect = box(list), item = box(active);
  const check = (v, why) => { if (!v) throw new Error(why + ' ' + [innerWidth, innerHeight]); };
  const inside = r => r.left >= -1 && r.top >= -1 && r.right <= innerWidth+1 && r.bottom <= innerHeight+1;
  check(inside(rect) && rect.width && rect.height, 'clipped list');
  check(item.top >= rect.top-1 && item.bottom <= rect.bottom+1, 'clipped active');
  check(active.contains(document.elementFromPoint(item.x + item.width/2, item.y + item.height/2)), 'covered option');
  for (const id of ['message-input','member-picker','compose-hint','send-button','mention-decisions']) {
    const target = node(id);
    if (target.hidden) continue;
    const r = box(target);
    check(inside(r) && r.width && r.height, 'clipped ' + id);
    check(Math.min(r.right,rect.right) <= Math.max(r.left,rect.left) ||
      Math.min(r.bottom,rect.bottom) <= Math.max(r.top,rect.top), 'overlap ' + id);
  }
  const input = node('message-input');
  check(document.activeElement === input && input.selectionStart === input.selectionEnd, 'lost caret');
  check(input.getAttribute('aria-activedescendant') === active.id, 'lost active option');
  return [Math.round(rect.height), Math.round(box(input).height), Math.round(list.scrollTop)];
}

async function layout(page, mode) {
  const managed = mode === 'desktop';
  const client = await page.context().newCDPSession(page);
  const ax = async () => {
    const {nodes} = await client.send('Accessibility.getFullAXTree');
    const button = nodes.find(n => n.role.value === 'button' && n.name?.value === '发送');
    assert.ok(button);
    assert.match(button.description.value, /Codex/);
    assert.ok(!nodes.some(n => !n.ignored && n.name?.value === '＠Codex'));
  };
  for (const [width,height] of sizes) {
    await page.setViewportSize({width,height});
    await page.fill(input, '请核对说明');
    assert.equal(await page.textContent(send), '发送');
    assert.match(await page.innerText(managed ? picker : hint), /发给.*Codex.*DeepSeek Harness.*Grok/s);
    if (width === 1280) await shot(page, mode + '-ordinary');
    await page.fill(input, '＠Codex 请核对说明');
    assert.equal(await page.isEnabled(send), true);
    assert.match(await page.innerText(managed ? picker : hint), /可协作.*Codex.*DeepSeek Harness.*Grok/s);
    assert.equal(await page.isVisible('#mention-ink mark'), true);
    assert.equal(await page.textContent('#mention-ink mark'), '＠Codex');
    if (managed) assert.equal(await page.locator('#member-picker .first:visible').count(), 0);
    await ax();
    if (width === 1280) await shot(page, mode + '-mention');
    await page.fill(input, '@Grok @Codex 分工');
    if (managed) assert.match(await page.innerText('#member-picker label:has(.first:visible)'), /Grok\s*先接手/);
    else assert.match(await page.innerText(hint), /Grok（先接手）/);
    const measures = [];
    for (const [start, end] of [['',''], ['换行之前'.repeat(22)+' ', ' ，保留后文'],
      ['上面的内容\n'.repeat(17), '\n下面的内容'.repeat(17)], ['一行\n'.repeat(25), '']]) {
      await page.fill(input, start+'@'+end);
      await page.evaluate(caret => {
        inputNode.setSelectionRange(caret, caret);
        inputNode.scrollTop = Math.round((parseFloat(getComputedStyle(inputNode).lineHeight)) *
          (inputNode.value.slice(0,caret).split('\n').length-1));
        updateComposer();
      }, start.length+1);
      await page.locator(list).waitFor();
      assert.equal(await page.locator(list+' [role=option]').count(), 4);
      await page.evaluate(geometry);
      await page.press(input, 'ArrowUp');
      measures.push(await page.evaluate(geometry));
      if (!start && [780,1280].includes(width)) await shot(page, mode + '-choices-' + width);
      await page.locator(list+' [role=option]').last().click();
      assert.equal(await page.inputValue(input), start + '@all' + (end || ' '));
      assert.ok(await page.isHidden(list));
    }
    console.log(mode, width, height, 'list/input/scroll', JSON.stringify(measures));
  }
  await page.fill(input, '@');
  await page.press(input, 'ArrowUp');
  await page.setViewportSize({width:780,height:560});
  await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))));
  await page.evaluate(geometry);
  await page.press(input, 'Escape');
  await client.detach();
  await page.setViewportSize({width:1280,height:720});
}

async function keyboard(page, mode) {
  const managed = mode === 'desktop', box = page.locator(input);
  const press = key => box.press(key);
  const buttons = page.locator('#mention-decisions button');
  for (const text of ['@','＠','核对说明 @','@Co','@Codxe 请核对','@Codex 再问 @Xxx','@ Co',
    '只让 Codex@','给我 v2＠','id_@','name＠！','foo@Co','foo@Codxe',
    '@codex-cli 安装','@Codex/参考','＠all','@DeepSeek Har','@Grok @d']) {
    await box.fill(text);
    assert.ok(await page.isDisabled(send), text);
    await press('Escape');
    assert.ok(await page.isHidden(list));
    await press('Enter');
    await page.evaluate(() => composerNode.requestSubmit());
    assert.equal(await box.inputValue(), text);
    assert.equal(await page.textContent(send), '发送');
  }
  for (const literal of ['a@Codex','_@all','mail@codex.com','https://host/abc@']) {
    await box.fill(literal);
    assert.ok(await page.isEnabled(send),literal);
    assert.ok(await page.isHidden(list));
    assert.deepEqual(await page.evaluate(() => buildPreview().route.recipients),team);
  }
  for (const attached of ['text@Co','text＠']) {
    await box.fill(attached);
    await press('Enter');
    assert.equal(await box.inputValue(),'text @Codex ');
    assert.deepEqual(await page.evaluate(() => buildPreview().route.recipients),['codex']);
  }
  await box.fill('＠all');
  assert.match(await page.innerText(hint), /Codex、DeepSeek Harness、Grok/);
  for (const sep of ['\ufeff','\x1c','\x85']) {
    await box.fill('https://host/@Grok' + sep + '＠Codex');
    assert.equal(await page.textContent('#mention-ink mark'), '＠Codex');
    assert.ok(await page.isEnabled(send));
  }
  await box.fill('@Codxe 请核对');
  await shot(page, mode + '-unrecognized');
  const two = '🙂 @Codex 看 @小王 的 @property';
  await box.fill(two);
  for (let i=0; i<2; ++i) {
    assert.ok(await page.isDisabled(send));
    await buttons.nth(i).click();
    assert.equal(await box.inputValue(), two);
  }
  assert.ok(await page.isEnabled(send));
  await buttons.first().click();
  assert.ok(await page.isDisabled(send));
  await press('End');
  await page.keyboard.insertText('！');
  assert.deepEqual(await buttons.allTextContents(), ['按正文保留','按正文保留']);
  await box.fill('前言 @Codxe，保留\n下一行');
  await box.evaluate(el => { el.setSelectionRange(6,6); el.dispatchEvent(new Event('click')); });
  await press('Tab');
  assert.equal(await box.inputValue(), '前言 @Codex，保留\n下一行');
  for (const suffix of ['/参考','请核对','，原标点',' @Grok']) {
    await box.fill('@Co' + suffix);
    await box.evaluate(el => { el.setSelectionRange(3,3); el.dispatchEvent(new Event('click')); });
    await press('Tab');
    assert.equal(await box.inputValue(), '@Codex' + (/^[， ]/.test(suffix) ? '' : ' ') + suffix);
  }
  await box.fill('@DeepSeek Har');
  await press('Enter');
  assert.equal(await box.inputValue(), '@DeepSeek Harness ');
  await box.fill('@Co');
  await press('Shift+Tab');
  assert.equal(await box.inputValue(), '@Co');
  assert.ok(await page.isHidden(list));
  await box.fill('@G');
  await press('Shift+Enter');
  assert.equal(await box.inputValue(), '@G\n');
  await box.fill('@Co');
  await press('Shift+ArrowLeft');
  await page.waitForFunction(() => mentionSuggestionsNode.hidden);
  assert.equal(await box.evaluate(el => el.selectionEnd-el.selectionStart), 1);
  await box.fill('＠all');
  await press('Enter');
  assert.equal(await box.inputValue(), '@all ');
  await box.fill('@');
  await press('ArrowDown');
  await page.locator(list+' .active').click();
  assert.equal(await box.inputValue(), '@DeepSeek Harness ');
  await box.fill('@Co');
  await press('Enter');
  assert.equal(await box.inputValue(), '@Codex ');
  await box.evaluate(el => el.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter', repeat:true})));
  await box.fill('拼音');
  await box.evaluate(el => {
    const key = (type, opts) => el.dispatchEvent(new KeyboardEvent(type,{key:'Enter',...opts}));
    el.dispatchEvent(new CompositionEvent('compositionstart'));
    key('keydown',{isComposing:true});
    key('keydown',{keyCode:229});
    el.dispatchEvent(new CompositionEvent('compositionend'));
    key('keydown');
    key('keyup');
  });
  // Drive the engine's native composition path as well as the tail-event fixture.
  const client = await page.context().newCDPSession(page);
  await box.fill('');
  await client.send('Input.imeSetComposition',{text:'中文',selectionStart:2,selectionEnd:2});
  await page.waitForFunction(() => composing);
  await client.send('Input.insertText',{text:'中文'});
  await page.waitForFunction(() => !composing);
  assert.equal(await box.inputValue(), '中文');
  await client.detach();
  await box.fill('x'.repeat(20000)+' @Grok');
  assert.equal((await box.inputValue()).length, 20006);
  assert.ok(await page.isDisabled(send));
  assert.match(await page.innerText(hint), /20000/);
  await box.fill('🙂'.repeat(20000));
  assert.ok(await page.isEnabled(send));
  await box.fill('x'.repeat(19996)+' @C');
  await press('Enter');
  assert.equal((await box.inputValue()).slice(-3),' @C');
  await box.fill('@codex ' + '\n很长'.repeat(20));
  await box.evaluate(el => {el.scrollTop=el.scrollHeight;el.dispatchEvent(new Event('scroll'));});
  assert.ok(await page.isHidden('#mention-ink'));
  assert.match(await page.innerText(managed ? picker : hint), /先接手/);
  await box.fill('核对 @Grok @Codex');
  if (managed) {
    const checks = page.locator(picker+' input');
    await checks.first().uncheck();
    assert.ok(await page.isDisabled(send));
    assert.match(await page.innerText(hint), /Codex.*未勾选/);
    await checks.first().check();
    await box.fill('@all @Codex');
    assert.ok(await page.isDisabled(send));
    await box.fill('@all');
    await checks.last().uncheck();
    assert.ok(await page.isDisabled(send));
    await checks.last().check();
  } else {
    await box.fill('@all @Codex');
    assert.ok(await page.isEnabled(send));
    assert.match(await page.innerText(hint), /含全体标记.*Codex.*Grok/);
  }
  await box.fill('@Co');
  await page.evaluate(() => { availableAgents.codex = false; updateComposer(); });
  assert.ok(await page.isHidden(list));
  await press('Enter');
  assert.equal(await box.inputValue(), '@Co');
  await page.evaluate(() => refreshAll());
  await box.fill('');
  console.log('PASS',mode,'composition, caret, undo, constraints, zero sends');
}
async function changedWhilePressed(page, mode, posts) {
  const button = page.locator(send), box = page.locator(input);
  const start = posts.length;
  // Drive the real button and the same refresh handlers without a clock race.
  await page.evaluate(async () => {
    await refreshAll();
    window.regularRefresh = refreshAll;
    refreshAll = periodic => periodic ? Promise.resolve() : regularRefresh();
  });
  try {
    const variations = mode === 'web' ? ['room','more','fewer','edit'] : ['edit','selection'];
    for (const key of ['pointer','Space']) {
      for (const variant of variations) {
        await page.evaluate(async () => {
          await refreshAll();
          if (membership) memberDraft().ids = membership.members.slice();
        });
        await box.fill(variant === 'room' ? '@Codex 甲的未发草稿' : '只保留这份草稿');
        if (variant === 'room') {
          await page.selectOption('#conversation','Review-B');
          await page.waitForFunction(() => sendReady());
          await box.fill('@Grok 乙的消息');
        }
        if (variant === 'more') await page.evaluate(() => {
          availableAgents.grok = false;
          updateComposer();
        });
        const current = () => page.evaluate(() =>
          [selectedConversation, inputNode.value, buildPreview().route.recipients]);
        const original = await current();
        assert.ok(await button.isEnabled());
        if (key === 'Space') {
          await button.focus();
          await page.keyboard.down(key);
        } else {
          await button.hover();
          await page.mouse.down();
        }
        await page.evaluate(variant => {
          if (variant === 'room') renderConversations([{conversation_id:'default',message_count:0}]);
          if (variant === 'more' || variant === 'fewer') availableAgents.grok = variant === 'more';
          if (variant === 'selection') memberDraft().ids = ['codex','grok'];
          if (variant === 'edit') {
            const raw = inputNode.value;
            for (const t of ['',raw]) {
              inputNode.value = t;
              inputNode.dispatchEvent(new Event('input'));
            }
          }
          updateComposer();
        }, variant);
        if (variant === 'room') await page.waitForFunction(() => sendReady());
        const after = await current();
        if (variant === 'edit') assert.deepEqual(after, original);
        else assert.notDeepEqual(after, original);
        assert.ok(await button.isEnabled());
        if (key === 'Space') await page.keyboard.up(key);
        else await page.mouse.up();
        assert.match(await page.innerText(hint), /本次未发送/, mode+key+variant);
        assert.deepEqual(await current(), after);
        assert.equal(posts.length, start);
      }
    }
  } finally {
    await page.evaluate(async () => {
      refreshAll = window.regularRefresh;
      delete window.regularRefresh;
      if (membership) memberDraft().ids = membership.members.slice();
      await refreshAll();
    });
  }
  if (mode === 'web') {
    await page.selectOption('#conversation','Review-B');
    assert.equal(await box.inputValue(), '@Grok 乙的消息');
    await box.fill('');
    await page.selectOption('#conversation','default');
    await page.waitForFunction(() => selectedConversation === 'default' && initialized && sendReady());
  }
  await box.fill('');
  assert.equal(posts.length, start);
  console.log('PASS',mode,'no release of a stale pointer or Space activation');
}

async function submits(page, mode, posts) {
  const box = page.locator(input);
  const managed = mode === 'desktop';
  const messages = page.locator('#messages .shared-recipient');
  const submit = async (text, expected, action, label) => {
    const before = posts.length;
    const saved = page.waitForResponse(r => r.url().endsWith('/api/messages') && r.request().method() === 'POST');
    await action();
    const response = await saved;
    const ack = await response.json();
    assert.equal(response.status(), 202, ack.error);
    assert.equal(posts.length, before+1);
    assert.equal(posts.at(-1).content, text);
    assert.deepEqual(posts.at(-1).recipients, expected);
    assert.deepEqual(ack.recipients, expected);
    assert.deepEqual(Object.keys(ack.assistant_message_ids), expected);
    // The submission can now finish before the first poll containing the
    // accepted messages. Wait for these exact replies before pressing Space.
    await page.waitForFunction(ids => !sendingHere() && !pendingAgents.size && !inputNode.value &&
      ids.every(id => messageRows.get("workbench:" + id)?.message.status === "completed"),
      Object.values(ack.assistant_message_ids));
    await messages.filter({hasText:label}).last().waitFor();
    assert.equal(await page.textContent(send), '发送');
  };
  await box.fill('中文核对');
  await box.evaluate(el => {
    el.dispatchEvent(new CompositionEvent('compositionstart'));
    el.dispatchEvent(new CompositionEvent('compositionend'));
    el.dispatchEvent(new KeyboardEvent('keyup',{key:'Enter'}));
  });
  await submit('中文核对', team, () => box.press('Enter'), '发给 Codex、DeepSeek Harness、Grok');
  if (managed) {
    await page.locator(picker+' input').nth(1).uncheck();
    await box.fill('只给两人');
    await submit('只给两人', ['codex','grok'], () => page.press(send,'Space'), '发给 Codex、Grok');
  }
  const text = '＠Codex 核对 @property 的说明 @Grok';
  await box.fill(text);
  await page.getByRole('button',{name:/按正文保留/}).click();
  assert.ok(await page.isEnabled(send));
  await submit(text, ['codex'], () => page.click(send), '先交给 Codex');
  assert.deepEqual(posts.at(-1).literal_marks,[{ordinal:2,token:'@property'}]);
  assert.deepEqual(posts.at(-1).collaboration_scope, team);
  await page.reload();
  await page.waitForFunction(() => initialized && routingReady && sendReady());
  assert.deepEqual(await messages.allTextContents(), [
    '发给 Codex、DeepSeek Harness、Grok', ...(managed ? ['发给 Codex、Grok'] : []), '先交给 Codex']);
  await shot(page, mode + '-history');
  console.log('PASS',mode,'real POST and persisted labels');
}
async function webDrafts(page, posts) {
  const a='default', b='Review-B', aText='甲的草稿 @Co';
  const box=page.locator(input);
  const switchTo = async (id, expected) => {
    await page.selectOption('#conversation', id);
    await page.waitForFunction(id => selectedConversation === id && initialized && sendReady(), id);
    assert.equal(await box.inputValue(), expected);
  };
  await box.fill(aText);
  await switchTo(b,'');
  await box.fill('只属于乙 @property');
  await page.getByRole('button',{name:/按正文保留/}).click();
  await switchTo(a,aText);
  await switchTo(b,'只属于乙 @property');
  assert.ok(await page.isDisabled(send)); // confirmation never follows a switch
  await shot(page,'web-draft-b');
  const start = posts.length;
  for (const result of ['accepted','denied','lost','wrong-receipt','new-edit']) {
    const before = posts.length, text = '乙的草稿 ' + result;
    await box.fill(text);
    let release;
    const gate = new Promise(resolve => release=resolve);
    const target = '**/api/messages';
    await page.route(target, async route => {
      if (route.request().method() !== 'POST') return route.fallback();
      const saved = result === 'denied' ? null : await route.fetch();
      await gate;
      if (result === 'lost') return route.abort();
      if (!saved) return route.fulfill({status:409,json:{error:'受控拒绝'}});
      assert.equal(saved.status(), 202);
      if (result === 'wrong-receipt')
        return route.fulfill({status:202, json:{...await saved.json(), conversation_id:a}});
      return route.fulfill({response:saved});
    });
    try {
      const sent = page.waitForRequest(r => r.url().endsWith('/api/messages') && r.method()==='POST');
      await page.click(send);
      await sent;
      assert.equal(await page.textContent(send), '发送');
      assert.ok(await page.isDisabled(send));
      assert.match(await page.innerText(hint), /正在发送/);
      await page.evaluate(() => composerNode.requestSubmit());
      if (result === 'new-edit') {
        // A late host edit can replace a draft with identical text.
        await box.evaluate(el => {
          const original = el.value;
          for (const value of ['',original]) {
            el.value = value;
            el.dispatchEvent(new Event('input'));
          }
        });
      }
      await switchTo(a, aText);
      if (result === 'accepted') await shot(page,'web-waiting-a');
    } finally {
      release();
    }
    await page.waitForFunction(room => !submissions.has(room) && !pendingFor(room).length, b);
    await page.unroute(target);
    assert.equal(await box.inputValue(), aText);
    assert.doesNotMatch(await page.innerText(hint), /受控拒绝|结果待核/);
    await switchTo(b, ['new-edit','denied'].includes(result) ? text : '');
    assert.equal(posts.length, before+1);
    const sent = posts.at(-1);
    assert.deepEqual([sent.conversation_id,sent.content,sent.recipients],[b,text,team]);
    if (result === 'denied') assert.match(await page.innerText(hint), /受控拒绝/);
    if (result === 'lost' || result === 'wrong-receipt') {
      assert.match(await page.innerText(hint), /已核实.*已受理/);
      await shot(page,'web-'+result+'-b');
    }
    if (result !== 'denied') await page.getByText(text,{exact:true}).first().waitFor();
    await page.evaluate(() => refreshAll());
    await page.evaluate(() => refreshAll());
    assert.equal(posts.length, before+1);
    assert.equal(await page.locator('#messages').getByText(text,{exact:true}).count(),result==='denied'?0:1);
  }
  await box.fill('乙的未发草稿');
  await page.evaluate(() => renderConversations([{conversation_id:'default',message_count:0}]));
  assert.equal(await box.inputValue(), aText);
  await page.evaluate(() => refreshAll());
  await switchTo(b,'乙的未发草稿');
  await switchTo(a,aText);
  assert.equal(posts.length,start+5);
  assert.equal(new Set(posts.map(p=>p.request_id)).size,posts.length);
  console.log('PASS web drafts, delayed success, rejection, lost ACK, wrong receipt, same text re-entered, room removed');
}

async function main() {
  const browser = await chromium.launch({headless:true, executablePath:process.env.COAGENT_BROWSER_EXECUTABLE});
  try {
    console.log('browser',browser.version());
    await exercise(browser, true);
    await exercise(browser, false);
  } finally {
    await browser.close();
  }
}
main().catch(error => {console.error(error); process.exitCode=1;});
