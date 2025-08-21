import json
import re
import os
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import StateFilter
from bot_instance import bot
from logger import log
from config import ADMIN_IDS, ITEMS_PER_PAGE
from states import SupportStates, FilterPriceStates

from keyboards import filter_options_keyboard, keyword_filter_menu, user_filters_keyboard, \
    favorites_keyboard, get_region_filter_keyboard, canceling_the_creation_keyboard, \
    cancel_filter_price_keyboard, create_matches_keyboard
from db import (
    get_user_filters,
    get_filter_by_id,
    create_filter,
    delete_filter_by_id,
    get_all_keyword_by_filter_id,
    add_keywords_to_filter_batch,
    remove_keyword_from_filter,
    clear_keywords_by_filter_id,
    add_to_favorites,
    get_user_favorites,
    remove_favorite,
    add_filter_region,
    remove_filter_region,
    get_regions_for_filter,
    get_lot_by_id,
    get_tender_additional_details,
    get_announcement_by_id,
    get_user_unique_keywords_set,
    save_filter_amounts_to_db,
    get_filter_amounts_for_filter

)
from db_subscriptions import (
    get_internal_user_id_from_telegram_id_db,
    get_active_user_subscription,
    get_subscription_type_info
)
from db_mitwork_parcer import (
    get_mitwork_lots_by_announcement_id,
    get_mitwork_announcement_by_id
)
from db_filter import (
    get_shown_announcements_by_operation_id,
    get_total_count_by_operation_id
)
from filter import find_and_show_initial_matches
from regions_dict import REGION_CODES


user_router = Router()


class FilterStates(StatesGroup):
    filter_name_input = State()
    filter_param_selection = State()
    keywords_adding = State()
    keywords_removing = State()


@user_router.message(F.text == "/createfilter")
async def start_create_filter(message: Message, state: FSMContext):
    await message.answer(
        "Введите название для нового фильтра:",
        reply_markup=canceling_the_creation_keyboard()
    )
    await state.set_state(FilterStates.filter_name_input)


@user_router.message(FilterStates.filter_name_input)
async def get_filter_name(message: Message, state: FSMContext):
    filter_name = message.text.strip()
    user_id = message.from_user.id

    filter_id = create_filter(user_id, filter_name)
    await state.update_data(filter_id=filter_id)
    await message.answer(
        f"Фильтр «{message.text}» создан.\nТеперь выберите параметры:",
        reply_markup=filter_options_keyboard()
    )
    await state.set_state(FilterStates.filter_param_selection)

