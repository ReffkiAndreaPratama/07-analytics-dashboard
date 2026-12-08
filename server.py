"""Realtime Analytics Dashboard — stdlib-only server.

Serves a live dashboard fed by Server-Sent Events. A generator thread emits
synthetic product events into the aggregator and fans them out to every
connected browser; the dashboard redraws its charts from /api/stats polls and
prepends events to a live feed as they arrive.

Run:  python server.py            (port 8010, or $PORT)
Test: python -m unittest discover -s tests -v
"""

import json
import os
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from analytics import Aggregator, EventGenerator

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"

AGG = Aggregator()
GENERATOR = EventGenerator(seed=2026)
SUBSCRIBERS: set[queue.Queue] = set()
SUBSCRIBERS_LOCK = threading.Lock()
_STOP = threading.Event()


def emit_event(event: dict):
    """Record an event and fan it out to SSE subscribers."""
    AGG.add(event)
    with SUBSCRIBERS_LOCK:
        targets = list(SUBSCRIBERS)
    for q in targets:
        try:
            q.put_nowait(event)
        except queue.Full:
            pass


def generate_loop(interval: float = 0.35):
    while not _STOP.is_set():
        emit_event(GENERATOR.next_event())
        _STOP.wait(interval)


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AnalyticsDash/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send_json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str):
        if not path.exists():
            self._send_json(404, {"error": "not found"})
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/stats":
            self._send_json(200, AGG.snapshot())
        elif path == "/api/events":
            limit = parse_qs(parsed.query).get("limit", ["50"])[0]
            try:
                limit = max(1, min(500, int(limit)))
            except ValueError:
                limit = 50
            self._send_json(200, {"events": AGG.recent(limit)})
        elif path == "/api/stream":
            self._handle_sse()
        elif path in ("/", "/index.html"):
            self._send_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        elif path == "/app.js":
            self._send_file(STATIC_DIR / "app.js", "text/javascript; charset=utf-8")
        elif path == "/style.css":
            self._send_file(STATIC_DIR / "style.css", "text/css; charset=utf-8")
        else:
            self._send_json(404, {"error": "not found"})

    def _handle_sse(self):
        q: queue.Queue = queue.Queue(maxsize=200)
        with SUBSCRIBERS_LOCK:
            SUBSCRIBERS.add(q)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            hello = {"type": "hello", "clients": len(SUBSCRIBERS)}
            self.wfile.write(f"event: hello\ndata: {json.dumps(hello)}\n\n".encode())
            self.wfile.flush()
            idle_beats = 0
            while not _STOP.is_set():
                try:
                    event = q.get(timeout=5)
                except queue.Empty:
                    idle_beats += 1
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
                    continue
                data = json.dumps(event)
                self.wfile.write(f"event: message\ndata: {data}\n\n".encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionError, OSError):
            pass
        finally:
            with SUBSCRIBERS_LOCK:
                SUBSCRIBERS.discard(q)


def make_server(port: int) -> QuietServer:
    return QuietServer(("127.0.0.1", port), Handler)


def main():
    port = int(os.environ.get("PORT", "8010"))
    server = make_server(port)
    gen_thread = threading.Thread(target=generate_loop, daemon=True)
    gen_thread.start()
    print(f"Analytics dashboard on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _STOP.set()
        print("\nbye")


if __name__ == "__main__":
    main()
