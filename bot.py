
import os
import sqlite3
import asyncio

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from aiogram.client.default import DefaultBotProperties

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN or ADMIN_ID == 0:
    raise ValueError("BOT_TOKEN یا ADMIN_ID تنظیم نشده است")

bot = Bot(
    token=TOKEN,
    default=DefaultBotProperties()
)

dp = Dispatcher()

# ذخیره ارتباط پیام مدیر و مشتری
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


# پیام مشتری
@dp.message(F.from_user.id != ADMIN_ID)
async def customer_message(message: Message):

    if not message.text:
        await message.answer("لطفاً فقط پیام متنی ارسال کنید.")
        return

    try:
        sent = await bot.send_message(
            ADMIN_ID,
            f"📩 تیکت جدید\n"
            f"شناسه مشتری: {message.from_user.id}\n\n"
            f"{message.text}"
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
        await message.answer(
            "ارسال پیام انجام نشد. لطفاً بعداً دوباره تلاش کنید."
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
        await message.answer("ارسال پاسخ ناموفق بود.")


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
