import os
import re
import uuid
import json
import asyncio
import logging
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, ErrorEvent, ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)

# ---------------- تنظیمات پایه ----------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)
log = logging.getLogger("nova-config")

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
# مهم: مسیر دیتابیس را تغییر ندهید؛ دیتابیس قبلی حفظ می‌شود.
DB = "nova_config.db"

if not TOKEN or ADMIN_ID <= 0:
    raise RuntimeError("BOT_TOKEN و ADMIN_ID باید در تنظیمات هاست موجود باشند.")

bot = Bot(TOKEN)
dp = Dispatcher()

CATEGORIES = {
    "weekly": "📅 هفتگی",
    "monthly": "📅 ماهانه",
    "unlimited": "♾️ نامحدود",
}

CUSTOMER_FEATURES = {
    "buy": "🛒 خرید کانفیگ",
    "orders": "📦 سفارش‌های من",
    "referrals": "🎁 دعوت دوستان",
    "gift": "🎫 کد هدیه",
    "support": "📞 پشتیبانی",
    "guide": "📖 راهنمای خرید",
}


# ---------------- دیتابیس ----------------
def db():
    con = sqlite3.connect(DB, timeout=30)
    con.execute("PRAGMA busy_timeout=30000")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def normalize_digits(value):
    return str(value).translate(str.maketrans(
        "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
    ))


def parse_price(value):
    value = normalize_digits(value.strip())
    for char in ("تومان", ",", "٬", "،", " "):
        value = value.replace(char, "")
    if not value.isdigit():
        raise ValueError("قیمت نامعتبر است.")
    price = int(value)
    if price > 999999999999999:
        raise ValueError("قیمت بیش از حد بزرگ است.")
    return price


def ensure_column(con, table, column, definition):
    """فقط ستون جدید اضافه می‌کند و هیچ داده‌ای را حذف نمی‌کند."""
    columns = [row[1] for row in con.execute(f"PRAGMA table_info({table})")]
    if column not in columns:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    con = db()
    c = con.cursor()

    c.execute("""CREATE TABLE IF NOT EXISTS users(
        uid INTEGER PRIMARY KEY, username TEXT, name TEXT,
        invited_by INTEGER, referrals INTEGER DEFAULT 0,
        rewarded INTEGER DEFAULT 0)""")
    c.execute("""CREATE TABLE IF NOT EXISTS admins(
        uid INTEGER PRIMARY KEY, added_by INTEGER)""")
    c.execute("INSERT OR IGNORE INTO admins(uid,added_by) VALUES(?,?)",
              (ADMIN_ID, ADMIN_ID))
    c.execute("""CREATE TABLE IF NOT EXISTS products(
        id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL,
        title TEXT NOT NULL, volume TEXT NOT NULL, duration TEXT NOT NULL,
        price INTEGER NOT NULL, active INTEGER DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS stock(
        id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL,
        photo TEXT, config TEXT, used INTEGER DEFAULT 0)""")
    c.execute("""CREATE TABLE IF NOT EXISTS orders(
        id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, product_id INTEGER,
        tracking TEXT UNIQUE, price INTEGER DEFAULT 0,
        status TEXT DEFAULT 'waiting_receipt', receipt TEXT, stock_id INTEGER)""")
    c.execute("""CREATE TABLE IF NOT EXISTS gifts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE, reward TEXT,
        max_uses INTEGER, used_count INTEGER DEFAULT 0, active INTEGER DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS gift_uses(
        code_id INTEGER, uid INTEGER, UNIQUE(code_id,uid))""")
    c.execute("""CREATE TABLE IF NOT EXISTS tickets(
        id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER,
        message TEXT, status TEXT DEFAULT 'open')""")

    # مهاجرت‌های افزایشی برای سازگاری با دیتابیس قبلی
    ensure_column(con, "orders", "price", "INTEGER DEFAULT 0")
    ensure_column(con, "orders", "receipt", "TEXT")
    ensure_column(con, "orders", "stock_id", "INTEGER")
    ensure_column(con, "stock", "photo", "TEXT")
    ensure_column(con, "stock", "config", "TEXT")
    ensure_column(con, "stock", "used", "INTEGER DEFAULT 0")
    ensure_column(con, "products", "active", "INTEGER DEFAULT 1")
    ensure_column(con, "users", "username", "TEXT")
    ensure_column(con, "users", "name", "TEXT")
    ensure_column(con, "users", "invited_by", "INTEGER")
    ensure_column(con, "users", "referrals", "INTEGER DEFAULT 0")
    ensure_column(con, "users", "rewarded", "INTEGER DEFAULT 0")

    c.execute("""CREATE TABLE IF NOT EXISTS customer_features(
        feature TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS user_states(
        uid INTEGER PRIMARY KEY, state_json TEXT NOT NULL)""")
    for key in CUSTOMER_FEATURES:
        c.execute(
            "INSERT OR IGNORE INTO customer_features(feature,enabled) VALUES(?,1)",
            (key,)
        )

    con.commit()
    con.close()
    log.info("Database initialized without deleting existing data.")


def get_admin_ids():
    con = db()
    rows = con.execute("SELECT uid FROM admins").fetchall()
    con.close()
    return {row[0] for row in rows} | {ADMIN_ID}


def is_admin(uid):
    if uid == ADMIN_ID:
        return True
    con = db()
    row = con.execute("SELECT 1 FROM admins WHERE uid=?", (uid,)).fetchone()
    con.close()
    return row is not None


def set_state(uid, state):
    con = db()
    con.execute("""INSERT INTO user_states(uid,state_json) VALUES(?,?)
        ON CONFLICT(uid) DO UPDATE SET state_json=excluded.state_json""",
        (uid, json.dumps(state, ensure_ascii=False)))
    con.commit()
    con.close()


