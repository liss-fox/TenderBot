from __future__ import annotations

import aiohttp, asyncio, aiofiles, re, os, mimetypes
from config import BASE_URL_SITE, SEM_LIMIT, MAX_RETRIES, RETRY_DELAY, ENABLE_ENRICH_LOGS
from db import save_tender_enrichment
from regions_dict import REGION_CODES
from bs4 import BeautifulSoup
from filter import filter_new_lots, filter_new_announcements_goszakup
from logger import log
import tempfile



HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:139.0) Gecko/20100101 Firefox/139.0",
    "X-Requested-With": "XMLHttpRequest"
}


async def fetch_and_parse_lot_html(lot_id: int) -> tuple[str | None, str | None]:
    url = f"{BASE_URL_SITE}/{lot_id}"
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=10) as resp:
                    if resp.status == 200:
                        html = await resp.text()
                        if ENABLE_ENRICH_LOGS:
                            log(f"[FETCH][GOSZAKUP] Успешно получен HTML для ID={lot_id} (попытка {attempt})")

                        region_code = extract_region_code_from_html(html)
                        signs = extract_signs_from_html(html)
                        return region_code, signs

                    else:
                        log(f"[FETCH] Ошибка HTTP {resp.status} для ID={lot_id} (попытка {attempt})", level="warning")
        except asyncio.TimeoutError:
            log(f"[FETCH][GOSZAKUP] Таймаут при запросе ID={lot_id} (попытка {attempt})", level="warning")
        except Exception as e:
            log(f"[FETCH][GOSZAKUP] Ошибка при запросе ID={lot_id}: {e} (попытка {attempt})", level="warning")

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
    save_tender_enrichment(enriched_lots, "lot")
    await filter_new_lots(enriched_lots, bot)


async def process_html_enrichment_announcements(new_items: list[dict], bot):
    enriched_lots = await enrich_lots_with_region(new_items, "announcement")
    save_tender_enrichment(enriched_lots, "announcement")
    await filter_new_announcements_goszakup(enriched_lots, bot)


########################################

BASE_URL = "https://goszakup.gov.kz"
DOWNLOAD_DIR = tempfile.gettempdir()

async def get_cookies() -> aiohttp.CookieJar | None:
    try:
        session = aiohttp.ClientSession()
        async with session.get(f"{BASE_URL}/ru/search/announce") as resp:
            if resp.status != 200:
                log(f"[ENRICH] Не удалось получить куки, статус {resp.status}", level="error")
                await session.close()
                return None
            jar = session.cookie_jar
            await session.close()
            log("[ENRICH] Куки успешно получены")
            return jar
    except Exception as e:
        log(f"[ENRICH] Ошибка получения куки: {e}", level="error")
        return None


async def fetch_documents_page(tender_id: str, cookies: aiohttp.CookieJar) -> str | None:
    try:
        async with aiohttp.ClientSession(cookie_jar=cookies) as session:
            url = f"{BASE_URL}/ru/announce/index/{tender_id}?tab=documents"
            log(f"[ENRICH] Загружаем страницу документов: {url}")
            async with session.get(url) as resp:
                if resp.status != 200:
                    log(f"[ENRICH] Страница документов недоступна. Статус: {resp.status}", level="error")
                    return None
                html = await resp.text()

                # Сохраняем HTML для отладки
                save_folder = "debug_html"
                os.makedirs(save_folder, exist_ok=True)
                file_path = os.path.join(save_folder, f"documents_{tender_id}.html")
                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(html)
                log(f"[DEBUG] Страница документов сохранена: {file_path}")

                return html
    except Exception as e:
        log(f"[ENRICH] Ошибка загрузки страницы документов: {e}", level="error")
        return None

def extract_spec_button_id(html: str) -> int | None:
    try:
        compressed = ''.join(html.split())
        log("[ENRICH] HTML сжат для поиска 'Техническая спецификация'")
        
        idx = compressed.find("Техническаяспецификация")
        if idx == -1:
            log("[ENRICH] Техническая спецификация не найдена в HTML", level="warning")
            return None
        log(f"[ENRICH] Найдено вхождение 'Техническаяспецификация' на позиции {idx}")
        
        tail = compressed[idx:]
        
        match = re.search(r'onclick="actionModalShowFiles\(\d+?,(\d+?)\);"', tail)
        if not match:
            log("[ENRICH] Не найден onclick с actionModalShowFiles после технической спецификации", level="warning")
            return None
        
        file_id = int(match.group(1))
        log(f"[ENRICH] Найден file_id для технической спецификации: {file_id}")
        return file_id
    
    except Exception as e:
        log(f"[ENRICH] Ошибка в extract_spec_button_id: {e}", level="error")
        return None



