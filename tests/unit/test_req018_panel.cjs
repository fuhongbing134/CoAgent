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
  after(node) { this.nextElementSibling = node; }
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
  const context = vm.createContext({document,window,crypto:webcrypto,AbortSignal,AbortController,performance,
    Date:class extends Date { static now() { return clock; } },
    setInterval(fn, delay) {
      const timer = () => fn();
      timer.delay = delay;
      timers.add(timer);
      return timer;
    },
    clearInterval(timer) { timers.delete(timer); },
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
  for (const allowed_actions of [null,false,"commit",{},[],["commit",null],["commit","merge"],["branch"],["push","branch"],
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

const main = {...detail,branch:"main",files:[],can_create_branch:true};
const withBranch = {allowed_actions:["branch","commit","push","pr"]};

test("main keeps its details but never offers a write without both grants and a ready worktree", async () => {
  const {el,click,open,actions} = setup();
  for (const [policy,data,hint] of [
    [{}, {...main,can_create_branch:false}, /--delivery-actions=branch,commit,push,pr/],
    [{allowed_actions:["commit"]}, {...main,can_create_branch:false}, /--delivery-actions=branch,commit。/],
    [{}, main, /--delivery-actions/],
    [withBranch, {...main,can_create_branch:"true"}, /无法|未/],
    [withBranch, {...main,blocked:"已有暂存内容"}, /暂存/]
  ]) {
    await open(data,policy);
    assert.equal(el("target").textContent,card.repo);
    assert.equal(el("branch").textContent,"main");
    assert.equal(el("head").textContent,main.head);
    assert.match(el("branch-notice").textContent,hint);
    assert.equal(el("new-branch").disabled,true);
    assert.equal(el("branch-options").hidden,true);
    assert.equal(el("preview").disabled,true);
    assert.equal(el("tabs").hidden,true);
    for (const action of ["commit","push","pr"]) {
      click("tab-" + action);
      assert.equal(el(action).hidden,true);
    }
    await click("preview");
    click("close");
  }
  assert.deepEqual(actions(),["inspect","inspect","inspect","inspect","inspect"]);
});

test("the default name uses panel open time, survives reload and cancellation, and resets on a new panel", async () => {
  const {el,click,open,type,advance,replies,calls,actions} = setup();
  advance(new Date(2026,11,31,23,59,59).getTime());
  const delayed = Promise.withResolvers();
  const loading = open(delayed.promise,withBranch);
  advance(2000);
  delayed.resolve(main);
  await loading;
  assert.match(el("workspace").textContent,/干净/);
  assert.equal(el("branch-options").hidden,true);
  assert.equal(el("new-branch").value,"feat/20261231-235959");
  type("new-branch"," ");
  assert.equal(el("preview").disabled,true);
  type("new-branch","fix/custom-name");
  replies.push(main, {error:"分支已存在"},preview,{ok:true});
  await click("reload");
  assert.equal(el("new-branch").value,"fix/custom-name");
  await click("preview");
  assert.match(el("note").textContent,/已存在/);
  assert.equal(el("confirm").hidden,true);
  type("new-branch","fix/updated");
  await click("preview");
  assert.deepEqual(calls.at(-1).body,{...calls[0].body,action:"branch",name:"fix/updated",head:main.head});
  assert.equal(el("summary").textContent,preview.summary);
  assert.match(el("confirm").textContent,/创建并切换/);
  await click("cancel");
  assert.equal(el("new-branch").value,"fix/updated");
  click("close");
  await open(main,withBranch);
  assert.equal(el("new-branch").value,"feat/20270101-000001");
  assert.deepEqual(actions(),["inspect","inspect","preview","preview","cancel","inspect"]);
});

test("one confirmed branch action retains changes and reopens normal delivery with its receipt", async () => {
  const {el,open,click,type,replies,calls,actions} = setup();
  const files = detail.files.slice(0,2);
  await open({...main,files},withBranch);
  assert.match(el("workspace").textContent,/2/);
  assert.match(el("branch-notice").textContent,/保留/);
  assert.equal(el("branch-options").hidden,false);
  assert.equal(el("branch-keep").checked,true);
  assert.equal(el("branch-backup").checked,false);
  assert.equal(el("commit").hidden,true);
  type("new-branch","feat/clock");
  const message = "已切换至 feat/clock";
  replies.push(preview,{status:"verified",message},
    {...detail,branch:"feat/clock",files,last_result:message,last_status:"verified"});
  await click("preview");
  const write = click("confirm");
  await click("confirm");
  await write;
  assert.deepEqual(actions(),["inspect","preview","confirm","inspect"]);
  assert.equal(Object.hasOwn(calls[1].body,"mode"),false);
  assert.deepEqual(calls[2].body,{...calls[0].body,preview_id:"once"});
  assert.equal(el("note").textContent,message);
  assert.equal(el("note").className,"success");
  assert.equal(el("last").hidden,true);
  assert.equal(el("branch").textContent,"feat/clock");
  assert.equal(el("create").hidden,true);
  assert.equal(el("branch-options").hidden,true);
  assert.equal(el("tabs").hidden,false);
  assert.equal(el("commit").hidden,false);
  assert.equal(el("files").children.length,2);
  assert.equal(el("preview").disabled,true);
  click("tab-push");
  assert.equal(el("push").hidden,false);
});

const changedMain = {...main,files:detail.files.slice(0,3)};
const backupId = "1e".repeat(16);
const backupCommand = 'git apply --check --whitespace=nowarn "$env:LOCALAPPDATA\\CoAgent-Delivery\\branch-backups\\' +
  backupId + '\\changes.patch"';

function chooseBackup(el) {
  el("branch-keep").checked = false;
  el("branch-backup").checked = true;
  el("editor").oninput();
}

test("backup requires a separate choice, previews names as text and shows only a check command", async () => {
  const {el,open,click,type,replies,calls,actions} = setup();
  await open(changedMain,withBranch);
  const displayed = el("branch-files").children.map(li => li.children.map(child => child.textContent));
  assert.deepEqual(displayed,[["修改","<private>.txt"],["新增","note.md"],["删除","old.txt"]]);
  type("new-branch","feat/backup");
  chooseBackup(el);
  assert.match(el("preview").textContent,/备份后清理/);
  replies.push(preview,{status:"verified",message:"已备份",backup_id:backupId},
    {...detail,branch:"feat/backup",files:[]});
  await click("preview");
  assert.equal(el("backup").hidden,true);
  assert.deepEqual(calls[1].body,{...calls[0].body,action:"branch",name:"feat/backup",head:main.head,mode:"backup"});
  assert.match(el("confirm").textContent,/确认备份后清理并创建/);
  await click("confirm");
  assert.deepEqual(calls[2].body,{...calls[0].body,preview_id:"once"});
  assert.equal(el("backup").hidden,false);
  assert.equal(el("backup-check").value,backupCommand);
  assert.match(markup,/<textarea\b[^>]*id="delivery-backup-check"[^>]*\breadonly\b/);
  assert.equal(el("branch-backup").checked,false);
  assert.deepEqual(actions(),["inspect","preview","confirm","inspect"]);
});

test("cancel, refresh, disabled state and panel replacement always return to keeping files", async () => {
  const {el,open,click,replies,calls} = setup();
  await open(changedMain,withBranch);
  chooseBackup(el);
  replies.push(preview,{ok:true},changedMain,{...changedMain,blocked:"已暂存"},changedMain,preview);
  await click("preview");
  await click("cancel");
  assert.equal(el("branch-backup").checked,false);
  assert.doesNotMatch(el("preview").textContent,/清理/);
  chooseBackup(el);
  await click("reload");
  assert.equal(el("branch-backup").checked,false);
  chooseBackup(el);
  await click("reload");
  assert.equal(el("branch-options").hidden,true);
  assert.equal(el("branch-backup").checked,false);
  await click("reload");
  await click("preview");
  assert.equal(Object.hasOwn(calls.at(-1).body,"mode"),false);
  replies.push({ok:true});
  await click("cancel");
  chooseBackup(el);
  click("close");
  await open(changedMain,withBranch);
  assert.equal(el("branch-keep").checked,true);
  assert.equal(el("branch-backup").checked,false);
});

test("backup instructions follow only the matching receipt and strictly validate the identifier", async () => {
  const {el,open,click,replies} = setup();
  await open({...detail,backup_id:backupId},withBranch);
  assert.equal(el("backup-check").value,backupCommand);
  for (const backup_id of [undefined,[backupId],backupId.toUpperCase(),backupId.slice(1),backupId + "\n",
                         '"; echo bad; #', "../" + backupId]) {
    replies.push({...detail,backup_id});
    await click("reload");
    assert.equal(el("backup").hidden,true);
    assert.equal(el("backup-check").value,"");
  }
  click("close");
  await open({...main,pending:"请核对",backup_id:backupId},withBranch);
  assert.equal(el("backup-check").value,backupCommand);
  replies.push({status:"observed",message:"待核对",backup_id:backupId});
  await click("reconcile");
  assert.equal(el("backup-check").value,backupCommand);
  click("close");
  assert.equal(el("backup-check").value,"");
  await open(changedMain,withBranch);
  chooseBackup(el);
  replies.push(preview,{error:"请检查",pending:true,backup_id:backupId});
  await click("preview");
  await click("confirm");
  assert.equal(el("reconcile").hidden,false);
  assert.equal(el("backup-check").value,backupCommand);
});

test("an ambiguous branch confirmation only permits reconciliation, no automatic retry", async () => {
  const {el,open,click,replies,actions} = setup();
  await open(main,withBranch);
  replies.push(preview,undefined,{status:"observed",message:"查到新分支"});
  await click("preview");
  await click("confirm");
  assert.equal(el("reconcile").hidden,false);
  await click("confirm");
  await click("reconcile");
  assert.match(el("note").textContent,/执行来源未确认/);
  assert.deepEqual(actions(),["inspect","preview","confirm","reconcile"]);
});

test("a failed or changed read after switching keeps the receipt separate from current state", async () => {
  for (const state of [undefined, main, {...detail,branch:"feat/clock",head:"b".repeat(40)}]) {
    const {el,open,click,type,replies,actions} = setup();
    await open(main,withBranch);
    type("new-branch","feat/clock");
    replies.push(preview,{status:"verified",message:"已切换至 feat/clock"},state);
    await click("preview");
    await click("confirm");
    assert.equal(el("note").className,"warning");
    assert.match(el("note").textContent,/已切换至 feat\/clock/);
    assert.equal(el("editor").hidden,true);
    assert.equal(el("continue").hidden,false);
    assert.deepEqual(actions(),["inspect","preview","confirm","inspect"]);
  }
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

const b1 = {...card, merge_check:true, b1:true};
const plan = {plan_id:"e".repeat(32), number:23, account:"user", root:"C:/example", visibility:"private",
  branch:result.branch, source:result.source, base:result.base, files:["workbench/<one>.py","workbench/two.py"],
  review_files:["workbench/<one>.py","workbench/two.py","README.md"], reason:""};
const task = {task_id:"b".repeat(32), number:23, revision:1, phase:"waiting", rounds:0,
  message:"等待 Windows 检查", deadline:1800, notice:false, paths:plan.files.slice(0,1)};
const review = {...task, revision:2, phase:"review", notice:true, run_id:456, rounds:1,
  message:"请独立复核累计变化", diff:"<svg onload=alert(1)>\n+ 此为累计差异"};
const apply = {...review, revision:3, phase:"apply", message:"请决定是否应用", diff:"- 旧\n+ 新"};
const flush = () => new Promise(resolve => setImmediate(resolve));
function interval(timers) {
  assert.equal(timers.size,1);
  return [...timers][0].delay;
}

async function watch(initial = {}, overrides = {}) {
  const s = setup();
  s.replies.push(initial);
  s.show({...b1,...overrides});
  await flush();
  const reply = (name,value) => { s.replies.push(value); return s.click("watch-" + name); };
  const tick = async value => {
    assert.equal(s.timers.size,1);
    s.replies.push(value);
    await [...s.timers][0]();
  };
  const check = async (data = result) => { s.replies.push(data); await s.click("check-open"); };
  return {...s,reply,tick,check,w:name=>s.el("watch-" + name)};
}

test("idle B1 history waits for branch operations, then resumes on the next tick", async () => {
  const s = await watch({},withBranch);
  async function pending(name, data) {
    let finish;
    s.replies.push(new Promise(resolve => { finish = resolve; }));
    const result = s.click(name);
    const before = s.calls.length;
    await [...s.timers].find(timer => timer.delay === 15000)();
    assert.equal(s.calls.length,before);
    finish(data);
    await result;
  }
  await pending("open",main);
  await pending("preview",preview);
  await pending("confirm",{error:"未执行"});
  await s.tick({});
  assert.deepEqual(s.actions(),["watch-status","inspect","preview","confirm","watch-status"]);
  assert(s.w("bar").hidden);
});

test("B1 needs the explicit flag. The optional local status call and pinned PR check never start repair", async () => {
  const {show,el,calls} = setup();
  for (const state of [card,{...card,b1:true},{...b1,b1:1},{...b1,b1:"true"},null]) {
    show(state);
    assert(el("watch-bar").hidden && el("watch-entry").hidden);
  }
  assert.equal(calls.length,0);
  const s = await watch();
  s.show(b1);
  assert(s.w("bar").hidden);
  assert.equal(interval(s.timers),15000);
  await s.check();
  assert.match(s.el("recheck").textContent,/当前分支/);
  assert.match(s.w("pin").textContent,/#23/);
  assert(!s.w("entry").hidden);
  assert(!s.w("plan").hidden);
  await s.reply("pin",{number:24,message:"意外的新 PR"});
  assert.match(s.w("result").textContent,/无法核实/);
  const {body} = s.calls[1];
  assert.deepEqual(s.calls[2].body,{...body,number:23});
  await s.reply("pin",{number:23,message:"已合入，内容一致性未知"});
  assert.match(s.w("result").textContent,/#23.*一致性未知/);
  const delayed = Promise.withResolvers();
  const pending = s.reply("pin",delayed.promise);
  await s.click("watch-pin");
  s.replies.push({...result,state:"closed",number:24});
  await s.click("recheck");
  delayed.resolve({number:23,message:"旧查询"});
  await pending;
  assert(s.w("result").hidden && s.w("plan").hidden);
  assert.match(s.w("pin").textContent,/#24/);
  await s.click("watch-plan");
  assert.deepEqual(s.actions(),["watch-status","check","watch-pin","watch-pin","watch-pin","check"]);
});

test("unsafe or stale plans cannot authorize repair, even after a late reply", async () => {
  const s = await watch();
  for (const invalid of [{number:25},{source:"a"},{branch:"moved"},{account:null},{files:[]},
                          {review_files:[]},{review_files:["other"]},{files:[{}]},{plan_id:"invalid"}]) {
    await s.check();
    await s.reply("plan",{...plan,...invalid,reason:"超出范围"});
    assert(s.w("form").hidden && s.w("start").disabled);
    if (invalid.files?.length === 0) assert.match(s.el("note").textContent,/超出范围/);
    await s.click("watch-start");
    await s.click("close");
  }
  await s.check();
  const delayed = Promise.withResolvers();
  const pending = s.reply("plan",delayed.promise);
  s.show({...b1,b1:false});
  delayed.resolve(plan);
  await pending;
  assert(!s.el("actions").open);
  assert.equal(s.w("files").children.length,0);
  assert(!s.actions().includes("watch-start"));
});

test("the user must opt into file access, Grok review and writeback separately. Start is single-use", async () => {
  for (const reviewer of ["human","grok"]) {
    const {el,check,reply,w,click,calls,actions,timers,show} = await watch();
    await check();
    await reply("plan",plan);
    const context = calls[1].body;
    assert.deepEqual(calls[2].body,{...context,number:23});
    assert.match(w("target").textContent,/user.*private.*example/);
    assert.equal(w("review-files").textContent,plan.review_files.join("\n"));
    const files = w("files").children;
    assert.equal(files[0].children[1].textContent,plan.files[0]);
    assert(files.every(row => !row.children[0].checked));
    assert(!w("writeback").checked && !w("allow").checked);
    files[0].children[0].checked = true;
    w("form").oninput();
    await click("watch-start");
    assert(w("start").disabled);
    w("allow").checked = true;
    w("reviewer").value = reviewer;
    if (reviewer === "grok") {
      w("form").oninput();
      assert(w("start").disabled && !w("share").hidden);
      await click("watch-start");
      w("grok").checked = true;
      w("writeback").checked = true;
    }
    w("form").oninput();
    assert(!w("start").disabled);
    const started = reply("start",task);
    await click("watch-start");
    await started;
    assert.deepEqual(calls[3].body,{...context,plan_id:plan.plan_id,paths:task.paths,reviewer,writeback:reviewer==="grok"});
    assert.match(w("progress").textContent,/#23.*0\/3/);
    assert.match(w("range").textContent,/截止/);
    assert.equal(el("link").href,pr);
    assert(!w("task").hidden && w("form").hidden && el("editor").hidden);
    assert.equal(w("review-files").textContent,"");
    await click("close");
    show(b1);
    assert(!w("bar").hidden && !w("halt").hidden);
    assert.equal(timers.size,1);
    assert.deepEqual(actions(),["watch-status","check","watch-plan","watch-start"]);
  }
});

test("restored reminders are tied to one task and revision. Review is independent and applying is a second action", async () => {
  const {w,reply,click,el,calls,actions,tick,timers,nodes} = await watch(task);
  nodes.get("message-input").value = "未发送的草稿";
  await tick(review);
  assert.equal(w("open").className,"notice");
  assert.match(w("open").textContent,/#23.*独立复核/);
  assert.equal(w("diff").textContent,"");
  await reply("open",{...review,notice:false});
  assert.equal(el("link").href,pr);
  assert.match(w("run").children[0].href,/actions\/runs\/456$/);
  assert.equal(w("diff").textContent,review.diff);
  assert.equal(w("diff").children.length,0);
  assert(w("approve").disabled && w("apply").hidden);
  await click("watch-approve");
  await click("watch-apply");
  assert.equal(calls.length,3);
  w("independent").checked = true;
  w("independent").oninput();
  await tick(review);
  assert.equal(w("open").className,"");
  assert(w("independent").checked && !w("approve").disabled);
  const approved = reply("approve",apply);
  await click("watch-approve");
  await approved;
  assert.equal(w("diff").textContent,apply.diff);
  assert(!w("independent").checked && w("approve").hidden && !w("apply").hidden);
  assert.equal(calls.at(-1).body.revision,review.revision);
  const written = reply("apply",{...apply,revision:4,phase:"commit",message:"仅写入原目录"});
  await click("watch-apply");
  await written;
  const {panel_id} = calls[4].body;
  const base = {panel_id,conversation_id:"default",delivery_version:b1.version,task_id:task.task_id};
  assert.deepEqual(calls[5].body,{...base,revision:3});
  assert(w("apply").hidden && !w("deliver").hidden && el("confirm").hidden);
  assert.match(w("next").textContent,/取消提交会留下本地修改/);
  await reply("result-button",{number:23,message:"仍开放"});
  assert.deepEqual(calls[6].body,{...base,revision:4});
  assert.match(w("result").textContent,/#23.*仍开放/);
  await click("close");
  assert.equal(w("diff").textContent,"");
  assert.equal(w("result").textContent,"");
  assert.equal(nodes.get("message-input").value,"未发送的草稿");
  assert.equal(timers.size,1);
  assert.deepEqual(actions(),["watch-status","watch-status","watch-status","watch-status","watch-approve","watch-apply","watch-result"]);
});

test("a changed review resets the declaration. Missing diffs cannot be approved or applied", async () => {
  const {w,click,tick,reply,timers,actions,el} = await watch(review);
  await reply("open",review);
  w("independent").checked = true;
  w("independent").oninput();
  await tick({...review,revision:3,diff:"+ 新候选"});
  assert(w("approve").disabled && !w("independent").checked);
  for (const data of [{...review,revision:4},{...apply,revision:5}]) {
    await tick({...data,diff:""});
    await click("watch-apply");
    await click("watch-approve");
    assert(w("approve").hidden && w("apply").hidden);
    assert.match(w("next").textContent,/缺少完整差异/);
  }
  await reply("reject",{...task,revision:6,phase:"stopped",message:"已拒绝"});
  assert.equal(interval(timers),15000);
  assert(w("halt").hidden && w("stop").hidden);
  assert.match(el("note").textContent,/已拒绝/);
  assert.deepEqual(actions().filter(name => name !== "watch-status"),["watch-reject"]);
});

test("the handoff opens the regular editor without selecting extra files, previewing, confirming or pushing", async () => {
  for (const phase of ["commit","push"]) {
    const state = {...task,phase};
    const {w,reply,el,click,actions,replies} = await watch(state);
    await reply("open",state);
    if (phase === "push") assert.match(w("next").textContent,/取消推送会保留本地提交/);
    await reply("deliver",detail);
    assert(!el("editor").hidden && !el(phase).hidden);
    assert(el("files").children.every(row => !row.children[0].checked));
    assert(el("confirm").hidden);
    assert.deepEqual(actions(),["watch-status","watch-status","inspect"]);
    if (phase === "push") {
      replies.push(preview,{ok:true});
      await click("preview");
      assert(!el("confirm").hidden);
      await click("close");
      assert.deepEqual(actions().slice(3),["preview","cancel"]);
    }
  }
});

test("a single stop supersedes a delayed poll, survives panel closure and never retries a write", async () => {
  const {w,reply,click,tick,calls,actions,timers,show,el} = await watch(task);
  const delayed = Promise.withResolvers();
  const old = tick(delayed.promise);
  const stopping = reply("halt",{...task,revision:2,phase:"stopped",notice:true});
  await click("watch-halt");
  await stopping;
  delayed.resolve(review);
  await old;
  show(b1);
  assert.equal(interval(timers),15000);
  assert(w("halt").hidden);
  assert.match(w("open").textContent,/已停止/);
  assert.deepEqual(calls[2].body,{...calls[0].body,task_id:task.task_id,revision:task.revision});
  assert.deepEqual(actions(),["watch-status","watch-status","watch-stop"]);
  await reply("open",{...task,revision:2,phase:"stopped"});
  assert(w("stop").hidden && el("confirm").hidden);
});

test("lost mutation replies keep only read-only recovery, and switching rooms discards delayed responses", async () => {
  const {click,reply,w,run,el,actions,timers} = await watch(apply);
  await reply("open",apply);
  await reply("apply",null);
  assert.match(el("note").textContent,/勿重复操作/);
  assert(w("apply").hidden && w("deliver").hidden);
  await click("watch-apply");
  const delayed = Promise.withResolvers();
  const reading = reply("refresh",delayed.promise);
  run("selectedConversation='other'; showDelivery(null)");
  delayed.resolve({...apply,revision:4,phase:"done"});
  await reading;
  assert(w("bar").hidden && !el("actions").open);
  assert.equal(w("diff").textContent,"");
  assert.equal(timers.size,0);
  assert.deepEqual(actions(),["watch-status","watch-status","watch-apply","watch-status"]);
});

test("an old reminder cannot silently switch to a new task or grant permission to its candidate", async () => {
  const {el,w,reply,tick,click,actions} = await watch(review);
  const replacement = {...review,task_id:"0".repeat(32),number:24,diff:"a different candidate"};
  await reply("open",replacement);
  assert.match(el("note").textContent,/任务已变更/);
  assert.equal(el("link").href,undefined);
  await tick({...replacement,revision:3});
  assert.equal(w("diff").textContent,"");
  await click("watch-approve");
  assert(!w("independent").checked);
  await click("close");
  await reply("open",{...replacement,revision:3});
  assert.equal(w("diff").textContent,replacement.diff);
  assert.match(el("link").href,/\/24$/);
  assert(actions().every(action => action === "watch-status"));
});

test("B1 separates the push receipt from the last failure and clears stale details", async () => {
  assert.match(markup,/<details id="delivery-watch-history" hidden>\s*<summary>上一次失败原因<\/summary>/);
  const receipt = "操作 #3 已推送 " + "a".repeat(40) + "。";
  const pushed = {...task, rounds:1, message:"当前状态 · Windows 检查执行中。\n" + receipt,
    previous_diagnosis:"Python 编译错误 · <file> · 第 28 行。"};
  const {el,w,reply,tick,click,actions} = await watch(pushed);
  await reply("open",pushed);
  assert.equal(el("note").textContent,pushed.message);
  assert(!w("history").hidden && !w("history").open);
  assert.equal(w("diagnosis").textContent,pushed.previous_diagnosis);
  w("history").open = true;
  await tick({...pushed});
  assert(w("history").open);
  const passed = {...pushed, revision:2, phase:"done", message:"当前状态 · Windows 作业成功。\n" + receipt};
  await tick(passed);
  assert.equal(el("note").textContent,passed.message);
  assert(!w("history").hidden && !w("history").open);
  w("history").open = true;
  await tick({...passed,previous_diagnosis:undefined});
  assert(w("history").hidden && !w("history").open);
  assert.equal(w("diagnosis").textContent,"");
  await tick(passed);
  assert(!w("history").hidden);
  await click("close");
  assert(w("history").hidden);
  assert.equal(w("diagnosis").textContent,"");
  assert(actions().every(action => action === "watch-status"));
});

test("task stop, unknown results and completed records preserve the original PR without granting writes", async () => {
  for (const phase of ["unknown","done"]) {
    const {el,w,reply,actions,timers,calls,click} = await watch(task);
    await reply("open",task);
    const state = {...task,phase,revision:2,notice:true,message:phase};
    const stopping = reply("stop",state);
    await click("watch-stop");
    await stopping;
    assert.equal(interval(timers),15000);
    assert.equal(el("note").textContent,phase);
    assert.equal(el("link").href,pr);
    assert(w("stop").hidden && w("deliver").hidden && w("apply").hidden && w("approve").hidden);
    assert.equal(calls.at(-1).body.revision,1);
    if (phase === "unknown") assert.match(w("next").textContent,/核对原操作.*勿重复/);
    assert.deepEqual(actions(),["watch-status","watch-status","watch-stop"]);
  }
});

test("a task starts while the panel closes. The top bar restores it, but a previous room cannot alter the new bar", async () => {
  const {w,el,check,reply,click,timers,show,replies,actions} = await watch();
  await check();
  await reply("plan",plan);
  w("allow").checked = true;
  w("files").children[0].children[0].checked = true;
  const delayed = Promise.withResolvers();
  const pending = reply("start",delayed.promise);
  await click("close");
  delayed.resolve(task);
  await pending;
  assert(!w("bar").hidden && !el("actions").open);
  const old = Promise.withResolvers();
  const stopping = reply("halt",old.promise);
  replies.push({...task,number:25,task_id:"1".repeat(32)});
  show({...b1,version:"1".repeat(32)});
  await flush();
  old.resolve({...task,phase:"stopped"});
  await stopping;
  assert.equal(timers.size,1);
  assert(!w("open").disabled && !w("halt").disabled);
  assert.match(w("open").textContent,/#25/);
  assert.deepEqual(actions(),["watch-status","check","watch-plan","watch-start","watch-stop","watch-status"]);
});

test("an acknowledged decision stays single-use during the wait for the next worker revision", async () => {
  const {w,reply,tick,click,actions,el} = await watch(review);
  await reply("open",review);
  w("independent").checked = true;
  w("independent").oninput();
  await reply("approve",{...review,message:"已收到本次决定"});
  assert.match(w("progress").textContent,/核对决定中/);
  assert(w("approve").hidden && w("reject").hidden && !w("stop").hidden);
  await tick(review);
  await click("close");
  await reply("open",review);
  assert.match(el("note").textContent,/已收到本次决定/);
  await click("watch-approve");
  await tick(apply);
  assert(!w("apply").hidden);
  await reply("reject",{...apply,message:"正在停止"});
  await tick(apply);
  await click("watch-stop");
  await click("watch-apply");
  assert(w("halt").hidden && w("stop").hidden && w("reject").hidden && w("apply").hidden);
  assert.match(w("open").textContent,/正在停止/);
  await tick({...task,revision:4,phase:"stopped"});
  assert.match(w("open").textContent,/已停止/);
  assert.deepEqual(actions().filter(name => name !== "watch-status"),["watch-approve","watch-reject"]);
});

test("interrupted write-back review is text only and cannot be applied", async () => {
  const halted = {...task,phase:"stopped",retained:"<img src=unsafe>\\n+changed"};
  const {w,reply,actions} = await watch(halted);
  await reply("open",halted);
  assert.equal(w("diff").textContent,halted.retained);
  assert(w("apply").hidden && w("approve").hidden && w("deliver").hidden);
  assert.deepEqual(actions(),["watch-status","watch-status"]);
});

test("a lost start reply recovers after close, an idle second window can stop the same task", async () => {
  const first = await watch(), other = await watch();
  first.run("globalThis.AbortSignal = {timeout: milliseconds => ({milliseconds})}");
  await first.check();
  await first.reply("plan",plan);
  first.w("allow").checked = true;
  first.w("files").children[0].children[0].checked = true;
  await first.reply("start",null);
  assert.equal(first.calls.at(-1).options.signal.milliseconds,5000);
  assert.equal(first.calls.at(-2).options.signal.milliseconds,120000);
  assert.match(first.el("note").textContent,/勿重复操作/);
  await first.click("close");
  for (let i=0; i<5; i++) {
    first.show(b1);
    other.show(b1);
  }
  assert.equal(interval(first.timers),5000);
  assert.equal(interval(other.timers),15000);
  assert.deepEqual(first.actions(),["watch-status","check","watch-plan","watch-start"]);
  assert.deepEqual(other.actions(),["watch-status"]);
  await first.tick(review);
  const seen = {...review,notice:false};
  await other.tick(seen);
  for (const tab of [first,other]) {
    assert.equal(interval(tab.timers),5000);
    assert(!tab.w("bar").hidden && !tab.w("halt").hidden && !tab.el("actions").open);
    assert.match(tab.w("open").textContent,/#23.*独立复核/);
    assert.equal(tab.w("diff").textContent,"");
  }
  assert.equal(first.w("open").className,"notice");
  assert.equal(other.w("open").className,"");
  await first.reply("open",seen);
  assert.equal(first.el("link").href,pr);
  await first.click("close");
  await first.tick(review);
  assert.equal(first.w("open").className,"");
  const stopped = {...task,revision:3,phase:"stopped",message:"已停止",notice:true};
  await other.reply("halt",stopped);
  await first.tick({...stopped,notice:false});
  assert.equal(other.calls.at(-1).body.task_id,review.task_id);
  assert.equal(other.calls.at(-1).body.revision,review.revision);
  assert(first.w("halt").hidden && other.w("halt").hidden);
  assert.equal(other.w("open").className,"notice");
  assert.equal(first.w("open").className,"");
  assert.deepEqual(first.actions().slice(4),Array(4).fill("watch-status"));
  assert.deepEqual(other.actions(),["watch-status","watch-status","watch-stop"]);
});

test("idle and terminal probes recover from an unavailable first read and never overlap", async () => {
  const {tick,w,show,timers,actions} = await watch(null);
  const slow = Promise.withResolvers();
  const pending = tick(slow.promise);
  await [...timers][0]();
  assert.equal(actions().length,2);
  slow.resolve({});
  await pending;
  assert(w("bar").hidden);
  assert.equal(interval(timers),15000);
  await tick({...task,phase:"done"});
  assert.equal(interval(timers),15000);
  await tick({...task,number:24,task_id:"1".repeat(32)});
  assert.match(w("open").textContent,/#24.*等待/);
  assert(!w("halt").hidden);
  assert.equal(interval(timers),5000);
  show({...b1,b1:false});
  assert.equal(timers.size,0);
  assert(w("bar").hidden);
  assert.deepEqual(actions(),Array(4).fill("watch-status"));
});

test("a failed start cannot load a different PR into the open authorization panel", async () => {
  const {check,reply,w,tick,el,actions} = await watch();
  await check();
  await reply("plan",plan);
  w("allow").checked = true;
  w("files").children[0].children[0].checked = true;
  await reply("start",null);
  await tick({...review,number:24});
  assert.match(w("open").textContent,/#24/);
  assert.match(el("note").textContent,/任务已变更/);
  assert.equal(el("link").href,undefined);
  assert(w("approve").hidden && w("apply").hidden);
  assert.equal(w("diff").textContent,"");
  assert.deepEqual(actions(),["watch-status","check","watch-plan","watch-start","watch-status"]);
});

test("reconciling an operation rereads B1 after an older poll, even at the same revision", async () => {
  const unknown = {...task,phase:"unknown",message:"推送待核对",notice:true};
  const {el,w,reply,tick,replies,click,actions} = await watch(unknown);
  replies.push({pending:"推送待核对"});
  await click("open");
  const slow = Promise.withResolvers();
  const pending = tick(slow.promise);
  const resolved = {...unknown,message:"原操作已核实推送",notice:false};
  replies.push({status:"verified",message:"已核实推送"},resolved);
  await click("reconcile");
  assert.equal(el("note").textContent,"已核实推送");
  assert.deepEqual(actions(),["watch-status","inspect","watch-status","reconcile"]);
  slow.resolve({...unknown,notice:false});
  await pending;
  await flush();
  assert.deepEqual(actions(),["watch-status","inspect","watch-status","reconcile","watch-status"]);
  assert.equal(el("note").textContent,"已核实推送");
  await click("close");
  await reply("open",resolved);
  await tick({...resolved,message:"原操作 #9 已核实推送"});
  assert.equal(el("note").textContent,"原操作 #9 已核实推送");
  await tick({...resolved,phase:"stopped"});
  assert.match(w("open").textContent,/已停止/);
  assert.match(w("progress").textContent,/已停止/);
  assert.equal(el("note").textContent,resolved.message);
  assert.equal(w("next").textContent,"");
  assert.equal(w("open").className,"");
  assert(w("deliver").hidden && el("confirm").hidden);
});

test("a lost reconciliation reply rechecks only the local record, never publishes again", async () => {
  const {el,w,replies,click,actions} = await watch({...task,phase:"unknown"});
  replies.push({pending:"推送待核对"});
  await click("open");
  replies.push(null,{...task,phase:"stopped",message:"已核对原操作"});
  await click("reconcile");
  await flush();
  assert(!el("reconcile").hidden && el("confirm").hidden);
  assert.match(w("open").textContent,/已停止/);
  assert.deepEqual(actions(),["watch-status","inspect","reconcile","watch-status"]);
});

test("stopping from an older revision never exposes the newer review as an actionable decision", async () => {
  const {w,reply,click,tick,actions} = await watch(task);
  await reply("open",task);
  const {diff,...redacted} = review;
  await reply("stop",{...redacted,message:"正在停止"});
  await tick(redacted);
  assert.match(w("open").textContent,/正在停止/);
  assert(w("stop").hidden && w("reject").hidden && w("approve").hidden);
  await click("watch-reject");
  assert.deepEqual(actions(),["watch-status","watch-status","watch-stop","watch-status"]);
});

test("an unchanged revision cannot keep revoked review material or expired retained text", async () => {
  for (const state of [review,{...task,phase:"stopped",retained:"private"}]) {
    const {w,reply,tick,click,actions} = await watch(state);
    await reply("open",state);
    assert(!w("diff").hidden);
    w("independent").checked = true;
    w("independent").oninput();
    const {diff,retained,...redacted} = state;
    await tick(redacted);
    assert(w("diff").hidden && w("approve").hidden && w("apply").hidden);
    assert(!w("independent").checked);
    assert.equal(w("diff").textContent,"");
    await click("watch-approve");
    assert.deepEqual(actions(),Array(3).fill("watch-status"));
  }
});

test("ordinary page restoration reads status, the older refresh button warns before replacing the card", async () => {
  const snapshot = {remote:"open",pr:23,matches:true,ci:"pending"};
  const {show,run,nodes,el,w,actions,replies,click,calls} = await watch(task,{snapshot});
  run("for (const name of Object.keys(areas)) snapshots.set(name,{ok:true}); " +
      "availableAgents.codex = true; refreshAll = async () => {}");
  show({...b1,snapshot});
  assert.deepEqual(actions(),["watch-status"]);
  assert(!w("halt").hidden);
  assert.match(el("refresh").textContent,/刷新.*会停止.*异常处理/);
  el("once").checked = true;
  el("once").onchange();
  assert.match(nodes.get("compose-hint").textContent,/会停止.*异常处理/);
  replies.push({ok:true});
  await click("refresh");
  assert.match(el("refresh").textContent,/刷新.*会停止.*异常处理/);
  assert.deepEqual(actions(),["watch-status","refresh"]);
  assert.deepEqual(calls.at(-1).body,{conversation_id:"default",delivery_version:b1.version});
  show({...card,snapshot});
  assert.equal(el("refresh").textContent,"仅刷新状态");
});
