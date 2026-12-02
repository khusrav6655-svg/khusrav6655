"use strict";
/* MironShop — панель владельца. Только DOM/textContent, без innerHTML. */
(function () {
  const $ = (s, r) => (r || document).querySelector(s);
  const SVGNS = "http://www.w3.org/2000/svg";
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const k in (props || {})) {
      const v = props[k]; if (v === null || v === undefined || v === false) continue;
      if (k === "class") e.className = v; else if (k === "text") e.textContent = v;
      else if (k.slice(0, 2) === "on") e.addEventListener(k.slice(2), v);
      else if (k === "value") e.value = v;
      else if (k === "checked" || k === "disabled" || k === "selected") e[k] = !!v;
      else e.setAttribute(k, v === true ? "" : v);
    }
    kids.flat().forEach(c => { if (c === null || c === undefined || c === false) return; e.appendChild(c.nodeType ? c : document.createTextNode(String(c))); });
    return e;
  }
  const sv = (tag, attrs, text) => { const e = document.createElementNS(SVGNS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text !== undefined) e.textContent = text; return e; };
  const clear = el => { while (el.firstChild) el.removeChild(el.firstChild); return el; };
  const money = n => new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Math.round((n || 0) * 100) / 100);
  const date = ts => (ts ? new Date(ts * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
  const dayOnly = ts => (ts ? new Date(ts * 1000).toLocaleDateString("ru-RU") : "—");
  let toastT;
  function toast(m) { const e = $("#toast"); e.textContent = m; e.classList.add("show"); clearTimeout(toastT); toastT = setTimeout(() => e.classList.remove("show"), 2200); }

  async function api(method, url, body, isForm) {
    const opt = { method, credentials: "same-origin", headers: {} };
    if (method !== "GET") opt.headers["X-Requested-With"] = "fetch";
    if (isForm) opt.body = body; else if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    let r; try { r = await fetch(url, opt); } catch (e) { throw { message: "Нет связи с сервером", status: 0 }; }
    let d = {}; try { d = await r.json(); } catch (e) { /* пусто */ }
    if (r.status === 401 && d.error === "admin_required") { showLogin(); throw Object.assign({ status: 401 }, d); }
    if (!r.ok) throw Object.assign({ status: r.status, message: "Ошибка " + r.status }, d);
    return d;
  }
  const fail = e => { if (e.status !== 401) toast(e.message || "Ошибка"); };

  // ---------------------------------------------------------------- вход
  function showLogin() {
    $("#shell").hidden = true; const box = clear($("#login")); box.hidden = false;
    const u = h("input", { autocomplete: "username", value: "sattorovamirjon" }), p = h("input", { type: "password", autocomplete: "current-password" }), msg = h("div");
    const form = h("form", {}, h("h1", { text: "Панель владельца MironShop" }), h("label", { class: "field" }, h("span", { text: "Логин" }), u), h("label", { class: "field" }, h("span", { text: "Пароль" }), p), msg, h("button", { class: "btn dark", style: "width:100%;justify-content:center;padding:.7rem", text: "Войти" }));
    form.addEventListener("submit", async e => {
      e.preventDefault(); clear(msg);
      try { await api("POST", "/admin/api/login", { username: u.value, password: p.value }); start(); } catch (er) { if (er.status !== 401 || er.message) msg.appendChild(h("div", { class: "msg err", text: er.message })); }
    });
    box.appendChild(form); p.focus();
  }

  // ---------------------------------------------------------------- каркас
  const SECTIONS = [["overview", "Обзор"], ["orders", "Заказы"], ["customers", "Участники"], ["products", "Товары"], ["promos", "Акции"], ["cats", "Категории"], ["reviews", "Отзывы"], ["settings", "Настройки"]];
  let cur = "overview", me = "", newOrders = 0;
  async function start() {
    $("#login").hidden = true; $("#shell").hidden = false;
    try { me = (await api("GET", "/admin/api/me")).admin || ""; } catch (e) { return; }
    drawSide(); open(cur);
  }
  function drawSide() {
    const s = clear($("#side")); s.appendChild(h("div", { class: "brand", text: "MironShop" }));
    SECTIONS.forEach(([k, l]) => s.appendChild(h("button", { class: k === cur ? "on" : "", "data-k": k, onclick: () => open(k) }, l, k === "orders" && newOrders ? h("span", { class: "n", text: String(newOrders) }) : null)));
    s.appendChild(h("div", { class: "sp" }));
    s.appendChild(h("a", { class: "btn ghost sm", href: "/", target: "_blank", rel: "noopener", text: "Открыть магазин", style: "justify-content:center;margin-bottom:.4rem" }));
    s.appendChild(h("button", { onclick: async () => { try { await api("POST", "/admin/api/logout"); } catch (e) { /* уже вышли */ } showLogin(); }, text: "Выйти" + (me ? " (" + me + ")" : "") }));
  }
  function open(k) {
    cur = k; drawSide();
    const label = (SECTIONS.find(x => x[0] === k) || [0, ""])[1];
    clear($("#bar")).appendChild(h("h1", { text: label }));
    const v = clear($("#view")); v.appendChild(h("div", { class: "empty", text: "Загрузка…" }));
    const fn = { overview, orders, customers, products, promos, cats, reviews, settings }[k];
    Promise.resolve(fn(v)).catch(e => { clear(v).appendChild(h("div", { class: "msg err", text: e.message || "Ошибка" })); });
  }
  function modal(content) {
    const m = clear($("#modal")); m.hidden = false;
    m.appendChild(h("div", { class: "sheet" }, h("button", { class: "btn ghost sm", style: "position:absolute;right:.8rem;top:.8rem", onclick: closeModal, text: "Закрыть" }), content));
    m.onclick = e => { if (e.target === m) closeModal(); };
  }
  function closeModal() { const m = $("#modal"); m.hidden = true; clear(m); }
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeModal(); });
  const field = (label, input) => h("label", { class: "field" }, h("span", { text: label }), input);

  // ---------------------------------------------------------------- Обзор / аналитика
  const KPI = [["visitors", "Посетители", v => String(v)], ["sessions", "Заходы", v => String(v)], ["product_views", "Просмотры товаров", v => String(v)], ["carts", "Положили в корзину", v => String(v)],
    ["orders", "Заказы", v => String(v)], ["revenue", "Выручка, сомони", money], ["new_customers", "Новые участники", v => String(v)], ["conversion", "Заказов на 100 заходов", v => v + "%"]];
  const SRC = { direct: "Напрямую", telegram: "Telegram", whatsapp: "WhatsApp", instagram: "Instagram", facebook: "Facebook", google: "Google", yandex: "Яндекс" };
  const DEV = { mobile: "Телефон", tablet: "Планшет", desktop: "Компьютер" };
  const LNG = { ru: "Русский", tg: "Тоҷикӣ" };
  const FUN = { sessions: "Зашли на сайт", product: "Открыли товар", cart: "Положили в корзину", checkout: "Дошли до оформления", orders: "Оформили заказ" };

  function hbars(rows, labeler) {
    const max = Math.max(1, ...rows.map(r => r.n)); if (!rows.length) return h("div", { class: "empty", text: "Пока нет данных" });
    return h("div", {}, rows.map(r => h("div", { class: "hb" }, h("span", { text: labeler(r.name), title: labeler(r.name) }), h("div", { class: "t" }, h("i", { style: "width:" + (100 * r.n / max) + "%" })), h("b", { text: String(r.n) }))));
  }
  function barChart(data, key, color, fmt) {
    const W = 640, H = 170, pl = 34, pb = 20, n = data.length, max = Math.max(1, ...data.map(d => d[key]));
    const s = sv("svg", { viewBox: "0 0 " + W + " " + H, class: "chart", role: "img" });
    for (let i = 0; i <= 3; i++) { const y = 8 + (H - pb - 8) * i / 3; s.appendChild(sv("line", { x1: pl, x2: W, y1: y, y2: y, stroke: "#e2e8f0" })); s.appendChild(sv("text", { x: pl - 4, y: y + 3, "text-anchor": "end" }, fmt(max * (1 - i / 3)))); }
    const bw = (W - pl) / n;
    data.forEach((d, i) => {
      const hh = (H - pb - 8) * d[key] / max; const x = pl + i * bw;
      const r = sv("rect", { x: x + bw * .15, y: H - pb - hh, width: Math.max(1, bw * .7), height: hh, rx: 2, fill: color }); r.appendChild(sv("title", {}, d.date.slice(5).split("-").reverse().join(".") + ": " + fmt(d[key]))); s.appendChild(r);
      if (i % Math.ceil(n / 8) === 0) s.appendChild(sv("text", { x: x + bw / 2, y: H - 5, "text-anchor": "middle" }, d.date.slice(5).split("-").reverse().join(".")));
    });
    return s;
  }
  async function overview(v) {
    const [a, st] = await Promise.all([api("GET", "/admin/api/analytics?days=30"), api("GET", "/admin/api/stats?days=30")]);
    clear(v);
    const c = a.compare;
    const vt = { better: ["📈", "Эта неделя лучше прошлой"], worse: ["📉", "Эта неделя слабее прошлой"], same: ["➖", "Неделя такая же, как прошлая"], empty: ["🕐", "Данных пока мало"] }[a.verdict];
    v.appendChild(h("div", { class: "verdict " + a.verdict }, h("span", { text: vt[0], style: "font-size:1.6rem" }), h("div", {}, vt[1], h("small", { text: "Последние 7 дней сравниваются с 7 днями до них. Сейчас на сайте: " + a.online_now }))));
    v.appendChild(h("div", { class: "cards" }, KPI.map(([k, label, f]) => {
      const x = c[k], d = x.delta, cls = d === null || d === 0 ? "flat" : d > 0 ? "up" : "down";
      return h("div", { class: "kpi" }, h("div", { class: "l", text: label }), h("div", { class: "v", text: f(x.now) }), h("div", { class: "d " + cls, text: d === null ? "—" : (d > 0 ? "▲ +" : d < 0 ? "▼ " : "") + d + "%" }), h("div", { class: "p", text: "прошлая неделя: " + f(x.before) }));
    })));
    v.appendChild(h("div", { class: "two" },
      h("div", { class: "panel" }, h("h2", { text: "Посетители по дням (30 дней)" }), barChart(a.series, "visitors", "#12b5a6", x => String(Math.round(x)))),
      h("div", { class: "panel" }, h("h2", { text: "Выручка по дням, сомони" }), barChart(a.series, "revenue", "#2563eb", x => money(x)))));
    v.appendChild(h("div", { class: "panel" }, h("h2", { text: "Неделя за неделей" }), h("div", { class: "scroll" }, h("table", {},
      h("tr", {}, ["Период", "Посетители", "Заходы", "Просмотры", "Заказы", "Выручка", "Новые участники"].map((x, i) => h("th", { class: i ? "num" : "", text: x }))),
      a.weeks.slice().reverse().map((w, i) => h("tr", { class: i === 0 ? "now" : "" }, h("td", { text: w.from + " – " + w.to + (i === 0 ? " (сейчас)" : "") }), [w.visitors, w.sessions, w.product_views, w.orders, money(w.revenue), w.new_customers].map(x => h("td", { class: "num", text: String(x) }))))))));
    const fmax = Math.max(1, a.funnel[0].value);
    v.appendChild(h("div", { class: "two" },
      h("div", { class: "panel" }, h("h2", { text: "Путь покупателя" }), a.funnel.map((f, i) => h("div", { class: "hb" }, h("span", { text: FUN[f.key] }), h("div", { class: "t" }, h("i", { style: "width:" + (100 * f.value / fmax) + "%" })), h("b", { text: f.value + (i && a.funnel[i - 1].value ? " · " + Math.round(100 * f.value / a.funnel[i - 1].value) + "%" : "") })))),
      h("div", { class: "panel" }, h("h2", { text: "Откуда приходят" }), hbars(a.sources, n => SRC[n] || n))));
    v.appendChild(h("div", { class: "two" },
      h("div", { class: "panel" }, h("h2", { text: "С чего заходят" }), hbars(a.devices, n => DEV[n] || n)),
      h("div", { class: "panel" }, h("h2", { text: "Язык" }), hbars(a.languages, n => LNG[n] || n), h("h2", { style: "margin-top:1rem", text: "Новые и вернувшиеся" }), hbars([{ name: "Новые", n: a.new_vs_returning.new }, { name: "Вернулись", n: a.new_vs_returning.returning }], x => x))));
    v.appendChild(h("div", { class: "panel" }, h("h2", { text: "В какое время заходят (по часам)" }), hoursChart(a.hours)));
    v.appendChild(h("div", { class: "two" },
      h("div", { class: "panel" }, h("h2", { text: "Чаще всего смотрят" }), hbars(a.top_viewed.map(x => ({ name: x.name, n: x.views })), x => x)),
      h("div", { class: "panel" }, h("h2", { text: "Больше всего купили (30 дней)" }), st.top.length ? st.top.map(x => h("div", { class: "hb" }, h("span", { text: x.name }), h("span"), h("b", { text: x.qty + " шт · " + money(x.revenue) }))) : h("div", { class: "empty", text: "Пока нет заказов" }))));
    v.appendChild(h("div", { class: "panel" }, h("h2", { text: "Заканчивается на складе" }), st.low_stock.length ? st.low_stock.map(x => h("div", { class: "hb" }, h("span", { text: x.name }), h("span"), h("b", { text: x.stock + " " + (x.unit || "шт") }))) : h("div", { class: "empty", text: "Всё в порядке" })));
    v.appendChild(h("p", { style: "color:#64748b;font-size:.82rem", text: "Статистика анонимна: IP-адреса и личные данные посетителей не сохраняются, поисковые роботы и тех, кто включил «Не отслеживать», не считаем." }));
  }
  function hoursChart(hours) {
    const W = 640, H = 120, max = Math.max(1, ...hours.map(x => x.n)), bw = W / 24;
    const s = sv("svg", { viewBox: "0 0 " + W + " " + H, class: "chart" });
    hours.forEach(x => { const hh = (H - 20) * x.n / max; const r = sv("rect", { x: x.hour * bw + 2, y: H - 16 - hh, width: bw - 4, height: hh, rx: 2, fill: "#f59e0b" }); r.appendChild(sv("title", {}, x.hour + ":00 — " + x.n)); s.appendChild(r); if (x.hour % 3 === 0) s.appendChild(sv("text", { x: x.hour * bw + bw / 2, y: H - 3, "text-anchor": "middle" }, String(x.hour))); });
    return s;
  }

  // ---------------------------------------------------------------- Заказы
  const STATUS = { new: "Новый", confirmed: "Подтверждён", processing: "Собирается", completed: "Выполнен", cancelled: "Отменён" };
  async function orders(v) {
    let status = "", q = "";
    const list = h("div");
    const load = async () => {
      const d = await api("GET", "/admin/api/orders?limit=100&status=" + encodeURIComponent(status) + "&q=" + encodeURIComponent(q)); clear(list);
      newOrders = 0; drawSide();
      if (!d.orders.length) list.appendChild(h("div", { class: "empty", text: "Заказов нет" }));
      d.orders.forEach(o => list.appendChild(orderCard(o, load)));
    };
    const sel = h("select", {}, h("option", { value: "" }, "Все статусы"), Object.entries(STATUS).map(([k, l]) => h("option", { value: k }, l)));
    sel.addEventListener("change", () => { status = sel.value; load().catch(fail); });
    const inp = h("input", { type: "search", placeholder: "Номер, имя или телефон" }); let t; inp.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { q = inp.value; load().catch(fail); }, 300); });
    clear(v).append(h("div", { class: "tools" }, sel, inp), list); await load();
  }
  function orderCard(o, reload) {
    const wa = "https://wa.me/" + String(o.phone).replace(/\D/g, "") + "?text=" + encodeURIComponent("Здравствуйте! Ваш заказ " + o.number + " — " + STATUS[o.status]);
    const sel = h("select", {}, Object.entries(STATUS).map(([k, l]) => h("option", { value: k, selected: k === o.status }, l)));
    sel.addEventListener("change", async () => { try { await api("PUT", "/admin/api/orders/" + o.id + "/status", { status: sel.value }); toast("Статус обновлён"); reload(); } catch (e) { fail(e); reload(); } });
    return h("div", { class: "ord" },
      h("div", { class: "hd" }, h("span", { text: "№ " + o.number + " · " + date(o.created_at) }), h("span", { class: "st " + o.status, text: STATUS[o.status] })),
      h("div", { text: o.name + " · " + o.phone + " · " + (o.delivery === "delivery" ? "Доставка: " + (o.address || "") : "Самовывоз") }),
      o.note ? h("div", { style: "color:#64748b", text: "Комментарий: " + o.note }) : null,
      h("ul", { style: "margin:.4rem 0;padding-left:1.1rem" }, o.items.map(i => h("li", { text: i.name + " × " + i.qty + " = " + money(i.price * i.qty) }))),
      h("div", { style: "font-weight:800", text: "Итого: " + money(o.total) + " сомони" + (o.discount ? " (скидка " + money(o.discount) + (o.promo_code ? ", " + o.promo_code : "") + ")" : "") }),
      h("div", { class: "acts" }, sel, h("a", { class: "btn ghost sm", href: "tel:" + o.phone, text: "Позвонить" }), h("a", { class: "btn ghost sm", href: wa, target: "_blank", rel: "noopener", text: "WhatsApp" }), h("button", { class: "btn ghost sm", onclick: () => window.print(), text: "Печать" })));
  }

  // ---------------------------------------------------------------- Участники (покупатели)
  const SEG = { all: "Все", new: "Новые (до 7 дней)", active: "Активные (заказ за 30 дней)", sleeping: "Давно не заказывали", never: "Ещё не заказывали" };
  async function customers(v) {
    const d = await api("GET", "/admin/api/customers"); let seg = "all";
    const total = d.customers.length, tot = d.customers.reduce((s, c) => s + c.spent, 0);
    const box = h("div"), chips = h("div", { class: "tools" });
    const draw = () => {
      clear(chips); Object.entries(SEG).forEach(([k, l]) => chips.appendChild(h("button", { class: "chip" + (seg === k ? " on" : ""), onclick: () => { seg = k; draw(); }, text: l + " · " + (k === "all" ? total : (d.segments[k] || 0)) })));
      const rows = d.customers.filter(c => seg === "all" || c.segment === seg); clear(box);
      if (!rows.length) { box.appendChild(h("div", { class: "empty", text: "Здесь пока никого" })); return; }
      box.appendChild(h("div", { class: "panel scroll" }, h("table", {}, h("tr", {}, ["Покупатель", "Почта / телефон", "Группа", "Заказов", "Потратил", "Последний заказ", "Регистрация", "Telegram"].map((x, i) => h("th", { class: i === 3 || i === 4 ? "num" : "", text: x }))),
        rows.map(c => h("tr", { style: "cursor:pointer", onclick: () => customerDetail(c.id) }, h("td", { text: c.name || "—" }), h("td", { text: c.email || c.phone_pretty || c.phone }), h("td", {}, h("span", { class: "st " + c.segment, text: { new: "Новый", active: "Активный", sleeping: "Спит", never: "Не заказывал" }[c.segment] })), h("td", { class: "num", text: String(c.orders) }), h("td", { class: "num", text: money(c.spent) }), h("td", { text: dayOnly(c.last_order) }), h("td", { text: dayOnly(c.created_at) }), h("td", { text: c.tg ? "✓" : "—" }))))));
    };
    clear(v).append(h("div", { class: "cards" }, [["Всего участников", total], ["Активных", d.segments.active || 0], ["Новых за неделю", d.segments.new || 0], ["Принесли выручки, сомони", money(tot)]].map(([l, x]) => h("div", { class: "kpi" }, h("div", { class: "l", text: l }), h("div", { class: "v", text: String(x) })))), chips, box);
    draw();
  }
  async function customerDetail(id) {
    try {
      const d = await api("GET", "/admin/api/customers/" + id), c = d.customer;
      modal(h("div", {}, h("h2", { text: c.name || c.email || c.phone_pretty }), h("p", {}, [c.email, c.phone_pretty].filter(Boolean).join(" · "), " · зарегистрирован ", dayOnly(c.created_at), " · был на сайте ", dayOnly(c.last_login), " · Telegram: ", c.tg ? "подключён" : "нет"),
        c.phone ? h("div", { class: "acts" }, h("a", { class: "btn ghost sm", href: "tel:" + c.phone, text: "Позвонить" }), h("a", { class: "btn ghost sm", href: "https://wa.me/" + String(c.phone).replace(/\D/g, ""), target: "_blank", rel: "noopener", text: "WhatsApp" })) : (c.email ? h("div", { class: "acts" }, h("a", { class: "btn ghost sm", href: "mailto:" + c.email, text: "Написать на почту" })) : null),
        h("h3", { text: "Заказы (" + d.orders.length + ")" }), d.orders.length ? d.orders.map(o => orderCard(o, () => customerDetail(id))) : h("div", { class: "empty", text: "Заказов нет" })));
    } catch (e) { fail(e); }
  }

  // ---------------------------------------------------------------- Товары
  async function products(v) {
    const PER = 50; let list = [], cats = [], q = "", catF = 0, lowF = false, page = 1, total = 0, more = false, tok = 0;
    const body = h("div", { class: "panel scroll" }), pager = h("div", { class: "tools" });
    const load = async (p) => {
      page = p || 1; const my = ++tok;
      const u = "/admin/api/products?per=" + PER + "&page=" + page + "&cat=" + catF + (lowF ? "&low=1" : "") + (q ? "&q=" + encodeURIComponent(q) : "");
      try { const d = await api("GET", u); if (my !== tok) return; list = d.products; cats = d.categories; total = d.total; more = d.more; draw(); } catch (e) { fail(e); }
    };
    const catName = id => { const c = cats.find(x => x.id === id); return c ? c.name_ru : "—"; };
    const patch = async (p, data) => { try { const r = await api("PUT", "/admin/api/products/" + p.id, data); Object.assign(p, r.product); toast("Сохранено"); } catch (e) { fail(e); } };
    const draw = () => {
      const rows = list; clear(body); clear(pager);
      const pages = Math.max(1, Math.ceil(total / PER));
      pager.append(h("span", { style: "color:#64748b", text: "Найдено: " + total + " · страница " + page + " из " + pages }),
        h("button", { class: "btn ghost sm", text: "← Назад", disabled: page <= 1, onclick: () => load(page - 1) }),
        h("button", { class: "btn ghost sm", text: "Дальше →", disabled: !more, onclick: () => load(page + 1) }));
      if (!rows.length) { body.appendChild(h("div", { class: "empty", text: "Товаров нет" })); return; }
      body.appendChild(h("table", {}, h("tr", {}, ["", "Название", "Категория", "Цена", "Было", "Склад", "Видимость", ""].map((x, i) => h("th", { class: i === 3 || i === 4 || i === 5 ? "num" : "", text: x }))),
        rows.map(p => {
          const pr = h("input", { class: "q", type: "number", step: "0.01", value: p.price }); pr.addEventListener("change", () => patch(p, { price: Number(pr.value) }));
          const stk = h("input", { class: "q", type: "number", step: "1", value: p.stock }); stk.addEventListener("change", () => patch(p, { stock: Number(stk.value) }));
          const vis = h("input", { type: "checkbox", checked: !p.hidden, title: "Показывать в магазине" }); vis.addEventListener("change", () => patch(p, { hidden: !vis.checked }));
          return h("tr", {}, h("td", {}, p.image ? h("img", { class: "thumb", src: p.image, alt: "" }) : h("div", { class: "thumb", style: "background:#94a3b8", text: p.name.charAt(0).toUpperCase() })), h("td", { text: p.name }), h("td", { text: catName(p.category_id) }), h("td", { class: "num" }, pr), h("td", { class: "num", text: p.old_price ? money(p.old_price) : "—" }), h("td", { class: "num" }, stk), h("td", {}, vis),
            h("td", {}, h("button", { class: "btn ghost sm", onclick: () => editProduct(p), text: "Изменить" }), " ", h("button", { class: "btn bad sm", onclick: async () => { if (!confirm("Удалить «" + p.name + "»?")) return; try { await api("DELETE", "/admin/api/products/" + p.id); load(page); toast("Удалено"); } catch (e) { fail(e); } }, text: "Удалить" })));
        })));
    };
    function editProduct(p) {
      const isNew = !p; p = p || { name: "", price: "", old_price: "", category_id: cats[0] ? cats[0].id : null, description: "", specs: {}, stock: 0, unit: "шт", brand: "", tag: "", image: "", hidden: false };
      const specsText = typeof p.specs === "string" ? p.specs : Object.entries(p.specs || {}).map(([k, x]) => k + ": " + x).join("; ");
      const f = {
        name: h("input", { value: p.name, maxlength: "160" }), price: h("input", { type: "number", step: "0.01", value: p.price }), old: h("input", { type: "number", step: "0.01", value: p.old_price || "" }),
        cat: h("select", {}, cats.map(c => h("option", { value: c.id, selected: c.id === p.category_id }, c.name_ru))), stock: h("input", { type: "number", value: p.stock }), unit: h("input", { value: p.unit || "шт" }),
        brand: h("input", { value: p.brand || "" }), tag: h("input", { value: p.tag || "", placeholder: "Хит, Новинка…" }), desc: h("textarea", { rows: "3" }, p.description || ""), specs: h("textarea", { rows: "2", placeholder: "Ток: 16 А; Тип: C" }, specsText),
        image: h("input", { value: p.image || "", placeholder: "/uploads/…" }), hidden: h("input", { type: "checkbox", checked: !!p.hidden }),
      };
      const preview = h("img", { class: "thumb", style: "width:90px;height:90px", alt: "", src: p.image || "" }); if (!p.image) preview.hidden = true;
      const file = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp" });
      file.addEventListener("change", async () => { if (!file.files[0]) return; const fd = new FormData(); fd.append("file", file.files[0]); try { const r = await api("POST", "/admin/api/upload", fd, true); f.image.value = r.url; preview.src = r.url; preview.hidden = false; toast("Фото загружено"); } catch (e) { fail(e); } });
      const msg = h("div"), save = h("button", { class: "btn", text: "Сохранить" });
      save.addEventListener("click", async () => {
        clear(msg); save.disabled = true;
        const data = { name: f.name.value, price: Number(f.price.value), old_price: f.old.value === "" ? null : Number(f.old.value), category_id: Number(f.cat.value) || null, description: f.desc.value, specs: f.specs.value, stock: Number(f.stock.value), unit: f.unit.value, brand: f.brand.value, tag: f.tag.value, image: f.image.value, hidden: f.hidden.checked };
        try { const r = isNew ? await api("POST", "/admin/api/products", data) : await api("PUT", "/admin/api/products/" + p.id, data); closeModal(); load(isNew ? 1 : page); toast("Сохранено"); }
        catch (e) { msg.appendChild(h("div", { class: "msg err", text: e.message })); save.disabled = false; }
      });
      modal(h("div", {}, h("h2", { text: isNew ? "Новый товар" : "Изменить товар" }), field("Название", f.name),
        h("div", { class: "grid2" }, field("Цена, сомони", f.price), field("Старая цена (для скидки)", f.old), field("Категория", f.cat), field("Бренд", f.brand), field("Остаток", f.stock), field("Единица", f.unit), field("Метка", f.tag)),
        field("Описание", f.desc), field("Характеристики (через «;»)", f.specs), h("div", {}, h("div", { style: "display:flex;gap:.6rem;align-items:center" }, preview, file)), field("Адрес фото", f.image),
        h("label", { style: "display:flex;gap:.4rem;align-items:center;margin:.5rem 0" }, f.hidden, "Скрыть из магазина"), msg, save));
    }
    function bulk() {
      const pct = h("input", { type: "number", min: "1", max: "90", value: "10" }), sel = h("select", {}, h("option", { value: "0" }, "Все товары"), cats.map(c => h("option", { value: c.id }, c.name_ru)));
      const msg = h("div");
      const run = async (reset) => {
        const where = sel.value === "0" ? "ВСЕХ товаров магазина" : "всех товаров категории «" + sel.options[sel.selectedIndex].text + "»";
        if (!confirm(reset ? "Снять скидки у " + where + "? Цены вернутся к «старым»." : "Поставить скидку " + pct.value + "% у " + where + "?")) return;
        try { const r = await api("POST", "/admin/api/products/discount", { category_id: Number(sel.value), percent: Number(pct.value), reset }); clear(msg).appendChild(h("div", { class: "msg ok", text: "Готово, изменено товаров: " + r.changed })); load(page); }
        catch (e) { clear(msg).appendChild(h("div", { class: "msg err", text: e.message })); }
      };
      modal(h("div", {}, h("h2", { text: "Скидка на группу товаров" }), field("Категория", sel), field("Скидка, %", pct), msg, h("div", { class: "acts" }, h("button", { class: "btn", text: "Применить скидку", onclick: () => run(false) }), h("button", { class: "btn ghost", text: "Снять скидки", onclick: () => run(true) }))));
    }
    function importCsv() {
      const file = h("input", { type: "file", accept: ".csv,text/csv,text/plain" }), msg = h("div"), go = h("button", { class: "btn", text: "Загрузить" });
      go.addEventListener("click", async () => {
        if (!file.files[0]) { clear(msg).appendChild(h("div", { class: "msg err", text: "Выберите файл CSV" })); return; }
        go.disabled = true; clear(msg).appendChild(h("div", { class: "msg", text: "Загружаю, это может занять до минуты…" }));
        const fd = new FormData(); fd.append("file", file.files[0]);
        try {
          const r = await api("POST", "/admin/api/import", fd, true); clear(msg);
          msg.appendChild(h("div", { class: "msg ok", text: "Добавлено: " + r.added + ", обновлено: " + r.updated + ", пропущено: " + r.skipped + ", новых категорий: " + r.categories_created }));
          (r.errors || []).slice(0, 10).forEach(x => msg.appendChild(h("div", { style: "color:#b91c1c;font-size:.85rem", text: x })));
          load(1);
        } catch (e) { clear(msg).appendChild(h("div", { class: "msg err", text: e.message })); }
        go.disabled = false;
      });
      modal(h("div", {}, h("h2", { text: "Загрузка товаров из файла" }),
        h("p", { style: "color:#64748b;font-size:.9rem", text: "Файл CSV (Excel → «Сохранить как» → CSV UTF-8). Первая строка — названия столбцов: артикул; название; цена; категория; бренд; остаток; описание; фото. Товар с уже существующим артикулом обновится, остальные добавятся. Новые категории создаются сами." }),
        file, msg, h("div", { class: "acts" }, go)));
    }
    const s = h("input", { type: "search", placeholder: "Поиск по названию" }); let st = null; s.addEventListener("input", () => { clearTimeout(st); st = setTimeout(() => { q = s.value.trim(); load(1); }, 300); });
    const cf = h("select", {}, h("option", { value: "0" }, "Все категории")); cf.addEventListener("change", () => { catF = Number(cf.value); load(1); });
    const low = h("input", { type: "checkbox" }); low.addEventListener("change", () => { lowF = low.checked; load(1); });
    clear(v).append(h("div", { class: "tools" }, s, cf, h("button", { class: "btn", text: "+ Добавить товар", onclick: () => editProduct(null) }), h("button", { class: "btn ghost", text: "Скидка на группу", onclick: bulk }), h("button", { class: "btn ghost", text: "Загрузить из CSV", onclick: importCsv }), h("label", {}, low, " Заканчиваются"), h("span", { style: "color:#64748b", text: "Цену и остаток можно менять прямо в таблице" })), pager, body);
    await load(1); cats.forEach(c => cf.appendChild(h("option", { value: c.id }, c.name_ru)));
  }

  // ---------------------------------------------------------------- Акции (промокоды)
  async function promos(v) {
    const load = async () => {
      const d = await api("GET", "/admin/api/promos"); clear(v);
      v.appendChild(h("div", { class: "tools" }, h("button", { class: "btn", text: "+ Новый промокод", onclick: () => form(null) }), h("span", { style: "color:#64748b", text: "Скидки на товары — в разделе «Товары» (поле «Старая цена» или «Скидка на группу»)" })));
      v.appendChild(h("div", { class: "panel scroll" }, d.promos.length ? h("table", {}, h("tr", {}, ["Код", "Скидка", "От суммы", "Использовано", "До", "Статус", ""].map(x => h("th", { text: x }))),
        d.promos.map(p => h("tr", {}, h("td", {}, h("b", { text: p.code })), h("td", { text: p.kind === "percent" ? p.value + "%" : money(p.value) + " сомони" }), h("td", { text: money(p.min_total) }), h("td", { text: p.used + (p.max_uses ? " / " + p.max_uses : "") }), h("td", { text: p.expires_at ? dayOnly(p.expires_at) : "без срока" }), h("td", {}, h("span", { class: "st " + (p.active ? "active" : "cancelled"), text: p.active ? "Работает" : "Выключен" })),
          h("td", {}, h("button", { class: "btn ghost sm", text: "Изменить", onclick: () => form(p) }), " ", h("button", { class: "btn bad sm", text: "Удалить", onclick: async () => { if (confirm("Удалить промокод " + p.code + "?")) { try { await api("DELETE", "/admin/api/promos/" + p.id); load(); } catch (e) { fail(e); } } } }))))) : h("div", { class: "empty", text: "Промокодов нет" })));
    };
    function form(p) {
      const isNew = !p; p = p || { code: "", kind: "percent", value: 10, min_total: 0, max_uses: "", expires_at: "", active: true };
      const f = { code: h("input", { value: p.code, maxlength: "30" }), kind: h("select", {}, h("option", { value: "percent", selected: p.kind === "percent" }, "Процент"), h("option", { value: "amount", selected: p.kind === "amount" }, "Сумма, сомони")), value: h("input", { type: "number", step: "0.01", value: p.value }), min: h("input", { type: "number", value: p.min_total }), max: h("input", { type: "number", value: p.max_uses || "", placeholder: "без ограничения" }), exp: h("input", { type: "date", value: p.expires_at ? new Date(p.expires_at * 1000).toISOString().slice(0, 10) : "" }), act: h("input", { type: "checkbox", checked: !!p.active }) };
      const msg = h("div"), save = h("button", { class: "btn", text: "Сохранить" });
      save.addEventListener("click", async () => {
        clear(msg); const data = { code: f.code.value, kind: f.kind.value, value: Number(f.value.value), min_total: Number(f.min.value || 0), max_uses: f.max.value === "" ? null : Number(f.max.value), expires_at: f.exp.value ? Math.floor(new Date(f.exp.value + "T23:59:59").getTime() / 1000) : null, active: f.act.checked };
        try { if (isNew) await api("POST", "/admin/api/promos", data); else await api("PUT", "/admin/api/promos/" + p.id, data); closeModal(); load(); } catch (e) { msg.appendChild(h("div", { class: "msg err", text: e.message })); }
      });
      modal(h("div", {}, h("h2", { text: isNew ? "Новый промокод" : "Промокод" }), h("div", { class: "grid2" }, field("Код", f.code), field("Тип скидки", f.kind), field("Размер", f.value), field("Минимальная сумма заказа", f.min), field("Сколько раз можно использовать", f.max), field("Действует до", f.exp)), h("label", { style: "display:flex;gap:.4rem;align-items:center" }, f.act, "Включён"), msg, save));
    }
    await load();
  }

  // ---------------------------------------------------------------- Категории
  async function cats(v) {
    const load = async () => {
      const d = await api("GET", "/admin/api/products"); const list = d.categories; clear(v);
      const add = () => form(null);
      v.appendChild(h("div", { class: "tools" }, h("button", { class: "btn", text: "+ Новая категория", onclick: add })));
      v.appendChild(h("div", { class: "panel scroll" }, h("table", {}, h("tr", {}, ["", "Название (рус.)", "Название (тоҷ.)", "Порядок", ""].map(x => h("th", { text: x }))),
        list.map(c => h("tr", {}, h("td", {}, h("span", { class: "thumb", style: "width:22px;height:22px;display:inline-block;background:" + c.color })), h("td", { text: c.name_ru }), h("td", { text: c.name_tg }), h("td", { text: String(c.sort) }),
          h("td", {}, h("button", { class: "btn ghost sm", text: "Изменить", onclick: () => form(c) }), " ", h("button", { class: "btn bad sm", text: "Удалить", onclick: async () => { if (confirm("Удалить категорию «" + c.name_ru + "»?")) { try { await api("DELETE", "/admin/api/categories/" + c.id); load(); } catch (e) { fail(e); } } } })))))));
    };
    function form(c) {
      const isNew = !c; c = c || { name_ru: "", name_tg: "", color: "#12b5a6", sort: 0 };
      const f = { ru: h("input", { value: c.name_ru }), tg: h("input", { value: c.name_tg }), color: h("input", { type: "color", value: c.color }), sort: h("input", { type: "number", value: c.sort }) }, msg = h("div");
      const save = h("button", { class: "btn", text: "Сохранить", onclick: async () => { const data = { name_ru: f.ru.value, name_tg: f.tg.value || f.ru.value, color: f.color.value, sort: Number(f.sort.value) }; try { if (isNew) await api("POST", "/admin/api/categories", data); else await api("PUT", "/admin/api/categories/" + c.id, data); closeModal(); load(); } catch (e) { clear(msg).appendChild(h("div", { class: "msg err", text: e.message })); } } });
      modal(h("div", {}, h("h2", { text: isNew ? "Новая категория" : "Категория" }), field("Название по-русски", f.ru), field("Название по-таджикски", f.tg), h("div", { class: "grid2" }, field("Цвет", f.color), field("Порядок", f.sort)), msg, save));
    }
    await load();
  }

  // ---------------------------------------------------------------- Отзывы
  async function reviews(v) {
    const d = await api("GET", "/admin/api/reviews"); clear(v);
    if (!d.reviews.length) { v.appendChild(h("div", { class: "empty", text: "Отзывов пока нет" })); return; }
    d.reviews.forEach(r => v.appendChild(h("div", { class: "ord" }, h("div", { class: "hd" }, h("span", { text: (r.author || r.name || "Покупатель") + "  " + "★".repeat(r.rating) }), h("span", { style: "color:#64748b;font-weight:400", text: (r.product || "") + " · " + date(r.created_at) })), h("p", { text: r.text }),
      h("button", { class: "btn bad sm", text: "Удалить", onclick: async () => { try { await api("DELETE", "/admin/api/reviews/" + r.id); reviews(v); } catch (e) { fail(e); } } }))));
  }

  // ---------------------------------------------------------------- Настройки
  async function settings(v) {
    const d = await api("GET", "/admin/api/settings"), s = d.settings, sys = d.system; clear(v);
    const keys = [["shop_name", "Название магазина"], ["phone", "Телефон"], ["whatsapp", "WhatsApp (цифры, 992…)"], ["address", "Адрес"], ["hours", "Режим работы"], ["announcement", "Объявление над сайтом (пусто — не показывать)"], ["delivery_ru", "Доставка (рус.)"], ["delivery_tg", "Доставка (тоҷ.)"], ["payment_ru", "Оплата (рус.)"], ["payment_tg", "Оплата (тоҷ.)"], ["warranty_ru", "Гарантия (рус.)"], ["warranty_tg", "Гарантия (тоҷ.)"]];
    const inputs = {}; keys.forEach(([k]) => { inputs[k] = h("input", { value: s[k] || "" }); });
    const guest = h("input", { type: "checkbox", checked: String(s.guest_checkout) === "1" || s.guest_checkout === true }), msg = h("div");
    const save = h("button", { class: "btn", text: "Сохранить настройки", onclick: async () => { const data = {}; keys.forEach(([k]) => { data[k] = inputs[k].value; }); data.guest_checkout = guest.checked ? "1" : "0"; try { await api("PUT", "/admin/api/settings", data); clear(msg).appendChild(h("div", { class: "msg ok", text: "Сохранено" })); } catch (e) { clear(msg).appendChild(h("div", { class: "msg err", text: e.message })); } } });
    v.appendChild(h("div", { class: "panel" }, h("h2", { text: "Магазин" }), h("div", { class: "grid2" }, keys.map(([k, l]) => field(l, inputs[k]))), h("label", { style: "display:flex;gap:.4rem;align-items:center;margin:.5rem 0" }, guest, "Разрешить заказ без регистрации"), msg, save));
    // Telegram
    const tgBox = h("div"), tmsg = h("div");
    const row = (label, ok) => h("div", { style: "margin:.2rem 0" }, (ok ? "✅ " : "⚪ ") + label);
    tgBox.append(row("Регистрация по почте " + (sys.mail_provider ? "(" + sys.mail_provider + ")" : "— не настроена: задайте BREVO_API_KEY и MAIL_FROM (см. README)"), !!sys.mail_provider), row("Бот для покупателей " + (sys.bot_enabled ? "(@" + sys.bot_username + ")" : "— не настроен: добавьте TELEGRAM_BOT_TOKEN в файл .env"), sys.bot_enabled), row("ИИ‑помощник (Claude)" + (sys.ai_enabled ? ", модель " + sys.ai_model : " — не включён: добавьте ANTHROPIC_API_KEY в .env"), sys.ai_enabled), row("Ваш Telegram привязан для уведомлений о заказах", sys.owner_paired));
    const acts = h("div", { class: "acts", style: "display:flex;gap:.4rem;flex-wrap:wrap;margin-top:.6rem" });
    if (sys.bot_enabled) {
      acts.appendChild(h("button", { class: "btn dark", text: "Привязать мой Telegram", onclick: async () => { try { const r = await api("POST", "/admin/api/owner-pair"); clear(tmsg).appendChild(h("div", { class: "msg info" }, "Откройте ссылку в Telegram и нажмите Start (действует ", String(Math.round(r.expires_in / 60)), " мин): ", h("a", { href: r.url, target: "_blank", rel: "noopener", text: r.url }))); } catch (e) { clear(tmsg).appendChild(h("div", { class: "msg err", text: e.message })); } } }));
      acts.appendChild(h("button", { class: "btn ghost", text: "Отправить тестовое сообщение", onclick: async () => { try { await api("POST", "/admin/api/test-telegram"); clear(tmsg).appendChild(h("div", { class: "msg ok", text: "Отправлено — проверьте Telegram" })); } catch (e) { clear(tmsg).appendChild(h("div", { class: "msg err", text: e.message })); } } }));
      if (sys.owner_paired) acts.appendChild(h("button", { class: "btn ghost", text: "Отвязать", onclick: async () => { try { await api("POST", "/admin/api/owner-unpair"); settings(v); } catch (e) { fail(e); } } }));
    }
    v.appendChild(h("div", { class: "panel" }, h("h2", { text: "Telegram и ИИ" }), tgBox, acts, tmsg));
    // пароль
    const o = h("input", { type: "password", autocomplete: "current-password" }), n = h("input", { type: "password", autocomplete: "new-password" }), pm = h("div");
    v.appendChild(h("div", { class: "panel" }, h("h2", { text: "Сменить пароль владельца" }), h("div", { class: "grid2" }, field("Старый пароль", o), field("Новый пароль (от 8 символов)", n)), pm, h("button", { class: "btn dark", text: "Сменить пароль", onclick: async () => { try { await api("POST", "/admin/api/password", { old: o.value, new: n.value }); o.value = n.value = ""; clear(pm).appendChild(h("div", { class: "msg ok", text: "Пароль изменён" })); } catch (e) { clear(pm).appendChild(h("div", { class: "msg err", text: e.message })); } } })));
  }

  // ---------------------------------------------------------------- старт
  (async function init() {
    try { const d = await api("GET", "/admin/api/me"); if (d.admin) start(); else showLogin(); } catch (e) { if (e.status !== 401) showLogin(); }
  })();
})();
