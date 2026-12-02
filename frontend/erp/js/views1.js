/* MIRON ERP — дашборд, касса, продажи, товары, остатки, справочники */
"use strict";

/* ---------- общие помощники ---------- */
function needBranch(host) {
  if (isOwner() && !state.branch) {
    host.appendChild(h("div", { class: "note warn" }, "Выбрано «Все точки» — это режим просмотра. Чтобы оформлять продажи, приходы и перемещения, выберите магазин или склад вверху справа."));
    return true;
  }
  return false;
}
async function pickPartner(kind) {
  return new Promise((resolve) => {
    let done = false;
    const fin = (v) => { if (!done) { done = true; resolve(v); } };
    const list = h("div", { class: "plist" }), q = input({ placeholder: "Имя или телефон", class: "inp search" });
    const load = async () => {
      clear(list).appendChild(loader());
      try {
        const d = await GET("/partners" + qs({ kind, q: q.value, per: 30 }));
        clear(list);
        if (!d.partners.length) list.appendChild(h("div", { class: "empty" }, "Никого не нашли. Добавьте нового ниже"));
        d.partners.forEach((p) => list.appendChild(h("button", { type: "button", class: "pitem", style: "grid-template-columns:1fr auto", onclick: () => { fin(p); close(); } },
          h("span", null, h("b", null, p.name), h("small", null, p.phone || "без телефона")), p.balance > 0.005 ? badge("долг " + money(p.balance), "warn") : null)));
      } catch (e) { clear(list).appendChild(h("div", { class: "note bad" }, e.message)); }
    };
    q.addEventListener("input", debounce(load, 250));
    const nm = input({ placeholder: "Имя / название" }), ph = input({ placeholder: "Телефон" });
    const close = modal(kind === "customer" ? "Выбор клиента" : "Выбор поставщика", h("div", null, q, list, h("hr", { style: "border:0;border-top:1px solid var(--bd);margin:14px 0" }),
      h("div", { class: "row" }, h("div", { class: "grow" }, nm), h("div", { class: "grow" }, ph), h("button", { class: "btn", type: "button", onclick: async () => {
        try { const r = await POST("/partners", { kind, name: nm.value, phone: ph.value }); fin({ id: r.id, name: r.name, balance: 0 }); close(); } catch (e) { fail(e); }
      } }, "Добавить"))), [{ label: "Без выбора", close: true, cls: "ghost" }]);
    const obs = new MutationObserver(() => { if ($("#modal").hidden || !$("#modal").firstChild) { fin(null); obs.disconnect(); } });
    obs.observe($("#modal"), { attributes: true, attributeFilter: ["hidden"], childList: true });
    load();
  });
}
function productPicker(onPick, opts) {
  const q = input({ class: "inp search", placeholder: "Название, артикул или штрихкод", autofocus: true }), list = h("div", { class: "plist" });
  let seq = 0;
  const run = async (fromEnter) => {
    const my = ++seq, v = q.value.trim();
    if (!v) { clear(list); return; }
    try {
      const d = await GET("/pos/search?q=" + encodeURIComponent(v));
      if (my !== seq) return;
      clear(list);
      if (d.exact && fromEnter && d.products[0]) { onPick(d.products[0]); q.value = ""; clear(list); q.focus(); return; }
      if (!d.products.length) list.appendChild(h("div", { class: "empty" }, "Ничего не найдено"));
      d.products.forEach((p) => list.appendChild(h("button", { type: "button", class: "pitem", onclick: () => { onPick(p); if (!(opts && opts.keep)) { q.value = ""; clear(list); } q.focus(); } },
        p.image ? h("img", { src: p.image, alt: "", loading: "lazy" }) : h("span", { class: "pimg" }),
        h("span", null, h("b", null, p.name), h("small", null, (p.sku ? "арт. " + p.sku + " · " : "") + (opts && opts.cost && p.cost != null ? "закупка " + money(p.cost) + " · " : "") + "остаток " + fmt(p.stock))),
        h("b", null, money(p.price)))));
    } catch (e) { fail(e); }
  };
  q.addEventListener("input", debounce(() => run(false), 220));
  q.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); run(true); } });
  return { q, list, node: h("div", null, q, list) };
}

