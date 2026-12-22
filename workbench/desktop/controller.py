"""Own the specific child process, its private pipe and the browser endpoint."""
import base64
import http.client
import json
import os
import queue
import secrets
import socket
import subprocess
import threading
import time
from dataclasses import asdict
from pathlib import Path


class DeadlineBlocked(RuntimeError):
    """An older question still requires its original deadline handling."""

MESSAGES = {
    "python": "未能加载工作台依赖，请检查基础 Python 与工作台依赖。",
    "profile": "原目录、数据库或启动设置与确认值不符，未启动。",
    "locked": "原数据库已被占用。请回到原工作台，正常停止后再试。",
    "port": "本机端口已被占用或不可用。请核对原服务，未接管该端口。",
    "database": "数据库身份、结构或访问条件不符合要求。请检查原库，不会创建或升级。",
    "initialize": "工作台初始化未完成，可能已处理遗留状态，请核对后再启动。",
    "control": "工作台状态未能确认。请核对原任务，切勿重复提交。",
}


class Controller:
    def __init__(self, profile, entry=None):
        self.profile = profile
        self.entry = entry or Path(__file__).with_name("child.py")
        self.process = self.hold = self.instance = None
        self.token = secrets.token_hex(16)
        self.sequence = 0
        self.events_ack = 0
        self.events = queue.Queue()
        self.disconnected = threading.Event()
        self.lock = threading.Lock()
        self.clean = False
        self.api_enabled = False
        self.docs_enabled = self.delivery_enabled = False
        self.pending_profile = None
        self.candidates = {}
        self.settings_path = None
        self.open_requested = False

    def _read(self):
        try:
            for line in self.process.stdout:
                self.events.put(line)
        finally:
            self.disconnected.set()
            self.events.put(None)

    def _send(self, **fields):
        self.process.stdin.write((json.dumps(dict(token=self.token, **fields)) + "\n").encode("ascii"))
        self.process.stdin.flush()

    def _receive(self, kind, timeout=15):
        try:
            line = self.events.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError("服务响应超时，未确认状态。请勿重复启动。") from None
        if not line or len(line) > 32768:
            raise RuntimeError(MESSAGES["control"])
        data = json.loads(line)
        if (data.get("version"), data.get("pid"), data.get("token")) != (1, self.process.pid, self.token):
            raise RuntimeError(MESSAGES["control"])
        if data.get("kind") != kind:
            if data.get("kind") == "error" and data.get("stage") == "deadline":
                raise DeadlineBlocked("原工作台还有未结束的限时问题，不能关闭回答期限。"
                                      "请重新打开客户端，在启动设置中启用回答期限，先处理原问题。")
            raise RuntimeError(MESSAGES.get(data.get("stage"), MESSAGES["control"]))
        return data

    def prepare(self):
        if self.process:
            raise RuntimeError(MESSAGES["control"])
        p = self.profile
        self.process = subprocess.Popen(
            [p.python, "-I", "-B", "-u", "-X", "utf8", str(self.entry)],
            env=p.environment(), cwd=self.entry.parent, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=self._read, daemon=True).start()
        self._send(parent=os.getpid(), version=1, profile=asdict(p))

    def start(self):
        if not self.process:
            self.prepare()
        self._receive("prepared", timeout=30)
        self._send(op="open")
        self.open_requested = True
        return self._ready(timeout=45)

    def _ready(self, timeout):
        p = self.profile
        info = self._receive("ready", timeout=timeout)
        self.instance = info["instance"]
        self.candidates = info.get("candidates", {})
        self.api_enabled = info.get("api_enabled") is True
        self.docs_enabled = info.get("docs_enabled") is True
        self.delivery_enabled = info.get("delivery_enabled") is True
        self.hold = socket.fromshare(base64.b64decode(info["listener"], validate=True))
        if (not self.instance or info["port"] != p.port or self.hold.getsockname() != ("127.0.0.1", p.port)
                or tuple(info["database"]) != p.database_id or self.process.poll() is not None):
            raise RuntimeError(MESSAGES["control"])
        client = http.client.HTTPConnection("127.0.0.1", p.port, timeout=4)
        try:
            client.request("GET", "/.well-known/coagent-instance")
            response = client.getresponse()
            if response.status != 200 or json.loads(response.read(512)) != {"instance": self.instance}:
                raise RuntimeError(MESSAGES["control"])
        finally:
            client.close()
        return f"http://127.0.0.1:{p.port}"

    def _request(self, op, seconds, **fields):
        # Only one pending exchange. A late poll can never authorize exit.
        self.sequence += 1
        self._send(seq=self.sequence, instance=self.instance, op=op, **fields)
        until = time.monotonic() + seconds
        while True:
            status = self._receive("status", timeout=max(0, until - time.monotonic()))
            if (status["instance"] != self.instance or type(status["seq"]) is not int
                    or not 0 < status["seq"] <= self.sequence):
                raise RuntimeError(MESSAGES["control"])
            if status["seq"] == self.sequence:
                if status.get("op") != op:
                    raise RuntimeError(MESSAGES["control"])
                return status

    def notices(self, event=None, *, pin=False, deliver=None):
        with self.lock:
            if self.clean or not self.instance or self.disconnected.is_set():
                raise RuntimeError(MESSAGES["control"])
            if event is not None:
                return self._request("locate", 3, event=event, pin=pin)["result"] is True
            packet = self._request("events", 3, ack=self.events_ack)
        # One poller. Do not hold the control lock while waiting for the UI.
        # Failure leaves the batch pending for revalidation on the next poll.
        if deliver is not None:
            deliver(packet["result"])
        self.events_ack = packet["seq"]
        return packet["result"]

    def check(self, commit=False):
        with self.lock:
            if not self.open_requested:
                raise RuntimeError(MESSAGES["control"])
            if not self.instance:
                # Late startup acknowledgement. Never send a second open.
                self._ready(timeout=5)
            status = self._request("exit" if commit else "check", 15)
            if commit and not status["busy"]:
                closed = self._receive("closed", timeout=30)
                if self.process.wait(timeout=5) != 0:
                    raise RuntimeError(MESSAGES["control"])
                self.clean = True
                if self.settings_path:
                    selected = self.pending_profile or self.profile
                    self.profile = selected.finish(self.settings_path, closed["checkpoint"])
            return status["busy"], status["notices"]

    def dispose(self):
        """Only after WebView disposal. EOF tells our child that its owner left."""
        try:
            if self.process:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
                self.process.wait(timeout=30)
                self.process.stdout.close()
        finally:
            if self.hold:
                self.hold.close()
