"""Local request contracts for the text channel."""
import re


class ChatError(Exception):
    def __init__(self, message, code='invalid', status=400):
        super().__init__(message)
        self.code = code
        self.status = status


def conflict(message):
    return ChatError(message, 'conflict', 409)


def unavailable():
    return ChatError('本地对话存储不可用。请检查数据位置或关闭其他实例。', 'storage', 503)


def api_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r'api:[a-f0-9]{32}', value))


def _string(value, limit, *, empty=False):
    return (type(value) is str and len(value) <= limit and (empty or bool(value.strip()))
            and not re.search(r'[\x00\ud800-\udfff]', value))


def _revision(value):
    return type(value) is int and 0 <= value < 2 ** 53


def _token(value):
    return type(value) is str and bool(re.fullmatch('[A-Za-z0-9_-]{43}', value))


def valid_key(value):
    return type(value) is str and bool(re.fullmatch('[!-~]{8,512}', value))


_FIELDS = {
    'id': api_id,
    'revision': _revision,
    'draft': _revision,
    'title': lambda v: _string(v, 80, empty=True) and v.isprintable(),
    'key': valid_key,
    'version': lambda v: type(v) is str and bool(re.fullmatch('[a-f0-9]{32}', v)),
    'question': lambda v: _string(v, 4000),
    'model': lambda v: _string(v, 64),
    'effort': lambda v: _string(v, 12),
    'token': _token,
    'request_id': lambda v: type(v) is str and bool(re.fullmatch('[a-f0-9]{32}', v)),
    'confirmed': lambda v: type(v) is bool,
    'before': lambda v: _revision(v) and v > 0,
}
_PREVIEW = {'id', 'revision', 'draft', 'question', 'model', 'effort'}
_ACTIONS = {
    'list': set(), 'create': {'title'}, 'history': {'id'}, 'delete': {'id', 'revision'},
    'connect': {'key'}, 'models': set(), 'disconnect': set(), 'detach': set(),
    'credentials': set(), 'remember': {'key', 'version'}, 'reuse': {'version'}, 'forget': {'version'},
    'preview': _PREVIEW, 'send': _PREVIEW | {'request_id', 'token', 'confirmed'},
    'status': {'id', 'request_id'}, 'stop': {'id', 'request_id'},
}


def validate(action, payload):
    fields = _ACTIONS.get(action)
    if fields is None or not isinstance(payload, dict):
        raise ChatError('请求不存在或格式错误。')
    if action == 'history' and 'before' in payload:
        fields = fields | {'before'}
    if payload.keys() != fields:
        raise ChatError('请仅提交本次操作需要的字段。')
    for name, value in payload.items():
        if action == 'remember' and name == 'version' and value == '':
            continue  # Explicit create-only precondition.
        if not _FIELDS[name](value):
            if name == 'question':
                raise ChatError('请输入有效问题，最多 4,000 个字符。')
            if name == 'key':
                raise ChatError('请检查 API Key 格式，不要包含空格或换行。')
            raise ChatError('对话参数格式错误，请刷新后重试。')


def context(turns, question):
    """Take the newest consecutive suffix of successful pairs that fits."""
    available = 12_000 - len(question)
    pairs = []
    for item in reversed(turns):
        available -= len(item['question']) + len(item['answer'])
        if available < 0:
            break
        pairs.append(item)
    messages = []
    for item in reversed(pairs):
        messages.extend([{'role': 'user', 'content': item['question']},
                         {'role': 'assistant', 'content': item['answer']}])
    messages.append({'role': 'user', 'content': question})
    return messages, {item['request_id'] for item in pairs}
