
import os
import re
import uuid
import asyncio
import logging
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery,
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN or not ADMIN_ID:
    raise RuntimeError("BOT_TOKEN و ADMIN_ID را در هاست تنظیم کن.")

bot = Bot(TOKEN)
dp = Dispatcher()
DB = "nova_config.db"

states = {}
user_menu = ReplyKeyboardMarkup(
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
        [KeyboardButton(text="➕ افزودن محصول")],
        [KeyboardButton(text="📦 افزودن موجودی")],
        [KeyboardButton(text="🎁 ساخت کد هدیه")],
        [KeyboardButton(text="📊 موجودی انبار")],
        [KeyboardButton(text="📋 سفارش‌های در انتظار")],
        [KeyboardButton(text="🎫 تیکت‌های باز")],
        [KeyboardButton(text="🔙 بازگشت")]
    ],
    resize_keyboard=True
)

def db():
    con = sqlite3.connect(DB, timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    return con

def init_db():
    con = db()
    c = con.cursor()

    c.execute("""CREATE TABLE IF NOT EXISTS users(
        uid INTEGER PRIMARY KEY,
        username TEXT,
        name TEXT,
        invited_by INTEGER,
        referrals INTEGER DEFAULT 0,
        rewarded INTEGER DEFAULT 0
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT,
        title TEXT,
        volume TEXT,
        duration TEXT,
        price INTEGER,
        active INTEGER DEFAULT 1
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS stock(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER,
        photo TEXT,
        config TEXT,
        used INTEGER DEFAULT 0
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS orders(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uid INTEGER,
        product_id INTEGER,
        tracking TEXT UNIQUE,
        status TEXT DEFAULT 'waiting_receipt',
        receipt TEXT,
        stock_id INTEGER
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS gifts(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE,
        reward TEXT,
        max_uses INTEGER,
        used_count INTEGER DEFAULT 0,
        active INTEGER DEFAULT 1
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS gift_uses(
        code_id INTEGER,
        uid INTEGER,
        UNIQUE(code_id,uid)
    )""")

    c.execute("""CREATE TABLE IF NOT EXISTS tickets(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uid INTEGER,
        message TEXT,
        status TEXT DEFAULT 'open'
    )""")

    con.commit()
    con.close()

def admin(uid):
    return uid == ADMIN_ID

def categories():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📅 هفتگی", callback_data="cat:weekly")],
        [InlineKeyboardButton(text="📅 ماهانه", callback_data="cat:monthly")],
        [InlineKeyboardButton(text="♾️ نامحدود", callback_data="cat:unlimited")]
    ])

def cancel_state(uid):
    states.pop(uid, None)

async def send_stock(uid, photo, config):
    if photo:
        await bot.send_photo(
            uid, photo,
            caption="✅ کانفیگ شما آماده است."
        )
    if config:
        await bot.send_message(
            uid,
            "📋 متن کانفیگ:\n\n" + config
        )

