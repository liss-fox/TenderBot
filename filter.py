import asyncio, os, json
from datetime import datetime
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from typing import List, Dict, Any, Optional
from db import (
    get_all_filter_keywords_with_filter_ids, 
    get_filter_by_id, 
    get_user_id_by_filter_id, 
    get_all_announcements, 
    save_matches_to_shown_tables_optimized,
    get_filters_regions,
    save_filtered_items_to_shown_tables_batch_optimized,
    get_all_keyword_by_filter_id,
    get_regions_for_filter,
    get_filter_amounts_for_filter
)
from db_mitwork_parcer import (
    get_mitwork_lots_by_announcement_id,
    get_all_mitwork_lots,
    get_all_mitwork_announcements
)
from db_filter import (
    get_filtered_goszakup_announcements,
    get_filtered_mitwork_announcements,
    get_shown_announcements_by_operation_id,
    get_total_count_by_operation_id
)
from keyboards import create_matches_keyboard
from bot_instance import bot
from utils.filter_utils import get_active_filtered_keywords_map
from logger import parsing_log
from config import ENABLE_ANNOUNCEMENTS_SYNC, ITEMS_PER_PAGE

#####################################################

async def save_matches_to_file(user_id: int, filter_id: int, matches: List[Dict]):
    """
    Сохраняет найденные совпадения в JSON-файл для ручной проверки.
    """
    if not matches:
        parsing_log(f"DEBUG: Нет совпадений для сохранения в файл для user_id {user_id}, filter_id {filter_id}.", level="debug")
        return

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"matches_user_{user_id}_filter_{filter_id}_{timestamp}.json"
    filepath = os.path.join("logs", filename) # Или другая папка, например 'matches_output'

    # Убедимся, что папка существует
    os.makedirs(os.path.dirname(filepath), exist_ok=True)

    try:
        # Для удобства чтения, форматируем JSON с отступами
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(matches, f, ensure_ascii=False, indent=4)
        parsing_log(f"INFO: Совпадения сохранены в файл: {filepath}", level="info")
    except Exception as e:
        parsing_log(f"ERROR: Ошибка при сохранении совпадений в файл {filepath}: {e}", level="error")

def filter_by_keywords(new_lots: list) -> list[tuple[dict, int, str]]:
    keyword_map = get_all_filter_keywords_with_filter_ids()
    matched_results = []

    for lot in new_lots:
        text = (lot.get("name_ru", "") + " " + lot.get("description_ru", "")).lower()
        matched_pairs = set()  # (filter_id, keyword)

        for keyword, filter_ids in keyword_map.items():
            if keyword.lower() in text:
                for filter_id in filter_ids:
                    matched_pairs.add((filter_id, keyword))

        for filter_id, keyword in matched_pairs:
            matched_results.append((lot, filter_id, keyword))

    return matched_results


def filter_by_regions(filtered_lots: list[tuple[dict, int, str]]) -> list[tuple[dict, int, str]]:
    filters_regions_map = get_filters_regions()  # {filter_id: [region_codes]}
    result = []

    for lot, filter_id, keyword in filtered_lots:
        lot_region_code = lot.get("region_code", "")
        if not lot_region_code:
            continue  # если у самого лота нет региона — можно не добавлять (или по ситуации)

        filter_region_codes = filters_regions_map.get(filter_id)

        if not filter_region_codes:
            # пользователь не указал ни одного региона — значит, хочет все
            result.append((lot, filter_id, keyword))
            continue

        for filter_region_code in filter_region_codes:
            if lot_region_code.startswith(filter_region_code[:2]):
                result.append((lot, filter_id, keyword))
                break

    return result


