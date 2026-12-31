"""Run only in the verified desktop home document. Never serialize drafts."""

INSTALL = r"""
(() => {
  const home = document.querySelector('body > .app');
  const open = home?.querySelector('.subtitle a[href="/docs"]');
  if (!open || open.dataset.desktopPanel) return;
  open.dataset.desktopPanel = 'docs';
  let panel, frame, back, timer, hint, ready = false;
  function show(docs) {
    if (home.inert === docs) return;
    home.inert = docs;
    panel.inert = !docs;
    home.style.visibility = docs ? 'hidden' : '';
    panel.style.visibility = docs ? 'visible' : 'hidden';
    // Pending paint receipts are stale even after an immediate round trip.
    previewVisibility++;
    const target = !docs ? open : ready ? frame : back;
    target.focus({preventScroll:true});
  }

  function load() {
    const view = document.createElement('iframe');
    frame = view;
    view.id = 'desktop-docs';
    view.title = '资料问答';
    view.style.cssText = 'display:block;width:100%;height:100%;border:0;visibility:hidden';
    const failed = () => {
      if (frame !== view) return;
      ready = false;
      hint.hidden = back.hidden = false;
      clearTimeout(timer);
      view.remove();
      frame = null;
      hint.textContent = '资料问答未能打开。请返回工作台，稍后再试。';
    };
    view.addEventListener('error', failed);
    view.addEventListener('load', () => {
      if (frame !== view) return;
      const doc = view.contentDocument;
      const link = doc?.querySelector('header a[href="/"]');
      if (!link || doc.URL !== location.origin + '/docs' || !doc.getElementById('question')) {
        failed();
        return;
      }
      clearTimeout(timer);
      link.addEventListener('click', event => {
        event.preventDefault();
        show(false);
      });
      ready = true;
      hint.hidden = back.hidden = true;
      view.style.visibility = '';
      if (!panel.inert) view.focus({preventScroll:true});
    });
    hint.textContent = '正在打开资料问答…';
    timer = setTimeout(() => {
      hint.textContent = '资料仍在加载，可以先返回工作台。';
    }, 8000);
    view.src = '/docs';
    panel.append(view);
  }

  open.addEventListener('click', event => {
    event.preventDefault();
    if (!panel) {
      panel = document.createElement('div');
      panel.setAttribute('role', 'region');
      panel.setAttribute('aria-label', '资料问答');
      panel.style.cssText = 'position:fixed;inset:0;z-index:10;background:#101317';
      hint = document.createElement('p');
      hint.setAttribute('role', 'status');
      hint.style.cssText = 'margin:30px';
      back = document.createElement('button');
      back.type = 'button';
      back.textContent = '返回共享对话';
      back.style.cssText = 'margin-left:30px;color:#10151d;background:#b4caf0;border:0;border-radius:8px;padding:10px 16px';
      back.onclick = () => show(false);
      panel.append(hint, back);
      document.body.append(panel);
    }
    if (!frame) load();
    show(true);
  });
})()
"""

HAS_DRAFT = r"""
(() => {
  if (!document.querySelector('body > .app')) return null;
  const docs = document.getElementById('desktop-docs')?.contentDocument;
  return Boolean(document.getElementById('message-input')?.value ||
    (document.getElementById('api-create')?.open && document.getElementById('api-title')?.value) ||
    docs?.getElementById('question')?.value ||
    Array.from(document.querySelectorAll('#collaboration-tasks textarea')).some(node => node.value) ||
    Array.from(collaborationDrafts.values()).some(Boolean) ||
    (typeof hasUnsentShared === 'function' && hasUnsentShared()) || textChat?.hasOtherDrafts());
})()
"""