@dp.message(CommandStart())
async def start(message: Message):
    uid = message.from_user.id
    args = message.text.split(maxsplit=1)
    inviter = None

    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            inviter = int(args[1][4:])
        except ValueError:
            inviter = None

    con = db()
    c = con.cursor()
    c.execute("SELECT uid FROM users WHERE uid=?", (uid,))
    exists = c.fetchone()

    if not exists:
        if inviter and inviter != uid:
            c.execute("SELECT uid FROM users WHERE uid=?", (inviter,))
            if c.fetchone():
                c.execute("""
                    INSERT INTO users(uid,username,name,invited_by)
                    VALUES(?,?,?,?)
                """, (
                    uid, message.from_user.username,
                    message.from_user.full_name, inviter
                ))

                c.execute("""
                    UPDATE users SET referrals=referrals+1
                    WHERE uid=?
                """, (inviter,))

                c.execute("""
                    SELECT referrals,rewarded FROM users WHERE uid=?
                """, (inviter,))
                referrals, rewarded = c.fetchone()

                if referrals >= 5 * (rewarded + 1):
                    c.execute("""
                        UPDATE users SET rewarded=rewarded+1
                        WHERE uid=?
                    """, (inviter,))
                    await bot.send_message(
                        inviter,
                        "🎉 تبریک! به یک مرحله جدید دعوت دوستان رسیدی.\n"
                        "پاداش ۵ گیگ با اعتبار ۷ روز برایت در نظر گرفته شد.\n"
                        "برای دریافت کانفیگ با پشتیبانی هماهنگ کن."
                    )
            else:
                c.execute("""
                    INSERT INTO users(uid,username,name)
                    VALUES(?,?,?)
                """, (uid, message.from_user.username,
                      message.from_user.full_name))
        else:
            c.execute("""
                INSERT INTO users(uid,username,name)
                VALUES(?,?,?)
            """, (uid, message.from_user.username,
                  message.from_user.full_name))
    else:
        c.execute("""
            UPDATE users SET username=?,name=? WHERE uid=?
        """, (message.from_user.username,
              message.from_user.full_name, uid))

    con.commit()
    con.close()

    cancel_state(uid)
    await message.answer(
        "🌐 به NOVA CONFIG خوش آمدید!\n\n"
        "🚀 فروشگاه کانفیگ با پلن‌های متنوع\n\n"
        "💎 خدمات ما:\n"
        "🔹 پلن‌های هفتگی و ماهانه\n"
        "🔹 کانفیگ‌های حجمی و نامحدود\n"
        "🔹 ارسال QR یا متن کانفیگ\n"
        "🔹 ثبت و پیگیری سفارش\n"
        "🔹 پشتیبانی تیکتی\n"
        "🔹 کدهای هدیه و دعوت دوستان\n\n"
        "برای شروع یکی از گزینه‌های منو را انتخاب کن.",
        reply_markup=user_menu
    )

@dp.message(Command("admin"))
async def admin_panel(message: Message):
    if not admin(message.from_user.id):
        return
    cancel_state(message.from_user.id)
    await message.answer("⚙️ پنل مدیریت NOVA CONFIG",
                         reply_markup=admin_menu)

# خرید

@dp.message(F.text == "🛒 خرید کانفیگ")
async def buy(message: Message):
    await message.answer("دسته موردنظر را انتخاب کن:", reply_markup=categories())

@dp.callback_query(F.data.startswith("cat:"))
async def choose_category(call: CallbackQuery):
    cat = call.data.split(":")[1]
    con = db()
    c = con.cursor()
    c.execute("""
        SELECT id,title,volume,duration,price
        FROM products WHERE category=? AND active=1
    """, (cat,))
    rows = c.fetchall()
    con.close()

    await call.answer()

    if not rows:
        await call.message.answer("در این دسته فعلاً محصولی موجود نیست.")
        return

    for pid, title, volume, duration, price in rows:
        con = db()
        c = con.cursor()
        c.execute("""
            SELECT COUNT(*) FROM stock
            WHERE product_id=? AND used=0
        """, (pid,))
        count = c.fetchone()[0]
        con.close()

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="🛒 ثبت سفارش",
                callback_data=f"order:{pid}"
            )]
        ])
        await call.message.answer(
            f"📦 {title}\n"
            f"📊 حجم: {volume}\n"
            f"⏳ اعتبار: {duration}\n"
            f"💰 قیمت: {price:,} تومان\n"
            f"📦 موجودی: {count}",
            reply_markup=keyboard
        )

@dp.callback_query(F.data.startswith("order:"))
async def make_order(call: CallbackQuery):
    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("محصول نامعتبر است.")
        return

    tracking = uuid.uuid4().hex[:10].upper()
    con = db()
    c = con.cursor()
    c.execute("SELECT title,price FROM products WHERE id=? AND active=1", (pid,))
    product = c.fetchone()

    if not product:
        con.close()
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return

    title, price = product
    c.execute("""
        INSERT INTO orders(uid,product_id,tracking)
        VALUES(?,?,?)
    """, (call.from_user.id, pid, tracking))
    oid = c.lastrowid
    con.commit()
    con.close()

    cancel_state(call.from_user.id)
    states[call.from_user.id] = {"step": "receipt", "order": oid}

    await call.answer("سفارش ثبت شد.")
    await call.message.answer(
        f"✅ سفارش ثبت شد.\n\n"
        f"محصول: {title}\n"
        f"قیمت: {price:,} تومان\n"
        f"کد پیگیری: {tracking}\n\n"
        "رسید پرداخت را به‌صورت عکس برای ربات ارسال کن."
    )

# رسید پرداخت

