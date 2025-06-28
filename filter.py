from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from db import (
    get_all_filter_keywords_with_filter_ids, 
    get_filter_by_id, 
    get_user_id_by_filter_id, 
    add_shown_lot,
    add_shown_announcement, 
    get_all_lots, 
    get_all_announcements, 
    save_matches_to_shown_tables, 
    get_lot_regions,
    get_filters_regions, get_all_raw_filter_keywords_with_user_ids
)
from db_subscriptions import (
    get_all_active_subscriptions_with_limits
)
from notifications import send_keyword_limit_exceeded_notification
from bot_instance import bot
from utils.filter_utils import build_active_and_limited_keywords_map
from keyboards import get_matches_keyboard
from logger import log
from config import ENABLE_LOTS_SYNC,ENABLE_ANNOUNCEMENTS_SYNC

#####################################################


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
        log(f"[FILTER] Лот ID {lot['id']} отправлен пользователю {user_id} по фильтру {filter_data['id']}")
    except Exception as e:
        log(f"Не удалось отправить лот пользователю {user_id}: {e}", level="error")


async def filter_new_lots(new_lots: list, bot):
    log(f"[FILTER] Начинаем фильтрацию {len(new_lots)} новых лотов.")

    filtered_by_keywords = filter_by_keywords(new_lots)
    log(f"[FILTER] После фильтрации по ключевым словам осталось {len(filtered_by_keywords)} записей.")

    filtered_by_region = filter_by_regions(filtered_by_keywords)
    log(f"[FILTER] После фильтрации по регионам осталось {len(filtered_by_region)} записей.")

    for lot, filter_id, keyword in filtered_by_region:
        filter_data = get_filter_by_id(filter_id)
        user_id = get_user_id_by_filter_id(filter_id)
        if not (filter_data and user_id):
            continue

        await send_lot_to_user(bot, user_id, lot, filter_data)
        add_shown_lot(user_id, lot_id=lot["id"], filter_id=filter_id, filter_keyword=keyword)

    log("[FILTER] Фильтрация завершена.")


#####################################################

async def filter_announcements_by_keywords(new_announcements: list) -> list[tuple[dict, int, str]]:
    
    # 1. Получаем все сырые ключевые слова из БД
    raw_keywords_data = await get_all_raw_filter_keywords_with_user_ids()
    log(f"DEBUG: Получены сырые ключевые слова из БД. Количество: {len(raw_keywords_data)}", level="debug")
    log(f"DEBUG: Сырые ключевые слова: {raw_keywords_data}", level="debug") # Может быть очень много данных!

    # 2. Получаем все активные подписки с их лимитами
    active_subs_data = await get_all_active_subscriptions_with_limits()
    log(f"DEBUG: Получены данные по активным подпискам. Количество: {len(active_subs_data)}", level="debug")
    log(f"DEBUG: Данные по активным подпискам: {active_subs_data}", level="debug") # Может быть очень много данных!
    
    # 3. Собираем итоговую карту актуальных ключевых слов с учетом лимитов
    active_and_limited_keyword_map, users_to_notify = await build_active_and_limited_keywords_map(
        raw_keywords_data, 
        active_subs_data
    )
    log(f"DEBUG: Сформирована карта активных и ограниченных ключевых слов. Количество ключей: {len(active_and_limited_keyword_map)}", level="debug")
    log(f"DEBUG: Карта ключевых слов: {active_and_limited_keyword_map}", level="debug")
    log(f"DEBUG: Пользователи для уведомления о превышении лимита: {users_to_notify}", level="debug")

    # ОТПРАВКА УВЕДОМЛЕНИЙ ЗДЕСЬ (в асинхронном контексте)
    for telegram_id, user_data in users_to_notify.items():
        user_word_limit = user_data['word_limit']
        # Вызываем нашу новую функцию отправки уведомления
        await send_keyword_limit_exceeded_notification(bot, telegram_id, user_word_limit, active_and_limited_keyword_map)
    
    matched_results = []

    for ann in new_announcements:
        text = (ann.get("name_ru", "") + " " + ann.get("description_ru", "")).lower()
        
        matched_pairs_for_announcement = set()

        # Итерируем только по актуальным ключевым словам
        for keyword_from_map, filter_ids_for_keyword in active_and_limited_keyword_map.items():
            if keyword_from_map in text:
                for filter_id_match in filter_ids_for_keyword:
                    matched_pairs_for_announcement.add((filter_id_match, keyword_from_map))

        for filter_id, keyword in matched_pairs_for_announcement:
            matched_results.append((ann, filter_id, keyword))

    return matched_results


async def filter_announcements_by_regions(filtered_announcements: list[tuple[dict, int, str]]) -> list[tuple[dict, int, str]]:
    filters_regions_map = get_filters_regions()  # {filter_id: [region_codes]}
    result = []

    for ann, filter_id, keyword in filtered_announcements:
        ann_region_code = ann.get("region_code", "")
        if not ann_region_code:
            continue

        filter_region_codes = filters_regions_map.get(filter_id, [])

        if not filter_region_codes:
            result.append((ann, filter_id, keyword))
            continue

        for filter_region_code in filter_region_codes:
            if ann_region_code.startswith(filter_region_code[:2]):
                result.append((ann, filter_id, keyword))
                break

    return result


