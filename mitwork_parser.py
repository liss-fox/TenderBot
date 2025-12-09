import aiohttp
import asyncio
from bs4 import BeautifulSoup, Tag
import json
from typing import List, Dict, Optional, Tuple
from datetime import datetime
import re
import os
import time

from proxy_manager import proxy_manager

from logger import log, parsing_log
from config import (
    MAX_RETRIES, 
    RETRY_DELAY, 
    MITWORK_BASE_BUYS_URL, 
    REQUEST_DELAY_SECONDS,
    CONCURRENT_ANNOUNCEMENT_FETCHES
)
from regions_dict import REGION_CODES, REGION_SEARCH_TERMS
from utils.parcer_utils import (
    clean_and_convert_sum, 
    format_date_string
)


HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
    'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
    'Referer': 'https://www.google.com/',
    'DNT': '1',
    'Connection': 'keep-alive'
}

DEBUG_SAVE_HTML = False
DEBUG_SAVE_HTML_PATH = "bot_downloaded_pages"

# --- Вспомогательные функции ---

def extract_value_from_detail_table(soup: BeautifulSoup, header_text: str) -> str:
    """Извлекает значение из detail-view таблицы по заголовку."""
    th_tag = soup.find('th', string=lambda text: text and header_text in text)
    if th_tag and th_tag.find_next_sibling('td'):
        # Если значение находится внутри <h4>, извлекаем его оттуда
        h4_tag = th_tag.find_next_sibling('td').find('h4')
        if h4_tag:
            return h4_tag.text.strip()
        return th_tag.find_next_sibling('td').text.strip()
    return ""

async def fetch_html(session: aiohttp.ClientSession, url: str) -> Optional[str]:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            async with session.get(url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=15)) as response:
                log(f"Fetching {url} - Status: {response.status} (Попытка {attempt}/{MAX_RETRIES})")
                response.raise_for_status()
                html_content = await response.text()

                if DEBUG_SAVE_HTML:
                    os.makedirs(DEBUG_SAVE_HTML_PATH, exist_ok=True)
                    filename = re.sub(r'[^a-zA-Z0-9_.-]', '_', url)
                    if len(filename) > 200:
                        filename = filename[:200] + '_' + str(datetime.now().timestamp()).replace('.', '')
                    file_path = os.path.join(DEBUG_SAVE_HTML_PATH, f"{filename}.html")
                    try:
                        with open(file_path, 'w', encoding='utf-8') as f:
                            f.write(html_content)
                        log(f"HTML сохранен в {file_path}", level="debug")
                    except Exception as file_e:
                        log(f"Ошибка при сохранении HTML в файл {file_path}: {file_e}", level="error")

                return html_content
        except aiohttp.ClientError as e:
            log(f"Ошибка при запросе страницы {url}: {e} (Попытка {attempt}/{MAX_RETRIES})", level="warning")
        except asyncio.TimeoutError:
            log(f"Таймаут при запросе страницы {url} (Попытка {attempt}/{MAX_RETRIES})", level="warning")
        except Exception as e:
            log(f"Неизвестная ошибка при запросе страницы {url}: {e} (Попытка {attempt}/{MAX_RETRIES})", level="error")

        if attempt < MAX_RETRIES:
            await asyncio.sleep(RETRY_DELAY * attempt)

    log(f"Не удалось получить HTML для {url} после {MAX_RETRIES} попыток.", level="error")
    return None

# --- Парсеры страниц списков ---