@dp.message(F.photo)
async def receive_photo(message: Message):
    uid = message.from_user.id
    state = states.get(uid)

    if not state:
        return

    if state.get("step") == "receipt" and not admin(uid):
        oid = state["order"]
        photo = message.photo[-1].file_id

        con = db()
        c = con.cursor()
        c.execute("""
            UPDATE orders SET receipt=?,status='waiting_admin'
            WHERE id=? AND uid=?
        """, (photo, oid, uid))
        con.commit()
        con.close()
        cancel_state(uid)

        await message.answer("رسید دریافت شد. منتظر بررسی مدیر باش.")
        await bot.send_photo(
            ADMIN_ID, photo,
            caption=f"🧾 رسید سفارش شماره {oid}\n"
                    f"آیدی مشتری: {uid}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="✅ تأیید پرداخت و تحویل",
                    callback_data=f"approve:{oid}"
                )]
            ])
        )
        return

    if admin(uid) and state.get("step") == "stock":
        pid = state["product"]
        photo = message.photo[-1].file_id

        con = db()
        c = con.cursor()
        c.execute("""
            INSERT INTO stock(product_id,photo) VALUES(?,?)
        """, (pid, photo))
        con.commit()
        con.close()
        cancel_state(uid)
        await message.answer("✅ QR به انبار اضافه شد.", reply_markup=admin_menu)

@dp.callback_query(F.data.startswith("approve:"))
async def approve(call: CallbackQuery):
    if not admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return

    try:
        oid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شماره سفارش نامعتبر است.")
        return

    con = db()
    c = con.cursor()
    c.execute("BEGIN IMMEDIATE")
    c.execute("""
        SELECT uid,product_id,status FROM orders WHERE id=?
    """, (oid,))
    order = c.fetchone()

    if not order or order[2] != "waiting_admin":
        con.rollback()
        con.close()
        await call.answer("سفارش قابل تأیید نیست.", show_alert=True)
        return

    uid, pid, _ = order
    c.execute("""
        SELECT id,photo,config FROM stock
        WHERE product_id=? AND used=0 LIMIT 1
    """, (pid,))
    item = c.fetchone()

    if not item:
        c.execute("""
            UPDATE orders SET status='waiting_stock' WHERE id=?
        """, (oid,))
        con.commit()
        con.close()
        await bot.send_message(
            uid,
            "پرداخت بررسی شد، اما موجودی محصول تمام شده است. "
            "سفارش شما در انتظار تأمین موجودی است."
        )
        await call.answer("موجودی انبار تمام شده است.", show_alert=True)
        return

    sid, photo, config = item
    c.execute("UPDATE stock SET used=1 WHERE id=? AND used=0", (sid,))
    if c.rowcount != 1:
        con.rollback()
        con.close()
        await call.answer("خطا در تخصیص موجودی.")
        return

    c.execute("""
        UPDATE orders SET status='delivered',stock_id=?
        WHERE id=?
    """, (sid, oid))
    con.commit()
    con.close()

    try:
        if photo:
            await bot.send_photo(uid, photo, caption="✅ QR کانفیگ شما")
        if config:
            await bot.send_message(uid, "📋 متن کانفیگ:\n\n" + config)
        await bot.send_message(uid, "سفارش شما تحویل داده شد. 🌐")
        await call.message.answer(f"سفارش {oid} تحویل شد.")
        await call.answer("تأیید شد.")
    except Exception:
        logging.exception("Delivery failed")
        await bot.send_message(ADMIN_ID, f"ارسال سفارش {oid} ناموفق بود.")

# سفارش‌های مشتری

@dp.message(F.text == "📦 سفارش‌های من")
async def orders(message: Message):
    con = db()
    c = con.cursor()
    c.execute("""
        SELECT tracking,status FROM orders
        WHERE uid=? ORDER BY id DESC LIMIT 15
    """, (message.from_user.id,))
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("هنوز سفارشی ثبت نکرده‌ای.")
        return

    names = {
        "waiting_receipt": "در انتظار رسید پرداخت",
        "waiting_admin": "در انتظار بررسی مدیر",
        "waiting_stock": "در انتظار موجودی",
        "delivered": "تحویل شده"
    }
    result = "📦 سفارش‌های شما:\n\n"
    for tracking, status in rows:
        result += f"کد: {tracking}\nوضعیت: {names.get(status,status)}\n\n"
    await message.answer(result)

# کد هدیه

