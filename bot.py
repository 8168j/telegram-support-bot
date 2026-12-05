
import os
import sqlite3
from aiohttp import web

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import CommandStart, Command
from aiogram.webhook.aiohttp_server import (
    SimpleRequestHandler,
    setup_application,
)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")

WEBHOOK_PATH = "/telegram-webhook"

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing")

if ADMIN_ID == 0:
    raise RuntimeError("ADMIN_ID is missing")

bot = Bot(token=TOKEN)
dp = Dispatcher()

# Database
db = sqlite3.connect("messages.db")
db.execute("""
CREATE TABLE IF NOT EXISTS messages (
    admin_message_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL
)
""")
db.commit()


# Show Telegram ID
@dp.message(Command("myid"))
async def show_id(message: Message):
    await message.answer(
        f"Your Telegram ID: {message.from_user.id}"
    )


# Start command
@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "سلام! پیام متنی خود را برای پشتیبانی ارسال کنید."
    )


# Admin replies to customer messages
@dp.message(F.from_user.id == ADMIN_ID)
async def admin_reply(message: Message):

    if not message.reply_to_message:
        await message.answer(
            "برای پاسخ به مشتری، روی پیام او Reply کنید."
        )
        return

    row = db.execute(
        "SELECT customer_id FROM messages WHERE admin_message_id = ?",
        (message.reply_to_message.message_id,)
    ).fetchone()

    if not row:
        await message.answer(
            "پیام مشتری پیدا نشد."
        )
        return

    await bot.copy_message(
        chat_id=row[0],
        from_chat_id=message.chat.id,
        message_id=message.message_id
    )


# Customer messages
@dp.message(F.from_user.id != ADMIN_ID)
async def customer_message(message: Message):

    if not message.text:
        await message.answer(
            "لطفاً فقط پیام متنی ارسال کنید."
        )
        return

    sent = await bot.copy_message(
        chat_id=ADMIN_ID,
        from_chat_id=message.chat.id,
        message_id=message.message_id
    )

    db.execute(
        "INSERT OR REPLACE INTO messages VALUES (?, ?)",
        (sent.message_id, message.from_user.id)
    )
    db.commit()

    await message.answer(
        "پیام شما به پشتیبانی ارسال شد."
    )


# Webhook startup
async def on_startup(bot: Bot):
    base_url = os.getenv("RENDER_EXTERNAL_URL")

    if not base_url:
        raise RuntimeError("RENDER_EXTERNAL_URL is missing")

    await bot.set_webhook(
        url=base_url.rstrip("/") + WEBHOOK_PATH,
        secret_token=WEBHOOK_SECRET
    )


# Webhook shutdown
async def on_shutdown(bot: Bot):
    await bot.delete_webhook()
    await bot.session.close()
    db.close()


dp.startup.register(on_startup)
dp.shutdown.register(on_shutdown)

app = web.Application()

SimpleRequestHandler(
    dispatcher=dp,
    bot=bot,
    secret_token=WEBHOOK_SECRET
).register(app, path=WEBHOOK_PATH)

setup_application(app, dp, bot=bot)


if __name__ == "__main__":
    web.run_app(
        app,
        host="0.0.0.0",
        port=int(os.getenv("PORT", "10000"))
    )
