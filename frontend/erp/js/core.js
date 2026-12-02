/* MIRON ERP — ядро: запросы, разметка без innerHTML, окна, периоды, таблицы */
"use strict";
const $ = (s, r) => (r || document).querySelector(s);

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  let after = null;
  for (const k in (attrs || {})) {
    const v = attrs[k];
    if (v == null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k.slice(0, 2) === "on" && typeof v === "function") e.addEventListener(k.slice(2), v);
    else if (k === "value" || k === "checked" || k === "disabled" || k === "selected") (after = after || []).push([k, v]);
    else if (v === true) e.setAttribute(k, "");
    else e.setAttribute(k, String(v));
  }
  const add = (c) => {
    if (c == null || c === false) return;
    if (Array.isArray(c)) c.forEach(add);
    else e.appendChild(c.nodeType ? c : document.createTextNode(String(c)));
  };
  kids.forEach(add);
  if (after) after.forEach(([k, v]) => { e[k] = v; });
  return e;
}
const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };

const num = (x) => Number(x) || 0;
const fmt = (x, d) => num(x).toLocaleString("ru-RU", { maximumFractionDigits: d == null ? 2 : d, minimumFractionDigits: 0 });
const money = (x) => fmt(x) + " с.";
const pad = (n) => String(n).padStart(2, "0");
const ymd = (d) => d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
const dtime = (ts) => { const d = new Date(ts * 1000); return pad(d.getDate()) + "." + pad(d.getMonth() + 1) + "." + d.getFullYear() + " " + pad(d.getHours()) + ":" + pad(d.getMinutes()); };
const dshort = (s) => { const p = String(s).split("-"); return p.length === 3 ? p[2] + "." + p[1] : s; };

/* ---------- запросы ---------- */
const state = { me: null, branches: [], branch: 0, period: { key: "today", from: "", to: "" }, shop: {} };
let onUnauthorized = () => {};

async function api(method, url, body, opts) {
  const o = { method, headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" };
  if (body instanceof FormData) o.body = body;
  else if (body !== undefined && body !== null) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(body); }
  let r;
  try { r = await fetch("/office/api" + url, o); }
  catch (e) { throw new Error("Нет связи с сервером. Проверьте интернет и повторите"); }
  if (opts && opts.raw) return r;
  let d = {};
  try { d = await r.json(); } catch (e) { /* пусто */ }
  if (r.status === 401 && !(opts && opts.quiet)) onUnauthorized();
  if (!r.ok) { const er = new Error(d.message || "Ошибка " + r.status); er.status = r.status; er.code = d.error; throw er; }
  return d;
}
const GET = (u) => api("GET", u), POST = (u, b) => api("POST", u, b || {}), PUT = (u, b) => api("PUT", u, b || {}), DEL = (u) => api("DELETE", u);
const qs = (o) => { const p = new URLSearchParams(); for (const k in o) if (o[k] !== "" && o[k] != null && o[k] !== false) p.set(k, o[k]); const s = p.toString(); return s ? "?" + s : ""; };
const periodQs = () => "from=" + state.period.from + "&to=" + state.period.to;

/* ---------- права ---------- */
const can = (p) => !!state.me && (state.me.role === "owner" || state.me.perms.indexOf(p) >= 0);
const canAny = (...ps) => ps.some(can);
const isOwner = () => !!state.me && state.me.role === "owner";

/* ---------- уведомления и окна ---------- */
let toastTimer;
function toast(msg, bad) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.className = "toast"; }, bad ? 5200 : 2600);
}
const fail = (e) => toast(e && e.message ? e.message : "Что-то пошло не так", true);

function modal(title, content, buttons, wide) {
  const root = $("#modal");
  const close = () => { root.hidden = true; clear(root); document.removeEventListener("keydown", esc); };
  const esc = (ev) => { if (ev.key === "Escape") close(); };
  clear(root);
  const btns = (buttons || []).map((b) => h("button", { class: "btn " + (b.cls || ""), type: "button", onclick: async (ev) => {
    const el = ev.currentTarget; if (b.close) return close();
    el.disabled = true;
    try { const r = await b.run(); if (r !== false) close(); } catch (e) { fail(e); } finally { el.disabled = false; }
  } }, b.label));
  root.appendChild(h("div", { class: "modal-back", onclick: (ev) => { if (ev.target === ev.currentTarget) close(); } },
    h("div", { class: "modal-box glass" + (wide ? " wide" : ""), role: "dialog", "aria-modal": "true" },
      h("div", { class: "modal-head" }, h("h3", null, title), h("button", { class: "icon-btn", type: "button", "aria-label": "Закрыть", onclick: close }, "×")),
      h("div", { class: "modal-body" }, content),
      btns.length ? h("div", { class: "modal-foot" }, btns) : null)));
  root.hidden = false;
  document.addEventListener("keydown", esc);
  const f = root.querySelector("input,select,textarea"); if (f) setTimeout(() => f.focus(), 30);
  return close;
}
function confirmBox(title, text, okLabel, danger) {
  return new Promise((res) => {
    let done = false;
    const fin = (v) => { if (!done) { done = true; res(v); } };
    const c = modal(title, h("p", { class: "muted-p" }, text), [
      { label: "Отмена", close: true, cls: "ghost" },
      { label: okLabel || "Да", cls: danger ? "danger" : "primary", run: () => { fin(true); } }]);
    const obs = new MutationObserver(() => { if ($("#modal").hidden) { fin(false); obs.disconnect(); } });
    obs.observe($("#modal"), { attributes: true, attributeFilter: ["hidden"] });
  });
}

