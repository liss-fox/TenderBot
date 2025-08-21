import os, tempfile, aiohttp, re, mimetypes
import asyncio
from aiohttp import ClientTimeout
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from logger import log
from aiogram.exceptions import TelegramBadRequest
from bs4 import BeautifulSoup
import aiofiles
from typing import Union

download_spec_router = Router()

BASE_URL = "https://goszakup.gov.kz"
DOWNLOAD_DIR = tempfile.gettempdir()
ACTIVE_DOWNLOADS = {} 

TIMEOUT_GENERAL = ClientTimeout(total=30)
TIMEOUT_COOKIES = ClientTimeout(total=10)
TIMEOUT_DOWNLOAD = ClientTimeout(total=60) 

async def get_cookies() -> aiohttp.CookieJar:
    """
    Асинхронно получает куки с сайта.
    Выбрасывает исключение при ошибке.
    """
    try:
        session = aiohttp.ClientSession(timeout=TIMEOUT_COOKIES)
        async with session.get(f"{BASE_URL}/ru/search/announce") as resp:
            if resp.status != 200:
                log(f"[ENRICH] Не удалось получить куки, статус {resp.status}", level="error")
                raise aiohttp.ClientResponseError(
                    request_info=resp.request_info,
                    history=resp.history,
                    status=resp.status,
                    message="Не удалось получить куки"
                )
            jar = session.cookie_jar
            log("[ENRICH] Куки успешно получены")
            return jar
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        log(f"[ENRICH] Критическая ошибка получения куки: {e}", level="error")
        raise
    finally:
        if 'session' in locals() and not session.closed:
            await session.close()


async def fetch_documents_page(session: aiohttp.ClientSession, tender_id: str) -> str:
    """
    Загружает страницу документов тендера, используя существующую сессию.
    """
    url = f"{BASE_URL}/ru/announce/index/{tender_id}?tab=documents"
    log(f"[ENRICH] Загружаем страницу документов: {url}")
    async with session.get(url, timeout=TIMEOUT_GENERAL) as resp:
        if resp.status != 200:
            log(f"[ENRICH] Страница документов недоступна. Статус: {resp.status}", level="error")
            raise aiohttp.ClientResponseError(
                request_info=resp.request_info,
                history=resp.history,
                status=resp.status,
                message="Страница документов недоступна"
            )
        html = await resp.text()
        return html

def extract_spec_button_id(html: str) -> int:
    """
    Извлекает file_id для технической спецификации.
    Использует поиск по строке, как в предыдущей версии.
    """
    # Удаляем все пробельные символы для простого поиска
    clean_html = ''.join(html.split())
    
    # Ищем подстроку "Техническаяспецификация"
    target_string = 'Техническаяспецификация'
    if target_string not in clean_html:
        log("[ENRICH] Техническая спецификация не найдена в HTML", level="warning")
        raise ValueError("Техническая спецификация не найдена.")

    # Находим индекс начала нужного фрагмента
    start_index = clean_html.find(target_string)
    
    # Ищем onclick после найденного текста
    onclick_pattern = r'onclick="actionModalShowFiles\(\d+?,(\d+?)\);"'
    match = re.search(onclick_pattern, clean_html[start_index:])
    
    if not match:
        log("[ENRICH] Не найден onclick с actionModalShowFiles", level="warning")
        raise ValueError("Не найден обработчик для открытия модального окна.")
    
    file_id = int(match.group(1))
    log(f"[ENRICH] Найден file_id для технической спецификации: {file_id}")
    return file_id


async def fetch_modal_file_list(session: aiohttp.ClientSession, tender_id: str, file_id: int) -> str:
    """
    Запрашивает модальное окно со списком файлов, используя существующую сессию.
    """
    url = f"{BASE_URL}/ru/announce/actionAjaxModalShowFiles/{tender_id}/{file_id}"
    log(f"[ENRICH] Запрос модального окна: {url}")
    headers = {"X-Requested-With": "XMLHttpRequest"}
    async with session.get(url, headers=headers, timeout=TIMEOUT_GENERAL) as resp:
        if resp.status != 200:
            log(f"[ENRICH] Модальное окно недоступно, статус: {resp.status}", level="error")
            raise aiohttp.ClientResponseError(
                request_info=resp.request_info,
                history=resp.history,
                status=resp.status,
                message="Модальное окно недоступно"
            )
        return await resp.text()

def extract_file_url(modal_html: str) -> str:
    """
    Извлекает ссылку на файл из HTML модального окна.
    """
    soup = BeautifulSoup(modal_html, "html.parser")
    a_tag = soup.find("a", href=True)
    if not a_tag:
        log("[ENRICH] Не найдена ссылка на файл", level="warning")
        raise ValueError("Не найдена ссылка на файл.")
    
    href = a_tag["href"]
    full_url = href if href.startswith("http") else BASE_URL + href
    log(f"[ENRICH] Ссылка на файл: {full_url}")
    return full_url