def get_state(uid):
    con = db()
    row = con.execute(
        "SELECT state_json FROM user_states WHERE uid=?", (uid,)
    ).fetchone()
    con.close()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except (ValueError, TypeError):
        clear_state(uid)
        return None


def clear_state(uid):
    con = db()
    con.execute("DELETE FROM user_states WHERE uid=?", (uid,))
    con.commit()
    con.close()


def feature_enabled(key):
    if key not in CUSTOMER_FEATURES:
        return False
    con = db()
    row = con.execute(
        "SELECT enabled FROM customer_features WHERE feature=?", (key,)
    ).fetchone()
    con.close()
    return bool(row[0]) if row else True


def customer_feature_allowed(uid, key):
    # مدیران همیشه دسترسی کامل دارند؛ خاموش‌کردن امکانات فقط روی مشتری اثر دارد.
    return is_admin(uid) or feature_enabled(key)


def customer_menu():
    rows = [
        [KeyboardButton(text=label)]
        for key, label in CUSTOMER_FEATURES.items()
        if feature_enabled(key)
    ]
    if not rows:
        rows = [[KeyboardButton(text="امکانات فروشگاه موقتاً غیرفعال است")]]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


admin_menu = ReplyKeyboardMarkup(keyboard=[
    [KeyboardButton(text="💰 مدیریت قیمت‌ها")],
    [KeyboardButton(text="➕ افزودن محصول")],
    [KeyboardButton(text="📦 افزودن موجودی")],
    [KeyboardButton(text="🎁 ساخت کد هدیه")],
    [KeyboardButton(text="📊 موجودی انبار")],
    [KeyboardButton(text="📋 سفارش‌های در انتظار")],
    [KeyboardButton(text="🎫 تیکت‌های باز")],
    [KeyboardButton(text="👥 مدیریت مدیران")],
    [KeyboardButton(text="🎛 کنترل امکانات مشتری")],
    [KeyboardButton(text="🔙 بازگشت"),
     KeyboardButton(text="🛍 منوی مشتری")]
], resize_keyboard=True)


# ---------------- پیام به مدیران ----------------
async def notify_admins(text, reply_markup=None):
    for aid in get_admin_ids():
        try:
            await bot.send_message(aid, text, reply_markup=reply_markup)
        except Exception:
            log.exception("ارسال پیام به مدیر %s ناموفق بود", aid)


async def notify_admins_photo(photo, caption, reply_markup=None):
    for aid in get_admin_ids():
        try:
            await bot.send_photo(aid, photo, caption=caption,
                                 reply_markup=reply_markup)
        except Exception:
            log.exception("ارسال عکس به مدیر %s ناموفق بود", aid)


# ---------------- کیبوردها و کنترل امکانات مشتری ----------------
def category_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=name, callback_data=f"cat:{key}")]
        for key, name in CATEGORIES.items()
    ])


def feature_panel_keyboard():
    rows = []
    con = db()
    for key, label in CUSTOMER_FEATURES.items():
        row = con.execute(
            "SELECT enabled FROM customer_features WHERE feature=?", (key,)
        ).fetchone()
        enabled = bool(row[0]) if row else True
        rows.append([InlineKeyboardButton(
            text=f"{'🟢 روشن' if enabled else '🔴 خاموش'} | {label}",
            callback_data=f"feature_toggle:{key}"
        )])
    con.close()
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show_feature_panel(message):
    await message.answer(
        "🎛 کنترل امکانات مشتری\n\n"
        "با زدن هر دکمه، همان قابلیت برای مشتریان روشن یا خاموش می‌شود.\n"
        "پنل مدیریت و امکانات مدیران همیشه فعال می‌ماند.",
        reply_markup=feature_panel_keyboard()
    )


@dp.message(F.text == "🎛 کنترل امکانات مشتری")
async def customer_features_panel(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    clear_state(message.from_user.id)
    await show_feature_panel(message)


@dp.callback_query(F.data.startswith("feature_toggle:"))
async def feature_toggle(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    key = call.data.split(":", 1)[1]
    if key not in CUSTOMER_FEATURES:
        await call.answer("قابلیت نامعتبر است.", show_alert=True)
        return
    con = db()
    con.execute("""INSERT INTO customer_features(feature,enabled) VALUES(?,0)
        ON CONFLICT(feature) DO UPDATE SET enabled=1-enabled""", (key,))
    con.commit()
    con.close()
    try:
        await call.message.edit_reply_markup(
            reply_markup=feature_panel_keyboard()
        )
    except Exception:
        await call.message.answer(
            "وضعیت قابلیت‌ها به‌روزرسانی شد.",
            reply_markup=feature_panel_keyboard()
        )
    await call.answer("وضعیت تغییر کرد.")


# ---------------- مدیریت مدیران ----------------
@dp.message(F.text == "👥 مدیریت مدیران")
async def admin_management(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    clear_state(message.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ افزودن مدیر", callback_data="admin_add")],
        [InlineKeyboardButton(text="📋 مشاهده و حذف مدیران",
                              callback_data="admin_list")]
    ])
    await message.answer("👥 مدیریت مدیران", reply_markup=kb)


@dp.callback_query(F.data == "admin_add")
async def admin_add_start(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    set_state(call.from_user.id, {"step": "add_admin"})
    await call.message.answer("🆔 آیدی عددی مدیر جدید را بفرست.")
    await call.answer()


@dp.callback_query(F.data == "admin_list")
async def admin_list(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    await call.message.answer("📋 فهرست مدیران:")
    for uid in sorted(get_admin_ids()):
        if uid == ADMIN_ID:
            await call.message.answer(
                f"👑 مدیر اصلی\n🆔 {uid}\nقابل حذف نیست."
            )
        else:
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="🗑 حذف مدیر",
                    callback_data=f"admin_remove:{uid}"
                )
            ]])
            await call.message.answer(
                f"👤 مدیر\n🆔 {uid}", reply_markup=kb
            )
    await call.answer()


