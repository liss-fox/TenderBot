import aiohttp
import asyncio
from bs4 import BeautifulSoup
import json
from typing import List, Dict, Optional
from datetime import datetime
import re
import os
import time

from proxy_manager import ProxyManager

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
    html_content = await fetch_html(session, url)
    if not html_content:
        return []

    soup = BeautifulSoup(html_content, 'html.parser')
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

async def _process_single_announcement_for_lots(session: aiohttp.ClientSession, ann: Dict, semaphore: asyncio.Semaphore) -> List[Dict]:
    """
    Обрабатывает одно объявление: получает его страницу и парсит базовые данные лотов.
    Использует семафор для ограничения одновременных запросов к Mitwork.kz.
    """
    all_lots_from_announcement = [] 

    announcement_id = ann.get("id")
    announcement_link = ann.get("link")

    if not announcement_link:
        log(f"Пропущено объявление ID {announcement_id}: нет ссылки на детальную страницу.", level="warning")
        return []
    
    async with semaphore:
        log(f"Парсинг базовых данных лотов для объявления ID {announcement_id} по ссылке: {announcement_link}")
        
        html_content = await fetch_html(session, announcement_link)
        if not html_content:
            log(f"Не удалось получить HTML для детальной страницы объявления {announcement_id}.", level="warning")
            return []
        
        log(f"Ожидание {REQUEST_DELAY_SECONDS} секунд после запроса для объявления ID {announcement_id}...", level="debug")
        await asyncio.sleep(REQUEST_DELAY_SECONDS)

    soup = BeautifulSoup(html_content, 'html.parser')
    
    lots_header = soup.find('h3', string=re.compile(r"Лоты в объявлении", re.IGNORECASE))
    if not lots_header:
        log(f"Заголовок 'Лоты в объявлении' не найден на странице {announcement_link}. Пропускаю лоты для этого объявления.", level="warning")
        return []
    
    lots_table_container = soup.find('div', id='w3', class_='grid-view') 
    if not lots_table_container:
        log(f"Контейнер div#w3 для лотов не найден на странице {announcement_link}. Пропускаю лоты для этого объявления.", level="warning")
        return []

    inner_table = lots_table_container.find('table', class_='table table-striped table-bordered')
    if not inner_table:
        log(f"Внутренняя таблица лотов не найдена в контейнере #w3 на странице {announcement_link}. Пропускаю лоты для этого объявления.", level="warning")
        return []

    tbody = inner_table.find('tbody')
    if not tbody:
        log(f"tbody не найден в таблице лотов объявления на странице {announcement_link}.", level="warning")
        return []
    
    lot_rows = tbody.find_all('tr', recursive=False)
    log(f"Найдено {len(lot_rows)} строк лотов для объявления {announcement_id} на странице {announcement_link}", level="info")
    if not lot_rows:
        log(f"Не найдено строк лотов в таблице для объявления {announcement_id} на странице {announcement_link}.", level="info")
        return []

    REQUIRED_LOT_HEADERS = {
        "Номер": "lot_number",
        "Наименование": "name_ru",
        "Количество": "quantity",
        "Общая сумма, без НДС": "sum",
    }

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
        log(f"WARNING: Объявление {announcement_id}: Не найдены все необходимые заголовки колонок лотов на странице {announcement_link}. Пропущенные: {', '.join(missing_headers)}", level="warning")

    lot_detail_tasks = []
    for row in lot_rows:
        cols = row.find_all('td', recursive=False)
        
        lot_data = {
            "announcement_id": announcement_id,
            "lot_id": "",
            "lot_number": "",
            "name_ru": "",
            "link": "",
            "quantity": 0.0,
            "sum": 0.0,
            "source": "mitwork"
        }

        # Логика извлечения lot_number (без изменений, как в исходном файле)
        lot_number_idx = column_indices.get("lot_number", -1) 
        if lot_number_idx != -1 and len(cols) > lot_number_idx:
            lot_data["lot_number"] = cols[lot_number_idx].text.strip()
        
        name_ru_idx = column_indices.get("name_ru", -1)
        if name_ru_idx != -1 and len(cols) > name_ru_idx:
            lot_link_tag = cols[name_ru_idx].find('a', href=lambda href: href and '/publics/lot/' in href)
            if lot_link_tag:
                lot_data["name_ru"] = lot_link_tag.text.strip()
                lot_data["link"] = f"{lot_link_tag['href'].strip()}"
            else:
                lot_data["name_ru"] = cols[name_ru_idx].text.strip()
                log(f"WARNING: Объявление {announcement_id}: Не найдена ссылка на детальную страницу лота в строке, колонка 'Наименование'. Строка: {row.prettify()[:100]}", level="warning")

            match = re.search(r'/publics/lot/(\d+)', lot_data["link"])
            if match:
                lot_data["lot_id"] = match.group(1)
            else:
                log(f"WARNING: Объявление {announcement_id}: Не удалось извлечь lot_id из ссылки лота: {lot_data['link']}", level="warning")

        quantity_idx = column_indices.get("quantity", -1)
        if quantity_idx != -1 and len(cols) > quantity_idx:
            try:
                lot_data["quantity"] = float(cols[quantity_idx].text.strip().replace(',', '.'))
            except ValueError:
                log(f"WARNING: Объявление {announcement_id}: Не удалось преобразовать количество '{cols[quantity_idx].text.strip()}' в число для лота.", level="warning")
                lot_data["quantity"] = 0.0

        sum_idx = column_indices.get("sum", -1)
        if sum_idx != -1 and len(cols) > sum_idx:
            lot_data["sum"] = clean_and_convert_sum(cols[sum_idx].text.strip())
        
        all_lots_from_announcement.append(lot_data)

        if lot_data["link"]:
            lot_detail_tasks.append(
                asyncio.create_task(
                    _fetch_and_enrich_lot_details(session, lot_data, semaphore)
                )
            )
    
    enriched_results = await asyncio.gather(*lot_detail_tasks, return_exceptions=True)

    for res in enriched_results:
        if isinstance(res, Exception):
            log(f"ERROR: Ошибка при обогащении деталей лота: {res}", level="error")

    log(f"DEBUG: Для объявления {announcement_id} собрано {len(all_lots_from_announcement)} лотов после детального парсинга.", level="debug")
    return all_lots_from_announcement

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

