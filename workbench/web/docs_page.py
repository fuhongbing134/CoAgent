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
textarea{resize:vertical;min-height:90px}button{font:inherit;cursor:pointer;color:#10151d;background:#b4caf0;border:1px solid #b4caf0;border-radius:7px;padding:8px 13px}button.secondary{background:transparent;color:#d3dceb;border-color:#59667a}button.danger{background:#3b2429;color:#ffbdb8;border-color:#855057}button:disabled{opacity:.45;cursor:not-allowed}button:focus-visible,a:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible{outline:2px solid #92bbff;outline-offset:3px}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}.muted{color:#a6afbf;font-size:13px}.notice{padding:10px 12px;border-left:3px solid #d2ad68;background:#25231f;color:#e9d4ac;margin:12px 0;white-space:pre-wrap}.success{border-left-color:#79d4ae;color:#b4e8d0;background:#1c2925}.question{color:#c8d9f5;white-space:pre-wrap}.answer p{white-space:pre-wrap;overflow-wrap:anywhere}.version{font-family:ui-monospace,monospace;overflow-wrap:anywhere;font-size:12px;color:#becbe0}.scope{padding-left:18px;overflow-wrap:anywhere}.source-button{display:block;text-align:left;width:100%;margin-top:8px;font-size:13px}.status{min-height:24px;color:#bed3f6}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.65 ui-monospace,monospace;margin:10px 0 0}summary{cursor:pointer;font-weight:600}details p{margin-top:10px;white-space:pre-wrap}.empty{padding:28px 4px;color:#a6afbf}.checkbox{display:flex;align-items:flex-start;gap:9px;font-size:13px}.checkbox input{margin-top:5px;flex:none}#notice:empty,#summary-panel[hidden]{display:none}.conversation-header{display:flex;align-items:center;justify-content:space-between;gap:12px}.conversation-header h2{margin:0}#source-title{overflow-wrap:anywhere}footer{width:100%;max-width:1700px;margin:0 auto}
#collection-panel{min-height:0;overflow:auto}#collection-details{padding:0;border:0;background:transparent}#collection-heading{font-size:18px}#collection-details[open]>summary{margin-bottom:12px}#recommendation-status{margin-top:8px;overflow-wrap:anywhere}
#conversation-panel{display:flex;flex-direction:column;min-height:0;overflow:hidden}#conversation-panel>*{flex:none}#conversation-panel>label{margin:6px 0 4px}#conversation-status{margin:4px 0 8px}#summary-panel{padding:10px 12px;max-height:26dvh;overflow:auto}#summary-text{max-height:17dvh;overflow:auto;overflow-wrap:anywhere}#summary-coverage{margin:4px 0}#transcript{flex:1;min-height:0;overflow-y:auto;overflow-anchor:none;overscroll-behavior:contain;padding-right:6px}#transcript:focus-visible{outline:2px solid #92bbff;outline-offset:-2px}#question-form>label{margin:4px 0}#question{display:block;min-height:64px;height:80px;max-height:22dvh}#question-form .actions{margin-top:6px}#notice{max-height:14dvh;overflow:auto;margin:8px 0 0}#request-status:empty{display:none}
#source-panel{display:flex;flex-direction:column;align-self:stretch;position:static;min-height:0;overflow:hidden}#source-title,#source-version{max-height:15dvh;overflow:auto;flex:none}#source-text{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain}.source-header{display:flex;align-items:center;justify-content:space-between;gap:8px;flex:none}.source-header h2{margin-bottom:8px}#close-source{display:none}footer{flex:none;padding:0 18px 8px;font-size:12px;max-height:44px;overflow:auto}
@media(max-width:1100px){main{grid-template-columns:minmax(230px,280px) minmax(300px,1fr)}#source-panel{display:none;position:fixed;inset:80px 18px 50px auto;width:min(560px,calc(100vw - 36px));z-index:2;box-shadow:0 12px 50px #000b}#source-panel.source-open{display:flex}#close-source{display:block}}
@media(max-width:700px){header{padding:10px 12px;align-items:flex-start}header h1{font-size:20px}header p{font-size:12px}main{display:flex;flex-direction:column;padding:8px;gap:8px}section{padding:12px}#collection-panel{flex:none;max-height:20dvh}#collection-heading{font-size:16px}#conversation-panel{flex:1;min-height:0}.conversation-header h2{font-size:16px}#conversation-panel>label{margin:2px 0;font-size:13px}#conversation-select{padding:6px}#conversation-status{margin:2px 0;font-size:12px}#summary-panel{max-height:16dvh;padding:7px 9px}#summary-text{max-height:8dvh;margin:4px 0}#summary-coverage{font-size:12px;margin:2px 0}#question{height:64px}footer{padding:0 10px 6px;max-height:38px}#source-panel{inset:65px 8px 12px;width:auto}#question-form .actions{gap:6px}button{padding:7px 10px}}
</style>
</head>
<body>
<header><div><h1>资料问答</h1><p class="muted">围绕所选资料版本连续提问，回答可回查原文。</p></div><a href="/">返回共享对话</a></header>
<main>
<section id="collection-panel" aria-labelledby="collection-heading">
  <details id="collection-details" open><summary id="collection-heading">资料设置</summary>
  <p id="collection-status" class="muted">正在读取资料状态…</p>
  <p id="collection-version" class="version"></p>
  <ul id="scope" class="scope"></ul>
  <form id="collection-form">
    <button id="use-recommendation" type="button" class="secondary" disabled>使用推荐设置</button>
    <p id="recommendation-status" class="muted" role="status">首次可填入当前提交的入门资料，再确认创建；不会自动发送给模型。</p>
    <label for="commit">资料版本（Git 提交、分支或标签）</label>
    <input id="commit" name="commit" required maxlength="200" placeholder="例如 main 或完整提交标识" autocomplete="off">
    <label for="paths">授权的 Markdown 文件，一行一个</label>
    <textarea id="paths" name="paths" required placeholder="README.md&#10;docs/guides/REPRODUCIBLE_DEMO_CI.md" spellcheck="false"></textarea>
    <label class="checkbox"><input id="authorize" type="checkbox"><span>允许将所选资料片段、本次问题及本资料对话的有限历史／摘要发送给 Codex。共享聊天不会带入。</span></label>
    <div class="actions"><button id="create-collection" type="submit">创建资料集合</button><button id="refresh-collection" type="button" class="secondary" disabled>刷新到此版本</button><button id="save-authorization" type="button" class="secondary" disabled>保存发送授权</button></div>
  </form>
  <p class="muted" style="margin-top:12px">读取固定提交，不包含未提交文件。刷新成功会开启新版资料对话，旧对话及引用保留查看。</p>
  <div id="generation-status" class="notice" role="status"></div>
  </details>
</section>
<section id="conversation-panel" aria-labelledby="conversation-heading">
  <div class="conversation-header"><h2 id="conversation-heading">连续问答</h2><button id="new-conversation" type="button" class="secondary" disabled>新建对话</button></div>
  <label for="conversation-select">资料对话</label><select id="conversation-select" disabled><option value="">尚无资料对话</option></select>
  <p id="conversation-status" class="muted"></p>
  <details id="summary-panel" hidden><summary>早期摘要 · 历史理解，不是资料依据</summary><p id="summary-coverage" class="muted"></p><p id="summary-text"></p></details>
  <div id="transcript" tabindex="0" aria-label="资料问答记录" aria-live="polite"></div>
  <div id="request-status" class="status" role="status"></div>
  <form id="question-form">
    <label for="question">你的问题</label><textarea id="question" required maxlength="2000" placeholder="例如：这个资料版本的默认等待时长是多少？" disabled></textarea>
    <div class="actions"><button id="ask" type="submit" disabled>发送问题</button><button id="stop" type="button" class="danger" disabled>停止本次问题</button><button id="reload" type="button" class="secondary">刷新状态</button></div>
  </form>
  <div id="notice" class="notice" role="alert"></div>
</section>
<section id="source-panel" aria-labelledby="source-heading" tabindex="-1"><div class="source-header"><h2 id="source-heading">来源原文</h2><button id="close-source" type="button" class="secondary">关闭原文</button></div><p id="source-title" class="muted">点击回答下的来源，查看该版本的原文。</p><p id="source-version" class="version"></p><pre id="source-text"></pre></section>
</main>
<footer class="muted">近期完整问答和一份有界摘要帮助理解追问；每轮仍查资料原文。早期细节可能在压缩时丢失，资料版本也不能证明当前服务的实际配置。</footer>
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
let sourceTrigger = null;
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
  if (!response.ok) throw new Error(value.error || '资料操作未成功（' + response.status + '）');
  return value;
}
function busy() { return mutationBusy || Boolean(collection?.active_request_id); }
function updateControls() {
  const exists = Boolean(collection?.active_snapshot);
  const readonly = !selectedConversation || selectedConversation.readonly;
  const allowed = exists && !readonly && collection.authorized && collection.generation?.available;
  nodes['create-collection'].disabled = busy() || exists;
  nodes['use-recommendation'].disabled = !collection || busy() || exists;
  nodes.paths.disabled = busy() || exists;
  nodes.authorize.disabled = busy();
  nodes['save-authorization'].disabled = busy() || !exists;
  nodes['refresh-collection'].disabled = mutationBusy || !exists;
  nodes['new-conversation'].disabled = busy() || !exists;
  nodes['conversation-select'].disabled = mutationBusy || !exists;
  nodes.question.disabled = busy() || !allowed;
  nodes.ask.disabled = busy() || !allowed;
  nodes.stop.disabled = !collection?.active_request_id || mutationBusy;
}
function renderCollection() {
  nodes['collection-status'].textContent = collection.active_snapshot ? '已固定资料版本 · ' + collection.scope.length + ' 个文件' : '尚未创建资料集合';
  nodes['collection-version'].textContent = collection.source_commit || '';
  nodes.authorize.checked = Boolean(collection.authorized);
  nodes.scope.replaceChildren(...(collection.scope || []).map(path => element('li', path)));
  if (collection.active_snapshot) nodes.paths.value = collection.scope.join('\n');
  if (collection.limits?.question_chars) nodes.question.maxLength = collection.limits.question_chars;
  const generation = collection.generation || {};
  nodes['generation-status'].textContent = !collection.authorized && collection.active_snapshot
    ? '尚未授权发送本集合及资料对话上下文，当前不能生成回答。'
    : generation.reason || (generation.available ? 'Codex 可尝试受限资料生成；每次启动前仍会核验策略。' : '当前资料生成不可用。');
  nodes['generation-status'].classList.toggle('success', Boolean(generation.available && collection.authorized));
  const conversations = collection.conversations || [];
  nodes['conversation-select'].replaceChildren(...conversations.map((item, index) => {
    const label = (item.readonly ? '旧版／只读 · ' : '当前 · ') + item.snapshot_id.slice(0,12) + ' · 对话' + (index + 1);
    const option = element('option', label); option.value = item.conversation_id; return option;
  }));
  nodes['conversation-select'].value = selectedId;
  updateControls();
}
async function showSource(citation, trigger) {
  try {
    const value = await api('/api/docs/citations/' + encodeURIComponent(citation.citation_id));
    nodes['source-title'].textContent = value.path + ' · 第' + value.start_line + '–' + value.end_line + '行';
    nodes['source-version'].textContent = value.source_commit || '';
    nodes['source-text'].textContent = value.text;
    nodes['source-title'].scrollTop = 0;
    nodes['source-version'].scrollTop = 0;
    nodes['source-text'].scrollTop = 0;
    sourceTrigger = trigger;
    nodes['source-panel'].classList.add('source-open');
    nodes['source-panel'].focus({preventScroll:true});
  } catch (error) { notify(error.message); }
}
function renderAnswer(container, answer, citations) {
  if (answer) {
    for (const statement of answer.statements || []) container.append(element('p', statement.text));
    for (const text of answer.limitations || []) container.append(element('p', text, 'notice'));
  }
  for (const citation of citations || []) {
    if (!citation.citation_id) continue;
    const button = element('button', citation.path + (citation.section ? ' · ' + citation.section : '') + ' · 第' + citation.start_line + '–' + citation.end_line + '行', 'source-button secondary');
    button.type = 'button';
    button.addEventListener('click', () => showSource(citation, button));
    container.append(button);
  }
}
function renderTurn(turn) {
  const article = element('article');
  if (turn.request_id) article.dataset.requestId = turn.request_id;
  article.append(element('h3', '你'), element('p', turn.question, 'question'));
  const answer = element('div', undefined, 'answer');
  answer.append(element('h3', 'Codex · ' + (statusLabels[turn.status || turn.answer?.status] || '资料回答')));
  renderAnswer(answer, turn.answer, turn.citations || turn.answer?.citations);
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
  nodes['conversation-status'].textContent = conversation
    ? (conversation.readonly ? '旧资料对话只读，继续提问请切换当前版本。' : '当前资料对话') + ' · 资料 ' + conversation.snapshot_id.slice(0,12)
    : '创建资料集合后开始提问。';
  nodes['summary-panel'].hidden = !conversation?.summary;
  nodes['summary-coverage'].textContent = conversation?.summary ? '已概括 ' + conversation.summary.covered_turn_ids.length + ' 个较早问答轮；完整原记录仍保留。' : '';
  nodes['summary-text'].textContent = conversation?.summary?.text || '';
  const turns = conversation?.turns || [];
  const contents = turns.map(renderTurn);
  if (displayedRequest?.conversation_id === selectedId && !turns.some(turn => turn.request_id === displayedRequest.request_id)) {
    const item = renderTurn(displayedRequest);
    contents.push(item);
  }
  nodes.transcript.replaceChildren(...(contents.length ? contents : [element('p', '你的资料问题和带来源的回答会显示在这里。', 'empty')]));
  history.scrollTop = follow ? history.scrollHeight : scrollTop;
  renderedConversationId = conversationId;
  updateControls();
}
async function loadConversation(id) {
  if (!id) { selectedConversation = null; renderConversation(); return; }
  const value = await api('/api/docs/conversations/' + encodeURIComponent(id));
  if (selectedId !== id) return;
  selectedConversation = value;
  renderConversation();
}
async function loadCollection(forceActive=false) {
  const value = await api('/api/docs/collection');
  collection = value;
  const choices = value.conversations || [];
  if (forceActive || !choices.some(item => item.conversation_id === selectedId)) selectedId = value.active_conversation_id || '';
  renderCollection();
  await loadConversation(selectedId);
  if (value.active_request_id && pollingId !== value.active_request_id) startPolling(value.active_request_id);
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
      await loadCollection();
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
  mutationBusy = true; notify(''); updateControls();
  try { await operation(); }
  catch (error) { notify(error.message + '；未自动重试。'); }
  finally { mutationBusy = false; updateControls(); }
}
nodes['use-recommendation'].addEventListener('click', () => mutate(async () => {
  const value = await api('/api/docs/recommendation');
  nodes.commit.value = value.source_commit;
  nodes.paths.value = value.paths.join('\n');
  nodes['recommendation-status'].textContent = '已填入当前提交的 ' + value.paths.length + ' 个资料文件，请检查后创建。' +
    (value.missing_paths.length ? ' 此提交缺少以下推荐文件，未加入：' + value.missing_paths.join('、') : '');
}));
nodes['collection-form'].addEventListener('submit', event => {
  event.preventDefault();
  mutate(async () => {
    const paths = nodes.paths.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean);
    await api('/api/docs/collection', {commit:nodes.commit.value.trim(),paths,authorize_generation:nodes.authorize.checked});
    await loadCollection(true);
  });
});
nodes['refresh-collection'].addEventListener('click', () => mutate(async () => {
  await api('/api/docs/refresh', {commit:nodes.commit.value.trim(),expected_snapshot:collection.active_snapshot});
  displayedRequest = null;
  await loadCollection(true);
}));
nodes['save-authorization'].addEventListener('click', () => mutate(async () => {
  await api('/api/docs/authorization', {authorize_generation:nodes.authorize.checked});
  await loadCollection();
}));
nodes['new-conversation'].addEventListener('click', () => mutate(async () => {
  await api('/api/docs/conversations', {}); displayedRequest = null; await loadCollection(true);
}));
nodes['conversation-select'].addEventListener('change', () => {
  selectedId = nodes['conversation-select'].value;
  loadConversation(selectedId).catch(error => notify(error.message));
});
nodes['question-form'].addEventListener('submit', event => {
  event.preventDefault();
  mutate(async () => {
    if (busy() && collection?.active_request_id) return;
    const question = nodes.question.value.trim();
    if (!question || !selectedConversation || selectedConversation.readonly) return;
    const requestId = crypto.randomUUID().replaceAll('-', '');
    const request = await api('/api/docs/questions', {question,conversation_id:selectedId,snapshot_id:selectedConversation.snapshot_id,request_id:requestId});
    displayedRequest = request; nodes.question.value = '';
    collection.active_request_id = pendingStatuses.has(request.status) ? request.request_id : null;
    renderConversation({followLatest:true}); startPolling(request.request_id);
  });
});
nodes.stop.addEventListener('click', () => mutate(async () => {
  const id = collection?.active_request_id;
  if (id) { await api('/api/docs/questions/' + encodeURIComponent(id) + '/stop', {}); startPolling(id); }
}));
nodes.reload.addEventListener('click', () => loadCollection().catch(error => notify(error.message)));
nodes['close-source'].addEventListener('click', () => {
  nodes['source-panel'].classList.remove('source-open');
  if (sourceTrigger?.isConnected) sourceTrigger.focus({preventScroll:true});
});
loadCollection().catch(error => { notify(error.message); nodes['collection-status'].textContent = '资料状态不可用'; });
</script>
</body>
</html>"""
