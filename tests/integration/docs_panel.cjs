/* Real browser, synthetic same-origin API only. No workbench, model or database. */
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const root = path.resolve(__dirname, '../..');
const html = fs.readFileSync(path.join(root, 'workbench/web/docs_page.py'), 'utf8')
  .match(/DOCS_PAGE\s*=\s*r?"""([\s\S]*)"""/)[1].replaceAll('__CAPABILITY_TOKEN__', 'c2-browser-fixture');

async function main() {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'c2-docs-panel-'));
  const browserPath = process.env.COAGENT_BROWSER_EXECUTABLE ||
    path.join(process.env.ProgramFiles || 'C:\\Program Files', 'Google/Chrome/Application/chrome.exe');
  assert(fs.existsSync(browserPath), 'Set COAGENT_BROWSER_EXECUTABLE to an installed Chromium browser');
  const A = 'a'.repeat(64), B = 'b'.repeat(64), shaA = '1'.repeat(40), shaB = '2'.repeat(40);
  const poison = '<img src=x onerror="window.__injected=true"><script>window.__injected=true</script>';
  const starters=['用户回答等待时长默认是多少，怎么改成 300 秒？','如何保存和更换 DeepSeek API 密钥？','短任务为什么看不到过程输出？'];
  const docPaths=['README.md','docs/guides/WEB_COLLABORATION_GUIDE.md','docs/guides/REQ015_ISOLATED_CHECK.md','docs/guides/AGENT_PROGRESS_DISPLAY.md'];
  const state = {revision:0,branch:null,updated_at:null,starters:[],missing_paths:[],mode:'manual',active_snapshot:null,source_commit:null,scope:[],collection_id:'fixture',authorized:false,
    active_conversation_id:null,active_request_id:null,limits:{question_chars:2000},
    generation:{available:false,reason:'CLI待核验 ' + poison},conversations:[]};
  const conversations = new Map(), requests = new Map(), calls = [];
  let number = 0, requestReads = 0, disconnected = false, refreshed = false;
  let prepareFailure=true, previewFailure=false, changed=true, dropAuthResponse=false;
  let recommendationFailure = true, scrollReads = 0, sourceReads = 0;
  let delayedConversationRead = null, releaseConversationRead = null, rejectRead=false;
  const editedPaths = ['README.md','docs/guides/PROJECT_DOCS_QA.md'];
  const evidenceDirectory = process.env.COAGENT_DOCS_EVIDENCE_DIR && path.resolve(process.env.COAGENT_DOCS_EVIDENCE_DIR);
  const viewportResults = [];
  const newConversation = snapshot => {
    const id = 'conversation' + (++number);
    const {source_commit,branch,updated_at,scope}=state;
    const value = {conversation_id:id,snapshot_id:snapshot,source_commit,branch,updated_at,scope,readonly:false,turns:[],summary:null};
    conversations.set(id, value);state.active_conversation_id=id;
    state.conversations.push({conversation_id:id,snapshot_id:snapshot,readonly:false});return value;
  };
  const firstQuestion = '默认等待多久？';
  const citation = {citation_id:'fixed-source',path:'README.md ' + poison,section:'默认值',start_line:2,end_line:3,source_commit:shaA};
  const singleLine = {...citation,citation_id:'single-source',start_line:125,end_line:125};
  const quote = '工作台默认等待 180 秒。\n配置名为 AGENT_A4_WAIT_SECONDS。' + poison;
  const sourceText = '此前为 60 秒。' + quote + '其余设置不变。';
  const lateQuote = '调整等待时长为 300 秒。';
  const longLine = '前置原文。'.repeat(240) + lateQuote + '后续说明。'.repeat(80);
  const mismatch = {...singleLine,citation_id:'unmatched-source',start_line:126,end_line:126};
  const finish = (request, status='answered') => {
    request.status=status;
    if (status === 'answered') {
      request.answer={status,statements:[{text:'仅据资料回答 ' + poison,evidence_refs:[]}],limitations:['资料版本不证明运行配置']};
      request.citations=[{...citation,quote},{...singleLine,quote:lateQuote},{...mismatch,quote:'未命中的引文'}];
    } else request.error='用户已停止，未完成回答';
    const conversation=conversations.get(request.conversation_id);
    if (!conversation.turns.some(turn=>turn.request_id===request.request_id)) conversation.turns.push({...request});
    if (state.active_request_id===request.request_id) state.active_request_id=null;
  };
  const server = http.createServer(async (req,res) => {
    const url = new URL(req.url, 'http://127.0.0.1');
    const send = (code,value,type='application/json') => {res.writeHead(code,{'Content-Type':type,'Cache-Control':'no-store'});res.end(type==='application/json'?JSON.stringify(value):value);};
    if (url.pathname === '/docs') return send(200,html,'text/html; charset=utf-8');
    if (url.pathname === '/favicon.ico') return send(404,'','text/plain');
    if (!url.pathname.startsWith('/api/docs/')) return send(404,{error:'Unknown fixture route'});
    calls.push({method:req.method,path:url.pathname});
    if (req.headers['x-capability-token'] !== 'c2-browser-fixture') return send(403,{error:'Missing fixture token'});
    let body;
    if (req.method==='POST') {
      if (req.headers.origin !== 'http://' + req.headers.host || req.headers['content-type']!=='application/json') return send(403,{error:'Wrong origin/type'});
      let bytes='';for await (const chunk of req) bytes+=chunk;
      body=JSON.parse(bytes);
      if (['authorization','preview','refresh','conversations','questions'].includes(url.pathname.split('/').pop())) {
        if (body.expected_revision !== state.revision) return send(409,{code:'stale',error:'当前页面已过期'});
        if (url.pathname!=='/api/docs/preview') state.revision++;
      }
    }
    if (url.pathname==='/api/docs/prepare') {
      assert.deepEqual(body,{});
      if (prepareFailure) return send(503,{error:'受控准备失败'});
      assert.equal(state.active_snapshot,null,'returning to existing collection must not prepare again');
      Object.assign(state,{active_snapshot:A,source_commit:shaA,mode:'curated',scope:docPaths,
        starters,branch:'feature/docs',updated_at:'2026-12-14T07:20:12+08:00',revision:1,
        authorized:false,generation:{available:true,reason:'可尝试受限生成'}});
      newConversation(A);
      return send(200,state);
    }
    if (url.pathname==='/api/docs/preview') {
      assert.deepEqual(Object.keys(body).sort(),['commit','expected_revision','mode','paths']);
      if (body.mode==='starter') return send(200,{source_commit:shaA,paths:['README.md'],missing_paths:[]});
      if (previewFailure==='git_unavailable') return send(503,{code:previewFailure,error:'受控检查失败'});
      if (previewFailure==='invalid_scope') return send(400,{code:previewFailure,error:'资料树存在大小写不明确的路径'});
      if (previewFailure==='source_missing') return send(409,{code:previewFailure,error:'原资料清单缺少 README.md'});
      if (previewFailure==='busy') return send(409,{code:previewFailure,error:'请先等待当前问题结束'});
      const manual=body.mode==='manual';
      if (manual) assert.deepEqual(body.paths,['README.md']);
      else assert.deepEqual(body.paths,[]);
      return send(200,{source_commit:shaB,branch:'main',updated_at:'2026-12-15T07:20:12+08:00',
        changed:manual||changed,modified:changed?['README.md']:[],added:[],removed:manual?docPaths.slice(1):[],missing_paths:[],
        paths:manual ? body.paths : docPaths,preview_id:'preview-fixture'});
    }
    if (url.pathname==='/api/docs/recommendation') {
      assert.equal(req.method,'GET');
      if (state.active_snapshot) return send(409,{error:'已有资料集合，请使用现有范围'});
      if (recommendationFailure) return send(503,{error:'受控推荐读取失败'});
      return send(200,{source_commit:shaA,paths:['README.md'],missing_paths:['docs/guides/REPRODUCIBLE_DEMO_CI.md']});
    }
    if (url.pathname==='/api/docs/collection') {
      if (req.method==='POST') {
        assert.equal(body.authorize_generation,false,'manual setup must not grant permission');
        assert.equal(body.commit,'manually-edited-ref');
        assert.deepEqual(body.paths,editedPaths);
        Object.assign(state,{active_snapshot:A,source_commit:shaA,scope:body.paths,authorized:body.authorize_generation,generation:{available:true,reason:'可尝试受限生成'}});
        newConversation(A);
      }
      return send(200,state);
    }
    if (url.pathname==='/api/docs/authorization') {
      state.authorized=body.authorize_generation;
      if (dropAuthResponse) {dropAuthResponse=false;res.writeHead(200,{'Content-Type':'application/json'});return res.end('{"authorized":');}
      return send(200,state);
    }
    if (url.pathname==='/api/docs/conversations') {for (const item of state.conversations) {item.readonly=true;conversations.get(item.conversation_id).readonly=true;}return send(200,newConversation(state.active_snapshot));}
    if (url.pathname.startsWith('/api/docs/conversations/')) {
      if (rejectRead) {rejectRead=false;return send(503,{error:'受控读取失败'});}
      const id=url.pathname.split('/').pop();
      if(delayedConversationRead?.id===id){
        const delay=delayedConversationRead;delayedConversationRead=null;delay.arrived();await delay.wait;
      }
      return send(200,conversations.get(id));
    }
    if (url.pathname==='/api/docs/refresh') {
      assert.equal(body.preview_id,'preview-fixture');
      assert.equal(body.mode,'current');assert.deepEqual(body.paths,[]);assert.equal(body.commit,'');
      Object.assign(state,{branch:'main',updated_at:'2026-12-15T07:20:12+08:00',authorized:false,starters:starters.slice(1)});
      for(const item of state.conversations){item.readonly=true;conversations.get(item.conversation_id).readonly=true;}
      state.active_snapshot=B;state.source_commit=shaB;newConversation(B);refreshed=true;return send(200,state);
    }
    if (url.pathname==='/api/docs/questions') {
      assert.equal(state.authorized,true);
      assert.equal(state.active_request_id,null,'UI must not submit while busy');
      assert.equal(body.snapshot_id,conversations.get(body.conversation_id).snapshot_id);
      const value={...body,status:'preparing_context',warnings:[],citations:[]};requests.set(body.request_id,value);state.active_request_id=body.request_id;return send(202,value);
    }
    if (url.pathname.startsWith('/api/docs/questions/')) {
      const parts=url.pathname.split('/'),value=requests.get(parts[4]);
      if (parts[5]==='stop') {finish(value,'cancelled');return send(200,value);}
      requestReads++;
      if (!disconnected) {disconnected=true;return send(503,{error:'受控读取断连'});}
      if (!['preparing_context','generating_answer'].includes(value.status)) return send(200,value);
      value.status='generating_answer';
      if (value.question===firstQuestion && requestReads>=3) {
        value.warnings=['早期摘要未使用，仅依据近期窗口'];
        finish(value);
        conversations.get(value.conversation_id).summary={text:'历史摘要 ' + poison,covered_turn_ids:['synthetic-early-turn']};
      }
      if (value.question==='old pending' && refreshed) finish(value);
      if (value.question==='scroll pending') {
        scrollReads++;
        value.warnings=Array.from({length:scrollReads},(_,index)=>'轮询增加行 '+(index+1));
      }
      if (value.question==='active send follows') finish(value);
      return send(200,value);
    }
    if (url.pathname==='/api/docs/citations/fixed-source') return send(200,{...citation,text:sourceText});
    if (url.pathname==='/api/docs/citations/single-source') return send(200,{...singleLine,text:longLine});
    if (url.pathname==='/api/docs/citations/unmatched-source') return send(200,{...mismatch,text:'未引用的等待时长为 90 秒。'});
    if (url.pathname==='/api/docs/citations/long-source') return send(200,{...citation,source_commit:shaB,text:'来源读取 '+(++sourceReads)+'\n'+('长来源原文；只读显示 '+poison+'\n').repeat(90)});
    return send(404,{error:'Unknown fixture API'});
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const origin='http://127.0.0.1:'+server.address().port;
  let browser, socket, nextId=0;
  const waiting=new Map(), errors=[];
  const call=(method,params={})=>new Promise((resolve,reject)=>{const id=++nextId;waiting.set(id,{resolve,reject});socket.send(JSON.stringify({id,method,params}));});
  const evaluate=async expression=>{
    const result=await call('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
    if(result.exceptionDetails)throw new Error(result.exceptionDetails.exception?.description||result.exceptionDetails.text);return result.result.value;
  };
  const waitFor=async(expression,label,timeout=10000)=>{
    const until=Date.now()+timeout;while(Date.now()<until){if(await evaluate(expression))return;await sleep(80);}throw new Error('Timed out: '+label+' '+await evaluate("document.getElementById('notice')?.textContent"));
  };
  const click=id=>evaluate("document.getElementById('"+id+"').click()");
  const currentSources=()=>evaluate("[...document.querySelectorAll('.source-button')].flatMap((button,index)=>button.getAttribute('aria-current')==='true'?[index]:[])");
  const waitDialog=title=>waitFor("document.querySelector('#decision').open&&document.querySelector('#decision-title').textContent.includes('"+title+"')",'dialog '+title);
  const cancel=()=>evaluate("document.querySelector('#decision button[value=cancel]').click()");
  const posts=path=>calls.filter(item=>item.method==='POST'&&item.path==='/api/docs/'+path).length;
  const captureState=async name=>{
    if(!evidenceDirectory)return;
    fs.mkdirSync(evidenceDirectory,{recursive:true});
    const image=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
    fs.writeFileSync(path.join(evidenceDirectory,'docs-panel-'+name+'.png'),Buffer.from(image.data,'base64'));
  };
  const atBottom="(()=>{const node=document.querySelector('#transcript');return node.scrollHeight-node.clientHeight-node.scrollTop<=2})()";
  const layout=()=>evaluate(`(()=>{
    const box=id=>{const r=document.getElementById(id).getBoundingClientRect();return {top:r.top,bottom:r.bottom,left:r.left,right:r.right,height:r.height};};
    const transcript=document.querySelector('#transcript');
    const summary=[document.querySelector('#summary-panel'),document.querySelector('#summary-text')].find(node=>node.scrollHeight>node.clientHeight+20&&/auto|scroll/.test(getComputedStyle(node).overflowY));
    return {width:innerWidth,height:innerHeight,pageWidth:document.documentElement.scrollWidth,windowY:scrollY,
      collection:box('collection-panel'),conversation:box('conversation-panel'),summary:box('summary-panel'),input:box('question-form'),
      transcript:{...box('transcript'),scrollTop:transcript.scrollTop,clientHeight:transcript.clientHeight,scrollHeight:transcript.scrollHeight,overflow:getComputedStyle(transcript).overflowY,tabIndex:transcript.tabIndex},
      summaryScroll:summary&&{id:summary.id,clientHeight:summary.clientHeight,scrollHeight:summary.scrollHeight}};
  })()`);
  const checkLayout=async label=>{
    const value=await layout();
    assert(value.pageWidth<=value.width,label+': no horizontal overflow');
    assert(value.transcript.clientHeight>=60,label+': history retains readable space');
    assert(value.transcript.scrollHeight>value.transcript.clientHeight+200,label+': long history is internally bounded');
    assert.match(value.transcript.overflow,/auto|scroll/,label+': history scrolls internally');
    assert(value.transcript.tabIndex>=0,label+': history is keyboard reachable');
    assert(value.input.top>=0&&value.input.bottom<=value.height+1,label+': question form remains in viewport');
    assert(value.summaryScroll,label+': expanded long summary scrolls internally');
    return value;
  };
  const capture=async(width,height)=>{
    const value=await checkLayout(width+'x'+height);
    if(evidenceDirectory){
      fs.mkdirSync(evidenceDirectory,{recursive:true});
      const result=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
      const filename='docs-panel-'+width+'x'+height+'.png';
      fs.writeFileSync(path.join(evidenceDirectory,filename),Buffer.from(result.data,'base64'));
      value.screenshot=filename;
    }
    viewportResults.push(value);
  };
  try {
    let browserDiagnostics='';
    browser=spawn(browserPath,['--headless=new','--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-component-update','--disable-sync','--remote-debugging-port=0','--user-data-dir='+directory,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
    browser.stderr.on('data',chunk=>{browserDiagnostics=(browserDiagnostics+chunk).slice(-3000);});
    const portFile=path.join(directory,'DevToolsActivePort');
    for(let n=0;n<120&&!fs.existsSync(portFile);n++)await sleep(80);
    assert(fs.existsSync(portFile),'Browser debugging port unavailable: '+browserDiagnostics);
    const port=fs.readFileSync(portFile,'utf8').split(/\r?\n/)[0];
    const tabs=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
    socket=new WebSocket(tabs.find(tab=>tab.type==='page').webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});
    socket.addEventListener('message',event=>{
      const value=JSON.parse(event.data);
      if(value.id){const entry=waiting.get(value.id);if(entry){waiting.delete(value.id);value.error?entry.reject(new Error(value.error.message)):entry.resolve(value.result);}}
      if(value.method==='Runtime.exceptionThrown')errors.push(value.params.exceptionDetails.text);
    });
    await call('Runtime.enable');await call('Page.enable');
    await call('Emulation.setDeviceMetricsOverride',{width:1440,height:900,deviceScaleFactor:1,mobile:false});
    await call('Page.navigate',{url:origin+'/docs'});
    await waitFor("document.querySelector('#notice')?.textContent.includes('受控准备失败')",'auto-prepare unavailable');
    assert.equal(await evaluate("document.querySelector('#generation-status').textContent.includes('CLI待核验')"),true);
    assert.equal(await evaluate("document.querySelector('#question').disabled"),false,'draft remains editable when generation is unavailable');
    assert.equal(await evaluate("document.querySelector('#advanced').open"),false,'optional settings stay tucked away');
    await evaluate("document.querySelector('#advanced').open=true");
    assert.equal(await evaluate("document.querySelector('#ask').disabled"),true);
    assert.equal(await evaluate('Boolean(window.__injected)'),false);
    assert.equal(await evaluate("document.querySelector('#collection-details').open"),true,'desktop settings initially expand');
    assert.equal(await evaluate("document.querySelector('#use-recommendation').disabled"),false);
    await evaluate("document.querySelector('#commit').value='keep-this-version';document.querySelector('#paths').value='keep-this-file.md';document.querySelector('#use-recommendation').click()");
    await waitFor("document.querySelector('#notice').textContent.includes('受控推荐读取失败')",'recommendation error is shown');
    assert.deepEqual(await evaluate("({commit:document.querySelector('#commit').value,paths:document.querySelector('#paths').value })"),{commit:'keep-this-version',paths:'keep-this-file.md'},'failed recommendation preserves inputs');
    recommendationFailure=false;
    await evaluate("document.querySelector('#use-recommendation').click()");
    await waitFor("document.querySelector('#commit').value==='"+shaA+"'",'recommendation fixes complete commit');
    assert.equal(await evaluate("document.querySelector('#paths').value"),'README.md');
    assert.equal(posts('authorization'),0,'recommendation does not grant sending permission');
    assert.equal(await evaluate("document.querySelector('#recommendation-status').textContent.includes('docs/guides/REPRODUCIBLE_DEMO_CI.md')"),true,'missing recommended file is explicit');
    assert.equal(posts('collection'),0,'recommendation does not create anything');
    assert.equal(await evaluate("document.querySelector('#commit').disabled||document.querySelector('#paths').disabled"),false,'recommended version and paths remain editable');
    await evaluate("document.querySelector('#commit').value='manually-edited-ref';document.querySelector('#paths').value='README.md\\ndocs/guides/PROJECT_DOCS_QA.md';document.querySelector('#collection-form').requestSubmit()");
    await waitFor("!document.querySelector('#ask').disabled",'collection ready');
    assert.deepEqual(state.scope,editedPaths);
    assert.equal(state.authorized,false);
    assert.equal(await evaluate("document.querySelector('#original').hidden"),false);
    assert.equal(await evaluate("document.querySelector('#updated').textContent.includes('时间未知')"),true);
    const recommendationsAfterCreate=calls.filter(item=>item.path==='/api/docs/recommendation').length;
    await click('use-recommendation');
    await waitFor("document.querySelector('#paths').value==='README.md'",'existing collection can preview starter files');
    assert.equal(calls.filter(item=>item.path==='/api/docs/recommendation').length,recommendationsAfterCreate,'starter preview never calls empty-only API');
    assert.deepEqual(state.scope,editedPaths);
    await evaluate("document.querySelector('#collection-form').requestSubmit()");
    await waitDialog('差异');
    await cancel();
    await waitFor("!document.querySelector('#ask').disabled",'manual cancel');
    assert.equal(posts('refresh'),0);assert.deepEqual(state.scope,editedPaths);

    // A separate first visit exercises the zero-configuration path.
    conversations.clear();number=0;prepareFailure=false;
    Object.assign(state,{active_snapshot:null,source_commit:null,active_conversation_id:null,conversations:[],scope:[]});
    await call('Page.reload');
    await waitFor("document.querySelectorAll('#start button').length===3&&!document.querySelector('#ask').disabled",'automatic preparation');
    assert.equal(state.conversations.length,1);
    assert.equal(await evaluate("document.querySelector('#branch').textContent"),'feature/docs');
    assert.equal(await evaluate("document.querySelector('#updated').textContent.includes('2026-12-14 07:20:12 +08:00')"),true);
    assert.equal(await evaluate("document.querySelector('#advanced').open||document.querySelector('#scope-panel').open"),false);
    await captureState('start');
    await evaluate("document.querySelector('#start button').click()");
    assert.equal(await evaluate("document.querySelector('#question').value"),starters[0]);
    assert.equal(await evaluate("document.querySelector('#start').hidden"),true);
    await evaluate("document.querySelector('#question').value="+JSON.stringify(firstQuestion)+";document.querySelector('#start button').click()");
    assert.equal(await evaluate("document.querySelector('#question').value"),firstQuestion,'never overwrite a draft');
    await click('ask');await waitDialog('允许发送');
    assert.equal(await evaluate("document.querySelectorAll('#decision-list li').length"),docPaths.length);
    await captureState('permission');
    await cancel();
    await waitFor("!document.querySelector('#ask').disabled",'permission cancelled');
    assert.equal(await evaluate("document.querySelector('#question').value"),firstQuestion);
    assert.equal(posts('questions'),0);assert.equal(posts('authorization'),0);
    await click('ask');await waitDialog('允许发送');await click('accept');
    await waitFor("document.querySelector('#notice').textContent.includes('没有重新发送问题')",'read failure does not resend');
    await waitFor("document.querySelector('#transcript').textContent.includes('仅据资料回答')",'answer');
    await waitFor("!document.querySelector('#ask').disabled",'terminal controls');
    assert.equal(calls.filter(x=>x.method==='POST'&&x.path==='/api/docs/questions').length,1);
    assert.equal(await evaluate("document.querySelectorAll('#transcript article').length"),1,'completed request must not render twice');
    assert.equal(await evaluate("document.querySelector('#transcript').textContent.includes('早期摘要未使用')"),true,'terminal answer keeps degradation notice');
    assert.equal(await evaluate("document.querySelector('#notice').textContent"),'','recovered read failure is cleared');
    assert.equal(await evaluate("document.querySelectorAll('#transcript img, #transcript script, #summary-panel img, #summary-panel script').length"),0);
    assert.equal(await evaluate('Boolean(window.__injected)'),false);
    await evaluate("document.querySelector('.source-button').click()");
    await waitFor("document.querySelector('#source-text').textContent.includes('默认等待 180 秒')",'source read');
    assert.equal(await evaluate("document.querySelector('#source-text').textContent"),sourceText,'source preserves every character');
    assert.equal(await evaluate("document.querySelector('#source-text mark.source-quote')?.textContent"),quote,'only the quoted passage is marked');
    const keys=await evaluate("[...document.querySelectorAll('#source-text mark.source-quote strong.source-key')].map(node=>node.textContent)");
    assert(keys.some(key=>key.includes('等待'))&&keys.includes('180 秒')&&keys.includes('AGENT_A4_WAIT_SECONDS'),'question term, value and setting stand out');
    assert.equal(await evaluate("document.querySelector('#source-text script,#source-text img')===null&&!window.__injected"),true);
    assert.deepEqual(await currentSources(),[0]);
    assert.equal(await evaluate("document.querySelector('.source-button').textContent.endsWith(' · 原文件第 2 至 3 行')"),true);
    assert.equal(await evaluate("document.querySelector('#source-title').textContent.endsWith(' · 原文件第 2 至 3 行')"),true);
    assert.equal(await evaluate("document.querySelectorAll('.source-button')[1].textContent.endsWith(' · 原文件第 125 行')"),true);
    const beforeSource=await layout();
    await evaluate("document.querySelectorAll('.source-button')[1].click()");
    await waitFor("document.querySelector('#source-title').textContent.endsWith(' · 原文件第 125 行')",'single line in original file');
    await waitFor("document.querySelector('#source-text').scrollTop>0",'late quote scrolled into view');
    const visibleQuote=await evaluate("(()=>{const box=document.querySelector('#source-text'),mark=box.querySelector('mark.source-quote'),r=mark.getBoundingClientRect(),panel=box.getBoundingClientRect();return r.top>=panel.top-1&&r.bottom<=panel.bottom+1&&mark.textContent;})()");
    assert.equal(visibleQuote,lateQuote,'exact quote is visible in a long wrapped line');
    assert.equal((await layout()).transcript.scrollTop,beforeSource.transcript.scrollTop,'source positioning preserves history');
    assert.deepEqual(await currentSources(),[1]);
    await evaluate("document.querySelectorAll('.source-button')[2].click()");
    await waitFor("document.querySelector('#source-text').textContent==='未引用的等待时长为 90 秒。'",'unmatched quote');
    assert.equal(await evaluate("document.querySelector('#source-text').childElementCount"),0,'mismatched quote remains plain text');
    assert.deepEqual(await currentSources(),[2]);
    await evaluate("document.querySelector('#question').value='old pending';document.querySelector('#question-form').requestSubmit()");
    await waitFor("!document.querySelector('#stop').disabled",'pending request');
    assert.deepEqual(await currentSources(),[2],'same conversation redraw keeps the selected citation');
    assert.equal(posts('authorization'),1,'follow-up does not prompt');
    assert.equal(await evaluate("document.querySelector('#new-conversation').disabled"),true);
    await click('check');await waitDialog('差异');
    const diffDetails=await evaluate("document.querySelector('#decision-list').textContent");
    assert(diffDetails.includes(shaA)&&diffDetails.includes(shaB),'both exact versions are available in details even on the same branch');
    await captureState('update');
    await click('accept');
    await waitFor("document.querySelector('#collection-version').textContent==='"+shaB+"'",'refresh B');
    await waitFor("!document.querySelector('#ask').disabled",'old A request ends');
    assert.equal(await evaluate("document.querySelector('#transcript').textContent.includes('old pending')"),false,'A response must not appear in B');
    assert.equal(await evaluate("document.querySelector('#summary-panel').hidden"),true,'B starts without A summary');
    await evaluate("document.querySelector('#question').value='stop me';document.querySelector('#question-form').requestSubmit()");
    await waitDialog('允许发送');await click('accept');
    await waitFor("!document.querySelector('#stop').disabled",'stop available');
    await evaluate("document.querySelector('#stop').click()");
    await waitFor("document.querySelector('#transcript').textContent.includes('本次已停止')",'cancelled outcome');
    await waitFor("!document.querySelector('#ask').disabled",'cancelled controls');
    await click('revoke');
    await waitFor("document.querySelector('#notice').textContent.includes('已撤销')",'revoke authorization');
    assert.equal(state.authorized,false);
    assert.equal(await evaluate("document.querySelector('#ask').disabled"),false,'revocation returns user to first-send confirmation');
    dropAuthResponse=true;
    await evaluate("document.querySelector('#question').value='test lost response';document.querySelector('#question-form').requestSubmit()");
    await waitDialog('允许发送');await click('accept');
    await waitFor("document.querySelector('#notice').textContent.includes('重新读取状态')",'lost authorization response');
    assert.equal(state.authorized,true);assert.equal(posts('questions'),3,'lost authorization response never auto-sends');
    assert.equal(await evaluate("document.querySelector('#question').value"),'test lost response');
    await evaluate("document.querySelector('#question').value=''");
    await click('reload');
    await waitFor("!document.querySelector('#ask').disabled",'reload state');
    await evaluate("document.querySelector('#conversation-select').value='conversation1';document.querySelector('#conversation-select').dispatchEvent(new Event('change'))");
    await waitFor("document.querySelector('#conversation-status').textContent.includes('只读')",'old conversation read only');
    assert.equal(await evaluate("document.querySelector('#ask').disabled"),true);
    await evaluate("document.querySelector('.source-button').click()");
    await waitFor("document.querySelector('#source-version').textContent==='"+shaA+"'",'old citation remains A');
    assert.equal(await evaluate("document.querySelector('#source-text mark.source-quote')?.textContent"),quote,'history uses its own quote');

    // Only synthetic fixture data grows; no product service, model, database or test-only UI API.
    const longCitation={...citation,citation_id:'long-source',source_commit:shaB};
    const seedHistory=(id,count,marker)=>{
      const value=conversations.get(id);
      value.turns=Array.from({length:count},(_,index)=>({request_id:marker+'-'+index,question:marker+' question '+index+' '+('较长问题内容。'.repeat(12)),status:'answered',
        answer:{status:'answered',statements:[{text:'合成历史回答 '+index+' '+('资料内容和解释。'.repeat(22))+' '+poison,evidence_refs:[]}],limitations:[]},citations:[longCitation]}));
      value.summary={text:('合成早期摘要；保留约束与版本，只作历史理解。'+poison+'\n').repeat(90),covered_turn_ids:value.turns.slice(0,12).map(turn=>turn.request_id)};
    };
    seedHistory('conversation1',22,'old-history');seedHistory('conversation2',45,'current-history');
    await evaluate("document.querySelector('#summary-panel').open=true;document.querySelector('#conversation-select').value='conversation2';document.querySelector('#conversation-select').dispatchEvent(new Event('change'))");
    await waitFor("document.querySelector('#transcript').textContent.includes('current-history question 44')",'long current history');
    assert.deepEqual(await currentSources(),[],'changing conversation clears selection');
    assert.equal(await evaluate("document.querySelector('#source-text').textContent"),'','changing conversation removes the previous source');
    await checkLayout('desktop expanded summary');
    assert.equal(await evaluate(atBottom),true,'switching to a conversation starts at its own end');
    const beforeWheel=await layout();
    await call('Input.dispatchMouseEvent',{type:'mouseWheel',x:(beforeWheel.transcript.left+beforeWheel.transcript.right)/2,y:(beforeWheel.transcript.top+beforeWheel.transcript.bottom)/2,deltaX:0,deltaY:-450});
    await waitFor("document.querySelector('#transcript').scrollTop<"+(beforeWheel.transcript.scrollTop-100),'wheel scrolls history');
    const afterWheel=await layout();
    for(const key of ['collection','summary','input'])assert(Math.abs(beforeWheel[key].top-afterWheel[key].top)<=1,'history wheel keeps desktop '+key+' position');
    assert.equal(afterWheel.windowY,beforeWheel.windowY,'history wheel does not scroll outer page');
    await evaluate("(()=>{const node=document.getElementById('"+afterWheel.summaryScroll.id+"');node.scrollTop=80})()");
    assert(await evaluate("document.getElementById('"+afterWheel.summaryScroll.id+"').scrollTop>0"),'long summary itself scrolls');

    await evaluate("document.querySelector('#question').value='scroll pending';document.querySelector('#question-form').requestSubmit()");
    await waitFor("document.querySelector('#transcript').textContent.includes('scroll pending')",'long-history active submit');
    await waitFor(atBottom,'active submission follows latest from old reading position');
    await evaluate("document.querySelector('#transcript').scrollTop=125");
    const oldReading=await layout(),nextRead=scrollReads+1;
    await waitFor("document.querySelector('#transcript').textContent.includes('轮询增加行 "+nextRead+"')",'same-conversation poll redraw');
    assert(Math.abs((await layout()).transcript.scrollTop-oldReading.transcript.scrollTop)<=1,'poll redraw preserves old reading position');
    await evaluate("(()=>{const node=document.querySelector('#transcript');node.scrollTop=node.scrollHeight})()");
    const bottomHeight=(await layout()).transcript.scrollHeight,bottomRead=scrollReads+1;
    await waitFor("document.querySelector('#transcript').textContent.includes('轮询增加行 "+bottomRead+"')",'bottom poll appends content');
    assert((await layout()).transcript.scrollHeight>bottomHeight,'poll fixture actually increases history height');
    assert.equal(await evaluate(atBottom),true,'reader at bottom follows appended poll content');

    // A pending B poll redraws old content while the selected A read is deliberately held.
    let delayedReadArrived=false;
    delayedConversationRead={id:'conversation1',arrived:()=>{delayedReadArrived=true;},wait:new Promise(resolve=>{releaseConversationRead=resolve;})};
    await evaluate("window.__fixtureHistoryRenders=0;window.__fixtureHistoryObserver=new MutationObserver(()=>{window.__fixtureHistoryRenders++});window.__fixtureHistoryObserver.observe(document.querySelector('#transcript'),{childList:true});document.querySelector('#conversation-select').value='conversation1';document.querySelector('#conversation-select').dispatchEvent(new Event('change'))");
    for(let n=0;n<125&&!delayedReadArrived;n++)await sleep(80);
    assert(delayedReadArrived,'target conversation GET reaches controlled delay');
    await waitFor("window.__fixtureHistoryRenders>0",'old request polls while target conversation GET is delayed');
    assert.equal(await evaluate("document.querySelector('#transcript').textContent.includes('current-history question 44')"),true,'old content remains until target response arrives');
    await evaluate("(()=>{const node=document.querySelector('#transcript');node.scrollTop=(node.scrollHeight-node.clientHeight)/3})()");
    const delayedOldOffset=(await layout()).transcript.scrollTop;
    assert.equal(await evaluate(atBottom),false,'reader moves into old content after its poll redraw');
    releaseConversationRead();releaseConversationRead=null;
    await waitFor("document.querySelector('#transcript').textContent.includes('old-history question 21')",'delayed target conversation is rendered');
    const targetHistory=(await layout()).transcript;
    assert(delayedOldOffset<targetHistory.scrollHeight-targetHistory.clientHeight-100,'old offset would remain inside target history rather than clamp to its end');
    assert.equal(await evaluate(atBottom),true,'delayed conversation switch uses target end after an old poll redraw');
    await evaluate("window.__fixtureHistoryObserver.disconnect();delete window.__fixtureHistoryObserver;delete window.__fixtureHistoryRenders;document.querySelector('#conversation-select').value='conversation2';document.querySelector('#conversation-select').dispatchEvent(new Event('change'))");
    await waitFor("document.querySelector('#transcript').textContent.includes('current-history question 44')",'return to pending current history');
    finish([...requests.values()].find(value=>value.question==='scroll pending'));
    await waitFor("!document.querySelector('#ask').disabled",'scroll request terminates');
    await evaluate("document.querySelector('#transcript').scrollTop=90;document.querySelector('#question').value='active send follows';document.querySelector('#question-form').requestSubmit()");
    await waitFor("document.querySelector('#transcript').textContent.includes('active send follows')&&!document.querySelector('#ask').disabled",'active send finishes');
    assert.equal(await evaluate(atBottom),true,'explicit question follows latest after completion');
    await evaluate("document.querySelector('#transcript').scrollTop=130;document.querySelector('#conversation-select').value='conversation1';document.querySelector('#conversation-select').dispatchEvent(new Event('change'))");
    await waitFor("document.querySelector('#transcript').textContent.includes('old-history question 21')",'switch to long readonly A');
    assert.equal(await evaluate(atBottom),true,'A uses its own history end rather than B offset');
    await evaluate("document.querySelector('#transcript').scrollTop=210;document.querySelector('#conversation-select').value='conversation2';document.querySelector('#conversation-select').dispatchEvent(new Event('change'))");
    await waitFor("document.querySelector('#transcript').textContent.includes('current-history question 44')",'return to long current B');
    assert.equal(await evaluate(atBottom),true,'return to B initializes to B end');

    const checkSource=async narrow=>{
      const before=await layout(),nextSourceRead=sourceReads+1;
      await evaluate("document.querySelector('#transcript .source-button').click()");
      await waitFor("document.querySelector('#source-text').textContent.includes('来源读取 "+nextSourceRead+"')",'long source is readable');
      const source=await evaluate("(()=>{const node=document.querySelector('#source-panel'),r=node.getBoundingClientRect();const scroller=[node,document.querySelector('#source-text')].find(value=>value.scrollHeight>value.clientHeight+50&&/auto|scroll/.test(getComputedStyle(value).overflowY));return {top:r.top,bottom:r.bottom,left:r.left,right:r.right,visible:getComputedStyle(node).display!=='none',scrollable:Boolean(scroller)}})()");
      assert(source.visible&&source.top>=0&&source.bottom<=before.height+1&&source.left>=0&&source.right<=before.width+1,'source stays in its visible viewport');
      assert(source.scrollable,'long source is internally bounded and can scroll');
      assert.equal(await evaluate("document.querySelector('#source-text').scrollTop"),0,'new source display starts at the beginning');
      assert.equal(await evaluate("document.querySelector('#source-text mark')"),null,'missing quote preserves legacy source display');
      await evaluate("(()=>{const node=document.querySelector('#source-text');node.scrollTop=node.scrollHeight})()");
      assert(await evaluate("document.querySelector('#source-text').scrollTop>0"),'reader can scroll long source before opening another source');
      assert.equal(await evaluate('Boolean(window.__injected)'),false,'long sources remain plain text');
      if(narrow){
        assert.equal(await evaluate("document.querySelector('#source-panel').classList.contains('source-open')"),true,'narrow source opens independently');
        await evaluate("document.querySelector('#close-source').click()");
        await waitFor("!document.querySelector('#source-panel').classList.contains('source-open')",'source closes to conversation');
        assert.deepEqual(await currentSources(),[],'closing the narrow source clears selection');
      }else{
        const after=await layout();
        assert.equal(after.windowY,before.windowY,'desktop citation does not move outer page');
        for(const key of ['collection','summary','input'])assert(Math.abs(before[key].top-after[key].top)<=1,'desktop citation keeps '+key+' position');
      }
    };
    await checkSource(false);await capture(1440,900);
    await call('Emulation.setDeviceMetricsOverride',{width:1000,height:800,deviceScaleFactor:1,mobile:false});
    await checkSource(true);await capture(1000,800);
    await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});
    await call('Page.reload');
    await waitFor("document.querySelector('#transcript').textContent.includes('current-history question 44')",'mobile initially loads long history');
    assert.equal(await evaluate("document.querySelector('#collection-details').open"),false,'mobile settings initially collapse');
    await evaluate("document.querySelector('#summary-panel').open=true;document.querySelector('#collection-details > summary').click()");
    assert.equal(await evaluate("document.querySelector('#collection-details').open"),true,'mobile user can expand settings');
    await checkLayout('mobile expanded settings and summary');
    await evaluate("document.querySelector('#collection-details > summary').click()");
    await checkSource(true);await capture(390,844);
    assert.equal(await evaluate('Boolean(window.__injected)'),false);

    // No changes, explicit choices, failed checks, stale tabs and drafts.
    const active = id=>waitFor("!document.querySelector('#ask').disabled && document.querySelector('#conversation-select').value==='conversation"+id+"'",'active conversation '+id);
    changed=false;
    await click('check');
    await waitFor("document.querySelector('#notice').textContent.includes('文档内容一致')",'check only');
    assert.equal(state.conversations.length,2);
    await click('new-conversation');await active(3);
    assert.equal(posts('conversations'),1);
    assert.equal(await evaluate("document.querySelectorAll('#start button').length"),2,'partial scope has only matching suggestions');
    changed=true;
    await evaluate("document.querySelector('#question').value='pending draft'");
    await click('new-conversation');await waitDialog('差异');await cancel();
    await active(3);assert.equal(await evaluate("document.querySelector('#question').value"),'pending draft');
    await evaluate("document.querySelector('#question').value=''");
    await click('new-conversation');await waitDialog('差异');await click('keep');
    await active(4);
    assert.equal(posts('conversations'),2);
    previewFailure='git_unavailable';
    await click('new-conversation');await waitDialog('无法检查');await click('keep');
    await active(5);assert.equal(posts('conversations'),3);
    previewFailure='invalid_scope';
    await click('new-conversation');await waitDialog('无法检查');
    assert.equal(await evaluate("document.querySelector('#keep').hidden"),false);
    await cancel();await active(5);
    assert.equal(posts('conversations'),3,'ambiguous target paths may be declined without changing the current version');
    previewFailure='source_missing';
    await click('new-conversation');await waitDialog('无法检查');await cancel();
    await active(5);assert.equal(posts('conversations'),3,'missing file may be cancelled');
    await click('new-conversation');await waitDialog('无法检查');await click('keep');
    await active(6);assert.equal(posts('conversations'),4,'new conversation uses verified snapshot after HTTP 409 source_missing');
    assert.equal(posts('refresh'),1,'missing files do not publish a replacement');
    previewFailure='busy';
    await click('new-conversation');
    await waitFor("document.querySelector('#notice').textContent.includes('请先等待')",'busy does not offer to bypass');
    state.revision++;
    await click('new-conversation');
    await waitFor("document.querySelector('#notice').textContent.includes('过期')",'stale preview does not offer to bypass');
    await active(6);assert.equal(posts('conversations'),4);
    previewFailure=false;
    await click('new-conversation');await waitDialog('差异');await click('accept');
    await active(7);assert.equal(posts('conversations'),4);assert.equal(posts('refresh'),2);
    assert.equal(state.authorized,false,'switch requires first-send permission again');
    await evaluate("document.querySelector('#question').value='another tab revoked';document.querySelector('#question-form').requestSubmit()");
    await waitDialog('允许发送');
    state.revision++;
    await click('accept');
    await waitFor("document.querySelector('#notice').textContent.includes('过期')",'outdated grant blocked');
    assert.equal(await evaluate("document.querySelector('#question').value"),'another tab revoked');
    assert.equal(state.authorized,false);
    rejectRead=true;
    await evaluate(`(()=>{
      const select=document.querySelector('#conversation-select'), confirm=window.confirm;
      window.confirm=()=>true;
      try {select.value='conversation1';select.dispatchEvent(new Event('change'));}
      finally {window.confirm=confirm;}
    })()`);
    await waitFor("document.querySelector('#notice').textContent.includes('受控读取失败')",'history read failed');
    await active(7);
    assert.equal(await evaluate("document.querySelector('#question').value"),'another tab revoked','failed history switch retains original draft');
    assert.equal(posts('prepare'),2,'one unavailable fixture and one initial prepare only');
    assert.deepEqual(errors,[]);
    assert.equal(calls.filter(x=>x.method==='POST'&&x.path==='/api/docs/questions').length,5);
    const result={passed:true,browser:'Chromium CDP',model_calls:0,database_access:false,cases:['unavailable','recommendation failure preserves inputs','recommendation missing files and unchanged authorization','manual recommendation edits','existing collection keeps scope','auto prepare','starter draft protection','first send opt-in and cancel','revoke and lost authorization','no-change check vs new chat','keep current, change and failed update','stale window rejected','409 source_missing vs busy and stale','failed history switch retains draft','single submit after read failure','plain-text XSS','fixed citation','quoted text and keyword highlighting','source-only auto positioning','selection and fallback','refresh isolation','stop','old readonly history','independent history and summary scrolling','poll preserves reading position','bottom and explicit send follow latest','conversation switch starts at own end','delayed conversation switch across old poll redraw','narrow source overlay','mobile settings toggle','three viewports'],question_posts:5,viewports:viewportResults};
    if(evidenceDirectory)fs.writeFileSync(path.join(evidenceDirectory,'docs-panel-result.json'),JSON.stringify(result,null,2)+'\n');
    console.log(JSON.stringify(result));
  } finally {
    if(releaseConversationRead)releaseConversationRead();
    if(socket?.readyState===WebSocket.OPEN){try{await call('Browser.close');}catch(_){}socket.close();}
    if(browser){for(let n=0;n<50&&browser.exitCode===null;n++)await sleep(100);if(browser.exitCode===null)browser.kill();}
    await new Promise(resolve=>server.close(resolve));
    const target=path.resolve(directory),parent=path.resolve(os.tmpdir());
    assert.equal(path.dirname(target),parent);assert(path.basename(target).startsWith('c2-docs-panel-'));
    fs.rmSync(target,{recursive:true,force:true,maxRetries:5,retryDelay:100});
  }
}
main().catch(error=>{console.error(error.stack||error);process.exitCode=1;});