@dp.callback_query(F.data.startswith("admin_remove:"))
async def admin_remove(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    try:
        uid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("آیدی نامعتبر است.", show_alert=True)
        return
    if uid == ADMIN_ID:
        await call.answer("مدیر اصلی قابل حذف نیست.", show_alert=True)
        return
    con = db()
    cur = con.execute("DELETE FROM admins WHERE uid=?", (uid,))
    changed = cur.rowcount
    con.commit()
    con.close()
    await call.message.answer(
        "مدیر حذف شد." if changed else "این مدیر پیدا نشد."
    )
    await call.answer()


# ---------------- شروع و منوها ----------------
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
    exists = c.execute(
        "SELECT 1 FROM users WHERE uid=?", (uid,)
    ).fetchone()
    reward_notice = None

    if not exists:
        valid_inviter = None
        if inviter and inviter != uid and c.execute(
            "SELECT 1 FROM users WHERE uid=?", (inviter,)
        ).fetchone():
            valid_inviter = inviter
        c.execute("""INSERT INTO users(uid,username,name,invited_by)
            VALUES(?,?,?,?)""",
            (uid, message.from_user.username,
             message.from_user.full_name, valid_inviter))
            if valid_inviter:
            c.execute(
                "UPDATE users SET referrals=referrals+1 WHERE uid=?",
                (valid_inviter,)
            )
            referrals_count, rewarded = c.execute(
                "SELECT referrals,rewarded FROM users WHERE uid=?",
                (valid_inviter,)
            ).fetchone()
            if referrals_count >= 5 * (rewarded + 1):
                c.execute(
                    "UPDATE users SET rewarded=rewarded+1 WHERE uid=?",
                    (valid_inviter,)
                )
                reward_notice = (valid_inviter, referrals_count)
    else:
        c.execute(
            "UPDATE users SET username=?,name=? WHERE uid=?",
            (message.from_user.username, message.from_user.full_name, uid)
        )

    con.commit()
    con.close()
    clear_state(uid)

    if reward_notice:
        try:
            await bot.send_message(
                reward_notice[0],
                "🎉 تبریک! پاداش ۵ گیگ با اعتبار ۷ روز برای تو ثبت شد.\n"
                "برای دریافت با پشتیبانی هماهنگ کن."
            )
        except Exception:
            log.exception("ارسال پیام پاداش دعوت ناموفق بود")
        await notify_admins(
            f"🎁 پاداش دعوت برای کاربر {reward_notice[0]}\n"
            f"تعداد دعوت: {reward_notice[1]}"
        )

    # /start همیشه منوی مشتری را نشان می‌دهد، حتی برای مدیر اصلی.
    await message.answer(
        "🌐 به NOVA CONFIG خوش آمدید!\n\n"
        "🚀 فروشگاه کانفیگ با پلن‌های متنوع\n\n"
        "💎 خدمات ما:\n"
        "🔹 پلن‌های هفتگی و ماهانه\n"
        "🔹 کانفیگ‌های حجمی و نامحدود\n"
        "🔹 ارسال QR یا متن کانفیگ\n"
        "🔹 ثبت و پیگیری سفارش\n"
        "🔹 پشتیبانی تیکتی\n"
        "🔹 کد هدیه و دعوت دوستان\n\n"
        "برای شروع یکی از گزینه‌های منو را انتخاب کن.",
        reply_markup=customer_menu()
    )


@dp.message(Command("admin"))
async def admin_panel(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی مدیریت ندارید.")
        return
    clear_state(message.from_user.id)
    await message.answer(
        "⚙️ پنل مدیریت NOVA CONFIG",
        reply_markup=admin_menu
    )


@dp.message(F.text == "🛍 منوی مشتری")
async def show_customer_menu(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("از دستور /start برای نمایش منوی مشتری استفاده کن.")
        return
    clear_state(message.from_user.id)
    await message.answer("🛍 منوی مشتری", reply_markup=customer_menu())


@dp.message(F.text == "🔙 بازگشت")
async def back(message: Message):
    clear_state(message.from_user.id)
    if is_admin(message.from_user.id):
        await message.answer(
            "به پنل مدیریت برگشتی.",
            reply_markup=admin_menu
        )
    else:
        await message.answer(
            "به منوی اصلی برگشتی.",
            reply_markup=customer_menu()
        )


@dp.message(Command("cancel"))
async def cancel(message: Message):
    clear_state(message.from_user.id)
    if is_admin(message.from_user.id):
        await message.answer("عملیات لغو شد.", reply_markup=admin_menu)
    else:
        await message.answer("عملیات لغو شد.", reply_markup=customer_menu())


# ---------------- مدیریت قیمت و محصولات ----------------
async def send_price_panel(message: Message):
    con = db()
    rows = con.execute(
        "SELECT id,category,title,price,active FROM products ORDER BY id"
    ).fetchall()
    con.close()

    if not rows:
        await message.answer("هنوز محصولی نساخته‌ای.")
        return

    await message.answer("💰 پنل مدیریت قیمت‌ها")
    for pid, category, title, price, active in rows:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="💰 تغییر قیمت", callback_data=f"editprice:{pid}"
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
                text="🗑 حذف محصول", callback_data=f"delete:{pid}"
            )]
        ])
        await message.answer(
            f"📦 {title}\n"
            f"🗂 دسته: {CATEGORIES.get(category, category)}\n"
            f"💰 قیمت: {price:,} تومان\n"
            f"📌 وضعیت: {'🟢 فعال' if active else '🔴 غیرفعال'}\n"
            f"🆔 {pid}",
            reply_markup=kb
        )


