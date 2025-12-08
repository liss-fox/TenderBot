import aiosqlite
import sqlite3
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable, Set
from logger import log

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
async def check_mitwork_lot_exists(conn: aiosqlite.Connection, mitwork_lot_id: str) -> bool:
    cursor = await conn.execute(
        "SELECT 1 FROM mitwork_lots WHERE lot_id = ?",
        (mitwork_lot_id,)
    )
    exists = await cursor.fetchone()
    return exists is not None


@with_db_connection
async def get_existing_mitwork_lot_ids(conn: aiosqlite.Connection, lot_ids: List[str]) -> Set[str]:
    if not lot_ids:
        return set()

    # Создаем плейсхолдеры для IN-выражения (?, ?, ?, ...)
    placeholders = ','.join(['?' for _ in lot_ids])
    query = f"SELECT mitwork_lot_id FROM mitwork_lots WHERE mitwork_lot_id IN ({placeholders})"

    cursor = await conn.execute(query, lot_ids)
    existing_records = await cursor.fetchall()

    # Преобразуем список кортежей (ID,) в множество ID для быстрого поиска
    return {record[0] for record in existing_records}


@with_db_connection
async def check_announcement_exists(conn: aiosqlite.Connection, announcement_id: str, source: str) -> bool:
    cursor = await conn.execute(
        "SELECT 1 FROM announcements WHERE announcement_id = ? AND source = ?",
        (announcement_id, source)
    )
    exists = await cursor.fetchone()
    return exists is not None

@with_db_connection
async def insert_mitwork_lots_batch(conn: aiosqlite.Connection, lots: List[Dict]) -> int:
    """
    Вставляет все лоты одним запросом.
    Пропускает дубли по lot_id.
    Возвращает количество реально вставленных записей.
    """
    if not lots:
        return 0

    # Фильтруем только валидные лоты
    valid_lots = []
    lot_ids = set()

    for lot in lots:
        lot_id = lot.get('lot_id')
        if not lot_id:
            continue
        if lot_id in lot_ids:
            continue  # дубли внутри батча
        lot_ids.add(lot_id)

        # Проверяем существование в БД
        if await check_mitwork_lot_exists(lot_id):
            continue

        valid_lots.append((
            lot_id,
            lot.get('announcement_id'),
            lot.get('link', ''),
            lot.get('lot_number', ''),
            lot.get('name_ru', ''),
            lot.get('sum', 0.0),
            lot.get('region_name', ''),
            lot.get('region_code', '')
        ))

    if not valid_lots:
        log("Все лоты уже есть в БД или невалидные.", level="info")
        return 0

    try:
        await conn.executemany("""
            INSERT INTO mitwork_lots (
                lot_id, announcement_id, lot_link, lot_number,
                name_ru, lot_sum, region_name, region_code
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, valid_lots)
        await conn.commit()
        
        inserted = len(valid_lots)
        log(f"Батч-вставка: {inserted} новых лотов добавлено.", level="info")
        return inserted

    except Exception as e:
        log(f"Ошибка батч-вставки лотов: {e}", level="error")
        await conn.rollback()
        return 0

@with_db_connection
async def get_mitwork_lots_by_announcement_id(conn: aiosqlite.Connection, announcement_id: str) -> List[Dict]:
    cursor = await conn.execute(
        "SELECT * FROM mitwork_lots WHERE announcement_id = ?",
        (announcement_id,)
    )
    rows = await cursor.fetchall()
    return [dict(row) for row in rows]

@with_db_connection
async def get_latest_mitwork_announcement_ids(conn: aiosqlite.Connection, limit: int) -> set[str]:
    if limit <= 0:
        log("Limit для get_latest_mitwork_announcement_ids должен быть положительным числом.", level="warning")
        return set()

    try:
        cursor = await conn.execute(
            """
            SELECT announcement_id 
            FROM announcements 
            WHERE source = 'mitwork'
            ORDER BY announcement_id DESC 
            LIMIT ?
            """,
            (limit,)
        )
        rows = await cursor.fetchall()
        return {str(row[0]) for row in rows} # Преобразуем ID в строку на случай, если они хранятся как INT
    except Exception as e:
        log(f"Ошибка при получении последних ID объявлений Mitwork: {e}", level="error")
        return set()

@with_db_connection
async def get_all_mitwork_lots(conn: aiosqlite.Connection) -> List[Dict]:
    lots = []
    try:
        cursor = await conn.execute("SELECT * FROM mitwork_lots")
        rows = await cursor.fetchall()
        column_names = [description[0] for description in cursor.description]
        for row in rows:
            lots.append(dict(zip(column_names, row)))
        log(f"DEBUG: Получено {len(lots)} лотов Mitwork.kz из БД.", level="debug")
    except Exception as e:
        log(f"[ERROR] Ошибка при получении всех лотов Mitwork.kz: {e}", level="error")
    return lots


@with_db_connection
async def get_all_mitwork_announcements(conn: aiosqlite.Connection) -> List[Dict]:
    announcements = []
    try:
        cursor = await conn.execute("SELECT * FROM announcements WHERE source = 'mitwork'")
        rows = await cursor.fetchall()
        # Получаем названия колонок для формирования словарей
        column_names = [description[0] for description in cursor.description]
        for row in rows:
            announcements.append(dict(zip(column_names, row)))
        log(f"DEBUG: Получено {len(announcements)} объявлений Mitwork.kz из БД.", level="debug")
    except Exception as e:
        log(f"[ERROR] Ошибка при получении всех объявлений Mitwork.kz: {e}", level="error")
    return announcements
    
async def get_mitwork_announcement_by_id(announcement_id: str) -> Optional[Dict]:
    async with aiosqlite.connect('main.db') as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM announcements WHERE announcement_id = ?", (announcement_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None