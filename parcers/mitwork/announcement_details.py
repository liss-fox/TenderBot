import asyncio
import re
from typing import List, Dict, Tuple, Optional

import aiohttp
from bs4 import BeautifulSoup, Tag

from .fetch_utils import fetch_html_with_proxy
from .lot_enrichment import _gather_and_enrich_lots
from config import CONCURRENT_ANNOUNCEMENT_FETCHES, MITWORK_HEADERS, REQUEST_DELAY_SECONDS
from proxy_manager import proxy_manager
from logger import log


REQUIRED_LOT_HEADERS = {
    "Номер": "lot_number",
    "Наименование": "name_ru",
    "Количество": "quantity",
    "Общая сумма, без НДС": "sum",
}


async def collect_mitwork_lots(session: aiohttp.ClientSession, new_announcements: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    if not new_announcements:
        return [], []

    log(f"Начинаем сбор лотов для {len(new_announcements)} новых объявлений Mitwork...")
    semaphore = asyncio.Semaphore(CONCURRENT_ANNOUNCEMENT_FETCHES)

    async def process_one(ann: Dict) -> Tuple[Optional[Dict], List[Dict]]:
        try:
            lots = await _process_single_announcement_for_lots(session, ann, semaphore)
            if lots:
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


async def _process_single_announcement_for_lots(session: aiohttp.ClientSession, announcement: Dict, semaphore: asyncio.Semaphore) -> List[Dict]:
    ann_id = announcement["id"]
    ann_link = announcement.get("link")
    if not ann_link:
        return []

    html = await fetch_html_with_proxy(
        session=session,
        url=ann_link,
        semaphore=semaphore,
        max_retries=3,
        identifier=f"Объявление {ann_id}"
    )
    if not html:
        return []

    soup = BeautifulSoup(html, 'html.parser')

    inner_table = _parse_lot_table(soup, ann_id, ann_link)
    if not inner_table:
        return []

    column_indices = _extract_column_indices(inner_table, ann_id)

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

    await _gather_and_enrich_lots(session, all_lots_from_announcement, semaphore, ann_id)

    log(f"DEBUG: Для объявления {ann_id} собрано {len(all_lots_from_announcement)} лотов после детального парсинга.", level="debug")
    return all_lots_from_announcement


def _parse_lot_table(soup: BeautifulSoup, ann_id: int, ann_link: str) -> Optional[Tag]:
    if not soup.find('h3', string=re.compile(r"Лоты в объявлении", re.IGNORECASE)):
        log(f"Заголовок 'Лоты в объявлении' не найден на странице {ann_link}.", level="warning")
        return None

    lots_table_container = soup.find('div', id='w3', class_='grid-view')
    if not lots_table_container:
        log(f"Контейнер div#w3 для лотов не найден на странице {ann_link}.", level="warning")
        return None

    inner_table = lots_table_container.find('table', class_='table table-striped table-bordered')
    if not inner_table:
        log(f"Внутренняя таблица лотов не найдена на странице {ann_link}.", level="warning")
        return None

    return inner_table


def _extract_column_indices(inner_table: Tag, ann_id: int) -> Dict[str, int]:
    column_indices = {}
    header_row = inner_table.find('thead').find('tr')
    if header_row:
        headers = header_row.find_all('th')
        for i, th in enumerate(headers):
            header_text_cleaned = re.sub(r'\s+', ' ', th.text.strip())
            for required_header, field_name in REQUIRED_LOT_HEADERS.items():
                if required_header.lower() == header_text_cleaned.lower():
                    column_indices[field_name] = i
                    break

    missing = [h for h in REQUIRED_LOT_HEADERS if REQUIRED_LOT_HEADERS[h] not in column_indices]
    if missing:
        log(f"WARNING: Объявление {ann_id}: Не найдены заголовки лотов: {', '.join(missing)}", level="warning")

    return column_indices


def _parse_lot_row_data(row: Tag, ann_id: int, column_indices: Dict[str, int]) -> Optional[Dict]:
    from utils.parcer_utils import clean_and_convert_sum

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

    # Номер лота
    idx = column_indices.get("lot_number", -1)
    if idx != -1 and len(cols) > idx:
        lot_data["lot_number"] = cols[idx].text.strip()

    # Наименование и ссылка
    idx = column_indices.get("name_ru", -1)
    if idx != -1 and len(cols) > idx:
        # Используем regex вместо lambda — полностью совместимо с типами bs4
        link_tag = cols[idx].find('a', href=re.compile(r'/publics/lot/'))
        
        if link_tag:
            lot_data["name_ru"] = link_tag.get_text(strip=True)
            href = link_tag.get('href')
            if href:
                lot_data["link"] = href.strip()
                match = re.search(r'/publics/lot/(\d+)', lot_data["link"])
                if match:
                    lot_data["lot_id"] = match.group(1)
        else:
            # Если ссылки нет — берём просто текст ячейки
            lot_data["name_ru"] = cols[idx].get_text(strip=True)

    # Количество
    idx = column_indices.get("quantity", -1)
    if idx != -1 and len(cols) > idx:
        try:
            lot_data["quantity"] = float(cols[idx].text.strip().replace(',', '.'))
        except ValueError:
            lot_data["quantity"] = 0.0

    # Сумма
    idx = column_indices.get("sum", -1)
    if idx != -1 and len(cols) > idx:
        lot_data["sum"] = clean_and_convert_sum(cols[idx].text.strip())

    return lot_data if lot_data["lot_id"] or lot_data["name_ru"] else None