/* ---------- дашборд ---------- */
reg("dash", "Дашборд", "📊", () => canAny("reports", "finance"), async (host) => {
  clear(host);
  const body = h("div", { class: "view" });
  const load = async () => {
    clear(body).appendChild(loader());
    const d = await GET("/reports/summary?" + periodQs());
    clear(body);
    const k = d.kpi, t = d.today, all = !d.branch;
    body.appendChild(h("div", { class: "kpis" },
      kpi("Сегодня: выручка", money(t.revenue), t.count + " чеков", "blue"),
      kpi("Сегодня: прибыль", money(t.profit), t.returns ? "возвраты " + money(t.returns) : "", t.profit >= 0 ? "good" : "bad"),
      kpi("Выручка за период", money(k.revenue), k.count + " чеков" + (k.returns ? " · возвраты " + money(k.returns) : "")),
      kpi("Валовая прибыль", money(k.profit), "себестоимость " + money(k.cost), "good"),
      kpi("Расходы", money(k.expenses), "зарплаты, аренда и др.", "bad"),
      kpi("Чистая прибыль", money(k.net_profit), (all && k.online_revenue ? "с учётом сайта " : "") + "после расходов", k.net_profit >= 0 ? "good" : "bad")));
    const hasData = k.count > 0 || k.expenses > 0 || k.returns > 0 || d.online.count > 0;
    const mk = (cls, title, fn) => { if (!hasData) return; const c = h("div", { class: "card glass " + cls }, h("h3", null, title)); const host2 = h("div", { class: "chart svg-host" }); c.appendChild(host2); body.lastChild.appendChild(c); setTimeout(() => fn(host2), 0); };
    if (hasData) body.appendChild(h("div", { class: "charts" }));
    else body.appendChild(h("div", { class: "card glass empty-state" }, h("div", { class: "big-ic" }, "📈"), h("h3", null, "За этот период продаж ещё не было"),
      h("p", { class: "muted-p" }, "Как только появятся продажи, здесь соберутся графики: выручка по дням и часам, прибыль, категории, способы оплаты, лучшие товары и продавцы."),
      h("div", { class: "row", style: "justify-content:center;margin-top:12px" }, can("sell") ? h("button", { class: "btn primary", type: "button", onclick: () => open("pos") }, "Открыть кассу") : null, h("button", { class: "btn", type: "button", onclick: () => { setPreset("month"); reopen(); } }, "Показать за месяц"))));
    const single = d.period.to - d.period.from <= 86400;
    mk("c8", single ? "Выручка по часам" : "Выручка, прибыль и расходы по дням", (el) => {
      if (single) xyChart(el, { labels: d.hours.map((_, i) => i + ":00"), series: [{ name: "Выручка", values: d.hours, type: "bar" }] });
      else xyChart(el, { labels: d.series.map((x) => dshort(x.day)), series: [
        { name: "Выручка", values: d.series.map((x) => x.revenue), type: "area" },
        { name: "Прибыль", values: d.series.map((x) => x.profit), type: "line", color: "#34d399" },
        { name: "Расходы", values: d.series.map((x) => x.expenses), type: "bar", color: "#fb7185" }] });
    });
    mk("c4", "Продажи по категориям (до возвратов)", (el) => donut(el, { items: d.categories.map((x) => ({ name: x.name, value: x.revenue })), center: short(k.revenue), sub: "выручка" }));
    if (all && d.by_branch.length > 1 && !single) mk("c8", "Выручка по точкам (по дням)", (el) => xyChart(el, { labels: d.series.map((x) => dshort(x.day)), stacked: true, series: d.branch_series.map((b) => ({ name: b.name, values: b.values, type: "bar" })) }));
    else mk("c8", "Лучшие товары по прибыли", (el) => rank(el, d.top.map((x) => ({ name: x.name, value: x.profit }))));
    mk("c4", "Деньги по способам оплаты", (el) => donut(el, { pie: true, items: METHODS.map((m) => ({ name: m[1], value: Math.max(0, d.cash[m[0]] || 0) })) }));
    mk("c6", "Размер чеков (сколько чеков в каждом диапазоне, с.)", (el) => xyChart(el, { labels: d.histogram.map((x) => x.label), series: [{ name: "Чеков", values: d.histogram.map((x) => x.count), type: "bar" }], fmt: (v) => fmt(v) + " шт." }));
    mk("c6", "Приход и расход денег", (el) => xyChart(el, { labels: ["Пришло", "Ушло"], series: [{ name: "Сумма", values: [d.flow.in, d.flow.out], type: "bar", color: "#4c9bff" }] }));
    if (single || !all || d.by_branch.length <= 1) mk("c6", "Продавцы", (el) => rank(el, d.sellers.map((x) => ({ name: x.name, value: x.total }))));
    else { mk("c6", "Лучшие товары по прибыли", (el) => rank(el, d.top.map((x) => ({ name: x.name, value: x.profit })))); mk("c6", "Продавцы", (el) => rank(el, d.sellers.map((x) => ({ name: x.name, value: x.total })))); }
    if (all && d.by_branch.length) body.appendChild(h("div", { class: "card glass" }, h("h3", null, "Сравнение точек"), table([
      { t: "Точка", r: (r) => r.name + (r.kind === "warehouse" ? " (склад)" : "") }, { t: "Чеков", k: "count", cls: "right" },
      { t: "Выручка", cls: "right", r: (r) => money(r.revenue) }, { t: "Прибыль", cls: "right", r: (r) => money(r.profit) },
      { t: "Расходы", cls: "right", r: (r) => money(r.expenses) }, { t: "Итого", cls: "right", r: (r) => h("b", { class: r.net >= 0 ? "pos" : "neg" }, money(r.net)) },
      { t: "Товара (шт.)", cls: "right", r: (r) => fmt(r.stock_qty) }, { t: "Товара по закупке", cls: "right", r: (r) => money(r.stock_cost) }], d.by_branch)));
    const s = d.stock;
    if (isOwner() && all && d.by_branch.filter((b) => b.kind === "shop").length < 5) body.appendChild(h("div", { class: "note" }, "Сейчас точек: " + d.by_branch.length + ". Чтобы настроить 5 магазинов и 5 складов, откройте «Настройки» и нажмите «Быстро: довести до 5 магазинов + 5 складов». ",
      h("button", { class: "btn sm primary", type: "button", onclick: () => open("settings") }, "Открыть настройки")));
    if (s.below_cost) body.appendChild(h("div", { class: "note bad row sp" }, h("span", null, "Товаров, у которых цена не выше закупки: " + fmt(s.below_cost) + ". Каждая продажа такого товара — убыток."),
      h("button", { class: "btn sm danger", type: "button", onclick: () => minusDialog() }, "Показать и исправить")));
    body.appendChild(h("div", { class: "kpis" },
      kpi("Товаров в каталоге", fmt(s.products), "на складах " + fmt(s.qty) + " шт."),
      kpi("Склад по закупке", money(s.cost_value), s.no_cost ? "у " + fmt(s.no_cost) + " товаров не указана закупка" : ""),
      kpi("Склад по продаже", money(s.retail_value)),
      kpi("Заканчиваются", fmt(s.low), "нет в наличии: " + fmt(s.zero), s.low ? "bad" : ""),
      kpi("Нам должны", money(d.debts.customers_owe), "долги клиентов"),
      kpi("Мы должны", money(d.debts.we_owe), "долги поставщикам")));
    if (d.online.included && d.online.count) body.appendChild(h("div", { class: "note" }, "Заказы с сайта за период: " + d.online.count + " на " + money(d.online.revenue) + ", прибыль " + money(d.online.profit) + ". Они входят в чистую прибыль только в режиме «Все точки»."));
  };
  host.appendChild(h("div", { class: "row sp" }, periodBar(() => load().catch(fail)), h("button", { class: "btn sm", type: "button", onclick: () => load().catch(fail) }, "Обновить")));
  host.appendChild(body);
  await load();
});

