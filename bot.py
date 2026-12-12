
import os
import asyncio
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton

logging.basicConfig(level=logging.INFO)

TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise ValueError("BOT_TOKEN تنظیم نشده است.")

bot = Bot(token=TOKEN)
dp = Dispatcher()

main_menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🛒 خرید کانفیگ")],
        [KeyboardButton(text="🔄 تمدید کانفیگ")],
        [KeyboardButton(text="🎁 دعوت دوستان")],
        [KeyboardButton(text="🎫 کد هدیه")],
        [KeyboardButton(text="📞 پشتیبانی")],
        [KeyboardButton(text="📖 راهنمای خرید")]
    ],
    resize_keyboard=True
)


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "سلام! به فروشگاه NOVA CONFIG خوش آمدی 🌐\n\n"
        "برای شروع یکی از گزینه‌های زیر را انتخاب کن:",
        reply_markup=main_menu
    )


@dp.message(F.text == "🛒 خرید کانفیگ")
async def buy(message: Message):
    await message.answer(
        "🛒 دسته‌بندی خرید:\n\n"
        "1️⃣ کانفیگ حجمی\n"
        "2️⃣ کانفیگ نامحدود\n\n"
        "برای مشاهده محصولات، با پشتیبانی تماس بگیر."
    )


@dp.message(F.text == "🔄 تمدید کانفیگ")
async def renew(message: Message):
    await message.answer("برای تمدید کانفیگ، لطفاً به پشتیبانی پیام بده.")


@dp.message(F.text == "🎁 دعوت دوستان")
async def referral(message: Message):
    await message.answer(
        "🎁 با دعوت ۵ کاربر جدید و معتبر، "
        "۵ گیگابایت هدیه با اعتبار ۷ روز دریافت می‌کنی."
    )


@dp.message(F.text == "🎫 کد هدیه")
async def gift(message: Message):
    await message.answer("کد هدیه را برای بررسی به پشتیبانی ارسال کن.")


@dp.message(F.text == "📞 پشتیبانی")
async def support(message: Message):
    await message.answer("پیام خود را برای پشتیبانی ارسال کن.")


@dp.message(F.text == "📖 راهنمای خرید")
async def guide(message: Message):
    await message.answer(
        "📖 راهنمای خرید NOVA CONFIG\n\n"
        "۱. محصول موردنظر را انتخاب کن.\n"
        "۲. روش پرداخت را انتخاب کن.\n"
        "۳. رسید پرداخت را ارسال کن.\n"
        "۴. پس از تأیید، سفارش بررسی می‌شود."
    )


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