async def filter_new_lots(new_lots: list, bot):
    parsing_log(f"[FILTER] Начинаем фильтрацию {len(new_lots)} новых лотов.")

    filtered_by_keywords = filter_by_keywords(new_lots)
    parsing_log(f"[FILTER] После фильтрации по ключевым словам осталось {len(filtered_by_keywords)} записей.")

    filtered_by_region = filter_by_regions(filtered_by_keywords)
    parsing_log(f"[FILTER] После фильтрации по регионам осталось {len(filtered_by_region)} записей.")

    items_to_save_in_batch = []

    for ann, filter_id, keyword in filtered_by_region:
        filter_data = await get_filter_by_id(filter_id) 
        user_id_from_filter = await get_user_id_by_filter_id(filter_id) # Используем асинхронную версию
        
        if not (filter_data and user_id_from_filter):
            parsing_log(f"WARNING: Пропущены объявление {ann.get('id')} из-за отсутствия данных фильтра или пользователя.", level="warning")
            continue

        # Отправляем объявление пользователю
        # Здесь используем user_id_from_filter, полученный из БД
        await send_announcement_to_user(bot, user_id_from_filter, ann, filter_data)
        
        # Добавляем объявление в список для пакетного сохранения
        items_to_save_in_batch.append((
            {"type": "announcement", "announcement_id": ann["id"]}, # item_data для пакетной функции
            filter_id, 
            keyword
        ))
    
    # Вызываем новую функцию для пакетного сохранения всех показанных элементов ОДИН РАЗ после цикла
    await save_filtered_items_to_shown_tables_batch_optimized(items_to_save_in_batch)

    parsing_log("[FILTER] Фильтрация объявлений завершена.")

#####################################################

async def filter_items_by_keywords(items_to_filter: List[Dict], active_and_limited_keyword_map: Dict[str, List[int]]) -> List[Dict]:
    
    parsing_log(f"[FILTER_KEYWORDS] Начинаем фильтрацию {len(items_to_filter)} элементов по ключевым словам.")

    matched_results = []

    for item in items_to_filter:
        text_to_search = item.get("search_text", "")
        if not isinstance(text_to_search, str):
            parsing_log(f"WARNING: Элемент без 'search_text' или 'search_text' не является строкой. Пропускаем: {item.get('item_id_for_shown_table')}", level="warning")
            continue

        text_to_search_lower = text_to_search.lower()
        
        matched_pairs_for_item = set() 

        for keyword_from_map, filter_ids_for_keyword in active_and_limited_keyword_map.items():
            if keyword_from_map in text_to_search_lower:
                for filter_id_match in filter_ids_for_keyword:
                    matched_pairs_for_item.add((filter_id_match, keyword_from_map))

        for filter_id, keyword in matched_pairs_for_item:
            matched_item = item.copy() 
            matched_item["filter_id"] = filter_id
            matched_item["keyword"] = keyword
            matched_results.append(matched_item)

    return matched_results


async def filter_items_by_regions(filtered_items_by_keywords: List[Dict]) -> List[Dict]:
    parsing_log(f"[FILTER_REGIONS] Начинаем фильтрацию {len(filtered_items_by_keywords)} элементов по регионам.")
    
    filters_regions_map = get_filters_regions()  # {filter_id: [region_codes]}
    
    result = []

    for item in filtered_items_by_keywords:
        filter_id = item.get("filter_id")
        item_region_code = item.get("region_code", "")

        if not filter_id:
            parsing_log(f"WARNING: Элемент без 'filter_id' для региональной фильтрации. Пропускаем: {item.get('item_id_for_shown_table')}", level="warning")
            continue
        
        if not item_region_code:
            parsing_log(f"WARNING: Элемент без 'region_code' для региональной фильтрации. Пропускаем: {item.get('item_id_for_shown_table')}", level="warning")
            continue

        filter_region_codes = filters_regions_map.get(filter_id, [])

        # Если для данного filter_id нет указанных регионов, считаем, что регион не важен
        # (фильтр без региональных ограничений), и элемент проходит.
        if not filter_region_codes:
            result.append(item)
            continue

        # Проверяем совпадение региона элемента с регионами в фильтре
        for filter_region_code in filter_region_codes:
            # Сравниваем по началу кода, например, "01000000" (Алматы) совпадет с "01"
            if item_region_code.startswith(filter_region_code[:2]):
                result.append(item)
                break # Если найдено совпадение по одному региону, нет смысла проверять дальше для этого элемента

    return result


