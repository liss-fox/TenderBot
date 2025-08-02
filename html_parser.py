from __future__ import annotations

import aiohttp
from aiohttp import ClientTimeout
import asyncio, aiofiles, re, os, mimetypes
from config import BASE_URL_SITE, SEM_LIMIT, MAX_RETRIES, RETRY_DELAY, ENABLE_ENRICH_LOGS
from db import save_tender_enrichment
from regions_dict import REGION_CODES
from bs4 import BeautifulSoup
from filter import filter_new_lots, filter_new_announcements_goszakup
from logger import log
import tempfile


from proxy_manager import ProxyManager

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:139.0) Gecko/20100101 Firefox/139.0",
    "X-Requested-With": "XMLHttpRequest"
}


async def fetch_and_parse_lot_html(lot_id: int) -> tuple[str | None, str | None]:
    url = f"{BASE_URL_SITE}/{lot_id}"

    proxy_manager = ProxyManager()
    current_proxy = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            current_proxy = await proxy_manager.get_proxy()
            if not current_proxy:
                log(f"[FETCH][GOSZAKUP] Не удалось получить прокси для ID={lot_id}. Пропуск попытки {attempt}.", level="error")
                await asyncio.sleep(RETRY_DELAY * attempt)
                continue

            async with aiohttp.ClientSession(headers=HEADERS) as session: # Используем aiohttp.ClientSession
                async with session.get(url, timeout=10, proxy=current_proxy) as resp:
                    if resp.status == 200:
                        html = await resp.text()
                        if ENABLE_ENRICH_LOGS:
                            log(f"[FETCH][GOSZAKUP] Успешно получен HTML для ID={lot_id} (попытка {attempt})")
                        
                        await proxy_manager.mark_proxy_success(current_proxy)

                        region_code = extract_region_code_from_html(html)
                        signs = extract_signs_from_html(html)
                        return region_code, signs

                    else:
                        log(f"[FETCH] Ошибка HTTP {resp.status} для ID={lot_id} (попытка {attempt})", level="warning")
                        await proxy_manager.mark_proxy_failed(current_proxy)
                        current_proxy = None

        except asyncio.TimeoutError:
            log(f"[FETCH][GOSZAKUP] Таймаут при запросе ID={lot_id} (попытка {attempt}) через {current_proxy}", level="warning")
            if current_proxy:
                await proxy_manager.mark_proxy_failed(current_proxy)
                current_proxy = None

        except aiohttp.ClientError as e:
            log(f"[FETCH][GOSZAKUP] Ошибка клиента aiohttp для ID={lot_id}: {e} (попытка {attempt}) через {current_proxy}", level="warning")
            if current_proxy:
                await proxy_manager.mark_proxy_failed(current_proxy)
                current_proxy = None

        except Exception as e:
            log(f"[FETCH][GOSZAKUP] Неизвестная ошибка при запросе ID={lot_id}: {e} (попытка {attempt}) через {current_proxy}", level="error")
            if current_proxy:
                await proxy_manager.mark_proxy_failed(current_proxy)
                current_proxy = None

        if attempt < MAX_RETRIES:
            await asyncio.sleep(RETRY_DELAY * attempt)

    log(f"[FETCH] Не удалось получить HTML для ID={lot_id} после {MAX_RETRIES} попыток", level="error")
    return None, None


