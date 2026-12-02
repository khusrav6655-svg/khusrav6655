/* MIRON ERP — графики на чистом SVG: линии, области, столбцы (в т.ч. стопкой), комбинированный, кольцо, круг, гистограмма */
"use strict";
const PALETTE = ["#4c9bff", "#22d3ee", "#a78bfa", "#34d399", "#fbbf24", "#fb7185", "#f97316", "#94a3b8", "#2dd4bf", "#c084fc"];
const NS = "http://www.w3.org/2000/svg";
function sv(tag, a, ...kids) {
  const e = document.createElementNS(NS, tag);
  for (const k in (a || {})) if (a[k] != null) e.setAttribute(k, a[k]);
  kids.forEach((c) => { if (c != null) e.appendChild(typeof c === "string" ? document.createTextNode(c) : c); });
  return e;
}
let tipEl;
function tip(html, x, y) {
  if (!tipEl) { tipEl = document.createElement("div"); tipEl.className = "tip glass"; document.body.appendChild(tipEl); }
  if (!html) { tipEl.style.display = "none"; return; }
  while (tipEl.firstChild) tipEl.removeChild(tipEl.firstChild);
  html.forEach((row) => { const d = document.createElement("div"); if (row.c) { const i = document.createElement("i"); i.style.background = row.c; d.appendChild(i); } d.appendChild(document.createTextNode(row.t)); if (row.b) d.className = "b"; tipEl.appendChild(d); });
  tipEl.style.display = "block";
  const w = tipEl.offsetWidth, hh = tipEl.offsetHeight;
  tipEl.style.left = Math.min(x + 14, window.innerWidth - w - 8) + "px";
  tipEl.style.top = Math.max(8, Math.min(y + 14, window.innerHeight - hh - 8)) + "px";
}
function niceMax(v) {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v))), f = v / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
}
const short = (v) => { const a = Math.abs(v); return a >= 1e6 ? fmt(v / 1e6, 1) + " млн" : a >= 1e4 ? fmt(v / 1e3, 0) + " тыс" : fmt(v, a < 10 && a % 1 ? 1 : 0); };