async def filter_items_by_price(items: List[Dict]) -> List[Dict]:
    filtered_by_price = []
    
    for item in items:
        filter_id = item.get("filter_id")
        source = item.get("source")
        
        if not filter_id or not source:
            continue
            
        price_limits = await get_filter_amounts_for_filter(filter_id)
        if not price_limits:
            filtered_by_price.append(item)
            continue
            
        min_amount = price_limits.get("min_amount")
        max_amount = price_limits.get("max_amount")
        
        def is_sum_match(checked_sum_str):
            if not checked_sum_str:
                return False
            try:
                checked_sum = float(checked_sum_str)
                if min_amount is not None and checked_sum < min_amount:
                    return False
                if max_amount is not None and checked_sum > max_amount:
                    return False
                return True
            except (ValueError, TypeError):
                return False

        match_found = False
        
        # Проверяем по лоту (если это Mitwork)
        if source == "mitwork":
            lot_sum = item["original_data"]["lot"].get("lot_sum")
            if is_sum_match(lot_sum):
                match_found = True
        
        # Если по лоту не подошло, или это Goszakup, проверяем общую сумму
        if not match_found:
            if source == "goszakup":
                announcement_sum = item["original_data"].get("total_sum")
                if is_sum_match(announcement_sum):
                    match_found = True
            elif source == "mitwork":
                announcement_sum = item["original_data"]["announcement"].get("total_sum")
                if is_sum_match(announcement_sum):
                    match_found = True

        if match_found:
            filtered_by_price.append(item)
        
    return filtered_by_price

