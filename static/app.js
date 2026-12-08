"use strict";
/* Dashboard frontend: /api/stats polls drive the charts; the SSE stream
   drives the live feed and the connection indicator. */

const $ = (id) => document.getElementById(id);
const COLORS = { views: "#5ad1ff", signups: "#3ddc84", purchases: "#ffd166" };
const SOURCE_COLORS = ["#5ad1ff", "#3ddc84", "#ffd166", "#ff9f43", "#e06c9f"];

const fmt = (n) => new Intl.NumberFormat().format(n);
const money = (n) => "$" + Number(n).toLocaleString(undefined, { maximumFractionDigits: 0 });

function setupCanvas(canvas) {
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  return ctx;
}

function drawTraffic(canvas, buckets) {
  if (!buckets || !buckets.length) return;
  const ctx = setupCanvas(canvas);
  const W = canvas.width, H = canvas.height, padL = 44, padB = 26, padT = 12;
  const plotW = W - padL - 16, plotH = H - padB - padT;
  const series = [
    ["views", buckets.map((b) => b.views)],
    ["signups", buckets.map((b) => b.signups)],
    ["purchases", buckets.map((b) => b.purchases)],
  ];
  const max = Math.max(4, ...series.flatMap(([, v]) => v));
  ctx.strokeStyle = "#2b3648"; ctx.fillStyle = "#8fa3c0"; ctx.font = "20px sans-serif";
  for (let g = 0; g <= 4; g++) {
    const y = padT + (plotH * g) / 4;
    ctx.beginPath(); ctx.moveTo(padL, padT + plotH - (plotH * g) / 4); ctx.lineTo(padL + plotW, y);
    ctx.stroke();
    ctx.fillText(String(Math.round((max * g) / 4)), 4, y + 6);
  }
  for (const [key, values] of series) {
    ctx.beginPath();
    ctx.strokeStyle = COLORS[key]; ctx.lineWidth = 4; ctx.lineJoin = "round";
    values.forEach((v, i) => {
      const x = padL + (plotW * i) / (values.length - 1);
      const y = padT + plotH - (plotH * v) / max;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.lineTo(padL + plotW, padT + plotH); ctx.lineTo(padL, padT + plotH);
    ctx.closePath();
    ctx.globalAlpha = key === "views" ? 0.12 : 0.08;
    ctx.fillStyle = COLORS[key]; ctx.fill();
    ctx.globalAlpha = 1;
  }
  ctx.fillStyle = "#8fa3c0"; ctx.fillText("-60s", padL, H - 4);
  ctx.fillText("now", padL + plotW - 40, H - 4);
}

function drawFunnel(canvas, funnel) {
  const ctx = setupCanvas(canvas);
  const W = canvas.width, H = canvas.height;
  const stages = [
    ["Views", funnel.views, COLORS.views],
    ["Signups", funnel.signups, COLORS.signups],
    ["Purchases", funnel.purchases, COLORS.purchases],
  ];
  const max = Math.max(1, ...stages.map((s) => s[1]));
  const barH = 56, gap = 26, x0 = 150;
  ctx.font = "22px sans-serif";
  stages.forEach(([label, value, color], i) => {
    const y = 24 + i * (barH + gap);
    const w = Math.max(4, ((W - x0 - 120) * value) / max);
    ctx.fillStyle = "#8fa3c0"; ctx.fillText(label, 8, y + barH / 2 + 7);
    ctx.fillStyle = color;
    ctx.beginPath(); ctx.roundRect(x0, y, w, barH, 8); ctx.fill();
    ctx.fillStyle = "#e8eef7"; ctx.fillText(fmt(value), x0 + w + 12, y + barH / 2 + 7);
  });
}

function drawSources(canvas, sources) {
  const ctx = setupCanvas(canvas);
  const total = sources.reduce((s, x) => s + x.views, 0) || 1;
  const cx = canvas.width / 2, cy = canvas.height / 2, r = Math.min(cx, cy) - 24;
  let angle = -Math.PI / 2;
  sources.forEach((s, i) => {
    const sweep = (s.views / total) * Math.PI * 2;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.arc(cx, cy, r, angle, angle + sweep);
    ctx.closePath();
    ctx.fillStyle = SOURCE_COLORS[i % SOURCE_COLORS.length];
    ctx.fill();
    angle += sweep;
  });
  ctx.beginPath(); ctx.arc(cx, cy, r * 0.55, 0, Math.PI * 2);
  ctx.fillStyle = "#151b24"; ctx.fill();
  ctx.fillStyle = "#e8eef7"; ctx.font = "26px sans-serif"; ctx.textAlign = "center";
  ctx.fillText(fmt(total), cx, cy + 2);
  ctx.font = "19px sans-serif"; ctx.fillStyle = "#8fa3c0";
  ctx.fillText("views / 60s", cx, cy + 30);
  ctx.textAlign = "left";
}

function renderStats(stats) {
  const t = stats.totals, w = stats.window;
  $("k-views").textContent = fmt(t.page_views);
  $("k-views-w").textContent = `${fmt(w.page_views)} in last 60s`;
  $("k-signups").textContent = fmt(t.signups);
  $("k-signups-w").textContent = `${fmt(w.signups)} in last 60s`;
  $("k-purchases").textContent = fmt(t.purchases);
  $("k-purchases-w").textContent = `${fmt(w.purchases)} in last 60s`;
  $("k-revenue").textContent = money(t.revenue);
  $("k-revenue-w").textContent = `${money(t.revenue)} all time`;
  $("k-rate").textContent = w.events_per_second.toFixed(1);

  drawTraffic($("chart-traffic"), stats.buckets);
  drawFunnel($("chart-funnel"), stats.funnel);
  drawSources($("chart-sources"), stats.sources);

  const f = stats.funnel;
  $("funnel-note").textContent =
    `view→signup ${(f.view_to_signup * 100).toFixed(1)}% · signup→purchase ${(f.signup_to_purchase * 100).toFixed(1)}% · view→purchase ${(f.view_to_purchase * 100).toFixed(1)}%`;

  $("source-list").innerHTML = stats.sources
    .map((s) => `<li><span>${s.source}</span><span class="n">${fmt(s.views)}</span></li>`).join("");
  $("page-list").innerHTML = stats.top_pages
    .map((p) => `<li><span>${p.page}</span><span class="n">${fmt(p.views)} views</span></li>`).join("");
}

async function refreshStats() {
  try {
    const res = await fetch("/api/stats");
    if (res.ok) renderStats(await res.json());
  } catch (e) { /* stream indicator communicates outages */ }
}

function feedItem(event) {
  const li = document.createElement("li");
  const tag = document.createElement("span");
  tag.className = `tag ${event.type}`;
  tag.textContent = event.type.replace("_", " ");
  const what = document.createElement("span");
  what.textContent = event.type === "purchase"
    ? `${event.page} — $${Number(event.amount).toFixed(2)}`
    : event.page;
  const meta = document.createElement("span");
  meta.className = "meta";
  meta.textContent = event.source;
  li.append(tag, what, meta);
  return li;
}

function connectStream() {
  const source = new EventSource("/api/stream");
  source.addEventListener("open", () => {
    $("dot").classList.add("on");
    $("status-text").textContent = "live";
  });
  source.addEventListener("hello", () => { $("dot").classList.add("on"); $("status-text").textContent = "live"; });
  source.addEventListener("message", (ev) => {
    let event;
    try { event = JSON.parse(ev.data); } catch { return; }
    const feed = $("feed");
    feed.prepend(feedItem(event));
    while (feed.children.length > 14) feed.lastChild.remove();
  });
  source.onerror = () => {
    $("dot").classList.remove("on");
    $("status-text").textContent = "reconnecting…";
  };
}

refreshStats();
setInterval(refreshStats, 1500);
connectStream();