@user_router.callback_query(F.data == "cancel_filter_creation")
async def cancel_filter_creation(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.delete()
    await callback.message.answer("Создание фильтра отменено.")

@user_router.callback_query(F.data == "filter_keyword")
async def handle_keyword_filter(callback: CallbackQuery, state: FSMContext):
    state_data = await state.get_data()
    filter_id = state_data.get("filter_id")

    if not filter_id:
        await callback.message.answer("⚠️ Ошибка: не найден активный фильтр.")
        await state.clear()
        return

    # Получаем данные фильтра
    filter_entry = await get_filter_by_id(filter_id)
    if not filter_entry:
        await callback.message.answer("⚠️ Ошибка: фильтр не найден в базе данных.")
        await state.clear()
        return

    # Получаем ключевые слова из отдельной таблицы
    existing_keywords = await get_all_keyword_by_filter_id(filter_id)

    if not existing_keywords:
        await callback.message.edit_text(
            "Введите одно или несколько ключевых слов для фильтрации тендеров (через запятую или точку):"
        )
        await state.set_state(FilterStates.keywords_adding)
    else:
        text = f"📝 *Текущие ключевые слова:*\n**{', '.join(existing_keywords)}**\n\nЧто вы хотите сделать?"
        await callback.message.edit_text(
            text,
            parse_mode="Markdown",
            reply_markup=keyword_filter_menu(filter_id)
        )

@user_router.callback_query(F.data == "keyword_add")
async def ask_add_keywords(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите ключевые слова, которые хотите ДОБАВИТЬ (через запятую или точку):")
    await state.set_state(FilterStates.keywords_adding)

@user_router.callback_query(F.data == "keyword_delete")
async def ask_keywords_to_delete(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer(
        "Введите ключевые слова, которые хотите УДАЛИТЬ (через запятую или точку):"
    )
    await state.set_state(FilterStates.keywords_removing)


async def get_user_keyword_limit(user_telegram_id: int, internal_user_id: int) -> tuple[int, str]:
    is_admin = user_telegram_id in ADMIN_IDS
    if is_admin:
        return 9999, None

    active_sub = await get_active_user_subscription(internal_user_id)
    if not active_sub:
        return 0, "🚫 У вас нет активной подписки или она истекла. Для добавления ключевых слов необходимо приобрести подписку."
    
    subscription_type_id = active_sub.get('subscription_type_id')
    if not subscription_type_id:
        return 0, "⚠️ Ошибка: не удалось определить тип подписки."
    
    sub_type_details = await get_subscription_type_info(subscription_type_id)
    if not sub_type_details:
        return 0, "⚠️ Ошибка: не удалось получить детали подписки."
    
    return sub_type_details.get('word_limit', 0), None


async def process_new_keywords(user_telegram_id: int, new_keywords_raw: list[str], word_limit: int):
    existing_unique_keywords_set = await get_user_unique_keywords_set(user_telegram_id)
    current_unique_keywords_count = len(existing_unique_keywords_set)
    
    keywords_to_add_to_db = []
    failed_to_add_keywords = []
    
    prospective_new_unique_words_count = 0 

    for kw_raw in new_keywords_raw:
        kw_lower = kw_raw.lower()
        if kw_lower not in existing_unique_keywords_set:
            if (current_unique_keywords_count + prospective_new_unique_words_count) < word_limit:
                keywords_to_add_to_db.append(kw_raw)
                prospective_new_unique_words_count += 1
                existing_unique_keywords_set.add(kw_lower)
            else:
                failed_to_add_keywords.append(kw_raw)
        else:
            keywords_to_add_to_db.append(kw_raw)
    
    return keywords_to_add_to_db, failed_to_add_keywords


@user_router.message(StateFilter(FilterStates.keywords_adding))
async def update_keywords(message: Message, state: FSMContext):
    user_telegram_id = message.from_user.id
    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)
    
    # Шаг 1: Приводим все новые слова к нижнему регистру
    new_keywords_lower = {kw.strip().lower() for kw in re.split(r"[,.]", message.text.strip()) if kw.strip()}
    
    if not new_keywords_lower:
        await message.answer("❗ Вы не ввели ни одного ключевого слова.")
        return

    state_data = await state.get_data()
    filter_id = state_data.get("filter_id")
    
    if not filter_id:
        await message.answer("⚠️ Ошибка: не удалось определить активный фильтр. Пожалуйста, попробуйте снова.")
        await state.clear()
        return

    word_limit, limit_error = await get_user_keyword_limit(user_telegram_id, internal_user_id)
    if limit_error:
        await message.answer(limit_error)
        await state.clear()
        return
    
    # Шаг 2: Получаем существующие ключевые слова для этого фильтра
    existing_keywords = await get_all_keyword_by_filter_id(filter_id)
    existing_keywords_lower = {kw.lower() for kw in existing_keywords}
    
    # Шаг 3: Определяем, какие слова действительно новые
    truly_new_keywords = list(new_keywords_lower - existing_keywords_lower)
    
    # Шаг 4: Проверяем, не превышен лимит с учётом новых слов
    current_keywords_count = len(existing_keywords_lower)
    if current_keywords_count + len(truly_new_keywords) > word_limit:
        # Если лимит будет превышен, считаем, сколько слов можно добавить
        available_slots = word_limit - current_keywords_count
        keywords_to_add = truly_new_keywords[:available_slots]
        failed_to_add = truly_new_keywords[available_slots:]
    else:
        keywords_to_add = truly_new_keywords
        failed_to_add = []

    # Шаг 5: Добавляем только действительно новые слова
    await add_keywords_to_filter_batch(filter_id, keywords_to_add)

    # Шаг 6: Формируем и отправляем сообщение
    response_messages = []
    if keywords_to_add:
        response_messages.append(f"✅ Ключевые слова добавлены: **{', '.join(keywords_to_add)}**")
    if failed_to_add:
        response_messages.append(f"❗ Не удалось добавить следующие слова из-за превышения лимита: **{', '.join(failed_to_add)}**. Ваша подписка позволяет использовать до {word_limit} уникальных слов.")
    if not keywords_to_add and not failed_to_add and new_keywords_lower:
        response_messages.append("ℹ️ Все введенные вами слова уже присутствуют в ваших фильтрах.")
    
    status_message = "\n\n".join(response_messages) if response_messages else "ℹ️ Операция завершена."
    await send_filter_update_message(message, state, filter_id, status_message)



@user_router.message(StateFilter(FilterStates.keywords_removing))
async def remove_keywords_handler(message: Message, state: FSMContext):
    user_telegram_id = message.from_user.id
    raw_input = message.text.strip()
    keywords_to_remove_raw = [kw.strip().lower() for kw in re.split(r"[,.]", raw_input) if kw.strip()]

    log(f"DEBUG: remove_keywords_handler: Начало обработки для Telegram ID: {user_telegram_id}", level="debug")
    log(f"DEBUG: remove_keywords_handler: Полученные ключевые слова для удаления (сырые): {keywords_to_remove_raw}", level="debug")

    if not keywords_to_remove_raw:
        await message.answer("❗ Вы не ввели ни одного ключевого слова для удаления.")
        log(f"INFO: remove_keywords_handler: Пользователь {user_telegram_id} не ввел ключевых слов для удаления.", level="info")
        await state.clear()
        return

    state_data = await state.get_data()
    filter_id = state_data.get("filter_id")
    
    log(f"DEBUG: remove_keywords_handler: Filter ID из state: {filter_id}", level="debug")

    if not filter_id:
        await message.answer("⚠️ Ошибка: не удалось определить активный фильтр для удаления слов. Пожалуйста, попробуйте снова.")
        await state.clear()
        log(f"ERROR: remove_keywords_handler: Не удалось получить filter_id для удаления слов для пользователя {user_telegram_id}. State cleared.", level="error")
        return
    
    current_keywords_in_filter = await get_all_keyword_by_filter_id(filter_id)
    current_keywords_set = {kw.lower() for kw in current_keywords_in_filter}

    removed_count = 0
    not_found_keywords = []
    
    for kw_to_remove in keywords_to_remove_raw:
        if kw_to_remove in current_keywords_set:
            log(f"DEBUG: Параметры на удалиние : {filter_id}, {kw_to_remove}", level="debug")
            await remove_keyword_from_filter(filter_id, kw_to_remove) # Вызываем асинхронную функцию
            removed_count += 1
        else:
            not_found_keywords.append(kw_to_remove)
            
    response_messages = []
    if removed_count > 0:
        remaining_keywords = await get_all_keyword_by_filter_id(filter_id)
        if remaining_keywords:
            response_messages.append(
                f"✅ Слова успешно удалены. Текущие ключевые слова в этом фильтре: **{', '.join(remaining_keywords)}**"
            )
        else:
            response_messages.append("✅ Все ключевые слова из фильтра успешно удалены.")
    else:
        response_messages.append("ℹ️ Ни одно из введенных слов не было найдено в фильтре или уже было удалено.")
        
    if not_found_keywords:
        response_messages.append(
            f"❗ Следующие слова не были найдены в вашем фильтре: **{', '.join(not_found_keywords)}**"
        )

    await message.answer(
        "\n\n".join(response_messages),
        parse_mode="Markdown"
    )
    
    await state.clear() # Обязательно сбрасываем состояние
    log(f"DEBUG: remove_keywords_handler: Обработка завершена для Telegram ID: {user_telegram_id}", level="debug")

@user_router.callback_query(F.data.startswith("back_to_filters"))
async def back_to_filter_menu(callback: CallbackQuery, state: FSMContext):
    try:
        filter_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("⚠️ Ошибка данных кнопки.", show_alert=True)
        return
        
    status_message = "🔧 Вы вернулись в меню фильтра."
    
    # Возвращаем пользователя в главное меню с полным отчётом
    await send_filter_update_message(callback, state, filter_id, status_message)
    await callback.answer()


@user_router.callback_query(F.data == "keyword_clear_confirm")
async def confirm_clear_keywords(callback: CallbackQuery):
    await callback.message.edit_text(
        "Вы уверены, что хотите очистить все ключевые слова?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да", callback_data="keyword_clear_yes")],
            [InlineKeyboardButton(text="❌ Нет", callback_data="filter_keyword")]
        ])
    )