async def send_announcement_to_user(bot, user_id, announcement, filter_data):
    source = announcement.get("source", "unknown") 
    announcement_id_for_callbacks = announcement.get('id')
    link = ""
    spec_callback_data = ""
    favorite_callback_data = ""
    
    # --- Добавляем поле "Источник" ---
    source_display_name = {
        "goszakup": "Госзакупки",
        "mitwork": "Mitwork",
        "unknown": "Неизвестно"
    }.get(source, "Неизвестно")

    msg_text = (
        f"🔔 *Новое объявление по фильтру:* _{filter_data['name']}_\n\n"
        f"🌐 *Источник:* {source_display_name}\n" 
        f"📌 *Название:*\n{announcement.get('name_ru', '—')}\n\n"
        f"📅 *Подача заявок:*\nс `{announcement.get('start_date', '—')}` до `{announcement.get('end_date', '—')}`\n"
        f"💰 *Сумма:* `{announcement.get('total_sum', '—')} ₸`\n"
    )

    if source == "goszakup":
        number = announcement.get("number_anno", "").split("-")[0]
        link = f"https://goszakup.gov.kz/ru/announce/index/{number}"
        spec_callback_data = f"get_spec:{announcement_id_for_callbacks}"
        favorite_callback_data = f"add_favorite:announcement:{announcement_id_for_callbacks}"
        
        region_name = announcement.get("region_name", "неизвестно")
        signs = announcement.get("signs", "нет данных")
        supplier    = announcement.get("supplier", "").strip()

        msg_text += (
            f"🌍 *Регион:* {region_name}\n"
            f"🆔 *ID:* `{announcement_id_for_callbacks}`\n"
            f"🏷 *Признаки:* {signs}"
            f"👤 *Поставщик:* {supplier if supplier else '—'}\n"
        )

    elif source == "mitwork":
        # Используем announcement_id_for_callbacks, так как предполагаем, что это внешний Mitwork ID
        link = f"https://eep.mitwork.kz/ru/publics/buy/{announcement_id_for_callbacks}"
        spec_callback_data = f"get_spec_mitwork:{announcement_id_for_callbacks}"
        favorite_callback_data = f"add_favorite:announcement:{announcement_id_for_callbacks}"

        msg_text += f"🆔 *ID объявления:* `{announcement_id_for_callbacks}`\n"
        
        # Получаем лоты по внешнему ID объявления Mitwork
        mitwork_lots = await get_mitwork_lots_by_announcement_id(announcement_id_for_callbacks)
        
        if mitwork_lots:
            msg_text += "\n---\n*Детали лотов:*\n"
            
            # Определяем, сколько лотов будем показывать
            display_limit = 3
            lots_to_display = mitwork_lots[:display_limit]
            
            for i, lot in enumerate(lots_to_display):
                msg_text += (
                f"\n✨ **Лот {i+1}**\n"
                f"  📄 **Предмет:** {lot.get('name_ru', '—')}\n"
                f"  💰 **Сумма:** `{lot.get('lot_sum', '—')} ₸`\n"
                f"  🌍 **Регион:** {lot.get('region_name', '—')}\n"
            )
            
            # Если лотов больше, чем лимит, добавляем сообщение о просмотре остальных на сайте
            if len(mitwork_lots) > display_limit:
                msg_text += f"_...и еще {len(mitwork_lots) - display_limit} лот(-а/-ов). Полный список на сайте._\n"
        else:
            msg_text += "\n---\n_Лоты для этого объявления не найдены._\n"

    else:
        parsing_log(f"WARNING: Неизвестный источник объявления: {source} для ID {announcement_id_for_callbacks}", level="warning")
        link = "https://example.com/unknown" # Заглушка
        spec_callback_data = f"get_spec_unknown:{announcement_id_for_callbacks}"
        favorite_callback_data = f"add_favorite:announcement_unknown:{announcement_id_for_callbacks}"
        
        region_name = announcement.get("region_name", "неизвестно")
        signs = announcement.get("signs", "нет данных")
        msg_text += (
            f"🌍 *Регион:* {region_name}\n"
            f"🆔 *ID:* `{announcement_id_for_callbacks}`\n"
            f"🏷 *Признаки:* {signs}"
        )

    buttons = InlineKeyboardMarkup(inline_keyboard=[
    [
        InlineKeyboardButton(text="📄 Спецификация", callback_data=spec_callback_data),
        InlineKeyboardButton(text="⭐ В избранное", callback_data=favorite_callback_data)
    ],
    [
        InlineKeyboardButton(text="🔗 Перейти на сайт", url=link)
    ]
    ])

    try:
        await bot.send_message(chat_id=user_id, text=msg_text, parse_mode="Markdown", reply_markup=buttons)
        parsing_log(f"[FILTER] Объявление ID {announcement_id_for_callbacks} (Источник: {source}) отправлено пользователю {user_id} по фильтру {filter_data['id']}")
    except Exception as e:
        parsing_log(f"Не удалось отправить объявление пользователю {user_id}: {e}", level="error")


