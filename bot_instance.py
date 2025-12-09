from aiogram import Bot
from config import BOT_TOKEN

if BOT_TOKEN is not None:
    bot = Bot(token=BOT_TOKEN)
