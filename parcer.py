import asyncio
import aiohttp
import time
from typing import Set, List, Dict, Any, Optional, Tuple
from config import BASE_URL_LOTS, HEADERS, GOSZAKUP_BATCH_SIZE, TARGET_LOTS_COUNT, PRIMARY_IMPORT_THRESHOLD, ID_CHECK_LIMIT, \
    BASE_URL_ANNOUNCEMENTS, GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT, PAGES_TO_FETCH, REQUEST_DELAY_SECONDS, ENABLE_UPDATE_LOTS_LOGS, \
    ENABLE_UPDATE_ANNOUNCEMENTS_LOGS, ENABLE_LOTS_SYNC, ENABLE_ANNOUNCEMENTS_SYNC, MAX_RETRIES, RETRY_DELAY, PAGES_TO_FETCH_MITWORK, \
    ID_CHECK_LIMIT_MITWORK_ANNOUNCEMENTS, MITWORK_TARGET_ANNOUNCEMENTS_COUNT
from db import insert_lots, count_lots, get_recent_lot_ids, delete_oldest_lots, get_recent_announcement_ids, \
    delete_oldest_announcements, insert_announcements, count_announcements, get_current_announcement_count_from_db
from html_parser import (
    process_html_enrichment_lots, 
    process_html_enrichment_announcements
)
from mitwork_parser import (
    collect_mitwork_announcements,
    collect_mitwork_lots,
)
from db_mitwork_parcer import(
    check_announcement_exists,
    insert_mitwork_lot,
    get_latest_mitwork_announcement_ids
)
from filter import filter_new_items_mitwork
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
        log(f" В базе данных {current_announcements_count} записей объявлений из {GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT} допустимых.")

        if current_announcements_count < PRIMARY_IMPORT_THRESHOLD:
            log("Недостаточно данных объявлений — запускается первичная инициализация.")
            await initialize_announcements_database()
        else:
            log("Данных объявлений достаточно — запускается процедура обновления.")
            await update_goszakup_announcements(bot)
            await update_mitwork_announcements(bot)
    else:
        log("Парсинг объявлений отключён — синхронизация объявлений не выполняется.")

#####################################


async def fetch_lots_async(page):
    params = {"limit": GOSZAKUP_BATCH_SIZE, "page": page}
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
    total_pages = TARGET_LOTS_COUNT // GOSZAKUP_BATCH_SIZE

    if ENABLE_UPDATE_LOTS_LOGS:
        log(f"Инициализация: загружаем {total_pages} страниц по {GOSZAKUP_BATCH_SIZE} записей...")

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
        log(f"Обновление: загружаем {PAGES_TO_FETCH} страниц по {GOSZAKUP_BATCH_SIZE} записей...")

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
    total_pages = GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT // GOSZAKUP_BATCH_SIZE
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Инициализация: загружаем {total_pages} страниц объявлений...")

    goszakup_items = await collect_announcements_pages(start_page=1, total_pages=total_pages)

    goszakup_items.reverse()  # от старых к новым

    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Сохраняем {len(goszakup_items)} объявлений в базу данных...")
    inserted = await insert_announcements(goszakup_items, "goszakup")
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Успешно вставлено: {inserted} объявлений.")



async def update_goszakup_announcements(bot):
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Обновление: загружаем {PAGES_TO_FETCH} страниц объявлений...")

    items_fetched = await collect_announcements_pages(start_page=1, total_pages=PAGES_TO_FETCH)

    if not items_fetched:
        log("Не удалось получить объявления для обновления.", level="warning")
        return 0

    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Загружено {len(items_fetched)} объявлений с сайта goszakup")

    existing_ids = get_recent_announcement_ids(ID_CHECK_LIMIT, "goszakup")
    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"Извлечены последние {ID_CHECK_LIMIT} announcement_id для сверки")

    new_items = [item for item in items_fetched if item.get("id") not in existing_ids]

    if not new_items:
        log("Нет новых объявлений для обновления.")
        return 0
    
    for item in new_items:
        item['source'] = 'goszakup'

    new_items.reverse()

    inserted_count = 0
    deleted_count = 0

    if new_items:
        inserted_count = await insert_announcements(new_items, "goszakup")
        log(f"Добавлено {inserted_count} новых объявлений Goszakup в БД.")

        current_count = get_current_announcement_count_from_db("goszakup")
        
        if current_count > GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT:
            num_to_delete = current_count - GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT
            log(f"Количество объявлений Goszakup ({current_count}) превышает лимит ({GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT}). Запускаю удаление {num_to_delete} старейших.")

            deleted_count = await delete_oldest_announcements("goszakup", num_to_delete)
            log(f"Удалено {deleted_count} старых объявлений Goszakup из БД.")
        else:
            log(f"Количество объявлений Goszakup ({current_count}) не превышает лимит ({GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT}). Удаление не требуется.")
    else:
        log("Нет новых объявлений Goszakup для вставки в таблицу 'announcements'.")

    asyncio.create_task(process_html_enrichment_announcements(new_items, bot))

    if ENABLE_UPDATE_ANNOUNCEMENTS_LOGS:
        log(f"!!! Обновление Goszakup завершено: удалено {deleted_count}, добавлено {inserted_count} новых.")
    
    return inserted_count



