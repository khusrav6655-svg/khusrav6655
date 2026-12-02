/* MIRON ERP — приход, перемещения, клиенты и поставщики, финансы, отчёты, сотрудники, настройки */
"use strict";

/* ---------- приход ---------- */
reg("receipts", "Приход товара", "📥", () => can("stock"), async (host) => {
  clear(host);
  const out = h("div");
  const load = async () => {
    clear(out).appendChild(loader());
    const d = await GET("/receipts" + qs({ from: state.period.from, to: state.period.to, per: 100 }));
    clear(out).appendChild(h("div", { class: "card glass" }, table([
      { t: "Приход", r: (r) => h("b", null, "№" + r.number) }, { t: "Дата", r: (r) => dtime(r.ts), cls: "nowrap" }, { t: "Точка", k: "branch" }, { t: "Поставщик", k: "partner" }, { t: "Накладная", k: "invoice" },
      { t: "Валюта", r: (r) => r.currency + (r.currency !== "TJS" ? " (курс " + fmt(r.rate, 4) + ")" : "") }, { t: "Сумма, с.", cls: "right", r: (r) => money(r.total) }, { t: "Оплачено", cls: "right", r: (r) => money(r.paid) },
      { t: "", r: (r) => h("button", { class: "btn sm", type: "button", onclick: () => modal("Приход №" + r.number, table([{ t: "Товар", k: "name" }, { t: "Кол-во", cls: "right", r: (i) => fmt(i.qty) }, { t: "Закупка, с.", cls: "right", r: (i) => money(i.cost) },
        r.currency !== "TJS" ? { t: "В валюте (" + r.currency + ")", cls: "right", r: (i) => fmt(i.cost_foreign) } : null].filter(Boolean), r.items), [{ label: "Закрыть", close: true, cls: "ghost" }], true) }, "Состав") }], d.receipts, "За период приходов нет")));
  };
  host.appendChild(h("div", { class: "toolbar" }, periodBar(() => load().catch(fail)), needBranchBtn(() => receiptForm(load)),
    can("reports") ? h("button", { class: "btn", type: "button", onclick: () => download("/reports/export.xlsx" + qs({ kind: "purchases", from: state.period.from, to: state.period.to })) }, "Excel") : null));
  host.appendChild(out); await load();
});
function needBranchBtn(fn) { return h("button", { class: "btn primary", type: "button", onclick: () => { if (isOwner() && !state.branch) return toast("Сначала выберите магазин или склад вверху справа", true); fn(); } }, "+ Новый"); }

