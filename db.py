import sqlite3
import aiosqlite
from collections import defaultdict
from datetime import datetime, timedelta
import json

from typing import Set, List, Dict, Any, Optional, Tuple
from logger import log


async def init_db_async():
    async with aiosqlite.connect("main.db") as conn:
        # Устанавливаем режим WAL для предотвращения блокировок
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA foreign_keys = ON;")

        # Создание таблицы users
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER UNIQUE,
                first_name TEXT,
                last_name TEXT,
                phone TEXT,
                comment TEXT,
                is_approved BOOLEAN DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Создание таблицы filters
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS filters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # Создание таблицы filter_keywords
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS filter_keywords (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filter_id INTEGER NOT NULL,
                keyword TEXT NOT NULL,
                FOREIGN KEY(filter_id) REFERENCES filters(id)
            )
        """)
        await conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_filter_keyword_unique ON filter_keywords(filter_id, keyword);")

        # Создание таблицы categories
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE,
                name_ru TEXT,
                parent_id INTEGER,
                FOREIGN KEY(parent_id) REFERENCES categories(id)
            )
        """)

        # Создание таблицы lots
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lot_id INTEGER,
                lot_number TEXT,
                trd_buy_number_anno TEXT,
                name_ru TEXT,
                description_ru TEXT,
                customer_name_ru TEXT,
                amount REAL,
                count INTEGER,
                dumping INTEGER,
                ref_lot_status_id INTEGER,
                UNIQUE(lot_id, lot_number)
            )
        """)

        # Создание таблицы announcements
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS announcements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                announcement_id INTEGER UNIQUE,
                number_anno TEXT,
                name_ru TEXT,
                publish_date TEXT,
                start_date TEXT,
                end_date TEXT,
                org_bin TEXT,
                total_sum REAL,
                source TEXT
            )
        """)

        # Добавление колонки 'source' (безопасно)
        try:
            await conn.execute("ALTER TABLE announcements ADD COLUMN source TEXT;")
        except aiosqlite.OperationalError as e:
            if "duplicate column name: source" not in str(e):
                raise e

        # Создание таблицы filter_regions
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS filter_regions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filter_id INTEGER NOT NULL,
                region_code TEXT NOT NULL,
                FOREIGN KEY(filter_id) REFERENCES filters(id)
            )
        """)

        # Создание таблицы filter_amounts
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS filter_amounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filter_id INTEGER NOT NULL,
                min_amount REAL,
                max_amount REAL,
                FOREIGN KEY(filter_id) REFERENCES filters(id)
            )
        """)

        # Создание таблицы shown_announcements
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS shown_announcements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                announcement_id INTEGER NOT NULL,
                filter_id INTEGER NOT NULL,
                filter_keyword TEXT NOT NULL,
                operation_id INTEGER NOT NULL,
                shown_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(announcement_id) REFERENCES announcements(announcement_id)
            )
        """)

        # Создание таблицы shown_lots
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS shown_lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                lot_id INTEGER NOT NULL,
                filter_id INTEGER NOT NULL,
                filter_keyword TEXT NOT NULL,
                shown_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(lot_id) REFERENCES lots(lot_id)
            )
        """)
        await conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_lot_filter_keyword ON shown_lots(lot_id, filter_id, filter_keyword);")

        # Создание таблицы favorites
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS favorites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id INTEGER NOT NULL,
                match_type TEXT NOT NULL CHECK(match_type IN ('lot', 'announcement')),
                user_id INTEGER NOT NULL,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Создание таблицы tender_details
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS tender_details (
                id INTEGER PRIMARY KEY,
                tender_id INTEGER NOT NULL,
                tender_type TEXT NOT NULL CHECK(tender_type IN ('lot', 'announcement')),
                region_info TEXT,
                region_code TEXT,
                region_name TEXT,
                signs TEXT
            )
        """)
        await conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tender_details_tender_id ON tender_details(tender_id);")

        # Создание таблицы subscription_types
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS subscription_types (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                word_limit INTEGER NOT NULL,
                description TEXT
            )
        """)

        # Создание таблицы subscription_prices
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS subscription_prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subscription_type_id INTEGER NOT NULL,
                duration_days INTEGER NOT NULL,
                price INTEGER NOT NULL,
                is_active BOOLEAN DEFAULT 1,
                FOREIGN KEY (subscription_type_id) REFERENCES subscription_types(id)
            )
        """)

        # Создание таблицы subscriptions
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                subscription_type_id INTEGER NOT NULL,
                bought_price_amount REAL NOT NULL,
                bought_duration_days INTEGER NOT NULL,
                start_date DATETIME NOT NULL,
                end_date DATETIME NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                operation_type TEXT NOT NULL DEFAULT 'purchase',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (subscription_type_id) REFERENCES subscription_types(id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        # Создание таблицы pending_operations
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS pending_operations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                operation_type TEXT NOT NULL,
                target_subscription_price_id INTEGER NOT NULL,
                amount_to_pay REAL NOT NULL,
                current_user_subscription_id INTEGER,
                remaining_value REAL,
                calculated_duration_days INTEGER,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (target_subscription_price_id) REFERENCES subscription_prices(id)
            )
        """)

        # Создание таблицы user_notifications_log
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS user_notifications_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            notification_type_code TEXT NOT NULL,
            sent_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'sent',
            message_hash TEXT,
            FOREIGN KEY(user_id) REFERENCES users(id),
            UNIQUE (user_id, notification_type_code, sent_at)
        )
        """)

        # Создание таблицы support_tickets
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS support_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_telegram_id INTEGER NOT NULL,
            user_message_text TEXT NOT NULL,
            status TEXT DEFAULT 'open',
            admin_telegram_id INTEGER,
            admin_reply_text TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            replied_at DATETIME
        )
        """)

        # Создание таблицы payment_cards
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS payment_cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank_name TEXT NOT NULL,
            card_number TEXT NOT NULL,
            is_active BOOLEAN DEFAULT 1,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME
        )
        """)

        # Создание таблицы mitwork_lots
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS mitwork_lots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lot_id TEXT NOT NULL UNIQUE,
                announcement_id TEXT NOT NULL,
                name_ru TEXT,
                region_name TEXT,
                region_code TEXT,
                lot_link TEXT,
                lot_number TEXT,
                lot_sum REAL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (announcement_id) REFERENCES announcements(announcement_id) ON DELETE CASCADE
            )
        """)

        # Создание таблицы proxies
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS proxies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                proxy_url TEXT NOT NULL UNIQUE,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                error_count INTEGER NOT NULL DEFAULT 0,
                last_used_at REAL,
                banned_until REAL,
                priority INTEGER NOT NULL DEFAULT 0,
                expires_at REAL
            )
        """)

        # Создание индексов
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_categories_parent_id ON categories(parent_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_filters_user_id ON filters(user_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_shown_lots_user_id ON shown_lots(user_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_shown_lots_filter_id ON shown_lots(filter_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_shown_lots_lot_id ON shown_lots(lot_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_shown_announcements_user_id ON shown_announcements(user_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_shown_announcements_filter_id ON shown_announcements(filter_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_shown_announcements_announcement_id ON shown_announcements(announcement_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_lots_lot_id ON lots(lot_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_lots_name_ru ON lots(name_ru);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_lots_description_ru ON lots(description_ru);")
        await conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_announcements_announcement_id ON announcements(announcement_id);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_announcements_name_ru ON announcements(name_ru);")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_mitwork_lots_announcement_id ON mitwork_lots (announcement_id);")

        await conn.commit()



################User-Admin Functions###################

def add_user(telegram_id, first_name, last_name, phone):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO users (telegram_id, first_name, last_name, phone, is_approved)
        VALUES (?, ?, ?, ?, 1)
    """, (telegram_id, first_name, last_name, phone,))
    conn.commit()
    conn.close()