async def parse_mitwork_announcements_list_page(session: aiohttp.ClientSession, page_num: int) -> List[Dict]:
    url = f"{MITWORK_BASE_BUYS_URL}?page={page_num}"
    proxy = await proxy_manager.get_proxy()
    
    try:
        async with session.get(url, proxy=proxy, headers=HEADERS, timeout=15) as resp:
            resp.raise_for_status()
            html = await resp.text()
            await proxy_manager.mark_proxy_success(proxy)
    except Exception as e:
        log(f"Ошибка загрузки списка объявлений (стр. {page_num}): {e}", level="warning")
        if proxy:
            await proxy_manager.mark_proxy_failed(proxy)
        return []

    soup = BeautifulSoup(html, 'html.parser')
    announcements_data = []

    grid_view_table = soup.find('table', class_='table table-striped table-bordered')
    if not grid_view_table:
        log(f"Основная таблица объявлений не найдена на странице списка объявлений: {url}", level="warning")
        return []

    tbody = grid_view_table.find('tbody')
    if not tbody:
        log(f"<tbody> не найден в таблице объявлений на странице списка объявлений: {url}", level="warning")
        return []

    rows = tbody.find_all('tr', class_='item')
    if not rows:
        log(f"Строки объявлений (<tr> с class='item') не найдены внутри <tbody> на странице: {url}", level="warning")
        return []

    for row in rows:
        cols = row.find_all('td')

        if len(cols) >= 8:
            announcement_id = row.get('data-key')
            if not announcement_id:
                log(f"Пропущено объявление из списка: не найден data-key в строке {row.prettify()[:100]}...", level="warning")
                continue

            announcement_link_tag = cols[1].find('a', href=lambda href: href and '/publics/buy/' in href)
            announcement_link = announcement_link_tag['href'].strip() if announcement_link_tag else ""

            lots_span = cols[0].find('span', class_='label label-default')
            number_of_lots_text = lots_span.text.strip() if lots_span else "Лотов: 1"
            number_of_lots = int(re.search(r'(\d+)', number_of_lots_text).group(1)) if re.search(r'(\d+)', number_of_lots_text) else 1

            announcements_data.append({
                "id": announcement_id,
                "number_anno": announcement_id,
                "name_ru": cols[1].find('a').text.strip(),
                "link": announcement_link,
                "total_sum": clean_and_convert_sum(cols[2].text.strip()),
                "type": cols[3].text.strip(),
                "publish_date": format_date_string(cols[4].text.strip()),
                "start_date": format_date_string(cols[4].text.strip()),
                "end_date": format_date_string(cols[5].text.strip()),
                "org_bin": cols[6].find('a').text.strip() if cols[6].find('a') else cols[6].text.strip(),
                "status": cols[7].text.strip(),
                "number_of_lots": number_of_lots,
                "source": "mitwork"
            })
        else:
            log(f"Недостаточно колонок в строке объявления на странице {url}: {row.prettify()[:100]}...", level="warning")

    return announcements_data

# --- Парсеры детальных страниц ---

async def parse_mitwork_lot_details(session: aiohttp.ClientSession, lot_url: str) -> Dict:
    parsing_log(f"Парсинг детальной страницы лота: {lot_url}", level="debug")
    
    html_content = await fetch_html(session, lot_url)
    if not html_content:
        log(f"Не удалось получить HTML для детальной страницы лота: {lot_url}", level="warning")
        return {}

    soup = BeautifulSoup(html_content, 'html.parser')
    
    details = {
        "region_name": "",
        "region_code": "",
    }
    
    delivery_locations_table = soup.find('div', id='w1', class_='grid-view') 
    if delivery_locations_table:
        tbody = delivery_locations_table.find('tbody')
        if tbody:
            first_row = tbody.find('tr')
            if first_row:
                tds = first_row.find_all('td')
                if len(tds) >= 2:
                    full_location_text = tds[1].text.strip()
                    full_location_text_lower = full_location_text.lower() # Один раз приводим к нижнему регистру
                    
                    found_region_name = ""
                    found_region_code = ""

                    # Перебираем поисковые термины в заданном порядке
                    # Приоритет отдаем более конкретным или тем, которые идут первыми в REGION_SEARCH_TERMS
                    for code, search_terms_list in REGION_SEARCH_TERMS.items():
                        for term in search_terms_list:
                            if term in full_location_text_lower:
                                found_region_name = REGION_CODES[code]
                                found_region_code = code
                                break # Нашли совпадение для текущего кода региона
                        if found_region_code:
                            break # Нашли регион, выходим из внешнего цикла

                    details["region_name"] = found_region_name
                    details["region_code"] = found_region_code

                    # Логирование для отладки
                    if not found_region_name:
                        log(f"WARNING: Для лота {lot_url} не удалось определить название области из текста: '{full_location_text}'", level="warning")

    log(f"Извлеченные детали лота из {lot_url}: {details}", level="debug")
    return details




# --- Функции оркестрации сбора лотов по объявлению ---

REQUIRED_LOT_HEADERS = {
    "Номер": "lot_number",
    "Наименование": "name_ru",
    "Количество": "quantity",
    "Общая сумма, без НДС": "sum",
}


