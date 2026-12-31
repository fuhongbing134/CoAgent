// Run with COAGENT_PLAYWRIGHT_MODULE and COAGENT_BROWSER_EXECUTABLE as in unified_progress_runtime.cjs.
// Every URL, including the shipped HTML page, is fulfilled locally. No service or live session.
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const {chromium} = require(process.env.COAGENT_PLAYWRIGHT_MODULE || 'playwright');
const {proposal} = require('../unit/test_c02_ui.cjs');

async function main() {
  const pageHTML = execFileSync(process.argv[2] || 'python', ['-B', '-I', '-X', 'utf8', '-c',
    'import os,sys;sys.path.insert(0,os.getcwd());from workbench.web.page import PAGE;print(PAGE)'],
    {encoding:'utf8', windowsHide:true, cwd:path.resolve(__dirname, '../..')});
  const browser = await chromium.launch({headless:true, executablePath:process.env.COAGENT_BROWSER_EXECUTABLE});
  try {
    const page = await browser.newPage({viewport:{width:1280,height:900}});
    page.setDefaultTimeout(5000);
    const errors = [], posts = [];
    page.on('pageerror', e => errors.push(e.message));
    let task = proposal(), now = 124000;
    const message = {id:1, source:'workbench', status:'pending', sender_id:'deepseek-harness', content:'',
      execution_progress:{run_id:'run',events:[{lane:'process',seq:1,text:'已核对资料'}]}};
    await page.route('**/*', route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.origin !== 'http://127.0.0.1') return route.abort();
      switch (url.pathname) {
        case '/': return route.fulfill({contentType:'text/html; charset=utf-8', body:pageHTML});
        case '/api/agents': return route.fulfill({json:{agents:[{agent_id:'deepseek-harness'}],
          codex_cli_available:true, dsh_cli_available:true, grok_cli_available:true}});
        case '/api/conversations': return route.fulfill({json:{conversations:[]}});
        case '/api/runs': return route.fulfill({json:{runs:[]}});
        case '/api/messages': return route.fulfill({json:{messages:[message]}});
        case '/api/progress/seen': return route.fulfill({json:{accepted:true}});
        case '/api/collaboration/tasks': return route.fulfill({json:{tasks:[task],server_now_ms:now}});
        case '/api/collaboration/action':
          posts.push(request.postDataJSON());
          task.state.phase = 'working';
          task.state.reason = '';
          task.correction = {status:'applied', message:'分工已确认，等待派发'};
          task.deadline.decision = 'answered';
          return route.fulfill({json:{changed:true,task}});
        default: return route.abort();
      }
    });
    const card = page.locator('#collaboration-tasks');
    const confirm = card.getByRole('button',{name:'确认这份分工'});
    await page.goto('http://127.0.0.1/');
    await confirm.waitFor();
    assert.match(await card.innerText(), /剩余确认时间 02:3[56]/);
    assert.match(await page.locator('#messages').innerText(), /已核对资料/);
    assert.doesNotMatch(await page.locator('#messages').innerText(), /protocol_version|invitations/);
    assert.equal(await card.locator('textarea').count(), 0);
    now += 60000;
    await page.reload();
    await confirm.waitFor();
    assert.match(await card.innerText(), /剩余确认时间 01:3[56]/);
    assert.deepEqual(posts, []);
    await confirm.click();
    await card.getByText('分工已确认，等待派发').waitFor();
    assert.equal(posts.length, 1);
    assert.equal(posts[0].action, 'confirm_correction');
    assert.equal(posts[0].candidate_version, 'version-A');
    assert.equal(await confirm.count(), 0);
    assert.doesNotMatch(await card.innerText(), /已开始|已启动/);
    message.status = 'completed';
    message.execution_progress.closed = true;
    const receipt = {protocol_version:1, status:'completed', questions:[],
      plan:{owner_id:'deepseek-harness', final_responder_id:'deepseek-harness', tasks:[]},
      handoff:{original_question:'测试', response_or_changes:'已回答', evidence:'无',
        rejected_alternatives:'无', uncertainties:'无', expected_action:'无'}};
    message.content = '已回答。\n\x60\x60\x60agent-collaboration\n' + JSON.stringify(receipt) + '\n\x60\x60\x60';
    task = proposal();
    task.correction.tasks[1].instruction += '<img src=x onerror=bad>' + 'A'.repeat(200) + '指令末尾';
    task.correction.timed = false;
    delete task.deadline;
    await page.setViewportSize({width:375,height:790});
    await page.reload();
    await page.getByText('1 份分工待确认',{exact:false}).first().waitFor();
    await page.locator('#task-count').click();
    await confirm.waitFor();
    assert.match(await card.innerText(), /等待你确认，不计时/);
    assert.match(await card.innerText(), /指令末尾/);
    assert.equal(await card.locator('img').count(), 0);
    assert.equal(await card.evaluate(node => node.scrollWidth <= node.clientWidth), true);
    assert.equal(await card.locator('.deadline-countdown').count(), 0);
    await confirm.scrollIntoViewIfNeeded();
    assert.ok(await confirm.isEnabled());
    const messages = page.locator('#messages');
    assert.doesNotMatch(await messages.innerText(), /protocol_version|已核对资料/);
    const protocolSummary = messages.locator('[data-part="protocol"] summary');
    assert.equal(await protocolSummary.innerText(), '协作协议');
    await protocolSummary.click();
    assert.match(await messages.innerText(), /protocol_version/);
    await messages.locator('[data-part="process"] summary').click();
    assert.match(await messages.innerText(), /已核对资料/);
    await page.setViewportSize({width:1280,height:900});
    task.state.phase = 'completed';
    task.correction = {status:'expired', message:'确认到期，补充任务未执行。'};
    await page.reload();
    await card.getByText('确认到期，补充任务未执行。').waitFor();
    assert.match(await card.innerText(), /已按已有成果结束/);
    assert.doesNotMatch(await card.innerText(), /已交付|PRIVATE_ERROR|指令末尾/);
    assert.equal(await card.locator('button').count(), 0);
    delete task.correction;
    task.state.phase = 'failed';
    task.cleanup_pending = false;
    task.failure_message = '无法核实上次改动，请检查实际结果。';
    await page.reload();
    await card.getByText(task.failure_message).waitFor();
    assert.match(await card.innerText(), /已保留/);
    assert.doesNotMatch(await card.innerText(), /PRIVATE_ERROR|等待你回答/);
    assert.equal(await card.locator('button').count(), 0);
    delete task.failure_message;
    task.state = {...task.state, phase:'waiting_user', reason:'', questions:'["请选择指标"]'};
    await page.reload();
    await card.getByText('请选择指标', {exact:false}).waitFor();
    assert.equal(await card.locator('textarea').count(), 1);
    assert.equal(await confirm.count(), 0);
    assert.equal(posts.length, 1);
    assert.deepEqual(errors, []);
    console.log('PASS',browser.version(),'desktop + narrow screen, refresh, explicit choice, long instructions and folded history');
  } finally {
    await browser.close();
  }
}
main().catch(error => {console.error(error);process.exitCode=1;});
