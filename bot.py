import asyncio
from logger import log
from aiogram import Bot, Dispatcher, Router
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramNetworkError
from aiogram import F

from bot_instance import bot

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from config import ADMIN_IDS, CHECK_ACTIVE_SUBSCRIPTIONS_INTERVAL
from db import is_user_approved, is_user_submit
from handlers.register import register_router
from handlers.admin import admin_router
from handlers.user_main import user_router
from handlers.support import support_router
from handlers.admin_tariffs import admin_tariffs_router
from handlers.admin_cards import admin_cards_router
from handlers.subscriptions.buy_subscription import buy_subscription_router
from handlers.subscriptions.change_subscription import change_subscription_router
from handlers.subscriptions.renew_subscription import renew_subscription_router
from handlers.subscriptions.subscription_menu import subscription_menu_router
from download_goszakup_spec import download_spec_router

from keyboards import admin_menu
from middlewares import UserCheckMiddleware

from parcer_runner import run_forever
from proxy_manager import proxy_manager
from subscription_cleaner import run_subscription_deactivation_logic


dp = Dispatcher()
dp.message.middleware(UserCheckMiddleware())
router = Router()
dp.include_router(register_router)
dp.include_router(admin_router)
dp.include_router(user_router)
dp.include_router(support_router)
dp.include_router(admin_tariffs_router)
dp.include_router(admin_cards_router)
dp.include_router(buy_subscription_router)
dp.include_router(change_subscription_router)
dp.include_router(renew_subscription_router)
dp.include_router(subscription_menu_router)
dp.include_router(download_spec_router)


log("[✅] Бот создан")


@dp.message(F.text == "/start")
async def start_handler(message: Message, state: FSMContext):
    if message.from_user is None:
        await message.answer("❌ Не удалось определить пользователя. Пожалуйста, попробуйте снова.")
        return
    
    telegram_id = message.from_user.id

    if telegram_id in ADMIN_IDS:
        await message.answer("👑 Добро пожаловать, Администратор.", reply_markup=admin_menu())
        return
    elif is_user_approved(telegram_id):
        await message.answer("✅ Вы уже зарегистрированы и подтверждены. Добро пожаловать!")
    elif is_user_submit(telegram_id):
        await message.answer("🕒 Ваша заявка на регистрацию находится на рассмотрении.")
    else:
        from handlers.register import start_registration
        await start_registration(message, state)


# Точка входа
async def main():
    global proxy_manager

    log("[⚙️] Инициализация ProxyManager...")
    await proxy_manager.async_init() # Асинхронно инициализируем его
    log("[⚙️] ProxyManager инициализирован и готов к работе.")

    scheduler = AsyncIOScheduler()

    scheduler.add_job(
        run_subscription_deactivation_logic, # Передаем саму функцию
        IntervalTrigger(hours=CHECK_ACTIVE_SUBSCRIPTIONS_INTERVAL),
        args=(bot,), # Аргументы для функции передаются здесь
        name="Ежечасная деактивация подписок"
    )
    
    scheduler_started = False

    parcer_task = None 
    
    log("[🚀] Запуск бота...")
    
    while True:
        try:
            if not scheduler_started:
                scheduler.start()
                scheduler_started = True
                log("[⚙️] Планировщик APScheduler запущен.")

            if parcer_task is None or parcer_task.done(): 
                if parcer_task is not None: # Логируем перезапуск, если задача уже была
                    log("[⚙️] Задача парсера завершилась или упала. Запускаю новую.")
                parcer_task = asyncio.create_task(run_forever(bot))
                log("[⚙️] Задача парсера запущена в фоне.")

            await dp.start_polling(bot) # Основной процесс, который может упасть

        except TelegramNetworkError as e:
            log(f"[CRITICAL ERROR] TelegramNetworkError: {e}. Попытка перезапуска polling через 10 секунд...", level="error")
            if parcer_task and not parcer_task.done():
                log("[⚙️] Отмена текущей задачи парсера из-за сетевой ошибкиpolling.")
                parcer_task.cancel() 
                try:
                    await parcer_task # Ждем, пока отмена произойдет
                except asyncio.CancelledError:
                    log("[⚙️] Задача парсера успешно отменена.")
            await asyncio.sleep(10) # Ждем перед перезапуском

        except Exception as e:
            log(f"[CRITICAL ERROR] Неожиданная ошибка при запуске polling: {e}. Попытка перезапуска через 10 секунд...", level="error")
            # Аналогично для других непредвиденных ошибок polling
            if parcer_task and not parcer_task.done():
                log("[⚙️] Отмена текущей задачи парсера из-за неожиданной ошибки polling.")
                parcer_task.cancel()
                try:
                    await parcer_task
                except asyncio.CancelledError:
                    log("[⚙️] Задача парсера успешно отменена.")
            await asyncio.sleep(10) # Ждем перед перезапуском

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log("Бот остановлен пользователем (KeyboardInterrupt).", level="info")
    except Exception as e:
        log(f"Критическая ошибка вне цикла polling: {e}", level="error")