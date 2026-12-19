// Run the fully assembled page with only local synthetic responses. No server, Git, or model.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {webcrypto} = require("node:crypto");
const path = require("node:path");
const {test} = require("node:test");
const vm = require("node:vm");

const [markup, script] = execFileSync("python", ["-I","-B","-c",
  "import sys; sys.path.insert(0, '.'); from workbench.web.page import PAGE; sys.stdout.buffer.write(PAGE.encode())"
], {cwd:path.resolve(__dirname,"../.."), encoding:"utf8"}).split("<script>");

class Element {
  constructor(tag) {
    Object.assign(this, {tagName:tag.toUpperCase(), value:"", textContent:"", children:[], style:{}, dataset:{}});
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(key, value) { this[key] = value; }
  removeAttribute(key) { delete this[key]; }
  addEventListener(key, fn) { this["on" + key] = fn; }
  removeEventListener(key, fn) { if (this["on" + key] === fn) delete this["on" + key]; }
  focus() { this.focused = true; }
  showModal() { this.open = true; }
  close() { this.open = false; }
}

const card = {actions:true, allowed_actions:["commit","push","pr"], version:"f".repeat(32), repo:"owner/repo"};
const detail = {repo:card.repo, branch:"feature/测试", head:"a".repeat(40),
  files:[{path:"<private>.txt",status:"modified"}, {path:"note.md",status:"new"},
         {path:"old.txt",status:"deleted"}, {path:"binary",status:"unsupported"}]};
const preview = {preview_id:"once", expires_in:300, summary:"目标与未选项\n<svg onload=alert(1)>\n" + "+ 中文\n".repeat(6000) + "最后一行"};
const pr = "https://github.com/owner/repo/pull/23";

function setup() {
  const nodes = new Map();
  for (const [tag, name, id] of markup.matchAll(/<(\w+)[^>]*\bid="([^"]+)"[^>]*>/g)) {
    const node = new Element(name);
    node.hidden = /\bhidden\b/.test(tag);
    nodes.set(id,node);
  }
  const document = Object.assign(new Element("document"), {
    getElementById:id => nodes.get(id), createElement:name => new Element(name)
  });
  const window = Object.assign(new Element("window"), {matchMedia:() => ({matches:false})});
  const calls = [], replies = [], timers = new Set();
  let clock = 0;
  const context = vm.createContext({document,window,crypto:webcrypto,AbortSignal,performance,
    Date:class extends Date { static now() { return clock; } },
    setInterval(fn) { timers.add(fn); return fn; }, clearInterval(fn) { timers.delete(fn); },
    async fetch(url, options) {
      calls.push({url, options, body:JSON.parse(options.body)});
      const reply = await replies.shift();
      if (!reply) throw Error("synthetic network failure");
      return {ok:!reply.error, status:reply.status, json:async () => reply};
    }
  });
  const run = code => vm.runInContext(code,context);
  run(script.split("// WORKBENCH_STARTUP")[0]);
  const el = name => nodes.get("delivery-" + name);
  const click = name => el(name).onclick();
  const show = run("showDelivery");
  const open = async (state = detail, overrides = {}) => {
    show({...card,...overrides});
    assert.equal(el("open").hidden,false);
    replies.push(state);
    await click("open");
    assert.equal(el("actions").open,true);
  };
  const type = (name,value) => { el(name).value = value; el("editor").oninput(); };
  const push = async (data = preview) => {
    click("tab-push");
    replies.push(data);
    await click("preview");
  };
  const actions = () => calls.map(x => x.url.split("/").at(-1));
  return {run,nodes,window,el,click,show,open,type,push,actions,calls,replies,timers,
    advance:ms => { clock += ms; }};
}