async function receiptForm(done) {
  const cur = (await GET("/currencies")).currencies, rows = [], box = h("div");
  let supplier = null;
  const currency = select(cur.map((c) => [c.code, c.code + " — " + c.name + (c.rate == null ? " (курс не задан)" : "")]), "TJS");
  const rateInfo = h("div", { class: "muted" });
  const paid = input({ type: "number", min: 0, step: "0.01", placeholder: "= сумме прихода" }), invoice = input({ placeholder: "Номер накладной" }), method = select(METHODS, "cash"), note = input({ placeholder: "Комментарий" });
  const sup = h("button", { class: "btn", type: "button", onclick: async () => { const p = await pickPartner("supplier"); if (p) { supplier = p; sup.textContent = "Поставщик: " + p.name; } } }, "Выбрать поставщика");
  const cr = () => cur.find((c) => c.code === currency.value);
  const total = () => rows.reduce((a, r) => a + num(r.cost.value) * num(r.qty.value), 0);
  const tot = h("div", { class: "total" });
  const upd = () => { const c = cr(); rateInfo.textContent = c.code === "TJS" ? "" : c.rate == null ? "Курс этой валюты не задан. Попросите владельца указать курс в разделе «Валюты»." : "Курс: 1 " + c.code + " = " + fmt(c.rate, 4) + " с. Курс фиксируется в этом приходе и потом не меняется.";
    const t = total(), inTjs = t * (c.rate || 1); clear(tot).appendChild(document.createTextNode(fmt(t) + " " + c.code + (c.code !== "TJS" && c.rate ? "  ≈ " + money(inTjs) : ""))); };
  currency.addEventListener("change", upd);
  const canPrice = isOwner() || can("price");
  const rules = await pricing().catch(() => ({ markup: 0, min_margin: 0, round: 1 }));
  const cols = () => [{ t: "Товар", r: (r) => h("div", null, h("b", null, r.p.name), h("br"), h("small", { class: "muted" }, "было: закупка " + (r.p.cost != null ? money(r.p.cost) : "—") + ", цена " + money(r.p.price))) },
    { t: "Кол-во", r: (r) => r.qty }, { t: "Закупка за 1 шт.", r: (r) => r.cost },
    canPrice ? { t: "Цена продажи", r: (r) => r.price } : null, canPrice ? { t: "Мин. цена", r: (r) => r.pmin } : null,
    { t: "", r: (r) => h("button", { class: "icon-btn", type: "button", onclick: () => { rows.splice(rows.indexOf(r), 1); draw(); } }, "×") }].filter(Boolean);
  const draw = () => { clear(box).appendChild(table(cols(), rows, "Добавьте товары")); upd(); };
  const suggest = (r) => {  // цена продажи при новой закупке: по наценке, иначе на столько же дороже, на сколько подорожала закупка
    const k = cr().rate || 1, c = num(r.cost.value) * k;
    if (!c || !canPrice) return;
    const oldC = r.p.cost || 0, oldP = r.p.price || 0, oldM = r.p.price_min || 0;
    let np = oldP, nm = oldM;
    if (rules.markup > 0) { np = Math.max(oldP, autoPrice(c, rules.markup, rules.round)); if (rules.min_margin > 0) nm = Math.max(oldM, autoPrice(c, rules.min_margin, rules.round)); }
    else if (oldC > 0 && c > oldC) { np = oldP + (c - oldC); nm = oldM ? oldM + (c - oldC) : 0; }
    if (np < c) np = c;
    if (!r.touchedP) r.price.value = Math.round(np * 100) / 100;
    if (!r.touchedM) r.pmin.value = nm ? Math.round(Math.min(nm, np) * 100) / 100 : "";
  };
  const pk = productPicker((p) => { if (rows.find((x) => x.p.id === p.id)) return;
    const qty = input({ type: "number", min: 1, step: 1, value: 1, style: "width:80px" }), cost = input({ type: "number", min: 0, step: "0.01", value: "", placeholder: "цена", style: "width:100px" }),
      price = input({ type: "number", min: 0, step: "0.01", value: p.price || "", style: "width:100px" }), pmin = input({ type: "number", min: 0, step: "0.01", value: p.price_min || "", style: "width:100px", placeholder: "—" });
    const r = { p, qty, cost, price, pmin, touchedP: false, touchedM: false };
    qty.addEventListener("input", upd); cost.addEventListener("input", () => { suggest(r); upd(); });
    price.addEventListener("input", () => { r.touchedP = true; }); pmin.addEventListener("input", () => { r.touchedM = true; });
    rows.push(r); draw(); }, { cost: true });
  currency.addEventListener("change", () => rows.forEach(suggest));
  draw();
  modal("Новый приход товара", h("div", null, h("div", { class: "row" }, sup, h("div", { class: "grow" }, invoice)), h("div", { class: "grid2", style: "margin-top:12px" }, field("Валюта закупки", currency), field("Способ оплаты", method)), rateInfo,
    canPrice && !(rules.markup > 0) ? h("div", { class: "note warn", style: "margin-top:12px" }, "Наценка не задана (Настройки → Автоматические цены), поэтому цену продажи придётся ставить вручную. Сейчас при подорожании закупки цена поднимается на столько же.") : null, h("div", { style: "margin-top:12px" }, pk.node), box, h("div", { class: "row sp", style: "margin-top:12px" }, h("span", { class: "muted" }, "Сумма прихода"), tot),
    h("div", { class: "grid2", style: "margin-top:10px" }, field("Оплачено поставщику (в валюте прихода)", paid, "Пусто — оплачено полностью. Меньше суммы — остаток запишется долгом перед поставщиком"), field("Комментарий", note))), [
    { label: "Отмена", close: true, cls: "ghost" },
    { label: "Оформить приход", cls: "primary", run: async () => {
      if (!rows.length) { toast("Добавьте хотя бы один товар", true); return false; }
      const c = cr(), k = c.rate || 1;
      const r = await POST("/receipts", { items: rows.map((x) => ({ product_id: x.p.id, qty: x.qty.value, cost: x.cost.value, price: canPrice ? x.price.value : undefined, price_min: canPrice ? x.pmin.value : undefined })), currency: c.code, invoice: invoice.value, method: method.value, note: note.value, partner_id: supplier ? supplier.id : undefined, paid: String(paid.value === "" ? total() * k : num(paid.value) * k) });
      toast("Приход оформлен: " + money(r.total) + (r.repriced && r.repriced.length ? ". Цен пересчитано автоматически: " + r.repriced.length : "")); if (done) done();
    } }], true);
}

/* ---------- перемещения ---------- */
reg("transfers", "Перемещения", "🔁", () => can("stock"), async (host) => {
  clear(host);
  const out = h("div");
  const load = async () => {
    clear(out).appendChild(loader());
    const d = await GET("/transfers" + qs({ from: state.period.from, to: state.period.to, per: 100 }));
    const mine = state.branch;
    clear(out).appendChild(h("div", { class: "card glass" }, table([
      { t: "№", r: (r) => h("b", null, r.number) }, { t: "Дата", r: (r) => dtime(r.ts), cls: "nowrap" }, { t: "Откуда", k: "from_name" }, { t: "Куда", k: "to_name" },
      { t: "Товары", r: (r) => r.items.map((i) => i.name + " × " + fmt(i.qty)).join(", ") }, { t: "Статус", r: (r) => r.status === "sent" ? badge("в пути", "warn") : r.status === "received" ? badge("получено", "ok") : badge("отменено", "bad") },
      { t: "", r: (r) => r.status !== "sent" ? null : h("span", { class: "row", style: "gap:6px;flex-wrap:nowrap" },
        (isOwner() || r.to_branch === mine) ? h("button", { class: "btn sm primary", type: "button", onclick: async () => { try { await POST("/transfers/" + r.id + "/receive"); toast("Товар принят"); load(); } catch (e) { fail(e); } } }, "Принять") : null,
        (isOwner() || r.from_branch === mine) ? h("button", { class: "btn sm danger", type: "button", onclick: async () => { if (!(await confirmBox("Отменить перемещение?", "Товар вернётся на точку-отправитель.", "Отменить", true))) return; try { await POST("/transfers/" + r.id + "/cancel"); toast("Отменено"); load(); } catch (e) { fail(e); } } }, "Отменить") : null) }],
      d.transfers, "За период перемещений нет")));
  };
  host.appendChild(h("div", { class: "note" }, "Товар списывается с точки-отправителя сразу и числится «в пути». На точке-получателе он появляется только после нажатия «Принять»."));
  host.appendChild(h("div", { class: "toolbar" }, periodBar(() => load().catch(fail)), needBranchBtn(() => transferForm(load))));
  host.appendChild(out); await load();
});
async function transferForm(done) {
  const all = (await GET("/branches")).branches.filter((b) => b.active && b.id !== state.branch), rows = [], box = h("div");
  const to = select(all.map((b) => [b.id, (b.kind === "warehouse" ? "Склад: " : "Магазин: ") + b.name]), all[0] && all[0].id), note = input({ placeholder: "Комментарий" });
  const draw = () => clear(box).appendChild(table([{ t: "Товар", r: (r) => r.p.name }, { t: "Есть здесь", cls: "right", r: (r) => fmt(r.p.stock) }, { t: "Отправить", r: (r) => r.qty }, { t: "", r: (r) => h("button", { class: "icon-btn", type: "button", onclick: () => { rows.splice(rows.indexOf(r), 1); draw(); } }, "×") }], rows, "Добавьте товары"));
  const pk = productPicker((p) => { if (!rows.find((x) => x.p.id === p.id)) { rows.push({ p, qty: input({ type: "number", min: 1, step: 1, value: 1, style: "width:90px" }) }); draw(); } });
  draw();
  modal("Новое перемещение", h("div", null, field("Куда отправить", to), pk.node, box, field("Комментарий", note)), [{ label: "Отмена", close: true, cls: "ghost" },
    { label: "Отправить", cls: "primary", run: async () => { if (!rows.length) { toast("Добавьте товары", true); return false; } await POST("/transfers", { to_branch: to.value, items: rows.map((r) => ({ product_id: r.p.id, qty: r.qty.value })), note: note.value }); toast("Отправлено"); if (done) done(); } }], true);
}

