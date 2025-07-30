import json
import re
import os
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import StateFilter
from aiogram.exceptions import TelegramBadRequest
from bot_instance import bot
from logger import log
from config import ADMIN_IDS
from states import SupportStates

from keyboards import filter_options_keyboard, keyword_filter_menu, user_filters_keyboard, \
    get_matches_keyboard, favorites_keyboard, get_region_filter_keyboard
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
from filter import find_and_show_initial_matches
from html_parser import get_specification_file
from regions_dict import REGION_CODES


user_router = Router()


class FilterStates(StatesGroup):
    filter_name_input = State()
    filter_param_selection = State()
    keywords_adding = State()
    keywords_removing = State()


@user_router.message(F.text == "✨ Создать фильтр")
async def start_create_filter(message: Message, state: FSMContext):
    await message.answer("Введите название для нового фильтра:")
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
        text = f"📝 Текущие ключевые слова:\n<b>{', '.join(existing_keywords)}</b>\n\nЧто вы хотите сделать?"
        await callback.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=keyword_filter_menu()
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

@user_router.message(StateFilter(FilterStates.keywords_adding))
async def update_keywords(message: Message, state: FSMContext, bot: bot):
    user_telegram_id = message.from_user.id
    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)
    raw_input = message.text.strip()
    new_keywords_raw = [kw.strip() for kw in re.split(r"[,.]", raw_input) if kw.strip()]

    log(f"DEBUG: update_keywords: Начало обработки для Telegram ID: {user_telegram_id}, Internal ID: {internal_user_id}", level="debug")
    log(f"DEBUG: update_keywords: Полученные ключевые слова (сырые): {new_keywords_raw}", level="debug")

    if not new_keywords_raw:
        await message.answer("❗ Вы не ввели ни одного ключевого слова.")
        log(f"INFO: update_keywords: Пользователь {user_telegram_id} не ввел ключевых слов.", level="info")
        return

    state_data = await state.get_data()
    filter_id = state_data.get("filter_id")
    
    log(f"DEBUG: update_keywords: Filter ID из state: {filter_id}", level="debug")

    if not filter_id:
        await message.answer("⚠️ Ошибка: не удалось определить активный фильтр. Пожалуйста, попробуйте снова.")
        await state.clear()
        log(f"ERROR: update_keywords: Не удалось получить filter_id для пользователя {user_telegram_id}. State cleared.", level="error")
        return
    
    is_current_user_admin = user_telegram_id in ADMIN_IDS

    # --- 1. Проверка подписки и получение лимита ---
    log(f"DEBUG: update_keywords: Получение активной подписки для Internal ID: {internal_user_id}", level="debug")
    active_sub = await get_active_user_subscription(internal_user_id)
    word_limit = 0

    if is_current_user_admin:
        word_limit = 9999  # Устанавливаем максимальный лимит для админов
        log(f"INFO: update_keywords: Пользователь {user_telegram_id} является админом, установлен лимит слов: {word_limit}", level="info")
    else:
        log(f"DEBUG: update_keywords: Получение активной подписки для Internal ID: {internal_user_id}", level="debug")
        active_sub = await get_active_user_subscription(internal_user_id)
        
        if active_sub:
            log(f"DEBUG: update_keywords: Активная подписка найдена: {active_sub.get('id')}, type_id: {active_sub.get('subscription_type_id')}", level="debug")
            subscription_type_id = active_sub.get('subscription_type_id')
            if subscription_type_id:
                log(f"DEBUG: update_keywords: Получение инфо о типе подписки {subscription_type_id}", level="debug")
                sub_type_details = await get_subscription_type_info(subscription_type_id)
                if sub_type_details:
                    word_limit = sub_type_details.get('word_limit', 0)
                    log(f"DEBUG: update_keywords: Лимит слов для подписки: {word_limit}", level="debug")
                else:
                    log(f"WARNING: update_keywords: Не удалось получить детали для subscription_type_id: {subscription_type_id}", level="warning")
            else:
                log(f"WARNING: update_keywords: В активной подписке отсутствует subscription_type_id для пользователя {internal_user_id}", level="warning")
        else:
            log(f"INFO: update_keywords: Активная подписка не найдена для пользователя {internal_user_id}", level="info")
            await message.answer(
                "🚫 У вас нет активной подписки или она истекла. "
                "Для добавления ключевых слов необходимо приобрести подписку."
            )
            await state.clear()
            return

    log(f"DEBUG: update_keywords: Получение существующих уникальных слов для Internal ID: {internal_user_id}", level="debug")
    existing_unique_keywords_set = await get_user_unique_keywords_set(user_telegram_id)
    current_unique_keywords_count = len(existing_unique_keywords_set)
    
    log(f"DEBUG: update_keywords: Текущее количество уникальных слов: {current_unique_keywords_count}", level="debug")
    log(f"DEBUG: update_keywords: Существующие уникальные слова (SET): {existing_unique_keywords_set}", level="debug")


    keywords_to_add_to_db = []
    failed_to_add_keywords = []
    already_existing_in_user_filters = [] # Этот список больше для дебага, можно убрать потом
    
    prospective_new_unique_words_count = 0 

    for kw_raw in new_keywords_raw:
        kw_lower = kw_raw.lower()
        log(f"DEBUG: update_keywords: Обработка слова '{kw_raw}' (lower: '{kw_lower}')", level="debug")

        is_new_unique_for_user = kw_lower not in existing_unique_keywords_set
        log(f"DEBUG: update_keywords: is_new_unique_for_user: {is_new_unique_for_user}", level="debug")

        if is_new_unique_for_user:
            if (current_unique_keywords_count + prospective_new_unique_words_count) < word_limit:
                keywords_to_add_to_db.append(kw_raw)
                prospective_new_unique_words_count += 1
                existing_unique_keywords_set.add(kw_lower) # Важно: обновляем SET для последующих итераций
                log(f"DEBUG: update_keywords: Слово '{kw_raw}' добавлено в keywords_to_add_to_db. Prospective count: {prospective_new_unique_words_count}", level="debug")
            else:
                failed_to_add_keywords.append(kw_raw)
                log(f"INFO: update_keywords: Слово '{kw_raw}' не добавлено: превышен лимит. ({current_unique_keywords_count + prospective_new_unique_words_count}/{word_limit})", level="info")
        else:
            keywords_to_add_to_db.append(kw_raw)
            already_existing_in_user_filters.append(kw_raw)
            log(f"DEBUG: update_keywords: Слово '{kw_raw}' уже существует, добавлено в keywords_to_add_to_db (не расходует лимит).", level="debug")

    log(f"DEBUG: update_keywords: Итоговые слова для добавления в БД: {keywords_to_add_to_db}", level="debug")
    log(f"DEBUG: update_keywords: Слова, которые не удалось добавить (из-за лимита): {failed_to_add_keywords}", level="debug")
    
    # --- 4. Выполняем массовую вставку в БД ---
    log(f"DEBUG: update_keywords: Вызов add_keywords_to_filter_batch для filter_id: {filter_id} со словами: {keywords_to_add_to_db}", level="debug")
    await add_keywords_to_filter_batch(filter_id, keywords_to_add_to_db) 

    # --- 5. Формируем ответ пользователю ---
    response_messages = []

    # Получаем финальное количество уникальных слов ПОСЛЕ всех операций
    final_unique_keyword_count = len(await get_user_unique_keywords_set(user_telegram_id))
    log(f"DEBUG: update_keywords: Финальное количество уникальных слов: {final_unique_keyword_count}", level="debug")

    if keywords_to_add_to_db:
        log(f"DEBUG: update_keywords: Получение всех слов для filter_id: {filter_id} для отображения.", level="debug")
        combined_keywords_in_filter = await get_all_keyword_by_filter_id(filter_id)
        response_messages.append(
            f"✅ Ключевые слова добавлены: <b>{', '.join(combined_keywords_in_filter)}</b>"
        )
        response_messages.append(f"Текущее количество уникальных слов в ваших фильтрах: {final_unique_keyword_count}/{word_limit}")

    if failed_to_add_keywords:
        response_messages.append(
            f"❗ Не удалось добавить следующие слова из-за превышения лимита "
            f"({final_unique_keyword_count}/{word_limit}): <b>{', '.join(failed_to_add_keywords)}</b>. "
            f"Ваша подписка позволяет использовать до {word_limit} уникальных слов."
        )

    if not keywords_to_add_to_db and not failed_to_add_keywords and new_keywords_raw:
        response_messages.append("ℹ️ Все введенные вами слова уже присутствуют в ваших фильтрах.")
    elif not keywords_to_add_to_db and failed_to_add_keywords:
        pass 
    elif not response_messages:
        response_messages.append("ℹ️ Операция завершена, но нет явного результата. Проверьте введенные слова и лимиты.")

    await message.answer(
        "\n\n".join(response_messages),
        parse_mode="HTML"
    )

    region_codes = await get_regions_for_filter(filter_id)
    region_names = [REGION_CODES.get(code, code) for code in region_codes]

    await message.answer(
        f"🔑 Ключевые слова: <b>{', '.join(await get_all_keyword_by_filter_id(filter_id))}</b>\n"
        f"🌍 Регионы: <b>{', '.join(region_names) if region_names else '—'}</b>",
        parse_mode="HTML",
        reply_markup=filter_options_keyboard()
    )

    log(f"DEBUG: update_keywords: Обработка завершена для Telegram ID: {user_telegram_id}", level="debug")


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
            await remove_keyword_from_filter(filter_id, kw_to_remove) # Вызываем асинхронную функцию
            removed_count += 1
        else:
            not_found_keywords.append(kw_to_remove)
            
    response_messages = []
    if removed_count > 0:
        remaining_keywords = await get_all_keyword_by_filter_id(filter_id)
        if remaining_keywords:
            response_messages.append(
                f"✅ Слова успешно удалены. Текущие ключевые слова в этом фильтре: <b>{', '.join(remaining_keywords)}</b>"
            )
        else:
            response_messages.append("✅ Все ключевые слова из фильтра успешно удалены.")
    else:
        response_messages.append("ℹ️ Ни одно из введенных слов не было найдено в фильтре или уже было удалено.")
        
    if not_found_keywords:
        response_messages.append(
            f"❗ Следующие слова не были найдены в вашем фильтре: <b>{', '.join(not_found_keywords)}</b>"
        )

    await message.answer(
        "\n\n".join(response_messages),
        parse_mode="HTML"
    )
    
    await state.clear() # Обязательно сбрасываем состояние
    log(f"DEBUG: remove_keywords_handler: Обработка завершена для Telegram ID: {user_telegram_id}", level="debug")