@user_router.callback_query(F.data == "keyword_clear_yes")
async def clear_keywords(callback: CallbackQuery, state: FSMContext):
    state_data = await state.get_data()
    filter_id = state_data.get("filter_id")

    if not filter_id:
        await callback.message.answer("⚠️ Ошибка: не найден активный фильтр.")
        await state.clear()
        return

    clear_keywords_by_filter_id(filter_id)

    await callback.message.edit_text(
        f"🧹Все ключевые слова успешно удалены.\n✏️ Вы редактируете фильтр: **{filter['name']}**",
        parse_mode="Markdown",
        reply_markup=filter_options_keyboard()
    )
    await state.set_state(FilterStates.filter_param_selection)


@user_router.callback_query(F.data == "apply_filter")
async def finalize_filter(callback: CallbackQuery, state: FSMContext):
    state_data = await state.get_data()
    filter_id = state_data.get("filter_id")

    if not filter_id:
        await callback.message.answer("⚠️ Ошибка: не найден активный фильтр.")
        await state.clear()
        return

    # Проверим наличие ключевых слов
    keywords = await get_all_keyword_by_filter_id(filter_id)
    if not keywords:
        await callback.message.answer("❗ Вы не указали ни одного ключевого слова.")
        return

    await callback.message.edit_text("🔄 Поиск тендеров по вашему фильтру...")
    await find_and_show_initial_matches(bot, callback.from_user.id, filter_id)

    await state.clear()



