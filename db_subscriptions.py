import aiosqlite
import sqlite3
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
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
async def get_user_subscription_info(conn: aiosqlite.Connection, telegram_id: int) -> List[Dict]:
    cursor = await conn.cursor()
    log(f"Проверка всех активных и будущих подписок для Telegram user_id: {telegram_id}", level="debug")

    await cursor.execute("""
        SELECT
            us.id AS user_subscription_id,
            us.start_date,
            us.end_date,
            us.is_active AS user_sub_active,
            st.name AS subscription_name,
            st.description AS subscription_description,
            st.word_limit,
            us.bought_price_amount,
            us.bought_duration_days,
            us.subscription_type_id
        FROM
            subscriptions us
        JOIN
            users u ON us.user_id = u.id
        JOIN
            subscription_types st ON us.subscription_type_id = st.id
        WHERE
            u.telegram_id = ? AND us.end_date > CURRENT_TIMESTAMP
        ORDER BY
            us.is_active DESC,
            us.start_date ASC;
    """, (telegram_id,))

    all_user_subs_raw = await cursor.fetchall()

    if not all_user_subs_raw:
        log(f"Активных или будущих подписок не найдено для Telegram user_id: {telegram_id}", level="debug")
        return []

    formatted_subscriptions = [dict(sub_info_raw) for sub_info_raw in all_user_subs_raw]

    log(f"Найдено {len(formatted_subscriptions)} активных/будущих подписок для {telegram_id}", level="debug")
    return formatted_subscriptions


@with_db_connection
async def get_available_subscription_types_for_user(conn: aiosqlite.Connection, include_trial: bool = False) -> List[Dict]:
    cursor = await conn.cursor()
    all_types = []

    if include_trial:
        await cursor.execute("""
            SELECT
                id,
                name,
                description,
                word_limit,
                code
            FROM
                subscription_types
            WHERE
                id = 1 AND code = 'trial'; -- Убедитесь, что ID пробной подписки действительно 1
        """)
        trial_type_row = await cursor.fetchone()
        if trial_type_row:
            all_types.append(dict(trial_type_row))

    await cursor.execute("""
        SELECT
            id,
            name,
            description,
            word_limit,
            code
        FROM
            subscription_types
        WHERE
            code != 'trial'
        ORDER BY
            word_limit;
    """)
    paid_types_rows = await cursor.fetchall()
    all_types.extend([dict(row) for row in paid_types_rows])

    return all_types

@with_db_connection
async def get_prices_for_subscription_type_user(conn: aiosqlite.Connection, subscription_type_id: int) -> List[Dict]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT
            id,
            duration_days,
            price
        FROM
            subscription_prices
        WHERE
            subscription_type_id = ? AND is_active = 1
        ORDER BY
            duration_days;
    """, (subscription_type_id,))
    return await cursor.fetchall()


@with_db_connection
async def get_subscription_price_details(conn: aiosqlite.Connection, price_id: int) -> Optional[Dict]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT
            sp.id AS price_id,
            sp.duration_days,
            sp.price,
            st.id AS subscription_type_id,
            st.name AS subscription_name,
            st.description AS subscription_description,
            st.word_limit
        FROM
            subscription_prices sp
        JOIN
            subscription_types st ON sp.subscription_type_id = st.id
        WHERE
            sp.id = ?;
    """, (price_id,))
    return await cursor.fetchone()


