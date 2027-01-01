"""Dedicated desktop service. The browser has no route to the control channel."""
import base64
from contextlib import ExitStack
import json
import os
import socket
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

    from workbench.desktop.embedded import activate
    activate()

from workbench.desktop.profile import Profile
from workbench.desktop.continuity import checkpoint
from workbench.desktop.existing import guard_existing, guard_history, initialize_existing
from workbench.desktop.shutdown import ShutdownGate


def _notices(server, op, msg):
    source = server.desktop_events
    try:
        if source is not None:
            if op == "events":
                # One in-flight batch. On lost reply, revalidate before redelivery.
                pending = getattr(server, "desktop_pending", None)
                if pending and pending[0] != msg.get("ack"):
                    packet = dict(gap=True, events=[e for e in pending[1] if source.current(e)])
                else:
                    packet = source.poll()
                server.desktop_pending = (msg["seq"], packet["events"]) if packet["events"] else None
                return packet
            event = msg["event"]
            if source.current(event):
                if msg.get("pin") is True:
                    server.desktop_focus = event
                return True
    except Exception:
        # Optional notification sources never interrupt the control/exit loop.
        pass
    return {"gap": True, "events": []} if op == "events" else False


class _BindConflict(RuntimeError):
    """The exclusive loopback bind failed before activation or initialization."""


class ExclusiveServer(ThreadingHTTPServer):
    allow_reuse_address = False
    allow_reuse_port = False

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Isolate bind itself from socket setup, address lookup and activation.
        # Match HTTPServer's address bookkeeping, with both reuse options off.
        try:
            self.socket.bind(self.server_address)
        except OSError as exc:
            if getattr(exc, "winerror", None) in (10048, 10013):
                raise _BindConflict from exc
            raise
        self.server_address = self.socket.getsockname()
        host, self.server_port = self.server_address[:2]
        self.server_name = socket.getfqdn(host)


class Desktop:
    server_type = ExclusiveServer

    def __init__(self):
        self.gate = ShutdownGate()
        self.stage = "database"

    def initialize(self, db):
        if checkpoint(db) != self.expected_checkpoint:
            self.stage = "profile"
            raise ValueError("Database changed before open")
        initialize_existing(db)
        if getattr(self, "access", None):
            self.access.begin()
        self.stage = "initialize"

    def finished(self, db):
        if getattr(self, "access", None):
            self.access.end()
        self.closed_checkpoint = checkpoint(db)

    def handler(self, base):
        owner = self

        class Page(base):
            @property
            def desktop_opening(self):
                return getattr(owner, "await_publication", False)

            def do_POST(self):
                # The initial UI issues a same-origin authenticated POST for its
                # local list. No credential lookup, creation or generation here.
                if self.desktop_opening and self.path != "/api/text-chat/list":
                    self.send_json(503, {"error": "尚未完成工作台启动核对，本次未执行。"})
                    return
                return super().do_POST()

            def fetch_messages(self, conversation_id, limit, *, stop_history=False):
                messages = super().fetch_messages(conversation_id, limit, stop_history=stop_history)
                event = getattr(self.server, "desktop_focus", None)
                if event and event["area"] == "chat" and event["conversation"] == conversation_id:
                    from workbench.desktop.focus import include_reply
                    include_reply(messages, self.connect_workbench, event)
                return messages

            def docs_service(self):
                service = super().docs_service()
                source = getattr(self.server, "desktop_events", None)
                if source is not None:
                    try:
                        source.attach_docs(service)
                    except Exception:
                        self.server.desktop_events = None
                return service

            def end_headers(self):
                if self.path.partition("?")[0] == "/docs":
                    self.send_header("Content-Security-Policy", "frame-ancestors 'self'")
                    self.send_header("X-Frame-Options", "SAMEORIGIN")
                super().end_headers()

            def do_GET(self):
                if self.path == "/.well-known/coagent-instance" and self.capability_host_allowed():
                    self.send_json(200, {"instance": self.server.desktop_instance})
                else:
                    super().do_GET()
        return self.gate.wrap(Page)