async def filter_new_announcements_goszakup(new_announcements: List[Dict], bot):
    if not new_announcements:
        parsing_log("[GOSZAKUP_FILTER] Нет новых объявлений Goszakup для фильтрации.")
        return

    parsing_log(f"[GOSZAKUP_FILTER] Начинаем фильтрацию {len(new_announcements)} новых объявлений Goszakup.")

    active_and_limited_keyword_map = await get_active_filtered_keywords_map(bot)
    if not active_and_limited_keyword_map:
        parsing_log("[GOSZAKUP_FILTER] Нет активных ключевых слов для фильтрации. Пропускаем Goszakup.", level="info")
        return

    # 2. Преобразуем объявления Goszakup в унифицированный формат item_for_filter
    items_for_keyword_filter: List[Dict] = []
    for ann in new_announcements:
        # Формируем search_text для Goszakup
        search_text_goszakup = (
            ann.get("name_ru", "") + " " + ann.get("description_ru", "")
        ).lower()

        # Формируем унифицированный item_for_filter для Goszakup
        item_for_keyword_filter = {
            "source": "goszakup",
            "type": "announcement",
            "original_data": ann, # Сохраняем полное оригинальное объявление
            "search_text": search_text_goszakup,
            "region_code": ann.get("region_code", ""), # Регион берем из объявления
            "item_id_for_shown_table": ann.get("id"), # ID объявления для таблицы показанных
        }
        items_for_keyword_filter.append(item_for_keyword_filter)

    # 3. Фильтруем по ключевым словам
    filtered_by_keywords = await filter_items_by_keywords(items_for_keyword_filter, active_and_limited_keyword_map)
    parsing_log(f"[GOSZAKUP_FILTER] После фильтрации по ключевым словам осталось {len(filtered_by_keywords)} записей.")

    # 4. Фильтруем по цене
    filtered_by_price = await filter_items_by_price(filtered_by_keywords)
    parsing_log(f"[GOSZAKUP_FILTER] После фильтрации по цене осталось {len(filtered_by_price)} записей.")

    # 5. Фильтруем по регионам
    filtered_by_region = await filter_items_by_regions(filtered_by_price)
    parsing_log(f"[GOSZAKUP_FILTER] После фильтрации по регионам осталось {len(filtered_by_region)} записей.")
    
    items_to_save_in_batch = []
    
    # 6. Отправляем отфильтрованные элементы и готовим для сохранения в shown_announcements
    for item in filtered_by_region:
        # Получаем данные из унифицированного item_for_filter
        ann = item["original_data"]
        filter_id = item["filter_id"]
        keyword = item["keyword"]
        item_id_for_shown_table = item["item_id_for_shown_table"] # Это ID объявления Goszakup

        # Получаем данные фильтра и user_id (эти функции универсальны)
        filter_data = await get_filter_by_id(filter_id) 
        user_id_from_filter = await get_user_id_by_filter_id(filter_id)
        
        if not (filter_data and user_id_from_filter):
            parsing_log(f"WARNING: Пропущен Goszakup-элемент {item_id_for_shown_table} из-за отсутствия данных фильтра или пользователя.", level="warning")
            continue

        # Отправляем объявление пользователю (этот пункт пока оставляем заглушкой, как договорились)
        await send_announcement_to_user(bot, user_id_from_filter, ann, filter_data)
        parsing_log(f"DEBUG: Goszakup-элемент {item_id_for_shown_table} готов к отправке пользователю {user_id_from_filter} по фильтру {filter_id} (ключ: '{keyword}')")

        items_to_save_in_batch.append((
            {"type": item["type"], "announcement_id": item_id_for_shown_table}, # item_data для пакетной функции
            filter_id, 
            keyword
        ))
    
    # Сохраняем показанные элементы в базу данных
    if items_to_save_in_batch:
        inserted_count = await save_filtered_items_to_shown_tables_batch_optimized(items_to_save_in_batch)
        parsing_log(f"[GOSZAKUP_FILTER] Сохранено {inserted_count} Goszakup-элементов в таблицы показанных.")
    else:
        parsing_log("[GOSZAKUP_FILTER] Нет Goszakup-элементов для сохранения в таблицы показанных.")

    parsing_log("[GOSZAKUP_FILTER] Фильтрация объявлений Goszakup завершена.")