async def fetch_modal_file_list(tender_id: str, file_id: int, cookies: aiohttp.CookieJar) -> str | None:
    try:
        async with aiohttp.ClientSession(cookie_jar=cookies) as session:
            url = f"{BASE_URL}/ru/announce/actionAjaxModalShowFiles/{tender_id}/{file_id}"
            log(f"[ENRICH] Запрос модального окна: {url}")
            async with session.get(url, headers={"X-Requested-With": "XMLHttpRequest"}) as resp:
                if resp.status != 200:
                    log(f"[ENRICH] Модальное окно недоступно, статус: {resp.status}", level="error")
                    return None
                return await resp.text()
    except Exception as e:
        log(f"[ENRICH] Ошибка получения модального окна: {e}", level="error")
        return None


def extract_file_url(modal_html: str) -> str | None:
    try:
        soup = BeautifulSoup(modal_html, "html.parser")
        a_tag = soup.find("a", href=True)
        if not a_tag:
            log("[ENRICH] Не найдена ссылка на файл", level="warning")
            return None
        href = a_tag["href"]
        full_url = href if href.startswith("http") else BASE_URL + href
        log(f"[ENRICH] Ссылка на файл: {full_url}")
        return full_url
    except Exception as e:
        log(f"[ENRICH] Ошибка парсинга ссылки на файл: {e}", level="error")
        return None


async def download_file(url: str) -> str | None:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    log(f"[ENRICH] Ошибка скачивания файла: статус {resp.status}", level="error")
                    return None
                
                content = await resp.read()
                cd = resp.headers.get('Content-Disposition', '')
                filename = None
                
                if cd:
                    match = re.findall(r'filename="?([^\'";]+)"?', cd)
                    if match:
                        filename = match[0]
                
                if not filename:
                    filename = url.rstrip("/").split("/")[-1]
                
                if '.' not in filename:
                    ext = mimetypes.guess_extension(resp.headers.get('Content-Type', '').split(';')[0].strip())
                    if ext:
                        filename += ext
                
                if not filename:
                    filename = "downloaded_file"
                
                os.makedirs(DOWNLOAD_DIR, exist_ok=True)
                filepath = os.path.join(DOWNLOAD_DIR, filename)

                async with aiofiles.open(filepath, "wb") as f:
                    await f.write(content)
                
                log(f"[ENRICH] Файл сохранен: {filepath}")
                return filepath
                
    except Exception as e:
        log(f"[ENRICH] Ошибка при скачивании файла: {e}", level="error")
        return None


async def get_specification_file(tender_id: str, progress_callback: callable | None = None) -> str | None:
    async def update_progress_if_needed(stage_key: str, status_icon: str = "🔄"):
        if progress_callback:
            await progress_callback(stage_key, status_icon)

    await update_progress_if_needed("cookies", "🔄")
    cookies = await get_cookies()
    if not cookies:
        await update_progress_if_needed("cookies", "❌")
        return None
    await update_progress_if_needed("cookies", "✅")

    await update_progress_if_needed("page_load", "🔄")
    html = await fetch_documents_page(tender_id, cookies)
    if not html:
        await update_progress_if_needed("page_load", "❌")
        return None
    await update_progress_if_needed("page_load", "✅")

    await update_progress_if_needed("file_search", "🔄")
    file_id = extract_spec_button_id(html)
    if not file_id:
        await update_progress_if_needed("file_search", "❌")
        return None
    await update_progress_if_needed("file_search", "✅")
    
    await update_progress_if_needed("modal_fetch", "🔄")
    modal_html = await fetch_modal_file_list(tender_id, file_id, cookies)
    if not modal_html:
        await update_progress_if_needed("modal_fetch", "❌")
        return None
    await update_progress_if_needed("modal_fetch", "✅")

    await update_progress_if_needed("url_extract", "🔄")
    file_url = extract_file_url(modal_html)
    if not file_url:
        await update_progress_if_needed("url_extract", "❌")
        return None
    await update_progress_if_needed("url_extract", "✅")

    await update_progress_if_needed("download", "🔄")
    file_path = await download_file(file_url)
    if not file_path:
        await update_progress_if_needed("download", "❌")
        return None
    await update_progress_if_needed("download", "✅")

    return file_path


'''
async def test_spec_download():
    tender_id = 14960071  # Подставь любой ID, где точно есть спецификация
    print(f"🔍 Запуск теста загрузки спецификации для tender_id={tender_id}")

    file_path = await get_specification_file(tender_id)

    if file_path:
        print(f"✅ Файл успешно загружен: {file_path}")
    else:
        print("❌ Не удалось получить файл спецификации.")

if __name__ == "__main__":
    asyncio.run(test_spec_download())
'''