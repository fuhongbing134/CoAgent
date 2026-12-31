"""Single-attempt DeepSeek text transport for REQ-015. No CLI or storage access."""
import http.client
import json
import socket
import ssl
import threading
import time


_MODELS = ("deepseek-flash", "deepseek-v4-pro")
_LEVELS = ("low", "high", "max")
_MAX_TOKENS = 2048
_MAX_BYTES = 2 * 1024 * 1024
_CONNECT_SECONDS = 10
_CATALOG_SECONDS = 15
_GENERATE_SECONDS = 180
_NOTICES = {
    "auth": "凭据无效或未获授权，请检查密钥后重新连接。",
    "balance": "可用额度不足，请检查余额。",
    "rate": "请求过于频繁，请稍后手动发送。",
    "model": "型号、参数或回报型号无法核对，请刷新目录并检查问题长度。",
    "catalog": "模型目录的列表结构异常，未发送对话内容。",
    "catalog_json": "模型目录响应无法解析，未发送对话内容。",
    "catalog_duplicate": "目录中同一候选型号出现多次，已停止连接。",
    "catalog_model": "目录中没有工作台支持的型号，未自动更换模型。",
    "catalog_limit": "目录中的输出上限缺失或无效，无法确认生成预算。",
    "catalog_input": "目录中的输入类型无效或未包含文本，已停止连接。",
    "catalog_output": "目录中的输出类型无效或未包含文本，已停止连接。",
    "catalog_effort": "目录中的推理强度列表缺失或无效，已停止连接。",
    "catalog_once": "本轮限次检查已查询过目录，未再次联网。请保留首次结果并退出检查。",
    "catalog_flash": "当前目录没有可用于本轮检查的 deepseek-flash，未自动切换型号。",
    "length": "已达输入或输出限制，请缩短问题或新建对话。",
    "timeout": "请求超时，未自动重试。",
    "network": "无法完成安全连接或传输，未自动重试。",
    "service": "服务暂时不可用，请稍后手动发送。",
    "incomplete": "回答不完整或格式异常，未记为成功，未自动重发。",
    "stopped": "已停止本机接收，服务端可能仍在处理并计费。",
    "input": "请核对本次发送的文字和范围。",
    "cleanup": "本地连接未能正常关闭，请先重启工作台再发送。",
}
_HTTP_ERRORS = {400: "model", 401: "auth", 402: "balance", 403: "auth", 404: "model",
                408: "timeout", 413: "length", 422: "model", 429: "rate", 504: "timeout"}


class ProviderError(Exception):
    """Only fixed local notices may cross the provider boundary."""

    def __init__(self, code):
        self.code = code if code in _NOTICES else "network"
        super().__init__(_NOTICES[self.code])


def _require(ok, code="incomplete"):
    if not ok:
        raise ProviderError(code)


def _object(raw, code):
    def unique(pairs):
        fields = dict(pairs)
        _require(len(fields) == len(pairs), code)
        return fields

    def invalid(_):
        raise ProviderError(code)

    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    except (ValueError, RecursionError):
        raise ProviderError(code) from None
    _require(isinstance(obj, dict) and "error" not in obj, code)
    return obj


def _strings(values):
    return isinstance(values, list) and all(isinstance(v, str) and v for v in values)


def _catalog(chunks, only=None, observe=None):
    root = _object(b"".join(chunks), "catalog_json")
    rows = root.get("data")
    _require(root.get("object") == "list" and isinstance(rows, list), "catalog")
    seen, result, rejected = set(), {}, {}
    for row in rows:
        _require(isinstance(row, dict) and isinstance(row.get("id"), str), "catalog")
        model = row["id"]
        if model not in _MODELS or (only is not None and model != only):
            continue
        _require(model not in seen, "catalog_duplicate")
        seen.add(model)
        limit, effort = row.get("max_output_tokens"), row.get("effort")
        if type(limit) is not int or limit <= 0:
            rejected[model] = "catalog_limit"
            continue
        # D5: only the two independently exercised text models may omit metadata.
        # An explicit null, wrong type or contrary declaration always wins.
        for side in ("input", "output"):
            field = side + "_modalities"
            if field in row and not (_strings(row[field]) and "text" in row[field]):
                rejected[model] = "catalog_" + side
                break
        if model in rejected:
            continue
        levels = effort.get("supported_levels") if isinstance(effort, dict) else None
        if not _strings(levels) or not levels or len(set(levels)) != len(levels):
            rejected[model] = "catalog_effort"
            continue
        # Both allowlisted models support disabling thinking separately from effort.
        result[model] = {"levels": ["off", *(v for v in _LEVELS if v in levels)],
                         "max_tokens": min(limit, _MAX_TOKENS)}
        if observe is not None:
            observe("input_modalities" in row, "output_modalities" in row)
    if not result:
        raise ProviderError(next(iter(rejected.values()), "catalog_model"))
    return result