async def filter_new_items_mitwork(new_announcements: List[Dict], new_lots: List[Dict], bot):
    if not new_announcements and not new_lots:
        parsing_log("[MITWORK_FILTER] Нет новых объявлений или лотов Mitwork для фильтрации.")
        return

    parsing_log(f"[MITWORK_FILTER] Начинаем фильтрацию новых объявлений и лотов Mitwork. "
        f"Объявлений: {len(new_announcements)}, Лотов: {len(new_lots)}.")
    
    announcements_map = {ann.get("id"): ann for ann in new_announcements}

    # 1. Получаем общую карту ключевых слов и отправляем уведомления
    active_and_limited_keyword_map = await get_active_filtered_keywords_map(bot)
    if not active_and_limited_keyword_map:
        parsing_log("[MITWORK_FILTER] Нет активных ключевых слов для фильтрации. Пропускаем Mitwork.", level="info")
        return

    # 2. Преобразуем лоты Mitwork в унифицированный формат item_for_filter
    items_for_keyword_filter: List[Dict] = []
    for lot in new_lots:
        announcement_id = lot.get("announcement_id")
        parent_announcement = announcements_map.get(announcement_id)

        if not parent_announcement:
            parsing_log(f"WARNING: Лот {lot.get('lot_id')} не имеет соответствующего родительского объявления. Пропускаем.", level="warning")
            continue

        search_text_mitwork = (
            parent_announcement.get("name_ru", "") + " " + lot.get("name_ru", "")
        ).lower()

        item_for_keyword_filter = {
            "source": "mitwork",
            "type": "lot",
            "original_data": {
                "announcement": parent_announcement,
                "lot": lot
            },
            "search_text": search_text_mitwork,
            "region_code": lot.get("region_code", ""),
            "item_id_for_shown_table": lot.get("lot_id"),
        }
        items_for_keyword_filter.append(item_for_keyword_filter)

    # 3. Фильтруем по ключевым словам, используя унифицированную функцию
    filtered_by_keywords = await filter_items_by_keywords(items_for_keyword_filter, active_and_limited_keyword_map)
    parsing_log(f"[MITWORK_FILTER] После фильтрации по ключевым словам осталось {len(filtered_by_keywords)} записей.")

    # 4. Фильтруем по регионам, используя унифицированную функцию
    filtered_by_region = await filter_items_by_regions(filtered_by_keywords)
    parsing_log(f"[MITWORK_FILTER] После фильтрации по регионам осталось {len(filtered_by_region)} записей.")
    
    # 5. Фильтруем по цене, используя унифицированную функцию
    filtered_by_price = await filter_items_by_price(filtered_by_region)
    parsing_log(f"[MITWORK_FILTER] После фильтрации по цене осталось {len(filtered_by_price)} записей.")
    
    items_to_save_in_batch = []
    
    # 6. Отправляем отфильтрованные элементы и готовим для сохранения в shown_announcements
    for item in filtered_by_price:
        original_ann = item["original_data"]["announcement"]
        original_lot = item["original_data"]["lot"]
        filter_id = item["filter_id"]
        keyword = item["keyword"]
        item_id_for_shown_table = item["item_id_for_shown_table"] # Это ID лота Mitwork

        filter_data = await get_filter_by_id(filter_id) 
        user_id_from_filter = await get_user_id_by_filter_id(filter_id)
        
        if not (filter_data and user_id_from_filter):
            parsing_log(f"WARNING: Пропущен Mitwork-элемент {item_id_for_shown_table} из-за отсутствия данных фильтра или пользователя.", level="warning")
            continue

        await send_announcement_to_user(bot, user_id_from_filter, original_ann, filter_data)
        
        if item["type"] == "lot":
            items_to_save_in_batch.append((
                {"type": "lot", "lot_id": item_id_for_shown_table},
                filter_id, 
                keyword
            ))
        elif item["type"] == "announcement":
            items_to_save_in_batch.append((
                {"type": "announcement", "announcement_id": item_id_for_shown_table},
                filter_id, 
                keyword
            ))
        else:
            parsing_log(f"WARNING: Неизвестный тип элемента '{item['type']}' для сохранения в показанные. Пропускаем.", level="warning")
            continue
    
    if items_to_save_in_batch:
        inserted_count = await save_filtered_items_to_shown_tables_batch_optimized(items_to_save_in_batch)
        parsing_log(f"[MITWORK_FILTER] Сохранено {inserted_count} Mitwork-элементов (лотов) в таблицы показанных.")
    else:
        parsing_log("[MITWORK_FILTER] Нет Mitwork-элементов (лотов) для сохранения в таблицы показанных.")

    parsing_log("[MITWORK_FILTER] Фильтрация Mitwork завершена.")


#####################################################

