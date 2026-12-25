import asyncio
import sqlite3
import secrets
from html import escape
import logging
logging.basicConfig(level=logging.INFO)

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           Message, BotCommand, KeyboardButton, ReplyKeyboardMarkup)

# ===== ВПИШИТЕ СВОИ ДАННЫЕ =====
TOKEN = "9093198938:AAG-O6RPxjCuTd1PEZpXBYPQUxLVN4u-oVg"
ADMIN_ID = 8777348881             # ваш Telegram ID
PHONE = "+7 900 000-00-00"        # номер для перевода
BANK = "Сбербанк, Иван И."        # банк и получатель
# ===============================

db = sqlite3.connect("shop_rub.db")
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS offers(
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, description TEXT,
    price INTEGER, after_text TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT,
    title TEXT, price INTEGER, after_text TEXT, nick TEXT, status TEXT DEFAULT 'new');
""")
# добавляет новые колонки в уже существующую базу
for table, column in (("offers", "need_pass"), ("orders", "need_pass"), ("orders", "creds_msg")):
    try:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass  # колонка уже есть

db.execute("""CREATE TABLE IF NOT EXISTS promos(
    code TEXT PRIMARY KEY, percent INTEGER, offer_id INTEGER, uses INTEGER)""")
for column in ("offer_id INTEGER DEFAULT 0", "promo TEXT"):
    try:
        db.execute(f"ALTER TABLE orders ADD COLUMN {column}")
    except sqlite3.OperationalError:
        pass

dp = Dispatcher()
is_admin = F.from_user.id == ADMIN_ID


class NewOffer(StatesGroup):
    title = State()
    description = State()
    price = State()
    after_text = State()
    need_pass = State()


class Promo(StatesGroup):
    code = State()


class NewPromo(StatesGroup):
    code = State()
    percent = State()
    offer = State()
    uses = State()


class Chat(StatesGroup):
    text = State()


class Creds(StatesGroup):
    login = State()
    password = State()


class Buy(StatesGroup):
    nick = State()


class Support(StatesGroup):
    text = State()


CATALOG, MY, HELP = "🛍 Каталог", "📦 Мои заказы", "💬 Поддержка"
ADD, OFFERS, ORDERS = "➕ Новое предложение", "🗂 Мои предложения", "📋 Заказы"
CANCEL = "❌ Отмена"
PROMOS = "🎟 Промокоды"
STATUS = {"draft": "📝 не оформлен", "new": "💳 ждёт оплаты", "check": "🔎 проверка оплаты", "paid": "⏳ выполняется",
          "sent": "📬 ждёт подтверждения получения", "done": "✅ завершён",
          "cancelled": "❌ отменён", "problem": "⚠️ спор"}


def keyboard(*rows):
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in r] for r in rows],
                               resize_keyboard=True)


def main_menu(user_id):
    rows = [[CATALOG], [MY, HELP]]
    if user_id == ADMIN_ID:
        rows += [[ADD], [OFFERS, ORDERS], [PROMOS]]
    return keyboard(*rows)


cancel_menu = keyboard([CANCEL])


def inline(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in r] for r in rows])


def query(sql, *args):
    with db:
        return db.execute(sql, args).fetchall()


def get_offer(offer_id):
    rows = query("SELECT * FROM offers WHERE id=? AND active=1", offer_id)
    return rows[0] if rows else None


# ---------- Главное меню ----------
@dp.message(CommandStart())
async def start(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Привет! Выберите нужный раздел в меню 👇\n\n"
                   "1. Откройте каталог\n2. Выберите товар и напишите свой ник\n"
                   "3. Переведите деньги и пришлите чек", reply_markup=main_menu(m.from_user.id))


@dp.message(Command("cancel"))
@dp.message(F.text == CANCEL)
async def cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Отменено.", reply_markup=main_menu(m.from_user.id))


@dp.message(F.text == CATALOG)
async def catalog(m: Message, state: FSMContext):
    await state.clear()
    offers = query("SELECT * FROM offers WHERE active=1")
    if not offers:
        return await m.answer("Пока нет предложений. Загляните позже.")
    await m.answer("Выберите предложение:", reply_markup=inline(
        *[[(f"{o['title']} — {o['price']} ₽", f"show:{o['id']}")] for o in offers]))


@dp.message(F.text == MY)
async def my_orders(m: Message, state: FSMContext):
    await state.clear()
    rows = query("SELECT * FROM orders WHERE user_id=? AND status!='draft' ORDER BY id DESC LIMIT 10", m.from_user.id)
    text = "\n".join(f"№{r['id']} {r['title']} — {STATUS[r['status']]}" for r in rows)
    await m.answer(text or "У вас пока нет заказов.")


@dp.message(Command("paysupport"))
@dp.message(F.text == HELP)
async def support(m: Message, state: FSMContext):
    await state.set_state(Support.text)
    await m.answer("Напишите ваш вопрос одним сообщением:", reply_markup=cancel_menu)


@dp.message(F.text == ADD, is_admin)
async def add(m: Message, state: FSMContext):
    await state.clear()
    await state.set_state(NewOffer.title)
    await m.answer("Шаг 1 из 5. Название (до 32 символов):", reply_markup=cancel_menu)


@dp.message(F.text == OFFERS, is_admin)
async def my_offers(m: Message, state: FSMContext):
    await state.clear()
    offers = query("SELECT * FROM offers WHERE active=1")
    if not offers:
        return await m.answer("Предложений нет. Нажмите «➕ Новое предложение».")
    for o in offers:
        await m.answer(f"{o['title']} — {o['price']} ₽\n\n{o['description']}\n\n"
                       f"Пароль: {'нужен' if o['need_pass'] else 'не нужен'}\n\n"
                       f"После оплаты:\n{o['after_text']}"[:4000],
                       reply_markup=inline([("🗑 Удалить", f"del:{o['id']}")]))


def order_text(r):
    return (f"Заказ №{r['id']}: {r['title']}, {r['price']} ₽\nНик: {r['nick']}\n"
            f"@{r['username']} (id {r['user_id']})\n{STATUS[r['status']]}")


def admin_buttons(r):
    i = r["id"]
    rows = []
    if r["status"] == "check":
        rows.append([("✅ Деньги пришли", f"o:ok:{i}"), ("❌ Не пришли", f"o:no:{i}")])
    if r["status"] in ("paid", "problem"):
        rows.append([("📬 Заказ выполнен", f"o:sent:{i}")])
        if r["need_pass"]:
            rows.append([("🔁 Запросить данные заново", f"again:{i}")])
    rows.append([("💬 Написать покупателю", f"chat:{r['user_id']}")])
    return inline(*rows)


@dp.message(F.text == ORDERS, is_admin)
async def orders(m: Message, state: FSMContext):
    await state.clear()
    rows = query("SELECT * FROM orders WHERE status IN ('check','paid','sent','problem') "
                 "ORDER BY id LIMIT 20")
    if not rows:
        return await m.answer("Активных заказов нет.")
    for r in rows:
        await m.answer(order_text(r), reply_markup=admin_buttons(r))


def reply_button(peer_id):
    return inline([("✍️ Ответить", f"chat:{peer_id}")])


async def relay(bot: Bot, m: Message, peer_id):
    who = "Продавец" if m.from_user.id == ADMIN_ID else f"@{m.from_user.username} (id {m.from_user.id})"
    await bot.send_message(peer_id, f"💬 {who}:")
    await m.copy_to(peer_id, reply_markup=reply_button(m.from_user.id))


@dp.message(Support.text)
@dp.message(Chat.text)
async def chat_send(m: Message, state: FSMContext, bot: Bot):
    peer = (await state.get_data()).get("peer") if await state.get_state() == Chat.text.state else ADMIN_ID
    await state.clear()
    await relay(bot, m, peer)
    await m.answer("✅ Сообщение отправлено.", reply_markup=main_menu(m.from_user.id))


@dp.callback_query(F.data.startswith("chat:"))
async def chat_start(c: CallbackQuery, state: FSMContext):
    peer = int(c.data.split(":")[1])
    if c.from_user.id != ADMIN_ID:
        peer = ADMIN_ID  # покупатель может писать только продавцу
    await state.set_state(Chat.text)
    await state.set_data({"peer": peer})
    await c.message.answer("Напишите сообщение (можно фото):", reply_markup=cancel_menu)
    await c.answer()


# ---------- Покупка ----------
@dp.callback_query(F.data.startswith("show:"))
async def show(c: CallbackQuery):
    o = get_offer(int(c.data.split(":")[1]))
    if not o:
        return await c.answer("Предложение недоступно", show_alert=True)
    await c.message.answer(f"{o['title']}\n\n{o['description']}\n\nЦена: {o['price']} ₽",
                           reply_markup=inline([(f"💳 Купить за {o['price']} ₽", f"buy:{o['id']}")]))
    await c.answer()


@dp.callback_query(F.data.startswith("buy:"))
async def buy(c: CallbackQuery, state: FSMContext):
    o = get_offer(int(c.data.split(":")[1]))
    if not o:
        return await c.answer("Предложение недоступно", show_alert=True)
    if o["need_pass"]:
        await c.message.answer("⚠️ Для этого товара нужен вход в ваш аккаунт Epic Games. Логин и пароль "
                               "бот спросит только после подтверждения оплаты.")
        await create_order(c.message, c.from_user, o, "вход в аккаунт")
    else:
        await state.set_state(Buy.nick)
        await state.update_data(offer_id=o["id"])
        await c.message.answer("Напишите ваш ник в Fortnite (пароль не нужен):", reply_markup=cancel_menu)
    await c.answer()


@dp.message(Buy.nick, F.text)
async def buy_nick(m: Message, state: FSMContext):
    o = get_offer((await state.get_data())["offer_id"])
    await state.clear()
    if not o:
        return await m.answer("Предложение недоступно.", reply_markup=main_menu(m.from_user.id))
    await create_order(m, m.from_user, o, m.text[:64])


def release(order):
    """Отменяет неоплаченный заказ и возвращает использование промокода."""
    if change(order["id"], ["draft", "new"], "cancelled") and order["status"] == "new" and order["promo"]:
        query("UPDATE promos SET uses=uses+1 WHERE code=?", order["promo"])


def find_promo(code, offer_id):
    rows = query("SELECT * FROM promos WHERE code=? AND uses>0 AND offer_id IN (0, ?)", code, offer_id)
    return rows[0] if rows else None


def discounted(price, percent):
    return max(1, price * (100 - percent) // 100)


async def show_checkout(m: Message, r):
    price, note = r["price"], ""
    p = find_promo(r["promo"], r["offer_id"]) if r["promo"] else None
    if p:
        price = discounted(r["price"], p["percent"])
        note = f"Промокод {p['code']}: −{p['percent']}%\n"
    i = r["id"]
    await m.answer(f"🧾 {r['title']}\nНик: {r['nick']}\nЦена: {r['price']} ₽\n{note}\n"
                   f"💰 К оплате: {price} ₽",
                   reply_markup=inline([("🎟 Ввести промокод", f"promo:{i}")],
                                       [("✅ Перейти к оплате", f"pay:{i}")],
                                       [("❌ Отменить заказ", f"drop:{i}")]))


async def create_order(m: Message, user, o, nick):
    for old in query("SELECT * FROM orders WHERE user_id=? AND status IN ('draft','new')", user.id):
        release(old)
    with db:
        order_id = db.execute(
            "INSERT INTO orders(user_id, username, title, price, after_text, nick, need_pass, "
            "offer_id, status) VALUES(?,?,?,?,?,?,?,?,'draft')",
            (user.id, user.username, o["title"], o["price"], o["after_text"], nick,
             o["need_pass"], o["id"])).lastrowid
    await m.answer("Проверьте заказ 👇", reply_markup=main_menu(user.id))
    await show_checkout(m, get_order(order_id))


@dp.callback_query(F.data.startswith(("promo:", "pay:", "drop:")))
async def checkout(c: CallbackQuery, state: FSMContext):
    action, order_id = c.data.split(":")
    r = get_order(int(order_id))
    allowed = ["draft", "new"] if action == "drop" else ["draft"]
    if c.from_user.id != r["user_id"] or r["status"] not in allowed:
        return await c.answer("Это уже недоступно", show_alert=True)
    await c.answer()
    if action == "promo":
        await state.set_state(Promo.code)
        await state.set_data({"order_id": r["id"]})
        return await c.message.answer("Введите промокод:", reply_markup=cancel_menu)
    await state.clear()
    await c.message.edit_reply_markup(reply_markup=None)
    if action == "drop":
        release(r)
        return await c.message.answer("Заказ отменён.", reply_markup=main_menu(c.from_user.id))
    price = r["price"]
    if r["promo"]:
        p = find_promo(r["promo"], r["offer_id"])
        if p:  # списываем одно использование
            with db:
                p_ok = db.execute("UPDATE promos SET uses=uses-1 WHERE code=? AND uses>0",
                                  (r["promo"],)).rowcount
        if not p or not p_ok:
            query("UPDATE orders SET promo=NULL WHERE id=?", r["id"])
            await c.message.answer("Промокод больше не действует.")
            return await show_checkout(c.message, get_order(r["id"]))
        price = discounted(price, p["percent"])
    query("UPDATE orders SET price=?, status='new' WHERE id=?", price, r["id"])
    await c.message.answer(f"Заказ №{r['id']}\n\nПереведите {price} ₽ по номеру:\n{PHONE}\n{BANK}\n\n"
                           "После перевода пришлите сюда скриншот чека (фото или файл).",
                           reply_markup=inline([("❌ Отменить заказ", f"drop:{r['id']}")]))


@dp.message(Promo.code, F.text)
async def promo_enter(m: Message, state: FSMContext):
    r = get_order((await state.get_data())["order_id"])
    await state.clear()
    if r["status"] != "draft":
        return await m.answer("Заказ уже закрыт.", reply_markup=main_menu(m.from_user.id))
    code = m.text.strip().upper()
    if find_promo(code, r["offer_id"]):
        query("UPDATE orders SET promo=? WHERE id=?", code, r["id"])
        await m.answer("✅ Промокод применён.", reply_markup=main_menu(m.from_user.id))
    else:
        await m.answer("❌ Такой промокод не подходит или закончился.",
                       reply_markup=main_menu(m.from_user.id))
    await show_checkout(m, get_order(r["id"]))


# ---------- Промокоды (админ) ----------
@dp.message(F.text == PROMOS, is_admin)
async def promos(m: Message, state: FSMContext):
    await state.clear()
    for p in query("SELECT p.*, o.title FROM promos p LEFT JOIN offers o ON o.id=p.offer_id"):
        await m.answer(f"{p['code']}: −{p['percent']}%\nНа что: {p['title'] or 'все товары'}\n"
                       f"Осталось раз: {p['uses']}",
                       reply_markup=inline([("🗑 Удалить", f"pdel:{p['code']}")]))
    await m.answer("Управление промокодами:", reply_markup=inline([("➕ Создать промокод", "pnew:0")]))


@dp.callback_query(F.data.startswith("pdel:"), is_admin)
async def promo_delete(c: CallbackQuery):
    query("DELETE FROM promos WHERE code=?", c.data[5:])
    await c.message.edit_text("🗑 Промокод удалён.")
    await c.answer()


@dp.callback_query(F.data.startswith("pnew:"), is_admin)
async def promo_new(c: CallbackQuery, state: FSMContext):
    await state.set_state(NewPromo.code)
    await c.message.answer("Шаг 1 из 4. Придумайте код (латиница и цифры) или отправьте - "
                           "для случайного:", reply_markup=cancel_menu)
    await c.answer()


@dp.message(NewPromo.code, F.text)
async def promo_code(m: Message, state: FSMContext):
    code = m.text.strip().upper()
    if code == "-":
        code = secrets.token_hex(4).upper()
    if not (code.isascii() and code.isalnum() and len(code) <= 20):
        return await m.answer("Только латиница и цифры, до 20 символов.")
    if query("SELECT 1 FROM promos WHERE code=?", code):
        return await m.answer("Такой код уже есть, введите другой.")
    await state.update_data(code=code)
    await state.set_state(NewPromo.percent)
    await m.answer("Шаг 2 из 4. Скидка в процентах (1–99):")


@dp.message(NewPromo.percent, F.text)
async def promo_percent(m: Message, state: FSMContext):
    if not m.text.isdecimal() or not 1 <= int(m.text) <= 99:
        return await m.answer("Введите число от 1 до 99.")
    await state.update_data(percent=int(m.text))
    await state.set_state(NewPromo.offer)
    offers = query("SELECT * FROM offers WHERE active=1")
    await m.answer("Шаг 3 из 4. На что скидка?", reply_markup=inline(
        [("Все товары", "pof:0")], *[[(o["title"], f"pof:{o['id']}")] for o in offers]))


@dp.callback_query(NewPromo.offer, F.data.startswith("pof:"), is_admin)
async def promo_offer(c: CallbackQuery, state: FSMContext):
    await state.update_data(offer_id=int(c.data[4:]))
    await state.set_state(NewPromo.uses)
    await c.message.edit_reply_markup(reply_markup=None)
    await c.message.answer("Шаг 4 из 4. Сколько раз можно использовать?")
    await c.answer()


@dp.message(NewPromo.uses, F.text)
async def promo_uses(m: Message, state: FSMContext):
    if not m.text.isdecimal() or not 1 <= int(m.text) <= 100000:
        return await m.answer("Введите число от 1 до 100000.")
    d = await state.get_data()
    query("INSERT INTO promos VALUES(?,?,?,?)", d["code"], d["percent"], d["offer_id"], int(m.text))
    await state.clear()
    await m.answer(f"✅ Промокод создан: {d['code']}", reply_markup=main_menu(m.from_user.id))


# ---------- Создание предложения ----------
@dp.message(NewOffer.title, F.text)
async def add_title(m: Message, state: FSMContext):
    if len(m.text) > 32:
        return await m.answer("Слишком длинно, максимум 32 символа.")
    await state.update_data(title=m.text)
    await state.set_state(NewOffer.description)
    await m.answer("Шаг 2 из 5. Описание (до 255 символов):")


@dp.message(NewOffer.description, F.text)
async def add_description(m: Message, state: FSMContext):
    if len(m.text) > 255:
        return await m.answer("Слишком длинно, максимум 255 символов.")
    await state.update_data(description=m.text)
    await state.set_state(NewOffer.price)
    await m.answer("Шаг 3 из 5. Цена в рублях (целое число):")


@dp.message(NewOffer.price, F.text)
async def add_price(m: Message, state: FSMContext):
    if not m.text.isdecimal() or not 1 <= int(m.text) <= 100000:
        return await m.answer("Введите число от 1 до 100000.")
    await state.update_data(price=int(m.text))
    await state.set_state(NewOffer.after_text)
    await m.answer("Шаг 4 из 5. Сообщение после оплаты:")


@dp.message(NewOffer.after_text, F.text)
async def add_after(m: Message, state: FSMContext):
    if len(m.text) > 3500:
        return await m.answer("Слишком длинно, максимум 3500 символов.")
    await state.update_data(after_text=m.text)
    await state.set_state(NewOffer.need_pass)
    await m.answer("Шаг 5 из 5. Нужен вход в аккаунт покупателя?",
                   reply_markup=inline([("🔐 Нужен пароль", "np:1"), ("👤 Только ник", "np:0")]))


@dp.callback_query(NewOffer.need_pass, F.data.startswith("np:"), is_admin)
async def add_need_pass(c: CallbackQuery, state: FSMContext):
    d = await state.get_data()
    query("INSERT INTO offers(title, description, price, after_text, need_pass) VALUES(?,?,?,?,?)",
          d["title"], d["description"], d["price"], d["after_text"], int(c.data[-1]))
    await state.clear()
    await c.message.edit_reply_markup(reply_markup=None)
    await c.message.answer("✅ Предложение создано и уже в каталоге.",
                           reply_markup=main_menu(c.from_user.id))
    await c.answer()


# ---------- Кнопки админа ----------
@dp.callback_query(F.data.startswith("del:"), is_admin)
async def delete(c: CallbackQuery):
    query("UPDATE offers SET active=0 WHERE id=?", int(c.data.split(":")[1]))
    await c.message.edit_text("🗑 Удалено.")
    await c.answer()


# ---------- Заказ: оплата и получение ----------
def change(order_id, old, new):
    """Меняет статус, только если он ещё старый (защита от двойных нажатий)."""
    marks = ",".join("?" * len(old))
    with db:
        cur = db.execute(f"UPDATE orders SET status=? WHERE id=? AND status IN ({marks})",
                         (new, order_id, *old))
    return cur.rowcount == 1


def get_order(order_id):
    return query("SELECT * FROM orders WHERE id=?", order_id)[0]


async def ask_creds(bot: Bot, r):
    await bot.send_message(r["user_id"], f"🔐 Для заказа №{r['id']} нужны данные Epic Games. "
                           "Они уйдут только продавцу. После выполнения смените пароль.",
                           reply_markup=inline([("Ввести данные", f"creds:{r['id']}")]))


async def drop_creds(bot: Bot, r):
    """Удаляет у админа сообщение с паролем."""
    if r["creds_msg"]:
        try:
            await bot.delete_message(ADMIN_ID, r["creds_msg"])
        except TelegramBadRequest:
            await bot.send_message(ADMIN_ID, f"Удалите вручную данные по заказу №{r['id']}.")
        query("UPDATE orders SET creds_msg=0 WHERE id=?", r["id"])


@dp.callback_query(F.data.startswith("again:"), is_admin)
async def again(c: CallbackQuery, bot: Bot):
    r = get_order(int(c.data.split(":")[1]))
    if r["status"] not in ("paid", "problem"):
        return await c.answer("Заказ уже закрыт", show_alert=True)
    await ask_creds(bot, r)
    await c.answer("Запрос отправлен")


@dp.callback_query(F.data.startswith("creds:"))
async def creds_start(c: CallbackQuery, state: FSMContext):
    r = get_order(int(c.data.split(":")[1]))
    if c.from_user.id != r["user_id"] or r["status"] not in ("paid", "problem"):
        return await c.answer("Сейчас это недоступно", show_alert=True)
    await state.set_state(Creds.login)
    await state.update_data(order_id=r["id"])
    await c.message.answer("Поле 1 из 2. Логин (email) Epic Games:", reply_markup=cancel_menu)
    await c.answer()


@dp.message(Creds.login, F.text)
async def creds_login(m: Message, state: FSMContext):
    await state.update_data(login=m.text[:100])
    await state.set_state(Creds.password)
    await m.delete()
    await m.answer("Поле 2 из 2. Пароль:")


@dp.message(Creds.password, F.text)
async def creds_password(m: Message, state: FSMContext, bot: Bot):
    d = await state.get_data()
    await state.clear()
    await m.delete()
    r = get_order(d["order_id"])
    if r["status"] not in ("paid", "problem"):
        return await m.answer("Заказ уже закрыт.", reply_markup=main_menu(m.from_user.id))
    await drop_creds(bot, r)
    sent = await bot.send_message(
        ADMIN_ID, f"🔐 Заказ №{r['id']}\nЛогин: <tg-spoiler>{escape(d['login'])}</tg-spoiler>\n"
                  f"Пароль: <tg-spoiler>{escape(m.text[:100])}</tg-spoiler>", parse_mode="HTML")
    query("UPDATE orders SET creds_msg=? WHERE id=?", sent.message_id, r["id"])
    await m.answer("Данные переданы продавцу. Если он попросит код подтверждения, "
                   "напишите через «💬 Поддержка».", reply_markup=main_menu(m.from_user.id))


@dp.message(StateFilter(None), F.photo | F.document)
async def receipt(m: Message, bot: Bot):
    rows = query("SELECT id FROM orders WHERE user_id=? AND status='new'", m.from_user.id)
    if not rows or not change(rows[0]["id"], ["new"], "check"):
        return await m.answer("Нет заказа, ожидающего оплаты. Откройте каталог.")
    r = get_order(rows[0]["id"])
    await m.copy_to(ADMIN_ID)
    await bot.send_message(ADMIN_ID, order_text(r) + "\n\nПроверьте поступление в банке!",
                           reply_markup=admin_buttons(r))
    await m.answer("Чек отправлен. Ждите подтверждения.")


@dp.callback_query(F.data.startswith("o:"))
async def order_action(c: CallbackQuery, bot: Bot):
    _, action, order_id = c.data.split(":")
    order_id = int(order_id)
    r = get_order(order_id)
    admin_action = action in ("ok", "no", "sent")
    if c.from_user.id != (ADMIN_ID if admin_action else r["user_id"]):
        return await c.answer("Нет доступа", show_alert=True)
    old, new = {"ok": (["check"], "paid"), "no": (["check"], "new"),
                "sent": (["paid", "problem"], "sent"), "got": (["sent"], "done"),
                "bad": (["sent"], "problem")}[action]
    if not change(order_id, old, new):
        return await c.answer("Это действие уже недоступно", show_alert=True)
    await c.answer()
    await c.message.edit_reply_markup(reply_markup=None)
    r = get_order(order_id)
    user = r["user_id"]
    if action == "ok":
        await bot.send_message(user, f"✅ Оплата заказа №{order_id} подтверждена!\n\n{r['after_text']}")
        await c.message.answer(order_text(r), reply_markup=admin_buttons(r))
        if r["need_pass"]:
            await ask_creds(bot, r)
    elif action == "no":
        await bot.send_message(user, f"❌ Оплата заказа №{order_id} не найдена. Проверьте перевод и "
                                     "пришлите чек ещё раз или напишите в поддержку.")
        await c.message.answer("Покупатель уведомлён.")
    elif action == "sent":
        await drop_creds(bot, r)
        await bot.send_message(user, f"📬 Заказ №{order_id} выполнен. Проверьте и подтвердите:",
                               reply_markup=inline([("✅ Всё получил", f"o:got:{order_id}")],
                                                   [("⚠️ Не получил", f"o:bad:{order_id}")]))
        await c.message.answer("Ждём подтверждения покупателя.")
    elif action == "got":
        await c.message.answer("Спасибо за покупку! 🎉")
        await bot.send_message(ADMIN_ID, f"✅ Покупатель подтвердил получение заказа №{order_id}.")
    else:
        await c.message.answer("Передал администратору, он разберётся.")
        await bot.send_message(ADMIN_ID, order_text(r), reply_markup=admin_buttons(r))


@dp.message(StateFilter(None))
async def other(m: Message):
    await m.answer("Выберите раздел в меню 👇", reply_markup=main_menu(m.from_user.id))


async def main():
    if TOKEN == "ВАШ_ТОКЕН" or not ADMIN_ID:
        raise SystemExit("Впишите TOKEN и ADMIN_ID в начале файла")
    bot = Bot(TOKEN)
    await bot.set_my_commands([BotCommand(command="start", description="Главное меню"),
                               BotCommand(command="paysupport", description="Поддержка")])
    await bot.delete_webhook()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
