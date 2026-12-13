
import os
import re
import uuid
import asyncio
import logging
import sqlite3

from aiogram import Bot, Dispatcher, F, BaseMiddleware
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, TelegramObject,
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
DB = "nova_config.db"

if not TOKEN or ADMIN_ID <= 0:
    raise RuntimeError("BOT_TOKEN و ADMIN_ID تنظیم نشده‌اند.")

bot = Bot(TOKEN)
dp = Dispatcher()
states = {}

CATEGORIES = {
    "weekly": "📅 هفتگی",
    "monthly": "📅 ماهانه",
    "unlimited": "♾️ نامحدود"
}

SETTINGS = {
    "global": "کل خدمات کاربران",
    "buy": "خرید کانفیگ",
    "prices": "مدیریت قیمت‌ها",
    "gift": "کد هدیه",
    "referrals": "دعوت دوستان",
    "support": "پشتیبانی",
    "orders": "سفارش‌های من",
    "guide": "راهنمای خرید"
}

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
        [KeyboardButton(text="💰 مدیریت قیمت‌ها")],
        [KeyboardButton(text="➕ افزودن محصول")],
        [KeyboardButton(text="📦 افزودن موجودی")],
        [KeyboardButton(text="🎁 ساخت کد هدیه")],
        [KeyboardButton(text="📊 موجودی انبار")],
        [KeyboardButton(text="📋 سفارش‌های در انتظار")],
        [KeyboardButton(text="🎫 تیکت‌های باز")],
        [KeyboardButton(text="👥 مدیریت مدیران")],
        [KeyboardButton(text="⚙️ مدیریت ربات")],
        [KeyboardButton(text="🔙 بازگشت")]
    ],
    resize_keyboard=True
)


# ---------------- دیتابیس ----------------

