// Run the shipped notification script against isolated in-memory pages. No WebView or network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const read = file => fs.readFileSync(path.resolve(__dirname, '../../workbench', file), 'utf8');
const reveal = read('desktop/focus.py').split('_REVEAL = r"""')[1].split('"""')[0];
const docs = read('web/docs_page.py');
const [html, script] = read('web/page.py').split('<script>');
const flush = () => new Promise(resolve => setImmediate(resolve));
const origin = 'http://127.0.0.1:8000';
const notice = {area:'docs', conversation:'target', target:'reply'};
const shared = {...notice, area:'chat'};

function delayedRead() {
  const response = {};
  response.promise = new Promise((resolve, reject) => Object.assign(response,{resolve,reject}));
  return response;
}

class Element {
  constructor(text = '', value = '') {
    Object.assign(this, {textContent:text, value, dataset:{}, style:{}, children:[], firstChild:{}, isConnected:true,
      classList:{add() {}}, scrollTop:0, scrollHeight:0, clientHeight:0, inert:false});
  }
  get options() { return this.children; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(key, value) { this[key] = value; }
  addEventListener(name, fn) { this['on' + name] = fn; }
  scrollIntoView() { this.scrolled = true; }
  animate() { this.highlighted = true; }
}

function desktop() {
  const home = new Element(), frame = {}, timers = [];
  const open = {click() { home.inert = true; }};
  const document = {
    getElementById:id => id === 'desktop-docs' ? frame : null,
    querySelector:selector => ({'body > .app':home, '[data-desktop-panel=docs]':open})[selector]
  };
  let clock = 100;
  const ctx = vm.createContext({
    window:{}, document, location:{origin,pathname:'/'}, Date:class extends Date { static now() { return clock; } },
    setTimeout:fn => timers.push(fn), collaborationDrafts:new Map(), sendingHere:()=>false,
    selectedConversation:'source', inputNode:new Element(), textChat:null
  });
  const run = code => vm.runInContext(code,ctx);
  const invoke = run(reveal);
  const go = (stage, event = notice, key = 'one') => invoke(event, origin, key, stage, 1600);
  return {ctx, home, frame, go, run, timers, expire() { clock = 20000; }};
}

test('check alone, a stale key, changed room and an expired command never leave the current page', () => {
  const {ctx, home, go, expire} = desktop();
  assert.equal(go('check'), 'ready');
  assert.equal(home.inert, false);
  assert.equal(go('ready', notice, 'other'), 'cancel');
  ctx.selectedConversation = 'manual';
  assert.equal(go('ready'), 'cancel');
  assert.equal(go('check'), 'ready');
  expire();
  assert.equal(go('ready'), false);
  assert.equal(go('check'), false);
  assert.equal(home.inert, false);
});

test('a shared composer without per-room drafts explicitly blocks switching, including confirmation', () => {
  const {ctx, go, home} = desktop();
  ctx.inputNode.value = '未发送';
  assert.equal(go('check', shared), 'draft');
  assert.equal(go('confirm', shared), 'draft');
  assert.equal(go('check'), 'confirm');
  assert.equal(go('ready'), 'busy');
  assert.equal(ctx.selectedConversation, 'source');
  assert.equal(ctx.inputNode.value, '未发送');
  assert.equal(home.inert, false);
});

// Exercise the real initial collection/selection lifecycle as well as locateDesktopTurn.
function docsPage() {
  const desk = desktop(), calls = [];
  const nodes = Object.fromEntries(['question','decision','conversation-select','transcript','request-status']
    .map(id => [id, new Element()]));
  const collection = {revision:1, active_snapshot:'snapshot', active_conversation_id:'source',
    conversations:['source','target','manual'].map(conversation_id => ({conversation_id}))};
  const turn = conversation_id => ({conversation_id, turns:[{request_id:conversation_id === 'target' ? 'reply' : conversation_id}]});
  const ctx = vm.createContext({
    nodes, updateControls() {}, renderDetails() {},
    renderCollection() { nodes['conversation-select'].value = run('selectedId'); },
    renderConversation() {
      nodes.transcript.replaceChildren(...run('selectedConversation.turns').map(t =>
        Object.assign(new Element(), {dataset:{requestId:t.request_id}})));
    },
    api(url) {
      calls.push(url);
      return url === '/api/docs/collection' ? collection : ctx.read(url.split('/').at(-1));
    },
    read:turn
  });
  const run = code => vm.runInContext(code,ctx);
  run(docs.slice(docs.indexOf('let collection ='),docs.indexOf('if (window.matchMedia')));
  run(docs.slice(docs.indexOf('function busy()'),docs.indexOf('function isCurrent()')));
  run(docs.slice(docs.indexOf('async function loadConversation('),docs.indexOf('function startPolling(')));
  desk.frame.contentDocument = {defaultView:ctx, getElementById:id => nodes[id], querySelector:() => null};
  const start = () => {
    assert.equal(desk.go('check'), 'ready');
    assert.equal(desk.go('ready'), 'loading');
  };
  const row = () => nodes.transcript.children[0];
  const state = () => desk.ctx.window.__coagentNavigation.state;
  function unchanged(before) {
    assert.equal(run('selectedId'), 'source');
    assert.equal(run('selectedConversation.conversation_id'), 'source');
    assert.equal(nodes['conversation-select'].value, 'source');
    assert.equal(row(), before);
    assert.equal(row().highlighted, undefined);
  }
  return {...desk, run, calls, nodes, start, row, state, unchanged, turn, page:ctx};
}

test('manual page or conversation selection wins between the two host checks', async () => {
  const d = docsPage();
  await d.run('openPanel()');
  assert.equal(d.go('check'), 'ready');
  d.home.inert = true;
  assert.equal(d.go('ready'), 'cancel');
  assert.equal(d.go('check'), 'ready');
  await d.run("selectedId = 'manual'; loadConversation(selectedId)");
  assert.equal(d.go('ready'), 'cancel');
  assert.equal(d.row().dataset.requestId, 'manual');
});

test('cold docs waits through collection and first conversation reads before revealing exactly the requested row', async () => {
  const d = docsPage();
  d.start();
  await flush();
  assert.deepEqual(d.calls, []);
  const pending = delayedRead();
  d.page.read = () => pending.promise;
  const opening = d.run('openPanel()');
  await flush();
  d.timers.shift()();
  await flush();
  assert.deepEqual(d.calls, ['/api/docs/collection','/api/docs/conversations/source']);
  assert.equal(d.state(), 'loading');
  d.page.read = d.turn;
  pending.resolve(d.turn('source'));
  await opening;
  d.timers.shift()();
  await flush();
  assert.equal(d.state(), 'ok');
  assert.equal(d.nodes['conversation-select'].value, 'target');
  assert.equal(d.row().dataset.requestId, 'reply');
  assert(d.row().scrolled && d.row().highlighted);
});

for (const reason of ['read failure','missing request','new draft','timeout','panel closed','newer check']) {
  test('docs keeps dropdown and transcript together on ' + reason, async () => {
    const d = docsPage();
    await d.run('openPanel()');
    const before = d.row(), pending = delayedRead();
    d.page.read = () => pending.promise;
    d.start();
    await flush();
    assert.equal(d.calls.at(-1), '/api/docs/conversations/target');
    d.unchanged(before);
    if (reason === 'new draft') d.nodes.question.value = '刚输入';
    if (reason === 'timeout') d.expire();
    if (reason === 'panel closed') d.home.inert = false;
    if (reason === 'newer check') assert.equal(d.go('check',notice,'two'), 'ready');
    if (reason === 'read failure') pending.reject(Error('synthetic failure'));
    else pending.resolve(reason === 'missing request' ? {conversation_id:'target',turns:[]} : d.turn('target'));
    await flush();
    d.unchanged(before);
    if (reason === 'new draft') assert.equal(d.nodes.question.value, '刚输入');
    if (reason === 'newer check') assert.equal(d.state(), 'checking');
    else if (reason !== 'timeout') assert.equal(d.state(), 'missing');
  });
}

test('a manual selection during a docs read wins over a late response', async () => {
  const d = docsPage(), pending = delayedRead();
  await d.run('openPanel()');
  d.page.read = id => id === 'target' ? pending.promise : d.turn(id);
  d.start();
  await flush();
  d.nodes['conversation-select'].value = 'manual';
  await d.run("selectedId = 'manual'; loadConversation(selectedId)");
  pending.resolve(d.turn('target'));
  await flush();
  assert.equal(d.state(), 'missing');
  assert.equal(d.nodes['conversation-select'].value, 'manual');
  assert.equal(d.row().dataset.requestId, 'manual');
});

test('an ongoing manual docs selection is not retried as a cold start', async () => {
  const d = docsPage(), pending = delayedRead();
  await d.run('openPanel()');
  d.page.read = () => pending.promise;
  d.nodes['conversation-select'].value = 'manual';
  const loading = d.run("selectedId = 'manual'; loadConversation(selectedId)");
  d.start();
  await flush();
  assert.equal(d.state(), 'missing');
  assert.equal(d.timers.length, 0);
  pending.resolve(d.turn('manual'));
  await loading;
  assert.equal(d.row().dataset.requestId, 'manual');
});

const source = 'api:' + 'a'.repeat(32), target = 'api:' + 'b'.repeat(32), manual = 'api:' + 'c'.repeat(32);
const apiNotice = {area:'api',conversation:target,target:'reply'};
const chat = id => ({id, title:id, revision:1, count:2});
function history(id, request_id, seq = 1) {
  return {chat:chat(id), more:seq > 1, turns:[{request_id, seq, status:'completed', question:'问',answer:'答'}]};
}

// Use the complete text-chat implementation including its real selector, renderer and paging.
async function apiPage() {
  const d = desktop(), {ctx, run} = d;
  const nodes = new Map(Array.from(html.matchAll(/<\w+[^>]*\bid="([^"]+)"[^>]*>/g), m => [m[1],new Element()]));
  const node = id => nodes.get(id);
  Object.assign(ctx.document, new Element(), {
    body:new Element(), getElementById:node, createElement:() => new Element(),
    createTextNode:text => new Element(text), addEventListener:Element.prototype.addEventListener
  });
  Object.assign(ctx.window, {matchMedia:() => ({matches:false}), getSelection:() => ({rangeCount:0}),
    addEventListener:Element.prototype.addEventListener});
  const reads = [], unexpected = [];
  const ok = data => ({ok:true, json:() => data});
  Object.assign(ctx, {
    AbortController, Option:Element, clearTimeout() {}, setInterval() {},
    read:() => history(target,'reply'),
    async fetch(url, init) {
      if (url === '/api/conversations') return ok({conversations:[]});
      if (url === '/api/text-chat/list') return ok({chats:[source,target,manual].map(chat),storage:'临时'});
      if (url === '/api/text-chat/history') {
        const query = JSON.parse(init.body);
        reads.push(query);
        return ok(query.id === target ? await ctx.read(query) : history(query.id,query.id));
      }
      unexpected.push(url);
      throw Error('unexpected request');
    }
  });
  run(script.split('// WORKBENCH_STARTUP')[0].replace('__API_CHAT_ENABLED__','1'));
  ctx.document.onDOMContentLoaded();
  await run('textChat.refresh()');
  const select = async id => {
    node('conversation').value = id;
    node('conversation').onchange();
    await flush();
  };
  await select(source);
  const original = node('messages').children.at(-1);
  assert.equal(original.dataset.messageKey, JSON.stringify(['api',source,source,'assistant']));
  reads.length = 0;
  function unchanged() {
    assert.equal(node('conversation').value, source);
    assert.equal(run('selectedConversation'), source);
    assert.equal(node('messages').children.at(-1), original);
    assert.deepEqual(unexpected, []);
  }
  const start = () => {
    assert.equal(d.go('check',apiNotice), 'ready');
    unchanged();
    assert.deepEqual(reads, []);
    assert.equal(d.go('ready',apiNotice), 'loading');
  };
  return {...d, node, reads, unexpected, select, start, unchanged, state:() => ctx.window.__coagentNavigation.state};
}

test('API history reveals a matching older assistant reply without preview or send', async () => {
  const d = await apiPage();
  d.ctx.read = ({before}) => before ? history(target,'reply') : history(target,'recent',2);
  d.start();
  await flush();
  assert.equal(d.state(), 'ok');
  assert.deepEqual(d.reads, [{id:target},{id:target,before:2}]);
  assert.deepEqual(d.unexpected, []);
  assert.equal(d.node('conversation').value, target);
  const rows = d.node('messages').children.filter(n => n.scrolled || n.highlighted);
  assert.equal(rows.length, 1);
  assert(rows[0].scrolled && rows[0].highlighted);
  assert.equal(rows[0].dataset.messageKey, JSON.stringify(['api',target,'reply','assistant']));
});

for (const reason of ['read failure','paging failure','revision changed','missing reply','timeout',
                      'manual switch','new draft','docs opened','newer check']) {
  test('API preserves user context on ' + reason, async () => {
    const d = await apiPage(), pending = delayedRead();
    const older = reason === 'paging failure' || reason === 'revision changed';
    d.ctx.read = ({before}) => older && !before ? history(target,'recent',2) : pending.promise;
    d.start();
    await flush();
    assert.deepEqual(d.reads.at(-1), older ? {id:target,before:2} : {id:target});
    d.unchanged();
    if (reason === 'manual switch') await d.select(manual);
    if (reason === 'new draft') {
      d.node('message-input').value = '正在输入';
      d.node('message-input').oninput({});
    }
    if (reason === 'docs opened') d.home.inert = true;
    if (reason === 'newer check') assert.equal(d.go('check',notice,'two'), 'ready');
    if (reason === 'timeout') d.expire();
    const result = history(target, reason === 'missing reply' ? 'different' : 'reply');
    if (reason === 'revision changed') result.chat.revision++;
    if (reason.endsWith('failure')) pending.reject(Error('synthetic read failure'));
    else pending.resolve(result);
    await flush();
    if (reason === 'new draft') assert.equal(d.node('message-input').value, '正在输入');
    if (reason === 'newer check') assert.equal(d.state(), 'checking');
    else if (reason !== 'timeout') assert.equal(d.state(), 'missing');
    if (reason === 'manual switch') {
      assert.equal(d.node('conversation').value, manual);
      assert.equal(d.node('messages').children.at(-1).dataset.messageKey,
        JSON.stringify(['api',manual,manual,'assistant']));
    } else d.unchanged();
    assert.deepEqual(d.unexpected, []);
  });
}
