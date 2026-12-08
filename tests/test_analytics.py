"""Tests for the analytics engine and server.

Run: python -m unittest discover -s tests -v
"""

import http.client
import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server as srv  # noqa: E402
from analytics import Aggregator, EventGenerator  # noqa: E402


def ev(kind, ts, page="/", source="organic", amount=None):
    event = {"type": kind, "ts": ts, "page": page, "source": source}
    if amount is not None:
        event["amount"] = amount
    return event


class GeneratorTests(unittest.TestCase):
    def test_deterministic_stream(self):
        a = EventGenerator(seed=42)
        b = EventGenerator(seed=42)
        seq_a = [a.next_event(now=1000.0) for _ in range(50)]
        seq_b = [b.next_event(now=1000.0) for _ in range(50)]
        self.assertEqual(seq_a, seq_b)

    def test_event_shapes(self):
        gen = EventGenerator(seed=1)
        kinds = set()
        for _ in range(200):
            event = gen.next_event()
            kinds.add(event["type"])
            self.assertIn(event["page"], ["/", "/pricing", "/blog", "/features", "/docs", "/about"])
            if event["type"] == "purchase":
                self.assertGreaterEqual(event["amount"], 9)
                self.assertLessEqual(event["amount"], 149)
        self.assertEqual(kinds, {"page_view", "signup", "purchase"})


class AggregatorTests(unittest.TestCase):
    def test_totals_funnel_and_revenue(self):
        agg = Aggregator()
        now = 10_000.0
        for _ in range(4):
            agg.add(ev("page_view", now))
        for _ in range(2):
            agg.add(ev("signup", now))
        agg.add(ev("purchase", now, amount=50.0))
        snap = agg.snapshot(now=now)
        self.assertEqual(snap["totals"]["page_views"], 4)
        self.assertEqual(snap["totals"]["signups"], 2)
        self.assertEqual(snap["totals"]["purchases"], 1)
        self.assertEqual(snap["totals"]["revenue"], 50.0)
        self.assertAlmostEqual(snap["funnel"]["view_to_signup"], 0.5)
        self.assertAlmostEqual(snap["funnel"]["signup_to_purchase"], 0.5)
        self.assertAlmostEqual(snap["funnel"]["view_to_purchase"], 0.25)

    def test_rolling_window_and_buckets(self):
        agg = Aggregator()
        now = 10_000.0
        agg.add(ev("page_view", now - 3600))       # outside the window
        agg.add(ev("page_view", now - 58))         # oldest bucket
        agg.add(ev("page_view", now - 1))          # newest bucket
        agg.add(ev("signup", now - 30))            # middle bucket
        snap = agg.snapshot(now=now)
        self.assertEqual(snap["totals"]["page_views"], 3)
        self.assertEqual(snap["window"]["page_views"], 2)
        self.assertEqual(len(snap["buckets"]), 12)
        total_views = sum(b["views"] for b in snap["buckets"])
        self.assertEqual(total_views, 2)
        total_signups = sum(b["signups"] for b in snap["buckets"])
        self.assertEqual(total_signups, 1)

    def test_top_pages_and_sources(self):
        agg = Aggregator()
        now = 5_000.0
        agg.add(ev("page_view", now, page="/pricing", source="ads"))
        agg.add(ev("page_view", now, page="/pricing", source="ads"))
        agg.add(ev("page_view", now, page="/", source="organic"))
        agg.add(ev("signup", now, page="/pricing", source="ads"))  # not a view
        snap = agg.snapshot(now=now)
        self.assertEqual(snap["top_pages"][0], {"page": "/pricing", "views": 2})
        self.assertEqual(snap["sources"][0], {"source": "ads", "views": 2})

    def test_empty_snapshot_is_safe(self):
        snap = Aggregator().snapshot(now=123.0)
        self.assertEqual(snap["totals"]["events"], 0)
        self.assertEqual(snap["funnel"]["view_to_signup"], 0.0)
        self.assertEqual(snap["top_pages"], [])


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = srv.make_server(0)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", path)
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        return resp.status, body

    def test_stats_and_events_endpoints(self):
        srv.emit_event(ev("page_view", time.time(), page="/pricing"))
        status, body = self.get("/api/stats")
        self.assertEqual(status, 200)
        stats = json.loads(body)
        self.assertGreaterEqual(stats["totals"]["page_views"], 1)
        self.assertEqual(len(stats["buckets"]), 12)

        status, body = self.get("/api/events?limit=5")
        self.assertEqual(status, 200)
        events = json.loads(body)["events"]
        self.assertLessEqual(len(events), 5)
        self.assertTrue(any(e["page"] == "/pricing" for e in events))

    def test_sse_stream_delivers_events(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        sock.sendall(b"GET /api/stream HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        buf = b""
        try:
            deadline = time.time() + 5
            while b"data:" not in buf and time.time() < deadline:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
            self.assertIn(b"event: hello", buf)
            srv.emit_event(ev("signup", time.time(), page="/blog"))
            while b'"signup"' not in buf and time.time() < deadline + 5:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
            self.assertIn(b'"signup"', buf)
            self.assertIn(b"/blog", buf)
        finally:
            sock.close()

    def test_static_dashboard(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Realtime Analytics", body)


if __name__ == "__main__":
    unittest.main()