async def find_and_show_initial_matches(bot, user_id: int, filter_id: int):
    parsing_log(f"Запускаю find_and_show_initial_matches для user_id: {user_id}, filter_id: {filter_id}", level="info")

    keywords_for_filter = await get_all_keyword_by_filter_id(filter_id)
    if not keywords_for_filter:
        await bot.send_message(user_id, "❗ В фильтре отсутствуют ключевые слова.")
        return
    keywords_lower_for_filter = [kw.lower() for kw in keywords_for_filter]

    regions_for_filter = await get_regions_for_filter(filter_id)
    
    price_limits = await get_filter_amounts_for_filter(filter_id)
    
    # Проверка на NoneType
    if price_limits:
        min_amount = price_limits.get("min_amount")
        max_amount = price_limits.get("max_amount")
    else:
        # Если ограничений нет, устанавливаем значения None
        min_amount = None
        max_amount = None

    progress_message = await bot.send_message(user_id, "🔍 Начинаю поиск совпадений. Это может занять некоторое время...")
    progress_message_id = progress_message.message_id

    async def _update_progress_status(stage_text: str, icon: str = "🔄"):
        try:
            await bot.edit_message_text(
                chat_id=user_id,
                message_id=progress_message_id,
                text=f"{icon} {stage_text}"
            )
        except Exception as e:
            parsing_log(f"WARNING: Не удалось обновить сообщение о прогрессе для user {user_id}, msg_id {progress_message_id}: {e}", level="warning")

    await _update_progress_status("Загрузка и фильтрация объявлений из базы...")

    all_goszakup_announcements = await get_filtered_goszakup_announcements(
        keywords=keywords_lower_for_filter,
        regions=regions_for_filter,
        min_amount=min_amount,
        max_amount=max_amount
    )
    if not all_goszakup_announcements:
        parsing_log(f"DEBUG: Goszakup вернул пустой список. Проверяем переменные. regions: {regions_for_filter}, keywords: {keywords_lower_for_filter}", level="debug")

    parsing_log(f"DEBUG: Найдено {len(all_goszakup_announcements)} объявлений Goszakup.", level="debug")


    all_mitwork_announcements = await get_filtered_mitwork_announcements(
        keywords=keywords_lower_for_filter,
        regions=regions_for_filter,
        min_amount=min_amount,
        max_amount=max_amount
    )
    parsing_log(f"DEBUG: Найдено {len(all_mitwork_announcements)} объявлений Mitwork.", level="debug")

    final_filtered_items = []
    
    keyword_placeholder = "-"

    for item in all_goszakup_announcements:
        final_filtered_items.append({
            "source": item.get("source"),
            "type": "announcement",
            "original_data": item,
            "search_text": item.get("name_ru", ""),
            "region_code": item.get("region_code", ""),
            "item_id_for_shown_table": item.get("announcement_id"),
            "filter_id": filter_id, 
            "keyword": keyword_placeholder
        })

    for item in all_mitwork_announcements:
        final_filtered_items.append({
            "source": item.get("source"),
            "type": "announcement",
            "original_data": item,
            "search_text": item.get("name_ru", ""),
            "region_code": item.get("region_code", ""),
            "item_id_for_shown_table": item.get("announcement_id"),
            "filter_id": filter_id, 
            "keyword": keyword_placeholder
        })

    parsing_log(f"[INITIAL_MATCH] После фильтрации для filter {filter_id} осталось {len(final_filtered_items)} записей.")

    operation_id = int(datetime.now().timestamp())
    
    # Добавляем operation_id в каждый элемент списка перед сохранением
    for item in final_filtered_items:
        item["operation_id"] = operation_id

    await save_matches_to_shown_tables_optimized(user_id, filter_id, final_filtered_items, operation_id)

    await show_initial_matches(bot, user_id, operation_id)


async def show_initial_matches(bot, user_id: int, operation_id: int):
    items_for_first_page = await get_shown_announcements_by_operation_id(operation_id, page=1, items_per_page=ITEMS_PER_PAGE)
    total_count = await get_total_count_by_operation_id(operation_id)
    
    if total_count == 0:
        await bot.send_message(user_id, "❌ Поиск завершен. Совпадений не найдено.")
        return

    final_text = f"✅ Поиск завершен! Найдено совпадений: {total_count}"
    
    keyboard = await create_matches_keyboard(
        items=items_for_first_page,
        operation_id=operation_id,
        total_count=total_count,
        page=1
    )
    
    await bot.send_message(user_id, final_text, reply_markup=keyboard)