/* ---------- клиенты и поставщики ---------- */
function partnersView(kind, title, test) {
  reg(kind === "customer" ? "customers" : "suppliers", title, kind === "customer" ? "👥" : "🚚", test, async (host) => {
    clear(host);
    const out = h("div"), q = input({ class: "inp search", placeholder: "Имя или телефон" });
    let debtOnly = false;
    const load = async () => {
      const d = await GET("/partners" + qs({ kind, q: q.value, debt: debtOnly ? 1 : "", per: 100 }));
      clear(out).appendChild(h("div", { class: "card glass" }, table([{ t: "Имя", r: (r) => h("b", null, r.name) }, { t: "Телефон", k: "phone" }, { t: kind === "customer" ? "Долг клиента" : "Наш долг", cls: "right", r: (r) => r.balance > 0.004 ? h("b", { class: "neg" }, money(r.balance)) : r.balance < -0.004 ? h("span", { class: "pos" }, "переплата " + money(-r.balance)) : "—" },
        { t: "", r: (r) => h("button", { class: "btn sm", type: "button", onclick: () => partnerCard(r.id, load) }, "Открыть") }], d.partners, "Пока никого нет")));
    };
    q.addEventListener("input", debounce(() => load().catch(fail), 300));
    host.appendChild(h("div", { class: "toolbar" }, q, h("button", { class: "chip", type: "button", onclick: (e) => { debtOnly = !debtOnly; e.currentTarget.classList.toggle("on", debtOnly); load().catch(fail); } }, "Только с долгом"),
      h("button", { class: "btn primary", type: "button", onclick: () => { const nm = input({}), ph = input({}), nt = input({}); modal("Новый " + (kind === "customer" ? "клиент" : "поставщик"), h("div", null, field("Имя / название", nm), field("Телефон", ph), field("Заметка", nt)), [{ label: "Отмена", close: true, cls: "ghost" }, { label: "Сохранить", cls: "primary", run: async () => { await POST("/partners", { kind, name: nm.value, phone: ph.value, note: nt.value }); load(); } }]); } }, "+ Добавить"),
      can("reports") ? h("button", { class: "btn", type: "button", onclick: () => download("/reports/export.xlsx?kind=debts") }, "Долги в Excel") : null));
    host.appendChild(out); await load();
  }, "dir");
}
partnersView("customer", "Клиенты", () => can("sell"));
partnersView("supplier", "Поставщики", () => can("stock"));
async function partnerCard(id, after) {
  const d = await GET("/partners/" + id), p = d.partner;
  const amount = input({ type: "number", min: 0, step: "0.01", placeholder: "Сумма" }), method = select(METHODS, "cash"), note = input({ placeholder: "Комментарий" });
  modal(p.name, h("div", null, h("div", { class: "muted-p" }, (p.phone || "без телефона") + (p.note ? " · " + p.note : "")),
    h("div", { class: "kpis", style: "margin:12px 0" }, kpi(p.kind === "customer" ? "Долг клиента" : "Наш долг", money(Math.max(0, p.balance)), "", p.balance > 0.004 ? "bad" : "good")),
    h("div", { class: "grid3" }, field(p.kind === "customer" ? "Клиент платит, с." : "Мы платим, с.", amount), field("Способ", method), field("Комментарий", note)),
    h("h3", { style: "margin:14px 0 8px" }, "История"), table([{ t: "Дата", r: (o) => dtime(o.ts), cls: "nowrap" }, { t: "Операция", k: "label" }, { t: "Сумма", cls: "right", r: (o) => money(o.amount) }], d.operations, "Операций пока нет")), [
    { label: "Закрыть", close: true, cls: "ghost" },
    { label: p.kind === "customer" ? "Принять оплату" : "Выплатить", cls: "primary", run: async () => { if (!num(amount.value)) { toast("Введите сумму", true); return false; } await POST("/partners/" + id + "/payment", { amount: amount.value, method: method.value, note: note.value }); toast("Записано"); if (after) after(); } }], true);
}

