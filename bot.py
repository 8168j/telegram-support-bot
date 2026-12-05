
import os
import sqlite3
import asyncio

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import CommandStart, Command


TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

dp = Dispatcher()

db = sqlite3.connect("messages.db")
db.execute("""
CREATE TABLE IF NOT EXISTS messages (
    admin_message_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL
)
""")
db.commit()


@dp.message(Command("myid"))
async def show_id(message: Message):
    await message.answer(
        f"شناسه تلگرام شما:\n{message.from_user.id}"
    )


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "سلام! پیام متنی خود را ارسال کنید تا پشتیبانی پاسخ دهد."
    )


@dp.message(F.from_user.id == ADMIN_ID)
async def admin_reply(message: Message):
    if not message.reply_to_message:
        return

    row = db.execute(
        "SELECT customer_id FROM messages WHERE admin_message_id = ?",
        (message.reply_to_message.message_id,)
    ).fetchone()

    if not row:
        await message.answer("به پیام مشتری موردنظر Reply نکرده‌اید.")
        return

    await bot.copy_message(
        chat_id=row[0],
        from_chat_id=message.chat.id,
        message_id=message.message_id
    )


@dp.message(F.from_user.id != ADMIN_ID)
async def customer_message(message: Message):
    if not message.text:
        await message.answer("لطفاً فقط پیام متنی ارسال کنید.")
        return

    sent = await bot.send_message(
        ADMIN_ID,
        f"پیام مشتری:\n{message.text}"
    )

    db.execute(
        "INSERT OR REPLACE INTO messages VALUES (?, ?)",
        (sent.message_id, message.from_user.id)
    )
    db.commit()

    await message.answer("پیامت به پشتیبانی ارسال شد.")


async def main():
    global bot

    if not TOKEN or not ADMIN_ID:
        raise RuntimeError("BOT_TOKEN و ADMIN_ID باید تنظیم شوند.")

    bot = Bot(token=TOKEN)

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