###############################################################


@user_router.message(F.text == "/myfilters")
async def show_user_filters(message: Message):
    user_id = message.from_user.id
    filters = get_user_filters(user_id)

    if not filters:
        await message.answer("У вас ещё нет созданных фильтров.")
        return

    await message.answer(
        "📂 Выберите фильтр:",
        reply_markup=user_filters_keyboard(filters)
    )

@user_router.callback_query(F.data.startswith("edit_filter:"))
async def edit_filter(callback: CallbackQuery, state: FSMContext):
    filter_id = int(callback.data.split(":")[1])
    filter_entry = await get_filter_by_id(filter_id)

    if not filter_entry:
        await callback.message.answer("⚠️ Ошибка: фильтр не найден.")
        return

    # Сохраняем filter_id и имя в FSM
    await state.update_data(filter_id=filter_id, filter_name=filter_entry["name"])
    
    # Формируем сообщение о статусе
    status_message = f"✏️ Вы редактируете фильтр: **{filter_entry['name']}**"

    # Используем нашу унифицированную функцию для отправки полного отчёта
    await send_filter_update_message(callback, state, filter_id, status_message)

@user_router.callback_query(F.data.startswith("delete_filter:"))
async def delete_filter(callback: CallbackQuery, state: FSMContext):
    filter_id = int(callback.data.split(":")[1])
    delete_filter_by_id(filter_id)

    await callback.answer("Фильтр удалён.", show_alert=True)

    await back_to_filter_list(callback, state)


@user_router.callback_query(F.data == "back_to_filter_list")
async def back_to_filter_list(callback: CallbackQuery, state: FSMContext):
    await state.clear()

    if callback.message:
        try:
            await callback.message.delete()
        except Exception as e:
            log(f"WARNING: Не удалось удалить сообщение {callback.message.message_id} в чате {callback.message.chat.id}: {e}", level="warning")

    user_id = callback.from_user.id
    filters = get_user_filters(user_id)

    if not filters:
        await callback.message.answer("У вас пока нет фильтров.")
        return

    await callback.message.answer(
        "📂 Выберите фильтр:",
        reply_markup=user_filters_keyboard(filters)
    )