@dp.message(F.text == "💰 مدیریت قیمت‌ها")
async def price_panel(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    clear_state(message.from_user.id)
    await send_price_panel(message)


@dp.message(Command("prices"))
async def prices_command(message: Message):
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
        await call.answer("شماره محصول نامعتبر است.", show_alert=True)
        return
    con = db()
    product = con.execute(
        "SELECT title,price FROM products WHERE id=?", (pid,)
    ).fetchone()
    con.close()
    if not product:
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return
    set_state(call.from_user.id, {"step": "edit_price", "product": pid})
    await call.message.answer(
        f"قیمت فعلی {product[0]}: {product[1]:,} تومان\n"
        "قیمت جدید را بفرست یا /cancel بزن."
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
        await call.answer("شماره محصول نامعتبر است.", show_alert=True)
        return
    con = db()
    row = con.execute(
        "SELECT 1 FROM products WHERE id=?", (pid,)
    ).fetchone()
    con.close()
    if not row:
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return
    set_state(call.from_user.id, {"step": "edit_product", "product": pid})
    await call.message.answer(
        "مشخصات جدید را در ۴ خط بفرست:\n"
        "weekly یا monthly یا unlimited\nنام محصول\nحجم\nمدت اعتبار"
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
        await call.answer("شماره محصول نامعتبر است.", show_alert=True)
        return
    con = db()
    cur = con.execute(
        "UPDATE products SET active=1-active WHERE id=?", (pid,)
    )
    changed = cur.rowcount
    con.commit()
    con.close()
    if not changed:
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return
    await call.answer("وضعیت تغییر کرد.")
    await send_price_panel(call.message)


@dp.callback_query(F.data.startswith("delete:"))
async def delete_product(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شماره محصول نامعتبر است.", show_alert=True)
        return

    con = db()
    count = con.execute(
        "SELECT COUNT(*) FROM orders WHERE product_id=?", (pid,)
    ).fetchone()[0]
    if count:
        con.execute(
            "UPDATE products SET active=0 WHERE id=?", (pid,)
        )
        result = "این محصول سفارش قبلی دارد؛ برای حفظ سوابق غیرفعال شد."
    else:
        con.execute("DELETE FROM stock WHERE product_id=?", (pid,))
        con.execute("DELETE FROM products WHERE id=?", (pid,))
        result = "محصول حذف شد."
    con.commit()
    con.close()
    await call.answer(result, show_alert=True)


@dp.message(F.text == "➕ افزودن محصول")
async def add_product(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    set_state(message.from_user.id, {"step": "new_product"})
    await message.answer(
        "اطلاعات محصول را در ۵ خط بفرست:\n"
        "دسته: weekly یا monthly یا unlimited\n"
        "نام محصول\nحجم\nمدت اعتبار\nقیمت\n\n"
        "مثال:\nmonthly\n۵ گیگ ماهانه\n۵ گیگ\n۳۰ روز\n60000"
    )


# ---------------- خرید مشتری ----------------
async def show_products(message: Message, category: str):
    con = db()
    rows = con.execute("""SELECT id,title,volume,duration,price
        FROM products WHERE category=? AND active=1 ORDER BY id""",
        (category,)).fetchall()
    con.close()

    if not rows:
        await message.answer("فعلاً محصولی در این دسته وجود ندارد.")
        return

    for pid, title, volume, duration, price in rows:
        con = db()
        stock_count = con.execute(
            "SELECT COUNT(*) FROM stock WHERE product_id=? AND used=0",
            (pid,)
        ).fetchone()[0]
        con.close()
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="🛒 ثبت سفارش",
                callback_data=f"order:{pid}"
            )
        ]])
        await message.answer(
            f"📦 {title}\n📊 حجم: {volume}\n"
            f"⏳ اعتبار: {duration}\n💰 قیمت: {price:,} تومان\n"
            f"📦 موجودی: {stock_count}",
            reply_markup=kb
        )


@dp.message(F.text == CUSTOMER_FEATURES["buy"])
async def buy(message: Message):
    if not customer_feature_allowed(message.from_user.id, "buy"):
        await message.answer("این قابلیت فعلاً غیرفعال است.")
        return
    await message.answer(
        "دسته موردنظر را انتخاب کن:",
        reply_markup=category_keyboard()
    )


@dp.callback_query(F.data.startswith("cat:"))
async def choose_category(call: CallbackQuery):
    if not customer_feature_allowed(call.from_user.id, "buy"):
        await call.answer(
            "این قابلیت فعلاً غیرفعال است.", show_alert=True
        )
        return
    cat = call.data.split(":")[1]
    if cat not in CATEGORIES:
        await call.answer("دسته نامعتبر است.", show_alert=True)
        return
    await call.answer()
    await show_products(call.message, cat)


@dp.callback_query(F.data.startswith("order:"))
async def make_order(call: CallbackQuery):
    if not customer_feature_allowed(call.from_user.id, "buy"):
        await call.answer(
            "این قابلیت فعلاً غیرفعال است.", show_alert=True
        )
        return
    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("محصول نامعتبر است.", show_alert=True)
        return

    con = db()
    product = con.execute(
        "SELECT title,price FROM products WHERE id=? AND active=1",
        (pid,)
    ).fetchone()
    if not product:
        con.close()
        await call.answer("محصول پیدا نشد.", show_alert=True)
        return

    tracking = uuid.uuid4().hex[:10].upper()
    cur = con.execute(
        "INSERT INTO orders(uid,product_id,tracking,price) VALUES(?,?,?,?)",
        (call.from_user.id, pid, tracking, product[1])
    )
    oid = cur.lastrowid
    con.commit()
    con.close()

    set_state(call.from_user.id, {"step": "receipt", "order": oid})
    await call.answer("سفارش ثبت شد.")
    await call.message.answer(
        f"✅ سفارش ثبت شد.\nمحصول: {product[0]}\n"
        f"قیمت: {product[1]:,} تومان\nکد پیگیری: {tracking}\n\n"
        "رسید پرداخت را به‌صورت عکس ارسال کن."
    )


# ---------------- رسید و تحویل ----------------
@dp.message(F.photo)
async def receive_photo(message: Message):
    uid = message.from_user.id
    state = get_state(uid)
    if not state:
        return

    # رسید سفارش قبلی حتی اگر دکمه خرید خاموش شده باشد پذیرفته می‌شود.
    if state.get("step") == "receipt" and not is_admin(uid):
        oid = state.get("order")
        photo = message.photo[-1].file_id
        con = db()
        cur = con.execute("""UPDATE orders SET receipt=?,status='waiting_admin'
            WHERE id=? AND uid=? AND status='waiting_receipt'""",
            (photo, oid, uid))
        changed = cur.rowcount
        con.commit()
        con.close()

        if changed != 1:
            await message.answer(
                "این سفارش دیگر در انتظار رسید نیست. "
                "از بخش سفارش‌های من وضعیت را بررسی کن."
            )
            clear_state(uid)
            return

        clear_state(uid)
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
        pid = state.get("product")
        con = db()
        con.execute(
            "INSERT INTO stock(product_id,photo) VALUES(?,?)",
            (pid, message.photo[-1].file_id)
        )
        con.commit()
        con.close()
        clear_state(uid)
        await message.answer(
            "✅ QR به انبار اضافه شد.",
            reply_markup=admin_menu
        )


async def deliver_order(oid):
    con = db()
    c = con.cursor()
    c.execute("BEGIN IMMEDIATE")

    order = c.execute(
        "SELECT uid,product_id,status,stock_id FROM orders WHERE id=?",
        (oid,)
    ).fetchone()
    if not order:
        con.rollback()
        con.close()
        return False, "سفارش پیدا نشد."

    uid, pid, status, stock_id = order
    if status not in (
        "waiting_admin", "waiting_stock", "delivery_pending"
    ):
        con.rollback()
        con.close()
        return False, "این سفارش در وضعیت قابل تحویل نیست."

    item = None
    if stock_id:
        item = c.execute(
            "SELECT id,photo,config FROM stock WHERE id=? AND used=1",
            (stock_id,)
        ).fetchone()

    if not item:
        item = c.execute("""SELECT id,photo,config FROM stock
            WHERE product_id=? AND used=0 ORDER BY id LIMIT 1""",
            (pid,)).fetchone()

        if not item:
            c.execute(
                "UPDATE orders SET status='waiting_stock' WHERE id=?",
                (oid,)
            )
            con.commit()
            con.close()
            try:
                await bot.send_message(
                    uid,
                    "پرداخت بررسی شد، اما موجودی تمام شده است. "
                    "سفارش شما در انتظار تأمین موجودی است."
                )
            except Exception:
                log.exception("اعلان اتمام موجودی به مشتری ناموفق بود")
            return False, "موجودی موجود نیست؛ سفارش در انتظار موجودی قرار گرفت."

        sid = item[0]
        cur = c.execute(
            "UPDATE stock SET used=1 WHERE id=? AND used=0", (sid,)
        )
        if cur.rowcount != 1:
            con.rollback()
            con.close()
            return False, "خطا در تخصیص موجودی؛ دوباره تلاش کن."
        c.execute(
            "UPDATE orders SET status='delivery_pending',stock_id=? WHERE id=?",
            (sid, oid)
        )
    else:
        c.execute(
            "UPDATE orders SET status='delivery_pending' WHERE id=?",
            (oid,)
        )

    con.commit()
    con.close()

    try:
        _, photo, config = item
        if photo:
            await bot.send_photo(uid, photo, caption="✅ QR کانفیگ شما")
        if config:
            await bot.send_message(
                uid, "📋 متن کانفیگ:\n\n" + config
            )
        await bot.send_message(
            uid, "سفارش شما تحویل داده شد. 🌐"
        )
    except Exception:
        log.exception("تحویل سفارش %s ناموفق بود", oid)
        return False, (
            "ارسال ناموفق بود؛ موجودی برای تلاش مجدد نگه داشته شد."
        )

    con = db()
    con.execute(
        """UPDATE orders SET status='delivered'
        WHERE id=? AND status='delivery_pending'""",
        (oid,)
    )
    con.commit()
    con.close()
    return True, "سفارش با موفقیت تحویل شد."


@dp.callback_query(F.data.startswith("approve:"))
async def approve(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    try:
        oid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شماره سفارش نامعتبر است.", show_alert=True)
        return
    ok, result = await deliver_order(oid)
    await call.message.answer(result)
    await call.answer(
        "انجام شد." if ok else result,
        show_alert=not ok
    )


# ---------------- سفارش‌های مشتری ----------------
@dp.message(F.text == CUSTOMER_FEATURES["orders"])
async def my_orders(message: Message):
    if not customer_feature_allowed(message.from_user.id, "orders"):
        await message.answer("این قابلیت فعلاً غیرفعال است.")
        return
    con = db()
    rows = con.execute("""SELECT tracking,status,price FROM orders
        WHERE uid=? ORDER BY id DESC LIMIT 15""",
        (message.from_user.id,)).fetchall()
    con.close()

    if not rows:
        await message.answer("هنوز سفارشی ثبت نکرده‌ای.")
        return

    labels = {
        "waiting_receipt": "در انتظار ارسال رسید",
        "waiting_admin": "در انتظار بررسی مدیر",
        "waiting_stock": "در انتظار موجودی",
        "delivery_pending": "در انتظار ارسال مجدد",
        "delivered": "تحویل شده",
    }
    result = "📦 سفارش‌های شما:\n\n"
    for tracking, status, price in rows:
        result += (
            f"کد: {tracking}\nقیمت: {price:,} تومان\n"
            f"وضعیت: {labels.get(status, status)}\n\n"
        )
    await message.answer(result)


# ---------------- کد هدیه ----------------
@dp.message(F.text == CUSTOMER_FEATURES["gift"])
async def gift_start(message: Message):
    if not customer_feature_allowed(message.from_user.id, "gift"):
        await message.answer("این قابلیت فعلاً غیرفعال است.")
        return
    set_state(message.from_user.id, {"step": "gift"})
    await message.answer("🎁 کد هدیه خود را وارد کن:")


async def check_gift(message: Message, code: str):
    con = db()
    c = con.cursor()
    c.execute("BEGIN IMMEDIATE")
    row = c.execute(
        "SELECT id,reward,max_uses,used_count,active FROM gifts WHERE code=?",
        (code.upper(),)
    ).fetchone()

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
        con.rollback()
        con.close()
        await message.answer("این کد را قبلاً استفاده کرده‌ای.")
        return

    c.execute(
        "UPDATE gifts SET used_count=used_count+1 "
        "WHERE id=? AND used_count<?",
        (gid, maximum)
    )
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
@dp.message(F.text == CUSTOMER_FEATURES["referrals"])
async def referrals(message: Message):
    if not customer_feature_allowed(message.from_user.id, "referrals"):
        await message.answer("این قابلیت فعلاً غیرفعال است.")
        return
    uid = message.from_user.id
    me = await bot.get_me()
    link = f"https://t.me/{me.username}?start=ref_{uid}"

    con = db()
    row = con.execute(
        "SELECT referrals,rewarded FROM users WHERE uid=?", (uid,)
    ).fetchone()
    con.close()
    count, rewarded = row if row else (0, 0)
    remaining = 5 - (count % 5)

    await message.answer(
        f"🎁 دعوت دوستان NOVA CONFIG\n\n"
        f"👥 دعوت موفق: {count}\n🏆 مراحل پاداش: {rewarded}\n"
        f"👤 تا پاداش بعدی: {remaining}\n\n"
        f"🔗 لینک اختصاصی:\n{link}\n\n"
        "هر ۵ دعوت معتبر، پاداش ۵ گیگ با اعتبار ۷ روز دارد."
    )


# ---------------- پشتیبانی و تیکت ----------------
@dp.message(F.text == CUSTOMER_FEATURES["support"])
async def support_start(message: Message):
    if not customer_feature_allowed(message.from_user.id, "support"):
        await message.answer("این قابلیت فعلاً غیرفعال است.")
        return
    set_state(message.from_user.id, {"step": "support"})
    await message.answer(
        "📞 پیام خود را ارسال کن تا برای مدیر تیکت شود."
    )


async def create_ticket(message: Message):
    uid = message.from_user.id
    body = message.text or message.caption or "پیام مشتری"
    con = db()
    cur = con.execute(
        "INSERT INTO tickets(uid,message) VALUES(?,?)",
        (uid, body)
    )
    tid = cur.lastrowid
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
        f"🆔 آیدی: {uid}\n🔗 یوزرنیم: {username}\n\n"
        f"💬 پیام:\n{body}",
        InlineKeyboardMarkup(inline_keyboard=[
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
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    try:
        tid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شماره تیکت نامعتبر است.", show_alert=True)
        return
    set_state(call.from_user.id, {"step": "reply", "ticket": tid})
    await call.message.answer(f"پاسخ تیکت {tid} را بنویس:")
    await call.answer()


@dp.callback_query(F.data.startswith("close:"))
async def close_ticket(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    try:
        tid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شماره تیکت نامعتبر است.", show_alert=True)
        return
    con = db()
    cur = con.execute(
        "UPDATE tickets SET status='closed' WHERE id=?", (tid,)
    )
    changed = cur.rowcount
    con.commit()
    con.close()
    await call.message.answer(
        "تیکت بسته شد." if changed else "تیکت پیدا نشد."
    )
    await call.answer("انجام شد.")


@dp.message(F.text == "🎫 تیکت‌های باز")
async def open_tickets(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    clear_state(message.from_user.id)
    con = db()
    rows = con.execute(
        """SELECT id,uid,message FROM tickets
        WHERE status='open' ORDER BY id DESC LIMIT 20"""
    ).fetchall()
    con.close()
    if not rows:
        await message.answer("تیکت بازی وجود ندارد.")
        return

    for tid, uid, body in rows:
        await message.answer(
            f"🎫 تیکت {tid}\n🆔 مشتری: {uid}\n💬 {body}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(
                    text="↩️ پاسخ", callback_data=f"reply:{tid}"
                )],
                [InlineKeyboardButton(
                    text="🔒 بستن", callback_data=f"close:{tid}"
                )]
            ])
)
# ---------------- افزودن موجودی و گزارش انبار ----------------
@dp.message(F.text == "📦 افزودن موجودی")
async def stock_start(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    clear_state(message.from_user.id)
    con = db()
    rows = con.execute(
        "SELECT id,title FROM products WHERE active=1 ORDER BY id"
    ).fetchall()
    con.close()

    if not rows:
        await message.answer("ابتدا از بخش «افزودن محصول» محصول بساز.")
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=title, callback_data=f"stock:{pid}"
        )]
        for pid, title in rows
    ])
    await message.answer(
        "موجودی برای کدام محصول؟",
        reply_markup=kb
    )


