// Run the actual inline page script with a small DOM model and controlled fetches.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
let source;
class Element {
  constructor(tag='div') {
    this.tag=tag; this.children=[]; this.dataset={}; this.style={};
    this.textContent=''; this.listeners={}; this.className=''; this.open=false;
    this.scrollTop=0; this.value=''; this.selectionStart=0; this.selectionEnd=0;
  }
  append(...nodes) { for (const n of nodes) { n.remove(); n.parent=this; this.children.push(n); } }
  remove() { if (this.parent) { const p=this.parent; p.children.splice(p.children.indexOf(this),1); this.parent=null; } }
  insertBefore(n, before) { n.remove(); n.parent=this; const i=this.children.indexOf(before); this.children.splice(i<0?this.children.length:i,0,n); }
  replaceChildren(...nodes) { for (const n of [...this.children]) n.remove(); this.append(...nodes); }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get nextElementSibling() { return this.parent?.children[this.parent.children.indexOf(this)+1] || null; }
  getBoundingClientRect() { return {top:0,bottom:0}; }
  querySelector(selector) { return this.descendants().find(n=>selector[0]==='.' ? n.className.split(' ').includes(selector.slice(1)) : n.tag===selector) || null; }
  descendants() { return this.children.flatMap(n=>[n,...n.descendants()]); }
  addEventListener(name, fn) { this.listeners[name]=fn; }
  setAttribute(name,value) { this[name]=value; }
  focus() { this.ownerDocument.activeElement=this; }
  setSelectionRange(start,end) { this.selectionStart=start; this.selectionEnd=end; }
}
function environment(narrow=false, omit=null) {
  source ??= fs.readFileSync(0, 'utf8');
  let monotonic=0;
  const intervals=[];
  const ids=['agents','messages','conversation','error','status','stream','composer',
    'local-clock','stop-feedback','delivery-query','delivery-help','delivery-info',
    'message-input','send-button','text-stop','compose-hint','mention-suggestions',
    'mention-decisions','mention-ink','send-description','send-queries',
    'task-panel','task-count','collaboration-tasks','task-sidebar',
    'delivery-panel','delivery-once','delivery-status','delivery-repo','delivery-result','delivery-refresh','delivery-ordinary'];
  const nodes=new Map(ids.filter(id=>id!==omit).map(id=>[id,new Element()]));
  if(nodes.has('task-panel')) nodes.get('task-panel').open=true;
  const document={activeElement:null,hidden:false,listeners:{},getElementById:id=>nodes.get(id)||null,
    createElement(tag) { const node=new Element(tag); node.ownerDocument=document; return node; },
    addEventListener(name,fn) { this.listeners[name]=fn; }};
  const window={matchMedia:()=>({matches:narrow}),getSelection:()=>({rangeCount:0})};
  const context=vm.createContext({document,window,console,URL,AbortController,setTimeout,clearTimeout,
    performance:{now:()=>monotonic},setInterval(fn,delay) { intervals.push({fn,delay}); return intervals.length; },
    TextEncoder,crypto:{subtle:require('node:crypto').webcrypto.subtle,randomUUID:()=> 'test-operation-1234'},alert() {},fetch() { throw Error('Unexpected real fetch'); }});
  const marker='// WORKBENCH_STARTUP';
  assert.equal(source.split(marker).length,2,'one explicit startup boundary required');
  vm.runInContext(source.slice(0,source.indexOf(marker)),context);
  vm.runInContext('receiveRouting(rules); for (const key of Object.keys(areas)) snapshots.set(key,{ok:true,data:{conversations:[]}})',context);
  return {context,nodes,intervals,advance:milliseconds=>{monotonic+=milliseconds;},
    startup:()=>vm.runInContext(source.slice(source.indexOf(marker)),context),
    run:code=>vm.runInContext(code,context)};
}
async function flush() { for(let i=0;i<12;i++) await Promise.resolve(); }
const all = ['codex','deepseek-harness','grok'];
function expectedBody(content, recipients, intent, extra={}) {
  return {conversation_id:'default', content, recipients, request_id:'test-operation-1234',
    routing_version:1, intent, literal_marks:[], ...intent === 'collaboration' ? {collaboration_scope:all} : {}, ...extra};
}