@user_router.callback_query(F.data.startswith("back_to_filters"))
async def back_to_filter_menu(callback: CallbackQuery):
    await callback.message.edit_text(
        "🔧 Вы вернулись в меню фильтра.",
        reply_markup=filter_options_keyboard()
    )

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

    await callback.message.edit_text("🧹 Все ключевые слова успешно удалены.")
    await callback.message.answer("🔧 Вернулись в меню фильтров:", reply_markup=filter_options_keyboard())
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

    await callback.message.answer("🔄 Поиск тендеров по вашему фильтру...")
    await find_and_show_initial_matches(bot, callback.from_user.id, filter_id)

    await state.clear()



###############################################################


@user_router.message(F.text == "📂 Мои фильтры")
async def show_user_filters(message: Message):
    user_id = message.from_user.id
    filters = get_user_filters(user_id)

    if not filters:
        await message.answer("У вас ещё нет созданных фильтров.")
        return

    await message.answer(
        "Выберите фильтр для просмотра:",
        reply_markup=user_filters_keyboard(filters)
    )

@user_router.callback_query(F.data.startswith("select_filter:"))
async def select_filter_callback(callback: CallbackQuery, state: FSMContext):
    filter_id = int(callback.data.split(":")[1])
    filter = await get_filter_by_id(filter_id)

    if not filter:
        await callback.message.answer("⚠️ Ошибка: фильтр не найден.")
        return

    # Сохраняем filter_id и имя в FSM, но не переводим пока в меню редактирования
    await state.update_data(filter_id=filter_id, filter_name=filter["name"])

    keywords = await get_all_keyword_by_filter_id(filter_id)
    regions = await get_regions_for_filter(filter_id)
    region_names = [REGION_CODES.get(code, code) for code in regions]

    # Парсим данные фильтра
    data = json.loads(filter.get("filter_data", "{}"))
    categories = data.get("categories", [])

    filter_info = (
        f"<b>📂 Фильтр:</b> {filter['name']}\n\n"
        f"<b>🔑 Ключевые слова:</b> {', '.join(keywords) if keywords else '—'}\n"
        f"<b>📍 Регионы:</b> {', '.join(region_names) if region_names else '—'}\n"
        f"<b>📦 Категории:</b> {', '.join(categories) if categories else '—'}"
    )

    await callback.message.answer(
        filter_info,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"edit_filter:{filter_id}"),
                InlineKeyboardButton(text="❌ Удалить", callback_data=f"delete_filter:{filter_id}")
            ],
            [
                InlineKeyboardButton(text="📄 Совпадения", callback_data=f"filter_matches:{filter_id}"),
                InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_filter_list")
            ]
        ])
    )


