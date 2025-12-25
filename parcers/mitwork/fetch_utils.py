import asyncio
import os
import re
from datetime import datetime
from typing import Optional

import aiohttp
from config import MITWORK_HEADERS, REQUEST_DELAY_SECONDS
from proxy_manager import proxy_manager
from logger import log

DEBUG_SAVE_HTML = False
DEBUG_SAVE_HTML_PATH = "bot_downloaded_pages"


async def fetch_html_with_proxy(
    session: aiohttp.ClientSession,
    url: str,
    semaphore: asyncio.Semaphore,
    max_retries: int = 3,
    identifier: str = "URL"
) -> Optional[str]:
    """
    Универсальная функция загрузки HTML с обязательным использованием прокси.
    """
    async with semaphore:
        proxy = await proxy_manager.get_proxy()

        if proxy is None:
            log(f"Нет доступного прокси для {identifier} {url} — пропускаем задачу.", level="warning")
            return None  # Немедленный отказ без ретраев

        for attempt in range(1, max_retries + 1):
            try:
                async with session.get(
                    url,
                    proxy=proxy,
                    headers=MITWORK_HEADERS,
                    timeout=aiohttp.ClientTimeout(total=20)
                ) as resp:

                    if resp.status == 200:
                        html = await resp.text()

                        # Отладочное сохранение
                        if DEBUG_SAVE_HTML:
                            os.makedirs(DEBUG_SAVE_HTML_PATH, exist_ok=True)
                            filename = re.sub(r'[^a-zA-Z0-9_.-]', '_', url)
                            if len(filename) > 200:
                                filename = filename[:200] + '_' + str(datetime.now().timestamp()).replace('.', '')
                            file_path = os.path.join(DEBUG_SAVE_HTML_PATH, f"{filename}.html")
                            try:
                                with open(file_path, 'w', encoding='utf-8') as f:
                                    f.write(html)
                                log(f"HTML сохранен в {file_path}", level="debug")
                            except Exception as file_e:
                                log(f"Ошибка при сохранении HTML: {file_e}", level="error")

                        await proxy_manager.mark_proxy_success(proxy)
                        log(f"Успешно загружено {identifier} {url} с попытки {attempt}", level="debug")
                        return html

                    log(f"Попытка {attempt}/{max_retries} | {identifier} {url} | Статус {resp.status}", level="warning")
                    if resp.status in {407, 429, 403, 502, 503, 504}:
                        await proxy_manager.mark_proxy_failed(proxy)

            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                error_type = type(e).__name__
                error_msg = str(e) if str(e) else "(нет дополнительного сообщения)"
                log(f"Попытка {attempt}/{max_retries} | {identifier} {url} | "
                    f"Сетевая ошибка: {error_type} - {error_msg}", level="warning")
                await proxy_manager.mark_proxy_failed(proxy)

            except Exception as e:
                log(f"Попытка {attempt}/{max_retries} | {identifier} {url} | Неизвестная ошибка: {e}", level="warning")

            if attempt < max_retries:
                await asyncio.sleep(2 + attempt * 2 + REQUEST_DELAY_SECONDS)

                # На следующих попытках берём новый прокси (ротация)
                proxy = await proxy_manager.get_proxy()
                if proxy is None:
                    log(f"На попытке {attempt + 1} прокси исчерпаны — завершаем задачу для {identifier} {url}.", level="warning")
                    return None

    log(f"ОТКАЗ: Не удалось загрузить {identifier} {url} после {max_retries} попыток.", level="error")
    return None