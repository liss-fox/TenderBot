import asyncio
from config import (
    UPDATE_INTERVAL_SECONDS,
    ENABLE_ANNOUNCEMENTS_SYNC,
    GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT
)
from logger import log
from db import init_db_async, count_announcements
from parcers.goszakup_parser import update_goszakup_announcements
from parcers.mitwork_parser import update_mitwork_announcements


async def run_forever(bot):
    log("Инициализация базы тендеров...")
    await init_db_async()
    log("База тендеров готова. Запускается вечный цикл синхронизации.")

    while True:
        try:
            if not ENABLE_ANNOUNCEMENTS_SYNC:
                log("Парсинг объявлений отключён в настройках — спим.", level="info")
            else:
                current_count = count_announcements()
                log(f"В базе {current_count} объявлений (лимит: {GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT}). Начинаем синхронизацию...")

                await update_goszakup_announcements(bot)
                await update_mitwork_announcements(bot)

                log("Синхронизация всех тендеров завершена успешно.")

        except Exception as e:
            log(f"Критическая ошибка в цикле синхронизации: {e}", level="error")

        log(f"Ожидание {UPDATE_INTERVAL_SECONDS // 60} минут до следующего запуска...")
        await asyncio.sleep(UPDATE_INTERVAL_SECONDS)