def control(w, server, desktop, send, token, parent):
    server.desktop_instance = instance = w.SERVICE_INSTANCE_ID
    try:
        from workbench.desktop.events import EventSource
        server.desktop_events = EventSource(w, server)
    except Exception:
        server.desktop_events = None
    try:
        from workbench.desktop.diagnostics import service_candidates
        candidates = service_candidates(w)
        if len(json.dumps(candidates)) > 16000:
            candidates = {}
    except Exception:
        candidates = {}
    listener = base64.b64encode(server.socket.share(parent)).decode("ascii")
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .1})
    thread.start()
    try:
        send("ready", port=server.server_port, instance=instance, listener=listener, candidates=candidates,
             database=list(w.SERVICE_DATABASE_IDENTITY), api_enabled=getattr(server, "text_chat", None) is not None,
             docs_enabled=getattr(server, "docs_enabled", False),
             delivery_enabled=getattr(server, "delivery", None) is not None)
        seq = 0
        for line in sys.stdin:
            msg = json.loads(line)
            seq += 1
            if (msg.get("token"), msg.get("seq"), msg.get("instance")) != (token, seq, instance):
                raise ValueError("control mismatch")
            op = msg["op"]
            if op in ("events", "locate"):
                send("status", seq=seq, instance=instance, op=op, result=_notices(server, op, msg))
                continue
            if op == "publish":
                accepted = bool(desktop.await_publication)
                if accepted:
                    desktop.await_publication = False
                send("status", seq=seq, instance=instance, op=op, published=accepted)
                continue
            if op == "members":
                busy = desktop.gate.refresh(w, server, desktop.access.refresh,
                                            restrict=desktop.access.refresh_restrictions)
                send("status", seq=seq, instance=instance, op=op, busy=busy)
                continue
            if op == "member_busy":
                agent = msg.get("agent")
                busy = desktop.gate.member_busy(w, agent)
                send("status", seq=seq, instance=instance, op=op, agent=agent, busy=busy)
                continue
            if op == "member_publish":
                result = desktop.gate.publish_member(w, server, desktop.access, msg.get("change"))
                send("status", seq=seq, instance=instance, op=op, result=result)
                continue
            if op not in ("check", "exit"):
                raise ValueError("unknown operation")
            busy = desktop.gate.check(w, server, commit=op == "exit")
            send("status", seq=seq, instance=instance, op=op, busy=busy, notices=desktop.gate.notices)
            if not busy and op == "exit":
                return
    finally:
        # Broken parent pipe also ends admission. No retry or external takeover.
        desktop.gate.disconnect()
        server.shutdown()
        thread.join()
        w.stop_all_active_runs()
        # EOF can arrive without the normal idle check. Let already admitted
        # threads settle before startup_server releases the database lock.
        if not desktop.gate.drain(timeout=10):
            raise RuntimeError("Desktop work did not finish before shutdown")


def main(desktop_factory=Desktop):
    output = sys.stdout
    sys.stdout = sys.stderr
    token = None
    desktop = None

    def send(kind, **fields):
        msg = dict(kind=kind, token=token, pid=os.getpid(), version=1, **fields)
        print(json.dumps(msg, ensure_ascii=True), file=output, flush=True)

    stage = "profile"
    try:
        hello = json.loads(sys.stdin.readline(32768))
        token = hello["token"]
        if hello["version"] != 2 or hello["parent"] != os.getppid() or len(token) != 32:
            raise ValueError("invalid parent")
        p = Profile.parse(hello["profile"], defer_checkpoint=True)
        if Path(os.environ["AGENT_BRIDGE_DB"]).resolve() != Path(p.database).resolve():
            raise ValueError("database mismatch")
        from workbench.desktop.first_run import check_workspace, verify_stage
        directory = Path(os.environ["LOCALAPPDATA"]) / "CoAgent" / "desktop"
        if p.version == 4 or hello.get("opening"):
            verify_stage(directory, p, hello.get("opening"))
        else:
            check_workspace(directory, p)
        stage = "python"
        import web_chat as w
        from workbench.adapters import chat_runtime
        w.DESKTOP_WORKSPACE = Path(p.project)
        from workbench.desktop.project_access import ProjectAccess
        desktop = desktop_factory()
        desktop.await_publication = bool(hello.get("opening"))
        desktop.access = ProjectAccess(directory, p, w)
        if p.origin != "managed" and not desktop.access.store.configured():
            chat_runtime.pin_chat_cli(w.resolve_codex_command, os.environ)
        desktop.expected_checkpoint = p.checkpoint
        # Importing the backend may overlap browser startup. Until the parent
        # has a safe WebView there is no permission to open the business store.
        send("prepared", member_protocol=2)
        request = sys.stdin.readline(512)
        if not request:
            return 0
        if json.loads(request) != {"token": token, "op": "open"}:
            raise ValueError("desktop not ready")
        with ExitStack() as stack:
            stack.enter_context(guard_existing(p.database, p.database_id, p.project, p.project_id))
            if (p.environment().get("AGENT_TEXT_CHAT") != "1"
                    or not stack.enter_context(guard_history(p.history))):
                os.environ.pop("AGENT_TEXT_CHAT", None)
            with w.startup_server(p.port, desktop=desktop, **p.service_options(stack)) as server:
                desktop.stage = "control"
                control(w, server, desktop, send, token, hello["parent"])
        send("closed", checkpoint=desktop.closed_checkpoint)
        return 0
    except Exception as exc:
        stage = desktop.stage if desktop else stage
        from workbench.desktop.profile import DesktopDeadlineConflict
        if isinstance(exc, DesktopDeadlineConflict):
            stage = "deadline"
        if isinstance(exc, RuntimeError) and str(exc).startswith("Cannot acquire database execution-service lock"):
            stage = "locked"
        try:
            if isinstance(exc, _BindConflict):
                send("error", stage="bind_conflict", port=p.port)
            else:
                send("error", stage=stage)
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
