"""Local delivery dialog. The page mounts this outside the chat composer."""

from .delivery_watch_panel import WATCH_BAR, WATCH_CONTENT, WATCH_SCRIPT, WATCH_STYLES


DELIVERY_STYLES = r"""
    .topbar:has(#delivery-open:not([hidden])), .tools:has(#delivery-open:not([hidden])) { flex-wrap:wrap;gap:8px; }
    .topbar:has(#delivery-check-open:not([hidden])), .tools:has(#delivery-check-open:not([hidden])) { flex-wrap:wrap;gap:8px; }
    #delivery-check-open,#delivery-open {
      display:inline-flex;align-items:center;gap:6px;padding:7px 12px;border-radius:9px;
      color:var(--green);background:#183029;border:1px solid #325848;font-size:13px;cursor:pointer;
    }
    #delivery-actions {
      margin:0 0 0 auto;padding:0;width:min(680px,100vw);max-width:100vw;height:100dvh;max-height:100dvh;
      background:var(--panel);color:var(--text);border:none;border-left:1px solid #39414e;
      box-shadow:-16px 0 64px #0006;overflow-wrap:anywhere;overscroll-behavior:contain;
      --pad:clamp(14px,4vw,24px);font-size:13px;
    }
    #delivery-actions[open] { display:flex;flex-direction:column; }
    #delivery-actions::backdrop { background:#06080ca8; }
    #delivery-actions header,#delivery-actions .delivery-row {
      display:flex;align-items:center;gap:10px;justify-content:space-between;
    }
    #delivery-actions header { padding:16px var(--pad);border-bottom:1px solid var(--line); }
    #delivery-actions h2 { margin:0;font-size:18px; }
    #delivery-target { color:var(--green);font:13px/1.6 Consolas,monospace; }
    #delivery-actions button {
      border:1px solid #39414e;border-radius:9px;background:var(--panel2);padding:8px 12px;cursor:pointer;
    }
    #delivery-actions #delivery-close { flex:none;border:none;font-size:20px;padding:2px 10px; }
    #delivery-open:hover,#delivery-actions button:enabled:hover { filter:brightness(1.22); }
    #delivery-actions button:disabled { cursor:not-allowed;opacity:.5; }
    #delivery-actions :focus-visible,#delivery-open:focus-visible { outline:2px solid var(--accent);outline-offset:1px; }
    #delivery-check-open { color:var(--accent);background:#202d3d;border-color:#394e69; }
    #delivery-check-open:focus-visible { outline:2px solid var(--accent); }
    #delivery-facts article { border-top:1px solid var(--line);padding:14px 0;line-height:1.65; }
    #delivery-facts article span { font-size:12px;margin-left:12px;color:#b8c5d9; }
    #delivery-facts article span.ok { color:var(--green); }
    #delivery-facts article span.wait { color:var(--accent); }
    #delivery-facts article span.block { color:#ffbf92; }
    #delivery-facts p { margin:6px 0 0;font-size:13px; }
    #delivery-facts details { margin:12px 0 18px; }
    #delivery-facts summary { cursor:pointer; }
    #delivery-facts code { display:block;white-space:pre-wrap;margin-top:8px;line-height:1.65; }
    #delivery-actions #delivery-recheck { color:var(--accent);border-color:#526985; }
    #delivery-content { overflow-y:auto;flex:1;min-height:min(22dvh,110px);padding:var(--pad); }
    #delivery-last,#delivery-note,#delivery-blocked { white-space:pre-wrap; }
    #delivery-last { margin-bottom:12px;color:var(--muted); }
    #delivery-last.warning { color:#ffda9d; }
    #delivery-note { padding:12px;border-left:3px solid var(--accent);background:#202d3d;margin-bottom:16px; }
    #delivery-note.warning { color:#ffda9d;border-color:#ffcb78;background:#332b20; }
    #delivery-note.success { color:var(--green);border-color:var(--green);background:#183029; }
    #delivery-actions a { color:var(--accent);display:inline-block;margin-bottom:12px; }
    #delivery-editor { border:none;margin:0;padding:0;min-width:0; }
    #delivery-state {
      display:grid;grid-template-columns:auto minmax(0,1fr);gap:8px 18px;margin:0 0 18px;
      padding:14px 16px;border:1px solid var(--line);border-radius:12px;background:var(--panel2);
    }
    #delivery-state dt { color:var(--muted); }
    #delivery-state dd { margin:0; }
    #delivery-branch { font-weight:650;font-size:14px;color:var(--accent); }
    #delivery-create h3 { margin:0;font-size:15px; }
    #delivery-actions #delivery-branch-notice { color:var(--text); }
    #delivery-actions #delivery-branch-notice.warning { color:#ffda9d; }
    #delivery-branch-options { margin:14px 0;padding:0;border:0;min-width:0; }
    #delivery-branch-options legend { font-weight:650;padding:0; }
    #delivery-branch-options label {
      display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 10px;cursor:pointer;
      border-radius:10px;border:1px solid var(--line);padding:10px 12px;margin-top:8px;
    }
    #delivery-branch-options input { margin:3px 0 0;accent-color:var(--accent); }
    #delivery-branch-options span { grid-column:2;color:var(--muted);font-size:12px;line-height:1.6; }
    #delivery-branch-options label:has(:checked) { border-color:var(--accent);background:#202d3d; }
    #delivery-branch-options label:has(#delivery-branch-backup:checked) { border-color:#ffcb78;background:#332b20; }
    #delivery-branch-changes,#delivery-backup { margin:12px 0; }
    #delivery-branch-changes summary,#delivery-backup summary { cursor:pointer;color:var(--accent); }
    #delivery-branch-files { max-height:24dvh;overflow:auto;list-style:none;padding:0; }
    #delivery-branch-files li { display:flex;gap:10px;padding:5px 0; }
    #delivery-branch-files small { flex:none;color:var(--muted); }
    #delivery-branch-files code { white-space:pre-wrap; }
    #delivery-actions #delivery-backup-check { display:block;font:13px/1.55 Consolas,monospace;overflow-wrap:anywhere; }
    #delivery-head,#delivery-actions p,#delivery-count { color:var(--muted);font-size:12px; }
    #delivery-head { font:12px/1.7 Consolas,monospace; }
    #delivery-tabs { display:flex;gap:4px;background:var(--bg);padding:4px;border-radius:12px;margin:18px 0 12px; }
    #delivery-tabs button { flex:1;background:none;border-color:transparent;color:var(--muted);padding:8px 0; }
    #delivery-tabs button[aria-pressed=true] { color:#d2e4ff;background:#27374e;border-color:#394f6d;font-weight:650; }
    #delivery-actions p { margin:8px 0 16px;line-height:1.7; }
    #delivery-blocked { color:#ffda9d;margin:12px 0; }
    #delivery-files { max-height:35dvh;overflow:auto;margin-top:8px;background:var(--bg);border-radius:9px; }
    #delivery-files label { display:flex;align-items:center;gap:10px;padding:10px;cursor:pointer; }
    #delivery-files label+label { border-top:1px solid var(--line); }
    #delivery-files label:hover { background:#202b3b; }
    #delivery-files input { flex:none;width:16px;height:16px;margin:0;accent-color:var(--accent); }
    #delivery-files small { flex:none;color:var(--accent);font-size:12px; }
    #delivery-files small.new { color:var(--green); }
    #delivery-files small.deleted,#delivery-files small.unsupported { color:#ffaaa6; }
    #delivery-files code { white-space:pre-wrap; }
    #delivery-actions .delivery-field { display:block;margin-top:16px; }
    #delivery-actions textarea,#delivery-title,#delivery-summary,#delivery-new-branch {
      width:100%;padding:10px 12px;border:1px solid #39414e;border-radius:9px;
      background:var(--bg);color:var(--text);font:inherit;margin:6px 0 0;
    }
    #delivery-summary { overflow:auto;white-space:pre-wrap;font:13px/1.6 Consolas,monospace;tab-size:4; }
    #delivery-deadline { color:#ffda9d;font-variant-numeric:tabular-nums; }
    #delivery-buttons {
      display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;
      padding:14px var(--pad);border-top:1px solid var(--line);
    }
    #delivery-actions #delivery-preview { background:var(--accent);color:var(--bg);font-weight:650; }
    #delivery-actions #delivery-confirm { background:#ffd493;color:var(--bg);font-weight:650; }
    /* A second click in the confirm slot cannot stop the dispatched request. */
    #delivery-stop,#delivery-reconcile,#delivery-continue { grid-column:2; }
    @media (max-width:760px) {
      #delivery-open { font-size:12px;padding:6px 9px; }
      #delivery-actions textarea,#delivery-title,#delivery-new-branch { font-size:16px; }
      #delivery-buttons button { white-space:normal;overflow-wrap:anywhere; }
    }
""" + WATCH_STYLES