def is_user_approved(telegram_id):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT is_approved FROM users WHERE telegram_id = ?", (telegram_id,))
    result = cursor.fetchone()
    conn.close()
    return result and result[0] == 1


def is_user_submit(telegram_id):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT is_approved FROM users WHERE telegram_id = ?", (telegram_id,))
    result = cursor.fetchone()
    conn.close()
    return result is not None and result[0] == 0  # Подал, но ещё не одобрен


def get_pending_users():
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE is_approved = 0")
    result = cursor.fetchall()
    conn.close()
    return result

def get_all_users():
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users")
    result = cursor.fetchall()
    conn.close()
    return result

def get_user_name_by_telegram_id(telegram_id: int):
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row  # Для доступа по ключам
    cursor = conn.cursor()
    cursor.execute("SELECT first_name, last_name FROM users WHERE telegram_id = ?", (telegram_id,))
    user = cursor.fetchone()
    conn.close()
    return user

def get_user_by_db_id(user_id: int):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    user = cursor.fetchone()
    conn.close()
    return user


def approve_user(telegram_id):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET is_approved = 1 WHERE telegram_id = ?", (telegram_id,))
    conn.commit()
    conn.close()


def delete_user_by_id(user_id):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()


def create_filter(user_id: int, name: str) -> int:
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute(
        "INSERT INTO filters (user_id, name) VALUES (?, ?)",
        (user_id, name)
    )
    conn.commit()
    return cursor.lastrowid  # Это filter_id


async def get_filter_by_id(filter_id: int) -> Optional[Dict[str, Any]]:
    try:
        async with aiosqlite.connect("main.db") as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.cursor()
            await cursor.execute("SELECT * FROM filters WHERE id = ?", (filter_id,))
            row = await cursor.fetchone()
            return dict(row) if row else None
    except Exception as e:
        log(f"DB ERROR: Ошибка при получении данных фильтра по ID {filter_id}: {e}", level="error")
        return None


async def get_all_keyword_by_filter_id(filter_id: int) -> List[str]:
    try:
        async with aiosqlite.connect("main.db") as db:
            async with db.execute("SELECT keyword FROM filter_keywords WHERE filter_id = ?", (filter_id,)) as cursor:
                rows = await cursor.fetchall()
                return [row[0] for row in rows]
    except aiosqlite.Error as e:
        log(f"DB ERROR: Ошибка при получении всех ключевых слов для фильтра {filter_id}: {e}", level="error")
        return []

def save_filter_data_by_id(filter_id: int, data: dict):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    json_data = json.dumps(data)
    cursor.execute(
        "UPDATE filters SET filter_data = ? WHERE id = ?",
        (json_data, filter_id)
    )
    conn.commit()
    conn.close()

def delete_filter_by_id(filter_id: int):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    try:
        clear_keywords_by_filter_id(filter_id) 

        cursor.execute("DELETE FROM filters WHERE id = ?", (filter_id,))
        deleted_filters_count = cursor.rowcount
        log(f"Удален фильтр ID {filter_id}. Затронуто {deleted_filters_count} записей фильтров.")

        conn.commit()

    except Exception as e:
        conn.rollback()
        log(f"ОШИБКА при удалении фильтра ID {filter_id}: {e}", level="error")
    finally:
        if conn:
            conn.close()


