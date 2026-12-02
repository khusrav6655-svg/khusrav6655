/* MIRON ERP — вход, каркас, переходы между разделами */
"use strict";
let current = null;

function showLogin(msg) {
  $("#shell").hidden = true;
  const root = clear($("#login")); root.hidden = false;
  let chosen = null, branches = [];
  const err = h("div", { class: "err" }, msg || "");
  const tiles = h("div", { class: "tiles" });
  const user = input({ placeholder: "Логин", autocomplete: "username", autocapitalize: "none" });
  const pass = input({ type: "password", placeholder: "Пароль", autocomplete: "current-password" });
  const go = async () => {
    if (chosen === null) { err.textContent = "Сначала выберите магазин или склад"; return; }
    err.textContent = "";
    try { await POST("/login", { username: user.value, password: pass.value, branch_id: chosen }); await boot(); }
    catch (e) { err.textContent = e.message; }
  };
  const draw = () => {
    clear(tiles);
    tiles.appendChild(h("button", { type: "button", class: "tile" + (chosen === 0 ? " on" : ""), onclick: () => { chosen = 0; draw(); } }, h("b", null, "Все точки"), h("small", null, "для владельца")));
    branches.forEach((b) => tiles.appendChild(h("button", { type: "button", class: "tile" + (chosen === b.id ? " on" : ""), onclick: () => { chosen = b.id; draw(); } },
      h("b", null, (b.kind === "warehouse" ? "📦 " : "🏬 ") + b.name), h("small", null, b.kind === "warehouse" ? "Склад" : "Магазин"))));
  };
  const feats = [["📊", "Продажи и прибыль по каждой точке в одном экране"], ["🏬", "5 магазинов и 5 складов — остатки у каждого свои"], ["🛡️", "Каждый сотрудник видит только своё и делает только разрешённое"], ["💱", "Приходы в долларах, юанях и рублях с зафиксированным курсом"]];
  root.appendChild(h("div", { class: "login-wrap" },
    h("section", { class: "hero" }, h("div", { class: "logo big" }, h("span", null, "M"), h("b", null, "MIRON ERP")),
      h("h1", null, "Весь магазин — под контролем"), h("p", null, "Учёт товара, денег и сотрудников для сети магазинов и складов. С компьютера и с телефона."),
      h("ul", { class: "feats" }, feats.map((f) => h("li", null, h("span", null, f[0]), f[1])))),
    h("form", { class: "login-box glass", onsubmit: (e) => { e.preventDefault(); go(); } },
      h("h2", null, "Вход в систему"), h("div", { class: "sub" }, "1. Выберите, где вы работаете"),
      tiles, h("div", { class: "sub" }, "2. Введите логин и пароль"), field("Логин", user), field("Пароль", pass), err,
      h("button", { class: "btn primary", type: "submit", style: "width:100%;min-height:48px;font-size:16px" }, "Войти"))));
  GET("/public/branches").then((d) => { branches = d.branches; if (branches.length === 1) chosen = branches[0].id; draw(); }).catch(() => { err.textContent = "Нет связи с сервером"; });
  draw();
}
onUnauthorized = () => { state.me = null; showLogin("Сессия закончилась. Войдите снова"); };

async function boot() {
  const d = await GET("/me");
  if (!d.user) return showLogin();
  state.me = d.user; state.branches = d.branches; state.branch = d.branch; state.shop = d.shop || {};
  $("#login").hidden = true; $("#shell").hidden = false;
  buildShell();
  const first = VIEWS.filter((v) => v.test()).sort((a, b) => (a.group < b.group ? -1 : a.group > b.group ? 1 : 0)).map((v) => v.id);
  const want = (location.hash || "").slice(1);
  open(first.indexOf(want) >= 0 ? want : first[0]);
}

function buildShell() {
  const side = clear($("#side"));
  side.appendChild(h("div", { class: "logo" }, h("span", null, "M"), h("b", null, "MIRON")));
  const nav = h("nav", { class: "nav", "aria-label": "Разделы" });
  let g = null;
  VIEWS.map((v, i) => [v, i]).sort((a, b) => (a[0].group < b[0].group ? -1 : a[0].group > b[0].group ? 1 : a[1] - b[1])).map((x) => x[0]).filter((v) => v.test()).forEach((v) => {
    if (v.group !== g) { if (g !== null) nav.appendChild(h("hr")); g = v.group; }
    nav.appendChild(h("button", { type: "button", "data-id": v.id, onclick: () => { open(v.id); document.body.classList.remove("menu"); } }, h("span", { class: "ic" }, v.icon), v.title));
  });
  side.appendChild(nav);
  side.appendChild(h("div", { class: "side-foot" }, h("b", null, state.me.name), state.me.role_ru, " · ",
    h("a", { href: "#", onclick: async (e) => { e.preventDefault(); try { await POST("/logout"); } catch (x) { /* вышли */ } location.hash = ""; showLogin(); } }, "Выйти")));
  $("#scrim").onclick = () => document.body.classList.remove("menu");
}

async function open(id) {
  const v = VIEWS.find((x) => x.id === id && x.test());
  if (!v) return;
  current = v;
  location.hash = id;
  document.querySelectorAll(".nav button").forEach((b) => b.classList.toggle("on", b.dataset.id === id));
  const bar = clear($("#bar")), host = clear($("#view"));
  bar.appendChild(h("button", { class: "btn menu-btn", type: "button", "aria-label": "Меню", onclick: () => document.body.classList.toggle("menu") }, "☰"));
  bar.appendChild(h("h1", null, v.title));
  bar.appendChild(branchSwitch());
  host.appendChild(loader());
  const mine = v;
  try { await v.render(host, (t) => { if (current === mine) $("#bar h1").textContent = t; }); }
  catch (e) { if (current === mine) { clear(host); host.appendChild(h("div", { class: "note bad" }, e.message)); } }
}
const reopen = () => current && open(current.id);

function branchSwitch() {
  if (!isOwner()) return h("span", { class: "badge blue" }, (state.branches[0] || {}).name || "");
  const opts = [[0, "Все точки"]].concat(state.branches.map((b) => [b.id, (b.kind === "warehouse" ? "Склад: " : "Магазин: ") + b.name]));
  return select(opts, state.branch, { class: "inp branch-sw", "aria-label": "Точка", onchange: async (e) => {
    try { await POST("/branch", { branch_id: Number(e.target.value) }); state.branch = Number(e.target.value); reopen(); } catch (x) { fail(x); }
  } });
}

boot().catch((e) => { showLogin(); fail(e); });
if ("serviceWorker" in navigator) { /* ERP работает только онлайн: кэш не нужен */ }