/* Универсальный график по оси X. series: [{name, values, type:'bar'|'line'|'area', color}] */
function xyChart(host, o) {
  const draw = () => {
    while (host.firstChild) host.removeChild(host.firstChild);
    const labels = o.labels || [], n = labels.length;
    if (!n || !o.series.some((s) => s.values.some((v) => v))) { host.appendChild(Object.assign(document.createElement("div"), { className: "empty", textContent: "За этот период данных нет" })); return; }
    const W = Math.max(host.clientWidth, 280), H = o.height || 250, m = { l: 46, r: 12, t: 10, b: 28 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const bars = o.series.filter((s) => s.type === "bar"), lines = o.series.filter((s) => s.type !== "bar");
    const col = (s, i) => s.color || PALETTE[i % PALETTE.length];
    let max = 0, min = 0;
    if (o.stacked) labels.forEach((_, i) => { let pos = 0, neg = 0; bars.forEach((s) => { const v = s.values[i] || 0; if (v >= 0) pos += v; else neg += v; }); max = Math.max(max, pos); min = Math.min(min, neg); });
    else bars.forEach((s) => s.values.forEach((v) => { max = Math.max(max, v); min = Math.min(min, v); }));
    lines.forEach((s) => s.values.forEach((v) => { max = Math.max(max, v); min = Math.min(min, v); }));
    max = niceMax(max); if (min < 0) min = -niceMax(-min);
    const y = (v) => m.t + ih - ((v - min) / (max - min)) * ih;
    const band = iw / n, cx = (i) => m.l + band * i + band / 2;
    const svg = sv("svg", { viewBox: "0 0 " + W + " " + H, width: W, height: H, role: "img", "aria-label": o.title || "График" });
    for (let t = 0; t <= 4; t++) {
      const v = min + ((max - min) * t) / 4, yy = y(v);
      svg.appendChild(sv("line", { x1: m.l, x2: W - m.r, y1: yy, y2: yy, class: "grid" }));
      svg.appendChild(sv("text", { x: m.l - 6, y: yy + 4, class: "ax", "text-anchor": "end" }, short(v)));
    }
    const step = Math.ceil(n / Math.max(1, Math.floor(iw / 54)));
    labels.forEach((l, i) => { if (i % step === 0) svg.appendChild(sv("text", { x: cx(i), y: H - 8, class: "ax", "text-anchor": "middle" }, String(l))); });
    // столбцы
    const gw = Math.min(band * 0.72, 46), bw = o.stacked ? gw : gw / Math.max(1, bars.length);
    bars.forEach((s, bi) => {
      const ci = o.series.indexOf(s);
      labels.forEach((_, i) => {
        const v = s.values[i] || 0; if (!v) return;
        let base = 0;
        if (o.stacked) bars.slice(0, bi).forEach((p) => { const pv = p.values[i] || 0; if ((pv >= 0) === (v >= 0)) base += pv; });
        const top = o.stacked ? base + v : v, bot = o.stacked ? base : 0;
        const x0 = o.stacked ? cx(i) - gw / 2 : cx(i) - gw / 2 + bi * bw;
        const yt = Math.min(y(top), y(bot)), hh = Math.max(1, Math.abs(y(top) - y(bot)));
        svg.appendChild(sv("rect", { x: x0, y: yt, width: Math.max(1, bw - (o.stacked ? 0 : 2)), height: hh, rx: 2.5, fill: col(s, ci), class: "bar" }));
      });
    });
    // линии и области
    lines.forEach((s) => {
      const ci = o.series.indexOf(s), pts = s.values.map((v, i) => [cx(i), y(v || 0)]);
      if (!pts.length) return;
      const path = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
      if (s.type === "area") {
        const gid = "g" + Math.random().toString(36).slice(2, 8);
        svg.appendChild(sv("defs", null, sv("linearGradient", { id: gid, x1: 0, y1: 0, x2: 0, y2: 1 }, sv("stop", { offset: "0%", "stop-color": col(s, ci), "stop-opacity": ".45" }), sv("stop", { offset: "100%", "stop-color": col(s, ci), "stop-opacity": "0" }))));
        svg.appendChild(sv("path", { d: path + " L" + pts[pts.length - 1][0] + " " + y(0) + " L" + pts[0][0] + " " + y(0) + " Z", fill: "url(#" + gid + ")" }));
      }
      svg.appendChild(sv("path", { d: path, fill: "none", stroke: col(s, ci), "stroke-width": 2.4, "stroke-linejoin": "round", "stroke-linecap": "round", class: "glowline" }));
      if (n <= 31) pts.forEach((p) => svg.appendChild(sv("circle", { cx: p[0], cy: p[1], r: 3, fill: "#0b1226", stroke: col(s, ci), "stroke-width": 2 })));
    });
    // наведение
    const cross = sv("line", { y1: m.t, y2: m.t + ih, class: "cross", style: "display:none" });
    svg.appendChild(cross);
    const hit = sv("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent" });
    const at = (ev) => {
      const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.floor(((ev.clientX - r.left) * (W / r.width) - m.l) / band)));
      cross.setAttribute("x1", cx(i)); cross.setAttribute("x2", cx(i)); cross.style.display = "";
      tip([{ t: String(labels[i]), b: true }].concat(o.series.map((s, k) => ({ c: col(s, k), t: s.name + ": " + (o.fmt ? o.fmt(s.values[i] || 0) : money(s.values[i] || 0)) }))), ev.clientX, ev.clientY);
    };
    hit.addEventListener("mousemove", at); hit.addEventListener("touchstart", (e) => at(e.touches[0]), { passive: true });
    hit.addEventListener("mouseleave", () => { tip(null); cross.style.display = "none"; });
    svg.appendChild(hit);
    host.appendChild(svg);
    if (o.series.length > 1 || o.legend) host.appendChild(legend(o.series.map((s, i) => ({ name: s.name, color: col(s, i) }))));
  };
  draw();
  if (window.ResizeObserver) { let last = host.clientWidth; new ResizeObserver(() => { if (host.isConnected && Math.abs(host.clientWidth - last) > 8) { last = host.clientWidth; draw(); } }).observe(host); }
}
function legend(items) {
  const d = document.createElement("div"); d.className = "legend";
  items.forEach((it) => { const s = document.createElement("span"); const i = document.createElement("i"); i.style.background = it.color; s.appendChild(i); s.appendChild(document.createTextNode(it.name)); d.appendChild(s); });
  return d;
}
/* Кольцо или круг. items: [{name, value}] */
function donut(host, o) {
  while (host.firstChild) host.removeChild(host.firstChild);
  let items = (o.items || []).filter((i) => i.value > 0);
  if (!items.length) { host.appendChild(Object.assign(document.createElement("div"), { className: "empty", textContent: "За этот период данных нет" })); return; }
  if (items.length > 8) { const rest = items.slice(7).reduce((a, b) => a + b.value, 0); items = items.slice(0, 7).concat([{ name: "Прочее", value: rest }]); }
  const total = items.reduce((a, b) => a + b.value, 0), S = 190, R = 88, r = o.pie ? 0 : 56, c = S / 2;
  const svg = sv("svg", { viewBox: "0 0 " + S + " " + S, width: S, height: S, class: "donut", role: "img", "aria-label": o.title || "Диаграмма" });
  let a0 = -Math.PI / 2;
  const f = o.fmt || money;
  items.forEach((it, i) => {
    const a1 = a0 + (it.value / total) * Math.PI * 2 - (items.length > 1 ? 0.012 : 0), big = a1 - a0 > Math.PI ? 1 : 0;
    const P = (rad, a) => (c + rad * Math.cos(a)).toFixed(2) + " " + (c + rad * Math.sin(a)).toFixed(2);
    const d = items.length === 1 ? "M" + P(R, 0) + " A" + R + " " + R + " 0 1 1 " + P(R, Math.PI) + " A" + R + " " + R + " 0 1 1 " + P(R, 0) + (r ? " M" + P(r, 0) + " A" + r + " " + r + " 0 1 0 " + P(r, Math.PI) + " A" + r + " " + r + " 0 1 0 " + P(r, 0) : "")
      : "M" + P(R, a0) + " A" + R + " " + R + " 0 " + big + " 1 " + P(R, a1) + (r ? " L" + P(r, a1) + " A" + r + " " + r + " 0 " + big + " 0 " + P(r, a0) + " Z" : " L" + c + " " + c + " Z");
    const p = sv("path", { d, fill: PALETTE[i % PALETTE.length], class: "slice", "fill-rule": "evenodd" });
    const show = (ev) => tip([{ c: PALETTE[i % PALETTE.length], t: it.name, b: true }, { t: f(it.value) + " · " + fmt((it.value / total) * 100, 1) + "%" }], ev.clientX, ev.clientY);
    p.addEventListener("mousemove", show); p.addEventListener("mouseleave", () => tip(null)); p.addEventListener("touchstart", (e) => show(e.touches[0]), { passive: true });
    svg.appendChild(p); a0 += (it.value / total) * Math.PI * 2;
  });
  if (!o.pie) {
    svg.appendChild(sv("text", { x: c, y: c - 2, "text-anchor": "middle", class: "dn-v" }, o.center != null ? o.center : short(total)));
    if (o.sub) svg.appendChild(sv("text", { x: c, y: c + 16, "text-anchor": "middle", class: "ax" }, o.sub));
  }
  const wrap = document.createElement("div"); wrap.className = "donut-wrap";
  wrap.appendChild(svg);
  const lg = document.createElement("div"); lg.className = "legend col";
  items.forEach((it, i) => { const s = document.createElement("span"); const k = document.createElement("i"); k.style.background = PALETTE[i % PALETTE.length]; s.appendChild(k); s.appendChild(document.createTextNode(it.name + " — " + fmt((it.value / total) * 100, 0) + "%")); lg.appendChild(s); });
  wrap.appendChild(lg); host.appendChild(wrap);
}
/* Горизонтальные столбцы-рейтинг: items [{name, value, sub}] */
function rank(host, items, f) {
  while (host.firstChild) host.removeChild(host.firstChild);
  if (!items.length) { host.appendChild(Object.assign(document.createElement("div"), { className: "empty", textContent: "За этот период данных нет" })); return; }
  const max = Math.max(...items.map((i) => Math.abs(i.value))) || 1;
  items.forEach((it, i) => {
    const row = document.createElement("div"); row.className = "rank-row";
    const l = document.createElement("div"); l.className = "rank-n"; l.textContent = it.name; l.title = it.name;
    const bar = document.createElement("div"); bar.className = "rank-bar";
    const fill = document.createElement("i"); fill.style.width = Math.max(2, (Math.abs(it.value) / max) * 100) + "%"; fill.style.background = PALETTE[i % PALETTE.length]; bar.appendChild(fill);
    const v = document.createElement("div"); v.className = "rank-v"; v.textContent = (f || money)(it.value);
    row.appendChild(l); row.appendChild(bar); row.appendChild(v); host.appendChild(row);
  });
}
