// Exercise the shipped script with an in-memory model. No HTTP server, browser profile or secrets.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const [html, script] = fs.readFileSync(path.join(__dirname, "../../workbench/web/page.py"), "utf8").split("<script>");

class Element {
  constructor(tag, text = "", value = "") {
    Object.assign(this, {tag, textContent:text, value, dataset:{}, style:{}, children:[],
      firstChild:{}, classList:{add() {}}, scrollTop:0, scrollHeight:0, clientHeight:0});
  }
  append(...nodes) { for (const node of nodes) { node.parent = this; this.children.push(node); } }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  replaceWith(node) { node.parent = this.parent; this.parent.children[this.parent.children.indexOf(this)] = node; }
  get childNodes() { return this.children; }
  descendants() { return this.children.flatMap(child => [child,...child.descendants()]); }
  querySelector(name) { return this.descendants().find(n => n.tag === name); }
  addEventListener(name, fn) { this["on" + name] = fn; }
  setAttribute(key, value) { this[key] = value; }
  showModal() { this.open = true; }
  close() { this.open = false; this.onclose?.(); }
}

const alpha = "api:" + "a".repeat(32), beta = "api:" + "b".repeat(32);
const chat = id => ({id, title:"测试", revision:1, count:1});
const flush = () => new Promise(resolve => setImmediate(resolve));

async function credentials(node, context, window) {
  const fetch = context.fetch, dialog = node("model-dialog"), key = node("api-key");
  const open = () => node("api-config").onclick(), disconnect = () => node("api-disconnect").onclick();
  const calls = [], a = "a".repeat(32), b = "b".repeat(32);
  let version = "", lost = false, unavailable = true, delay, release;
  const ok = value => ({ok:true, json:()=>value});
  const error = code => ({ok:false, json:()=>({code, error:code})});
  context.fetch = async (path, init) => {
    const action = path.split("/").at(-1), data = JSON.parse(init.body);
    calls.push([action,data]);
    if (action === "credentials") {
      if (delay) return new Promise(resolve => {release = () => resolve(ok({version:""}));});
      return unavailable ? error("vault") : ok({version});
    }
    if (action === "disconnect") return ok({});
    if (action !== "connect" && data.version !== version) return error("stale");
    if (action === "forget") {
      version = "";
      return ok({version});
    }
    if (action === "remember") {
      version = version ? b : a;
      if (lost) throw Error("lost reply");
    }
    return ok({version:action === "connect" ? undefined : version,connection:"temporary",models:{}});
  };
  await open();
  assert.equal(node("api-save-option").hidden,true);
  assert.match(node("api-vault").textContent,/临时连接/);
  key.value = "synthetic-temp";
  await node("api-connect").onclick();
  assert.deepEqual(calls.at(-1), ["connect",{key:"synthetic-temp"}]);
  unavailable = false;
  version = a;
  await open();
  assert.equal(node("api-connected").hidden,false);
  version = "";
  await disconnect();
  await flush();
  assert.equal(node("api-remember").checked,false);
  assert.equal(node("api-save-option").hidden,false);
  key.value = "synthetic-clear";
  node("api-remember").checked = true;
  dialog.close();
  assert.equal(key.value,"");
  assert.equal(node("api-remember").checked,false);
  await open();
  key.value = "synthetic-first";
  node("api-remember").checked = true;
  lost = true;
  const save = node("api-connect").onclick();
  assert.equal(key.value,"");
  await save;
  await flush();
  lost = false;
  assert.deepEqual(calls.slice(-2),[["remember",{key:"synthetic-first",version:""}],["credentials",{}]]);
  assert.equal(node("api-saved").hidden,false);
  assert.equal(node("api-save-option").hidden,true);
  delay = true;
  const old = open();
  delay = false;
  await open();
  release();
  await old;
  await node("api-reuse").onclick();
  assert.deepEqual(calls.at(-1),["reuse",{version:a}]);
  assert.equal(key.value,"");
  version = b;
  await open();
  assert.equal(node("api-authorize").hidden,false);
  assert.match(node("api-feedback").textContent,/请重新连接/);
  version = a;
  await open();
  window.confirm = () => false;
  key.value = "synthetic-next";
  const count = calls.length;
  await node("api-replace").onclick();
  await node("api-forget").onclick();
  assert.equal(calls.length,count);
  window.confirm = () => true;
  await node("api-replace").onclick();
  assert.deepEqual(calls.at(-1),["remember",{key:"synthetic-next",version:a}]);
  await disconnect();
  await flush();
  version = a;
  await node("api-forget").onclick();
  await flush();
  assert.deepEqual(calls.slice(-2),[["forget",{version:b}],["credentials",{}]]);
  assert.equal(version,a);
  await node("api-forget").onclick();
  assert.deepEqual(calls.at(-1),["forget",{version:a}]);
  assert.equal(node("api-saved").hidden,true);
  assert.equal(node("api-remember").checked,false);
  dialog.close();
  context.fetch = fetch;
}