@dp.callback_query(F.data.startswith("stock:"))
async def stock_choose(call: CallbackQuery):
    if not is_admin(call.from_user.id):
        await call.answer("دسترسی ندارید.", show_alert=True)
        return
    try:
        pid = int(call.data.split(":")[1])
    except ValueError:
        await call.answer("شماره محصول نامعتبر است.", show_alert=True)
        return

    con = db()
    row = con.execute(
        "SELECT 1 FROM products WHERE id=? AND active=1", (pid,)
    ).fetchone()
    coqn.close()
    if not row:
        await call.answer("محصول پیدا نشد یا غیرفعال است.", show_alert=True)
        return

    set_state(call.from_user.id, {"step": "stock", "product": pid})
    await call.message.answer(
        "عکس QR یا متن کانفیگ را ارسال کن.\n"
        "برای لغو، /cancel را بفرست."
    )
    await call.answer()


@dp.message(F.text == "🎁 ساخت کد هدیه")
async def gift_create_start(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    set_state(message.from_user.id, {"step": "new_gift"})
    await message.answer(
        "اطلاعات کد را در ۳ خط بفرست:\n"
        "کد\nجایزه دلخواه\nحداکثر تعداد استفاده"
    )


@dp.message(F.text == "📊 موجودی انبار")
async def inventory(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    clear_state(message.from_user.id)
    con = db()
    rows = con.execute("""SELECT p.title,
        SUM(CASE WHEN s.used=0 THEN 1 ELSE 0 END)
        FROM products p
        LEFT JOIN stock s ON p.id=s.product_id
        GROUP BY p.id ORDER BY p.id""").fetchall()
    con.close()
    if not rows:
        await message.answer("هنوز محصولی ساخته نشده است.")
        return
    result = "📊 موجودی انبار:\n\n"
    result += "".join(
        f"{title}: {count or 0}\n" for title, count in rows
    )
    await message.answer(result)


@dp.message(F.text == "📋 سفارش‌های در انتظار")
async def pending_orders(message: Message):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ دسترسی ندارید.")
        return
    clear_state(message.from_user.id)
    con = db()
    rows = con.execute("""SELECT id,uid,status FROM orders
        WHERE status IN (
            'waiting_admin','waiting_stock','delivery_pending'
        )
        ORDER BY id DESC LIMIT 30""").fetchall()
    con.close()

    if not rows:
        await message.answer(
            "سفارش پرداخت‌شده‌ای برای بررسی یا تحویل وجود ندارد."
        )
        return

    labels = {
        "waiting_admin": "رسید دریافت شده؛ در انتظار بررسی پرداخت",
        "waiting_stock": "پرداخت بررسی شده؛ در انتظار موجودی",
        "delivery_pending": "ارسال ناموفق؛ آماده تلاش مجدد",
    }
    for oid, uid, status in rows:
        await message.answer(
            f"📋 سفارش: {oid}\n🆔 مشتری: {uid}\n"
            f"وضعیت: {labels.get(status, status)}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="🔁 تأیید پرداخت / تلاش برای تحویل",
                    callback_data=f"approve:{oid}"
                )
            ]])
        )


