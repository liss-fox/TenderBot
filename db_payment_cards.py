import aiosqlite
from typing import List, Dict, Any, Optional
from datetime import datetime
from logger import log


async def add_payment_card(bank_name: str, card_number: str) -> Optional[int]:
    try:
        async with aiosqlite.connect("main.db") as conn: # Явное управление соединением
            cursor = await conn.cursor()
            await cursor.execute("""
                INSERT INTO payment_cards (bank_name, card_number, is_active, created_at)
                VALUES (?, ?, 1, CURRENT_TIMESTAMP)
            """, (bank_name, card_number))
            new_card_id = cursor.lastrowid
            await conn.commit() # Явный коммит
            log(f"DB: Добавлена новая платежная карта ID {new_card_id} для банка '{bank_name}'.", level="info")
            return new_card_id
    except Exception as e:
        log(f"DB ERROR: Ошибка при добавлении платежной карты '{bank_name}': {e}", level="error")
        return None

async def get_all_active_payment_cards() -> List[Dict[str, Any]]:
    cards = []
    try:
        async with aiosqlite.connect("main.db") as conn: # Явное управление соединением
            conn.row_factory = aiosqlite.Row
            cursor = await conn.cursor()
            await cursor.execute("SELECT id, bank_name, card_number FROM payment_cards WHERE is_active = 1 ORDER BY created_at ASC")
            rows = await cursor.fetchall()
            cards = [dict(row) for row in rows]
            log(f"DB: Получено {len(cards)} активных платежных карт.", level="debug")
    except Exception as e:
        log(f"DB ERROR: Ошибка при получении всех активных платежных карт: {e}", level="error")
    return cards

async def get_payment_card_by_id(card_id: int) -> Optional[Dict[str, Any]]:
    try:
        async with aiosqlite.connect("main.db") as conn: # Явное управление соединением
            conn.row_factory = aiosqlite.Row
            cursor = await conn.cursor()
            await cursor.execute("SELECT id, bank_name, card_number, is_active FROM payment_cards WHERE id = ?", (card_id,))
            card_info = await cursor.fetchone()
            return dict(card_info) if card_info else None
    except Exception as e:
        log(f"DB ERROR: Ошибка при получении информации о карте ID {card_id}: {e}", level="error")
        return None

async def deactivate_payment_card(card_id: int) -> bool:
    try:
        async with aiosqlite.connect("main.db") as conn: # Явное управление соединением
            cursor = await conn.cursor()
            await cursor.execute("""
                UPDATE payment_cards
                SET is_active = 0, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (card_id,))
            await conn.commit() # Явный коммит
            log(f"DB: Платежная карта ID {card_id} деактивирована.", level="info")
            return True
    except Exception as e:
        log(f"DB ERROR: Ошибка при деактивации платежной карты ID {card_id}: {e}", level="error")
        return False
    
async def get_formatted_payment_cards_info() -> str:
    cards = await get_all_active_payment_cards() # Вызываем уже существующую функцию
    
    if not cards:
        return "В данный момент платежные реквизиты не настроены. Пожалуйста, свяжитесь с администратором."
    
    formatted_cards_info = []
    for i, card in enumerate(cards):
        # Используем тройные кавычки для номера карты, чтобы его можно было скопировать одним тапом
        formatted_cards_info.append(
            f"  {i+1}. 🏦 **Банк:** {card['bank_name']}\n"
            f"     💳 **Номер карты:** `{card['card_number']}`\n"
            f"     _(нажмите, чтобы скопировать)_\n"
        )
    
    return "\n".join(formatted_cards_info)