/* ---------- финансы ---------- */
reg("finance", "Финансы", "💰", () => can("finance"), async (host) => {
  clear(host);
  const out = h("div"), tabs = ["Операции", "Движение денег"]; let tab = 0;
  const KINDS = [["expense", "Расход (аренда, транспорт…)"], ["salary", "Зарплата"], ["advance", "Аванс"], ["bonus", "Премия"], ["income", "Прочий доход"]];
  const load = async () => {
    clear(out).appendChild(loader());
    if (tab === 0) {
      const d = await GET("/expenses" + qs({ from: state.period.from, to: state.period.to }));
      clear(out).appendChild(h("div", { class: "kpis" }, kpi("Расходы за период", money(d.sum), "", "bad"), kpi("Прочие доходы", money(d.income), "", "good")));
      out.appendChild(h("div", { class: "card glass", style: "margin-top:14px" }, table([{ t: "Дата", r: (r) => dtime(r.ts), cls: "nowrap" }, { t: "Точка", k: "branch" }, { t: "Вид", r: (r) => badge(r.kind_ru, r.kind === "income" ? "ok" : "") }, { t: "Статья", k: "category" }, { t: "Сотрудник", k: "target" },
        { t: "Сумма", cls: "right", r: (r) => h("span", { class: r.kind === "income" ? "pos" : "" }, money(r.amount) + (r.currency !== "TJS" ? " (" + fmt(r.orig_amount) + " " + r.currency + ")" : "")) }, { t: "Способ", k: "method_ru" }, { t: "Комментарий", k: "note" },
        isOwner() ? { t: "", r: (r) => h("button", { class: "btn sm danger", type: "button", onclick: async () => { if (await confirmBox("Удалить запись?", "Запись исчезнет из финансов. Действие попадёт в журнал.", "Удалить", true)) { await DEL("/expenses/" + r.id); load(); } } }, "Удалить") } : null].filter(Boolean), d.expenses, "За период операций нет")));
    } else {
      const d = await GET("/finance/history" + qs({ from: state.period.from, to: state.period.to, per: 100 }));
      clear(out).appendChild(h("div", { class: "card glass" }, table([{ t: "Дата", r: (r) => dtime(r.ts), cls: "nowrap" }, { t: "Точка", k: "branch" }, { t: "Тип", r: (r) => badge(r.type, r.sign > 0 ? "ok" : "bad") }, { t: "Статья", k: "category" },
        { t: "Сумма", cls: "right", r: (r) => h("b", { class: r.sign > 0 ? "pos" : "neg" }, (r.sign > 0 ? "+" : "−") + money(r.amount)) }, { t: "Способ", k: "method_ru" }, { t: "Кто", k: "who" }, { t: "Комментарий", k: "note" }], d.items, "За период движений нет")));
      if (d.more) out.appendChild(h("div", { class: "note" }, "Показаны первые 100 записей. Сузьте период."));
    }
  };
  const tabBar = h("div", { class: "tabs" });
  const drawTabs = () => { clear(tabBar); tabs.forEach((t, i) => tabBar.appendChild(h("button", { class: "chip" + (i === tab ? " on" : ""), type: "button", onclick: () => { tab = i; drawTabs(); load().catch(fail); } }, t))); };
  drawTabs();
  host.appendChild(h("div", { class: "toolbar" }, periodBar(() => load().catch(fail)), tabBar, needBranchBtn(() => expenseForm(KINDS, load)),
    h("button", { class: "btn", type: "button", onclick: () => download("/reports/export.xlsx" + qs({ kind: "finance", from: state.period.from, to: state.period.to })) }, "Excel")));
  host.appendChild(out); await load();
});
async function expenseForm(KINDS, done) {
  const cur = (await GET("/currencies")).currencies;
  let staff = [];
  if (isOwner()) staff = (await GET("/staff")).staff.filter((s) => s.active);
  const kind = select(KINDS, "expense"), amount = input({ type: "number", min: 0, step: "0.01" }), currency = select(cur.map((c) => [c.code, c.code + (c.rate == null ? " (курс не задан)" : "")]), "TJS"),
    cat = input({ placeholder: "Например: аренда, свет, транспорт" }), who = select([["", "—"]].concat(staff.map((s) => [s.id, s.name || s.username])), ""), method = select(METHODS, "cash"), note = input({ placeholder: "Комментарий" });
  const whoF = field("Сотрудник (для зарплаты, аванса, премии)", who);
  modal("Новая финансовая операция", h("div", null, h("div", { class: "grid2" }, field("Вид", kind), field("Способ", method)), h("div", { class: "grid2" }, field("Сумма", amount), field("Валюта", currency)), field("Статья", cat), isOwner() ? whoF : null, field("Комментарий", note)), [
    { label: "Отмена", close: true, cls: "ghost" },
    { label: "Сохранить", cls: "primary", run: async () => { await POST("/expenses", { kind: kind.value, amount: amount.value, currency: currency.value, category: cat.value, target_staff_id: who.value || undefined, method: method.value, note: note.value }); toast("Записано"); if (done) done(); } }]);
}

/* ---------- валюты ---------- */
reg("currencies", "Валюты и курсы", "💱", () => can("finance"), async (host) => {
  clear(host);
  const out = h("div");
  const load = async () => {
    const d = await GET("/currencies");
    clear(out).appendChild(h("div", { class: "note" }, "Курс — сколько сомони стоит одна единица валюты. Он нужен для приходов в валюте. Каждый приход запоминает курс на момент оформления, поэтому позднее изменение курса старые приходы не меняет. Курсы система не придумывает — их вводите вы."));
    d.currencies.forEach((c) => {
      if (c.code === "TJS") return;
      const r = input({ type: "number", min: 0, step: "0.0001", placeholder: "Новый курс" });
      out.appendChild(h("div", { class: "card glass", style: "margin-top:14px" }, h("div", { class: "row sp" }, h("h3", null, c.code + " — " + c.name), c.rate == null ? badge("курс не задан", "warn") : badge("1 " + c.code + " = " + fmt(c.rate, 4) + " с.", "blue")),
        h("div", { class: "row" }, h("div", { class: "grow" }, r), h("button", { class: "btn primary", type: "button", onclick: async () => { try { await POST("/currencies/rate", { code: c.code, rate: r.value }); toast("Курс сохранён"); load(); } catch (e) { fail(e); } } }, "Сохранить курс")),
        c.history.length ? h("div", { style: "margin-top:10px" }, table([{ t: "Когда", r: (x) => dtime(x.ts) }, { t: "Курс", cls: "right", r: (x) => fmt(x.rate, 4) }, { t: "Кто", k: "who" }], c.history.slice(0, 6))) : null));
    });
    if (isOwner()) out.appendChild(h("div", { style: "margin-top:14px" }, h("button", { class: "btn", type: "button", onclick: () => { const code = input({ placeholder: "EUR" }), nm = input({ placeholder: "Евро" }); modal("Новая валюта", h("div", null, field("Код (3 латинские буквы)", code), field("Название", nm)), [{ label: "Отмена", close: true, cls: "ghost" }, { label: "Добавить", cls: "primary", run: async () => { await POST("/currencies", { code: code.value, name: nm.value }); load(); } }]); } }, "+ Добавить валюту")));
  };
  host.appendChild(out); await load();
}, "adm");