def db():
    con = sqlite3.connect(DB, timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    return con


def init_db():
    con = db()
    c = con.cursor()

    c.execute("""
    CREATE TABLE IF NOT EXISTS users(
        uid INTEGER PRIMARY KEY,
        username TEXT,
        name TEXT,
        invited_by INTEGER,
        referrals INTEGER DEFAULT 0,
        rewarded INTEGER DEFAULT 0
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS admins(
        uid INTEGER PRIMARY KEY,
        added_by INTEGER
    )
    """)

    c.execute(
        "INSERT OR IGNORE INTO admins(uid,added_by) VALUES(?,?)",
        (ADMIN_ID, ADMIN_ID)
    )

    c.execute("""
    CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        title TEXT NOT NULL,
        volume TEXT NOT NULL,
        duration TEXT NOT NULL,
        price INTEGER NOT NULL,
        active INTEGER DEFAULT 1
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS stock(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL,
        photo TEXT,
        config TEXT,
        used INTEGER DEFAULT 0
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS orders(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uid INTEGER,
        product_id INTEGER,
        tracking TEXT UNIQUE,
        price INTEGER DEFAULT 0,
        status TEXT DEFAULT 'waiting_receipt',
        receipt TEXT,
        stock_id INTEGER
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS gifts(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE,
        reward TEXT,
        max_uses INTEGER,
        used_count INTEGER DEFAULT 0,
        active INTEGER DEFAULT 1
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS gift_uses(
        code_id INTEGER,
        uid INTEGER,
        UNIQUE(code_id,uid)
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS tickets(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uid INTEGER,
        message TEXT,
        status TEXT DEFAULT 'open'
    )
    """)

    c.execute("PRAGMA table_info(orders)")
    columns = [r[1] for r in c.fetchall()]
    if "price" not in columns:
        c.execute(
            "ALTER TABLE orders ADD COLUMN price INTEGER DEFAULT 0"
        )

    # تنظیمات جدید؛ اطلاعات قبلی دست‌نخورده می‌ماند.
    c.execute("""
    CREATE TABLE IF NOT EXISTS bot_settings(
        setting TEXT PRIMARY KEY,
        enabled INTEGER NOT NULL DEFAULT 1
    )
    """)

    for key in SETTINGS:
        c.execute("""
            INSERT OR IGNORE INTO bot_settings(setting,enabled)
            VALUES(?,1)
        """, (key,))

    con.commit()
    con.close()


# ---------------- مدیران ----------------

def get_admin_ids():
    con = db()
    c = con.cursor()
    c.execute("SELECT uid FROM admins")
    result = {r[0] for r in c.fetchall()}
    con.close()
    result.add(ADMIN_ID)
    return result


def is_admin(uid):
    if uid == ADMIN_ID:
        return True
    con = db()
    c = con.cursor()
    c.execute("SELECT 1 FROM admins WHERE uid=?", (uid,))
    result = c.fetchone() is not None
    con.close()
    return result


async def notify_admins(text, reply_markup=None):
    for aid in get_admin_ids():
        try:
            await bot.send_message(
                aid, text, reply_markup=reply_markup
            )
        except Exception:
            logging.exception("Admin notification failed")


async def notify_admins_photo(photo, caption, reply_markup=None):
    for aid in get_admin_ids():
        try:
            await bot.send_photo(
                aid, photo,
                caption=caption,
                reply_markup=reply_markup
            )
        except Exception:
            logging.exception("Admin photo notification failed")


def clear_state(uid):
    states.pop(uid, None)


# ---------------- تنظیمات ربات ----------------

def setting_enabled(name):
    con = db()
    c = con.cursor()
    c.execute(
        "SELECT enabled FROM bot_settings WHERE setting=?",
        (name,)
    )
    row = c.fetchone()
    con.close()
    return bool(row[0]) if row else True


def set_setting(name, value):
    con = db()
    c = con.cursor()
    c.execute("""
        INSERT INTO bot_settings(setting,enabled)
        VALUES(?,?)
        ON CONFLICT(setting)
        DO UPDATE SET enabled=excluded.enabled
    """, (name, int(value)))
    con.commit()
    con.close()


def settings_keyboard():
    rows = []

    for key, title in SETTINGS.items():
        status = "🟢 روشن" if setting_enabled(key) else "🔴 خاموش"
        rows.append([
            InlineKeyboardButton(
                text=f"{title} | {status}",
                callback_data=f"setting:{key}"
            )
        ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def user_access(message, section=None):
    uid = message.from_user.id

    if is_admin(uid):
        return True

    if not setting_enabled("global"):
        await message.answer(
            "🔴 خدمات JUMP VPN موقتاً غیرفعال است.\n"
            "لطفاً بعداً مراجعه کن."
        )
        return False

    if section and not setting_enabled(section):
        await message.answer(
            "⛔ این بخش موقتاً غیرفعال شده است."
        )
        return False

    return True


@dp.message(F.text == "⚙️ مدیریت ربات")
async def bot_settings_panel(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("⛔ فقط مدیر اصلی اجازه دارد.")
        return

    await message.answer(
        "⚙️ مدیریت ربات JUMP VPN\n\n"
        "برای روشن یا خاموش‌کردن هر بخش روی آن بزن:",
        reply_markup=settings_keyboard()
    )


@dp.callback_query(F.data.startswith("setting:"))
async def change_setting(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        await call.answer("فقط مدیر اصلی مجاز است.", show_alert=True)
        return

    key = call.data.split(":", 1)[1]

    if key not in SETTINGS:
        await call.answer("تنظیم نامعتبر است.", show_alert=True)
        return

    value = not setting_enabled(key)
    set_setting(key, value)

    await call.message.edit_reply_markup(
        reply_markup=settings_keyboard()
    )
    await call.answer(
        "بخش روشن شد." if value else "بخش خاموش شد."
    )


# ---------------- شروع ربات ----------------

@dp.message(CommandStart())
async def start(message: Message):
    uid = message.from_user.id

    if not await user_access(message):
        return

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
        valid_inviter = None

        if inviter and inviter != uid:
            c.execute("SELECT uid FROM users WHERE uid=?", (inviter,))
            if c.fetchone():
                valid_inviter = inviter

        c.execute("""
            INSERT INTO users(uid,username,name,invited_by)
            VALUES(?,?,?,?)
        """, (
            uid, message.from_user.username,
            message.from_user.full_name, valid_inviter
        ))

        if valid_inviter:
            c.execute("""
                UPDATE users SET referrals=referrals+1 WHERE uid=?
            """, (valid_inviter,))

            c.execute("""
                SELECT referrals,rewarded FROM users WHERE uid=?
            """, (valid_inviter,))
            referrals, rewarded = c.fetchone()

            if referrals >= 5 * (rewarded + 1):
                c.execute("""
                    UPDATE users SET rewarded=rewarded+1 WHERE uid=?
                """, (valid_inviter,))
                await bot.send_message(
                    valid_inviter,
                    "🎉 پاداش دعوت شما ثبت شد: ۵ گیگ با اعتبار ۷ روز.\n"
                    "برای دریافت با پشتیبانی هماهنگ کن."
                )
                await notify_admins(
                    f"🎁 پاداش دعوت\nکاربر: {valid_inviter}\n"
                    f"تعداد دعوت: {referrals}"
                )
    else:
        c.execute("""
            UPDATE users SET username=?,name=? WHERE uid=?
        """, (
            message.from_user.username,
            message.from_user.full_name,
            uid
        ))

    con.commit()
    con.close()
    clear_state(uid)

    await message.answer(
        "🌐 به JUMP VPN خوش آمدید!\n\n"
        "🚀 فروشگاه کانفیگ با پلن‌های متنوع\n"
        "🔹 پلن‌های هفتگی و ماهانه\n"
        "🔹 کانفیگ حجمی و نامحدود\n"
        "🔹 ارسال QR یا متن کانفیگ\n"
        "🔹 ثبت و پیگیری سفارش\n"
        "🔹 پشتیبانی و کد هدیه\n\n"
        "برای شروع یکی از گزینه‌های منو را انتخاب کن.",
        reply_markup=user_menu
    )


# ---------------- پنل مدیریت ----------------

@dp.message(Command("admin"))
async def admin_panel(message: Message):
    if not is_admin(message.from_user.id):
        return

    clear_state(message.from_user.id)
    await message.answer(
        "⚙️ پنل مدیریت JUMP VPN",
        reply_markup=admin_menu
    )


# ---------------- مدیریت مدیران ----------------

@dp.message(F.text == "👥 مدیریت مدیران")
async def admin_management(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("⛔ فقط مدیر اصلی مجاز است.")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="➕ افزودن مدیر", callback_data="admin_add"
        )],
        [InlineKeyboardButton(
            text="📋 فهرست مدیران", callback_data="admin_list"
        )]
    ])
    await message.answer("👥 مدیریت مدیران", reply_markup=keyboard)


@dp.callback_query(F.data == "admin_add")
async def admin_add_start(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        await call.answer("فقط مدیر اصلی مجاز است.", show_alert=True)
        return

    states[call.from_user.id] = {"step": "add_admin"}
    await call.message.answer("آیدی عددی مدیر جدید را بفرست:")
    await call.answer()


@dp.callback_query(F.data == "admin_list")
async def admin_list(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        await call.answer("فقط مدیر اصلی مجاز است.", show_alert=True)
        return

    for uid in sorted(get_admin_ids()):
        if uid == ADMIN_ID:
            await call.message.answer(
                f"👑 مدیر اصلی\n🆔 {uid}\nقابل حذف نیست."
            )
        else:
            keyboard = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="🗑 حذف مدیر",
                    callback_data=f"admin_remove:{uid}"
                )
            ]])
            await call.message.answer(
                f"👤 مدیر\n🆔 {uid}",
                reply_markup=keyboard
            )
    await call.answer()