def get_user_filters(user_id):
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row  # Добавлено!
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, user_id FROM filters WHERE user_id = ?", (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]  # Преобразуем в список словарей


################Tender-Lots-Announcements Functions###################

def count_lots():
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM lots")
    count = cursor.fetchone()[0]
    conn.close()
    return count

def count_announcements():
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM announcements")
    count = cursor.fetchone()[0]
    conn.close()
    return count

############################

def insert_lots(lots):
    inserted = 0
    with sqlite3.connect("main.db") as conn:
        cursor = conn.cursor()
        for lot in lots:
            try:
                cursor.execute("""
                    INSERT OR IGNORE INTO lots (
                        lot_id, lot_number, trd_buy_number_anno, name_ru, description_ru,
                        customer_name_ru, amount, count, dumping, ref_lot_status_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    lot.get("id"),
                    lot.get("lot_number"),
                    lot.get("trd_buy_number_anno"),
                    lot.get("name_ru"),
                    lot.get("description_ru"),
                    lot.get("customer_bin"),
                    lot.get("amount"),
                    lot.get("count"),
                    lot.get("dumping"),
                    lot.get("ref_lot_status_id")
                ))
                inserted += cursor.rowcount
            except Exception as e:
                print(f"[ERROR] Ошибка вставки лота {lot.get('id')}: {e}")
        conn.commit()
    return inserted


async def insert_announcements(announcements: List[Dict], source: str) -> int:
    if not announcements:
        log(f"Нет объявлений для обработки для источника {source}.", level="info")
        return False
    
    inserted_count = 0
    try:
        async with aiosqlite.connect("main.db") as db:
            async with db.cursor() as cursor: 
                to_insert = []
                for item in announcements:
                    try:
                        to_insert.append((
                            item.get("id"),
                            item.get("number_anno"),
                            item.get("name_ru"),
                            item.get("publish_date"),
                            item.get("start_date"),
                            item.get("end_date"),
                            item.get("org_bin"),
                            item.get("total_sum"),
                            source
                        ))
                    except Exception as e:
                        log(f"Ошибка подготовки объявления {item.get('id')}: {e}", level="error")
                
                if to_insert:
                    await cursor.executemany(
                        """
                        INSERT OR IGNORE INTO announcements (
                            announcement_id, number_anno, name_ru, publish_date,
                            start_date, end_date, org_bin, total_sum, source 
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        to_insert
                    )
                    inserted_count = cursor.rowcount
                    await db.commit()
                    log(f"Успешно вставлено: {inserted_count} новых объявлений из {source}.")
                    return inserted_count
                else:
                    log(f"Нет подготовленных объявлений для вставки для источника {source}.", level="info")
                    return inserted_count
    except Exception as e:
        log(f"Критическая ошибка при вставке объявлений: {e}", level="error")
        return False



def get_recent_lot_ids(limit):
    with sqlite3.connect("main.db") as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT lot_id FROM lots
            ORDER BY id DESC
            LIMIT ?
        """, (limit,))
        rows = cursor.fetchall()
    return set(row[0] for row in rows if row[0] is not None)


def get_recent_announcement_ids(limit, source):
    with sqlite3.connect("main.db") as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT announcement_id FROM announcements
            WHERE source = ?
            ORDER BY id DESC
            LIMIT ?
        """, (source, limit,))
        rows = cursor.fetchall()
    return set(row[0] for row in rows if row[0] is not None)



def delete_oldest_lots(count):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    # Получаем id старейших записей из lots
    cursor.execute("""
        SELECT id FROM lots
        ORDER BY id ASC
        LIMIT ?
    """, (count,))
    ids_to_delete = [row[0] for row in cursor.fetchall()]

    deleted_count = 0
    if ids_to_delete:
        placeholders = ','.join('?' for _ in ids_to_delete)

        # Удаляем из lots
        cursor.execute(f"""
            DELETE FROM lots
            WHERE id IN ({placeholders})
        """, ids_to_delete)
        deleted_count = cursor.rowcount

        # Удаляем связанные записи
        cursor.execute(f"""
            DELETE FROM shown_lots
            WHERE lot_id IN ({placeholders})
        """, ids_to_delete)

        cursor.execute(f"""
            DELETE FROM favorites
            WHERE match_type = 'lot' AND match_id IN ({placeholders})
        """, ids_to_delete)

        cursor.execute(f"""
            DELETE FROM tender_details
            WHERE tender_id IN ({placeholders}) AND tender_type = 'lot'
        """, ids_to_delete)

    conn.commit()
    conn.close()
    return deleted_count

def get_current_announcement_count_from_db(source: str) -> int:
    with sqlite3.connect("main.db") as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM announcements WHERE source = ?", (source,))
        count = cursor.fetchone()[0]
    return count