/* ---------- отчёты ---------- */
reg("reports", "Отчёты", "📈", () => can("reports"), async (host) => {
  clear(host);
  const out = h("div");
  const KINDS = [["sales", "Продажи"], ["returns", "Возвраты"], ["purchases", "Приходы"], ["stock", "Остатки"], ["movements", "Движение товара"], ["finance", "Финансы"], ["debts", "Долги"]];
  const load = async () => {
    clear(out).appendChild(loader());
    const d = await GET("/reports/summary?" + periodQs()), k = d.kpi;
    const printable = () => h("div", { class: "rep-print" }, h("h2", null, "Отчёт: " + state.period.from + " — " + state.period.to), h("div", null, "Точка: " + (state.branch ? (state.branches.find((b) => b.id === state.branch) || {}).name : "все точки")),
      h("table", null, h("tbody", null, [["Выручка (за вычетом возвратов)", money(k.revenue)], ["Возвраты", money(k.returns)], ["Себестоимость", money(k.cost)], ["Валовая прибыль", money(k.profit)], ["Расходы", money(k.expenses)], ["Прочие доходы", money(k.other_income)], ["Чистая прибыль", money(k.net_profit)], ["Закупки (приходы)", money(k.purchases)], ["Чеков", fmt(k.count)]].map((r) => h("tr", null, h("td", null, r[0]), h("td", null, r[1]))))),
      h("h3", null, "Лучшие товары"), h("table", null, h("thead", null, h("tr", null, ["Товар", "Кол-во", "Выручка", "Прибыль"].map((t) => h("th", null, t)))), h("tbody", null, d.top.map((r) => h("tr", null, h("td", null, r.name), h("td", null, fmt(r.qty)), h("td", null, money(r.revenue)), h("td", null, money(r.profit)))))),
      h("h3", null, "По дням"), h("table", null, h("thead", null, h("tr", null, ["День", "Чеков", "Выручка", "Прибыль", "Расходы"].map((t) => h("th", null, t)))), h("tbody", null, d.series.map((r) => h("tr", null, h("td", null, r.day), h("td", null, fmt(r.count)), h("td", null, money(r.revenue)), h("td", null, money(r.profit)), h("td", null, money(r.expenses)))))));
    clear(out).appendChild(h("div", { class: "kpis" }, kpi("Выручка", money(k.revenue), k.count + " чеков", "blue"), kpi("Прибыль", money(k.profit), "", "good"), kpi("Расходы", money(k.expenses), "", "bad"), kpi("Чистая прибыль", money(k.net_profit), "", k.net_profit >= 0 ? "good" : "bad"), kpi("Возвраты", money(k.returns), k.returns_count + " шт.")));
    out.appendChild(h("div", { class: "card glass", style: "margin-top:14px" }, h("h3", null, "Скачать в Excel за выбранный период"), h("div", { class: "row" }, KINDS.map((x) => h("button", { class: "btn", type: "button", onclick: () => download("/reports/export.xlsx" + qs({ kind: x[0], from: state.period.from, to: state.period.to })) }, x[1])))));
    out.appendChild(h("div", { class: "card glass", style: "margin-top:14px" }, h("h3", null, "По дням"), table([{ t: "День", k: "day" }, { t: "Чеков", cls: "right", r: (r) => fmt(r.count) }, { t: "Выручка", cls: "right", r: (r) => money(r.revenue) }, { t: "Прибыль", cls: "right", r: (r) => money(r.profit) }, { t: "Расходы", cls: "right", r: (r) => money(r.expenses) }], d.series, "За период продаж нет")));
    out.appendChild(h("div", { style: "margin-top:14px" }, h("button", { class: "btn primary", type: "button", onclick: () => printNode(printable()) }, "Печать / сохранить в PDF"), h("span", { class: "muted", style: "margin-left:10px;font-size:13px" }, "В окне печати выберите «Сохранить как PDF»")));
  };
  host.appendChild(periodBar(() => load().catch(fail)));
  host.appendChild(out); await load();
});