@user_router.callback_query(F.data.startswith("edit_filter:"))
async def edit_filter(callback: CallbackQuery, state: FSMContext):
    filter_id = int(callback.data.split(":")[1])
    filter = await get_filter_by_id(filter_id)

    if not filter:
        await callback.message.answer("⚠️ Ошибка: фильтр не найден.")
        return

    await state.update_data(filter_id=filter_id, filter_name=filter["name"])
    await state.set_state(FilterStates.filter_param_selection)

    await callback.message.answer(
        f"✏️ Вы редактируете фильтр: <b>{filter['name']}</b>",
        parse_mode="HTML",
        reply_markup=filter_options_keyboard()
    )

@user_router.callback_query(F.data.startswith("delete_filter:"))
async def delete_filter(callback: CallbackQuery, state: FSMContext):
    filter_id = int(callback.data.split(":")[1])
    delete_filter_by_id(filter_id)

    await callback.answer("Фильтр удалён.", show_alert=True)

    await back_to_filter_list(callback, state)


@user_router.callback_query(F.data == "back_to_filter_list")
async def back_to_filter_list(callback: CallbackQuery, state: FSMContext):
    await state.clear()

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
async def paginate_filter_matches(callback: CallbackQuery):
    try:
        _, filter_id_str, page_str = callback.data.split(":")
        filter_id = int(filter_id_str)
        page = int(page_str)
        user_id = callback.from_user.id

        keyboard = await get_matches_keyboard(user_id=user_id, filter_id=filter_id, page=page)

        await callback.message.edit_reply_markup(reply_markup=keyboard)
        await callback.answer()  # Убираем часики
    except Exception as e:
        await callback.answer("⚠️ Ошибка при перелистывании.", show_alert=True)
        print(f"[Pagination error] {e}")