DELIVERY_DIALOG = WATCH_BAR + r"""
  <dialog id="delivery-actions" aria-labelledby="delivery-heading">
    <header>
      <div><h2 id="delivery-heading">交付开发分支</h2><div id="delivery-target"></div></div>
      <button id="delivery-close" type="button" aria-label="关闭交付面板" autofocus>×</button>
    </header>
    <div id="delivery-content">
      <div id="delivery-note" role="status" hidden></div>
      <div id="delivery-last" hidden></div>
      <a id="delivery-link" target="_blank" rel="noopener noreferrer" hidden></a>
      <details id="delivery-backup" hidden>
        <summary>查看本地备份与恢复方法</summary>
        <p>先核对操作结果、备份目录里的 README.md 和 files/ 下的原文件。备份未加密，请妥善保管。</p>
        <p>恢复前，请在同一仓库选择与创建时起点相同、工作区干净的开发分支。</p>
        <label for="delivery-backup-check">在仓库根目录的 PowerShell 中执行以下命令，只检查能否恢复。</label>
        <textarea id="delivery-backup-check" rows="4" readonly spellcheck="false" aria-label="备份恢复检查命令"></textarea>
        <p>检查通过且确认要恢复时，去掉命令中的 --check 再运行。检查失败请停止，按 README.md 核对。</p>
      </details>
""" + WATCH_CONTENT + r"""
      <section id="delivery-facts" aria-label="合入核对明细" hidden></section>
      <fieldset id="delivery-editor" hidden>
        <dl id="delivery-state">
          <dt>当前分支</dt><dd id="delivery-branch"></dd>
          <dt>最新提交</dt><dd id="delivery-head"></dd>
          <dt>工作区</dt><dd id="delivery-workspace"></dd>
        </dl>
        <section id="delivery-create" hidden>
          <h3>从本地 main 创建开发分支</h3>
          <p id="delivery-branch-notice"></p>
          <div id="delivery-branch-field">
            <label class="delivery-field">新分支名称
              <input id="delivery-new-branch" type="text" maxlength="160" autocomplete="off" spellcheck="false"
                     aria-describedby="delivery-branch-hint">
            </label>
            <p id="delivery-branch-hint">默认使用打开面板时的本地时间。可改为便于识别的名称，如 feat/clock。</p>
            <fieldset id="delivery-branch-options" hidden disabled>
              <legend>如何处理当前改动？</legend>
              <label>
                <input type="radio" id="delivery-branch-keep" name="delivery-branch-mode" value="keep" autocomplete="off" checked>
                <strong>保留改动并创建</strong>
                <span>切换后在新分支继续编辑，工作区文件保持原样。</span>
              </label>
              <label>
                <input type="radio" id="delivery-branch-backup" name="delivery-branch-mode" value="backup" autocomplete="off">
                <strong>放弃当前改动并创建</strong>
                <span>仅限普通文本。先在本机仓库外备份，再切换到新分支，按本地 main 还原已跟踪文件，移走未跟踪的普通文件。忽略项不动，改动可从备份恢复。</span>
              </label>
              <details id="delivery-branch-changes">
                <summary>查看改动文件</summary>
                <ul id="delivery-branch-files" tabindex="0"></ul>
              </details>
            </fieldset>
          </div>
        </section>
        <div id="delivery-tabs" role="group" aria-label="选择一个交付动作">
          <button type="button" id="delivery-tab-commit">本地提交</button>
          <button type="button" id="delivery-tab-push">推送分支</button>
          <button type="button" id="delivery-tab-pr">创建 PR</button>
        </div>
        <div id="delivery-commit">
          <p>按完整文件提交，最多选择 100 个。未选改动留在本地。提交后不会自动推送。</p>
          <div id="delivery-blocked"></div>
          <div class="delivery-row"><strong>未提交的改动</strong><span id="delivery-count"></span></div>
          <div id="delivery-files"></div>
          <label class="delivery-field">提交说明
            <textarea id="delivery-message" rows="3" maxlength="2000" autocomplete="off" spellcheck="false" placeholder="说明本次修改及原因"></textarea>
          </label>
        </div>
        <div id="delivery-push" hidden>
          <p>推送到 GitHub 上的同名开发分支。请核对全部待推提交，包括之前的提交。已有 PR 可能随之更新。</p>
        </div>
        <div id="delivery-pr" hidden>
          <p>从已推送的同名分支向 main 创建 PR。不会推送本地改动或合入分支。已有匹配的 PR 时仅显示链接。</p>
          <label class="delivery-field">PR 标题
            <input id="delivery-title" type="text" maxlength="180" autocomplete="off" spellcheck="false">
          </label>
          <label class="delivery-field">PR 正文（可选）
            <textarea id="delivery-body" rows="7" maxlength="8000" autocomplete="off" spellcheck="false"></textarea>
          </label>
        </div>
        <p>仅在本机预览，不发送到对话或模型。预览最长等待 120 秒。</p>
      </fieldset>
      <section id="delivery-review" hidden>
        <div class="delivery-row"><strong id="delivery-action"></strong><span id="delivery-deadline"></span></div>
        <p>请核对下方目标和完整内容。仅执行本次确认的动作。修改前请先取消预览。</p>
        <pre id="delivery-summary" tabindex="0"></pre>
      </section>
    </div>
    <footer id="delivery-buttons">
      <button type="button" id="delivery-recheck" hidden>重新核对</button>
      <button type="button" id="delivery-reload" hidden>重置并刷新</button>
      <button type="button" id="delivery-preview" hidden></button>
      <button type="button" id="delivery-confirm" hidden></button>
      <button type="button" id="delivery-cancel" hidden>取消并返回</button>
      <button type="button" id="delivery-stop" hidden>请求停止并核对</button>
      <button type="button" id="delivery-reconcile" hidden>核对结果</button>
      <button type="button" id="delivery-continue" hidden>重新读取分支和文件</button>
    </footer>
  </dialog>
"""