@dp.callback_query(F.data.startswith("admin_remove:"))
async def admin_remove(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        await call.answer("فقط مدیر اصلی مجاز است.", show_alert=True)
        return

    try:
        uid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("آیدی نامعتبر است.")
        return

    if uid == ADMIN_ID:
        await call.answer("مدیر اصلی قابل حذف نیست.", show_alert=True)
        return

    con = db()
    c = con.cursor()
    c.execute("DELETE FROM admins WHERE uid=?", (uid,))
    deleted = c.rowcount
    con.commit()
    con.close()

    if deleted:
        await call.message.answer(f"مدیر {uid} حذف شد.")
        try:
            await bot.send_message(
                uid, "دسترسی مدیریت شما حذف شد."
            )
        except Exception:
            pass
    else:
        await call.message.answer("این مدیر وجود ندارد.")

    await call.answer("انجام شد.")


# ---------------- مدیریت قیمت‌ها ----------------

async def send_price_panel(message):
    con = db()
    c = con.cursor()
    c.execute("""
        SELECT id,title,volume,duration,price,active
        FROM products ORDER BY id DESC
    """)
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("هنوز محصولی نساخته‌ای.")
        return

    await message.answer("💰 محصولات و قیمت‌های JUMP VPN:")

    for pid, title, volume, duration, price, active in rows:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="💰 تغییر قیمت",
                callback_data=f"editprice:{pid}"
            )],
            [
                InlineKeyboardButton(
                    text="✏️ ویرایش مشخصات",
                    callback_data=f"editproduct:{pid}"
                ),
                InlineKeyboardButton(
                    text="🔄 فعال/غیرفعال",
                    callback_data=f"toggle:{pid}"
                )
            ],
            [InlineKeyboardButton(
                text="🗑 حذف",
                callback_data=f"delete:{pid}"
            )]
        ])

        await message.answer(
            f"📦 {title}\n"
            f"📊 حجم: {volume}\n"
            f"⏳ اعتبار: {duration}\n"
            f"💰 قیمت: {price:,} تومان\n"
            f"وضعیت: {'فعال 🟢' if active else 'غیرفعال 🔴'}",
            reply_markup=keyboard
        )