@user_router.callback_query(F.data == "cancel_filter_editing")
async def cancel_filter_editing(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    
    if callback.message:
        try:
            await callback.message.delete()
        except Exception as e:
            log(f"WARNING: Не удалось удалить сообщение: {e}", level="warning")

    # Возвращаем пользователя к списку фильтров
    user_id = callback.from_user.id
    filters = get_user_filters(user_id)
    if not filters:
        await callback.message.answer("У вас пока нет фильтров.")
        return

    await callback.message.answer(
        "📂 Выберите фильтр:",
        reply_markup=user_filters_keyboard(filters)
    )

@user_router.callback_query(F.data.startswith("filter_matches_page:"))
async def paginate_matches(callback: CallbackQuery):
    try:
        _, operation_id_str, page_str = callback.data.split(":")
        operation_id = int(operation_id_str)
        page = int(page_str)
        user_id = callback.from_user.id
        
        items = await get_shown_announcements_by_operation_id(operation_id, page=page, items_per_page=ITEMS_PER_PAGE)
        total_count = await get_total_count_by_operation_id(operation_id)

        if not items:
            await callback.answer("Страница не найдена или истекла.", show_alert=True)
            return

        keyboard = await create_matches_keyboard(
            items=items,
            operation_id=operation_id,
            total_count=total_count,
            page=page
        )
        
        await callback.message.edit_text("Выберите объявление для просмотра:", reply_markup=keyboard)
        await callback.answer()
    except Exception as e:
        await callback.answer("⚠️ Ошибка при перелистывании.", show_alert=True)
        print(f"[Pagination error] {e}")


@user_router.callback_query(F.data.startswith("show_match:"))
async def show_match_details(callback: CallbackQuery):
    try:
        # ИСПРАВЛЕНО: добавляем operation_id в список переменных
        _, announcement_id_str, filter_id_str, page_str, source, operation_id_str = callback.data.split(":")
        
        announcement_id = announcement_id_str
        match_id = int(announcement_id_str)
        match_type = "announcement"
        filter_id = int(filter_id_str)
        page = int(page_str)
        user_id = callback.from_user.id
        operation_id = int(operation_id_str) # Сохраняем operation_id

        filter_data = await get_filter_by_id(filter_id)
        if not filter_data:
            await callback.answer("Фильтр не найден.", show_alert=True)
            return

        text = ""
        link = ""
        
        if source == "goszakup":
            goszakup_announcement = await get_announcement_by_id(int(announcement_id))
            if not goszakup_announcement:
                await callback.answer("Объявление Госзакупок не найдено.", show_alert=True)
                return

            number = goszakup_announcement.get("number_anno", "—").split("-")[0]
            link = f"https://goszakup.gov.kz/ru/announce/index/{number}"
            
            additional_details = await get_tender_additional_details(int(announcement_id), "announcement")
            region_name = additional_details.get("region_name", "неизвестно") if additional_details else "неизвестно"
            signs = additional_details.get("signs", "нет данных") if additional_details else "нет данных"
            
            text = (
                f"📢 **Объявление (Госзакупки)**\n\n"
                f"📌 **Название:**\n{goszakup_announcement.get('name_ru', '—')}\n\n"
                f"📅 **Подача заявок:**\nс `{goszakup_announcement.get('start_date', '—')}` до `{goszakup_announcement.get('end_date', '—')}`\n"
                f"💰 **Сумма:** `{goszakup_announcement.get('total_sum', '—')} ₸`\n"
                f"🌍 **Регион:** {region_name}\n"
                f"🆔 **ID:** `{goszakup_announcement.get('number_anno', '—')}`\n"
                f"🏷 **Признаки:** {signs}"
            )

        elif source == "mitwork":
            mitwork_announcement = await get_mitwork_announcement_by_id(announcement_id)
            if not mitwork_announcement:
                await callback.answer("Объявление Mitwork не найдено.", show_alert=True)
                return
            
            mitwork_lots = await get_mitwork_lots_by_announcement_id(announcement_id)
            
            link = f"https://eep.mitwork.kz/ru/publics/buy/{announcement_id}" 
            
            lots_text = ""
            if mitwork_lots:
                lots_text = "\n\n**📦 Лоты:**"
                for i, lot in enumerate(mitwork_lots):
                    lots_text += (
                        f"\n  — {lot.get('name_ru', '—')} "
                        f"(`{lot.get('lot_sum', '—')} ₸`)"
                    )
                    if i >= 2:
                        lots_text += f"\n  ...и другие {len(mitwork_lots) - (i + 1)} лотов. Смотрите на сайте."
                        break
            else:
                lots_text = "\n\n_Лоты отсутствуют или не найдены._"


            text = (
                f"✨ **Объявление (Mitwork)**\n"
                f"🔍 Совпадение с фильтром: **{filter_data['name']}**\n\n"
                f"**Название:**\n{mitwork_announcement.get('name_ru', '—')}\n"
                f"📅 **Подача заявок:**\nс `{mitwork_announcement.get('start_date', '—')}` до `{mitwork_announcement.get('end_date', '—')}`\n"
                f"🆔 **ID объявления:** `{mitwork_announcement.get('announcement_id', '—')}`"
                f"{lots_text}"
            )
        else:
            await callback.answer("Неизвестный источник данных.", show_alert=True)
            return


        buttons = [
            [  
                InlineKeyboardButton(text="🔗 Перейти на сайт", url=link),
                InlineKeyboardButton(text="⭐ В избранное", callback_data=f"add_favorite:{match_type}:{match_id}")
            ],
            [
                InlineKeyboardButton(
                    # ИСПРАВЛЕНО: используем operation_id вместо filter_id
                    text="🔙 Назад",
                    callback_data=f"filter_matches_page:{operation_id}:{page}"
                )
            ]
        ]

        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="Markdown")
    except Exception as e:
        await callback.answer("Ошибка при показе совпадения.", show_alert=True)
        print(f"Ошибка в show_match_details: {e}")