# ---------------- راهنمای خرید ----------------
@dp.message(F.text == CUSTOMER_FEATURES["guide"])
async def guide(message: Message):
    if not customer_feature_allowed(message.from_user.id, "guide"):
        await message.answer("این قابلیت فعلاً غیرفعال است.")
        return
    await message.answer(
        "📖 راهنمای خرید NOVA CONFIG\n\n"
        "۱. وارد بخش خرید کانفیگ شو.\n"
        "۲. دسته هفتگی، ماهانه یا نامحدود را انتخاب کن.\n"
        "۳. مشخصات محصول را بررسی کن.\n"
        "۴. روی ثبت سفارش بزن.\n"
        "۵. مبلغ نمایش‌داده‌شده را پرداخت کن.\n"
        "۶. تصویر رسید را برای ربات بفرست.\n"
        "۷. مدیر رسید را بررسی می‌کند.\n"
        "۸. پس از تأیید و وجود موجودی، QR یا متن کانفیگ ارسال می‌شود.\n\n"
        "برای پیگیری از بخش سفارش‌های من استفاده کن."
    )


# ---------------- دریافت پیام‌های متنی مرحله‌ای ----------------
@dp.message(F.text)
async def text_steps(message: Message):
    uid = message.from_user.id
    state = get_state(uid)
    if not state:
        return

    step = state.get("step")
    body = (message.text or "").strip()

    if step == "gift":
        if not customer_feature_allowed(uid, "gift"):
            clear_state(uid)
            await message.answer("این قابلیت فعلاً غیرفعال است.")
            return
        clear_state(uid)
        await check_gift(message, body)
        return

    if step == "support":
        if not customer_feature_allowed(uid, "support"):
            clear_state(uid)
            await message.answer("این قابلیت فعلاً غیرفعال است.")
            return
        clear_state(uid)
        await create_ticket(message)
        return

    if not is_admin(uid):
        return

    if step == "add_admin":
        try:
            new_admin = int(normalize_digits(body))
            if new_admin <= 0:
                raise ValueError
        except ValueError:
            await message.answer("آیدی عددی معتبر نیست. فقط عدد بفرست.")
            return

        if new_admin == ADMIN_ID:
            clear_state(uid)
            await message.answer("این شخص مدیر اصلی است.")
            return

        con = db()
        cur = con.execute(
            "INSERT OR IGNORE INTO admins(uid,added_by) VALUES(?,?)",
            (new_admin, uid)
        )
        changed = cur.rowcount
        con.commit()
        con.close()
        clear_state(uid)

        if changed:
            await message.answer(
                f"✅ مدیر جدید اضافه شد.\n🆔 {new_admin}",
                reply_markup=admin_menu
            )
            try:
                await bot.send_message(
                    new_admin,
                    "🎉 شما مدیر NOVA CONFIG شدید. برای ورود /admin را بفرست."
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

    if step == "edit_price":
        try:
            price = parse_price(body)
        except ValueError:
            await message.answer(
                "قیمت معتبر نیست؛ فقط عدد صحیح و غیرمنفی بفرست."
            )
            return

        con = db()
        cur = con.execute(
            "UPDATE products SET price=? WHERE id=?",
            (price, state.get("product"))
        )
        changed = cur.rowcount
        con.commit()
        con.close()
        clear_state(uid)

        if changed != 1:
            await message.answer("محصول پیدا نشد.")
        else:
            await message.answer(
                f"✅ قیمت جدید: {price:,} تومان",
                reply_markup=admin_menu
            )
            await send_price_panel(message)
        return

    if step == "edit_product":
        parts = body.splitlines()
        if len(parts) != 4 or parts[0] not in CATEGORIES:
            await message.answer(
                "چهار خط طبق نمونه بفرست: دسته، نام، حجم، مدت اعتبار."
            )
            return
        con = db()
        cur = con.execute(
            """UPDATE products SET category=?,title=?,volume=?,duration=?
            WHERE id=?""",
            (*parts, state.get("product"))
        )
        changed = cur.rowcount
        con.commit()
        con.close()
        clear_state(uid)
        await message.answer(
            "✅ مشخصات محصول ویرایش شد." if changed else "محصول پیدا نشد.",
            reply_markup=admin_menu
        )
        return

    if step == "new_product":
        parts = body.splitlines()
        if len(parts) != 5 or parts[0] not in CATEGORIES:
            await message.answer(
                "پنج خط طبق نمونه بفرست:\n"
                "دسته انگلیسی، نام محصول، حجم، مدت اعتبار، قیمت"
            )
            return
        if not all(part.strip() for part in parts):
            await message.answer("هیچ‌کدام از خط‌ها نباید خالی باشد.")
            return
        try:
            price = parse_price(parts[4])
        except ValueError:
            await message.answer("قیمت باید عدد صحیح و غیرمنفی باشد.")
            return
        con = db()
        con.execute(
            """INSERT INTO products(category,title,volume,duration,price)
            VALUES(?,?,?,?,?)""",
            (parts[0], parts[1], parts[2], parts[3], price)
        )
        con.commit()
        con.close()
        clear_state(uid)
        await message.answer(
            "✅ محصول جدید ساخته شد.",
            reply_markup=admin_menu
        )
        return

    if step == "new_gift":
        parts = body.splitlines()
        if len(parts) != 3:
            await message.answer(
                "سه خط طبق نمونه بفرست: کد، جایزه، حداکثر تعداد استفاده."
            )
            return
        try:
            maximum = int(normalize_digits(parts[2]))
            if maximum <= 0:
                raise ValueError
        except ValueError:
            await message.answer("تعداد باید بیشتر از صفر باشد.")
            return

        code = parts[0].upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
            await message.answer(
                "کد باید با حروف انگلیسی و عدد (۳ تا ۳۲ کاراکتر) نوشته شود."
            )
            return

        con = db()
        try:
            con.execute(
                "INSERT INTO gifts(code,reward,max_uses) VALUES(?,?,?)",
                (code, parts[1], maximum)
            )
            con.commit()
        except sqlite3.IntegrityError:
            con.close()
            await message.answer("این کد قبلاً ساخته شده است.")
            return
        con.close()
        clear_state(uid)
        await message.answer(
            f"✅ کد هدیه ساخته شد.\nکد: {code}\n"
            f"جایزه: {parts[1]}\nظرفیت: {maximum} نفر",
            reply_markup=admin_menu
        )
        return

    if step == "stock":
        pid = state.get("product")
        con = db()
        exists = con.execute(
            "SELECT 1 FROM products WHERE id=?", (pid,)
        ).fetchone()
        if not exists:
            con.close()
            clear_state(uid)
            await message.answer("محصول پیدا نشد؛ عملیات موجودی لغو شد.")
            return
        con.execute(
            "INSERT INTO stock(product_id,config) VALUES(?,?)",
            (pid, body)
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
        tid = state.get("ticket")
        con = db()
        row = con.execute(
            "SELECT uid,status FROM tickets WHERE id=?", (tid,)
        ).fetchone()
        con.close()
        clear_state(uid)

        if not row or row[1] != "open":
            await message.answer("تیکت پیدا نشد یا بسته شده است.")
            return
        try:
            await bot.send_message(
                row[0],
                f"📩 پاسخ پشتیبانی به تیکت {tid}:\n\n{body}"
            )
            await message.answer(
                "✅ پاسخ برای مشتری ارسال شد.",
                reply_markup=admin_menu
            )
        except Exception:
            log.exception("ارسال پاسخ تیکت %s ناموفق بود", tid)
            await message.answer(
                "ارسال ناموفق بود؛ مشتری باید ابتدا ربات را Start کرده باشد."
            )
        return


# ---------------- خطاها و اجرای ربات ----------------
@dp.errors()
async def global_error_handler(event: ErrorEvent):
    log.error(
        "خطای مدیریت‌نشده در پردازش آپدیت",
        exc_info=(type(event.exception), event.exception, event.exception.__traceback__)
    )
    try:
        update = event.update
        user = None
        if update.message:
            user = update.message.from_user
            target = update.message
        elif update.callback_query:
            user = update.callback_query.from_user
            target = update.callback_query.message
        else:
            target = None
        if target and user and is_admin(user.id):
            await target.answer(
                "⚠️ هنگام اجرای این عملیات خطایی رخ داد. "
                "گزارش خطا در Logs هاست ثبت شد."
            )
    except Exception:
        log.exception("ارسال پیام خطای مدیریت‌نشده ناموفق بود")
    return True


async def main():
    init_db()
    log.info("NOVA CONFIG started")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())  
