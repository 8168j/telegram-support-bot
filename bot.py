
import os
import sqlite3
import asyncio

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import CommandStart
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN or not ADMIN_ID:
    raise ValueError("BOT_TOKEN یا ADMIN_ID تنظیم نشده است")

bot = Bot(
    token=TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)

dp = Dispatcher()

# ذخیره ارتباط پیام مدیر با مشتری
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
        "پیام متنی خود را ارسال کنید تا به پشتیبانی منتقل شود."
    )


# دریافت پیام مشتری و انتقال به مدیر
@dp.message(F.from_user.id != ADMIN_ID)
async def customer_message(message: Message):

    if not message.text:
        await message.answer("لطفاً فقط پیام متنی ارسال کنید.")
        return

    try:
        sent = await bot.send_message(
            ADMIN_ID,
            f"📩 پیام جدید از مشتری\n"
            f"شناسه مشتری: <code>{message.from_user.id}</code>\n\n"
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
            "ارسال پیام با مشکل مواجه شد. لطفاً کمی بعد دوباره تلاش کنید."
        )


# پاسخ مدیر با Reply
@dp.message(F.from_user.id == ADMIN_ID)
async def admin_reply(message: Message):

    if not message.reply_to_message:
        await message.answer(
            "برای پاسخ به مشتری، روی پیام او Reply کنید."
        )
        return

    result = db.execute(
        "SELECT customer_id FROM tickets WHERE admin_message_id = ?",
        (message.reply_to_message.message_id,)
    ).fetchone()

    if not result:
        await message.answer(
            "مشتری این پیام پیدا نشد. لطفاً روی پیام اصلی مشتری Reply کنید."
        )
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
        await message.answer("ارسال پاسخ انجام نشد. دوباره تلاش کنید.")


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