@dp.message(F.text == "💰 مدیریت قیمت‌ها")
async def price_panel(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return

    clear_state(message.from_user.id)
    await send_price_panel(message)


@dp.callback_query(F.data.startswith("editprice:"))
async def edit_price_start(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return

    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شناسه نامعتبر است.")
        return

    con = db()
    c = con.cursor()
    c.execute("SELECT title,price FROM products WHERE id=?", (pid,))
    product = c.fetchone()
    con.close()

    if not product:
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return

    states[call.from_user.id] = {
        "step": "edit_price", "product": pid
    }

    await call.message.answer(
        f"💰 تغییر قیمت: {product[0]}\n"
        f"قیمت فعلی: {product[1]:,} تومان\n\n"
        "قیمت جدید را به عدد بفرست.\n"
        "مثال: 85000\n"
        "برای لغو /cancel"
    )
    await call.answer()


@dp.callback_query(F.data.startswith("editproduct:"))
async def edit_product_start(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return

    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شناسه نامعتبر است.")
        return

    con = db()
    c = con.cursor()
    c.execute("""
        SELECT category,title,volume,duration
        FROM products WHERE id=?
    """, (pid,))
    product = c.fetchone()
    con.close()

    if not product:
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return

    states[call.from_user.id] = {
        "step": "edit_product", "product": pid
    }
    await call.message.answer(
        "مشخصات جدید را در ۴ خط بفرست:\n"
        "weekly یا monthly یا unlimited\n"
        "نام محصول\nحجم\nمدت اعتبار"
    )
    await call.answer()


@dp.callback_query(F.data.startswith("toggle:"))
async def toggle_product(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return

    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شناسه نامعتبر است.")
        return

    con = db()
    c = con.cursor()
    c.execute("""
        UPDATE products
        SET active=CASE WHEN active=1 THEN 0 ELSE 1 END
        WHERE id=?
    """, (pid,))
    changed = c.rowcount
    con.commit()
    con.close()

    if not changed:
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return

    await call.answer("وضعیت محصول تغییر کرد.")
    await send_price_panel(call.message)


@dp.callback_query(F.data.startswith("delete:"))
async def delete_product(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return

    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شناسه نامعتبر است.")
        return

    con = db()
    c = con.cursor()
    c.execute("SELECT COUNT(*) FROM orders WHERE product_id=?", (pid,))
    has_orders = c.fetchone()[0]

    if has_orders:
        c.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
        result = "محصول سفارش قبلی دارد؛ غیرفعال شد."
    else:
        c.execute("DELETE FROM stock WHERE product_id=?", (pid,))
        c.execute("DELETE FROM products WHERE id=?", (pid,))
        result = "محصول حذف شد."

    con.commit()
    con.close()
    await call.answer(result, show_alert=True)
    await send_price_panel(call.message)


# ---------------- خرید ----------------

def category_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=name, callback_data=f"cat:{key}"
        )]
        for key, name in CATEGORIES.items()
    ])


@dp.message(F.text == "🛒 خرید کانفیگ")
async def buy(message: Message):
    if not await user_access(message, "buy"):
        return
    await message.answer(
        "دسته موردنظر را انتخاب کن:",
        reply_markup=category_keyboard()
    )


async def show_products(message, category):
    con = db()
    c = con.cursor()
    c.execute("""
        SELECT id,title,volume,duration,price
        FROM products
        WHERE category=? AND active=1
        ORDER BY id
    """, (category,))
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("فعلاً محصولی در این دسته وجود ندارد.")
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

        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="🛒 ثبت سفارش",
                callback_data=f"order:{pid}"
            )
        ]])

        await message.answer(
            f"📦 {title}\n"
            f"📊 حجم: {volume}\n"
            f"⏳ اعتبار: {duration}\n"
            f"💰 قیمت: {price:,} تومان\n"
            f"📦 موجودی: {count}",
            reply_markup=keyboard
        )


@dp.callback_query(F.data.startswith("cat:"))
async def choose_category(call: CallbackQuery):
    if not setting_enabled("global") or not setting_enabled("buy"):
        await call.answer("خرید موقتاً غیرفعال است.", show_alert=True)
        return

    cat = call.data.split(":")[1]
    if cat not in CATEGORIES:
        await call.answer("دسته نامعتبر است.")
        return

    await call.answer()
    await show_products(call.message, cat)


@dp.callback_query(F.data.startswith("order:"))
async def make_order(call: CallbackQuery):
    if not setting_enabled("global") or not setting_enabled("buy"):
        await call.answer("خرید موقتاً غیرفعال است.", show_alert=True)
        return

    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("محصول نامعتبر است.")
        return

    con = db()
    c = con.cursor()
    c.execute("""
        SELECT title,price FROM products
        WHERE id=? AND active=1
    """, (pid,))
    product = c.fetchone()

    if not product:
        con.close()
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return

    title, price = product
    tracking = uuid.uuid4().hex[:10].upper()

    c.execute("""
        INSERT INTO orders(uid,product_id,tracking,price)
        VALUES(?,?,?,?)
    """, (call.from_user.id, pid, tracking, price))
    oid = c.lastrowid
    con.commit()
    con.close()

    states[call.from_user.id] = {
        "step": "receipt", "order": oid
    }

    await call.answer("سفارش ثبت شد.")
    await call.message.answer(
        f"✅ سفارش ثبت شد.\n\n"
        f"محصول: {title}\n"
        f"قیمت: {price:,} تومان\n"
        f"کد پیگیری: {tracking}\n\n"
        "رسید پرداخت را به‌صورت عکس ارسال کن."
    )


# ---------------- دریافت عکس و رسید ----------------

