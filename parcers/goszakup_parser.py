import asyncio
import aiohttp
import time
from typing import List, Dict
from config import HEADERS, GOSZAKUP_BATCH_SIZE, ID_CHECK_LIMIT, \
    BASE_URL_ANNOUNCEMENTS, GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT, PAGES_TO_FETCH, REQUEST_DELAY_SECONDS, \
    ENABLE_UPDATE_ANNOUNCEMENTS_LOGS, MAX_RETRIES, RETRY_DELAY
from db import get_recent_announcement_ids, \
    delete_oldest_announcements, insert_announcements, get_current_announcement_count_from_db
from html_parser import (
    process_html_enrichment_announcements
)
from logger import log


#################################################################################

async def fetch_announcements_async(page):
    params = {"limit": GOSZAKUP_BATCH_SIZE, "page": page}
    url = BASE_URL_ANNOUNCEMENTS
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            log(f"[FETCH] Запрос страницы {page}. Попытка {attempt} из {MAX_RETRIES}. URL: {url} | Timeout: {10 * attempt}s", level="info")
            start_time = time.time()
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=HEADERS, params=params, timeout=10) as resp: # Здесь можно увеличить таймаут
                    resp.raise_for_status()
                    json_data = await resp.json()
                    end_time = time.time()
                    log(f"[FETCH] Запрос страницы {page} успешен. Время: {end_time - start_time:.2f}s", level="info")
                    return json_data.get("items", [])
        except asyncio.TimeoutError:
            log(f"[FETCH] Таймаут при запросе страницы {page}. Попытка {attempt}.", level="warning")
        except aiohttp.ClientError as e:
            log(f"[FETCH] Ошибка клиента при запросе страницы {page}: {e}. Попытка {attempt}.", level="warning")
        except Exception as e:
            log(f"[FETCH] Неожиданная ошибка при запросе страницы {page}: {e}. Попытка {attempt}.", level="error")

        if attempt < MAX_RETRIES:
            await asyncio.sleep(RETRY_DELAY * attempt)

    log(f"[FETCH] Не удалось получить страницу {page} после {MAX_RETRIES} попыток.", level="error")
    return []

async def collect_goszakup_announcements_pages(start_page, total_pages):
    """Собирает заданное количество страниц объявлений подряд"""
    all_announcements = []

    for page in range(start_page, start_page + total_pages):
        try:
            if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
                log(f"Загружаем страницу {page} объявлений...")

            items = await fetch_announcements_async(page)
            if not items:
                if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
                    log(f"Пустая страница {page}", level="warning")
                continue

            all_announcements.extend(items)

            if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
                log(f"Страница {page} загружена ({len(items)} записей)")

        except Exception as e:
            log(f"Ошибка при получении страницы {page}: {e}", level="error")

        await asyncio.sleep(REQUEST_DELAY_SECONDS)

    return all_announcements

#################################################################################

async def update_goszakup_announcements(bot):
    log(f"Обновление Goszakup: загружаем {PAGES_TO_FETCH} страниц объявлений...")
    
    # 1. Загружаем объявления с сайта
    items_fetched = await _fetch_announcements()
    if not items_fetched:
        return 0

    # 2. Определяем новые объявления
    new_items = await _find_new_announcements(items_fetched)
    if not new_items:
        log("Нет новых объявлений для обновления.")
        return 0

    # 3. Сохраняем новые в БД и чистим старые
    inserted_count, deleted_count = await _save_and_cleanup(new_items)

    # 4. Запускаем обогащение и фильтрацию
    asyncio.create_task(process_html_enrichment_announcements(new_items, bot))

    log(f"Обновление Goszakup завершено: добавлено {inserted_count}, удалено {deleted_count}.")
    return inserted_count


async def _fetch_announcements() -> List[Dict]:
    items = await collect_goszakup_announcements_pages(start_page=1, total_pages=PAGES_TO_FETCH)
    if not items:
        log("Не удалось получить объявления для обновления.", level="warning")
        return []
    log(f"Загружено {len(items)} объявлений с сайта goszakup")
    return items


async def _find_new_announcements(items_fetched: List[Dict]) -> List[Dict]:
    existing_ids = get_recent_announcement_ids(ID_CHECK_LIMIT, "goszakup")
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Извлечены последние {ID_CHECK_LIMIT} announcement_id для сверки")
    
    new_items = [item for item in items_fetched if item.get("id") not in existing_ids]
    for item in new_items:
        item['source'] = 'goszakup'
    new_items.reverse()  # оставляем твой порядок
    return new_items


async def _save_and_cleanup(new_items: List[Dict]) -> tuple[int, int]:
    inserted_count = 0
    deleted_count = 0
    
    if new_items:
        inserted_count = await insert_announcements(new_items, "goszakup")
        log(f"Добавлено {inserted_count} новых объявлений Goszakup в БД.")

        current_count = get_current_announcement_count_from_db("goszakup")
        if current_count > GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT:
            num_to_delete = current_count - GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT
            log(f"Количество объявлений Goszakup ({current_count}) превышает лимит. Удаляю {num_to_delete} старейших.")
            deleted_count = await delete_oldest_announcements("goszakup", num_to_delete)
            log(f"Удалено {deleted_count} старых объявлений Goszakup из БД.")
        else:
            log(f"Количество объявлений Goszakup ({current_count}) не превышает лимит. Удаление не требуется.")
    else:
        log("Нет новых объявлений Goszakup для вставки в таблицу 'announcements'.")
    
    return inserted_count, deleted_count
