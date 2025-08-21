import aiosqlite
from typing import List, Dict, Optional, Tuple
from logger import parsing_log
from config import ITEMS_PER_PAGE

async def get_filtered_goszakup_announcements(
    keywords: List[str],
    regions: List[str],
    min_amount: Optional[float],
    max_amount: Optional[float]
) -> List[Dict]:
    """
    Получает объявления Goszakup, отфильтрованные по ключевым словам, регионам и сумме,
    используя JOIN с таблицей tender_details.
    """
    base_query = """
        SELECT
            a.announcement_id,
            a.name_ru,
            a.total_sum,
            td.region_code,
            a.source
        FROM announcements a
        JOIN tender_details td ON a.announcement_id = td.tender_id
        WHERE a.source = 'goszakup'
    """
    params = []

    # Формирование условий WHERE
    conditions = []
    
    if keywords:
        keyword_clauses = ["LOWER(a.name_ru) LIKE ?" for _ in keywords]
        conditions.append("(" + " OR ".join(keyword_clauses) + ")")
        for kw in keywords:
            params.append(f"%{kw.lower()}%")


    if regions:
        region_clauses = ["td.region_code LIKE ?" for _ in regions]
        conditions.append("(" + " OR ".join(region_clauses) + ")")
        for reg in regions:
            params.append(f"{reg[:2]}%")


    if min_amount is not None:
        conditions.append("a.total_sum >= ?")
        params.append(min_amount)
    if max_amount is not None:
        conditions.append("a.total_sum <= ?")
        params.append(max_amount)
    
    # Объединение всех условий
    if conditions:
        query = base_query + " AND " + " AND ".join(conditions)
    else:
        query = base_query
    
    try:
        async with aiosqlite.connect("main.db") as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(query, params)
            rows = await cursor.fetchall()
            
            parsing_log(f"DEBUG: Запрос выполнен. Получено {len(rows)} строк.", level="debug")
            
            return [dict(row) for row in rows]
    except aiosqlite.Error as e:
        parsing_log(f"DB ERROR: Ошибка при фильтрации объявлений Goszakup: {e}", level="error")
        return []

async def get_filtered_mitwork_announcements(
    keywords: List[str],
    regions: List[str],
    min_amount: Optional[float],
    max_amount: Optional[float]
) -> List[Dict]:
    """
    Получает объявления Mitwork, отфильтрованные по ключевым словам, регионам (из лотов) и сумме,
    используя JOIN с таблицей mitwork_lots.
    """
    query = """
        SELECT DISTINCT
            a.announcement_id,
            a.name_ru,
            a.total_sum,
            ml.region_code,
            a.source
        FROM announcements a
        JOIN mitwork_lots ml ON a.announcement_id = ml.announcement_id
        WHERE a.source = 'mitwork'
    """
    params = []

    if keywords:
        keyword_clauses = ["LOWER(a.name_ru) LIKE ?" for _ in keywords]
        query += " AND (" + " OR ".join(keyword_clauses) + ")"
        for kw in keywords:
            params.append(f"%{kw.lower()}%")

    if regions:
        region_clauses = ["ml.region_code LIKE ?" for _ in regions]
        query += " AND (" + " OR ".join(region_clauses) + ")"
        for reg in regions:
            params.append(f"{reg}%")

    if min_amount is not None:
        query += " AND a.total_sum >= ?"
        params.append(min_amount)
    if max_amount is not None:
        query += " AND a.total_sum <= ?"
        params.append(max_amount)

    try:
        async with aiosqlite.connect("main.db") as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(query, params)
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]
    except aiosqlite.Error as e:
        print(f"DB ERROR: Ошибка при фильтрации объявлений Mitwork: {e}")
        return []
    

async def get_shown_announcements_by_operation_id(operation_id: int, page: int, items_per_page: int) -> List[Dict]:
    offset = (page - 1) * items_per_page
    async with aiosqlite.connect("main.db") as conn:
        conn.row_factory = aiosqlite.Row
        
        cursor = await conn.execute(
            """
            SELECT
                sa.id AS item_id_for_shown_table,
                sa.announcement_id,
                sa.filter_id,
                sa.filter_keyword,
                sa.operation_id,
                a.name_ru AS search_text,
                a.source
            FROM shown_announcements sa
            LEFT JOIN announcements a ON sa.announcement_id = a.announcement_id
            WHERE sa.operation_id = ?
            ORDER BY sa.shown_at DESC
            LIMIT ? OFFSET ?
            """,
            (operation_id, items_per_page, offset)
        )
        rows = await cursor.fetchall()
    return [dict(row) for row in rows]
    

async def get_total_count_by_operation_id(operation_id: int) -> int:
    async with aiosqlite.connect("main.db") as conn:
        cursor = await conn.execute("SELECT COUNT(*) FROM shown_announcements WHERE operation_id = ?", (operation_id,))
        count = (await cursor.fetchone())[0]
        return count
