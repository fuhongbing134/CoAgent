// Exercise the shipped desktop script and paint check with a tiny offline DOM.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = file => fs.readFileSync(path.resolve(__dirname, '../../workbench', file), 'utf8');
const panels = read('desktop/panels.py');
const install = panels.split('INSTALL = r"""')[1].split('"""')[0];
const draft = panels.split('HAS_DRAFT = r"""')[1].split('"""')[0];
const page = read('web/page.py');
const progress = page.slice(page.indexOf('const previewReceipts ='), page.indexOf('const messageRows ='));

let focus, frames = 0, frame, panel, seen = 0;
const paints = [];
function element() {
  return {
    dataset:{}, style:{}, children:[], events:{}, inert:false,
    setAttribute() {}, append(...nodes) { this.children.push(...nodes); },
    focus() { focus = this; },
    addEventListener(name, fn) { this.events[name] = fn; },
    remove() { this.removed = true; },
    click() {
      let prevented = false;
      this.events.click({preventDefault() { prevented = true; }});
      assert(prevented);
    }
  };
}
const open = element(), home = element(), back = element(), input = element(), question = element();
const create = element(), title = element();
const fields = {'message-input':input, 'api-create':create, 'api-title':title};
home.querySelector = () => open;
const document = {
  visibilityState:'visible', body:{append(node) { panel = node; }},
  querySelector:() => home, querySelectorAll:() => [],
  getElementById:id => id === 'desktop-docs' ? frame : fields[id],
  createElement(tag) {
    const node = element();
    if (tag === 'iframe') { frames++; frame = node; }
    return node;
  }
};
const bounds = () => ({top:1, left:1, bottom:5, right:5});
const painted = {isConnected:true, dataset:{previewSeq:'3',previewRun:'run'},
  getBoundingClientRect:bounds, getClientRects:() => [bounds()]};
const entry = {key:'key', message:{id:1,status:'pending'}, progress:{run_id:'run'},
  row:{querySelectorAll:() => [painted]}};
const sandbox = vm.createContext({
  document, entry, location:{origin:'http://127.0.0.1:8000'}, textChat:null, collaborationDrafts:new Map(),
  streamNode:{closest:() => home.inert ? home : null, getBoundingClientRect:bounds},
  innerHeight:100, innerWidth:100, messageGeneration:0, messageRows:new Map([[entry.key,entry]]),
  requestAnimationFrame:fn => paints.push(fn), setTimeout() {}, clearTimeout() {},
  capabilityToken:'fixture', fetch:async url => {
    assert.equal(url, '/api/progress/seen');
    seen++;
    return {json:async () => ({accepted:true})};
  }
});
function run(code) { return vm.runInContext(code, sandbox); }
run(progress);
run(install);
run(install);
assert.equal(frames, 0);
assert.equal(run(draft), false);
create.open = true;
title.value = '待创建';
assert.equal(run(draft), true);
create.open = false;
assert.equal(run(draft), false);
open.click();
assert(home.inert && !panel.inert);
const first = frame;
first.events.error();
assert(first.removed);
panel.children[1].onclick();
assert(!home.inert && panel.inert);
open.click();
assert.equal(frames, 2);
assert.equal(frame.src, '/docs');
frame.contentDocument = {URL:sandbox.location.origin + '/docs', querySelector:() => back,
  getElementById:() => question};
frame.events.load();
assert.equal(focus, frame);
question.value = 'unsent';
back.click();
assert.equal(focus, open);
assert.equal(run(draft), true);
question.value = '';
assert.equal(run(draft), false);
sandbox.collaborationDrafts.set('previous','old reply');
assert.equal(run(draft), true);
sandbox.collaborationDrafts.set('previous','');
assert.equal(run(draft), false);
sandbox.textChat = {hasOtherDrafts:() => true};
assert.equal(run(draft), true);

// WebView2 can keep reporting visible after WinForms hides its parent.
sandbox.__coagentHidden = true;
run('acknowledgePreview(entry)');
assert.equal(paints.length, 0);
sandbox.__coagentHidden = false;
run('acknowledgePreview(entry)');
sandbox.__coagentHidden = true;
while (paints.length) paints.shift()();
assert.equal(seen, 0);
sandbox.__coagentHidden = false;
// A switch and immediate return must invalidate a receipt queued before covering.
run('acknowledgePreview(entry)');
assert.equal(paints.length, 1);
open.click();
back.click();
while (paints.length) paints.shift()();
assert.equal(seen, 0);
open.click();
run('acknowledgePreview(entry)');
assert.equal(paints.length, 0);
back.click();
run('acknowledgePreview(entry)');
while (paints.length) paints.shift()();
assert.equal(seen, 1);
assert.equal(frames, 2);
open.click();
frame.contentDocument = null;
frame.events.load();
assert.equal(panel.children[1].hidden, false);
panel.children[1].onclick();
assert(!home.inert && panel.inert);
console.log('PASS desktop panels: lazy load, failure, return, reuse, draft, hidden and stale receipts');
