// REQ-020. Exercise the inline page against a minimal DOM, never a live account.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const crypto = require("node:crypto");

const [html, script] = fs.readFileSync(path.join(__dirname, "../../workbench/web/page.py"), "utf8").split("<script>");
class Node {
  constructor(tag, text = "", value = "") {
    Object.assign(this, {tag, textContent:text, value, dataset:{}, style:{}, children:[],
      firstChild:{}, classList:{add() {}}, scrollTop:0, scrollHeight:0, clientHeight:0,
      selectionStart:0, selectionEnd:0});
  }
  append(...nodes) { this.children.push(...nodes); }
  select() {}
  focus() {}
  replaceChildren(...nodes) { this.children = nodes; }
  querySelectorAll(query) {
    return this.children.flatMap(child => [
      ...(query.split(",").includes(child.tag) ? [child] : []), ...child.querySelectorAll(query)]);
  }
  querySelector(query) { return this.querySelectorAll(query)[0]; }
  addEventListener(name, fn) { this["on" + name] = fn; }
  setAttribute(key, value) { this[key] = value; }
  showModal() { this.open = true; }
  close(value) { this.open = false; this.returnValue = value; this.onclose?.(); }
}

function browser(fetch) {
  const nodes = new Map(Array.from(html.matchAll(/<(\w+)[^>]*\bid="([^"]+)"[^>]*>/g),
    m => [m[2], Object.assign(new Node(m[1]), {hidden:/\shidden\b/.test(m[0]), disabled:/\sdisabled\b/.test(m[0])})]));
  const byId = id => nodes.get(id);
  const document = Object.assign(new Node("document"), {
    body:new Node("body"), createElement:tag=>new Node(tag), createTextNode:text=>new Node("text", text),
    getElementById:byId});
  const window = Object.assign(new Node("window"), {matchMedia:()=>({matches:false}), getSelection:()=>({rangeCount:0})});
  const context = vm.createContext({document,window,crypto,TextEncoder,Option:class extends Node {
    constructor(text, value) { super("option", text, value); }
  }, AbortController,setInterval() {},setTimeout,clearTimeout,
    fetch});
  const run = code => vm.runInContext(code,context);
  return {byId, document, context, run};
}
const messages = [];
const chat = {id:"api:" + "a".repeat(32), title:"文本", revision:1, count:0};
const current = {revision:"one", members:["codex","grok"], collaboration:["codex","grok"],
  files:{codex:"write", grok:"read"}};
const previous = process.argv.includes("--history");
let challenge = false, creates = 0, reads = 0;
const {byId, document, context, run} = browser(async (url, init) => {
  const ok = body => ({ok:true, json:async()=>body});
  if (url === "/api/text-chat/list") return ok({chats:previous ? [chat] : [],storage:"test"});
  if (url === "/api/text-chat/create") { creates++; return ok({chat}); }
  if (url === "/api/text-chat/history") { reads++; return ok({chat,turns:[],more:false}); }
  assert.equal(url, "/api/messages");
  const body = JSON.parse(init.body);
  messages.push(body);
  if (challenge && !body.history_confirmation)
    return {status:409,ok:false,json:async()=>({history_confirmation:"confirm",added:["codex"]})};
  return require("./test_frontend.cjs").acceptedMessage(body);
});
const flush = () => new Promise(resolve => setImmediate(resolve));
const input = byId("message-input");
const send = byId("send-button");
const panel = byId("member-picker");
const submit = () => byId("composer").onsubmit({preventDefault() {}});
function type(text) {
  input.value = text;
  input.selectionStart = input.selectionEnd = text.length;
  run("updateComposer()");
}