/* ---------- касса ---------- */
reg("pos", "Касса", "🛒", () => can("sell"), async (host) => {
  clear(host);
  if (needBranch(host)) return;
  const cart = [], S = { partner: null, discount: "", paid: "", method: "cash", note: "" };
  const cartBox = h("div", { class: "card glass cart" });
  const add = (p) => {
    const ex = cart.find((c) => c.id === p.id);
    if (ex) ex.qty += 1; else cart.push({ id: p.id, name: p.name, price: p.price, qty: 1, stock: p.stock, min: p.price_min, max: p.price_max, unit: p.unit });
    draw();
  };
  const picker = productPicker(add);
  const sum = () => cart.reduce((a, c) => a + num(c.price) * num(c.qty), 0);
  const totalOf = () => Math.max(0, Math.round((sum() - num(S.discount)) * 100) / 100);
  const draw = () => {
    clear(cartBox).appendChild(h("h3", null, "Чек"));
    if (!cart.length) cartBox.appendChild(h("div", { class: "empty" }, "Найдите товар слева или отсканируйте штрихкод"));
    cart.forEach((c, i) => {
      const warn = c.qty > c.stock ? h("small", { class: "neg" }, "На точке только " + fmt(c.stock)) : null;
      const lim = (c.min || c.max) ? h("small", { class: "muted" }, "Цена: " + (c.min ? "от " + fmt(c.min) : "") + (c.max ? " до " + fmt(c.max) : "")) : null;
      const q = input({ type: "number", min: 1, step: 1, value: c.qty }), pr = input({ type: "number", min: 0, step: "0.01", value: c.price, style: "width:100px" });
      q.addEventListener("input", () => { c.qty = Math.max(0, Math.floor(num(q.value))); upd(); });
      pr.addEventListener("input", () => { c.price = pr.value; upd(); });
      cartBox.appendChild(h("div", { class: "cart-line" },
        h("div", null, h("div", { class: "nm" }, c.name), warn, lim), h("button", { class: "icon-btn", type: "button", "aria-label": "Убрать", onclick: () => { cart.splice(i, 1); draw(); } }, "×"),
        h("div", { class: "qty" }, h("button", { class: "btn", type: "button", onclick: () => { c.qty = Math.max(1, num(c.qty) - 1); draw(); } }, "−"), q,
          h("button", { class: "btn", type: "button", onclick: () => { c.qty = num(c.qty) + 1; draw(); } }, "+")),
        h("div", { class: "row", style: "justify-content:flex-end" }, pr, h("b", { class: "ln" }, money(num(c.price) * num(c.qty)))))); });
    if (cart.length) {
      const disc = input({ type: "number", min: 0, step: "0.01", placeholder: "0", value: S.discount }), paid = input({ type: "number", min: 0, step: "0.01", placeholder: "= сумме чека", value: S.paid });
      const totEl = h("div", { class: "total" }, money(totalOf())), debtEl = h("div", { class: "muted" });
      const upd = () => { S.discount = disc.value; S.paid = paid.value; totEl.textContent = money(totalOf()); const p = S.paid === "" ? totalOf() : num(S.paid); debtEl.textContent = totalOf() - p > 0.004 ? "В долг: " + money(totalOf() - p) : ""; cartBox.querySelectorAll(".cart-line").forEach((el, i) => { el.querySelector(".ln").textContent = money(num(cart[i].price) * num(cart[i].qty)); }); };
      cartUpd = upd; disc.addEventListener("input", upd); paid.addEventListener("input", upd);
      const cust = h("button", { class: "btn", type: "button", onclick: async () => { const p = await pickPartner("customer"); if (p) { S.partner = p; draw(); } } }, S.partner ? "Клиент: " + S.partner.name : "Выбрать клиента");
      cartBox.appendChild(h("div", { style: "margin-top:12px" },
        h("div", { class: "grid2" }, field("Скидка, с.", disc), field("Способ оплаты", select(METHODS, S.method, { onchange: (e) => { S.method = e.target.value; } }))),
        h("div", { class: "row" }, cust, S.partner ? h("button", { class: "btn ghost sm", type: "button", onclick: () => { S.partner = null; draw(); } }, "убрать") : null),
        h("div", { style: "margin-top:10px" }, field("Оплачено клиентом, с.", paid, "Если меньше суммы — остаток запишется в долг клиента")),
        h("div", { class: "row sp" }, h("span", { class: "muted" }, "Итого"), totEl), debtEl,
        h("button", { class: "btn primary", type: "button", style: "width:100%;margin-top:12px;min-height:50px;font-size:17px", onclick: async (ev) => {
          const b = ev.currentTarget; b.disabled = true;
          try {
            const r = await POST("/sales", { items: cart.map((c) => ({ product_id: c.id, qty: c.qty, price: c.price })), discount: S.discount || 0, paid: S.paid === "" ? undefined : S.paid, method: S.method, partner_id: S.partner ? S.partner.id : undefined });
            toast("Продажа оформлена: " + money(r.sale.total));
            const sale = await GET("/sales/" + r.sale.id).then((x) => x.sale).catch(() => r.sale);
            cart.length = 0; S.partner = null; S.discount = ""; S.paid = ""; draw(); showReceipt(sale);
          } catch (e) { fail(e); } finally { b.disabled = false; }
        } }, "Оформить продажу")));
      upd();
    }
  };
  let cartUpd = () => {};
  host.appendChild(h("div", { class: "pos-grid" }, h("div", { class: "card glass" }, h("h3", null, "Товары"), picker.node), cartBox));
  draw();
  picker.q.focus();
});