@user_router.callback_query(lambda c: c.data.startswith("filter_matches:") and not c.data.startswith("filter_matches_page:"))
async def show_filter_matches(callback: CallbackQuery):
    filter_id = int(callback.data.split(":")[1])
    user_id = callback.from_user.id

    keyboard = await get_matches_keyboard(user_id, filter_id, page=1)
    await callback.message.answer(
        text="Совпадения с фильтром:",
        reply_markup=keyboard
    )


@user_router.callback_query(F.data.startswith("show_match:"))
async def show_match_details(callback: CallbackQuery):
    try:
        _, announcement_id_str, filter_id_str, page_str, source = callback.data.split(":")
        
        announcement_id = announcement_id_str
        match_id = int(announcement_id_str)
        match_type = "announcement"
        filter_id = int(filter_id_str)
        page = int(page_str)
        user_id = callback.from_user.id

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
                f"📢 <b>Объявление (Госзакупки)</b>\n\n"
                f"📌 <b>Название:</b>\n{goszakup_announcement.get('name_ru', '—')}\n\n"
                f"📅 <b>Подача заявок:</b>\nс <code>{goszakup_announcement.get('start_date', '—')}</code> до <code>{goszakup_announcement.get('end_date', '—')}</code>\n"
                f"💰 <b>Сумма:</b> <code>{goszakup_announcement.get('total_sum', '—')} ₸</code>\n"
                f"🌍 <b>Регион:</b> {region_name}\n"
                f"🆔 <b>ID:</b> <code>{goszakup_announcement.get('number_anno', '—')}</code>\n"
                f"🏷 <b>Признаки:</b> {signs}"
            )

        elif source == "mitwork":
            mitwork_announcement = await get_mitwork_announcement_by_id(announcement_id)
            if not mitwork_announcement:
                await callback.answer("Объявление Mitwork не найдено.", show_alert=True)
                return
            
            # Получаем все лоты, связанные с этим объявлением Mitwork, чтобы их вывести
            mitwork_lots = await get_mitwork_lots_by_announcement_id(announcement_id)
            
            link = f"https://eep.mitwork.kz/ru/publics/buy/{announcement_id}" 
            
            lots_text = ""
            if mitwork_lots:
                lots_text = "\n\n<b>📦 Лоты:</b>"
                for i, lot in enumerate(mitwork_lots):
                    lots_text += (
                        f"\n  — {lot.get('name_ru', '—')} "
                        f"(<code>{lot.get('lot_sum', '—')} ₸</code>)"
                    )
                    if i >= 2: # Например, показываем до 3 лотов
                        lots_text += f"\n  ...и другие {len(mitwork_lots) - (i + 1)} лотов. Смотрите на сайте."
                        break
            else:
                lots_text = "\n\n<i>(Лоты отсутствуют или не найдены)</i>"


            text = (
                f"✨ <b>Объявление (Mitwork)</b>\n"
                f"🔍 Совпадение с фильтром: <b>{filter_data['name']}</b>\n\n"
                f"<b>📌 Название:</b>\n{mitwork_announcement.get('name_ru', '—')}\n"
                f"📅 <b>Подача заявок:</b>\nс <code>{mitwork_announcement.get('start_date', '—')}</code> до <code>{mitwork_announcement.get('end_date', '—')}</code>\n"
                f"🆔 <b>ID объявления:</b> <code>{mitwork_announcement.get('announcement_id', '—')}</code>"
                f"{lots_text}"
            )
        else:
            await callback.answer("Неизвестный источник данных.", show_alert=True)
            return


        # Кнопки
        buttons = [
            [  
                InlineKeyboardButton(text="🔗 Перейти на сайт", url=link),
                InlineKeyboardButton(text="⭐ В избранное", callback_data=f"add_favorite:{match_type}:{match_id}")
            ],
            [  
                InlineKeyboardButton(
                    text="🔙 Назад",
                    callback_data=f"filter_matches_page:{filter_id}:{page}"
                )
            ]
        ]

        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode='HTML')
    except Exception as e:
        await callback.answer("Ошибка при показе совпадения.", show_alert=True)
        print(f"Ошибка в show_match_details: {e}")


