from .delivery_panel import DELIVERY_DIALOG, DELIVERY_SCRIPT, DELIVERY_STYLES


DOCS_LINK = ' · <a href="/docs" style="color:var(--accent)">资料问答</a>'
PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Agent 工作台</title>
  <style>
    :root { color-scheme: dark; --bg:#101216; --panel:#171a20; --panel2:#1d2129; --line:#2b303a; --text:#edf0f5; --muted:#98a1b1; --accent:#a8c7fa; --green:#7bd8b0; }
    * { box-sizing:border-box; }
    html,body { width:100%;height:100%;overflow:hidden; }
    body { margin:0; min-height:0; background:radial-gradient(ellipse at 65% -20%,#263348 0,transparent 42%),var(--bg); color:var(--text); font:14px/1.5 "Segoe UI",system-ui,sans-serif; }
    button,select { color:inherit; font:inherit; }
    .app { width:100%;height:100vh;height:100dvh;min-height:0;overflow:hidden;display:grid;grid-template-columns:290px minmax(0,1fr); }
    aside { min-height:0;height:100vh;height:100dvh;overflow-y:auto;border-right:1px solid var(--line);background:rgba(19,22,28,.88);padding:24px 17px; }
    .brand { display:flex; align-items:center; gap:12px; padding:2px 8px 25px; }
    .logo { width:36px;height:36px;border-radius:12px;display:grid;place-items:center;background:linear-gradient(145deg,#a8c7fa,#b8ead5);color:#101216;font-weight:800;font-size:17px; }
    .brand-name { font-size:16px;font-weight:700;letter-spacing:.1px; }
    .brand-sub { color:var(--muted);font-size:11px;margin-top:2px; }
    .avatar { flex:none;width:32px;height:32px;border-radius:10px;display:grid;place-items:center;font-weight:750;color:#12151b;background:#a8c7fa; }
    .avatar.deepseek { background:#b8ead5; }
    .avatar.grok { background:#d9c2f5; }
    .side-note { color:#788292;font-size:11px;line-height:1.6;padding:14px 8px; }
    main { width:100%;height:100vh;height:100dvh;min-width:0;min-height:0;overflow:hidden;display:grid;grid-template-rows:auto minmax(0,1fr) auto; }
    .topbar { min-height:68px;position:relative;z-index:2;border-bottom:1px solid var(--line);display:grid;align-items:center;grid-template-columns:auto minmax(0,1fr) auto;padding:12px clamp(18px,4vw,48px);gap:16px;background:rgba(16,18,22,.88);backdrop-filter:blur(12px); }
    .title { font-size:16px;font-weight:700; }
    .room-header { min-width:0; }
    .room-heading { display:flex;align-items:center;gap:8px;flex-wrap:wrap; }
    #room-rename { max-width:min(24vw,300px);text-overflow:ellipsis;white-space:nowrap;overflow:hidden;
      background:none;border:0;color:inherit;cursor:pointer;padding:3px 0;text-align:left; }
    #room-rename:hover { color:var(--accent); }
    #room-rename::before { content:"✎";color:var(--accent);margin-right:6px; }
    #room-mode { font-size:12px;padding-block:6px; }
    #room-note { color:var(--accent);font-size:11px;max-width:360px;overflow-wrap:anywhere; }
    #room-name-error { color:#ffc2c2;font-size:12px; }
    .subtitle { color:var(--muted);font-size:12px;margin-top:3px; }
    .subtitle a { white-space:nowrap; }
    .tools { display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:12px; }
    #conversation { flex:1 1 130px;min-width:0;max-width:min(100%,460px);text-overflow:ellipsis; }
    select { background:var(--panel2);border:1px solid var(--line);border-radius:9px;padding:8px 30px 8px 10px;outline:none; }
    .refresh { display:flex;align-items:center;gap:10px;color:var(--muted);font-size:12px;white-space:nowrap; }
    #status { display:flex;align-items:center;gap:6px; }
    #status::before { content:"";width:7px;height:7px;border-radius:50%;background:currentColor; }
    #status.connected::before { background:var(--green);box-shadow:0 0 9px #7bd8b077; }
    #status.failed { color:#ffbfaf; }
    #local-clock { color:var(--text);font-size:13px;font-variant-numeric:tabular-nums;padding-left:10px;border-left:1px solid var(--line); }
    @media (max-width:1200px) {
      .topbar { grid-template-columns:minmax(0,1fr) auto;gap:8px; }
      .tools { grid-area:2/1/auto/-1;justify-content:flex-start; }
      .refresh { grid-area:1/2; }
    }
    .stop-button { border:1px solid #78454a;border-radius:8px;padding:6px 10px;background:#392326;color:#ffc2c2;font-size:11px;cursor:pointer; }
    .stop-button:hover:not(:disabled) { background:#512b30; }
    .stop-button:disabled { opacity:.45;cursor:not-allowed; }
    .message-stop { margin-top:9px; }
    #text-stop[hidden] { display:none; }
    #stop-feedback { white-space:pre-line;overflow-wrap:anywhere;max-height:72px;overflow:auto;font-size:12px; }
    .stop-confirm .api-bar button { cursor:pointer;min-height:34px;padding:6px 14px;font-size:13px; }
    .stop-confirm button:focus-visible { outline:2px solid var(--accent);outline-offset:3px; }
    .stop-status { display:block;margin-top:8px;color:var(--muted);font-size:12px; }
    .stream { min-height:0;overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;overflow-anchor:none;scrollbar-gutter:stable;width:100%;margin:0;padding:18px clamp(18px,4vw,48px) 22px; }
    .day,#messages,#error { width:min(960px,100%);margin-left:auto;margin-right:auto; }
    .day { text-align:center;color:#7f8998;font-size:10px;letter-spacing:.06em;margin-top:5px;margin-bottom:22px; }
    #messages { display:grid;grid-template-columns:minmax(0,1fr);gap:18px; }
    .message { display:flex;gap:11px;max-width:88%;align-items:flex-start; }
    .message.user { margin-left:auto;flex-direction:row-reverse; }
    .message.user .avatar { background:#f2c879; }
    .message .avatar { width:30px;height:30px;border-radius:9px;font-size:12px; }
    .bubble { min-width:150px;max-width:100%;border:1px solid var(--line);border-radius:4px 13px 13px 13px;background:var(--panel);padding:11px 14px;box-shadow:0 6px 24px #0002; }
    .message.user .bubble { border-radius:13px 4px 13px 13px;background:#1b2430;border-color:#303e50; }
    .meta { color:#aeb8c8;font-size:11px;font-weight:650;display:flex;justify-content:space-between;gap:16px;margin-bottom:8px; }
    .meta.with-files { align-items:center;flex-wrap:wrap;gap:5px 10px; }
    .meta.with-files .time { margin-left:auto; }
    .file-observation { color:#c6d9f4;background:#243145;border-radius:5px;padding:2px 7px;
      font-size:12px;font-weight:500;line-height:1.55;word-break:keep-all;overflow-wrap:anywhere;text-wrap:balance; }
    .time { color:#768092;font-weight:400;white-space:nowrap; }
    .content { color:#e1e5ec;white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px; }
    .reply-markdown :is(h1,h2,h3,h4,h5,h6,ol,ul,pre) { margin:0 0 .45em; }
    .reply-markdown :is(ol,ul) { padding-inline-start:1.8em; }
    .reply-markdown a { color:#b8d0f7; }
    .reply-code { background:#17191f;border-radius:6px;padding:8px;margin:.35em 0; }
    .reply-code pre { overflow:auto;white-space:pre; }
    .reply-diagram-viewer { min-width:0;max-width:100%;margin-bottom:6px;border:1px solid var(--line);border-radius:12px;overflow:hidden;background:var(--panel); }
    .reply-diagram { max-width:100%;max-height:min(65vh,650px);overflow:auto;background:#f8fafc;color:#17191f;border-top:1px solid var(--line);color-scheme:light; }
    .reply-diagram img { display:block;max-width:none; }
    .reply-diagram:focus-visible { outline:2px solid #365e9e;outline-offset:-2px; }
    .reply-diagram.is-pannable { cursor:grab;touch-action:none;user-select:none; }
    .reply-diagram.is-pannable:active { cursor:grabbing; }
    .reply-diagram-controls { display:flex;align-items:center;flex-wrap:wrap;gap:6px;padding:6px 8px; }
    .reply-diagram-tools { display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-inline-start:auto; }
    .reply-diagram-zoom { display:inline-flex;align-items:center;border:1px solid var(--line);border-radius:9px;background:var(--bg); }
    .reply-diagram-scale { min-width:5ch;text-align:center;color:var(--muted);font:12px/1.5 "Segoe UI",system-ui,sans-serif;font-variant-numeric:tabular-nums; }
    .reply-diagram-controls button { min-width:40px;min-height:40px;padding:2px 9px;border:1px solid var(--line);border-radius:8px;background:var(--panel2);color:var(--text);font-size:12px;white-space:nowrap;cursor:pointer; }
    .reply-diagram-zoom button { border-color:transparent;background:transparent;font-size:18px; }
    .reply-diagram-controls button:hover:not(:disabled) { background:#303b4d;border-color:#576a86; }
    .reply-diagram-controls button[aria-pressed="true"] { color:var(--accent);background:#283950;border-color:#7399cf; }
    .reply-diagram-controls button:focus-visible { outline:2px solid var(--accent);outline-offset:-2px; }
    .reply-diagram-controls button:disabled { opacity:.45;cursor:default; }
    .mermaid-renderer { position:fixed;left:-10000px;top:0;width:1000px;height:600px;visibility:hidden; }
    .reply-table { max-width:100%;overflow-x:auto;margin:.35em 0; }
    .reply-table table { border-collapse:collapse;white-space:normal;overflow-wrap:normal; }
    .reply-table th,.reply-table td { border:1px solid currentColor;padding:.3em .6em; }
    .empty { min-height:min(45vh,420px);display:grid;place-content:center;text-align:center;color:var(--muted); }
    .empty strong { color:#d8deea;font-size:15px;margin-bottom:7px; }
    .empty span { font-size:12px; }
    .pending { color:var(--muted);font-style:italic; }
    .failed { color:#ffaaa6; }
    .cancelled { color:var(--muted);font-style:italic; }
    .composer { position:relative;z-index:3;width:100%;margin:0;padding:10px clamp(18px,4vw,48px) 13px;border-top:1px solid var(--line);background:rgba(16,18,22,.94);backdrop-filter:blur(14px); }
    .compose-box { position:relative;border:1px solid #39414e;background:var(--panel);border-radius:14px;padding:11px 12px 9px;box-shadow:0 12px 36px #0003; }
    textarea { display:block;width:100%;min-height:60px;max-height:180px;resize:vertical;border:0;outline:0;background:transparent;color:var(--text);font:13px/1.5 "Segoe UI",system-ui,sans-serif; }
    .mention-suggestions { position:relative;z-index:1;display:grid;grid-auto-rows:max-content;gap:2px;
      max-height:148px;overflow-y:auto;overscroll-behavior:contain;margin-bottom:7px;
      padding:4px;border:1px solid #39414e;border-radius:10px;background:#202630; }
    .mention-option { display:flex;align-items:center;justify-content:space-between;gap:12px;
      width:100%;min-height:31px;padding:4px 9px;border:0;border-radius:6px;background:transparent;
      color:var(--text);text-align:left;cursor:pointer; }
    .mention-option:hover { background:#303947; }
    .mention-option.active { outline:1px solid var(--accent);outline-offset:-1px;background:#34435a; }
    .mention-option-label { display:flex;align-items:baseline;gap:12px; }
    .mention-option-name { font-weight:650; }
    .mention-option-description { color:var(--muted);font-size:11px; }
    .mention-option-token { flex:none;color:#c9d9f5;font:12px/1.4 Consolas,"Courier New",monospace; }
    textarea::placeholder { color:#737d8c; }
    .compose-bottom { display:flex;align-items:center;justify-content:space-between;gap:12px;padding-top:8px;border-top:1px solid #292e37; }
    .compose-controls { display:flex;align-items:center;gap:10px;min-width:0; }
    .compose-actions { display:flex;align-items:center;gap:8px;flex:none; }
    #delivery-panel { margin-bottom:8px; font-size:13px; line-height:1.55; overflow-wrap:anywhere; }
    #delivery-panel label { cursor:pointer;color:#bbd6ff; }
    #delivery-panel input { width:auto;vertical-align:middle;margin:0 3px 2px 0; }
    #delivery-info { background:none;border:0;color:var(--muted);cursor:pointer;padding:0 4px; }
    #delivery-info:hover,#delivery-info[aria-expanded="true"] { color:var(--accent); }
    #delivery-help,#delivery-query { margin-top:4px;font-size:12px;color:#b3bfd3; }
    #delivery-repo { color:var(--text); }
    #delivery-status { background:#18242f; border-left:3px solid #82b1eb; padding:6px 10px; margin-top:5px; }
    #delivery-status button { margin-left:8px; font-size:12px; color:#bcd8ff; background:none; border:0; cursor:pointer; }
    #delivery-status button:disabled { color:#94a0b0; cursor:wait; }
    .compose-hint { color:#7f8998;font-size:10px;line-height:1.4; }
    .compose-hint.query { color:#b3bfd3;font-size:12px;max-width:100%; }
    .send-button { border:0;border-radius:9px;padding:8px 14px;background:#b8d0f7;color:#111720;font-weight:700;cursor:pointer; }
    .send-button:hover:not(:disabled) { background:#c8dcfb; }
    .send-button:disabled, textarea:disabled { opacity:.55;cursor:not-allowed; }
    #error { grid-column:1/-1;color:#ffbfaf;font-size:12px;display:none;text-align:center; }
    #status.partial { color:#ffbfaf; }
    .agent-summary { border:1px solid var(--line);border-radius:10px;padding:10px;margin-bottom:16px;font-size:12px; }
    #model-open { display:flex;justify-content:space-between;align-items:center;width:100%;padding:8px 0 0;margin-top:8px;border:0;border-top:1px solid var(--line);background:none;color:var(--accent);cursor:pointer; }
    #model-dialog { width:min(660px,96vw);max-height:92dvh;padding:0;color:var(--text);background:var(--panel);border:1px solid var(--line);border-radius:16px;box-shadow:0 24px 80px #0008;overflow-wrap:anywhere; }
    #model-dialog[open] { display:flex;flex-direction:column; }
    #model-dialog::backdrop { background:#06080ca8; }
    #model-dialog header,#model-dialog footer,.model-row { display:flex;align-items:center;gap:10px;justify-content:space-between; }
    #model-dialog header,#model-dialog footer { padding:14px 20px;flex-wrap:wrap; }
    #model-dialog header { border-bottom:1px solid var(--line); }
    #model-dialog footer { border-top:1px solid var(--line); }
    #model-dialog h2 { margin:0;font-size:17px; }
    .model-body { min-height:0;padding:14px 20px;overflow-y:auto;overscroll-behavior:contain;font-size:12px;color:var(--muted); }
    .model-card { border:1px solid var(--line);border-radius:12px;margin-top:10px;padding:12px;background:var(--bg); }
    .model-card strong { font-size:14px;color:var(--text); }
    .model-row { flex-wrap:wrap;row-gap:2px; }
    .model-fields { display:grid;gap:8px;grid-template-columns:minmax(0,3fr) minmax(0,2fr);margin:8px 0; }
    .model-hint:not(:empty) { margin-bottom:6px; }
    .model-fields select { width:100%;max-width:100%;display:block;color:var(--text);font-size:13px;margin-top:4px; }
    .model-fields select:focus-visible { outline:2px solid var(--accent); }
    #model-dialog button { border:1px solid var(--line);background:var(--panel2);border-radius:8px;padding:6px 12px;font-size:13px;cursor:pointer; }
    #model-dialog .model-secondary { padding:2px 0;border:none;background:none;color:var(--accent);font-size:12px; }
    #model-dialog #model-save { background:var(--accent);color:#101216;font-weight:650; }
    #model-dialog button:disabled { opacity:.5;cursor:not-allowed; }
    #model-dialog button:hover:not(:disabled),#model-open:hover { filter:brightness(1.2); }
    #model-status { flex:1 1 200px;font-size:12px;color:var(--green); }
    #model-status.failed,.model-warning { color:#ffbfaf; }
    #model-session { margin-top:12px; }
    @media (max-width:500px) {
      .model-fields { grid-template-columns:minmax(0,1fr); }
      .model-body,#model-dialog header,#model-dialog footer { padding:10px 12px; }
      #model-status { flex-basis:100%; }
    }
    #task-panel { min-width:0; }
    #task-panel > summary { cursor:pointer;font-weight:650;padding:8px 0; }
    #collaboration-tasks { min-width:0; }
    #collaboration-tasks .bubble { min-width:0;margin:10px 0;overflow-wrap:anywhere; }
    #collaboration-tasks pre { white-space:pre-wrap;overflow-wrap:anywhere; }
    #collaboration-tasks .task-controls { display:flex;flex-wrap:wrap;gap:6px; }
    #collaboration-tasks input { min-width:0;max-width:100%; }
    #collaboration-tasks textarea { border:1px solid var(--line);padding:6px; }
    #collaboration-tasks .review { margin:10px 0;font-size:13px; }
    #collaboration-tasks .review-item { margin:6px 0;padding:8px;border-radius:6px;background:var(--panel2);font-size:13px; }
    #collaboration-tasks .review-item strong { display:block;color:var(--accent); }
    #collaboration-tasks .review-item small { display:block;margin-top:4px;color:var(--muted);font-size:12px; }
    #collaboration-tasks .review-actions { display:grid;gap:6px;margin:8px 0;font-size:12px; }
    #collaboration-tasks .review-actions .stop-button { font-size:inherit; }
    #collaboration-tasks .deadline-countdown { color:var(--accent);font-variant-numeric:tabular-nums; }
    #collaboration-tasks summary { cursor:pointer;color:var(--muted);font-size:12px;margin:6px 0; }
    @media (max-width:760px) {
      .app { grid-template-columns:1fr;grid-template-rows:auto minmax(0,1fr); }
      aside { height:auto;max-height:45dvh;border-right:0;border-bottom:1px solid var(--line);padding:10px 14px;overflow-x:hidden; }
      .brand { padding:0 6px 9px; }
      .brand-sub { display:none; }
      .agent-summary { padding:6px 10px;margin-bottom:4px; }
      #collaboration-tasks { max-height:25dvh;overflow-y:auto; }
      main { height:auto; }
      .topbar { min-height:58px;padding:9px 14px; }
      .composer,.topbar { max-height:38dvh;overflow-y:auto; }
      .topbar .title { font-size:14px; }
      .topbar .subtitle { font-size:10px; }
      .tools { gap:8px; }
      select { max-width:42vw;padding:7px 23px 7px 8px;font-size:11px; }
      .refresh { gap:6px;font-size:10px; }
      .stream { padding:14px 12px 18px; }
      .message { max-width:96%; }
      .file-observation { order:1; }
      .composer { padding:8px 10px 10px; }
      .compose-box { padding:9px 9px 8px; }
      textarea { min-height:52px; }
      .compose-bottom { align-items:flex-end;gap:8px; }
      .compose-hint { max-width:42vw;font-size:9px; }
      .compose-actions { gap:6px; }
      .send-button { padding:8px 10px;font-size:11px; }
      .stop-button { padding:6px 8px;font-size:10px; }
    }
    [hidden] { display:none !important; }
    .with-api .topbar,.with-api .tools,.with-api .compose-bottom { flex-wrap:wrap;gap:8px; }
    .with-api .tools { min-width:0; }
    .with-api #conversation { max-width:min(34vw,460px);text-overflow:ellipsis; }
    .api-bar { display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px; }
    .api-btn,.api-dialog input,#api-key { border:1px solid #39414e;border-radius:8px;padding:7px 10px;background:var(--panel2);color:var(--text);font:inherit; }
    .api-btn { color:var(--accent);cursor:pointer;font-size:12px; }
    .api-btn:hover:not(:disabled) { background:#303947; }
    .api-btn:disabled { opacity:.55;cursor:not-allowed; }
    .api-dialog { width:min(520px,94vw);max-height:88dvh;padding:20px;border:1px solid #39414e;border-radius:16px;background:var(--panel);color:var(--text);overflow-wrap:anywhere; }
    .api-dialog::backdrop { background:#06080ca8; }
    .api-dialog h2 { margin:0 0 9px;font-size:17px; }
    .api-dialog input,#api-key { width:100%;margin:6px 0 12px; }
    #api-saved { margin-bottom:16px; }
    #api-save-option { display:block;margin:0 0 12px; }
    #api-save-option input { vertical-align:middle; }
    #model-dialog #api-reuse { background:var(--accent);color:#101216;font-weight:650; }
    .api-dialog p,#api-side,#api-options { color:var(--muted);font-size:12px;overflow-wrap:anywhere; }
    .api-dialog .api-bar { justify-content:flex-end;margin-top:12px; }
    #api-tabs { padding:12px 20px 0; }
    #api-tabs button[aria-pressed=true] { background:var(--accent);color:var(--bg); }
    #api-settings a,#api-preview summary,#api-more summary { color:var(--accent);cursor:pointer; }
    #api-options { padding-bottom:8px; }
    #api-preview { max-height:24dvh;overflow-y:auto;overscroll-behavior:contain; }
    .api-original { white-space:pre-wrap;overflow-wrap:anywhere;margin:6px 0 12px;color:var(--text); }
    .api-process { max-height:30dvh;overflow:auto;color:var(--muted);font-size:12px;margin:8px 0; }
    .api-process summary { cursor:pointer; }
    #api-more { margin-top:12px; }
    #api-confirm-text { max-height:48dvh;overflow-y:auto;overscroll-behavior:contain;font-size:13px; }
    @media (max-width:760px) {
      .with-api #conversation { max-width:48vw; }
    }
    #member-picker:not([hidden]) { display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;font-size:12px;color:var(--muted);padding:0 2px 6px; }
    #member-picker label { cursor:pointer; }
    #member-picker input { accent-color:var(--accent);vertical-align:middle; }
    #member-picker label { display:inline-flex;align-items:center;gap:3px; }
    #member-picker label:has(:checked) { color:var(--text); }
    #member-picker .first,#mention-decisions { color:var(--accent); }
    #member-picker .first { font-size:11px;font-weight:650; }
    .message-entry { position:relative; }
    #message-input,#mention-ink { padding:2px;font:14px/1.55 "Segoe UI",system-ui,sans-serif;
      letter-spacing:normal;white-space:pre-wrap;overflow-wrap:break-word;tab-size:8; }
    #message-input { position:relative; }
    #mention-ink { position:absolute;inset:0 auto auto 0;overflow:hidden;pointer-events:none;
      color:transparent;user-select:none; }
    #mention-ink mark { color:transparent;background:#304761;box-shadow:inset 0 -1.5px 0 var(--accent);
      border-radius:3px;box-decoration-break:clone; }
    #mention-decisions { max-height:68px;overflow:auto;font-size:12px; }
    #mention-decisions div { display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:3px 0; }
    #mention-decisions button { padding:3px 7px; }
    .shared-recipient { color:var(--accent);overflow-wrap:anywhere; }
    .meta:has(.shared-recipient) { flex-wrap:wrap; }
    .composer.shared .compose-controls { flex:1; }
    .composer.shared .compose-hint { max-width:none;color:#b6bfcd;font-size:12px;overflow-wrap:anywhere; }
    #send-queries { max-height:84px;overflow:auto;font-size:12px;overflow-wrap:anywhere; }
    #send-queries button { padding:3px 7px;margin:2px 6px; }
    #send-description { position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%); }
    @media (max-height:660px), (max-width:960px) {
      .mention-suggestions { max-height:108px; }
      .composer.shared { max-height:none;padding:5px 12px 8px; }
      .composer.shared .compose-box { padding:7px 10px; }
      .composer.shared #message-input { min-height:50px;max-height:16dvh; }
      .composer.shared .compose-bottom { padding-top:5px; }
      .composer.shared #member-picker { gap:5px 10px; }
    }
    @media (max-width:760px) {
      .app:has(.composer.shared) aside { max-height:23dvh; }
      .app:has(.composer.shared) .topbar { max-height:24dvh; }
      .mention-suggestions { max-height:75px; }
    }
    /*__DELIVERY_STYLES__*/
  </style>
</head>
<body>
  <div class="app">
    <aside id="task-sidebar">
      <div class="brand"><div class="logo">A</div><div><div class="brand-name">Agent 工作台</div><div class="brand-sub">本机对话 · 可用 Agent 见下方</div></div></div>
      <section class="agent-summary" aria-label="可用 Agent">
        <div id="agents"></div>
        <div id="api-side" hidden>
          <strong>普通文本对话</strong>
          <p>仅文字，文件与协作请使用共享对话。@ 按原文发送。</p>
          <div id="api-state"></div>
          <div id="api-usage"></div>
          <details id="api-more"><summary>更多</summary>
            <p id="api-storage"></p>
            <button class="stop-button" id="api-delete" type="button" disabled>删除本地对话</button>
          </details>
        </div>
        <button id="model-open" type="button" aria-haspopup="dialog">模型设置<span aria-hidden="true">›</span></button>
      </section>
      <details id="task-panel" open>
        <summary id="task-count">任务（更新中）</summary>
        <div id="collaboration-tasks"></div>
      </details>
    </aside>
    <main>
      <header class="topbar">
        <div class="room-header">
          <div class="room-heading">
            <div class="title" id="conversation-title">共享对话</div>
            <button type="button" class="title" id="room-rename" aria-haspopup="dialog" hidden></button>
            <select id="room-mode" aria-label="本对话文件权限" hidden>
              <option value="" hidden disabled>权限待核对</option>
              <option value="project" id="room-project">跟随项目</option>
              <option value="read">只读</option>
              <option value="none">无文件工具</option>
            </select>
          </div>
          <div class="subtitle"><span id="conversation-hint">用 @ 指定先接手的成员</span><!--__DOCS_LINK__--></div>
          <div id="room-note" role="status" hidden></div>
        </div>
        <div class="tools">
          <button id="delivery-check-open" type="button" aria-haspopup="dialog" aria-controls="delivery-actions" hidden>检查合入条件</button>
          <button id="delivery-open" type="button" aria-haspopup="dialog" aria-controls="delivery-actions" hidden>
            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5">
              <circle cx="4" cy="3" r="2"/><circle cx="4" cy="13" r="2"/><circle cx="12" cy="3" r="2"/>
              <path d="M4 5v6M12 5c0 5-8 1-8 6"/>
            </svg>交付
          </button>
          <select id="conversation" aria-label="选择对话"></select>
          <button class="api-btn" id="shared-new" type="button" hidden>＋ 新建共享对话</button>
          <button class="api-btn" id="api-new" type="button" aria-haspopup="dialog" hidden>＋ 新建普通文本对话</button>
        </div>
        <div class="refresh">
          <span id="status" role="status" title="尚未成功刷新本机工作台">正在连接</span>
          <time id="local-clock" title="本机时间">--:--:--</time>
        </div>
        <div id="error" role="status"></div>
      </header>
      <section class="stream" id="stream" aria-live="polite">
        <div class="day">消息按发送时间排列</div>
        <div class="day" id="api-startup" role="status" hidden>正在准备对话…</div>
        <div id="messages"></div>
      </section>
      <form class="composer" id="composer">
        <div class="compose-box">
          <div id="api-options" hidden>
            <div class="api-bar">
              <button type="button" class="api-btn" id="api-config" aria-haspopup="dialog">连接 DeepSeek API</button>
              <span>按量计费 · 仅文字，文件与协作请使用共享对话</span>
            </div>
            <details id="api-preview" hidden><summary id="api-range"></summary><div id="api-text"></div></details>
            <div class="model-warning" id="api-notice" role="status"></div>
          </div>
          <section id="delivery-panel" hidden aria-label="GitHub 只读查询">
            <label><input id="delivery-once" type="checkbox" autocomplete="off" aria-controls="delivery-query"> 查询 GitHub 状态</label>
            <button type="button" id="delivery-info" aria-label="查询说明" aria-expanded="false" aria-controls="delivery-help">ⓘ</button>
            <button type="button" id="delivery-ordinary" hidden>改为普通发送</button>
            <div id="delivery-help" hidden>勾选后，Codex 可通过工作台读取仓库状态，授权仅本条有效。请直接提问，不使用 @。例如“当前分支有 PR 吗？Windows CI 通过了吗？”</div>
            <div id="delivery-query" hidden>仅本条发给 Codex，只读查询 <strong id="delivery-repo"></strong> 的改动数量、PR 和 CI 状态。</div>
            <div id="delivery-status" hidden>
              <span id="delivery-result" role="status"></span>
              <button id="delivery-refresh" type="button">仅刷新状态</button>
            </div>
          </section>
          <div class="mention-suggestions" id="mention-suggestions" role="listbox" aria-label="Agent 提及候选" hidden></div>
          <div id="member-picker" role="group" aria-label="本次共享成员" hidden></div>
          <div id="stop-feedback" role="status"></div>
          <div class="message-entry">
            <div id="mention-ink" aria-hidden="true" hidden></div>
            <textarea id="message-input" placeholder="输入消息，@ 成员安排协作。Enter 发送，Shift+Enter 换行" aria-label="输入消息" aria-autocomplete="list" aria-controls="mention-suggestions" aria-expanded="false"></textarea>
          </div>
          <div id="mention-decisions" hidden></div>
          <div id="send-queries" role="status" hidden></div>
          <span id="send-description"></span>
          <div class="compose-bottom"><div class="compose-controls"><span class="compose-hint" id="compose-hint" role="status">正在核对可用成员。</span></div><div class="compose-actions"><button class="stop-button" id="text-stop" type="button" hidden disabled>停止本次回答</button><button class="send-button" id="send-button" type="submit" disabled>发送</button></div></div>
        </div>
      </form>
    </main>
  </div>
  <!--__DELIVERY_DIALOG__-->
  <dialog class="api-dialog" id="room-name" aria-labelledby="room-name-heading">
    <form id="room-name-form">
      <h2 id="room-name-heading">共享对话名称</h2>
      <label>名称（可选，最多 80 个字符）<input id="room-title" autocomplete="off"></label>
      <div id="room-name-error" role="alert"></div>
      <div class="api-bar">
        <button class="api-btn" id="room-name-cancel" type="button">取消</button>
        <button class="send-button" id="room-name-save" type="submit">保存</button>
      </div>
    </form>
  </dialog>
  <dialog class="api-dialog" id="shared-history" aria-labelledby="shared-title">
    <form method="dialog">
      <h2 id="shared-title">确认共享历史</h2><p id="shared-notice"></p>
      <div class="api-bar">
        <button class="api-btn" value="cancel" autofocus>取消</button>
        <button class="api-btn" value="blank">带草稿另开</button>
        <button class="api-btn" value="allow">允许并发送</button>
      </div>
    </form>
  </dialog>
  <dialog id="model-dialog" aria-labelledby="model-title">
    <header>
      <h2 id="model-title">模型设置</h2>
      <button type="button" id="model-close">关闭</button>
    </header>
    <nav id="api-tabs" class="api-bar" aria-label="接入方式" hidden>
      <button type="button" id="api-cli">共享对话 · CLI</button>
      <button type="button" id="api-tab">DeepSeek · API</button>
    </nav>
    <div class="model-body" id="model-cli">
      保存后，本工作台所有共享对话的新任务使用新设置。正在执行或等待答复的任务沿用原设置。资料问答不受影响。
      <div id="model-parallel"></div>
      <div id="model-cards"></div>
      <div id="model-session"></div>
    </div>
    <footer id="model-cli-footer">
      <div id="model-status" role="status" aria-live="polite"></div>
      <button type="button" id="model-reload">刷新可用模型</button>
      <button type="button" id="model-save" disabled>保存设置</button>
    </footer>
    <section class="model-body" id="api-settings" hidden>
      <strong>DeepSeek API · 仅用于普通文本对话</strong>
      <p>连接只查询官方模型目录，发送问题才会外发文字。按量计费，无金额硬上限。<a href="https://api-docs.deepseek.com/zh-cn/quick_start/pricing/" target="_blank" rel="noopener noreferrer">查看官方价格 ↗</a></p>
      <p>默认仅本页临时使用。选择记住后，Windows 凭据管理器在本机加密保存密钥。同一 Windows 用户下的程序可能读取，请只在可信设备上使用。</p>
      <p id="api-privacy"></p>
      <p id="api-vault" role="status"></p>
      <div id="api-authorize">
        <div class="api-bar" id="api-saved" hidden>
          <button type="button" id="api-reuse">使用已保存的密钥连接</button>
          <button type="button" id="api-forget">删除已保存的密钥</button>
        </div>
        <label>DeepSeek API Key<input type="password" id="api-key" autocomplete="off" spellcheck="false" autocapitalize="none" placeholder="仅输入官方 API 密钥"></label>
        <label id="api-save-option" hidden><input id="api-remember" type="checkbox" autocomplete="off"> 在此设备上记住 API Key</label>
        <div class="api-bar">
          <button type="button" id="api-connect">连接并查询模型</button>
          <button type="button" id="api-replace" hidden>更换已保存的密钥并连接</button>
        </div>
      </div>
      <div id="api-connected" hidden>
        <p>断开只结束本页连接，保留对话和已保存的密钥。更换或删除密钥前请先断开。</p>
        <div class="model-fields">
          <label>本页模型<select id="api-model"></select></label>
          <label>思考强度<select id="api-effort"></select></label>
        </div>
        <p id="api-limit"></p>
        <div class="api-bar"><button type="button" id="api-refresh">刷新可用模型</button><button type="button" id="api-disconnect">断开连接</button></div>
      </div>
      <p id="api-feedback" class="model-warning" role="status"></p>
      <div class="api-bar">
        <button type="button" id="api-create-link">新建普通文本对话</button>
        <button type="button" id="api-return">返回共享对话</button>
      </div>
    </section>
  </dialog>
  <dialog class="api-dialog" id="api-create" aria-labelledby="api-create-title">
    <h2 id="api-create-title">新建普通文本对话</h2>
    <div id="api-create-fields">
      <strong>DeepSeek API · 按量计费</strong>
      <p>仅文字，文件与协作请使用共享对话。新建和查看历史均不调用模型。</p>
      <p id="api-location"></p>
      <label>对话名称（可选）<input id="api-title" autocomplete="off" placeholder="留空自动命名"></label>
    </div>
    <div id="api-create-error" class="model-warning" role="status"></div>
    <div class="api-bar">
      <button type="button" class="api-btn" id="api-cancel">取消</button>
      <button type="button" class="api-btn" id="api-create-retry" hidden>重试</button>
      <button type="button" class="send-button" id="api-create-button" disabled>创建对话</button>
    </div>
  </dialog>
  <dialog class="api-dialog" id="api-confirm" aria-labelledby="api-confirm-title">
    <h2 id="api-confirm-title">核对本轮发送原文</h2>
    <p id="api-confirm-range"></p>
    <p>以下文字会发给当前连接的 DeepSeek 账号，按量计费。请核对历史和敏感信息。</p>
    <div id="api-confirm-text"></div>
    <div class="api-bar">
      <button type="button" class="api-btn" id="api-refuse">取消</button>
      <button type="button" class="api-btn" id="api-blank">新建空白对话</button>
      <button type="button" class="send-button" id="api-accept">确认携带并发送</button>
    </div>
  </dialog>
<script>
const apiChatEnabled = '__API_CHAT_ENABLED__' === '1';
const capabilityToken = "__CAPABILITY_TOKEN__";
const agentsNode = document.getElementById("agents");
const messagesNode = document.getElementById("messages");
const conversationNode = document.getElementById("conversation");
const errorNode = document.getElementById("error");
const statusNode = document.getElementById("status");
const localClock = document.getElementById("local-clock");
const stopFeedback = document.getElementById("stop-feedback");
const streamNode = document.getElementById("stream");
const composerNode = document.getElementById("composer");
const inputNode = document.getElementById("message-input");
const cliPlaceholder = inputNode.placeholder;
const sendButton = document.getElementById("send-button");
const textStopButton = document.getElementById("text-stop");
const composeHint = document.getElementById("compose-hint");
const mentionSuggestionsNode = document.getElementById("mention-suggestions");
const mentionOptions = [
  {token:"@Codex", label:"Codex", prefixes:["codex", "openai"]},
  {token:"@DeepSeek Harness", label:"DeepSeek Harness", prefixes:["deepseek harness", "deepseekharness", "deepseek", "deepseek-harness"]},
  {token:"@Grok", label:"Grok", prefixes:["grok", "grok-build", "xai"]},
  {token:"@all", label:"所有 Agent", prefixes:["all", "everyone", "所有", "全部"]}
];
let selectedConversation = "default";
let refreshVersion = 0;
let refreshPending = false;
let refreshPromise = null;
let initialized = false;

let pendingAgents = new Set();
let availableAgents = {codex:false, "deepseek-harness":false, grok:false};
const submissions = new Map();
const sendingHere = () => submissions.has(selectedConversation);
let activeMentionIndex = 0;
let currentMentionKey = "";
let dismissedMentionStart = null;
let visibleMentionOptions = [];

function textElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function formatTime(value) {
  if (!value) return "未知";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", {year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit"});
}

// Wall time is display-only. Deadlines use the server clock and monotonic elapsed time.
function updateLocalClock() {
  const now = new Date();
  localClock.textContent = [now.getHours(), now.getMinutes(), now.getSeconds()]
    .map(value => String(value).padStart(2, "0")).join(":");
}

function showConnection(connected) {
  const label = connected ? "本机已连接" : "连接失败";
  if (statusNode.textContent !== label) {
    statusNode.textContent = label;
    statusNode.className = connected ? "connected" : "failed";
  }
  if (connected) statusNode.title = "本机工作台上次成功更新 " + formatTime(Date.now());
}

async function getJson(path, controller = new AbortController()) {
  const timeout = setTimeout(function() { controller.abort(); }, 10000);
  try {
    const options = {cache:"no-store", signal:controller.signal};
    if (path.startsWith("/api/messages?") || path.startsWith("/api/collaboration/tasks?"))
      options.headers = sharedStops.headers();
    const response = await fetch(path, options);
    if (!response.ok) throw new Error("HTTP " + response.status);
    return await response.json();
  } finally { clearTimeout(timeout); }
}

function agentAvailability(agents, codexAvailable, dshAvailable, grokAvailable) {
  return {
    codex: Boolean(codexAvailable),
    "deepseek-harness": Boolean(dshAvailable && agents.some(agent => agent.agent_id === "deepseek-harness")),
    grok: Boolean(grokAvailable)
  };
}

function renderAgents(availability) {
  const names = Object.keys(availability).filter(id => availability[id]).map(agentLabel);
  const label = names.join(" / ") || "暂无可用 Agent";
  if (agentsNode.textContent !== label) agentsNode.textContent = label;
}

// Empty rooms are page-local until the first accepted message. Both list
// refresh paths (shared and API) merge them with server results by stable id.
const pendingRooms = new Map(), roomInfo = new Map(), roomNotices = new Map();
const roomReviews = new Map(), duplicateSerials = new Set();
const roomSaving = new Set(), uncertainModes = new Set();
let roomNumber = 0, roomList = [];
const roomNode = id => document.getElementById("room-" + id);
const roomSerial = id => Number(/^shared-(\d{1,9})-/.exec(id)?.[1] || 0);
function defaultRoomName(id) {
  const serial = roomSerial(id);
  if (id === "default") return "默认共享对话";
  return serial ? "共享对话 " + serial : id;
}
function roomName(id) {
  return roomInfo.get(id)?.room_title || defaultRoomName(id);
}
function roomLabel(item) {
  const id = item.conversation_id;
  const name = membership ? roomName(id) : id;
  const number = roomSerial(id);
  const suffix = name === id || name === defaultRoomName(id) ? "" : " · " + (number || id.slice(-6));
  const distinct = duplicateSerials.has(number) ? " · " + id.slice(-8) : "";
  return name + suffix + distinct + " · " + item.message_count + " 条";
}
function newRoomItem(id, mode) {
  const item = {conversation_id:id, message_count:0, room_title:"", room_mode:mode, room_revision:1};
  pendingRooms.set(id, item);
  return item;
}
const incompleteRooms = new Set();
function validRoomSettings(item) {
  if (["room_invalid","room_unconfirmed"].some(k => k in item && typeof item[k] !== "boolean")) return false;
  const limited = item.room_invalid || item.room_unconfirmed;
  if (limited && item.room_mode !== "none") return false;
  // Older history has no settings. Unconfirmed or invalid history may
  // carry just the fail-closed mode and a marker from the service.
  if (!("room_revision" in item || "title_revision" in item || "room_title" in item))
    return limited || !("room_mode" in item);
  const revision = n => Number.isSafeInteger(n) && n >= 0;
  return revision(item.room_revision) && revision(item.title_revision) &&
    typeof item.room_title === "string" && ["project","read","none"].includes(item.room_mode) &&
    (item.room_revision > 0 || item.room_mode === "none");
}
function mergeRooms(items) {
  roomList = items;
  incompleteRooms.clear();
  const previous = new Map(roomInfo);
  roomInfo.clear();
  for (const item of items) {
    const id = item.conversation_id;
    roomNumber = Math.max(roomNumber, roomSerial(id));
    const pending = pendingRooms.get(id), old = pending || previous.get(id);
    if (!validRoomSettings(item)) {
      incompleteRooms.add(id);
      roomInfo.set(id, old || {conversation_id:id, message_count:item.message_count, room_invalid:true, room_mode:"none"});
      continue;
    }
    const local = pending && !pending.accepted;
    const active = id === selectedConversation;
    const draft = active ? inputNode.value : textChat?.hasDraft(id) || sharedDrafts.get(id);
    // A different window can publish this local room or change a saved
    // room while its draft is open. Keep the original until an explicit choice.
    const changed = old && (old.room_mode !== item.room_mode || old.room_revision !== item.room_revision);
    if (!roomReviews.has(id) && (local
        ? draft || old.room_title || old.room_mode !== "project" || (active && roomNode("name").open)
        : draft && changed)) {
      roomReviews.set(id, {local:!!local, mode:old.room_mode, title:old.room_title});
    }
    pendingRooms.delete(id);
    roomInfo.set(id, item);
  }
  // Missing a previously published room cannot turn it into a new, writable
  // one. Keep the last known settings for display, never for action.
  const missing = [];
  for (const [id, old] of previous) {
    if (roomInfo.has(id) || pendingRooms.has(id)) continue;
    incompleteRooms.add(id);
    roomInfo.set(id, old);
    missing.push(old);
  }
  if (!roomInfo.has("default") && !pendingRooms.has("default")) newRoomItem("default", "project");
  for (const [id, item] of pendingRooms) roomInfo.set(id, item);
  const seen = new Set();
  duplicateSerials.clear();
  for (const id of roomInfo.keys()) {
    const number = roomSerial(id);
    if (number && seen.has(number)) duplicateSerials.add(number);
    seen.add(number);
  }
  return [...pendingRooms.values(), ...items.filter(item => !pendingRooms.has(item.conversation_id)), ...missing];
}
function hasUnsentShared() {
  if (!membership) return false;
  for (const review of roomReviews.values()) if (review.local) return true;
  for (const [id, item] of pendingRooms)
    if (id !== "default" || item.room_title || item.room_mode !== "project") return true;
  for (const [id, text] of sharedDrafts)
    if (id !== selectedConversation && text) return true;
  return roomNode("name").open;
}
function renderConversations(conversations) {
  if (membership) conversations = mergeRooms(conversations);
  if (textChat) return textChat.sharedList(conversations);
  if (!conversations.some(function(item) { return item.conversation_id === "default"; })) {
    conversations = [{conversation_id:"default", message_count:0}, ...conversations];
  }
  const ids = conversations.map(function(item) { return item.conversation_id; });
  if (!ids.includes(selectedConversation)) {
    if (membership || !rosterKnown)
      conversations = [...conversations, {conversation_id:selectedConversation, message_count:0}];
    else {
      selectShared(ids[0]);
      return;
    }
  }
  conversationNode.replaceChildren();
  for (const item of conversations) {
    const option = document.createElement("option");
    option.value = item.conversation_id;
    option.textContent = roomLabel(item);
    conversationNode.append(option);
  }
  conversationNode.value = selectedConversation;
}

function renderRecipients(agents, codexAvailable, dshAvailable, grokAvailable) {
  availableAgents = agentAvailability(agents, codexAvailable, dshAvailable, grokAvailable);
  renderAgents(availableAgents);
}

// Project selections never change silently while a user is composing.
let membership;
const memberDrafts = new Map();

function receiveMembership(data) {
  if (!data) return;
  if (!textChat?.active() && !inputNode.value && !sendingHere()
      && memberDrafts.get(selectedConversation)?.revision !== data.revision)
    memberDrafts.delete(selectedConversation);
  if (!membership) installRoomControls();
  membership = data;
  document.getElementById("shared-new").hidden = !!membership.opening;
  for (const id of Object.keys(availableAgents)) {
    if (!data.members.includes(id)) availableAgents[id] = false;
  }
  renderAgents(availableAgents);
  textChat?.startup(data);
}

function renderRoomControls() {
  const id = selectedConversation, active = !textChat?.active();
  const item = roomInfo.get(id);
  const rename = roomNode("rename"), mode = roomNode("mode"), note = roomNode("note");
  document.getElementById("conversation-title").hidden = active;
  rename.hidden = mode.hidden = !active;
  const review = roomReviews.get(id);
  const busy = roomSaving.has(id) || review?.local;
  rename.disabled = mode.disabled = !roomReady() || sendingHere() || busy || !item || !!item.room_invalid;
  roomNode("name-save").disabled = roomNode("title").disabled || !roomReady();
  rename.textContent = roomName(id);
  rename.title = "重命名共享对话 · " + rename.textContent;
  const grants = new Set(membership.members.map(key => membership.files?.[key] || "none"));
  const shown = grants.size ? membership.project_files || (grants.size === 1 ? [...grants][0] : "") : "";
  const level = {write:"读写",read:"只读",none:"无文件工具"}[shown] ||
    (grants.size ? "保留原限制" : "暂无成员");
  roomNode("project").textContent = "跟随项目（" + level + "）";
  const unknown = item?.room_unconfirmed || uncertainModes.has(id) || pendingRooms.get(id)?.hasHistory;
  mode.value = unknown ? "" : item?.room_mode || "none";
  note.textContent = roomNotices.get(id) || (missingSettings() ? "等待核对本对话的设置。" :
    item?.room_invalid ? "设置无法核实，文件工具已停用。" :
    item?.room_unconfirmed || uncertainModes.has(id) ? "保存结果待核对，请重新设置文件权限。" :
    review?.local ? "对话已有首条消息。原稿「" + (review.title || defaultRoomName(id)) + "」可按原设置另开。" :
    review ? "文件权限已变化，请核对当前设置。" :
    pendingRooms.has(id) ? "首次发送成功后保存名称和文件权限。" : "");
  note.hidden = !active || !note.textContent;
}

async function saveRoom(item, field, value) {
  if (!roomReady() || sendingHere() || item?.conversation_id !== selectedConversation ||
      roomInfo.get(selectedConversation)?.room_invalid) return false;
  const id = item.conversation_id;
  const rename = field === "room_title";
  const revision = rename ? "title_revision" : "room_revision";
  if (pendingRooms.has(id)) {
    item[field] = value;
    editScope(id);
  } else {
    roomSaving.add(id);
    roomNotices.set(id, rename ? "正在保存名称…" : "正在限制后续操作，已有操作待核对。");
    updateComposer();
    try {
      const response = await fetch("/api/shared-room", {method:"POST",
        headers:{"Content-Type":"application/json", "X-Capability-Token":capabilityToken},
        body:JSON.stringify({conversation_id:id,[field]:value,[revision]:item[revision] || 0})});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      if (!rename) uncertainModes.delete(id);
      const current = roomInfo.get(id);
      if (current && result[revision] >= (current[revision] || 0)) {
        current[field] = result[field];
        editScope(id);
        current[revision] = result[revision];
        if (!rename) {
          delete current.room_unconfirmed;
          roomReviews.delete(id);
        }
      }
    } catch (error) {
      const message = error instanceof TypeError ? "请检查连接。" : error.message || "请刷新后核对设置。";
      roomNotices.set(id, "未确认保存。" + message + (rename ? "" : "请重新选择权限。"));
      if (rename) roomNode("name-error").textContent = message;
      else uncertainModes.add(id);
      refreshAll();
      return false;
    } finally {
      roomSaving.delete(id);
      updateComposer();
    }
  }
  roomNotices.delete(id);
  renderConversations(roomList);
  updateComposer();
  if (!pendingRooms.has(id)) refreshAll();
  return true;
}

function installRoomControls() {
  const dialog = roomNode("name"), name = roomNode("title");
  const cancel = roomNode("name-cancel"), save = roomNode("name-save");
  let editing;
  document.getElementById("shared-new").onclick = () => openSharedRoom();
  roomNode("rename").onclick = () => {
    textChat?.finishStartup();
    if (roomNode("rename").disabled) return;
    editing = roomInfo.get(selectedConversation);
    name.value = editing.room_title || "";
    name.placeholder = defaultRoomName(selectedConversation);
    roomNode("name-error").textContent = "";
    dialog.showModal();
    name.select();
  };
  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (save.disabled) event.preventDefault(); };
  roomNode("name-form").onsubmit = async event => {
    event.preventDefault();
    if (save.disabled || !roomReady()) return;
    const value = name.value.trim();
    if ([...value].length > 80 || /[\p{C}\p{Zl}\p{Zp}]/u.test(value)) {
      roomNode("name-error").textContent = "名称最多 80 个字符，请勿使用控制字符。";
      return;
    }
    const review = roomReviews.get(editing.conversation_id);
    if (review?.local) {
      review.title = value;
      dialog.close();
      updateComposer();
      return;
    }
    name.disabled = save.disabled = cancel.disabled = true;
    const saved = await saveRoom(editing, "room_title", value);
    name.disabled = save.disabled = cancel.disabled = false;
    if (saved) dialog.close();
    else updateComposer();
  };
  roomNode("mode").onchange = event => {
    textChat?.finishStartup();
    return saveRoom(roomInfo.get(selectedConversation), "room_mode", event.target.value);
  };
  window.onbeforeunload = event => {
    if (inquiries.size || hasUnsentShared() || inputNode.value || textChat?.hasOtherDrafts()) {
      event.preventDefault();
      event.returnValue = true;
    }
  };
}

function openSharedRoom(carry) {
  const id = "shared-" + (++roomNumber) + "-" + crypto.randomUUID();
  const mode = carry ? carry.room_mode : "project";
  newRoomItem(id, mode).room_title = carry?.room_title || "";
  if (carry) memberDrafts.set(id, {revision:carry.revision, ids:[...carry.ids]});
  renderConversations(roomList);
  if (textChat) textChat.select(id);
  else selectShared(id);
  if (carry) inputNode.value = carry.text;
  updateComposer();
  if (!inputNode.disabled) inputNode.focus();
}

function memberDraft() {
  let state = memberDrafts.get(selectedConversation);
  if (!state) {
    state = {revision:membership.revision, ids:[...membership.members]};
    memberDrafts.set(selectedConversation, state);
  }
  return state;
}

function memberTargets(scan, draft, current) {
  const ids = draft.ids;
  const item = roomInfo.get(selectedConversation);
  if (roomSaving.has(selectedConversation)) return {error:"正在保存对话设置，请稍候。"};
  if (roomReviews.has(selectedConversation)) return {error:"对话设置已变化，原稿已保留。请核对后再发送。"};
  if (item?.room_invalid || item?.room_unconfirmed || uncertainModes.has(selectedConversation))
    return {error:"请核对本对话的文件权限。"};
  if (draft.revision !== current.revision) return {error:"项目成员已更新，请重新核对接收人。"};
  if (!current.members.length) return {error:"在桌面菜单「Agent 管理」中启用成员。"};
  if (!item) return {error:"当前共享对话不可用，请刷新后核对。"};
  if (!ids.length) return {error:"请至少选择一个接收人。"};
  if (!ids.every(id => current.members.includes(id))) return {error:"成员已变化，请核对本次名单。"};
  const targets = scan.people;
  if (scan.all && (targets.length || ids.length !== current.members.length))
    return {error:"全体发送不能与具体点名或手选子集混用。"};
  const allowed = targets.length ? ids.filter(x => current.collaboration.includes(x)) : ids;
  const denied = targets.find(x => !allowed.includes(x));
  if (denied) {
    const why = !current.members.includes(denied) ? "未启用，请在 Agent 管理核对。"
      : !ids.includes(denied) ? "未勾选，请核对本次成员。" : "未获协作授权，请核对项目权限。";
    return {error:agentLabel(denied) + " " + why};
  }
  const policy = {room_mode:item.room_mode || "none", room_revision:item.room_revision || 0};
  if (pendingRooms.has(selectedConversation)) policy.room_title = item.room_title;
  return targets.length ? {recipients:[targets[0]], collaboration_scope:allowed, ...policy}
    : {recipients:ids, ...policy};
}

const pickerNotes = new Map();
let pickerTitle;
function renderMemberPicker(delivery, preview) {
  if (!membership) return;
  renderRoomControls();
  const panel = document.getElementById("member-picker");
  panel.hidden = delivery || !!textChat?.active();
  if (panel.hidden) return;
  const state = memberDraft();
  const stale = state.revision !== membership.revision;
  const room = selectedConversation, review = roomReviews.get(room);
  const key = JSON.stringify([room, membership, stale, review, review && roomInfo.get(room)?.room_revision]);
  if (key !== panel.dataset.key) {
    panel.dataset.key = key;
    pickerNotes.clear();
    pickerTitle = textElement("strong", "", "本次成员");
    panel.replaceChildren(pickerTitle);
    if (stale) {
      const button = textElement("button", "api-btn", "重新核对名单");
      button.type = "button";
      button.onclick = () => {
        editScope();
        memberDrafts.set(selectedConversation, {
          revision:membership.revision, ids:state.ids.filter(id => membership.members.includes(id))
        });
        updateComposer();
      };
      panel.append(button, textElement("span", "", "现有成员：" + (membership.members.map(agentLabel).join("、") || "暂无")));
    } else for (const id of membership.members) {
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = state.ids.includes(id);
      box.onchange = () => {
        editScope();
        state.ids = membership.members.filter(x => x === id ? box.checked : state.ids.includes(x));
        updateComposer();
      };
      const note = textElement("span", "first");
      pickerNotes.set(id, note);
      label.append(box, textElement("span", "", " " + agentLabel(id)), note);
      panel.append(label);
    }
    if (review) {
      const accept = textElement("button", "api-btn", review.local ? "采用当前设置" : "确认当前权限");
      accept.type = "button";
      accept.onclick = () => {
        roomReviews.delete(room);
        updateComposer();
      };
      panel.append(accept);
      if (review.local) {
        const keep = textElement("button", "api-btn", "按原设置另开");
        keep.type = "button";
        keep.onclick = () => {
          const carry = {...memberDraft(), text:inputNode.value, room_mode:review.mode, room_title:review.title};
          roomReviews.delete(room);
          editScope();
          inputNode.value = "";
          openSharedRoom(carry);
        };
        panel.append(keep);
      }
    }
  }
  pickerTitle.textContent = !preview || preview.error ? "本次成员" : preview.route.collaboration_scope ? "可协作" : "发给";
  for (const [id, note] of pickerNotes) {
    const excluded = preview?.scan.kind === "collaboration" && state.ids.includes(id)
      && !membership.collaboration.includes(id);
    note.textContent = excluded ? "不可协作" : "";
    note.hidden = !excluded;
  }
  for (const item of panel.querySelectorAll("input,button,select")) item.disabled = sendingHere() || !roomReady();
}

// Keep a lost response separate from the next draft, including later
// submissions in the same room. No automatic POST to /api/messages.
let inquiryNumber = 0;
const inquiries = new Map(), draftRequests = new Map();
const confirmationNotes = new Map();
function pendingFor(room) {
  return inquiries.get(room) || [];
}
function sameRoute(original, current) {
  const {request_id, room_title, ...fixed} = original;
  const {request_id:unused, room_title:title, ...next} = current;
  return (title === room_title || title === undefined && roomInfo.get(current.conversation_id)?.room_title === room_title)
    && JSON.stringify(fixed) === JSON.stringify(next);
}
function pendingMatch(room, content) {
  return pendingFor(room).find(x => x.message.content === content);
}
function draftMessage(room, content, route) {
  return {conversation_id:room, content, ...(membership && {member_revision:membership.revision}), ...route};
}
function retryProblem(entry, message) {
  if (entry.state !== "missing") return "发送结果待核，请先核对原请求。";
  if (!sameRoute(entry.message, message)) return "发送范围有变化，请先核对原请求。";
  return "";
}
function renderInquiries() {
  const list = document.getElementById("send-queries");
  const items = textChat?.active() ? [] : pendingFor(selectedConversation);
  const retry = submissions.get(selectedConversation)?.previous;
  const key = items.map(r => r.number + r.state + (r === retry)).join(",");
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.hidden = !items.length;
  list.replaceChildren();
  for (const record of items) {
    const checking = record.state === "checking";
    const text = [...record.message.content].slice(0, 18).join("");
    const status = checking ? "核对中…" : record.state === "missing"
      ? "暂未查到。可核对后再发原稿。" : "结果待核，未自动补发。";
    const line = textElement("div", "", "第 " + record.number + " 笔「" + text + "」" + status);
    const button = textElement("button", "api-btn", "核对发送结果");
    button.type = "button";
    button.disabled = checking || retry === record;
    button.onclick = () => checkReceipt(record);
    line.append(button);
    list.append(line);
  }
}

function receiptFields(message) {
  const {content, history_confirmation, ...fields} = message;
  return fields;
}
async function matchesAcceptance(message, channel, receipt) {
  if (receipt?.status !== "accepted" || receipt.conversation_id !== message.conversation_id ||
      receipt.channel !== channel || receipt.request_id !== message.request_id ||
      !Number.isSafeInteger(receipt.user_message_id) || receipt.user_message_id < 1 ||
      JSON.stringify(receipt.recipients) !== JSON.stringify(message.recipients)) return false;
  const ids = receipt.assistant_message_ids;
  if (!ids || Object.keys(ids).length !== message.recipients.length) return false;
  const children = message.recipients.map(id => ids[id]);
  if (new Set(children).size !== children.length ||
      children.some(id => !Number.isSafeInteger(id) || id <= receipt.user_message_id)) return false;
  const body = JSON.stringify([channel, message.content, receiptFields(message)]);
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(body));
  return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, "0")).join("") === receipt.request_tag;
}

async function postJSON(path, body, milliseconds) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), milliseconds);
  try {
    const response = await fetch(path, {method:"POST", signal:controller.signal,
      headers:{"Content-Type":"application/json", "X-Capability-Token":capabilityToken},
      body:JSON.stringify(body)});
    return {response, payload:await response.json()};
  } finally { clearTimeout(timeout); }
}

function forgetInquiry(record) {
  const room = record.room;
  const rest = pendingFor(room).filter(item => item !== record);
  if (rest.length) inquiries.set(room, rest);
  else inquiries.delete(room);
}

async function checkReceipt(record) {
  const {room, message, channel} = record;
  if (!pendingFor(room).includes(record) || record.state === "checking" ||
      submissions.get(room)?.previous === record) return;
  record.state = "checking";
  if (room === selectedConversation) updateComposer();
  let state = "unknown";
  try {
    const query = {receipt_version:1, channel, ...receiptFields(message)};
    const {response, payload} = await postJSON("/api/shared-receipt", query, 5000);
    if (response.status === 200 && payload?.receipt_version === 1 && payload.channel === channel &&
        payload.conversation_id === room && payload.request_id === message.request_id) {
      if (payload.accepted === true && await matchesAcceptance(message, channel, payload.receipt))
        state = "accepted";
      else if (payload.accepted === false && !("receipt" in payload)) state = "missing";
    }
  } catch {
    // Even a malformed or unreadable reply must leave this exact inquiry available.
  }
  record.state = state;
  if (state === "accepted") {
    forgetInquiry(record);
    if (!submissions.has(room)) endSubmission(record);
    if (draftRequests.get(room) === message) draftRequests.delete(room);
    confirmationNotes.set(room, "已核实第 " + record.number + " 笔已受理，可查看原对话。");
  }
  if (room === selectedConversation) {
    updateComposer();
    if (state === "accepted") refreshAll(true);
  }
}

async function postMessageOnce(operation, confirmation) {
  const {room, message, channel, previous} = operation;
  const body = confirmation ? {...message, history_confirmation:confirmation} : message;
  if (message.routing_version && new TextEncoder().encode(JSON.stringify(body)).length > 100000)
    throw new Error("消息和点名说明过长，请缩短后发送。");
  try {
    const result = await postJSON("/api/messages", body, 10000);
    const {response, payload} = result;
    if (response.status === 202 && (!channel || await matchesAcceptance(message, channel, payload))) return result;
    if ([400,403,409,413].includes(response.status) &&
        (typeof payload?.error === "string" && payload.error.trim() ||
         response.status === 409 && typeof payload?.history_confirmation === "string" && Array.isArray(payload.added)))
      return result;
  } catch {
    // A broken connection can follow a committed acceptance.
  }
  if (!channel) throw new Error("查询结果待核，请先查看原对话。");
  if (previous) forgetInquiry(previous);
  const record = {room, message, channel, raw:operation.raw, revision:operation.revision,
    number:previous?.number || ++inquiryNumber, state:"unknown"};
  inquiries.set(room, [...pendingFor(room), record]);
  return {unconfirmed:record};
}

async function confirmSharedHistory(challenge, room) {
  const dialog = document.getElementById("shared-history");
  const who = challenge.added.map(agentLabel).join("、");
  document.getElementById("shared-notice").textContent = "允许 " + who + " 查看「" + roomName(room) +
    "」的近期消息和回复吗？其中可能包含你之前只发给其他成员的内容。带草稿另开不会发送，也不带入旧消息。";
  dialog.returnValue = "";
  const choice = new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue), {once:true}));
  dialog.showModal();
  return choice;
}

// Shared send preview. Keep offsets in this textarea only. The server checks the
// ordinal (including protected signs) and the complete original token again.
const sharedIDs = ["codex", "deepseek-harness", "grok"];
const sharedWords = Object.fromEntries(sharedIDs.flatMap((id, i) =>
  [...new Set([id, ...mentionOptions[i].prefixes])].map(word => [word, id])));
const rules = {routing_version:1, words:sharedWords, registry:sharedIDs, everyone:mentionOptions.at(-1).prefixes};
const reservedWords = [...Object.keys(rules.words), ...rules.everyone].sort((a,b) => b.length-a.length);
const knownName = new RegExp(reservedWords.join("|").replaceAll(" ", "[ \\t]+"), "iy");
let routingReady = false;
let draftView = 0;
let composing = false, compositionTail = false, imeKey = false;
let paintedPreview = "";
const bodyDecisions = new Map();
// Text can be entered before the first roster identifies this as a managed page.
// Keep it separate from recipient choices, which need a verified revision.
const sharedDrafts = new Map();

function receiveRouting(info) {
  routingReady = info.routing_version === rules.routing_version &&
    JSON.stringify(info.registry) === JSON.stringify(rules.registry) &&
    JSON.stringify(info.everyone) === JSON.stringify(rules.everyone) &&
    Object.keys(info.words || {}).length === Object.keys(rules.words).length &&
    Object.keys(rules.words).every(k => info.words[k] === rules.words[k]) &&
    (!membership || Boolean(info.membership));
}

function identifyDraft() {
  const item = roomInfo.get(selectedConversation);
  return JSON.stringify([selectedConversation, inputNode.value, membership, membership && memberDraft().ids,
    item?.room_mode, item?.room_revision, item?.room_title, roomReviews.get(selectedConversation),
    availableAgents, routingReady, deliverySelected()]);
}

function leaveDraft() {
  snapshots.clear();
  errorNode.style.display = "none";
  statusNode.textContent = "正在更新";
  statusNode.className = "";
  draftView++;
  bodyDecisions.clear();
  hideMentionSuggestions();
  dismissedMentionStart = null;
  paintedPreview = "";
  composing = imeKey = compositionTail = false;
}

function switchSharedDraft(id) {
  if (selectedConversation === id) return;
  sharedDrafts.set(selectedConversation, inputNode.value);
  leaveDraft();
  selectedConversation = id;
  inputNode.value = sharedDrafts.get(id) || "";
}

function atWord(pattern, text, offset) {
  pattern.lastIndex = offset;
  return pattern.exec(text)?.[0] || "";
}

function scanMentions(text) {
  // Treat pasted record separators and BOMs as URL boundaries on both runtimes.
  const masked = text.replace(/```[\s\S]*?(?:```|$)|`[^`\r\n]*`|https?:\/\/[^\s\x1c-\x1f\x85]+/gi,
    value => " ".repeat(value.length));
  const marks = [], people = [], pending = [], literals = [], broadcasts = [];
  let count = 0, consumed = -1, all = false, first;
  for (const signs of text.matchAll(/[@＠]+/g)) {
    const start = signs.index, after = start + signs[0].length, single = signs[0].length === 1;
    const ordinal = count + 1;
    count += signs[0].length;
    const before = text.slice(Math.max(0, start-2), start);
    if (start < consumed || masked[start] === " " || before.endsWith("\\")) continue;
    const embedded = single && start !== consumed && /[A-Za-z0-9_]$/.test(before);
    const pkg = /([a-z0-9][a-z0-9_-]*(?:\.[a-z0-9_-]+)*)\/([a-z0-9][a-z0-9_-]*(?:\.[a-z0-9_-]+)*)(?:@(?:[~^]?[0-9]+(?:\.[0-9]+)*(?:-[a-z0-9.-]+)?|latest|next))?(?![\p{L}\p{N}_@＠/-]|\.[a-z0-9])/iuy;
    pkg.lastIndex = after;
    const npm = single && pkg.exec(text);
    if (npm && /^[\x00-\x7f]+$/.test(npm[0]) && !npm.slice(1).some(part => reservedWords.some(w => w.startsWith(part.toLowerCase())))) {
      consumed = pkg.lastIndex;
      continue;
    }
    const boundary = !!membership || !/[\p{L}\p{N}_]$/u.test(before);
    const raw = single ? atWord(knownName, text, after) : "";
    const key = raw.toLowerCase().replace(/[ \t]+/g, " ");
    const broadcast = rules.everyone.includes(key);
    const exact = raw && !atWord(/[A-Za-z0-9_/-]|\.[A-Za-z0-9]/y, text, after+raw.length);
    const word = exact ? raw : atWord(/[\p{L}\p{N}_-]+(?:[./][\p{L}\p{N}_-]+)*/uy, text, after);
    if (embedded && (exact || word.includes("."))) continue;
    consumed = after + word.length;
    const token = text.slice(start, consumed);
    const mark = {start, after, end:consumed, ordinal, token, single, boundary, embedded};
    marks.push(mark);
    if (exact) {
      const tail = atWord(/[ \t]+[A-Za-z]+(?=[\s\x1c-\x1f\x85]*$)/y, text, consumed);
      if (tail && reservedWords.some(w => w.startsWith(key + " " + tail.trim().toLowerCase()))) {
        mark.end += tail.length;
        mark.problem = "请补全成员名。";
      } else if (!broadcast) {
        mark.id = rules.words[key];
        first ??= mark;
        if (!people.includes(mark.id)) people.push(mark.id);
      } else if (text[start] === "＠") {
        mark.confirmAll = true;
        mark.problem = "如需发给全体，请单独选择 @all。";
      } else if (boundary) {
        mark.id = "all";
        all = true;
      }
    } else if (!word || (single && reservedWords.some(w => w.startsWith(word.toLowerCase())))) {
      mark.problem = "请先选择成员，或删除、转义未完成的点名。";
    } else {
      mark.choice = true;
      mark.canBroadcast = !membership && boundary && broadcast && text[start] === "@" &&
        text[after+raw.length] === ".";
      mark.picked = bodyDecisions.get(ordinal);
      if (mark.picked === "text") literals.push({ordinal, token});
      else if (mark.picked === "all" && mark.canBroadcast) {
        broadcasts.push({ordinal, token});
        all = true;
      } else {
        const excerpt = [...word].slice(0,24).join("") + (word.length > 24 ? "…" : "");
        mark.problem = mark.canBroadcast ? "这处标记可能发给全体，请选择解释。"
          : "未识别 " + excerpt + "，请核对名字或按正文保留。";
      }
    }
    if (mark.problem) pending.push(mark);
  }
  const kind = all ? "all" : first ? "collaboration" : "plain";
  const fields = {routing_version:rules.routing_version, intent:kind, literal_marks:literals};
  if (broadcasts.length) fields.broadcast_marks = broadcasts;
  return {kind, all, marks, first, people, pending, fields};
}

function recipientsForText(content, scan = scanMentions(content)) {
  if (scan.pending.length) return [];
  if (scan.kind === "collaboration") return [scan.first.id];
  return sharedIDs.filter(id => id !== "grok" || availableAgents.grok);
}

function getMentionContext(scan = scanMentions(inputNode.value)) {
  if (!routingReady || sendingHere() || composing || textChat?.active() || deliverySelected()) return null;
  const caret = inputNode.selectionStart;
  if (caret !== inputNode.selectionEnd) return null;
  const text = inputNode.value;
  const mark = scan.marks.findLast(m => m.after <= caret);
  if (!mark?.single || mark.picked) return null;
  const {start, after, boundary} = mark;
  const query = text.slice(after, caret).toLowerCase().replace(/[ \t]+/g, " ");
  if (/[\r\n]/.test(query) || query.length > 16) return null;
  const state = membership && memberDraft();
  if (state && (state.revision !== membership.revision || !state.ids.length)) return null;
  const options = mentionOptions.filter((option, i) => {
    const id = sharedIDs[i];
    if (!option.prefixes.some(prefix => prefix.startsWith(query))) return false;
    if (!id) {
      const ids = state ? state.ids : sharedIDs.filter(x => x !== "grok" || availableAgents.grok);
      return boundary && (!state || ids.length === membership.members.length) &&
        ids.every(x => availableAgents[x] && !pendingAgents.has(x));
    }
    return availableAgents[id] && !pendingAgents.has(id) && (!state || state.ids.includes(id) && membership.collaboration.includes(id));
  });
  if (!options.length || (!query && options[0].token === "@all")) return null;
  // A questionable word may also contain Chinese prose or a path.
  // Correct only the name under the caret, not the rest of that word.
  const tail = atWord(/[A-Za-z0-9_-]+/y, text, caret);
  const end = mark.choice ? caret + tail.length : Math.max(mark.end, caret);
  const key = JSON.stringify([start, end, caret, identifyDraft(), options.map(x => x.token)]);
  return {start, end, key, options, mark};
}

function hideMentionSuggestions() {
  mentionSuggestionsNode.hidden = true;
  inputNode.setAttribute("aria-expanded", "false");
  inputNode.removeAttribute?.("aria-activedescendant");
  mentionSuggestionsNode.replaceChildren();
  visibleMentionOptions = [];
  currentMentionKey = "";
  activeMentionIndex = 0;
}

function updateMentionSuggestions(scan) {
  const context = getMentionContext(scan);
  if (!context || context.start === dismissedMentionStart) {
    hideMentionSuggestions();
    return;
  }
  if (context.key !== currentMentionKey) {
    currentMentionKey = context.key;
    activeMentionIndex = 0;
    visibleMentionOptions = context.options;
    mentionSuggestionsNode.replaceChildren();
    visibleMentionOptions.forEach((option, index) => {
      const button = textElement("button", "mention-option");
      button.type = "button";
      button.id = "mention-option-" + index;
      button.tabIndex = -1;
      button.setAttribute("role", "option");
      button.dataset.index = String(index);
      const label = textElement("span", "mention-option-label");
      label.append(textElement("span", "mention-option-name", option.label));
      label.append(textElement("span", "mention-option-description",
        option.token === "@all" ? "发给全体" : "先接手"));
      button.append(label, textElement("span", "mention-option-token", option.token));
      mentionSuggestionsNode.append(button);
    });
  }
  mentionSuggestionsNode.hidden = false;
  inputNode.setAttribute("aria-expanded", "true");
  Array.from(mentionSuggestionsNode.children).forEach((button, index) => {
    const active = index === activeMentionIndex;
    button.className = "mention-option" + (active ? " active" : "");
    button.setAttribute("aria-selected", String(active));
    if (active) {
      inputNode.setAttribute("aria-activedescendant", button.id);
      showActiveOption(button);
    }
  });
}

function showActiveOption(button) {
  const list = mentionSuggestionsNode;
  if (button.offsetTop < list.scrollTop) list.scrollTop = button.offsetTop;
  const bottom = button.offsetTop + button.offsetHeight;
  if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
}

// Include the extra boundary characters stripped by the service. Keep raw
// textarea offsets for mentions, edit history and deciding which draft to clear.
function sharedContent(text) {
  const blank = /[\s\x1c-\x1f\x85]/;
  let start = 0, end = text.length;
  while (start < end && blank.test(text[start])) start++;
  while (start < end && blank.test(text[end-1])) end--;
  return text.slice(start,end);
}

function overLimit(text) {
  return text.length > 20000 && [...sharedContent(text)].length > 20000;
}

function completeMention(index) {
  const context = getMentionContext();
  const option = visibleMentionOptions[index];
  if (!context || !option || currentMentionKey !== context.key) {
    hideMentionSuggestions();
    return false;
  }
  const suffix = inputNode.value.slice(context.end);
  const needsSpace = !suffix || !/^[\s,，。.!?！？:：;；、）)\]]/.test(suffix);
  const {mark} = context;
  const keep = mark.end === context.end && mark.id &&
    (mark.id === "all" ? option.token === "@all" : agentLabel(mark.id) === option.label);
  const separator = mark.embedded ? " " : "";
  const insertion = separator + (keep ? mark.token : option.token) + (needsSpace ? " " : "");
  const next = inputNode.value.slice(0, context.start) + insertion + suffix;
  if (overLimit(next)) {
    composeHint.textContent = "补全后超过长度限制，请缩短消息。";
    return false;
  }
  inputNode.value = next;
  editSharedDraft();
  const caret = context.start + insertion.length;
  inputNode.setSelectionRange(caret, caret);
  dismissedMentionStart = context.start + separator.length;
  bodyDecisions.clear();
  hideMentionSuggestions();
  inputNode.focus();
  updateComposer();
  return true;
}

function agentLabel(agentId) {
  return ({codex:"Codex", "deepseek-harness":"DeepSeek Harness", grok:"Grok"})[agentId] || String(agentId);
}

const deliveryPanel = document.getElementById("delivery-panel");
const deliveryOnce = document.getElementById("delivery-once");
const deliveryQuery = document.getElementById("delivery-query");
const deliveryHelp = document.getElementById("delivery-help");
const deliveryInfo = document.getElementById("delivery-info");
const deliveryRefresh = document.getElementById("delivery-refresh");
const deliveryOrdinary = document.getElementById("delivery-ordinary");
function installDeliveryActions() {
  /*__DELIVERY_SCRIPT__*/
}
const deliveryActions = installDeliveryActions();
let deliveryState = null;
let refreshingDelivery = false;
const protectedDrafts = new Set();
const deliveryDraftKey = () => selectedConversation;

function deliverySummary(card) {
  const s = card.snapshot, local = s.local;
  const reason = {origin:"远端地址与登记不符", root:"目录身份已变化", config:"仓库配置暂不支持",
    branch:"分支无法确认", git_failed:"Git 读取失败", git_missing:"未找到 Git", gh_missing:"未找到 GitHub CLI",
    login:"请在普通终端核对 gh 登录账号", access:"无权访问或资源不存在", network:"GitHub 请求失败或超时",
    pr_unknown:"PR 身份不明确", ci_unknown:"检查记录不明确", changed:"读取期间版本变动",
    timeout:"查询超时", expired:"查询过期", exit_unknown:"查询进程退出未确认"};
  const parts = [card.message_id ? "消息 #" + card.message_id : "本机刷新",
                 new Date(card.observed * 1000).toLocaleTimeString("zh-CN")];
  if (local) parts.push(local.branch + " · " + local.head.slice(0, 8),
    "已暂存 " + local.staged + "，未暂存 " + local.unstaged + "，未跟踪 " + local.untracked + "，冲突 " + local.conflicts);
  else parts.push("本地状态无法确认");
  if (s.remote === "open") {
    parts.push((s.draft ? "草稿 " : "") + "PR #" + s.pr + " → main");
    const label = {pending:"进行中", success:"通过", failure:"失败", cancelled:"取消", skipped:"跳过"};
    parts.push(s.matches ? "Windows CI " + (label[s.ci] || "未知") + "（仅供参考）" : "PR 与本地提交不同，未判定 CI");
  } else parts.push(s.remote === "no_pr" ? "该分支没有到 main 的开放 PR" : "远端状态未知");
  if (s.error) parts.push(reason[s.error] || "查询未核实");
  return parts.join(" · ");
}

function deliveryRefreshLabel() {
  return deliveryState?.b1 === true ? "刷新状态（会停止本对话的异常处理）" : "仅刷新状态";
}

function showDelivery(card) {
  if (!deliveryPanel) return;
  if (membership) card = null;
  const protect = !textChat?.active() && protectedDrafts.has(deliveryDraftKey());
  if (!card || deliveryState?.room !== selectedConversation ||
      card.version !== deliveryState?.version) {
    deliveryOnce.checked = false;
    deliveryQuery.hidden = true;
    showDeliveryHelp(false);
  }
  deliveryState = card && !textChat?.active() ? {...card, room:selectedConversation} : null;
  deliveryActions?.sync(deliveryState);
  deliveryPanel.hidden = !deliveryState && !protect;
  if (!deliveryState) {
    document.getElementById("delivery-repo").textContent = "（等待核对）";
    document.getElementById("delivery-status").hidden = true;
    if (protect) updateComposer();
    return;
  }
  document.getElementById("delivery-repo").textContent = card.repo;
  document.getElementById("delivery-status").hidden = !card.snapshot;
  const result = document.getElementById("delivery-result");
  const summary = card.snapshot ? deliverySummary(card) : "";
  if (result.textContent !== summary) result.textContent = summary;
  if (!refreshingDelivery) deliveryRefresh.textContent = deliveryRefreshLabel();
  updateComposer();
}

function showDeliveryHelp(open) {
  deliveryHelp.hidden = !open;
  deliveryInfo.setAttribute("aria-expanded", String(open));
}
deliveryInfo?.addEventListener("click", () => showDeliveryHelp(deliveryHelp.hidden));
deliveryOrdinary?.addEventListener("click", function() {
  if (sendingHere() || textChat?.active()) return;
  protectedDrafts.delete(deliveryDraftKey());
  deliveryOnce.checked = false;
  deliveryPanel.hidden = !deliveryState;
  updateComposer();
});
deliveryOnce?.addEventListener("change", function() {
  showDeliveryHelp(false);
  if (deliveryOnce.checked) protectedDrafts.add(deliveryDraftKey());
  else protectedDrafts.delete(deliveryDraftKey());
  updateComposer();
});
deliveryRefresh?.addEventListener("click", async function() {
  if (!sendReady() || !deliveryState || deliveryState.room !== selectedConversation || refreshingDelivery || textChat?.active()) return;
  const room = selectedConversation;
  refreshingDelivery = true;
  deliveryRefresh.disabled = true;
  deliveryRefresh.textContent = "查询中…";
  updateComposer();
  try {
    const response = await fetch("/api/delivery/refresh", {method:"POST",
      headers:{"Content-Type":"application/json", "X-Capability-Token":capabilityToken},
      body:JSON.stringify({conversation_id:room, delivery_version:deliveryState.version})});
    if (!response.ok) throw Error();
  } catch {
    if (room === selectedConversation) alert("刷新未确认，请核对当前工作目录和页面状态。未发送模型请求。");
  } finally {
    refreshingDelivery = false;
    deliveryRefresh.textContent = deliveryRefreshLabel();
    await refreshAll();
  }
});

function deliverySelected() {
  return deliveryOnce?.checked && deliveryState?.room === selectedConversation && !textChat?.active();
}

let decisionDraft = "", renderedChoices = "", currentPreview;
function buildPreview() {
  const key = identifyDraft();
  if (decisionDraft !== key) {
    bodyDecisions.clear();
    decisionDraft = key;
  }
  // Native maxlength counts UTF-16 units and silently drops the end of
  // pasted messages, including any later recipients. Reject the whole draft.
  if (overLimit(inputNode.value)) return {
    scan:{marks:[], pending:[]}, route:{}, error:"消息不能超过 20000 个字符，请缩短后发送。", key};
  const scan = scanMentions(inputNode.value);
  const route = membership ? memberTargets(scan, memberDraft(), membership) :
    {recipients:recipientsForText(inputNode.value, scan),
     ...(scan.kind === "collaboration" && {collaboration_scope:sharedIDs})};
  const check = new Set([...(membership && route.collaboration_scope || route.recipients || []), ...scan.people]);
  const unavailable = [...check].filter(id => !availableAgents[id]);
  const busy = [...check].filter(id => pendingAgents.has(id));
  let error = route.error;
  if (!sendReady()) error = "正在核对成员、权限和对话记录，暂不能发送。";
  else if (!routingReady) error = "无法核对发送规则，请刷新工作台。";
  else if (textChat?.sharedUnavailable()) error = "当前共享对话不可用，已暂停发送。可复制未发送的草稿。";
  else if (protectedDrafts.has(deliveryDraftKey())) error = "这条草稿仅限 Codex。请重新勾选只读查询，或明确改为普通发送。";
  else if (!error && unavailable.length) error = unavailable.map(agentLabel).join("、") + " 当前不可用，请核对成员或调整名单。";
  else if (!error && busy.length) error = busy.map(agentLabel).join("、") + " 正在处理当前对话，请稍候或调整名单。";
  else if (!error && scan.pending.length) {
    const mark = scan.pending[0];
    error = "第 " + mark.ordinal + " 处：" + mark.problem;
    if (mark.confirmAll) {
      const ids = membership?.members || sharedIDs.filter(id => id !== "grok" || availableAgents.grok);
      error += "全体包括 " + ids.map(agentLabel).join("、") + "。";
    }
  }
  const scope = {...route, ...scan.fields};
  const content = sharedContent(inputNode.value);
  const pending = pendingMatch(selectedConversation, content);
  if (!error && pending) error = retryProblem(pending, draftMessage(selectedConversation, content, scope));
  return {scan, route:scope, error, key:JSON.stringify([key, scope, error, draftView])};
}

function renderDecisions(preview) {
  const panel = document.getElementById("mention-decisions");
  const choices = preview?.scan.marks.filter(mark => mark.choice) || [];
  panel.hidden = !choices.length;
  const key = choices.length ? preview.key : "";
  if (renderedChoices === key) return;
  renderedChoices = key;
  panel.replaceChildren();
  // Bound DOM work for a long paste. Keep recently resolved words available
  // for undo and advance with the first remaining decision.
  const index = choices.findIndex(mark => !mark.picked);
  const start = Math.max(0, (index < 0 ? choices.length : index) - 2);
  for (const {ordinal, token, canBroadcast, picked} of choices.slice(start, start+6)) {
    const line = document.createElement("div");
    const decision = !picked ? "" : picked === "text" ? "（正文）" : "（全体）";
    const excerpt = token.length > 35 ? [...token].slice(0,32).join("") + "…" : token;
    const name = textElement("span", "", "第 " + ordinal + " 处 " + excerpt + decision);
    name.title = token;
    line.append(name);
    const action = (label, kind) => {
      const button = textElement("button", "api-btn", label);
      button.type = "button";
      button.setAttribute("aria-label", label + "，第 " + ordinal + " 处 " + excerpt);
      button.onclick = () => {
        if (sendingHere() || composing || buildPreview().key !== preview.key) return;
        editScope();
        if (kind) bodyDecisions.set(ordinal, kind);
        else bodyDecisions.delete(ordinal);
        updateComposer();
        inputNode.focus();
      };
      line.append(button);
    };
    if (picked) action("撤销");
    else {
      action("按正文保留", "text");
      if (canBroadcast) action("按全体解释", "all");
    }
    panel.append(line);
  }
  if (choices.length > start+6)
    panel.append(textElement("span", "", "后面还有 " + (choices.length-start-6) + " 处，请依次核对。"));
}

function highlightFirst(preview) {
  const layer = document.getElementById("mention-ink");
  layer.hidden = true;
  if (!preview || preview.error || !preview.route.collaboration_scope) return;
  const {first, marks} = preview.scan;
  let visible = false;
  if (!composing && inputNode.clientWidth && inputNode.clientHeight) {
    // Mirror only the background. Keep IME, caret, selection and scrolling native.
    const text = inputNode.value;
    const mark = textElement("mark", "", first.token);
    layer.style.width = inputNode.clientWidth + "px";
    layer.style.height = inputNode.clientHeight + "px";
    layer.replaceChildren(document.createTextNode(text.slice(0, first.start)), mark,
      document.createTextNode(text.slice(first.end) + (text.endsWith("\n") ? "\u200b" : "")));
    layer.hidden = false;
    layer.scrollTop = inputNode.scrollTop;
    layer.scrollLeft = inputNode.scrollLeft;
    const rect = inputNode.getBoundingClientRect();
    const boxes = Array.from(mark.getClientRects());
    visible = boxes.length > 0 && Math.abs(inputNode.scrollHeight - layer.scrollHeight) <= 1 &&
      boxes.every(b => b.top >= rect.top && b.bottom <= rect.bottom && b.left >= rect.left && b.right <= rect.right);
    layer.hidden = !visible;
  }
  const note = pickerNotes.get(first.id);
  if (note) {
    const alias = first.token.slice(1).toLowerCase() !== agentLabel(first.id).toLowerCase();
    note.hidden = visible && !alias && marks.filter(m => m.id && m.id !== "all").length === 1;
    note.textContent = note.hidden ? "" : "先接手";
  }
}

function sharedHint(preview) {
  if (preview.error) return preview.error;
  const {route, scan} = preview;
  const recipients = route.recipients.map(agentLabel).join("、");
  if (!membership) {
    if (route.collaboration_scope) {
      const names = route.collaboration_scope.map(id => agentLabel(id) +
        (id === scan.first.id ? "（先接手）" : availableAgents[id] ? "" : "（当前不可用）")).join("、");
      return "可协作 · " + names;
    }
    return (scan.all ? "含全体标记，发给 " : "发给 ") + recipients;
  }
  const participants = route.collaboration_scope || route.recipients;
  const ceilings = participants.map(id => membership.files?.[id] || "none");
  ceilings.push(route.room_mode, membership.project_files);
  let hint = "本对话后续成员可能看到近期消息和回复。";
  if (ceilings.includes("none")) hint += "本次无文件工具。";
  else if (ceilings.includes("read")) hint += "本次文件只读。";
  else if (!route.collaboration_scope && route.recipients.length > 1)
    hint += "多人讨论仅可读文件，修改请单选成员或发起协作。";
  return hint;
}

function updateComposer() {
  const delivery = deliverySelected(), api = textChat?.active();
  if (deliveryQuery) deliveryQuery.hidden = !delivery;
  composeHint.className = delivery ? "compose-hint query" : "compose-hint";
  composerNode.className = delivery || api ? "composer" : "composer shared";
  if (api || delivery) inputNode.setAttribute("maxlength", "20000");
  else inputNode.removeAttribute?.("maxlength");
  currentPreview = api || delivery ? null : buildPreview();
  renderMemberPicker(delivery, currentPreview);
  renderInquiries();
  const desc = document.getElementById("send-description");
  if (!currentPreview) {
    hideMentionSuggestions();
    renderDecisions(null);
    highlightFirst(null);
    paintedPreview = decisionDraft = "";
    bodyDecisions.clear();
    sendButton.removeAttribute?.("aria-describedby");
    if (api) return textChat.controls();
  }
  inputNode.disabled = sendingHere();
  inputNode.placeholder = delivery ? "直接输入问题，例如“当前分支的 Windows CI 通过了吗？”" : cliPlaceholder;
  if (deliveryRefresh) deliveryRefresh.disabled = !sendReady() || refreshingDelivery || sendingHere() || pendingAgents.has("codex");
  if (deliveryOnce) deliveryOnce.disabled = !sendReady() || sendingHere() || refreshingDelivery || !deliveryState;
  if (deliveryOrdinary) deliveryOrdinary.hidden = sendingHere() || delivery || !protectedDrafts.has(deliveryDraftKey());
  if (delivery) {
    let hint = "不提交或推送。下条恢复普通发送。";
    const mark = /[@＠]/.test(inputNode.value);
    sendButton.textContent = sendingHere() ? "正在发送…" : "发送并只读查询";
    sendButton.disabled = !sendReady() || sendingHere() || mark || pendingAgents.has("codex") || !availableAgents.codex;
    if (mark) hint = "单次查询不使用 @，请移除 @ 或取消只读选项。";
    else if (!availableAgents.codex) hint = "Codex 当前不可用，请检查 CLI 和登记状态。";
    else if (pendingAgents.has("codex")) hint = "Codex 正在处理当前对话，请稍后再试。";
    composeHint.textContent = hint + (deliveryState.b1 === true ? "本次查询会停止本对话的异常处理。" : "");
    return;
  }
  const {key, route, scan, error} = currentPreview;
  paintedPreview = key;
  sendButton.textContent = "发送";
  sendButton.disabled = sendingHere() || !!error || composing || !sharedContent(inputNode.value);
  sendButton.setAttribute("aria-describedby", "send-description");
  updateMentionSuggestions(scan);
  renderDecisions(currentPreview);
  const message = [sendNotices, confirmationNotes].map(m => m.get(selectedConversation)).filter(Boolean).join(" ");
  const hint = (message ? message + " " : "") + sharedHint(currentPreview);
  const sending = sendingHere() ? "正在发送… " : "";
  composeHint.textContent = sending + hint;
  const range = !membership || error ? "" : route.collaboration_scope
    ? agentLabel(scan.first.id) + " 先接手。可协作 " + route.collaboration_scope.map(agentLabel).join("、") + "。"
    : "发给 " + route.recipients.map(agentLabel).join("、") + "。";
  desc.textContent = sending + range + hint;
  highlightFirst(currentPreview);
}

inputNode.addEventListener("scroll", () => highlightFirst(currentPreview));
if (typeof ResizeObserver === "function") {
  new ResizeObserver(() => highlightFirst(currentPreview)).observe(inputNode);
  new ResizeObserver(() => {
    const button = mentionSuggestionsNode.children[activeMentionIndex];
    if (button && !mentionSuggestionsNode.hidden) showActiveOption(button);
  }).observe(mentionSuggestionsNode);
}

const previewReceipts = new Map();
let previewVisibility = 0;
function progressParts(progress) {
  const lanes = new Map();
  for (const event of progress?.events || []) {
    const lane = event.lane || 'legacy';
    if (event.display_mode === 'replace') lanes.set(lane, [event]);
    else lanes.set(lane, [...(lanes.get(lane) || []), event]);
  }
  return Array.from(lanes, ([lane, events]) => ({lane, seq:events.at(-1).seq,
    text:events.map(event => event.text).join('\n'), kind:events.at(-1).content_kind,
    truncated:events.some(event => event.preview_truncated)}));
}
function acknowledgePreview(entry) {
  const {message, progress, row} = entry;
  const generation = messageGeneration;
  const visibility = previewVisibility;
  if (globalThis.__coagentHidden || document.visibilityState !== 'visible' ||
      streamNode.closest?.('[inert]') || message.status !== 'pending' || progress.closed) return;
  for (const painted of row.querySelectorAll('.execution-preview')) {
    const seq = Number(painted.dataset.previewSeq);
    const key = progress.run_id + ':' + seq;
    if (previewReceipts.has(key)) continue;
    previewReceipts.set(key, true);
    // Two frames give the inserted text a paint opportunity before the receipt.
    requestAnimationFrame(() => requestAnimationFrame(async () => {
      if (visibility !== previewVisibility || globalThis.__coagentHidden ||
          document.visibilityState !== 'visible' || streamNode.closest?.('[inert]')) {
        previewReceipts.delete(key); return;
      }
      const node = painted;
      if (generation !== messageGeneration || messageRows.get(entry.key) !== entry ||
          !node?.isConnected || node.dataset.previewRun !== progress.run_id || node.dataset.previewSeq !== String(seq)) { previewReceipts.delete(key); return; }
      const rect = node.getBoundingClientRect(), clip = streamNode.getBoundingClientRect();
      if (!node.getClientRects().length || Math.min(rect.bottom, clip.bottom, innerHeight) <= Math.max(rect.top, clip.top, 0)
          || Math.min(rect.right, clip.right, innerWidth) <= Math.max(rect.left, clip.left, 0)) {
        previewReceipts.delete(key); return;
      }
      try {
        const response = await fetch('/api/progress/seen', {method:'POST',
          headers:{'Content-Type':'application/json', 'X-Capability-Token':capabilityToken},
          body:JSON.stringify({message_id:message.id, run_id:progress.run_id, seq})});
        const result = await response.json();
        if (!result.accepted) previewReceipts.delete(key);
      } catch (_) { previewReceipts.delete(key); }
    }));
  }
}

const messageRows = new Map();
let messageGeneration = 0;
let emptyMessages = null;

function resetMessages() {
  showDelivery(null);
  messageGeneration++;
  sharedStops.available(false);
  sharedStops.reset();
  const selection = window.getSelection();
  if (selection.rangeCount && selection.getRangeAt(0).intersectsNode(messagesNode)) selection.removeAllRanges();
  messageRows.clear();
  messagesNode.replaceChildren();
  emptyMessages = null;
  initialized = false;
  pendingAgents.clear();
  updateComposer();
}

function messageSnapshot(messages) {
  if (!Array.isArray(messages)) throw new Error("Invalid message snapshot");
  const next = new Map();
  for (const message of messages) {
    if (!message || !["bridge", "workbench"].includes(message.source) || !Number.isSafeInteger(message.id)
        || (message.content != null && typeof message.content !== "string")) {
      throw new Error("Invalid snapshot message");
    }
    const key = message.source + ":" + message.id;
    if (next.has(key)) throw new Error("Duplicate message in snapshot");
    const progress = message.execution_progress;
    if (progress != null && (!Array.isArray(progress.events) || typeof progress.run_id !== "string" ||
        progress.events.some(event => !event || !Number.isSafeInteger(event.seq) || typeof event.text !== "string" ||
          (event.lane != null && !['process','answer_preview','legacy'].includes(event.lane)) ||
          (event.display_mode != null && !['append','replace'].includes(event.display_mode))))) {
      throw new Error("Invalid message progress");
    }
    const signature = JSON.stringify([message.sender_id, message.sender_name, message.recipient_id,
      message.recipient_name, message.recipient_state, message.initial_recipients, message.intent,
      message.created_at, message.content, message.status, message.recovery_available,
      sharedStops.messageTarget(message)?.proof, message.stop_outcome,
      message.management_recovery?.notice, message.recovery_trigger, message.execution_run_id, message.file_observation,
      progress && [progress.agent_id, progress.task_id, progress.run_id, progress.dropped, progress.closed,
        progress.events.map(event => [event.seq, event.text, event.preview_truncated,
          event.lane, event.display_mode, event.content_kind])]]);
    const previous = messageRows.get(key);
    next.set(key, previous?.signature === signature ? previous : {
      key, message, progress, signature, row: previous?.row
    });
  }
  return next;
}

function arrangeChildren(parent, children) {
  const keep = new Set(children);
  for (const child of Array.from(parent.children)) if (!keep.has(child)) child.remove();
  let cursor = parent.firstElementChild;
  for (const child of children) {
    if (child !== cursor) parent.insertBefore(child, cursor);
    cursor = child.nextElementSibling;
  }
}

function syncMessageRow(entry) {
  const candidate = buildMessageRow(entry.message, entry.progress);
  if (!entry.row) {
    entry.row = candidate;
    return;
  }
  const [avatar, bubble] = entry.row.children;
  const [newAvatar, newBubble] = candidate.children;
  if (entry.row.className !== candidate.className) entry.row.className = candidate.className;
  if (!avatar.isEqualNode(newAvatar)) avatar.replaceWith(newAvatar);
  const parts = new Map(Array.from(bubble.children, node => [node.dataset.part, node]));
  const children = Array.from(newBubble.children, desired => {
    const current = parts.get(desired.dataset.part);
    if (!current || current.tagName !== desired.tagName) return desired;
    if (desired.dataset.part === "protocol" || desired.dataset.part === "process") {
      const existing = Array.from(current.children);
      const parts = Array.from(desired.children, (part, index) =>
        existing[index]?.isEqualNode(part) ? existing[index] : part);
      arrangeChildren(current, parts);
      return current;
    }
    if (desired.dataset.part === "stop") {
      if (!sharedStops.same(current, desired)) return desired;
      const label = desired.getAttribute("aria-label");
      if (current.getAttribute("aria-label") !== label) current.setAttribute("aria-label", label);
      return current;
    }
    return current.isEqualNode(desired) ? current : desired;
  });
  arrangeChildren(bubble, children);
}

function previewContinues(oldProgress, nextProgress, lane='legacy') {
  if (!oldProgress || !nextProgress || oldProgress.run_id !== nextProgress.run_id ||
      oldProgress.agent_id !== nextProgress.agent_id || oldProgress.dropped !== nextProgress.dropped) return false;
  const inLane = event => (event.lane || 'legacy') === lane;
  const before = oldProgress.events.filter(inLane), after = nextProgress.events.filter(inLane);
  const sameEvent = (a, b) => b && a.seq === b.seq && a.text === b.text &&
    a.preview_truncated === b.preview_truncated && a.content_kind === b.content_kind &&
    a.display_mode === b.display_mode;
  if (before.at(-1)?.display_mode === 'replace') return sameEvent(before.at(-1), after.at(-1));
  return before.every((event, i) => sameEvent(event, after[i]));
}

function captureMessageSelection(previous, next) {
  const selection = window.getSelection();
  if (!selection.rangeCount || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  if (!range.intersectsNode(messagesNode)) return null;
  const text = selection.toString();
  const endpoint = (node, offset) => {
    const part = node.parentElement?.closest("[data-part]");
    const row = part?.closest("article.message");
    if (!row || !messagesNode.contains(row)) return {node, offset};
    const entry = previous.get(row.dataset.messageKey);
    if (!entry) return {node, offset};
    if (part.classList.contains("reply-markdown")) return {node, offset};
    const index = Array.from(part.children).findIndex(child => child.contains(node));
    const region = index < 0 ? part : part.children[index];
    if (region.firstChild !== node || node.nodeType !== Node.TEXT_NODE) return {node, offset};
    const start = node === range.startContainer ? range.startOffset : 0;
    const end = node === range.endContainer ? range.endOffset : node.length;
    return {node, offset, key:entry.key, row, part:part.dataset.part, index, start, end, text:node.data};
  };
  const anchor = endpoint(selection.anchorNode, selection.anchorOffset);
  const focus = endpoint(selection.focusNode, selection.focusOffset);
  const previewsValid = Array.from(previous.values()).every(entry => {
    const updated = next.get(entry.key);
    return Array.from(entry.row.querySelectorAll('.execution-preview')).every(preview =>
      !range.intersectsNode(preview) || (updated && previewContinues(entry.progress, updated.progress,
        preview.dataset.previewLane || 'legacy')));
  });
  return {selection, anchor, focus, text, previewsValid};
}

function restoreMessageSelection(saved) {
  if (!saved) return;
  const {selection, anchor, focus, text, previewsValid} = saved;
  const locate = endpoint => {
    if (!endpoint.key) return endpoint.node.isConnected ? endpoint : null;
    const part = Array.from(endpoint.row.lastElementChild.children)
      .find(node => node.dataset.part === endpoint.part);
    if (part?.classList.contains("reply-markdown")) return null;
    const node = (endpoint.index < 0 ? part : part?.children[endpoint.index])?.firstChild;
    if (!node?.isConnected || node.nodeType !== Node.TEXT_NODE) return null;
    if (node.data === endpoint.text || node.data.startsWith(endpoint.text)) {
      return {node, offset:endpoint.offset};
    }
    const selected = endpoint.text.slice(endpoint.start, endpoint.end);
    // The changed span must stay outside the selected text.
    let prefix = 0, suffix = 0;
    const length = Math.min(endpoint.text.length, node.length);
    while (prefix < length && endpoint.text[prefix] === node.data[prefix]) prefix++;
    while (suffix < length - prefix && endpoint.text.at(-1 - suffix) === node.data.at(-1 - suffix)) suffix++;
    if (endpoint.end > prefix && endpoint.start < endpoint.text.length - suffix) return null;
    const index = node.data.indexOf(selected);
    if (selected && index >= 0 && node.data.indexOf(selected, index + 1) < 0) {
      return {node, offset:index + endpoint.offset - endpoint.start};
    }
    return null;
  };
  const a = previewsValid && locate(anchor), f = previewsValid && locate(focus);
  if (a && f) {
    if (selection.anchorNode !== a.node || selection.anchorOffset !== a.offset ||
        selection.focusNode !== f.node || selection.focusOffset !== f.offset) {
      selection.setBaseAndExtent(a.node, a.offset, f.node, f.offset);
    }
    if (selection.toString() === text) return;
  }
  selection.removeAllRanges();
}

function sharedEmptyHint() {
  if (!ready("agents")) return "等待核对项目成员…";
  if (!membership) return "直接发送给默认成员，也可以用 @ 指定接收对象。";
  if (membership.opening) return "正在核对项目成员…";
  if (membership.members.length) return "选择接收成员后即可发送消息。";
  return "暂无可用成员。请在顶部的「Agent 管理」中启用成员。" +
    (textChat ? "也可以切换到普通文本对话。" : "");
}

function renderMessages(messages) {
  const next = messageSnapshot(messages);
  for (const message of messages)
    if (message.source === "workbench" && message.status !== "pending")
      sharedStops.note("message:" + message.id, "");
  const previous = Array.from(messageRows.values());
  const entries = Array.from(next.values());
  const changed = !initialized || previous.length !== entries.length ||
    entries.some((entry, index) => entry !== previous[index]);
  if (changed) {
    const nearBottom = streamNode.scrollHeight - streamNode.scrollTop - streamNode.clientHeight < 100;
    const top = streamNode.getBoundingClientRect().top;
    const anchorIndex = nearBottom ? -1 : previous.findIndex(entry => entry.row.getBoundingClientRect().bottom > top);
    const anchor = anchorIndex < 0 ? null : previous[anchorIndex];
    const offset = anchor ? anchor.row.getBoundingClientRect().top - top : 0;
    const selection = captureMessageSelection(messageRows, next);
    const focused = document.activeElement;
    for (const entry of entries) {
      if (entry !== messageRows.get(entry.key)) syncMessageRow(entry);
      if (!entry.row.dataset.messageKey) entry.row.dataset.messageKey = entry.key;
    }
    if (!entries.length && !emptyMessages) {
      emptyMessages = textElement("div", "empty");
      emptyMessages.append(textElement("strong", "", "开始一段对话"), textElement("span", ""));
    }
    arrangeChildren(messagesNode, entries.length ? entries.map(entry => entry.row) : [emptyMessages]);
    messageRows.clear();
    for (const entry of entries) messageRows.set(entry.key, entry);
    if (focused?.isConnected && focused !== document.activeElement && messagesNode.contains(focused)) {
      focused.focus({preventScroll:true});
    }
    restoreMessageSelection(selection);
    if (!initialized || nearBottom) streamNode.scrollTop = streamNode.scrollHeight;
    else if (anchor) {
      const fallback = next.get(anchor.key) ||
        previous.slice(anchorIndex + 1).find(entry => next.has(entry.key)) ||
        previous.slice(0, anchorIndex).reverse().find(entry => next.has(entry.key));
      streamNode.scrollTop = fallback
        ? streamNode.scrollTop + fallback.row.getBoundingClientRect().top - top - (fallback.key === anchor.key ? offset : 0)
        : 0;
    }
    initialized = true;
  }
  pendingAgents = new Set(entries.filter(({message}) => message.status === "pending" && !message.recovery_available)
    .map(({message}) => message.sender_id));
  updateComposer();
  for (const entry of entries) if (entry.progress?.events.length) acknowledgePreview(entry);
}

function replyLines(content) {
  const lines = [];
  let opening;
  for (const match of content.matchAll(/[^\r\n]*(?:\r\n|\n|\r|$)/g)) {
    if (!match[0]) break;
    const line = {raw:match[0], text:match[0].replace(/[\r\n]+$/, ""), start:match.index};
    if (opening) {
      const close = /^ {0,3}(\x60{3,}|~{3,})[ \t]*$/.exec(line.text);
      if (close && close[1][0] === opening.marker[0] && close[1].length >= opening.marker.length) {
        opening.end = line.start + line.raw.length;
        opening.closeMarker = close[1];
        opening.code = content.slice(opening.start + opening.raw.length, line.start);
        opening = undefined;
      }
      continue;
    }
    const fence = /^ {0,3}(\x60{3,}|~{3,})(.*)$/.exec(line.text);
    if (fence && (fence[1][0] === "~" || !fence[2].includes("\x60"))) {
      opening = Object.assign(line, {marker:fence[1], info:fence[2].trim()});
    }
    lines.push(line);
  }
  return lines;
}

function detachReplyProtocol(content, lines) {
  // Invitations belong to the displayed protocol, but never initiate actions here.
  const last = lines.findLast(line => line.text.trim());
  const candidate = last && /^@/.test(last.text.trim())
    ? lines.findLast(line => line.start < last.start && line.text.trim()) : last;
  if (candidate?.marker !== "\x60\x60\x60" || candidate.closeMarker !== candidate.marker ||
      !/^\x60{3}agent-collaboration[ \t]*$/.test(candidate.text)) return "";
  if (last !== candidate) {
    const names = last.text.trim().slice(1).split("@");
    if (/^( {4}|\t)/.test(last.text) || !names.every(name => {
      const alias = name.trim().toLowerCase();
      return mentionOptions.some(option => option.token !== "@all" &&
        (option.prefixes.includes(alias) || option.token.toLowerCase().replaceAll(" ", "-") === "@" + alias));
    })) return "";
  }
  try {
    if (JSON.parse(candidate.code)?.protocol_version !== 1) return "";
  } catch {
    return "";
  }
  lines.length = lines.indexOf(candidate);
  return content.slice(candidate.start);
}

const replyEmoji = new Map(Object.entries({
  warning:"⚠️", check:"✅", white_check_mark:"✅", x:"❌", information_source:"ℹ️",
  bulb:"💡", rocket:"🚀", memo:"📝", eyes:"👀", hourglass_flowing_sand:"⏳", tada:"🎉",
}));

function replaceReplyEmoji(source) {
  return source.replace(/https?:\/\/[^\s<>]+|:[a-z0-9_+-]+:/gi,
    token => replyEmoji.get(token.slice(1, -1)) ?? token);
}

function appendReplyEmphasis(node, source) {
  const tokens = /\\([*_\\])|(?<!\*)(\*{1,3})(?![\s*])([^\r\n]*?[^\s*])(?<!\\)\2(?!\*)|(?<![\p{L}\p{N}_])(_{1,3})(?![\s_])([^\r\n]*?[^\s_])(?<!\\)\4(?![\p{L}\p{N}_])|https?:\/\/[^\s<>]+|:[a-z0-9_+-]+:/giu;
  let offset = 0;
  for (const match of source.matchAll(tokens)) {
    node.append(replaceReplyEmoji(source.slice(offset, match.index)));
    if (match[1]) {
      node.append(match[1]);
    } else if (!match[2] && !match[4]) {
      node.append(replaceReplyEmoji(match[0]));
    } else {
      const marker = match[2] || match[4];
      const emphasis = textElement(marker.length === 2 ? "strong" : "em", "", replaceReplyEmoji(match[3] || match[5]));
      if (marker.length === 3) {
        const strong = document.createElement("strong");
        strong.append(emphasis);
        node.append(strong);
      } else {
        node.append(emphasis);
      }
    }
    offset = match.index + match[0].length;
  }
  if (offset < source.length) node.append(replaceReplyEmoji(source.slice(offset)));
}

function replyLinkTarget(source, start) {
  let end = start, depth = 1;
  for (; end < source.length && !/[\r\n]/.test(source[end]); end++) {
    if (source[end] === "\\" && /[()\\]/.test(source[end + 1] || "")) {
      end++;
    } else if (source[end] === "(") {
      depth++;
    } else if (source[end] === ")" && --depth === 0) {
      return {end:end + 1, target:source.slice(start, end).replace(/\\([()])/g, "$1")};
    }
  }
  return {end:Math.min(end, source.length)};
}

function appendReplyInline(node, source) {
  const tokens = /(\x60+)([^\r\n]*?)\1(?!\x60)|<!--.*?(?:-->|$)|<[^>]*(?:>|$)|(!?)\[([^\[\]]*)\]\(/g;
  let offset = 0;
  for (const match of source.matchAll(tokens)) {
    if (match.index < offset) continue;
    if (match.index > offset) appendReplyEmphasis(node, source.slice(offset, match.index));
    let end = match.index + match[0].length;
    if (match[1] && match[2]) {
      node.append(textElement("code", "", match[2]));
    } else if (match[3] !== undefined) {
      const link = replyLinkTarget(source, end);
      end = link.end;
      if (link.target !== undefined && /^https?:\/\/[^\s\\]+$/i.test(link.target) && URL.canParse(link.target)) {
        const anchor = textElement("a", "", match[3] ? "查看图片" : (match[4] || link.target));
        if (match[3]) node.append((match[4] || link.target) + " ");
        anchor.href = new URL(link.target).href;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        node.append(anchor);
      } else {
        node.append(source.slice(match.index, end));
      }
    } else {
      node.append(match[0]);
    }
    offset = end;
  }
  if (offset < source.length) appendReplyEmphasis(node, source.slice(offset));
}

function replyTableCells(line) {
  if (!line || line.marker || /^ {0,3}(?:#{1,6}|[-+*]|\d{1,9}[.)])[ \t]/.test(line.text)) return;
  const text = line.text.trim();
  const cells = [];
  let start = 0;
  for (const match of text.matchAll(/\\.|[|]/g)) {
    if (match[0] !== "|") continue;
    cells.push(text.slice(start, match.index));
    start = match.index + 1;
  }
  if (!cells.length) return;
  cells.push(text.slice(start));
  if (cells[0] === "") cells.shift();
  if (cells.at(-1) === "") cells.pop();
  return cells.map(cell => cell.trim().replace(/((?:\\{2})*)\\\|/g, "$1|"));
}

function renderReplyTable(lines, start, headers, separators) {
  const wrapper = textElement("div", "reply-table");
  wrapper.tabIndex = 0;
  const table = document.createElement("table");
  const header = table.createTHead().insertRow();
  const body = table.createTBody();
  const alignments = separators.map(value => value.endsWith(":")
    ? (value.startsWith(":") ? "center" : "right")
    : "left");
  function fill(row, cells, tag) {
    alignments.forEach((alignment, column) => {
      const cell = document.createElement(tag);
      cell.style.textAlign = alignment;
      appendReplyInline(cell, cells[column] ?? "");
      row.append(cell);
    });
  }
  fill(header, headers, "th");
  let next = start + 2;
  for (let cells; (cells = replyTableCells(lines[next])); next++) {
    fill(body.insertRow(), cells, "td");
  }
  wrapper.append(table);
  return {wrapper, next};
}

let mermaidRenderer;
let mermaidRequestId = 0;

function loadMermaidRenderer() {
  const frame = document.createElement("iframe");
  frame.className = "mermaid-renderer";
  frame.title = "Mermaid 渲染器";
  frame.setAttribute("aria-hidden", "true");
  frame.setAttribute("sandbox", "allow-scripts");
  frame.tabIndex = -1;
  frame.src = "/mermaid/frame.html";
  const ready = new Promise(resolve => {
    function finish(renderer) {
      clearTimeout(timeout);
      window.removeEventListener("message", receive);
      if (!renderer) frame.remove();
      resolve(renderer);
    }
    function receive(event) {
      if (event.source === frame.contentWindow && event.origin === "null" &&
          event.data === "mermaid-ready") finish(frame.contentWindow);
    }
    const timeout = setTimeout(() => finish(null), 5000);
    window.addEventListener("message", receive);
    document.body.append(frame);
  });
  return ready;
}

function getMermaidRenderer() {
  if (!mermaidRenderer) {
    const pending = loadMermaidRenderer().then(renderer => {
      if (!renderer && mermaidRenderer === pending) mermaidRenderer = undefined;
      return renderer;
    });
    mermaidRenderer = pending;
  }
  return mermaidRenderer;
}

function createDiagramViewer(img) {
  const viewer = textElement("div", "reply-diagram-viewer");
  const controls = textElement("div", "reply-diagram-controls");
  controls.setAttribute("role", "group");
  controls.setAttribute("aria-label", "Mermaid 图表操作");
  const viewport = textElement("div", "reply-diagram");
  viewport.tabIndex = 0;
  viewport.setAttribute("role", "region");
  viewport.setAttribute("aria-label", "Mermaid 图表");
  img.draggable = false;
  viewport.append(img);
  viewer.append(controls, viewport);

  function button(label, symbol, action) {
    const control = textElement("button", "", symbol);
    control.type = "button";
    control.title = label;
    control.setAttribute("aria-label", label);
    control.addEventListener("click", action);
    controls.append(control);
    return control;
  }

  let zoom = 1;
  function resize(next, reset = false) {
    const x = Math.min(viewport.clientWidth, img.offsetWidth) / 2;
    const y = Math.min(viewport.clientHeight, img.offsetHeight) / 2;
    const ratio = next / zoom;
    const left = (viewport.scrollLeft + x) * ratio - x;
    const top = (viewport.scrollTop + y) * ratio - y;
    zoom = next;
    img.style.width = img.naturalWidth * zoom + "px";
    viewport.scrollTo(reset ? 0 : left, reset ? 0 : top);
    scale.textContent = Math.round(zoom * 100) + "%";
    zoomIn.disabled = zoom === 4;
    zoomOut.disabled = zoom === 0.25;
  }

  let drag;
  const pan = button("Toggle pan mode", "✋ 平移", () => {
    const enabled = viewport.classList.toggle("is-pannable");
    pan.setAttribute("aria-pressed", String(enabled));
    pan.textContent = enabled ? "✋ 平移中" : "✋ 平移";
    if (!enabled && drag && viewport.hasPointerCapture(drag.id)) {
      viewport.releasePointerCapture(drag.id);
      drag = undefined;
    }
  });
  pan.setAttribute("aria-pressed", "false");
  const zoomIn = button("Zoom in", "+", () => resize(Math.min(4, zoom * 1.25)));
  const zoomOut = button("Zoom out", "−", () => resize(Math.max(0.25, zoom / 1.25)));
  const reset = button("Reset Zoom", "↺ 重置", () => resize(1, true));
  const scale = textElement("span", "reply-diagram-scale", "100%");
  const zoomControls = textElement("div", "reply-diagram-zoom");
  zoomControls.append(zoomOut, scale, zoomIn);
  const tools = textElement("div", "reply-diagram-tools");
  tools.append(zoomControls, reset);
  controls.append(tools);

  viewport.addEventListener("pointerdown", event => {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    viewport.focus({preventScroll:true});
    if (drag || !event.isPrimary || !viewport.classList.contains("is-pannable") || event.target !== img) return;
    event.preventDefault();
    viewport.setPointerCapture(event.pointerId);
    drag = {id:event.pointerId, x:event.clientX, y:event.clientY,
      left:viewport.scrollLeft, top:viewport.scrollTop};
  });
  viewport.addEventListener("pointermove", event => {
    if (drag?.id !== event.pointerId) return;
    viewport.scrollTo(drag.left + drag.x - event.clientX, drag.top + drag.y - event.clientY);
  });
  viewport.addEventListener("lostpointercapture", event => {
    if (drag?.id === event.pointerId) drag = undefined;
  });
  return viewer;
}

async function renderReplyDiagram(block, details, source) {
  if (!block.isConnected) return;
  const renderer = await getMermaidRenderer();
  if (!renderer || !block.isConnected) return;
  const id = ++mermaidRequestId;
  const svg = await new Promise(resolve => {
    function finish(image) {
      clearTimeout(timeout);
      window.removeEventListener("message", receive);
      resolve(image);
    }
    function receive(event) {
      if (event.source === renderer && event.origin === "null" &&
          event.data?.id === id) finish(event.data.image);
    }
    const timeout = setTimeout(() => finish(null), 5000);
    window.addEventListener("message", receive);
    renderer.postMessage({id, source}, "*");
  });
  if (!svg || !block.isConnected) return;
  const img = document.createElement("img");
  img.alt = "Mermaid 图";
  const url = URL.createObjectURL(new Blob([svg], {type:"image/svg+xml"}));
  try {
    img.src = url;
    await img.decode();
    if (!block.isConnected) return;
    const viewer = createDiagramViewer(img);
    const selection = getSelection();
    const {scrollHeight, clientHeight, scrollTop} = streamNode;
    const followTail = selection?.isCollapsed && scrollHeight - clientHeight - scrollTop < 100;
    const before = block.getBoundingClientRect();
    const aboveViewport = before.bottom <= streamNode.getBoundingClientRect().top;
    block.prepend(viewer);
    if (!selection?.containsNode(details, true) && !details.contains(document.activeElement)) {
      details.open = false;
    }
    if (followTail) streamNode.scrollTop = streamNode.scrollHeight;
    else if (aboveViewport) streamNode.scrollTop = scrollTop + block.getBoundingClientRect().height - before.height;
    return true;
  } catch {
    // Keep the source available if the image cannot be decoded.
  } finally {
    URL.revokeObjectURL(url);
  }
}

function renderReplyBody(body, lines, allowDiagrams = true) {
  if (lines.some(line => line.marker && !line.end)) return;
  const rendered = document.createElement("div");
  let list, plain = "";
  const flush = () => {
    if (plain) appendReplyInline(rendered, plain);
    plain = "";
  };
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    const headers = replyTableCells(line);
    const separators = headers?.length ? replyTableCells(lines[index + 1]) : undefined;
    if (separators && separators.length === headers.length &&
        separators.every(value => /^:?-+:?$/.test(value))) {
      flush();
      list = undefined;
      const table = renderReplyTable(lines, index, headers, separators);
      rendered.append(table.wrapper);
      index = table.next - 1;
      continue;
    }
    const item = /^ {0,3}([-+*]|\d{1,9}[.)])[ \t]+(.+)$/.exec(line.text);
    if (item) {
      flush();
      const ordered = /^\d/.test(item[1]);
      const tag = ordered ? "OL" : "UL";
      if (list?.tagName !== tag) {
        list = document.createElement(tag.toLowerCase());
        if (ordered) list.start = parseInt(item[1], 10);
        rendered.append(list);
      }
      const entry = document.createElement("li");
      appendReplyInline(entry, item[2]);
      list.append(entry);
      continue;
    }
    list = undefined;
    const heading = /^ {0,3}(#{1,6})[ \t]+(.+)$/.exec(line.text);
    if (line.marker) {
      flush();
      const block = textElement("div", "reply-code");
      const copy = textElement("button", "", "复制代码");
      copy.type = "button";
      copy.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(line.code);
          copy.textContent = "已复制";
        } catch {
          copy.textContent = "复制失败";
        }
      });
      const pre = document.createElement("pre");
      pre.append(textElement("code", "", line.code));
      if (allowDiagrams && line.info.toLowerCase() === "mermaid") {
        const details = document.createElement("details");
        details.open = true;
        details.append(textElement("summary", "", "Mermaid 源码"), copy, pre);
        const retry = textElement("button", "", "重试渲染");
        retry.type = "button";
        retry.hidden = true;
        const draw = async () => {
          if (document.activeElement === retry) details.querySelector("summary").focus({preventScroll:true});
          retry.disabled = true;
          retry.hidden = true;
          try {
            retry.hidden = Boolean(await renderReplyDiagram(block, details, line.code));
          } catch {
            retry.hidden = false;
          } finally {
            retry.disabled = false;
          }
        };
        retry.addEventListener("click", draw);
        block.append(details, retry);
        queueMicrotask(draw);
      } else {
        block.append(copy, pre);
      }
      rendered.append(block);
    } else if (heading) {
      flush();
      const title = document.createElement("h" + heading[1].length);
      appendReplyInline(title, heading[2].replace(/[ \t]+#+[ \t]*$/, ""));
      rendered.append(title);
    } else {
      plain += line.raw;
    }
  }
  flush();
  if (!rendered.childNodes.length) return;
  const hasElements = rendered.children.length > 0;
  body.replaceChildren(...rendered.childNodes);
  if (hasElements) body.classList.add("reply-markdown");
}

function buildMessageRow(message, progress) {
  const observed = progressParts(progress);
  const answerPreview = observed.find(part => part.lane === 'answer_preview' && part.text);
  const isUser = message.sender_id === "user";
  const row = textElement("article", "message" + (isUser ? " user" : ""));
  const avatar = textElement("div", "avatar" + (String(message.sender_id).includes("deepseek") ? " deepseek" : message.sender_id === "grok" ? " grok" : ""), String(message.sender_name || message.sender_id || "?").slice(0,1));
  const bubble = textElement("div", "bubble");
  const meta = textElement("div", "meta");
  meta.append(textElement("span", "", isUser ? "user" : (message.sender_name || message.sender_id)));
  if (isUser && message.source === "workbench") {
    const known = message.recipient_state === "known" && message.initial_recipients?.length;
    const label = known ? (message.intent === "collaboration" ? "先交给 " : "发给 ") +
        message.initial_recipients.map(agentLabel).join("、") : "当时收件人不详";
    meta.append(textElement("span", "shared-recipient", label));
  }
  if (message.file_observation) {
    const files = textElement('span', 'file-observation', '工作台 · ' + message.file_observation);
    files.title = '仅核对本条消息的项目文件工具记录。多次操作可涉及同一文件。如需确认修改，请先检查原文件。';
    meta.classList.add('with-files');
    meta.append(files);
  }
  meta.append(textElement("time", "time", formatTime(message.created_at)));
  meta.dataset.part = "meta";
  bubble.append(meta);
  let content = message.content || "";
  let contentClass = "content";
  if (message.status === "pending") {
    content = answerPreview ? '答复生成中（尚未完成）\n' + answerPreview.text
      : (message.sender_name || "Agent") + " 正在处理，等待过程或答复…";
    contentClass += " pending";
  }
  if (message.recovery_available) content = '上次任务已脱管；发送新请求时将关闭该旧占用并继续。' + (message.content || '');
  if (message.management_recovery) {
    const notice = textElement('div', 'failed', message.management_recovery.notice);
    notice.dataset.part = 'management';
    bubble.append(notice);
  }
  if (message.recovery_trigger) {
    const notice = textElement('div', '', '旧任务已关闭；' + (message.status === 'failed' ? (message.execution_run_id ? '本次新请求执行失败，见下方原因。' : '本次新请求未启动，见下方原因。') : '本次新请求状态见下方。'));
    notice.dataset.part = 'recovery';
    bubble.append(notice);
  }
  if (message.status === "failed") contentClass += " failed";
  if (message.status === "cancelled") contentClass += " cancelled";
  const renderMarkdown = message.status === "completed" && !isUser;
  const lines = renderMarkdown ? replyLines(content) : [];
  const protocol = renderMarkdown ? detachReplyProtocol(content, lines) : "";
  const body = content.slice(0, content.length - protocol.length);
  const contentNode = textElement(message.status === 'pending' && answerPreview ? 'pre' : 'div', contentClass, body);
  contentNode.dataset.part = "body";
  if (message.status === 'pending' && answerPreview) {
    contentNode.classList.add('execution-preview');
    contentNode.dataset.previewRun = progress.run_id;
    contentNode.dataset.previewSeq = String(answerPreview.seq);
    contentNode.dataset.previewLane = 'answer_preview';
    contentNode.dataset.previewTask = progress.task_id || '';
  }
  if (renderMarkdown) {
    try {
      renderReplyBody(contentNode, lines);
    } catch {
      contentNode.textContent = body;
    }
  }
  bubble.append(contentNode);
  if (protocol) {
    const protocolDetails = document.createElement("details");
    protocolDetails.append(textElement("summary", "", "协作协议"), textElement("pre", "content", protocol));
    protocolDetails.dataset.part = "protocol";
    bubble.append(protocolDetails);
  }
  const processParts = observed.filter(part => part.lane !== 'answer_preview' && part.text);
  if (processParts.length) {
    const panel = document.createElement(message.status === 'pending' ? 'section' : 'details');
    panel.append(textElement(message.status === 'pending' ? 'strong' : 'summary', '',
      '过程 · ' + (progress.task_id || message.sender_name || message.sender_id)));
    panel.dataset.part = "process";
    for (const part of processParts) {
      if (part.kind && part.kind !== 'legacy') panel.append(textElement('small', '',
        part.kind === 'summary' ? '推理摘要' : '上游推理输出'));
      const preview = textElement('pre', 'content execution-preview', part.text);
      preview.dataset.previewRun = progress.run_id;
      preview.dataset.previewSeq = String(part.seq);
      preview.dataset.previewLane = part.lane;
      preview.dataset.previewTask = progress.task_id || '';
      panel.append(preview);
      if (part.truncated) panel.append(textElement('small', '', '过程较长，仅显示截取内容。'));
    }
    if (progress.dropped) panel.append(textElement('small', '', '仅显示最近过程文字，较早内容已省略。'));
    bubble.append(panel);
  }
  const target = sharedStops.messageTarget(message);
  if (target) bubble.append(sharedStops.button(target, message.id, message.sender_id));
  else if (message.source === "workbench" && (message.stop_outcome ||
           (message.status === "pending" && !message.recovery_available && !isUser))) {
    const label = {released:"已确认退出。", before_start:"已确认未启动。", unconfirmed:"退出待核，请查看原运行。"};
    const status = textElement("small", "stop-status", label[message.stop_outcome] ||
      "暂时无法核对停止范围，请刷新或查看任务卡。");
    status.dataset.part = "stop-status";
    bubble.append(status);
  }
  row.append(avatar, bubble);
  return row;
}

// Task controls use textContent throughout, including Agent/user supplied text.
const collaborationDrafts = new Map();
const collaborationRoot = document.createElement("section");
collaborationRoot.setAttribute("aria-label", "Agent 协作任务");
const taskPanel = document.getElementById("task-panel");
const taskCount = document.getElementById("task-count");
const taskHost = document.getElementById("collaboration-tasks");
const taskSidebar = document.getElementById("task-sidebar");
taskHost.append(collaborationRoot);
if (window.matchMedia("(max-width:760px)").matches) taskPanel.open = false;
const collaborationCards = new Map();
// An operation outlives its button. A newer card still renders immediately.
const actionsInFlight = new Set();
const actionKey = (room, job) => JSON.stringify([room, job]);
function taskActionPaused(room, job) {
  return room !== selectedConversation || !ready("tasks") || actionsInFlight.has(actionKey(room, job));
}
function syncTaskControls() {
  for (const [job, saved] of collaborationCards) {
    const paused = taskActionPaused(selectedConversation, job);
    for (const button of saved.actions || []) button.disabled = paused;
  }
  updateCountdowns();
}
let collaborationSignature = "";
let collaborationConversation = selectedConversation;
let collaborationEpoch = 0;
let serverClock = null;

function synchronizeServerClock(serverNowMs, requestStartedAt) {
  if (!Number.isFinite(serverNowMs)) return;
  const receivedAt = performance.now();
  // Approximate response transit from the measured round trip. Display only;
  // authorization and expiry always use the server's persisted deadline.
  serverClock = {serverNowMs:serverNowMs + (receivedAt - requestStartedAt) / 2, receivedAt};
  updateCountdowns();
}

function updateCountdowns() {
  const now = serverClock ? serverClock.serverNowMs + performance.now() - serverClock.receivedAt : null;
  for (const saved of collaborationCards.values()) {
    const choice = saved.choice;
    if (choice) {
      const expired = saved.countdown && (now === null || now >= saved.deadlineMs);
      const paused = choice.locked || taskActionPaused(choice.conversation_id, choice.job_id);
      for (const button of choice.buttons) button.disabled = paused || !!expired;
    }
    if (!saved.countdown) continue;
    if (now === null) {
      saved.countdown.textContent = "正在同步时间";
      continue;
    }
    const seconds = Math.ceil(Math.max(0, saved.deadlineMs - now) / 1000);
    if (seconds === 0) {
      saved.countdown.textContent = choice ? "确认期限已到，等待服务端核对" : "答复期限已到，等待服务端确认";
    } else {
      const minutes = String(Math.floor(seconds / 60)).padStart(2, "0");
      const remainder = String(seconds % 60).padStart(2, "0");
      saved.countdown.textContent = (choice ? "剩余确认时间 " : "剩余回答时间 ") + minutes + ":" + remainder;
    }
  }
}

function resetCollaboration(conversation) {
  collaborationConversation = conversation;
  collaborationEpoch++;
  collaborationSignature = "";
  collaborationCards.clear();
  collaborationRoot.replaceChildren();
  taskCount.textContent = "任务（更新中）";
}

async function postCollaborationAction(body) {
  const key = actionKey(body.conversation_id, body.job_id);
  actionsInFlight.add(key);
  syncTaskControls();
  try {
    const response = await fetch("/api/collaboration/action", {
      method:"POST", headers:{"Content-Type":"application/json", "X-Capability-Token":capabilityToken},
      body:JSON.stringify(body)
    });
    return {ok:response.ok, data:await response.json()};
  } finally {
    actionsInFlight.delete(key);
    syncTaskControls();
  }
}

async function collaborationAction(task, action, button, content = "", roundLimit = null) {
  if (taskActionPaused(selectedConversation, task.state.job_id) || button.disabled || button.isConnected === false ||
      !collaborationCards.get(task.state.job_id)?.actions?.includes(button) ||
      button.dataset.conversation !== selectedConversation || button.dataset.epoch !== String(collaborationEpoch)) return;
  button.disabled = true;
  const conversation = selectedConversation;
  const operationId = button.dataset.operationId || crypto.randomUUID();
  button.dataset.operationId = operationId;
  try {
    const body = {job_id:task.state.job_id, conversation_id:conversation, operation_id:operationId, action, content};
    if (roundLimit !== null) body.round_limit = roundLimit;
    if (action === "answer" && task.state.phase === "waiting_user" && task.deadline && task.deadline.generation)
      body.question_generation = task.deadline.generation;
    const {ok, data} = await postCollaborationAction(body);
    if (!ok) throw new Error(data.error || "操作失败");
    delete button.dataset.operationId;
    collaborationSignature = "";
    if (action === "answer" && collaborationDrafts.get(task.state.job_id) === content)
      collaborationDrafts.delete(task.state.job_id);
  } catch (error) {
    if (conversation === selectedConversation)
      alert(task.correction ? "无法确认操作结果，请核对最新任务状态。" : String(error.message || error));
  }
  if (conversation === selectedConversation) await refreshAll();
}

// A choice is bound to the displayed version, never to a later poll or a draft answer.
async function chooseCorrection(choice, action) {
  if (taskActionPaused(choice.conversation_id, choice.job_id) ||
      collaborationCards.get(choice.job_id)?.choice !== choice || choice.locked) return;
  updateCountdowns();
  if (choice.buttons[0].disabled) return;
  choice.locked = true;
  for (const button of choice.buttons) button.disabled = true;
  const {job_id, conversation_id, question_generation, candidate_version, feedback} = choice;
  feedback.textContent = "正在提交选择…";
  try {
    const {ok, data} = await postCollaborationAction({job_id, conversation_id, question_generation,
      candidate_version, action, operation_id:crypto.randomUUID()});
    if (!ok && data.code === "insufficient_budget") {
      feedback.textContent = "本次确认未生效。请调高轮次上限后重新确认，或按已有成果结束。";
      choice.locked = false;
      updateCountdowns();
    } else {
      feedback.textContent = ok ? "选择已提交，正在核对任务状态…" : "当前分工无法受理，请核对最新任务状态。";
    }
  } catch {
    feedback.textContent = "无法确认提交结果，请刷新核对当前分工。";
  }
  if (conversation_id === selectedConversation) await refreshAll();
}

const present = value => typeof value === "string" && value.trim().length > 0;
const describedStep = step => [step?.task_id, step?.agent_id, step?.instruction].every(present);

function renderCorrectionReview(card, task, conversation) {
  const {state, correction, deadline, plan, completed_task_ids:completed} = task;
  const section = textElement("section", "review");
  card.append(section);
  // Missing evidence must not leave an approval control next to an incomplete proposal.
  if (![correction.generation, correction.candidate_version, task.request, correction.basis, correction.scope,
        plan.owner_id, plan.final_responder_id].every(present) ||
      !Array.isArray(completed) || !completed.length || completed.length !== plan.tasks.length ||
      plan.tasks.some(t => !describedStep(t) || !completed.includes(t.task_id)) ||
      !Array.isArray(correction.tasks) || !correction.tasks.length ||
      correction.tasks.some(t => !describedStep(t) || !Array.isArray(t.depends_on) ||
        !t.depends_on.length || !t.depends_on.every(present)) ||
      ![state.used, state.round_limit, correction.required_rounds].every(Number.isSafeInteger) ||
      correction.required_rounds <= 0 ||
      !(correction.timed === false || (correction.timed === true && deadline?.generation === correction.generation &&
        deadline.decision === "pending" && Number.isFinite(deadline.deadline_ms) && !deadline.clock_untrusted))) {
    section.append(textElement("p", "failed", "无法核实当前分工或确认期限，请刷新查看最新状态。"));
    return null;
  }
  section.append(textElement("strong", "", "请核对新增分工"));
  function item(title, instruction, note) {
    const block = textElement("div", "review-item");
    block.append(textElement("strong", "", title), textElement("div", "content", instruction));
    if (note) block.append(textElement("small", "", note));
    section.append(block);
  }
  item("原要求与有效补充", task.request + "\n" + correction.basis);
  correction.tasks.forEach((step, index) => {
    item("第 " + (index + 1) + " 步 · " + agentLabel(step.agent_id) + "（" + step.task_id + "）",
      step.instruction, "依赖 " + step.depends_on.join("、") + " 完成");
  });
  item("授权与输入范围", correction.scope, "最终汇总仍由 " + agentLabel(task.plan.final_responder_id) + " 负责");
  section.append(textElement("p", "", "新增工作尚未开始。请检查有无重复、遗漏或额外工作。"),
    textElement("div", "", "剩余 " + (state.round_limit - state.used) + " 轮，继续需 " + correction.required_rounds + " 轮。"),
    textElement("div", "", correction.timed ? "超时只按已有成果结束。" : "等待你确认，不计时。"));
  const feedback = textElement("div", "");
  feedback.setAttribute("role", "status");
  const actions = textElement("div", "review-actions");
  const choice = {job_id:state.job_id, conversation_id:conversation, question_generation:correction.generation,
    candidate_version:correction.candidate_version, buttons:[], feedback, locked:false};
  function add(label, action, style) {
    const button = textElement("button", style, label);
    button.type = "button";
    button.onclick = () => chooseCorrection(choice, action);
    choice.buttons.push(button);
    actions.append(button);
  }
  add("确认这份分工", "confirm_correction", "send-button");
  add("不执行，按已有成果结束", "reject_correction", "stop-button");
  section.append(feedback, actions);
  return choice;
}

function renderCollaboration(tasks, conversation) {
  if (conversation !== selectedConversation) return;
  if (conversation !== collaborationConversation) resetCollaboration(conversation);
  sharedStops.index(tasks);
  const signature = JSON.stringify([conversation,tasks]);
  if (signature === collaborationSignature) return;
  // A partially rendered batch must not make the next identical reply look valid.
  collaborationSignature = "";
  const sidebarScroll = taskSidebar.scrollTop;
  const hostScroll = taskHost.scrollTop;
  const pending = tasks.filter(t => t.correction?.status === "pending" && t.state.phase === "waiting_user" && !t.management_closed);
  const unavailable = tasks.filter(task => task.unavailable).length;
  taskCount.textContent = "任务（" + tasks.length + "）" + (pending.length ? " · " + pending.length + " 份分工待确认" : "") +
    (unavailable ? " · " + unavailable + " 条记录待核对" : "");
  const ids = new Set(tasks.map(task => task.state.job_id));
  for (const [id, saved] of collaborationCards) {
    if (!ids.has(id)) { saved.card.remove(); collaborationCards.delete(id); }
  }
  const labels = {working:"协作中",waiting_user:"等待你回答",blocked:"受阻",quiescing:"正在停止后续工作",
    final_ready:"等待最终汇总",final_delivery:"最终汇总中",completed:"已交付",failed:"失败",interrupted:"已中断",stopped:"已停止"};
  for (const task of tasks) {
    const state = task.state;
    const saved = collaborationCards.get(state.job_id);
    const taskSignature = JSON.stringify(task);
    if (saved && saved.signature === taskSignature) continue;
    const card = saved ? saved.card : textElement("article", "bubble");
    if (task.unavailable) {
      // Discard any stale controls and timer. The room's other cards remain live.
      card.replaceChildren(textElement("strong", "failed", "任务记录无法核实"),
        textElement("p", "", "请检查原运行和已有成果，勿重复提交。"));
      collaborationCards.set(state.job_id, {card, signature:taskSignature});
      if (!saved) collaborationRoot.append(card);
      continue;
    }
    const oldDetails = card.querySelector(".task-details");
    const oldTimeDetails = card.querySelector(".deadline-details");
    const oldAnswer = card.querySelector("textarea");
    const oldLimit = card.querySelector("input");
    const focused = document.activeElement;
    const focusKind = oldAnswer && focused === oldAnswer ? "textarea" : oldLimit && focused === oldLimit ? "input" : null;
    const selection = oldAnswer && [oldAnswer.selectionStart, oldAnswer.selectionEnd];
    // The input handler owns the draft. A redraw must not restore an already submitted answer.
    if (saved) saved.signature = "";
    card.replaceChildren();
    if (task.management_closed) card.append(textElement('strong', 'failed', '管理已异常关闭，不再派发；原成果保留。'));
    const status = task.correction?.status;
    const reviewing = pending.includes(task);
    const correcting = status === "correcting" && state.phase === "working" && !task.management_closed;
    const special = ["pending","correcting","frozen","received"].includes(status);
    const partial = state.phase === "completed" && ["expired", "rejected"].includes(status);
    const incomplete = !partial && ["completed","blocked"].includes(state.phase) && task.incomplete_delivery;
    const answered = task.stop_control?.answered;
    const title = reviewing ? "待确认分工" : correcting ? "正在纠正分工（1/1）" :
      answered ? (task.stop_control.active ? "已收到答复，等待本项执行结束" : "已收到答复，等待处理") :
      partial ? "已按已有成果结束" :
      incomplete && state.phase === "completed" ? (incomplete.completed ? "部分交付" : "任务未完成") :
      status === "received" && state.phase === "waiting_user" ? "已收到选择，正在核对" :
      state.phase === "stopped" && task.stop_outcome === "unconfirmed" ? "已请求停止" :
      special && state.phase === "waiting_user" ? "分工已暂停" : labels[state.phase] || state.phase;
    card.append(textElement("strong", "", title + " · " + state.used + "/" + state.round_limit + " 轮"));
    if (incomplete) {
      const {completed, failed, cancelled, other} = incomplete;
      card.append(textElement("div", "failed", `完成 ${completed} 项，失败 ${failed} 项，取消 ${cancelled} 项` +
        (other ? `，待核对 ${other} 项` : "")));
    }
    card.append(textElement("div", "", "负责人 " + agentLabel(task.plan.owner_id) + " · 汇总 " + agentLabel(task.plan.final_responder_id)));
    if (task.spec_summary) card.append(textElement("div", "", task.spec_summary));
    if (task.review_summary) card.append(textElement("div", "", task.review_summary));
    if (state.phase === "failed" || state.phase === "interrupted") {
      card.append(textElement("p", "failed", task.failure_message || "无法核实全部执行结果，请先检查文件或外部操作。"));
      card.append(textElement("p", "", "如需继续，请另发请求，只安排剩余工作。"));
    } else if (!status && state.reason && state.phase !== "stopped") {
      card.append(textElement("p", "", state.reason));
    }
    const notice = task.correction?.message;
    if (notice && !reviewing && !task.management_closed && !["stopped","interrupted"].includes(state.phase))
      card.append(textElement("p", "", notice));
    if (correcting) card.append(textElement("p", "", "尚未派发新增工作。"));
    if (task.completed_task_ids?.length) {
      const done = new Set(task.completed_task_ids);
      for (const step of task.plan.tasks) if (done.has(step.task_id)) {
        const block = textElement("div", "review-item");
        block.append(textElement("strong", "", "已保留 · " + agentLabel(step.agent_id) + "（" + step.task_id + "）"),
          textElement("div", "content", step.instruction));
        card.append(block);
      }
    }
    const choice = reviewing ? renderCorrectionReview(card, task, conversation) : null;
    let countdown = null;
    if (task.deadline && (!special || (choice && task.correction.timed))) {
      const dl = task.deadline;
      if (!task.management_closed && state.phase === "waiting_user" && dl.decision === "pending" && !dl.clock_untrusted) {
        countdown = textElement("p", "deadline-countdown", "正在同步时间");
        if (choice) card.querySelector(".review").insertBefore(countdown, choice.feedback);
        else card.append(countdown);
      } else if (!status && dl.decision === "answered" && state.phase === "working") {
        card.append(textElement("p", "", "回答已受理"));
      } else if (!status && dl.decision === "expired" && ["quiescing", "final_ready", "final_delivery"].includes(state.phase)) {
        card.append(textElement("p", "", "答复期限已到，正在收尾"));
      }
      const timeDetails = document.createElement("details");
      timeDetails.className = "deadline-details";
      timeDetails.open = oldTimeDetails ? oldTimeDetails.open : false;
      const historical = state.phase === "blocked";
      timeDetails.append(textElement("summary", "", historical ? "上次提问的时间详情" : "时间详情"),
        textElement("p", "", "服务端权威发布时间：" + new Date(dl.issued_ms).toLocaleString("zh-CN")),
        textElement("p", "", "固定截止时间：" + new Date(dl.deadline_ms).toLocaleString("zh-CN")),
        textElement("p", "", "等待时长：" + (dl.deadline_ms - dl.issued_ms) / 1000 + " 秒"),
        textElement("p", "", "答复需在截止前完成服务端持久收件及提交后准时确认；恰好截止不授权。刷新沿用原截止时间。"));
      if (dl.issued_upper_ms === null)
        timeDetails.append(textElement("p", "", "发行后的诊断观察尚未完成，不影响已保存的固定截止时间。"));
      card.append(timeDetails);
      if (dl.clock_untrusted) card.append(textElement("p", "", "服务端时钟发生回拨：不能自动批准答复；请核查时钟同步。"));
      if (!status && dl.receipts && dl.receipts.length)
        (historical ? timeDetails : card).append(textElement("p", "", "已收回答记录：" + dl.receipts.map(r =>
          r.timing === "on_time" ? "截止前已确认" : r.timing === "late" ? "迟到" : "准时性未获证实").join("、")));
    } else if (!special && state.phase === "waiting_user") {
      card.append(textElement("p", "", "旧版等待卡片未记录可信截止时间。"));
    }
    const details = document.createElement("details");
    details.className = "task-details";
    details.open = oldDetails ? oldDetails.open : false;
    const steps = task.plan.tasks.map(t => {
      const label = incomplete && task.task_states?.[t.task_id];
      return (label ? "【" + label + "】" : "") + t.agent_id + ": " + t.instruction;
    });
    details.append(textElement("summary", "", "需求与分工"),
      textElement("pre", "content", [task.request, ...steps].join("\n")));
    card.append(details);
    const controls = document.createElement("div");
    controls.className = "task-controls";
    const actions = [];
    function add(label, action, contentProvider) {
      const button = textElement("button", "stop-button", label);
      button.type = "button";
      button.dataset.conversation = conversation;
      button.dataset.epoch = String(collaborationEpoch);
      button.onclick = () => collaborationAction(task,action,button,contentProvider ? contentProvider() : "");
      actions.push(button);
      controls.append(button);
    }
    if (!task.management_closed && !special && ["waiting_user","blocked"].includes(state.phase)) {
      let questions = [];
      try {
        const stored = JSON.parse(state.questions);
        questions = Array.isArray(stored) ? stored :
          (stored && stored.version === 1 && Array.isArray(stored.questions) ? stored.questions : []);
      } catch (_) {}
      const optional = state.phase === "blocked" && !questions.length && "spec_summary" in task;
      if (!optional) card.append(textElement("p", "", (answered ? "本轮问题：" : "需要你回答：") +
        (questions.join("；") || state.reason)));
      const answer = document.createElement("textarea");
      answer.placeholder = "补充信息后继续，也可直接收尾";
      answer.value = collaborationDrafts.get(state.job_id) || "";
      answer.oninput = () => collaborationDrafts.set(state.job_id,answer.value);
      card.append(answer);
      add(optional ? "补充说明并继续" : "提交回答并继续","answer",() => answer.value);
    }
    if (!task.management_closed && !special && ["working","waiting_user","blocked","final_ready"].includes(state.phase)) add("按当前成果给结论","finalize");
    const stopTarget = sharedStops.job(state.job_id);
    if (stopTarget) controls.append(sharedStops.button(stopTarget));
    else if (task.stop_outcome) {
      const action = state.phase === "failed" ? "清理" : "停止";
      card.append(textElement("p", "stop-status", action + (task.stop_outcome === "released" ?
        "已核实，原执行已退出或未启动。" : "已受理，退出待核。请检查原运行，勿重复提交。")));
      if (task.stop_pending_members?.length)
        card.append(textElement("p", "stop-status", "退出待核：" + task.stop_pending_members.map(agentLabel).join("、")));
    } else if (!task.management_closed && !task.stop_unavailable && state.phase === "failed" && task.cleanup_pending === false)
      card.append(textElement("p", "", "任务已失败结束，无待清理执行。"));
    else if (!task.management_closed && !["completed","stopped","interrupted","quiescing"].includes(state.phase))
      card.append(textElement("p", "stop-status", "暂时无法核对停止范围，请刷新并检查原任务。"));
    if (!task.management_closed && (!special || choice) && ["working","waiting_user","blocked"].includes(state.phase)) {
      const limit = document.createElement("input");
      limit.type = "number"; limit.min = "2"; limit.max = "100"; limit.value = state.round_limit;
      if (oldLimit && String(oldLimit.value) !== String(saved.roundLimit)) limit.value = oldLimit.value;
      limit.setAttribute("aria-label", "轮次上限");
      controls.append(limit);
      const save = textElement("button", "stop-button", "调整上限");
      save.dataset.conversation = conversation;
      save.dataset.epoch = String(collaborationEpoch);
      save.onclick = () => collaborationAction(task,"set_limit",save,"",Number(limit.value));
      actions.push(save);
      controls.append(save);
    }
    card.append(controls);
    if (task.file_notice) {
      card.append(textElement("p", "", task.file_notice));
    } else if (!("file_notice" in task) && ["stopped","completed","interrupted"].includes(state.phase)) {
      card.append(textElement("p", "", "已有改动未自动回退；本任务可能涉及文件修改，范围及完整性未经核实。"));
    }
    collaborationCards.set(state.job_id, {card, actions, signature:taskSignature, roundLimit:state.round_limit,
      choice, countdown, deadlineMs:task.deadline ? task.deadline.deadline_ms : null});
    if (!saved) collaborationRoot.append(card);
    if (focusKind) {
      const replacement = card.querySelector(focusKind);
      if (replacement) {
        replacement.focus({preventScroll:true});
        if (focusKind === "textarea") replacement.setSelectionRange(...selection);
      }
    }
  }
  tasks.forEach((task, index) => {
    const card = collaborationCards.get(task.state.job_id).card;
    if (collaborationRoot.children[index] !== card)
      collaborationRoot.insertBefore(card, collaborationRoot.children[index] || null);
  });
  taskSidebar.scrollTop = sidebarScroll;
  taskHost.scrollTop = hostScroll;
  syncTaskControls();
  collaborationSignature = signature;
}

// One scheduler, one live read per area. A slow area retains its slot
// across ticks. The other slots may advance as often as the normal clock.
const areas = {agents:"成员和发送规则", rooms:"对话和权限", tasks:"任务", messages:"消息和运行状态"};
const readsInFlight = new Map();
const snapshots = new Map();
let rosterKnown = false;
// A first message may appear before its settings arrive. Neither the old list
// nor a locally chosen permission constitutes a persisted setting in that gap.
function missingSettings() {
  const pending = pendingRooms.get(selectedConversation);
  return membership && (incompleteRooms.has(selectedConversation) ||
    pending && (pending.accepted || pending.hasHistory));
}
function ready(name) {
  return snapshots.get(name)?.ok === true &&
    !(name === "rooms" && missingSettings());
}
function roomReady() {
  return ready("agents") && ready("rooms");
}
function sendReady() {
  return roomReady() && ready("messages");
}
function showReadStatus() {
  const errors = [];
  for (const [key, item] of snapshots) {
    if (ready(key)) continue;
    const reason = item.ok ? "当前对话的设置不完整，" : "";
    const time = item.at === undefined ? "尚未成功更新" : "上次成功 " + formatTime(item.at);
    errors.push(areas[key] + "未更新（" + reason + time + "）");
  }
  const text = errors.join(" · ");
  if (text !== errorNode.textContent) errorNode.textContent = text;
  errorNode.style.display = text ? "block" : "none";
  if (errors.length && errors.length < Object.keys(areas).length) {
    statusNode.textContent = "部分未更新";
    statusNode.className = "partial";
  } else if (snapshots.size === Object.keys(areas).length) showConnection(!errors.length);
}

function checkMessageState(message) {
  const pending = message.status === "pending";
  if (!present(message.sender_id) ||
      !["pending","completed","failed","cancelled","interrupted"].includes(message.status) ||
      (message.source === "bridge" && message.status !== "completed") ||
      (pending && !sharedIDs.includes(message.sender_id)) ||
      ("recovery_available" in message && typeof message.recovery_available !== "boolean") ||
      (message.recovery_available && !pending))
    throw new Error("Invalid message state");
}
function checkRows(rows, id) {
  if (!Array.isArray(rows) || rows.some(row => typeof id(row) !== "string" || !id(row)) ||
      new Set(rows.map(id)).size !== rows.length) throw new Error("Invalid list");
}
function showArea(name, data, room, start) {
  if (name === "agents") {
    checkRows(data.agents, row => row?.agent_id);
    for (const field of ["codex_cli_available","dsh_cli_available","grok_cli_available"]) {
      if (field in data && typeof data[field] !== "boolean") throw new Error("Invalid availability");
    }
    const team = data.membership;
    if ("managed" in data && data.managed !== !!team) throw new Error("Invalid member response");
    if ("membership" in data || membership) {
      if (!team || typeof team.revision !== "string" || !team.revision) throw new Error("Invalid membership");
      checkRows(team.members, id => sharedIDs.includes(id) && id);
      checkRows(team.collaboration, id => team.members.includes(id) && id);
      const levels = ["none","read","write"];
      if (!team.files || typeof team.files !== "object" || Array.isArray(team.files) ||
          team.members.some(id => !levels.includes(team.files[id])) ||
          ("project_files" in team && !levels.includes(team.project_files)) ||
          ("opening" in team && typeof team.opening !== "boolean"))
        throw new Error("Invalid project permissions");
    }
    const first = !rosterKnown;
    renderRecipients(data.agents, data.codex_cli_available, data.dsh_cli_available, data.grok_cli_available);
    receiveRouting(data);
    receiveMembership(team);
    rosterKnown = true;
    if (first && ready("rooms")) renderConversations(snapshots.get("rooms").data.conversations);
  } else if (name === "rooms") {
    checkRows(data.conversations, row => row?.conversation_id);
    renderConversations(data.conversations);
  } else if (name === "tasks") {
    checkRows(data.tasks, row => row?.state?.job_id);
    for (const task of data.tasks) {
      if (!task.unavailable && (!Array.isArray(task.plan?.tasks) || !task.plan.tasks.every(describedStep) ||
          !present(task.state.phase) ||
          (task.stop_control && !Array.isArray(task.stop_control.message_ids)))) throw new Error("Invalid task");
    }
    synchronizeServerClock(data.server_now_ms, start);
    const before = sharedStops.mapping();
    renderCollaboration(data.tasks, room);
    if (ready("messages") && before !== sharedStops.mapping())
      renderMessages(snapshots.get("messages").data.messages);
  } else {
    if ("conversation_id" in data && data.conversation_id !== room ||
        data.messages.some(row => "conversation_id" in row && row.conversation_id !== room))
      throw new Error("Invalid message scope");
    data.messages.forEach(checkMessageState);
    renderMessages(data.messages);
    showDelivery(data.delivery);
    textChat?.restoreScroll();
  }
}

function syncActions() {
  // The member list and an empty history can arrive in either order.
  if (!messageRows.size && emptyMessages) {
    const note = emptyMessages.lastElementChild, hint = sharedEmptyHint();
    if (note.textContent !== hint) note.textContent = hint;
  }
  const tasks = snapshots.get("tasks")?.data, messages = snapshots.get("messages")?.data;
  const complete = ready("messages") && ready("tasks");
  const canStop = complete && tasks.stop_supported === true && messages.stop_supported === true &&
    sharedStops.consistent(messages.messages);
  sharedStops.available(canStop);
  sharedStops.note("compatibility", complete && !canStop ?
    "无法核对停止范围。请刷新工作台或更新服务。" : "");
  syncTaskControls();
  if (!sendReady()) deliveryActions?.disconnected();
  else deliveryActions?.sync(deliveryState);
  updateComposer();
}

async function readArea(name, path, version, room, controller) {
  const current = () => version === refreshVersion && selectedConversation === room && !textChat?.active();
  const start = performance.now();
  try {
    const data = await getJson(path, controller);
    if (!current()) return;
    showArea(name, data, room, start);
    if (!current()) return;
    // A list can be usable for navigation before the member policy or this
    // room's settings are known. Only advance its clock after checking both.
    const received = Date.now();
    snapshots.set(name, {ok:true, data, received,
      at:name === "rooms" ? snapshots.get(name)?.at : received});
  } catch {
    if (!current()) return;
    snapshots.set(name, {ok:false, at:snapshots.get(name)?.at});
    if (name === "rooms") textChat?.sharedFailed();
    if (name === "tasks" && !collaborationCards.size) {
      collaborationSignature = "";
      taskCount.textContent = "任务（待核对）";
    }
  }
  const pending = pendingRooms.get(room);
  if (pending && messageRows.size) pending.hasHistory = true;
  const list = snapshots.get("rooms");
  // The default id is shared by windows. An omitted row is evidence of
  // a new default room only after we have seen an empty message list.
  const unverified = pending && room === "default" && !ready("messages");
  if (rosterKnown && ready("rooms") && !unverified) list.at = list.received;
  syncActions();
  showReadStatus();
  if (sendReady()) textChat?.startupReady();
}

function fillReads(version, room) {
  const query = "?conversation_id=" + encodeURIComponent(room);
  const paths = {agents:"/api/agents", rooms:"/api/conversations",
    tasks:"/api/collaboration/tasks" + query, messages:"/api/messages" + query + "&limit=500"};
  for (const [name, path] of Object.entries(paths)) {
    if (readsInFlight.has(name)) continue;
    const controller = new AbortController();
    const done = readArea(name, path, version, room, controller).finally(() => {
      if (readsInFlight.get(name)?.controller === controller) readsInFlight.delete(name);
    });
    readsInFlight.set(name, {controller, done});
  }
}

async function refreshRound(version, conversation) {
  if (textChat?.active()) return textChat.autoRefresh();
  if (textChat && !textChat.hasStorage()) textChat.autoRefresh();
  fillReads(version, conversation);
  await Promise.all(Array.from(readsInFlight.values(), slot => slot.done));
}

function refreshAll(periodic = false) {
  if (periodic && refreshPromise) {
    if (!refreshPending && readsInFlight.size && !textChat?.active())
      fillReads(refreshVersion, selectedConversation);
    return refreshPromise;
  }
  if (!periodic) {
    refreshVersion++;
    for (const {controller} of readsInFlight.values()) controller.abort();
    readsInFlight.clear();
  }
  refreshPending = true;
  if (!refreshPromise) {
    refreshPromise = Promise.resolve().then(async function() {
      try {
        while (refreshPending) {
          refreshPending = false;
          await refreshRound(refreshVersion, selectedConversation);
        }
      } finally { refreshPromise = null; }
    });
  }
  return refreshPromise;
}

// A stop is valid only for the original, still visible object. Proofs are
// ephemeral and never enter the DOM, drafts, URLs, messages or local storage.
const sharedStops = (() => {
  const tab = globalThis.crypto?.randomUUID?.() || (globalThis.crypto?.getRandomValues ?
    Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2,"0")).join("") : "");
  const view = () => tab + "." + messageGeneration;
  const headers = () => ({"X-Capability-Token":capabilityToken, "X-Stop-View":view()});
  const bindings = new WeakMap(), submitted = new Set(), feedback = new Map();
  let enabled = true;
  const jobs = new Map(), associated = new Map();
  let confirmation = null;

  function dismiss() {
    const dialog = confirmation?.dialog;
    confirmation = null;
    if (dialog?.open) dialog.close();
    dialog?.remove();
  }
  function reset() {
    dismiss();
    jobs.clear();
    associated.clear();
    submitted.clear();
    showFeedback();
  }
  function available(value) {
    if (!value) dismiss();
    if (value === enabled) return;
    enabled = value;
    for (const node of document.querySelectorAll?.(".message-stop, .job-stop") || [])
      node.disabled = !enabled || submitted.has(bindings.get(node));
  }
  function showFeedback() {
    const notes = feedback.get(selectedConversation);
    stopFeedback.textContent = notes ? Array.from(notes.values(), n => n.text).join("\n") : "";
  }
  function saveNote(room, key, entry) {
    const notes = feedback.get(room) || new Map();
    if (entry) {
      notes.set(key, entry);
      feedback.set(room, notes);
    } else if (!notes.delete(key)) return;
    if (!notes.size) feedback.delete(room);
    if (room === selectedConversation) showFeedback();
  }
  function note(key, text) {
    if ((feedback.get(selectedConversation)?.get(key)?.text || "") !== text)
      saveNote(selectedConversation, key, text ? {text} : null);
  }
  function index(tasks) {
    jobs.clear();
    associated.clear();
    for (const task of tasks) {
      const id = task.state.job_id;
      if (task.stop_outcome) note("job:" + id, "");
      const control = task.stop_control;
      if (!control?.proof || task.management_closed || task.unavailable) continue;
      const phase = task.state.phase;
      if (control.kind === "cleanup" ? phase !== "failed" || !task.cleanup_pending :
          control.kind !== "stop" || !["working","waiting_user","blocked","final_ready","final_delivery"].includes(phase)) continue;
      const target = {...control, id};
      jobs.set(id, target);
      for (const mid of control.message_ids) associated.set(mid, target);
    }
    if (confirmation && jobs.get(confirmation.id)?.proof !== confirmation.proof) {
      note("job:" + confirmation.id, "协作状态已变化，原确认已取消。请查看最新任务卡。");
      dismiss();
    }
  }
  // An answer cannot belong to two jobs or double as a single stop.
  function consistent(messages) {
    let links = 0;
    for (const job of jobs.values()) links += job.message_ids.length;
    return links === associated.size && !messages.some(m => m.source === "workbench" &&
      m.status === "pending" && m.stop_control && associated.has(m.id));
  }
  function mapping() {
    return JSON.stringify([...associated].map(([mid, target]) => [mid, target.proof]));
  }
  function messageTarget(message) {
    if (message.source !== "workbench" || message.status !== "pending" ||
        message.conversation_id !== selectedConversation || message.recovery_available) return null;
    const control = message.stop_control, job = associated.get(message.id);
    if (job) return control ? null : job;
    return control?.proof && ["answer","entry"].includes(control.kind) ? control : null;
  }
  function button(target, mid, agent) {
    const labels = {answer:"停止这条回答", entry:"停止本次分工", stop:"结束整项协作…", cleanup:"清理残留执行…"};
    const node = textElement("button", "stop-button" + (mid ? " message-stop" : " job-stop"), labels[target.kind]);
    const room = selectedConversation, original = view();
    node.type = "button";
    node.disabled = !enabled || submitted.has(target.proof);
    bindings.set(node, target.proof);
    if (mid) {
      node.dataset.part = "stop";
      node.dataset.stopMessageId = String(mid);
      node.setAttribute("aria-label", labels[target.kind] + " · " + agentLabel(agent));
    }
    if (target.id) node.setAttribute("aria-haspopup", "dialog");
    node.onclick = () => {
      if (!enabled || !node.isConnected || node.disabled || textChat?.active() || original !== view() ||
          selectedConversation !== room || submitted.has(target.proof)) return;
      if (mid) {
        const entry = messageRows.get("workbench:" + mid);
        if (entry?.row.querySelector(".message-stop") !== node ||
            messageTarget(entry.message)?.proof !== target.proof) return;
      }
      if (target.id) {
        if (jobs.get(target.id)?.proof === target.proof &&
            collaborationCards.get(target.id)?.card.querySelector(".job-stop") &&
            (mid || collaborationCards.get(target.id).card.querySelector(".job-stop") === node))
          explain(target, original, room);
      } else {
        node.disabled = true;
        submit(target, original, room, mid, agent);
      }
    };
    return node;
  }
  function explain(target, original, room) {
    dismiss();
    const {id, proof, members, pending, waiting, active} = target;
    const cleanup = target.kind === "cleanup";
    const dialog = textElement("dialog", "api-dialog stop-confirm");
    const title = textElement("h2", "", (cleanup ? "清理" : "结束") + "「" + roomName(room) +
      "」的协作 " + id + (cleanup ? " 的残留执行？" : "？"));
    title.id = "stop-confirm-title";
    dialog.setAttribute("aria-labelledby", title.id);
    const describe = text => dialog.append(textElement("p", "", text));
    dialog.append(title);
    if (active) describe("将请求停止 " + members.map(agentLabel).join("、") + " 的 " + active +
      " 项执行，含已安排但尚未启动的工作。");
    if (pending.length) describe("将取消 " + pending.length + " 个待办：" + pending.join("、") + "。");
    if (waiting) describe("本轮问题将不能再回答。");
    if (target.answered) describe("本轮答复已收到并保留。确认后不再继续处理这份答复。");
    if (cleanup) describe("只清理已核实的残留，不改写失败原因，也不重新派发。");
    describe("已完成的成果和文件修改会保留。其他任务和对话不受影响。");
    const actions = textElement("div", "api-bar");
    const back = textElement("button", "api-btn", "返回");
    const confirm = textElement("button", "stop-button", cleanup ? "清理本项残留" : "结束这项协作");
    back.type = confirm.type = "button";
    back.autofocus = true;
    actions.append(back, confirm);
    dialog.append(actions);
    confirmation = {id, proof, dialog};
    back.onclick = () => { if (confirmation?.dialog === dialog) dismiss(); };
    dialog.oncancel = back.onclick;
    dialog.onclose = back.onclick;
    confirm.onclick = () => {
      if (confirmation?.dialog !== dialog || !dialog.open || !confirm.isConnected ||
          selectedConversation !== room || view() !== original ||
          jobs.get(id)?.proof !== proof || submitted.has(proof)) return;
      dismiss();
      submit(target, original, room);
    };
    document.body.append(dialog);
    dialog.showModal();
    back.focus();
  }
  async function submit(target, original, room, mid, agent) {
    const {id, kind, proof} = target;
    const key = id ? "job:" + id : "message:" + mid;
    const label = id ? "协作 " + id : agentLabel(agent) + " · 消息 " + mid;
    const body = id ? {job_id:id, conversation_id:room, action:kind, operation_id:crypto.randomUUID()} : {message_id:mid};
    const current = () => original === view() && room === selectedConversation;
    submitted.add(proof);
    for (const node of document.querySelectorAll?.(".message-stop, .job-stop") || [])
      if (bindings.get(node) === proof) node.disabled = true;
    const pending = {text:label + " · 已提交，结果待核。"};
    saveNote(room, key, pending);
    // When a late response arrives, only its own pending notice may change.
    // A newer decision or a terminal refresh takes precedence, even after A→B→A.
    const report = text => {
      if (feedback.get(room)?.get(key) === pending) saveNote(room, key, {text:label + " · " + text});
    };
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch(id ? "/api/collaboration/action" : "/api/stop", {
        method:"POST", signal:controller.signal,
        headers:{...headers(), "Content-Type":"application/json", "X-Stop-Proof":proof},
        body:JSON.stringify(body)
      });
      const result = await response.json();
      if (!response.ok) {
        if (![400,403,409].includes(response.status)) throw Error();
        report("未执行，请刷新并核对原对象。");
      } else {
        report(result.stop_outcome === "before_start" ? "已在启动前停止。" :
          kind === "cleanup" ? "已请求清理，请核对任务卡。" : "已请求停止，退出待核。");
      }
    } catch (_) {
      report("结果待核，请查看原记录，勿重复提交。");
    } finally {
      clearTimeout(timeout);
      if (current()) await refreshAll();
    }
  }
  return {headers, reset, index, button, messageTarget, note, available, consistent, mapping, job:id => jobs.get(id),
    same:(a,b) => bindings.get(a) === bindings.get(b)};
})();

textStopButton.addEventListener("click", () => {
  if (textChat?.active()) return textChat.stop();
});

function selectShared(id) {
  switchSharedDraft(id);
  conversationNode.value = id;
  resetMessages();
  resetCollaboration(id);
  refreshAll();
}
conversationNode.addEventListener("change", function() {
  if (textChat) return textChat.select(conversationNode.value);
  selectShared(conversationNode.value);
});
// Room changes preserve text. A send owns exactly one revision, even if an
// identical draft is typed later. Delivery grants never follow the selection.
const edits = new Map(), sendNotices = new Map();
function editScope(room = selectedConversation) {
  edits.set(room, (edits.get(room) || 0) + 1);
}
function editSharedDraft() {
  editScope();
  bodyDecisions.clear();
  sendNotices.delete(selectedConversation);
  confirmationNotes.delete(selectedConversation);
  draftRequests.delete(selectedConversation);
}

function endSubmission({room, raw, revision, delivery}) {
  if (edits.get(room) !== revision) return;
  if (room === selectedConversation && inputNode.value !== raw) return;
  sendNotices.delete(room);
  if (membership) {
    const pending = pendingRooms.get(room);
    if (pending) pending.accepted = true;
    roomReviews.delete(room);
    memberDrafts.delete(room);
    if (room === selectedConversation) document.getElementById("member-picker").dataset.key = "";
  }
  if (delivery) protectedDrafts.delete(room);
  textChat?.clearDraft(room);
  sharedDrafts.delete(room);
  draftRequests.delete(room);
  if (room === selectedConversation) {
    inputNode.value = "";
    bodyDecisions.clear();
  }
}

// Browser activation finishes on pointer release or Space keyup. In between,
// polling can change the visible room, roster or even which mode owns the form.
function activationKey() {
  if (textChat?.active()) return null;
  return JSON.stringify([draftView, selectedConversation, edits.get(selectedConversation),
    paintedPreview, deliverySelected() && deliveryState.version, sendButton.disabled]);
}
let heldSend;
sendButton.addEventListener("pointerdown", event => {
  if (event.button === 0) heldSend = {key:activationKey()};
});
sendButton.addEventListener("pointercancel", () => { heldSend = undefined; });
sendButton.addEventListener("keydown", event => {
  if (event.key !== " " && event.key !== "Enter") return;
  if (event.repeat) event.preventDefault();
  else heldSend = {key:activationKey(), space:event.key === " "};
});
function releaseSend(event) {
  const original = heldSend;
  heldSend = undefined;
  if (!original || original.key === activationKey()) return;
  event.preventDefault();
  if (currentPreview) {
    sendNotices.set(selectedConversation, "内容或发送范围已变化，本次未发送。请核对后再发。");
    updateComposer();
  }
}
sendButton.addEventListener("click", releaseSend);
// Disabling the button while Space is down can move focus and suppress the click.
document.addEventListener("keyup", event => {
  if (heldSend?.space && event.key === " " && event.target !== sendButton) releaseSend(event);
});

composerNode.addEventListener("submit", async function(event) {
  event.preventDefault();
  if (textChat?.active()) return textChat.submit();
  if (!sendReady() || textChat?.sharedUnavailable() || sendingHere() || composing || compositionTail) return;
  const conversation = selectedConversation;
  const raw = inputNode.value;
  const delivery = deliverySelected();
  const content = delivery ? raw.trim() : sharedContent(raw);
  if (!content) return;
  const view = draftView, revision = edits.get(conversation);
  const fresh = () => conversation === selectedConversation && draftView === view &&
    inputNode.value === raw && edits.get(conversation) === revision;
  let route, message, previous;
  if (delivery) {
    if (/[@＠]/.test(content) || refreshingDelivery || pendingAgents.has("codex") || !availableAgents.codex) return;
    message = {conversation_id:conversation, content, recipients:["codex"], delivery_version:deliveryState.version};
  } else {
    const preview = buildPreview();
    if (preview.key !== paintedPreview || preview.error || sendButton.disabled) {
      updateComposer();
      return;
    }
    route = preview.route;
    const next = draftMessage(conversation, content, route);
    previous = pendingMatch(conversation, content);
    const old = previous?.message || draftRequests.get(conversation);
    message = old && sameRoute(old, next) ? old : {...next, request_id:crypto.randomUUID()};
    draftRequests.set(conversation, message);
  }
  const mentionContext = getMentionContext();
  if (mentionContext) dismissedMentionStart = mentionContext.start;
  hideMentionSuggestions();
  if (delivery) {
    deliveryOnce.checked = false;
    showDeliveryHelp(false);
  }
  sendNotices.delete(conversation);
  confirmationNotes.delete(conversation);
  const channel = delivery ? null : membership ? "desktop" : "web";
  const operation = {room:conversation, raw, revision, message, previous, channel, delivery};
  submissions.set(conversation, operation);
  updateComposer();
  let result;
  try {
    result = await postMessageOnce(operation);
    if (result.unconfirmed) return;
    const {response, payload} = result;
    if (response.status === 409 && "room_title" in message) {
      draftRequests.delete(conversation);
      throw new Error(payload.history_confirmation ? "对话已有历史，请核对当前设置。" : payload.error);
    }
    if (channel === "desktop" && response.status === 409 && payload.history_confirmation) {
      if (!fresh()) return;
      const choice = await confirmSharedHistory(payload, conversation);
      if (choice !== "blank" && choice !== "allow") return;
      await refreshAll();
      if (!fresh()) return;
      const current = roomInfo.get(conversation);
      if (!sendReady() || !current || current.room_invalid || current.room_unconfirmed)
        throw new Error("请联网后核对对话设置。");
      if (choice === "blank") {
        const limits = ["none","read","project"];
        const mode = limits[Math.min(limits.indexOf(route.room_mode), limits.indexOf(current.room_mode || "none"))];
        openSharedRoom({...memberDraft(), text:inputNode.value, room_mode:mode});
        return;
      }
      const latest = buildPreview();
      if (latest.error || membership.revision !== message.member_revision ||
          JSON.stringify(latest.route) !== JSON.stringify(route))
        throw new Error("授权已变化，请核对成员和文件权限后再发送。");
      result = await postMessageOnce(operation, payload.history_confirmation);
      if (result.unconfirmed) return;
    }
    if (!result.response.ok) throw new Error(result.payload.error || "请重新核对共享历史。");
    if (previous) forgetInquiry(previous);
    endSubmission(operation);
  } catch (error) {
    if (previous) previous.state = "unknown";
    if (edits.get(conversation) === revision)
      sendNotices.set(conversation, error.message || "发送结果待核，请先查看原对话。");
  } finally {
    submissions.delete(conversation);
    if (conversation === selectedConversation) {
      updateComposer();
      refreshAll(true);
    }
    if (result?.unconfirmed) checkReceipt(result.unconfirmed);
  }
});
inputNode.addEventListener("compositionstart", () => {
  textChat?.finishStartup();
  if (textChat?.active()) return;
  composing = true;
  updateComposer();
});
inputNode.addEventListener("input", function(event) {
  textChat?.finishStartup();
  if (textChat?.active()) return textChat.changeDraft();
  editSharedDraft();
  dismissedMentionStart = null;
  updateComposer();
});
inputNode.addEventListener("compositionend", function() {
  if (textChat?.active()) return;
  composing = false;
  compositionTail = true;
  // Some hosts end composition before dispatching the confirming Enter.
  // A pointer selection may have no corresponding keyboard release.
  setTimeout(() => { if (!imeKey) compositionTail = false; }, 0);
  dismissedMentionStart = null;
  updateComposer();
});
inputNode.addEventListener("click", updateComposer);
inputNode.addEventListener("select", () => {
  if (inputNode.selectionStart !== inputNode.selectionEnd) hideMentionSuggestions();
});
inputNode.addEventListener("keyup", function(event) {
  if (!event.isComposing) imeKey = compositionTail = false;
  if (["Enter", "Tab", "Escape"].includes(event.key)) return;
  if (!mentionSuggestionsNode.hidden && ["ArrowUp", "ArrowDown"].includes(event.key)) return;
  updateComposer();
});
mentionSuggestionsNode.addEventListener("mousedown", event => event.preventDefault());
mentionSuggestionsNode.addEventListener("click", function(event) {
  const button = event.target.closest("button[data-index]");
  if (button && mentionSuggestionsNode.contains(button)) completeMention(Number(button.dataset.index));
});
function dismissMentionSuggestions() {
  const context = getMentionContext();
  if (context) dismissedMentionStart = context.start;
  hideMentionSuggestions();
  updateComposer();
}
inputNode.addEventListener("blur", () => {
  composing = imeKey = compositionTail = false;
  dismissMentionSuggestions();
});
document.addEventListener("pointerdown", function(event) {
  if (mentionSuggestionsNode.hidden) return;
  if (!inputNode.contains(event.target) && !mentionSuggestionsNode.contains(event.target))
    dismissMentionSuggestions();
});
inputNode.addEventListener("keydown", function(event) {
  const key = event.key;
  if (event.isComposing || event.keyCode === 229 || composing) {
    if (!textChat?.active()) imeKey = true;
    return;
  }
  if (key === "Enter" && !event.shiftKey && (compositionTail || event.repeat)) {
    event.preventDefault();
    return;
  }
  if (!mentionSuggestionsNode.hidden && visibleMentionOptions.length) {
    if (key === "ArrowDown" || key === "ArrowUp") {
      event.preventDefault();
      const n = visibleMentionOptions.length;
      activeMentionIndex = (activeMentionIndex + (key === "ArrowDown" ? 1 : n-1)) % n;
      updateMentionSuggestions();
      return;
    }
    if ((key === "Tab" || key === "Enter") && !event.shiftKey) {
      event.preventDefault();
      if (!event.repeat && !compositionTail) completeMention(activeMentionIndex);
      return;
    }
    if (key === "Escape") {
      event.preventDefault();
      dismissMentionSuggestions();
      return;
    }
  }
  if (key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    if (!sendButton.disabled) composerNode.requestSubmit();
  }
});
// API conversations share the shell only. Keep drafts, snapshots and authorization page-local.
function installTextChat() {
  const el = name => document.getElementById("api-" + name);
  const byId = id => document.getElementById(id);
  const title = byId("conversation-title"), hint = byId("conversation-hint");
  const model = el("model"), effort = el("effort"), key = el("key");
  const levels = {off:"关闭思考", low:"低", high:"高", max:"最高"};
  const labels = {accepted:"已受理", running:"生成中", completed:"已完成", failed:"失败",
    stopped:"已停止", incomplete:"未完成", interrupted:"服务中断"};
  const pending = status => status === "accepted" || status === "running";
  const isApi = id => /^api:[a-f0-9]{32}$/.test(id);
  const active = () => isApi(selectedConversation);
  const drafts = new Map(), positions = new Map(), processes = new Map(), notes = new Map();
  const deferredPreviews = new Set();
  let shared = [], chats = [], previous = "default", view = 0, scroll, sharedError = false;
  let storageFault = false, loaded = false;
  let listFailure, pendingList, createError = "";
  let connection = "", catalog = {}, connecting = false, deleting = false;
  let savedVersion = null, connectedVersion = "", credentialRead = 0;
  let current, historyVersion = 0, listVersion = 0, draft = 0, preview, timer, expired = false;
  let sending, polling, pollTimer, total = 0, missing = false;
  const stopping = new Set();
  const ownRequests = new Map();
  const checking = "上次结果未知，正在核对原请求。请勿直接重发，以免重复计费。";
  const inFlight = () => current?.turns.find(t => pending(t.status));
  const same = (id, version) => selectedConversation === id && version === view;
  const blocked = () => connecting || !!sending || !!inFlight() || ownRequests.size > 0;

  async function post(action, data = {}, keepalive = false) {
    const headers = {"Content-Type":"application/json", "X-Capability-Token":capabilityToken};
    if (connection && ["preview","send","models","disconnect","detach","status","stop"].includes(action)) {
      headers["X-Chat-Connection"] = connection;
    }
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch("/api/text-chat/" + action, {method:"POST", headers,
        cache:"no-store", redirect:"error", signal:controller.signal, keepalive, body:JSON.stringify(data)});
      const result = await response.json();
      if (!response.ok) {
        if (result.code === "connection" && connection && connection === headers["X-Chat-Connection"]) {
          clearConnection();
          el("feedback").textContent = "连接已失效，请重新连接。";
        }
        throw Object.assign(new Error(result.error || "本机请求未完成"), {code:result.code || "rejected"});
      }
      return result;
    } finally { clearTimeout(timeout); }
  }
  const explain = e => e.code && typeof e.code === "string" ? e.message : "未收到本机工作台的有效响应。";
  function note(message, id = selectedConversation) {
    notes.set(id, message);
    if (id === selectedConversation) el("notice").textContent = message;
  }

  function options() {
    const items = shared.map(item => ({id:item.conversation_id, latest_at:item.latest_at,
      label:"共享 · " + roomLabel(item)}));
    if (!items.some(x => x.id === "default")) items.push({id:"default", label:"共享 · default"});
    const generating = new Set([...ownRequests.values()].map(request => request.id));
    if (inFlight()) generating.add(selectedConversation);
    for (const chat of chats) items.push({id:chat.id, latest_at:chat.latest_at,
      label:"DeepSeek API · " + chat.title + " · " + chat.count + " 轮" + (generating.has(chat.id) ? " · 生成中" : "")});
    items.sort((a,b) => (Date.parse(b.latest_at) || 0) - (Date.parse(a.latest_at) || 0));
    if (!items.some(x => x.id === selectedConversation)) {
      items.unshift({id:selectedConversation, label:active() ? "DeepSeek API · 对话不可用" : "共享 · " + selectedConversation});
    }
    conversationNode.replaceChildren(...items.map(item => new Option(item.label, item.id)));
    conversationNode.value = selectedConversation;
  }
  function sharedList(items) {
    shared = items.filter(item => !isApi(item.conversation_id));
    sharedError = false;
    options();
  }
  function sharedUnavailable() {
    return sharedError || (selectedConversation !== "default" && !shared.some(x => x.conversation_id === selectedConversation));
  }
  function sharedFailed() {
    finishStartup();
    sharedError = true;
    updateComposer();
  }
  function restoreScroll() {
    if (scroll != null) streamNode.scrollTop = scroll;
    scroll = undefined;
  }
  function clearDraft(id) {
    drafts.delete(id);
    deferredPreviews.delete(id);
  }
  function changeDraft() {
    deferredPreviews.delete(selectedConversation);
    for (const request of ownRequests.values()) {
      if (request.id === selectedConversation) request.edited = true;
    }
    edit();
  }
  function acknowledge(requestId) {
    const request = ownRequests.get(requestId);
    if (!request?.uncertain) return;
    request.uncertain = false;
    const {id,question} = request;
    if (!request.edited) {
      if (id === selectedConversation && inputNode.value === question) {
        inputNode.value = "";
        deferredPreviews.delete(id);
      }
      if (drafts.get(id) === question) clearDraft(id);
    }
    if (notes.get(id) === checking) note("", id);
  }
  function select(id) {
    finishStartup();
    el("startup").hidden = true;
    if (id === selectedConversation) return;
    if (!chats.some(x => x.id === id) && !shared.some(x => x.conversation_id === id) && id !== "default") {
      conversationNode.value = selectedConversation;
      return;
    }
    drafts.set(selectedConversation, inputNode.value);
    leaveDraft();
    positions.set(selectedConversation, streamNode.scrollTop);
    view++;
    historyVersion++;
    // The startup list belongs to the project. A move between shared
    // rooms must not discard its answer or its failure.
    if (!preparing || active() || isApi(id)) listVersion++;
    selectedConversation = id;
    current = undefined;
    scroll = positions.get(id);
    inputNode.value = drafts.get(id) || "";
    hideMentionSuggestions();
    dismissedMentionStart = null;
    const api = active();
    if (membership) renderMemberPicker(false);
    if (!api) previous = id;
    byId("task-panel").hidden = agentsNode.hidden = api;
    el("side").hidden = el("options").hidden = !api;
    el("more").open = el("preview").open = false;
    title.textContent = api ? "DeepSeek API · 按量计费" : "共享对话";
    hint.textContent = api ? "普通文本对话 · 历史保存在本机" : "用 @ 指定先接手的成员";
    inputNode.placeholder = api ? "输入文字给 DeepSeek（Enter 发送，Shift+Enter 换行）" : cliPlaceholder;
    inputNode.setAttribute("aria-autocomplete", api ? "none" : "list");
    textStopButton.disabled = true;
    textStopButton.hidden = !api;
    textStopButton.textContent = "停止本次回答";
    errorNode.style.display = "none";
    el("notice").textContent = notes.get(id) || "";
    invalidate();
    resetMessages();
    resetCollaboration(id);
    if (!api) updateComposer();
    options();
    refreshAll();
  }
  function unavailable(message) {
    historyVersion++;
    current = undefined;
    invalidate();
    resetMessages();
    controls();
    el("notice").textContent = message + " 已暂停发送，可复制未发送的草稿。";
  }
  function setStorage(location) {
    const policy = "历史在本机明文保存至手动删除，同一系统用户可读取。在对话的「更多」中删除。保存位置 " + location;
    for (const id of ["privacy","storage","location"]) el(id).textContent = policy;
  }
  function updateCreate() {
    const preview = listFailure?.preview === true;
    const blocked = storageFault || !loaded;
    el("create-fields").hidden = preview;
    el("create-button").hidden = preview;
    el("create-button").disabled = blocked || el("cancel").disabled;
    el("cancel").textContent = preview ? "关闭" : "取消";
    el("create-retry").hidden = !listFailure || preview || storageFault || el("cancel").disabled;
    el("location").hidden = blocked;
    el("new").title = listFailure?.message || "";
    el("create-error").textContent = storageFault ? "上次结果未能保存，请检查存储并重启工作台。"
      : listFailure ? listFailure.message : loaded ? createError : "正在核对本地存储，请稍候。";
  }
  function autoRefresh() {
    if (listFailure && (listFailure.preview || el("create").open)) return;
    return refresh();
  }
  function refresh() {
    // A slow request must get a chance to finish between polling ticks.
    if (pendingList?.version === listVersion) return pendingList.promise;
    if (listFailure) {
      // Keep this draft out of all passive refreshes, including late status
      // replies and later history reads after a failed recovery.
      if (active() && inputNode.value.trim()) {
        deferredPreviews.add(selectedConversation);
        edit();
      }
      listFailure = undefined;
      updateCreate();
    }
    const version = ++listVersion;
    const promise = readList(version).finally(() => {
      if (pendingList?.version === version) pendingList = undefined;
    });
    pendingList = {version, promise};
    return promise;
  }
  function listIds(result) {
    if (!Array.isArray(result?.chats) || typeof result.storage !== "string" || !result.storage.trim()) {
      throw new Error("Invalid chat list");
    }
    const ids = new Set();
    for (const chat of result.chats) {
      if (typeof chat?.id !== "string" || !isApi(chat.id) || ids.has(chat.id) ||
          typeof chat.title !== "string" ||
          (chat.latest_at !== undefined && typeof chat.latest_at !== "string") ||
          !Number.isSafeInteger(chat.revision) || chat.revision < 0 ||
          !Number.isSafeInteger(chat.count) || chat.count < 0) {
        throw new Error("Invalid chat summary");
      }
      ids.add(chat.id);
    }
    return ids;
  }
  async function readList(version) {
    if (active()) getJson("/api/conversations").then(data => {
      if (version === listVersion && active()) renderConversations(data.conversations);
    }).catch(() => {});
    try {
      const result = await post("list");
      if (version !== listVersion) return;
      const ids = listIds(result);
      loaded = true;
      setStorage(result.storage);
      updateCreate();
      for (const item of chats) {
        if (ids.has(item.id)) continue;
        processes.delete(item.id);
        positions.delete(item.id);
        notes.delete(item.id);
      }
      chats = result.chats;
      options();
      if (!active()) return;
      const latest = chats.find(item => item.id === selectedConversation);
      if (latest && (!current || latest.revision !== current.chat.revision)) return history();
      showConnection(true);
      if (!latest) {
        processes.delete(selectedConversation);
        return unavailable("对话已删除或不可用。");
      }
    } catch (error) {
      if (version !== listVersion) return;
      finishStartup();
      loaded = false;
      if (active()) showConnection(false);
      if (active() && !storageFault) unavailable("无法读取本地对话列表。");
      const preview = error.code === "preview_readonly";
      const message = preview ? "当前为隔离预览，暂不支持创建普通文本对话。无需配置 API 密钥。"
        : error.name === "AbortError" ? "读取本地对话列表超时，请重试。"
        : "无法读取本地对话列表。" + explain(error);
      listFailure = {preview, message};
      for (const id of ["privacy","storage"]) el(id).textContent = message;
      updateCreate();
    }
  }
  function addChat(chat) {
    // A poll can see the newly committed row before the create response.
    listVersion++;
    if (!chats.some(item => item.id === chat.id)) chats.push(chat);
  }
  function create() {
    if (preparing) return;
    finishStartup();
    el("startup").hidden = true;
    el("title").value = "";
    createError = "";
    updateCreate();
    el("create").showModal();
    if (!loaded && !listFailure && !storageFault) refresh();
  }
  el("create-retry").onclick = () => {
    if (!listFailure || listFailure.preview || storageFault) return;
    return refresh();
  };
  el("new").hidden = false;
  el("new").onclick = create;
  el("cancel").onclick = () => el("create").close();
  el("create").oncancel = event => { if (el("cancel").disabled) event.preventDefault(); };
  el("create-button").onclick = async () => {
    if (preparing || !loaded || storageFault || el("cancel").disabled) return;
    const name = el("title").value.trim();
    if ([...name].length > 80) {
      createError = "对话名称最多 80 个字符。";
      updateCreate();
      return;
    }
    el("create-button").disabled = el("cancel").disabled = true;
    try {
      const {chat} = await post("create", {title:name});
      addChat(chat);
      el("create").close();
      select(chat.id);
    } catch (error) {
      createError = explain(error) + " 请先核对列表。";
    } finally {
      el("cancel").disabled = false;
      updateCreate();
    }
  };
  el("delete").onclick = async () => {
    if (!current || inFlight() || sending || deleting) return;
    const {id, revision, title:name} = current.chat;
    if (!window.confirm("删除本地对话「" + name + "」和全部问答？无法撤销。仅逻辑删除，不清除备份或供应商记录。")) return;
    deleting = true;
    invalidate();
    controls();
    try {
      await post("delete", {id,revision});
      listVersion++;
      chats = chats.filter(item => item.id !== id);
      positions.delete(id);
      clearDraft(id);
      processes.delete(id);
      notes.delete(id);
      if (selectedConversation === id) unavailable("本地对话已删除。");
      options();
    } catch (error) {
      note(explain(error), id);
      refresh();
    } finally { deleting = false; controls(); }
  };

  function controls() {
    if (active() && deliveryState) showDelivery(null);
    const locked = blocked();
    key.disabled = locked;
    for (const name of ["connect","refresh","disconnect","reuse","replace","forget","remember"]) {
      el(name).disabled = locked;
    }
    model.disabled = locked || !Object.keys(catalog).length;
    effort.disabled = locked || !model.value;
    el("authorize").hidden = !!connection;
    el("connected").hidden = !connection;
    const limit = catalog[model.value]?.max_tokens;
    const choice = levels[effort.value] && limit ? model.value + " · " + levels[effort.value] : "";
    el("limit").textContent = locked ? "处理期间设置已冻结。请等待结束或先停止回答。"
      : choice ? "本轮生成上限 " + limit + " tokens，设置仅在本页连接内生效。" : "请选择可用型号和思考强度。";
    if (!active()) return;
    el("state").textContent = connection ? "本页已连接 · DeepSeek API" : "未连接 · 可查看历史";
    el("usage").textContent = !connection ? "" : missing && !total ? "本次连接用量未知"
      : "本次连接已知用量 " + total + " tokens" + (missing ? "（有缺项）" : "");
    el("config").textContent = connection ? choice || "选择模型与思考强度" : "连接 DeepSeek API";
    el("delete").disabled = !current || !!inFlight() || !!sending || deleting || storageFault;
    inputNode.disabled = sending?.id === selectedConversation;
    sendButton.disabled = (!preview && !expired) || locked || deleting || storageFault;
    sendButton.textContent = expired ? "更新预览" : preview?.confirm ? "核对后发送" : "发送给 DeepSeek";
    const stoppingHere = stopping.has(inFlight()?.request_id);
    textStopButton.disabled = !inFlight() || stoppingHere;
    textStopButton.textContent = stoppingHere ? "停止中…" : "停止本次回答";
    composeHint.textContent = storageFault ? "存储异常，已暂停发送。请复制需保留的文字。"
      : inFlight() ? "停止后仍可能计费。"
      : locked ? "请等待当前请求结束。" : !connection ? "请先连接，草稿保留在本页。"
      : !choice ? "请先选择模型。" : !inputNode.value.trim() ? "最多 4000 字符，发送前可查看原文。"
      : expired ? "请先更新预览并核对原文。" : preview ? "仅发送预览内的文字。" : "预览就绪后才可发送。";
  }
  function selectEffort(value) {
    const choices = (catalog[model.value]?.levels || []).filter(level => Object.hasOwn(levels, level));
    effort.replaceChildren(new Option("请选择", ""), ...choices.map(level => new Option(levels[level],level)));
    effort.value = choices.includes(value) ? value : "";
    edit();
  }
  function setModels(models, initial = false) {
    const wanted = initial ? "deepseek-flash" : model.value;
    const old = initial ? "off" : effort.value;
    const names = ["deepseek-flash","deepseek-v4-pro"].filter(name => models[name]?.levels?.length);
    catalog = Object.fromEntries(names.map(name => [name,models[name]]));
    model.replaceChildren(new Option("请选择", ""), ...names.map(name => new Option(name,name)));
    model.value = catalog[wanted]?.levels.includes(old) ? wanted : "";
    selectEffort(old);
  }
  function clearConnection() {
    connection = connectedVersion = "";
    resetKey();
    total = 0;
    missing = false;
    ownRequests.clear();
    setModels({});
  }
  function resetKey() {
    key.value = "";
    el("remember").checked = false;
  }
  function showCredentials(version, notice) {
    savedVersion = version;
    el("vault").textContent = notice;
    el("saved").hidden = el("replace").hidden = !version;
    el("save-option").hidden = version !== "";
    el("connect").textContent = version ? "临时连接，不保存" : "连接并查询模型";
    key.placeholder = version ? "可输入另一把密钥，临时使用或更换" : "仅输入官方 API 密钥";
  }
  async function readCredentials() {
    if (!byId("model-dialog").open || el("settings").hidden) return;
    const request = ++credentialRead;
    showCredentials(null, "正在核对本机保存状态…");
    try {
      const {version} = await post("credentials");
      if (request === credentialRead) {
        if (connectedVersion && connectedVersion !== version) {
          clearConnection();
          el("feedback").textContent = "已保存的密钥有变化。请重新连接。";
        }
        showCredentials(version, version ? "本机已保存一把密钥。刷新后需主动连接。" : "本机尚未保存密钥。");
      }
    } catch {
      if (request === credentialRead) showCredentials(null, "无法读取本机凭据。仍可临时连接。");
    }
  }
  async function configure(action) {
    if (blocked()) return;
    const data = {};
    if (action === "connect" || action === "remember") {
      if (!key.value.trim()) {
        el("feedback").textContent = "请先输入 API Key。";
        return;
      }
      data.key = key.value.trim();
    }
    if (["remember","reuse","forget"].includes(action)) {
      if (connection || savedVersion === null || (!savedVersion && action !== "remember")) return;
      data.version = savedVersion;
      if (action === "forget" && !window.confirm("删除本机已保存的密钥，并断开使用它的连接？对话历史保留，DeepSeek 平台上的密钥仍有效。")) return;
      if (action === "remember" && savedVersion &&
          !window.confirm("新密钥验证通过后将替换本机已保存的密钥，并断开使用原密钥的连接。确认更换？")) return;
    }
    connecting = true;
    invalidate();
    el("feedback").textContent = "正在处理…";
    controls();
    try {
      const request = post(action, data);
      delete data.key;
      resetKey();
      const result = await request;
      if (action === "forget") {
        showCredentials("", "本机尚未保存密钥。");
        el("feedback").textContent = "已删除本机密钥，对话历史已保留。";
        return;
      }
      if (action === "disconnect") {
        clearConnection();
      } else {
        if (action !== "models") {
          connection = result.connection;
          connectedVersion = action === "connect" ? "" : result.version;
        }
        if (action === "remember") showCredentials(result.version, "密钥已保存到本机。");
        setModels(result.models, action !== "models");
      }
      const message = action === "connect" ? "已临时连接。" : "已连接。";
      el("feedback").textContent = !connection ? "已断开。" : Object.keys(catalog).length
        ? message + "请核对模型和计费。" : "目录中暂无支持的型号。";
    } catch (error) {
      if (action === "disconnect") clearConnection();
      if (action === "models") setModels({});
      el("feedback").textContent = explain(error);
      if (["remember","reuse","forget"].includes(action) || error.code === "connection") readCredentials();
    } finally {
      connecting = false;
      if (action === "disconnect") readCredentials();
      edit();
    }
  }
  function settings(dialog, load, busy, discard, clearRows) {
    byId("model-open").firstChild.textContent = byId("model-title").textContent = "Agent 设置";
    el("tabs").hidden = false;
    function tab(api) {
      if (busy()) return;
      if (api && dialog.open && !el("settings").hidden && connecting) return;
      if (api && !byId("model-cli").hidden && dialog.open && !discard()) return;
      credentialRead++;
      resetKey();
      byId("model-cli").hidden = byId("model-cli-footer").hidden = api;
      el("settings").hidden = !api;
      el("cli").setAttribute("aria-pressed", !api);
      el("tab").setAttribute("aria-pressed", api);
      if (api) clearRows();
      if (!dialog.open) dialog.showModal();
      if (!api) return load();
      controls();
      if (!connecting) {
        el("feedback").textContent = "";
        return readCredentials();
      }
    }
    byId("model-open").onclick = () => tab(active());
    el("config").onclick = el("tab").onclick = () => tab(true);
    el("cli").onclick = () => { if (byId("model-cli").hidden) return tab(false); };
    el("create-link").onclick = () => { dialog.close(); create(); };
    el("return").onclick = () => { dialog.close(); select(previous); };
    dialog.addEventListener("close", () => { credentialRead++; resetKey(); });
    el("connect").onclick = () => configure(savedVersion === "" && el("remember").checked ? "remember" : "connect");
    el("reuse").onclick = () => configure("reuse");
    el("replace").onclick = () => configure("remember");
    el("forget").onclick = () => configure("forget");
    el("refresh").onclick = () => configure("models");
    el("disconnect").onclick = () => configure("disconnect");
    model.onchange = () => selectEffort(effort.value);
    effort.onchange = edit;
  }
  window.addEventListener("pagehide", () => {
    credentialRead++;
    if (connection) post("detach", {}, true).catch(() => {});
    clearConnection();
  });

  function invalidate() {
    draft++;
    expired = false;
    clearTimeout(timer);
    preview = undefined;
    el("preview").hidden = true;
    el("text").replaceChildren();
    if (el("confirm").open) el("confirm").close();
    el("confirm-text").replaceChildren();
  }
  function originals(data, target) {
    target.replaceChildren();
    for (const message of data.messages) target.append(
      textElement("strong", "", message.role === "user" ? "你" : "DeepSeek"),
      textElement("div", "api-original", message.content));
  }
  function edit() {
    invalidate();
    controls();
    if (!active() || !current || !connection || !effort.value || blocked() || deleting || storageFault) return;
    const question = inputNode.value;
    const input = {id:selectedConversation, revision:current.chat.revision, draft, question,
      model:model.value, effort:effort.value};
    if (!question.trim()) return;
    if ([...question].length > 4000) {
      composeHint.textContent = "问题超过 4000 字符，请精简后再发送。";
      return;
    }
    if (deferredPreviews.has(selectedConversation)) {
      expired = true;
      controls();
      return;
    }
    timer = setTimeout(async () => {
      try {
        const result = await post("preview", input);
        if (input.draft !== draft) return;
        preview = {...result, input};
        el("range").textContent = "查看外发原文 · " + input.model + " · "
          + (result.rounds ? "携带 " + result.rounds + " 轮" : "本次只发送当前问题")
          + " · 省略 " + result.omitted + " 轮 · 上限 " + result.max_tokens + " tokens";
        originals(result, el("text"));
        el("preview").hidden = false;
        controls();
        // Do not renew an idle page's paid connection by polling for fresh previews.
        timer = setTimeout(() => {
          if (input.draft !== draft) return;
          invalidate();
          expired = true;
          controls();
        }, 115000);
      } catch (error) {
        if (input.draft !== draft) return;
        if (error.code === "model") setModels({});
        note(explain(error));
      }
    }, 250);
  }
  function submit() {
    if (expired) {
      deferredPreviews.delete(selectedConversation);
      return edit();
    }
    if (!preview || sendButton.disabled || preview.input.question !== inputNode.value) return;
    if (!preview.confirm) return send(false);
    el("confirm-range").textContent = el("range").textContent;
    originals(preview, el("confirm-text"));
    el("confirm").showModal();
    el("confirm-text").scrollTop = 0;
  }
  el("refuse").onclick = () => el("confirm").close();
  el("blank").onclick = () => { el("confirm").close(); create(); };
  el("accept").onclick = () => { if (el("confirm").open) send(true); };

  async function send(confirmed) {
    if (!preview || sendButton.disabled || preview.confirm && !confirmed) return;
    const {input, request_id, token} = preview;
    const {id, question} = input;
    const auth = connection;
    if (input.draft !== draft || id !== selectedConversation || question !== inputNode.value ||
        input.model !== model.value || input.effort !== effort.value || input.revision !== current?.chat.revision) return;
    sending = {id,request_id};
    invalidate();
    note("");
    controls();
    try {
      await post("send", {...input,request_id,token,confirmed});
      if (id === selectedConversation && question === inputNode.value) inputNode.value = "";
      clearDraft(id);
      if (connection === auth) ownRequests.set(request_id, input);
    } catch (error) {
      if (error.code === "model") setModels({});
      if (!error.code || typeof error.code !== "string" || error.code === "unknown") {
        if (connection === auth) ownRequests.set(request_id, {...input, uncertain:true});
        note(checking, id);
      } else note(explain(error), id);
    } finally {
      sending = undefined;
      controls();
      if (selectedConversation === id) await history();
      else edit();
      poll();
    }
  }

  function message(turn, user) {
    const row = textElement("article", user ? "message user" : "message");
    row.dataset.messageKey = JSON.stringify(["api", selectedConversation, turn.request_id, user ? "user" : "assistant"]);
    const bubble = textElement("div", "bubble");
    const meta = textElement("div", "meta");
    meta.append(textElement("span", "", user ? "你" : "DeepSeek API"),
      textElement("time", "time", formatTime(turn.created_at)));
    bubble.append(meta);
    row.append(textElement("div", user ? "avatar" : "avatar deepseek", user ? "你" : "D"), bubble);
    if (user) {
      bubble.append(textElement("div", "content", turn.question));
      return row;
    }
    const live = processes.get(selectedConversation)?.get(turn.request_id);
    const busy = pending(turn.status);
    const ok = turn.status === "completed";
    if (live?.process) {
      const details = textElement("details", "api-process");
      details.open = busy;
      details.append(textElement("summary", "", "过程 · 仅本页临时显示"),
        textElement("div", "api-original", live.process));
      bubble.append(details);
    }
    const text = ok ? turn.answer : live?.answer || turn.answer;
    if (!ok) {
      const label = labels[turn.status] || "待核对";
      const reason = (turn.reason || "").trim().replace(/。+$/, "");
      const summary = !reason ? label : reason.startsWith(label) ? reason : label + " · " + reason;
      const warning = /计费|用量|费用/.test(reason) ? "未计入后续问答。" : "未计入后续问答，仍可能计费。";
      bubble.append(textElement("div", busy ? "pending" : "model-warning",
        summary + (busy ? "，尚非最终答复" : "。" + warning)));
    }
    const body = textElement("div", "content", text || "");
    if (ok) {
      // Preserve protocol fences and display diagrams as code. No CLI callbacks or receipts.
      try { renderReplyBody(body, replyLines(text), false); }
      catch { body.textContent = text; }
    }
    const actual = turn.reported_model;
    const usage = turn.usage;
    const tokens = usage ? "输入 " + usage.prompt_tokens + " · 输出 " + usage.completion_tokens + " · 总计 " + usage.total_tokens : "未知";
    bubble.append(body, textElement("div", "side-note", "请求 " + turn.model + " · "
      + (levels[turn.effort] || turn.effort) + " ｜ 回报 " + (actual || "未知")
      + (actual && actual !== turn.model ? "（待核对）" : "") + " ｜ tokens " + tokens));
    return row;
  }
  function render(older = false) {
    const top = streamNode.scrollTop, height = streamNode.scrollHeight;
    const rows = [];
    if (current.more) {
      const more = textElement("button", "api-btn", "加载更早的问答");
      more.onclick = () => { more.disabled = true; history(true); };
      rows.push(more);
    }
    for (const turn of current.turns) rows.push(message(turn,true), message(turn,false));
    if (!rows.length) rows.push(textElement("div", "empty", "向 DeepSeek 提问。对话保存在本机，随时可以回来续问。"));
    messagesNode.replaceChildren(...rows);
    if (older) streamNode.scrollTop = top + streamNode.scrollHeight - height;
    else if (!initialized || height - top - streamNode.clientHeight < 70) streamNode.scrollTop = streamNode.scrollHeight;
    initialized = true;
    restoreScroll();
  }
  function applyHistory(data, id, older) {
    for (const turn of data.turns) {
      acknowledge(turn.request_id);
      const unsaved = processes.get(id)?.get(turn.request_id)?.unsaved;
      if (unsaved && pending(turn.status)) {
        turn.status = unsaved.status;
        turn.reason = unsaved.reason;
      }
    }
    if (older) data.turns.push(...current.turns);
    current = data;
    chats = chats.map(chat => chat.id === id ? data.chat : chat);
    options();
    render(older);
    if (!older) {
      el("notice").textContent = notes.get(id) || "";
      edit();
    }
    showConnection(true);
    poll();
  }
  async function history(older = false) {
    const id = selectedConversation, version = ++historyVersion;
    const before = older ? current.turns[0].seq : null;
    if (!older) { invalidate(); controls(); }
    try {
      const data = await post("history", older ? {id,before} : {id});
      if (version !== historyVersion || id !== selectedConversation) return;
      if (older && current.chat.revision !== data.chat.revision) return history();
      applyHistory(data, id, older);
    } catch (error) {
      if (version !== historyVersion || id !== selectedConversation) return;
      showConnection(false);
      if (!storageFault) unavailable(explain(error));
    }
  }
  function updateTurn(turn, data) {
    if (!turn || !pending(turn.status)) return;
    const key = JSON.stringify(["api", selectedConversation, turn.request_id, "assistant"]);
    const row = Array.from(messagesNode.children).find(node => node.dataset.messageKey === key);
    if (!row) return;
    const nearBottom = streamNode.scrollHeight - streamNode.scrollTop - streamNode.clientHeight < 70;
    Object.assign(turn,{status:data.status, reason:data.reason, answer:data.answer,
      reported_model:data.reported_model, usage:data.usage});
    const next = message(turn,false);
    const oldDetails = row.querySelector("details"), details = next.querySelector("details");
    if (oldDetails && details && pending(turn.status)) details.open = oldDetails.open;
    row.replaceWith(next);
    if (oldDetails && details) details.scrollTop = oldDetails.scrollTop;
    if (nearBottom) streamNode.scrollTop = streamNode.scrollHeight;
  }
  async function poll() {
    if (polling || sending) return;
    clearTimeout(pollTimer);
    const turn = inFlight();
    const request_id = turn?.request_id || ownRequests.keys().next().value;
    if (!request_id) return;
    const sent = ownRequests.get(request_id);
    const id = turn ? selectedConversation : sent.id;
    const version = view;
    polling = true;
    try {
      const data = await post("status", {id,request_id});
      acknowledge(request_id);
      if (!processes.has(id)) processes.set(id, new Map());
      const cache = processes.get(id);
      const last = cache.get(request_id);
      // A history row has a turn number instead of the live snapshot counter.
      const fresh = !last || data.seq > last.seq || data.question != null && !pending(data.status);
      if (fresh) {
        cache.set(request_id, {seq:data.seq, process:data.process || last?.process,
          answer:data.status === "completed" ? "" : data.answer || last?.answer,
          unsaved:data.code === "storage" ? data : null});
        if (same(id,version) && inFlight()?.request_id === request_id) updateTurn(inFlight(), data);
      }
      if (fresh && !pending(data.status)) {
        if (ownRequests.delete(request_id)) {
          if (data.usage) total += data.usage.total_tokens;
          else missing = true;
          if (data.code === "model") setModels({});
          if (data.code === "auth") clearConnection();
        }
        if (data.code === "storage") {
          storageFault = true;
          updateCreate();
          if (same(id,version)) {
            historyVersion++;
            if (!current && sent) {
              const fragment = {...sent, request_id, ...data};
              messagesNode.append(message(fragment,true), message(fragment,false));
            }
          }
          invalidate();
          note("结果未能保存。请复制已有文字，检查存储并重启工作台。", id);
        }
        options();
        controls();
        if (same(id,version) && !storageFault) await history();
        else if (active()) edit();
      }
    } catch (error) {
      if (ownRequests.delete(request_id)) missing = true;
      note("上次结果未知，重新发送可能再次计费。请刷新查看历史。", id);
      controls();
      return;
    } finally {
      polling = false;
    }
    if (inFlight() || ownRequests.size) pollTimer = setTimeout(poll, active() ? 200 : 1500);
  }
  async function stop() {
    const id = selectedConversation, version = view, request_id = inFlight()?.request_id;
    if (!request_id || stopping.has(request_id)) return;
    stopping.add(request_id);
    controls();
    try {
      // The turn shows the actual outcome, including when completion beats stop.
      await post("stop", {id,request_id});
    } catch (error) {
      if (same(id,version) && inFlight()?.request_id === request_id) note(explain(error) + " 请查看本次回答状态。");
    } finally {
      stopping.delete(request_id);
      controls();
      poll();
    }
  }

  document.body.classList.add("with-api");
  inputNode.autocomplete = "off";
  for (const name of ["drop","dragover"]) document.addEventListener(name, event => {
    if (active() && event.dataTransfer?.types.includes("Files")) event.preventDefault();
  });
  setStorage("正在读取…");
  setInterval(() => { if (!active()) autoRefresh(); }, 3000);
  function hasOtherDrafts() {
    for (const [id, value] of drafts) if (id !== selectedConversation && value) return true;
    return false;
  }
  // A notification is a read-only navigation request. Never start a draft preview.
  async function locateTurn(id, request, navigating) {
    const original = selectedConversation, generation = view, originalInput = inputNode.value;
    const valid = () => generation === view && selectedConversation === original && navigating() &&
      originalInput === inputNode.value && !sending && !storageFault && chats.some(chat => chat.id === id);
    if (!valid()) return false;
    const data = await post("history", {id});
    if (!valid() || data.chat.id !== id) return false;
    while (!data.turns.some(t => t.request_id === request)) {
      const before = data.turns[0]?.seq;
      if (!data.more || !before) return false;
      const page = await post("history", {id,before});
      if (!valid() || page.chat.id !== id || page.chat.revision !== data.chat.revision ||
          !page.turns.length || page.turns[0].seq >= before) return false;
      data.turns.unshift(...page.turns);
      data.more = page.more;
    }
    if (chats.find(chat => chat.id === id)?.revision > data.chat.revision) return false;
    selectNotice(id);
    if (id !== selectedConversation) return false;
    historyVersion++;
    applyHistory(data, id, false);
    return true;
  }
  function selectNotice(id) {
    if (isApi(id) && (drafts.get(id) || (selectedConversation === id && inputNode.value))) deferredPreviews.add(id);
    select(id);
  }
  // Only the untouched page may choose a conversation. An empty draft
  // alone says nothing about a selection, deletion or ongoing IME edit.
  let startupPending = true, startupRoster, preparing = false;
  const newLabel = el("new").textContent;
  function finishStartup() {
    if (!startupPending) return;
    startupPending = false;
    el("startup").hidden = true;
    messagesNode.hidden = taskPanel.hidden = false;
  }
  function startup(data) {
    if (!startupPending) return;
    if (inputNode.value || selectedConversation !== "default" || sendingHere() ||
        (!data.opening && data.members.length)) return finishStartup();
    if (startupRoster) {
      if (data.opening || data.revision !== startupRoster.revision) finishStartup();
      return;
    }
    // The desktop still needs a connected shared page before it can
    // publish its roster. Suppress only the provisional history.
    messagesNode.hidden = taskPanel.hidden = true;
    el("startup").hidden = false;
  }
  function startupReady() {
    if (!startupPending || startupRoster || !membership || membership.opening) return;
    startupRoster = membership;
    firstText();
  }
  function startupNotice(message) {
    finishStartup();
    el("startup").textContent = message;
    el("startup").hidden = false;
  }
  async function prepareBlank() {
    // A poll may have missed a successful write whose response was lost.
    // Keep the manual entry locked until we have checked the list again.
    preparing = el("new").disabled = true;
    el("new").textContent = "正在准备普通文本对话…";
    try {
      const {chat} = await post("create", {title:""});
      addChat(chat);
      options();
      return chat;
    } catch {
      if (active()) return;
      loaded = false;
      listVersion++;
      await refresh();
      if (!active()) startupNotice(loaded
        ? "启动时未确认空对话是否已创建，请先核对对话列表。"
        : "未能核对对话列表，请在新建普通文本对话时重新检查本地存储。");
    }
  }
  async function firstText() {
    const eligible = () => startupPending && !inputNode.value &&
      selectedConversation === "default" && !sendingHere() && loaded && !storageFault;
    try {
      await refresh();
      if (!eligible()) return;
      const chat = chats[0] || await prepareBlank();
      if (!chat || !eligible()) return;
      const {id} = chat;
      const data = await post("history", {id});
      if (!eligible()) return;
      const latest = chats.find(item => item.id === id);
      if (!latest || data?.chat?.id !== id || data.chat.revision !== latest.revision ||
          !Array.isArray(data.turns)) {
        return startupNotice("普通文本对话已变化，请从列表重新选择。");
      }
      select(id);
      applyHistory(data, id, false);
    } catch {
      if (startupPending) startupNotice("无法读取普通文本对话，请稍后从列表打开。");
    } finally {
      if (preparing) {
        preparing = el("new").disabled = false;
        el("new").textContent = newLabel;
      }
      finishStartup();
    }
  }
  return {startup, startupReady, finishStartup, active, controls, changeDraft, submit, stop, select, refresh, autoRefresh, sharedList, settings, clearDraft, hasOtherDrafts,
    selectNotice, locateTurn, connected:() => !!connection, hasDraft:id => !!drafts.get(id),
    sharedConversation:() => previous, sharedFailed, sharedUnavailable, hasStorage:() => loaded, restoreScroll};
}
const textChat = apiChatEnabled ? installTextChat() : null;
// Settings have their own revision. Message polling must never overwrite edits.
function installModelSettings() {
  const node = id => document.getElementById("model-" + id);
  const dialog = node("dialog");
  const cards = node("cards");
  const rows = new Map();
  const grokNames = new Map([["grok-4.7","grok-4.7-build"], ["grok-4.6","grok-4.6-build"]]);
  const effortNames = {default:"跟随默认", off:"关闭", low:"低", medium:"中", high:"高",
    xhigh:"极高", max:"最高（Max）", ultra:"超强（Ultra）"};
  let settings, conversation, busy, stale;

  function status(message, failed = false) {
    node("status").textContent = message;
    node("status").className = failed ? "failed" : "";
  }

  function edited() {
    for (const [id, row] of rows) {
      const saved = settings.agents[id];
      if (row.model.value !== saved.model || row.effort.value !== saved.effort) return true;
    }
    return false;
  }

  function controls() {
    const dirty = edited();
    const locked = busy || stale;
    node("save").disabled = locked || !dirty;
    node("reload").disabled = node("close").disabled = busy;
    for (const [id, row] of rows) {
      const option = settings.options[id];
      const levels = option.efforts_by_model[row.model.value];
      row.model.disabled = locked || !option.available || !option.models.length;
      row.effort.disabled = locked || !option.available || !levels || (!levels.length && row.effort.value === "default");
      row.restore.disabled = locked || (row.model.value === "default" && row.effort.value === "default");
      row.reset.disabled = locked || dirty || !settings.reset_allowed ||
        !settings.options[id].binding_token || row.resetDone;
    }
  }

  async function request(path, body) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const headers = {"X-Capability-Token":capabilityToken};
      const init = {headers, cache:"no-store", signal:controller.signal, redirect:"error"};
      if (body) {
        headers["Content-Type"] = "application/json";
        init.method = "POST";
        init.body = JSON.stringify(body);
      }
      const response = await fetch(path, init);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "请求失败（HTTP " + response.status + "）");
      return data;
    } finally { clearTimeout(timeout); }
  }

  async function perform(progress, action) {
    busy = true;
    controls();
    status(progress);
    try {
      await action();
    } catch (error) {
      // A lost POST response may already have changed server state. Never retry it automatically.
      stale = true;
      const reason = error.name === "AbortError" ? "请求超时" : error.message;
      status(reason.replace(/。$/, "") + "。请点“刷新可用模型”重新加载核对。", true);
    } finally {
      busy = false;
      controls();
    }
  }

  function modelName(id) {
    if (id === "default") return "跟随默认";
    return id.split("-").map(word => {
      if (word === "gpt") return "GPT";
      if (word === "deepseek") return "DeepSeek";
      return word.charAt(0).toUpperCase() + word.slice(1);
    }).join(" ");
  }

  function choice(container, label) {
    const field = textElement("label", "", label);
    const select = document.createElement("select");
    field.append(select);
    container.append(field);
    return select;
  }

  // Keep a retired saved value visible, but never offer it as a new selection.
  function populate(select, values, selected, label, keepSaved, missingLabel = "已过期") {
    select.replaceChildren();
    const choices = new Set(["default", ...values]);
    const expired = !choices.has(selected);
    for (const value of choices) {
      const item = textElement("option", "", label(value));
      item.value = value;
      select.append(item);
    }
    if (expired && keepSaved) {
      const item = textElement("option", "", label(selected) + "（" + missingLabel + "）");
      item.value = selected;
      item.disabled = true;
      select.append(item);
    }
    select.value = expired && !keepSaved ? "default" : selected;
    return expired;
  }

  function addAgent(id) {
    const name = agentLabel(id);
    const option = settings.options[id];
    const card = textElement("section", "model-card");
    card.setAttribute("aria-label", name);
    const header = textElement("div", "model-row");
    const restore = textElement("button", "model-secondary", "恢复默认");
    const source = "CLI " + option.version + " · " + option.source;
    header.append(textElement("strong", "", name), textElement("span", "", source), restore);
    card.append(header);
    const notice = option.notice || (option.available ? "" : "此版本暂未开放自选。可保留当前设置或恢复默认。");
    if (notice) card.append(textElement("div", option.models.length ? "" : "model-warning", notice));
    const fields = textElement("div", "model-fields");
    const model = choice(fields, "模型");
    const effort = choice(fields, "推理强度");
    const hint = textElement("div", "model-hint");
    hint.setAttribute("aria-live", "polite");
    const levels = () => option.efforts_by_model[model.value] || [];
    const effortName = value => effortNames[value] || value;
    const saved = settings.agents[id];
    const unverified = id === "deepseek-harness" && !option.available;
    const missingLabel = unverified ? "暂不可用" : "已过期";
    const expiredModel = populate(model, option.models, saved.model, modelName, true, missingLabel);
    const expiredEffort = populate(effort, levels(), saved.effort, effortName, true, missingLabel);

    function explain(expired = false) {
      hint.className = expired ? "model-hint model-warning" : "model-hint";
      if (expired) {
        hint.textContent = unverified ? "原选择已保留。客户端可用后，请点“刷新可用模型”重新核对。" :
          "已保存的选择已过期，可保留原值。使用前请重新选择或恢复默认。";
      } else if (option.models.length && !levels().length) {
        hint.textContent = id === "deepseek-harness" && model.value === "default" ?
          "请先选择具体模型，再设置推理强度。" : "此选项仅支持跟随客户端默认强度。";
      } else {
        hint.textContent = "";
      }
    }

    function changed(message) {
      explain();
      controls();
      status(message || (edited() ? "有未保存的修改。保存设置不会清空会话。" : ""));
    }
    explain(expiredModel || expiredEffort);
    model.onchange = () => {
      const previous = effort.value;
      const incompatible = populate(effort, levels(), previous, effortName, false);
      changed(incompatible ? "新模型不支持原强度“" + effortName(previous) +
        "”，已暂选跟随默认。请重新选择或确认后保存。" : "");
    };
    effort.onchange = () => changed();
    restore.onclick = () => {
      model.value = "default";
      populate(effort, levels(), "default", effortName, false);
      changed();
    };
    const last = option.last;
    const summary = last ? "上次请求 " + modelName(last.model) + " · 强度 " + effortName(last.effort) +
      " · 客户端记录的型号 " + (last.observed || "未知") : "本对话暂无可核对的型号记录";
    const info = textElement("div", "model-row");
    const reset = textElement("button", "model-secondary", "开启新上下文");
    const row = {model, effort, restore, reset, resetDone:false};
    rows.set(id, row);
    reset.onclick = () => {
      if (reset.disabled || !window.confirm("要让「" + conversation + "」中的 " + name + " 开启新上下文吗？\n" +
          "仅此 Agent 下次另开客户端会话，不再续接当前会话。不删除页面消息，工作台仍可能引用可见聊天记录。")) return;
      return perform("正在解除原会话绑定…", async () => {
        // Submit the binding shown when this panel loaded. A newer binding needs a new confirmation.
        const result = await request("/api/model-session-reset", {agent_id:id,
          conversation_id:conversation, revision:settings.revision, binding_token:option.binding_token});
        if (!result.ok) throw new Error("无法确认重置结果");
        row.resetDone = true;
        reset.textContent = "下次开启新上下文";
        status(name + " 下次将使用新会话。页面消息已保留。");
      });
    };
    info.append(textElement("span", "", summary), reset);
    card.append(fields, hint, info);
    if (last && last.observed && last.model !== "default" && last.observed !== last.model &&
        !(id === "grok" && grokNames.get(last.model) === last.observed))
      card.append(textElement("div", "model-warning", "上次客户端记录的型号与请求名称不同，请核对。"));
    cards.append(card);
  }

  function load() {
    rows.clear();
    cards.replaceChildren();
    node("parallel").textContent = node("session").textContent = "";
    stale = false;
    conversation = textChat?.sharedConversation() || selectedConversation;
    return perform("正在读取模型设置…", async () => {
      settings = await request("/api/model-settings?conversation_id=" + encodeURIComponent(conversation));
      node("parallel").textContent = settings.parallel_notice || "";
      node("session").textContent = "开启新上下文只影响「" + conversation + "」中所选的 Agent。" +
        (settings.reset_allowed ? "如有修改，请先保存设置。" : "仅在对话空闲且会话由本工作台管理时可用。状态变化后请刷新可用模型。");
      for (const id of ["codex", "deepseek-harness", "grok"]) addAgent(id);
      status("");
    });
  }

  node("save").onclick = () => perform("正在保存设置…", async () => {
    const agents = {};
    for (const [id, row] of rows) agents[id] = {model:row.model.value, effort:row.effort.value};
    const {version, revision} = settings;
    const saved = await request("/api/model-settings", {version, revision, agents});
    Object.assign(settings, saved);
    status("已保存。新任务使用新设置，当前任务保持原设置。");
  });
  node("open").onclick = () => { dialog.showModal(); return load(); };
  const discard = () => !edited() || window.confirm("放弃尚未保存的模型设置吗？");
  node("reload").onclick = () => { if (discard()) return load(); };
  node("close").onclick = () => { if (discard()) dialog.close(); };
  dialog.addEventListener("cancel", event => { if (busy || !discard()) event.preventDefault(); });
  textChat?.settings(dialog, load, () => busy, discard, () => rows.clear());
}
document.addEventListener("DOMContentLoaded", installModelSettings);
// WORKBENCH_STARTUP
updateLocalClock();
refreshAll();
let lastIdleRefresh = 0;
setInterval(function() {
  const now = performance.now();
  if (pendingAgents.size || now - lastIdleRefresh >= 3000) {
    lastIdleRefresh = now;
    refreshAll(true);
  }
}, 500);
setInterval(function() {
  updateLocalClock();
  updateCountdowns();
}, 1000);
document.addEventListener("visibilitychange", function() {
  previewVisibility++;
  if (!document.hidden) {
    updateLocalClock();
    updateCountdowns();
    refreshAll(true);
  }
});
</script>
</body>
</html>"""

PAGE = (PAGE.replace("/*__DELIVERY_STYLES__*/", DELIVERY_STYLES)
            .replace("<!--__DELIVERY_DIALOG__-->", DELIVERY_DIALOG)
            .replace("/*__DELIVERY_SCRIPT__*/", DELIVERY_SCRIPT))
