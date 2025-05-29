import json
import re
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import StateFilter
from bot_instance import bot

from keyboards import filter_options_keyboard, keyword_filter_menu, user_filters_keyboard, \
    get_matches_keyboard
from db import get_user_filters, get_filter_by_id, create_filter, save_filter_data_by_id, delete_filter_by_id, \
    get_all_keyword_by_filter_id, add_keyword_to_filter, remove_keyword_from_filter, clear_keywords_by_filter_id, \
    get_shown_lots_by_filter_id, get_shown_announcements_by_filter_id
from db import get_lot_by_id, get_announcement_by_id
from filter import find_and_show_initial_matches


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
    filter_entry = get_filter_by_id(filter_id)
    if not filter_entry:
        await callback.message.answer("⚠️ Ошибка: фильтр не найден в базе данных.")
        await state.clear()
        return

    # Получаем ключевые слова из отдельной таблицы
    existing_keywords = get_all_keyword_by_filter_id(filter_id)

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

@user_router.message(StateFilter(FilterStates.keywords_adding, FilterStates.keywords_removing))
async def update_keywords(message: Message, state: FSMContext, bot: bot):
    user_id = message.from_user.id
    raw_input = message.text.strip().lower()
    new_keywords = [kw.strip() for kw in re.split(r"[,.]", raw_input) if kw.strip()]

    if not new_keywords:
        await message.answer("❗ Вы не ввели ни одного ключевого слова.")
        return

    # Получаем имя текущего фильтра
    state_data = await state.get_data()
    filter_id = state_data.get("filter_id")
    if not filter_id:
        await message.answer("⚠️ Ошибка: не удалось определить активный фильтр.")
        await state.clear()
        return

    # Получаем фильтр пользователя
    current_keywords = get_all_keyword_by_filter_id(filter_id)
    current_state = await state.get_state()

    if current_state == FilterStates.keywords_adding.state:
        for kw in new_keywords:
            add_keyword_to_filter(filter_id, kw)

        combined_keywords = get_all_keyword_by_filter_id(filter_id)

        await message.answer(
            f"✅ Ключевые слова обновлены: <b>{', '.join(combined_keywords)}</b>",
            parse_mode="HTML"
        )

        await find_and_show_initial_matches(bot, user_id, filter_id, new_keywords)
        await state.clear()

        #await message.answer("🔧 Вернулись в меню фильтров:", reply_markup=filter_options_keyboard())
        #await state.set_state(FilterStates.filter_param_selection)


    elif current_state == FilterStates.keywords_removing.state:
        removed = []

        for kw in new_keywords:
            if kw in current_keywords:
                remove_keyword_from_filter(filter_id, kw)
                removed.append(kw)

        updated_keywords = get_all_keyword_by_filter_id(filter_id)

        await message.answer(
            f"❌ Удалено: <b>{', '.join(removed)}</b>\n"
            f"📌 Осталось: <b>{', '.join(updated_keywords)}</b>",
            parse_mode="HTML"
        )
        await message.answer("🔧 Вернулись в меню фильтров:", reply_markup=filter_options_keyboard())
        await state.set_state(FilterStates.filter_param_selection)