async def download_file(session: aiohttp.ClientSession, url: str) -> str:
    """
    Скачивает файл и возвращает путь к нему.
    """
    log(f"[ENRICH] Загрузка файла: {url}")
    async with session.get(url, timeout=TIMEOUT_DOWNLOAD) as resp:
        if resp.status != 200:
            log(f"[ENRICH] Ошибка скачивания файла: статус {resp.status}", level="error")
            raise aiohttp.ClientResponseError(
                request_info=resp.request_info,
                history=resp.history,
                status=resp.status,
                message="Ошибка скачивания файла"
            )
        
        cd = resp.headers.get('Content-Disposition', '')
        filename = None
        
        # Надежный способ извлечения имени файла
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
        
        if not filename or filename.startswith("?"):
            filename = "downloaded_file"
        
        # Создаем директорию для загрузок, если ее нет
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        filepath = os.path.join(DOWNLOAD_DIR, filename)

        async with aiofiles.open(filepath, "wb") as f:
            async for chunk in resp.content.iter_chunked(8192):
                await f.write(chunk)
        
        log(f"[ENRICH] Файл сохранен: {filepath}")
        return filepath


# Главная функция-координатор
async def get_specification_file(tender_id: str, user_id: int, progress_callback: Union[callable, None] = None) -> Union[str, None]:
    """
    Скачивает файл спецификации, отслеживая прогресс и обрабатывая ошибки.
    """
    if user_id not in ACTIVE_DOWNLOADS:
        ACTIVE_DOWNLOADS[user_id] = {}

    if tender_id not in ACTIVE_DOWNLOADS[user_id]:
        ACTIVE_DOWNLOADS[user_id][tender_id] = {"status": "idle", "lock": asyncio.Lock()}

    current_lock = ACTIVE_DOWNLOADS[user_id][tender_id]["lock"]

    if current_lock.locked():
        return None
    
    async with current_lock:
        if ACTIVE_DOWNLOADS[user_id][tender_id]["status"] == "completed":
            return None
        
        ACTIVE_DOWNLOADS[user_id][tender_id]["status"] = "in_progress"
        file_path = None
        session = None

        try:
            async def update_progress_if_needed(stage_key: str, status_icon: str = "🔄"):
                if progress_callback:
                    await progress_callback(stage_key, status_icon)

            await update_progress_if_needed("cookies", "🔄")
            cookies = await get_cookies()
            await update_progress_if_needed("cookies", "✅")
            
            # Создаем единую сессию для всех последующих запросов
            session = aiohttp.ClientSession(cookie_jar=cookies)
            
            await update_progress_if_needed("page_load", "�")
            html = await fetch_documents_page(session, tender_id)
            await update_progress_if_needed("page_load", "✅")

            await update_progress_if_needed("file_search", "🔄")
            file_id = extract_spec_button_id(html)
            await update_progress_if_needed("file_search", "✅")
            
            await update_progress_if_needed("modal_fetch", "🔄")
            modal_html = await fetch_modal_file_list(session, tender_id, file_id)
            await update_progress_if_needed("modal_fetch", "✅")

            await update_progress_if_needed("url_extract", "🔄")
            file_url = extract_file_url(modal_html)
            await update_progress_if_needed("url_extract", "✅")

            await update_progress_if_needed("download", "🔄")
            file_path = await download_file(session, file_url)
            await update_progress_if_needed("download", "✅")

            ACTIVE_DOWNLOADS[user_id][tender_id]["status"] = "completed"
            return file_path

        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as e:
            log(f"[SPEC] Ошибка в процессе загрузки спецификации для ID={tender_id}: {e}", level="error")
            ACTIVE_DOWNLOADS[user_id][tender_id]["status"] = "failed"
            # Если произошла ошибка, мы можем пометить текущий этап как ❌
            # Код для этого находится в обработчике `handle_get_spec`
            raise e
            
        except Exception as e:
            # Ловим любые другие непредвиденные ошибки
            log(f"[SPEC] Непредвиденная ошибка в процессе загрузки: {e}", level="critical")
            ACTIVE_DOWNLOADS[user_id][tender_id]["status"] = "failed"
            raise e

        finally:
            # Убедимся, что сессия закрыта
            if session and not session.closed:
                await session.close()

@download_spec_router.message(F.text.startswith('https://'))
async def handle_link(message: Message):
    """
    Обрабатывает сообщения с ссылками на тендер и предлагает скачать спецификацию.
    """
    url = message.text
    # Используем регулярное выражение для поиска tender_id в ссылке
    match = re.search(r'/ru/announce/index/(\d+)', url)
    
    if match:
        tender_id = match.group(1)
        log(f"[USER] Получена ссылка, найден ID тендера: {tender_id}")
        
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📥 Скачать спецификацию", callback_data=f"get_spec:{tender_id}")]
        ])
        
        await message.answer(
            f"Я нашел тендер с ID `{tender_id}`. Нажмите, чтобы начать скачивание спецификации.",
            reply_markup=keyboard,
            parse_mode="Markdown"
        )
    else:
        log(f"[USER] Получена ссылка, но ID тендера не найден: {url}", level="warning")
        await message.answer("Я не смог найти ID тендера в этой ссылке. Пожалуйста, убедитесь, что это ссылка на страницу тендера на сайте goszakup.gov.kz.")


