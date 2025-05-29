import requests
import asyncio
from config import BASE_URL_LOTS, HEADERS, BATCH_SIZE, TARGET_LOTS_COUNT, PRIMARY_IMPORT_THRESHOLD, ID_CHECK_LIMIT, \
    BASE_URL_ANNOUNCEMENTS, TARGET_ANNOUNCEMENTS_COUNT, PAGES_TO_FETCH, REQUEST_DELAY_SECONDS
from db import insert_lots, count_lots, get_recent_lot_ids, delete_oldest_lots, get_recent_announcement_ids, \
    delete_oldest_announcements, insert_announcements, count_announcements
from filter import filter_new_lots, filter_new_announcements
from logger import log


async def sync_lots_and_announcements(bot):
    # Синхронизация лотов
    current_lots_count = count_lots()
    log(f"В базе данных {current_lots_count} записей лотов из {TARGET_LOTS_COUNT} допустимых.")

    if current_lots_count < PRIMARY_IMPORT_THRESHOLD:
        log("Недостаточно данных лотов — запускается первичная инициализация.")
        await initialize_lots_database()
    else:
        log("Данных лотов достаточно — запускается процедура обновления.")
        await update_lots(bot)

    # Синхронизация объявлений
    current_announcements_count = count_announcements()
    log(f" В базе данных {current_announcements_count} записей объявлений из {TARGET_ANNOUNCEMENTS_COUNT} допустимых.")

    if current_announcements_count < PRIMARY_IMPORT_THRESHOLD:
        log("Недостаточно данных объявлений — запускается первичная инициализация.")
        await initialize_announcements_database()
    else:
        log("Данных объявлений достаточно — запускается процедура обновления.")
        await update_announcements(bot)

#####################################
async def fetch_lots(page):
    params = {"limit": BATCH_SIZE, "page": page}
    response = requests.get(BASE_URL_LOTS, headers=HEADERS, params=params)
    response.raise_for_status()
    return response.json().get("items", [])


async def collect_lots_pages(start_page, total_pages):
    """Собирает заданное количество страниц подряд, начиная с start_page"""
    all_lots = []

    for page in range(start_page, start_page + total_pages):
        try:
            log(f"[INFO] Загружаем страницу {page}...")
            lots = await fetch_lots(page)
            if not lots:
                log(f"Пустая страница {page}", level="warning")
                continue

            all_lots.extend(lots)
            log(f"[INFO] Загружено {len(lots)} записей с страницы {page}")

        except Exception as e:
            log(f"Ошибка при получении страницы {page}: {e}", level="error")

        await asyncio.sleep(REQUEST_DELAY_SECONDS)

    return all_lots


async def initialize_lots_database():
    total_pages = TARGET_LOTS_COUNT // BATCH_SIZE
    log(f"Инициализация: загружаем {total_pages} страниц по {BATCH_SIZE} записей...")

    all_lots = await collect_lots_pages(start_page=1, total_pages=total_pages)

    # Переворачиваем весь список: от старых к новым
    all_lots.reverse()

    log(f"Сохраняем {len(all_lots)} записей в базу данных...")
    inserted_count = insert_lots(all_lots)
    log(f"Успешно вставлено: {inserted_count} записей.")


async def update_lots(bot):
    log(f"Обновление: загружаем {PAGES_TO_FETCH} страниц по {BATCH_SIZE} записей...")

    items_fetched = await collect_lots_pages(start_page=1, total_pages=PAGES_TO_FETCH)

    if not items_fetched:
        log("Не удалось получить данные для обновления.", level="warning")
        return 0

    log(f" Загружено {len(items_fetched)} записей с сайта")

    existing_ids = get_recent_lot_ids(ID_CHECK_LIMIT)
    log(f" Из базы данных извлечены последние {ID_CHECK_LIMIT} lot_id для сверки")

    new_lots = [lot for lot in items_fetched if lot.get("id") not in existing_ids]

    if not new_lots:
        log(" Нет новых лотов для обновления.")
        return 0

    new_lots.reverse()  # от старых к новым

    deleted_count = delete_oldest_lots(len(new_lots))
    inserted_count = insert_lots(new_lots)

    await filter_new_lots(new_lots, bot)

    log(f"!!! Обновление: удалено {deleted_count}, добавлено {inserted_count} новых.")
    return inserted_count


#####################################

async def fetch_announcements(page):
    """Запрашивает данные объявлений для указанной страницы"""
    params = {"limit": BATCH_SIZE, "page": page}
    response = requests.get(BASE_URL_ANNOUNCEMENTS, headers=HEADERS, params=params)
    response.raise_for_status()
    return response.json().get("items", [])


async def collect_announcements_pages(start_page, total_pages):
    """Собирает заданное количество страниц объявлений подряд"""
    all_announcements = []

    for page in range(start_page, start_page + total_pages):
        try:
            log(f" Загружаем страницу {page} объявлений...")
            items = await fetch_announcements(page)
            if not items:
                log(f"Пустая страница {page}", level="warning")
                continue

            all_announcements.extend(items)
            log(f"Страница {page} загружена ({len(items)} записей)")

        except Exception as e:
            log(f"Ошибка при получении страницы {page}: {e}", level="error")

        await asyncio.sleep(REQUEST_DELAY_SECONDS)

    return all_announcements


async def initialize_announcements_database():
    total_pages = TARGET_ANNOUNCEMENTS_COUNT // BATCH_SIZE
    log(f"Инициализация: загружаем {total_pages} страниц объявлений...")

    all_items = await collect_announcements_pages(start_page=1, total_pages=total_pages)

    all_items.reverse()  # от старых к новым

    log(f"Сохраняем {len(all_items)} объявлений в базу данных...")
    inserted = insert_announcements(all_items)
    log(f"Успешно вставлено: {inserted} объявлений.")


async def update_announcements(bot):
    log(f"Обновление: загружаем {PAGES_TO_FETCH} страниц объявлений...")

    items_fetched = await collect_announcements_pages(start_page=1, total_pages=PAGES_TO_FETCH)

    if not items_fetched:
        log("Не удалось получить объявления для обновления.", level="warning")
        return 0

    log(f"Загружено {len(items_fetched)} объявлений с сайта")

    existing_ids = get_recent_announcement_ids(ID_CHECK_LIMIT)
    log(f"Извлечены последние {ID_CHECK_LIMIT} announcement_id для сверки")

    new_items = [item for item in items_fetched if item.get("id") not in existing_ids]

    if not new_items:
        log("Нет новых объявлений для обновления.")
        return 0

    new_items.reverse()

    deleted_count = delete_oldest_announcements(len(new_items))
    inserted_count = insert_announcements(new_items)

    await filter_new_announcements(new_items, bot)

    log(f"!!! Обновление: удалено {deleted_count}, добавлено {inserted_count} новых.")
    return inserted_count