async def _fetch_mitwork_announcement_page(
    session: aiohttp.ClientSession,
    ann_id: int,
    ann_link: str,
    semaphore: asyncio.Semaphore,
    max_retries: int = 3
) -> Tuple[str, str | None]:
    """
    Пытается загрузить страницу объявления до 3 раз.
    Возвращает (html, proxy) при успехе.
    При полном провале — возвращает ("", None) → это сигнал: ВЫКИНУТЬ объявление из обработки.
    """
    last_proxy = None
    last_error = None

    for attempt in range(1, max_retries + 1):
        async with semaphore:
            proxy = await proxy_manager.get_proxy()
            last_proxy = proxy
            success = False

            try:
                async with session.get(
                    ann_link,
                    proxy=proxy,
                    headers=HEADERS,
                    timeout=20
                ) as resp:

                    if resp.status == 200:
                        html = await resp.text()
                        if proxy:
                            await proxy_manager.mark_proxy_success(proxy)
                        log(f"Успешно загружено объявление {ann_id} с попытки {attempt}", level="debug")
                        return html, proxy

                    # === НЕ 200 ===
                    status = resp.status
                    log(f"Попытка {attempt}/{max_retries} | Объявление {ann_id} | Статус {status}", level="warning")

                    # Баним прокси ТОЛЬКО при явных прокси-ошибках или слишком частых запросах
                    if status in {407, 429, 503}:  # 407 = proxy auth, 429 = rate limit, 503 = иногда прокси
                        if proxy:
                            await proxy_manager.mark_proxy_failed(proxy)
                    # Для 403, 404, 410, 500, 502, 520 — НЕ баним прокси

            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                # Сетевые ошибки — почти всегда прокси виноват
                log(f"Попытка {attempt}/{max_retries} | Объявление {ann_id} | Сетевая ошибка: {e}", level="warning")
                if proxy:
                    await proxy_manager.mark_proxy_failed(proxy)
                last_error = e

            except Exception as e:
                # Любой другой эксепшен — логируем, но прокси не трогаем
                log(f"Попытка {attempt}/{max_retries} | Объявление {ann_id} | Неизвестная ошибка: {e}", level="warning")
                last_error = e

            # Задержка перед следующей попыткой (кроме последней)
            if attempt < max_retries:
                await asyncio.sleep(2 + attempt * 2 + REQUEST_DELAY_SECONDS)

    # === Все попытки провалились ===
    log(f"ОТКАЗ: Объявление {ann_id} НЕ загружено после {max_retries} попыток. Исключаем из текущего цикла.", level="error")
    if last_error:
        log(f"Последняя ошибка для {ann_id}: {last_error}", level="debug")

    # Возвращаем явный сигнал: НЕТ HTML → дальше это объявление будет выкинуто
    return "", None



def _parse_lot_table(soup: BeautifulSoup, ann_id: int, ann_link: str) -> Tag | None:
    """Находит и возвращает HTML-элемент таблицы лотов."""
    if not soup.find('h3', string=re.compile(r"Лоты в объявлении", re.IGNORECASE)):
        log(f"Заголовок 'Лоты в объявлении' не найден на странице {ann_link}. Пропускаю.", level="warning")
        return None
    
    lots_table_container = soup.find('div', id='w3', class_='grid-view') 
    if not lots_table_container:
        log(f"Контейнер div#w3 для лотов не найден на странице {ann_link}. Пропускаю.", level="warning")
        return None

    inner_table = lots_table_container.find('table', class_='table table-striped table-bordered')
    if not inner_table:
        log(f"Внутренняя таблица лотов не найдена в контейнере #w3 на странице {ann_link}. Пропускаю.", level="warning")
        return None
        
    return inner_table


def _extract_column_indices(inner_table: Tag, ann_id: int) -> Dict[str, int]:
    """Извлекает индексы колонок на основе их заголовков."""
    column_indices = {}
    header_row = inner_table.find('thead').find('tr')
    
    if header_row:
        headers = header_row.find_all('th')
        for i, th in enumerate(headers):
            header_text = th.text.strip()
            header_text_cleaned = re.sub(r'\s+', ' ', header_text).strip() 
            
            for required_header, field_name in REQUIRED_LOT_HEADERS.items():
                if required_header.lower() == header_text_cleaned.lower():
                    column_indices[field_name] = i
                    break
    
    missing_headers = [header for header in REQUIRED_LOT_HEADERS.keys() if REQUIRED_LOT_HEADERS[header] not in column_indices]
    if missing_headers:
        log(f"WARNING: Объявление {ann_id}: Не найдены все необходимые заголовки лотов. Пропущенные: {', '.join(missing_headers)}", level="warning")
        
    return column_indices


