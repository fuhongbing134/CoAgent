"""Same-origin C2 panel; untrusted document and model content stays plain text."""

DOCS_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'">
<title>资料问答 · Agent 工作台</title>
<style>
:root{color-scheme:dark;font:15px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;background:#101317;color:#e7eaf0}
*{box-sizing:border-box}body{margin:0;height:100vh;height:100dvh;display:flex;flex-direction:column;overflow:hidden}header{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:14px 24px;border-bottom:1px solid #303641;flex:none}header h1{margin-bottom:4px}header p{margin:0}
h1,h2,h3,p{margin:0 0 12px}h1{font-size:23px}h2{font-size:18px}h3{font-size:15px}a{color:#b3ccff}main{display:grid;grid-template-columns:minmax(240px,300px) minmax(300px,1fr) minmax(240px,340px);gap:18px;padding:18px;width:100%;max-width:1700px;margin:auto;flex:1;min-height:0}
section,article,details{border:1px solid #303641;border-radius:12px;background:#181c23;padding:18px}section{min-width:0}article{margin:14px 0;background:#1b212b}label{display:block;margin:12px 0 6px}input:not([type=checkbox]),textarea,select{width:100%;padding:10px;border:1px solid #424b5b;border-radius:7px;background:#10151d;color:inherit;font:inherit}
textarea{resize:vertical;min-height:90px}button{font:inherit;cursor:pointer;color:#10151d;background:#b4caf0;border:1px solid #b4caf0;border-radius:7px;padding:8px 13px}button.secondary{background:transparent;color:#d3dceb;border-color:#59667a}button.danger{background:#3b2429;color:#ffbdb8;border-color:#855057}button:disabled{opacity:.45;cursor:not-allowed}summary:focus-visible,button:focus-visible,a:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible{outline:2px solid #92bbff;outline-offset:3px}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}.muted{color:#a6afbf;font-size:13px}.notice{padding:10px 12px;border-left:3px solid #d2ad68;background:#25231f;color:#e9d4ac;margin:12px 0;white-space:pre-wrap}.success{border-left-color:#79d4ae;color:#b4e8d0;background:#1c2925}.question{color:#c8d9f5;white-space:pre-wrap}.answer p{white-space:pre-wrap;overflow-wrap:anywhere}.version{font-family:ui-monospace,monospace;overflow-wrap:anywhere;font-size:12px;color:#becbe0}.scope{padding-left:18px;overflow-wrap:anywhere}.source-button{display:block;text-align:left;width:100%;margin-top:8px;font-size:13px}.status{min-height:24px;color:#bed3f6}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.65 ui-monospace,monospace;margin:10px 0 0}summary{cursor:pointer;font-weight:600}details p{margin-top:10px;white-space:pre-wrap}.empty{padding:28px 4px;color:#a6afbf}#notice:empty,#summary-panel[hidden]{display:none}.conversation-header{display:flex;align-items:center;justify-content:space-between;gap:12px}.conversation-header h2{margin:0}#source-title{overflow-wrap:anywhere}footer{width:100%;max-width:1700px;margin:0 auto}
#collection-panel{min-height:0;overflow:auto}#collection-details{padding:0;border:0;background:transparent}#collection-heading{font-size:18px}#collection-details[open]>summary{margin-bottom:12px}#recommendation-status{margin-top:8px;overflow-wrap:anywhere}
#conversation-panel{display:flex;flex-direction:column;min-height:0;overflow:hidden}#conversation-panel>*{flex:none}#conversation-panel>label{margin:6px 0 4px}#conversation-status{margin:4px 0 8px}#summary-panel{padding:10px 12px;max-height:26dvh;overflow:auto}#summary-text{max-height:17dvh;overflow:auto;overflow-wrap:anywhere}#summary-coverage{margin:4px 0}#transcript{flex:1;min-height:0;overflow-y:auto;overflow-anchor:none;overscroll-behavior:contain;padding-right:6px}#transcript:focus-visible{outline:2px solid #92bbff;outline-offset:-2px}#question-form>label{margin:4px 0}#question{display:block;min-height:64px;height:80px;max-height:22dvh}#question-form .actions{margin-top:6px}#notice{max-height:14dvh;overflow:auto;margin:8px 0 0}#request-status:empty{display:none}
#source-panel{display:flex;flex-direction:column;align-self:stretch;position:static;min-height:0;overflow:hidden}#source-title,#source-version{max-height:15dvh;overflow:auto;flex:none}#source-text{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain}.source-header{display:flex;align-items:center;justify-content:space-between;gap:8px;flex:none}.source-header h2{margin-bottom:8px}#close-source{display:none}footer{flex:none;padding:0 18px 8px;font-size:12px;max-height:44px;overflow:auto}
@media(max-width:1100px){main{grid-template-columns:minmax(230px,280px) minmax(300px,1fr)}#source-panel{display:none;position:fixed;inset:80px 18px 50px auto;width:min(560px,calc(100vw - 36px));z-index:2;box-shadow:0 12px 50px #000b}#source-panel.source-open{display:flex}#close-source{display:block}}
@media(max-width:700px){header{padding:10px 12px;align-items:flex-start}header h1{font-size:20px}header p{font-size:12px}main{display:flex;flex-direction:column;padding:8px;gap:8px}section{padding:12px}#collection-panel{flex:none;max-height:20dvh}#collection-heading{font-size:16px}#conversation-panel{flex:1;min-height:0}.conversation-header h2{font-size:16px}#conversation-panel>label{margin:2px 0;font-size:13px}#conversation-select{padding:6px}#conversation-status{margin:2px 0;font-size:12px}#summary-panel{max-height:16dvh;padding:7px 9px}#summary-text{max-height:8dvh;margin:4px 0}#summary-coverage{font-size:12px;margin:2px 0}#question{height:64px}footer{padding:0 10px 6px;max-height:38px}#source-panel{inset:65px 8px 12px;width:auto}#question-form .actions{gap:6px}button{padding:7px 10px}}
[hidden]{display:none!important}
header h1{display:flex;align-items:center;gap:10px}
header svg{color:#b4caf0}header a{white-space:nowrap;font-size:14px;text-underline-offset:4px}
button:hover:enabled{filter:brightness(1.1)}button.secondary:hover:enabled{background:#252e3a;border-color:#91b6ed}
#collection-heading,#advanced>summary,#scope-panel>summary{color:#e2ebfb}
#collection-status{display:flex;gap:8px;align-items:center;margin:16px 0 8px;font-size:14px}
#collection-status:before{content:"";display:block;width:8px;height:8px;border-radius:50%;background:#ccac74}
#collection-status.ready:before{background:#79d4ae}
#branch{font-weight:600;font-size:18px;overflow-wrap:anywhere;margin-bottom:4px}
#missing-info{color:#edce94;overflow-wrap:anywhere}
#scope-panel,#advanced{margin:14px 0;padding:12px 0 0;background:none;border:0;border-top:1px solid #303641;border-radius:0}
#scope-panel[open]>summary,#advanced[open]>summary{margin-bottom:10px}
#collection-panel button{font-size:14px}#paths{min-height:130px}
#collection-panel .actions{margin-top:8px}#generation-status{font-size:13px;overflow-wrap:anywhere}
#conversation-select{font-size:14px}
#transcript{overflow-wrap:anywhere}
#start{margin:clamp(18px,10vh,94px) auto 20px;max-width:500px}
#start h3{font-size:21px;font-weight:550;letter-spacing:.03em;margin-bottom:18px}
#start button{display:flex;align-items:center;gap:12px;border:1px solid #374354;background:#1d2430;color:#dbe8fb;border-radius:10px;text-align:left;width:100%;margin:10px 0;padding:14px 16px}
#start button:after{content:"↗";margin-left:auto;color:#95b5e7}
#start button:hover{border-color:#91b6ed}
#source-title{line-height:1.8}
#transcript .source-button{position:relative;padding-right:34px;overflow-wrap:anywhere}
#transcript .source-button[aria-current=true]{color:#e2edff;background:#22334c;border-color:#92bbff;box-shadow:inset 3px 0 #92bbff}
.source-button[aria-current=true]::after{content:"✓";position:absolute;right:11px;top:50%;transform:translateY(-50%);font-size:16px;color:#b6d5ff}
#source-panel.source-open #close-source{display:block;font-size:13px;padding:4px 9px}
#source-legend{display:flex;gap:14px;flex-wrap:wrap;align-items:center;font-size:12px;color:#c6d1e1;margin:2px 0 4px}
#source-legend span{display:inline-flex;align-items:center;gap:6px}
#source-legend span::before{content:"";width:9px;height:9px;border-radius:2px;background:#86baff}
#source-legend span+span::before{background:#ffcf75}
#source-text{font:14px/1.95 "Cascadia Mono",Consolas,"Microsoft YaHei UI","Microsoft YaHei",monospace}
.source-quote,.source-key{border-radius:3px;box-decoration-break:clone;-webkit-box-decoration-break:clone}
.source-quote{color:#edf5ff;background:#294569;padding-block:2px}
.source-key{color:#ffda8e;background:#543b19;font-weight:700}
dialog{background:#1b212b;color:#e7eaf0;max-width:min(500px,calc(100vw - 32px));border:1px solid #424b5b;border-radius:14px;padding:24px;box-shadow:0 25px 100px #0009;overflow-wrap:anywhere}
dialog::backdrop{background:#05090ebd}
#decision-text{white-space:pre-wrap}#decision-list{max-height:27dvh;overflow:auto}
#decision .actions{justify-content:flex-end;margin-top:20px}
@media(max-width:700px){#start{margin-top:14px}#start button{padding:9px 12px;font-size:14px}#start h3{font-size:17px;margin-bottom:8px}header svg{display:none}#conversation-panel button{font-size:14px}#conversation-panel .actions{gap:5px}footer{font-size:11px}}
</style>
</head>
<body>
<header><div><h1><svg aria-hidden="true" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><path d="M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1Zm0 0v14"/></svg>资料问答</h1><p class="muted">基于项目文档连续提问，点击引用核对原文。</p></div><a href="/">返回共享对话</a></header>
<main>
<section id="collection-panel" aria-labelledby="collection-heading">
  <details id="collection-details" open><summary id="collection-heading">项目资料</summary>
    <p id="collection-status" class="muted" role="status">正在读取资料…</p>
    <p id="branch"></p>
    <p id="updated" class="muted"></p>
    <p id="missing-info" class="muted"></p>
    <div id="daily-actions" hidden>
      <div class="actions">
        <button id="check" type="button" class="secondary">检查更新</button>
        <button id="switch" type="button" class="secondary">查看推荐资料</button>
      </div>
      <p id="original" class="muted">正在使用原资料。可查看推荐范围再决定是否切换。</p>
    </div>
    <details id="scope-panel" hidden><summary>查看资料范围</summary>
      <p id="collection-version" class="version"></p>
      <ul id="scope" class="scope muted"></ul>
    </details>
    <div id="generation-status" class="notice" role="status"></div>
    <button id="revoke" type="button" class="secondary" hidden>撤销发送授权</button>
    <details id="advanced"><summary>高级设置</summary>
      <form id="collection-form">
        <button id="use-recommendation" type="button" class="secondary" disabled>填入入门资料</button>
        <p id="recommendation-status" class="muted" role="status">只填入当前提交的入门文件，编辑后再确认。</p>
        <label for="commit">资料版本（提交、分支或标签）</label>
        <input id="commit" name="commit" required maxlength="200" placeholder="例如 main" autocomplete="off">
        <label for="paths">Markdown 文件，每行一个</label>
        <textarea id="paths" name="paths" required placeholder="README.md&#10;docs/guides/REPRODUCIBLE_DEMO_CI.md" spellcheck="false"></textarea>
        <div class="actions"><button id="create-collection" type="submit" disabled>使用自选资料</button></div>
      </form>
      <p class="muted">只读取已提交文件。首次发送问题时再确认授权。使用旧版资料前，请按使用指南确认并登记原目录。</p>
    </details>
  </details>
</section>
<section id="conversation-panel" aria-labelledby="conversation-heading">
  <div class="conversation-header"><h2 id="conversation-heading">连续问答</h2><button id="new-conversation" type="button" class="secondary" disabled>新建对话</button></div>
  <label for="conversation-select">对话记录</label><select id="conversation-select" disabled><option value="">尚无资料对话</option></select>
  <p id="conversation-status" class="muted"></p>
  <details id="summary-panel" hidden><summary>早期摘要 · 历史理解，不是资料依据</summary><p id="summary-coverage" class="muted"></p><p id="summary-text"></p></details>
  <div id="transcript" tabindex="0" aria-label="资料问答记录" aria-live="polite"></div>
  <div id="request-status" class="status" role="status"></div>
  <form id="question-form">
    <label for="question">你的问题</label><textarea id="question" required maxlength="2000" placeholder="例如：这个资料版本的默认等待时长是多少？"></textarea>
    <div class="actions"><button id="ask" type="submit" disabled>发送问题</button><button id="stop" type="button" class="danger" hidden disabled>停止本次问题</button><button id="reload" type="button" class="secondary">刷新状态</button></div>
  </form>
  <div id="notice" class="notice" role="alert"></div>
</section>
<section id="source-panel" aria-labelledby="source-heading" tabindex="-1">
  <div class="source-header"><h2 id="source-heading">来源原文</h2><button id="close-source" type="button" class="secondary">关闭原文</button></div>
  <p id="source-title" class="muted">点击回答下的来源，查看该版本的原文。</p>
  <p id="source-version" class="version"></p>
  <div id="source-legend" hidden><span>引用原句</span><span>重点词与数值</span></div>
  <pre id="source-text" tabindex="0" aria-labelledby="source-title"></pre>
</section>
</main>
<footer class="muted">近期完整问答和一份有界摘要帮助理解追问；每轮仍查资料原文。早期细节可能在压缩时丢失，资料版本也不能证明当前服务的实际配置。</footer>
<dialog id="decision" aria-labelledby="decision-title">
  <h2 id="decision-title"></h2>
  <p id="decision-text"></p>
  <details id="decision-details"><summary id="decision-label">查看资料范围</summary>
    <ul id="decision-list" class="scope muted"></ul>
  </details>
  <form method="dialog" class="actions">
    <button value="cancel" class="secondary" autofocus>取消</button>
    <button id="keep" value="keep" class="secondary">使用当前资料新建</button>
    <button id="accept" value="accept">允许并发送</button>
  </form>
</dialog>
<script>
'use strict';
const capabilityToken = '__CAPABILITY_TOKEN__';
const nodes = Object.fromEntries([...document.querySelectorAll('[id]')].map(node => [node.id, node]));
const pendingStatuses = new Set(['preparing_context','summarizing','generating_answer']);
const statusLabels = {preparing_context:'正在准备资料上下文',summarizing:'正在整理早期摘要',generating_answer:'正在根据资料生成回答',answered:'已回答',insufficient_evidence:'资料依据不足',conflicting_evidence:'资料存在冲突',failed:'本次失败',cancelled:'本次已停止'};
let collection = null;
let selectedConversation = null;
let selectedId = '';
let displayedRequest = null;
let mutationBusy = false;
let pollingId = '';
let pollTimer = null;
let pollFailure = false;
let renderedConversationId = null;
let currentSource = null;
let sourceSequence = 0;
let readSequence = 0;
let preparedScope = '';
let selectionBusy = false;
if (window.matchMedia('(max-width:700px)').matches) nodes['collection-details'].open = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function notify(message) { nodes.notice.textContent = message || ''; }
async function api(path, body) {
  const options = {headers:{'X-Capability-Token':capabilityToken},cache:'no-store'};
  if (body !== undefined) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) {
    const error = new Error(value.error || '资料操作未成功（' + response.status + '）');
    error.status = response.status;
    error.code = typeof value.code === 'string' ? value.code : '';
    throw error;
  }
  return value;
}
function decision(title, text, accept, {items=[],label='查看资料范围',keep=false}={}) {
  const dialog = nodes.decision;
  nodes['decision-title'].textContent = title;
  nodes['decision-text'].textContent = text;
  nodes['decision-details'].open = false;
  nodes['decision-details'].hidden = !items.length;
  nodes['decision-label'].textContent = label;
  nodes['decision-list'].replaceChildren(...items.map(item => element('li', item)));
  nodes.accept.hidden = !accept;
  nodes.accept.textContent = accept || '';
  nodes.keep.hidden = !keep;
  dialog.returnValue = 'cancel';
  return new Promise(resolve => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue), {once:true});
    dialog.showModal();
  });
}
function busy() { return mutationBusy || Boolean(collection?.active_request_id); }
function isCurrent() {
  return selectedId && selectedId === collection?.active_conversation_id &&
    selectedConversation?.conversation_id === selectedId && !selectedConversation.readonly;
}
function updateControls() {
  const exists = Boolean(collection?.active_snapshot);
  const current = isCurrent();
  const blocked = busy() || selectionBusy;
  nodes['create-collection'].disabled = !collection || blocked;
  nodes['use-recommendation'].disabled = !collection || blocked;
  nodes.commit.disabled = nodes.paths.disabled = blocked;
  nodes.revoke.disabled = blocked;
  nodes.check.disabled = !current || mutationBusy || selectionBusy;
  nodes.switch.disabled = !current || blocked;
  nodes['new-conversation'].disabled = blocked || !current;
  nodes['conversation-select'].disabled = mutationBusy || !exists;
  nodes.question.disabled = Boolean(exists && selectedConversation && !current);
  nodes.question.readOnly = Boolean(current && blocked);
  nodes.ask.disabled = blocked || !current || !collection.generation?.available;
  nodes.stop.hidden = !collection?.active_request_id;
  nodes.stop.disabled = nodes.stop.hidden || mutationBusy;
  nodes.reload.disabled = mutationBusy || selectionBusy;
  const start = nodes.transcript.querySelector('#start');
  if (start) start.hidden = !current || blocked || !!nodes.question.value;
}
function versionLabel(value) {
  return value.branch || (value.source_commit ? '固定提交 ' + value.source_commit.slice(0,10) : '资料版本未知');
}
function updatedLabel(value) {
  const time = value.updated_at;
  return time ? '资料最近提交 ' + time.replace('T',' ').replace(/(\d)([+-]\d\d:\d\d)$/, '$1 $2') : '资料时间未知';
}
function renderDetails() {
  const old = selectedConversation?.readonly;
  const shown = old ? selectedConversation : collection;
  const exists = Boolean(shown?.source_commit);
  const scope = shown?.scope || [];
  nodes['collection-heading'].textContent = window.matchMedia('(max-width:700px)').matches && exists
    ? '项目资料 · ' + versionLabel(shown) : '项目资料';
  nodes['collection-status'].textContent = exists ? (old ? '只读历史' : '已就绪') + ' · ' + scope.length + ' 份文档' : '尚未准备好资料';
  nodes['collection-status'].classList.toggle('ready', exists);
  nodes.branch.textContent = exists ? versionLabel(shown) : '';
  nodes.updated.textContent = exists ? updatedLabel(shown) + '。仅含这次提交中的资料，后续更改可能尚未收录。' : '';
  nodes['missing-info'].textContent = shown?.missing_paths?.length ? '未收录的推荐文件：' + shown.missing_paths.join('、') : '';
  nodes['scope-panel'].hidden = !exists;
  nodes['collection-version'].textContent = shown?.source_commit || '';
  nodes.scope.replaceChildren(...scope.map(path => element('li', path)));
  nodes['daily-actions'].hidden = !exists || old;
  nodes.original.hidden = collection?.mode !== 'manual';
  nodes.advanced.hidden = !!old;
  nodes.revoke.hidden = !collection?.authorized || !!old;
  const generation = collection?.generation || {};
  nodes['generation-status'].textContent = old ? '仅查阅历史，切回当前对话后可继续操作。'
    : !generation.available ? (generation.reason || '暂不能生成回答，请检查资料专用 Codex。')
    : !exists ? '可在高级设置中手动指定资料。'
    : collection.authorized ? '已允许将本版问题、相关片段和有限上下文发送给 Codex。'
    : '首次发送前将请你确认资料范围。';
  nodes['generation-status'].classList.toggle('success', Boolean(!old && generation.available && exists));
}
function renderCollection() {
  if (collection.active_snapshot && preparedScope !== collection.active_snapshot) {
    preparedScope = collection.active_snapshot;
    nodes.commit.value = collection.source_commit;
    nodes.paths.value = collection.scope.join('\n');
    nodes['recommendation-status'].textContent = '当前使用的版本和文件。可修改后预览差异。';
  }
  if (collection.limits?.question_chars) nodes.question.maxLength = collection.limits.question_chars;
  const conversations = collection.conversations || [];
  nodes['conversation-select'].replaceChildren(...conversations.map((item, index) => {
    const option = element('option', (item.readonly ? '只读历史' : '当前') + ' · 对话 ' + (index + 1));
    option.value = item.conversation_id;
    return option;
  }));
  nodes['conversation-select'].value = selectedId;
  renderDetails();
  updateControls();
}
function currentSourceButton() {
  return nodes.transcript.querySelector('.source-button[aria-current]');
}
function selectSource(key) {
  const button = [...nodes.transcript.querySelectorAll('.source-button')].find(node => node.dataset.source === key);
  if (!button) {
    clearSource();
    return false;
  }
  currentSourceButton()?.removeAttribute('aria-current');
  currentSource = key;
  button.setAttribute('aria-current', 'true');
  return true;
}
function clearSource() {
  ++sourceSequence;
  currentSourceButton()?.removeAttribute('aria-current');
  currentSource = null;
  nodes['source-panel'].classList.remove('source-open');
  nodes['source-legend'].hidden = true;
  nodes['source-title'].textContent = '点击回答下的引用，查看该版本的原文。';
  nodes['source-version'].textContent = '';
  nodes['source-text'].textContent = '';
}
function sourceLines({start_line, end_line}) {
  const lines = start_line === end_line ? start_line : start_line + ' 至 ' + end_line;
  return '原文件第 ' + lines + ' 行';
}
// Work with offsets into the original string. Only text nodes contain source material.
const wordBreaker = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter('zh', {granularity:'word'}) : null;
function* sourceWords(text) {
  if (wordBreaker) {
    for (const word of wordBreaker.segment(text)) if (word.isWordLike) yield word;
  } else {
    for (const match of text.matchAll(/[A-Za-z_][A-Za-z_0-9]*|\d+(?:\.\d+)?|[\u3400-\u9fff]+/g)) {
      yield {segment:match[0],index:match.index};
    }
  }
}
function highlightQuote(quote, question) {
  const terms = new Set();
  for (const {segment} of sourceWords(question)) {
    if (segment.length > 1 && !/^(如何|什么|是否|怎么|多少|请问|用户|回答|问题|资料)$/.test(segment)) terms.add(segment.toLowerCase());
  }
  const mark = element('mark', undefined, 'source-quote');
  let offset = 0, keys = 0, matches = 0;
  for (const {segment, index} of sourceWords(quote)) {
    if (index < offset) continue;
    const number = /^\d+(?:\.\d+)*$/.test(segment);
    const parameter = /^[a-z]\w*_\w+$/i.test(segment);
    let end = index + segment.length;
    if (number || parameter) {
      if (keys >= 6) continue;
      keys++;
      const unit = number && quote.slice(end, end + 12).match(/^[ \t]*(?:毫秒|秒|分钟|小时|天|次|轮|%|％)/);
      if (unit) end += unit[0].length;
    } else {
      if (matches >= 3 || !terms.delete(segment.toLowerCase())) continue;
      matches++;
    }
    mark.append(quote.slice(offset, index), element('strong', quote.slice(index, end), 'source-key'));
    offset = end;
  }
  mark.append(quote.slice(offset));
  return mark;
}
function renderSourceText(text, quote, question) {
  const source = nodes['source-text'];
  const legend = nodes['source-legend'];
  // read_source joins whole lines without the last line separator.
  const start = typeof quote === 'string' && quote.trim() ? (text + '\n').indexOf(quote) : -1;
  legend.hidden = start < 0;
  source.scrollTop = 0;
  if (start < 0) {
    source.textContent = text;
    return;
  }
  const end = start + quote.length;
  const mark = highlightQuote(text.slice(start, end), question);
  source.replaceChildren(text.slice(0, start), mark, text.slice(end));
  legend.lastElementChild.hidden = !mark.querySelector('strong');
  // Limit positioning to the source pane, including when opened as an overlay.
  const rect = mark.getBoundingClientRect();
  const padding = Math.max(0, (source.clientHeight - rect.height) / 2);
  source.scrollTop = rect.top - source.getBoundingClientRect().top - padding;
}
async function showSource(citation, key, question) {
  const sequence = ++sourceSequence;
  try {
    const value = await api('/api/docs/citations/' + encodeURIComponent(citation.citation_id));
    if (sequence !== sourceSequence || !selectSource(key)) return;
    nodes['source-title'].textContent = value.path + ' · ' + sourceLines(value);
    nodes['source-version'].textContent = value.source_commit || '';
    nodes['source-title'].scrollTop = 0;
    nodes['source-version'].scrollTop = 0;
    nodes['source-panel'].classList.add('source-open');
    renderSourceText(value.text, citation.quote, question);
    nodes['source-panel'].focus({preventScroll:true});
  } catch (error) { if (sequence === sourceSequence) notify(error.message); }
}
function renderAnswer(container, turn) {
  const {answer, question, request_id} = turn;
  if (answer) {
    for (const statement of answer.statements || []) container.append(element('p', statement.text));
    for (const text of answer.limitations || []) container.append(element('p', text, 'notice'));
  }
  for (const citation of turn.citations || answer?.citations || []) {
    if (!citation.citation_id) continue;
    const button = element('button', citation.path + (citation.section ? ' · ' + citation.section : '') + ' · ' + sourceLines(citation), 'source-button secondary');
    button.type = 'button';
    button.dataset.source = request_id + ':' + citation.citation_id;
    button.addEventListener('click', () => showSource(citation, button.dataset.source, question));
    container.append(button);
  }
}
function renderTurn(turn) {
  const article = element('article');
  if (turn.request_id) article.dataset.requestId = turn.request_id;
  article.append(element('h3', '你'), element('p', turn.question, 'question'));
  const answer = element('div', undefined, 'answer');
  answer.append(element('h3', 'Codex · ' + (statusLabels[turn.status || turn.answer?.status] || '资料回答')));
  renderAnswer(answer, turn);
  if (turn.error) answer.append(element('p', turn.error, 'notice'));
  const warnings = turn.warnings || (displayedRequest?.request_id === turn.request_id ? displayedRequest.warnings : []);
  for (const warning of warnings || []) answer.append(element('p', warning, 'notice'));
  article.append(answer);
  return article;
}
function renderConversation({followLatest=false}={}) {
  const history = nodes.transcript;
  const scrollTop = history.scrollTop;
  const conversation = selectedConversation;
  const conversationId = conversation?.conversation_id || '';
  const follow = followLatest || renderedConversationId !== conversationId || history.scrollHeight - history.clientHeight - scrollTop <= 32;
  if (renderedConversationId !== conversationId) clearSource();
  nodes['conversation-status'].textContent = conversation
    ? conversation.readonly ? versionLabel(conversation) + ' · 历史只读，继续提问请切换当前对话。'
      : collection.generation?.available ? '正在使用 ' + versionLabel(conversation) : '当前仅可查阅和编辑草稿，请展开项目资料查看原因。'
    : '可先输入问题，资料就绪后发送。';
  nodes['summary-panel'].hidden = !conversation?.summary;
  nodes['summary-coverage'].textContent = conversation?.summary ? '已概括 ' + conversation.summary.covered_turn_ids.length + ' 个较早问答轮；完整原记录仍保留。' : '';
  nodes['summary-text'].textContent = conversation?.summary?.text || '';
  const turns = conversation?.turns || [];
  const contents = turns.map(renderTurn);
  if (displayedRequest?.conversation_id === conversationId && !turns.some(turn => turn.request_id === displayedRequest.request_id)) {
    const item = renderTurn(displayedRequest);
    contents.push(item);
  }
  if (!contents.length && isCurrent()) {
    const start = element('div');
    start.id = 'start';
    start.append(element('h3','你想了解什么？'));
    for (const text of collection.starters || []) {
      const button = element('button', text);
      button.type = 'button';
      button.addEventListener('click', () => {
        if (!isCurrent() || busy() || nodes.question.value) return;
        nodes.question.value = text;
        nodes.question.focus();
        updateControls();
      });
      start.append(button);
    }
    contents.push(start);
  }
  nodes.transcript.replaceChildren(...(contents.length ? contents : [element('p', '这里还没有问答记录。', 'empty')]));
  if (currentSource !== null) selectSource(currentSource);
  history.scrollTop = !turns.length && !displayedRequest ? 0 : follow ? history.scrollHeight : scrollTop;
  renderedConversationId = conversationId;
  updateControls();
}
async function loadConversation(id, {discardDraft=false}={}) {
  const sequence = ++readSequence;
  selectionBusy = true;
  updateControls();
  try {
    const value = id ? await api('/api/docs/conversations/' + encodeURIComponent(id)) : null;
    if (sequence !== readSequence) return;
    if (discardDraft) nodes.question.value = '';
    selectedConversation = value;
    if (!collection.active_request_id) nodes['request-status'].textContent = '';
    renderDetails();
    renderConversation();
  } finally {
    if (sequence === readSequence) { selectionBusy = false; updateControls(); }
  }
}
function desktopSelection() { return JSON.stringify([readSequence, selectedId]); }
async function locateDesktopTurn(id, request, active) {
  if (!collection || (!selectedConversation && selectionBusy) || collection.active_request_id) return 'loading';
  const sequence = readSequence, original = selectedId;
  const valid = () => active() && sequence === readSequence && original === selectedId &&
    !busy() && !selectionBusy && !nodes['decision'].open && (id === original || !nodes.question.value);
  if (!valid()) return false;
  // Keep the old selection and transcript together until both reads succeed.
  const latest = await api('/api/docs/collection');
  if (!valid() || latest.revision < collection.revision || latest.active_request_id ||
      !latest.conversations.some(item => item.conversation_id === id)) return false;
  const value = await api('/api/docs/conversations/' + encodeURIComponent(id));
  if (!valid() || latest.revision < collection.revision || value.conversation_id !== id ||
      !value.turns.some(item => item.request_id === request)) return false;
  readSequence++;
  collection = latest;
  selectedId = id;
  selectedConversation = value;
  nodes['request-status'].textContent = '';
  renderCollection();
  renderConversation();
  return Array.from(nodes.transcript.children).find(item => item.dataset.requestId === request) || false;
}
async function loadCollection(forceActive=false) {
  const value = await api('/api/docs/collection');
  if (collection && value.revision < collection.revision) return;
  collection = value;
  if (forceActive || !value.conversations.some(item => item.conversation_id === selectedId)) {
    selectedId = value.active_conversation_id || '';
  }
  renderCollection();
  await loadConversation(selectedId);
  if (collection.active_request_id && pollingId !== collection.active_request_id) startPolling(collection.active_request_id);
}
async function openPanel() {
  try {
    await loadCollection();
    if (!collection.active_snapshot) {
      nodes['collection-status'].textContent = '正在本机准备资料…';
      await mutate(async () => {
        await api('/api/docs/prepare', {});
        await loadCollection(true);
      });
    }
  } catch (error) {
    notify(error.message);
    nodes['collection-status'].textContent = '资料状态不可用';
  }
}
function startPolling(id) {
  clearTimeout(pollTimer);
  pollingId = id;
  pollRequest(id);
}
async function pollRequest(id) {
  try {
    const value = await api('/api/docs/questions/' + encodeURIComponent(id));
    if (pollingId !== id) return;
    if (pollFailure) { notify(''); pollFailure = false; }
    displayedRequest = value;
    nodes['request-status'].textContent = statusLabels[value.status] || value.status;
    renderConversation();
    if (!pendingStatuses.has(value.status)) {
      pollingId = '';
      if (collection?.active_request_id === id) collection.active_request_id = null;
      try { await loadCollection(); }
      catch (error) { notify('提问已结束，但未能重新读取资料状态。' + error.message + '。请刷新状态。'); }
      return;
    }
  } catch (error) {
    if (pollingId !== id) return;
    pollFailure = true;
    notify('状态读取失败：' + error.message + '；没有重新发送问题。');
  }
  if (pollingId === id) pollTimer = setTimeout(() => pollRequest(id), 1000);
}
async function mutate(operation) {
  if (mutationBusy) return;
  mutationBusy = true;
  notify('');
  updateControls();
  try { await operation(); }
  catch (error) {
    // A lost write response is never grounds to repeat a POST.
    let message = error.message + '。未自动重试。';
    try {
      await loadCollection();
      if (!error.status) message += '已重新读取状态，请先核对记录。';
    } catch { message += '状态未能核对，请刷新状态。'; }
    notify(message);
  } finally { mutationBusy = false; updateControls(); }
}
function selection(mode) {
  const manual = mode === 'manual';
  return {
    mode, expected_revision:collection.revision,
    commit:manual ? nodes.commit.value.trim() : '',
    paths:manual ? nodes.paths.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean) : []
  };
}
function allowDiscard() {
  return !nodes.question.value || window.confirm('切换后将丢弃未发送的问题。确定继续吗？取消即可保留草稿。');
}
async function switchConversation(path, payload) {
  if (!allowDiscard()) return;
  await api(path, payload);
  nodes.question.value = '';
  nodes['request-status'].textContent = '';
  displayedRequest = null;
  await loadCollection(true);
}
async function compare(mode, newChat=false) {
  const input = selection(mode);
  const revision = {expected_revision:input.expected_revision};
  let result;
  nodes['request-status'].textContent = '正在检查本地资料…';
  try {
    result = await api('/api/docs/preview', input);
  } catch (error) {
    // A source check can fail even though the original snapshot is readable.
    // Never treat a stale revision, busy state or access failure as a source error.
    const sourceError = error.code?.startsWith('git_') || error.code?.startsWith('source_') ||
      error.code === 'head_changed' || (mode === 'current' && error.code === 'invalid_scope');
    if (!newChat || !sourceError) throw error;
    const choice = await decision('无法检查资料更新', error.message, '', {keep:true});
    if (choice === 'keep') await switchConversation('/api/docs/conversations', revision);
    return;
  } finally { nodes['request-status'].textContent = ''; }
  if (!result.changed) {
    if (newChat) await switchConversation('/api/docs/conversations', revision);
    else notify('所选文档内容一致，继续使用当前资料。' + (result.missing_paths.length ? ' 未收录：' + result.missing_paths.join('、') : ''));
    return;
  }
  const items = ['当前提交 · ' + collection.source_commit, '目标提交 · ' + result.source_commit];
  for (const [key,label] of [['added','新增'],['modified','修改'],['removed','移除'],['missing_paths','缺少']]) {
    for (const path of result[key]) items.push(label + ' · ' + path);
  }
  const choice = await decision('项目资料有差异',
    '当前：' + versionLabel(collection) + ' · ' + updatedLabel(collection) +
    '\n目标：' + versionLabel(result) + ' · ' + updatedLabel(result) +
    '\n新增 ' + result.added.length + ' 份，修改 ' + result.modified.length + ' 份，移除 ' + result.removed.length +
    ' 份。\n\n更新后将开始空白对话，首次发送需重新确认授权。原问答和引用可继续查看。',
    '更新并新建', {items,label:'查看变化',keep:newChat});
  if (choice === 'accept') {
    await switchConversation('/api/docs/refresh', {...input,preview_id:result.preview_id});
  } else if (choice === 'keep') {
    await switchConversation('/api/docs/conversations', revision);
  }
}
nodes.check.addEventListener('click', () => mutate(() => compare('current')));
nodes.switch.addEventListener('click', () => mutate(() => compare('curated')));
nodes['new-conversation'].addEventListener('click', () => mutate(() => compare('current', true)));
nodes['use-recommendation'].addEventListener('click', () => mutate(async () => {
  const value = collection.active_snapshot
    ? await api('/api/docs/preview', selection('starter'))
    : await api('/api/docs/recommendation');
  nodes.commit.value = value.source_commit;
  nodes.paths.value = value.paths.join('\n');
  nodes['recommendation-status'].textContent = '已填入 ' + value.paths.length + ' 份入门资料。可编辑后确认。' +
    (value.missing_paths.length ? ' 未收录：' + value.missing_paths.join('、') : '');
}));
nodes['collection-form'].addEventListener('submit', event => {
  event.preventDefault();
  mutate(async () => {
    if (collection.active_snapshot) return compare('manual');
    const {commit,paths} = selection('manual');
    await api('/api/docs/collection', {commit,paths,authorize_generation:false});
    await loadCollection(true);
  });
});
nodes.revoke.addEventListener('click', () => mutate(async () => {
  await api('/api/docs/authorization', {authorize_generation:false,expected_revision:collection.revision});
  await loadCollection();
  notify('已撤销发送授权。此前发出的内容无法撤回。');
}));
nodes['conversation-select'].addEventListener('change', () => {
  if (!allowDiscard()) { nodes['conversation-select'].value = selectedId; return; }
  const target = nodes['conversation-select'].value;
  selectedId = target;
  loadConversation(target, {discardDraft:true}).catch(error => {
    if (selectedId !== target) return;
    selectedId = selectedConversation?.conversation_id || '';
    nodes['conversation-select'].value = selectedId;
    updateControls();
    notify(error.message);
  });
});
nodes.question.addEventListener('input', updateControls);
nodes['question-form'].addEventListener('submit', event => {
  event.preventDefault();
  const question = nodes.question.value.trim();
  if (!question || nodes.ask.disabled || !isCurrent()) return;
  mutate(async () => {
    const current = collection;
    let revision = current.revision;
    if (!current.authorized) {
      const choice = await decision('允许发送给 Codex 吗？',
        '会发送本次问题、命中的项目资料片段，以及本对话近期的问答和早期摘要。不会带入共享聊天。\n\n' +
        '同一版本和资料范围内可继续提问，无需反复确认。你可以随时撤销授权。',
        '允许并发送', {items:current.scope,label:'查看资料范围 · ' + versionLabel(current)});
      if (choice !== 'accept') return;
      const approved = await api('/api/docs/authorization', {authorize_generation:true,expected_revision:revision});
      if (!approved.authorized || approved.active_snapshot !== current.active_snapshot ||
          approved.active_conversation_id !== current.active_conversation_id) {
        throw new Error('授权或资料对话已变化，请重新核对');
      }
      revision = approved.revision;
    }
    const request = await api('/api/docs/questions', {question,conversation_id:current.active_conversation_id,
      snapshot_id:current.active_snapshot,request_id:crypto.randomUUID().replaceAll('-', ''),expected_revision:revision});
    displayedRequest = request;
    nodes.question.value = '';
    collection.active_request_id = pendingStatuses.has(request.status) ? request.request_id : null;
    renderConversation({followLatest:true});
    await loadCollection();
  });
});
nodes.stop.addEventListener('click', () => mutate(async () => {
  const id = collection?.active_request_id;
  if (id) { await api('/api/docs/questions/' + encodeURIComponent(id) + '/stop', {}); startPolling(id); }
}));
nodes.reload.addEventListener('click', () => { notify(''); openPanel(); });
nodes['close-source'].addEventListener('click', () => {
  const trigger = currentSourceButton();
  clearSource();
  trigger?.focus({preventScroll:true});
});
openPanel();
</script>
</body>
</html>"""
