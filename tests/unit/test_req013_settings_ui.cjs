// Execute the shipped page against synthetic menu data, without a service or Agent.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const html = require('node:fs').readFileSync(0, 'utf8');

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.textContent = '';
  }
  append(...items) { this.children.push(...items); }
  replaceChildren() { this.children = []; }
  descendants() { return this.children.flatMap(child => [child, ...child.descendants()]); }
  querySelector(tag) { return this.descendants().find(child => child.tag === tag); }
  setAttribute(key, value) { this[key] = value; }
  addEventListener(key, fn) { this[key] = fn; }
}

function environment() {
  const [markup, inline] = html.split('<script>');
  const nodes = new Map([...markup.matchAll(/<(\w+)[^>]*\bid="([^"]+)"/g)].map(m => [m[2], new Element(m[1])]));
  const document = new Element('document');
  document.getElementById = id => nodes.get(id);
  document.createElement = tag => new Element(tag);
  const window = {matchMedia:()=>({matches:false})};
  const context = vm.createContext({document, window, AbortController, setTimeout, clearTimeout});
  const run = code => vm.runInContext(code, context);
  run(inline.split('// WORKBENCH_STARTUP')[0]);
  document.DOMContentLoaded();
  return {context,nodes,run};
}

async function testModelSettings() {
  const {context, nodes, run} = environment();
  const node = name => nodes.get('model-' + name);
  const card = i => node('cards').children[i];
  const hint = i => card(i).descendants().find(n => n.className?.split(' ').includes('model-hint'));
  function assertQuietUltra() {
    assert.equal(fields(0)[1].value,'ultra');
    assert.equal(hint(0).textContent,'');
    assert.equal(hint(0).className,'model-hint');
  }
  const fields = i => card(i).descendants().filter(n => n.tag==='select');
  const reset = i => card(i).descendants().filter(n => n.tag==='button')[1];
  const cardText = i => card(i).descendants().map(n => n.textContent).join(' ');
  const option = (select, value) => select.children.find(item => item.value === value);
  const levels = i => fields(i)[1].children.filter(item => !item.disabled).map(item => item.value);
  function choose(select, value) {
    assert(!select.disabled, 'field is disabled: ' + value);
    const item = option(select, value);
    assert(item && !item.disabled, 'unavailable selection: ' + value);
    select.value = value;
    select.onchange();
  }
  const ids = ['codex','deepseek-harness','grok'];
  const dsh = 'deepseek-harness';
  const basic = ['low','medium','high'];
  const deepseek = ['off','low','high','max'];
  const snapshot = {
    version:1, revision:12, reset_allowed:false, parallel_notice:'受限双路',
    agents:Object.fromEntries(ids.map(id => [id, {model:'default', effort:'default'}])),
    options:{
      codex:{models:['gpt-6.3-astra','gpt-6.1-sol'], version:'0.177.3', available:true,
        efforts_by_model:{default:basic, 'gpt-6.3-astra':[...basic,'xhigh','max','ultra'], 'gpt-6.1-sol':basic},
        source:'本机模型缓存', notice:'', binding_token:'opaque-codex',
        last:{model:'gpt-6.1-sol',effort:'default',observed:null}},
      [dsh]:{models:['deepseek-v4-pro','deepseek-flash'], version:'0.2.2-rc.1', available:true,
        efforts_by_model:{default:[], 'deepseek-v4-pro':deepseek,'deepseek-flash':deepseek},
        source:'已核验的客户端版本', notice:'账号可用范围以客户端为准。', binding_token:'opaque-deepseek-harness', last:null},
      grok:{models:[], version:'未知', available:false, efforts_by_model:{default:[]},
        source:'版本未验证', notice:'', binding_token:'opaque-grok',
        last:{model:'grok-4.7',effort:'high',observed:'other'}}
    }
  };
  snapshot.agents.grok = {model:'grok-4.7',effort:'high'};
  let submits = 0, saveError = null, confirmed = false;
  const calls = [];
  context.fetch = async (path, init) => {
    assert.equal(init.headers['X-Capability-Token'],'__CAPABILITY_TOKEN__');
    calls.push(path);
    const ok = data => ({ok:true,json:async()=>structuredClone(data)});
    if (path==='/api/model-settings?conversation_id=a%20%26b') {
      assert.equal(init.cache,'no-store');
      return ok(snapshot);
    }
    assert.equal(init.method,'POST');
    assert.equal(init.headers['Content-Type'],'application/json');
    const body = JSON.parse(init.body);
    if (path==='/api/model-session-reset') {
      if (body.agent_id === 'deepseek-harness') {
        assert.equal(body.binding_token,'opaque-deepseek-harness');
        return {ok:false,status:409,json:async()=>({error:'绑定已变化'})};
      }
      assert.deepEqual(body,{agent_id:'codex',conversation_id:'a &b',revision:13,binding_token:'opaque-new'});
      return ok({ok:true});
    }
    assert.equal(path,'/api/model-settings');
    submits++;
    if (saveError) return {ok:false,status:saveError.status,json:async()=>({error:saveError.message})};
    assert.equal(body.revision,snapshot.revision);
    assert.equal(body.version,1);
    assert.deepEqual(Object.keys(body).sort(),['agents','revision','version']);
    body.revision++;
    Object.assign(snapshot,body);
    return ok(body);
  };
  node('dialog').showModal = () => { node('dialog').open=true; };
  node('dialog').close = () => { node('dialog').open=false; };
  context.window.confirm = () => confirmed;
  run("selectedConversation='a &b'");
  await node('open').onclick();
  assert.equal(node('cards').children.length,3,node('status').textContent);
  assert.equal(node('parallel').textContent,'受限双路');
  assert.equal(node('save').disabled,true);
  assert.equal(reset(0).disabled,true);
  assert.equal(fields(1)[1].disabled,true);
  assert.equal(fields(2)[0].disabled,true);
  assert.equal(fields(2)[0].value,'grok-4.7');
  assert.equal(option(fields(2)[0],'grok-4.7').disabled,true);
  assert.match(cardText(2),/版本未验证.*暂未开放自选.*已过期/);
  assert.match(cardText(0),/0\.177\.3.*本机模型缓存.*GPT 6\.3 Astra/);
  assert.match(cardText(1),/账号可用范围以客户端为准.*DeepSeek V4 Pro.*请先选择具体模型/);
  assert(card(0).descendants().some(n=>n.textContent.includes('客户端记录的型号 未知')));
  assert(card(2).descendants().some(n=>n.textContent.includes('客户端记录的型号 other')));
  assert(card(2).descendants().some(n=>n.textContent.includes('与请求名称不同')));
  assert(!card(0).descendants().some(n=>n.textContent.includes('与请求名称不同')));
  assert.deepEqual(levels(0),['default',...basic]);
  choose(fields(0)[0],'gpt-6.3-astra');
  assert.deepEqual(levels(0),['default',...basic,'xhigh','max','ultra']);
  assert.equal(option(fields(0)[1],'xhigh').textContent,'极高');
  choose(fields(0)[1],'ultra');
  assertQuietUltra();
  choose(fields(0)[0],'gpt-6.1-sol');
  assert.equal(fields(0)[1].value,'default');
  assert.doesNotMatch(cardText(0),/Ultra/);
  assert.match(node('status').textContent,/不支持.*Ultra.*跟随默认/);
  choose(fields(0)[1],'high');
  choose(fields(0)[0],'gpt-6.3-astra');
  assert.equal(fields(0)[1].value,'high','retain a compatible effort');
  choose(fields(0)[1],'ultra');
  choose(fields(1)[0],'deepseek-flash');
  assert.deepEqual(levels(1),['default',...deepseek]);
  assert.equal(option(fields(1)[1],'off').textContent,'关闭');
  assert.doesNotMatch(cardText(1),/请先选择具体模型/);
  choose(fields(1)[1],'off');
  card(2).querySelector("button").onclick();
  assert.doesNotMatch(cardText(2),/使用前请重新选择/);
  assert.equal(node('save').disabled,false,'busy conversations still allow preference changes');
  await node('reload').onclick();
  assert.equal(calls.length,1,'cancelling refresh keeps edits without any read or write');
  assert.equal(fields(0)[1].value,'ultra');
  node('close').onclick();
  assert.equal(node('dialog').open,true,'cancel keeps edits');
  const saving = node('save').onclick();
  assert.equal(node('save').disabled,true);
  await saving;
  assert.match(node('status').textContent,/已保存/);
  assert.deepEqual(snapshot.agents,{
    codex:{model:'gpt-6.3-astra',effort:'ultra'}, [dsh]:{model:'deepseek-flash',effort:'off'},
    grok:{model:'default',effort:'default'}
  });
  assert.equal(calls.length,2,'save must never reset a session');
  snapshot.reset_allowed=true;
  snapshot.options.codex.binding_token='opaque-new';
  delete snapshot.options.grok.binding_token;
  await node('reload').onclick();
  assert.equal(fields(1)[0].value,'deepseek-flash');
  assert.equal(fields(1)[1].value,'off');
  assertQuietUltra();
  assert.equal(reset(0).disabled,false);
  assert.equal(reset(2).disabled,true,'a missing binding token must block reset');
  await reset(0).onclick();
  assert.equal(calls.length,3,'cancel must not unbind');
  confirmed=true;
  await reset(0).onclick();
  assert.match(node('status').textContent,/页面消息已保留/);
  assert.equal(reset(0).disabled,true);
  assert.equal(reset(1).disabled,false);
  snapshot.options['deepseek-harness'].binding_token='changed-behind-panel';
  await reset(1).onclick();
  assert.match(node('status').textContent,/绑定已变化.*重新加载/);
  assert.equal(reset(1).disabled,true);
  assert.equal(calls.length,5,'never silently refresh and detach a newer binding');
  await node('reload').onclick();
  choose(fields(1)[0],'deepseek-v4-pro');
  assert.equal(fields(1)[1].value,'off');
  assert.equal(reset(1).disabled,true,'save or discard first');
  saveError={status:409,message:'版本已更新'};
  await node('save').onclick();
  assert.match(node('status').textContent,/版本已更新.*重新加载/);
  assert.equal(node('save').disabled,true);
  assert.equal(submits,2,'no automatic retry');
  await node('reload').onclick();
  assert.equal(fields(1)[0].value,'deepseek-flash');
  for (const [model, observed, warning] of [
    ['grok-4.7','grok-4.7-build',false], ['grok-4.6','grok-4.6-build',false],
    ['grok-4.7','grok-4.6-build',true], ['grok-4.8','grok-4.8-build',true]
  ]) {
    snapshot.options.grok.last = {model,effort:'default',observed};
    await node('reload').onclick();
    assert(card(2).descendants().some(n=>n.textContent.includes('客户端记录的型号 ' + observed)));
    assert.equal(card(2).descendants().some(n=>n.textContent.includes('与请求名称不同')),warning);
  }
  saveError=null;
  Object.assign(snapshot.options.grok, {
    version:'1.0.77', available:true, source:'本机模型缓存', models:['grok-4.7','grok-4.5'],
    efforts_by_model:{default:basic,'grok-4.7':[...basic,'xhigh'],'grok-4.5':basic}
  });
  snapshot.options.codex.efforts_by_model['gpt-6.3-astra']=basic;
  await node('reload').onclick();
  assert.equal(submits,2,'refresh never writes');
  assert.equal(fields(0)[1].value,'ultra');
  assert.equal(option(fields(0)[1],'ultra').disabled,true);
  assert.match(hint(0).textContent,/已过期.*使用前请重新选择/);
  assert.match(hint(0).className,/model-warning/);
  assert.equal(node('save').disabled,true);
  choose(fields(2)[0],'grok-4.7');
  choose(fields(2)[1],'xhigh');
  choose(fields(2)[0],'grok-4.5');
  assert.deepEqual(levels(2),['default',...basic]);
  assert.equal(fields(2)[1].value,'default');
  assert.match(node('status').textContent,/不支持.*极高/);
  await node('save').onclick();
  assert.match(node('status').textContent,/已保存/);
  assert.deepEqual(snapshot.agents.grok,{model:'grok-4.5',effort:'default'});
  assert.deepEqual(snapshot.agents.codex,{model:'gpt-6.3-astra',effort:'ultra'},'preserve the other stale selection');
  snapshot.options.grok.efforts_by_model = {default:[],'grok-4.7':[]};
  snapshot.options.grok.models = ['grok-4.7'];
  await node('reload').onclick();
  assert.equal(fields(2)[0].value,'grok-4.5','a removed model stays visible');
  assert.equal(fields(2)[1].disabled,true);
  choose(fields(2)[0],'grok-4.7');
  assert.equal(fields(2)[1].disabled,true);
  assert.match(cardText(2),/仅支持跟随客户端默认强度/);
  card(0).querySelector('button').onclick();
  assert.equal(fields(0)[0].value,'default');
  assert.deepEqual(levels(0),['default',...basic]);
  assert.equal(hint(0).textContent,'');
  assert.equal(hint(0).className,'model-hint');
  card(1).querySelector('button').onclick();
  assert.equal(fields(1)[1].disabled,true);
  assert.deepEqual(levels(1),['default']);
  await node('save').onclick();
  assert.deepEqual(snapshot.agents.codex,{model:'default',effort:'default'});
  assert.deepEqual(snapshot.agents[dsh],{model:'default',effort:'default'});
  choose(fields(0)[0],'gpt-6.3-astra');
  Object.assign(snapshot.options.codex,{
    models:[],efforts_by_model:{default:[]},source:'目录暂不可用',notice:'无法核对本机模型目录或版本。'
  });
  saveError={status:400,message:'当前客户端目录不支持指定的模型或推理强度。'};
  await node('save').onclick();
  assert.match(node('status').textContent,/不支持.*刷新可用模型/);
  assert.equal(fields(0)[0].value,'gpt-6.3-astra','do not silently switch after rejection');
  assert.equal(node('save').disabled,true);
  assert.equal(snapshot.agents.codex.model,'default');
  await node('reload').onclick();
  assert.equal(submits,5,'a revoked option is not retried');
  assert.match(cardText(0),/目录暂不可用.*无法核对本机模型目录或版本/);
  assert.equal(fields(0)[0].disabled,true);
  assert.equal(fields(0)[0].value,'default');
  assert.equal(fields(1)[0].disabled,false,'an unavailable catalog is agent-local');
  const installed = snapshot.options[dsh];
  snapshot.agents[dsh] = {model:'deepseek-v4-pro', effort:'max'};
  snapshot.options[dsh] = {...installed, models:[], efforts_by_model:{default:[]},
    version:'未检测到', available:false, source:'客户端不可用', notice:'未找到 dsh 命令。'};
  await node('reload').onclick();
  assert.match(cardText(1),/未找到 dsh 命令.*暂不可用.*原选择已保留/);
  assert.doesNotMatch(cardText(1),/已过期/);
  assert.equal(fields(1)[0].disabled,true);
  snapshot.options[dsh] = {...installed,version:'0.3.0-rc.3'};
  await node('reload').onclick();
  assert.equal(fields(1)[0].disabled,false);
  assert.equal(fields(1)[0].value,'deepseek-v4-pro');
  assert.equal(fields(1)[1].value,'max');
  assert.equal(submits,5,'reinstall and refresh do not rewrite preferences');
  node('close').onclick();
  assert.equal(node('dialog').open,false);
  context.fetch = async () => { throw new Error('连接中断'); };
  await node('open').onclick();
  assert.match(node('status').textContent,/连接中断.*重新加载/);
  assert.equal(node('cards').children.length,0);
  assert.equal(node('save').disabled,true);
  assert.equal(node('reload').disabled,false);
}
testModelSettings().catch(error => { console.error(error); process.exitCode = 1; });
