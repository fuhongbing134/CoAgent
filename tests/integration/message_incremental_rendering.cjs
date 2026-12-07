const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');

async function main() {
  const source = fs.readFileSync(path.join(__dirname, '../../workbench/web/page.py'), 'utf8');
  const html = source.split('"""')[1].replace('refreshAll();\nlet lastIdleRefresh', 'let lastIdleRefresh');
  const browser = await chromium.launch({executablePath:process.env.COAGENT_BROWSER_EXECUTABLE});
  try {
    const page = await browser.newPage({viewport:{width:1050,height:620}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('http://fixture.test/', route => route.fulfill({contentType:'text/html',body:html}));
    await page.clock.install();
    await page.goto('http://fixture.test/');
    await page.evaluate(async () => {
      const counts = {seen:0, stop:[], messages:0, errors:[]};
      const timestamps = [];
      let mock = [], rejectSeen = false, failMessages = false, held, onHold;
      const response = (data, status=200) => ({ok:status < 400, status, json:async () => data});
      window.fetch = async (url, options) => {
        if (url.startsWith('/api/messages?')) {
          counts.messages++;
          timestamps.push(performance.now());
          const captured = mock;
          if (onHold) {
            const notify = onHold;
            onHold = null;
            await new Promise(resolve => { held = resolve; notify(); });
          }
          if (failMessages) return response({},500);
          return response({messages:captured});
        }
        if (url === '/api/progress/seen') {
          counts.seen++;
          return response({accepted:!rejectSeen});
        }
        if (url === '/api/stop') {
          counts.stop.push(JSON.parse(options.body));
          return response({stopped:1});
        }
        const key = url.split('/')[2].split('?')[0];
        return response(key === 'agents' ? {agents:[]} :
          key === 'conversations' ? {conversations:['default','other'].map(conversation_id => ({conversation_id}))} :
          key === 'runs' ? {runs:[]} : {tasks:[]});
      };
      const m = (id, content, extra={}) => ({
        id, content, source:'workbench', sender_id:'codex', recipient_id:'user',
        created_at:'2026-12-07T00:00:00Z', status:'completed', ...extra
      });
      const pending = (agent, events, extra={}) => m(10,'',{status:'pending',sender_id:agent,
        execution_progress:{run_id:'run-'+agent,agent_id:agent,events,dropped:0,...extra}});
      const e = (seq,text) => ({seq,text});
      const check = (ok, label) => { if (!ok) throw new Error(label); };
      const row = key => messagesNode.querySelector('[data-message-key="'+key+'"]');
      const body = (id) => row('workbench:'+id).querySelector('[data-part=body]').firstChild;
      const select = (a,ao,b,bo) => getSelection().setBaseAndExtent(a,ao,b,bo);
      const selection = () => getSelection().toString();
      const a = m(1,'alpha one'), b = m(2,'beta two');
      const bridge = m(1,'legacy',{source:'bridge'});
      renderMessages([bridge,a,b]);
      const initial = row('workbench:1');
      const observer = new MutationObserver(() => {});
      observer.observe(messagesNode,{subtree:true,attributes:true,childList:true,characterData:true});
      renderMessages([bridge,a,b]);
      check(observer.takeRecords().length === 0,'A2 equal snapshot mutated DOM');
      renderMessages([bridge,a,b,m(3,'added')]);
      check(row('workbench:1') === initial && row('bridge:1'),'A2 identities');
      renderMessages([bridge,{...a,content:'recovered',status:'failed',recovery_available:true},
        {...b,status:'cancelled'}]);
      check(row('workbench:1') === initial && row('workbench:1').querySelector('.content.failed')
        .textContent.endsWith('recovered') && row('workbench:2').querySelector('.content.cancelled'),
        'A2 recovery, failed and cancelled content');
      renderMessages([bridge,m(4,'insert'),a,b]);
      check(Array.from(messagesNode.children,node=>node.dataset.messageKey).join() === 'bridge:1,workbench:4,workbench:1,workbench:2','A3 order and eviction');
      try { renderMessages([a,a]); throw new Error('accepted duplicate'); }
      catch (error) { check(error.message.startsWith('Duplicate') && row('workbench:1') === initial,'A3 duplicate'); }
      mock = [a]; failMessages = true;
      await refreshAll();
      check(errorNode.style.display === 'block' && row('workbench:1') === initial,'A3 failed fetch');
      failMessages = false;
      await refreshAll();
      check(errorNode.style.display === 'none' && messagesNode.children.length === 1,'A3 recovery');
      renderMessages([a,b]);
      select(body(2),4,body(1),6);
      const cross = selection();
      renderMessages([m(1,'prefix alpha one'),b,m(3,'irrelevant')]);
      check(selection() === cross && getSelection().anchorNode === body(2),'A4 backward cross-message selection');
      renderMessages([m(1,'prefix alpha one'),m(2,'beta two suffix')]);
      check(selection() === cross,'A4 equivalent range after update');
      renderMessages([b]);
      check(!selection(),'A4 removed endpoint');
      const preview = () => messagesNode.querySelector('.execution-preview').firstChild;
      renderMessages([pending('codex',[e(1,'first')])]);
      select(preview(),0,preview(),5);
      renderMessages([pending('codex',[e(1,'first'),e(2,'second')])]);
      check(selection() === 'first','A4 true append');
      check(preview().data === 'first\nsecond','A2 same-status progress growth displays next snapshot');
      renderMessages([pending('codex',[e(2,'second')],{dropped:1})]);
      check(!selection(),'A4 truncated window');
      renderMessages([pending('grok',[e(1,'first')])]);
      select(preview(),0,preview(),5);
      renderMessages([pending('grok',[e(1,'first'),e(2,'first replacement')])]);
      check(!selection(),'A4 last event replacement with same prefix');
      const terminal = {...pending('codex',[e(1,'first')]),status:'completed',content:'done\n'+String.fromCharCode(96).repeat(3)+'agent-collaboration'};
      renderMessages([terminal]);
      const details = messagesNode.querySelectorAll('details');
      check(details.length === 2 && !details[1].open,'A4 terminal defaults');
      details[0].open = true; details[1].open = true;
      details[1].firstElementChild.focus();
      renderMessages([{...terminal,execution_progress:{...terminal.execution_progress,events:[e(1,'first'),e(2,'new')]}}]);
      check(details[0].open && details[1].open && document.activeElement === details[1].firstElementChild,'A4 expansion and focus');
      const many = Array.from({length:40},(_,i)=>m(100+i,'line\n'.repeat(6)));
      renderMessages(many);
      const getOffset = node => node.getBoundingClientRect().top-streamNode.getBoundingClientRect().top;
      const kept = row('workbench:110');
      streamNode.scrollTop += getOffset(kept) + 3;
      const offset = getOffset(kept);
      renderMessages([m(99,'new before\n'.repeat(7)),...many]);
      check(Math.abs(getOffset(kept)-offset) <= 1,'A5 historical offset');
      renderMessages(many.filter(item=>item.id!==110));
      check(Math.abs(getOffset(row('workbench:111'))) <= 1,'A5 successor fallback');
      const priorOnly = [m(90,'earlier'),many[0],m(91,'new tail\n'.repeat(70))];
      renderMessages(priorOnly);
      check(Math.abs(getOffset(row('workbench:100'))) <= 1,'A5 predecessor fallback');
      renderMessages([m(92,'unrelated\n'.repeat(70))]);
      check(streamNode.scrollTop === 0,'A5 no surviving anchor falls back to top');
      // Grow the last card while it is already visible near the bottom.
      streamNode.scrollTop = streamNode.scrollHeight;
      renderMessages([...many,pending('codex',[e(1,'tail')])]);
      renderMessages([...many,pending('codex',[e(1,'tail'),e(2,'growth\n'.repeat(20))])]);
      check(streamNode.scrollHeight-streamNode.clientHeight-streamNode.scrollTop <= 1,'A5 follows tail');
      const fixture = pending('codex',[e(101,'receipt')]);
      renderMessages([fixture]);
      const stop = messagesNode.querySelector('.message-stop');
      mock = [fixture];
      stop.click();
      for (let i=0; stop.disabled && i<100; i++) {
        await new Promise(resolve => {
          const {port1, port2} = new MessageChannel();
          port1.onmessage = () => { port1.close(); port2.close(); resolve(); };
          port2.postMessage(null);
        });
      }
      check(!stop.disabled,'A6 stop completes');
      check(counts.stop.length === 1 && JSON.stringify(counts.stop[0]) === '{"message_id":10}','A6 valid stop payload');
      mock = [terminal]; renderMessages(mock); stop.click();
      check(counts.stop.length === 1,'A6 ended button');
      mock = [m(5,'old A')];
      const started = new Promise(resolve => { onHold = resolve; });
      const old = refreshAll();
      await started;
      check(held,'A3 old request held');
      const slowCount = counts.messages;
      check(refreshAll(true) === old && refreshAll(true) === old && counts.messages === slowCount,
        'A1 slow periodic refresh coalesces');
      const trans = new MutationObserver(records => {
        if (records.some(record=>Array.from(record.addedNodes).some(node=>node.textContent.includes('old A'))))
          counts.errors.push('old A painted');
      });
      trans.observe(messagesNode,{subtree:true,childList:true});
      conversationNode.value = 'other'; conversationNode.dispatchEvent(new Event('change'));
      check(!messagesNode.children.length,'A3 immediate switch clear');
      stop.click();
      check(counts.stop.length === 1,'A6 old conversation stop ignored');
      conversationNode.value = 'default'; conversationNode.dispatchEvent(new Event('change'));
      mock = [m(6,'new A')];
      held();
      await old;
      check(!counts.errors.length && row('workbench:6'),'A3 A-B-A delayed reply');
      window.req006 = {counts,timestamps,fixture,many,setMock:value=>{mock=value;},reject:value=>{rejectSeen=value;}};

    });
    // Drive the production interval and two-frame receipts with a controlled clock.
    const before = await page.evaluate(() => req006.counts.messages);
    await page.clock.runFor(3500);
    const idle = await page.evaluate(() => req006.counts.messages);
    assert.equal(idle-before,1,'A1 idle cadence');
    await page.evaluate(() => {
      req006.reject(true);
      req006.setMock([req006.fixture]);
      Object.defineProperty(document,'visibilityState',{configurable:true,value:'hidden'});
      return refreshAll();
    });
    const seen = await page.evaluate(() => req006.counts.seen);
    await page.clock.runFor(1000);
    assert.equal(await page.evaluate(()=>req006.counts.seen),seen,'A6 hidden preview');
    const busy = await page.evaluate(()=>req006.counts.messages);
    await page.evaluate(() => {
      Object.defineProperty(document,'visibilityState',{configurable:true,value:'visible'});
      document.dispatchEvent(new Event('visibilitychange'));
      return refreshPromise;
    });
    assert.equal(await page.evaluate(()=>req006.counts.messages),busy+1,'A1 foreground refresh');
    await page.clock.runFor(120);
    assert.equal(await page.evaluate(()=>req006.counts.seen),seen+1,'A6 rejected receipt');
    await page.evaluate(()=>req006.reject(false));
    await page.clock.runFor(1100);
    assert.equal(await page.evaluate(()=>req006.counts.seen),seen+2,'A6 equivalent snapshot retries once');
    const busyTimes = await page.evaluate(()=>req006.timestamps.slice(-2));
    assert.equal(busyTimes[1]-busyTimes[0],500,'A1 busy cadence');
    await page.evaluate(async () => {
      const offscreen = {...req006.fixture,execution_progress:{
        ...req006.fixture.execution_progress,run_id:'offscreen'
      }};
      req006.setMock([...req006.many,offscreen]);
      await refreshAll();
      streamNode.scrollTop = 0;
    });
    await page.clock.runFor(80);
    assert.equal(await page.evaluate(()=>req006.counts.seen),seen+2,'A6 out-of-view preview');
    await page.evaluate(()=>{streamNode.scrollTop=streamNode.scrollHeight;});
    await page.clock.runFor(550);
    assert.equal(await page.evaluate(()=>req006.counts.seen),seen+3,'A6 equivalent visible preview acknowledges');
    assert.deepEqual(errors,[]);
    await page.evaluate(() => {
      window.benchmarkSample = Array.from({length:500}, (_, i) => ({
        source:'workbench', id:i, content:'fixture '+i, status:'completed',
        sender_id:'codex', recipient_id:'user'
      }));
      renderMessages(benchmarkSample);
    });
    const start = process.hrtime.bigint();
    const mutations = await page.evaluate(() => {
      const observer = new MutationObserver(() => {});
      observer.observe(messagesNode,{subtree:true,attributes:true,childList:true,characterData:true});
      for (let i=0;i<20;i++) renderMessages(benchmarkSample.map(item=>({...item})));
      return observer.takeRecords().length;
    });
    assert.equal(mutations,0,'A2 500-row equal snapshot mutations');
    const elapsedMs = Number(process.hrtime.bigint()-start)/1e6;
    console.log(JSON.stringify({result:'A1–A6 fixture passed',browser:browser.version(),samples:20,rows:500,mutations,elapsedMs}));
  } finally {
    await browser.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