function mount(fetch) {
  const nodes = new Map(Array.from(html.matchAll(/<(\w+)[^>]*\bid="([^"]+)"[^>]*>/g),
    m => [m[2], Object.assign(new Element(m[1]), {hidden:/\shidden\b/.test(m[0]), disabled:/\sdisabled\b/.test(m[0])})]));
  const node = id => nodes.get(id);
  const document = new Element("document");
  Object.assign(document, {body:new Element("body"), createElement:tag => new Element(tag),
    createTextNode:text => new Element("text", text), getElementById:node});
  const window = Object.assign(new Element("window"), {matchMedia:() => ({matches:false}),
    getSelection:() => ({rangeCount:0})});
  const timers = new Set();
  const context = vm.createContext({document,window,Option:class extends Element {
    constructor(text, value) { super("option",text,value); }
  }, AbortController,setInterval() {},
  setTimeout(fn, delay) { const timer = {fn,delay}; timers.add(timer); return timer; },
  clearTimeout(timer) { timers.delete(timer); }, fetch});
  const run = code => vm.runInContext(code,context);
  run(script.split("// WORKBENCH_STARTUP")[0].replace("__API_CHAT_ENABLED__","1"));
  document.onDOMContentLoaded();
  return {node, window, context, timers, run};
}

async function createDialog() {
  const calls = [], list = ["/api/text-chat/list", "POST", "{}"];
  let response = {ok:false,status:403,json:() => ({code:"preview_readonly",error:"只读"})};
  const fetch = async (path, init) => {
    calls.push([path, init?.method, init?.body]);
    if (!response) throw Error("offline");
    return response;
  };
  const preview = mount(fetch);
  await preview.run("textChat.refresh()");
  await preview.run("textChat.autoRefresh()");
  preview.node("api-new").onclick();
  await flush();
  assert.equal(preview.node("api-create").open,true);
  assert.match(preview.node("api-create-error").textContent,/隔离预览/);
  assert.equal(preview.node("api-create-retry").hidden,true);
  assert.equal(preview.node("api-create-button").disabled,true);
  assert.deepEqual(calls.splice(0),[list]);

  response = null;
  const {node,run} = mount(fetch);
  const retry = node("api-create-retry"), create = node("api-create-button");
  const error = node("api-create-error"), title = node("api-title");
  const recover = async () => {
    assert.equal(node("api-create").open,true);
    assert.equal(create.disabled,true);
    assert.equal(error.hidden,false);
    assert.match(error.textContent,/对话|列表|读取|工作台|本机|存储/);
    assert.match(error.textContent,/失败|无法|不可用|未收到|未能/);
    assert.doesNotMatch(error.textContent,/正在核对|隔离预览/);
    assert.equal(retry.hidden,false);
    assert.equal(retry.disabled,false);
    await run("textChat.autoRefresh()");
    assert.deepEqual(calls.splice(0),[list]);

    let release;
    response = new Promise(resolve => { release = resolve; });
    retry.onclick();
    const tick = run("textChat.autoRefresh()");
    assert.equal(create.disabled,true);
    assert.deepEqual(calls,[list]);
    release({ok:true,json:() => ({chats:[],storage:"测试目录"})});
    await tick;
    await flush();
    assert.deepEqual(calls.splice(0),[list]);
    assert.equal(node("api-create").open,true);
    assert.equal(title.value,"保留测试名称");
    assert.equal(error.textContent,"");
    assert.equal(retry.hidden,true);
    assert.equal(create.disabled,false);
  };
  node("api-new").onclick();
  title.value = "保留测试名称";
  await flush();
  await recover();
  response = {ok:false,status:503,json:() => ({code:"service",error:"本地对话暂不可用，请检查历史。"})};
  await run("textChat.refresh()");
  await recover();
}

