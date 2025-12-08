import asyncio
import aiohttp
import time
from typing import Set, List, Dict, Any, Optional, Tuple
from config import PAGES_TO_FETCH_MITWORK, ID_CHECK_LIMIT_MITWORK_ANNOUNCEMENTS, MITWORK_TARGET_ANNOUNCEMENTS_COUNT
from db import get_recent_announcement_ids, \
    delete_oldest_announcements, insert_announcements, count_announcements, get_current_announcement_count_from_db
from mitwork_parser import (
    collect_mitwork_announcements,
    collect_mitwork_lots,
)
from db_mitwork_parcer import(
    check_announcement_exists,
    insert_mitwork_lots_batch,
    get_latest_mitwork_announcement_ids
)
from filter import filter_new_items_mitwork
from logger import log

async def update_mitwork_announcements(bot):
    log("Запускается процедура обновления объявлений и лотов Mitwork.kz.")

    try:
        async with aiohttp.ClientSession() as session:
            # 1. Загружаем все актуальные объявления с сайта
            all_announcements = await _fetch_announcements(session)
            if not all_announcements:
                log("Не удалось собрать объявления Mitwork с сайта.", level="warning")
                return

            # 2. Определяем, какие из них реально новые
            new_announcements = await _find_new_announcements(all_announcements)
            if not new_announcements:
                log("Нет новых объявлений Mitwork для обработки.", level="info")
                return

            # 3. Сохраняем новые объявления + чистим старые
            inserted_count, deleted_count = await _save_and_cleanup(new_announcements)

            # 4. Собираем и сохраняем лоты только для новых объявлений
            new_lots = await _enrich_with_lots(session, new_announcements)

            # 5. Запускаем фильтрацию и рассылку
            await _start_filtration(new_announcements, new_lots, bot)

            log(f"Обновление Mitwork завершено: "
                f"объявлений +{inserted_count}/-{deleted_count}, "
                f"лотов добавлено {len(new_lots)}.")

    except Exception as e:
        log(f"Критическая ошибка в update_mitwork_announcements: {e}", level="error")


async def _fetch_announcements(session) -> List[Dict]:
    announcements = await collect_mitwork_announcements(PAGES_TO_FETCH_MITWORK)
    if not announcements:
        log("Не удалось собрать объявления Mitwork с сайта.", level="warning")
        return []
    log(f"С сайта Mitwork загружено {len(announcements)} объявлений.")
    return announcements


async def _find_new_announcements(all_announcements: List[Dict]) -> List[Dict]:
    existing_ids = await get_latest_mitwork_announcement_ids(limit=1000)
    
    if len(existing_ids) == 0:
        log("[CRITICAL] Не удалось получить последние ID Mitwork из БД. "
            "Возможно, база повреждена или пустая. Пропускаем обработку этого цикла.", level="critical")
        return []

    log(f"Из БД получено {len(existing_ids)} последних ID Mitwork для сверки.", level="info")

    new_announcements = [
        ann for ann in all_announcements
        if str(ann.get("id")) not in existing_ids
    ]

    log(f"Найдено {len(new_announcements)} новых объявлений Mitwork.", level="info")
    return new_announcements


async def _save_and_cleanup(new_announcements: List[Dict]) -> tuple[int, int]:
    inserted_count = await insert_announcements(new_announcements, "mitwork")
    log(f"Вставлено {inserted_count} новых объявлений Mitwork в БД.")

    current_count = get_current_announcement_count_from_db("mitwork")
    deleted_count = 0

    if current_count > MITWORK_TARGET_ANNOUNCEMENTS_COUNT:
        num_to_delete = current_count - MITWORK_TARGET_ANNOUNCEMENTS_COUNT
        log(f"Превышен лимит Mitwork ({current_count}). Удаляю {num_to_delete} старейших.")
        deleted_count = await delete_oldest_announcements("mitwork", num_to_delete)
        log(f"Удалено {deleted_count} старых объявлений Mitwork.")
    else:
        log(f"Лимит Mitwork не превышен ({current_count}). Удаление не требуется.")

    return inserted_count, deleted_count


async def _enrich_with_lots(session, new_announcements: List[Dict]) -> List[Dict]:
    if not new_announcements:
        return []

    log(f"Собираем лоты для {len(new_announcements)} новых объявлений Mitwork...")
    all_new_lots = await collect_mitwork_lots(session, new_announcements)

    if not all_new_lots:
        log("Лоты не найдено на сайте.", level="warning")
        return []

    inserted_count = await insert_mitwork_lots_batch(all_new_lots)
    log(f"Успешно вставлено {inserted_count} новых лотов Mitwork (батч).")

    # Возвращаем все лоты — они уже в БД
    return all_new_lots


async def _start_filtration(announcements: List[Dict], lots: List[Dict], bot):
    if not announcements and not lots:
        log("Нет новых данных для фильтрации Mitwork.", level="info")
        return

    log(f"Запускается фильтрация: {len(announcements)} объявлений, {len(lots)} лотов.")
    await filter_new_items_mitwork(announcements, lots, bot)