def extract_region_code_from_html(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    label_cells = soup.find_all("th", string=re.compile("Юр. адрес организатора", re.I))


    if not label_cells:
        log("[PARSE] Не найдено ячеек с 'Юр. адрес организатора' в HTML", level="warning")
        return None

    for label_cell in label_cells:
        next_td = label_cell.find_next_sibling("td")
        if not next_td:
            log("[PARSE] Нет следующей ячейки после 'Юр. адрес организатора'", level="warning")
            continue
        address_text = next_td.get_text(strip=True)

        match = re.search(r"\b\d{9}\b", address_text)

        if match:
            region_code = match.group(0)
            return region_code

    log("[PARSE] Региональный код не найден в адресе", level="warning")
    return None

def extract_signs_from_html(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    label_cells = soup.find_all("th", string=re.compile("Признаки", re.I))

    if not label_cells:
        log("[PARSE] Не найдено ячеек с 'Признаки' в HTML", level="warning")
        return None

    for label_cell in label_cells:
        next_td = label_cell.find_next_sibling("td")
        if not next_td:
            log("[PARSE] Нет следующей ячейки после 'Признаки'", level="warning")
            continue
        signs_text = next_td.get_text(strip=True)
        return signs_text

    log("[PARSE] Признаки не найдены", level="warning")
    return None



def get_region_name_by_code(code: str) -> str | None:
    if not code or len(code) < 9:
        return None

    prefix = code[:2]

    for region_code, region_name in REGION_CODES.items():
        if region_code.startswith(prefix):
            return region_name

    return None


async def enrich_lots_with_region(items: list[dict], tender_type: str) -> list[dict]:
    semaphore = asyncio.Semaphore(SEM_LIMIT)

    async def enrich_lot(lot):
        async with semaphore:
            lot_main_id = lot.get("trd_buy_number_anno", "").split("-")[0]
            try:
                region_code, signs = await fetch_and_parse_lot_html(lot_main_id)
                lot["region_code"] = region_code or ""
                lot["signs"] = signs or ""

                region_name = get_region_name_by_code(region_code) if region_code else None
                lot["region_name"] = region_name or ""

                if region_code and region_name:
                    if ENABLE_ENRICH_LOGS:
                        log(f"[ENRICH] Лот ID={lot_main_id} - регион '{region_name}' ({region_code})")
                else:
                    log(f"[ENRICH] Лот ID={lot_main_id} - не удалось определить регион", level="warning")

            except Exception as e:
                log(f"[ENRICH] Ошибка при обработке лота ID={lot_main_id}: {e}", level="error")
                lot["region_code"] = ""
                lot["region_name"] = ""
            return lot

    async def enrich_announcement(item):
        async with semaphore:
            announcement_main_id = item.get("number_anno", "").split("-")[0]
            try:
                region_code, signs = await fetch_and_parse_lot_html(announcement_main_id)
                item["region_code"] = region_code or ""
                item["signs"] = signs or "" 

                region_name = get_region_name_by_code(region_code) if region_code else None
                item["region_name"] = region_name or ""

                if region_code and region_name:
                    if ENABLE_ENRICH_LOGS:
                        log(f"[ENRICH] Объявление ID={announcement_main_id} - регион '{region_name}' ({region_code})")
                else:
                    log(f"[ENRICH] Объявление ID={announcement_main_id} - не удалось определить регион", level="warning")

            except Exception as e:
                log(f"[ENRICH] Ошибка при обработке объявления ID={announcement_main_id}: {e}", level="error")
                item["region_code"] = ""
                item["region_name"] = ""
            return item

    if tender_type == "lot":
        tasks = [enrich_lot(item) for item in items]
    elif tender_type == "announcement":
        tasks = [enrich_announcement(item) for item in items]
    else:
        log(f"[ENRICH] Недоступный формат tender_type={tender_type}", level="error")
        return items  # просто возвращаем без изменений

    enriched_items = await asyncio.gather(*tasks)
    log(f"[ENRICH] Обогащение завершено для {len(items)} {tender_type}(ов).")
    return enriched_items


async def process_html_enrichment_lots(lots: list[dict], bot):
    enriched_lots = await enrich_lots_with_region(lots, "lot")
    await save_tender_enrichment(enriched_lots, "lot")
    await filter_new_lots(enriched_lots, bot)


async def process_html_enrichment_announcements(new_items: list[dict], bot):
    enriched_lots = await enrich_lots_with_region(new_items, "announcement")
    await save_tender_enrichment(enriched_lots, "announcement")
    await filter_new_announcements_goszakup(enriched_lots, bot)
