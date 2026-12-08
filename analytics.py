"""Event generation and aggregation for the analytics dashboard.

The generator produces a realistic-ish product event stream from a seeded RNG
(page views with pages/sources, signups, purchases with amounts) so behaviour
is reproducible in tests. The aggregator keeps a bounded event log and derives
rolling-window statistics (last 60 seconds, bucketed at 5s), all-time totals,
a conversion funnel, top pages and traffic-source shares.
"""

import random
import threading
import time
from collections import Counter, deque

PAGES = ["/", "/pricing", "/blog", "/features", "/docs", "/about"]
SOURCES = ["organic", "direct", "github", "twitter", "ads"]
SOURCE_WEIGHTS = [0.42, 0.24, 0.14, 0.11, 0.09]

WINDOW_SECONDS = 60.0
BUCKET_SECONDS = 5.0
BUCKETS = int(WINDOW_SECONDS / BUCKET_SECONDS)
MAX_EVENTS = 4000


class EventGenerator:
    """Seeded synthetic traffic. Same seed -> same stream."""

    def __init__(self, seed: int = 2026):
        self.rng = random.Random(seed)
        self.seq = 0

    def next_event(self, now: float | None = None) -> dict:
        rng = self.rng
        self.seq += 1
        now = time.time() if now is None else now
        roll = rng.random()
        # Diurnal-ish rhythm: every ~90 events a traffic surge.
        surge = 1.6 if (self.seq // 90) % 2 == 1 else 1.0
        if roll < 0.62 * surge / 1.3:
            kind = "page_view"
        elif roll < 0.82:
            kind = "signup"
        else:
            kind = "purchase"
        event = {
            "seq": self.seq,
            "ts": now,
            "type": kind,
            "page": rng.choices(PAGES, weights=[0.34, 0.18, 0.16, 0.14, 0.11, 0.07])[0],
            "source": rng.choices(SOURCES, weights=SOURCE_WEIGHTS)[0],
        }
        if kind == "purchase":
            event["amount"] = round(rng.uniform(9, 149), 2)
        return event


class Aggregator:
    """Bounded event log + derived statistics. Thread-safe."""

    def __init__(self):
        self.lock = threading.Lock()
        self.events: deque = deque(maxlen=MAX_EVENTS)
        self.totals = Counter()
        self.revenue_total = 0.0

    def add(self, event: dict):
        with self.lock:
            self.events.append(event)
            self.totals[event["type"]] += 1
            if event["type"] == "purchase":
                self.revenue_total += float(event.get("amount", 0.0))

    def recent(self, limit: int = 50) -> list[dict]:
        with self.lock:
            return list(self.events)[-limit:]

    def snapshot(self, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        with self.lock:
            events = list(self.events)
            totals = dict(self.totals)
            revenue = self.revenue_total

        window_start = now - WINDOW_SECONDS
        in_window = [e for e in events if e["ts"] >= window_start]

        buckets = []
        for i in range(BUCKETS):
            b_start = now - WINDOW_SECONDS + i * BUCKET_SECONDS
            b_end = b_start + BUCKET_SECONDS
            cell = [e for e in in_window if b_start <= e["ts"] < b_end]
            buckets.append({
                "start": b_start,
                "views": sum(1 for e in cell if e["type"] == "page_view"),
                "signups": sum(1 for e in cell if e["type"] == "signup"),
                "purchases": sum(1 for e in cell if e["type"] == "purchase"),
                "revenue": round(sum(float(e.get("amount", 0.0)) for e in cell if e["type"] == "purchase"), 2),
            })

        views = totals.get("page_view", 0)
        signups = totals.get("signup", 0)
        purchases = totals.get("purchase", 0)

        page_counter = Counter(e["page"] for e in in_window if e["type"] == "page_view")
        source_counter = Counter(e["source"] for e in in_window if e["type"] == "page_view")

        indexed = [e for e in events if e["ts"] >= now - 5.0]
        per_second = len(indexed) / 5.0

        return {
            "now": now,
            "totals": {
                "page_views": views,
                "signups": signups,
                "purchases": purchases,
                "events": views + signups + purchases,
                "revenue": round(revenue, 2),
            },
            "window": {
                "seconds": WINDOW_SECONDS,
                "page_views": sum(1 for e in in_window if e["type"] == "page_view"),
                "signups": sum(1 for e in in_window if e["type"] == "signup"),
                "purchases": sum(1 for e in in_window if e["type"] == "purchase"),
                "events_per_second": round(per_second, 2),
            },
            "funnel": {
                "views": views,
                "signups": signups,
                "purchases": purchases,
                "view_to_signup": round(signups / views, 4) if views else 0.0,
                "signup_to_purchase": round(purchases / signups, 4) if signups else 0.0,
                "view_to_purchase": round(purchases / views, 4) if views else 0.0,
            },
            "top_pages": [{"page": p, "views": c} for p, c in page_counter.most_common(5)],
            "sources": [{"source": s, "views": c} for s, c in source_counter.most_common()],
            "buckets": buckets,
        }
