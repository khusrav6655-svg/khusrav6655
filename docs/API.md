# MironShop — договорённости между частями

Сервер: Flask (`app.py`), база SQLite (`db.py`), логика (`services.py`), Telegram (`tg.py`).
Запуск для проверки: `RATE_LIMIT=0 python run.py` (порт 4444) либо `app.get_app().test_client()`.
Демо-данные: `python manage.py demo`; владелец: `python manage.py admin` (в тестах: `manage.make_admin("owner","strongpass1")`).

## Правила для любого фронтенда
* Только свои файлы: **никакого inline-JS**, никаких внешних адресов (CDN, шрифты, картинки). Политика CSP:
  `default-src 'self'; img-src 'self' data: https:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'`.
* Любой запрос POST/PUT/DELETE обязан иметь заголовок `X-Requested-With: fetch`, иначе 403.
* Ответы JSON; ошибки: `{"error":"код","message":"текст по-русски"}` + HTTP-статус (400/401/403/404/409/429/503).
* Данные из API вставлять только через `textContent`/`setAttribute`, никогда через `innerHTML` (защита от XSS).
* Деньги: числа (сомони). Форматировать на клиенте. Количества — целые.
* Файлы отдаются: `/` → `static/index.html`, `/admin` → `static/admin.html`, `/sw.js`, `/manifest.webmanifest`
  (из `static/`), `/static/<путь>` (из `static/`), `/uploads/<имя>` (фото товаров).

## Витрина (без входа)
* `GET /api/bootstrap` → `{settings, categories, products, me, favorites, cart}`
  * `settings`: `shop_name, phone, phone_intl (цифры для wa.me), address, hours, announcement,
    delivery{ru,tg}, payment{ru,tg}, warranty{ru,tg}, currency{ru,tg}, guest_checkout(bool), bot_enabled, bot_username, ai_enabled`
  * `categories`: `[{id,name_ru,name_tg,color,sort}]`
  * `products` (только видимые): `{id,name,price,old_price|null,category_id|null,description,specs{ключ:значение},stock,unit,brand,tag,image("" или URL),created_at,sold,rating|null,reviews}`
  * `me`: `null` или `{id,name,phone,phone_pretty,telegram}`; `favorites`: `[id]`; `cart`: `[{id,qty}]` (серверная корзина вошедшего)
* `GET /api/products/<id>/reviews` → `{reviews:[{author,rating,text,created_at}]}`
* `POST /api/promo/check` `{code, items:[{id,qty}]}` → `{code,subtotal,discount,total}` или 400 `bad_promo`
* `POST /api/orders` `{name,phone,delivery:"pickup"|"delivery",address,note,promo,items:[{id,qty}]}` → 201 `{order}`
  * вошедшему имя/телефон можно не передавать; цены считает сервер; 401 `login_required` если гостевые заказы выключены;
    409 `no_stock`/`gone` (в `message` текст для показа); 400 `bad_name|bad_phone|bad_address|empty_cart|bad_promo`
  * `order`: `{id,number,name,phone,delivery,address,note,subtotal,discount,promo_code,total,status,source,created_at,items:[{product_id,name,price,qty,unit}]}`

## Аккаунт покупателя (подтверждение через Telegram-бота)
Регистрация: 1) `POST /api/auth/register/start {name,phone}` → `{token,bot_username,bot_url}` (503 `bot_off` если бот не настроен; 409 `exists`).
2) Пользователь открывает `bot_url` в Telegram, бот просит поделиться контактом, проверяет номер и присылает 6-значный код.
3) Сайт опрашивает `GET /api/auth/status?token=` → `{expired, bound, code_sent, verified, kind}` (раз в 2 с).
4) `POST /api/auth/verify {token,code}` → `{ok}` (400 `wrong_code`, 410 `code_expired`, 429 `too_many`).
5) `POST /api/auth/finish {token,password}` (≥6 символов) → `{me,favorites,cart}` и вход выполнен (кука-сессия на 30 дней).
Восстановление пароля: `POST /api/auth/reset/start {phone}` → то же самое (token/bot_url), далее шаги 3–5.
Вход: `POST /api/auth/login {phone,password,remember}` → `{me,favorites,cart}`; выход: `POST /api/auth/logout`.
Для вошедшего: `GET /api/my/orders` → `{orders:[order]}`; `PUT /api/my/cart {items}`; `PUT /api/my/favorites {ids}` → `{ids}`;
`POST /api/my/profile {name}` → `{me}`; `POST /api/products/<id>/reviews {rating 1..5,text}`.
Статусы заказов: `new, confirmed, processing, completed, cancelled` (по-русски: Новый, Подтверждён, Собирается, Выполнен, Отменён).

