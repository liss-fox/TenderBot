import asyncio
import aiohttp
import os
import sys

current_dir = os.path.dirname(__file__)  # tests/25.12
project_root = os.path.abspath(os.path.join(current_dir, '..', '..'))  # /home/user/Documents/Projects/mybot

sys.path.insert(0, project_root)

from parcers.mitwork.announcement_details import collect_mitwork_lots
from config import CONCURRENT_ANNOUNCEMENT_FETCHES
from logger import log

async def test_collect_lots():
    log("Запуск теста collect_mitwork_lots на объявлении 178101")
    
    test_announcement = {
        "id": "178128",
        "link": "https://eep.mitwork.kz/ru/publics/buy/178101",
        "source": "mitwork"
        # Остальные поля можно опустить — они не используются в collect_mitwork_lots
    }
    
    new_announcements = [test_announcement]
    
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        successful_announcements, all_lots = await collect_mitwork_lots(session, new_announcements)
        
        log(f"Тест завершён:")
        log(f"Успешных объявлений: {len(successful_announcements)}")
        log(f"Собрано лотов: {len(all_lots)}")
        
        # Вывод первых нескольких лотов для проверки
        for i, lot in enumerate(all_lots[:5]):
            log(f"Лот {i+1}: ID={lot.get('lot_id')}, Name={lot.get('name_ru')[:50]}..., "
                f"Quantity={lot.get('quantity')}, Sum={lot.get('sum')}, "
                f"Region={lot.get('region_name')} ({lot.get('region_code')})")
        if len(all_lots) > 5:
            log(f"... и ещё {len(all_lots) - 5} лотов.")

# Запуск
asyncio.run(test_collect_lots())