###############################################################

@user_router.message(F.text == "/favorites")
async def show_user_favorites(message: Message):
    user_id = message.from_user.id
    favorites = await get_user_favorites(user_id)  

    if not favorites:
        await message.answer("У вас нет избранных объявлений.")
        return

    await message.answer(
        "Ваши избранные объявления:",
        reply_markup=favorites_keyboard(favorites, page=0)
    )


@user_router.callback_query(lambda c: c.data.startswith("add_favorite:"))
async def handle_add_favorite(callback: CallbackQuery):
    try:
        user_id = callback.from_user.id
        _, match_type, match_id = callback.data.split(":")
        match_id = int(match_id)

        success = add_to_favorites(match_id, match_type, user_id)

        if success:
            await callback.answer("Добавлено в избранное! ⭐", show_alert=True)
        else:
            await callback.answer("Уже в избранном.", show_alert=True)

    except Exception as e:
        print(f"[ERROR:add_favorite] {e}")
        await callback.answer("Ошибка при добавлении.", show_alert=True)


@user_router.callback_query(F.data.startswith("show_favorites_page:"))
async def paginate_favorites(callback: CallbackQuery):
    page = int(callback.data.split(":")[1])
    user_id = callback.from_user.id
    favorites = await get_user_favorites(user_id)

    if not favorites:
        await callback.message.edit_text("У вас ещё нет избранных.")
        return

    await callback.message.edit_text(
        "Ваши избранные:",
        reply_markup=favorites_keyboard(favorites, page)
    )


@user_router.callback_query(F.data.startswith("show_favorite_detail:"))
async def show_favorite_detail(callback: CallbackQuery):
    try:
        _, match_type, match_id, page_str  = callback.data.split(":")
        match_id = int(match_id)
        user_id = callback.from_user.id
        page = int(page_str)

        text = ""
        link = ""
        buttons = None

        if match_type == "announcement":
            announcement = await get_announcement_by_id(match_id)
            if not announcement:
                await callback.answer("Объявление не найдено в избранном.", show_alert=True)
                return

            number = announcement.get("number_anno", "—").split("-")[0]
            link = f"https://goszakup.gov.kz/ru/announce/index/{number}"
            additional_details = await get_tender_additional_details(match_id, match_type)
            region_name = additional_details.get("region_name", "неизвестно") if additional_details else "неизвестно"
            signs = additional_details.get("signs", "нет данных") if additional_details else "нет данных"
            
            text = (
                f"📢 **Объявление из избранного**\n\n"
                f"📌 **Название:**\n{announcement.get('name_ru', '—')}\n\n"
                f"📅 **Подача заявок:**\nс `{announcement.get('start_date', '—')}` до `{announcement.get('end_date', '—')}`\n"
                f"💰 **Сумма:** `{announcement.get('total_sum', '—')} ₸`\n"
                f"🌍 **Регион:** {region_name}\n"
                f"🆔 **ID:** `{announcement.get('number_anno', '—')}`\n"
                f"🏷 **Признаки:** {signs}"
            )
            buttons = InlineKeyboardMarkup(inline_keyboard=[
                [
                    InlineKeyboardButton(text="📄 Спецификация", callback_data=f"get_spec:{announcement.get('id')}"),
                    InlineKeyboardButton(text="🗑 Удалить из избранного",
                                         callback_data=f"remove_favorite:{match_type}:{match_id}:{page}")
                ],
                [
                    InlineKeyboardButton(text="🔗 Перейти на сайт", url=link),
                    InlineKeyboardButton(text="🔙 Назад", callback_data=f"show_favorites_page:{page}")
                ]
            ])

        else:
            await callback.answer("Неверный тип элемента.", show_alert=True)
            return

        await callback.message.edit_text(text, reply_markup=buttons, parse_mode="Markdown")
        log(f"Пользователь {user_id} просмотрел избранное: {match_type} ID {match_id}")

    except Exception as e:
        log(f"Ошибка в show_favorite_detail для пользователя {callback.from_user.id}: {e}", level="error")
        await callback.answer("Произошла ошибка при отображении деталей.", show_alert=True)

