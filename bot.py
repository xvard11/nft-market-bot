import asyncio
import logging
import os
import sqlite3
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    LabeledPrice, PreCheckoutQuery
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
DB_PATH = os.getenv("DB_PATH", "shop.sqlite3")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing. Copy .env.example to .env and set it.")

logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN)
dp = Dispatcher()


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            photo_id TEXT NOT NULL,
            stars_price INTEGER NOT NULL,
            ton_note TEXT DEFAULT '',
            stock INTEGER NOT NULL DEFAULT 1,
            active INTEGER NOT NULL DEFAULT 1
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            amount_stars INTEGER NOT NULL,
            charge_id TEXT,
            status TEXT NOT NULL DEFAULT 'paid',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")


def is_admin(user_id: int) -> bool:
    return ADMIN_ID != 0 and user_id == ADMIN_ID


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛍 مشاهده گیفت‌ها", callback_data="shop")],
        [InlineKeyboardButton(text="📦 سفارش‌های من", callback_data="myorders")],
        [InlineKeyboardButton(text="ℹ️ راهنما", callback_data="help")]
    ])


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "به فروشگاه NFT Market خوش اومدی 💎\n"
        "برای دیدن گیفت‌های موجود، از دکمه زیر استفاده کن.",
        reply_markup=main_menu()
    )


@dp.message(Command("whoami"))
async def whoami(message: Message):
    await message.answer(f"Telegram user ID: `{message.from_user.id}`", parse_mode="Markdown")


@dp.message(Command("help"))
async def help_cmd(message: Message):
    txt = (
        "راهنمای فروشگاه\n"
        "/shop — دیدن محصولات\n"
        "/whoami — نمایش شناسه عددی تلگرام\n\n"
        "دستور ادمین برای افزودن محصول:\n"
        "یک عکس گیفت بفرست و کپشن را این‌طور بنویس:\n"
        "/addgift نام | قیمت_استارز | موجودی | توضیحات\n\n"
        "مثال:\n"
        "/addgift Plush Pepe | 250 | 1 | Collectible شماره ...\n\n"
        "برای ادمین: /orders و /deliver شناسه_سفارش"
    )
    await message.answer(txt)


@dp.message(Command("shop"))
async def shop_cmd(message: Message):
    await show_shop(message)


@dp.callback_query(F.data == "shop")
async def shop_callback(call: CallbackQuery):
    await call.answer()
    await show_shop(call.message)


async def show_shop(message: Message):
    with db() as c:
        products = c.execute(
            "SELECT * FROM products WHERE active=1 AND stock>0 ORDER BY id DESC"
        ).fetchall()
    if not products:
        await message.answer("فعلاً گیفتی برای فروش ثبت نشده.")
        return
    for p in products:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text=f"⭐ خرید با {p['stars_price']} استارز",
                callback_data=f"buy:{p['id']}"
            )
        ]])
        caption = (
            f"💎 <b>{p['name']}</b>\n"
            f"{p['description'] or 'بدون توضیحات'}\n"
            f"موجودی: {p['stock']}\n"
            f"قیمت: {p['stars_price']} ⭐\n\n"
            "پرداخت داخل بات برای کالای دیجیتال با Telegram Stars انجام می‌شود."
        )
        await message.answer_photo(p["photo_id"], caption=caption, reply_markup=kb, parse_mode="HTML")


@dp.callback_query(F.data.startswith("buy:"))
async def buy(call: CallbackQuery):
    await call.answer()
    try:
        product_id = int(call.data.split(":")[1])
    except (ValueError, IndexError):
        return
    with db() as c:
        p = c.execute(
            "SELECT * FROM products WHERE id=? AND active=1 AND stock>0",
            (product_id,)
        ).fetchone()
    if not p:
        await call.message.answer("این گیفت فعلاً موجود نیست.")
        return
    payload = f"gift:{product_id}:{call.from_user.id}"
    await bot.send_invoice(
        chat_id=call.from_user.id,
        title=p["name"][:32],
        description=(p["description"] or "خرید گیفت دیجیتال")[:255],
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=p["name"][:32], amount=int(p["stars_price"]))],
        start_parameter=f"gift_{product_id}"
    )


@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    try:
        _, product_id, buyer_id = query.invoice_payload.split(":")
        product_id, buyer_id = int(product_id), int(buyer_id)
        with db() as c:
            p = c.execute(
                "SELECT stock, active FROM products WHERE id=?", (product_id,)
            ).fetchone()
        valid = p and p["active"] and p["stock"] > 0 and buyer_id == query.from_user.id
        await query.answer(ok=bool(valid), error_message=None if valid else "این گیفت دیگر موجود نیست.")
    except Exception:
        await query.answer(ok=False, error_message="سفارش معتبر نیست. دوباره تلاش کن.")