@user_router.callback_query(F.data == "back_to_filters")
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
    filter = get_filter_by_id(filter_id)

    if not filter:
        await callback.message.answer("⚠️ Ошибка: фильтр не найден.")
        return

    # Сохраняем filter_id и имя в FSM, но не переводим пока в меню редактирования
    await state.update_data(filter_id=filter_id, filter_name=filter["name"])

    keywords = get_all_keyword_by_filter_id(filter_id)

    # Парсим данные фильтра
    data = json.loads(filter.get("filter_data", "{}"))
    regions = data.get("regions", [])
    categories = data.get("categories", [])

    filter_info = (
        f"<b>📂 Фильтр:</b> {filter['name']}\n\n"
        f"<b>🔑 Ключевые слова:</b> {', '.join(keywords) if keywords else '—'}\n"
        f"<b>📍 Регионы:</b> {', '.join(regions) if regions else '—'}\n"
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
    filter = get_filter_by_id(filter_id)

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

        keyboard = get_matches_keyboard(user_id=user_id, filter_id=filter_id, page=page)

        await callback.message.edit_reply_markup(reply_markup=keyboard)
        await callback.answer()  # Убираем часики
    except Exception as e:
        await callback.answer("⚠️ Ошибка при перелистывании.", show_alert=True)
        print(f"[Pagination error] {e}")


@user_router.callback_query(lambda c: c.data.startswith("filter_matches:") and not c.data.startswith("filter_matches_page:"))
async def show_filter_matches(callback: CallbackQuery):
    filter_id = int(callback.data.split(":")[1])
    user_id = callback.from_user.id

    keyboard = get_matches_keyboard(user_id, filter_id, page=1)
    await callback.message.answer(
        text="Совпадения с фильтром:",
        reply_markup=keyboard
    )


@user_router.callback_query(F.data.startswith("show_match:"))
async def show_match_details(callback: CallbackQuery):
    try:
        _, match_type, match_id_str, filter_id_str, page_str = callback.data.split(":")
        match_id = int(match_id_str)
        filter_id = int(filter_id_str)
        page = int(page_str)
        user_id = callback.from_user.id

        # Получаем данные фильтра для отображения имени
        filter_data = get_filter_by_id(filter_id)
        if not filter_data:
            await callback.answer("Фильтр не найден.", show_alert=True)
            return

        # Получаем лот или объявление
        if match_type == "lot":
            lot = get_lot_by_id(match_id)
            if not lot:
                await callback.answer("Лот не найден.", show_alert=True)
                return

            trd_buy_number_anno = lot.get("trd_buy_number_anno", "").split("-")[0]  # предполагаем, что это нужная часть
            link = f"https://goszakup.gov.kz/ru/announce/index/{trd_buy_number_anno}"

            text = (
                f"📦 <b>Детали тендера</b>\n"
                f"🔍 Совпадение с фильтром: <b>{filter_data['name']}</b>\n\n"
                f"<b>📄 Название:</b> {lot.get('name_ru')}\n"
                f"<b>📝 Описание:</b> {lot.get('description_ru')}\n"
                f"<b>👤 Заказчик:</b> {lot.get('customer_name_ru')}\n"
                f"<b>📦 Кол-во:</b> {lot.get('count')}\n"
                f"<b>💰 Сумма:</b> {lot.get('amount')} тг\n"
                f"<b>🆔 ID:</b> {lot.get('id')}"
            )

        elif match_type == "announcement":
            announcement = get_announcement_by_id(match_id)
            if not announcement:
                await callback.answer("Объявление не найдено.", show_alert=True)
                return

            number = announcement.get("number_anno", "").split("-")[0]
            link = f"https://goszakup.gov.kz/ru/announce/index/{number}"

            text = (
                f"📢 <b>Детали объявления</b>\n"
                f"🔍 Совпадение с фильтром: <b>{filter_data['name']}</b>\n\n"
                f"<b>📄 Название:</b> {announcement.get('name_ru')}\n"
                f"<b>📅 Публикация:</b> {announcement.get('publish_date')}\n"
                f"<b>📅 Начало приёма:</b> {announcement.get('start_date')}\n"
                f"<b>💰 Общая сумма:</b> {announcement.get('total_sum')} тг\n"
                f"<b>🆔 ID:</b> {announcement.get('id')}"
            )
        else:
            await callback.answer("Неверный тип совпадения.", show_alert=True)
            return

        # Кнопки
        buttons = [
            [InlineKeyboardButton(text="🔗 Перейти на сайт", url=link)],
            [InlineKeyboardButton(
                text="🔙 Назад",
                callback_data=f"filter_matches_page:{filter_id}:{page}"  # Возврат на текущую страницу
            )]
        ]

        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode='HTML')
    except Exception as e:
        await callback.answer("Ошибка при показе совпадения.", show_alert=True)
        print(f"Ошибка в show_match_details: {e}")

'''

@user_router.callback_query(F.data == "keyword_clear_yes")
async def clear_keywords(callback: CallbackQuery):
    user_id = callback.from_user.id
    filters = get_user_filters(user_id)
    data = json.loads(filters.get("filter_data", "{}")) if filters else {}
    data["keywords"] = []
    save_user_filters(user_id, data)

    await callback.message.edit_text("✅ Все ключевые слова удалены.")
    await callback.message.answer("🔧 Вернулись к меню фильтров:", reply_markup=filter_options_keyboard())



@user_router.callback_query(F.data.startswith("filter_category"))
async def add_category_to_filter(callback: CallbackQuery):
    await callback.answer()


@user_router.callback_query(F.data.startswith("filter_amount"))
async def add_amount_to_filter(callback: CallbackQuery):
    await callback.answer()


@user_router.callback_query(F.data.startswith("filter_region"))
async def add_region_to_filter(callback: CallbackQuery):
    await callback.answer()


@user_router.callback_query(F.data.startswith("filter_status"))
async def add_status_to_filter(callback: CallbackQuery):
    await callback.answer()


@user_router.callback_query(F.data.startswith("filter_dumping"))
async def add_dumping_to_filter(callback: CallbackQuery):
    (await callback.answer()


@user_router.callback_query(F.data.startswith("filter_consulting"))
async def add_consulting_to_filter(callback: CallbackQuery):
    await callback.answer()
'''



'''
@user_router.callback_query(lambda c: c.data.startswith("filter_"), state="awaiting_filter_parameters")
async def handle_filter_buttons(callback: CallbackQuery, state: FSMContext):
    data = callback.data
    if data == "filter_category":
        await callback.message.answer("Сейчас откроем категории...")
        # тут вызываем show_categories()
        await show_categories(callback.message, state)
        return

    await callback.answer("Этот фильтр пока в разработке.")
'''