function receiptNode(s) {
  const L = (a, b) => h("div", { class: "l" }, h("span", null, a), h("span", null, b));
  return h("div", { class: "rcpt" }, h("h2", null, state.shop.shop_name || "MIRON"), h("div", { style: "text-align:center" }, (s.branch || "") + (state.shop.phone ? " · " + state.shop.phone : "")), h("hr"),
    L("Чек №" + s.number, dtime(s.ts)), L("Продавец", s.seller || ""), s.partner ? L("Клиент", s.partner) : null, h("hr"),
    s.items.map((i) => h("div", null, h("div", null, i.name), L(fmt(i.qty) + " × " + fmt(i.price), fmt(i.qty * i.price)))), h("hr"),
    s.discount ? L("Скидка", "−" + fmt(s.discount)) : null, L("ИТОГО", money(s.total)), L("Оплачено (" + (s.method_ru || "") + ")", money(s.paid)), s.debt > 0.004 ? L("В долг", money(s.debt)) : null,
    h("hr"), h("div", { style: "text-align:center" }, "Спасибо за покупку!"));
}
function showReceipt(s) {
  modal("Чек №" + s.number, h("div", { style: "background:#fff;border-radius:10px;padding:8px;overflow:auto" }, receiptNode(s)), [{ label: "Закрыть", close: true, cls: "ghost" }, { label: "Печать", cls: "primary", run: () => { printNode(receiptNode(s)); return false; } }]);
}

/* ---------- продажи ---------- */
reg("sales", "Продажи", "🧾", () => can("sell"), async (host) => {
  clear(host);
  const q = input({ class: "inp search", placeholder: "Номер чека или клиент" }), out = h("div");
  const load = async () => {
    clear(out).appendChild(loader());
    const d = await GET("/sales" + qs({ from: state.period.from, to: state.period.to, q: q.value, per: 100 }));
    clear(out).appendChild(h("div", { class: "kpis" }, kpi("Чеков", fmt(d.total)), kpi("Сумма продаж", money(d.sum_total), "без отменённых", "blue"), kpi("Оплачено", money(d.sum_paid), "", "good")));
    out.appendChild(h("div", { class: "card glass", style: "margin-top:14px" }, table([
      { t: "Чек", r: (r) => h("b", null, "№" + r.number) }, { t: "Дата", r: (r) => dtime(r.ts), cls: "nowrap" }, { t: "Точка", k: "branch" }, { t: "Продавец", k: "seller" }, { t: "Клиент", k: "partner" },
      { t: "Способ", k: "method_ru" }, { t: "Сумма", cls: "right", r: (r) => money(r.total) }, { t: "Оплачено", cls: "right", r: (r) => money(r.paid) },
      { t: "Статус", r: (r) => r.status === "void" ? badge("отменён", "bad") : r.total - r.paid > 0.004 ? badge("долг", "warn") : badge("оплачен", "ok") },
      { t: "", r: (r) => h("button", { class: "btn sm", type: "button", onclick: () => saleCard(r.id, load) }, "Открыть") }], d.sales.map((r) => Object.assign(r, { _cls: r.status === "void" ? "dim" : "" })), "За выбранный период продаж нет")));
    if (d.more) out.appendChild(h("div", { class: "note" }, "Показаны первые 100 чеков. Сузьте период или найдите чек по номеру."));
  };
  q.addEventListener("input", debounce(() => load().catch(fail), 300));
  host.appendChild(h("div", { class: "toolbar" }, periodBar(() => load().catch(fail)), q,
    canAny("reports") ? h("button", { class: "btn", type: "button", onclick: () => download("/reports/export.xlsx" + qs({ kind: "sales", from: state.period.from, to: state.period.to })) }, "Excel") : null));
  host.appendChild(out); await load();
});
async function saleCard(id, after) {
  const s = (await GET("/sales/" + id)).sale;
  const btns = [{ label: "Закрыть", close: true, cls: "ghost" }, { label: "Печать чека", run: () => { printNode(receiptNode(s)); return false; } }];
  if (s.status !== "void" && can("sell")) btns.push({ label: "Возврат товара", run: () => { setTimeout(() => returnDialog(s, after), 0); } });
  if (s.status !== "void" && isOwner() && !s.returns.length) btns.push({ label: "Отменить чек", cls: "danger", run: async () => {
    if (!(await confirmBox("Отменить чек №" + s.number + "?", "Товар вернётся на точку, деньги вернутся покупателю. Действие запишется в журнал.", "Отменить чек", true))) return false;
    await POST("/sales/" + id + "/void"); toast("Чек отменён"); if (after) after();
  } });
  modal("Чек №" + s.number + (s.status === "void" ? " (отменён)" : ""), h("div", null,
    h("div", { class: "muted-p" }, dtime(s.ts) + " · " + s.branch + " · " + (s.seller || "") + (s.partner ? " · клиент " + s.partner : "")),
    h("div", { style: "margin:12px 0" }, table([{ t: "Товар", k: "name" }, { t: "Кол-во", cls: "right", r: (r) => fmt(r.qty) }, { t: "Цена", cls: "right", r: (r) => money(r.price) }, { t: "Сумма", cls: "right", r: (r) => money(r.qty * r.price) }, { t: "Возвращено", cls: "right", r: (r) => r.returned ? fmt(r.returned) : "" }], s.items)),
    h("div", { class: "row sp" }, h("span", null, "Итого " + (s.discount ? "(скидка " + money(s.discount) + ")" : "")), h("b", null, money(s.total))),
    h("div", { class: "row sp" }, h("span", null, "Оплачено (" + s.method_ru + ")"), h("b", null, money(s.paid))),
    s.debt > 0.004 ? h("div", { class: "row sp" }, h("span", null, "Долг клиента"), h("b", { class: "neg" }, money(s.debt))) : null,
    s.returns.length ? h("div", { style: "margin-top:12px" }, h("h3", null, "Возвраты"), s.returns.map((r) => h("div", { class: "muted-p" }, "№" + r.number + " · " + dtime(r.ts) + " · " + money(r.total) + (r.refund === "credit" ? " (в долг клиента)" : " (деньгами)")))) : null), btns, true);
}
function returnDialog(s, after) {
  const rows = s.items.map((i) => ({ i, left: i.qty - (i.returned || 0), inp: input({ type: "number", min: 0, step: 1, value: 0, style: "width:90px" }) }));
  const how = select([["cash", "Вернуть деньгами"], ["credit", "Зачесть в долг клиента"]], "cash"), method = select(METHODS, s.method), note = input({ placeholder: "Причина возврата" });
  modal("Возврат по чеку №" + s.number, h("div", null,
    table([{ t: "Товар", r: (r) => r.i.name }, { t: "Можно вернуть", cls: "right", r: (r) => fmt(r.left) }, { t: "Вернуть", r: (r) => r.inp }], rows),
    h("div", { class: "grid2", style: "margin-top:14px" }, field("Как вернуть", how), field("Способ выплаты", method)), field("Причина", note),
    s.partner_id ? null : h("div", { class: "note warn" }, "В чеке нет клиента: зачесть в долг нельзя, только вернуть деньгами.")), [
    { label: "Отмена", close: true, cls: "ghost" },
    { label: "Оформить возврат", cls: "primary", run: async () => {
      const items = rows.filter((r) => num(r.inp.value) > 0).map((r) => ({ product_id: r.i.product_id, qty: num(r.inp.value) }));
      if (!items.length) { toast("Укажите, сколько штук вернуть", true); return false; }
      const r = await POST("/sales/" + s.id + "/return", { items, refund: how.value, method: method.value, note: note.value });
      toast("Возврат оформлен: " + money(r.total)); if (after) after();
    } }], true);
}

