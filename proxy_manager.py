import asyncio
import time
from collections import deque
from typing import Dict, Any, Optional
from logger import log
from notifications import notify_admin_about_proxy_cooldown, notify_admin_all_proxies_down
from aiogram import Bot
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
            cls._instance._is_initialized = False
        return cls._instance

    def __init__(self):
        if hasattr(self, '_is_initialized') and self._is_initialized:
            return

        self.bot: Bot = bot
        self.proxies: deque[dict[str, Any]] = deque()
        self.proxy_states: Dict[str, Dict[str, Any]] = {}
        self.last_reload_time = 0
        self.notified_all_down = False  # ← ВАЖНО: флаг спама админа

    async def async_init(self):
        """Асинхронная инициализация — вызывать один раз при старте бота"""
        async with self._lock:
            if self._is_initialized:
                return

            log("Асинхронная инициализация ProxyManager...")
            await self._load_proxies_from_db()
            asyncio.create_task(self._reload_proxies_periodically())
            self._is_initialized = True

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
        start_wait_time = time.time()

        while True:
            current_time = time.time()

            # Перезагружаем, если пул пуст или прошло время
            if not self.proxies or (current_time - self.last_reload_time > PROXY_RELOAD_PROXIES_INTERVAL):
                await self._load_proxies_from_db()

            # === Все прокси упали ===
            if not self.proxies:
                if not self.notified_all_down:
                    self.notified_all_down = True
                    log("Все прокси недоступны! Уведомляю админа...", level="critical")
                    asyncio.create_task(notify_admin_all_proxies_down(self.bot, []))

                if (current_time - start_wait_time) > PROXY_MANAGER_MAX_WAIT_TIME:
                    log(f"Прокси не появились за {PROXY_MANAGER_MAX_WAIT_TIME // 60} мин.", level="error")
                    return None

                await asyncio.sleep(10)
                continue

            # === Прокси появились — сбрасываем флаг ===
            if self.notified_all_down:
                self.notified_all_down = False
                log("Прокси снова доступны — снимаю критическое уведомление.", level="info")

            # Ищем рабочий прокси
            for _ in range(len(self.proxies)):
                proxy_data = self.proxies.popleft()
                proxy_url = proxy_data['proxy_url']
                state = self.proxy_states.get(proxy_url, {})

                # Пропускаем забаненные
                if state.get('banned_until', 0) > current_time:
                    self.proxies.append(proxy_data)
                    continue

                # Пропускаем истёкшие
                expires_at = proxy_data.get('expires_at')
                if expires_at and current_time >= expires_at:
                    log(f"Прокси {proxy_url} истёк — удаляю из пула.", level="warning")
                    asyncio.create_task(db_proxy.set_proxy_active_status(proxy_url, False))
                    continue

                # Прокси живой — возвращаем
                self.proxies.append(proxy_data)
                return proxy_url

            # Все в очереди плохие — ждём
            await asyncio.sleep(10)


    async def mark_proxy_success(self, proxy_url: str | None) -> None:
        if not proxy_url:
            return

        if proxy_url not in self.proxy_states:
            log(f"[PROXY] Успех для неизвестного прокси (игнорируем): {proxy_url}", level="warning")
            return

        state = self.proxy_states[proxy_url]
        was_problematic = state['error_count'] > 0 or state['banned_until'] is not None

        state['error_count'] = 0
        state['banned_until'] = None
        state['last_used_at'] = time.time()

        if was_problematic:
            log(f"[PROXY] Прокси восстановлен после ошибок: {proxy_url}")

        asyncio.create_task(
            db_proxy.update_proxy_status(
                proxy_url, 0, None, state['last_used_at']
            )
        )


    async def mark_proxy_failed(self, proxy_url: str | None) -> None:
        """
        Отмечает прокси как неудачно использованный.
        Увеличивает счётчик ошибок и при необходимости отправляет в бан.
        """
        if not proxy_url:
            # Если прокси None — это нормально (например, запрос без прокси), просто выходим
            return

        if proxy_url not in self.proxy_states:
            log(f"[PROXY] Попытка пометить неудачным неизвестный прокси: {proxy_url}", level="warning")
            return

        state = self.proxy_states[proxy_url]
        state['error_count'] += 1
        state['last_used_at'] = time.time()  # ← важно обновить!

        log(f"[PROXY] Прокси {proxy_url} получил ошибку. Ошибок: {state['error_count']}/{PROXY_MAX_ERROR_COUNT}")

        if state['error_count'] >= PROXY_MAX_ERROR_COUNT:
            state['banned_until'] = time.time() + PROXY_COOLDOWN_TIME
            log(f"[PROXY] Прокси {proxy_url} отправлен на кулдаун на {PROXY_COOLDOWN_TIME}с", level="warning")
            
            # Уведомляем админа
            asyncio.create_task(
                notify_admin_about_proxy_cooldown(
                    self.bot, proxy_url, state['error_count'], state['banned_until']
                )
            )

            # Проверяем, остались ли живые прокси
            all_down = all(
                self.proxy_states.get(p.get("proxy_url", ""), {}).get("banned_until", 0) > time.time() or
                p.get("expires_at", float("inf")) <= time.time() or
                not self.proxy_states.get(p.get("proxy_url", ""), {}).get("is_active", True)
                for p in self.proxies
            )

            if all_down and not self.notified_all_down:
                self.notified_all_down = True
                log("ВНИМАНИЕ: Все прокси в пуле недоступны!", level="critical")

                proxies_list: list[dict[str, Any]] = list(self.proxies)
                
                asyncio.create_task(notify_admin_all_proxies_down(self.bot, proxies_list))

        # Обновляем статус в БД (асинхронно)
        asyncio.create_task(
            db_proxy.update_proxy_status(
                proxy_url,
                state['error_count'],
                state['banned_until'],
                state['last_used_at']
            )
        )

proxy_manager = ProxyManager()