async function exercise() {
  await createDialog();
  for (const scenario of ["idle", "running", "history-error", "history-timeout", "switch"]) {
    await retryWithDraft(scenario);
  }
  await invalidList();
  const previews = [], sends = [], statuses = [], turns = [], unexpected = [];
  const connection = "local-only";
  let offline = false;
  let release;
  const {node, window, context, timers, run} = mount(async (path,init) => {
    const ok = data => ({ok:true, json:() => data});
    if (path === "/api/conversations") return ok({conversations:[{conversation_id:"api:custom"}]});
    const input = JSON.parse(init.body);
    const action = path.replace("/api/text-chat/", "");
    if (offline && action === "list") throw Error("offline");
    if (!path.startsWith("/api/text-chat/") || !init.headers["X-Capability-Token"]) unexpected.push(path);
    if (["preview","send","status","detach"].includes(action) && init.headers["X-Chat-Connection"] !== connection) {
      unexpected.push("missing connection");
    }
    switch (action) {
      case "list": return ok({chats:[chat(alpha),chat(beta)],storage:"测试目录"});
      case "history": return ok({chat:chat(input.id),turns:input.id === alpha ? structuredClone(turns) : []});
      case "connect": return ok({connection,models:{"deepseek-flash":{levels:["off","low"],max_tokens:2048}}});
      case "preview": return new Promise(resolve => previews.push((confirm = true) => resolve(ok({
        ...input,confirm,rounds:1,omitted:0,max_tokens:2048,request_id:"request-" + input.draft,
        token:"preview-token",messages:[{role:"user",content:input.question}]}))));
      case "send": return new Promise((resolve,reject) => {
        sends.push(input);
        release = status => {
          if (status === "lost") return reject(new Error("simulated lost response"));
          turns.push({...input,status,seq:turns.length + 1,answer:status === "completed" ? "完成" : ""});
          resolve(ok({status}));
        };
      });
      case "status": return ok(await statuses.shift());
      case "detach": return ok({});
      default: unexpected.push(action); throw Error("unexpected request");
    }
  });
  await run("textChat.refresh()");
  const select = async id => {
    node("conversation").value = id;
    node("conversation").onchange();
    await flush();
  };
  const input = node("message-input");
  const type = value => {
    input.value = value;
    input.oninput({});
    const timer = [...timers].find(t => t.delay === 250);
    if (timer) { timers.delete(timer); timer.fn(); }
  };
  const submit = () => node("composer").onsubmit({preventDefault() {}});
  await select(alpha);
  assert.equal(node("status").textContent,"本机已连接");
  const lastUpdated = node("status").title;
  offline = true;
  await run("textChat.refresh()");
  assert.equal(node("status").textContent,"连接失败");
  assert.equal(node("status").title,lastUpdated);
  offline = false;
  await run("textChat.refresh()");
  assert.equal(node("status").textContent,"本机已连接");
  assert(node("conversation").children.some(x => x.value === "api:custom"));
  await credentials(node, context, window);
  node("api-key").value = "synthetic-test-only";
  const connect = node("api-connect").onclick();
  assert.equal(node("api-key").value,"");
  await connect;
  type("过期");
  type("@all <img> 仅文字");
  await submit();
  assert.equal(sends.length,0);
  previews[1]();
  await flush();
  previews[0]();
  await flush();
  assert.equal(run("getMentionContext()"),null);
  assert.equal(node("api-text").children.at(-1).textContent,input.value);
  await submit();
  assert(node("api-confirm").open);
  node("api-refuse").onclick();
  assert.equal(sends.length,0);
  await submit();
  node("api-accept").onclick();
  await submit();
  assert.equal(sends.length,1);
  assert.equal(sends[0].question,"@all <img> 仅文字");
  assert.equal(sends[0].confirmed,true);
  await select(beta);
  type("另一份草稿");
  statuses.push({seq:5,status:"completed",process:"过程文字",answer:"完成",usage:{total_tokens:9}});
  release("completed");
  await flush();
  assert.equal(input.value,"另一份草稿");
  await select(alpha);
  assert.equal(input.value,"");
  const process = node("messages").querySelector("details");
  assert.equal(process.open,false);
  assert.equal(process.children.at(-1).textContent,"过程文字");
  assert.match(node("api-usage").textContent,/9/);
  type("预览过期");
  previews.at(-1)(false);
  await flush();
  const size = previews.length;
  [...timers].find(t => t.delay === 115000).fn();
  assert.equal(previews.length, size);
  await submit();
  assert.equal(sends.length,1);
  for (const changed of [false,true]) {
    type("丢失回包");
    previews.at(-1)(false);
    await flush();
    let resolveStatus;
    statuses.push(new Promise(resolve => { resolveStatus = resolve; }));
    const send = submit();
    release("lost");
    await send;
    assert.match(node("api-notice").textContent,/正在核对/);
    if (changed) type("新草稿");
    resolveStatus({seq:1,status:"completed",answer:"已受理"});
    await flush();
    assert.equal(input.value,changed ? "新草稿" : "");
    assert.equal(node("api-notice").textContent,"");
  }
  assert.equal(sends.length,3);
  type("测试中断");
  previews.at(-1)(false);
  await flush();
  assert.equal(node("send-button").disabled,false);
  statuses.push({seq:3,status:"running",process:"当前进度"},
    {seq:2,status:"completed",answer:"迟到的旧消息"},
    {seq:4,status:"interrupted",code:"storage",answer:"未保存片段",reason:"写入失败"});
  const second = submit();
  release("running");
  await second;
  await flush();
  const tick = async () => {
    const timer = [...timers].find(t => t.delay === 200);
    timers.delete(timer);
    await timer.fn();
  };
  await tick();
  assert(node("messages").descendants().some(n => n.textContent === "当前进度"));
  assert(!node("messages").descendants().some(n => n.textContent === "迟到的旧消息"));
  await tick();
  assert.match(node("api-notice").textContent,/未能保存/);
  assert(node("messages").descendants().some(n => n.textContent === "未保存片段"));
  type("暂停发送");
  await submit();
  assert.equal(node("send-button").disabled,true);
  assert.equal(sends.length,4);
  window.onpagehide();
  assert.deepEqual(unexpected,[]);
  console.log("PASS API chat: read-only preview and list retry, credential lifecycle, lost/stale responses, previews, consent, switches, fast completion, storage interruption");
}
async function retryWithDraft(scenario) {
  const calls = [];
  let offline = false, recovering = false;
  const turn = {request_id:"existing-turn", seq:1, question:"另一条问题", status:"running"};
  const {node, run, timers} = mount(async (path, init) => {
    const action = path.split("/").at(-1);
    calls.push([action, init?.body]);
    const ok = data => ({ok:true, json:() => data});
    switch (action) {
      case "conversations": return ok({conversations:[]});
      case "list": return offline ? {ok:false,status:503,json:() => ({code:"service"})}
        : ok({chats:[chat(alpha),chat(beta)],storage:"测试目录"});
      case "history": {
        const {id} = JSON.parse(init.body);
        if (recovering && scenario === "history-timeout") {
          recovering = false;
          return new Promise((resolve, reject) => {
            init.signal.addEventListener("abort", () => reject(init.signal.reason));
          });
        }
        if (recovering && scenario === "history-error") {
          recovering = false;
          return {ok:false,status:503,json:() => ({code:"service"})};
        }
        const turns = recovering && scenario === "running" ? [{...turn}] : [];
        return ok({chat:chat(id),turns});
      }
      case "status":
        assert.equal(JSON.parse(init.body).request_id,turn.request_id);
        Object.assign(turn,{status:"completed",answer:"已完成"});
        return ok({...turn});
      case "connect": return ok({connection:"local-only",models:{"deepseek-flash":{levels:["off"],max_tokens:2048}}});
      case "preview": return ok({messages:[],rounds:0,omitted:0,max_tokens:2048});
      default: throw Error("unexpected request");
    }
  });
  const tick = async () => {
    for (const timer of [...timers]) if (timer.delay === 250) {
      timers.delete(timer);
      await timer.fn();
    }
  };
  await run("textChat.refresh()");
  node("conversation").value = alpha;
  node("conversation").onchange();
  await flush();
  node("api-key").value = "synthetic";
  await node("api-connect").onclick();
  node("message-input").value = "未发送的问题";
  node("message-input").oninput({});
  await tick();
  assert.equal(calls.at(-1)[0],"preview");
  offline = true;
  await run("textChat.refresh()");
  node("api-new").onclick();
  assert.match(node("api-notice").textContent,/暂停发送/);
  assert.equal(node("send-button").disabled,true);
  node("api-title").value = "待建对话";
  assert.equal(node("api-create-retry").hidden,false);
  offline = false;
  recovering = true;
  calls.length = 0;
  const retry = node("api-create-retry").onclick();
  if (scenario === "history-timeout") {
    await flush();
    const timeout = [...timers].find(t => t.delay === 20000);
    assert(timeout);
    timeout.fn();
  }
  await retry;
  await flush();
  const requests = ["conversations","list","history"];
  if (scenario === "running") requests.push("status","history");
  if (scenario === "history-error" || scenario === "history-timeout") {
    assert.match(node("api-notice").textContent,/暂停发送/);
    await run("textChat.autoRefresh()");
    requests.push("conversations","list","history");
  }
  await tick();
  assert.deepEqual(calls.map(([action]) => action),requests,scenario);
  assert.doesNotMatch(JSON.stringify(calls),/未发送的问题/);
  assert.equal(node("api-title").value,"待建对话");
  assert.equal(node("api-create-button").disabled,false);
  assert.equal(node("message-input").value,"未发送的问题");
  assert.equal(node("api-notice").textContent,"");
  assert.equal(node("api-connected").hidden,false);
  node("api-cancel").onclick();
  assert.equal(node("send-button").textContent,"更新预览");
  assert.equal(node("send-button").disabled,false);
  if (scenario === "switch") {
    const select = async id => {
      node("conversation").value = id;
      node("conversation").onchange();
      await flush();
      await tick();
    };
    await select(beta);
    node("message-input").value = "另一个会话";
    node("message-input").oninput({});
    await tick();
    assert.equal(calls.at(-1)[0],"preview");
    assert.match(calls.at(-1)[1],/另一个会话/);
    await select(alpha);
    assert.equal(node("message-input").value,"未发送的问题");
    assert.equal(calls.filter(([action]) => action === "preview").length,1);
    node("message-input").value += "已改";
    node("message-input").oninput({});
    await tick();
    assert.equal(calls.at(-1)[0],"preview");
    assert.match(calls.at(-1)[1],/未发送的问题已改/);
    return;
  }
  node("composer").onsubmit({preventDefault() {}});
  await tick();
  assert.equal(calls.at(-1)[0],"preview");
  assert.match(calls.at(-1)[1],/未发送的问题/);
}