@user_router.callback_query(F.data.startswith("remove_favorite:"))
async def remove_favorite_callback(callback: CallbackQuery):
    _, match_type, match_id, page_str = callback.data.split(":")
    user_id = callback.from_user.id
    match_id = int(match_id)
    page = int(page_str)

    remove_favorite(match_id=match_id, match_type=match_type, user_id=user_id)

    await callback.answer("Удалено из избранного.")

    favorites = await get_user_favorites(user_id)
    if not favorites:
        await callback.message.edit_text("У вас больше нет избранных.")
        return

    await callback.message.edit_text(
        "Ваши избранные:",
        reply_markup=favorites_keyboard(favorites, page=page)
    )


###############################################################


@user_router.callback_query(F.data == "filter_region")
async def open_region_keyboard(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    filter_id = data.get("filter_id")

    if not filter_id:
        await callback.message.answer("⚠️ Фильтр не выбран.")
        return

    keyboard = await get_region_filter_keyboard(filter_id)
    await callback.message.edit_text("Выберите регион для фильтра:", reply_markup=keyboard)


@user_router.callback_query(F.data.startswith("select_region_"))
async def handle_region_selection(callback: CallbackQuery, state: FSMContext):
    try:
        payload = callback.data.removeprefix("select_region_")  # "270000000:2"
        region_code, page_str = payload.split(":")
        page = int(page_str)
    except ValueError:
        await callback.answer("⚠️ Ошибка данных кнопки.")
        return

    region_name = REGION_CODES.get(region_code, "Неизвестный регион")
    data = await state.get_data()
    filter_id = data.get("filter_id")

    if not filter_id:
        await callback.message.answer("⚠️ Фильтр не выбран.")
        return

    added = await add_filter_region(filter_id, region_code)

    if added:
        await callback.answer(f"✅ Регион '{region_name}' добавлен", show_alert=False)
    else:
        removed = await remove_filter_region(filter_id, region_code)
        if removed:
            await callback.answer(f"❌ Регион '{region_name}' удалён из фильтра", show_alert=False)
        else:
            await callback.answer(f"⚠️ Не удалось удалить регион", show_alert=False)

    updated_keyboard = await get_region_filter_keyboard(filter_id=filter_id, page=page)
    await callback.message.edit_reply_markup(reply_markup=updated_keyboard)


@user_router.callback_query(F.data.startswith("region_page:"))
async def region_page_callback(callback: CallbackQuery):
    _, filter_id_str, page_str = callback.data.split(":")
    filter_id = int(filter_id_str)
    page = int(page_str)

    keyboard = await get_region_filter_keyboard(filter_id=filter_id, page=page)
    await callback.message.edit_reply_markup(reply_markup=keyboard)
    await callback.answer()


#############################################


@user_router.callback_query(F.data == "filter_amount")
async def start_amount_filter(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        "Введите минимальную сумму (только число):",
        reply_markup=cancel_filter_price_keyboard()
    )
    await state.set_state(FilterPriceStates.awaiting_min_price)
    await callback.answer()

@user_router.message(FilterPriceStates.awaiting_min_price)
async def process_min_amount(message: Message, state: FSMContext):
    try:
        min_amount = float(message.text)
        if min_amount < 0:
            raise ValueError
        
        await state.update_data(min_amount=min_amount)
        await message.answer(
            "Отлично. Теперь введите максимальную сумму (или 0, если не хотите указывать):",
            reply_markup=cancel_filter_price_keyboard()
        )
        await state.set_state(FilterPriceStates.awaiting_max_price)
    except (ValueError, TypeError):
        await message.answer(
            "Некорректный ввод. Пожалуйста, введите корректное число для минимальной суммы:",
            reply_markup=cancel_filter_price_keyboard()
        )

@user_router.message(FilterPriceStates.awaiting_max_price)
async def process_max_amount(message: Message, state: FSMContext):
    state_data = await state.get_data()
    min_amount = state_data.get("min_amount")
    
    # 1. Защита от отсутствия min_amount в состоянии
    if min_amount is None:
        await message.answer("Произошла ошибка. Пожалуйста, начните сначала.")
        await state.clear()
        return

    try:
        max_amount_input = message.text.strip()
        if max_amount_input.lower() in ('0', 'нет'):
            max_amount = None
        else:
            max_amount = float(max_amount_input)
            if max_amount < 0:
                raise ValueError
        
        # 2. Проверка, что максимальная цена не меньше минимальной
        if max_amount is not None and max_amount < min_amount:
            await message.answer(
                "Максимальная сумма не может быть меньше минимальной. Пожалуйста, попробуйте снова:",
                reply_markup=cancel_filter_price_keyboard()
            )
            return

        # 3. Здесь будет логика сохранения в базу данных
        filter_id = state_data.get("filter_id")
        await save_filter_amounts_to_db(filter_id, min_amount, max_amount)

        if max_amount is None:
            confirmation_text = f"✅ Фильтр по цене установлен: от **{min_amount} тг**."
        else:
            confirmation_text = f"✅ Фильтр по цене установлен: от **{min_amount} тг** до **{max_amount} тг**."

        # 4. Вызываем нашу унифицированную функцию для возврата в меню
        await send_filter_update_message(message, state, filter_id, confirmation_text)

    except (ValueError, TypeError):
        await message.answer(
            "Некорректный ввод. Пожалуйста, введите корректное число для максимальной суммы:",
            reply_markup=cancel_filter_price_keyboard()
        )


####################################################

@user_router.callback_query(F.data.startswith("select_filter:"))
async def select_filter_callback(callback: CallbackQuery, state: FSMContext):

    await callback.answer() # Моментальный ответ, чтобы убрать "загрузку"
    
    if callback.message:
        try:
            await callback.message.delete()
        except Exception as e:
            log(f"WARNING: Не удалось удалить сообщение {callback.message.message_id} в чате {callback.message.chat.id}: {e}", level="warning")
        
    filter_id = int(callback.data.split(":")[1])
    filter_entry = await get_filter_by_id(filter_id)

    if not filter_entry:
        await callback.message.answer("⚠️ Ошибка: фильтр не найден.")
        return

    await state.update_data(filter_id=filter_id, filter_name=filter_entry["name"])

    # Получаем текст из новой функции
    filter_info = await get_filter_info_text(filter_id)
    
    final_text = f"**📂 Фильтр:** {filter_entry['name']}\n\n{filter_info}"

    await callback.message.answer(
        final_text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"edit_filter:{filter_id}"),
                InlineKeyboardButton(text="❌ Удалить", callback_data=f"delete_filter:{filter_id}")
            ],
            [
                InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_filter_list")
            ]
        ])
    )

