"""B1 controls for the local delivery dialog, outside the composer and message history."""

WATCH_STYLES = r"""
    #delivery-watch-bar,.watch-row { display:flex;align-items:center;gap:8px;flex-wrap:wrap; }
    #delivery-watch-open {
      font-size:12px;padding:7px 10px;background:#202d3d;border:1px solid #394e69;
      border-radius:9px;color:var(--accent);cursor:pointer;
    }
    #delivery-watch-open.notice { color:#ffda9d;background:#332b20;border-color:#725228; }
    #delivery-watch-open:focus-visible { outline:2px solid var(--accent); }
    #delivery-watch-entry { margin:0 0 16px; }
    #delivery-watch-form,#delivery-watch-task { line-height:1.65; }
    #delivery-watch-form label,#delivery-watch-task label {
      display:flex;align-items:flex-start;gap:9px;padding:8px 0;cursor:pointer;
    }
    #delivery-actions .watch-choice { width:16px;height:16px;flex:none;margin:3px 0 0;accent-color:var(--accent); }
    #delivery-watch-files { max-height:25dvh;overflow:auto;padding:0 12px;margin:8px 0 12px; }
    #delivery-watch-files,#delivery-watch-diff { background:var(--bg);border-radius:9px; }
    #delivery-watch-files code,#delivery-actions .watch-text { white-space:pre-wrap;overflow-wrap:anywhere; }
    #delivery-watch-form summary,#delivery-watch-history summary { cursor:pointer;color:var(--accent); }
    #delivery-watch-form select { max-width:100%;margin:8px 0; }
    #delivery-watch-diff {
      font:13px/1.6 Consolas,monospace;max-height:45dvh;padding:12px;overflow:auto;
      tab-size:4;white-space:pre-wrap;overflow-wrap:anywhere;
    }
    #delivery-actions .watch-primary { color:var(--bg);background:var(--accent);font-weight:650; }
    #delivery-actions #delivery-watch-stop { margin-left:auto;color:#ffc2c2;border-color:#78454a; }
    #delivery-actions #delivery-watch-result { color:#ffda9d;margin-bottom:16px; }
"""

WATCH_BAR = r"""
  <div id="delivery-watch-bar" hidden>
    <div role="status"><button id="delivery-watch-open" type="button" aria-haspopup="dialog"
      aria-controls="delivery-actions"></button></div>
    <button id="delivery-watch-halt" type="button" class="stop-button" hidden>停止处理</button>
  </div>
"""