async def delete_oldest_announcements(source: str, count_to_delete: int) -> int:
    if count_to_delete <= 0:
        log(f"Необходимо удалить 0 или отрицательное количество записей для источника '{source}'. Удаление не требуется.", level="info")
        return 0

    log(f"Начинаю удаление {count_to_delete} старейших объявлений для источника '{source}'...")

    try:
        async with aiosqlite.connect("main.db") as conn:
            # Создаем курсор для выполнения операций
            cursor = await conn.cursor()

            # Получаем ID объявлений для удаления
            await cursor.execute(
                """
                SELECT announcement_id FROM announcements
                WHERE source = ?
                ORDER BY id ASC -- Предполагаем, что 'id' является автоинкрементным и отражает порядок добавления.
                LIMIT ?
                """, 
                (source, count_to_delete)
            )
            ids_to_delete = [row[0] for row in await cursor.fetchall()]

            deleted_count_main = 0
            if ids_to_delete:
                placeholders = ','.join('?' for _ in ids_to_delete)

                # Удаление из основной таблицы объявлений
                await cursor.execute(f"""
                    DELETE FROM announcements
                    WHERE source = ? AND announcement_id IN ({placeholders})
                """, (source, *ids_to_delete))
                deleted_count_main = cursor.rowcount # Используем cursor.rowcount
                log(f"Из 'announcements' удалено {deleted_count_main} записей для источника '{source}'.")

                # Удаление связанных записей из shown_announcements
                await cursor.execute(f"""
                    DELETE FROM shown_announcements
                    WHERE announcement_id IN ({placeholders})
                """, ids_to_delete)
                log(f"Из 'shown_announcements' удалено {cursor.rowcount} связанных записей.")

                # Удаление связанных записей из favorites
                await cursor.execute(f"""
                    DELETE FROM favorites
                    WHERE match_type = 'announcement' AND match_id IN ({placeholders})
                """, ids_to_delete)
                log(f"Из 'favorites' удалено {cursor.rowcount} связанных записей.")

                if source == "goszakup":
                    await cursor.execute(f"""
                        DELETE FROM tender_details
                        WHERE tender_id IN ({placeholders}) AND tender_type = 'announcement'
                    """, ids_to_delete)
                    log(f"Из 'tender_details' удалено {cursor.rowcount} связанных записей для 'goszakup'.")
                
                if source == "mitwork":
                    await cursor.execute(f"""
                        DELETE FROM mitwork_lots
                        WHERE announcement_id IN ({placeholders})
                    """, ids_to_delete)
                    log(f"Из 'mitwork_lots' удалено {cursor.rowcount} связанных записей для 'mitwork'.")

                await conn.commit() # Коммит транзакции
                log(f"Полностью завершено удаление старых объявлений для источника '{source}'. Всего удалено из основной таблицы: {deleted_count_main}.")
                return deleted_count_main
            else:
                log(f"Не найдено записей для удаления для источника '{source}'.", level="info")
                return 0
    except Exception as e:
        log(f"Критическая ошибка при удалении старейших объявлений для источника '{source}': {e}", level="error")
        return 0


############################

async def get_all_lots() -> List[Dict]:
    db_path = "main.db" # Путь к вашей БД
    try:
        async with aiosqlite.connect(db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.cursor()
            await cursor.execute("SELECT id, lot_id, name_ru, description_ru FROM lots")
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]
    except Exception as e:
        log(f"DB Error in get_all_lots: {e}", level="error")
        return []

async def get_all_announcements() -> List[Dict]:
    db_path = "main.db" # Путь к вашей БД
    try:
        async with aiosqlite.connect(db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.cursor()
            await cursor.execute("SELECT id, announcement_id, name_ru FROM announcements")
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]
    except Exception as e:
        log(f"DB Error in get_all_announcements: {e}", level="error")
        return []


async def get_lot_by_id(lot_id: int) -> Optional[Dict]:
    async with aiosqlite.connect("main.db") as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM mitwork_lots WHERE lot_id = ?", (lot_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

async def get_announcement_by_id(announcement_id: int) -> Optional[Dict]:
    async with aiosqlite.connect("main.db") as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM announcements WHERE announcement_id = ?", (announcement_id,))
        row = await cursor.fetchone()
        return dict(row) if row else None

############################

async def add_keywords_to_filter_batch(filter_id: int, keywords: List[str]) -> bool:
    if not keywords:
        return True
    try:
        async with aiosqlite.connect("main.db") as db:
            cursor = await db.cursor()
            
            # Приводим слова к нижнему регистру перед вставкой
            data_to_insert = [(filter_id, kw.lower()) for kw in keywords]
            
            await cursor.executemany("INSERT OR IGNORE INTO filter_keywords (filter_id, keyword) VALUES (?, ?)", data_to_insert)
            
            rows_inserted = cursor.rowcount
            await db.commit()
            
            log(f"Массово добавлено {rows_inserted} ключевых слов (из {len(keywords)} попыток) к фильтру {filter_id}.", level="info")
            
            return True
            
    except aiosqlite.Error as e:
        log(f"ОШИБКА при массовом добавлении ключевых слов к фильтру {filter_id}: {e}", level="error")
        return False

async def remove_keyword_from_filter(filter_id: int, keyword: str):
    try:
        async with aiosqlite.connect("main.db") as conn:
            cursor = await conn.cursor()
            await cursor.execute(
                "DELETE FROM filter_keywords WHERE filter_id = ? AND LOWER(keyword) = ?", 
                (filter_id, keyword)
            )
            await conn.commit()
            log(f"DB: Удалено ключевое слово '{keyword}' из фильтра {filter_id}.", level="debug")
    except Exception as e:
        log(f"[ERROR] Ошибка при удалении ключевого слова '{keyword}' из фильтра {filter_id}: {e}", level="error")


def clear_keywords_by_filter_id(filter_id: int):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("DELETE FROM filter_keywords WHERE filter_id = ?", (filter_id,))
    conn.commit()
    conn.close()