async function invalidList() {
  const valid = {chats:[{...chat(alpha),latest_at:"2026-12-01T12:00:00Z"}],storage:"本机目录"};
  let result = {storage:"缺少列表"};
  const {node, run} = mount(async () => ({ok:true, json:() => result}));
  node("api-new").onclick();
  await flush();
  const retry = node("api-create-retry");
  assert.equal(retry.hidden,false);
  result = valid;
  await retry.onclick();
  assert.equal(node("api-create-button").disabled,false);
  for (const broken of [
    {storage:"故障目录"}, {...valid, chats:{}}, {...valid, storage:null}, {...valid, chats:[null]},
    {...valid, storage:"  "}, {...valid, chats:[chat([beta])]},
    {...valid, chats:[chat(beta),chat(beta)]}, {...valid, chats:[chat("default")]},
    ...[{count:-1},{count:0.5},{title:null},{revision:0.5},{revision:-1},{latest_at:{}}].map(change =>
      ({...valid, chats:[{...chat(beta),...change}]}))
  ]) {
    result = broken;
    await run("textChat.refresh()");
    assert.equal(retry.hidden,false);
    assert.equal(node("api-create-button").disabled,true);
    run("textChat.sharedList([{conversation_id:'shared'}])");
    const values = node("conversation").children.map(option => option.value);
    assert(values.includes("shared") && values.includes(alpha) && !values.includes(beta));
    result = valid;
    await retry.onclick();
    assert.equal(retry.hidden,true);
    assert.equal(node("api-create-button").disabled,false);
  }
  result = {...valid, chats:[chat(beta)]};
  await run("textChat.refresh()");
  const values = node("conversation").children.map(option => option.value);
  assert(values.includes(beta) && !values.includes(alpha));
}
exercise().catch(error => {console.error(error); process.exitCode = 1; });
