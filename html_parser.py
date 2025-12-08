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


from proxy_manager import proxy_manager

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:139.0) Gecko/20100101 Firefox/139.0",
    "X-Requested-With": "XMLHttpRequest"
}


async def fetch_and_parse_lot_html(
    session: aiohttp.ClientSession,
    lot_id: str,
    max_wait_seconds: int = 30
) -> tuple[str | None, str | None]:
    """
    Получает HTML страницы лота/объявления и извлекает region_code + signs.
    """
    url = f"{BASE_URL_SITE}/{lot_id}"

    try:
        current_proxy = await asyncio.wait_for(
            proxy_manager.get_proxy(),
            timeout=max_wait_seconds
        )
    except asyncio.TimeoutError:
        log(f"[ENRICH] Таймаут ({max_wait_seconds}с) ожидания прокси для ID={lot_id}. "
            f"Объявление придёт без региона.", level="warning")
        return None, None

    if not current_proxy:
        log(f"[ENRICH] Прокси не получен для ID={lot_id} (возможно, все в бане).", level="info")
        return None, None

    # Теперь делаем запрос через уже открытый session
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            async with session.get(
                url,
                proxy=current_proxy,
                headers=HEADERS,
                timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:

                if resp.status == 200:
                    html = await resp.text()
                    await proxy_manager.mark_proxy_success(current_proxy)
                    
                    region_code = extract_region_code_from_html(html)
                    signs = extract_signs_from_html(html)
                    
                    if ENABLE_ENRICH_LOGS:
                        log(f"[ENRICH] Успешно: ID={lot_id} → регион {region_code}", level="debug")
                    
                    return region_code or None, signs or None

                else:
                    log(f"[ENRICH] HTTP {resp.status} для ID={lot_id} (попытка {attempt})", level="warning")
                    await proxy_manager.mark_proxy_failed(current_proxy)

        except (asyncio.TimeoutError, aiohttp.ClientError) as e:
            log(f"[ENRICH] Ошибка сети для ID={lot_id} (попытка {attempt}): {e}", level="warning")
            await proxy_manager.mark_proxy_failed(current_proxy)

        except Exception as e:
            log(f"[ENRICH] Неизвестная ошибка для ID={lot_id}: {e}", level="error")
            await proxy_manager.mark_proxy_failed(current_proxy)

        if attempt < MAX_RETRIES:
            await asyncio.sleep(RETRY_DELAY * attempt)

    # Все попытки провалились
    log(f"[ENRICH] Не удалось получить данные для ID={lot_id} после {MAX_RETRIES} попыток", level="warning")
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

def extract_invited_supplier_from_html(html: str) -> str | None:
    """Извлекает название приглашённого поставщика."""
    soup = BeautifulSoup(html, "html.parser")
    
    for th in soup.find_all("th", string=re.compile(r"Приглашенный\s+поставщик", re.I)):
        td = th.find_next_sibling("td")
        if not td:
            continue
        supplier = td.get_text(strip=True)
        if supplier and supplier.lower() not in {"—", "-", "не указан", ""}:
            return supplier
    
    log("[PARSE] Приглашённый поставщик не найден или пустой", level="info")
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



def get_region_name_by_code(code: str | None) -> str:
    if not code or len(code) < 9:
        return ""
    
    prefix = code[:2]
    for region_code, region_name in REGION_CODES.items():
        if region_code.startswith(prefix):
            return region_name
    
    return ""


async def enrich_lots_with_region(items: list[dict], tender_type: str = "announcement") -> list[dict]:
    """
    Обогащает объявления регионами и признаками (signs).
    Работает даже если все прокси в бане — просто возвращает без региона.
    """
    if tender_type != "announcement":
        log(f"[ENRICH] Неподдерживаемый tender_type: {tender_type}", level="error")
        return items

    if not items:
        return items

    semaphore = asyncio.Semaphore(SEM_LIMIT)

    async def enrich_announcement(item: dict) -> dict:
        async with semaphore:
            ann_id = item.get("number_anno", "")
            if "-" in ann_id:
                ann_id = ann_id.split("-")[0]

            if not ann_id:
                return item

            # Попытка получить прокси с таймаутом — не виснем вечно
            try:
                proxy = await asyncio.wait_for(proxy_manager.get_proxy(), timeout=30)
            except asyncio.TimeoutError:
                log(f"[ENRICH] Нет доступных прокси для ID={ann_id} (таймаут 30с). Пропускаем регион.", level="info")
                item["region_code"] = ""
                item["region_name"] = ""
                item["signs"] = ""
                item["supplier"] = ""
                return item

            # Защита: если вдруг proxy_manager вернул None (хотя не должен)
            if not proxy:
                log(f"[ENRICH] Получен пустой прокси для ID={ann_id}", level="warning")
                item["region_code"] = ""
                item["region_name"] = ""
                item["signs"] = ""
                item["supplier"] = ""
                return item
            
            # Делаем запрос через одну сессию
            try:
                async with aiohttp.ClientSession(headers=HEADERS, timeout=aiohttp.ClientTimeout(total=20)) as session:
                    async with session.get(
                        f"{BASE_URL_SITE}/{ann_id}",
                        proxy=proxy
                    ) as resp:

                        if resp.status == 200:
                            html = await resp.text()
                            await proxy_manager.mark_proxy_success(proxy)

                            region_code = extract_region_code_from_html(html)
                            supplier = extract_invited_supplier_from_html(html)
                            signs = extract_signs_from_html(html)

                            item["region_code"] = region_code or ""
                            item["region_name"] = get_region_name_by_code(region_code) or ""
                            item["signs"] = signs or ""
                            item["supplier"]    = supplier or ""


                            if ENABLE_ENRICH_LOGS and region_code:
                                log(f"[ENRICH] ID={ann_id} → регион: {item['region_name']} ({region_code})")
                            return item

                        else:
                            log(f"[ENRICH] HTTP {resp.status} для ID={ann_id}", level="warning")
                            await proxy_manager.mark_proxy_failed(proxy)

            except Exception as e:
                log(f"[ENRICH] Ошибка при запросе ID={ann_id}: {e}", level="warning")
                if proxy:
                    await proxy_manager.mark_proxy_failed(proxy)

            # Если дошли сюда — не удалось
            item["region_code"] = ""
            item["region_name"] = ""
            item["signs"] = ""
            return item

    # Запускаем все задачи
    log(f"[ENRICH] Запуск обогащения {len(items)} объявлений...")
    enriched = await asyncio.gather(*(enrich_announcement(item) for item in items))
    
    log(f"[ENRICH] Обогащение завершено {len(enriched)} объявлений (регионы).")
    return enriched



async def process_html_enrichment_announcements(new_items: list[dict], bot):
    enriched_lots = await enrich_lots_with_region(new_items, "announcement")
    await save_tender_enrichment(enriched_lots, "announcement")
    await filter_new_announcements_goszakup(enriched_lots, bot)