def get_all_filter_keywords_with_filter_ids():
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT filter_id, keyword FROM filter_keywords")
    rows = cursor.fetchall()
    conn.close()

    keyword_map = {}
    for filter_id, keyword in rows:
        kw = keyword.strip().lower()
        keyword_map.setdefault(kw, []).append(filter_id)
    return keyword_map


def get_user_unique_keyword_count(user_id: int) -> int:
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        query = """
            SELECT DISTINCT fk.keyword
            FROM filter_keywords fk
            JOIN filters f ON fk.filter_id = f.id
            WHERE f.user_id = ?
        """
        cursor.execute(query, (user_id,))
        
        unique_keywords = {row['keyword'].lower() for row in cursor.fetchall()}
        
        log(f"Для пользователя {user_id} найдено {len(unique_keywords)} уникальных ключевых слов.", level="debug")
        return len(unique_keywords)
    except Exception as e:
        log(f"DB ERROR: Ошибка при подсчете уникальных ключевых слов для пользователя {user_id}: {e}", level="error")
        return 0
    finally:
        if conn:
            conn.close()


async def get_user_unique_keywords_set(user_id: int) -> Set[str]:
    try:
        async with aiosqlite.connect("main.db") as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("""
                SELECT DISTINCT fk.keyword
                FROM filter_keywords fk
                JOIN filters f ON fk.filter_id = f.id
                WHERE f.user_id = ?
            """, (user_id,)) as cursor:
                unique_keywords = {row['keyword'].lower() for row in await cursor.fetchall()}
                return unique_keywords
    except aiosqlite.Error as e:
        log(f"DB ERROR: Ошибка при получении уникальных ключевых слов для пользователя {user_id}: {e}", level="error")
        return set()


async def get_all_raw_filter_keywords_with_user_ids() -> List[Dict[str, Any]]:
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        query = """
            SELECT
                fk.keyword,
                fk.filter_id,
                f.user_id AS user_telegram_id
            FROM filter_keywords fk
            JOIN filters f ON fk.filter_id = f.id;
        """
        cursor.execute(query)
        return [dict(row) for row in cursor.fetchall()]
    except Exception as e:
        log(f"DB ERROR: Ошибка при получении всех сырых ключевых слов с user_id: {e}", level="error")
        return []
    finally:
        if conn:
            conn.close()




async def get_user_id_by_filter_id(filter_id: int) -> Optional[int]:
    try:
        async with aiosqlite.connect("main.db") as conn:
            cursor = await conn.cursor()
            await cursor.execute("SELECT user_id FROM filters WHERE id = ?", (filter_id,))
            row = await cursor.fetchone()
            if row:
                return row[0]
            return None
    except Exception as e:
        log(f"DB ERROR: Ошибка при получении user_id по filter_id {filter_id}: {e}", level="error")
        return None

async def add_shown_lot(conn: aiosqlite.Connection, user_id: int, lot_id: str, filter_id: int, keyword: str) -> Optional[int]:
    """
    Асинхронно добавляет запись о показанном лоте в БД, используя переданное соединение.
    НЕ выполняет conn.commit() и НЕ закрывает соединение.
    """
    cursor = await conn.cursor()
    try:
        await cursor.execute("""
            INSERT OR IGNORE INTO shown_lots (user_id, lot_id, filter_id, filter_keyword, shown_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        """, (user_id, lot_id, filter_id, keyword))
        return cursor.lastrowid
    except Exception as e:
        log(f"[ERROR] Не удалось подготовить вставку в shown_lots для лота {lot_id}: {e}", level="error")
        return None


async def add_shown_announcement(conn: aiosqlite.Connection, user_id: int, announcement_id: str, filter_id: int, keyword: str) -> Optional[int]:
    """
    Асинхронно добавляет запись о показанном объявлении в БД, используя переданное соединение.
    НЕ выполняет conn.commit() и НЕ закрывает соединение.
    """
    cursor = await conn.cursor()
    try:
        await cursor.execute("""
            INSERT OR IGNORE INTO shown_announcements (user_id, announcement_id, filter_id, filter_keyword, shown_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        """, (user_id, announcement_id, filter_id, keyword))

        if cursor.lastrowid is not None:
            if cursor.lastrowid > 0:
                return cursor.lastrowid
            else:
                return None
            
    except Exception as e:
        log(f"[ERROR] Ошибка при вставке shown_announcement для объявления {announcement_id}: {e}", level="error")
        return None

def get_shown_lots_by_filter_id(user_id: int, filter_id: int):
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT l.lot_id AS id, l.name_ru AS title, s.shown_at
        FROM shown_lots s
        JOIN lots l ON s.lot_id = l.lot_id
        WHERE s.user_id = ? AND s.filter_id = ?
        ORDER BY s.shown_at DESC
        LIMIT 50
    """, (user_id, filter_id))
    rows = cursor.fetchall()
    conn.close()

    return [{"id": row["id"], "title": row["title"], "type": "lot", "shown_at": row["shown_at"]} for row in rows]

async def get_total_shown_announcements_count(user_id: int, filter_id: int) -> int:
    async with aiosqlite.connect("main.db") as db:
        cursor = await db.execute("""
            SELECT
                COUNT(s.announcement_id)
            FROM
                shown_announcements s
            WHERE
                s.user_id = ? AND s.filter_id = ?
        """, (user_id, filter_id))
        row = await cursor.fetchone()
        if row:
            return row[0]
        return 0 

async def get_shown_announcements_by_filter_id(user_id: int, filter_id: int, page: int, items_per_page: int) -> List[Dict]:
    offset = (page - 1) * items_per_page
    async with aiosqlite.connect("main.db") as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT
                a.announcement_id AS announcement_id,
                a.name_ru AS title,
                s.shown_at,
                a.source AS source
            FROM
                shown_announcements s
            JOIN
                announcements a ON s.announcement_id = a.announcement_id
            WHERE
                s.user_id = ? AND s.filter_id = ?
            ORDER BY
                s.shown_at DESC
            LIMIT ? OFFSET ?
        """, (user_id, filter_id, items_per_page, offset))
        rows = await cursor.fetchall()
        return [
            {
                "announcement_id": row["announcement_id"],
                "title": row["title"],
                "type": "announcement",
                "shown_at": row["shown_at"],
                "source": row["source"]
            }
            for row in rows
        ]