@dp.message(F.text == "🎫 کد هدیه")
async def gift_start(message: Message):
    states[message.from_user.id] = {"step": "gift"}
    await message.answer("🎁 لطفاً کد هدیه خود را وارد کن:")

async def check_gift(message: Message, code: str):
    con = db()
    c = con.cursor()
    c.execute("""
        SELECT id,reward,max_uses,used_count,active
        FROM gifts WHERE code=?
    """, (code.upper(),))
    row = c.fetchone()

    if not row:
        con.close()
        await message.answer("❌ این کد هدیه معتبر نیست.")
        return

    gid, reward, maximum, used, active = row

    if not active or used >= maximum:
        con.close()
        await message.answer("❌ ظرفیت استفاده از این کد تکمیل شده است.")
        return

    c.execute("SELECT 1 FROM gift_uses WHERE code_id=? AND uid=?",
              (gid, message.from_user.id))
    if c.fetchone():
        con.close()
        await message.answer("این کد را قبلاً استفاده کرده‌ای.")
        return

    c.execute("INSERT INTO gift_uses(code_id,uid) VALUES(?,?)",
              (gid, message.from_user.id))
    c.execute("UPDATE gifts SET used_count=used_count+1 WHERE id=?", (gid,))
    con.commit()
    con.close()

    await message.answer(
        "🎉 کد هدیه با موفقیت ثبت شد!\n\n"
        f"🎁 جایزه شما:\n{reward}\n\n"
        "برای دریافت جایزه با پشتیبانی هماهنگ کن."
    )
    await bot.send_message(
        ADMIN_ID,
        f"🎁 استفاده از کد هدیه {code.upper()}\n"
        f"کاربر: {message.from_user.id}\n"
        f"جایزه: {reward}"
    )

# دعوت دوستان

@dp.message(F.text == "🎁 دعوت دوستان")
async def referrals(message: Message):
    uid = message.from_user.id
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{uid}"

    con = db()
    c = con.cursor()
    c.execute("SELECT referrals,rewarded FROM users WHERE uid=?", (uid,))
    row = c.fetchone()
    con.close()

    count, rewarded = row if row else (0, 0)
    remaining = 5 - (count % 5)

    await message.answer(
        "🎁 دعوت دوستان NOVA CONFIG\n\n"
        f"👥 تعداد دعوت موفق: {count}\n"
        f"🏆 پاداش‌های ثبت‌شده: {rewarded}\n"
        f"👤 تا مرحله بعد: {remaining} دعوت\n\n"
        f"🔗 لینک اختصاصی شما:\n{link}\n\n"
        "با هر ۵ دعوت معتبر، پاداش ۵ گیگ با اعتبار ۷ روز در نظر گرفته می‌شود."
    )

# پشتیبانی تیکتی

@dp.message(F.text == "📞 پشتیبانی")
async def support_start(message: Message):
    states[message.from_user.id] = {"step": "support"}
    await message.answer(
        "📞 پشتیبانی NOVA CONFIG\n\n"
        "پیام خود را ارسال کن تا برای مدیر تیکت شود."
    )

async def create_ticket(message: Message):
    uid = message.from_user.id
    text = message.text or message.caption or "پیام تصویری"

    con = db()
    c = con.cursor()
    c.execute("""
        INSERT INTO tickets(uid,message) VALUES(?,?)
    """, (uid, text))
    tid = c.lastrowid
    con.commit()
    con.close()

    username = ("@" + message.from_user.username
                if message.from_user.username else "ندارد")

    await message.answer(f"✅ تیکت شماره {tid} ثبت شد.")
    await bot.send_message(
        ADMIN_ID,
        f"🎫 تیکت جدید شماره {tid}\n"
        f"👤 نام: {message.from_user.full_name}\n"
        f"🆔 آیدی عددی: {uid}\n"
        f"🔗 یوزرنیم: {username}\n\n"
        f"💬 پیام:\n{text}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="↩️ پاسخ به تیکت",
                callback_data=f"reply:{tid}"
            )],
            [InlineKeyboardButton(
                text="🔒 بستن تیکت",
                callback_data=f"close:{tid}"
            )]
        ])
    )

@dp.callback_query(F.data.startswith("reply:"))
async def ticket_reply_start(call: CallbackQuery):
    if not admin(call.from_user.id):
        await call.answer("دسترسی ندارید.")
        return

    tid = int(call.data.split(":")[1])
    states[call.from_user.id] = {"step": "reply", "ticket": tid}
    await call.message.answer(f"پاسخ تیکت {tid} را بنویس:")
    await call.answer()

