import json
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse


class ResponseWriteError(RuntimeError):
    """A response stream failed; this is not a backend OSError."""


class _ResponseWriter:
    def __init__(self, stream, handler):
        self._stream = stream
        self._handler = handler
        self._failed = False

    def __getattr__(self, name):
        return getattr(self._stream, name)

    def _attempt(self, operation, *args):
        try:
            return operation(*args)
        except OSError as error:
            self._failed = True
            self._handler.close_connection = True
            if isinstance(error, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
                return None
            raise ResponseWriteError("HTTP response stream failed") from error

    def write(self, data):
        if self._failed:
            return len(data)
        written = self._attempt(self._stream.write, data)
        # A disconnected response must not interrupt an already accepted POST.
        # Returning here does not acknowledge delivery to the client.
        return len(data) if self._failed else written

    def flush(self):
        if not self._failed:
            self._attempt(self._stream.flush)

    def close(self):
        self._attempt(self._stream.close)


class WorkbenchRequestHandler(BaseHTTPRequestHandler):
    server_version = "AgentWorkbench/0.1"

    def setup(self) -> None:
        super().setup()
        self.wfile = _ResponseWriter(self.wfile, self)

    def finish(self) -> None:
        try:
            if not self.wfile.closed:
                self.wfile.flush()
        finally:
            try:
                self.wfile.close()
            finally:
                self.rfile.close()

    def send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if content_type.startswith("text/html") and urlparse(getattr(self, "path", "")).path == "/":
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_bytes(status, "application/json; charset=utf-8", body)
