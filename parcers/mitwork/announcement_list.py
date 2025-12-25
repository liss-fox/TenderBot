import asyncio
import re
from typing import List, Dict, Union

import aiohttp
from bs4 import BeautifulSoup, Tag

from config import MITWORK_BASE_BUYS_URL, MITWORK_HEADERS, REQUEST_DELAY_SECONDS
from proxy_manager import proxy_manager
from logger import log
from utils.parcer_utils import clean_and_convert_sum, format_date_string


async def collect_mitwork_announcements(session: aiohttp.ClientSession, num_pages_to_parse: int) -> List[Dict]:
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


async def parse_mitwork_announcements_list_page(
    session: aiohttp.ClientSession, 
    page_num: int
) -> List[Dict]:
    url = f"{MITWORK_BASE_BUYS_URL}?page={page_num}"
    proxy = await proxy_manager.get_proxy()

    try:
        async with session.get(url, proxy=proxy, headers=MITWORK_HEADERS, timeout=15) as resp:
            resp.raise_for_status()
            html = await resp.text()
            await proxy_manager.mark_proxy_success(proxy)
    except Exception as e:
        log(f"Ошибка загрузки списка объявлений (стр. {page_num}): {e}", level="warning")
        if proxy:
            await proxy_manager.mark_proxy_failed(proxy)
        return []

    soup = BeautifulSoup(html, 'html.parser')
    announcements_data: List[Dict] = []

    # Поиск основной таблицы
    grid_view_table = soup.find('table', class_='table table-striped table-bordered')
    if not grid_view_table:
        log(f"Основная таблица объявлений не найдена на странице {url}", level="warning")
        return []

    tbody = grid_view_table.find('tbody')
    if not tbody:
        log(f"<tbody> не найден в таблице объявлений на странице {url}", level="warning")
        return []

    rows = tbody.find_all('tr', class_='item')
    if not rows:
        log(f"Строки объявлений не найдены на странице: {url}", level="warning")
        return []

    for row in rows:
        cols = row.find_all('td')
        if len(cols) < 8:
            continue

        announcement_id = row.get('data-key')
        if not announcement_id:
            continue

        # Ссылка и название объявления
        announcement_link_tag = cols[1].find('a', href=re.compile(r'/publics/buy/'))
        announcement_link = announcement_link_tag['href'].strip() if announcement_link_tag else ""
        name_ru = announcement_link_tag.text.strip() if announcement_link_tag else cols[1].text.strip()

        # Количество лотов
        lots_span = cols[0].find('span', class_='label label-default')
        number_of_lots_text = lots_span.text.strip() if lots_span else ""
        match = re.search(r'(\d+)', number_of_lots_text or "Лотов: 1")
        number_of_lots = int(match.group(1)) if match else 1

        # Сумма
        total_sum = clean_and_convert_sum(cols[2].text.strip()) if len(cols) > 2 else 0

        # Организатор (БИН)
        org_bin = ""
        if len(cols) > 6:
            org_link_tag = cols[6].find('a')
            org_bin = org_link_tag.text.strip() if org_link_tag else cols[6].text.strip()

        # Остальные поля с защитой от выхода за границы
        type_val = cols[3].text.strip() if len(cols) > 3 else ""
        publish_date_val = format_date_string(cols[4].text.strip()) if len(cols) > 4 else None
        end_date_val = format_date_string(cols[5].text.strip()) if len(cols) > 5 else None
        status_val = cols[7].text.strip() if len(cols) > 7 else ""

        announcements_data.append({
            "id": announcement_id,
            "number_anno": announcement_id,
            "name_ru": name_ru,
            "link": announcement_link,
            "total_sum": total_sum,
            "type": type_val,
            "publish_date": publish_date_val,
            "start_date": publish_date_val,  # как в оригинале
            "end_date": end_date_val,
            "org_bin": org_bin,
            "status": status_val,
            "number_of_lots": number_of_lots,
            "source": "mitwork"
        })

    return announcements_data