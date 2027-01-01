// The browser smoke test uses the same synthetic task. No native calls or database.
const assert = require('node:assert/strict');

function proposal() {
  return {
    state:{job_id:'job', phase:'waiting_user', used:5, round_limit:20,
      questions:'["不应当作普通问题"]', reason:'PRIVATE_ERROR'},
    request:'请先登记两组统计资料，再计算并复核。',
    plan:{owner_id:'deepseek-harness', final_responder_id:'codex', tasks:[
      {task_id:'old', agent_id:'deepseek-harness', instruction:'登记两组统计资料。'}
    ]},
    completed_task_ids:['old'],
    correction:{status:'pending', generation:'proposal-1', candidate_version:'version-A',
      basis:'已选排队时间。', scope:'只授权 Grok 基于登记和计算结果复核。', required_rounds:4, timed:true,
      tasks:[
        {task_id:'calc', agent_id:'deepseek-harness', instruction:'计算甲乙的排队时间差。\n记录计算依据与结果。', depends_on:['old']},
        {task_id:'review', agent_id:'grok', instruction:'独立复核计算过程与统计口径。', depends_on:['calc']}
      ]},
    deadline:{generation:'proposal-1', issued_ms:100000, issued_upper_ms:100100,
      deadline_ms:280000, decision:'pending', clock_untrusted:false, receipts:[]}
  };
}
module.exports = {proposal};