# Обработчик кнопки, который использует логику выше
@download_spec_router.callback_query(F.data.startswith("get_spec:"))
async def handle_get_spec(callback: CallbackQuery, bot):
    tender_id = callback.data.split(":")[1]
    user_id = callback.from_user.id

    if ACTIVE_DOWNLOADS.get(user_id, {}).get(tender_id, {}).get("lock") and ACTIVE_DOWNLOADS[user_id][tender_id]["lock"].locked():
        await callback.answer("Загрузка уже выполняется. Пожалуйста, подождите...", show_alert=True)
        return
    
    if ACTIVE_DOWNLOADS.get(user_id, {}).get(tender_id, {}).get("status") == "completed":
        await callback.answer("Спецификация уже была успешно загружена ранее.", show_alert=True)
        return
    
    if ACTIVE_DOWNLOADS.get(user_id, {}).get(tender_id, {}).get("status") == "failed":
        del ACTIVE_DOWNLOADS[user_id][tender_id]
        # Если у пользователя больше нет активных загрузок, можно очистить и его
        if not ACTIVE_DOWNLOADS[user_id]:
            del ACTIVE_DOWNLOADS[user_id]

    await callback.answer()
    
    stages = {
        "cookies": {"text": "Получение куки", "icon": "⚪️"},
        "page_load": {"text": "Загрузка страницы документов", "icon": "⚪️"},
        "file_search": {"text": "Поиск технической спецификации", "icon": "⚪️"},
        "modal_fetch": {"text": "Загрузка списка файлов", "icon": "⚪️"},
        "url_extract": {"text": "Извлечение ссылки на файл", "icon": "⚪️"},
        "download": {"text": "Скачивание файла", "icon": "⚪️"},
        "send": {"text": "Отправка файла", "icon": "⚪️"},
    }

    def generate_progress_text(current_stage_key=None, final_message: str | None = None):
        if final_message:
            return final_message

        lines = [f"📊 **Статус загрузки спецификации для тендера** `{tender_id}`:\n"]
        for key, stage in stages.items():
            icon = stage["icon"]
            if key == current_stage_key:
                icon = "🔄"
            lines.append(f"{icon} {stage['text']}")
        return "\n".join(lines)

    progress_msg = await callback.message.answer(
        generate_progress_text(current_stage_key="cookies"),
        parse_mode="Markdown"
    )

    async def progress_update(stage_key: str | None = None, status_icon: str = "🔄", message_override: str | None = None):
        nonlocal progress_msg
        if message_override: 
            new_text = message_override
        else: 
            if stage_key in stages:
                if status_icon == "✅" or status_icon == "❌":
                     stages[stage_key]["icon"] = status_icon
            new_text = generate_progress_text(current_stage_key=stage_key if status_icon == "🔄" else None)
        
        try:
            await bot.edit_message_text(
                chat_id=callback.from_user.id,
                message_id=progress_msg.message_id,
                text=new_text,
                parse_mode="Markdown"
            )
        except TelegramBadRequest as e:
            if "message is not modified" not in str(e):
                log(f"[SPEC] Ошибка при редактировании сообщения: {e}", level="warning")
            pass
        except Exception as e:
            log(f"[SPEC] Неизвестная ошибка при редактировании сообщения: {e}", level="error")
            pass

    file_path = None
    try:
        # Вызываем главную функцию загрузки. Она вернет путь или выбросит исключение.
        file_path = await get_specification_file(tender_id, user_id, progress_callback=progress_update)

        if not file_path or not os.path.exists(file_path):
            await progress_update(message_override=f"❌ **Не удалось получить спецификацию для тендера** `{tender_id}`. Возможно, она отсутствует или произошла ошибка.")
            return

        await progress_update("send", "🔄")
        document = FSInputFile(file_path)
        await bot.send_document(chat_id=callback.from_user.id, document=document)
        
        await progress_update("send", "✅")
        await progress_update(message_override=f"✅ **Спецификация для тендера** `{tender_id}` **успешно отправлена!**")

    except Exception as e:
        log(f"[SPEC] Критическая ошибка при обработке спецификации для ID={tender_id}: {e}", level="error")
        # Помечаем текущий этап как ❌
        current_stage_key = None
        for key, stage in stages.items():
            if stage["icon"] == "🔄":
                current_stage_key = key
                break
        if current_stage_key:
            await progress_update(current_stage_key, "❌")
        
        await progress_update(message_override=f"⚠️ **Произошла ошибка при получении спецификации для тендера** `{tender_id}`. Пожалуйста, попробуйте еще раз позже.")

    finally:
        # УДАЛЕНИЕ ФАЙЛА ПРОИСХОДИТ ЗДЕСЬ
        # Теперь файл будет удален только после всех попыток отправки.
        if file_path and os.path.exists(file_path):
            os.remove(file_path)
            log(f"[SPEC] Временный файл {file_path} успешно удален.", level="info")