@with_db_connection
async def get_active_user_subscription_end_date(conn: aiosqlite.Connection, user_id: int) -> Optional[datetime]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT end_date FROM subscriptions
        WHERE user_id = ? AND is_active = 1 AND end_date > CURRENT_TIMESTAMP
        ORDER BY end_date DESC LIMIT 1
    """, (user_id,))
    result = await cursor.fetchone()
    if result and result['end_date']:
        return datetime.fromisoformat(result['end_date'])
    return None


@with_db_connection
async def add_user_subscription(
    conn: aiosqlite.Connection,
    user_id: int,
    subscription_price_id: int,
    operation_type: str = 'purchase',
    start_date: Optional[datetime] = None,
    effective_duration_days: Optional[int] = None
) -> Optional[int]:
    cursor = await conn.cursor()
    log(f"Попытка добавить подписку для user_id: {user_id} с price_id: {subscription_price_id}, тип: {operation_type}, эффективная длительность: {effective_duration_days}", level="debug")

    price_details = await get_subscription_price_details(subscription_price_id)
    if not price_details:
        log(f"Детали цены не найдены для subscription_price_id: {subscription_price_id}", level="error")
        return None

    subscription_type_id = price_details['subscription_type_id']
    bought_price_amount = price_details['price']
    
    final_duration_days = effective_duration_days if effective_duration_days is not None else price_details['duration_days']
    
    if final_duration_days <= 0:
        log(f"ERROR: Финальная длительность подписки составляет 0 или меньше дней для user_id: {user_id}, price_id: {subscription_price_id}", level="error")
        return None

    if start_date is None:
        start_date = datetime.now()
    
    end_date = start_date + timedelta(days=final_duration_days) # <-- ИСПОЛЬЗУЕМ final_duration_days
    is_active_flag = 1 

    await cursor.execute("""
        UPDATE subscriptions
        SET is_active = 0, updated_at = CURRENT_TIMESTAMP
        WHERE user_id = ? AND is_active = 1;
    """, (user_id,))
    log(f"Все предыдущие активные подписки для user_id: {user_id} деактивированы.", level="debug")

    await cursor.execute("""
        INSERT INTO subscriptions 
        (user_id, subscription_type_id, bought_price_amount, bought_duration_days, 
         start_date, end_date, is_active, operation_type)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        subscription_type_id,
        bought_price_amount,
        final_duration_days, # <-- ИСПОЛЬЗУЕМ final_duration_days
        start_date.strftime('%Y-%m-%dT%H:%M:%S.%f'),
        end_date.strftime('%Y-%m-%dT%H:%M:%S.%f'),
        is_active_flag,
        operation_type
    ))
    new_subscription_id = cursor.lastrowid
    log(f"Успешно добавлена подписка ID {new_subscription_id} для user_id: {user_id}. Тип: {operation_type}, Финальная длительность: {final_duration_days} дней", level="info")
    return new_subscription_id



@with_db_connection
async def get_internal_user_id_from_telegram_id_db(conn: aiosqlite.Connection, telegram_id: int) -> Optional[int]:
    cursor = await conn.cursor()
    await cursor.execute("SELECT id FROM users WHERE telegram_id = ?", (telegram_id,))
    result = await cursor.fetchone()
    return result['id'] if result else None


@with_db_connection
async def get_active_user_subscription(conn: aiosqlite.Connection, user_id: int) -> Optional[Dict]:
    cursor = await conn.cursor()
    query = """
        SELECT
            s.*,
            st.code AS subscription_code,
            st.name AS subscription_name,
            st.description AS subscription_description,
            st.word_limit
        FROM subscriptions s
        JOIN subscription_types st ON s.subscription_type_id = st.id
        WHERE s.user_id = ? AND s.is_active = 1
        ORDER BY s.end_date DESC
        LIMIT 1
    """
    await cursor.execute(query, (user_id,))
    subscription_record = await cursor.fetchone()

    if subscription_record:
        subscription_details = dict(subscription_record)
        
        end_date_str = subscription_details['end_date']
        end_date_obj = datetime.fromisoformat(end_date_str)

        if end_date_obj < datetime.now():
            await deactivate_subscription_by_id(subscription_details['id'])
            log(f"Подписка ID {subscription_details['id']} для пользователя {user_id} деактивирована 'на лету' (срок истек: {end_date_str}).", level="info")
            return None
        else:
            return subscription_details
    
    return None


@with_db_connection
async def get_available_upgrade_options(conn: aiosqlite.Connection, current_subscription_type_id: int, remaining_value: int) -> List[Dict]:
    cursor = await conn.cursor()

    await cursor.execute("""
        SELECT st.id AS subscription_type_id, st.name AS subscription_type_name,
               st.word_limit,
               sp.id AS subscription_price_id, sp.duration_days, sp.price AS full_price
        FROM subscription_types st
        JOIN subscription_prices sp ON sp.subscription_type_id = st.id
        WHERE st.id != ?
          AND sp.is_active = 1
    """, (current_subscription_type_id,))

    rows = await cursor.fetchall()

    types_min_price = {}
    for r in rows:
        t_id = r['subscription_type_id']
        price = r['full_price']
        if t_id not in types_min_price or price < types_min_price[t_id]:
            types_min_price[t_id] = price

    allowed_type_ids = [t for t, min_price in types_min_price.items() if min_price > remaining_value]

    result = []
    for r in rows:
        if r['subscription_type_id'] in allowed_type_ids:
            surcharge = r['full_price'] - remaining_value
            if surcharge > 0:
                result.append({
                    'subscription_type_id': r['subscription_type_id'],
                    'subscription_type_name': r['subscription_type_name'],
                    'word_limit': r['word_limit'],
                    'duration_days': r['duration_days'],
                    'full_price': r['full_price'],
                    'surcharge_amount': surcharge,
                    'subscription_price_id': r['subscription_price_id'],
                })
    return result


