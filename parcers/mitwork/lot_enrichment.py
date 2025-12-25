import asyncio
import re
from typing import List, Dict

import aiohttp
from bs4 import BeautifulSoup

from config import REQUEST_DELAY_SECONDS, CONCURRENT_ANNOUNCEMENT_FETCHES, MAX_RETRIES
from logger import log, parsing_log
from regions_dict import REGION_CODES, REGION_SEARCH_TERMS
from .fetch_utils import fetch_html_with_proxy


async def _gather_and_enrich_lots(session: aiohttp.ClientSession, all_lots: List[Dict], semaphore: asyncio.Semaphore, ann_id: int) -> None:
    lot_detail_tasks = [
        asyncio.create_task(_fetch_and_enrich_lot_details(session, lot_data, semaphore, ann_id))
        for lot_data in all_lots if lot_data.get("link")
    ]

    enriched_results = await asyncio.gather(*lot_detail_tasks, return_exceptions=True)

    for res in enriched_results:
        if isinstance(res, Exception):
            log(f"ERROR: Ошибка при обогащении деталей лота (Объявление {ann_id}): {res}", level="error")


async def _fetch_and_enrich_lot_details(
    session: aiohttp.ClientSession,
    lot_data: Dict,
    semaphore: asyncio.Semaphore,
    ann_id: int
) -> Dict:
    """Загружает детальную страницу лота через прокси и обогащает данные."""
    lot_url = lot_data.get("link")
    if not lot_url:
        return lot_data

    lot_id = lot_data.get("lot_id", "N/A")

    html = await fetch_html_with_proxy(
        session=session,
        url=lot_url,
        semaphore=semaphore,
        max_retries=MAX_RETRIES,
        identifier=f"Лот {lot_id} (Объявление {ann_id})"
    )

    if html:
        detailed_info = _parse_lot_details_from_html(html, lot_url)
        await asyncio.sleep(REQUEST_DELAY_SECONDS)
        lot_data.update(detailed_info)
    else:
        log(f"Не удалось загрузить детальную страницу лота: {lot_url}", level="warning")

    return lot_data


def _parse_lot_details_from_html(html: str, lot_url: str) -> Dict:
    """Чистый парсинг деталей лота из готового HTML (без сетевых операций)."""
    parsing_log(f"Парсинг детальной страницы лота: {lot_url}", level="debug")

    soup = BeautifulSoup(html, 'html.parser')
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
                    full_location_text_lower = full_location_text.lower()

                    found = False
                    for code, search_terms_list in REGION_SEARCH_TERMS.items():
                        for term in search_terms_list:
                            if term in full_location_text_lower:
                                details["region_name"] = REGION_CODES[code]
                                details["region_code"] = code
                                found = True
                                break
                        if found:
                            break

                    if not details["region_name"]:
                        log(f"WARNING: Для лота {lot_url} не удалось определить область из текста: '{full_location_text}'", level="warning")

    log(f"Извлеченные детали лота из {lot_url}: {details}", level="debug")
    return details