/* ---------- сотрудники ---------- */
reg("staff", "Сотрудники", "🧑‍💼", () => isOwner(), async (host) => {
  clear(host);
  const out = h("div");
  const load = async () => {
    const d = await GET("/staff");
    clear(out).appendChild(h("div", { class: "card glass" }, table([{ t: "Имя", r: (s) => h("b", null, s.name || s.username) }, { t: "Логин", k: "username" }, { t: "Должность", k: "role_ru" }, { t: "Точка", k: "branch" },
      { t: "Права", r: (s) => s.role === "owner" ? "все" : s.perms.map((p) => d.all_perms[p]).join("; ") || "нет" }, { t: "Статус", r: (s) => s.active ? badge("работает", "ok") : badge("отключён", "bad") },
      { t: "", r: (s) => s.role === "owner" && s.username.startsWith("@") ? null : h("button", { class: "btn sm", type: "button", onclick: () => staffForm(s, d.all_perms, load) }, "Изменить") }], d.staff, "Сотрудников нет")));
  };
  host.appendChild(h("div", { class: "toolbar" }, h("button", { class: "btn primary", type: "button", onclick: async () => staffForm(null, (await GET("/staff")).all_perms, load) }, "+ Новый сотрудник")));
  host.appendChild(out); await load();
}, "adm");
async function staffForm(s, allPerms, done) {
  const brs = (await GET("/branches")).branches.filter((b) => b.active), e = !!s;
  const f = { name: input({ value: e ? s.name : "" }), user: input({ value: e ? s.username : "", disabled: e, autocapitalize: "none" }), pw: input({ type: "password", placeholder: e ? "Оставьте пустым, чтобы не менять" : "Не короче 8 символов", autocomplete: "new-password" }),
    role: select([["seller", "Продавец"], ["storekeeper", "Кладовщик"]], e ? s.role : "seller"), branch: select(brs.map((b) => [b.id, (b.kind === "warehouse" ? "Склад: " : "Магазин: ") + b.name]), e ? s.branch_id : brs[0] && brs[0].id), active: h("input", { type: "checkbox", checked: e ? !!s.active : true }) };
  const defaults = { seller: ["sell"], storekeeper: ["stock", "product_add"] };
  const checks = {};
  const pbox = h("div", { style: "display:grid;gap:6px" }, Object.keys(allPerms).map((k) => { checks[k] = h("input", { type: "checkbox", checked: e ? s.perms.indexOf(k) >= 0 : (defaults.seller.indexOf(k) >= 0) }); return h("label", { class: "row", style: "gap:8px;flex-wrap:nowrap;align-items:flex-start" }, checks[k], h("span", null, allPerms[k])); }));
  f.role.addEventListener("change", () => { if (!e) Object.keys(checks).forEach((k) => { checks[k].checked = (defaults[f.role.value] || []).indexOf(k) >= 0; }); });
  modal(e ? "Сотрудник: " + (s.name || s.username) : "Новый сотрудник", h("div", null, h("div", { class: "grid2" }, field("Имя", f.name), field("Логин", f.user)), field("Пароль", f.pw),
    h("div", { class: "grid2" }, field("Должность", f.role), field("Точка работы", f.branch, "Сотрудник видит только остатки и операции своей точки")), h("div", { class: "fld" }, h("span", null, "Что разрешено"), pbox),
    e ? h("label", { class: "row" }, f.active, "Работает (снимите галочку, чтобы запретить вход)") : null), [
    { label: "Отмена", close: true, cls: "ghost" },
    { label: "Сохранить", cls: "primary", run: async () => {
      const perms = Object.keys(checks).filter((k) => checks[k].checked);
      const b = { name: f.name.value, role: f.role.value, branch_id: Number(f.branch.value), perms };
      if (f.pw.value) b.password = f.pw.value;
      if (e) { b.active = f.active.checked; await PUT("/staff/" + s.id, b); } else { b.username = f.user.value; b.password = f.pw.value; await POST("/staff", b); }
      toast("Сохранено"); if (done) done();
    } }], true);
}

/* ---------- журнал ---------- */
reg("audit", "Журнал действий", "🛡️", () => isOwner(), async (host) => {
  clear(host);
  const out = h("div");
  const load = async () => {
    clear(out).appendChild(loader());
    const d = await GET("/audit" + qs({ from: state.period.from, to: state.period.to, per: 200 }));
    clear(out).appendChild(h("div", { class: "card glass" }, table([{ t: "Когда", r: (r) => dtime(r.ts), cls: "nowrap" }, { t: "Кто", k: "who" }, { t: "Точка", k: "branch" }, { t: "Действие", r: (r) => h("b", null, r.action) }, { t: "Подробности", k: "detail" }], d.items, "За период записей нет")));
    if (d.more) out.appendChild(h("div", { class: "note" }, "Показаны первые 200 записей. Сузьте период."));
  };
  host.appendChild(periodBar(() => load().catch(fail)));
  host.appendChild(out); await load();
}, "adm");

