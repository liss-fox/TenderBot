import aiosqlite # Используем aiosqlite
import sqlite3 # Нужен для sqlite3.Row и sqlite3.Error
import asyncio # Для асинхронности
import time
from typing import Optional, List, Dict, Any, Callable # Для типизации
from logger import log


DATABASE_NAME = 'main.db'

def with_db_connection(func: Callable[..., Any]) -> Callable[..., Any]:
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        conn = None
        try:
            conn = await aiosqlite.connect(DATABASE_NAME)
            conn.row_factory = sqlite3.Row 
            result = await func(conn, *args, **kwargs)
            await conn.commit()
            return result
        except sqlite3.Error as e:
            log(f"SQLite error in {func.__name__}: {e}", level="error")
            if conn:
                await conn.rollback()
            return None if func.__name__.startswith('get_') else False
        except Exception as e:
            log(f"Unexpected error in {func.__name__}: {e}", level="error")
            if conn:
                await conn.rollback()
            return None if func.__name__.startswith('get_') else False
        finally:
            if conn:
                await conn.close()
    return wrapper

# --- Функции взаимодействия с таблицей proxies ---

@with_db_connection
async def get_all_active_proxies(conn: aiosqlite.Connection) -> List[Dict[str, Any]]:
    """
    Получает все активные и не истекшие прокси из базы данных.
    """
    cursor = await conn.cursor()
    current_time = time.time()
    await cursor.execute(
        """
        SELECT * FROM proxies
        WHERE is_active = 1
          AND (banned_until IS NULL OR banned_until <= ?)
          AND (expires_at IS NULL OR expires_at > ?)
        ORDER BY last_used_at ASC, priority DESC, id ASC
        """,
        (current_time, current_time)
    )
    rows = await cursor.fetchall()
    return [dict(row) for row in rows] # Преобразуем Row объекты в словари

@with_db_connection
async def update_proxy_status(
    conn: aiosqlite.Connection,
    proxy_url: str,
    error_count: int,
    banned_until: Optional[float] = None,
    last_used_at: Optional[float] = None
) -> bool: # Теперь возвращает bool, так как это не 'get_' функция
    """
    Обновляет статус прокси в базе данных.
    """
    cursor = await conn.cursor()
    query = """
        UPDATE proxies
        SET error_count = ?,
            banned_until = ?,
            last_used_at = ?
        WHERE proxy_url = ?
    """
    await cursor.execute(
        query,
        (error_count, banned_until, last_used_at, proxy_url)
    )
    # Commit делается декоратором
    return True # Указываем на успешное выполнение

@with_db_connection
async def add_proxy(
    conn: aiosqlite.Connection,
    proxy_url: str,
    expires_at: Optional[float] = None,
    is_active: bool = True,
    priority: int = 0
) -> bool: # Возвращает bool
    """
    Добавляет новый прокси в базу данных.
    """
    cursor = await conn.cursor()
    try:
        await cursor.execute(
            """
            INSERT INTO proxies (proxy_url, is_active, error_count, last_used_at, banned_until, priority, expires_at)
            VALUES (?, ?, 0, NULL, NULL, ?, ?)
            """,
            (proxy_url, 1 if is_active else 0, priority, expires_at)
        )
        # Commit делается декоратором
        log(f"Прокси {proxy_url} успешно добавлен.")
        return True
    except sqlite3.IntegrityError:
        log(f"Прокси {proxy_url} уже существует в базе данных.", level="warning")
        return False # Уже существует
    except Exception as e:
        log(f"Ошибка при добавлении прокси {proxy_url}: {e}", level="error")
        return False

@with_db_connection
async def delete_proxy(conn: aiosqlite.Connection, proxy_url: str) -> bool: # Возвращает bool
    """
    Удаляет прокси из базы данных.
    """
    cursor = await conn.cursor()
    await cursor.execute("DELETE FROM proxies WHERE proxy_url = ?", (proxy_url,))
    # Commit делается декоратором
    log(f"Прокси {proxy_url} удален.")
    return True

@with_db_connection
async def set_proxy_active_status(conn: aiosqlite.Connection, proxy_url: str, active: bool) -> bool: # Возвращает bool
    """
    Устанавливает статус активности прокси (включить/выключить).
    """
    cursor = await conn.cursor()
    await cursor.execute("UPDATE proxies SET is_active = ? WHERE proxy_url = ?", (1 if active else 0, proxy_url))
    # Commit делается декоратором
    log(f"Статус активности прокси {proxy_url} установлен на {active}.")
    return True