## Админ-панель (`/admin/api/*`, нужен вход владельца, сессионная кука; иначе 401 `admin_required`)
* `POST /admin/api/login {username,password}`; `POST /admin/api/logout`; `GET /admin/api/me` → `{admin:null|имя}`;
  `POST /admin/api/password {old,new}` (new ≥ 8 символов)
* Товары: `GET /admin/api/products` → `{products (включая скрытые), categories}`; `POST /admin/api/products` (201 `{product}`);
  `PUT /admin/api/products/<id>` (любые поля частично) → `{product}`; `DELETE /admin/api/products/<id>`.
  Поля: `name,price,old_price,category_id,description,specs("Ток: 16 А; Тип: C" или объект),stock,unit,brand,tag,image,hidden`.
* Фото: `POST /admin/api/upload` (multipart, поле `file`) → 201 `{url:"/uploads/….jpg"}` → вписать в `image`.
* Категории: `POST/PUT/DELETE /admin/api/categories[/id]` (`name_ru,name_tg,color "#rrggbb",sort`) → `{categories}`
* Заказы: `GET /admin/api/orders?status=&q=&limit=&offset=` → `{orders,total,statuses}`; `PUT /admin/api/orders/<id>/status {status}` → `{order}`
  (отмена возвращает товар на склад; из «Отменён» вернуть нельзя — 409).
* Покупатели: `GET /admin/api/customers` → `{customers:[{id,name,phone,phone_pretty,created_at,last_login,tg,orders,spent}]}`
* Статистика: `GET /admin/api/stats?days=30` → `{days,orders,revenue,avg,new_orders,customers,products,series:[{date,orders,revenue}],top:[{name,qty,revenue}],low_stock:[{id,name,stock,unit}]}`
* Акции: `GET /admin/api/promos`, `POST`, `PUT /<id>`, `DELETE /<id>` → `{promos}`; поля `code,kind("percent"|"amount"),value,min_total,max_uses,expires_at(unix|пусто),active`.
  Скидки на товары — поле `old_price` у товара.
* Отзывы: `GET /admin/api/reviews`, `DELETE /admin/api/reviews/<id>`.
* Настройки: `GET/PUT /admin/api/settings` → `{settings{shop_name,phone,whatsapp,address,hours,announcement,delivery_ru/tg,payment_ru/tg,warranty_ru/tg,guest_checkout,currency_ru/tg}, system{bot_enabled,bot_username,ai_enabled,owner_paired,ai_model}}`
* Telegram владельца: `POST /admin/api/owner-pair` → `{url,expires_in}` (одноразовая ссылка для привязки), `POST /admin/api/owner-unpair`,
  `POST /admin/api/test-telegram`.

## Бот (`bot.py`) — используется сервисами из `services.py`
Привязка и коды: `pending_get/bind/issue_code`, `norm_phone`, `owner_pair_consume`, `create_order(source="telegram")`, `search_products`,
`notify_owner`, `settings`, `list_products`, `get_product`. Параметры из `.env`: `TELEGRAM_BOT_TOKEN`, `ANTHROPIC_API_KEY`, `AI_MODEL`,
`TELEGRAM_API_BASE`, `ANTHROPIC_API_BASE` (для тестов). Интерфейс для запуска: `bot.run_forever(stop_event=None)`; `bot.handle_update(update)`.
Имитации для тестов: `tests/fake_servers.py` (`FakeTelegram`, `FakeAnthropic`), окружение: `tests/helpers.py` (`fresh_env`).
