import sqlite3
from collections import defaultdict
from datetime import datetime
import requests
import json

from config import API_TOKEN
from logger import log


def init_db():
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute("""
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

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS filter_keywords (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filter_id INTEGER NOT NULL,
            keyword TEXT NOT NULL,
            FOREIGN KEY(filter_id) REFERENCES filters(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE,
            name_ru TEXT,
            parent_id INTEGER,
            FOREIGN KEY(parent_id) REFERENCES categories(id)
        )
    """)

    cursor.execute("""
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

    cursor.execute("""   
        CREATE TABLE IF NOT EXISTS shown_announcements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            announcement_id INTEGER NOT NULL,
            filter_id INTEGER NOT NULL,
            filter_keyword TEXT NOT NULL,
            shown_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(announcement_id) REFERENCES announcements(announcement_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS lots (
            id INTEGER PRIMARY KEY AUTOINCREMENT, -- внутренний уникальный ID
            lot_id INTEGER,                       -- внешний ID из API (неуникален)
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

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS announcements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            announcement_id INTEGER UNIQUE,
            number_anno TEXT,  
            name_ru TEXT,
            publish_date TEXT,
            start_date TEXT,
            end_date TEXT,
            org_bin TEXT,
            total_sum REAL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS filter_regions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filter_id INTEGER NOT NULL,
            region_code TEXT NOT NULL,
            FOREIGN KEY(filter_id) REFERENCES filters(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            match_type TEXT NOT NULL CHECK(match_type IN ('lot', 'announcement')),
            user_id INTEGER NOT NULL,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tender_regions (
            id INTEGER PRIMARY KEY,
            tender_id INTEGER NOT NULL,
            tender_type TEXT NOT NULL CHECK(tender_type IN ('lot', 'announcement')),
            region_info TEXT,
            region_code TEXT,
            region_name TEXT
        )
    """)

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_categories_parent_id ON categories(parent_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_filters_user_id ON filters(user_id);")

    # Для shown_lots
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_shown_lots_user_id ON shown_lots(user_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_shown_lots_filter_id ON shown_lots(filter_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_shown_lots_lot_id ON shown_lots(lot_id);")
    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_lot_filter_keyword ON shown_lots(lot_id, filter_id, filter_keyword);")

    # Для shown_announcements
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_shown_announcements_user_id ON shown_announcements(user_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_shown_announcements_filter_id ON shown_announcements(filter_id);")
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_shown_announcements_announcement_id ON shown_announcements(announcement_id);")
    cursor.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_announcement_filter_keyword ON shown_announcements(announcement_id, filter_id, filter_keyword);")

    # Для lots
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lots_lot_id ON lots(lot_id);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lots_name_ru ON lots(name_ru);")  # для поиска по ключевым словам
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_lots_description_ru ON lots(description_ru);")
    cursor.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_announcements_announcement_id ON announcements(announcement_id);")
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_announcements_name_ru ON announcements(name_ru);")  # для поиска по ключевым словам
    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_filter_keyword_unique ON filter_keywords(filter_id, keyword);")

    cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_tender_regions_tender_id ON tender_regions(tender_id);")


    cursor.execute("PRAGMA foreign_keys = ON")


    conn.commit()
    conn.close()

################User-Admin Functions###################

def add_user(telegram_id, first_name, last_name, phone, comment):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO users (telegram_id, first_name, last_name, phone, comment)
        VALUES (?, ?, ?, ?, ?)
    """, (telegram_id, first_name, last_name, phone, comment))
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

def get_user_by_telegram_id(telegram_id: int):
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row  # Для доступа по ключам
    cursor = conn.cursor()
    cursor.execute("SELECT first_name, last_name FROM users WHERE telegram_id = ?", (telegram_id,))
    user = cursor.fetchone()
    conn.close()
    return user  ### косячная функция, берет только имя и фамилию, переписать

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


def save_user_filters(user_id, filters: dict):
    filters_json = json.dumps(filters, ensure_ascii=False)

    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute("SELECT id FROM filters WHERE user_id = ?", (user_id,))
    existing = cursor.fetchone()

    if existing:
        cursor.execute("UPDATE filters SET filter_data = ? WHERE user_id = ?", (filters_json, user_id))
    else:
        cursor.execute("INSERT INTO filters (user_id, filter_data) VALUES (?, ?)", (user_id, filters_json))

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


def get_filter_by_id(filter_id: int) -> dict | None:
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM filters WHERE id = ?", (filter_id,))
    row = cursor.fetchone()
    conn.close()

    return dict(row) if row else None

def get_all_keyword_by_filter_id(filter_id: int) -> list[str]:
    conn = sqlite3.connect("main.db")
    conn.row_factory = lambda cursor, row: row[0]  # Возвращаем только первое поле — keyword
    cursor = conn.cursor()

    cursor.execute("SELECT keyword FROM filter_keywords WHERE filter_id = ?", (filter_id,))
    keywords = cursor.fetchall()
    conn.close()
    return keywords  # список строк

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
    cursor.execute("DELETE FROM filters WHERE id = ?", (filter_id,))
    conn.commit()
    conn.close()


def get_user_filters(user_id):
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row  # Добавлено!
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, user_id FROM filters WHERE user_id = ?", (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]  # Преобразуем в список словарей

'''
def add_shown_tender(user_id: int, tender_id: int, filter_id: int, tender_table: str):
    if tender_table not in ('lots', 'announcements'):
        raise ValueError("tender_table должен быть 'lots' или 'announcements'")

    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    try:
        cursor.execute("""
            INSERT INTO shown_tenders (user_id, tender_id, filter_id, tender_table)
            VALUES (?, ?, ?, ?)
        """, (user_id, tender_id, filter_id, tender_table))
        conn.commit()
    except sqlite3.IntegrityError as e:
        print(f"IntegrityError при добавлении показанного тендера: {e}")
    finally:
        conn.close()
'''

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


def insert_announcements(announcements):
    inserted = 0
    with sqlite3.connect("main.db") as conn:
        cursor = conn.cursor()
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
                    item.get("total_sum")
                ))
            except Exception as e:
                log(f"Ошибка подготовки объявления {item.get('id')}: {e}", level="error")

        if to_insert:
            try:
                cursor.executemany("""
                    INSERT OR IGNORE INTO announcements (
                        announcement_id, number_anno, name_ru, publish_date,
                        start_date, end_date, org_bin, total_sum
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, to_insert)
                inserted = cursor.rowcount
            except Exception as e:
                log(f"Ошибка вставки объявлений: {e}", level="error")
        conn.commit()
    return inserted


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


def get_recent_announcement_ids(limit):
    with sqlite3.connect("main.db") as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT announcement_id FROM announcements
            ORDER BY id DESC
            LIMIT ?
        """, (limit,))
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
        # Удаляем из lots
        cursor.execute(f"""
            DELETE FROM lots
            WHERE id IN ({','.join('?' for _ in ids_to_delete)})
        """, ids_to_delete)
        deleted_count = cursor.rowcount

        # Удаляем связанные записи из shown_lots
        cursor.execute(f"""
            DELETE FROM shown_lots
            WHERE lot_id IN ({','.join('?' for _ in ids_to_delete)})
        """, ids_to_delete)

        cursor.execute(f"""
            DELETE FROM favorites
            WHERE match_type = 'lot' AND match_id IN ({','.join('?' for _ in ids_to_delete)})
        """, ids_to_delete)

    conn.commit()
    conn.close()
    return deleted_count


def delete_oldest_announcements(count):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    # Получаем id старейших записей из announcements
    cursor.execute("""
        SELECT announcement_id FROM announcements
        ORDER BY announcement_id ASC
        LIMIT ?
    """, (count,))
    ids_to_delete = [row[0] for row in cursor.fetchall()]

    deleted_count = 0
    if ids_to_delete:
        # Удаляем из announcements
        cursor.execute(f"""
            DELETE FROM announcements
            WHERE announcement_id IN ({','.join('?' for _ in ids_to_delete)})
        """, ids_to_delete)
        deleted_count = cursor.rowcount

        # Удаляем связанные записи из shown_announcements
        cursor.execute(f"""
            DELETE FROM shown_announcements
            WHERE announcement_id IN ({','.join('?' for _ in ids_to_delete)})
        """, ids_to_delete)

        # Удаляем связанные записи из favourites
        cursor.execute(f"""
            DELETE FROM favorites
            WHERE match_type = 'announcement' AND match_id IN ({','.join('?' for _ in ids_to_delete)})
        """, ids_to_delete)

    conn.commit()
    conn.close()
    return deleted_count

############################

def get_all_lots():
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row  # Это обязательно для получения строк с доступом по ключу
    cursor = conn.cursor()
    cursor.execute("SELECT id, lot_id, name_ru, description_ru FROM lots")
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]  # Конвертируем Row в обычный словарь