def _payload(model, effort, messages, max_tokens):
    _require(model in _MODELS and effort in ("off", *_LEVELS)
             and type(max_tokens) is int and 0 < max_tokens <= _MAX_TOKENS, "model")
    _require(isinstance(messages, list) and len(messages) <= 11 and len(messages) % 2, "input")
    size = 0
    for index, message in enumerate(messages):
        _require(isinstance(message, dict) and message.keys() == {"role", "content"}
                 and message["role"] == ("assistant" if index % 2 else "user"), "input")
        text = message["content"]
        _require(isinstance(text, str) and text.strip(), "input")
        size += len(text)
    _require(size <= 12000 and len(messages[-1]["content"]) <= 4000, "length")
    data = {"model": model, "messages": messages, "max_tokens": max_tokens, "stream": True,
            "stream_options": {"include_usage": True},
            "thinking": {"type": "disabled" if effort == "off" else "enabled"}}
    if effort != "off":
        data["reasoning_effort"] = effort
    try:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except UnicodeError:
        raise ProviderError("input") from None


def _lines(chunks):
    # Frame raw bytes first so a split UTF-8 character or CRLF is never lost.
    pending = bytearray()
    skip_lf = False
    for raw in chunks:
        if skip_lf:
            raw = raw.removeprefix(b"\n")
        skip_lf = raw.endswith(b"\r")
        parts = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
        for part in parts[:-1]:
            pending.extend(part)
            yield bytes(pending)
            pending.clear()
        pending.extend(parts[-1])


def _frames(chunks):
    data = []
    for line in _lines(chunks):
        if line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))
        elif not line and data:
            value = b"\n".join(data)
            data.clear()
            if value.strip() == b"[DONE]":
                return
            yield _object(value, "incomplete")
        elif line and not line.startswith((b":", b"id:", b"retry:")):
            _require(line in (b"event: message", b"event:message"))
    raise ProviderError("incomplete")