@with_db_connection
async def get_subscription_prices_by_type(conn: aiosqlite.Connection, subscription_type_id: int) -> List[Dict]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT id AS subscription_price_id, duration_days, price
        FROM subscription_prices
        WHERE subscription_type_id = ? AND is_active = 1
    """, (subscription_type_id,))
    return await cursor.fetchall()


@with_db_connection
async def get_subscription_type_info(conn: aiosqlite.Connection, subscription_type_id: int) -> Optional[Dict]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT name, description, word_limit
        FROM subscription_types
        WHERE id = ?
    """, (subscription_type_id,))
    row = await cursor.fetchone()
    return dict(row) if row else None


@with_db_connection
async def get_subscription_price_info(conn: aiosqlite.Connection, subscription_price_id: int) -> Optional[Dict]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT subscription_type_id, duration_days, price
        FROM subscription_prices
        WHERE id = ? AND is_active = 1
    """, (subscription_price_id,))
    row = await cursor.fetchone()
    return dict(row) if row else None


@with_db_connection
async def save_pending_operation(
        conn: aiosqlite.Connection,
        user_id: int,
        operation_type: str, # 'purchase', 'renewal', 'change'
        target_subscription_price_id: int,
        amount_to_pay: float,
        calculated_duration_days: int,
        current_user_subscription_id: Optional[int] = None, # Для 'change' или 'renewal', NULL для 'purchase'
        remaining_value: Optional[float] = None # Только для 'change', иначе NULL
) -> bool:
    cursor = await conn.cursor()
    
    await cursor.execute("""
        SELECT 1 FROM pending_operations WHERE user_id = ? AND operation_type = ?;
    """, (user_id, operation_type))
    exists = await cursor.fetchone()

    if exists:
        await cursor.execute("""
            UPDATE pending_operations
            SET
                target_subscription_price_id = ?,
                current_user_subscription_id = ?,
                remaining_value = ?,
                amount_to_pay = ?,
                calculated_duration_days = ?, -- Сохраняем рассчитанную длительность
                created_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND operation_type = ?;
        """, (
            target_subscription_price_id, current_user_subscription_id,
            remaining_value, amount_to_pay, calculated_duration_days, # Передаем calculated_duration_days
            user_id, operation_type
        ))
        log(f"Обновлена отложенная операция '{operation_type}' для user_id: {user_id}, рассчитанная длительность: {calculated_duration_days} дней", level="info")
    else:
        # ВСТАВЛЯЕМ новую запись
        await cursor.execute("""
            INSERT INTO pending_operations (
                user_id, operation_type, target_subscription_price_id,
                current_user_subscription_id, remaining_value, amount_to_pay,
                calculated_duration_days -- Добавляем сюда
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
        """, (
            user_id, operation_type, target_subscription_price_id,
            current_user_subscription_id, remaining_value, amount_to_pay,
            calculated_duration_days # Передаем calculated_duration_days
        ))
        log(f"Сохранена новая отложенная операция '{operation_type}' для user_id: {user_id}, рассчитанная длительность: {calculated_duration_days} дней", level="info")
    
    return True


@with_db_connection
async def get_pending_operation(conn: aiosqlite.Connection, user_id: int, operation_type: str) -> Optional[Dict]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT * FROM pending_operations WHERE user_id = ? AND operation_type = ?;
    """, (user_id, operation_type))
    result = await cursor.fetchone()
    return dict(result) if result else None


@with_db_connection
async def delete_pending_operation(conn: aiosqlite.Connection, user_id: int, operation_type: str) -> bool:
    cursor = await conn.cursor()
    await cursor.execute("""
        DELETE FROM pending_operations WHERE user_id = ? AND operation_type = ?;
    """, (user_id, operation_type))
    log(f"Удалена отложенная операция '{operation_type}' для user_id: {user_id}", level="info")
    return True