###############################################################

@user_router.message(F.text == "📜 Избранные объявления")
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

        if match_type == "lot":
            lot = await get_lot_by_id(match_id)
            if not lot:
                await callback.answer("Лот не найден.", show_alert=True)
                return

            trd_buy_number_anno = lot.get("trd_buy_number_anno", "").split("-")[0]
            link = f"https://goszakup.gov.kz/ru/announce/index/{trd_buy_number_anno}"

            text = (
                f"📦 <b>Лот из избранного</b>\n\n"
                f"<b>📄 Название:</b> {lot.get('name_ru')}\n"
                f"<b>📝 Описание:</b> {lot.get('description_ru')}\n"
                f"<b>👤 Заказчик:</b> {lot.get('customer_name_ru')}\n"
                f"<b>📦 Кол-во:</b> {lot.get('count')}\n"
                f"<b>💰 Сумма:</b> {lot.get('amount')} тг\n"
                f"<b>🆔 ID:</b> {lot.get('trd_buy_number_anno')}"
            )

        elif match_type == "announcement":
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
                f"📢 <b>Объявление из избранного</b>\n\n"
                f"📌 <b>Название:</b>\n{announcement.get('name_ru', '—')}\n\n"
                f"📅 <b>Подача заявок:</b>\nс <code>{announcement.get('start_date', '—')}</code> до <code>{announcement.get('end_date', '—')}</code>\n"
                f"💰 <b>Сумма:</b> <code>{announcement.get('total_sum', '—')} ₸</code>\n"
                f"🌍 <b>Регион:</b> {region_name}\n"
                f"🆔 <b>ID:</b> <code>{announcement.get('number_anno', '—')}</code>\n"
                f"🏷 <b>Признаки:</b> {signs}"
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

        await callback.message.edit_text(text, reply_markup=buttons, parse_mode='HTML')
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