WATCH_CONTENT = r"""
      <div class="watch-row" id="delivery-watch-entry" hidden>
        <button id="delivery-watch-pin" type="button"></button>
        <button id="delivery-watch-plan" type="button" class="watch-primary" hidden>处理异常</button>
      </div>
      <section id="delivery-watch-form" aria-label="本次修复授权" hidden>
        <strong>修复范围</strong>
        <p class="watch-text" id="delivery-watch-target"></p>
        <label><input class="watch-choice" id="delivery-watch-allow" type="checkbox" autocomplete="off">
          允许自动修复。仅将下方选定文件的正文和必要诊断发给无工具权限的 Codex，会消耗模型额度。</label>
        <div id="delivery-watch-files"></div>
        <p>在隔离副本中编译 Python 并静态检查调用参数。不运行项目脚本，不重跑远端 CI。</p>
        <strong>独立复核</strong>
        <details id="delivery-watch-scope">
          <summary>查看累计复核范围</summary>
          <p id="delivery-watch-review-files" class="watch-text"></p>
        </details>
        <select id="delivery-watch-reviewer" aria-label="选择非作者复核者" autocomplete="off">
          <option value="human">由非作者在本机复核</option>
          <option value="grok">由 Grok 独立只读复核</option>
        </select>
        <label id="delivery-watch-share" hidden>
          <input class="watch-choice" id="delivery-watch-grok" type="checkbox" autocomplete="off">
          我已确认 Grok 未参与编写或修改，允许向它发送上述累计复核范围的源码和差异，会消耗模型额度。</label>
        <label><input class="watch-choice" id="delivery-watch-writeback" type="checkbox" autocomplete="off">
          验证和独立复核通过后，允许自动写回选定文件。不勾选时先看差异，再决定是否应用。</label>
        <p>仅限本次。最多 30 分钟、3 轮修复，同因连续 2 轮无效即停。连续读取失败最多重试 3 次。
          关闭面板后工作台仍会关注。停止不会撤销已写入的修改。</p>
        <p>提交和推送仍需分别预览、确认。推送可能触发仓库自动化。最终请在 GitHub 核对并合入。</p>
        <button id="delivery-watch-start" type="button" class="watch-primary" disabled>开始处理</button>
      </section>
      <section id="delivery-watch-task" aria-label="原 PR 的处理记录" hidden>
        <div class="watch-row">
          <strong id="delivery-watch-progress"></strong>
          <button id="delivery-watch-stop" type="button" hidden>停止处理</button>
        </div>
        <details id="delivery-watch-history" hidden>
          <summary>上一次失败原因</summary>
          <div class="watch-text" id="delivery-watch-diagnosis"></div>
        </details>
        <p class="watch-text" id="delivery-watch-range"></p>
        <div id="delivery-watch-run"></div>
        <strong id="delivery-watch-diff-label" hidden></strong>
        <pre id="delivery-watch-diff" tabindex="0" hidden></pre>
        <label id="delivery-watch-attest" hidden>
          <input class="watch-choice" id="delivery-watch-independent" type="checkbox" autocomplete="off">
          我不是本次改动的作者或共同作者，未参与修改。我已独立核对完整累计差异、回归证据及图文影响。</label>
        <p id="delivery-watch-next"></p>
        <div class="watch-row">
          <button id="delivery-watch-reject" type="button" hidden>拒绝此次修复</button>
          <button id="delivery-watch-approve" type="button" class="watch-primary" hidden>批准此版本</button>
          <button id="delivery-watch-apply" type="button" class="watch-primary" hidden>确认应用到原目录</button>
          <button id="delivery-watch-deliver" type="button" class="watch-primary" hidden></button>
          <button id="delivery-watch-result-button" type="button" hidden></button>
          <button id="delivery-watch-refresh" type="button">刷新处理记录</button>
        </div>
        <p>关闭面板不停止关注。停止不会回滚。已写回的修改会保留，提交、推送各需预览和确认。合入请在 GitHub 完成。</p>
      </section>
      <div id="delivery-watch-result" class="watch-text" role="status" hidden></div>
"""

