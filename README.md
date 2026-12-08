# Realtime Analytics Dashboard

A live product-analytics dashboard fed by Server-Sent Events — synthetic
traffic streams in, and KPIs, charts, a conversion funnel and a live event
feed update in every connected browser. Python standard library only.

## Run it

```sh
cd 07-analytics-dashboard
python server.py            # http://127.0.0.1:8010
```

## Architecture

```
analytics.py   EventGenerator (seeded synthetic traffic) + Aggregator
               (bounded event log, rolling 60s window, 5s buckets,
               funnel, top pages, sources, revenue)
server.py      stdlib HTTP server: /api/stats, /api/events, /api/stream (SSE)
               plus a generator thread fanning events out to subscribers
static/        dashboard: KPI cards, canvas traffic chart, funnel bars,
               source donut, top pages, live feed (EventSource)
tests/         9 tests: generator determinism, aggregation math, SSE delivery
```

### How the stream works

A generator thread creates an event every ~350 ms and calls `emit_event()`,
which records it in the aggregator and pushes it onto every subscriber's
queue. Each SSE connection drains its own queue and writes `event: message`
frames; idle connections get a `: heartbeat` comment every 5 seconds so
proxies don't reap them. The frontend polls `/api/stats` every 1.5 s for the
charts and uses the stream itself for the feed and the "live" indicator.

### Aggregation

Snapshots are derived from the retained log (max 4,000 events):

- **Rolling window:** last 60 s sliced into twelve 5-second buckets, each with
  views/signups/purchases/revenue.
- **Funnel:** all-time view→signup→purchase conversion ratios.
- **Top pages / sources:** counters over the 60 s window.
- **Rate:** events in the last 5 s ÷ 5.

## Tests

```sh
python -m unittest discover -s tests -v
```

9 tests: the generator is bit-deterministic per seed and emits well-formed
events; window expiry moves counts out of buckets while totals persist;
funnel ratios and revenue are exact; the empty aggregator snapshots safely;
the HTTP endpoints serve stats/events; and a raw-socket SSE client receives
the `hello` frame plus a live `signup` event after connecting.

```
Ran 9 tests in 0.6s — OK
```

## Design notes

**SSE over WebSocket.** The data flows one way — server to browser. SSE gives
that for free with automatic browser reconnect, plain-text framing you can curl,
and no handshake machinery. WebSockets earn their complexity only when the
client talks back.

**Derived, not maintained.** Aggregates are recomputed from the log on each
snapshot (≤4k events — trivially cheap) instead of incrementally maintained
counters that can drift. One source of truth, no cache-invalidation bugs, and
windowed stats fall out naturally.

**Seeded traffic.** The generator's fixed seed makes the stream reproducible:
the same demo, the same charts, every run — and tests can pin exact sequences.

## Screenshot

Run `python server.py` and open http://127.0.0.1:8010 — the charts animate
within a second of the first events arriving.
