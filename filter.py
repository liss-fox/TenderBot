import asyncio, os, json
from datetime import datetime
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from typing import List, Dict, Any, Optional
from db import (
    get_all_filter_keywords_with_filter_ids, 
    get_filter_by_id, 
    get_user_id_by_filter_id, 
    add_shown_lot,
    add_shown_announcement,  
    get_all_announcements, 
    save_matches_to_shown_tables, 
    get_lot_regions,
    get_filters_regions, 
    get_all_raw_filter_keywords_with_user_ids,
    save_filtered_items_to_shown_tables_batch,
    get_all_keyword_by_filter_id,
    get_regions_for_filter
)
from db_subscriptions import (
    get_all_active_subscriptions_with_limits
)
from db_mitwork_parcer import (
    get_mitwork_lots_by_announcement_id,
    get_all_mitwork_lots,
    get_all_mitwork_announcements
)
from notifications import send_keyword_limit_exceeded_notification
from bot_instance import bot
from utils.filter_utils import get_active_filtered_keywords_map
from keyboards import get_matches_keyboard
from logger import parsing_log
from config import ENABLE_ANNOUNCEMENTS_SYNC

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


async def send_lot_to_user(bot, user_id, lot, filter_data):
    msg_text = (
        f"🔔 <b>Новый лот!</b>\n"
        f"📦 <b>Лот по совпадению с фильтром:</b> <b>{filter_data['name']}</b>\n\n"
        f"📌 <b>Название:</b> {lot.get('name_ru')}\n"
        f"📝 <b>Описание:</b> {lot.get('description_ru')}\n"
        f"📦 <b>Количество:</b> {lot.get('count')}\n"
        f"💰 <b>Сумма:</b> {lot.get('amount')} тг\n"
        f"🏢 <b>Заказчик:</b> {lot.get('customer_name_ru')}\n"
        f"🆔 <b>ID:</b> {lot.get('trd_buy_number_anno')}\n"
        f"⚠️ <b>Признаки:</b> {lot.get('signs', 'нет данных')}"
    )

    trd_buy_number_anno = lot.get("trd_buy_number_anno", "").split("-")[0]
    link = f"https://goszakup.gov.kz/ru/announce/index/{trd_buy_number_anno}"

    buttons = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔗 Перейти на сайт", url=link),
            InlineKeyboardButton(text="⭐ В избранное", callback_data=f"add_favorite:lot:{lot.get('id')}")
        ]
    ])


    try:
        await bot.send_message(chat_id=user_id, text=msg_text, parse_mode="HTML", reply_markup=buttons)
        parsing_log(f"[FILTER] Лот ID {lot['id']} отправлен пользователю {user_id} по фильтру {filter_data['id']}")
    except Exception as e:
        parsing_log(f"Не удалось отправить лот пользователю {user_id}: {e}", level="error")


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
    await save_filtered_items_to_shown_tables_batch(items_to_save_in_batch)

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
        f"🔔 <b>Новое объявление по фильтру:</b> <i>{filter_data['name']}</i>\n\n"
        f"🌐 <b>Источник:</b> {source_display_name}\n" 
        f"📌 <b>Название:</b>\n{announcement.get('name_ru', '—')}\n\n"
        f"📅 <b>Подача заявок:</b>\nс <code>{announcement.get('start_date', '—')}</code> до <code>{announcement.get('end_date', '—')}</code>\n"
        f"💰 <b>Сумма:</b> <code>{announcement.get('total_sum', '—')} ₸</code>\n"
    )

    if source == "goszakup":
        number = announcement.get("number_anno", "").split("-")[0]
        link = f"https://goszakup.gov.kz/ru/announce/index/{number}"
        spec_callback_data = f"get_spec:{announcement_id_for_callbacks}"
        favorite_callback_data = f"add_favorite:announcement:{announcement_id_for_callbacks}"
        
        region_name = announcement.get("region_name", "неизвестно")
        signs = announcement.get("signs", "нет данных")
        msg_text += (
            f"🌍 <b>Регион:</b> {region_name}\n"
            f"🆔 <b>ID:</b> <code>{announcement_id_for_callbacks}</code>\n"
            f"🏷 <b>Признаки:</b> {signs}"
        )

    elif source == "mitwork":
        # Используем announcement_id_for_callbacks, так как предполагаем, что это внешний Mitwork ID
        link = f"https://eep.mitwork.kz/ru/publics/buy/{announcement_id_for_callbacks}"
        spec_callback_data = f"get_spec_mitwork:{announcement_id_for_callbacks}"
        favorite_callback_data = f"add_favorite:announcement:{announcement_id_for_callbacks}"

        msg_text += f"🆔 <b>ID объявления:</b> <code>{announcement_id_for_callbacks}</code>\n"
        
        # Получаем лоты по внешнему ID объявления Mitwork
        mitwork_lots = await get_mitwork_lots_by_announcement_id(announcement_id_for_callbacks)
        
        if mitwork_lots:
            msg_text += "\n---\n<b>Детали лотов:</b>\n"
            
            # Определяем, сколько лотов будем показывать
            display_limit = 3
            lots_to_display = mitwork_lots[:display_limit]
            
            for i, lot in enumerate(lots_to_display):
                msg_text += (
                f"\n✨ <b>Лот {i+1}</b>\n" # Добавляем звездочку для визуального выделения
                f"  📄 **Предмет:** {lot.get('name_ru', '—')}\n" # Явное указание "Предмет"
                f"  💰 **Сумма:** <code>{lot.get('lot_sum', '—')} ₸</code>\n"
                f"  🌍 **Регион:** {lot.get('region_name', '—')}\n"
            )
            
            # Если лотов больше, чем лимит, добавляем сообщение о просмотре остальных на сайте
            if len(mitwork_lots) > display_limit:
                msg_text += f"<i>...и еще {len(mitwork_lots) - display_limit} лот(-а/-ов). Полный список на сайте.</i>\n"
        else:
            msg_text += "\n---\n<i>Лоты для этого объявления не найдены.</i>\n"

    else:
        parsing_log(f"WARNING: Неизвестный источник объявления: {source} для ID {announcement_id_for_callbacks}", level="warning")
        link = "https://example.com/unknown" # Заглушка
        spec_callback_data = f"get_spec_unknown:{announcement_id_for_callbacks}"
        favorite_callback_data = f"add_favorite:announcement_unknown:{announcement_id_for_callbacks}"
        
        region_name = announcement.get("region_name", "неизвестно")
        signs = announcement.get("signs", "нет данных")
        msg_text += (
            f"🌍 <b>Регион:</b> {region_name}\n"
            f"🆔 <b>ID:</b> <code>{announcement_id_for_callbacks}</code>\n"
            f"🏷 <b>Признаки:</b> {signs}"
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
        await bot.send_message(chat_id=user_id, text=msg_text, parse_mode="HTML", reply_markup=buttons)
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

    # 4. Фильтруем по регионам
    filtered_by_region = await filter_items_by_regions(filtered_by_keywords)
    parsing_log(f"[GOSZAKUP_FILTER] После фильтрации по регионам осталось {len(filtered_by_region)} записей.")
    
    items_to_save_in_batch = []
    
    # 5. Отправляем отфильтрованные элементы и готовим для сохранения в shown_announcements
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
        await save_filtered_items_to_shown_tables_batch(items_to_save_in_batch)
        parsing_log(f"[GOSZAKUP_FILTER] Сохранено {len(items_to_save_in_batch)} Goszakup-элементов в таблицы показанных.")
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

        # Формируем search_text для Mitwork (название объявления + название лота)
        search_text_mitwork = (
            parent_announcement.get("name_ru", "") + " " + lot.get("name_ru", "")
        ).lower()

        # Формируем унифицированный item_for_filter для Mitwork (единица - лот)
        item_for_keyword_filter = {
            "source": "mitwork",
            "type": "lot", # Тип "лот", так как фильтрация идет по лоту
            "original_data": { # Сохраняем и родительское объявление, и сам лот
                "announcement": parent_announcement,
                "lot": lot
            },
            "search_text": search_text_mitwork,
            "region_code": lot.get("region_code", ""), # Регион берем из лота
            "item_id_for_shown_table": lot.get("lot_id"), # ID лота для таблицы показанных
        }
        items_for_keyword_filter.append(item_for_keyword_filter)

    # 3. Фильтруем по ключевым словам, используя унифицированную функцию
    filtered_by_keywords = await filter_items_by_keywords(
        items_for_keyword_filter, 
        active_and_limited_keyword_map
    )
    parsing_log(f"[MITWORK_FILTER] После фильтрации по ключевым словам осталось {len(filtered_by_keywords)} записей.")

    # 4. Фильтруем по регионам, используя унифицированную функцию
    filtered_by_region = await filter_items_by_regions(filtered_by_keywords)
    parsing_log(f"[MITWORK_FILTER] После фильтрации по регионам осталось {len(filtered_by_region)} записей.")
    
    items_to_save_in_batch = []
    
    # 5. Отправляем отфильтрованные элементы и готовим для сохранения в shown_announcements
    for item in filtered_by_region:
        # Получаем данные из унифицированного item_for_filter
        original_ann = item["original_data"]["announcement"] # Оригинальное объявление
        original_lot = item["original_data"]["lot"] # Оригинальный лот
        filter_id = item["filter_id"]
        keyword = item["keyword"]
        item_id_for_shown_table = item["item_id_for_shown_table"] # Это ID лота Mitwork

        # Получаем данные фильтра и user_id (эти функции универсальны)
        filter_data = await get_filter_by_id(filter_id) 
        user_id_from_filter = await get_user_id_by_filter_id(filter_id)
        
        if not (filter_data and user_id_from_filter):
            parsing_log(f"WARNING: Пропущен Mitwork-элемент {item_id_for_shown_table} из-за отсутствия данных фильтра или пользователя.", level="warning")
            continue

        # Отправляем лот пользователю (этот пункт пока оставляем заглушкой, как договорились)
        # Здесь send_announcement_to_user должна уметь обрабатывать данные лота
        await send_announcement_to_user(bot, user_id_from_filter, original_ann, filter_data)
        

        if item["type"] == "lot":
            items_to_save_in_batch.append((
                {"type": "lot", "lot_id": item_id_for_shown_table}, # ИСправлено: ключ lot_id
                filter_id, 
                keyword
            ))
        elif item["type"] == "announcement":
            items_to_save_in_batch.append((
                {"type": "announcement", "announcement_id": item_id_for_shown_table},
                filter_id, 
                keyword
            ))
        # Можно добавить else для логирования неизвестных типов, если это возможно
        else:
            parsing_log(f"WARNING: Неизвестный тип элемента '{item['type']}' для сохранения в показанные. Пропускаем.", level="warning")
            continue
    
    # Сохраняем показанные элементы в базу данных
    if items_to_save_in_batch:
        await save_filtered_items_to_shown_tables_batch(items_to_save_in_batch)
        parsing_log(f"[MITWORK_FILTER] Сохранено {len(items_to_save_in_batch)} Mitwork-элементов (лотов) в таблицы показанных.")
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

    regions_for_filter = await get_regions_for_filter(filter_id) # [region_codes]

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

    await _update_progress_status("Загрузка объявлений и лотов из базы...")

    all_announcements = []
    all_mitwork_lots = []
    all_mitwork_announcements_map = {} # Для быстрого доступа к родительским объявлениям Mitwork

    if ENABLE_ANNOUNCEMENTS_SYNC:
        all_announcements = await get_all_announcements()
        all_mitwork_lots = await get_all_mitwork_lots()
        all_mitwork_announcements_raw = await get_all_mitwork_announcements()
        all_mitwork_announcements_map = {str(ann.get("announcement_id")): ann for ann in all_mitwork_announcements_raw if ann.get("announcement_id") is not None}


    await _update_progress_status("Обработка данных (это может занять некоторое время)...")

    current_filter_keyword_map: Dict[str, List[int]] = {kw: [filter_id] for kw in keywords_lower_for_filter}

    current_filter_regions_map: Dict[int, List[str]] = {filter_id: regions_for_filter}

    items_for_filter_processing: List[Dict] = []

    # 1. Подготовка Goszakup объявлений в унифицированный формат
    for ann in all_announcements:
        search_text_goszakup = (ann.get("name_ru", "") + " " + ann.get("description_ru", "")).lower()
        items_for_filter_processing.append({
            "source": "goszakup",
            "type": "announcement",
            "original_data": ann,
            "search_text": search_text_goszakup,
            "region_code": ann.get("region_code", ""),
            "item_id_for_shown_table": ann.get("announcement_id"),
            "filter_id": filter_id, 
            "keyword": "" 
        })
    
    # 2. Подготовка Mitwork лотов в унифицированный формат
    parsing_log(f"DEBUG: Начинаем обработку {len(all_mitwork_lots)} лотов Mitwork.", level="debug")
    for lot in all_mitwork_lots:
        lot_announcement_id = str(lot.get("announcement_id")) # Убедимся, что ID лота тоже строка
        parent_announcement = all_mitwork_announcements_map.get(lot_announcement_id)
        
        if not parent_announcement:
            parsing_log(f"WARNING: Лот {lot.get('lot_id', 'Неизвестный ID лота')} не имеет родительского объявления Mitwork. Пропускаем.", level="warning")
            continue

        search_text_mitwork = (
            parent_announcement.get("name_ru", "") + " " + lot.get("name_ru", "")
        ).lower()

        items_for_filter_processing.append({
            "source": "mitwork",
            "type": "lot",
            "original_data": {
                "announcement": parent_announcement,
                "lot": lot
            },
            "search_text": search_text_mitwork,
            "region_code": lot.get("region_code", ""),
            "item_id_for_shown_table": lot.get("lot_id"),
            "filter_id": filter_id,
            "keyword": ""
        })

    matched_by_keywords = await filter_items_by_keywords(items_for_filter_processing, current_filter_keyword_map)
    parsing_log(f"[INITIAL_MATCH] После фильтрации по ключевым словам для filter {filter_id} осталось {len(matched_by_keywords)} записей.")

    final_filtered_items = []
    seen_mitwork_announcement_ids = set() 

    if current_filter_regions_map.get(filter_id): # Если для данного filter_id есть регионы
         for item in matched_by_keywords:
            if item.get("filter_id") == filter_id:
                item_region_code = item.get("region_code", "")
                filter_region_codes = current_filter_regions_map.get(filter_id, [])
                
                should_add_item = False
                if not filter_region_codes:
                    should_add_item = True
                else:
                    for filter_reg_code in filter_region_codes:
                        if item_region_code.startswith(filter_reg_code[:2]):
                            should_add_item = True
                            break

                if should_add_item:
                    if item["type"] == "announcement": # Это объявление Госзакупок
                        final_filtered_items.append(item)
                    elif item["type"] == "lot": # Это Mitwork лот
                        parent_announcement = item["original_data"]["announcement"] # Получаем головное объявление
                        
                        # Добавляем только если это объявление Mitwork ещё не было добавлено
                        if parent_announcement["announcement_id"] not in seen_mitwork_announcement_ids:
                            # Создаем новую запись для родительского объявления
                            # Важно: тут нужно сохранить родительский announcement_id и source 'mitwork'
                            final_filtered_items.append({
                                "source": "mitwork",
                                "type": "announcement", # Теперь это тоже "announcement"
                                "original_data": parent_announcement, # Сохраняем данные родительского объявления
                                "search_text": parent_announcement.get("name_ru", "").lower(), # Поисковый текст для объявления
                                "region_code": parent_announcement.get("region_code", ""), # Регион из объявления
                                "item_id_for_shown_table": parent_announcement.get("announcement_id"), # ID родительского объявления Mitwork
                                "filter_id": filter_id,
                                "keyword": item["keyword"] # Ключевое слово, по которому совпало
                            })
                            seen_mitwork_announcement_ids.add(parent_announcement["announcement_id"])
    else: # Если регионов нет, мы попадаем сюда.
        seen_mitwork_announcement_ids = set() 
        for item in matched_by_keywords:
            if item["type"] == "announcement":
                final_filtered_items.append(item)
            elif item["type"] == "lot":
                parent_announcement = item["original_data"]["announcement"]
                if parent_announcement["announcement_id"] not in seen_mitwork_announcement_ids:
                    final_filtered_items.append({
                        "source": "mitwork",
                        "type": "announcement",
                        "original_data": parent_announcement,
                        "search_text": parent_announcement.get("name_ru", "").lower(),
                        "region_code": parent_announcement.get("region_code", ""),
                        "item_id_for_shown_table": parent_announcement.get("announcement_id"),
                        "filter_id": filter_id,
                        "keyword": item["keyword"]
                    })
                    seen_mitwork_announcement_ids.add(parent_announcement["announcement_id"])


    parsing_log(f"[INITIAL_MATCH] После фильтрации по регионам для filter {filter_id} осталось {len(final_filtered_items)} записей.")

    await save_matches_to_shown_tables(user_id, filter_id, final_filtered_items)

    if final_filtered_items:
        final_text = f"✅ Поиск завершен! Найдено совпадений: {len(final_filtered_items)}"
        keyboard = await get_matches_keyboard(user_id=user_id, filter_id=filter_id, page=1)
        try:
            await bot.edit_message_text(
                chat_id=user_id,
                message_id=progress_message_id,
                text=final_text
            )
            await bot.send_message(user_id, "Используйте кнопки ниже для просмотра:", reply_markup=keyboard)
        except Exception as e:
            parsing_log(f"WARNING: Не удалось отредактировать финальное сообщение о прогрессе (есть совпадения): {e}", level="warning")
            await bot.send_message(user_id, final_text, reply_markup=keyboard)
    else:
        final_text = "❌ Поиск завершен. Совпадений не найдено."
        try:
            await bot.edit_message_text(
                chat_id=user_id,
                message_id=progress_message_id,
                text=final_text
            )
        except Exception as e:
            parsing_log(f"WARNING: Не удалось отредактировать финальное сообщение о прогрессе (нет совпадений): {e}", level="warning")
            await bot.send_message(user_id, final_text)