# --- Высокоуровневые функции сбора данных ---

async def collect_mitwork_announcements(num_pages_to_parse: int) -> List[Dict]:
    all_collected_announcements = []
    log(f"Начинаю сбор объявлений Mitwork с {num_pages_to_parse} страниц.")

    async with aiohttp.ClientSession() as session:
        for page_num in range(1, num_pages_to_parse + 1):
            log(f"Парсинг страницы {page_num} из {num_pages_to_parse}...")
            announcements_on_page = await parse_mitwork_announcements_list_page(session, page_num)
            
            if not announcements_on_page:
                log(f"На странице {page_num} не найдено объявлений. Возможно, достигнут конец списка.", level="info")
                break

            all_collected_announcements.extend(announcements_on_page)
            log(f"Со страницы {page_num} собрано {len(announcements_on_page)} объявлений. Всего собрано: {len(all_collected_announcements)}")

            if page_num < num_pages_to_parse:
                await asyncio.sleep(REQUEST_DELAY_SECONDS)

    log(f"Завершён сбор объявлений Mitwork. Всего собрано {len(all_collected_announcements)} объявлений.")
    return all_collected_announcements

async def collect_mitwork_lots(session: aiohttp.ClientSession, new_announcements: List[Dict]) -> List[Dict]:
    """
    Собирает базовую информацию о лотах из таблиц на детальных страницах объявлений Mitwork.kz.
    Использует параллельные запросы (asyncio.gather), с ограничением одновременных запросов через семафор.
    """
    all_collected_lots = []
    log(f"Начинаю сбор базовой информации о лотах для {len(new_announcements)} новых объявлений Mitwork.")

    semaphore = asyncio.Semaphore(CONCURRENT_ANNOUNCEMENT_FETCHES)

    tasks = []
    for ann in new_announcements:
        tasks.append(
            asyncio.create_task(
                _process_single_announcement_for_lots(session, ann, semaphore)
            )
        )

    results = await asyncio.gather(*tasks, return_exceptions=True)

    for res in results:
        if isinstance(res, Exception):
            log(f"Ошибка при обработке объявления: {res}", level="error")
        else:
            all_collected_lots.extend(res)

    log(f"Завершён сбор базовой информации о лотах Mitwork. Всего собрано {len(all_collected_lots)} лотов.")
    return all_collected_lots


# --- Основной блок для тестирования ---
'''
if __name__ == "__main__":
    async def main_test_collect_mitwork_lots():
        test_new_announcements = [
            {
                "id": 165013,
                "link": "https://eep.mitwork.kz/ru/publics/buy/165013",
                "number_of_lots": 46,
                "source": "mitwork"
            },
            {
                "id": 165010,
                "link": "https://eep.mitwork.kz/ru/publics/buy/165010",
                "number_of_lots": 1,
                "source": "mitwork"
            },
            {
                "id": 164995,
                "link": "https://eep.mitwork.kz/ru/publics/buy/164995",
                "number_of_lots": 1,
                "source": "mitwork"
            },
            {
                "id": 164993,
                "link": "https://eep.mitwork.kz/ru/publics/buy/164993",
                "number_of_lots": 1,
                "source": "mitwork"
            },
            {
                "id": 164992,
                "link": "https://eep.mitwork.kz/ru/publics/buy/164992",
                "number_of_lots": 1,
                "source": "mitwork"
            }
        ]
        
        log(f"Тестирование collect_mitwork_lots (параллельный сбор объявлений с контролем через семафор, лимит {CONCURRENT_ANNOUNCEMENT_FETCHES} одновременных запросов, и задержкой {REQUEST_DELAY_SECONDS} сек. после каждого запроса).")
        
        start_time = time.time()
        async with aiohttp.ClientSession() as session:
            collected_lots = await collect_mitwork_lots(session, test_new_announcements)
        end_time = time.time()
        
        elapsed_time = end_time - start_time
        log(f"Сбор лотов завершен за: {elapsed_time:.2f} секунд.")

        log(f"Всего собрано лотов: {len(collected_lots)}")

        log("\nПримеры первых 3 собранных лотов (включая детали):")
        for i, lot in enumerate(collected_lots[:3]):
            log(f"Лот {i+1}: {json.dumps(lot, ensure_ascii=False, indent=2)}")

    log("Запуск mitwork_parser.py как основного скрипта для тестирования collect_mitwork_lots (параллельный сбор объявлений).")
    asyncio.run(main_test_collect_mitwork_lots())
'''