@with_db_connection
async def set_subscription_active_flag(conn: aiosqlite.Connection, subscription_id: int, is_active: bool) -> bool:
    cursor = await conn.cursor()
    await cursor.execute("""
    UPDATE subscriptions
    SET is_active = ?
    WHERE id = ?
    """, (1 if is_active else 0, subscription_id))
    log(f"[SUB_CHANGE] Подписка с ID {subscription_id} {'активирована' if is_active else 'деактивирована'}",
        level="info")
    return True


@with_db_connection
async def get_telegram_id_from_internal_user_id_db(conn: aiosqlite.Connection, internal_user_id: int) -> Optional[int]:
    cursor = await conn.cursor()
    await cursor.execute("SELECT telegram_id FROM users WHERE id = ?", (internal_user_id,))
    result = await cursor.fetchone()
    if result and result["telegram_id"] is not None:
        return int(result["telegram_id"])
    return None


@with_db_connection
async def deactivate_user_subscription(conn: aiosqlite.Connection, user_subscription_id: int) -> bool:
    cursor = await conn.cursor()
    await cursor.execute("""
        UPDATE subscriptions
        SET is_active = 0, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (user_subscription_id,))
    log(f"Подписка ID {user_subscription_id} деактивирована.", level="info")
    return True


@with_db_connection
async def get_subscription_by_subscription_id(conn: aiosqlite.Connection, subscription_id: int) -> Optional[Dict]:
    cursor = await conn.cursor()
    query = """
        SELECT
            s.id AS user_subscription_id,
            s.user_id,
            s.subscription_type_id,
            s.start_date,
            s.end_date,
            s.is_active,
            s.operation_type,
            s.bought_price_amount,
            s.bought_duration_days,
            st.name AS subscription_name,
            st.code AS subscription_code,
            st.description AS subscription_description,
            st.word_limit
        FROM
            subscriptions s
        JOIN
            subscription_types st ON s.subscription_type_id = st.id
        WHERE
            s.id = ?
    """
    await cursor.execute(query, (subscription_id,))
    row = await cursor.fetchone()

    if row:
        return dict(row)
    else:
        log(f"DB: Подписка с ID {subscription_id} не найдена.", level="debug")
        return None


@with_db_connection
async def get_base_daily_costs_for_subscription_types(conn: aiosqlite.Connection) -> Dict[int, float]:
    cursor = await conn.cursor()
    daily_costs = {}

    await cursor.execute("""
        SELECT
            sp.subscription_type_id,
            sp.price,
            sp.duration_days,
            st.name as subscription_type_name
        FROM
            subscription_prices sp
        JOIN
            subscription_types st ON sp.subscription_type_id = st.id
        ORDER BY
            sp.subscription_type_id, sp.duration_days DESC, sp.price DESC -- ИСПРАВЛЕНО ЗДЕСЬ: Сортировка по убыванию дней и цены
    """)
    
    all_prices = await cursor.fetchall()
    
    max_daily_cost_for_type = {} 

    for row in all_prices:
        row_dict = dict(row)
        sub_type_id = row_dict['subscription_type_id']
        price = row_dict['price']
        duration_days = row_dict['duration_days']

        if duration_days <= 0:
            log(f"WARNING: Price ID {row_dict.get('id', 'N/A')} for subscription type {sub_type_id} has duration_days <= 0.", level="warning")
            continue
        
        current_daily_cost = price / duration_days

        if sub_type_id not in max_daily_cost_for_type or current_daily_cost > max_daily_cost_for_type[sub_type_id]:
            max_daily_cost_for_type[sub_type_id] = current_daily_cost
            daily_costs[sub_type_id] = current_daily_cost

    log(f"Рассчитаны максимальные ежедневные стоимости: {daily_costs}", level="debug")
    return daily_costs


@with_db_connection
async def get_all_subscription_prices_with_types(conn: aiosqlite.Connection) -> List[Dict]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT
            sp.id AS price_id,
            sp.subscription_type_id,
            sp.price,
            sp.duration_days,
            st.name AS subscription_name,
            st.description AS subscription_type_description,
            st.word_limit
        FROM
            subscription_prices sp
        JOIN
            subscription_types st ON sp.subscription_type_id = st.id
        ORDER BY
            st.id, sp.duration_days ASC
    """)
    results = await cursor.fetchall()
    
    formatted_results = [dict(row) for row in results]
    
    return formatted_results