def get_all_announcements():
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row  # Это обязательно для получения строк с доступом по ключу
    cursor = conn.cursor()
    cursor.execute("SELECT id, announcement_id, name_ru FROM announcements")
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]  # Конвертируем Row в обычный словарь

def get_lot_by_id(tender_id: int) -> dict | None:
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM lots WHERE lot_id = ?", (tender_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def get_announcement_by_id(tender_id: int) -> dict | None:
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM announcements WHERE announcement_id = ?", (tender_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

############################

def add_keyword_to_filter(filter_id: int, keyword: str):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT INTO filter_keywords (filter_id, keyword) VALUES (?, ?)", (filter_id, keyword))
        conn.commit()
    except sqlite3.IntegrityError:
        # Если слово уже есть — просто пропускаем
        pass
    finally:
        conn.close()

def remove_keyword_from_filter(filter_id: int, keyword: str):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("DELETE FROM filter_keywords WHERE filter_id = ? AND keyword = ?", (filter_id, keyword))
    conn.commit()
    conn.close()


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

def get_user_id_by_filter_id(filter_id: int):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    cursor.execute("SELECT user_id FROM filters WHERE id = ?", (filter_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return row[0]
    return None

def add_shown_lot(user_id: int, lot_id: int, filter_id: int, filter_keyword: str):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO shown_lots (user_id, lot_id, filter_id, filter_keyword)
            VALUES (?, ?, ?, ?)
        """, (user_id, lot_id, filter_id, filter_keyword))
        conn.commit()
    except Exception as e:
        log(f"[ERROR] Не удалось вставить в shown_lots: {e}")
    finally:
        conn.close()

def add_shown_announcement(user_id: int, announcement_id: str, filter_id: int, filter_keyword: str):
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO shown_announcements (user_id, announcement_id, filter_id, filter_keyword)
            VALUES (?, ?, ?, ?)
        """, (user_id,announcement_id, filter_id, filter_keyword))
        conn.commit()
    except Exception as e:
        log(f"[ERROR] Ошибка при добавлении shown_announcement: {e}")
    finally:
        conn.close()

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

def get_shown_announcements_by_filter_id(user_id: int, filter_id: int):
    conn = sqlite3.connect("main.db")
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
        SELECT a.announcement_id AS id, a.name_ru AS title, s.shown_at
        FROM shown_announcements s
        JOIN announcements a ON s.announcement_id = a.announcement_id
        WHERE s.user_id = ? AND s.filter_id = ?
        ORDER BY s.shown_at DESC
        LIMIT 50
    """, (user_id, filter_id))
    rows = cursor.fetchall()
    conn.close()

    return [{"id": row["id"], "title": row["title"], "type": "announcement", "shown_at": row["shown_at"]} for row in rows]

def save_matches_to_shown_tables(user_id, filter_id, matched_items):
    for item in matched_items:
        keyword = item["filter_keyword"]
        if item["type"] == "lot":
            add_shown_lot(user_id, item["lot_id"], filter_id, keyword)
        elif item["type"] == "announcement":
            add_shown_announcement(user_id, item["announcement_id"], filter_id, keyword)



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


def get_user_favorites(user_id: int) -> list[dict]:
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    cursor.execute("""
        SELECT match_id, match_type FROM favorites
        WHERE user_id = ?
        ORDER BY added_at DESC
    """, (user_id,))

    rows = cursor.fetchall()
    conn.close()

    favorites = []

    for match_id, match_type in rows:
        name = "Без названия"
        if match_type == "lot":
            lot = get_lot_by_id(match_id)
            if lot:
                name = lot.get("name_ru", name)
        elif match_type == "announcement":
            ann = get_announcement_by_id(match_id)
            if ann:
                name = ann.get("name_ru", name)

        favorites.append({
            'match_id': match_id,
            'match_type': match_type,
            'name': name
        })

    return favorites

############################

def save_tender_regions(items: list[dict], tender_type: str):
    if tender_type not in ("lot", "announcement"):
        raise ValueError(f"Некорректный тип tender_type: {tender_type}")

    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    for item in items:
        try:
            cursor.execute("""
                INSERT INTO tender_regions (tender_id, tender_type, region_code, region_name, region_info)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(tender_id) DO UPDATE SET
                    region_code = excluded.region_code,
                    region_name = excluded.region_name,
                    region_info = excluded.region_info,
                    tender_type = excluded.tender_type
            """, (
                item["id"],
                tender_type,
                item.get("region_code", ""),
                item.get("region_name", ""),
                item.get("region_info", "")
            ))
        except Exception as e:
            log(f"[DB] Ошибка при вставке/обновлении региона для ID={item['id']}: {e}")

    conn.commit()
    conn.close()
    log(f"[DB] Успешно записано {len(items)} записей в tender_regions.")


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
        FROM tender_regions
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


def get_regions_for_filter(filter_id: int) -> list[str]:
    conn = sqlite3.connect("main.db")
    cursor = conn.cursor()

    query = """
        SELECT region_code
        FROM filter_regions
        WHERE filter_id = ?
    """
    cursor.execute(query, (filter_id,))
    rows = cursor.fetchall()
    conn.close()

    return [row[0] for row in rows]