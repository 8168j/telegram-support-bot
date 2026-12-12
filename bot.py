
import os
import asyncio
import logging
import sqlite3
import uuid
import html

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (
    Message, CallbackQuery,
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN or ADMIN_ID <= 0:
    raise ValueError("BOT_TOKEN یا ADMIN_ID تنظیم نشده است.")

bot = Bot(token=TOKEN)
dp = Dispatcher()

DB = "nova_config.db"

CATEGORIES = {
    "weekly": "📅 هفتگی",
    "monthly": "📅 ماهانه",
    "unlimited": "♾️ نامحدود"
}

main_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🛒 خرید کانفیگ")],
        [KeyboardButton(text="📦 سفارش‌های من")],
        [KeyboardButton(text="🎁 دعوت دوستان")],
        [KeyboardButton(text="🎫 کد هدیه")],
        [KeyboardButton(text="📞 پشتیبانی")],
        [KeyboardButton(text="📖 راهنمای خرید")]
    ],
    resize_keyboard=True
)

admin_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="➕ افزودن کانفیگ")],
        [KeyboardButton(text="📊 موجودی انبار")],
        [KeyboardButton(text="📋 سفارش‌های در انتظار")],
        [KeyboardButton(text="🔙 بازگشت")]
    ],
    resize_keyboard=True
)

states = {}


