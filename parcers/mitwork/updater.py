import asyncio
import aiohttp
from typing import List, Dict, Tuple

from config import (
    PAGES_TO_FETCH_MITWORK,
    ID_CHECK_LIMIT_MITWORK_ANNOUNCEMENTS
)
from logger import log

from .announcement_list import collect_mitwork_announcements
from .announcement_details import collect_mitwork_lots
from db import insert_announcements, get_current_announcement_count_from_db, delete_oldest_announcements
from db_mitwork_parcer import get_latest_mitwork_announcement_ids, insert_mitwork_lots_batch
from filter import filter_new_items_mitwork


async def update_mitwork_announcements(bot) -> None:
    log("Запускается процедура обновления объявлений и лотов Mitwork.kz.")
    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=30),
        ) as session:

            # 1. Загружаем все актуальные объявления
            all_announcements = await collect_mitwork_announcements(
                session=session,
                num_pages_to_parse=PAGES_TO_FETCH_MITWORK
            )

            if not all_announcements:
                log("Не удалось собрать объявления Mitwork с сайта.", level="warning")
                return

            # 2. Определяем новые
            new_announcements = await _find_new_announcements(all_announcements)
            if not new_announcements:
                log("Нет новых объявлений Mitwork для обработки.", level="info")
                return

            # 3. Собираем лоты для новых объявлений
            new_announcements, new_lots = await collect_mitwork_lots(session, new_announcements)

            # 4. Фильтрация и рассылка
            await filter_new_items_mitwork(new_announcements, new_lots, bot)

            # 5. Сохранение и очистка
            inserted_count, deleted_count = await save_new_mitwork_data(new_announcements, new_lots)

            log(f"Обновление Mitwork завершено: "
                f"объявлений +{inserted_count}/-{deleted_count}, "
                f"лотов добавлено {len(new_lots)}.")

    except Exception as e:
        log(f"Критическая ошибка в update_mitwork_announcements: {e}", level="error")


async def _find_new_announcements(all_announcements: List[Dict]) -> List[Dict]:
    existing_ids = await get_latest_mitwork_announcement_ids(limit=ID_CHECK_LIMIT_MITWORK_ANNOUNCEMENTS)

    if not existing_ids:
        log("[CRITICAL] Не удалось получить последние ID Mitwork из БД. Пропускаем цикл.", level="critical")
        return []

    log(f"Из БД получено {len(existing_ids)} последних ID Mitwork для сверки.", level="info")

    new_announcements = [
        ann for ann in all_announcements
        if str(ann.get("id")) not in existing_ids
    ]

    log(f"Найдено {len(new_announcements)} новых объявлений Mitwork.", level="info")
    return new_announcements


async def save_new_mitwork_data(new_announcements: List[Dict], new_lots: List[Dict]) -> Tuple[int, int]:
    if not new_announcements:
        return 0, 0

    # Сохранение объявлений
    inserted_ann_count = await insert_announcements(new_announcements, "mitwork")
    log(f"Вставлено {inserted_ann_count} новых объявлений Mitwork в БД.")

    # Сохранение лотов
    inserted_lots_count = 0
    if new_lots:
        inserted_lots_count = await insert_mitwork_lots_batch(new_lots)
        log(f"Вставлено {inserted_lots_count} новых лотов Mitwork в БД.")

    # Очистка старых
    current_count = get_current_announcement_count_from_db("mitwork")
    deleted_count = 0
    from config import MITWORK_TARGET_ANNOUNCEMENTS_COUNT
    if current_count > MITWORK_TARGET_ANNOUNCEMENTS_COUNT:
        num_to_delete = current_count - MITWORK_TARGET_ANNOUNCEMENTS_COUNT
        log(f"Превышен лимит Mitwork ({current_count}). Удаляю {num_to_delete} старейших.")
        deleted_count = await delete_oldest_announcements("mitwork", num_to_delete)
        log(f"Удалено {deleted_count} старых объявлений Mitwork.")
    else:
        log(f"Лимит Mitwork не превышен ({current_count}). Удаление не требуется.")

    return inserted_ann_count, deleted_count