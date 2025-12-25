import aiosqlite
import sqlite3
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
from logger import log
from config import ADMIN_IDS

DATABASE_NAME = "main.db"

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

@with_db_connection
async def get_last_notification_time(conn: aiosqlite.Connection, user_id: int, notification_type_code: str) -> Optional[datetime]:
    """
    Получает время последней отправки уведомления определенного типа для пользователя.
    Использует внутренний user_id.
    """
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT sent_at FROM user_notifications_log
        WHERE user_id = ? AND notification_type_code = ?
        ORDER BY sent_at DESC LIMIT 1
    """, (user_id, notification_type_code))
    result = await cursor.fetchone()
    if result and result['sent_at']:
        try:
            return datetime.fromisoformat(result['sent_at'])
        except ValueError:
            try:
                return datetime.strptime(result['sent_at'], '%Y-%m-%d %H:%M:%S')
            except ValueError:
                log(f"DB ERROR: Неизвестный формат даты/времени '{result['sent_at']}' для user_id {user_id}, type {notification_type_code}", level="error")
                return None
    return None

@with_db_connection
async def log_notification_sent(conn: aiosqlite.Connection, user_id: int, notification_type_code: str):
    """
    Записывает в лог, что уведомление определенного типа было отправлено пользователю.
    Использует внутренний user_id.
    Время записывается в ISO-формате для корректного чтения.
    """
    cursor = await conn.cursor()
    current_time_iso = datetime.now().isoformat()
    await cursor.execute("""
        INSERT INTO user_notifications_log (user_id, notification_type_code, sent_at)
        VALUES (?, ?, ?)
    """, (user_id, notification_type_code, current_time_iso))
    log(f"DB: Уведомление типа '{notification_type_code}' залогировано для внутреннего user_id: {user_id}, время: {current_time_iso}", level="debug")
