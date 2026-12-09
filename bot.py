import os
import sqlite3
import asyncio
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message

logging.basicConfig(level=logging.INFO)

TOKEN = (
    os.getenv("BOT_TOKEN")
    or os.getenv("TELEGRAM_BOT_TOKEN")
    or os.getenv("TELEGRAM_TOKEN")
    or os.getenv("TOKEN")
)

ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN:
    raise ValueError("توکن ربات تنظیم نشده است")

if ADMIN_ID == 0:
    raise ValueError("ADMIN_ID تنظیم نشده است")

bot = Bot(token=TOKEN)
dp = Dispatcher()

db = sqlite3.connect("messages.db")
db.execute("""
CREATE TABLE IF NOT EXISTS tickets (
    admin_message_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL
)
""")
db.commit()


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "سلام! به پشتیبانی خوش آمدید.\n"
        "لطفاً پیام متنی خود را ارسال کنید."
    )


# دریافت پیام مشتری
@dp.message(F.from_user.id != ADMIN_ID)
async def customer_message(message: Message):

    if not message.text:
        await message.answer("لطفاً فقط پیام متنی ارسال کنید.")
        return

    username = (
        f"@{message.from_user.username}"
        if message.from_user.username
        else "ندارد"
    )

    name = message.from_user.full_name or "نامشخص"

    try:
        sent = await bot.send_message(
            ADMIN_ID,
            f"📩 تیکت جدید\n"
            f"👤 نام مشتری: {name}\n"
            f"🔹 نام کاربری: {username}\n"
            f"🆔 شناسه مشتری: {message.from_user.id}\n\n"
            f"💬 پیام:\n{message.text}"
        )

        db.execute(
            "INSERT OR REPLACE INTO tickets VALUES (?, ?)",
            (sent.message_id, message.from_user.id)
        )
        db.commit()

        await message.answer(
            "✅ تیکت شما ثبت شد.\n"
            "لطفاً منتظر پاسخ پشتیبانی باشید. 🌹"
        )

    except Exception:
        logging.exception("خطا در ارسال پیام مشتری")
        await message.answer(
            "ارسال پیام با مشکل مواجه شد. لطفاً بعداً تلاش کنید."
        )


# پاسخ مدیر با Reply
@dp.message(F.from_user.id == ADMIN_ID)
async def admin_reply(message: Message):

    if not message.reply_to_message:
        await message.answer(
            "برای پاسخ به مشتری، روی پیام اصلی او Reply کنید."
        )
        return

    result = db.execute(
        "SELECT customer_id FROM tickets WHERE admin_message_id = ?",
        (message.reply_to_message.message_id,)
    ).fetchone()

    if not result:
        await message.answer("پیام مشتری پیدا نشد.")
        return

    customer_id = result[0]

    try:
        await bot.copy_message(
            chat_id=customer_id,
            from_chat_id=ADMIN_ID,
            message_id=message.message_id
        )
        await message.answer("✅ پاسخ برای مشتری ارسال شد.")

    except Exception:
        logging.exception("خطا در ارسال پاسخ مدیر")
        await message.answer("ارسال پاسخ ناموفق بود.")


async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    logging.info("ربات پشتیبانی آماده اجراست.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
