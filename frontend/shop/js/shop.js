"use strict";
/* MironShop — витрина. Всё вставляется через textContent/DOM (без innerHTML). */
(function () {
  // ---------------------------------------------------------------- утилиты
  const $ = (s, r) => (r || document).querySelector(s);
  const LS = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* приватный режим */ } },
  };
  const SVGNS = "http://www.w3.org/2000/svg";
  const ICONS = {
    search: ["M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z", "M21 21l-4.3-4.3"],
    cart: ["M3 4h2l2.4 11.2a2 2 0 0 0 2 1.6h7.7a2 2 0 0 0 2-1.5L21 8H6", "M9 21h.01M18 21h.01"],
    heart: ["M20.8 5.6a5.2 5.2 0 0 0-7.4 0L12 7l-1.4-1.4a5.2 5.2 0 0 0-7.4 7.4L12 21.8l8.8-8.8a5.2 5.2 0 0 0 0-7.4z"],
    user: ["M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2", "M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z"],
    home: ["M3 11l9-8 9 8", "M5 10v10h14V10"],
    phone: ["M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.2-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"],
    sliders: ["M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3", "M1 14h6M9 8h6M17 16h6"],
    spark: ["M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"],
  };
  function icon(name) {
    const s = document.createElementNS(SVGNS, "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "icon"); s.setAttribute("aria-hidden", "true");
    (ICONS[name] || []).forEach(d => { const p = document.createElementNS(SVGNS, "path"); p.setAttribute("d", d); s.appendChild(p); });
    return s;
  }
  function h(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const k in (props || {})) {
      const v = props[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k.slice(0, 2) === "on") e.addEventListener(k.slice(2), v);
      else if (k === "value") e.value = v;
      else if (k === "checked" || k === "disabled" || k === "selected") e[k] = !!v;
      else e.setAttribute(k, v === true ? "" : v);
    }
    kids.flat().forEach(c => { if (c === null || c === undefined || c === false) return; e.appendChild(c.nodeType ? c : document.createTextNode(String(c))); });
    return e;
  }
  const clear = el => { while (el.firstChild) el.removeChild(el.firstChild); return el; };
  const debounce = (f, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => f(...a), ms); }; };

  // ---------------------------------------------------------------- переводы
  const T = {
    ru: {
      home: "Главная", favs: "Избранное", cart: "Корзина", profile: "Профиль", contacts: "Контакты", search: "Поиск товаров…",
      all: "Все", popular: "Популярное", news: "Новинки", sales: "Скидки", catalog: "Весь каталог", add: "В корзину", inCart: "В корзине",
      stockIn: "В наличии", stockLow: "Осталось мало", stockOut: "Нет в наличии", emptyCart: "Корзина пуста", emptyCartHint: "Добавьте товары из каталога",
      toCatalog: "К каталогу", total: "Итого", checkout: "Оформить заказ", remove: "Убрать", subtotal: "Товары", discount: "Скидка",
      name: "Ваше имя", phone: "Телефон", delivery: "Получение", pickup: "Самовывоз", deliv: "Доставка", address: "Адрес доставки", note: "Комментарий",
      promo: "Промокод", apply: "Применить", send: "Отправить заказ", orderOk: "Заказ принят!", orderNo: "Номер заказа", weCall: "Мы свяжемся с вами для подтверждения.",
      toWa: "Написать в WhatsApp", login: "Войти", register: "Регистрация", logout: "Выйти", password: "Пароль", remember: "Запомнить меня",
      forgot: "Забыли пароль?", orders: "Мои заказы", noOrders: "Заказов пока нет", repeat: "Повторить заказ", sort: "Сортировка", sortNew: "Сначала новые",
      sortCheap: "Сначала дешёвые", sortExp: "Сначала дорогие", sortPop: "Популярные", inStockOnly: "Только в наличии", from: "от", to: "до", allBrands: "Все бренды",
      found: "Найдено", nothing: "Ничего не найдено", reset: "Сбросить", view: "Вид", theme: "Тема", fontSize: "Размер текста", lang: "Язык",
      light: "Светлая", dark: "Тёмная", emerald: "Изумруд", small: "Мелкий", mid: "Обычный", large: "Крупный",
      description: "Описание", specs: "Характеристики", reviews: "Отзывы", noReviews: "Отзывов пока нет", writeReview: "Оставить отзыв", rating: "Оценка", send2: "Отправить",
      share: "Поделиться", copied: "Скопировано", aiHelper: "ИИ‑помощник", skip: "Пропустить", openCatalog: "Открыть каталог", replay: "Показать приветствие",
      address2: "Адрес", hours: "Режим работы", callUs: "Позвонить", deliveryInfo: "Доставка", payInfo: "Оплата", warranty: "Гарантия",
      loading: "Загрузка…", error: "Не удалось загрузить данные. Проверьте соединение.", retry: "Повторить", more: "Показать ещё", name1: "Имя",
      confirm: "Подтвердить",
      newPass: "Придумайте пароль (минимум 6 символов)", save: "Сохранить",
      guestOff: "Для заказа нужно войти.", welcome: "Добро пожаловать", fav: "Избранное", emptyFavs: "В избранном пока пусто", hello: "Здравствуйте",
      status: { new: "Новый", confirmed: "Подтверждён", processing: "Собирается", completed: "Выполнен", cancelled: "Отменён" },
      unit: "шт", pcs: "шт.", back: "Назад", close: "Закрыть", added: "Добавлено в корзину", enterPhone: "Введите телефон", resetPass: "Восстановление пароля",
      installed: "Сайт обновлён",
    },
    tg: {
      home: "Асосӣ", favs: "Интихобшуда", cart: "Сабад", profile: "Профил", contacts: "Тамос", search: "Ҷустуҷӯи маҳсулот…",
      all: "Ҳама", popular: "Маъруф", news: "Нав", sales: "Тахфиф", catalog: "Тамоми феҳрист", add: "Ба сабад", inCart: "Дар сабад",
      stockIn: "Мавҷуд аст", stockLow: "Кам монд", stockOut: "Нест", emptyCart: "Сабад холӣ аст", emptyCartHint: "Аз феҳрист маҳсулот илова кунед",
      toCatalog: "Ба феҳрист", total: "Ҳамагӣ", checkout: "Фармоиш додан", remove: "Тоза кардан", subtotal: "Маҳсулот", discount: "Тахфиф",
      name: "Номи шумо", phone: "Телефон", delivery: "Гирифтан", pickup: "Худатон мегиред", deliv: "Расонидан", address: "Суроғаи расонидан", note: "Эзоҳ",
      promo: "Промокод", apply: "Татбиқ", send: "Фиристодани фармоиш", orderOk: "Фармоиш қабул шуд!", orderNo: "Рақами фармоиш", weCall: "Мо барои тасдиқ бо шумо тамос мегирем.",
      toWa: "Ба WhatsApp навиштан", login: "Ворид шудан", register: "Сабти ном", logout: "Баромадан", password: "Парол", remember: "Маро дар хотир нигоҳ дор",
      forgot: "Парол фаромӯш шуд?", orders: "Фармоишҳои ман", noOrders: "Ҳоло фармоиш нест", repeat: "Такрор кардан", sort: "Тартиб", sortNew: "Аввал нав",
      sortCheap: "Аввал арзон", sortExp: "Аввал гарон", sortPop: "Маъруфтарин", inStockOnly: "Танҳо мавҷуд", from: "аз", to: "то", allBrands: "Ҳамаи брендҳо",
      found: "Ёфт шуд", nothing: "Чизе ёфт нашуд", reset: "Тоза кардан", view: "Намуд", theme: "Мавзӯъ", fontSize: "Андозаи ҳарф", lang: "Забон",
      light: "Равшан", dark: "Торик", emerald: "Зумуррад", small: "Хурд", mid: "Миёна", large: "Калон",
      description: "Тавсиф", specs: "Хусусиятҳо", reviews: "Шарҳҳо", noReviews: "Ҳоло шарҳ нест", writeReview: "Шарҳ гузоштан", rating: "Баҳо", send2: "Фиристодан",
      share: "Мубодила", copied: "Нусха шуд", aiHelper: "Ёрдамчии ИИ", skip: "Гузаштан", openCatalog: "Кушодани феҳрист", replay: "Намоиши салом",
      address2: "Суроға", hours: "Вақти корӣ", callUs: "Занг задан", deliveryInfo: "Расонидан", payInfo: "Пардохт", warranty: "Кафолат",
      loading: "Бор шуда истодааст…", error: "Маълумот бор нашуд. Пайвастшавиро санҷед.", retry: "Такрор", more: "Бештар", name1: "Ном",
      confirm: "Тасдиқ",
      newPass: "Парол фикр кунед (на кам аз 6 аломат)", save: "Нигоҳ доштан",
      guestOff: "Барои фармоиш бояд ворид шавед.", welcome: "Хуш омадед", fav: "Интихобшуда", emptyFavs: "Дар интихобшуда ҳоло холӣ аст", hello: "Салом",
      status: { new: "Нав", confirmed: "Тасдиқ шуд", processing: "Омода мешавад", completed: "Иҷро шуд", cancelled: "Бекор шуд" },
      unit: "дона", pcs: "дона", back: "Бозгашт", close: "Пӯшидан", added: "Ба сабад илова шуд", enterPhone: "Телефонро ворид кунед", resetPass: "Барқарорсозии парол",
      installed: "Сайт навсозӣ шуд",
    },
  };

  Object.assign(T.ru, {
    emailLabel: "Электронная почта", loginId: "Почта (или телефон, если регистрировались раньше)", sendCode: "Получить код на почту",
    codeSentTo: "Мы отправили код на", checkSpam: "Не пришло? Проверьте папку «Спам».", resendCode: "Отправить код ещё раз", codeResent: "Новый код отправлен",
    codeLabel: "Код из письма", mailOff: "Регистрация временно недоступна. Вы можете оформить заказ без неё.",
  });
  Object.assign(T.tg, {
    emailLabel: "Почтаи электронӣ", loginId: "Почта (ё телефон, агар қаблан сабт шуда бошед)", sendCode: "Гирифтани код ба почта",
    codeSentTo: "Мо код фиристодем ба", checkSpam: "Нарасид? Ҷузвдони «Спам»-ро санҷед.", resendCode: "Код боз фиристода шавад", codeResent: "Коди нав фиристода шуд",
    codeLabel: "Код аз мактуб", mailOff: "Сабти ном муваққатан дастнорас аст. Шумо метавонед бе он фармоиш диҳед.",
  });

  // ---------------------------------------------------------------- состояние
  const S = {
    settings: {}, cats: [], home: {}, byId: new Map(), me: null, favs: new Set(), cart: new Map(),
    lang: LS.get("ms_lang", "ru"), theme: LS.get("ms_theme", "light"), fs: LS.get("ms_fs", "md"),
    view: "shop", q: "", cat: 0, brand: "", sort: "new", min: "", max: "", stock: false,
    res: { items: [], total: null, more: false, page: 0, busy: false, brands: [], tok: 0, err: "" },
  };
  const t = k => (T[S.lang] && T[S.lang][k]) || T.ru[k] || k;
  const catName = c => (S.lang === "tg" ? c.name_tg : c.name_ru) || c.name_ru;
  const cur = () => (S.settings.currency && S.settings.currency[S.lang]) || "сомони";
  const money = n => new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(Math.round(n * 100) / 100) + " " + cur();

  function applyLook() {
    const r = document.documentElement;
    r.setAttribute("data-theme", S.theme); r.setAttribute("data-fs", S.fs); r.setAttribute("lang", S.lang === "tg" ? "tg" : "ru");
    const m = document.querySelector('meta[name="theme-color"]');
    if (m) m.setAttribute("content", S.theme === "dark" ? "#050d19" : S.theme === "emerald" ? "#064e3b" : "#0b1f3a");
  }

  // ---------------------------------------------------------------- сеть
  async function api(method, url, body) {
    if (window.MS_API) return window.MS_API(method, url, body, t); // «простой» режим без сервера (см. static-api.js)
    const opt = { method, credentials: "same-origin", headers: {} };
    if (method !== "GET") { opt.headers["X-Requested-With"] = "fetch"; }
    if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    let r;
    try { r = await fetch(url, opt); } catch (e) { throw { error: "network", message: t("error"), status: 0 }; }
    let d = {};
    try { d = await r.json(); } catch (e) { /* пустой ответ */ }
    if (!r.ok) throw Object.assign({ status: r.status, message: "Ошибка " + r.status }, d);
    return d;
  }

  // ---------------------------------------------------------------- статистика посещений (без IP; уважает «Не отслеживать»)
  const track = (function () {
    if (navigator.doNotTrack === "1" || window.doNotTrack === "1") return () => {};
    const rid = () => { const a = new Uint8Array(12); crypto.getRandomValues(a); return Array.from(a, b => b.toString(36).padStart(2, "0")).join("").slice(0, 20); };
    let vid = LS.get("ms_vid", ""), sid = "";
    if (!/^[A-Za-z0-9_-]{8,40}$/.test(vid)) { vid = rid(); LS.set("ms_vid", vid); }
    try { sid = sessionStorage.getItem("ms_sid") || ""; if (!sid) { sid = rid(); sessionStorage.setItem("ms_sid", sid); } } catch (e) { sid = rid(); }
    const device = () => (window.matchMedia("(max-width:639px)").matches ? "mobile" : window.matchMedia("(max-width:1024px)").matches ? "tablet" : "desktop");
    return (type, product_id) => {
      const d = { vid, sid, type, device: device(), lang: S.lang };
      if (type === "visit") d.ref = document.referrer || "";
      if (product_id) d.product_id = product_id;
      api("POST", "/api/track", d).catch(() => {});
    };
  })();

  // ---------------------------------------------------------------- всплывающее сообщение
  let toastT;
  function toast(msg) {
    const el = $("#toast"); el.textContent = msg; el.classList.add("show");
    clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove("show"), 2200);
  }

  // ---------------------------------------------------------------- приветствие (4 слайда)
  const Intro = {
    i: -1, timer: null, DUR: 4600,
    start() {
      const el = $("#intro"); el.hidden = false; $("#app").hidden = true; this.show(0);
      document.body.style.overflow = "hidden";
    },
    show(n) {
      const slides = document.querySelectorAll("[data-slide]"), bars = document.querySelectorAll("#introBars i");
      if (n < 0) n = 0;
      if (n >= slides.length) return this.finish();
      this.i = n; clearTimeout(this.timer);
      slides.forEach((s, k) => s.classList.toggle("on", k === n));
      bars.forEach((b, k) => { b.className = k < n ? "done" : ""; });
      void bars[n].offsetWidth; // перезапуск анимации полоски
      bars[n].className = "run"; bars[n].style.setProperty("--dur", this.DUR + "ms");
      if (n < slides.length - 1) this.timer = setTimeout(() => this.show(n + 1), this.DUR);
    },
    finish() {
      clearTimeout(this.timer); LS.set("ms_intro", "1");
      $("#intro").hidden = true; $("#app").hidden = false; document.body.style.overflow = "";
      window.scrollTo(0, 0);
    },
    wire() {
      $("#introSkip").addEventListener("click", () => this.finish());
      $("#introGo").addEventListener("click", () => this.finish());
      $("#introNext").addEventListener("click", () => this.show(this.i + 1));
      $("#introPrev").addEventListener("click", () => this.show(this.i - 1));
      document.addEventListener("keydown", e => {
        if ($("#intro").hidden) return;
        if (e.key === "ArrowRight") this.show(this.i + 1); else if (e.key === "ArrowLeft") this.show(this.i - 1); else if (e.key === "Escape") this.finish();
      });
    },
  };

  // ---------------------------------------------------------------- корзина / избранное
  const cartKey = "ms_cart", favKey = "ms_favs";
  function loadLocal() {
    try { JSON.parse(LS.get(cartKey, "[]")).forEach(x => { if (x && Number.isInteger(x.id) && x.qty > 0) S.cart.set(x.id, x.qty); }); } catch (e) { /* пусто */ }
    try { JSON.parse(LS.get(favKey, "[]")).forEach(id => { if (Number.isInteger(id)) S.favs.add(id); }); } catch (e) { /* пусто */ }
  }
  const syncServer = debounce(() => {
    if (!S.me) return;
    api("PUT", "/api/my/cart", { items: cartItems() }).catch(() => {});
    api("PUT", "/api/my/favorites", { ids: Array.from(S.favs) }).catch(() => {});
  }, 600);
  const cartItems = () => Array.from(S.cart, ([id, qty]) => ({ id, qty }));
  function persist() { LS.set(cartKey, JSON.stringify(cartItems())); LS.set(favKey, JSON.stringify(Array.from(S.favs))); syncServer(); }
  const cartCount = () => { let n = 0; S.cart.forEach(q => { n += q; }); return n; };
  const cartSum = () => { let s = 0; S.cart.forEach((q, id) => { const p = S.byId.get(id); if (p) s += p.price * q; }); return s; };
  function setQty(id, qty) {
    const p = S.byId.get(id); if (!p) return;
    qty = Math.max(0, Math.min(qty, p.stock));
    if (qty <= 0) S.cart.delete(id); else S.cart.set(id, qty);
    persist(); refreshBadges();
  }
  function addToCart(id) {
    const p = S.byId.get(id); if (!p || p.stock <= 0) return;
    const have = S.cart.get(id) || 0;
    if (have >= p.stock) { toast(t("stockLow")); return; }
    setQty(id, have + 1); if (!have) track("cart", id);
    toast(t("added"));
  }
  function toggleFav(id) { if (S.favs.has(id)) S.favs.delete(id); else S.favs.add(id); persist(); refreshBadges(); }

  // ---------------------------------------------------------------- карточка товара
  const colorOf = p => { const c = S.cats.find(x => x.id === p.category_id); return c ? c.color : "#12b5a6"; };
  function picture(p, big) {
    if (p.image) return h("img", { src: p.image, alt: p.name, loading: big ? "eager" : "lazy", decoding: "async" });
    return h("div", { class: "ph", style: "--c:" + colorOf(p) }, (p.name || "?").trim().charAt(0).toUpperCase());
  }
  const discountPct = p => (p.old_price && p.old_price > p.price ? Math.round((1 - p.price / p.old_price) * 100) : 0);
  function stockLabel(p) {
    if (p.stock <= 0) return h("div", { class: "stock out", text: t("stockOut") });
    if (p.stock <= 5) return h("div", { class: "stock low", text: t("stockLow") + ": " + p.stock + " " + (p.unit || t("pcs")) });
    return h("div", { class: "stock", text: t("stockIn") });
  }
  function addControl(p) {
    const q = S.cart.get(p.id) || 0;
    if (p.stock <= 0) return h("button", { class: "btn ghost", disabled: true, text: t("stockOut") });
    if (!q) return h("button", { class: "btn", text: t("add"), onclick: () => { addToCart(p.id); rerenderCard(p.id); } });
    return h("div", { class: "step" },
      h("button", { "aria-label": "−", onclick: () => { setQty(p.id, q - 1); rerenderCard(p.id); }, text: "−" }),
      h("span", { text: String(q) }),
      h("button", { "aria-label": "+", onclick: () => { setQty(p.id, q + 1); rerenderCard(p.id); }, text: "+" }));
  }
  function card(p) {
    const d = discountPct(p);
    const el = h("article", { class: "card", "data-id": p.id },
      h("button", { class: "pic", "aria-label": p.name, onclick: () => openProduct(p.id) }, picture(p),
        d ? h("span", { class: "tagb sale", text: "−" + d + "%" }) : (p.tag ? h("span", { class: "tagb", text: p.tag }) : null)),
      h("button", { class: "fav" + (S.favs.has(p.id) ? " on" : ""), "aria-label": t("fav"), onclick: e => { toggleFav(p.id); e.currentTarget.classList.toggle("on", S.favs.has(p.id)); if (S.view === "favs") render(); } }, icon("heart")),
      h("div", { class: "cbody" },
        h("div", { class: "price" }, h("b", { class: d ? "sale" : "", text: money(p.price) }), p.old_price && p.old_price > p.price ? h("s", { text: money(p.old_price) }) : null),
        h("button", { class: "cname", text: p.name, onclick: () => openProduct(p.id) }),
        p.rating ? h("div", { class: "rate", text: "★ " + p.rating + " · " + p.reviews }) : null,
        stockLabel(p),
        h("div", { class: "add" }, addControl(p))));
    return el;
  }
  function rerenderCard(id) {
    const p = S.byId.get(id); if (!p) return;
    document.querySelectorAll('.card[data-id="' + id + '"] .add').forEach(a => { clear(a).appendChild(addControl(p)); });
    const pm = $("#pmAdd"); if (pm && pm.dataset.id === String(id)) { clear(pm).appendChild(addControl(p)); }
  }

  // ---------------------------------------------------------------- фильтры
  const PER = 40;
  function remember(list) { (list || []).forEach(p => S.byId.set(p.id, p)); return list || []; }
  // догружает карточки товаров по номерам (корзина, избранное, повтор заказа); весь каталог в браузер не качается
  async function ensureProducts(ids) {
    const need = Array.from(new Set(ids)).filter(id => !S.byId.has(id));
    for (let k = 0; k < need.length; k += 100) { const d = await api("GET", "/api/catalog?ids=" + need.slice(k, k + 100).join(",")); remember(d.products); }
  }
  // убирает из корзины и избранного то, что удалено, скрыто или закончилось
  function pruneLocal() {
    S.cart.forEach((q, id) => { const p = S.byId.get(id); if (!p || p.stock <= 0) S.cart.delete(id); else if (q > p.stock) S.cart.set(id, p.stock); });
    S.favs.forEach(id => { if (!S.byId.has(id)) S.favs.delete(id); });
  }
  function catalogUrl(page) {
    const p = new URLSearchParams({ page: String(page), per: String(PER), sort: S.sort });
    if (S.q.trim()) p.set("q", S.q.trim());
    if (S.cat) p.set("cat", String(S.cat));
    if (S.brand) p.set("brand", S.brand);
    if (S.stock) p.set("stock", "1");
    if (S.min !== "") p.set("min", String(S.min));
    if (S.max !== "") p.set("max", String(S.max));
    if (page === 1) { p.set("count", "1"); p.set("brands", "1"); }
    return "/api/catalog?" + p.toString();
  }
  // загрузка страницы каталога; reset=true — начать список заново (после смены фильтра)
  async function loadCatalog(reset, redraw) {
    const R = S.res;
    if (reset) { R.items = []; R.total = null; R.more = false; R.page = 0; R.err = ""; R.tok++; }
    else if (R.busy) return;
    const tok = R.tok; R.busy = true; redraw();
    try {
      const d = await api("GET", catalogUrl(R.page + 1));
      if (tok !== R.tok) return;
      R.items = R.items.concat(remember(d.products)); R.page = d.page; R.more = !!d.more;
      if (d.total != null) R.total = d.total;
      if (d.brands) R.brands = d.brands;
      R.err = "";
    } catch (e) { if (tok !== R.tok) return; R.err = e.message || t("error"); }
    R.busy = false; redraw();
  }
  const isFiltering = () => !!(S.q.trim() || S.cat || S.brand || S.stock || S.min !== "" || S.max !== "");

  // ---------------------------------------------------------------- шапка и нижняя панель
  function renderTop() {
    const top = clear($("#top"));
    const input = h("input", { type: "search", placeholder: t("search"), value: S.q, "aria-label": t("search"), autocomplete: "off" });
    input.addEventListener("input", debounce(() => { S.q = input.value; if (S.view !== "shop") S.view = "shop"; renderMain(); markTabs(); }, 250));
    top.appendChild(h("div", { class: "top-in" },
      h("button", { class: "logo", onclick: () => go("shop") }, h("b", { text: "M" }), h("span", { text: S.settings.shop_name || "MironShop" })),
      h("div", { class: "search" }, input, icon("search")),
      h("div", { class: "top-actions" },
        h("button", { class: "ibtn nav-hide", "aria-label": t("view"), onclick: openLook }, icon("sliders")),
        h("button", { class: "ibtn", "aria-label": t("favs"), onclick: () => go("favs") }, icon("heart"), h("span", { class: "badge", id: "bFav" })),
        h("button", { class: "ibtn", "aria-label": t("profile"), onclick: () => go("profile") }, icon("user")),
        h("button", { class: "ibtn", "aria-label": t("cart"), onclick: openCart }, icon("cart"), h("span", { class: "badge", id: "bCart" })))));
    const tb = clear($("#tabbar"));
    [["shop", "home", t("home")], ["favs", "heart", t("favs")], ["cart", "cart", t("cart")], ["profile", "user", t("profile")], ["contacts", "phone", t("contacts")]].forEach(([v, ic, label]) => {
      tb.appendChild(h("button", { "data-v": v, onclick: () => (v === "cart" ? openCart() : go(v)) }, icon(ic), h("span", { text: label }), v === "cart" ? h("span", { class: "badge", id: "bCart2" }) : null));
    });
    refreshBadges(); markTabs();
  }
  function markTabs() { document.querySelectorAll("#tabbar button").forEach(b => b.classList.toggle("on", b.dataset.v === S.view)); }
  function refreshBadges() {
    const set = (id, n) => { const e = document.getElementById(id); if (e) e.textContent = n ? String(n) : ""; };
    set("bCart", cartCount()); set("bCart2", cartCount()); set("bFav", S.favs.size);
  }
  function go(v) { S.view = v; render(); window.scrollTo({ top: 0 }); markTabs(); }

  // ---------------------------------------------------------------- главная = общий каталог
  function section(title, list, onAll) {
    if (!list.length) return null;
    return h("div", {}, h("div", { class: "sec" }, h("h2", { text: title }), onAll ? h("button", { onclick: onAll, text: t("catalog") }) : null),
      h("div", { class: "rail" }, list.map(card)));
  }
  function viewShop(root) {
    // категории
    const cats = h("div", { class: "cats", role: "tablist" }, h("button", { class: "chip" + (!S.cat ? " on" : ""), onclick: () => { S.cat = 0; S.brand = ""; renderMain(); }, text: t("all") }),
      S.cats.filter(c => c.count > 0).map(c => h("button", { class: "chip" + (S.cat === c.id ? " on" : ""), style: "--c:" + c.color, onclick: () => { S.cat = c.id; S.brand = ""; renderMain(); } }, h("i"), catName(c))));
    root.appendChild(cats);
    if (!isFiltering()) {
      root.appendChild(h("section", { class: "hero" },
        h("div", {}, h("h1", { text: S.lang === "tg" ? "Ҳама чиз барои барқ ва хона" : "Всё для электрики и дома" }),
          h("p", { text: S.lang === "tg" ? "Нархҳо бо сомонӣ. Фармоиш — дар як дақиқа." : "Цены в сомони. Заказ — за одну минуту." }),
          h("div", { class: "hero-actions" }, h("button", { class: "btn", onclick: () => { const g = $("#allGrid"); if (g) g.scrollIntoView({ behavior: "smooth" }); }, text: t("catalog") }),
            S.settings.phone_intl ? h("a", { class: "btn ghost", style: "color:#fff;border-color:rgba(255,255,255,.4)", href: "https://wa.me/" + S.settings.phone_intl, target: "_blank", rel: "noopener", text: "WhatsApp" }) : null)),
        (() => { const s = document.createElementNS(SVGNS, "svg"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("class", "bolt"); const p = document.createElementNS(SVGNS, "path"); p.setAttribute("d", "M13 2L4 14h7l-1 8 9-12h-7z"); s.appendChild(p); return s; })()));
      const pop = S.home.popular || [], news = S.home.news || [], sale = S.home.sale || [];
      [section("🔥 " + t("popular"), pop), section("✨ " + t("news"), news), section("🏷️ " + t("sales"), sale)].forEach(x => x && root.appendChild(x));
    }
    // панель фильтров
    const brandSlot = h("span", { class: "slot" });
    const sel = (opts, val, on) => { const s = h("select", {}, opts.map(([v, l]) => h("option", { value: v, selected: v === val }, l))); s.addEventListener("change", () => on(s.value)); return s; };
    const num = (ph, val, on) => { const i = h("input", { type: "number", min: "0", placeholder: ph, value: val, inputmode: "decimal" }); i.addEventListener("change", () => on(i.value)); return i; };
    const chk = h("input", { type: "checkbox", checked: S.stock }); chk.addEventListener("change", () => { S.stock = chk.checked; renderMain(); });
    const title = h("h2", { text: t("catalog") });
    const reset = isFiltering() ? h("button", { onclick: () => { S.q = ""; S.cat = 0; S.brand = ""; S.min = ""; S.max = ""; S.stock = false; renderTop(); renderMain(); }, text: t("reset") }) : null;
    root.appendChild(h("div", { class: "sec", id: "allGrid" }, title, reset));
    root.appendChild(h("div", { class: "tools" },
      sel([["new", t("sortNew")], ["pop", t("sortPop")], ["cheap", t("sortCheap")], ["exp", t("sortExp")]], S.sort, v => { S.sort = v; renderMain(); }),
      brandSlot,
      num(t("from"), S.min, v => { S.min = v; renderMain(); }), num(t("to"), S.max, v => { S.max = v; renderMain(); }),
      h("label", {}, chk, t("inStockOnly"))));
    const gridBox = h("div"); root.appendChild(gridBox);
    const redraw = () => {
      const R = S.res;
      if (isFiltering() && R.total != null) title.textContent = t("found") + ": " + R.total;
      if (!brandSlot.childNodes.length && R.brands.length) brandSlot.appendChild(sel([["", t("allBrands")]].concat(R.brands.map(b => [b, b])), S.brand, v => { S.brand = v; renderMain(); }));
      clear(gridBox);
      if (R.err && !R.items.length) { gridBox.appendChild(h("div", { class: "empty" }, h("p", { text: R.err }), h("button", { class: "btn", text: t("retry"), onclick: () => loadCatalog(true, redraw) }))); return; }
      if (!R.items.length) {
        if (R.busy) { const g = h("div", { class: "grid" }); for (let k = 0; k < 6; k++) g.appendChild(h("div", { class: "skel" })); gridBox.appendChild(g); }
        else gridBox.appendChild(h("div", { class: "empty" }, h("p", { text: t("nothing") })));
        return;
      }
      gridBox.appendChild(h("div", { class: "grid" }, R.items.map(card)));
      if (R.more || R.busy) gridBox.appendChild(h("div", { class: "more" }, h("button", { class: "btn ghost", disabled: R.busy, text: R.busy ? t("loading") : t("more"), onclick: () => loadCatalog(false, redraw) })));
      if (R.err) gridBox.appendChild(h("div", { class: "msg err", text: R.err }));
    };
    loadCatalog(true, redraw);
  }
  function viewFavs(root) {
    const list = Array.from(S.favs).map(id => S.byId.get(id)).filter(Boolean);
    root.appendChild(h("div", { class: "sec" }, h("h2", { text: t("favs") })));
    if (!list.length) { root.appendChild(h("div", { class: "empty" }, h("p", { text: t("emptyFavs") }), h("button", { class: "btn", onclick: () => go("shop"), text: t("toCatalog") }))); return; }
    root.appendChild(h("div", { class: "grid" }, list.map(card)));
  }
  function viewContacts(root) {
    const s = S.settings, L = S.lang === "tg" ? "tg" : "ru";
    const row = (label, val, href) => val ? h("div", { class: "opt" }, h("span", { text: label }), href ? h("a", { href, text: val, target: href.startsWith("http") ? "_blank" : null, rel: "noopener" }) : h("b", { text: val })) : null;
    root.appendChild(h("div", { class: "sec" }, h("h2", { text: t("contacts") })));
    root.appendChild(h("div", { class: "ord" },
      row(t("phone"), s.phone, s.phone ? "tel:" + s.phone.replace(/[^\d+]/g, "") : null),
      s.phone_intl ? row("WhatsApp", s.phone, "https://wa.me/" + s.phone_intl) : null,
      row(t("address2"), s.address), row(t("hours"), s.hours),
      s.delivery && s.delivery[L] ? h("p", {}, h("b", { text: t("deliveryInfo") + ": " }), s.delivery[L]) : null,
      s.payment && s.payment[L] ? h("p", {}, h("b", { text: t("payInfo") + ": " }), s.payment[L]) : null,
      s.warranty && s.warranty[L] ? h("p", {}, h("b", { text: t("warranty") + ": " }), s.warranty[L]) : null));
  }
  // ---------------------------------------------------------------- профиль
  async function viewProfile(root) {
    root.appendChild(h("div", { class: "sec" }, h("h2", { text: t("profile") })));
    if (!S.me && !window.MS_STATIC) {
      root.appendChild(h("div", { class: "empty" }, h("p", { text: t("welcome") }), h("button", { class: "btn", onclick: () => openAuth("login"), text: t("login") + " / " + t("register") })));
      return;
    }
    if (S.me) root.appendChild(h("div", { class: "ord" }, h("div", { class: "hd" }, h("span", { text: t("hello") + (S.me.name ? ", " + S.me.name : "") }), h("span", { text: S.me.email || S.me.phone_pretty || S.me.phone })),
      h("p", {}, h("button", { class: "btn ghost sm", text: t("logout"), onclick: async () => { try { await api("POST", "/api/auth/logout"); } catch (e) { /* ничего */ } S.me = null; render(); renderTop(); } }))));
    root.appendChild(h("div", { class: "sec" }, h("h2", { text: t("orders") })));
    const box = h("div", {}, h("div", { class: "empty", text: t("loading") })); root.appendChild(box);
    try {
      const { orders } = await api("GET", "/api/my/orders"); clear(box);
      if (!orders.length) { box.appendChild(h("div", { class: "empty", text: t("noOrders") })); return; }
      orders.forEach(o => box.appendChild(h("div", { class: "ord" },
        h("div", { class: "hd" }, h("span", { text: "№ " + o.number }), h("span", { class: "st " + o.status, text: (T[S.lang].status || T.ru.status)[o.status] || o.status })),
        h("div", { class: "rate", text: new Date(o.created_at * 1000).toLocaleString(S.lang === "tg" ? "tg" : "ru-RU") }),
        h("ul", { style: "margin:.4rem 0;padding-left:1.1rem" }, o.items.map(i => h("li", { text: i.name + " × " + i.qty }))),
        h("div", { class: "sumrow total" }, h("span", { text: t("total") }), h("span", { text: money(o.total) })),
        h("button", { class: "btn ghost sm", text: t("repeat"), onclick: async () => { try { await ensureProducts(o.items.map(i => i.product_id)); } catch (e) { toast(e.message || t("error")); return; } o.items.forEach(i => { const p = S.byId.get(i.product_id); if (p && p.stock > 0) setQty(p.id, Math.min(p.stock, (S.cart.get(p.id) || 0) + i.qty)); }); openCart(); } }))));
    } catch (e) { clear(box).appendChild(h("div", { class: "msg err", text: e.message })); }
  }

  function renderMain() { const m = clear($("#main")); if (S.view === "shop") viewShop(m); else if (S.view === "favs") viewFavs(m); else if (S.view === "contacts") viewContacts(m); else viewProfile(m); }
  function renderFoot() {
    const f = clear($("#foot")), s = S.settings;
    f.appendChild(h("div", {}, h("b", { text: s.shop_name || "MironShop" }), h("div", { text: s.address || "" })));
    f.appendChild(h("div", {}, s.phone ? h("a", { href: "tel:" + s.phone.replace(/[^\d+]/g, ""), text: s.phone }) : null, h("div", { text: s.hours || "" })));
    f.appendChild(h("div", {}, h("button", { class: "btn ghost sm", text: t("replay"), onclick: () => { LS.set("ms_intro", ""); Intro.start(); } })));
    if (s.bot_enabled && s.ai_enabled && s.bot_username) {
      const old = $(".ai-fab"); if (old) old.remove();
      document.body.appendChild(h("a", { class: "ai-fab", href: "https://t.me/" + s.bot_username, target: "_blank", rel: "noopener" }, icon("spark"), t("aiHelper")));
    }
  }
  function render() {
    renderMain(); markTabs();
    const a = $("#announce"); const msg = S.settings.announcement;
    a.hidden = !msg; if (msg) a.textContent = msg;
  }
  function renderAll() { applyLook(); renderTop(); render(); renderFoot(); }

  // ---------------------------------------------------------------- окна
  function openModal(content, narrow) {
    const m = clear($("#modal"));
    const close = closeModal;
    m.appendChild(h("div", { class: "sheet" + (narrow ? " narrow" : ""), role: "dialog", "aria-modal": "true" }, h("button", { class: "sx", "aria-label": t("close"), onclick: close, text: "×" }), h("div", { class: "sbody" }, content)));
    m.onclick = e => { if (e.target === m) close(); };
    m.hidden = false; document.body.style.overflow = "hidden";
    const first = m.querySelector("input,select,textarea,button:not(.sx)"); if (first && narrow) first.focus({ preventScroll: true });
  }
  function closeModal() { const m = $("#modal"); m.hidden = true; clear(m); if ($("#drawer").hidden) document.body.style.overflow = ""; }
  document.addEventListener("keydown", e => { if (e.key === "Escape") { if (!$("#modal").hidden) closeModal(); else if (!$("#drawer").hidden) closeCart(); } });

  async function openProduct(id) {
    const p = S.byId.get(id); if (!p) return; track("product", id);
    const specs = Object.entries(p.specs || {});
    const revBox = h("div", {}, h("div", { class: "rate", text: t("loading") }));
    openModal(h("div", {},
      h("div", { class: "pdet" },
        h("div", { class: "pic", style: "cursor:default" }, picture(p, true)),
        h("div", {},
          h("h2", { text: p.name }), p.brand ? h("div", { class: "rate", text: p.brand }) : null,
          h("div", { class: "price", style: "margin:.4rem 0" }, h("b", { style: "font-size:1.5rem", class: discountPct(p) ? "sale" : "", text: money(p.price) }), p.old_price && p.old_price > p.price ? h("s", { text: money(p.old_price) }) : null),
          stockLabel(p),
          h("div", { id: "pmAdd", "data-id": p.id, style: "margin:.8rem 0" }, addControl(p)),
          h("div", { style: "display:flex;gap:.5rem;flex-wrap:wrap" },
            h("button", { class: "btn ghost sm", text: "♥ " + t("fav"), onclick: () => { toggleFav(p.id); toast(S.favs.has(p.id) ? "♥" : "♡"); } }),
            h("button", { class: "btn ghost sm", text: t("share"), onclick: () => share(p) })),
          p.description ? h("div", {}, h("h3", { text: t("description") }), h("p", { text: p.description, style: "white-space:pre-line" })) : null,
          specs.length ? h("div", {}, h("h3", { text: t("specs") }), h("table", { class: "specs" }, specs.map(([k, v]) => h("tr", {}, h("td", { text: k }), h("td", { text: String(v) }))))) : null)),
      h("h3", { text: t("reviews") }), revBox));
    try {
      const { reviews } = await api("GET", "/api/products/" + id + "/reviews"); clear(revBox);
      if (!reviews.length) revBox.appendChild(h("div", { class: "rate", text: t("noReviews") }));
      reviews.forEach(r => revBox.appendChild(h("div", { class: "ord" }, h("b", { text: r.author + "  " + "★".repeat(r.rating) }), h("div", { text: r.text }))));
      if (S.me) {
        const sel = h("select", {}, [5, 4, 3, 2, 1].map(n => h("option", { value: n }, "★".repeat(n)))), ta = h("textarea", { rows: "2", maxlength: "600" }), msg = h("div");
        revBox.appendChild(h("div", { class: "ord" }, h("label", { class: "field" }, h("span", { text: t("rating") }), sel), h("label", { class: "field" }, h("span", { text: t("writeReview") }), ta),
          h("button", { class: "btn sm", text: t("send2"), onclick: async () => { try { await api("POST", "/api/products/" + id + "/reviews", { rating: Number(sel.value), text: ta.value }); closeModal(); openProduct(id); } catch (e) { clear(msg).appendChild(h("div", { class: "msg err", text: e.message })); } } }), msg));
      }
    } catch (e) { clear(revBox); }
  }
  async function share(p) {
    const url = location.href.split("#")[0], text = p.name + " — " + money(p.price);
    if (navigator.share) { try { await navigator.share({ title: p.name, text, url }); return; } catch (e) { /* отмена */ } }
    try { await navigator.clipboard.writeText(text + " " + url); toast(t("copied")); } catch (e) { toast(text); }
  }

  function openLook() {
    const seg = (name, opts, val, on) => h("div", { class: "seg" }, opts.map(([v, l]) => { const i = h("input", { type: "radio", name, value: v, checked: v === val }); i.addEventListener("change", () => on(v)); return h("label", {}, i, l); }));
    openModal(h("div", {}, h("h2", { text: t("view") }),
      h("div", { class: "opt" }, h("span", { text: t("theme") }), seg("th", [["light", t("light")], ["dark", t("dark")], ["emerald", t("emerald")]], S.theme, v => { S.theme = v; LS.set("ms_theme", v); applyLook(); })),
      h("div", { class: "opt" }, h("span", { text: t("fontSize") }), seg("fs", [["sm", t("small")], ["md", t("mid")], ["lg", t("large")]], S.fs, v => { S.fs = v; LS.set("ms_fs", v); applyLook(); })),
      h("div", { class: "opt" }, h("span", { text: t("lang") }), seg("lg", [["ru", "Русский"], ["tg", "Тоҷикӣ"]], S.lang, v => { S.lang = v; LS.set("ms_lang", v); closeModal(); renderAll(); }))), true);
  }

  // ---------------------------------------------------------------- корзина и заказ
  function openCart() { drawCart(); }
  function closeCart() { const d = $("#drawer"); d.hidden = true; clear(d); if ($("#modal").hidden) document.body.style.overflow = ""; }
  function drawCart() {
    const d = clear($("#drawer")), items = cartItems().filter(i => S.byId.has(i.id));
    const body = h("div", { class: "pbody" });
    if (!items.length) body.appendChild(h("div", { class: "empty" }, h("p", { style: "font-weight:700", text: t("emptyCart") }), h("p", { text: t("emptyCartHint") }), h("button", { class: "btn", text: t("toCatalog"), onclick: () => { closeCart(); go("shop"); } })));
    items.forEach(i => {
      const p = S.byId.get(i.id);
      body.appendChild(h("div", { class: "line" }, h("div", { class: "th" }, picture(p)),
        h("div", {}, h("div", { class: "nm", text: p.name }), h("div", { class: "rate", text: money(p.price) + " × " + i.qty }), h("button", { class: "rm", text: t("remove"), onclick: () => { setQty(p.id, 0); drawCart(); } })),
        h("div", {}, h("div", { class: "step" }, h("button", { onclick: () => { setQty(p.id, i.qty - 1); drawCart(); }, text: "−", "aria-label": "−" }), h("span", { text: String(i.qty) }), h("button", { onclick: () => { setQty(p.id, i.qty + 1); drawCart(); }, text: "+", "aria-label": "+" })),
          h("div", { style: "text-align:right;font-weight:700;margin-top:.2rem", text: money(p.price * i.qty) }))));
    });
    d.appendChild(h("div", { class: "panel" }, h("div", { class: "phead" }, h("h3", { text: t("cart") + (items.length ? " (" + cartCount() + ")" : "") }), h("button", { class: "ibtn", onclick: closeCart, text: "×", "aria-label": t("close") })), body,
      items.length ? h("div", { class: "pfoot" }, h("div", { class: "sumrow total" }, h("span", { text: t("total") }), h("span", { text: money(cartSum()) })), h("button", { class: "btn big", style: "width:100%", text: t("checkout"), onclick: openCheckout })) : null));
    d.hidden = false; document.body.style.overflow = "hidden"; d.onclick = e => { if (e.target === d) closeCart(); };
  }
  function openCheckout() {
    if (!S.me && S.settings.guest_checkout === false) { closeCart(); toast(t("guestOff")); openAuth("login"); return; }
    const f = {
      name: h("input", { value: S.me ? S.me.name : "", autocomplete: "name", maxlength: "80" }),
      phone: h("input", { value: S.me ? S.me.phone : "", type: "tel", inputmode: "tel", autocomplete: "tel", placeholder: "+992 9XX XX XX XX" }),
      address: h("input", { maxlength: "200", autocomplete: "street-address" }), note: h("textarea", { rows: "2", maxlength: "400" }), promo: h("input", { maxlength: "30", autocapitalize: "characters" }),
    };
    let delivery = "pickup", promoInfo = null;
    const msg = h("div"), sum = h("div"), addrField = h("label", { class: "field", hidden: true }, h("span", { text: t("address") }), f.address);
    const drawSum = () => { clear(sum).appendChild(h("div", {}, h("div", { class: "sumrow" }, h("span", { text: t("subtotal") }), h("span", { text: money(cartSum()) })),
      promoInfo ? h("div", { class: "sumrow" }, h("span", { text: t("discount") + " (" + promoInfo.code + ")" }), h("span", { text: "−" + money(promoInfo.discount) })) : null,
      h("div", { class: "sumrow total" }, h("span", { text: t("total") }), h("span", { text: money(promoInfo ? promoInfo.total : cartSum()) })))); };
    drawSum();
    const radio = (v, label) => { const i = h("input", { type: "radio", name: "dl", value: v, checked: v === delivery }); i.addEventListener("change", () => { delivery = v; addrField.hidden = v !== "delivery"; }); return h("label", {}, i, label); };
    const send = h("button", { class: "btn big", style: "width:100%", text: t("send") });
    send.addEventListener("click", async () => {
      clear(msg); send.disabled = true;
      try {
        const { order } = await api("POST", "/api/orders", { name: f.name.value, phone: f.phone.value, delivery, address: f.address.value, note: f.note.value, promo: f.promo.value.trim(), items: cartItems() });
        S.cart.clear(); persist(); refreshBadges(); closeCart(); showOrderOk(order);
        try { const b = await api("GET", "/api/bootstrap"); mergeBootstrap(b, true); renderMain(); } catch (e) { /* остатки обновятся позже */ }
      } catch (e) { msg.appendChild(h("div", { class: "msg err", text: e.message })); send.disabled = false; }
    });
    const applyBtn = h("button", { class: "btn ghost sm", text: t("apply"), type: "button", onclick: async () => {
      clear(msg); if (!f.promo.value.trim()) { promoInfo = null; drawSum(); return; }
      try { promoInfo = await api("POST", "/api/promo/check", { code: f.promo.value.trim(), items: cartItems() }); } catch (e) { promoInfo = null; msg.appendChild(h("div", { class: "msg err", text: e.message })); }
      drawSum();
    } });
    track("checkout");
    openModal(h("div", {}, h("h2", { text: t("checkout") }),
      h("label", { class: "field" }, h("span", { text: t("name") }), f.name), h("label", { class: "field" }, h("span", { text: t("phone") }), f.phone),
      h("div", { class: "field" }, h("span", { text: t("delivery") }), h("div", { class: "seg" }, radio("pickup", t("pickup")), radio("delivery", t("deliv")))), addrField,
      h("label", { class: "field" }, h("span", { text: t("note") }), f.note),
      window.MS_STATIC ? null : h("div", { class: "field" }, h("span", { text: t("promo") }), h("div", { style: "display:flex;gap:.5rem" }, f.promo, applyBtn)),
      sum, msg, send), true);
  }
  function showOrderOk(o) {
    const phone = S.settings.phone_intl;
    const text = o.wa_text || ("Заказ " + o.number + "\n" + o.items.map(i => i.name + " × " + i.qty).join("\n") + "\nИтого: " + money(o.total));
    openModal(h("div", { class: "ok-big" }, h("div", { class: "circle", text: "✓" }), h("h2", { text: t("orderOk") }), h("p", {}, t("orderNo") + ": ", h("b", { text: o.number })), h("p", { text: window.MS_STATIC ? "Заказ ещё НЕ отправлен магазину. Нажмите зелёную кнопку — откроется WhatsApp с готовым сообщением, останется нажать «Отправить»." : t("weCall") }),
      phone ? h("a", { class: "btn", href: "https://wa.me/" + phone + "?text=" + encodeURIComponent(text), target: "_blank", rel: "noopener", text: window.MS_STATIC ? "Отправить заказ в WhatsApp" : t("toWa") }) : null,
      h("p", {}, h("button", { class: "btn ghost", text: t("toCatalog"), onclick: closeModal }))), true);
  }

  // ---------------------------------------------------------------- вход / регистрация (код приходит на почту)
  function openAuth(mode) {
    const box = h("div");
    const draw = m => {
      clear(box);
      const tabs = h("div", { class: "tabs" }, h("button", { class: m === "login" ? "on" : "", text: t("login"), onclick: () => draw("login") }), h("button", { class: m === "register" ? "on" : "", text: t("register"), onclick: () => draw("register") }));
      box.appendChild(tabs);
      if (m === "login") loginForm(box, draw); else if (m === "register") regForm(box); else resetForm(box, draw);
    };
    draw(mode || "login"); openModal(box, true);
  }
  function afterAuth(d) {
    S.me = d.me; if (d.favorites) d.favorites.forEach(id => S.favs.add(id));
    if (d.cart) d.cart.forEach(i => { if (!S.cart.has(i.id)) S.cart.set(i.id, i.qty); });
    closeModal(); toast(t("welcome") + (d.me.name ? ", " + d.me.name : ""));
    ensureProducts(Array.from(S.favs).concat(Array.from(S.cart.keys()))).catch(() => {}).then(() => { pruneLocal(); persist(); renderTop(); render(); });
  }
  function emailInput() { return h("input", { type: "email", inputmode: "email", autocomplete: "email", autocapitalize: "none", spellcheck: "false", maxlength: "120", placeholder: "name@example.com" }); }
  function authError(e) { return e.status === 503 ? t("mailOff") : e.message; }
  function loginForm(box, draw) {
    const ident = h("input", { autocomplete: "username", autocapitalize: "none", spellcheck: "false", placeholder: "name@example.com" }), pass = h("input", { type: "password", autocomplete: "current-password" }), rem = h("input", { type: "checkbox", checked: true }), msg = h("div");
    const btn = h("button", { class: "btn big", style: "width:100%", text: t("login") });
    btn.addEventListener("click", async () => {
      clear(msg); btn.disabled = true;
      const v = ident.value.trim(), body = { password: pass.value, remember: rem.checked };
      if (v.indexOf("@") >= 0) body.email = v; else body.phone = v; // старые покупатели могут войти по телефону
      try { afterAuth(await api("POST", "/api/auth/login", body)); } catch (e) { msg.appendChild(h("div", { class: "msg err", text: e.message })); btn.disabled = false; }
    });
    box.append(h("label", { class: "field" }, h("span", { text: t("loginId") }), ident), h("label", { class: "field" }, h("span", { text: t("password") }), pass), h("label", { style: "display:flex;gap:.4rem;align-items:center" }, rem, t("remember")), msg, btn,
      h("p", {}, h("button", { class: "btn ghost sm", text: t("forgot"), onclick: () => { clear(box); resetForm(box, draw); } })));
  }
  function regForm(box) {
    const email = emailInput(), msg = h("div");
    const btn = h("button", { class: "btn big", style: "width:100%", text: t("sendCode") });
    btn.addEventListener("click", async () => { clear(msg); btn.disabled = true; try { verifyStep(box, await api("POST", "/api/auth/register/start", { email: email.value.trim() })); } catch (e) { msg.appendChild(h("div", { class: "msg err", text: authError(e) })); btn.disabled = false; } });
    box.append(h("label", { class: "field" }, h("span", { text: t("emailLabel") }), email), msg, btn);
  }
  function resetForm(box, draw) {
    const email = emailInput(), msg = h("div");
    const btn = h("button", { class: "btn big", style: "width:100%", text: t("sendCode") });
    btn.addEventListener("click", async () => { clear(msg); btn.disabled = true; try { verifyStep(box, await api("POST", "/api/auth/reset/start", { email: email.value.trim() })); } catch (e) { msg.appendChild(h("div", { class: "msg err", text: authError(e) })); btn.disabled = false; } });
    box.append(h("h3", { text: t("resetPass") }), h("label", { class: "field" }, h("span", { text: t("emailLabel") }), email), msg, btn, h("p", {}, h("button", { class: "btn ghost sm", text: t("back"), onclick: () => draw("login") })));
  }
  function verifyStep(box, start) {
    clear(box);
    const token = start.token, msg = h("div");
    const code = h("input", { inputmode: "numeric", maxlength: "6", autocomplete: "one-time-code", placeholder: "••••••", style: "letter-spacing:.4em;text-align:center;font-size:1.4rem" });
    const ok = h("button", { class: "btn big", style: "width:100%", text: t("confirm") });
    const again = h("button", { class: "btn ghost sm", type: "button", text: t("resendCode") });
    let wait = 0, timer = null;
    const tick = () => { again.disabled = wait > 0; again.textContent = wait > 0 ? t("resendCode") + " (" + wait + ")" : t("resendCode"); };
    const cooldown = () => { wait = 45; tick(); clearInterval(timer); timer = setInterval(() => { wait--; tick(); if (wait <= 0) clearInterval(timer); }, 1000); };
    again.addEventListener("click", async () => {
      clear(msg);
      try { await api("POST", "/api/auth/resend", { token }); msg.appendChild(h("div", { class: "msg ok", text: t("codeResent") })); cooldown(); } catch (e) { msg.appendChild(h("div", { class: "msg err", text: e.message })); }
    });
    box.append(h("p", { class: "msg info", text: t("codeSentTo") + " " + (start.email || "") + ". " + t("checkSpam") }),
      h("label", { class: "field" }, h("span", { text: t("codeLabel") }), code), msg, ok, h("p", {}, again));
    cooldown(); code.focus();
    ok.addEventListener("click", async () => {
      clear(msg); ok.disabled = true;
      try { await api("POST", "/api/auth/verify", { token, code: code.value.trim() }); clearInterval(timer); passStep(box, token); } catch (e) { msg.appendChild(h("div", { class: "msg err", text: e.message })); ok.disabled = false; }
    });
  }
  function passStep(box, token) {
    clear(box);
    const pass = h("input", { type: "password", autocomplete: "new-password" }), msg = h("div"), btn = h("button", { class: "btn big", style: "width:100%", text: t("save") });
    btn.addEventListener("click", async () => { clear(msg); btn.disabled = true; try { afterAuth(await api("POST", "/api/auth/finish", { token, password: pass.value })); } catch (e) { msg.appendChild(h("div", { class: "msg err", text: e.message })); btn.disabled = false; } });
    box.append(h("label", { class: "field" }, h("span", { text: t("newPass") }), pass), msg, btn);
  }

  // ---------------------------------------------------------------- данные и запуск
  function mergeBootstrap(b, keepLocal) {
    S.settings = b.settings || {}; S.cats = b.categories || []; S.home = b.home || {};
    ["popular", "news", "sale"].forEach(k => remember(S.home[k]));
    if (!keepLocal) { S.me = b.me || null; }
    S.cart.forEach((q, id) => { const p = S.byId.get(id); if (p) { if (p.stock <= 0) S.cart.delete(id); else if (q > p.stock) S.cart.set(id, p.stock); } });
  }
  async function boot() {
    applyLook(); Intro.wire();
    const first = !LS.get("ms_intro", "");
    if (first) Intro.start(); else { $("#app").hidden = false; }
    const main = $("#main"); for (let i = 0; i < 6; i++) main.appendChild(h("div", { class: "skel" }));
    try {
      const b = await api("GET", "/api/bootstrap");
      mergeBootstrap(b); loadLocal();
      if (S.me) { (b.favorites || []).forEach(id => S.favs.add(id)); (b.cart || []).forEach(i => { if (!S.cart.has(i.id)) S.cart.set(i.id, i.qty); }); }
      try { await ensureProducts(Array.from(S.favs).concat(Array.from(S.cart.keys()))); pruneLocal(); } catch (e) { /* карточки корзины подгрузятся позже */ }
      persist(); renderAll(); track("visit");
    } catch (e) {
      clear(main).appendChild(h("div", { class: "empty" }, h("p", { text: e.message || t("error") }), h("button", { class: "btn", text: t("retry"), onclick: () => location.reload() })));
    }
    if ("serviceWorker" in navigator) navigator.serviceWorker.register(window.MS_STATIC ? "sw.js" : "/sw.js").catch(() => {});
  }
  boot();
})();
