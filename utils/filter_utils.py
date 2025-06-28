import os
from typing import Set, List, Dict, Any, Optional, Tuple
from logger import log
from db import get_internal_user_id_from_telegram_id_db
from config import ADMIN_IDS


async def build_active_and_limited_keywords_map(
    raw_keywords_data: List[Dict[str, Any]], 
    active_subs_data: List[Dict[str, Any]]
) -> Tuple[Dict[str, List[int]], Dict[int, Dict[str, Any]]]: # Возвращает два значения
    
    active_keyword_map: Dict[str, List[int]] = {}
    users_to_notify: Dict[int, Dict[str, Any]] = {} 
    
    user_limits: Dict[int, int] = {sub['telegram_id']: sub['word_limit'] for sub in active_subs_data}
    log(f"DEBUG (build_map): User limits by Telegram ID: {user_limits}", level="debug")
    user_internal_ids_map: Dict[int, int] = {sub['telegram_id']: sub['internal_user_id'] for sub in active_subs_data}
    log(f"DEBUG (build_map): User internal IDs map: {user_internal_ids_map}", level="debug")

    # --- IGNORE ADMIN LOGIC  ---
    for admin_telegram_id in ADMIN_IDS:
        admin_internal_user_id = await get_internal_user_id_from_telegram_id_db(admin_telegram_id)
        if admin_internal_user_id:
            user_limits[admin_telegram_id] = 9999
            user_internal_ids_map[admin_telegram_id] = admin_internal_user_id
            log(f"INFO (build_map): Admin {admin_telegram_id} added with word_limit 9999.", level="info")
        else:
            log(f"WARNING (build_map): Admin {admin_telegram_id} not found in 'users' table, skipping.", level="warning")
    # --- IGNORE ADMIN LOGIC ---

    user_keywords_by_filter: Dict[int, Dict[str, List[int]]] = {}
    for row in raw_keywords_data:
        telegram_id = row['user_telegram_id']
        keyword = row['keyword'].lower()
        filter_id = row['filter_id']

        if telegram_id not in user_keywords_by_filter:
            user_keywords_by_filter[telegram_id] = {}
        if keyword not in user_keywords_by_filter[telegram_id]:
            user_keywords_by_filter[telegram_id][keyword] = []
        user_keywords_by_filter[telegram_id][keyword].append(filter_id)
    log(f"DEBUG (build_map): Keywords grouped by Telegram ID: {user_keywords_by_filter}", level="debug")

    for telegram_id, word_limit in user_limits.items():
        if telegram_id not in user_keywords_by_filter or word_limit == 0:
            log(f"DEBUG (build_map): Skipping Telegram ID {telegram_id}: No keywords or zero limit.", level="debug")
            continue

        sorted_keywords_for_user = sorted(user_keywords_by_filter[telegram_id].keys())
        log(f"DEBUG (build_map): Processing Telegram ID {telegram_id} with limit {word_limit}. Total keywords: {len(sorted_keywords_for_user)}. Keywords: {sorted_keywords_for_user}", level="debug")

        words_included_for_user_count = 0 
        
        for keyword_str in sorted_keywords_for_user:
            if words_included_for_user_count < word_limit:
                if keyword_str in user_keywords_by_filter[telegram_id]:
                    for filter_id_for_keyword in user_keywords_by_filter[telegram_id][keyword_str]:
                        if keyword_str not in active_keyword_map:
                            active_keyword_map[keyword_str] = []
                        if filter_id_for_keyword not in active_keyword_map[keyword_str]:
                            active_keyword_map[keyword_str].append(filter_id_for_keyword)
                    
                    words_included_for_user_count += 1
            else:
                if telegram_id not in ADMIN_IDS:
                    if telegram_id not in users_to_notify:
                        log(f"DEBUG (build_map): Keyword '{keyword_str}' for Telegram ID {telegram_id} skipped (limit {word_limit} exceeded). Marking user for notification.", level="debug")
                        users_to_notify[telegram_id] = {
                            'internal_user_id': user_internal_ids_map.get(telegram_id),
                            'word_limit': word_limit
                        }


    log(f"DEBUG (build_map): Final active_keyword_map: {active_keyword_map}", level="debug")
    log(f"DEBUG (build_map): Users marked for notification: {users_to_notify}", level="debug")
    
    return active_keyword_map, users_to_notify 