async function checkSharedRecipients() {
  const cases = require('../fixtures/shared_recipients.json');
  assert.equal(cases.acceptance.length, 14);
  const e = environment();
  const input = e.nodes.get('message-input');
  input.ownerDocument = e.run('document');
  const send = e.nodes.get('send-button');
  const submit = () => e.nodes.get('composer').listeners.submit({preventDefault() {}});
  const posts = [];
  let accept = true;
  e.context.fetch = async (path, options) => {
    posts.push([path, options.method, JSON.parse(options.body)]);
    return accept ? acceptedMessage(JSON.parse(options.body))
      : {ok:false, status:409, json:async () => ({error:'Agent offline'})};
  };
  e.run("refreshAll = async () => {}; renderRecipients([{agent_id:'deepseek-harness'}],true,true,true)");
  function type(text) {
    input.value = text;
    input.setSelectionRange(text.length, text.length);
    input.listeners.input({inputType:'insertText'});
  }
  assert.equal(cases.boundaries.length, 12);
  for (const [text, expected] of [...cases.acceptance, ...cases.boundaries]) {
    type(text);
    assert.equal(send.textContent, '发送', text);
    const extra = {};
    if (['@all.com @Codex','_@all @@所有 @xai','@all2 @openai'].includes(text)) {
      assert.equal(send.disabled, true, text);
      await submit();
      const actions = e.nodes.get('mention-decisions').children[0].children;
      if (text.startsWith('@all.com')) {
        actions[2].onclick();
        extra.broadcast_marks = [{ordinal:1, token:'@all.com'}];
      } else {
        actions[1].onclick();
        extra.literal_marks = [text.startsWith('_') ? {ordinal:2, token:'@@所有'} : {ordinal:1, token:'@all2'}];
      }
      assert.equal(posts.length,0);
      assert.equal(input.value, text);
    }
    const label = e.nodes.get('compose-hint').textContent;
    for (const id of expected) assert.ok(label.includes(e.run('agentLabel')(id)), text);
    assert.equal(send.disabled, false, text);
    const intent = expected.length === 1 ? 'collaboration' : text === '请@all 说明' ? 'plain' : 'all';
    await submit();
    assert.deepEqual(posts.splice(0), [['/api/messages','POST',expectedBody(text,expected,intent,extra)]], text);
  }
  type('@all.com @Codex');
  e.nodes.get('mention-decisions').children[0].children[1].onclick();
  await submit();
  assert.deepEqual(posts.splice(0), [['/api/messages','POST',expectedBody('@all.com @Codex',['codex'],
    'collaboration',{literal_marks:[{ordinal:1,token:'@all.com'}]})]]);
  for (const [text, broadcast] of [
    ['请@',false], ['请 @',true], ['请@所',false], ['𠀀@a',false],
    ['𝟙@',false], ['🙂@',true], ['https://host/@a',false], ['\\@',false]
  ]) {
    type(text);
    assert.equal(e.run("visibleMentionOptions.some(option => option.token === '@all')"), broadcast, text);
  }
  // Replacing the preceding character can hide the active broadcast item at the same caret.
  type('，@');
  e.run("activeMentionIndex = visibleMentionOptions.findIndex(option => option.token === '@all')");
  type('请@');
  assert.equal(e.run('visibleMentionOptions[activeMentionIndex].token'), '@Codex');
  type('𠀀请@co');
  assert.equal(e.run('completeMention(0)'), true);
  assert.equal(input.value, '𠀀请@Codex ');
  assert.equal(input.selectionStart, input.value.length);
  e.run('availableAgents.grok = false');
  type('@all @Codex');
  await submit();
  assert.deepEqual(posts.splice(0), [['/api/messages', 'POST',
    expectedBody('@all @Codex',['codex','deepseek-harness'],'all')]]);
  for (const busy of [false, true]) {
    if (busy) e.run("availableAgents.grok = true; pendingAgents.add('grok')");
    type('请@全部 @xai');
    assert.equal(send.disabled, true);
    await submit();
    assert.equal(posts.length, 0);
    assert.equal(input.value, '请@全部 @xai');
    type('请@all @Codex 说明');
    assert.equal(send.disabled, false);
  }
  e.run('pendingAgents.clear()');
  accept = false;
  type('请@全部 @xai');
  await submit();
  assert.deepEqual(posts, [['/api/messages', 'POST',
    expectedBody('请@全部 @xai',['grok'],'collaboration')]]);
  assert.equal(input.value, '请@全部 @xai');
  assert.match(e.nodes.get('compose-hint').textContent, /Agent offline/);
  posts.length = 0;
  type("本次状态");
  const once = e.nodes.get("delivery-once");
  const card = {repo:"owner/repo",version:"1",observed:10,message_id:9,b1:true,
    snapshot:{local:null,remote:"unknown",error:"gh_missing"}};
  e.run("showDelivery")(card);
  const query = e.nodes.get("delivery-query");
  const info = e.nodes.get("delivery-info");
  const help = e.nodes.get("delivery-help");
  assert.equal(query.hidden,true);
  assert.equal(help.hidden,true);
  info.listeners.click();
  assert.equal(info["aria-expanded"],"true");
  assert.equal(help.hidden,false);
  assert.equal(once.checked,false);
  assert.equal(posts.length,0);
  assert.equal(e.nodes.get("delivery-status").hidden,false);
  assert.match(e.nodes.get("delivery-result").textContent,/未找到 GitHub CLI/);
  assert.doesNotMatch(e.nodes.get("delivery-result").textContent,/没有到 main/);
  assert.equal(once.checked,false);
  once.checked = true;
  once.listeners.change();
  assert.equal(query.hidden,false);
  assert.match(input.placeholder,/直接输入问题/);
  assert.equal(e.nodes.get("delivery-repo").textContent,card.repo);
  assert.match(e.nodes.get("compose-hint").textContent,/会停止.*异常处理/);
  assert.equal(info["aria-expanded"],"false");
  assert.equal(help.hidden,true);
  type("@Codex 协作");
  assert.match(e.nodes.get("compose-hint").textContent,/移除 @.*会停止.*异常处理/);
  await submit();
  assert.equal(posts.length,0);
  type("只读草稿");
  await submit();
  assert.deepEqual(posts.pop()[2].recipients,["codex"]);
  assert.equal(once.checked,false);
  assert.equal(query.hidden,true);
  assert.equal(send.disabled,true);
  e.run("showDelivery")(null);
  await submit();
  assert.equal(posts.length,0);
  e.run("showDelivery")({...card,version:"2"});
  assert.equal(once.checked,false);
  await submit();
  assert.equal(posts.length,0);
  once.checked = true;
  once.listeners.change();
  e.run("selectedConversation='other'; showDelivery(null)");
  assert.equal(once.checked,false);
  e.run("selectedConversation='default'");
  e.run("showDelivery")({...card,version:"2"});
  await submit();
  assert.equal(posts.length,0);
  once.checked = true;
  once.listeners.change();
  accept = true;
  await submit();
  assert.deepEqual(posts.pop()[2],{content:"只读草稿",conversation_id:"default",
    recipients:["codex"],delivery_version:"2"});
  assert.equal(once.checked,false);
  assert.equal(query.hidden,true);
  type("这次普通");
  assert.doesNotMatch(input.placeholder || "",/直接输入问题/);
  await submit();
  assert.deepEqual(posts.pop()[2].recipients,["codex","deepseek-harness","grok"]);
  await e.nodes.get("delivery-refresh").listeners.click();
  assert.equal(posts.pop()[0],"/api/delivery/refresh");
  e.run("showDelivery")({...card,snapshot:{remote:"open",pr:5,matches:false,ci:"success"}});
  assert.match(e.nodes.get("delivery-result").textContent,/不同/);
  assert.doesNotMatch(e.nodes.get("delivery-result").textContent,/通过/);
  console.log('PASS shared routing, broadcast completion, offline and busy recipients, no fallback sends');
}
async function checkDeliveryDraftIsolation() {
  const e = environment();
  const input = e.nodes.get('message-input');
  input.ownerDocument = e.run('document');
  const once = e.nodes.get('delivery-once');
  const ordinary = e.nodes.get('delivery-ordinary');
  const select = e.nodes.get('conversation');
  const submit = () => e.nodes.get('composer').listeners.submit({preventDefault() {}});
  const choose = () => { once.checked = true; once.listeners.change(); };
  const posts = [];
  let showRoom = true, acknowledge;
  e.context.fetch = async (path, options) => {
    if (options.method === 'POST') {
      posts.push(JSON.parse(options.body));
      if (!acknowledge) throw Error('lost ACK');
      await acknowledge;
      return acceptedMessage(JSON.parse(options.body));
    }
    const conversations = showRoom ? [{conversation_id:'private'}] : [];
    return {ok:true, json:async () => ({...e.run('rules'), conversations, tasks:[], runs:[], messages:[],
      agents:[{agent_id:'deepseek-harness'}], codex_cli_available:true,
      dsh_cli_available:true, grok_cli_available:true,
      delivery:{repo:'owner/repo',version:'v1'}})};
  };
  async function switchTo(id) {
    select.value = id;
    select.listeners.change();
    await e.run('refreshAll(true)');
    assert.equal(e.run('selectedConversation'),id);
  }
  async function assertProtected() {
    assert.equal(input.value,'只发给 Codex');
    assert.equal(once.checked,false);
    assert.equal(ordinary.hidden,false);
    assert.equal(e.nodes.get('send-button').disabled,true);
    await submit();
    assert.equal(posts.length,0);
  }
  await switchTo('private');
  input.value = '只发给 Codex';
  choose();
  await submit();
  assert.deepEqual(posts.splice(0),[{conversation_id:'private',content:input.value,
    recipients:['codex'],delivery_version:'v1'}]);
  await assertProtected();
  await e.run('refreshPromise'); // sending no longer waits for the next list refresh
  showRoom = false;
  await e.run('refreshAll(true)');
  assert.equal(select.value,'default');
  assert.equal(input.value,'','automatic fallback cannot adopt a private query');
  assert.equal(ordinary.hidden,true);
  showRoom = true;
  await switchTo('private');
  await assertProtected();
  await switchTo('default');
  e.run('showDelivery(null)');
  assert.equal(input.value,'');
  input.value = 'another room';
  input.listeners.input({inputType:'insertText'});
  await switchTo('private');
  await assertProtected();
  ordinary.listeners.click();
  acknowledge = Promise.resolve();
  await submit();
  assert.deepEqual(posts.splice(0),[{...expectedBody('只发给 Codex',all,'plain'), conversation_id:'private'}]);

  await e.run('refreshPromise');
  // The delayed receipt clears only the original private draft.
  input.value = '只发给 Codex';
  choose();
  let resolve;
  acknowledge = new Promise(done => { resolve = done; });
  const sending = submit();
  showRoom = false;
  await e.run('refreshAll(true)');
  assert.equal(select.value,'default');
  resolve();
  await sending;
  assert.deepEqual(posts.splice(0),[{conversation_id:'private',content:'只发给 Codex',
    recipients:['codex'],delivery_version:'v1'}]);
  assert.equal(input.value,'another room');
  assert.equal(e.nodes.get('send-button').disabled,false);
  showRoom = true;
  await switchTo('private');
  assert.equal(input.value,'');
  console.log('PASS delivery drafts stay in the original room across manual and automatic room changes');
}
function acceptedMessage({content,history_confirmation,...fields}) {
  const {conversation_id,recipients,request_id} = fields;
  const channel = fields.member_revision ? 'desktop' : 'web';
  const request_tag = require('node:crypto').createHash('sha256')
    .update(JSON.stringify([channel,content,fields])).digest('hex');
  return {ok:true, status:202, json:async()=>({conversation_id,recipients,status:'accepted',
    channel,request_id,request_tag,
    user_message_id:1,assistant_message_ids:Object.fromEntries(recipients.map((id,i)=>[id,i+2]))})};
}
module.exports = {environment, acceptedMessage};
if (require.main === module) (async()=>{
  await checkSharedRecipients();
  await checkDeliveryDraftIsolation();
  await require('./test_req024_availability.cjs')(environment);
  const e=environment();
  assert.equal(e.run("document.getElementById('workspace-path')"),null);
  assert.throws(()=>environment(false,'collaboration-tasks'),/null/);
  for (const [agents,codex,dsh,expected] of [
    [[],false,false,[]],[[],true,true,['codex']],
    [[{agent_id:'deepseek-harness'}],false,true,['deepseek-harness']],
    [[{agent_id:'deepseek-harness'},{agent_id:'unrelated'}],true,false,['codex']],
    [[{agent_id:'deepseek-harness'}],true,true,['codex','deepseek-harness']]
  ]) {
    e.context.agents=agents; e.context.codex=codex; e.context.dsh=dsh;
    e.run('renderRecipients(agents,codex,dsh)');
    assert.deepEqual(Array.from(e.run('Object.keys(availableAgents).filter(id=>availableAgents[id])')),expected);
    assert.equal(e.nodes.get('agents').textContent,expected.length ? expected.map(id=>e.run(`agentLabel(${JSON.stringify(id)})`)).join(' / ') : '\u6682\u65e0\u53ef\u7528 Agent');
  }
  assert.equal(e.run('collaborationRoot.parent===taskHost'),true);
  e.run("renderRecipients([],true,false,true)");
  assert.deepEqual(Array.from(e.run("recipientsForText('@Grok hello')")),['grok']);
  for (const alias of ['@xai','@grok-build']) {
    e.context.alias=alias;
    assert.deepEqual(Array.from(e.run("recipientsForText(alias+' hello')")),['grok']);
  }
  assert.deepEqual(Array.from(e.run("recipientsForText('@all hello')")),['codex','deepseek-harness','grok']);
  assert.equal(e.run("agentLabel('unknown')"),'unknown');
  e.run("pendingAgents=new Set(['grok']); document.getElementById('message-input').value='@Grok hello'; updateComposer()");
  assert.equal(e.nodes.get('send-button').disabled,true);
  e.run("pendingAgents.clear(); renderRecipients([],true,false,false); updateComposer()");
  assert.deepEqual(Array.from(e.run("recipientsForText('@all hello')")),['codex','deepseek-harness']);
  assert.equal(e.nodes.get('send-button').disabled,true);
  e.run("renderRecipients([],true,false,true); updateComposer()");
  assert.equal(e.nodes.get('send-button').disabled,false);
  const n=environment(true);
  assert.equal(n.nodes.get('task-panel').open,false);
  n.nodes.get('task-panel').open=true;
  const task={state:{job_id:'job',phase:'waiting_user',used:2,round_limit:20,questions:'["question"]',reason:''},
    request:'request',plan:{owner_id:'codex',final_responder_id:'codex',tasks:[]}};
  n.context.task=task;
  n.run('renderCollaboration([task],selectedConversation); var card=collaborationRoot.children[0]; var details=card.querySelector("details"); details.open=true; var answer=card.querySelector("textarea"); answer.value="draft"; answer.oninput(); answer.focus(); answer.setSelectionRange(1,3); card.querySelector("input").value="30"; taskSidebar.scrollTop=42; taskHost.scrollTop=17;');
  task.state.used++;
  n.run('renderCollaboration([task],selectedConversation)');
  assert.equal(n.run('collaborationRoot.children[0]===card'),true);
  assert.equal(n.run('card.querySelector("details").open'),true);
  assert.equal(n.run('card.querySelector("textarea").value'),'draft');
  assert.equal(n.run('card.querySelector("input").value'),'30');
  assert.equal(n.run('document.activeElement===card.querySelector("textarea")'),true);
  assert.equal(n.run('document.activeElement.selectionStart'),1);
  assert.equal(n.run('taskSidebar.scrollTop'),42);
  assert.equal(n.run('taskHost.scrollTop'),17);
  assert.equal(n.nodes.get('task-panel').open,true);
  let finish, body;
  n.context.fetch=(_,opts)=>new Promise(resolve=>{finish=resolve;body=JSON.parse(opts.body);});
  n.run('refreshAll=async()=>{}; var pendingButton=card.querySelector("button"); var pending=pendingButton.onclick();');
  n.run('renderCollaboration([task],selectedConversation)');
  assert.equal(n.run('card.querySelector("button")===pendingButton && pendingButton.disabled'),true);
  assert.equal(n.run('pendingButton.dataset.operationId'),body.operation_id);
  task.state.used++;
  n.run('renderCollaboration([task],selectedConversation)');
  assert.equal(n.run('card.querySelector("button")!==pendingButton && card.querySelector("button").disabled'),true);
  assert.equal(n.run('pendingButton.dataset.operationId'),body.operation_id);
  assert.equal(n.run('card.querySelector("textarea").value'),'draft');
  assert.equal(n.run('card.querySelector("input").value'),'30');
  finish({ok:true,json:async()=>({})});
  await n.run('pending');
  assert.equal(n.run('card.querySelector("button").disabled'),false);
  const attempts=[];
  n.context.crypto.randomUUID=()=> 'attempt-' + attempts.length;
  n.context.fetch=async(_,opts)=>{
    attempts.push(JSON.parse(opts.body));
    if (attempts.length === 1) throw Error('no confirmation');
    return {ok:true, json:async()=>({})};
  };
  await n.run('card.querySelector("button").onclick()');
  await n.run('card.querySelector("button").onclick()');
  assert.equal(attempts.length,2);
  assert.deepEqual(attempts[1],attempts[0]);
  n.run('var oldButton=card.querySelector("button"); refreshAll=()=>Promise.resolve(); conversationNode.value="B"; conversationNode.listeners.change();');
  assert.equal(n.run('collaborationRoot.children.length'),0);
  assert.equal(n.run('selectedConversation'),'B');
  await n.run('oldButton.onclick()'); // Must not fetch with the new conversation.
  n.run('conversationNode.value="default"; conversationNode.listeners.change();');
  await n.run('oldButton.onclick()'); // A-B-A must not reactivate a detached control.
  n.run('conversationNode.value="B"; conversationNode.listeners.change();');
  n.run('renderCollaboration([task],"default")');
  assert.equal(n.run('collaborationRoot.children.length'),0);
  console.log('PASS available names, missing nodes, sidebar mounting and interaction preservation');

  const reply=environment(true);
  reply.context.task=task;
  reply.context.fetch = async () => ({ok:true, json:async () => ({})});
  reply.run('refreshAll=async()=>{}; renderCollaboration([task],selectedConversation); var card=collaborationRoot.children[0]; var answer=card.querySelector("textarea"); answer.value="draft"; answer.oninput();');
  await reply.run('card.querySelector("button").onclick()');
  reply.run('task.state.used++; renderCollaboration([task],selectedConversation)');
  assert.equal(reply.run('collaborationDrafts.has(task.state.job_id)'),false);
  assert.equal(reply.run('card.querySelector("textarea").value'),'');
  await reply.run('answer=card.querySelector("textarea"); answer.value="reply"; answer.oninput(); var sent=card.querySelector("button").onclick(); answer.value="new draft"; answer.oninput(); sent');
  assert.equal(reply.run('collaborationDrafts.get(task.state.job_id)'),'new draft');

  const generations=environment();
  const payloads=[];
  generations.context.fetch = async (_, options) => {
    payloads.push(JSON.parse(options.body));
    return {ok:true, json:async () => ({})};
  };
  generations.context.row={...task, state:{...task.state},
    deadline:{generation:"previous",issued_ms:0,deadline_ms:180000,decision:"pending",receipts:[]}};
  generations.run('refreshAll=async()=>{}; renderCollaboration([row],selectedConversation)');
  await generations.run('collaborationRoot.children[0].querySelector("button").onclick()');
  generations.run('row.state.phase="blocked"; row.state.questions="[]"; row.deadline.decision="answered"; renderCollaboration([row],selectedConversation)');
  assert.ok(generations.run('collaborationRoot.children[0].descendants().some(n=>n.textContent.includes("上次提问的时间详情"))'));
  await generations.run('collaborationRoot.children[0].querySelector("button").onclick()');
  assert.equal(payloads[0].question_generation,"previous");
  assert.equal(payloads[1].action,"answer");
  assert.equal("question_generation" in payloads[1],false);

  const terminal=environment();
  terminal.context.failedTask={state:{job_id:'failed-job',phase:'failed',used:2,round_limit:20,
    questions:'[]',reason:'protocol rejected'},request:'request',
    plan:{owner_id:'codex',final_responder_id:'codex',tasks:[]},cleanup_pending:false};
  terminal.run('renderCollaboration([failedTask],selectedConversation)');
  assert.equal(terminal.run('collaborationRoot.children[0].descendants().some(n=>n.tag==="button")'),false);
  assert.equal(terminal.run('collaborationRoot.children[0].descendants().some(n=>n.textContent.includes("任务已失败结束"))'),true);
  terminal.run('failedTask.cleanup_pending=true; renderCollaboration([failedTask],selectedConversation)');
  assert.equal(terminal.run('collaborationRoot.children[0].querySelector("button")'),null);
  terminal.run('failedTask.stop_control={kind:"cleanup",proof:"verified",message_ids:[]}; renderCollaboration([failedTask],selectedConversation)');
  assert.equal(terminal.run('collaborationRoot.children[0].querySelector("button").textContent'),'清理残留执行…');
  terminal.run('delete failedTask.cleanup_pending; renderCollaboration([failedTask],selectedConversation)');
  assert.equal(terminal.run('collaborationRoot.children[0].querySelector("button")'),null);
  terminal.run('failedTask.state.phase="working";failedTask.stop_control.kind="stop"; renderCollaboration([failedTask],selectedConversation)');
  assert.equal(terminal.run('collaborationRoot.children[0].descendants().some(n=>n.tag==="button" && n.textContent==="结束整项协作…")'),true);
  console.log('PASS failed task terminal controls retain unresolved execution cleanup');

  const expired=environment();
  expired.context.expiredTask={state:{job_id:'expired-job',phase:'completed',used:2,round_limit:20,
    questions:'["Original question"]',reason:'expired'},request:'request',
    plan:{owner_id:'codex',final_responder_id:'codex',tasks:[]},
    deadline:{issued_ms:0,deadline_ms:180000,issued_upper_ms:0,decision:'expired',receipts:[]}};
  for (const phase of ['quiescing','final_ready','final_delivery','completed']) {
    expired.context.phase=phase;
    expired.run('expiredTask.state.phase=phase; renderCollaboration([expiredTask],selectedConversation)');
    assert.equal(expired.run('collaborationRoot.children[0].querySelector("textarea")'),null);
    assert.equal(expired.run('collaborationRoot.children[0].descendants().some(n=>n.tag==="button" && n.textContent.includes("记录迟到答复"))'),false);
  }
  expired.run('expiredTask.state.phase="waiting_user"; expiredTask.deadline.decision="pending"; renderCollaboration([expiredTask],selectedConversation)');
  assert.notEqual(expired.run('collaborationRoot.children[0].querySelector("textarea")'),null);
  assert.equal(expired.run('collaborationRoot.children[0].descendants().some(n=>n.tag==="button" && n.textContent==="提交回答并继续")'),true);
  console.log('PASS expired cards have no late reply controls while waiting cards accept answers');

  const countdown=environment();
  countdown.context.countdownTask={state:{job_id:'countdown-job',phase:'waiting_user',used:1,round_limit:20,
    questions:'["Choose a language"]',reason:''},request:'request',
    plan:{owner_id:'codex',final_responder_id:'codex',tasks:[]},
    deadline:{issued_ms:100000,deadline_ms:400000,issued_upper_ms:100000,decision:'pending',receipts:[]}};
  countdown.run(`
    renderCollaboration([countdownTask],selectedConversation);
    var countdownCard=collaborationRoot.children[0];
  `);
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-countdown").textContent'),'正在同步时间');
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-details").open'),false);
  assert.equal(countdown.run('countdownCard.children.some(n=>n.tag==="p" && n.textContent.includes("服务端权威发布时间"))'),false);
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-details").descendants().some(n=>n.textContent==="等待时长：300 秒")'),true);
  countdown.run(`
    synchronizeServerClock(100000,performance.now());
    Date.now=()=>9999999999999;
    var refreshCalls=0;
    refreshAll=()=>{refreshCalls++;return Promise.resolve();};
  `);
  countdown.startup();
  assert.equal(countdown.intervals.filter(item=>item.delay===1000).length,1);
  const tick=countdown.intervals.find(item=>item.delay===1000).fn;
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-countdown").textContent'),'剩余回答时间 05:00');
  countdown.run(`
    var countdownAnswer=countdownCard.querySelector("textarea");
    countdownAnswer.value="draft";
    countdownAnswer.oninput();
    countdownAnswer.focus();
    countdownAnswer.setSelectionRange(1,3);
    countdownCard.querySelector(".deadline-details").open=true;
    countdownCard.querySelector(".task-details").open=false;
    taskSidebar.scrollTop=42;
    taskHost.scrollTop=17;
  `);
  countdown.advance(1000);
  tick();
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-countdown").textContent'),'剩余回答时间 04:59');
  assert.equal(countdown.run('countdownCard.querySelector("textarea")===countdownAnswer'),true);
  assert.equal(countdown.run('document.activeElement===countdownAnswer'),true);
  assert.equal(countdown.run('countdownAnswer.selectionStart'),1);
  assert.equal(countdown.run('taskSidebar.scrollTop'),42);
  assert.equal(countdown.run('taskHost.scrollTop'),17);
  countdown.advance(61000);
  tick();
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-countdown").textContent'),'剩余回答时间 03:58');
  countdown.run('countdownTask.state.used++; renderCollaboration([countdownTask],selectedConversation);');
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-details").open'),true);
  assert.equal(countdown.run('countdownCard.querySelector(".task-details").open'),false);
  assert.equal(countdown.run('countdownCard.querySelector("textarea").value'),'draft');
  assert.equal(countdown.run('document.activeElement===countdownCard.querySelector("textarea")'),true);
  countdown.run('document.hidden=true; document.listeners.visibilitychange();');
  assert.equal(countdown.run('refreshCalls'),1);
  countdown.advance(238000);
  countdown.run('Date.now=()=>1; document.hidden=false; document.listeners.visibilitychange();');
  assert.equal(countdown.run('refreshCalls'),2);
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-countdown").textContent'),'答复期限已到，等待服务端确认');
  countdown.run('countdownTask.deadline.decision="answered"; countdownTask.state.phase="working"; renderCollaboration([countdownTask],selectedConversation);');
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-countdown")'),null);
  assert.equal(countdown.run('countdownCard.descendants().some(n=>n.textContent==="回答已受理")'),true);
  for (const [phase,decision] of [['quiescing','expired'],['final_ready','expired'],['final_delivery','expired'],
    ['completed','expired'],['failed','pending'],['stopped','pending'],['interrupted','pending']]) {
    countdown.context.phase=phase;
    countdown.context.decision=decision;
    countdown.run('countdownTask.state.phase=phase; countdownTask.deadline.decision=decision; renderCollaboration([countdownTask],selectedConversation);');
    tick();
    assert.equal(countdown.run('countdownCard.querySelector(".deadline-countdown")'),null);
  }
  countdown.run('countdownTask.state.phase="waiting_user"; countdownTask.deadline.decision="pending"; countdownTask.deadline.clock_untrusted=true; renderCollaboration([countdownTask],selectedConversation);');
  assert.equal(countdown.run('countdownCard.querySelector(".deadline-countdown")'),null);
  countdown.run('resetCollaboration(selectedConversation)');
  tick();
  assert.equal(countdown.run('collaborationRoot.children.length'),0);
  console.log('PASS server-aligned local countdown ticks preserve drafts, details and terminal states');

  // A bad saved plan affects one card, not this room's whole refresh.
  const damaged=environment();
  damaged.context.validTask={state:{job_id:'safe',phase:'completed',used:1,round_limit:5},
    request:'safe',plan:{owner_id:'codex',final_responder_id:'codex',tasks:[]}};
  damaged.run(`
    var formerlyValid={...validTask, state:{...validTask.state, job_id:"broken",phase:"working"}};
    var taskRows=[formerlyValid,validTask];
    var visibleKeys=[];
    renderMessages=rows=>visibleKeys.push(...messageSnapshot(rows).keys());
    getJson=async path=>path.includes("/api/collaboration/tasks") ?
      {tasks:taskRows,server_now_ms:5000} : {agents:[],conversations:[],runs:[],
        messages:[{id:8,source:"workbench",sender_id:"codex",status:"failed",content:"协作回复未接收"}]};
    renderCollaboration(taskRows,selectedConversation);
    var unaffected=collaborationCards.get("safe").card;
    var broken=collaborationCards.get("broken").card;
    taskRows=[{unavailable:true,state:{job_id:"broken"}},validTask];
  `);
  await damaged.run('refreshRound(refreshVersion,selectedConversation)');
  assert.equal(damaged.run('collaborationRoot.children.length'),2);
  assert.equal(damaged.run('collaborationCards.get("safe").card===unaffected'),true);
  assert.match(damaged.run('broken.children.map(n=>n.textContent).join("")'),/任务记录无法核实.*勿重复提交/);
  assert.equal(damaged.run('!!broken.querySelector("button")'),false);
  assert.deepEqual(Array.from(damaged.run('visibleKeys')),['workbench:8']);
  damaged.run('renderCollaboration([formerlyValid,validTask],selectedConversation)');
  assert.equal(damaged.run('!!broken.querySelector("button")'),true);
  console.log('PASS unavailable task preserves other cards, history and recovery');

  const synchronized=environment();
  synchronized.context.clockTask={state:{job_id:'clock-job',phase:'waiting_user',used:1,round_limit:20,
    questions:'["Choose"]',reason:''},request:'request',plan:{owner_id:'codex',final_responder_id:'codex',tasks:[]},
    deadline:{issued_ms:0,deadline_ms:300000,issued_upper_ms:0,decision:'pending',receipts:[]}};
  synchronized.run(`
    renderCollaboration([clockTask],selectedConversation);
    var originalCard=collaborationRoot.children[0];
    var originalTimer=originalCard.querySelector(".deadline-countdown");
    var releaseClock;
    var releaseAgents;
    renderMessages=()=>{};
    getJson=async path=>{
      if (path.includes("/api/collaboration/tasks"))
        return new Promise(resolve=>releaseClock=resolve);
      if (path==="/api/agents")
        return new Promise(resolve=>releaseAgents=resolve);
      return {conversations:[],runs:[],messages:[]};
    };
  `);
  const clockRound=synchronized.run('refreshRound(refreshVersion,selectedConversation)');
  synchronized.advance(200);
  synchronized.run('releaseClock({tasks:[clockTask],server_now_ms:1000})');
  await flush();
  assert.equal(synchronized.run('originalTimer.textContent'),'剩余回答时间 04:59');
  synchronized.advance(2000);
  synchronized.run('updateCountdowns()');
  assert.equal(synchronized.run('originalTimer.textContent'),'剩余回答时间 04:57');
  synchronized.run('releaseAgents({agents:[]})');
  await clockRound;
  assert.equal(synchronized.run('collaborationRoot.children[0]===originalCard'),true);
  assert.equal(synchronized.run('originalCard.querySelector(".deadline-countdown")===originalTimer'),true);
  synchronized.run(`
    getJson=async path=>path.includes("/api/collaboration/tasks") ?
      {tasks:[clockTask],server_now_ms:5000} : {agents:[],conversations:[],runs:[],messages:[]};
  `);
  await synchronized.run('refreshRound(refreshVersion,selectedConversation)');
  assert.equal(synchronized.run('originalTimer.textContent'),'剩余回答时间 04:55');
  const reloaded=environment();
  reloaded.context.clockTask=synchronized.context.clockTask;
  reloaded.run('synchronizeServerClock(120000,performance.now()); renderCollaboration([clockTask],selectedConversation)');
  assert.equal(reloaded.run('collaborationRoot.children[0].querySelector(".deadline-countdown").textContent'),'剩余回答时间 03:00');
  reloaded.run('clockTask.deadline.deadline_ms=180000; renderCollaboration([clockTask],selectedConversation)');
  assert.equal(reloaded.run('collaborationRoot.children[0].querySelector(".deadline-details").descendants().some(n=>n.textContent==="等待时长：180 秒")'),true);
  console.log('PASS task-response timing sync is independent of other polls and unchanged-card rendering');

  const clock = environment();
  let wall = new Date(2026,11,19,23,59,59).getTime();
  clock.context.Date = class extends Date {
    constructor(...args) { super(...(args.length ? args : [wall])); }
    static now() { return wall; }
  };
  clock.run(`
    var reads=0, offline=false;
    getJson=async path=>{
      reads++;
      if(offline) throw Error('connection lost');
      return {agents:[],conversations:[],runs:[],tasks:[],messages:[]};
    };
  `);
  const time = clock.nodes.get("local-clock"), status = clock.nodes.get("status");
  clock.startup();
  assert.equal(time.textContent,"23:59:59");
  await clock.run("refreshAll(true)");
  const last = status.title, readCount = clock.run("reads");
  assert.match(last,/上次成功更新/);
  assert.equal(status.textContent,"本机已连接");
  const clockTick = clock.intervals.find(item => item.delay === 1000).fn;
  wall += 1000;
  clockTick();
  assert.equal(time.textContent,"00:00:00");
  clock.run('pendingAgents.add("codex")');
  wall += 60000;
  clockTick();
  assert.equal(time.textContent,"00:01:00");
  assert.equal(clock.run("reads"),readCount);
  await clock.run("offline=true;refreshAll()");
  assert.equal(status.textContent,"连接失败");
  const failedCount = clock.run("reads");
  wall += 1000;
  clockTick();
  assert.equal(time.textContent,"00:01:01");
  assert.equal(clock.run("reads"),failedCount);
  assert.equal(status.title,last);
  clock.run("document.hidden=true;document.listeners.visibilitychange()");
  wall += 3600000;
  clock.run("document.hidden=false;offline=false;document.listeners.visibilitychange()");
  assert.equal(time.textContent,"01:01:01");
  await clock.run("refreshAll(true)");
  assert.equal(status.textContent,"本机已连接");
  assert.notEqual(status.title,last);
  console.log('PASS local clock across idle, running, disconnected and resumed states without extra fetches');

  const polling=environment();
  polling.run('var pollRefreshes=0; refreshAll=()=>{pollRefreshes++;return Promise.resolve();};');
  polling.startup();
  assert.equal(polling.run('pollRefreshes'),1,'startup refreshes once');
  const poll=polling.intervals.find(item=>item.delay===500).fn;
  polling.advance(500); poll();
  assert.equal(polling.run('pollRefreshes'),1,'idle polling waits rather than fetching every tick');
  polling.advance(2500); poll();
  assert.equal(polling.run('pollRefreshes'),2,'idle polling refreshes after three seconds');
  polling.run('pendingAgents.add("codex")');
  polling.advance(500); poll();
  assert.equal(polling.run('pollRefreshes'),3,'active work refreshes on the next half-second tick');
  polling.run('pendingAgents.clear()');
  polling.advance(500); poll();
  assert.equal(polling.run('pollRefreshes'),3,'finishing active work restores idle throttling');
  polling.advance(2500); poll();
  assert.equal(polling.run('pollRefreshes'),4,'idle polling resumes after its full interval');
  console.log('PASS active polling and idle throttling execute the actual page timer');

  const q=environment();
  q.run(`var jobs=[]; refreshRound=()=>new Promise(resolve=>jobs.push(resolve));`);
  const first=q.run('refreshAll()'); await flush();
  const periodic=q.run('refreshAll(true)');
  const manual=q.run('refreshAll()'); q.run('refreshAll()');
  assert.equal(q.run('jobs.length'),1);
  assert.equal(first,manual); assert.equal(first,periodic);
  q.run('jobs[0]()'); await flush();
  assert.equal(q.run('jobs.length'),2);
  q.run('jobs[1]()'); await first;
  assert.equal(q.run('refreshPromise'),null);
  console.log('PASS periodic deduplication and awaited manual refresh coalescing');

  const r=environment();
  r.run(`var renders=[]; var releaseMessages; renderAgents=()=>{}; renderRecipients=()=>{}; renderConversations=()=>{}; renderMessages=messages=>renders.push(messages);
    getJson=async path=>path.includes('/api/messages') ? new Promise(resolve=>releaseMessages=resolve) : {agents:[],conversations:[],runs:[]};`);
  const stale=r.run('refreshRound(refreshVersion, selectedConversation)'); await flush();
  r.run(`selectedConversation='B'; refreshVersion++; selectedConversation='default'; refreshVersion++; releaseMessages({messages:['stale']});`);
  await stale;
  assert.equal(r.run('renders.length'),0);
  console.log('PASS stale messages discarded for A-B-A switch');

  const t=environment();
  t.run(`var taskRenders=[]; var releaseTasks;
    renderCollaboration=items=>taskRenders.push(items); renderMessages=()=>{};
    getJson=async path=>path.includes('/api/collaboration/tasks') ? new Promise(resolve=>releaseTasks=resolve) : {agents:[],conversations:[],runs:[]};`);
  const staleTasks=t.run('refreshRound(refreshVersion,selectedConversation)'); await flush();
  t.run('selectedConversation="B"; refreshVersion++; selectedConversation="default"; refreshVersion++; releaseTasks({tasks:["stale"],server_now_ms:999999999});');
  await staleTasks;
  assert.equal(t.run('taskRenders.length'),0);
  assert.equal(t.run('serverClock'),null);
  const f=environment();
  f.run(`var paths=[]; renderMessages=()=>{};
    getJson=async path=>{paths.push(path);return {agents:[],conversations:[],runs:[],tasks:[],messages:[]};};`);
  await f.run('refreshAll()');
  assert.equal(f.run('paths.some(path=>path.includes("capabilities")||path.includes("settings"))'),false);
  assert.equal(f.run('paths.includes("/api/agents")'),true);
  assert.equal(f.nodes.get('error').style.display,'none');
  console.log('PASS stale tasks discarded and removed UI endpoints not polled');
})().catch(error=>{console.error(error);process.exitCode=1;});