async function check() {
  run(script.split("// WORKBENCH_STARTUP")[0].replace("__API_CHAT_ENABLED__","1"));
  run("refreshAll = async () => { for (const key of Object.keys(areas)) snapshots.set(key,{ok:true,data:{}}); }; refreshAll(); receiveRouting(rules); renderRecipients([],true,true,true)");
  document.onDOMContentLoaded();
  for (let i = 0; i < 2; i++) {
    run('receiveMembership({revision:"empty",members:[],collaboration:[],opening:true}); updateComposer()');
    await flush();
    assert.equal(run("selectedConversation"), "default");
    assert.equal(creates + reads, 0);
  }
  run('receiveMembership({revision:"empty",members:[],collaboration:[]}); updateComposer(); textChat.startupReady()');
  await flush();
  assert.equal(run("selectedConversation"),chat.id);
  assert.equal(creates, previous ? 0 : 1);
  assert.equal(panel.hidden,true);
  run('textChat.select("default"); updateComposer()');
  assert.equal(send.disabled,true);
  assert.match(byId("compose-hint").textContent,/Agent 管理/);
  context.current = current;
  run("renderRecipients([],true,false,true); receiveMembership(current); renderConversations([{conversation_id:'default',message_count:1}])");
  type("hello");
  assert.equal(send.disabled,false);
  await submit();
  assert.deepEqual(messages.pop().recipients,["codex","grok"]);
  for (const text of ["@missing", "@Codex @DeepSeek", "@所有 @Grok", "@Grok-build @not-here"]) {
    type(text);
    assert.equal(send.disabled,true,text);
    await submit();
    assert.equal(messages.length,0);
  }
  type("@OpenAI 请邀请\n@xAI");
  await submit();
  const entry = messages.pop();
  assert.deepEqual(entry.recipients,["codex"]);
  assert.deepEqual(entry.collaboration_scope,["codex","grok"]);
  type("read");
  assert.equal(panel.querySelector("select"), undefined);
  const mode = byId("room-mode");
  assert.equal(mode.value, "none", "legacy rooms start without tools");
  byId("shared-new").onclick();
  assert.equal(input.value,"");
  assert.equal(mode.value,"project");
  mode.value = "read";
  await mode.onchange({target:mode});
  // Shared history can only be offered after a first send has created the room.
  type("seed");
  const codex = panel.querySelectorAll("input")[0];
  codex.checked = false;
  codex.onchange();
  await submit();
  const seed = messages.pop();
  assert.equal(seed.room_title,"");
  assert.deepEqual(seed.recipients,["grok"]);
  run(`renderConversations([
    {conversation_id:"default", message_count:1},
    {conversation_id:selectedConversation,message_count:2,room_title:"",title_revision:1,room_mode:"read",room_revision:1}
  ]); updateComposer()`);
  type("read");
  const grok = panel.querySelectorAll("input")[1];
  grok.checked = false;
  grok.onchange();
  assert.equal(send.disabled,false);
  challenge = true;
  const first = submit();
  await flush();
  byId("shared-history").close("cancel");
  await first;
  const original = messages.pop();
  assert.equal(original.room_mode,"read");
  assert.equal(original.room_title,undefined);
  assert.equal(original.files_mode,undefined);
  assert.equal(input.value,"read");
  const retry = submit();
  await flush();
  byId("shared-history").close("allow");
  await retry;
  assert.equal(messages.length,2);
  assert.deepEqual(messages.pop(),{...original,history_confirmation:"confirm"});
  assert.deepEqual(messages.pop(),original);
  assert.equal(mode.value,"read");
  assert.deepEqual(panel.querySelectorAll("input").map(x=>x.checked),[true,true]);
  type("preserve");
  context.current = {...current,revision:"new"};
  run("receiveMembership(current); updateComposer()");
  assert.equal(send.disabled,true);
  panel.querySelector("button").onclick();
  assert.equal(send.disabled,false);
  const next = submit();
  await flush();
  byId("shared-history").close("blank");
  await next;
  assert.equal(input.value, "preserve");
  assert.equal(messages.length,1);
  assert.match(run("selectedConversation"), /^shared-/);
  assert.equal(mode.value,"read");
  assert.equal(run("hasUnsentShared()"), true);
  assert.equal(run("pendingRooms.size"), 1);
  console.log("PASS zero-member startup, roster changes, shared room limits, history and idempotency");
}
// Start each race on a fresh page. Delay only the specified local response.
async function startupRace(stage, action) {
  let release, exists = stage === "existing", failOnce = action === "early-error";
  const gate = new Promise(resolve => { release = resolve; });
  const titles = [], unexpected = [];
  const duringRecovery = action.startsWith("recover-");
  let waitingFor = "";
  const {byId, run, document} = browser(async (url, init) => {
    const ok = body => ({ok:true, json:async()=>body});
    if (url === "/api/text-chat/list") {
      if (failOnce) {
        failOnce = false;
        throw new Error("first list failed");
      }
      if (stage === "list") await gate;
      if (exists && duringRecovery) {
        waitingFor = "list";
        await gate;
        if (action === "recover-fail") throw new Error("list lost");
      }
      return ok({chats:exists ? [chat] : [], storage:"test"});
    }
    if (url === "/api/text-chat/create") {
      titles.push(JSON.parse(init.body).title);
      exists = true;
      if (stage === "create" && action !== "late" && !duringRecovery) await gate;
      if (action === "lost" || duringRecovery) throw new Error("response lost");
      return ok({chat});
    }
    if (url === "/api/text-chat/history") {
      if (action === "bad-history") throw new Error("unreadable");
      if (action === "late") {
        waitingFor = "history";
        await gate;
      }
      if (action === "wrong") return ok({chat:{...chat, id:"other"}, turns:[]});
      return ok({chat, turns:[], more:false});
    }
    unexpected.push(url);
    throw new Error(url);
  });
  run(script.split("// WORKBENCH_STARTUP")[0].replace("__API_CHAT_ENABLED__","1"));
  run("refreshAll = async () => { for (const key of Object.keys(areas)) snapshots.set(key,{ok:true,data:{}}); }; refreshAll(); receiveRouting(rules); renderRecipients([],true,true,true)");
  document.onDOMContentLoaded();
  const opening = 'receiveMembership({revision:"one",members:[],collaboration:[],opening:true})';
  const roster = opening.replace("true","false");
  const ready = roster + "; textChat.startupReady()";
  const button = byId("api-new"), draft = byId("message-input");
  run(opening);
  assert.equal(byId("messages").hidden, true);
  assert.equal(byId("task-panel").hidden, true);
  if (action === "early-error") await run("textChat.refresh()");
  if (action === "shared-error") {
    run(roster);
    await flush();
    assert.deepEqual(titles, []);
    run("textChat.sharedFailed()");
  }
  if (stage !== "opening") run(ready);
  await flush();
  if (stage === "create" && !["bad-history","wrong"].includes(action)) {
    assert.equal(button.disabled, true);
    assert.match(button.textContent, /准备/);
    button.onclick();
    assert.ok(!byId("api-create").open);
  }
  if (action === "late") assert.equal(waitingFor, "history");
  if (duringRecovery) assert.equal(waitingFor, "list");
  if (action === "back" || action === "late" || duringRecovery) {
    run('renderConversations([{conversation_id:"default"},{conversation_id:"other"}]); textChat.select("other"); textChat.select("default")');
  } else if (action === "ime") {
    draft.oncompositionstart();
  } else if (action === "clear") {
    for (const value of ["临时",""]) {
      draft.value = value;
      draft.oninput({});
    }
  } else if (action === "manual" || action === "cancel") {
    button.onclick();
    byId("api-title").value = "手动标题";
    if (action === "cancel") byId("api-cancel").onclick();
  } else if (action === "member") {
    run('receiveMembership({revision:"new",members:["codex"],collaboration:[]})');
  } else if (action === "poll") {
    await run("textChat.refresh()");
  }
  if (stage === "opening") run(ready);
  release();
  await flush();
  if (action === "manual") {
    assert.equal(byId("api-title").value, "手动标题");
    await byId("api-create-button").onclick();
  }
  const onApi = ["manual","poll"].includes(action);
  assert.equal(run("selectedConversation"), onApi ? chat.id : "default", stage + "/" + action);
  assert.equal(byId("messages").hidden, false);
  assert.equal(byId("task-panel").hidden, onApi);
  assert.ok(!button.disabled);
  if (["bad-history","wrong"].includes(action)) assert.equal(byId("api-startup").hidden, false);
  if (action === "lost") assert.match(byId("api-startup").textContent, /核对/);
  if (["poll","lost","recover-ok"].includes(action))
    assert.equal(byId("conversation").children.filter(c => c.value === chat.id).length,1);
  if (action === "recover-fail") {
    button.onclick();
    assert.equal(byId("api-create-button").disabled, true);
    assert.equal(byId("api-create-retry").hidden, false);
    await byId("api-create-button").onclick();
  }
  assert.deepEqual(titles, stage === "create" ? [""] : action === "manual" ? ["手动标题"] : []);
  assert.deepEqual(unexpected, []);
}

async function main() {
  await check();
  for (const stage of ["opening","list","create"]) {
    const extra = stage === "create" ? ["lost","poll","member","recover-ok","recover-fail"] : ["manual","cancel"];
    for (const action of ["back","ime","clear", ...extra]) await startupRace(stage, action);
  }
  for (const action of ["early-error","shared-error"]) await startupRace("opening",action);
  for (const stage of ["existing","create"]) {
    for (const action of ["bad-history","wrong","late"]) await startupRace(stage,action);
  }
  console.log("PASS explicit choice, IME, creation order, late poll, changed roster and lost response");
}
main().catch(error=>{console.error(error);process.exitCode=1;});
