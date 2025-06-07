import aiohttp, asyncio, re
from config import BASE_URL_SITE, SEM_LIMIT, MAX_RETRIES, RETRY_DELAY, ENABLE_ENRICH_LOGS
from db import save_tender_regions
from regions_dict import REGION_CODES
from bs4 import BeautifulSoup
from filter import filter_new_lots, filter_new_announcements
from logger import log


async def fetch_html_for_lot_with_retry(lot_id: int) -> str:
    url = f"{BASE_URL_SITE}/{lot_id}"
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=10) as resp:  # таймаут в 10 секунд
                    if resp.status == 200:
                        html = await resp.text()
                        if ENABLE_ENRICH_LOGS:
                            log(f"[FETCH] Успешно получен HTML для ID={lot_id} (попытка {attempt})")
                        return html
                    else:
                        log(f"[FETCH] Ошибка HTTP {resp.status} для ID={lot_id} (попытка {attempt})", level="warning")
        except asyncio.TimeoutError:
            log(f"[FETCH] Таймаут при запросе ID={lot_id} (попытка {attempt})", level="warning")
        except Exception as e:
            log(f"[FETCH] Ошибка при запросе ID={lot_id}: {e} (попытка {attempt})", level="warning")

        if attempt < MAX_RETRIES:
            await asyncio.sleep(RETRY_DELAY * attempt)  # экспоненциальная задержка

    log(f"[FETCH] Не удалось получить HTML для ID={lot_id} после {MAX_RETRIES} попыток", level="error")
    return ""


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
                html = await fetch_html_for_lot_with_retry(lot_main_id)
                region_code = extract_region_code_from_html(html)
                lot["region_code"] = region_code or ""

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
                html = await fetch_html_for_lot_with_retry(announcement_main_id)
                region_code = extract_region_code_from_html(html)
                item["region_code"] = region_code or ""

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
    save_tender_regions(enriched_lots, "lot")
    await filter_new_lots(enriched_lots, bot)


async def process_html_enrichment_announcements(new_items: list[dict], bot):
    enriched_lots = await enrich_lots_with_region(new_items, "announcement")
    save_tender_regions(enriched_lots, "announcement")
    await filter_new_announcements(enriched_lots, bot)