/* ---------- товары ---------- */
reg("products", "Товары", "📦", () => canAny("product_add", "price", "stock", "sell"), async (host) => {
  clear(host);
  const S = { page: 1, q: "", cat: "", low: false };
  const list = h("div"), more = h("div", { class: "row", style: "justify-content:center;margin-top:10px" });
  let cats = [];
  const q = input({ class: "inp search", placeholder: "Поиск: название, артикул, штрихкод" });
  const catSel = () => select([["", "Все категории"]].concat(cats.map((c) => [c.id, c.name_ru])), S.cat, { onchange: (e) => { S.cat = e.target.value; reload(); } });
  const catHolder = h("span");
  const cols = () => [
    { t: "", r: (p) => p.image ? h("img", { class: "pimg", src: p.image, alt: "", loading: "lazy" }) : h("span", { class: "pimg" }) },
    { t: "Товар", r: (p) => h("div", null, h("b", null, p.name), h("br"), h("small", { class: "muted" }, (p.sku ? "арт. " + p.sku : "") + (p.barcode ? " · ш/к " + p.barcode : ""))) },
    { t: "Бренд", k: "brand" },
    { t: "Цена", cls: "right nowrap", r: (p) => h("span", null, (p.cost != null && p.cost > 0 && p.price <= p.cost) ? badge("в минус", "bad") : null, " ", money(p.price), (p.price_min || p.price_max) ? h("small", { class: "muted" }, " (" + (p.price_min ? fmt(p.price_min) : "…") + "–" + (p.price_max ? fmt(p.price_max) : "…") + ")") : null) },
    can("price") || can("stock") || isOwner() ? { t: "Закупка", cls: "right", r: (p) => p.cost != null ? money(p.cost) : "" } : null,
    { t: "Остаток", cls: "right", r: (p) => { const m = p.min_stock || 5; const v = state.branch ? p.stock : p.stock; return h("b", { class: v <= 0 ? "neg" : v <= m ? "warn" : "" }, fmt(v) + " " + (p.unit || "")); } },
    { t: "", r: (p) => h("span", { class: "row", style: "gap:6px;flex-wrap:nowrap" },
      canAny("product_add", "price") ? h("button", { class: "btn sm", type: "button", onclick: () => productForm(p, reload) }, "Изменить") : null,
      can("product_delete") ? h("button", { class: "btn sm danger", type: "button", onclick: () => delProduct(p) }, "Удалить") : null) }].filter(Boolean);
  async function delProduct(p) {
    let force = "";
    try { await DEL("/products/" + p.id); } catch (e) {
      if (e.code === "has_stock") { if (!(await confirmBox("Удалить «" + p.name + "»?", e.message, "Удалить", true))) return; force = "?force=1"; await DEL("/products/" + p.id + force); } else return fail(e);
    }
    toast("Товар удалён"); reload();
  }
  const load = async () => {
    const d = await GET("/products" + qs({ q: S.q, cat: S.cat, low: S.low ? 1 : "", page: S.page, per: 40 }));
    cats = d.categories; clear(catHolder).appendChild(catSel());
    if (S.page === 1) clear(list);
    const t = table(cols(), d.products, "Ничего не найдено");
    list.appendChild(t);
    if (S.page === 1) list.insertBefore(h("div", { class: "muted", style: "margin-bottom:8px" }, "Найдено: " + fmt(d.total) + (d.branch ? "" : " · остаток — общий по всем точкам")), list.firstChild);
    clear(more);
    if (d.more) more.appendChild(h("button", { class: "btn", type: "button", onclick: () => { S.page++; load().catch(fail); } }, "Показать ещё"));
  };
  const reload = () => { S.page = 1; clear(list).appendChild(loader()); return load().catch(fail); };
  q.addEventListener("input", debounce(() => { S.q = q.value; reload(); }, 300));
  host.appendChild(h("div", { class: "toolbar" }, q, catHolder,
    h("button", { class: "chip", type: "button", onclick: (e) => { S.low = !S.low; e.currentTarget.classList.toggle("on", S.low); reload(); } }, "Заканчиваются"),
    can("product_add") ? h("button", { class: "btn primary", type: "button", onclick: () => productForm(null, reload) }, "+ Новый товар") : null,
    can("product_add") ? h("span", { class: "muted", style: "font-size:12px" }, "Массовая загрузка товаров из Excel/CSV — в админ-панели сайта (раздел «Товары»)") : null));
  host.appendChild(h("div", { class: "card glass" }, list, more));
  await reload();
});