async def save_matches_to_shown_tables_optimized(user_id: int, filter_id: int, matched_items: List[Dict], operation_id: int):
    if not matched_items:
        log(f"DEBUG: Нет совпадений для сохранения для user_id {user_id}, filter_id {filter_id}.", level="debug")
        return 0

    try:
        async with aiosqlite.connect("main.db") as conn:
            data_to_save = []
            for item in matched_items:
                item_id_to_save = item["item_id_for_shown_table"]
                keyword = item["keyword"]
                # Добавляем operation_id в список данных для сохранения
                data_to_save.append((user_id, item_id_to_save, filter_id, keyword, operation_id))

            cursor = await conn.cursor()
            await cursor.executemany("""
                INSERT INTO shown_announcements 
                (user_id, announcement_id, filter_id, filter_keyword, operation_id, shown_at)
                VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """, data_to_save)
            
            rows_inserted = cursor.rowcount
            await conn.commit()
            log(f"INFO: Успешно сохранено {rows_inserted} совпадений для user_id {user_id}, filter_id {filter_id}.", level="info")
            return rows_inserted

    except Exception as e:
        log(f"[ERROR] Ошибка при пакетном сохранении совпадений для user_id {user_id}, filter_id {filter_id}: {e}", level="error")
        return 0


async def save_filtered_items_to_shown_tables_batch_optimized(items_to_process: List[Tuple[Dict, int, str]]):
    db_path = "main.db"
    if not items_to_process:
        log(f"DEBUG: save_filtered_items_to_shown_tables_batch: Нет элементов для сохранения.", level="debug")
        return 0

    data_to_save_announcements = []
    data_to_save_lots = []
    
    for item_data, filter_id, keyword in items_to_process:
        user_id = await get_user_id_by_filter_id(filter_id) 
        
        if not user_id:
            log(f"WARNING: Не удалось получить user_id для filter_id {filter_id} при пакетном сохранении. Пропускаем.", level="warning")
            continue

        item_type = item_data.get("type")
        if item_type == "announcement":
            item_id_to_save = item_data.get("announcement_id")
            if item_id_to_save:
                data_to_save_announcements.append((user_id, item_id_to_save, filter_id, keyword))
        elif item_type == "lot":
            item_id_to_save = item_data.get("lot_id")
            if item_id_to_save:
                data_to_save_lots.append((user_id, item_id_to_save, filter_id, keyword))
        else:
            log(f"WARNING: Неизвестный тип элемента '{item_type}' при пакетном сохранении. Пропускаем.", level="warning")
            
    total_rows_inserted = 0
    try:
        async with aiosqlite.connect(db_path) as conn:
            if data_to_save_announcements:
                cursor = await conn.cursor()
                await cursor.executemany("""
                    INSERT OR IGNORE INTO shown_announcements (user_id, announcement_id, filter_id, filter_keyword, shown_at)
                    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, data_to_save_announcements)
                total_rows_inserted += cursor.rowcount

            if data_to_save_lots:
                cursor = await conn.cursor()
                await cursor.executemany("""
                    INSERT OR IGNORE INTO shown_lots (user_id, lot_id, filter_id, filter_keyword, shown_at)
                    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                """, data_to_save_lots)
                total_rows_inserted += cursor.rowcount

            await conn.commit()
            log(f"INFO: save_filtered_items_to_shown_tables_batch: Успешно сохранено {total_rows_inserted} элементов в БД.", level="info")
            
    except Exception as e:
        log(f"[ERROR] Ошибка при пакетном сохранении отфильтрованных элементов: {e}", level="error")
        return 0
    
    return total_rows_inserted




####################################################

def get_all_keywords():
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute("SELECT keyword FROM filter_keywords")
    rows = cursor.fetchall()

    conn.close()

    return [row[0] for row in rows]


####################################################


def add_to_favorites(match_id: int, match_type: str, user_id: int) -> bool:
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    try:

        cursor.execute("""
            SELECT 1 FROM favorites 
            WHERE match_id = ? AND match_type = ? AND user_id = ?
        """, (match_id, match_type, user_id))

        if cursor.fetchone():
            return False  # Уже есть в избранном

        # Вставка новой записи
        cursor.execute("""
            INSERT INTO favorites (match_id, match_type, user_id)
            VALUES (?, ?, ?)
        """, (match_id, match_type, user_id))

        conn.commit()
        return True

    except Exception as e:
        print(f"[DB ERROR] Не удалось добавить в избранное: {e}")
        return False

    finally:
        conn.close()


def remove_favorite(match_id: int, match_type: str, user_id: int):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute(
        "DELETE FROM favorites WHERE match_id = ? AND match_type = ? AND user_id = ?",
        (match_id, match_type, user_id)
    )

    conn.commit()
    conn.close()


async def get_user_favorites(user_id: int) -> List[Dict]:
    async with aiosqlite.connect("main.db") as db:
        db.row_factory = aiosqlite.Row # Устанавливаем row_factory для получения результатов как словарей
        cursor = await db.execute("""
            SELECT match_id, match_type FROM favorites
            WHERE user_id = ?
            ORDER BY added_at DESC
        """, (user_id,))

        rows = await cursor.fetchall()

    favorites = []

    for row in rows: # Итерируемся по полученным строкам
        match_id = row['match_id'] # Извлекаем значения по ключам
        match_type = row['match_type']
        name = "Без названия"
        
        # Важно: вызываем вложенные асинхронные функции с await
        if match_type == "lot":
            lot = await get_lot_by_id(match_id)
            if lot:
                name = lot.get("name_ru", name)
        elif match_type == "announcement":
            ann = await get_announcement_by_id(match_id)
            if ann:
                name = ann.get("name_ru", name)

        favorites.append({
            'match_id': match_id,
            'match_type': match_type,
            'name': name
        })

    return favorites

############################

async def save_tender_enrichment(items: list[dict], tender_type: str):
    if not items:
        return
        
    if tender_type not in ("lot", "announcement"):
        raise ValueError(f"Некорректный тип tender_type: {tender_type}")
    
    try:
        async with aiosqlite.connect("main.db") as db:
            async with db.cursor() as cursor:
                for item in items:
                    await cursor.execute("""
                        INSERT INTO tender_details (tender_id, tender_type, region_code, region_name, region_info, signs)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(tender_id) DO UPDATE SET
                            region_code = excluded.region_code,
                            region_name = excluded.region_name,
                            region_info = excluded.region_info,
                            tender_type = excluded.tender_type,
                            signs = excluded.signs
                    """, (
                        item["id"],
                        tender_type,
                        item.get("region_code", ""),
                        item.get("region_name", ""),
                        item.get("region_info", ""),
                        item.get("signs", "")
                    ))
            
            # Асинхронный коммит
            await db.commit()
        
        log(f"[DB] Успешно записано {len(items)} записей в tender_details.")
        
    except Exception as e:
        log(f"[DB] Критическая ошибка при записи в tender_details: {e}", level="error")


async def add_filter_region(filter_id: int, region_code: str) -> bool:
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute("""
        SELECT 1 FROM filter_regions WHERE filter_id = ? AND region_code = ?
    """, (filter_id, region_code))
    exists = cursor.fetchone()

    if exists:
        conn.close()
        return False

    cursor.execute("""
        INSERT INTO filter_regions (filter_id, region_code)
        VALUES (?, ?)
    """, (filter_id, region_code))
    conn.commit()
    conn.close()
    return True


async def remove_filter_region(filter_id: int, region_code: str) -> bool:
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute("""
        DELETE FROM filter_regions 
        WHERE filter_id = ? AND region_code = ?
    """, (filter_id, region_code))

    deleted = cursor.rowcount > 0  # True, если была строка для удаления

    conn.commit()
    conn.close()
    return deleted


def get_lot_regions(lot_id: int) -> list[str]:
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute("""
        SELECT region_code
        FROM tender_details
        WHERE tender_id = ? AND tender_type = 'lot'
    """, (lot_id,))

    rows = cursor.fetchall()
    conn.close()

    return [row[0] for row in rows if row[0]]


def get_filters_regions() -> dict[int, list[str]]:
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    query = """
        SELECT filter_id, region_code
        FROM filter_regions
    """
    cursor.execute(query)
    rows = cursor.fetchall()
    conn.close()

    result = defaultdict(list)
    for filter_id, region_code in rows:
        result[filter_id].append(region_code)

    return dict(result)


async def get_regions_for_filter(filter_id: int) -> List[str]:
    try:
        async with aiosqlite.connect("main.db") as db:
            db.row_factory = aiosqlite.Row
            query = """
                SELECT region_code
                FROM filter_regions
                WHERE filter_id = ?
            """
            async with db.execute(query, (filter_id,)) as cursor:
                rows = await cursor.fetchall()
                return [row["region_code"] for row in rows]
    except Exception as e:
        log(f"DB_FILTER: Error getting regions for filter ID {filter_id}: {e}", level="error")
        return []


################################


async def get_tender_additional_details(tender_id: int, tender_type: str) -> Optional[Dict]:
    async with aiosqlite.connect("main.db") as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("""
            SELECT region_name, signs
            FROM tender_details
            WHERE tender_id = ? AND tender_type = ?
        """, (tender_id, tender_type))
        row = await cursor.fetchone()
        return dict(row) if row else None


async def get_internal_user_id_from_telegram_id_db(telegram_id: int) -> Optional[int]:
    try:
        async with aiosqlite.connect("main.db") as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT id FROM users WHERE telegram_id = ?", (telegram_id,)) as cursor:
                row = await cursor.fetchone()
                return row["id"] if row else None
    except Exception as e:
        log(f"DB_SUBS: Error getting internal user ID for {telegram_id}: {e}", level="error")
        return None


async def get_all_subscriptions_data() -> List[Dict[str, Any]]:
    subscriptions_data = []
    try:
        async with aiosqlite.connect("main.db") as db:
            db.row_factory = aiosqlite.Row # Устанавливаем row_factory для доступа по именам столбцов
            async with db.execute("""
                SELECT
                    st.name AS subscription_name,
                    st.description AS subscription_description,
                    st.word_limit,
                    sp.duration_days,
                    sp.price,
                    sp.is_active AS price_is_active,
                    st.id AS subscription_type_id, -- Добавляем ID типа подписки
                    sp.id AS subscription_price_id -- Добавляем ID конкретной цены подписки
                FROM
                    subscription_types st
                JOIN
                    subscription_prices sp ON st.id = sp.subscription_type_id
                WHERE sp.is_active = 1 -- Учитываем только активные цены
                ORDER BY
                    st.id, sp.duration_days;
            """) as cursor:
                rows = await cursor.fetchall()
                subscriptions_data = [dict(row) for row in rows]
        log(f"DB: Successfully retrieved {len(subscriptions_data)} subscription price entries.", level="debug")
        return subscriptions_data
    except aiosqlite.Error as e:
        log(f"DB ERROR: Ошибка при получении данных о подписках: {e}", level="error")
        return []


def get_prices_for_subscription_type(subscription_type_id: int):
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT
                id,
                duration_days,
                price,
                is_active
            FROM
                subscription_prices
            WHERE
                subscription_type_id = ?
            ORDER BY
                duration_days;
        """, (subscription_type_id,))
        return cursor.fetchall()
    finally:
        conn.close()