/* ---------- настройки ---------- */
reg("settings", "Настройки", "⚙️", () => isOwner(), async (host) => {
  clear(host);
  const brBox = h("div"), bkBox = h("div");
  const loadBr = async () => {
    const d = await GET("/branches"), shops = d.branches.filter((b) => b.kind === "shop" && b.active).length, warehouses = d.branches.filter((b) => b.kind === "warehouse" && b.active).length;
    clear(brBox).appendChild(table([{ t: "Точка", r: (b) => h("b", null, b.name) }, { t: "Тип", r: (b) => b.kind === "warehouse" ? "Склад" : "Магазин" }, { t: "Статус", r: (b) => b.active ? badge("работает", "ok") : badge("отключена", "bad") },
      { t: "", r: (b) => h("span", { class: "row", style: "gap:6px;flex-wrap:nowrap" }, h("button", { class: "btn sm", type: "button", onclick: () => { const v = input({ value: b.name }); modal("Переименовать точку", field("Название", v), [{ label: "Отмена", close: true, cls: "ghost" }, { label: "Сохранить", cls: "primary", run: async () => { await PUT("/branches/" + b.id, { name: v.value }); await refreshBranches(); loadBr(); } }]); } }, "Изменить"),
        h("button", { class: "btn sm " + (b.active ? "danger" : ""), type: "button", onclick: async () => { try { await PUT("/branches/" + b.id, { active: !b.active }); await refreshBranches(); loadBr(); } catch (e) { fail(e); } } }, b.active ? "Отключить" : "Включить")) }], d.branches));
    clear(brBox.nextSibling);
    brBox.nextSibling.appendChild(h("div", { class: "row" },
      h("button", { class: "btn primary", type: "button", onclick: async () => { const nm = input({ placeholder: "Например: Магазин Центр" }), kind = select([["shop", "Магазин (со своим складом)"], ["warehouse", "Отдельный склад"]], "shop"); modal("Новая точка", h("div", null, field("Название", nm, "Пусто — название назначится само"), field("Тип", kind)), [{ label: "Отмена", close: true, cls: "ghost" }, { label: "Создать", cls: "primary", run: async () => { await POST("/branches", { name: nm.value, kind: kind.value, with_warehouse: kind.value === "shop" }); await refreshBranches(); loadBr(); } }]); } }, "+ Магазин со складом"),
      (shops < 5 || warehouses < 5) ? h("button", { class: "btn", type: "button", onclick: async () => { if (!(await confirmBox("Создать недостающие точки?", "Будут добавлены недостающие магазины и склады, чтобы стало 5 магазинов и 5 складов. Названия можно потом изменить.", "Создать"))) return; try { for (let i = shops; i < 5; i++) await POST("/branches", { kind: "shop", with_warehouse: true });
          const all = (await GET("/branches")).branches.filter((x) => x.active); // у каждого магазина должен быть свой склад
          for (const sh of all.filter((x) => x.kind === "shop" && !all.some((w) => w.kind === "warehouse" && w.parent_id === x.id))) await POST("/branches", { kind: "warehouse", parent_id: sh.id, name: "Склад: " + sh.name });
          await refreshBranches(); loadBr(); toast("Готово: 5 магазинов и 5 складов"); } catch (e) { fail(e); } } }, "Быстро: довести до 5 магазинов + 5 складов") : null));
  };
  const loadBk = async () => {
    const d = await GET("/backups");
    clear(bkBox).appendChild(table([{ t: "Файл", k: "name" }, { t: "Когда", r: (b) => dtime(b.ts) }, { t: "Размер", cls: "right", r: (b) => fmt(b.size / 1024, 0) + " КБ" }, { t: "", r: (b) => h("button", { class: "btn sm", type: "button", onclick: () => download("/backup/download?name=" + encodeURIComponent(b.name)) }, "Скачать") }], d.backups, "Копий пока нет. Автокопия делается раз в сутки."));
  };
  const file = h("input", { type: "file", accept: ".db" });
  host.appendChild(h("div", { class: "card glass" }, h("h3", null, "Магазины и склады"), brBox, h("div", { style: "margin-top:12px" })));
  host.appendChild(await pricingCard());
  host.appendChild(h("div", { class: "card glass" }, h("h3", null, "Резервные копии"),
    h("div", { class: "note" }, "Система сама сохраняет копию базы раз в сутки и хранит последние 14. Копия лежит на том же сервере, поэтому раз в неделю скачивайте её себе на компьютер."),
    h("div", { class: "row", style: "margin:12px 0" }, h("button", { class: "btn primary", type: "button", onclick: () => download("/backup/download") }, "Скачать копию сейчас"),
      h("button", { class: "btn", type: "button", onclick: async () => { try { await POST("/backups"); toast("Копия создана"); loadBk(); } catch (e) { fail(e); } } }, "Создать копию на сервере")), bkBox,
    h("h3", { style: "margin:18px 0 8px" }, "Восстановление из копии"),
    h("div", { class: "note bad" }, "Восстановление заменит ВСЕ текущие данные данными из файла. Перед этим система сама сохранит страховочную копию. После восстановления нужно войти заново."),
    h("div", { class: "row", style: "margin-top:12px" }, file, h("button", { class: "btn danger", type: "button", onclick: () => {
      if (!file.files[0]) return toast("Выберите файл копии (.db)", true);
      const word = input({ placeholder: "ВОССТАНОВИТЬ" });
      modal("Восстановить из копии?", h("div", null, h("p", { class: "muted-p" }, "Текущие данные будут заменены. Для подтверждения введите слово ВОССТАНОВИТЬ."), word), [{ label: "Отмена", close: true, cls: "ghost" }, { label: "Восстановить", cls: "danger", run: async () => {
        const fd = new FormData(); fd.append("file", file.files[0]); fd.append("confirm", word.value);
        await api("POST", "/restore", fd); toast("Данные восстановлены. Войдите заново"); setTimeout(() => location.reload(), 1200); } }]);
    } }, "Восстановить"))));
  loadBr().catch(fail); loadBk().catch(fail);
}, "adm");
async function refreshBranches() { const d = await GET("/me"); state.branches = d.branches; state.branch = d.branch; }

async function pricingCard() {
  const r = await pricing(true);
  const mk = input({ type: "number", min: 0, step: "0.1", value: r.markup || "", placeholder: "например 30" }), mm = input({ type: "number", min: 0, step: "0.1", value: r.min_margin || "", placeholder: "например 10" });
  const rd = select([[0, "Не округлять"], [0.5, "До 0,50 с."], [1, "До 1 с."], [5, "До 5 с."], [10, "До 10 с."]], r.round);
  const apply = (only, text) => h("button", { class: "btn", type: "button", onclick: async () => {
    if (!(await confirmBox("Пересчитать цены?", text, "Пересчитать"))) return;
    try { const x = await POST("/pricing/apply", { only }); toast("Изменено товаров: " + x.changed); } catch (e) { fail(e); } } }, only === "empty" ? "Только где цена не указана" : only === "minus" ? "Только где цена ниже закупки" : "Для всех товаров");
  return h("div", { class: "card glass" }, h("h3", null, "Автоматические цены"),
    h("div", { class: "note" }, "Вы задаёте наценку один раз. Дальше цена товара считается сама: закупка + наценка, с округлением вверх. Когда закупка дорожает после прихода, цена поднимается сама, чтобы вы не ушли в минус. Продавцы не могут продать дешевле закупки."),
    h("div", { class: "grid3", style: "margin-top:12px" }, field("Обычная наценка, %", mk), field("Минимальная наценка, %", mm, "Ниже этого цена не опускается"), field("Округление", rd)),
    h("button", { class: "btn primary", type: "button", onclick: async () => { try { state.pricing = await PUT("/pricing", { markup: mk.value || 0, min_margin: mm.value || 0, round: rd.value }); toast("Правила цен сохранены"); } catch (e) { fail(e); } } }, "Сохранить правила"),
    h("h3", { style: "margin:18px 0 8px" }, "Пересчитать уже имеющиеся товары"),
    h("div", { class: "row" }, apply("empty", "Цена будет посчитана у товаров, где она не указана и есть закупка."), apply("minus", "Цена будет поднята у товаров, которые сейчас продаются в минус."), apply("all", "ВНИМАНИЕ: цены ВСЕХ товаров с закупкой будут заменены на посчитанные по правилам.")));
}