async function productForm(p, done) {
  const cats = (await GET("/categories")).categories, brands = (await GET("/brands")).brands;
  const e = !!p;
  const f = {
    name: input({ value: e ? p.name : "" }), sku: input({ value: e ? p.sku : "" }), barcode: input({ value: e ? p.barcode : "" }),
    price: input({ type: "number", step: "0.01", min: 0, value: e ? p.price : "" }), cost: input({ type: "number", step: "0.01", min: 0, value: e && p.cost != null ? p.cost : "" }),
    pmin: input({ type: "number", step: "0.01", min: 0, value: e && p.price_min ? p.price_min : "" }), pmax: input({ type: "number", step: "0.01", min: 0, value: e && p.price_max ? p.price_max : "" }),
    minst: input({ type: "number", min: 0, step: 1, value: e && p.min_stock ? p.min_stock : "" }), stock: input({ type: "number", min: 0, step: 1, value: "" }),
    unit: input({ value: e ? p.unit : "шт." }), brand: input({ value: e ? p.brand : "", list: "brandlist" }),
    cat: select([["", "Без категории"]].concat(cats.map((c) => [c.id, c.name])), e ? p.category_id : ""),
  };
  let image = e ? p.image || "" : "";
  const prev = h("div"); const drawImg = () => { clear(prev); if (image) prev.appendChild(h("img", { class: "pimg", style: "width:90px;height:90px", src: image, alt: "" })); };
  drawImg();
  const file = h("input", { type: "file", accept: "image/*", onchange: async () => {
    if (!file.files[0]) return; const fd = new FormData(); fd.append("file", file.files[0]);
    try { image = (await api("POST", "/upload", fd)).url; drawImg(); toast("Фото загружено"); } catch (x) { fail(x); }
  } });
  const canCost = !e || p.cost != null || isOwner() || can("price");
  const rules = await pricing().catch(() => ({ markup: 0, min_margin: 0, round: 1 }));
  const hint = h("div", { class: "note", style: "margin-bottom:12px", hidden: true });
  let touchedPrice = e && p.price > 0, touchedMin = e && p.price_min > 0;
  const recalc = (fromCost) => {
    const c = num(f.cost.value);
    if (!c) { hint.hidden = true; return; }
    const sug = rules.markup > 0 ? autoPrice(c, rules.markup, rules.round) : 0, mn = rules.min_margin > 0 ? autoPrice(c, rules.min_margin, rules.round) : 0;
    if (fromCost && sug && !touchedPrice) f.price.value = sug;
    if (fromCost && mn && !touchedMin && !touchedPrice) f.pmin.value = mn;
    const pr = num(f.price.value);
    clear(hint); hint.hidden = false; hint.className = "note";
    if (pr > 0 && pr <= c) { hint.className = "note bad"; hint.appendChild(document.createTextNode("Цена продажи " + money(pr) + " не выше закупки " + money(c) + ": на каждой штуке вы потеряете " + money(c - pr) + " "));
      if (sug) hint.appendChild(h("button", { class: "btn sm", type: "button", onclick: () => { f.price.value = sug; touchedPrice = true; recalc(false); } }, "Исправить на " + money(sug))); }
    else if (pr > 0) { const gain = pr - c; hint.appendChild(document.createTextNode("Прибыль с одной штуки: " + money(gain) + " (" + fmt(gain / c * 100, 0) + "% к закупке). " + (sug && Math.abs(sug - pr) > 0.01 ? "По правилам цен было бы " + money(sug) + ". " : "")));
      if (sug && Math.abs(sug - pr) > 0.01) hint.appendChild(h("button", { class: "btn sm", type: "button", onclick: () => { f.price.value = sug; touchedPrice = true; recalc(false); } }, "Поставить " + money(sug))); }
    else if (sug) hint.appendChild(document.createTextNode("Рекомендуемая цена: " + money(sug) + " (закупка + " + fmt(rules.markup, 0) + "%)"));
    else hint.hidden = true;
  };
  f.cost.addEventListener("input", () => recalc(true));
  f.price.addEventListener("input", () => { touchedPrice = true; recalc(false); });
  f.pmin.addEventListener("input", () => { touchedMin = true; });
  setTimeout(() => recalc(false), 0);
  const dl = h("datalist", { id: "brandlist" }, brands.map((b) => h("option", { value: b.name })));
  modal(e ? "Изменить товар" : "Новый товар", h("div", null, dl, field("Название", f.name),
    h("div", { class: "grid2" }, field("Артикул", f.sku), field("Штрихкод", f.barcode)),
    h("div", { class: "grid2" }, canCost ? field("Закупочная цена, с.", f.cost, rules.markup > 0 ? "Цена продажи посчитается сама: закупка + " + fmt(rules.markup, 0) + "%" : "") : null, field("Цена продажи, с.", f.price)), hint,
    h("div", { class: "grid2" }, field("Минимальная цена продажи", f.pmin, "Продавец не продаст дешевле"), field("Максимальная цена продажи", f.pmax, "Пусто — без ограничения")),
    h("div", { class: "grid2" }, field("Бренд", f.brand), field("Категория", f.cat)),
    h("div", { class: "grid2" }, field("Единица", f.unit), field("Мин. остаток (предупреждение)", f.minst, "Пусто — предупреждать при 5 и меньше")),
    e ? null : field("Начальный остаток на текущей точке", f.stock),
    h("div", { class: "fld" }, h("span", null, "Фото"), h("div", { class: "row" }, prev, file))), [
    { label: "Отмена", close: true, cls: "ghost" },
    { label: "Сохранить", cls: "primary", run: async () => {
      const b = { name: f.name.value, sku: f.sku.value, barcode: f.barcode.value, price: f.price.value, price_min: f.pmin.value, price_max: f.pmax.value, min_stock: f.minst.value, unit: f.unit.value, brand: f.brand.value, category_id: f.cat.value || null, image };
      if (canCost && f.cost.value !== "") b.cost = f.cost.value;
      if (!e) { b.stock = f.stock.value; await POST("/products", b); } else await PUT("/products/" + p.id, b);
      if (f.brand.value && !brands.some((x) => x.name.toLowerCase() === f.brand.value.toLowerCase())) { try { await POST("/brands", { name: f.brand.value }); } catch (x) { /* бренд уже есть */ } }
      toast("Сохранено"); if (done) done();
    } }], true);
}