def connect():
    con = sqlite3.connect(DB, timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    return con


def init_db():
    con = connect()
    cur = con.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        title TEXT NOT NULL,
        volume TEXT NOT NULL,
        duration TEXT NOT NULL,
        price INTEGER NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS configs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL,
        photo_id TEXT,
        config_text TEXT,
        used INTEGER DEFAULT 0
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        product_id INTEGER NOT NULL,
        tracking TEXT NOT NULL UNIQUE,
        status TEXT DEFAULT 'pending',
        config_id INTEGER
    )
    """)

    cur.execute("SELECT COUNT(*) FROM products")
    if cur.fetchone()[0] == 0:
        products = [
            ("weekly", "۵ گیگ هفتگی", "۵ گیگ", "۷ روز", 50000),
            ("weekly", "۱۰ گیگ هفتگی", "۱۰ گیگ", "۷ روز", 80000),
            ("monthly", "۱۰ گیگ ماهانه", "۱۰ گیگ", "۳۰ روز", 80000),
            ("monthly", "۲۰ گیگ ماهانه", "۲۰ گیگ", "۳۰ روز", 160000),
            ("monthly", "۳۰ گیگ ماهانه", "۳۰ گیگ", "۳۰ روز", 240000),
            ("unlimited", "نامحدود یک‌ماهه", "نامحدود", "۳۰ روز", 750000),
            ("unlimited", "نامحدود دوماهه", "نامحدود", "۶۰ روز", 1500000)
        ]
        cur.executemany("""
        INSERT INTO products(category,title,volume,duration,price)
        VALUES(?,?,?,?,?)
        """, products)

    con.commit()
    con.close()


def is_admin(user_id):
    return user_id == ADMIN_ID


def category_buttons():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=name,
            callback_data=f"category:{key}"
        )]
        for key, name in CATEGORIES.items()
    ])


@dp.message(CommandStart())
async def start(message: Message):
    states.pop(message.from_user.id, None)
    await message.answer(
        "سلام! به فروشگاه NOVA CONFIG خوش آمدی 🌐\n"
        "برای خرید از منوی زیر استفاده کن.",
        reply_markup=main_menu
    )


@dp.message(F.text == "/admin")
async def admin_start(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return

    await message.answer(
        "⚙️ پنل مدیریت NOVA CONFIG",
        reply_markup=admin_menu
    )


@dp.message(F.text == "🛒 خرید کانفیگ")
async def buy_menu(message: Message):
    await message.answer(
        "دسته محصول را انتخاب کن:",
        reply_markup=category_buttons()
    )


@dp.callback_query(F.data.startswith("category:"))
async def category_selected(callback: CallbackQuery):
    category = callback.data.split(":")[1]

    if category not in CATEGORIES:
        await callback.answer("دسته نامعتبر است.")
        return

    con = connect()
    cur = con.cursor()
    cur.execute("""
        SELECT id,title,volume,duration,price
        FROM products WHERE category=?
    """, (category,))
    products = cur.fetchall()
    con.close()

    await callback.answer()

    if not products:
        await callback.message.answer("محصولی در این دسته نیست.")
        return

    for pid, title, volume, duration, price in products:
        con = connect()
        cur = con.cursor()
        cur.execute("""
            SELECT COUNT(*) FROM configs
            WHERE product_id=? AND used=0
        """, (pid,))
        stock = cur.fetchone()[0]
        con.close()

        text = (
            f"📦 {title}\n"
            f"📊 حجم: {volume}\n"
            f"⏳ اعتبار: {duration}\n"
            f"💰 قیمت: {price:,} تومان\n"
            f"📦 موجودی: {stock}"
        )

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="🛒 ثبت سفارش",
                callback_data=f"buy:{pid}"
            )]
        ])

        await callback.message.answer(text, reply_markup=keyboard)


@dp.callback_query(F.data.startswith("buy:"))
async def create_order(callback: CallbackQuery):
    try:
        product_id = int(callback.data.split(":")[1])
    except ValueError:
        await callback.answer("محصول نامعتبر است.")
        return

    tracking = uuid.uuid4().hex[:10].upper()

    con = connect()
    cur = con.cursor()

    cur.execute(
        "SELECT title,price FROM products WHERE id=?",
        (product_id,)
    )
    product = cur.fetchone()

    if not product:
        con.close()
        await callback.answer("محصول پیدا نشد.", show_alert=True)
        return

    title, price = product

    cur.execute("""
        INSERT INTO orders(user_id,product_id,tracking,status)
        VALUES(?,?,?,'pending')
    """, (callback.from_user.id, product_id, tracking))

    order_id = cur.lastrowid

    cur.execute("""
        SELECT COUNT(*) FROM configs
        WHERE product_id=? AND used=0
    """, (product_id,))
    stock = cur.fetchone()[0]

    con.commit()
    con.close()

    await callback.answer("سفارش ثبت شد.")

    if stock == 0:
        await callback.message.answer(
            f"موجودی این محصول فعلاً تمام شده است.\n"
            f"کد پیگیری: {tracking}\n"
            "سفارش شما ثبت شد و در انتظار تأمین موجودی است."
        )
        await bot.send_message(
            ADMIN_ID,
            f"⚠️ سفارش بدون موجودی\n"
            f"سفارش: {order_id}\n"
            f"کاربر: {callback.from_user.id}\n"
            f"محصول: {title}\n"
            f"کد پیگیری: {tracking}"
        )
        return

    await callback.message.answer(
        f"✅ سفارش شما ثبت شد.\n"
        f"محصول: {title}\n"
        f"قیمت: {price:,} تومان\n"
        f"کد پیگیری: {tracking}\n\n"
        "پس از پرداخت، رسید را برای پشتیبانی ارسال کن."
    )

    await bot.send_message(
        ADMIN_ID,
        f"🛒 سفارش جدید\n"
        f"شماره: {order_id}\n"
        f"کاربر: {callback.from_user.id}\n"
        f"محصول: {title}\n"
        f"قیمت: {price:,} تومان\n"
        f"کد: {tracking}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="✅ تأیید پرداخت و تحویل",
                callback_data=f"approve:{order_id}"
            )]
        ])
    )


@dp.callback_query(F.data.startswith("approve:"))
async def approve_order(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("دسترسی ندارید.", show_alert=True)
        return

    try:
        order_id = int(callback.data.split(":")[1])
    except ValueError:
        await callback.answer("شماره سفارش نامعتبر است.")
        return

    con = connect()
    cur = con.cursor()

    cur.execute("""
        SELECT user_id,product_id,status
        FROM orders WHERE id=?
    """, (order_id,))
    order = cur.fetchone()

    if not order:
        con.close()
        await callback.answer("سفارش پیدا نشد.", show_alert=True)
        return

    user_id, product_id, status = order

    if status != "pending":
        con.close()
        await callback.answer("این سفارش قبلاً بررسی شده است.",
                              show_alert=True)
        return

    cur.execute("""
        SELECT id,photo_id,config_text FROM configs
        WHERE product_id=? AND used=0 LIMIT 1
    """, (product_id,))
    config = cur.fetchone()

    if not config:
        cur.execute("""
            UPDATE orders SET status='waiting_stock'
            WHERE id=?
        """, (order_id,))
        con.commit()
        con.close()

        await callback.answer("موجودی تمام شده است.", show_alert=True)
        await bot.send_message(
            user_id,
            "پرداخت شما بررسی شد؛ اما موجودی محصول تمام شده است. "
            "سفارش شما در انتظار تأمین موجودی است."
        )
        return

    config_id, photo_id, config_text = config

    cur.execute("""
        UPDATE configs SET used=1
        WHERE id=? AND used=0
    """, (config_id,))

    if cur.rowcount != 1:
        con.rollback()
        con.close()
        await callback.answer("خطا در تخصیص موجودی.", show_alert=True)
        return

    cur.execute("""
        UPDATE orders SET status='delivered',config_id=?
        WHERE id=? AND status='pending'
    """, (config_id, order_id))

    con.commit()
    con.close()

    try:
        if photo_id:
            await bot.send_photo(
                user_id,
                photo_id,
                caption="✅ پرداخت تأیید شد. QR کانفیگ شما:"
            )

        if config_text:
            await bot.send_message(
                user_id,
                "📋 متن کانفیگ:\n" + html.escape(config_text),
                parse_mode="HTML"
            )

        await bot.send_message(
            user_id,
            "✅ سفارش شما با موفقیت تحویل شد."
        )
    except Exception:
        logging.exception("Delivery failed for order %s", order_id)
        await bot.send_message(
            ADMIN_ID,
            f"⚠️ ارسال سفارش {order_id} به مشتری ناموفق بود. "
            "لطفاً بررسی دستی انجام بده."
        )

    await callback.message.answer(
        f"سفارش {order_id} تحویل داده شد."
    )
    await callback.answer("انجام شد.")


@dp.message(F.text == "📦 سفارش‌های من")
async def my_orders(message: Message):
    con = connect()
    cur = con.cursor()
    cur.execute("""
        SELECT tracking,status FROM orders
        WHERE user_id=? ORDER BY id DESC LIMIT 10
    """, (message.from_user.id,))
    rows = cur.fetchall()
    con.close()

    if not rows:
        await message.answer("هنوز سفارشی ثبت نکرده‌ای.")
        return

    labels = {
        "pending": "در انتظار بررسی",
        "delivered": "تحویل شده",
        "waiting_stock": "در انتظار موجودی"
    }

    result = "📦 سفارش‌های شما:\n\n"
    for tracking, status in rows:
        result += (
            f"کد پیگیری: {tracking}\n"
            f"وضعیت: {labels.get(status, status)}\n\n"
        )

    await message.answer(result)


@dp.message(F.text == "➕ افزودن کانفیگ")
async def add_config(message: Message):
    if not is_admin(message.from_user.id):
        return

    states[message.from_user.id] = {"step": "category"}

    await message.answer(
        "دسته کانفیگ را انتخاب کن:\n"
        "weekly = هفتگی\n"
        "monthly = ماهانه\n"
        "unlimited = نامحدود\n\n"
        "یکی از این کلمات را بفرست."
    )


@dp.message(F.text == "📊 موجودی انبار")
async def inventory(message: Message):
    if not is_admin(message.from_user.id):
        return

    con = connect()
    cur = con.cursor()
    cur.execute("""
        SELECT p.title,COUNT(c.id)
        FROM products p
        LEFT JOIN configs c
        ON p.id=c.product_id AND c.used=0
        GROUP BY p.id
    """)
    rows = cur.fetchall()
    con.close()

    text = "📊 موجودی انبار:\n\n"
    for title, count in rows:
        text += f"{title}: {count} عدد\n"

    await message.answer(text)


@dp.message(F.text == "📋 سفارش‌های در انتظار")
async def pending_orders(message: Message):
    if not is_admin(message.from_user.id):
        return

    con = connect()
    cur = con.cursor()
    cur.execute("""
        SELECT id,user_id,tracking FROM orders
        WHERE status='pending' ORDER BY id DESC LIMIT 20
    """)
    rows = cur.fetchall()
    con.close()

    if not rows:
        await message.answer("سفارش در انتظاری وجود ندارد.")
        return

    for oid, uid, tracking in rows:
        await message.answer(
            f"سفارش: {oid}\nکاربر: {uid}\nکد: {tracking}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="✅ تأیید و تحویل",
                    callback_data=f"approve:{oid}"
                )]
            ])
        )


@dp.message(F.text)
async def admin_steps(message: Message):
    uid = message.from_user.id

    if not is_admin(uid) or uid not in states:
        return

    state = states[uid]
    text = message.text.strip()

    if state["step"] == "category":
        if text not in CATEGORIES:
            await message.answer(
                "فقط weekly یا monthly یا unlimited را بفرست."
            )
            return

        state["category"] = text
        state["step"] = "product"

        con = connect()
        cur = con.cursor()
        cur.execute(
            "SELECT id,title FROM products WHERE category=?",
            (text,)
        )
        rows = cur.fetchall()
        con.close()

        if not rows:
            await message.answer("محصولی در این دسته نیست.")
            states.pop(uid, None)
            return

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text=title,
                callback_data=f"select:{pid}"
            )]
            for pid, title in rows
        ])

        await message.answer(
            "محصول موردنظر را انتخاب کن:",
            reply_markup=keyboard
        )

    elif state["step"] == "config":
        product_id = state["product_id"]

        con = connect()
        cur = con.cursor()
        cur.execute("""
            INSERT INTO configs(product_id,config_text)
            VALUES(?,?)
        """, (product_id, text))
        con.commit()
        con.close()

        states.pop(uid, None)
        await message.answer("✅ متن کانفیگ ذخیره شد.")


@dp.callback_query(F.data.startswith("select:"))
async def select_product(callback: CallbackQuery):
    uid = callback.from_user.id

    if not is_admin(uid) or uid not in states:
        await callback.answer("دسترسی ندارید.")
        return

    try:
        pid = int(callback.data.split(":")[1])
    except ValueError:
        await callback.answer("محصول نامعتبر است.")
        return

    states[uid]["product_id"] = pid
    states[uid]["step"] = "config"

    await callback.message.answer(
        "حالا عکس QR Code را ارسال کن.\n"
        "یا متن کانفیگ را به‌صورت پیام بفرست."
    )
    await callback.answer()


@dp.message(F.photo)
async def receive_qr(message: Message):
    uid = message.from_user.id

    if not is_admin(uid) or uid not in states:
        return

    state = states[uid]
    if state.get("step") != "config":
        return

    photo_id = message.photo[-1].file_id
    product_id = state["product_id"]

    con = connect()
    cur = con.cursor()
    cur.execute("""
        INSERT INTO configs(product_id,photo_id)
        VALUES(?,?)
    """, (product_id, photo_id))
    con.commit()
    con.close()

    states.pop(uid, None)

    await message.answer(
        "✅ عکس QR Code ذخیره شد.",
        reply_markup=admin_menu
    )


@dp.message(F.text == "🎁 دعوت دوستان")
async def referral(message: Message):
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{message.from_user.id}"

    await message.answer(
        "🎁 لینک دعوت شما:\n" + link +
        "\n\nسیستم محاسبه پاداش دعوت در مرحله بعد تکمیل می‌شود."
    )


@dp.message(F.text == "🎫 کد هدیه")
async def gift(message: Message):
    await message.answer(
        "بخش کد هدیه هنوز فعال نشده است."
    )


@dp.message(F.text == "📞 پشتیبانی")
async def support(message: Message):
    await message.answer(
        "پیام خود را برای پشتیبانی ارسال کن."
    )


@dp.message(F.text == "📖 راهنمای خرید")
async def guide(message: Message):
    await message.answer(
        "۱. دسته‌بندی را انتخاب کن.\n"
        "۲. محصول را انتخاب کن.\n"
        "۳. سفارش ثبت می‌شود.\n"
        "۴. رسید پرداخت را برای پشتیبانی بفرست.\n"
        "۵. پس از تأیید مدیر، کانفیگ تحویل می‌شود."
    )


@dp.message(F.text == "🔙 بازگشت")
async def back(message: Message):
    states.pop(message.from_user.id, None)
    await message.answer("به منوی اصلی برگشتی.", reply_markup=main_menu)


async def main():
    init_db()
    logging.info("NOVA CONFIG starting...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
