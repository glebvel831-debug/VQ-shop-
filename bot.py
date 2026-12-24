import asyncio
import os
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           LabeledPrice, Message, PreCheckoutQuery,
                           BotCommand, KeyboardButton, ReplyKeyboardMarkup)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

db = sqlite3.connect("shop.db")
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS offers(
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, description TEXT,
    price INTEGER, after_text TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS orders(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT,
    title TEXT, price INTEGER, charge_id TEXT UNIQUE, nick TEXT,
    status TEXT DEFAULT 'paid');
""")

dp = Dispatcher()
is_admin = F.from_user.id == ADMIN_ID


class NewOffer(StatesGroup):
    title = State()
    description = State()
    price = State()
    after_text = State()


class Support(StatesGroup):
    text = State()


CATALOG, MY, HELP = "🛍 Каталог", "📦 Мои заказы", "💬 Поддержка"
ADD, OFFERS, ORDERS = "➕ Новое предложение", "🗂 Мои предложения", "📋 Заказы"
CANCEL = "❌ Отмена"
STATUS = {"paid": "⏳ в работе", "done": "✅ выполнен", "refunded": "↩️ возврат"}


def keyboard(*rows):
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in r] for r in rows],
                               resize_keyboard=True)


def main_menu(user_id):
    rows = [[CATALOG], [MY, HELP]]
    if user_id == ADMIN_ID:
        rows += [[ADD], [OFFERS, ORDERS]]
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
                   "1. Откройте каталог\n2. Выберите товар и оплатите звёздами\n"
                   "3. Напишите ник в Fortnite", reply_markup=main_menu(m.from_user.id))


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
        *[[(f"{o['title']} — {o['price']} ⭐", f"show:{o['id']}")] for o in offers]))


@dp.message(F.text == MY)
async def my_orders(m: Message, state: FSMContext):
    await state.clear()
    rows = query("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10", m.from_user.id)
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
    await m.answer("Шаг 1 из 4. Название (до 32 символов):", reply_markup=cancel_menu)


@dp.message(F.text == OFFERS, is_admin)
async def my_offers(m: Message, state: FSMContext):
    await state.clear()
    offers = query("SELECT * FROM offers WHERE active=1")
    if not offers:
        return await m.answer("Предложений нет. Нажмите «➕ Новое предложение».")
    for o in offers:
        await m.answer(f"{o['title']} — {o['price']} ⭐\n\n{o['description']}\n\n"
                       f"После оплаты:\n{o['after_text']}"[:4000],
                       reply_markup=inline([("🗑 Удалить", f"del:{o['id']}")]))


@dp.message(F.text == ORDERS, is_admin)
async def orders(m: Message, state: FSMContext):
    await state.clear()
    rows = query("SELECT * FROM orders WHERE status='paid' ORDER BY id LIMIT 20")
    if not rows:
        return await m.answer("Активных заказов нет.")
    for r in rows:
        await m.answer(f"№{r['id']} {r['title']}, {r['price']} ⭐\n"
                       f"Ник: {r['nick'] or 'не указан'}\n@{r['username']} (id {r['user_id']})",
                       reply_markup=inline([("✅ Выполнен", f"done:{r['id']}"),
                                            ("↩️ Возврат", f"ask:{r['id']}")]))


@dp.message(Support.text, F.text)
async def support_send(m: Message, state: FSMContext, bot: Bot):
    await bot.send_message(ADMIN_ID, f"❓ @{m.from_user.username} (id {m.from_user.id}):\n{m.text[:3500]}")
    await state.clear()
    await m.answer("Передал администратору.", reply_markup=main_menu(m.from_user.id))


# ---------- Покупка ----------
@dp.callback_query(F.data.startswith("show:"))
async def show(c: CallbackQuery):
    o = get_offer(int(c.data.split(":")[1]))
    if not o:
        return await c.answer("Предложение недоступно", show_alert=True)
    await c.message.answer(f"{o['title']}\n\n{o['description']}\n\nЦена: {o['price']} ⭐",
                           reply_markup=inline([(f"💳 Купить за {o['price']} ⭐", f"buy:{o['id']}")]))
    await c.answer()


@dp.callback_query(F.data.startswith("buy:"))
async def buy(c: CallbackQuery):
    o = get_offer(int(c.data.split(":")[1]))
    if not o:
        return await c.answer("Предложение недоступно", show_alert=True)
    await c.message.answer_invoice(
        title=o["title"], description=o["description"], currency="XTR", provider_token="",
        payload=f"{o['id']}:{o['price']}",
        prices=[LabeledPrice(label=o["title"], amount=o["price"])])
    await c.answer()


@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    offer_id, price = map(int, q.invoice_payload.split(":"))
    o = get_offer(offer_id)
    if o and o["price"] == price == q.total_amount:
        await q.answer(ok=True)
    else:
        await q.answer(ok=False, error_message="Предложение изменилось. Откройте /start")


@dp.message(F.successful_payment)
async def paid(m: Message, bot: Bot, state: FSMContext):
    await state.clear()
    p = m.successful_payment
    offer_id = int(p.invoice_payload.split(":")[0])
    o = query("SELECT * FROM offers WHERE id=?", offer_id)[0]
    with db:
        order_id = db.execute(
            "INSERT INTO orders(user_id, username, title, price, charge_id) VALUES(?,?,?,?,?)",
            (m.from_user.id, m.from_user.username, o["title"], p.total_amount,
             p.telegram_payment_charge_id)).lastrowid
    await m.answer(f"✅ Оплата получена! Заказ №{order_id}\n\n{o['after_text']}")
    await m.answer("Напишите ваш ник в Fortnite (Epic Games). Пароль не присылайте!")
    await bot.send_message(ADMIN_ID, f"💰 Заказ №{order_id}: {o['title']}, {p.total_amount} ⭐\n"
                                     f"Покупатель: @{m.from_user.username} (id {m.from_user.id})")


# ---------- Создание предложения ----------
@dp.message(NewOffer.title, F.text)
async def add_title(m: Message, state: FSMContext):
    if len(m.text) > 32:
        return await m.answer("Слишком длинно, максимум 32 символа.")
    await state.update_data(title=m.text)
    await state.set_state(NewOffer.description)
    await m.answer("Шаг 2 из 4. Описание (до 255 символов):")


@dp.message(NewOffer.description, F.text)
async def add_description(m: Message, state: FSMContext):
    if len(m.text) > 255:
        return await m.answer("Слишком длинно, максимум 255 символов.")
    await state.update_data(description=m.text)
    await state.set_state(NewOffer.price)
    await m.answer("Шаг 3 из 4. Цена в звёздах (целое число):")


@dp.message(NewOffer.price, F.text)
async def add_price(m: Message, state: FSMContext):
    if not m.text.isdecimal() or not 1 <= int(m.text) <= 100000:
        return await m.answer("Введите число от 1 до 100000.")
    await state.update_data(price=int(m.text))
    await state.set_state(NewOffer.after_text)
    await m.answer("Шаг 4 из 4. Сообщение после оплаты:")


@dp.message(NewOffer.after_text, F.text)
async def add_after(m: Message, state: FSMContext):
    if len(m.text) > 3500:
        return await m.answer("Слишком длинно, максимум 3500 символов.")
    d = await state.get_data()
    query("INSERT INTO offers(title, description, price, after_text) VALUES(?,?,?,?)",
          d["title"], d["description"], d["price"], m.text)
    await state.clear()
    await m.answer("✅ Предложение создано и уже в каталоге.", reply_markup=main_menu(m.from_user.id))


# ---------- Кнопки админа ----------
@dp.callback_query(F.data.startswith("del:"), is_admin)
async def delete(c: CallbackQuery):
    query("UPDATE offers SET active=0 WHERE id=?", int(c.data.split(":")[1]))
    await c.message.edit_text("🗑 Удалено.")
    await c.answer()


@dp.callback_query(F.data.startswith("ask:"), is_admin)
async def ask_refund(c: CallbackQuery):
    order_id = c.data.split(":")[1]
    await c.message.answer(f"Точно вернуть звёзды за заказ №{order_id}?",
                           reply_markup=inline([("Да, вернуть", f"refund:{order_id}"), ("Нет", "no:0")]))
    await c.answer()


@dp.callback_query(F.data.startswith("no:"), is_admin)
async def no_refund(c: CallbackQuery):
    await c.message.edit_text("Возврат отменён.")
    await c.answer()


@dp.callback_query(F.data.startswith(("done:", "refund:")), is_admin)
async def close_order(c: CallbackQuery, bot: Bot):
    action, order_id = c.data.split(":")
    rows = query("SELECT * FROM orders WHERE id=?", int(order_id))
    r = rows[0] if rows else None
    if not r or r["status"] == "refunded" or (action == "done" and r["status"] == "done"):
        return await c.answer("Заказ уже закрыт", show_alert=True)
    if action == "refund":
        await bot.refund_star_payment(r["user_id"], r["charge_id"])
        status, text = "refunded", f"Звёзды за заказ №{order_id} возвращены."
    else:
        status, text = "done", f"🎉 Заказ №{order_id} выполнен. Спасибо!"
    query("UPDATE orders SET status=? WHERE id=?", status, r["id"])
    await c.message.edit_text(f"Заказ №{order_id}: {STATUS[status]}")
    await c.answer()
    await bot.send_message(r["user_id"], text)


# ---------- Ник покупателя (должен быть последним) ----------
@dp.message(StateFilter(None), F.text, ~F.text.startswith("/"))
async def nickname(m: Message, bot: Bot):
    rows = query("SELECT id FROM orders WHERE user_id=? AND nick IS NULL AND status='paid' "
                 "ORDER BY id LIMIT 1", m.from_user.id)
    if not rows:
        return await m.answer("Выберите раздел в меню 👇", reply_markup=main_menu(m.from_user.id))
    order_id, nick = rows[0]["id"], m.text[:64]
    query("UPDATE orders SET nick=? WHERE id=?", nick, order_id)
    await m.answer("Ник записан, ожидайте выполнения.", reply_markup=main_menu(m.from_user.id))
    await bot.send_message(ADMIN_ID, f"Заказ №{order_id}, ник: {nick}")


async def main():
    if not TOKEN or not ADMIN_ID:
        raise SystemExit("Задайте переменные BOT_TOKEN и ADMIN_ID")
    bot = Bot(TOKEN)
    await bot.set_my_commands([BotCommand(command="start", description="Главное меню"),
                               BotCommand(command="paysupport", description="Поддержка по оплате")])
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