/* ---------- поля ---------- */
function field(label, input, hint) { return h("label", { class: "fld" }, h("span", null, label), input, hint ? h("small", null, hint) : null); }
const input = (a) => h("input", Object.assign({ class: "inp" }, a));
function select(options, value, a) {
  return h("select", Object.assign({ class: "inp" }, a || {}), options.map((o) => h("option", { value: o[0], selected: String(o[0]) === String(value) }, o[1])));
}
const METHODS = [["cash", "Наличные"], ["card", "Карта"], ["transfer", "Перевод"]];

/* ---------- период ---------- */
const PRESETS = [["today", "Сегодня"], ["yesterday", "Вчера"], ["week", "Неделя"], ["month", "Месяц"], ["year", "Год"], ["custom", "Свой период"]];
function setPreset(key, from, to) {
  const now = new Date(), d = (n) => new Date(now.getFullYear(), now.getMonth(), now.getDate() - n);
  let a = now, b = now;
  if (key === "today") { a = b = now; }
  else if (key === "yesterday") { a = b = d(1); }
  else if (key === "week") { a = d(6); }
  else if (key === "month") { a = new Date(now.getFullYear(), now.getMonth(), 1); }
  else if (key === "year") { a = new Date(now.getFullYear(), 0, 1); }
  state.period = { key, from: key === "custom" ? from : ymd(a), to: key === "custom" ? to : ymd(b) };
}
setPreset("today");
function periodBar(onChange) {
  const wrap = h("div", { class: "period" });
  const draw = () => {
    clear(wrap);
    PRESETS.forEach(([k, t]) => wrap.appendChild(h("button", { type: "button", class: "chip" + (state.period.key === k ? " on" : ""), onclick: () => {
      if (k === "custom") { state.period.key = "custom"; draw(); return; }
      setPreset(k); draw(); onChange();
    } }, t)));
    if (state.period.key === "custom") {
      const f = input({ type: "date", value: state.period.from }), t = input({ type: "date", value: state.period.to });
      const go = () => { if (f.value && t.value) { setPreset("custom", f.value, t.value); onChange(); } };
      f.addEventListener("change", go); t.addEventListener("change", go);
      wrap.appendChild(h("span", { class: "dates" }, f, " — ", t));
    }
  };
  draw();
  return wrap;
}

/* ---------- таблицы ---------- */
function table(cols, rows, empty) {
  if (!rows.length) return h("div", { class: "empty" }, empty || "Пока ничего нет");
  return h("div", { class: "tbl-wrap" }, h("table", { class: "tbl" },
    h("thead", null, h("tr", null, cols.map((c) => h("th", { class: c.cls || "" }, c.t)))),
    h("tbody", null, rows.map((r) => h("tr", r._cls ? { class: r._cls } : null, cols.map((c) => h("td", { class: c.cls || "", "data-label": c.t }, c.r ? c.r(r) : (r[c.k] == null ? "" : String(r[c.k])))))))));
}
function kpi(label, value, sub, tone) {
  return h("div", { class: "kpi glass " + (tone || "") }, h("div", { class: "kpi-l" }, label), h("div", { class: "kpi-v" }, value), sub ? h("div", { class: "kpi-s" }, sub) : null);
}
const badge = (t, tone) => h("span", { class: "badge " + (tone || "") }, t);
function loader() { return h("div", { class: "loading" }, h("span", { class: "spin" }), " Загрузка…"); }
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

/* печать: выводим узел в #print и вызываем печать браузера (там же «Сохранить как PDF») */
function printNode(node) {
  const p = $("#print"); clear(p); p.appendChild(node);
  document.body.classList.add("printing");
  const done = () => { document.body.classList.remove("printing"); window.removeEventListener("afterprint", done); };
  window.addEventListener("afterprint", done);
  setTimeout(() => window.print(), 50);
}
function download(path) { const a = h("a", { href: "/office/api" + path, download: "" }); document.body.appendChild(a); a.click(); a.remove(); }

/* ---------- реестр разделов ---------- */
const VIEWS = [];
const GROUPS = { dash: "a", pos: "b", sales: "b", products: "c", stock: "c", catalog: "c", receipts: "c", transfers: "c", customers: "d", suppliers: "d", finance: "e", currencies: "e", reports: "e", team: "f", staff: "f", audit: "f", settings: "f", account: "g" };
function reg(id, title, icon, test, render) { VIEWS.push({ id, title, icon, test, render, group: GROUPS[id] || "z" }); }

/* ---------- автоцена ---------- */
async function pricing(fresh) { if (!state.pricing || fresh) state.pricing = await GET("/pricing"); return state.pricing; }
function autoPrice(cost, pct, step) {
  const p = num(cost) * (1 + num(pct) / 100);
  return step > 0 ? Math.round(Math.ceil(p / step - 1e-9) * step * 100) / 100 : Math.round(p * 100) / 100;
}
