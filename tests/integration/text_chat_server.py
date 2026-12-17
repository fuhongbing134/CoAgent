"""One isolated REQ-015 fixture. No real workbench store or CLI invocation."""
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
import argparse
import os
import sys
import tempfile
import threading

REPO = Path(__file__).resolve().parents[2]
if __name__ == '__main__':
    sys.path.insert(0, str(REPO))

FIRST = '请记住本次临时代号为蓝桥，只回复已记住。'
SECOND = '刚才的临时代号是什么？只回答代号。'


class DemoVault:
    """Ephemeral synthetic records only. Never persist keys from a demo."""
    def __init__(self):
        self.record = None

    def read(self):
        return self.record

    def write(self, record):
        self.record = record

    def delete(self):
        self.record = None


class Demo:
    def catalog(self, key):
        return {model: dict(levels=['off', 'low', 'high', 'max'], max_tokens=2048)
                for model in ('deepseek-flash', 'deepseek-v4-pro')}

    def generate(self, key, model, effort, messages, max_tokens, emit, cancel):
        from workbench.api_chat.provider import ProviderError
        if effort != 'off':
            emit('process', '正在核对合成文本。')
        if cancel.wait(9 if messages[-1]['content'] == 'stop' else 1.3):
            raise ProviderError('stopped')
        emit('answer', '**蓝桥**' if len(messages) > 1 else '**已记住**')
        if messages[-1]['content'] == 'markup':
            emit('answer', '\n\n```agent-collaboration\n{"status":"example"}\n```\n<img src="https://invalid.invalid">')
        return {'model': model, 'usage': {'prompt_tokens': 4, 'completion_tokens': 6, 'total_tokens': 10}}


class LimitedLive:
    """Separate manual run, restricted to the two approved synthetic L1 prompts."""
    def __init__(self):
        from workbench.api_chat.provider import DeepSeek
        self.catalog_result = 'not_requested'
        self.transport = DeepSeek(catalog_model='deepseek-flash', observe_modalities=self._observed)
        self.stage = 0
        self.catalogs = self.sends = 0
        self.reply = None
        self.lock = threading.Lock()

    def _observed(self, has_input, has_output):
        self.catalog_result = f'ok input_modalities={int(has_input)} output_modalities={int(has_output)}'

    def catalog(self, key):
        from workbench.api_chat.provider import ProviderError
        with self.lock:
            if self.stage != 0:
                raise ProviderError('catalog_once')
            self.stage = -1
            self.catalogs += 1
            try:
                options = self.transport.catalog(key)
            except ProviderError as error:
                self.catalog_result = 'catalog_flash' if error.code == 'catalog_model' else error.code
                raise ProviderError(self.catalog_result) from None
            model = options.get('deepseek-flash')
            if not model or 'off' not in model['levels']:
                self.catalog_result = 'catalog_flash'
                raise ProviderError(self.catalog_result)
            self.stage = 1
            return {'deepseek-flash': {'levels': ['off'], 'max_tokens': min(512, model['max_tokens'])}}

    def generate(self, key, model, effort, messages, max_tokens, emit, cancel):
        from workbench.api_chat.provider import ProviderError
        with self.lock:
            expected = [{'role': 'user', 'content': FIRST}]
            if self.stage == 2:
                expected += [{'role': 'assistant', 'content': self.reply}, {'role': 'user', 'content': SECOND}]
            if (self.stage not in (1, 2) or messages != expected
                    or model != 'deepseek-flash' or effort != 'off' or max_tokens > 512):
                raise ProviderError('input')
            self.stage = -1
            parts = []

            def collect(lane, text):
                if lane == 'answer':
                    parts.append(text)
                emit(lane, text)

            self.sends += 1
            result = self.transport.generate(key, model, effort, messages, max_tokens, collect, cancel)
            self.reply = ''.join(parts)
            if len(expected) == 1:
                self.stage = 2
            return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--live-l1', action='store_true')
    args = parser.parse_args()
    if not 0 <= args.port < 65536:
        parser.error('Invalid port')
    if args.live_l1 and input('真实 API 最多查一次目录并按量计费生成两次。输入 RUN 确认，其他输入退出。\n') != 'RUN':
        return
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='req015-'))).resolve()
        if temp.is_relative_to(REPO):
            raise SystemExit('请将临时目录设在项目外。')
        for name in list(os.environ):
            if name.startswith(('AGENT_', 'WORKBENCH_', 'DEEPSEEK_', 'DSH_', 'GROK_', 'CODEX_')):
                del os.environ[name]
        os.environ.update(AGENT_BRIDGE_DB=str(temp/'workbench.db'), AGENT_TEXT_CHAT='1',
                          AGENT_TEXT_CHAT_ROOT=str(temp/'history'), AGENT_MODEL_SETTINGS_DIR=str(temp/'models'),
                          CODEX_HOME=str(temp/'codex'), GROK_HOME=str(temp/'grok'))
        import web_chat as web
        if web.DB_PATH.resolve() != temp/'workbench.db':
            raise SystemExit('数据库隔离检查失败。')
        for agent in ('codex', 'grok', 'dsh'):
            name = 'resolve_' + agent + '_command'
            stack.enter_context(patch.object(web, name, return_value=None))
            stack.enter_context(patch.object(web.ChatHandler, name, staticmethod(lambda: None)))
        fixture = LimitedLive() if args.live_l1 else Demo()
        stack.enter_context(patch('workbench.web.text_chat_http.WindowsVault',
                                  return_value=None if args.live_l1 else DemoVault()))
        stack.enter_context(patch('workbench.api_chat.service.DeepSeek', return_value=fixture))
        stack.enter_context(patch.object(web.ChatHandler, 'log_message', lambda *_: None))
        server = stack.enter_context(web.startup_server(args.port))
        if getattr(server, 'text_chat', None) is None:
            raise SystemExit('专用存储未就绪，未开放 API。')
        print('LIVE_L1' if args.live_l1 else 'OFFLINE_DEMO', flush=True)
        print('http://127.0.0.1:' + str(server.server_port), flush=True)
        try:
            if args.live_l1:
                server.serve_forever()
            else:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    sys.stdin.readline()
                finally:
                    server.shutdown()
        except KeyboardInterrupt:
            pass
        finally:
            if args.live_l1:
                print(f'L1_CATALOG {fixture.catalog_result}', flush=True)
                print(f'L1_ATTEMPTS catalog={fixture.catalogs} generate={fixture.sends}', flush=True)


if __name__ == '__main__':
    main()