/* ---------- остатки ---------- */
reg("stock", "Остатки", "🏭", () => canAny("stock", "reports"), async (host) => {
  clear(host);
  const S = { q: "", low: false, page: 1 }, list = h("div"), more = h("div", { class: "row", style: "justify-content:center;margin-top:10px" });
  const q = input({ class: "inp search", placeholder: "Поиск товара" });
  const load = async () => {
    const d = await GET("/stock/report" + qs({ q: S.q, low: S.low ? 1 : "", page: S.page, per: 40 }));
    if (S.page === 1) clear(list);
    list.appendChild(table([
      { t: "Товар", r: (r) => h("div", null, h("b", null, r.name), h("br"), h("small", { class: "muted" }, r.sku ? "арт. " + r.sku : "")) },
      { t: "Начальный", cls: "right", r: (r) => fmt(r.initial) }, { t: "Приход", cls: "right", r: (r) => fmt(r.received) }, { t: "Продано", cls: "right", r: (r) => fmt(r.sold) },
      { t: "Возвращено", cls: "right", r: (r) => fmt(r.returned) }, { t: "Перемещено", cls: "right", r: (r) => fmt(r.moved_out) }, { t: "Списано", cls: "right", r: (r) => fmt(r.writeoff) },
      { t: "Остаток", cls: "right", r: (r) => h("b", { class: r.remaining <= 0 ? "neg" : r.low ? "warn" : "" }, fmt(r.remaining)) },
      { t: "", r: (r) => h("span", { class: "row", style: "flex-wrap:nowrap;gap:6px" }, h("button", { class: "btn sm", type: "button", onclick: () => movesDialog(r) }, "История"),
        can("stock") && state.branch ? h("button", { class: "btn sm", type: "button", onclick: () => writeoffDialog(r) }, "Списать") : null) }].map((c) => c),
      d.items.map((r) => Object.assign(r, { _cls: r.low ? "low" : "" })), "Ничего не найдено"));
    clear(more); if (d.more) more.appendChild(h("button", { class: "btn", type: "button", onclick: () => { S.page++; load().catch(fail); } }, "Показать ещё"));
  };
  const reload = () => { S.page = 1; clear(list).appendChild(loader()); return load().catch(fail); };
  q.addEventListener("input", debounce(() => { S.q = q.value; reload(); }, 300));
  host.appendChild(h("div", { class: "toolbar" }, q,
    h("button", { class: "chip", type: "button", onclick: (e) => { S.low = !S.low; e.currentTarget.classList.toggle("on", S.low); reload(); } }, "Заканчиваются"),
    can("stock") && state.branch ? h("button", { class: "btn", type: "button", onclick: () => inventoryDialog(reload) }, "Инвентаризация") : null,
    can("reports") ? h("button", { class: "btn", type: "button", onclick: () => download("/reports/export.xlsx?kind=stock") }, "Остатки в Excel") : null,
    can("reports") ? h("button", { class: "btn", type: "button", onclick: () => download("/reports/export.xlsx" + qs({ kind: "movements", from: state.period.from, to: state.period.to })) }, "Движение в Excel (за период)") : null));
  if (!state.branch) host.appendChild(h("div", { class: "note" }, "Показаны остатки по всем точкам вместе. Чтобы списывать и пересчитывать, выберите конкретную точку."));
  host.appendChild(h("div", { class: "card glass" }, list, more));
  await reload();
});
async function movesDialog(r) {
  const d = await GET("/stock/moves?product_id=" + r.id + "&per=100");
  modal("История: " + r.name, table([{ t: "Дата", r: (m) => dtime(m.ts), cls: "nowrap" }, { t: "Точка", k: "branch" }, { t: "Операция", k: "reason" }, { t: "Изменение", cls: "right", r: (m) => h("b", { class: m.delta > 0 ? "pos" : "neg" }, (m.delta > 0 ? "+" : "") + fmt(m.delta)) }, { t: "Остаток", cls: "right", r: (m) => fmt(m.after) }, { t: "Кто", k: "who" }, { t: "Документ", k: "ref" }], d.moves, "Движений пока нет"), [{ label: "Закрыть", close: true, cls: "ghost" }], true);
}
function writeoffDialog(r) {
  const qty = input({ type: "number", min: 1, step: 1, value: 1 }), note = input({ placeholder: "Причина: брак, порча, потеря…" });
  modal("Списание: " + r.name, h("div", null, field("Сколько списать", qty), field("Причина", note)), [{ label: "Отмена", close: true, cls: "ghost" },
    { label: "Списать", cls: "danger", run: async () => { await POST("/stock/writeoff", { product_id: r.id, qty: qty.value, note: note.value }); toast("Списано"); reopen(); } }]);
}
function inventoryDialog(done) {
  const rows = [], box = h("div");
  const pk = productPicker((p) => { if (!rows.find((x) => x.p.id === p.id)) { rows.push({ p, inp: input({ type: "number", min: 0, step: 1, value: p.stock, style: "width:100px" }) }); draw(); } }, {});
  const draw = () => { clear(box).appendChild(table([{ t: "Товар", r: (r) => r.p.name }, { t: "В системе", cls: "right", r: (r) => fmt(r.p.stock) }, { t: "По факту", r: (r) => r.inp }, { t: "", r: (r) => h("button", { class: "icon-btn", type: "button", onclick: () => { rows.splice(rows.indexOf(r), 1); draw(); } }, "×") }], rows, "Добавьте товары, которые пересчитали")); };
  draw();
  modal("Инвентаризация на этой точке", h("div", null, h("div", { class: "note" }, "Введите фактическое количество. Система сама посчитает разницу и запишет её в историю."), pk.node, box), [{ label: "Отмена", close: true, cls: "ghost" },
    { label: "Применить", cls: "primary", run: async () => { if (!rows.length) { toast("Добавьте хотя бы один товар", true); return false; } const r = await POST("/stock/inventory", { items: rows.map((x) => ({ product_id: x.p.id, actual: x.inp.value })) }); toast("Исправлено позиций: " + r.changed); if (done) done(); } }], true);
}

