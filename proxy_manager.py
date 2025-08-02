import asyncio
import time
from collections import deque
from typing import Dict, Any, Optional
from logger import log
from notifications import notify_admin_about_proxy_cooldown, notify_admin_all_proxies_down
from bot_instance import bot

import db_proxy

from config import (
    PROXY_MAX_ERROR_COUNT,
    PROXY_COOLDOWN_TIME,
    PROXY_MANAGER_MAX_WAIT_TIME,
    PROXY_RELOAD_PROXIES_INTERVAL
)

class ProxyManager:
    _instance: Optional['ProxyManager'] = None
    _lock = asyncio.Lock()

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._is_initialized = False # Добавляем флаг инициализации
        return cls._instance

    # Синхронный __init__ - только устанавливает начальные атрибуты
    def __init__(self):
        if self._is_initialized:
            return
        
        self.bot = bot
        self.proxies: deque[Dict[str, Any]] = deque()
        self.proxy_states: Dict[str, Dict[str, Any]] = {}
        self.last_reload_time = 0
        
    # Асинхронный метод для выполнения инициализации, требующей await
    async def async_init(self):
        if self._is_initialized:
            return

        log("Асинхронная инициализация ProxyManager...")
        await self._load_proxies_from_db() # Загружаем прокси при старте
        asyncio.create_task(self._reload_proxies_periodically()) # Запускаем фоновую задачу
        self._is_initialized = True # Помечаем, что инициализация завершена

    async def _load_proxies_from_db(self):
        """
        Загружает (или перезагружает) список активных прокси из базы данных.
        Обновляет внутренние состояния прокси.
        """
        log("Загрузка/перезагрузка прокси из БД...")
        try:
            db_proxies = await db_proxy.get_all_active_proxies()
            if not db_proxies:
                log("В БД не найдено активных прокси или все на кулдауне/истекли.", level="warning")
                self.proxies.clear() # Очищаем текущую очередь, если прокси нет
                self.proxy_states.clear() # И состояния

            new_proxies_queue = deque()
            new_proxy_states = {}

            for p in db_proxies:
                proxy_url = p['proxy_url']
                new_proxies_queue.append(p)
                # Копируем текущее состояние, если прокси уже был в менеджере, иначе инициализируем
                new_proxy_states[proxy_url] = self.proxy_states.get(proxy_url, {
                    'error_count': p['error_count'],
                    'banned_until': p['banned_until'],
                    'last_used_at': p['last_used_at']
                })
                # Убедимся, что banned_until не в прошлом, если вдруг БД вернула старое значение
                if new_proxy_states[proxy_url]['banned_until'] and new_proxy_states[proxy_url]['banned_until'] <= time.time():
                    new_proxy_states[proxy_url]['banned_until'] = None
                    new_proxy_states[proxy_url]['error_count'] = 0
                    # Если прокси вернулся из бана, обновим его в БД
                    await db_proxy.update_proxy_status(
                        proxy_url, 0, None, new_proxy_states[proxy_url]['last_used_at']
                    )


            self.proxies = new_proxies_queue
            self.proxy_states = new_proxy_states
            self.last_reload_time = time.time()
            log(f"Загружено {len(self.proxies)} активных прокси.")

        except Exception as e:
            log(f"Ошибка при загрузке прокси из БД: {e}", level="error")

    async def _reload_proxies_periodically(self):
        """
        Фоновая задача, которая периодически перезагружает прокси из БД.
        """
        while True:
            await asyncio.sleep(PROXY_RELOAD_PROXIES_INTERVAL)
            await self._load_proxies_from_db()

    async def get_proxy(self) -> Optional[str]:
        """
        Возвращает доступный прокси из пула. Ждет, если все прокси недоступны.
        """
        start_wait_time = time.time()
        while True:
            current_time = time.time()

            if not self.proxies or (current_time - self.last_reload_time > PROXY_RELOAD_PROXIES_INTERVAL):
                await self._load_proxies_from_db()
                if not self.proxies:
                    log("Все прокси недоступны или на кулдауне. Ожидание...", level="critical")
                    asyncio.create_task(notify_admin_all_proxies_down(self.bot, list(self.proxies)))
                    
            if not self.proxies:
                if (current_time - start_wait_time) > PROXY_MANAGER_MAX_WAIT_TIME:
                    log(f"Не удалось получить прокси за {PROXY_MANAGER_MAX_WAIT_TIME / 60:.0f} минут. Выход из ожидания.", level="error")
                    return None 

                await asyncio.sleep(5)
                continue

            # Ищем доступный прокси
            # Проходим по очереди, чтобы найти первый доступный, не блокированный и не истекший прокси
            found_proxy = False
            for _ in range(len(self.proxies)): # Проходим по всей текущей очереди
                proxy_data = self.proxies.popleft()
                proxy_url = proxy_data['proxy_url']
                state = self.proxy_states.get(proxy_url, {}) # Берем состояние из нашего словаря

                # Проверяем на бан и истечение срока
                banned_until = state.get('banned_until')
                expires_at = proxy_data.get('expires_at')

                if banned_until and current_time < banned_until:
                    # Прокси еще "отдыхает", возвращаем его в конец очереди
                    self.proxies.append(proxy_data)
                    continue
                
                if expires_at and current_time >= expires_at:
                    log(f"Прокси {proxy_url} истёк ({time.ctime(expires_at)}), удаляем из пула.", level="warning")
                    # Отмечаем как неактивный в БД и не используем
                    asyncio.create_task(db_proxy.set_proxy_active_status(proxy_url, False))
                    continue

                # Прокси доступен! Возвращаем его
                self.proxies.append(proxy_data) # Возвращаем его в конец очереди для Round-Robin
                found_proxy = True
                return proxy_url

            if not found_proxy:
                # Все прокси в очереди оказались на кулдауне или истекли, логируем и ждем
                log("Все текущие прокси в очереди на кулдауне или истекли. Ожидание и перезагрузка...", level="warning")
                await asyncio.sleep(5) # Ждем немного и попробуем снова, возможно, перезагрузка поможет
                continue

    async def mark_proxy_success(self, proxy_url: str):
        """
        Отмечает прокси как успешно использованный.
        Сбрасывает счетчик ошибок и обновляет время последнего использования.
        """
        if proxy_url in self.proxy_states:
            state = self.proxy_states[proxy_url]
            if state['error_count'] > 0 or state['banned_until'] is not None:
                log(f"Прокси {proxy_url} успешно использован, сбрасываю ошибки и снимаю бан.")
            state['error_count'] = 0
            state['banned_until'] = None
            state['last_used_at'] = time.time()
            asyncio.create_task(db_proxy.update_proxy_status(
                proxy_url, state['error_count'], state['banned_until'], state['last_used_at']
            ))
        else:
            # Это может произойти, если прокси был только что добавлен или удален из БД
            log(f"Попытка пометить успешным неизвестный прокси: {proxy_url}", level="warning")
            # Можно попробовать загрузить прокси еще раз
            await self._load_proxies_from_db()


    async def mark_proxy_failed(self, proxy_url: str):
        """
        Отмечает прокси как неудачно использованный.
        Увеличивает счетчик ошибок и, возможно, отправляет в "бан".
        """
        if proxy_url not in self.proxy_states:
            log(f"Попытка пометить неудачным неизвестный прокси: {proxy_url}", level="warning")
            # Если прокси не найден (возможно, был удален из БД), ничего не делаем.
            return

        state = self.proxy_states[proxy_url]
        state['error_count'] += 1
        log(f"Прокси {proxy_url} получил ошибку. Ошибок: {state['error_count']}/{PROXY_MAX_ERROR_COUNT}")

        if state['error_count'] >= PROXY_MAX_ERROR_COUNT:
                state['banned_until'] = time.time() + PROXY_COOLDOWN_TIME
                log(f"Прокси {proxy_url} отправлен на кулдаун...", level="warning")
                # Вызываем функцию уведомления о кулдауне, передавая ей bot через self
                asyncio.create_task(notify_admin_about_proxy_cooldown(self.bot, proxy_url, state['error_count'], state['banned_until']))
                
                # Проверяем, остались ли активные прокси
                if all(self.proxy_states.get(p['proxy_url'], {}).get('banned_until', 0) > time.time() or
                       p.get('expires_at', float('inf')) <= time.time() or
                       not self.proxy_states.get(p['proxy_url'], {}).get('is_active', True)
                       for p in self.proxies):
                    log("ВНИМАНИЕ: Все прокси в пуле недоступны/забанены/истекли!", level="critical")
                    asyncio.create_task(notify_admin_all_proxies_down(self.bot, list(self.proxies)))

        # Обновляем статус в БД
        asyncio.create_task(db_proxy.update_proxy_status(
            proxy_url, state['error_count'], state['banned_until'], state['last_used_at']
        ))
