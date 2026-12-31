"""Translate the pinned DSH event stream. The host owns the required order."""
from workbench.collaboration.result_order import strict_object, Refusal, check


def events(stdout):
    actual = []
    for line in stdout.split('\n'):
        if not line.strip():
            continue
        try:
            event = strict_object(line)
        except ValueError:
            raise Refusal('event_invalid') from None
        kind = event.get('type')
        if kind in ('session','final'):
            if kind=='final':
                check(event.get('reason')=={'kind':'completed'}, 'final_kind')
                check(isinstance(event.get('text', ''), str), 'final_text')
            actual.append((kind,event.get('sessionId')))
        elif kind=='coagent.seal':
            actual.append((kind,event.get('sessionId'),event.get('ack')))
        elif kind in ('tool_call','tool_result','coagent.ack'):
            value = {'tool_call':'tool','tool_result':'status','coagent.ack':'ack'}[kind]
            actual.append((kind,event.get('callId'),event.get(value)))
        elif kind=='error':
            raise Refusal('event_error')
    return actual


_BRIDGE = r"""import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
export const name = 'workbench-files';
export const inject = ['tools'];
const command = COAGENT_COMMAND;
const allowed = COAGENT_ALLOWED;

export async function apply(ctx) {
  const service = ctx.get('tools');
  const child = spawn(command[0], command.slice(1), {
    shell:false, windowsHide:true, stdio:['pipe','pipe','ignore'],
  });
  let sequence = 0;
  let stopped = false;
  const pending = new Map();
  const failure = () => new Error('Project file operation unavailable. Stop and check the result.');
  // Observe the plugin's pre-decoding stream. Keep one committed tool block per step.
  let root, step, ready, lastAck, sealed=false;
  function need(ok) { if (!ok) throw failure(); }
  function observe({agent,frame:f}) {
    if (stopped) return;
    try {
      if (root===undefined) root=agent;
      need(root===agent && agent.session.header.origin!=='subagent' && !sealed);
      if (f.type==='start') {
        need(!step && !ready && typeof f.attemptId==='string' && f.attemptId);
        step={id:f.attemptId, next:0};
        return;
      }
      need(step && step.id===f.attemptId && f.index===step.next++);
      if (f.type==='end') {
        need(f.outcome.kind==='committed' && step.done);
        if (step.done==='tool-calls') {
          need(step.block?.closed && step.block.name && step.block.call);
          ready=step.block;
        } else {
          need(step.done==='stop' && !step.block && !pending.size && lastAck);
          sealed=true;
          process.stdout.write(JSON.stringify({type:'coagent.seal',sessionId:root.session.id,
            ack:lastAck})+'\n');
        }
        step=undefined;
        return;
      }
      need(f.type==='chunk' && !step.done);
      const c=f.chunk;
      if (c.type==='block-start' && c.blockType==='tool-call') {
        need(!step.block && Number.isSafeInteger(c.index) && c.index>=0);
        step.block={index:c.index,raw:''};
      } else if (c.type==='tool-call-delta') {
        const b=step.block;
        need(b && !b.closed && b.index===c.index && typeof c.argumentsDelta==='string');
        if (c.name!==undefined) { need(!b.name || b.name===c.name); b.name=c.name; }
        if (c.id!==undefined) { need(!b.call || b.call===c.id); b.call=c.id; }
        b.raw+=c.argumentsDelta;
        need(b.raw.length<=24576);
      } else if (c.type==='block-end' && step.block?.index===c.index && step.block) {
        need(!step.block.closed);
        step.block.closed=true;
      } else if (c.type==='finish') {
        step.done=c.reason.kind;
      }
    } catch { close(); }
  }
  ctx.on('agent/assistant-stream',observe,{global:true});
  function close() {
    if (stopped) return;
    stopped = true;
    child.stdin.end();
    for (const operation of pending.values()) operation.reject(failure());
    pending.clear();
  }
  child.once('error',close);
  child.once('exit',close);
  child.stdin.on('error',close);
  ctx.effect(() => close);
  const lines = createInterface({input:child.stdout, crlfDelay:Infinity});
  lines.on('line',line => {
    try {
      const response = JSON.parse(line);
      const operation = pending.get(response.id);
      if (response.jsonrpc !== '2.0' || !operation || !response.result) return close();
      pending.delete(response.id);
      operation.resolve(response.result);
    } catch { close(); }
  });
  lines.on('error',close);
  function send(payload) {
    child.stdin.write(JSON.stringify({jsonrpc:'2.0', ...payload}) + '\n');
  }
  async function request(method, params, signal) {
    if (stopped || signal?.aborted) throw failure();
    const id = ++sequence;
    const timeout = setTimeout(close, 15000);
    signal?.addEventListener('abort',close,{once:true});
    try {
      return await new Promise((resolve,reject) => {
        pending.set(id,{resolve,reject});
        send({id,method,params});
      });
    } finally {
      clearTimeout(timeout);
      signal?.removeEventListener('abort',close);
    }
  }
  try {
    const hello = await request('initialize',{protocolVersion:'2024-11-05',capabilities:{},
      clientInfo:{name:'CoAgent',version:'1'}});
    if (hello.serverInfo?.name !== 'workbench_files') throw failure();
    send({method:'notifications/initialized'});
    const {tools} = await request('tools/list',{});
    if (JSON.stringify(tools.map(t => t.name)) !== JSON.stringify(allowed)) throw failure();
    for (const tool of tools) {
      service.register({
        name:tool.name, description:tool.description, parameters:tool.inputSchema,
        output:{schema:{type:'string'}, render:(_,text)=>[{type:'text',text}]},
        async execute(args,exec) {
          const b=ready;
          ready=undefined;
          if (sealed || !b || exec.agent!==root || exec.callId!==b.call || tool.name!==b.name) {
            close();
            throw failure();
          }
          const source={call:b.call,raw:b.raw,session:root.session.id};
          const result = await request('tools/call',{name:tool.name,arguments:args,source},exec.signal);
          const first = result.content?.[0];
          if (result.isError !== false || first?.type !== 'text' || typeof first.text !== 'string') {
            close();
            throw failure();
          }
          need(!sealed && !stopped && typeof result.workbench_ack==='string' && result.workbench_ack);
          lastAck=result.workbench_ack;
          process.stdout.write(JSON.stringify({type:'coagent.ack',callId:b.call,ack:lastAck})+'\n');
          return first.text;
        },
      });
    }
  } catch {
    close();
    throw failure();
  }
}
"""