@dp.message(F.photo)
async def receive_photo(message: Message):
    uid = message.from_user.id
    state = states.get(uid)

    if not state:
        return

    if state.get("step") == "receipt" and not is_admin(uid):
        oid = state["order"]
        photo = message.photo[-1].file_id

        con = db()
        c = con.cursor()
        c.execute("""
            UPDATE orders SET receipt=?,status='waiting_admin'
            WHERE id=? AND uid=? AND status='waiting_receipt'
        """, (photo, oid, uid))
        changed = c.rowcount
        con.commit()
        con.close()
        clear_state(uid)

        if not changed:
            await message.answer("این سفارش دیگر منتظر رسید نیست.")
            return

        await message.answer("رسید دریافت شد؛ منتظر بررسی مدیر باش.")

        await notify_admins_photo(
            photo,
            f"🧾 رسید سفارش {oid}\n🆔 مشتری: {uid}",
            InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="✅ تأیید پرداخت و تحویل",
                    callback_data=f"approve:{oid}"
                )
            ]])
        )
        return

    if is_admin(uid) and state.get("step") == "stock":
        pid = state["product"]
        photo = message.photo[-1].file_id

        con = db()
        c = con.cursor()
        c.execute(
            "INSERT INTO stock(product_id,photo) VALUES(?,?)",
            (pid, photo)
        )
        con.commit()
        con.close()

        clear_state(uid)
        await message.answer(
            "✅ QR به انبار اضافه شد.",
            reply_markup=admin_menu
        )


