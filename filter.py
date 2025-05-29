import datetime
from db import get_all_filter_keywords_with_filter_ids, get_filter_by_id, get_user_id_by_filter_id, add_shown_lot, \
    add_shown_announcement, get_all_lots, get_all_announcements, save_matches_to_shown_tables
from keyboards import get_matches_keyboard
from logger import log


#########################

async def filter_new_lots(new_lots: list, bot):
    if not new_lots:
        log("[FILTER] Нет новых лотов для фильтрации.")
        return

    log(f"[FILTER] Начинаем фильтрацию {len(new_lots)} новых лотов.")

    # Шаг 1: Получаем все ключевые слова с привязкой к фильтрам
    keyword_map = get_all_filter_keywords_with_filter_ids()
    # keyword_map = {'грузоперевозки': [1, 3], 'охрана': [2], ...}

    # Шаг 2: Проходимся по каждому лоту
    for lot in new_lots:
        text = (lot.get("name_ru", "") + " " + lot.get("description_ru", "")).lower()
        matched_pairs = set()  # (filter_id, keyword)

        # Шаг 1: Сравниваем текст с ключевыми словами
        for keyword, filter_ids in keyword_map.items():
            if keyword.lower() in text:
                for filter_id in filter_ids:
                    matched_pairs.add((filter_id, keyword))

        # Шаг 2: Отправляем сообщение каждому пользователю, чей фильтр сработал
        for filter_id, keyword in matched_pairs:
            filter_data = get_filter_by_id(filter_id)
            if not filter_data:
                continue

            user_id = get_user_id_by_filter_id(filter_id)
            if not user_id:
                continue

            #Отправляем пользователю сообщение
            await send_lot_to_user(bot, user_id, lot, filter_data)

            # Шаг 3: Добавляем запись в shown_lots с учетом ключевого слова
            add_shown_lot(user_id, lot_id=lot["id"], filter_id=filter_id, filter_keyword=keyword)

    log("[FILTER] Фильтрация лотов завершена.")


async def send_lot_to_user(bot, user_id, lot, filter_data):
    msg_text = (
        f"🔔 <b>Новый тендер!</b>\n"
        f"📦 <b>Лот по совпадению с фильтром:</b> <b>{filter_data['name']}</b>\n\n"
        f"📌 <b>Название:</b> {lot.get('name_ru')}\n"
        f"📝 <b>Описание:</b> {lot.get('description_ru')}\n"
        f"📦 <b>Количество:</b> {lot.get('count')}\n"
        f"💰 <b>Сумма:</b> {lot.get('amount')} тг\n"
        f"🏢 <b>Заказчик:</b> {lot.get('customer_name_ru')}\n"
        f"🆔 <b>ID:</b> {lot.get('id')}"
    )

    try:
        await bot.send_message(chat_id=user_id, text=msg_text, parse_mode="HTML")
        log(f"[FILTER] Лот ID {lot['id']} отправлен пользователю {user_id} по фильтру {filter_data['id']}")
    except Exception as e:
        log(f"Не удалось отправить лот пользователю {user_id}: {e}", level="error")

#########################

async def filter_new_announcements(new_announcements: list, bot):
    if not new_announcements:
        log("[FILTER] Нет новых объявлений для фильтрации.")
        return

    log(f"[FILTER] Начинаем фильтрацию {len(new_announcements)} новых объявлений.")

    # Шаг 1: Получаем все ключевые слова с привязкой к фильтрам
    keyword_map = get_all_filter_keywords_with_filter_ids()
    # keyword_map = {'грузоперевозки': [1, 3], 'охрана': [2], ...}

    # Шаг 2: Проходимся по каждому объявлению
    for anno in new_announcements:
        text = (anno.get("name_ru", "") + " " + anno.get("description_ru", "")).lower()
        matched_pairs = set()  # (filter_id, keyword)

        # Шаг 1: Сравниваем текст с ключевыми словами
        for keyword, filter_ids in keyword_map.items():
            if keyword.lower() in text:
                for filter_id in filter_ids:
                    matched_pairs.add((filter_id, keyword))

        # Шаг 2: Отправляем сообщение каждому пользователю, чей фильтр сработал
        for filter_id, keyword in matched_pairs:
            filter_data = get_filter_by_id(filter_id)
            if not filter_data:
                continue

            user_id = get_user_id_by_filter_id(filter_id)
            if not user_id:
                continue

            # Отправляем пользователю сообщение
            await send_announcement_to_user(bot, user_id, anno, filter_data)

            # Шаг 3: Добавляем запись в shown_announcements с учетом ключевого слова
            add_shown_announcement(user_id, announcement_id=anno["id"], filter_id=filter_id, filter_keyword=keyword)

    log("[FILTER] Фильтрация объявлений завершена.")


async def send_announcement_to_user(bot, user_id, announcement, filter_data):
    msg_text = (
        f"🔔 <b>Новое объявление!</b>\n"
        f"📢 <b>Объявление по фильтру:</b> <b>{filter_data['name']}</b>\n\n"
        f"📌 <b>Название:</b> {announcement.get('name_ru')}\n"
        f"🗓️ <b>Дата публикации:</b> {announcement.get('publish_date')}\n"
        f"📅 <b>Начало приема заявок:</b> {announcement.get('start_date')}\n"
        f"💰 <b>Сумма:</b> {announcement.get('total_sum')} тг\n"
        f"🆔 <b>ID:</b> {announcement.get('id')}"
    )

    try:
        await bot.send_message(chat_id=user_id, text=msg_text, parse_mode="HTML")
        log(f"[FILTER] Объявление ID {announcement.get('id')} отправлено пользователю {user_id} по фильтру {filter_data['id']}")
    except Exception as e:
        log(f"Не удалось отправить объявление пользователю {user_id}: {e}", level="error")


async def find_and_show_initial_matches(bot, user_id, filter_id, new_keywords):
    all_lots = get_all_lots()
    all_announcements = get_all_announcements()

    matched_items_to_save = []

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