#######################################################


@user_router.callback_query(F.data.startswith("get_spec:"))
async def handle_get_spec(callback: CallbackQuery, bot):
    tender_id = callback.data.split(":")[1]
    
    stages = {
        "cookies": {"text": "Получение куки", "icon": "⚪️"},
        "page_load": {"text": "Загрузка страницы документов", "icon": "⚪️"},
        "file_search": {"text": "Поиск технической спецификации", "icon": "⚪️"},
        "modal_fetch": {"text": "Загрузка списка файлов", "icon": "⚪️"},
        "url_extract": {"text": "Извлечение ссылки на файл", "icon": "⚪️"},
        "download": {"text": "Скачивание файла", "icon": "⚪️"},
        "send": {"text": "Отправка файла", "icon": "⚪️"},
    }

    def generate_progress_text(current_stage_key=None, final_message: str | None = None):
        if final_message:
            return final_message

        lines = [f"📊 **Статус загрузки спецификации для тендера** `{tender_id}`:\n"]
        for key, stage in stages.items():
            icon = stage["icon"]
            if key == current_stage_key:
                icon = "🔄"
            lines.append(f"{icon} {stage['text']}")
        return "\n".join(lines)

    progress_msg = await callback.message.answer(
        generate_progress_text(current_stage_key="cookies"),
        parse_mode="Markdown"
    )

    async def progress_update(stage_key: str | None = None, status_icon: str = "🔄", message_override: str | None = None):
        if message_override: 
            new_text = message_override
        else: 
            if stage_key in stages:
                if status_icon == "✅" or status_icon == "❌":
                     stages[stage_key]["icon"] = status_icon
            new_text = generate_progress_text(current_stage_key=stage_key if status_icon == "🔄" else None)
        
        try:
            await bot.edit_message_text(
                chat_id=callback.from_user.id,
                message_id=progress_msg.message_id,
                text=new_text,
                parse_mode="Markdown"
            )
        except TelegramBadRequest as e:
            if "message is not modified" not in str(e):
                log(f"[SPEC] Ошибка при редактировании сообщения: {e}", level="warning")
            pass
        except Exception as e:
            log(f"[SPEC] Неизвестная ошибка при редактировании сообщения: {e}", level="error")
            pass

    file_path = None
    try:
        # Вызываем get_specification_file, передавая в нее нашу progress_update
        file_path = await get_specification_file(tender_id, progress_callback=progress_update)

        if not file_path or not os.path.exists(file_path):
            # Этап уже был помечен как ошибка внутри get_specification_file
            await progress_update(message_override=f"❌ **Не удалось получить спецификацию для тендера** `{tender_id}`. Возможно, она отсутствует или произошла ошибка.")
            return

        await progress_update("send", "🔄") # Помечаем "Отправка файла" как текущий
        document = FSInputFile(file_path)
        await bot.send_document(chat_id=callback.from_user.id, document=document)
        
        await progress_update("send", "✅") # Помечаем "Отправка файла" как завершенный
        await progress_update(message_override=f"✅ **Спецификация для тендера** `{tender_id}` **успешно отправлена!**")

    except Exception as e:
        log(f"[SPEC] Ошибка при отправке спецификации для ID={tender_id}: {e}", level="error")
        current_stage = next((s for s_key, s in stages.items() if s["icon"] == "🔄"), None)
        if current_stage:
            current_stage_key = next((k for k, s in stages.items() if s["text"] == current_stage["text"]), None)
            if current_stage_key:
                await progress_update(current_stage_key, "❌")
        
        await progress_update(message_override=f"⚠️ **Произошла ошибка при получении спецификации для тендера** `{tender_id}`. Пожалуйста, попробуйте еще раз позже.")

    finally:
        if file_path and os.path.exists(file_path):
            os.remove(file_path)