/* ---------- категории и бренды ---------- */
reg("catalog", "Категории и бренды", "🏷️", () => can("product_add"), async (host) => {
  clear(host);
  const mkPane = (title, path, key, nameKey) => {
    const body = h("div"), nm = input({ placeholder: "Новое название", class: "inp" });
    const load = async () => {
      const d = await GET(path); clear(body).appendChild(table([{ t: "Название", r: (r) => r[nameKey] }, { t: "Товаров", cls: "right", r: (r) => fmt(r.count) }, { t: "", r: (r) => h("span", { class: "row", style: "gap:6px;flex-wrap:nowrap" },
        h("button", { class: "btn sm", type: "button", onclick: () => { const v = input({ value: r[nameKey] }); modal("Переименовать", field("Название", v), [{ label: "Отмена", close: true, cls: "ghost" }, { label: "Сохранить", cls: "primary", run: async () => { await PUT(path + "/" + r.id, { name: v.value }); load(); } }]); } }, "Изменить"),
        can("product_delete") ? h("button", { class: "btn sm danger", type: "button", onclick: async () => {
          try { await DEL(path + "/" + r.id); } catch (e) { if (e.code === "in_use") { if (!(await confirmBox("Удалить «" + r[nameKey] + "»?", e.message, "Удалить", true))) return; await DEL(path + "/" + r.id + "?force=1"); } else return fail(e); }
          toast("Удалено"); load(); } }, "Удалить") : null) }], d[key], "Пока пусто"));
    };
    const add = async () => { try { await POST(path, { name: nm.value }); nm.value = ""; await load(); toast("Добавлено"); } catch (e) { fail(e); } };
    nm.addEventListener("keydown", (e) => { if (e.key === "Enter") add(); });
    load().catch(fail);
    return h("div", { class: "card glass" }, h("h3", null, title), h("div", { class: "row", style: "margin-bottom:12px" }, h("div", { class: "grow" }, nm), h("button", { class: "btn primary", type: "button", onclick: add }, "Добавить")), body);
  };
  host.appendChild(h("div", { class: "grid2" }, mkPane("Категории", "/categories", "categories", "name"), mkPane("Бренды", "/brands", "brands", "name")));
}, "dir");

async function minusDialog() {
  const d = await GET("/products/minus"), rules = await pricing(true);
  const btns = [{ label: "Закрыть", close: true, cls: "ghost" }];
  if (isOwner()) btns.push({ label: rules.markup > 0 ? "Исправить цены автоматически (+" + fmt(rules.markup, 0) + "%)" : "Сначала задайте наценку в настройках", cls: "primary", run: async () => {
    if (!(rules.markup > 0)) { open("settings"); return; }
    const r = await POST("/pricing/apply", { only: "minus" }); toast("Цены исправлены у товаров: " + r.changed); reopen(); } });
  modal("Товары, которые продаются в минус (" + d.total + ")", table([{ t: "Товар", k: "name" }, { t: "Закупка", cls: "right", r: (r) => money(r.cost) }, { t: "Цена", cls: "right", r: (r) => h("b", { class: "neg" }, money(r.price)) }, { t: "Убыток с шт.", cls: "right", r: (r) => money(r.loss) }, { t: "Остаток", cls: "right", r: (r) => fmt(r.stock) }], d.products), btns, true);
}