@dp.callback_query(F.data.startswith("close:"))
async def close_ticket(call: CallbackQuery):
    if not admin(call.from_user.id):
        await call.answer("دسترسی ندارید.")
        return

    tid = int(call.data.split(":")[1])
    con = db()
    c = con.cursor()
    c.execute("UPDATE tickets SET status='closed' WHERE id=?", (tid,))
    con.commit()
    con.close()
    await call.message.answer(f"تیکت {tid} بسته شد.")
    await call.answer("بسته شد.")

# پنل مدیریت: افزودن محصول

@dp.message(F.text == "➕ افزودن محصول")
async def add_product(message: Message):
    if not admin(message.from_user.id):
        return
    states[message.from_user.id] = {"step": "product"}
    await message.answer(
        "اطلاعات محصول را دقیقاً در ۵ خط بفرست:\n\n"
        "دسته: weekly یا monthly یا unlimited\n"
        "نام محصول\n"
        "حجم\n"
        "مدت اعتبار\n"
        "قیمت به تومان\n\n"
        "مثال:\nmonthly\n۵ گیگ ماهانه\n۵ گیگ\n۳۰ روز\n60000"
    )

@dp.message(F.text == "📦 افزودن موجودی")
async def stock_start(message: Message):
    if not admin(message.from_user.id):
        return

    con = db()
    c = con.cursor()
    c.execute("SELECT id,title FROM products WHERE active=1")
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("اول یک محصول بساز.")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=title, callback_data=f"stock:{pid}")]
        for pid, title in rows
    ])
    await message.answer("موجودی را برای کدام محصول اضافه می‌کنی؟",
                         reply_markup=keyboard)

@dp.callback_query(F.data.startswith("stock:"))
async def stock_choose(call: CallbackQuery):
    if not admin(call.from_user.id):
        await call.answer("دسترسی ندارید.")
        return

    pid = int(call.data.split(":")[1])
    states[call.from_user.id] = {"step": "stock", "product": pid}
    await call.message.answer(
        "عکس QR یا متن کانفیگ را ارسال کن."
    )
    await call.answer()

# کد هدیه مدیر

@dp.message(F.text == "🎁 ساخت کد هدیه")
async def create_gift_start(message: Message):
    if not admin(message.from_user.id):
        return
    states[message.from_user.id] = {"step": "newgift"}
    await message.answer(
        "اطلاعات کد را در ۳ خط بفرست:\n\n"
        "کد\n"
        "جایزه دلخواه\n"
        "حداکثر تعداد استفاده\n\n"
        "مثال:\nNOVA5GB\n۵ گیگ کانفیگ با اعتبار ۷ روز\n5"
    )

# موجودی

@dp.message(F.text == "📊 موجودی انبار")
async def inventory(message: Message):
    if not admin(message.from_user.id):
        return

    con = db()
    c = con.cursor()
    c.execute("""
        SELECT p.title,COUNT(s.id)
        FROM products p LEFT JOIN stock s
        ON p.id=s.product_id AND s.used=0
        WHERE p.active=1 GROUP BY p.id
    """)
    rows = c.fetchall()
    con.close()

    result = "📊 موجودی انبار:\n\n"
    for title, count in rows:
        result += f"{title}: {count}\n"
    await message.answer(result)

@dp.message(F.text == "📋 سفارش‌های در انتظار")
async def pending(message: Message):
    if not admin(message.from_user.id):
        return

    con = db()
    c = con.cursor()
    c.execute("""
        SELECT id,uid,product_id FROM orders
        WHERE status='waiting_admin' ORDER BY id DESC LIMIT 20
    """)
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("سفارش در انتظاری وجود ندارد.")
        return

    for oid, uid, pid in rows:
        await message.answer(
            f"سفارش: {oid}\nآیدی مشتری: {uid}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="✅ تأیید و تحویل",
                    callback_data=f"approve:{oid}"
                )]
            ])
        )