async def send_filter_update_message(update: Message | CallbackQuery, state: FSMContext, filter_id: int, status_message: str = None):
    
    filter_name = (await state.get_data()).get("filter_name", "Фильтр")
    filter_info_text = await get_filter_info_text(filter_id)

    final_text = f"**📂 Фильтр:** {filter_name}\n\n{filter_info_text}"
    
    if status_message:
        final_text = f"{status_message}\n\n{final_text}"

    keyboard = filter_options_keyboard()
    
    if isinstance(update, CallbackQuery):
        if update.message:
            try:
                await update.message.edit_text(final_text, parse_mode="Markdown", reply_markup=keyboard)
            except Exception as e:
                log(f"WARNING: Не удалось отредактировать сообщение (вероятно, удалено): {e}", level="warning")
                await update.message.answer(final_text, parse_mode="Markdown", reply_markup=keyboard)
    else:
        await update.answer(final_text, parse_mode="Markdown", reply_markup=keyboard)
    
    await state.set_state(FilterStates.filter_param_selection)
    await state.update_data(filter_id=filter_id)


async def get_filter_info_text(filter_id: int) -> str:
    """
    Формирует и возвращает текст с полной информацией о фильтре в формате Markdown.
    """
    all_keywords = await get_all_keyword_by_filter_id(filter_id)
    region_codes = await get_regions_for_filter(filter_id)
    filter_amounts = await get_filter_amounts_for_filter(filter_id)
    
    region_names = [REGION_CODES.get(code, code) for code in region_codes]
    
    amount_text = "—"
    if filter_amounts:
        min_amount = filter_amounts.get('min_amount')
        max_amount = filter_amounts.get('max_amount')
        
        if min_amount is not None and max_amount is not None:
            amount_text = f"от {int(min_amount)} до {int(max_amount)} тг"
        elif min_amount is not None:
            amount_text = f"от {int(min_amount)} тг"
        elif max_amount is not None:
            amount_text = f"до {int(max_amount)} тг"
            
    keywords_text = ', '.join(all_keywords) if all_keywords else '—'
    regions_text = ', '.join(region_names) if region_names else '—'
    
    filter_status_text = (
        f"🔑 *Ключевые слова:* **{keywords_text}**\n"
        f"🌍 *Регионы:* **{regions_text}**\n"
        f"💰 *Цена:* **{amount_text}**"
    )

    return filter_status_text