import asyncio
import datetime
from config import UPDATE_INTERVAL_SECONDS
from logger import log
from parcer import sync_lots_and_announcements
from db import init_db_async

async def run_parcer_loop(bot):
    log("Инициализация базы тендеров...")
    await init_db_async()
    log("База тендеров готова.")

    while True:
        try:
            log("Запуск синхронизации тендеров...")
            await sync_lots_and_announcements(bot)
            log("Синхронизация завершена.")
        except Exception as e:
            log(f"Ошибка при синхронизации: {e}", level="error")

        log(f"Ожидание {UPDATE_INTERVAL_SECONDS} секунд до следующего запуска...")
        await asyncio.sleep(UPDATE_INTERVAL_SECONDS)
