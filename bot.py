import asyncio
from logger import log
from aiogram import Bot, Dispatcher, Router
from aiogram.types import Message
from aiogram.enums import ParseMode
from aiogram.fsm.context import FSMContext
from aiogram import F

from bot_instance import bot

from config import ADMIN_IDS
from db import init_db, is_user_approved, is_user_submit
from handlers.register import register_router
from handlers.admin import admin_router
from handlers.user_main import user_router
from keyboards import get_menu, admin_menu
from middlewares import UserCheckMiddleware

from parcer_runner import run_parcer_loop



dp = Dispatcher()
dp.message.middleware(UserCheckMiddleware())
router = Router()
dp.include_router(register_router)
dp.include_router(admin_router)
dp.include_router(user_router)


log("[✅] Бот создан")


@dp.message(F.text == "/start")
async def start_handler(message: Message, state: FSMContext):
    telegram_id = message.from_user.id

    if telegram_id in ADMIN_IDS:
        await message.answer("👑 Добро пожаловать, Администратор.", reply_markup=admin_menu())
        return
    elif is_user_approved(telegram_id):
        await message.answer("✅ Вы уже зарегистрированы и подтверждены. Добро пожаловать!", reply_markup=get_menu())
    elif is_user_submit(telegram_id):
        await message.answer("🕒 Ваша заявка на регистрацию находится на рассмотрении.")
    else:
        from handlers.register import start_registration
        await start_registration(message, state)


# Точка входа
async def main():
    # ✅ Запускаем парсер в фоне
    asyncio.create_task(run_parcer_loop(bot))

    print("[🚀] Запуск бота...", flush=True)
    await dp.start_polling(bot)

if __name__ == '__main__':
    asyncio.run(main())


'''
реализовать у админа кнопку активные ключевые слова
'''