def _usage(value, max_tokens):
    if isinstance(value, dict):
        counts = {k: value.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
        if (all(type(n) is int and 0 < n <= 10_000_000 for n in counts.values())
                and counts["completion_tokens"] <= max_tokens
                and counts["prompt_tokens"] + counts["completion_tokens"] == counts["total_tokens"]):
            return counts
    return None


def _reject_tools(item):
    _require(item.get("tool_calls") in (None, []) and item.get("function_call") is None)


def _answer(chunks, model, effort, max_tokens, emit, check):
    identity = usage = None
    seen_usage = matched = stopped = saw_content = nonblank = False
    for frame in _frames(chunks):
        _reject_tools(frame)
        if "id" in frame:
            _require(isinstance(frame["id"], str) and frame["id"])
            identity = identity or frame["id"]
            _require(frame["id"] == identity)
        if "model" in frame:
            _require(frame["model"] == model, "model")
        if frame.get("usage") is not None:
            usage = None if seen_usage else _usage(frame["usage"], max_tokens)
            seen_usage = True
        choices = frame.get("choices")
        if stopped and choices == [] and "usage" in frame:
            continue
        _require(not stopped and isinstance(choices, list) and len(choices) == 1)
        matched |= "model" in frame
        choice = choices[0]
        _require(isinstance(choice, dict) and type(choice.get("index")) is int and choice["index"] == 0)
        delta = choice.get("delta")
        _require(isinstance(delta, dict) and delta.get("role", "assistant") == "assistant")
        _reject_tools(choice)
        _reject_tools(delta)
        for field, lane in (("reasoning_content", "process"), ("content", "answer")):
            text = delta.get(field)
            _require(text is None or isinstance(text, str))
            if not text:
                continue
            _require("\0" not in text and not any(0xD800 <= ord(ch) <= 0xDFFF for ch in text))
            if lane == "process":
                _require(effort != "off" and not saw_content)
            else:
                saw_content = True
                nonblank |= bool(text.strip())
            check()
            emit(lane, text)
        reason = choice.get("finish_reason")
        if reason is not None:
            _require(reason == "stop", "length" if reason == "length" else "incomplete")
            stopped = True
    _require(stopped and nonblank)
    _require(matched, "model")
    return {"model": model, "usage": usage}


def _connect_and_watch(conn, ready, finished, deadline, cancel, failure):
    """Bound the caller's DNS wait. This worker never has a key or sends a request."""
    try:
        conn.connect()
        sock = conn.sock
    except Exception as exc:
        failure.append("timeout" if isinstance(exc, TimeoutError) else "network")
    ready.set()
    if finished.is_set():  # Late DNS or handshake after the caller already left.
        try:
            conn.close()
        except OSError:
            pass  # No request was sent, and no caller remains to report to.
        return
    if failure:
        return
    while not finished.wait(0.05):
        if cancel.is_set() or time.monotonic() >= deadline:
            # Closing the HTTPConnection alone will not interrupt a blocked response reader.
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # The reader also closes the socket on normal completion.
            return


def _chunks(reply, check):
    left = _MAX_BYTES
    while True:
        check()
        data = reply.read1(min(left + 1, 16384))
        check()
        if not data:
            _require(not reply.length)
            return
        left -= len(data)
        _require(left >= 0, "length")
        yield data


def _request(key, body, cancel, read):
    _require(isinstance(key, str) and 8 <= len(key) <= 512
             and key.isascii() and key.isprintable() and " " not in key, "auth")
    listing = body is None
    start = time.monotonic()
    deadline = start + (_CATALOG_SECONDS if listing else _GENERATE_SECONDS)

    def check():
        _require(not cancel.is_set(), "stopped")
        _require(time.monotonic() < deadline, "timeout")

    check()
    ready, finished, failure = threading.Event(), threading.Event(), []
    conn = None
    try:
        # Unlike create_default_context, this does not enable SSLKEYLOGFILE.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_default_certs()
        conn = http.client.HTTPSConnection("api.deepseek.com", timeout=_CONNECT_SECONDS, context=context)
        conn.set_debuglevel(0)
        conn.auto_open = False
        threading.Thread(target=_connect_and_watch, daemon=True,
                         args=(conn, ready, finished, deadline, cancel, failure)).start()
        while not ready.wait(0.05):
            check()
            _require(time.monotonic() - start < _CONNECT_SECONDS, "timeout")
        check()
        _require(time.monotonic() - start < _CONNECT_SECONDS, "timeout")
        if failure:
            raise ProviderError(failure[0])
        conn.sock.settimeout(deadline - time.monotonic())
        mime = "application/json" if listing else "text/event-stream"
        headers = {"Authorization": "Bearer " + key, "Accept": mime, "Accept-Encoding": "identity"}
        if not listing:
            headers["Content-Type"] = "application/json"
        check()
        conn.request("GET" if listing else "POST", "/models" if listing else "/chat/completions",
                     body=body, headers=headers)
        with conn.getresponse() as reply:
            if reply.status != 200:
                raise ProviderError(_HTTP_ERRORS.get(reply.status, "service"))
            _require(reply.headers.get_content_type() == mime
                     and reply.headers.get("Content-Encoding", "identity").lower() == "identity")
            result = read(_chunks(reply, check), check)
    except ProviderError as exc:
        error = exc.code
    except TimeoutError:
        error = "timeout"
    except (OSError, http.client.HTTPException, ValueError):
        error = "network"
    else:
        check()
        return result
    finally:
        finished.set()
        if ready.is_set():
            try:
                conn.close()
            except OSError:
                raise ProviderError("cleanup") from None
    check()
    raise ProviderError(error)


class DeepSeek:
    """Callers authorize a frozen preview against its own connection's catalog."""

    def __init__(self, *, catalog_model=None, observe_modalities=None):
        self.catalog_model = catalog_model
        self.observe_modalities = observe_modalities

    def catalog(self, key):
        return _request(key, None, threading.Event(),
                        lambda chunks, check: _catalog(chunks, self.catalog_model, self.observe_modalities))

    def generate(self, key, model, effort, messages, max_tokens, emit, cancel):
        body = _payload(model, effort, messages, max_tokens)
        return _request(key, body, cancel,
                        lambda chunks, check: _answer(chunks, model, effort, max_tokens, emit, check))
