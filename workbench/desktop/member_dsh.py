"""DSH 0.3.0-rc.2 explicit tool adapter. No shell or native workspace access.

The public tools service receives the same schemas used by the stdio server.
Only this module knows the host-selected child command. Model output supplies
the arguments to a named file operation, never the executable or process args.
"""
import hashlib
import json

from workbench.adapters import dsh_planning
from workbench.execution.managed_process import ManagedProcess
from .member_packages import MemberError


# Full normalized --dump-config digests: same no-tools headless layer as the
# planning adapter plus this single registration and an exact allow-list.
_CONFIG = {
    "result": "30b28f891fee7eb4604b61985860ce65bab8bdc1d591c9c097be579d4c9c2ac8",
    "read_result": "5d1e2fd73634f127b7fcc7f9699e1bac05b75300094204a996f167921be6617c",
    "read": "7e99caa49ccb8e831c9e0b46044a25a427f41b3676f34f683b30c3efac7c25f1",
    "write": "c3b5cac248232a0ab30ec70e259ac205b8d3d2029506e978ce1bd6012a326635",
}
_UNAVAILABLE = "DeepSeek 文件工具配置未核实，本次未启动。"


def _verify(base, work, env, home, access):
    result = ManagedProcess().run([*base, "--dump-config"], cwd=work, env=env, timeout=25,
                                  capture_limit=2 * 1024 * 1024)
    if (result.outcome != "completed" or result.returncode != 0
            or result.exit_evidence != "confirmed" or result.stderr.strip()):
        raise MemberError(_UNAVAILABLE)
    root = work.parent
    normalized = (result.stdout.decode("utf-8").replace(str(home), "<AUTH>")
                  .replace(str(root), "<ROOT>").replace(root.as_uri(), "<ROOTURI>"))
    if hashlib.sha256(normalized.encode()).hexdigest() != _CONFIG[access]:
        raise MemberError(_UNAVAILABLE)


def prepare(base, work, env, home, tools, broker, *, bridge=None):
    root = work.parent
    artifacts = dsh_planning._policy_files(root, home)
    if broker:
        plugin = root / "workbench-files.mjs"
        overlay = root / "tools.json"
        script = ((bridge or _BRIDGE).replace("COAGENT_ALLOWED", json.dumps(tools))
                  .replace("COAGENT_COMMAND", json.dumps(broker)))
        layer = [{"insert": [{"id": "workbench-files", "name": "./workbench-files.mjs"}]},
                 {"id": "tool-registry-native", "config": {"allow": tools}}]
        for path, contents in ((plugin, script), (overlay, json.dumps(layer))):
            artifacts[path] = contents.encode()
            with path.open("xb") as stream:
                stream.write(artifacts[path])
        base = [*base, "--patch", str(overlay)]
        _verify(base, work, env, home, broker[-1])
    else:
        dsh_planning._probe(base, work, env, home, lambda: False)
    if any(path.is_symlink() or path.read_bytes() != data for path, data in artifacts.items()):
        raise MemberError(_UNAVAILABLE)
    return base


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
          const result = await request('tools/call',{name:tool.name,arguments:args},exec.signal);
          const first = result.content?.[0];
          if (result.isError !== false || first?.type !== 'text' || typeof first.text !== 'string') {
            close();
            throw failure();
          }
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
