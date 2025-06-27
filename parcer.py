
import asyncio
import aiohttp
from config import BASE_URL_LOTS, HEADERS, BATCH_SIZE, TARGET_LOTS_COUNT, PRIMARY_IMPORT_THRESHOLD, ID_CHECK_LIMIT, \
    BASE_URL_ANNOUNCEMENTS, TARGET_ANNOUNCEMENTS_COUNT, PAGES_TO_FETCH, REQUEST_DELAY_SECONDS, ENABLE_UPDATE_LOTS_LOGS, \
    ENABLE_UPDATE_ANNOUNCEMENTS_LOGS, ENABLE_LOTS_SYNC, ENABLE_ANNOUNCEMENTS_SYNC, MAX_RETRIES, RETRY_DELAY
from db import insert_lots, count_lots, get_recent_lot_ids, delete_oldest_lots, get_recent_announcement_ids, \
    delete_oldest_announcements, insert_announcements, count_announcements
from html_parser import process_html_enrichment_lots, process_html_enrichment_announcements
from logger import log


async def sync_lots_and_announcements(bot):
    # Синхронизация лотов
    if ENABLE_LOTS_SYNC:
        current_lots_count = count_lots()
        log(f"В базе данных {current_lots_count} записей лотов из {TARGET_LOTS_COUNT} допустимых.")

        if current_lots_count < PRIMARY_IMPORT_THRESHOLD:
            log("Недостаточно данных лотов — запускается первичная инициализация.")
            await initialize_lots_database()
        else:
            log("Данных лотов достаточно — запускается процедура обновления.")
            await update_lots(bot)
    else:
        log("Парсинг лотов отключён — синхронизация лотов не выполняется.")

    # Синхронизация объявлений
    if ENABLE_ANNOUNCEMENTS_SYNC:
        current_announcements_count = count_announcements()
        log(f" В базе данных {current_announcements_count} записей объявлений из {TARGET_ANNOUNCEMENTS_COUNT} допустимых.")

        if current_announcements_count < PRIMARY_IMPORT_THRESHOLD:
            log("Недостаточно данных объявлений — запускается первичная инициализация.")
            await initialize_announcements_database()
        else:
            log("Данных объявлений достаточно — запускается процедура обновления.")
            await update_announcements(bot)
    else:
        log("Парсинг объявлений отключён — синхронизация объявлений не выполняется.")

#####################################


async def fetch_lots_async(page):
    params = {"limit": BATCH_SIZE, "page": page}
    url = BASE_URL_LOTS # Использовать BASE_URL_LOTS
    for attempt in range(1, MAX_RETRIES + 1): # Добавить MAX_RETRIES и RETRY_DELAY
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=HEADERS, params=params, timeout=10) as resp:
                    resp.raise_for_status() # Это вызовет исключение для HTTP ошибок (4xx, 5xx)
                    json_data = await resp.json() # Сначала ожидаем результат JSON
                    return json_data.get("items", []) # Теперь вызываем .get() на полученном словаре
        except asyncio.TimeoutError:
            log(f"[FETCH_LOTS] Таймаут при запросе страницы {page} (попытка {attempt})", level="warning")
        except aiohttp.ClientError as e: # Отлавливаем ошибки aiohttp, включая ConnectionError
            log(f"[FETCH_LOTS] Ошибка клиента при запросе страницы {page}: {e} (попытка {attempt})", level="warning")
        except Exception as e:
            log(f"[FETCH_LOTS] Неожиданная ошибка при запросе страницы {page}: {e} (попытка {attempt})", level="error")

        if attempt < MAX_RETRIES:
            await asyncio.sleep(RETRY_DELAY * attempt) # Задержка между попытками
    log(f"[FETCH_LOTS] Не удалось получить страницу {page} после {MAX_RETRIES} попыток", level="error")
    return [] # Возвращаем пустой список, если все попытки неудачны


async def collect_lots_pages(start_page, total_pages):
    """Собирает заданное количество страниц подряд, начиная с start_page"""
    all_lots = []

    for page in range(start_page, start_page + total_pages):
        try:
            if ENABLE_UPDATE_LOTS_LOGS:
                log(f"Загружаем страницу {page}...")

            lots = await fetch_lots_async(page)
            if not lots:
                if ENABLE_UPDATE_LOTS_LOGS:
                    log(f"Пустая страница {page}", level="warning")
                continue

            all_lots.extend(lots)

            if ENABLE_UPDATE_LOTS_LOGS:
                log(f"Загружено {len(lots)} записей с страницы {page}")

        except Exception as e:
            log(f"Ошибка при получении страницы {page}: {e}", level="error")

        await asyncio.sleep(REQUEST_DELAY_SECONDS)

    return all_lots