async def update_mitwork_announcements(bot):
    log("Запускается процедура обновления объявлений и лотов Mitwork.kz.")
    
    mitwork_new_announcements_for_filter = [] # Список новых объявлений Mitwork для передачи в фильтр
    mitwork_new_lots_for_filter = [] # Список новых лотов Mitwork для передачи в фильтр

    try:
        async with aiohttp.ClientSession() as session:
            all_website_announcements = await collect_mitwork_announcements(PAGES_TO_FETCH_MITWORK)
            
            if not all_website_announcements:
                log("Не удалось собрать объявления Mitwork с сайта.", level="warning")
                return

            log(f"С сайта Mitwork загруженно {len(all_website_announcements)} объявлений.")

            existing_mitwork_announcement_ids = await get_latest_mitwork_announcement_ids(
                limit=ID_CHECK_LIMIT_MITWORK_ANNOUNCEMENTS
            )
            log(f"Из БД получено {len(existing_mitwork_announcement_ids)} последних ID объявлений Mitwork для сверки.")
            
            new_announcements_to_insert = []
            for ann in all_website_announcements:
                # Преобразуем ID объявления с сайта в строку для сравнения с набором из БД
                announcement_id_str = str(ann.get("id")) 
                if announcement_id_str not in existing_mitwork_announcement_ids:
                    new_announcements_to_insert.append(ann)
            
            if not new_announcements_to_insert:
                log("Нет новых объявлений Mitwork для вставки в базу данных (с учетом последних 250 ID).", level="info")
            else:
                log(f"Найдено {len(new_announcements_to_insert)} новых объявлений Mitwork для вставки.")
                # 3. Сохраняем новые объявления Mitwork.kz
                inserted_count = await insert_announcements(new_announcements_to_insert, "mitwork")
                log(f"Вставлено {inserted_count} новых объявлений Mitwork в БД.")
            
            current_mitwork_announcements_count = get_current_announcement_count_from_db("mitwork")
            
            if current_mitwork_announcements_count > MITWORK_TARGET_ANNOUNCEMENTS_COUNT:
                num_to_delete = current_mitwork_announcements_count - MITWORK_TARGET_ANNOUNCEMENTS_COUNT
                log(f"Количество объявлений Mitwork ({current_mitwork_announcements_count}) превышает лимит ({MITWORK_TARGET_ANNOUNCEMENTS_COUNT}). Запускаю удаление {num_to_delete} старейших.")
                
                deleted_count = await delete_oldest_announcements("mitwork", num_to_delete)
                log(f"Удалено {deleted_count} старых объявлений Mitwork из БД.")
            else:
                log(f"Количество объявлений Mitwork ({current_mitwork_announcements_count}) не превышает лимит ({MITWORK_TARGET_ANNOUNCEMENTS_COUNT}). Удаление не требуется.")

            if new_announcements_to_insert:
                log(f"Начинаем сбор лотов для {len(new_announcements_to_insert)} новых объявлений Mitwork.")
                # 4. Собираем детальные лоты для *только новых* объявлений
                all_new_lots = await collect_mitwork_lots(session, new_announcements_to_insert)
                
                if not all_new_lots:
                    log("Не удалось собрать лоты для новых объявлений Mitwork.", level="warning")
                else:
                    log(f"Для новых объявлений Mitwork собрано {len(all_new_lots)} лотов.")
                    
                    # 5. Сохраняем новые лоты Mitwork.kz
                    inserted_lots_count = 0
                    for lot in all_new_lots:
                        success = await insert_mitwork_lot(lot) # Использование обновленной функции
                        if success:
                            inserted_lots_count += 1
                            mitwork_new_lots_for_filter.append(lot) # Добавляем лот в список для фильтра
                    log(f"Вставлено {inserted_lots_count} новых лотов Mitwork в БД.")

                    mitwork_new_announcements_for_filter = new_announcements_to_insert
            
            # 6. Вызываем фильтрацию
            if mitwork_new_announcements_for_filter or mitwork_new_lots_for_filter:
                log("Запускается фильтрация новых объявлений и лотов Mitwork.")
                await filter_new_items_mitwork(mitwork_new_announcements_for_filter, mitwork_new_lots_for_filter, bot)
            else:
                log("Нет новых объявлений или лотов Mitwork для передачи в фильтрацию.", level="info")

    except Exception as e:
        log(f"Критическая ошибка в update_mitwork_announcements: {e}", level="error")

    log("Процедура обновления объявлений и лотов Mitwork.kz завершена.")