def update_subscription_price(price_id: int, new_price: int):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    try:
        cursor.execute("""
            UPDATE subscription_prices
            SET price = ?
            WHERE id = ?;
        """, (new_price, price_id))
        conn.commit()
        return True
    except sqlite3.Error as e:
        print(f"Ошибка при обновлении цены: {e}")
        return False
    finally:
        conn.close()

###





def get_active_user_subscription_end_date(user_id: int):
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT end_date
            FROM subscriptions
            WHERE user_id = ? AND is_active = 1 AND end_date > CURRENT_TIMESTAMP
            ORDER BY end_date DESC
            LIMIT 1;
        """, (user_id,))
        result = cursor.fetchone()
        if result:
            return datetime.fromisoformat(result['end_date'])
        return None
    finally:
        conn.close()

async def get_full_user_info_by_telegram_id(telegram_id: int) -> Optional[Dict[str, Any]]:
    try:
        async with aiosqlite.connect("main.db") as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT id, first_name, last_name FROM users WHERE telegram_id = ?", (telegram_id,)) as cursor:
                user_info = await cursor.fetchone()
                return dict(user_info) if user_info else None
    except aiosqlite.Error as e:
        log(f"DB ERROR: Ошибка при получении информации о пользователе по Telegram ID {telegram_id}: {e}", level="error")
        return None

async def get_user_info_by_internal_id(internal_id: int) -> Optional[Dict[str, Any]]:
    try:
        async with aiosqlite.connect("main.db") as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT id, first_name, last_name, telegram_id FROM users WHERE id = ?", (internal_id,)) as cursor:
                user = await cursor.fetchone()
                return dict(user) if user else None
    except aiosqlite.Error as e:
        log(f"DB ERROR: Ошибка при получении информации о пользователе по внутреннему ID {internal_id}: {e}", level="error")
        return None

async def has_user_used_trial_subscription(internal_user_id: int) -> bool:
    try:
        async with aiosqlite.connect("main.db") as db:
            async with db.execute(
                "SELECT 1 FROM subscriptions WHERE user_id = ? AND subscription_type_id = 1 LIMIT 1",
                (internal_user_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return row is not None
    except aiosqlite.Error as e:
        log(f"DB ERROR: Ошибка при проверке использования пробной подписки для user_id {internal_user_id}: {e}", level="error")
        return True


async def save_filter_amounts_to_db(filter_id: int, min_amount: float | None, max_amount: float | None):
    try:
        async with aiosqlite.connect("main.db") as db:
            # Сначала проверяем, существует ли уже запись для этого filter_id
            async with db.execute("SELECT id FROM filter_amounts WHERE filter_id = ?", (filter_id,)) as cursor:
                existing_id = await cursor.fetchone()

            if existing_id:
                # Если запись существует, обновляем ее
                await db.execute(
                    """
                    UPDATE filter_amounts
                    SET min_amount = ?, max_amount = ?
                    WHERE filter_id = ?
                    """,
                    (min_amount, max_amount, filter_id)
                )
                log(f"INFO: Обновлен фильтр по цене для filter_id: {filter_id}", level="info")
            else:
                # Если записи нет, создаем новую
                await db.execute(
                    """
                    INSERT INTO filter_amounts (filter_id, min_amount, max_amount)
                    VALUES (?, ?, ?)
                    """,
                    (filter_id, min_amount, max_amount)
                )
                log(f"INFO: Создан фильтр по цене для filter_id: {filter_id}", level="info")

            await db.commit()

    except aiosqlite.Error as e:
        log(f"DB ERROR: Ошибка базы данных при сохранении фильтра по цене: {e}", level="error")


async def get_filter_amounts_for_filter(filter_id: int) -> dict | None:
    try:
        async with aiosqlite.connect("main.db") as db:
            async with db.execute("SELECT min_amount, max_amount FROM filter_amounts WHERE filter_id = ?", (filter_id,)) as cursor:
                row = await cursor.fetchone()
                if row:
                    return {
                        'min_amount': row[0],
                        'max_amount': row[1]
                    }
                return None
    except aiosqlite.Error as e:
        log(f"DB ERROR: Ошибка при получении цен для фильтра {filter_id}: {e}", level="error")
        return None