test("entry is separate from chat, opt-in and inert until opened", async () => {
  const {el,show,run,calls,open,click} = setup();
  assert.doesNotMatch(markup.match(/<form\b[\s\S]*?<\/form>/)[0], /delivery-(open|actions|preview|confirm)/);
  for (const tag of markup.matchAll(/<button [^>]*id="delivery-[^"]+"[^>]*>/g)) assert.match(tag[0],/type="button"/);
  assert.equal(el("open").hidden,true);
  for (const state of [null,{...card,actions:"true"},{...card,version:""},{...card,allowed_actions:[]}]) {
    show(state);
    assert.equal(el("open").hidden,true);
  }
  show(card);
  show(card);
  assert.equal(el("open").hidden,false);
  assert.equal(calls.length,0);
  run("selectedConversation='api:'+'a'.repeat(32); showDelivery(null)");
  assert.equal(el("open").hidden,true);
  run("selectedConversation='default'");
  await open(detail,{allowed_actions:["commit"]});
  assert.equal(el("tab-pr").hidden,true);
  assert.equal(el("tab-push").hidden,true);
  click("tab-push");
  assert.equal(el("commit").hidden,false);
  click("close");
  await open({...detail, files:[]},{allowed_actions:["push","pr"]});
  assert.equal(el("tab-commit").hidden,true);
  assert.equal(el("push").hidden,false);
  assert.equal(el("preview").disabled,false);
});

test("missing or malformed action policy fails closed and revokes a prior preview", async () => {
  const {el,click,show,open,push,replies,actions} = setup();
  const missing = {actions:true,version:card.version,repo:card.repo};
  show(missing);
  assert.equal(el("open").hidden,true);
  for (const allowed_actions of [null,false,"commit",{},[],["commit",null],["commit","merge"],
                                 ["push","push"],[["commit"]],["constructor"]]) {
    show({...card,allowed_actions});
    assert.equal(el("open").hidden,true);
    await click("open");
  }
  assert.deepEqual(actions(),[]);
  await open();
  await push();
  replies.push({ok:true});
  show(missing);
  assert.equal(el("actions").open,false);
  assert.equal(el("confirm").hidden,true);
  assert.equal(el("summary").textContent,"");
  assert.deepEqual(actions(),["inspect","preview","cancel"]);
});

test("full file selection and text-only review precede one exact confirmation", async () => {
  const {el,nodes,click,show,open,type,calls,replies,actions} = setup();
  nodes.get("message-input").value = "普通草稿";
  await open();
  const rows = el("files").children;
  assert.equal(rows.length,4);
  for (const row of rows) assert.equal(row.children[0].checked,false);
  assert.equal(rows[0].children[2].textContent,"<private>.txt");
  assert.equal(rows[3].children[0].disabled,true);
  assert.equal(rows[2].children[0].disabled,true);
  assert.match(rows[2].children[1].textContent,/删除.*不支持/);
  type("message","提交说明");
  assert.equal(el("preview").disabled,true);
  rows[0].children[0].checked = rows[1].children[0].checked = true;
  el("editor").oninput();
  assert.equal(el("preview").disabled,false);
  show({...card,snapshot:null});
  assert.equal(el("message").value,"提交说明");
  replies.push(preview);
  const request = click("preview");
  await click("preview");
  await request;
  assert.equal(el("editor").disabled,true);
  assert.equal(el("review").hidden,false);
  assert.equal(el("summary").textContent,preview.summary);
  assert.equal(el("summary").children.length,0);
  assert.equal(el("cancel").focused,true);
  let prevented = false;
  el("actions").onkeydown({target:el("confirm"), key:"Enter", preventDefault() { prevented = true; }});
  assert.equal(prevented,true);
  assert.deepEqual(actions(),["inspect","preview"]);
  replies.push({message:"提交已生成",status:"verified"});
  const write = click("confirm");
  await click("confirm");
  await write;
  assert.deepEqual(actions(),["inspect","preview","confirm"]);
  assert.equal(el("note").textContent,"提交已生成");
  assert.equal(el("continue").hidden,false);
  const {panel_id} = calls[0].body;
  assert.match(panel_id,/^[a-f0-9]{32}$/);
  const base = {conversation_id:"default",delivery_version:card.version,panel_id};
  assert.deepEqual(calls.map(x=>x.body),[base,
    {...base,action:"commit",paths:["<private>.txt","note.md"],message:"提交说明"},
    {...base,preview_id:"once"}]);
  for (const {url,options} of calls) {
    assert.match(url,/^\/api\/delivery\/actions\//);
    assert.equal(options.method,"POST");
    assert.equal(options.headers["X-Capability-Token"],"__CAPABILITY_TOKEN__");
    assert.equal(options.headers["Content-Type"],"application/json");
    assert.equal(options.redirect,"error");
  }
  click("close");
  assert.equal(nodes.get("message-input").value,"普通草稿");
  assert.equal(el("files").children.length,0);
  assert.equal(el("message").value,"");
});

test("blocking a local commit leaves push and PR available, never carries over another draft", async () => {
  const {el,click,open,type,push,calls,replies,actions} = setup();
  await open({...detail,blocked:"已有暂存"});
  assert.equal(el("blocked").textContent,"已有暂存");
  assert(el("files").children.every(row => row.children[0].disabled));
  await push();
  const base = calls[0].body;
  assert.deepEqual(calls[1].body,{...base,action:"push"});
  replies.push({ok:true});
  await click("cancel");
  assert.equal(el("summary").textContent,"");
  assert.equal(el("editor").disabled,false);
  assert.deepEqual(calls[2].body,{...base,preview_id:"once"});
  click("tab-pr");
  assert.equal(el("preview").disabled,true);
  type("title","标题");
  type("body","私有文案\n<script>prompt()</script>");
  replies.push({...preview,preview_id:"second"});
  await click("preview");
  assert.deepEqual(calls.at(-1).body,{...base,action:"pr",title:"标题",body:el("body").value});
  replies.push({message:"已创建 PR",status:"verified",url:pr});
  await click("confirm");
  assert.deepEqual(calls.at(-1).body,{...base,preview_id:"second"});
  assert.equal(el("link").hidden,false);
  assert.equal(el("link").href,pr);
  assert.deepEqual(actions(),["inspect","preview","cancel","preview","confirm"]);
});

test("confirmation needs an explicit verified status even on HTTP success", async () => {
  for (const status of [undefined, null, "other"]) {
    const {el,open,push,replies,click,actions} = setup();
    await open();
    await push();
    replies.push({message:"已推送",status});
    await click("confirm");
    assert.equal(el("note").className,"warning");
    assert.match(el("note").textContent,/核对/);
    assert.equal(el("reconcile").hidden,false);
    assert.deepEqual(actions(),["inspect","preview","confirm"]);
  }
});

test("existing PR suppresses confirmation, only registered PR links work", async () => {
  const {el,click,open,type,calls,replies} = setup();
  for (const url of [pr,pr + "?u=1",pr + "/files","javascript:alert(1)",pr.replace("repo","other"),
      pr.replace(".com",".com.bad"),pr.replace("https:","http:"),pr.replace("23","0")]) {
    await open();
    click("tab-pr");
    type("title","标题");
    replies.push({summary:"已有 PR",existing_url:url});
    await click("preview");
    assert.equal(el("link").hidden,url !== pr);
    assert.equal(el("link").href,url === pr ? pr : undefined);
    assert.equal(el("confirm").hidden,true);
    assert.equal(el("note").textContent,"已有 PR");
    await click("confirm");
    assert.equal(calls.at(-1).body.action,"pr");
    assert.equal(calls.at(-1).body.body,"");
    click("close");
  }
});

test("expired snapshots cannot be confirmed even if a background timer was suspended", async () => {
  const {el,click,open,push,replies,actions,timers,advance} = setup();
  await open();
  for (const timerRuns of [true,false]) {
    await push();
    assert.match(el("deadline").textContent,/300/);
    advance(300001);
    replies.push({ok:true});
    if (timerRuns) await [...timers][0]();
    else await click("confirm");
    assert.equal(timers.size,0);
    assert.match(el("note").textContent,/过期/);
    assert.equal(el("summary").textContent,"");
    assert.equal(el("confirm").hidden,true);
  }
  assert.deepEqual(actions(),["inspect","preview","cancel","preview","cancel"]);
});

test("closing, version change, switching rooms and late replies cannot revive a preview", async () => {
  const {el,open,show,push,calls,replies,actions,run,window,timers} = setup();
  await open();
  const delayed = Promise.withResolvers();
  const first = push(delayed.promise);
  run("selectedConversation='other'; showDelivery(null)");
  assert.equal(el("actions").open,false);
  await open({...detail,branch:"second",last_result:"已核实 234",last_status:"verified"});
  assert.match(el("last").textContent,/234/);
  replies.push({ok:true});
  delayed.resolve(preview);
  await first;
  assert.match(el("branch").textContent,/second/);
  assert.equal(el("summary").textContent,"");
  assert.notEqual(calls[0].body.panel_id,calls[2].body.panel_id);
  assert.deepEqual(calls[3].body,{...calls[0].body,preview_id:"once"});
  await push();
  replies.push({ok:true});
  show({...card,version:"new"});
  assert.equal(el("actions").open,false);
  assert.equal(timers.size,0);
  assert.equal(el("summary").textContent,"");
  await open();
  await push();
  replies.push({ok:true});
  window.onpagehide();
  assert.equal(el("actions").open,false);
  assert.equal(calls.at(-1).options.keepalive,true);
  assert.deepEqual(actions(),["inspect","preview","inspect","cancel","preview","cancel","inspect","preview","cancel"]);
});

test("an interrupted write or unresolved previous operation offers read-only reconciliation", async () => {
  const {el,open,click,push,actions,calls,replies} = setup();
  await open();
  await push();
  replies.push(null);
  await click("confirm");
  assert.equal(el("editor").hidden,true);
  assert.equal(el("reconcile").hidden,false);
  assert.match(el("note").textContent,/待核对/);
  replies.push({error:"仍无法判定",pending:true});
  await click("reconcile");
  assert.equal(el("reconcile").hidden,false);
  assert.deepEqual(calls.at(-1).body,calls[0].body);
  click("close");
  await open({pending:"上次推送尚未核实"});
  assert.equal(el("reconcile").hidden,false);
  assert.equal(el("preview").hidden,true);
  replies.push({message:"已核实",status:"verified"});
  await click("reconcile");
  assert.equal(el("note").textContent,"已核实");
  assert.equal(el("note").className,"success");
  assert.deepEqual(actions(),["inspect","preview","confirm","reconcile","inspect","reconcile"]);
});

test("failed chat polling preserves recovery, past results are not presented as fresh success", async () => {
  const {el,click,run,show,open,push,actions,replies} = setup();
  await open();
  await push();
  replies.push({error:"无法确认交付状态",status:503});
  await click("confirm");
  await run("getJson = async () => { throw Error('offline'); }; refreshRound(refreshVersion,selectedConversation)");
  assert.equal(el("open").hidden,true);
  assert.equal(el("actions").open,true);
  assert.equal(el("reconcile").hidden,false);
  show(card);
  replies.push({historical:true,status:"verified",message:"最近的已核实结果 #42，请核对版本。",url:pr});
  await click("reconcile");
  assert.match(el("note").textContent,/#42/);
  assert.match(el("note").textContent,/历史记录.*已核实/);
  assert.equal(el("note").className,"");
  assert.equal(el("link").href,pr);
  assert.deepEqual(actions(),["inspect","preview","confirm","reconcile"]);
});

test("a prior PR is linked only next to its own receipt for the registered repository", async () => {
  const {open,el,push,replies,click} = setup();
  const state = {...detail,last_result:"操作 #8",last_status:"verified",last_url:pr};
  await open(state);
  assert.equal(el("link").hidden,false);
  assert.equal(el("link").href,pr);
  assert.match(el("link").textContent,/#23/);
  assert.match(el("last").textContent,/历史记录.*已核实/);
  assert.equal(el("last").className,"");
  await push();
  assert.equal(el("last").hidden,true);
  assert.equal(el("link").href,undefined);
  replies.push({ok:true});
  await click("cancel");
  assert.equal(el("link").href,pr);
  for (const last_url of [pr + "#other",pr.replace("owner","another"),[pr],"javascript:alert(1)"]) {
    replies.push({...state,last_url});
    await click("reload");
    assert.equal(el("link").hidden,true);
    assert.equal(el("link").href,undefined);
  }
  replies.push({...state,last_result:""});
  await click("reload");
  assert.equal(el("last").hidden,true);
  assert.equal(el("link").href,undefined);
  replies.push({...state,repo:"owner/another"});
  await click("reload");
  assert.equal(el("last").textContent,"");
  assert.equal(el("link").href,undefined);
});

test("denied, observed and unclassified records never claim success on inspection or reconciliation", async () => {
  const {open,click,el,replies} = setup();
  for (const [status,label] of [["denied",/操作未成功/],["observed",/执行来源未确认/],
                                ["legacy",/未分类/],[undefined,/未分类/],["future",/未分类/]]) {
    await open({...detail,last_result:"操作 #9",last_status:status});
    assert.match(el("last").textContent,label);
    assert.match(el("last").textContent,/历史记录/);
    assert.equal(el("last").className,"warning");
    click("close");
    for (const historical of [true,false]) {
      await open({pending:"待核对"});
      replies.push({historical,status,message:"操作 #9",url:status==="observed" ? pr : undefined});
      await click("reconcile");
      assert.match(el("note").textContent,label);
      assert.equal(el("note").textContent.includes("历史记录"),historical);
      assert.equal(el("note").className,"warning");
      assert.equal(el("link").href,status==="observed" ? pr : undefined);
      click("close");
    }
  }
});

test("an in-flight stop is a request only, a late write cannot replace a newer result", async () => {
  const {el,click,open,push,actions,calls,replies} = setup();
  await open();
  await push();
  const first = Promise.withResolvers();
  replies.push(first.promise);
  const write = click("confirm");
  assert.equal(el("stop").hidden,false);
  assert.match(el("note").textContent,/不会撤回/);
  replies.push({ok:true,stopping:true});
  const stop = click("stop");
  await click("stop");
  await stop;
  assert.match(el("note").textContent,/仍可能生效/);
  assert.deepEqual(calls.at(-1).body,calls.at(-2).body);
  replies.push({message:"已核对",status:"verified"},detail);
  await click("reconcile");
  await click("continue");
  await push({...preview,preview_id:"next"});
  const second = Promise.withResolvers();
  replies.push(second.promise);
  const next = click("confirm");
  first.resolve({message:"过时结果"});
  await write;
  assert.doesNotMatch(el("note").textContent,/过时结果/);
  click("close");
  second.resolve({message:"已推送"});
  await next;
  assert.equal(el("note").textContent,"");
  assert.deepEqual(actions(),["inspect","preview","confirm","cancel","reconcile","inspect","preview","confirm"]);
});

test("a late stop reply, stale version and untrusted repository cannot produce a false success", async () => {
  const {el,click,open,push,replies,actions} = setup();
  await open({...detail,repo:"other/other"});
  assert.match(el("note").textContent,/不符/);
  assert.equal(el("editor").hidden,true);
  replies.push(detail);
  await click("continue");
  await push({error:"远端已推进"});
  assert.equal(el("editor").hidden,false);
  assert.match(el("note").textContent,/远端已推进/);
  await push();
  const delayed = Promise.withResolvers();
  replies.push({error:"预览已失效"},delayed.promise);
  const write = click("confirm");
  const stop = click("stop");
  await write;
  delayed.resolve({ok:true,stopping:true});
  await stop;
  assert.match(el("note").textContent,/已失效/);
  assert.equal(el("confirm").hidden,true);
  assert.deepEqual(actions(),["inspect","inspect","preview","preview","confirm","cancel"]);
});

test("selection uses the whole file limit, empty and invalid previews are rejected", async () => {
  const {el,type,open,click,replies} = setup();
  await open({...detail, files:Array.from({length:101},(_,i)=>({path:"p"+i,status:"new"}))});
  for (const row of el("files").children) row.children[0].checked = true;
  type("message","test");
  assert(el("preview").disabled);
  el("files").children[0].children[0].checked = false;
  el("editor").oninput();
  assert(!el("preview").disabled);
  replies.push({summary:"不完整"});
  await click("preview");
  assert.match(el("note").textContent,/有效预览/);
  assert.equal(el("confirm").hidden,true);
});

const checkOnly = {repo:card.repo, version:card.version, merge_check:true};
const result = {repo:card.repo, state:"open", number:23, branch:"feature/example", checked_at:"2026-12-19T10:00:00+08:00",
  head:"a".repeat(40), source:"a".repeat(40), base:"b".repeat(40), candidate:"c".repeat(40), run_id:456,
  rows:[{label:"Windows CI",state:"ok",detail:"运行与作业成功。"},
        {label:"独立检视",state:"unknown",detail:"<img src=x onerror=alert(1)>"}]};

test("checking alone has no write controls, extra parameters or background reads", async () => {
  const {el,show,click,calls,replies,actions} = setup();
  for (const state of [card, {...checkOnly,merge_check:"true"},null]) {
    show(state);
    assert.equal(el("check-open").hidden,true);
  }
  show(checkOnly);
  assert.equal(el("open").hidden,true);
  assert.equal(el("check-open").hidden,false);
  assert.equal(calls.length,0);
  replies.push(result);
  await click("check-open");
  show(checkOnly);
  assert.deepEqual(actions(),["check"]);
  assert.deepEqual(Object.keys(calls[0].body).sort(),["conversation_id","delivery_version","panel_id"]);
  for (const name of ["preview","confirm","editor","continue","review","last"]) assert.equal(el(name).hidden,true);
  assert.equal(el("link").href,pr);
  const facts = el("facts").children;
  assert.equal(facts[4].children[2].textContent,result.rows[1].detail);
  assert.equal(facts.at(-1).href,"https://github.com/owner/repo/actions/runs/456");
  replies.push({error:"无法核实"});
  await click("recheck");
  assert.deepEqual(actions(),["check","check"]);
  assert.equal(el("facts").children.length,0);
  assert.equal(el("link").hidden,true);
  assert.equal(el("recheck").hidden,false);
});

test("a previous CI target and its progress stay distinct from current versions", async () => {
  const {el,show,click,replies,actions} = setup();
  const old = "f".repeat(40);
  show(checkOnly);
  replies.push({...result,run_id:null,rows:[{label:"Windows CI · 运行 77 · 第 2 次",state:"block",
    detail:"关联的 main 为 " + old + "。运行排队中，不能沿用。"}]});
  await click("check-open");
  const facts = el("facts").children;
  assert.ok(facts[2].children[1].textContent.includes(result.base));
  assert.ok(!facts[2].children[1].textContent.includes(old));
  assert.match(facts[3].children[0].textContent,/运行 77 · 第 2 次/);
  assert.equal(facts[3].children[1].textContent,"未满足");
  assert.ok(facts[3].children[2].textContent.includes(old));
  assert.match(facts[3].children[2].textContent,/排队/);
  assert.equal(el("confirm").hidden,true);
  assert.deepEqual(actions(),["check"]);
});

test("switching the card discards late checks and keeps the next panel clean", async () => {
  const {el,show,click,replies,actions} = setup();
  show(checkOnly);
  let done;
  replies.push(new Promise(resolve => done=resolve));
  const request = click("check-open");
  await click("recheck");
  show({...checkOnly,version:"c".repeat(32)});
  assert.equal(el("actions").open,false);
  replies.push({...result,number:null,run_id:null,state:"none",rows:[]});
  await click("check-open");
  done(result);
  await request;
  assert.match(el("note").textContent,/未找到/);
  assert.equal(el("link").hidden,true);
  assert.deepEqual(actions(),["check","check"]);
});

test("write and read flags coexist without sharing a receipt or confirmation", async () => {
  const {el,open,show,click,replies,actions} = setup();
  const both = {...card,merge_check:true};
  await open({...detail,last_url:pr,last_result:"old",last_status:"verified"},both);
  assert.equal(el("last").hidden,false);
  click("close");
  replies.push({...result,number:9});
  await click("check-open");
  assert.equal(el("last").hidden,true);
  assert.equal(el("link").href,"https://github.com/owner/repo/pull/9");
  assert.deepEqual(actions(),["inspect","check"]);
  show(card);
  assert.equal(el("actions").open,false);
  assert.equal(el("facts").children.length,0);
});