async function run() {
  const {environment} = require('./test_frontend.cjs');
  const page = environment(true);
  let task = page.context.task = proposal();
  const calls = [];
  let reply = async () => ({ok:true, json:async () => ({})});
  page.context.crypto.randomUUID = () => 'operation-' + (calls.length + 1);
  page.context.fetch = (path, options) => {
    assert.equal(path, '/api/collaboration/action');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers['X-Capability-Token'], page.run('capabilityToken'));
    calls.push(JSON.parse(options.body));
    return reply();
  };
  page.run('refreshAll=async()=>renderCollaboration([task],selectedConversation)');
  const render = () => page.run('renderCollaboration([task],selectedConversation)');
  const card = () => page.run('collaborationRoot.children[0]');
  const text = () => card().descendants().map(n => n.textContent).join('\n');
  const button = label => card().descendants().find(n => n.tag === 'button' && n.textContent === label);
  const confirm = () => button('确认这份分工');
  const decline = () => button('不执行，按已有成果结束');

  task.state.phase = 'working';
  task.correction.status = 'correcting';
  task.stop_control = {kind:'stop',proof:'current',message_ids:[]};
  render();
  assert.match(text(), /正在纠正分工（1\/1）/);
  assert.match(text(), /已保留/);
  assert.doesNotMatch(text(), /PRIVATE_ERROR|独立复核|等待你回答|回答已受理/);
  assert.equal(card().querySelector('button'), button('结束整项协作…'));
  assert.ok(button('结束整项协作…'));
  assert.equal(confirm(), undefined);
  task = page.context.task = proposal();
  task.correction.tasks[0].instruction += '<img onerror=bad>' + '长'.repeat(4096) + '指令末尾';
  render();
  assert.match(page.nodes.get('task-count').textContent, /1 份分工待确认/);
  assert.equal(card().querySelector('textarea'), null);
  assert.equal(button('按当前成果给结论'), undefined);
  assert.doesNotMatch(text(), /普通问题|PRIVATE_ERROR/);
  for (const term of [task.request, task.correction.basis, task.correction.scope,
    ...task.correction.tasks.map(t => t.instruction), 'Grok', 'DeepSeek Harness', 'Codex',
    '依赖 old 完成', '依赖 calc 完成', '剩余 15 轮', '继续需 4 轮']) assert.ok(text().includes(term), term);
  assert.equal(confirm().disabled, true, 'synchronization required before timed choice');
  page.run('synchronizeServerClock(124000,performance.now())');
  assert.match(text(), /剩余确认时间 02:36/);
  let release;
  reply = () => new Promise(resolve => {release=resolve;});
  const submitting = confirm().onclick();
  await decline().onclick();
  await confirm().onclick();
  assert.deepEqual(calls, [{job_id:'job',conversation_id:'default',operation_id:'operation-1',
    action:'confirm_correction',question_generation:'proposal-1',candidate_version:'version-A'}]);
  release({ok:false, json:async () => ({code:'insufficient_budget',error:'PRIVATE_ERROR'})});
  await submitting;
  assert.match(text(), /请调高轮次上限后重新确认/);
  assert.doesNotMatch(text(), /PRIVATE_ERROR/);
  const stale = confirm();
  const limit = card().querySelector('input');
  limit.value = '25';
  task.state.round_limit = 25;
  reply = async () => ({ok:true, json:async () => ({})});
  await button('调整上限').onclick();
  assert.deepEqual(calls[1], {job_id:'job',conversation_id:'default',operation_id:'operation-2',
    action:'set_limit',content:'',round_limit:25});
  await stale.onclick();
  assert.equal(calls.length, 2, 'adjustment and stale controls cannot approve');
  await confirm().onclick();
  assert.deepEqual(calls[2], {...calls[0],operation_id:'operation-3'});
  assert.ok(decline().disabled && confirm().disabled);
  assert.doesNotMatch(text(), /分工已确认|已启动/);
  page.run('resetCollaboration(selectedConversation)');
  render();
  page.advance(155999);
  page.run('updateCountdowns()');
  assert.match(text(), /剩余确认时间 00:01/);
  page.advance(1);
  await confirm().onclick();
  assert.equal(calls.length, 3);
  assert.match(text(), /确认期限已到/);
  assert.ok(decline().disabled && confirm().disabled);
  task.deadline.clock_untrusted = true;
  render();
  assert.equal(confirm(), undefined);
  task.correction.timed = false;
  render();
  assert.match(text(), /等待你确认，不计时/);
  assert.equal(card().querySelector('.deadline-countdown'), null);
  assert.equal(card().querySelector('.deadline-details'), null);
  reply = async () => {throw Error('PRIVATE_ERROR');};
  await decline().onclick();
  assert.deepEqual(calls[3], {...calls[0],action:'reject_correction',operation_id:'operation-4'});
  assert.match(text(), /无法确认提交结果/);
  assert.doesNotMatch(text(), /PRIVATE_ERROR/);
  assert.ok(confirm().disabled);
  for (const omit of [
    t => delete t.completed_task_ids, t => delete t.correction.candidate_version,
    t => delete t.request, t => t.completed_task_ids = ['unrelated'],
    t => delete t.state.round_limit, t => t.correction.tasks[0].depends_on = ['   '],
    t => delete t.correction.tasks[0].instruction, t => delete t.correction.scope,
    t => delete t.correction.basis, t => delete t.deadline,
    t => t.deadline.generation = 'previous', t => t.management_closed = true
  ]) {
    page.context.task = proposal();
    omit(page.context.task);
    render();
    assert.equal(confirm(), undefined);
    assert.equal(decline(), undefined);
    assert.equal(card().querySelector('textarea'), null);
  }
  page.context.task = task;
  task.incomplete_delivery = {completed:1, failed:1, cancelled:0, other:0};
  for (const [status,phase,message] of [
    ['received','waiting_user','已收选择，正在核对'],
    ['frozen','waiting_user','分工暂不可用'], ['failed','failed','纠正失败，未启动复核'],
    ['expired','completed','已过期，只交付已核实成果'], ['rejected','completed','新增工作未执行'],
    ['applied','working','分工已确认，等待派发'], ['approved_auto','working','已核对原批准范围']
  ]) {
    task.correction.status = status;
    task.correction.message = message;
    task.state.phase = phase;
    task.state.reason = '';
    render();
    assert.ok(text().includes(message));
    if (phase === 'completed') {
      assert.match(text(), /已按已有成果结束/);
      assert.doesNotMatch(text(), /已交付|部分交付/);
    }
    assert.doesNotMatch(text(), /任务未完成|失败 1 项/);
    assert.equal(confirm(), undefined);
    assert.equal(card().querySelector('textarea'), null);
    assert.doesNotMatch(text(), /指令末尾|已启动/);
  }
  delete task.correction;
  delete task.incomplete_delivery;
  task.state.phase = 'failed';
  task.failure_message = 'Grok 没有对应任务，本次邀请未生效。';
  task.state.reason = 'PRIVATE_ERROR';
  render();
  assert.match(text(), /邀请未生效/);
  assert.match(text(), /只安排剩余工作/);
  assert.doesNotMatch(text(), /PRIVATE_ERROR/);
  assert.equal(button('清理残留执行…'), undefined);
  task.cleanup_pending = true;
  task.stop_control = {kind:'cleanup',proof:'current',message_ids:[]};
  render();
  assert.ok(button('清理残留执行…'));
  task.cleanup_pending = false;
  render();
  assert.equal(card().querySelector('button'), null);
  // REQ-020. A completed task refreshes in place when evidence arrives.
  task.state.phase = 'completed';
  task.state.reason = '';
  delete task.failure_message;
  render();
  assert.match(text(), /可能涉及文件修改/);
  task.file_notice = '';
  task.spec_summary = '本次未核对项目规范';
  render();
  assert.equal(text().split('本次未核对项目规范').length, 2);
  assert.doesNotMatch(text(), /未自动回退|可能涉及文件修改|写入结果待核对/);
  task.spec_summary = '负责人已核对 · 单位规范';
  render();
  assert.equal(text().split('负责人已核对 · 单位规范').length, 2);
  assert.doesNotMatch(text(), /已遵守|本次未核对/);
  task.spec_summary = '项目规范待核对';
  task.file_notice = '文件写入结果待核对。';
  render();
  assert.match(text(), /项目规范待核对/);
  assert.match(text(), /文件写入结果待核对/);
  assert.doesNotMatch(text(), /未自动回退|本次未核对|负责人已核对/);
  task.file_notice = '实际改动未自动回退。';
  render();
  assert.match(text(), /实际改动未自动回退/);
  assert.doesNotMatch(text(), /文件写入结果待核对|可能涉及文件修改/);
  delete task.completed_task_ids;
  render();
  assert.match(text(), /已交付/);
  task.incomplete_delivery = {completed:0, failed:1, cancelled:0, other:0};
  render();
  assert.match(text(), /任务未完成/);
  assert.match(text(), /完成 0 项，失败 1 项，取消 0 项/);
  assert.doesNotMatch(text(), /已交付|部分交付|待核对 0 项/);
  task.incomplete_delivery = {completed:1, failed:1, cancelled:2, other:1};
  task.state.reason = '最终答复调用失败，工作台已按已有成果收尾，未自动重试。';
  render();
  assert.match(text(), /部分交付/);
  assert.match(text(), /最终答复调用失败/);
  assert.match(text(), /完成 1 项，失败 1 项，取消 2 项，待核对 1 项/);
  assert.match(text(), /实际改动未自动回退/);
  assert.doesNotMatch(text(), /已交付|任务未完成/);
  assert.equal(card().querySelector('button'), null);
  task.state.phase = 'blocked';
  task.state.questions = '[]';
  task.state.reason = '仍有任务待处理。';
  task.task_states = {old:'失败'};
  render();
  assert.match(text(), /受阻/);
  assert.match(text(), /完成 1 项，失败 1 项/);
  assert.match(text(), /失败.*登记两组统计资料/);
  assert.doesNotMatch(text(), /已交付|部分交付|需要你回答/);
  assert.ok(button('补充说明并继续') && button('按当前成果给结论'));
  task.state.questions = '["请补充时间"]';
  render();
  assert.match(text(), /需要你回答：请补充时间/);
  assert.ok(button('提交回答并继续'));
  console.log('PASS correction, confirmation, budgets, stale controls, expiration, failure and disclosure');
}
if (require.main === module) run().catch(error => { console.error(error); process.exitCode=1; });
