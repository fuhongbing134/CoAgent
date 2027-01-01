// REQ-024. Real page functions, a controllable clock and no network sockets.
const assert = require('node:assert/strict');

async function deadlines(environment, managed, blockBody) {
  const e = environment(), timers = new Map(), calls = [];
  const input = e.nodes.get('message-input');
  const send = () => e.nodes.get('composer').listeners.submit({preventDefault(){}});
  e.run('refreshAll=async()=>{};renderRecipients([{agent_id:"deepseek-harness"}],true,true,true)');
  if (managed) {
    // The managed DOM is exercised by the browser fixture. Exercise its
    // original request through the very same timed POST here.
    e.run('var managedMessage = {conversation_id:"default", content:"草稿", recipients:["codex"],'+
      'request_id:"test-request-12345",member_revision:"seed",routing_version:1,intent:"plain"}');
  }
  e.context.setTimeout = (fire, delay) => {
    timers.set(delay,fire);
    return delay;
  };
  e.context.clearTimeout = id => timers.delete(id);
  e.context.fetch = async (path, {signal,body}) => {
    const wait = () => new Promise((resolve,reject)=>
      signal.addEventListener('abort',()=>reject(new Error('private')),{once:true}));
    calls.push([path, JSON.parse(body)]);
    return blockBody ? {ok:true, status:202, json:wait} : wait();
  };
  input.value = '草稿';
  input.listeners.input({inputType:'insertText'});
  const active = managed ? e.run('postMessageOnce({room:"default",message:managedMessage,channel:"desktop"})') : send();
  await new Promise(setImmediate);
  assert.deepEqual([...timers.keys()],[10000]);
  if (!managed) {
    assert.ok(input.disabled);
    await send();
  }
  timers.get(10000)();
  const result = await active;
  if (managed) e.run('checkReceipt')(result.unconfirmed);
  await new Promise(setImmediate);
  assert.deepEqual([...timers.keys()],[5000]);
  assert.equal(e.run('sendingHere()'),false);
  assert.equal(e.run('pendingFor("default")[0].state'),'checking');
  await e.run('checkReceipt(pendingFor("default")[0])');
  timers.get(5000)();
  await new Promise(setImmediate);
  assert.equal(e.run('pendingFor("default")[0].state'),'unknown');
  assert.equal(input.value,'草稿');
  assert.ok(e.nodes.get('send-button').disabled);
  assert.equal(timers.size,0);
  assert.deepEqual(calls.map(([path])=>path),['/api/messages','/api/shared-receipt']);
  assert.ok(!('content' in calls[1][1]));
  assert.equal(calls[0][1].request_id,calls[1][1].request_id);
  assert.equal(calls[1][1].channel, managed ? 'desktop' : 'web');
}

async function scheduler(environment) {
  const e = environment();
  const counts = {}, peak = {}, active = {}, shown = [];
  const flush = () => new Promise(setImmediate);
  let release;
  e.context.record = values => shown.push(values[0].content);
  e.run('snapshots.clear(); renderMessages=record;');
  e.context.getJson = async path => {
    const name = path.split('?')[0].split('/').at(-1);
    counts[name] = (counts[name]||0)+1;
    active[name] = (active[name]||0)+1;
    peak[name] = Math.max(peak[name]||0,active[name]);
    try {
      if (name==='tasks' && counts[name]===1)
        await new Promise(done=>{release=done;});
      return {...e.run('rules'),agents:[],tasks:[],conversations:[],
        messages:[{source:'workbench',sender_id:'codex',status:'completed',content:'update-'+counts[name]}],stop_supported:true};
    } finally { active[name]--; }
  };
  e.startup();
  await flush();
  const tick = e.intervals.find(i=>i.delay===500).fn;
  assert.deepEqual(shown,['update-1']);
  assert.equal(e.run('sendReady()'),true);
  e.run('pendingAgents.add("codex")');
  for (let i=0;i<2;i++) {
    e.advance(500);
    tick();
    tick(); // overlapping foreground wakeup cannot duplicate an in-flight read
    await flush();
  }
  assert.equal(counts.tasks,1);
  assert.deepEqual(shown,['update-1','update-2','update-3']);
  e.run('pendingAgents.clear()');
  e.advance(2999);
  tick();
  assert.equal(counts.messages,3);
  e.advance(1);
  tick();
  await flush();
  assert.equal(counts.messages,4);
  release();
  await flush();
  e.run('document.listeners.visibilitychange()');
  await flush();
  assert.deepEqual(counts,{agents:5,conversations:5,tasks:2,messages:5});
  assert.deepEqual(peak,{agents:1,conversations:1,tasks:1,messages:1});
  assert.equal(e.run('readsInFlight.size'),0);
}

module.exports = async environment => {
  for (const managed of [true,false]) {
    for (const body of [false,true]) await deadlines(environment,managed,body);
  }
  await scheduler(environment);
  console.log('PASS shared submission deadlines, body stalls and clocked independent refresh');
};