WATCH_SCRIPT = r"""
  const watch = (() => {
    const w = name => el("watch-" + name);
    const stages = {waiting:"等待检查", repairing:"正在修复", review:"等待独立复核", apply:"等待应用",
      commit:"等待确认提交", push:"等待确认推送", stopped:"已停止", done:"处理完成", unknown:"结果待核对"};
    const active = task => task && !["stopped","done","unknown"].includes(task.phase);
    const stage = task => session.pending?.label || stages[task.phase];
    const key = ({task_id,revision}) => ({task_id,revision});
    const matches = (ref, data) => ref.number === data.number && (!ref.task_id || ref.task_id === data.task_id);
    const validId = id => typeof id === "string" && /^[a-f0-9]{32}$/.test(id);
    const names = list => Array.isArray(list) && list.every(path => typeof path === "string" && path.length);
    const url = number => "https://github.com/" + current.repo + "/pull/" + number;
    let session = null;

    // The top bar retains only the task reference. Details and consent belong to one view.
    function clearView() {
      current.checked = current.plan = current.task = null;
      for (const name of ["entry","form","task","result","approve","reject","apply","deliver","stop",
                          "result-button","diff-label","diff","attest","share","plan","history"]) w(name).hidden = true;
      for (const name of ["result","target","review-files","range","next","diff","progress","diagnosis"]) w(name).textContent = "";
      w("files").replaceChildren();
      w("run").replaceChildren();
      w("scope").open = w("history").open = false;
      for (const name of ["allow","grok","writeback","independent"]) w(name).checked = false;
      w("reviewer").value = "human";
      w("start").disabled = w("approve").disabled = true;
    }

    function checked(data) {
      current.checked = data;
      current.watchRef = null;
      w("entry").hidden = false;
      w("pin").textContent = "核对 #" + data.number + " 的结果";
      w("pin").disabled = false;
      w("plan").hidden = data.state !== "open";
      el("recheck").textContent = "重新核对当前分支";
    }

    // Never resolve the original PR by looking up the current branch.
    async function lookup(original, button, command, fields) {
      const panel = current;
      button.disabled = true;
      w("result").hidden = false;
      w("result").textContent = "正在核对原 PR #" + original.number + "…";
      const data = await post(panel, command, fields);
      if (current !== panel || original !== (panel.checked || panel.task)) return;
      button.disabled = false;
      w("result").textContent = data.number === original.number && data.message ?
        "原 PR #" + data.number + " · " + data.message : data.error || "无法核实原 PR 的结果，请稍后重查。";
    }
    w("pin").onclick = () => {
      const checked = current?.checked;
      if (checked && !w("pin").disabled) return lookup(checked, w("pin"), "watch-pin", {number:checked.number});
    };
    w("result-button").onclick = () => {
      const task = current?.task;
      if (task && !w("result-button").disabled) return lookup(task, w("result-button"), "watch-result", key(task));
    };

    w("plan").onclick = async () => {
      const panel = current, checked = panel?.checked;
      if (!checked || w("plan").hidden) return;
      view("planning", "正在核对原 PR、版本和可修复文件…");
      const data = await post(panel, "watch-plan", {number:checked.number});
      if (current !== panel) return;
      if (data.error || data.number !== checked.number || data.branch !== checked.branch ||
          !data.source || !data.base || data.source !== checked.source || data.base !== checked.base ||
          !names(data.files) || !names(data.review_files))
        return view("checked", data.error || "修复范围或版本无法核实，请重新核对当前分支。", "warning");
      if (!data.files.length || !data.review_files.length)
        return view("checked", data.reason || "没有可自动修复的文件，请手动核对。", "warning", url(data.number));
      if (!validId(data.plan_id) || !data.account || !data.root || !data.visibility ||
          !data.files.every(path => data.review_files.includes(path)))
        return view("checked", "缺少登记身份、有效计划或累计复核范围，请重新核对。", "warning");
      el("heading").textContent = "处理异常";
      view("checked", "PR #" + data.number + " · " + data.branch + " → main", "", url(data.number));
      el("recheck").textContent = "放弃选择并重新核对";
      w("form").hidden = false;
      w("target").textContent = data.account + " · " + data.visibility + " · " + data.root +
        "\n源  " + data.source + "\n目标  " + data.base;
      w("review-files").textContent = data.review_files.join("\n");
      const choices = data.files.map(path => {
        const input = document.createElement("input");
        input.type = "checkbox";
        input.autocomplete = "off";
        input.className = "watch-choice";
        const label = document.createElement("label");
        label.append(input, textElement("code","",path));
        w("files").append(label);
        return {input,path};
      });
      panel.plan = {plan_id:data.plan_id, number:data.number, choices};
    };

    function selection() {
      const {plan_id,choices} = current.plan;
      const paths = choices.filter(item => item.input.checked).map(item => item.path);
      const reviewer = w("reviewer").value;
      w("share").hidden = reviewer !== "grok";
      if (reviewer !== "grok") w("grok").checked = false;
      const approved = reviewer === "human" || (reviewer === "grok" && w("grok").checked);
      w("start").disabled = !w("allow").checked || !paths.length || !approved;
      return {plan_id, paths, reviewer, writeback:w("writeback").checked};
    }
    w("form").oninput = selection;
    w("start").onclick = () => {
      if (!current?.plan) return;
      const fields = selection();
      if (!w("start").disabled) return change("start", fields);
    };

    function problem(message) {
      el("heading").textContent = "异常处理记录";
      view("watch", message, "warning");
      w("task").hidden = false;
    }

    function display(task) {
      el("heading").textContent = "异常处理记录";
      const pending = session.pending;
      view("watch", pending ? pending.message : task.message,
           ["stopped","unknown"].includes(task.phase) ? "warning" : "", url(task.number));
      w("task").hidden = false;
      current.task = task;
      current.watchRef = session.task;
      w("stop").hidden = w("halt").hidden;
      w("progress").textContent = "PR #" + task.number + " · " + stage(task) + " · 修复 " + task.rounds + "/3 轮";
      if (typeof task.previous_diagnosis === "string" && task.previous_diagnosis) {
        w("diagnosis").textContent = task.previous_diagnosis;
        w("history").hidden = false;
      }
      w("range").textContent = "任务 " + task.task_id.slice(0,8) + " · 截止 " + formatTime(task.deadline * 1000) +
        "\n" + task.paths.join("\n");
      if (Number.isSafeInteger(task.run_id) && task.run_id > 0) w("run").append(runLink(task.run_id));
      const result = w("result-button");
      result.hidden = result.disabled = false;
      result.textContent = "核对 #" + task.number + " 的结果";
      if (pending) return;
      const review = task.phase === "review";
      if (review || task.phase === "apply") {
        w("reject").hidden = false;
        if (typeof task.diff !== "string" || !task.diff.trim()) {
          w("next").textContent = "缺少完整差异，无法批准或应用。请刷新记录或停止处理。";
          return;
        }
        w("diff").hidden = w("diff-label").hidden = false;
        w("diff-label").textContent = review ? "本次 PR 的完整累计差异" : "即将写回的修复差异";
        w("diff").textContent = task.diff;
        w("attest").hidden = w("approve").hidden = !review;
        w("apply").hidden = review;
        w("next").textContent = review ? "由未参与修改的复核者决定。若已允许自动写回，批准后可直接改动原目录。" :
          "确认后将修改原目录中的选定文件。拒绝时保留原目录。";
      } else if (task.phase === "stopped" && typeof task.retained === "string" && task.retained) {
        w("diff").hidden = w("diff-label").hidden = false;
        w("diff-label").textContent = "候选差异，仅供核对";
        w("diff").textContent = task.retained;
      } else if (["commit","push"].includes(task.phase)) {
        const commit = task.phase === "commit";
        w("next").textContent = commit ? "请只选核准的完整修复并核对差异。取消提交会留下本地修改。" :
          "请核对原分支及全部待推记录。取消推送会保留本地提交。推送可能触发自动化，若 PR 临时换号，也可能影响新 PR。";
        w("deliver").hidden = !current.allowed.includes(task.phase);
        w("deliver").textContent = commit ? "前往本地提交" : "前往推送分支";
      } else if (task.phase === "unknown") {
        w("next").textContent = "请先核对原目录。若涉及提交或推送，请从「交付」核对原操作，勿重复执行。";
      }
    }

    w("independent").oninput = () => { w("approve").disabled = !w("independent").checked; };
    for (const action of ["approve","reject","apply","stop"]) w(action).onclick = () => {
      const task = current?.task;
      if (task && !w(action).hidden && !w(action).disabled) return change(action, key(task));
    };
    w("deliver").onclick = () => {
      if (!current?.task || w("deliver").hidden) return;
      current.checkOnly = false;
      el("heading").textContent = "交付开发分支";
      return inspect(current.task.phase);
    };

    // Status comes from the local B1 endpoint only. Never attach it to chat or GitHub polling.
    function sync(card) {
      if (!session && !card) return;
      if (card && session && card.room === session.context.conversation_id &&
          card.repo === session.repo && card.version === session.context.delivery_version) return;
      if (session) clearInterval(session.timer);
      w("bar").hidden = w("halt").hidden = true;
      w("open").disabled = w("halt").disabled = false;
      w("open").className = "";
      w("open").textContent = "";
      session = card ? {context:contextFor(card),repo:card.repo} : null;
      if (session) {
        el("check-open").after(w("bar"));
        read();
      }
    }

    function received(data, expected, action) {
      const empty = !Object.keys(data).length;
      const valid = validId(data.task_id) && Object.hasOwn(stages, data.phase) &&
        Number.isSafeInteger(data.number) && data.number > 0 && Number.isSafeInteger(data.revision) && data.revision >= 0 &&
        Number.isSafeInteger(data.rounds) && data.rounds >= 0 && Number.isFinite(data.deadline) && names(data.paths) &&
        typeof data.message === "string" && (!expected || matches(expected,data));
      // Another window can start a task after an empty or final result. A lost
      // action reply also needs a fresh status check, never a repeated action.
      const follow = valid ? active(data) : expected || active(session.task);
      clearInterval(session.timer);
      session.timer = setInterval(() => {
        // An idle history lookup would contend for the delivery journal.
        // Active watches, explicit refreshes and recovery checks always run.
        if (!follow && !session?.pending && (current?.phase === "inspect" ||
            (current?.action === "branch" && ["preview","confirm"].includes(current.phase)))) return;
        return read();
      }, follow ? 5000 : 15000);
      if (!valid && (!empty || expected)) {
        const reason = data.error || "处理结果暂时无法核实。";
        w("bar").hidden = false;
        w("open").textContent = "重新核对处理记录";
        if (current?.phase === "watch") problem(reason + " 请刷新记录，勿重复操作。");
        return;
      }
      session.task = empty ? null : {task_id:data.task_id,revision:data.revision,phase:data.phase,number:data.number};
      // A decision can be acknowledged before the worker enters its next stage.
      // Keep that revision read-only across polls and reopening the dialog.
      const stopping = action === "reject" || action === "stop";
      if (expected?.task_id && (stopping || expected.revision === data.revision) && active(data)) {
        session.pending = {...session.task, message:data.message, stopping, label:stopping ? "正在停止" : "核对决定中"};
      } else if (session.pending?.task_id !== data.task_id || session.pending?.revision !== data.revision) {
        session.pending = null;
      }
      w("bar").hidden = empty;
      w("halt").hidden = !active(session.task) || !!session.pending?.stopping;
      if (empty) {
        if (current?.phase === "watch") problem("未找到本次处理记录，请核对当前对话及登记目录。");
        return;
      }
      const event = data.task_id + ":" + data.revision;
      const label = "PR #" + data.number + " · " + stage(data);
      if (session.notice !== event) {
        w("open").className = data.notice === true ? "notice" : "";
        if (data.notice === true) session.notice = event;
      }
      if (w("open").textContent !== label) w("open").textContent = label;
      if (current?.phase !== "watch") return;
      const original = current.watchRef;
      if (original && !matches(original,data))
        return view("replaced", "处理任务已变更，请关闭面板后从顶部重新打开记录。", "warning");
      // Reconciliation and revocation can change the visible record without
      // advancing the worker. Leave an unchanged declaration and scroll intact.
      const shown = current.task;
      if (!shown || shown.revision !== data.revision || shown.phase !== data.phase ||
          shown.diff !== data.diff || shown.retained !== data.retained ||
          shown.previous_diagnosis !== data.previous_diagnosis) display(data);
      else if (!session.pending && shown.message !== data.message) {
        el("note").textContent = shown.message = data.message;
      }
    }

    async function read() {
      const owner = session;
      if (!owner || owner.busy || owner.reading) return;
      const request = owner.reading = post(owner, "watch-status");
      const data = await request;
      if (session !== owner || request !== owner.reading) return;
      owner.reading = null;
      received(data);
    }

    async function reconciled() {
      const owner = session;
      // An in-flight poll may have read the journal before reconciliation.
      await owner.reading;
      if (session === owner) return read();
    }

    async function change(action, fields) {
      const owner = session;
      if (owner.busy) return;
      const expected = action === "start" ? {number:current.plan.number} : current?.task || owner.task;
      // Keep the selected PR bound even if the start reply never supplies a task ID.
      if (action === "start") current.watchRef = expected;
      owner.busy = true;
      owner.reading = null;
      w("open").disabled = w("halt").disabled = true;
      if (current) view("watch", action === "stop" ? "正在请求停止，已发出的操作仍可能生效。" : "正在核对本次请求…");
      const data = await post(current || owner, "watch-" + action, fields);
      if (session !== owner) return;
      owner.busy = false;
      w("open").disabled = w("halt").disabled = false;
      received(data, expected, action);
    }

    function resume() {
      w("open").className = "";
      el("heading").textContent = "异常处理记录";
      current.watchRef = session.task;
      view("watch", "正在读取原 PR 的处理记录…");
      return read();
    }
    w("open").onclick = () => {
      if (!w("bar").hidden && !w("open").disabled) return launch(true, true);
    };
    w("refresh").onclick = () => { if (current?.phase === "watch") return resume(); };
    w("halt").onclick = () => {
      if (!current && !w("halt").hidden) return change("stop", key(session.task));
    };
    return {checked,clearView,sync,resume,reconciled};
  })();
"""