async def initialize_lots_database():
    total_pages = TARGET_LOTS_COUNT // BATCH_SIZE

    if ENABLE_UPDATE_LOTS_LOGS:
        log(f"Инициализация: загружаем {total_pages} страниц по {BATCH_SIZE} записей...")

    all_lots = await collect_lots_pages(start_page=1, total_pages=total_pages)

    # Переворачиваем весь список: от старых к новым
    all_lots.reverse()

    if ENABLE_UPDATE_LOTS_LOGS:
        log(f"Сохраняем {len(all_lots)} записей в базу данных...")

    inserted_count = insert_lots(all_lots)

    if ENABLE_UPDATE_LOTS_LOGS:
        log(f"Успешно вставлено: {inserted_count} записей.")



async def update_lots(bot):
    if ENABLE_UPDATE_LOTS_LOGS:
        log(f"Обновление: загружаем {PAGES_TO_FETCH} страниц по {BATCH_SIZE} записей...")

    items_fetched = await collect_lots_pages(start_page=1, total_pages=PAGES_TO_FETCH)

    if not items_fetched:
        if ENABLE_UPDATE_LOTS_LOGS:
            log("Не удалось получить данные для обновления.", level="warning")
        return 0

    if ENABLE_UPDATE_LOTS_LOGS:
        log(f" Загружено {len(items_fetched)} записей с сайта")

    existing_ids = get_recent_lot_ids(ID_CHECK_LIMIT)
    if ENABLE_UPDATE_LOTS_LOGS:
        log(f" Из базы данных извлечены последние {ID_CHECK_LIMIT} lot_id для сверки")

    new_lots = [lot for lot in items_fetched if lot.get("id") not in existing_ids]

    if not new_lots:
        log(" Нет новых лотов для обновления.")
        return 0

    new_lots.reverse()  # от старых к новым

    deleted_count = delete_oldest_lots(len(new_lots))
    inserted_count = insert_lots(new_lots)

    asyncio.create_task(process_html_enrichment_lots(new_lots, bot))

    log(f"!!! Обновление: удалено {deleted_count}, добавлено {inserted_count} новых.")
    return inserted_count



#####################################

async def fetch_announcements_async(page):
    params = {"limit": BATCH_SIZE, "page": page}
    url = BASE_URL_ANNOUNCEMENTS # Использовать BASE_URL_ANNOUNCEMENTS
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=HEADERS, params=params, timeout=10) as resp:
                    resp.raise_for_status()
                    json_data = await resp.json() # Сначала ожидаем результат JSON
                    return json_data.get("items", []) # Теперь вызываем .get() на полученном словаре
        except asyncio.TimeoutError:
            log(f"[FETCH_ANNOUNCEMENTS] Таймаут при запросе страницы {page} (попытка {attempt})", level="warning")
        except aiohttp.ClientError as e:
            log(f"[FETCH_ANNOUNCEMENTS] Ошибка клиента при запросе страницы {page}: {e} (попытка {attempt})", level="warning")
        except Exception as e:
            log(f"[FETCH_ANNOUNCEMENTS] Неожиданная ошибка при запросе страницы {page}: {e} (попытка {attempt})", level="error")

        if attempt < MAX_RETRIES:
            await asyncio.sleep(RETRY_DELAY * attempt)
    log(f"[FETCH_ANNOUNCEMENTS] Не удалось получить страницу {page} после {MAX_RETRIES} попыток", level="error")
    return []


async def collect_announcements_pages(start_page, total_pages):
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



async def initialize_announcements_database():
    total_pages = TARGET_ANNOUNCEMENTS_COUNT // BATCH_SIZE
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Инициализация: загружаем {total_pages} страниц объявлений...")

    all_items = await collect_announcements_pages(start_page=1, total_pages=total_pages)

    all_items.reverse()  # от старых к новым

    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Сохраняем {len(all_items)} объявлений в базу данных...")
    inserted = insert_announcements(all_items)
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Успешно вставлено: {inserted} объявлений.")



async def update_announcements(bot):
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Обновление: загружаем {PAGES_TO_FETCH} страниц объявлений...")

    items_fetched = await collect_announcements_pages(start_page=1, total_pages=PAGES_TO_FETCH)

    if not items_fetched:
        log("Не удалось получить объявления для обновления.", level="warning")
        return 0

    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Загружено {len(items_fetched)} объявлений с сайта")

    existing_ids = get_recent_announcement_ids(ID_CHECK_LIMIT)
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Извлечены последние {ID_CHECK_LIMIT} announcement_id для сверки")

    new_items = [item for item in items_fetched if item.get("id") not in existing_ids]

    if not new_items:
        log("Нет новых объявлений для обновления.")
        return 0

    new_items.reverse()

    deleted_count = delete_oldest_announcements(len(new_items))
    inserted_count = insert_announcements(new_items)

    asyncio.create_task(process_html_enrichment_announcements(new_items, bot))

    log(f"!!! Обновление: удалено {deleted_count}, добавлено {inserted_count} новых.")
    return inserted_count