async def send_announcement_to_user(bot, user_id, announcement, filter_data):
    region_name = announcement.get("region_name", "неизвестно")
    signs = announcement.get("signs", "нет данных")

    msg_text = (
        f"🔔 <b>Новое объявление по фильтру:</b> <i>{filter_data['name']}</i>\n\n"
        f"📌 <b>Название:</b>\n{announcement.get('name_ru', '—')}\n\n"
        f"📅 <b>Подача заявок:</b>\nс <code>{announcement.get('start_date', '—')}</code> до <code>{announcement.get('end_date', '—')}</code>\n"
        f"💰 <b>Сумма:</b> <code>{announcement.get('total_sum', '—')} ₸</code>\n"
        f"🌍 <b>Регион:</b> {region_name}\n"
        f"🆔 <b>ID:</b> <code>{announcement.get('id')}</code>\n"
        f"🏷 <b>Признаки:</b> {signs}"
    )

    number = announcement.get("number_anno", "").split("-")[0]
    link = f"https://goszakup.gov.kz/ru/announce/index/{number}"

    buttons = InlineKeyboardMarkup(inline_keyboard=[
    [
        InlineKeyboardButton(text="📄 Спецификация", callback_data=f"get_spec:{announcement.get('id')}"),
        InlineKeyboardButton(text="⭐ В избранное", callback_data=f"add_favorite:announcement:{announcement.get('id')}")
    ],
    [
        InlineKeyboardButton(text="🔗 Перейти на сайт", url=link)
    ]
    ])

    try:
        await bot.send_message(chat_id=user_id, text=msg_text, parse_mode="HTML", reply_markup=buttons)
        log(f"[FILTER] Объявление ID {announcement.get('id')} отправлено пользователю {user_id} по фильтру {filter_data['id']}")
    except Exception as e:
        log(f"Не удалось отправить объявление пользователю {user_id}: {e}", level="error")



async def filter_new_announcements(new_announcements: list, bot):
    if not new_announcements:
        log("[FILTER] Нет новых объявлений для фильтрации.")
        return

    log(f"[FILTER] Начинаем фильтрацию {len(new_announcements)} новых объявлений.")

    filtered_by_keywords = await filter_announcements_by_keywords(new_announcements)
    log(f"[FILTER] После фильтрации по ключевым словам осталось {len(filtered_by_keywords)} записей.")

    filtered_by_region = await filter_announcements_by_regions(filtered_by_keywords)
    log(f"[FILTER] После фильтрации по регионам осталось {len(filtered_by_region)} записей.")

    for ann, filter_id, keyword in filtered_by_region:
        filter_data = get_filter_by_id(filter_id)
        user_id = get_user_id_by_filter_id(filter_id)
        if not (filter_data and user_id):
            continue

        await send_announcement_to_user(bot, user_id, ann, filter_data)
        add_shown_announcement(user_id, announcement_id=ann["id"], filter_id=filter_id, filter_keyword=keyword)

    log("[FILTER] Фильтрация объявлений завершена.")


#####################################################

async def find_and_show_initial_matches(bot, user_id, filter_id, new_keywords):
    matched_items_to_save = []

    if ENABLE_LOTS_SYNC:
        all_lots = get_all_lots()

        for lot in all_lots:
            matched_keyword_for_item = None
            for kw in new_keywords:
                # Проверяем совпадение ключевого слова
                if kw in lot["name_ru"].lower() or kw in lot["description_ru"].lower():
                    matched_keyword_for_item = kw
                    break  # Берем первое совпавшее ключевое слово

            if matched_keyword_for_item:
                matched_items_to_save.append({
                    "type": "lot",
                    "id": lot["id"],
                    "lot_id": lot["lot_id"],
                    "title": lot["name_ru"],
                    "filter_keyword": matched_keyword_for_item  # Добавляем найденное ключевое слово
                })

    if ENABLE_ANNOUNCEMENTS_SYNC:
        all_announcements = get_all_announcements()

        for ann in all_announcements:
            matched_keyword_for_item = None
            for kw in new_keywords:
                # Проверяем совпадение ключевого слова
                if kw in ann["name_ru"].lower():  # В объявлениях, судя по коду, поиск только по name_ru
                    matched_keyword_for_item = kw
                    break  # Берем первое совпавшее ключевое слово

            if matched_keyword_for_item:
                matched_items_to_save.append({
                    "type": "announcement",
                    "id": ann["id"],
                    "announcement_id": ann["announcement_id"],
                    "title": ann["name_ru"],
                    "filter_keyword": matched_keyword_for_item  # Добавляем найденное ключевое слово
                })

    save_matches_to_shown_tables(user_id, filter_id, matched_items_to_save)

    if matched_items_to_save:
        keyboard = get_matches_keyboard(user_id=user_id, filter_id=filter_id, page=1)
        await bot.send_message(user_id, f"🔍 Найдено совпадений: {len(matched_items_to_save)}", reply_markup=keyboard)
    else:
        await bot.send_message(user_id, "❌ Совпадений не найдено.")