@dp.message(F.text == "🎫 تیکت‌های باز")
async def open_tickets(message: Message):
    if not admin(message.from_user.id):
        return

    con = db()
    c = con.cursor()
    c.execute("""
        SELECT id,uid,message FROM tickets
        WHERE status='open' ORDER BY id DESC LIMIT 20
    """)
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("تیکت بازی وجود ندارد.")
        return

    for tid, uid, text in rows:
        await message.answer(
            f"🎫 تیکت {tid}\n"
            f"🆔 مشتری: {uid}\n"
            f"💬 {text}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="↩️ پاسخ",
                    callback_data=f"reply:{tid}"
                )],
                [InlineKeyboardButton(
                    text="🔒 بستن",
                    callback_data=f"close:{tid}"
                )]
            ])
        )

# دریافت متن‌های مرحله‌ای

@dp.message(F.text)
async def text_steps(message: Message):
    uid = message.from_user.id
    state = states.get(uid)
    if not state:
        return

    step = state.get("step")
    text = message.text.strip()

    if step == "gift":
        cancel_state(uid)
        await check_gift(message, text)
        return

    if step == "support":
        cancel_state(uid)
        await create_ticket(message)
        return

    if not admin(uid):
        return

    if step == "reply":
        tid = state["ticket"]
        con = db()
        c = con.cursor()
        c.execute("SELECT uid,status FROM tickets WHERE id=?", (tid,))
        row = c.fetchone()
        con.close()

        cancel_state(uid)
        if not row or row[1] != "open":
            await message.answer("تیکت پیدا نشد یا بسته شده.")
            return

        try:
            await bot.send_message(
                row[0],
                f"📩 پاسخ پشتیبانی به تیکت {tid}:\n\n{text}"
            )
            await message.answer("✅ پاسخ برای مشتری ارسال شد.")
        except Exception:
            await message.answer("ارسال نشد؛ مشتری باید ابتدا ربات را استارت کرده باشد.")
        return

    if step == "product":
        parts = text.splitlines()
        if len(parts) != 5 or parts[0] not in (
            "weekly", "monthly", "unlimited"
        ):
            await message.answer("فرمت اشتباه است. پنج خط طبق نمونه بفرست.")
            return
        try:
            price = int(parts[4].replace(",", ""))
            if price < 0:
                raise ValueError
        except ValueError:
            await message.answer("قیمت باید عدد باشد.")
            return

        con = db()
        c = con.cursor()
        c.execute("""
            INSERT INTO products(category,title,volume,duration,price)
            VALUES(?,?,?,?,?)
        """, (parts[0], parts[1], parts[2], parts[3], price))
        con.commit()
        con.close()
        cancel_state(uid)
        await message.answer("✅ محصول ساخته شد.", reply_markup=admin_menu)
        return

    if step == "newgift":
        parts = text.splitlines()
        if len(parts) != 3:
            await message.answer("سه خط طبق نمونه بفرست.")
            return
        try:
            maximum = int(parts[2])
            if maximum <= 0:
                raise ValueError
        except ValueError:
            await message.answer("تعداد باید عددی بیشتر از صفر باشد.")
            return

        code = parts[0].upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
            await message.answer("کد فقط شامل حروف انگلیسی و عدد باشد.")
            return

        try:
            con = db()
            c = con.cursor()
            c.execute("""
                INSERT INTO gifts(code,reward,max_uses)
                VALUES(?,?,?)
            """, (code, parts[1], maximum))
            con.commit()
            con.close()
            cancel_state(uid)
            await message.answer(
                f"✅ کد هدیه ساخته شد.\n"
                f"کد: {code}\n"
                f"جایزه: {parts[1]}\n"
                f"ظرفیت: {maximum} نفر",
                reply_markup=admin_menu
            )
        except sqlite3.IntegrityError:
            await message.answer("این کد قبلاً ساخته شده است.")
        return

    if step == "stock":
        pid = state["product"]
        con = db()
        c = con.cursor()
        c.execute("""
            INSERT INTO stock(product_id,config) VALUES(?,?)
        """, (pid, text))
        con.commit()
        con.close()
        cancel_state(uid)
        await message.answer("✅ متن کانفیگ به انبار اضافه شد.",
                             reply_markup=admin_menu)
        return

@dp.message(F.text == "🔙 بازگشت")
async def back(message: Message):
    cancel_state(message.from_user.id)
    await message.answer("به منوی اصلی برگشتی.", reply_markup=user_menu)

@dp.message(Command("cancel"))
async def cancel(message: Message):
    cancel_state(message.from_user.id)
    await message.answer("عملیات لغو شد.")

async def main():
    init_db()
    logging.info("NOVA CONFIG started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