def _parse_lot_row_data(row: Tag, ann_id: int, column_indices: Dict[str, int]) -> Dict | None:
    """Парсит данные одной строки лота."""
    cols = row.find_all('td', recursive=False)
    
    lot_data = {
        "announcement_id": ann_id,
        "lot_id": "",
        "lot_number": "",
        "name_ru": "",
        "link": "",
        "quantity": 0.0,
        "sum": 0.0,
        "source": "mitwork"
    }
    
    # 1. lot_number (Номер)
    lot_number_idx = column_indices.get("lot_number", -1) 
    if lot_number_idx != -1 and len(cols) > lot_number_idx:
        lot_data["lot_number"] = cols[lot_number_idx].text.strip()

    # 2. name_ru & link & lot_id (Наименование)
    name_ru_idx = column_indices.get("name_ru", -1)
    if name_ru_idx != -1 and len(cols) > name_ru_idx:
        lot_link_tag = cols[name_ru_idx].find('a', href=lambda href: href and '/publics/lot/' in href)
        if lot_link_tag:
            lot_data["name_ru"] = lot_link_tag.text.strip()
            lot_data["link"] = f"{lot_link_tag['href'].strip()}"
            match = re.search(r'/publics/lot/(\d+)', lot_data["link"])
            if match:
                lot_data["lot_id"] = match.group(1)
            else:
                log(f"WARNING: Объявление {ann_id}: Не удалось извлечь lot_id из ссылки лота: {lot_data['link']}", level="warning")
        else:
            lot_data["name_ru"] = cols[name_ru_idx].text.strip()
            log(f"WARNING: Объявление {ann_id}: Не найдена ссылка на детальную страницу лота в 'Наименование'. Строка: {row.prettify()[:100]}", level="warning")

    # 3. quantity (Количество)
    quantity_idx = column_indices.get("quantity", -1)
    if quantity_idx != -1 and len(cols) > quantity_idx:
        try:
            lot_data["quantity"] = float(cols[quantity_idx].text.strip().replace(',', '.'))
        except ValueError:
            log(f"WARNING: Объявление {ann_id}: Не удалось преобразовать количество '{cols[quantity_idx].text.strip()}' в число.", level="warning")
            lot_data["quantity"] = 0.0

    # 4. sum (Общая сумма, без НДС)
    sum_idx = column_indices.get("sum", -1)
    if sum_idx != -1 and len(cols) > sum_idx:
        lot_data["sum"] = clean_and_convert_sum(cols[sum_idx].text.strip())
        
    return lot_data


async def _gather_and_enrich_lots(session: aiohttp.ClientSession, all_lots: List[Dict], semaphore: asyncio.Semaphore, ann_id: int) -> None:
    """Запускает асинхронное обогащение данных лотов и обрабатывает ошибки."""
    lot_detail_tasks = []
    
    for lot_data in all_lots:
        if lot_data["link"]:
            lot_detail_tasks.append(
                asyncio.create_task(
                    _fetch_and_enrich_lot_details(session, lot_data, semaphore)
                )
            )
            
    enriched_results = await asyncio.gather(*lot_detail_tasks, return_exceptions=True)

    for res in enriched_results:
        if isinstance(res, Exception):
            log(f"ERROR: Ошибка при обогащении деталей лота (Объявление {ann_id}): {res}", level="error")


async def _fetch_and_enrich_lot_details(
    session: aiohttp.ClientSession, 
    lot_data: Dict, 
    semaphore: asyncio.Semaphore
) -> Dict:
    async with semaphore:
        detailed_info = await parse_mitwork_lot_details(session, lot_data["link"])
        log(f"Ожидание {REQUEST_DELAY_SECONDS} секунд после запроса для лота ID {lot_data.get('lot_id', 'N/A')}...", level="debug")
        await asyncio.sleep(REQUEST_DELAY_SECONDS)
    
    lot_data.update(detailed_info)
    return lot_data