/* ---------- команда: кто сейчас работает ---------- */
reg("team", "Команда", "🟢", () => isOwner(), async (host) => {
  clear(host);
  const out = h("div", { class: "team" });
  let timer = null;
  const load = async () => {
    const d = await GET("/staff/activity");
    clear(out);
    const ago = (ts) => { if (!ts) return "не входил"; const m = Math.floor((d.now - ts) / 60); return m < 1 ? "только что" : m < 60 ? m + " мин назад" : m < 1440 ? Math.floor(m / 60) + " ч назад" : dtime(ts); };
    const online = d.staff.filter((s) => d.now - s.last_seen < 300).length;
    out.appendChild(h("div", { class: "kpis" }, kpi("Сейчас в системе", String(online), "активны за последние 5 минут", "good"), kpi("Сотрудников", String(d.staff.length)), kpi("Продаж сегодня", String(d.staff.reduce((a, s) => a + s.sales_count, 0)), money(d.staff.reduce((a, s) => a + s.sales_total, 0)), "blue")));
    const grid = h("div", { class: "team-grid" });
    d.staff.forEach((s) => {
      const on = d.now - s.last_seen < 300, today = s.last_seen && d.now - s.last_seen < 86400;
      grid.appendChild(h("div", { class: "person glass" }, h("div", { class: "row sp" }, h("div", { class: "avatar" }, (s.name || "?").slice(0, 1).toUpperCase()), h("span", { class: "dot " + (on ? "on" : today ? "idle" : "off") }, on ? "в системе" : today ? "был сегодня" : "не активен")),
        h("h3", null, s.name), h("div", { class: "muted" }, s.role_ru + " · " + s.branch),
        h("div", { class: "pstats" }, h("div", null, h("b", null, String(s.sales_count)), h("small", null, "чеков сегодня")), h("div", null, h("b", null, money(s.sales_total)), h("small", null, "продано")), h("div", null, h("b", null, String(s.actions_today)), h("small", null, "действий"))),
        h("div", { class: "muted", style: "font-size:13px" }, "Последняя активность: " + ago(s.last_seen)), h("div", { class: "muted", style: "font-size:13px" }, "Последняя продажа: " + (s.last_sale ? ago(s.last_sale) : "нет")),
        !on && s.role !== "owner" ? h("div", { class: "note warn", style: "margin-top:8px" }, today ? "Давно ничего не делает в системе" : "Сегодня в системе не работал") : null));
    });
    out.appendChild(grid);
  };
  host.appendChild(h("div", { class: "note" }, "Статус считается по действиям в системе: «в системе» — было действие за последние 5 минут. Это не камера и не геолокация — система видит только работу в программе."));
  host.appendChild(out);
  await load();
  timer = setInterval(() => { if (!out.isConnected) return clearInterval(timer); load().catch(() => {}); }, 30000);
});

/* ---------- мой аккаунт ---------- */
reg("account", "Мой аккаунт", "👤", () => true, async (host) => {
  clear(host);
  const u = state.me, br = state.branches.find((b) => b.id === state.branch);
  const old = input({ type: "password", autocomplete: "current-password" }), nw = input({ type: "password", autocomplete: "new-password" });
  host.appendChild(h("div", { class: "grid2" },
    h("div", { class: "card glass" }, h("div", { class: "row" }, h("div", { class: "avatar big" }, (u.name || "?").slice(0, 1).toUpperCase()), h("div", null, h("h2", null, u.name), h("div", { class: "muted" }, u.role_ru + " · логин " + u.username.replace(/^@/, "")))),
      h("div", { style: "margin-top:14px" }, h("div", { class: "muted" }, "Точка работы"), h("b", null, isOwner() ? (state.branch ? (br ? br.name : "") : "Все точки") : (br ? br.name : ""))),
      h("div", { style: "margin-top:14px" }, h("div", { class: "muted", style: "margin-bottom:6px" }, "Что вам разрешено"), h("div", { class: "row", style: "gap:6px" }, (isOwner() ? ["Всё"] : u.perms_ru || u.perms).map((p) => badge(p, "blue"))))),
    h("div", { class: "card glass" }, h("h3", null, "Смена пароля"), u.username.startsWith("@") ? h("div", { class: "note" }, "Пароль владельца меняется в админ-панели сайта: Настройки → Безопасность.") :
      h("div", null, field("Текущий пароль", old), field("Новый пароль", nw, "Не короче 8 символов"), h("button", { class: "btn primary", type: "button", onclick: async () => { try { await POST("/password", { old: old.value, new: nw.value }); old.value = nw.value = ""; toast("Пароль изменён"); } catch (e) { fail(e); } } }, "Сменить пароль")))));
});
