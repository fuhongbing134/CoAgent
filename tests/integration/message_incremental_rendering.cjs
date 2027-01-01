const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');

async function main() {
  const source = fs.readFileSync(path.join(__dirname, '../../workbench/web/page.py'), 'utf8').replace(/\r\n/g, '\n');
  const html = source.split('"""')[1].replace('refreshAll();\nlet lastIdleRefresh', 'let lastIdleRefresh');
  const browser = await chromium.launch({executablePath:process.env.COAGENT_BROWSER_EXECUTABLE});
  try {
    const page = await browser.newPage({viewport:{width:1050,height:620}});
    const errors = [];
    const externalRequests = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('https://fixture-assets.test/**', route => {
      externalRequests.push(route.request().url());
      return route.abort();
    });
    await page.route('http://fixture.test/', route => route.fulfill({contentType:'text/html',body:html}));
    // Keep the periodic 500 ms tick outside the two-frame receipt assertion
    // even on a slow CI host. Only runFor should advance the fixture clock.
    await page.clock.install({time:new Date('2026-12-07T00:00:00Z')});
    await page.clock.pauseAt(new Date('2026-12-07T00:00:30Z'));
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
          return response({messages:captured,stop_supported:true});
        }
        if (url === '/api/progress/seen') {
          counts.seen++;
          return response({accepted:!rejectSeen});
        }
        if (url === '/api/stop') {
          if (options.headers["X-Stop-Proof"] !== "single-proof" ||
              options.headers["X-Capability-Token"] !== capabilityToken || !options.headers["X-Stop-View"])
            throw Error("missing stop authorization");
          counts.stop.push(JSON.parse(options.body));
          return response({stopped:1});
        }
        const key = url.split('/')[2].split('?')[0];
        return response(key === 'agents' ? {agents:[]} :
          key === 'conversations' ? {conversations:['default','other'].map(conversation_id => ({conversation_id}))} :
          {tasks:[],stop_supported:true});
      };
      const m = (id, content, extra={}) => ({
        id, content, source:'workbench', sender_id:'codex', recipient_id:'user',
        created_at:'2026-12-07T00:00:00Z', status:'completed', ...extra
      });
      const pending = (agent, events, extra={}) => m(10,'',{status:'pending',sender_id:agent,
        execution_progress:{run_id:'run-'+agent,agent_id:agent,
          events:events.map(event => ({lane:'legacy',display_mode:agent === 'grok' ? 'replace' : 'append',...event})),
          dropped:0,...extra}});
      const e = (seq,text) => ({seq,text});
      const typed = (seq,lane,text,kind) => ({seq,lane,text,display_mode:'replace',content_kind:kind});
      const check = (ok, label) => { if (!ok) throw new Error(label); };
      const row = key => messagesNode.querySelector('[data-message-key="'+key+'"]');
      const senderLabel = key => row(key).querySelector('.meta > span').textContent;
      const observed = text => renderMessages([m(502, '工作台 · 已修改 1 次', {file_observation:text})]);
      observed('未调用文件工具');
      const ordinary = row('workbench:502');
      const originalBody = ordinary.querySelector('[data-part="body"]');
      check(ordinary.querySelector('.meta .file-observation').textContent === '工作台 · 未调用文件工具',
        'a model claim cannot replace or create the host observation');
      observed('已读取 1 次，未记录写入');
      observed('已读取 1 次，未记录写入');
      check(ordinary.querySelectorAll('.file-observation').length === 1 &&
        ordinary.querySelector('.file-observation').textContent === '工作台 · 已读取 1 次，未记录写入' &&
        ordinary.querySelector('[data-part="body"]') === originalBody, 'receipt changes update only the header');
      observed(undefined);
      check(!ordinary.querySelector('.file-observation') && originalBody.textContent.includes('已修改'),
        'no receipt on an old message, even when the body imitates a host statement');
      const userMessage = m(500, 'User message', {
        sender_id:'user', sender_name:'You', recipient_id:'codex', recipient_name:'Codex'
      });
      const agentMessage = m(501, 'Agent reply', {sender_name:'Codex', recipient_name:'You'});
      const process = typed(201,'process','检查中的文字','reasoning');
      const answer = typed(202,'answer_preview','候选结论','assistant_text');
      renderMessages([pending('future-agent',[process,answer])]);
      const typedRow = row('workbench:10');
      check(typedRow.querySelector('[data-part="process"] strong').textContent === '过程 · future-agent',
        'process heading identifies the agent without implying a result state');
      check(typedRow.querySelector('[data-part="process"]').textContent.includes('检查中的文字') &&
        !typedRow.querySelector('[data-part="process"]').textContent.includes('候选结论'), 'typed process lane stays separate');
      check(typedRow.querySelector('[data-part="body"]').textContent.includes('候选结论') &&
        !typedRow.querySelector('[data-part="body"]').textContent.includes('检查中的文字'), 'typed answer preview is explicit and separate');
      check(typedRow.querySelector('[data-preview-lane="process"]').dataset.previewSeq === '201' &&
        typedRow.querySelector('[data-preview-lane="answer_preview"]').dataset.previewSeq === '202', 'typed receipts bind the rendered lane sequence');
      renderMessages([pending('future-agent',[process,typed(203,'answer_preview','新的候选','assistant_text')])]);
      check(!typedRow.querySelector('[data-part="body"]').textContent.includes('候选结论'), 'typed snapshots replace rather than concatenate');
      renderMessages([{...pending('future-agent',[process,answer]),status:'completed',content:'# 正式结果'}]);
      check(typedRow.querySelector('h1').textContent === '正式结果' &&
        !typedRow.querySelector('[data-preview-lane="answer_preview"]') &&
        !typedRow.querySelector('details[data-part="process"]').open, 'typed completion uses canonical and folds process');
      check(typedRow.querySelector('[data-part="process"] summary').textContent === '过程 · future-agent',
        'folded heading does not suggest the completed answer is pending');
      const task = pending('future-agent', [process], {task_id:'review-1'});
      check(buildMessageRow(task, task.execution_progress).querySelector('[data-part="process"] strong').textContent
        === '过程 · review-1', 'task name still takes precedence');
      renderMessages([pending('future-agent',[typed(204,'process','','reasoning')])]);
      check(!typedRow.querySelector('[data-part="process"]') &&
        typedRow.querySelector('[data-part="body"]').textContent.includes('等待'), 'empty replacement clears abandoned process and waits');
      const bridgeMessage = m(502, 'Bridge history', {source:'bridge', sender_id:'grok'});
      renderMessages([userMessage, agentMessage, bridgeMessage]);
      check(senderLabel('workbench:500') === 'user', 'user header shows the literal user');
      check(senderLabel('workbench:501') === 'Codex', 'agent header shows only its display name');
      check(senderLabel('bridge:502') === 'grok', 'bridge history header falls back to sender ID');
      renderMessages([userMessage, {...agentMessage, sender_name:'Codex Updated'}, bridgeMessage]);
      check(senderLabel('workbench:501') === 'Codex Updated', 'agent header updates on refresh');
      renderMessages([]);
      const body = (id) => row('workbench:'+id).querySelector('[data-part=body]').firstChild;
      const select = (a,ao,b,bo) => getSelection().setBaseAndExtent(a,ao,b,bo);
      const selection = () => getSelection().toString();
      const fence = '\x60'.repeat(3);
      const code = '\t npm test  \r\n';
      const example = fence + 'agent-collaboration\n{"protocol_version":1,"example":true}\n' + fence;
      const protocol = fence + 'agent-collaboration\n{"protocol_version":1}\n' + fence + '\n@Grok\n';
      const replyBody = content => buildMessageRow(m(35, content)).querySelector('[data-part=body]');
      check(replyBody(':warning: 操作失败').textContent === '⚠️ 操作失败',
        'plain shortcode reply transforms without needing another Markdown element');
      check(replyBody('\\*literal\\* \\_under\\_ \\\\').textContent === '*literal* _under_ \\',
        'plain escaped punctuation transforms without needing another Markdown element');
      check(replyBody(':not-a-code:').textContent === ':not-a-code:', 'unknown shortcode stays literal');
      const shortcodeProtocol = fence + 'agent-collaboration\n{"protocol_version":1,"note":":warning:"}\n' + fence;
      const shortcodeCode = ':warning:  \r\n';
      const shortcodeRow = buildMessageRow(m(35, ':warning: :not-a-code: \x60:warning:\x60\n' +
        fence + 'text\r\n' + shortcodeCode + fence + '\n' +
        '[artifact](https://fixture-assets.test/:warning:)\n' + shortcodeProtocol));
      const shortcodeBody = shortcodeRow.querySelector('[data-part=body]');
      check(shortcodeBody.textContent.startsWith('⚠️ :not-a-code: :warning:') &&
        shortcodeBody.querySelector('code').textContent === ':warning:' &&
        shortcodeBody.querySelector('pre code').textContent === shortcodeCode &&
        shortcodeBody.querySelector('a').href === 'https://fixture-assets.test/:warning:' &&
        shortcodeRow.querySelector('[data-part=protocol] pre').textContent === shortcodeProtocol,
      'shortcodes leave unknown text, inline and fenced code, URL destinations and protocol unchanged');
      for (const [label, target, expected] of [
        ['nested', 'https://fixture-assets.test/a_(b(c))?value=(x(y))&plain=1',
          'https://fixture-assets.test/a_(b(c))?value=(x(y))&plain=1'],
        ['escaped', 'https://fixture-assets.test/a_\\(b\\)?q=\\(c\\)',
          'https://fixture-assets.test/a_(b)?q=(c)'],
      ]) {
        const linked = replyBody('[' + label + '](' + target + ')');
        check(linked.querySelectorAll('a').length === 1 && linked.textContent === label &&
          linked.querySelector('a').textContent === label && linked.querySelector('a').href === expected,
        'explicit HTTP link keeps its complete balanced destination: ' + label);
      }
      const adjacentLinks = replyBody('[first](https://fixture-assets.test/a_(b)) ' +
        '[second](https://fixture-assets.test/c_(d)) ' +
        '![diagram](https://fixture-assets.test/image_(v2).png?q=(large))');
      check(adjacentLinks.querySelectorAll('a').length === 3 && !adjacentLinks.querySelector('img') &&
        [...adjacentLinks.querySelectorAll('a')].map(anchor => anchor.href).join('\n') === [
          'https://fixture-assets.test/a_(b)', 'https://fixture-assets.test/c_(d)',
          'https://fixture-assets.test/image_(v2).png?q=(large)',
        ].join('\n') && adjacentLinks.querySelectorAll('a')[0].textContent === 'first' &&
        adjacentLinks.querySelectorAll('a')[1].textContent === 'second' &&
        adjacentLinks.textContent.includes('diagram'),
      'adjacent balanced links and image external link keep independent complete destinations');
      for (const literal of [
        '[unclosed](https://fixture-assets.test/a_(b)',
        '[unclosed](https://fixture-assets.test/a_(b(c))',
        '[unclosed](https://fixture-assets.test/a_(b\nFollowing ordinary text stays visible.',
        '[blocked](javascript:alert(1))',
        '[blocked](data:text/html,(example))',
      ]) {
        const unchanged = replyBody(literal);
        check(!unchanged.querySelector('a') && unchanged.textContent === literal,
          'unclosed or forbidden link stays completely literal: ' + literal);
      }
      const htmlLiteral = '<img src="https://fixture-assets.test/html.png">';
      const imageLiteral = '![image](https://fixture-assets.test/markdown.png)';
      const forbidden = '[blocked](data:text/plain,test) [relative](/result) [disabled](javascript:void(0)) ![blocked](data:image/png;base64,test)';
      const markdown = '## Result\n1. Check \x60logs/a.txt\x60\n- Retry\n' + fence + 'bash\r\n' + code +
        fence + '\n[artifact](https://fixture-assets.test/result)\n' + htmlLiteral + '\n' +
        imageLiteral + '\n' + forbidden + '\n:warning: :not-a-code: \x60:warning:\x60\n' + example + '\nAfter example\n\n';
      const broken = '  ## Original\n' + fence + 'bash\ncommand\nStill visible  \n';
      const rich = m(31, markdown + protocol);
      const brokenReply = m(32, broken);
      renderMessages([rich,brokenReply,m(33,markdown,{sender_id:'user'})]);
      const richBody = row('workbench:31').querySelector('[data-part=body]');
      const folded = row('workbench:31').querySelector('[data-part=protocol]');
      check(richBody.querySelector('h2').textContent === 'Result' &&
        richBody.querySelector('ol li code').textContent === 'logs/a.txt' &&
        richBody.querySelector('ul li').textContent === 'Retry','Markdown headings, list types and inline code');
      check(richBody.querySelector('a').href === 'https://fixture-assets.test/result' &&
        richBody.querySelectorAll('a').length === 2 && !richBody.querySelector('img') &&
        richBody.querySelectorAll('a')[1].href === 'https://fixture-assets.test/markdown.png' &&
        [htmlLiteral,'image ',forbidden,'⚠️ :not-a-code: :warning:'].every(value => richBody.textContent.includes(value)),
      'Markdown literal HTML, image links, forbidden links and shortcodes');
      check(!folded.open && folded.querySelector('pre').textContent === protocol &&
        richBody.querySelectorAll('pre')[1].textContent.includes('"example":true') &&
        richBody.textContent.includes('After example'),'Markdown protocol and its in-body example');
      check(body(32).data === broken && body(33).data === markdown,'plain fallback and user isolation');
      const invalidTail = fence + 'agent-collaboration\ninvalid json\n' + fence;
      const invalidRow = buildMessageRow(m(34, invalidTail));
      check(!invalidRow.querySelector('[data-part=protocol]') && invalidRow.querySelector('pre').textContent === 'invalid json\n',
        'invalid protocol remains a code block');
      const extendedTail = buildMessageRow(m(34, protocol + 'ordinary follow-up'));
      check(!extendedTail.querySelector('[data-part=protocol]') &&
        extendedTail.querySelector('[data-part=body]').textContent.includes('ordinary follow-up'),
      'protocol followed by ordinary text remains in the body');
      const cannotRender = document.createElement;
      try {
        document.createElement = function (tag) {
          if (tag === "h2") throw new Error("fixture construction failure");
          return cannotRender.call(this,tag);
        };
        const failed = buildMessageRow(rich);
        check(failed.querySelector('[data-part=body]').textContent === markdown &&
          failed.querySelector('[data-part=protocol] pre').textContent === protocol,'complete body fallback with a protocol');
      } finally {
        document.createElement = cannotRender;
      }
      let copied;
      Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async value => { copied = value; }}});
      richBody.querySelector('.reply-code button').click();
      await Promise.resolve();
      delete navigator.clipboard;
      check(copied === code && richBody.querySelector('pre code').textContent === code,'exact fenced code clipboard input');
      const linkText = richBody.querySelector('a').firstChild;
      const inlineText = richBody.querySelector('li code').firstChild;
      select(linkText,5,inlineText,2);
      const richText = selection();
      const richObserver = new MutationObserver(() => {});
      richObserver.observe(messagesNode,{subtree:true,attributes:true,childList:true,characterData:true});
      renderMessages([rich,brokenReply,m(33,markdown,{sender_id:'user'})]);
      check(richObserver.takeRecords().length === 0,'equivalent Markdown snapshot leaves DOM alone');
      richObserver.disconnect();
      renderMessages([rich,m(32,broken + 'updated')]);
      check(richText && selection() === richText && getSelection().anchorNode === linkText &&
        getSelection().focusNode === inlineText,'backward cross-node Markdown selection survives unrelated update');
      renderMessages([m(31,'## Replaced')]);
      check(getSelection().rangeCount === 0,'replaced Markdown selection clears');
      renderMessages([pending('codex',[e(1,'## Preview')])]);
      const transition = row('workbench:10');
      const rawPreview = transition.querySelector('.execution-preview').firstChild;
      check(rawPreview.data === '## Preview','Markdown syntax remains literal in the running preview');
      select(rawPreview,0,rawPreview,4);
      renderMessages([m(10,'## Completed')]);
      check(row('workbench:10') === transition && transition.querySelector('h2').textContent === 'Completed' &&
        !selection(),'completion renders Markdown and clears the obsolete preview selection');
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
      const terminal = {...pending('codex',[e(1,'first')]),status:'completed',content:'done\n'+protocol};
      renderMessages([terminal]);
      const details = messagesNode.querySelectorAll('details');
      check(details.length === 2 && !details[1].open,'A4 terminal defaults');
      details[0].open = true; details[1].open = true;
      details[1].firstElementChild.focus();
      renderMessages([{...terminal,execution_progress:{...terminal.execution_progress,events:[e(1,'first'),e(2,'new')]}}]);
      check(details[0].open && details[1].open && document.activeElement === details[1].firstElementChild,'A4 expansion and focus');
      const many = Array.from({length:40},(_,i)=>m(100+i,'## Reply\n'+'line\n'.repeat(6)));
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
      const fixture = {...pending('codex',[e(101,'receipt')]), conversation_id:'default',
        stop_control:{kind:'answer',proof:'single-proof'}};
      renderMessages([fixture]);
      const stop = messagesNode.querySelector('.message-stop');
      mock = [fixture];
      stop.click();
      for (let i=0; counts.stop.length===0 && i<100; i++) {
        await new Promise(resolve => {
          const {port1, port2} = new MessageChannel();
          port1.onmessage = () => { port1.close(); port2.close(); resolve(); };
          port2.postMessage(null);
        });
      }
      await refreshAll();
      stop.click();
      check(stop.disabled,'A6 duplicate blocked while still pending');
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
    assert.deepEqual(externalRequests,[],'rendering does not load external resources');
    const elapsedMs = Number(process.hrtime.bigint()-start)/1e6;
    for (const width of [390, 760, 1050, 1440]) {
      await page.setViewportSize({width, height:800});
      const layout = await page.evaluate(() => {
        const fence = String.fromCharCode(96).repeat(3);
        renderMessages([
          {source:'workbench', id:501, sender_id:'codex', recipient_id:'user',
            status:'completed', content:[
              '**Bold** and _italic_ ✅ with ' + String.fromCharCode(96) + '**literal**' + String.fromCharCode(96),
              '',
              '| **Column** | Value |',
              '| :--- | ---: |',
              '| a\\|b | *aligned* |',
              '| wide | ' + 'x'.repeat(2000) + ' |',
              '',
              fence, 'x'.repeat(2000), fence,
            ].join('\n')},
          {source:'workbench', id:502, sender_id:'user', recipient_id:'codex',
            status:'completed', content:'User message'},
        ]);
        const stream = streamNode.getBoundingClientRect();
        const bubbles = Array.from(messagesNode.querySelectorAll('.message .bubble'));
        const pre = messagesNode.querySelector('.reply-code pre');
        pre.scrollLeft = 100;
        const table = messagesNode.querySelector('.reply-table');
        table.scrollLeft = 100;
        return {
          bubblesVisible:bubbles.length === 2 && bubbles.every(bubble => {
            const rect = bubble.getBoundingClientRect();
            return rect.left >= stream.left && rect.right <= stream.right;
          }),
          messageOverflow:messagesNode.scrollWidth - messagesNode.clientWidth,
          streamOverflow:streamNode.scrollWidth - streamNode.clientWidth,
          codeScrolls:pre.scrollLeft > 0,
          tableScrolls:table.scrollLeft > 0,
          formatsRender:messagesNode.querySelector('.reply-markdown > strong').textContent === 'Bold' &&
            messagesNode.querySelector('.reply-markdown > em').textContent === 'italic' &&
            messagesNode.querySelector('.reply-markdown > code').textContent === '**literal**' &&
            messagesNode.querySelector('.reply-markdown').textContent.includes('✅') &&
            table.querySelector('thead th strong').textContent === 'Column' &&
            table.querySelector('tbody td').textContent === 'a|b' &&
            table.querySelector('tbody td:nth-child(2)').style.textAlign === 'right' &&
            table.querySelector('tbody td em').textContent === 'aligned',
        };
      });
      assert.deepEqual(layout, {bubblesVisible:true, messageOverflow:0, streamOverflow:0,
        codeScrolls:true, tableScrolls:true, formatsRender:true},
      'Markdown formats render and wide blocks stay inside the message at '+width+'px');
    }
    const fileHints = await page.evaluate(() => {
      const message = {id:609, source:'workbench', sender_id:'codex', sender_name:'Codex', recipient_id:'user',
        content:'已改好。', status:'completed', file_observation:'未调用文件工具'};
      renderMessages([message]);
      const initial = messagesNode.querySelector('.file-observation');
      const help = initial.title;
      const brief = initial.textContent;
      const detail = '已读取 1 次，未记录写入。如需确认修改，请先检查原文件';
      renderMessages([{...message, file_observation:detail}]);
      renderMessages([{...message, file_observation:detail}]);
      return {help,brief,notices:Array.from(messagesNode.querySelectorAll('.file-observation'), n=>n.textContent),
        body:messagesNode.querySelector('[data-part=body]').textContent};
    });
    assert.match(fileHints.help, /请先检查原文件/);
    assert.equal(fileHints.brief, '工作台 · 未调用文件工具');
    assert.deepEqual(fileHints.notices, ['工作台 · 已读取 1 次，未记录写入。如需确认修改，请先检查原文件']);
    assert.equal(fileHints.body, '已改好。');
    // Run after the existing receipt assertions so this backend sample cannot
    // alter the A6 counting baseline.
    const deepseekPreview = await page.evaluate(() => {
      const make = (status, events) => ({
        source:'workbench', id:610, sender_id:'deepseek-harness', sender_name:'DeepSeek Harness',
        recipient_id:'user', status, content:status === 'completed' ? '## Final result' : '',
        execution_progress:{run_id:'dsh-run-fixture', agent_id:'deepseek-harness',
          task_id:'dsh-task', events, dropped:0},
      });
      const events = [{seq:1,text:'## First <b>literal</b>'},{seq:2,text:'Second block'}];
      renderMessages([make('pending', events)]);
      let panel = messagesNode.querySelector('[data-part=process]');
      const preview = panel.querySelector('.execution-preview');
      const pendingPlain = panel.tagName === 'SECTION' && !panel.querySelector('h2,b') &&
        preview.textContent === '## First <b>literal</b>\nSecond block';
      const identity = preview.dataset.previewRun === 'dsh-run-fixture' &&
        preview.dataset.previewSeq === '2' && preview.dataset.previewTask === 'dsh-task';
      const extended = [...events, {seq:3,text:'Third block'}];
      renderMessages([make('pending', extended)]);
      const appended = messagesNode.querySelector('.execution-preview');
      const appendsBlocks = appended.textContent === '## First <b>literal</b>\nSecond block\nThird block' &&
        appended.dataset.previewSeq === '3';
      renderMessages([make('completed', extended)]);
      panel = messagesNode.querySelector('[data-part=process]');
      const completionFolds = panel.tagName === 'DETAILS' && !panel.open &&
        panel.querySelector('.execution-preview').textContent === appended.textContent &&
        messagesNode.querySelector('[data-part=body] h2').textContent === 'Final result';
      return {pendingPlain,identity,appendsBlocks,completionFolds};
    });
    assert.deepEqual(deepseekPreview, {pendingPlain:true,identity:true,appendsBlocks:true,completionFolds:true},
      'DeepSeek uses the common plain-text preview, append, identity and completion-folding path');
    console.log(JSON.stringify({result:'A1–A6 fixture passed',browser:browser.version(),samples:20,rows:500,mutations,elapsedMs,deepseekPreview:true}));
  } finally {
    await browser.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
