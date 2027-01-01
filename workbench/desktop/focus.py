"""Reveal one revalidated object in the existing workbench, never a command."""
from contextlib import closing
import json
import secrets
import sqlite3
import threading
import time

from workbench.storage import send_facts
from workbench.storage.web_store import message_run_views, protect_history


def include_reply(messages, connect, event):
    target = int(event["target"])
    if any(m["source"] == "workbench" and m["id"] == target for m in messages):
        return
    # An older completed reply can be outside the standard 500-message window.
    # Read a historical row only, with none of the live run or approval controls.
    with closing(connect(timeout=.25)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        row = db.execute("""SELECT id, conversation_id, sender_id, sender_id AS sender_name,
                recipient_id, recipient_id AS recipient_name, content, created_at, status,
                'workbench' AS source FROM workbench_messages
                WHERE conversation_id=? AND id=? AND status IN ('completed','failed','interrupted')""",
                         (event["conversation"], target)).fetchone()
        if row:
            reply = dict(row)
            for _, _, notice in message_run_views(db, [reply]):
                if notice:
                    reply['file_observation'] = notice
            protect_history(db, [reply])
            send_facts.annotate(db, [reply], event["conversation"])
            messages.insert(0, reply)


def evaluate(window, script):
    """Run on the current WebView, without exposing any host API to its page."""
    from System import Action
    native = window.native
    started = threading.Event()
    jobs = []

    def launch():
        try:
            jobs.append(native.webview.CoreWebView2.ExecuteScriptAsync(script))
        except Exception:
            pass
        finally:
            started.set()

    native.BeginInvoke(Action(launch))
    if started.wait(1) and jobs and jobs[0].Wait(2000):
        return json.loads(str(jobs[0].Result))
    return None


# User intent is checked in the page at the point of switching. All dynamic
# strings are JSON values. No selector, path or piece of script comes from a turn.
_REVEAL = r"""
((event, origin, key, stage, until) => {
  if (location.origin !== origin || location.pathname !== '/' || Date.now() > until) return false;
  const {area, conversation:room, target} = event;
  const docs = () => document.getElementById('desktop-docs')?.contentDocument;
  const blocked = () => sendingHere() || document.querySelector('dialog[open]') ||
    docs()?.querySelector('dialog[open]');
  const draft = () => inputNode.value || textChat?.hasOtherDrafts() || textChat?.connected() ||
    docs()?.getElementById('question')?.value || Array.from(collaborationDrafts.values()).some(Boolean);
  if (blocked()) return 'busy';
  if (!textChat && area !== 'docs' && selectedConversation !== room && inputNode.value) return 'draft';
  const panel = document.querySelector('body > .app')?.inert;
  const selection = panel ? docs()?.defaultView?.desktopSelection?.() : undefined;
  if (stage === 'check') {
    window.__coagentNavigation = {key, room:selectedConversation, panel, selection, state:'checking'};
    return draft() ? 'confirm' : 'ready';
  }
  const nav = window.__coagentNavigation;
  if (nav?.key !== key || nav.room !== selectedConversation ||
      panel !== nav.panel || selection !== nav.selection) return 'cancel';
  if (draft() && stage !== 'confirm') return 'busy';
  nav.state = 'loading';
  const active = () => window.__coagentNavigation === nav && Date.now() <= until + 7000;
  const finish = state => { if (active()) window.__coagentNavigation.state = state; };
  async function locate() {
    const home = document.querySelector('body > .app');
    if (!home) return;
    if (area === 'docs') {
      const open = document.querySelector('[data-desktop-panel=docs]');
      if (!open) return;
      if (!home.inert) open.click();
      for (let i = 0; i < 80 && home.inert && active(); ++i) {
        const frame = docs();
        if (frame?.defaultView?.locateDesktopTurn) {
          const match = await frame.defaultView.locateDesktopTurn(room, target, () => active() && home.inert);
          if (match !== 'loading') return match;
        }
        await new Promise(resolve => setTimeout(resolve,100));
      }
      return;
    }
    if (home.inert) docs()?.querySelector('header a[href="/"]')?.click();
    if (home.inert || blocked()) return;
    if (area === 'api') {
      if (!textChat || !await textChat.locateTurn(room,target,() => active() && !blocked() && !home.inert)) return;
      const id = JSON.stringify(['api',room,target,'assistant']);
      return Array.from(messagesNode.children).find(n => n.dataset.messageKey === id);
    }
    if (room !== selectedConversation) {
      if (!Array.from(conversationNode.options).some(option => option.value === room)) return;
      if (textChat) textChat.selectNotice(room);
      else {
        // Without per-room drafts the composer follows the user to the next
        // room. Keep the original destination until the user clears it.
        if (inputNode.value) return;
        conversationNode.value = room;
        conversationNode.dispatchEvent(new Event('change'));
      }
    }
    if (room !== selectedConversation) return;
    await refreshAll();
    if (!active() || room !== selectedConversation || home.inert) return;
    if (area === 'collab') {
      const card = collaborationCards.get(target)?.card;
      if (card && card.closest('details')) card.closest('details').open = true;
      return card;
    }
    return messageRows.get('workbench:' + target)?.row;
  }
  locate().then(node => {
    if (!active() || !node || !node.isConnected) return finish('missing');
    node.scrollIntoView({block:'center',behavior:'instant'});
    node.animate([{outline:'3px solid #76ccff'},{outline:'3px solid transparent'}],2100);
    finish('ok');
  }).catch(() => finish('missing'));
  return 'loading';
})
"""


def reveal(session, event):
    origin = session.navigation.origin
    def active():
        return (origin and session.navigation.origin == origin and not session.done.is_set()
                and not session.closing.locked() and not session.owner.disconnected.is_set())

    if not active() or not session.owner.notices(event):
        return "missing"
    key = secrets.token_hex(8)

    def execute(stage):
        limit = int(time.time() * 1000) + 1500
        args = ", ".join(json.dumps(v, ensure_ascii=True) for v in (event, origin, key, stage, limit))
        return evaluate(session.window, _REVEAL + "(" + args + ")")

    choice = execute("check")
    if choice not in ("ready", "confirm"):
        return choice
    # Human decisions have no renderer timeout and cannot themselves switch pages.
    if choice == "confirm" and not session.confirm("当前有草稿或临时连接。前往提醒所在位置？取消可留在原处。"):
        return "cancel"
    if not active() or not session.owner.notices(event, pin=True) or not active():
        return "missing"
    status = execute(choice)
    for _ in range(96):
        if status != "loading":
            return status
        if session.done.wait(.1) or not active():
            return "missing"
        status = evaluate(session.window, "window.__coagentNavigation?.key === " + json.dumps(key)
                          + " ? window.__coagentNavigation.state : 'cancel'")
    return "missing"