async def _process_single_announcement_for_lots(session: aiohttp.ClientSession, announcement: Dict, semaphore: asyncio.Semaphore) -> List[Dict]:
    """
    Обрабатывает одно объявление: получает его страницу, парсит базовые данные лотов 
    и запускает асинхронное обогащение деталей.
    """
    ann_id = announcement["id"]
    ann_link = announcement.get("link")

    if not ann_link:
        return []
    
    # 1. Загрузка страницы
    html, _ = await _fetch_mitwork_announcement_page(session, ann_id, ann_link, semaphore)
    if not html:
        return []
        
    soup = BeautifulSoup(html, 'html.parser')
    
    # 2. Нахождение и проверка таблицы лотов
    inner_table = _parse_lot_table(soup, ann_id, ann_link)
    if not inner_table:
        return []

    # 3. Определение индексов колонок
    column_indices = _extract_column_indices(inner_table, ann_id)

    # 4. Парсинг строк
    all_lots_from_announcement = []
    tbody = inner_table.find('tbody')
    if not tbody:
        log(f"tbody не найден в таблице лотов объявления {ann_id}.", level="warning")
        return []
        
    lot_rows = tbody.find_all('tr', recursive=False)
    log(f"Найдено {len(lot_rows)} строк лотов для объявления {ann_id}", level="info")

    for row in lot_rows:
        lot_data = _parse_lot_row_data(row, ann_id, column_indices)
        if lot_data:
            all_lots_from_announcement.append(lot_data)

    if not all_lots_from_announcement:
        return []

    # 5. Асинхронное обогащение (запуск и сбор результатов)
    await _gather_and_enrich_lots(session, all_lots_from_announcement, semaphore, ann_id)

    log(f"DEBUG: Для объявления {ann_id} собрано {len(all_lots_from_announcement)} лотов после детального парсинга.", level="debug")
    return all_lots_from_announcement


# --- Высокоуровневые функции сбора данных ---


async def collect_mitwork_announcements(session: aiohttp.ClientSession,num_pages_to_parse: int) -> List[Dict]:
    all_collected_announcements = []
    log(f"Начинаю сбор объявлений Mitwork с {num_pages_to_parse} страниц.")

    for page_num in range(1, num_pages_to_parse + 1):
        log(f"Парсинг страницы {page_num} из {num_pages_to_parse}...")
        announcements_on_page = await parse_mitwork_announcements_list_page(
            session=session,
            page_num=page_num
        )

        if not announcements_on_page:
            log(f"На странице {page_num} не найдено объявлений. Достигнут конец списка.", level="info")
            break

        all_collected_announcements.extend(announcements_on_page)
        log(f"Со страницы {page_num} собрано {len(announcements_on_page)} объявлений. "
            f"Всего: {len(all_collected_announcements)}")

        if page_num < num_pages_to_parse:
            await asyncio.sleep(REQUEST_DELAY_SECONDS)

    log(f"Завершён сбор объявлений Mitwork. Всего собрано {len(all_collected_announcements)}.")
    return all_collected_announcements


async def collect_mitwork_lots(session: aiohttp.ClientSession,new_announcements: List[Dict]) -> tuple[List[Dict], List[Dict]]:
    """
    Возвращает:
    1. Список объявлений, у которых успешно собраны лоты
    2. Все собранные лоты
    """

    if not new_announcements:
        return [], []

    log(f"Начинаем сбор лотов для {len(new_announcements)} новых объявлений Mitwork...")

    semaphore = asyncio.Semaphore(CONCURRENT_ANNOUNCEMENT_FETCHES)

    async def process_one(ann: Dict) -> tuple[Dict | None, List[Dict]]:
        try:
            lots = await _process_single_announcement_for_lots(session, ann, semaphore)
            if lots:  # если хоть один лот спарсился
                return ann, lots
            else:
                log(f"Объявление {ann['id']} исключено: нет лотов", level="info")
                return None, []
        except Exception as e:
            log(f"Необработанное исключение при обработке объявления {ann.get('id')}: {e}", level="error")
            return None, []

    results = await asyncio.gather(*(process_one(ann) for ann in new_announcements))

    successful_announcements = []
    all_lots = []
    for ann, lots in results:
        if ann:
            successful_announcements.append(ann)
            all_lots.extend(lots)

    log(f"Успешно обработано {len(successful_announcements)} из {len(new_announcements)} объявлений. "
        f"Собрано {len(all_lots)} лотов.")
    
    return successful_announcements, all_lots