@with_db_connection
async def get_expired_active_subscriptions(conn: aiosqlite.Connection) -> List[Dict]:
    cursor = await conn.cursor()
    current_time = datetime.now()
    await cursor.execute("""
        SELECT id, user_id, end_date, subscription_type_id
        FROM subscriptions
        WHERE end_date < ? AND is_active = 1
    """, (current_time,))
    
    return [dict(row) for row in await cursor.fetchall()]


@with_db_connection
async def deactivate_subscription_by_id(conn: aiosqlite.Connection, subscription_id: int):
    cursor = await conn.cursor()
    await cursor.execute("""
        UPDATE subscriptions
        SET is_active = 0, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (subscription_id,))
    log(f"DB: Подписка ID {subscription_id} успешно деактивирована.", level="debug")


@with_db_connection
async def get_all_active_subscriptions_with_limits(conn: aiosqlite.Connection) -> List[Dict[str, Any]]:
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT
            us.user_id AS internal_user_id,
            u.telegram_id,                 -- Это поле используется для сопоставления
            st.word_limit
        FROM subscriptions us
        JOIN users u ON us.user_id = u.id
        JOIN subscription_types st ON us.subscription_type_id = st.id
        WHERE us.is_active = 1 AND us.end_date > CURRENT_TIMESTAMP;
    """)

    active_subscriptions_data = [dict(row) for row in await cursor.fetchall()]
    
    log(f"DB: Successfully retrieved {len(active_subscriptions_data)} active subscriptions.", level="debug")
    return active_subscriptions_data

@with_db_connection
async def get_all_active_subscriptions_for_admin(conn: aiosqlite.Connection) -> List[Dict[str, Any]]:
    cursor = await conn.cursor()
    active_subscriptions = []
    await cursor.execute("""
        SELECT
            s.id AS subscription_id,
            s.start_date,
            s.end_date,
            s.bought_price_amount,
            s.bought_duration_days,
            s.is_active,
            s.operation_type,
            u.telegram_id AS user_telegram_id,
            u.first_name AS user_first_name,
            u.last_name AS user_last_name,
            st.name AS subscription_type_name,
            st.description AS subscription_type_description,
            st.word_limit
        FROM
            subscriptions s
        JOIN
            users u ON s.user_id = u.id
        JOIN
            subscription_types st ON s.subscription_type_id = st.id
        WHERE
            s.is_active = 1
        ORDER BY
            s.end_date ASC;
    """)
    rows = await cursor.fetchall()

    for row in rows:
        sub_info = dict(row)
        active_subscriptions.append(sub_info)

    return active_subscriptions

@with_db_connection
async def get_subscription_types_for_admin(conn: aiosqlite.Connection) -> List[Dict[str, Any]]:
    types = []
    cursor = await conn.cursor()
    await cursor.execute("SELECT id, name, description, word_limit, code FROM subscription_types ORDER BY word_limit ASC")
    rows = await cursor.fetchall()
    types = [dict(row) for row in rows]
    return types


@with_db_connection
async def get_prices_for_subscription_type(conn: aiosqlite.Connection, subscription_type_id: int) -> List[Dict[str, Any]]:
    prices = []
    cursor = await conn.cursor()
    await cursor.execute("""
        SELECT id, duration_days, price, is_active 
        FROM subscription_prices 
        WHERE subscription_type_id = ? 
        ORDER BY duration_days ASC
    """, (subscription_type_id,))
    rows = await cursor.fetchall()
    prices = [dict(row) for row in rows]
    return prices


@with_db_connection
async def update_subscription_type_word_limit(conn: aiosqlite.Connection, subscription_type_id: int, new_word_limit: int) -> bool:
    cursor = await conn.cursor()
    await cursor.execute("""
        UPDATE subscription_types
        SET word_limit = ?
        WHERE id = ?
    """, (new_word_limit, subscription_type_id))
    await conn.commit()
    log(f"DB: Лимит слов для subscription_type_id {subscription_type_id} обновлен до {new_word_limit}.", level="info")
    return True


