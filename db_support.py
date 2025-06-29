import aiosqlite
from typing import Optional, Dict, Any, List, Tuple
from logger import log
from datetime import datetime, timedelta


async def create_support_ticket(user_telegram_id: int, user_message_text: str) -> Optional[int]:
    try:
        async with aiosqlite.connect("main.db") as conn:
            cursor = await conn.cursor()
            await cursor.execute("""
                INSERT INTO support_tickets (user_telegram_id, user_message_text, status, created_at)
                VALUES (?, ?, 'open', CURRENT_TIMESTAMP)
            """, (user_telegram_id, user_message_text))
            await conn.commit()
            ticket_id = cursor.lastrowid
            log(f"DB: Создан новый тикет поддержки ID {ticket_id} для пользователя {user_telegram_id}.", level="info")
            return ticket_id
    except Exception as e:
        log(f"DB ERROR: Ошибка при создании тикета поддержки для пользователя {user_telegram_id}: {e}", level="error")
        return None

async def get_support_ticket_by_id(ticket_id: int) -> Optional[Dict[str, Any]]:
    try:
        async with aiosqlite.connect("main.db") as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.cursor()
            await cursor.execute("SELECT * FROM support_tickets WHERE id = ?", (ticket_id,))
            record = await cursor.fetchone()
            return dict(record) if record else None
    except Exception as e:
        log(f"DB ERROR: Ошибка при получении тикета поддержки ID {ticket_id}: {e}", level="error")
        return None

async def update_support_ticket_status_and_reply(
    ticket_id: int,
    status: str,
    admin_telegram_id: Optional[int] = None,
    admin_reply_text: Optional[str] = None
) -> bool:
    try:
        async with aiosqlite.connect("main.db") as conn:
            cursor = await conn.cursor()
            update_query = """
                UPDATE support_tickets
                SET status = ?, replied_at = CURRENT_TIMESTAMP
            """
            params = [status]
            
            if admin_telegram_id is not None:
                update_query += ", admin_telegram_id = ?"
                params.append(admin_telegram_id)
            if admin_reply_text is not None:
                update_query += ", admin_reply_text = ?"
                params.append(admin_reply_text)
            
            update_query += " WHERE id = ?"
            params.append(ticket_id)

            await cursor.execute(update_query, tuple(params))
            await conn.commit()
            log(f"DB: Тикет поддержки ID {ticket_id} обновлен до статуса '{status}'.", level="info")
            return True
    except Exception as e:
        log(f"DB ERROR: Ошибка при обновлении тикета поддержки ID {ticket_id}: {e}", level="error")
        return False