@dp.callback_query(F.data.startswith("approve:"))
async def approve(call: CallbackQuery):
    if not is_admin(call.from_user.id):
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

    uid, pid, status = order

    c.execute("""
        SELECT id,photo,config FROM stock
        WHERE product_id=? AND used=0 LIMIT 1
    """, (pid,))
    item = c.fetchone()

    if not item:
        c.execute(
            "UPDATE orders SET status='waiting_stock' WHERE id=?",
            (oid,)
        )
        con.commit()
        con.close()
        await bot.send_message(
            uid,
            "پرداخت بررسی شد، اما موجودی تمام شده است. "
            "سفارش در انتظار تأمین موجودی است."
        )
        await call.answer("موجودی تمام شده است.", show_alert=True)
        return

    sid, photo, config = item

    c.execute(
        "UPDATE stock SET used=1 WHERE id=? AND used=0",
        (sid,)
    )

    if c.rowcount != 1:
        con.rollback()
        con.close()
        await call.answer("خطا در تخصیص موجودی.")
        return

    c.execute("""
        UPDATE orders SET status='delivered',stock_id=? WHERE id=?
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
        await notify_admins(
            f"ارسال سفارش {oid} ناموفق بود؛ بررسی دستی لازم است."
        )


# ---------------- سفارش‌های مشتری ----------------

@dp.message(F.text == "📦 سفارش‌های من")
async def my_orders(message: Message):
    if not await user_access(message, "orders"):
        return

    con = db()
    c = con.cursor()
    c.execute("""
        SELECT tracking,status,price FROM orders
        WHERE uid=? ORDER BY id DESC LIMIT 15
    """, (message.from_user.id,))
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("هنوز سفارشی ثبت نکرده‌ای.")
        return

    labels = {
        "waiting_receipt": "در انتظار رسید",
        "waiting_admin": "در انتظار بررسی مدیر",
        "waiting_stock": "در انتظار موجودی",
        "delivered": "تحویل شده"
    }

    result = "📦 سفارش‌های شما:\n\n"
    for tracking, status, price in rows:
        result += (
            f"کد: {tracking}\n"
            f"قیمت: {price:,} تومان\n"
            f"وضعیت: {labels.get(status, status)}\n\n"
        )

    await message.answer(result)


# ---------------- کد هدیه ----------------

@dp.message(F.text == "🎫 کد هدیه")
async def gift_start(message: Message):
    if not await user_access(message, "gift"):
        return
    states[message.from_user.id] = {"step": "gift"}
    await message.answer("🎁 کد هدیه خود را وارد کن:")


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
        await message.answer("❌ کد هدیه اشتباه است.")
        return

    gid, reward, maximum, used, active = row

    if not active or used >= maximum:
        con.close()
        await message.answer("❌ ظرفیت کد هدیه تکمیل شده است.")
        return

    try:
        c.execute(
            "INSERT INTO gift_uses(code_id,uid) VALUES(?,?)",
            (gid, message.from_user.id)
        )
    except sqlite3.IntegrityError:
        con.close()
        await message.answer("این کد را قبلاً استفاده کرده‌ای.")
        return

    c.execute("""
        UPDATE gifts SET used_count=used_count+1
        WHERE id=? AND used_count<?
    """, (gid, maximum))

    if c.rowcount != 1:
        con.rollback()
        con.close()
        await message.answer("ظرفیت کد تکمیل شده است.")
        return

    con.commit()
    con.close()

    await message.answer(
        f"🎉 کد هدیه ثبت شد!\n\n🎁 جایزه: {reward}\n\n"
        "برای دریافت جایزه با پشتیبانی هماهنگ کن."
    )

    await notify_admins(
        f"🎁 استفاده از کد {code.upper()}\n"
        f"کاربر: {message.from_user.id}\nجایزه: {reward}"
    )


# ---------------- دعوت دوستان ----------------

@dp.message(F.text == "🎁 دعوت دوستان")
async def referrals(message: Message):
    if not await user_access(message, "referrals"):
        return

    uid = message.from_user.id
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{uid}"

    con = db()
    c = con.cursor()
    c.execute(
        "SELECT referrals,rewarded FROM users WHERE uid=?",
        (uid,)
    )
    row = c.fetchone()
    con.close()

    count, rewarded = row if row else (0, 0)
    remaining = 5 - (count % 5)

    await message.answer(
        "🎁 دعوت دوستان JUMP VPN\n\n"
        f"👥 دعوت موفق: {count}\n"
        f"🏆 مراحل پاداش: {rewarded}\n"
        f"👤 تا پاداش بعدی: {remaining}\n\n"
        f"🔗 لینک اختصاصی:\n{link}\n\n"
        "هر ۵ دعوت معتبر، پاداش ۵ گیگ با اعتبار ۷ روز دارد."
    )


# ---------------- پشتیبانی ----------------

@dp.message(F.text == "📞 پشتیبانی")
async def support_start(message: Message):
    if not await user_access(message, "support"):
        return

    states[message.from_user.id] = {"step": "support"}
    await message.answer(
        "📞 پشتیبانی JUMP VPN\n\n"
        "پیام خود را ارسال کن تا برای مدیر تیکت شود."
    )


async def create_ticket(message: Message):
    uid = message.from_user.id
    text_value = message.text or message.caption or "پیام مشتری"

    con = db()
    c = con.cursor()
    c.execute(
        "INSERT INTO tickets(uid,message) VALUES(?,?)",
        (uid, text_value)
    )
    tid = c.lastrowid
    con.commit()
    con.close()

    username = (
        "@" + message.from_user.username
        if message.from_user.username else "ندارد"
    )

    await message.answer(f"✅ تیکت شماره {tid} ثبت شد.")

    await notify_admins(
        f"🎫 تیکت جدید {tid}\n"
        f"👤 نام: {message.from_user.full_name}\n"
        f"🆔 آیدی: {uid}\n"
        f"🔗 یوزرنیم: {username}\n\n"
        f"💬 پیام:\n{text_value}",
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
async def reply_start(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.")
        return

    try:
        tid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شماره تیکت نامعتبر است.")
        return

    states[call.from_user.id] = {
        "step": "reply", "ticket": tid
    }
    await call.message.answer(f"پاسخ تیکت {tid} را بنویس:")
    await call.answer()


@dp.callback_query(F.data.startswith("close:"))
async def close_ticket(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.")
        return

    try:
        tid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شماره تیکت نامعتبر است.")
        return

    con = db()
    c = con.cursor()
    c.execute(
        "UPDATE tickets SET status='closed' WHERE id=?",
        (tid,)
    )
    con.commit()
    con.close()

    await call.message.answer(f"تیکت {tid} بسته شد.")
    await call.answer("بسته شد.")


@dp.message(F.text == "🎫 تیکت‌های باز")
async def open_tickets(message: Message):
    if not is_admin(message.from_user.id):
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

    for tid, uid, text_value in rows:
        await message.answer(
            f"🎫 تیکت {tid}\n🆔 مشتری: {uid}\n💬 {text_value}",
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


# ---------------- افزودن محصول ----------------

@dp.message(F.text == "➕ افزودن محصول")
async def add_product(message: Message):
    if not is_admin(message.from_user.id):
        return

    states[message.from_user.id] = {"step": "new_product"}
    await message.answer(
        "اطلاعات محصول را در ۵ خط بفرست:\n\n"
        "دسته: weekly یا monthly یا unlimited\n"
        "نام محصول\nحجم\nمدت اعتبار\nقیمت به تومان\n\n"
        "مثال:\nmonthly\n۵ گیگ ماهانه\n۵ گیگ\n۳۰ روز\n60000"
    )


# ---------------- افزودن موجودی ----------------

@dp.message(F.text == "📦 افزودن موجودی")
async def stock_start(message: Message):
    if not is_admin(message.from_user.id):
        return

    con = db()
    c = con.cursor()
    c.execute("SELECT id,title FROM products WHERE active=1")
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("ابتدا محصول بساز.")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=title, callback_data=f"stock:{pid}"
        )]
        for pid, title in rows
    ])

    await message.answer(
        "موجودی برای کدام محصول؟",
        reply_markup=keyboard
    )


@dp.callback_query(F.data.startswith("stock:"))
async def stock_choose(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.")
        return

    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("محصول نامعتبر است.")
        return

    states[call.from_user.id] = {
        "step": "stock", "product": pid
    }
    await call.message.answer("عکس QR یا متن کانفیگ را ارسال کن.")
    await call.answer()


# ---------------- ساخت کد هدیه ----------------

@dp.message(F.text == "🎁 ساخت کد هدیه")
async def gift_create_start(message: Message):
    if not is_admin(message.from_user.id):
        return

    states[message.from_user.id] = {"step": "new_gift"}
    await message.answer(
        "اطلاعات کد را در ۳ خط بفرست:\n\n"
        "کد\nجایزه دلخواه\nحداکثر تعداد استفاده\n\n"
        "مثال:\nJUMP5GB\n۵ گیگ با اعتبار ۷ روز\n5"
    )


# ---------------- موجودی انبار ----------------

@dp.message(F.text == "📊 موجودی انبار")
async def inventory(message: Message):
    if not is_admin(message.from_user.id):
        return

    con = db()
    c = con.cursor()
    c.execute("""
        SELECT p.title,COUNT(s.id)
        FROM products p
        LEFT JOIN stock s
        ON p.id=s.product_id AND s.used=0
        GROUP BY p.id
    """)
    rows = c.fetchall()
    con.close()

    result = "📊 موجودی انبار:\n\n"
    for title, count in rows:
        result += f"{title}: {count}\n"

    await message.answer(result)


@dp.message(F.text == "📋 سفارش‌های در انتظار")
async def pending_orders(message: Message):
    if not is_admin(message.from_user.id):
        return

    con = db()
    c = con.cursor()
    c.execute("""
        SELECT id,uid FROM orders
        WHERE status='waiting_admin'
        ORDER BY id DESC LIMIT 20
    """)
    rows = c.fetchall()
    con.close()

    if not rows:
        await message.answer("سفارش در انتظاری وجود ندارد.")
        return

    for oid, uid in rows:
        await message.answer(
            f"سفارش: {oid}\nمشتری: {uid}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="✅ تأیید و تحویل",
                    callback_data=f"approve:{oid}"
                )
            ]])
        )


# ---------------- راهنمای خرید ----------------

@dp.message(F.text == "📖 راهنمای خرید")
async def guide(message: Message):
    if not await user_access(message, "guide"):
        return

    await message.answer(
        "📖 راهنمای خرید JUMP VPN\n\n"
        "۱. وارد بخش خرید کانفیگ شو.\n"
        "۲. دسته هفتگی، ماهانه یا نامحدود را انتخاب کن.\n"
        "۳. مشخصات محصول را بررسی کن.\n"
        "۴. روی ثبت سفارش بزن.\n"
        "۵. مبلغ را پرداخت کن.\n"
        "۶. تصویر رسید را برای ربات بفرست.\n"
        "۷. مدیر رسید را بررسی می‌کند.\n"
        "۸. پس از تأیید و وجود موجودی، کانفیگ ارسال می‌شود.\n\n"
        "برای پیگیری از بخش سفارش‌های من استفاده کن."
    )


# ---------------- بازگشت و لغو ----------------

@dp.message(F.text == "🔙 بازگشت")
async def back(message: Message):
    clear_state(message.from_user.id)

    if is_admin(message.from_user.id):
        await message.answer(
            "به منوی مدیریت برگشتی.",
            reply_markup=admin_menu
        )
    else:
        await message.answer(
            "به منوی اصلی برگشتی.",
            reply_markup=user_menu
        )


@dp.message(Command("cancel"))
async def cancel(message: Message):
    clear_state(message.from_user.id)
    await message.answer("عملیات لغو شد.")


# ---------------- دریافت پیام‌های مرحله‌ای ----------------

@dp.message(F.text)
async def text_steps(message: Message):
    uid = message.from_user.id
    state = states.get(uid)

    if not state:
        return

    step = state.get("step")
    text_value = message.text.strip()

    if step == "gift":
        if not await user_access(message, "gift"):
            return
        clear_state(uid)
        await check_gift(message, text_value)
        return

    if step == "support":
        if not await user_access(message, "support"):
            return
        clear_state(uid)
        await create_ticket(message)
        return

    if step == "add_admin":
        if uid != ADMIN_ID:
            clear_state(uid)
            return

        try:
            new_admin = int(text_value)
            if new_admin <= 0:
                raise ValueError
        except ValueError:
            await message.answer("آیدی باید عدد معتبر باشد.")
            return

        if new_admin == ADMIN_ID:
            await message.answer("این شخص مدیر اصلی است.")
            clear_state(uid)
            return

        con = db()
        c = con.cursor()
        c.execute("""
            INSERT OR IGNORE INTO admins(uid,added_by)
            VALUES(?,?)
        """, (new_admin, uid))
        added = c.rowcount
        con.commit()
        con.close()

        clear_state(uid)

        if added:
            await message.answer(
                f"✅ مدیر جدید اضافه شد.\n🆔 {new_admin}",
                reply_markup=admin_menu
            )
            try:
                await bot.send_message(
                    new_admin,
                    "🎉 شما به مدیران JUMP VPN اضافه شدید.\n"
                    "برای ورود به پنل /admin را ارسال کن."
                )
            except Exception:
                await message.answer(
                    "مدیر جدید باید ابتدا ربات را Start کند."
                )
        else:
            await message.answer(
                "این آیدی از قبل مدیر است.",
                reply_markup=admin_menu
            )
        return

    if not is_admin(uid):
        return

    if step == "edit_price":
        try:
            price_text = (
                text_value.replace(",", "")
                .replace("٬", "")
                .replace(" ", "")
            )
            price = int(price_text)
            if price < 0:
                raise ValueError
        except ValueError:
            await message.answer(
                "قیمت باید عدد صحیح و غیرمنفی باشد.\n"
                "مثال: 85000"
            )
            return

        pid = state["product"]
        con = db()
        c = con.cursor()
        c.execute(
            "UPDATE products SET price=? WHERE id=?",
            (price, pid)
        )
        changed = c.rowcount
        con.commit()
        con.close()

        clear_state(uid)

        if changed:
            await message.answer(
                f"✅ قیمت با موفقیت ذخیره شد.\n"
                f"قیمت جدید: {price:,} تومان",
                reply_markup=admin_menu
            )
        else:
            await message.answer(
                "محصول پیدا نشد و قیمت تغییر نکرد.",
                reply_markup=admin_menu
            )
        return

    if step == "edit_product":
        parts = text_value.splitlines()

        if len(parts) != 4 or parts[0] not in CATEGORIES:
            await message.answer(
                "فرمت اشتباه است؛ چهار خط طبق نمونه بفرست."
            )
            return

        pid = state["product"]
        con = db()
        c = con.cursor()
        c.execute("""
            UPDATE products
            SET category=?,title=?,volume=?,duration=?
            WHERE id=?
        """, (parts[0], parts[1], parts[2], parts[3], pid))
        con.commit()
        con.close()

        clear_state(uid)
        await message.answer(
            "✅ مشخصات محصول ویرایش شد.",
            reply_markup=admin_menu
        )
        return

    if step == "new_product":
        parts = text_value.splitlines()

        if len(parts) != 5 or parts[0] not in CATEGORIES:
            await message.answer(
                "فرمت اشتباه است. پنج خط طبق نمونه بفرست."
            )
            return

        try:
            price = int(parts[4].replace(",", "").replace("٬", ""))
            if price < 0:
                raise ValueError
        except ValueError:
            await message.answer("قیمت باید عدد غیرمنفی باشد.")
            return

        con = db()
        c = con.cursor()
        c.execute("""
            INSERT INTO products(category,title,volume,duration,price)
            VALUES(?,?,?,?,?)
        """, (parts[0], parts[1], parts[2], parts[3], price))
        con.commit()
        con.close()

        clear_state(uid)
        await message.answer(
            "✅ محصول جدید ساخته شد.",
            reply_markup=admin_menu
        )
        return

    if step == "new_gift":
        parts = text_value.splitlines()

        if len(parts) != 3:
            await message.answer("سه خط طبق نمونه بفرست.")
            return

        try:
            maximum = int(parts[2])
            if maximum <= 0:
                raise ValueError
        except ValueError:
            await message.answer("تعداد باید بیشتر از صفر باشد.")
            return

        code = parts[0].upper()

        if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
            await message.answer(
                "کد باید با حروف انگلیسی و عدد نوشته شود."
            )
            return

        con = db()
        c = con.cursor()

        try:
            c.execute("""
                INSERT INTO gifts(code,reward,max_uses)
                VALUES(?,?,?)
            """, (code, parts[1], maximum))
            con.commit()
        except sqlite3.IntegrityError:
            con.close()
            await message.answer("این کد قبلاً ساخته شده است.")
            return

        con.close()
        clear_state(uid)

        await message.answer(
            f"✅ کد هدیه ساخته شد.\n"
            f"کد: {code}\n"
            f"جایزه: {parts[1]}\n"
            f"ظرفیت: {maximum} نفر",
            reply_markup=admin_menu
        )
        return

    if step == "stock":
        pid = state["product"]

        con = db()
        c = con.cursor()
        c.execute(
            "INSERT INTO stock(product_id,config) VALUES(?,?)",
            (pid, text_value)
        )
        con.commit()
        con.close()

        clear_state(uid)
        await message.answer(
            "✅ متن کانفیگ به انبار اضافه شد.",
            reply_markup=admin_menu
        )
        return

    if step == "reply":
        tid = state["ticket"]
        con = db()
        c = con.cursor()
        c.execute(
            "SELECT uid,status FROM tickets WHERE id=?",
            (tid,)
        )
        row = c.fetchone()
        con.close()

        clear_state(uid)

        if not row or row[1] != "open":
            await message.answer("تیکت پیدا نشد یا بسته شده است.")
            return

        try:
            await bot.send_message(
                row[0],
                f"📩 پاسخ پشتیبانی به تیکت {tid}:\n\n{text_value}"
            )
            await message.answer("✅ پاسخ برای مشتری ارسال شد.")
        except Exception:
            await message.answer(
                "ارسال ناموفق بود؛ مشتری باید ابتدا ربات را Start کند."
            )
        return


# ---------------- جلوگیری از استفاده کاربران در توقف کامل ----------------

class GlobalStopMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")

        if user and user.id != ADMIN_ID:
            if not setting_enabled("global"):
                if isinstance(event, Message):
                    await event.answer(
                        "🔴 خدمات JUMP VPN موقتاً غیرفعال است."
                    )
                elif isinstance(event, CallbackQuery):
                    await event.answer(
                        "🔴 خدمات ربات موقتاً متوقف است.",
                        show_alert=True
                    )
                return

        return await handler(event, data)


dp.message.outer_middleware(GlobalStopMiddleware())
dp.callback_query.outer_middleware(GlobalStopMiddleware())


# ---------------- اجرای ربات ----------------

async def main():
    init_db()
    logging.info("JUMP VPN started")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
