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
  const state = {active_snapshot:null,source_commit:null,scope:[],collection_id:'fixture',authorized:false,
    active_conversation_id:null,active_request_id:null,limits:{question_chars:2000},
    generation:{available:false,reason:'CLI待核验 ' + poison},conversations:[]};
  const conversations = new Map(), requests = new Map(), calls = [];
  let number = 0, requestReads = 0, disconnected = false, refreshed = false;
  const newConversation = snapshot => {
    const id = 'conversation' + (++number);
    const value = {conversation_id:id,snapshot_id:snapshot,readonly:false,turns:[],summary:null};
    conversations.set(id, value);state.active_conversation_id=id;
    state.conversations.push({conversation_id:id,snapshot_id:snapshot,readonly:false});return value;
  };
  const citation = {citation_id:'fixed-source',path:'README.md ' + poison,section:'默认值',start_line:2,end_line:3,source_commit:shaA};
  const finish = (request, status='answered') => {
    request.status=status;
    if (status === 'answered') {
      request.answer={status,statements:[{text:'仅据资料回答 ' + poison,evidence_refs:[]}],limitations:['资料版本不证明运行配置']};
      request.citations=[citation];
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
    }
    if (url.pathname==='/api/docs/collection') {
      if (req.method==='POST') {
        assert.deepEqual(body.paths,['README.md']);
        Object.assign(state,{active_snapshot:A,source_commit:shaA,scope:['README.md'],authorized:body.authorize_generation,generation:{available:true,reason:'可尝试受限生成'}});
        newConversation(A);
      }
      return send(200,state);
    }
    if (url.pathname==='/api/docs/authorization') {state.authorized=body.authorize_generation;return send(200,state);}
    if (url.pathname==='/api/docs/conversations') {for (const item of state.conversations) {item.readonly=true;conversations.get(item.conversation_id).readonly=true;}return send(200,newConversation(state.active_snapshot));}
    if (url.pathname.startsWith('/api/docs/conversations/')) return send(200,conversations.get(url.pathname.split('/').pop()));
    if (url.pathname==='/api/docs/refresh') {
      assert.equal(body.expected_snapshot,A);
      for(const item of state.conversations){item.readonly=true;conversations.get(item.conversation_id).readonly=true;}
      state.active_snapshot=B;state.source_commit=shaB;newConversation(B);refreshed=true;return send(200,state);
    }
    if (url.pathname==='/api/docs/questions') {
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
      if (value.question==='first' && requestReads>=3) {
        value.warnings=['早期摘要未使用，仅依据近期窗口'];
        finish(value);
        conversations.get(value.conversation_id).summary={text:'历史摘要 ' + poison,covered_turn_ids:['synthetic-early-turn']};
      }
      if (value.question==='old pending' && refreshed) finish(value);
      return send(200,value);
    }
    if (url.pathname==='/api/docs/citations/fixed-source') return send(200,{...citation,text:'原文 <script>window.__injected=true</script>\n默认值180秒'});
    return send(404,{error:'Unknown fixture API'});
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const origin='http://127.0.0.1:'+server.address().port;
  let browser, socket, nextId=0;
  const waiting=new Map(), errors=[];
  const call=(method,params={})=>new Promise((resolve,reject)=>{const id=++nextId;waiting.set(id,{resolve,reject});socket.send(JSON.stringify({id,method,params}));});
  const evaluate=async expression=>{
    const result=await call('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
    if(result.exceptionDetails)throw new Error(result.exceptionDetails.text);return result.result.value;
  };
  const waitFor=async(expression,label,timeout=10000)=>{
    const until=Date.now()+timeout;while(Date.now()<until){if(await evaluate(expression))return;await sleep(80);}throw new Error('Timed out: '+label);
  };
  try {
    browser=spawn(browserPath,['--headless=new','--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-component-update','--disable-sync','--remote-debugging-port=0','--user-data-dir='+directory,'about:blank'],{windowsHide:true,stdio:'ignore'});
    const portFile=path.join(directory,'DevToolsActivePort');
    for(let n=0;n<120&&!fs.existsSync(portFile);n++)await sleep(80);
    assert(fs.existsSync(portFile),'Browser debugging port unavailable');
    const port=fs.readFileSync(portFile,'utf8').split(/\r?\n/)[0];
    const tabs=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
    socket=new WebSocket(tabs.find(tab=>tab.type==='page').webSocketDebuggerUrl);
    await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});
    socket.addEventListener('message',event=>{
      const value=JSON.parse(event.data);
      if(value.id){const entry=waiting.get(value.id);if(entry){waiting.delete(value.id);value.error?entry.reject(new Error(value.error.message)):entry.resolve(value.result);}}
      if(value.method==='Runtime.exceptionThrown')errors.push(value.params.exceptionDetails.text);
    });
    await call('Runtime.enable');await call('Page.enable');await call('Page.navigate',{url:origin+'/docs'});
    await waitFor("document.querySelector('#generation-status')?.textContent.includes('CLI待核验')",'initial unavailable status');
    assert.equal(await evaluate("document.querySelector('#ask').disabled"),true);
    assert.equal(await evaluate('Boolean(window.__injected)'),false);
    await evaluate("document.querySelector('#commit').value='main';document.querySelector('#paths').value='README.md';document.querySelector('#authorize').checked=true;document.querySelector('#collection-form').requestSubmit()");
    await waitFor("!document.querySelector('#ask').disabled",'collection ready');
    await evaluate("document.querySelector('#question').value='first';document.querySelector('#question-form').requestSubmit()");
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
    await waitFor("document.querySelector('#source-text').textContent.includes('默认值180秒')",'source read');
    assert.equal(await evaluate("document.querySelector('#source-text script')===null"),true);
    await evaluate("document.querySelector('#question').value='old pending';document.querySelector('#question-form').requestSubmit()");
    await waitFor("!document.querySelector('#stop').disabled",'pending request');
    await evaluate("document.querySelector('#commit').value='new';document.querySelector('#refresh-collection').click()");
    await waitFor("document.querySelector('#collection-version').textContent==='"+shaB+"'",'refresh B');
    await waitFor("!document.querySelector('#ask').disabled",'old A request ends');
    assert.equal(await evaluate("document.querySelector('#transcript').textContent.includes('old pending')"),false,'A response must not appear in B');
    assert.equal(await evaluate("document.querySelector('#summary-panel').hidden"),true,'B starts without A summary');
    await evaluate("document.querySelector('#question').value='stop me';document.querySelector('#question-form').requestSubmit()");
    await waitFor("!document.querySelector('#stop').disabled",'stop available');
    await evaluate("document.querySelector('#stop').click()");
    await waitFor("document.querySelector('#transcript').textContent.includes('本次已停止')",'cancelled outcome');
    await waitFor("!document.querySelector('#ask').disabled",'cancelled controls');
    await evaluate("document.querySelector('#authorize').checked=false;document.querySelector('#save-authorization').click()");
    await waitFor("document.querySelector('#generation-status').textContent.includes('尚未授权')",'revoke authorization');
    assert.equal(await evaluate("document.querySelector('#ask').disabled"),true);
    await evaluate("document.querySelector('#authorize').checked=true;document.querySelector('#save-authorization').click()");
    await waitFor("!document.querySelector('#ask').disabled",'authorize existing collection');
    await evaluate("document.querySelector('#conversation-select').value='conversation1';document.querySelector('#conversation-select').dispatchEvent(new Event('change'))");
    await waitFor("document.querySelector('#conversation-status').textContent.includes('只读')",'old conversation read only');
    assert.equal(await evaluate("document.querySelector('#ask').disabled"),true);
    await evaluate("document.querySelector('.source-button').click()");
    await waitFor("document.querySelector('#source-version').textContent==='"+shaA+"'",'old citation remains A');
    await call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});
    assert.equal(await evaluate('document.documentElement.scrollWidth<=window.innerWidth'),true,'mobile layout must fit');
    assert.equal(await evaluate('Boolean(window.__injected)'),false);
    assert.deepEqual(errors,[]);
    assert.equal(calls.filter(x=>x.method==='POST'&&x.path==='/api/docs/questions').length,3);
    console.log(JSON.stringify({passed:true,browser:'Chromium CDP',model_calls:0,database_access:false,cases:['unavailable','authorization','single submit after read failure','plain-text XSS','fixed citation','refresh isolation','stop','old readonly history','mobile'],question_posts:3}));
  } finally {
    if(socket?.readyState===WebSocket.OPEN){try{await call('Browser.close');}catch(_){}socket.close();}
    if(browser){for(let n=0;n<50&&browser.exitCode===null;n++)await sleep(100);if(browser.exitCode===null)browser.kill();}
    await new Promise(resolve=>server.close(resolve));
    const target=path.resolve(directory),parent=path.resolve(os.tmpdir());
    assert.equal(path.dirname(target),parent);assert(path.basename(target).startsWith('c2-docs-panel-'));
    fs.rmSync(target,{recursive:true,force:true,maxRetries:5,retryDelay:100});
  }
}
main().catch(error=>{console.error(error.stack||error);process.exitCode=1;});