DELIVERY_SCRIPT = r"""
  const el = name => document.getElementById("delivery-" + name);
  const dialog = el("actions"), open = el("open"), editor = el("editor");
  if (!dialog) return;
  const tabs = ["commit","push","pr"];
  const actions = {commit:"本地提交", push:"推送分支", pr:"创建 PR", branch:"创建并切换分支"};
  const statuses = {modified:"修改", new:"新增", deleted:"删除（不支持）", unsupported:"不支持"};
  let current = null, allowed = [], checkEnabled = false;

  // Bind each request (including late cancellation) to the panel that started it.
  async function post(panel, action, extra = {}) {
    try {
      const response = await fetch("/api/delivery/actions/" + action, {
        method:"POST", mode:"same-origin", redirect:"error", cache:"no-store",
        headers:{"Content-Type":"application/json", "X-Capability-Token":capabilityToken},
        body:JSON.stringify({...panel.context, ...extra}), keepalive:action === "cancel",
        // Both endpoints are local. A lost start response must not
        // hide the stop button for the full GitHub request deadline.
        signal:AbortSignal.timeout(action === "watch-start" || action === "watch-status" ? 5000 : 120000)
      });
      const data = await response.json();
      if (response.ok && data && typeof data === "object" && !Array.isArray(data)) return data;
      if (data.error) return {error:data.error, backup_id:data.backup_id, pending:data.pending === true ||
        (action === "confirm" && response.status >= 500)};
    } catch {
      // A lost reply says nothing about a write already dispatched.
    }
    return {error:"请求超时或连接中断。" + (action === "confirm" ? "操作结果待核对。" : ""),
            pending:action === "confirm"};
  }

  function receipt(status, message, historical) {
    if (status === "verified" && !historical) return {message, tone:"success"};
    const prefix = historical ? "历史记录 · " : "";
    let label = "结果未分类";
    if (status === "verified") label = "已核实成功";
    else if (status === "denied") label = "操作未成功";
    else if (status === "observed") label = "目标已存在，执行来源未确认";
    return {message:prefix + label + "\n" + message, tone:status === "verified" ? "" : "warning"};
  }

  function backupDetails(id) {
    const valid = typeof id === "string" && /^[a-f0-9]{32}$/.test(id);
    el("backup").open = false;
    el("backup").hidden = !valid;
    // The host supplies an opaque identifier, never a command or a path.
    el("backup-check").value = valid ?
      'git apply --check --whitespace=nowarn "$env:LOCALAPPDATA\\CoAgent-Delivery\\branch-backups\\' + id + '\\changes.patch"' : "";
  }

  function view(phase, message = "", tone = "", url = "", backupId = "") {
    if (current.b1) watch.clearView();
    current.phase = phase;
    backupDetails(phase === "edit" ? current.lastBackup : backupId);
    if (phase === "edit" && current.action === "branch") resetBranchChoice();
    el("note").hidden = !message;
    el("note").className = tone;
    el("note").textContent = message;
    el("content").scrollTop = 0;
    editor.hidden = phase !== "edit" && phase !== "preview";
    editor.disabled = phase !== "edit";
    el("review").hidden = phase !== "review";
    el("facts").hidden = phase !== "checked";
    el("facts").replaceChildren();
    el("recheck").hidden = !current.checkEnabled || !(phase === "checked" ||
      (phase === "result" && url && !current.checkOnly));
    el("recheck").textContent = phase === "checked" ? "重新核对" : "检查合入条件";
    if (phase !== "review") el("summary").textContent = "";
    el("reload").hidden = phase !== "edit";
    el("preview").hidden = phase !== "edit" || (current.action === "branch" && !!current.blocked);
    el("confirm").hidden = el("cancel").hidden = phase !== "review";
    el("stop").hidden = phase !== "confirm";
    el("reconcile").hidden = phase !== "pending";
    el("continue").hidden = phase !== "result";
    el("buttons").hidden = !["edit","review","confirm","pending","result","checked"].includes(phase);
    // Keep an earlier PR link with its own receipt, never with a new preview or result.
    const previous = phase === "edit" && current.previous;
    el("last").hidden = !previous;
    el("last").className = previous ? previous.tone : "";
    el("last").textContent = previous ? previous.message : "";
    if (previous) url = previous.url;
    const link = el("link");
    link.hidden = true;
    link.textContent = "";
    link.removeAttribute("href");
    if (typeof url === "string" && url) {
      const pr = /^https:\/\/github\.com\/([a-zA-Z0-9-]+\/[a-zA-Z0-9._-]+)\/pull\/([1-9]\d*)$/.exec(url);
      if (pr && pr[1].toLowerCase() === current.repo.toLowerCase()) {
        link.href = url;
        link.textContent = "在 GitHub 查看 PR #" + pr[2] + " ↗";
        link.hidden = false;
      }
    }
  }

  function pending(reason, backupId) {
    view("pending", reason + "\n请核对最近一条交付记录，避免重复执行。", "warning", "", backupId);
  }

  function available(list) {
    if (!Array.isArray(list) || (list.includes("branch") && !list.includes("commit"))) return [];
    // Reject the entire policy on unknown entries or duplicates.
    const known = Object.keys(actions).filter(name => list.includes(name));
    return known.length === list.length ? known : [];
  }

  function sync(card) {
    allowed = card?.actions === true ? available(card.allowed_actions) : [];
    const shared = card && card.room === selectedConversation && card.version &&
                   card.repo && !textChat?.active() && !textChat?.sharedUnavailable();
    checkEnabled = !!shared && card.merge_check === true;
    el("check-open").hidden = !checkEnabled;
    open.hidden = !(allowed.length && shared);
    const b1 = checkEnabled && card.b1 === true;
    if (current && (!shared || current.checkEnabled !== checkEnabled || current.b1 !== b1 || current.repo !== card.repo ||
        current.allowed.join() !== allowed.join() ||
        current.context.conversation_id !== card.room || current.context.delivery_version !== card.version)) {
      dismiss();
    }
    watch.sync(b1 ? card : null);
  }

  function resetEditor() {
    resetBranchChoice();
    el("branch-options").hidden = el("branch-options").disabled = true;
    el("branch-changes").open = false;
    el("branch-files").replaceChildren();
    el("files").replaceChildren();
    for (const name of ["message","title","body"]) el(name).value = "";
    for (const name of ["branch","head","workspace","branch-notice","blocked","count"]) el(name).textContent = "";
  }

  function dismiss() {
    if (!current) return;
    const panel = current;
    clearInterval(panel.timer);
    if (panel.phase === "review") post(panel, "cancel", {preview_id:panel.previewId});
    view("closed");
    current = null;
    resetEditor();
    el("new-branch").value = "";
    el("target").textContent = "";
    window.removeEventListener("pagehide", dismiss);
    dialog.close();
  }

  function contextFor(card) {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    const panel_id = Array.from(bytes, n => n.toString(16).padStart(2,"0")).join("");
    return {conversation_id:card.room, delivery_version:card.version, panel_id};
  }

  open.onclick = () => launch(false);
  el("check-open").onclick = () => launch(true);
  function defaultBranchName() {
    const now = new Date(Date.now());
    const two = n => String(n).padStart(2,"0");
    return "feat/" + now.getFullYear() + two(now.getMonth() + 1) + two(now.getDate()) + "-" +
      two(now.getHours()) + two(now.getMinutes()) + two(now.getSeconds());
  }

  function launch(checkOnly, resume = false) {
    if (current || (!resume && (checkOnly ? el("check-open").hidden : open.hidden))) return;
    current = {repo:deliveryState.repo, allowed, checkEnabled, checkOnly, context:contextFor(deliveryState),
      b1:checkEnabled && deliveryState.b1 === true};
    // Capture once, before inspect. A refresh must respect even an intentionally cleared input.
    el("new-branch").value = defaultBranchName();
    el("target").textContent = current.repo;
    window.addEventListener("pagehide", dismiss);
    el("heading").textContent = checkOnly ? "检查合入条件" : "交付开发分支";
    dialog.showModal();
    if (resume) return watch.resume();
    return checkOnly ? check() : inspect();
  }
  dialog.oncancel = event => { event.preventDefault(); dismiss(); };
  el("close").onclick = dismiss;
  // Keep Enter available for multiline text, never as an implicit action.
  open.onkeydown = dialog.onkeydown = event => {
    if (event.key === "Enter" && event.target.tagName === "BUTTON") event.preventDefault();
  };

  function runLink(id) {
    const link = textElement("a", "", "查看本次运行 ↗");
    link.href = "https://github.com/" + current.repo + "/actions/runs/" + id;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }

  async function check() {
    const panel = current;
    panel.checkOnly = true;
    el("heading").textContent = "检查合入条件";
    view("checking", "正在核对当前分支、GitHub PR 和 Windows 检查…");
    const data = await post(panel, "check");
    if (current !== panel || panel.phase !== "checking") return;
    if (data.error || data.repo !== panel.repo || !Array.isArray(data.rows))
      return view("checked", data.error || "无法确认检查结果，请重新核对。", "warning");
    const states = {none:"未找到此分支指向 main 的 PR。请先检查是否已创建。",
      ambiguous:"匹配到多份 PR，无法唯一定位。请在 GitHub 核对。",
      open:"仅核对当前状态，工作台不会执行合入。",
      merged:"此 PR 已合入。这里只显示远端记录，本地分支未同步。",
      closed:"此 PR 已关闭，未合入。"};
    const number = Number.isSafeInteger(data.number) && data.number > 0 ? data.number : null;
    const pr = number ? "https://github.com/" + panel.repo + "/pull/" + number : "";
    view("checked", (number ? "PR #" + number + " · " : "") + (states[data.state] || "无法确认 PR 状态。"),
         number ? "" : "warning", pr);
    const facts = el("facts");
    facts.append(textElement("strong","",data.branch + " → main"),
      textElement("p","", "快照时间 · " + data.checked_at + "　变更后请重新核对。"));
    const versions = document.createElement("details");
    const summary = data.source ? "源 " + data.source.slice(0,8) + " → 目标 " + data.base.slice(0,8) :
      "本地 HEAD " + data.head.slice(0,8);
    const refs = [["本地",data.head],["PR 源",data.source],["目标",data.base],["预合并",data.candidate]];
    versions.append(textElement("summary","",summary + " · 查看版本"),
      textElement("code","",refs.filter(([,v]) => v).map(([name,v]) => name + "  " + v).join("\n")));
    facts.append(versions);
    const labels = {ok:"已核实", wait:"等待中", block:"未满足", unknown:"无法核实"};
    for (const row of data.rows) {
      const item = document.createElement("article");
      item.append(textElement("strong","",row.label), textElement("span",row.state,labels[row.state]),
        textElement("p","",row.detail));
      facts.append(item);
    }
    if (Number.isSafeInteger(data.run_id) && data.run_id > 0) facts.append(runLink(data.run_id));
    if (panel.b1 && number) watch.checked(data);
  }
  el("recheck").onclick = () => {
    if (current?.checkEnabled && !el("recheck").hidden) return check();
  };

  async function inspect(preferred, created = "", backupId = "") {
    const panel = current;
    resetEditor();
    view("inspect", "正在读取分支和未提交的文件…");
    const data = await post(panel, "inspect");
    if (current !== panel) return;
    const latest = data.repo === panel.repo ? data.backup_id : "";
    if (data.pending) return pending(data.error || data.pending, latest);
    if (data.error || data.repo !== panel.repo || typeof data.branch !== "string" || !data.branch ||
        typeof data.head !== "string" || !/^[a-f0-9]{40}$/.test(data.head) || !Array.isArray(data.files)) {
      const reason = data.error || (data.repo !== panel.repo ?
        "仓库与登记不符，请重新核对。" : "无法核对分支及工作区，请重新读取。");
      return view("result", created ? created + "\n刷新失败。" + reason : reason, "warning", "", backupId);
    }
    if (created && (data.branch !== panel.newBranch || data.head !== panel.head))
      return view("result", "切换后分支或提交又有变化，请重新读取后核对。\n上次回执 · " + created, "warning", "", backupId);
    panel.lastBackup = backupId || latest;
    panel.previous = data.last_result && data.last_result !== created ?
      {...receipt(data.last_status, data.last_result, true), url:data.last_url} : null;
    el("branch").textContent = data.branch;
    el("head").textContent = data.head;
    el("workspace").textContent = data.blocked ? "需先核对" :
      data.files.length ? data.files.length + " 个文件有改动" : "干净";
    if (data.branch === "main") {
      prepareBranch(panel, data);
      choose("branch");
    } else {
      prepareFiles(panel, data);
      choose(tabs.includes(preferred) && panel.allowed.includes(preferred) ? preferred : panel.allowed[0]);
    }
    view("edit", created, created ? "success" : "");
  }
  el("reload").onclick = el("continue").onclick = () => inspect();

  function prepareBranch(panel, data) {
    panel.head = data.head;
    panel.choices = [];
    panel.blocked = data.blocked || "";
    if (!panel.allowed.includes("branch")) {
      const required = [...new Set(["branch","commit",...panel.allowed])].join(",");
      panel.blocked += "尚未启用创建分支。需要同时启用 branch 和 commit，启动参数可用 --delivery-actions=" + required + "。";
    } else if (!panel.blocked && data.can_create_branch !== true) {
      panel.blocked = "当前无法创建分支，请刷新状态后核对。";
    }
    el("branch-notice").className = panel.blocked ? "warning" : "";
    el("branch-notice").textContent = panel.blocked || (data.files.length ?
      "默认保留当前改动。两种方式都只在本机切换分支，不会提交或推送。" :
      "先切换到开发分支，再提交改动。切换不会提交或推送。");
    el("branch-field").hidden = el("new-branch").disabled = !!panel.blocked;
    if (panel.blocked || !data.files.length) return;
    el("branch-options").hidden = el("branch-options").disabled = false;
    for (const {path,status} of data.files) {
      const item = document.createElement("li");
      const state = status === "deleted" ? "删除" : statuses[status];
      item.append(textElement("small","",state),textElement("code","",path));
      el("branch-files").append(item);
    }
  }

  function resetBranchChoice() {
    el("branch-keep").checked = true;
    el("branch-backup").checked = false;
    el("preview").textContent = "预览" + actions.branch;
  }

  function backupSelected() {
    return !el("branch-options").disabled && el("branch-backup").checked;
  }

  function prepareFiles(panel, data) {
    panel.blocked = data.blocked || (!data.files.length ? "没有未提交的改动。" : "");
    el("blocked").textContent = panel.blocked;
    el("message").disabled = !!panel.blocked;
    panel.choices = data.files.map(({path,status}) => {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.autocomplete = "off";
      input.checked = false;
      input.disabled = !!panel.blocked || !["new","modified"].includes(status);
      label.append(input, textElement("small", status, statuses[status]), textElement("code","",path));
      el("files").append(label);
      return {input,path};
    });
  }

  function choose(action) {
    current.action = action;
    const create = action === "branch";
    el("create").hidden = !create;
    el("tabs").hidden = create;
    el("reload").textContent = create ? "刷新状态" : "重置并刷新";
    for (const name of tabs) {
      el(name).hidden = action !== name;
      el("tab-" + name).hidden = create || !current.allowed.includes(name);
      el("tab-" + name).setAttribute("aria-pressed", String(action === name));
    }
    el("preview").textContent = "预览" + actions[action];
    updateChoices();
  }
  for (const name of tabs) el("tab-" + name).onclick = () => {
    if (current.phase === "edit" && current.action !== "branch" && current.allowed.includes(name)) choose(name);
  };

  function updateChoices() {
    const {action,choices,blocked} = current;
    if (action === "branch") {
      el("preview").textContent = backupSelected() ? "预览备份后清理并创建分支" : "预览" + actions.branch;
      el("preview").disabled = !!blocked || !el("new-branch").value.trim();
      return;
    }
    const count = choices.filter(choice => choice.input.checked).length;
    el("count").textContent = "已选 " + count + " / " + choices.length;
    el("preview").disabled = (action === "commit" && (!!blocked || !count || count > 100 || !el("message").value.trim())) ||
      (action === "pr" && !el("title").value.trim());
  }
  editor.oninput = updateChoices;

  function selection({action,choices,head}) {
    if (action === "branch") {
      const request = {action, name:el("new-branch").value, head};
      if (backupSelected()) request.mode = "backup";
      return request;
    }
    if (action === "commit") return {action, message:el("message").value,
      paths:choices.filter(item => item.input.checked).map(item => item.path)};
    if (action === "pr") return {action, title:el("title").value, body:el("body").value};
    return {action};
  }

  el("preview").onclick = async () => {
    const panel = current;
    if (panel.phase !== "edit" || el("preview").disabled) return;
    const request = selection(panel);
    view("preview", "正在核对目标和完整内容，尚未执行…");
    const data = await post(panel, "preview", request);
    if (current !== panel) {
      if (data.preview_id) post(panel, "cancel", {preview_id:data.preview_id});
      return;
    }
    if (data.pending) return pending(data.error, data.backup_id);
    if (data.error) return view("edit", data.error, "warning");
    if (data.existing_url) return view("result", data.summary, "", data.existing_url);
    if (!data.summary || !data.preview_id || !(data.expires_in > 0))
      return view("edit", "未取得有效预览，请重新预览。", "warning");

    panel.previewId = data.preview_id;
    if (request.action === "branch") panel.newBranch = request.name;
    panel.deadline = Date.now() + data.expires_in * 1000;
    const action = request.mode === "backup" ? "备份后清理并创建分支" : actions[panel.action];
    el("action").textContent = "核对" + action;
    el("summary").textContent = data.summary;
    el("confirm").textContent = "确认" + action;
    view("review");
    el("cancel").focus();
    panel.timer = setInterval(updateDeadline, 1000);
    updateDeadline();
  };

  function updateDeadline() {
    const seconds = Math.ceil((current.deadline - Date.now()) / 1000);
    if (seconds <= 0) return cancelPreview(true);
    el("deadline").textContent = seconds + " 秒后过期";
  }

  async function cancelPreview(expired) {
    const panel = current;
    if (panel.phase !== "review") return;
    clearInterval(panel.timer);
    view("cancel", expired ? "预览已过期。" : "正在取消预览…");
    const preview_id = panel.previewId;
    panel.previewId = null;
    const result = await post(panel, "cancel", {preview_id});
    if (current !== panel) return;
    if (result.pending) return pending(result.error, result.backup_id);
    if (!result.ok) return view("edit", "本页预览已作废。" + result.error, "warning");
    view("edit", expired ? "预览已过期，请重新预览。" : "已取消预览，未执行。");
  }
  el("cancel").onclick = () => cancelPreview(false);

  async function execute(action) {
    const panel = current;
    const confirm = action === "confirm";
    if (panel.phase !== (confirm ? "review" : "pending")) return;
    if (confirm && Date.now() >= panel.deadline) return cancelPreview(true);
    clearInterval(panel.timer);
    view(action, confirm ? "确认请求已发出。关闭面板不会撤回操作，离开后请重新打开核对结果。" : "正在核对上次操作，不会重新执行。");
    el("stop").disabled = false;
    const preview_id = panel.previewId;
    const result = await post(panel, action, confirm ? {preview_id} : {});
    if (current !== panel || panel.phase !== action || panel.previewId !== preview_id) return;
    if (!confirm && panel.b1) watch.reconciled();
    panel.previewId = null;
    if (result.pending || (!confirm && result.error)) return pending(result.error, result.backup_id);
    if (result.error) return view("result", result.error, "warning", "", result.backup_id);
    if (confirm && result.status !== "verified") return pending("操作结果缺少核实回执，请先核对。", result.backup_id);
    const {message, tone} = receipt(result.status, result.message, result.historical);
    if (confirm && panel.action === "branch" && tone === "success") return inspect("commit", message, result.backup_id);
    view("result", message, tone, result.url, result.backup_id);
  }
  el("confirm").onclick = () => execute("confirm");
  el("reconcile").onclick = () => execute("reconcile");

  el("stop").onclick = async () => {
    const panel = current;
    if (panel.phase !== "confirm" || el("stop").disabled) return;
    el("stop").disabled = true;
    view("confirm", "正在请求停止。已发出的操作可能生效。", "warning");
    const preview_id = panel.previewId;
    const result = await post(panel, "cancel", {preview_id});
    if (current !== panel || panel.phase !== "confirm" || panel.previewId !== preview_id) return;
    panel.previewId = null;
    pending(result.error || "已请求停止，操作仍可能生效。", result.backup_id);
  };

""" + WATCH_SCRIPT + r"""
  // A failed chat poll shouldn't throw away an outstanding write or its recovery controls.
  return {sync, disconnected() { open.hidden = el("check-open").hidden = true; }};
"""