@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payment = message.successful_payment
    try:
        _, product_id, buyer_id = payment.invoice_payload.split(":")
        product_id, buyer_id = int(product_id), int(buyer_id)
    except Exception:
        await message.answer("پرداخت دریافت شد، اما سفارش نیاز به بررسی ادمین دارد.")
        return

    order_id = None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        p = c.execute(
            "SELECT * FROM products WHERE id=? AND active=1 AND stock>0",
            (product_id,)
        ).fetchone()
        if p and buyer_id == message.from_user.id:
            c.execute("UPDATE products SET stock=stock-1 WHERE id=? AND stock>0", (product_id,))
            cur = c.execute(
                "INSERT INTO orders(user_id, product_id, amount_stars, charge_id, status) "
                "VALUES(?,?,?,?, 'paid')",
                (buyer_id, product_id, payment.total_amount, payment.telegram_payment_charge_id)
            )
            order_id = cur.lastrowid

    if order_id is None:
        await message.answer(
            "پرداختت ثبت شده، اما موجودی هم‌زمان تغییر کرده است. "
            "برای پیگیری با پشتیبانی تماس بگیر."
        )
        if ADMIN_ID:
            await bot.send_message(ADMIN_ID, f"⚠️ پرداخت نیازمند بررسی دستی است. کاربر: {buyer_id}")
        return

    await message.answer(
        f"پرداخت با موفقیت ثبت شد ✅\nشماره سفارش: <code>#{order_id}</code>\n"
        "تحویل گیفت پس از بررسی ادمین انجام می‌شود.",
        parse_mode="HTML"
    )
    if ADMIN_ID:
        await bot.send_message(
            ADMIN_ID,
            f"🛒 سفارش جدید #{order_id}\n"
            f"محصول: {p['name']}\nکاربر: {buyer_id}\n"
            f"مبلغ: {payment.total_amount} ⭐\n"
            f"Charge ID: <code>{payment.telegram_payment_charge_id}</code>\n"
            f"پس از انتقال دستی گیفت، دستور /deliver {order_id} را بزن.",
            parse_mode="HTML"
        )


@dp.callback_query(F.data == "myorders")
async def myorders(call: CallbackQuery):
    await call.answer()
    with db() as c:
        rows = c.execute(
            """SELECT o.id, p.name, o.amount_stars, o.status, o.created_at
               FROM orders o JOIN products p ON p.id=o.product_id
               WHERE o.user_id=? ORDER BY o.id DESC LIMIT 20""",
            (call.from_user.id,)
        ).fetchall()
    if not rows:
        await call.message.answer("هنوز سفارشی ثبت نکردی.")
        return
    lines = ["📦 سفارش‌های شما:"]
    for r in rows:
        lines.append(f"#{r['id']} — {r['name']} — {r['amount_stars']} ⭐ — {r['status']}")
    await call.message.answer("\n".join(lines))


@dp.callback_query(F.data == "help")
async def help_callback(call: CallbackQuery):
    await call.answer()
    await call.message.answer("برای خرید، وارد بخش گیفت‌ها شو. برای پیگیری سفارش از «سفارش‌های من» استفاده کن.")


@dp.message(Command("addgift"))
async def addgift(message: Message):
    if not is_admin(message.from_user.id):
        return await message.answer("این دستور فقط برای ادمین فعال است.")
    if not message.photo:
        return await message.answer(
            "عکس گیفت را همراه کپشن بفرست:\n"
            "/addgift نام | قیمت_استارز | موجودی | توضیحات"
        )
    raw = (message.caption or "").replace("/addgift", "", 1).strip()
    parts = [x.strip() for x in raw.split("|", 3)]
    if len(parts) < 3:
        return await message.answer("فرمت کپشن درست نیست. نام | قیمت_استارز | موجودی | توضیحات")
    try:
        name = parts[0]
        price = int(parts[1])
        stock = int(parts[2])
        desc = parts[3] if len(parts) > 3 else ""
        if not name or price < 1 or stock < 1:
            raise ValueError()
    except ValueError:
        return await message.answer("قیمت و موجودی باید عدد مثبت باشند.")
    photo_id = message.photo[-1].file_id
    with db() as c:
        cur = c.execute(
            "INSERT INTO products(name, description, photo_id, stars_price, stock) VALUES(?,?,?,?,?)",
            (name, desc, photo_id, price, stock)
        )
        pid = cur.lastrowid
    await message.answer(f"محصول با موفقیت اضافه شد ✅ شناسه محصول: {pid}")


@dp.message(Command("orders"))
async def admin_orders(message: Message):
    if not is_admin(message.from_user.id):
        return
    with db() as c:
        rows = c.execute(
            """SELECT o.id, o.user_id, p.name, o.amount_stars, o.status
               FROM orders o JOIN products p ON p.id=o.product_id
               ORDER BY o.id DESC LIMIT 30"""
        ).fetchall()
    if not rows:
        return await message.answer("هنوز سفارشی ثبت نشده.")
    lines = ["📋 آخرین سفارش‌ها:"]
    for r in rows:
        lines.append(f"#{r['id']} | {r['name']} | user {r['user_id']} | {r['amount_stars']}⭐ | {r['status']}")
    await message.answer("\n".join(lines))


@dp.message(Command("deliver"))
async def deliver(message: Message):
    if not is_admin(message.from_user.id):
        return
    args = (message.text or "").split()
    if len(args) != 2 or not args[1].isdigit():
        return await message.answer("فرمت: /deliver شناسه_سفارش")
    order_id = int(args[1])
    with db() as c:
        row = c.execute("SELECT user_id, status FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row:
            return await message.answer("سفارش پیدا نشد.")
        c.execute("UPDATE orders SET status='delivered' WHERE id=?", (order_id,))
    await message.answer(f"سفارش #{order_id} تحویل‌شده علامت خورد.")
    try:
        await bot.send_message(row["user_id"], f"🎁 سفارش #{order_id} تحویل داده شد. ممنون از خریدت!")
    except Exception:
        pass


@dp.message(Command("stock"))
async def stock(message: Message):
    if not is_admin(message.from_user.id):
        return
    with db() as c:
        rows = c.execute("SELECT id, name, stars_price, stock, active FROM products ORDER BY id DESC").fetchall()
    if not rows:
        return await message.answer("محصولی ثبت نشده.")
    await message.answer("\n".join(
        f"#{r['id']} {r['name']} | {r['stars_price']}⭐ | موجودی {r['stock']} | فعال {r['active']}"
        for r in rows
    ))


async def main():
    init_db()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
