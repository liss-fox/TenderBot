from aiogram import F, Router
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.filters import StateFilter
from logger import log
from config import ADMIN_IDS 
from states import PriceEditing, WordLimitEditing

admin_tariffs_router = Router()

from db import (
    get_all_subscriptions_data, 
    update_subscription_price 
)
from db_subscriptions import (
    get_subscription_types_for_admin,
    get_prices_for_subscription_type,
    update_subscription_type_word_limit
)
from keyboards import (
    get_admin_price_menu_keyboard, 
    get_subscription_types_keyboard, 
    get_subscription_durations_keyboard, 
    get_confirmation_keyboard
)



@admin_tariffs_router.message(F.text == "⚙️ Настройка тарифов")
@admin_tariffs_router.callback_query(F.data == "admin_prices_menu")
async def show_admin_price_menu(update: Message | CallbackQuery, state: FSMContext):
    if isinstance(update, Message):
        chat_id = update.chat.id
        message = update
    else: # It's a CallbackQuery
        await update.answer() # Answer the callback query to remove the loading spinner
        chat_id = update.message.chat.id
        message = update.message # Get the message object from the callback query

    sent_message = await message.answer("Выберите действие:", reply_markup=get_admin_price_menu_keyboard())
    await state.update_data(current_admin_menu_message_id=sent_message.message_id)


@admin_tariffs_router.callback_query(F.data == "show_all_prices")
async def show_all_subscriptions_for_admin_callback(callback: CallbackQuery):
    await callback.answer()
    subscriptions_data = await get_all_subscriptions_data()

    if not subscriptions_data:
        await callback.message.answer("В базе данных пока нет информации о подписках.")
        return

    response_message = "📊 **Доступные Подписки и Цены:**\n\n"
    current_subscription_name = None

    for row in subscriptions_data:
        if row['subscription_name'] != current_subscription_name:
            if current_subscription_name is not None:
                response_message += "\n"
            response_message += f"✨ **{row['subscription_name']}**\n"
            response_message += f"   _Описание:_ {row['subscription_description']}\n"
            response_message += f"   _Лимит слов:_ {row['word_limit']}\n"
            current_subscription_name = row['subscription_name']

        display_price = f"{row['price']} тг"

        response_message += (
            f"   - Срок: {row['duration_days']} дней | Цена: {display_price}\n"
        )

    await callback.message.answer(response_message, parse_mode="Markdown")

# --- Начать процесс редактирования цен (шаг 1: выбор типа подписки) ---
@admin_tariffs_router.callback_query(F.data == "edit_prices_start")
async def choose_subscription_type(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    types = await get_subscription_types_for_admin()

    if not types:
        await callback.message.edit_text("Типы подписок не найдены.", reply_markup=None) 
        await state.clear()
        return

    keyboard = get_subscription_types_keyboard(types)

    await callback.message.edit_text(
        "Выберите тип подписки для редактирования:",
        reply_markup=keyboard
    )

    await state.update_data(current_message_id=callback.message.message_id)
    await state.set_state(PriceEditing.choosing_subscription_type)


# --- Выбор срока подписки (шаг 2) ---
@admin_tariffs_router.callback_query(PriceEditing.choosing_subscription_type, F.data.startswith("edit_sub_type:"))
async def choose_duration(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    subscription_type_id = int(callback.data.split(":")[1])

    selected_type_data = next((t for t in await get_subscription_types_for_admin() if t['id'] == subscription_type_id), None)
    if not selected_type_data:
        await callback.message.edit_text("Ошибка: Тип подписки не найден.", reply_markup=None)
        await state.clear()
        return

    prices = await get_prices_for_subscription_type(subscription_type_id)

    if not prices:
        await callback.message.edit_text(
            f"Для подписки '{selected_type_data['name']}' нет ценовых предложений.",
            reply_markup=None #
        )
        await state.clear()

        types = await get_subscription_types_for_admin()
        keyboard = get_subscription_types_keyboard(types)
        await callback.message.answer(
            "Пожалуйста, выберите другой тип подписки или отмените действие:",
            reply_markup=keyboard
        )
        await state.set_state(PriceEditing.choosing_subscription_type) 
        return

    keyboard = get_subscription_durations_keyboard(prices, selected_type_data['name'])
    await callback.message.edit_text(
        f"Выберите срок для '{selected_type_data['name']}':",
        reply_markup=keyboard
    )
    await state.update_data(selected_subscription_type_id=subscription_type_id)
    await state.update_data(prev_callback_data="edit_prices_start")
    await state.set_state(PriceEditing.choosing_duration)


# --- Ввод новой цены (шаг 3) ---
@admin_tariffs_router.callback_query(PriceEditing.choosing_duration, F.data.startswith("edit_price:"))
async def ask_for_new_price(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    price_id = int(callback.data.split(":")[1])

    data = await state.get_data()
    selected_subscription_type_id = data.get('selected_subscription_type_id')

    prices = await get_prices_for_subscription_type(selected_subscription_type_id)
    selected_price_item = next((p for p in prices if p['id'] == price_id), None)

    if not selected_price_item:
        await callback.message.edit_text("Ошибка: Ценовое предложение не найдено.", reply_markup=None)
        await state.clear()
        return

    await state.update_data(
        editing_price_id=price_id,
        old_price_value=selected_price_item['price'],
        duration_days=selected_price_item['duration_days']
    )

    await callback.message.edit_text(
        f"Текущая цена для {selected_price_item['duration_days']} дней: "
        f"**{selected_price_item['price']} TG**\n\n"
        "Введите новую цену (только целое число):",
        parse_mode="Markdown",
        reply_markup=None 
    )

    await state.update_data(prev_callback_data=f"edit_sub_type:{selected_subscription_type_id}")
    await state.set_state(PriceEditing.entering_new_price)


# --- Обработка ввода новой цены (шаг 4) ---
@admin_tariffs_router.message(PriceEditing.entering_new_price)
async def process_new_price_input(message: Message, state: FSMContext):
    try:
        new_price = int(message.text)
        if new_price < 0:
            await message.answer("Цена не может быть отрицательной. Пожалуйста, введите положительное целое число.")
            return
    except ValueError:
        await message.answer("Неверный формат. Пожалуйста, введите только целое число для новой цены.")
        return

    data = await state.get_data()
    old_price_value = data['old_price_value']
    duration_days = data['duration_days']

    await state.update_data(new_price_value=new_price)

    confirmation_keyboard = get_confirmation_keyboard()

    sent_message = await message.answer(
        f"Подтвердите изменение цены для {duration_days} дней:\n"
        f"Старая цена: **{old_price_value} TG**\n"
        f"Новая цена: **{new_price} TG**\n",
        reply_markup=confirmation_keyboard,
        parse_mode="Markdown"
    )
    await state.update_data(current_message_id=sent_message.message_id)
    await state.set_state(PriceEditing.confirming_price_change)


# --- Подтверждение или отмена (шаг 5) ---
@admin_tariffs_router.callback_query(PriceEditing.confirming_price_change, F.data.in_({"confirm_price_change", "cancel_price_change"}))
async def handle_price_confirmation(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    message_to_edit_id = data.get('current_message_id') # Получаем ID сообщения для редактирования

    if callback.data == "confirm_price_change":
        price_id = data['editing_price_id']
        new_price = data['new_price_value']
        duration_days = data['duration_days']

        try:
            if update_subscription_price(price_id, new_price):
                text = f"Цена для {duration_days} дней успешно обновлена на **{new_price} TG**."
            else:
                text = "Произошла ошибка при обновлении цены."
            if message_to_edit_id:
                await callback.bot.edit_message_text(
                    chat_id=callback.message.chat.id,
                    message_id=message_to_edit_id,
                    text=text,
                    parse_mode="Markdown",
                    reply_markup=None # Убираем клавиатуру после действия
                )
            else:
                await callback.message.answer(text, parse_mode="Markdown") # Ответ, если не удалось отредактировать
        except TelegramBadRequest:
            await callback.message.answer(text, parse_mode="Markdown") # Если сообщение не изменилось или старое
    else: # Отмена
        text = "Изменение цены отменено."
        try:
            if message_to_edit_id:
                await callback.bot.edit_message_text(
                    chat_id=callback.message.chat.id,
                    message_id=message_to_edit_id,
                    text=text,
                    reply_markup=None
                )
            else:
                await callback.message.answer(text)
        except TelegramBadRequest:
             await callback.message.answer(text)

    await callback.message.answer("Операция завершена. Выберите следующее действие:", reply_markup=get_admin_price_menu_keyboard())
    await state.clear()



#####################################################



# --- Начать процесс редактирования лимита слов (шаг 1: выбор типа подписки) ---
@admin_tariffs_router.callback_query(F.data == "edit_words_count_start", F.from_user.id.in_(ADMIN_IDS))
async def start_edit_word_limit(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    
    types = await get_subscription_types_for_admin() 

    if not types:
        await callback.message.edit_text("Типы подписок не найдены.", reply_markup=None) 
        await state.clear()
        return

    keyboard = get_subscription_types_keyboard(types, prefix="edit_word_limit_type")

    await callback.message.edit_text(
        "Выберите тип подписки, для которого хотите изменить лимит слов:",
        reply_markup=keyboard
    )

    await state.update_data(current_message_id=callback.message.message_id)
    await state.set_state(WordLimitEditing.choosing_subscription_type)


# --- Шаг 2: Обработка выбора типа подписки для изменения лимита слов ---
@admin_tariffs_router.callback_query(WordLimitEditing.choosing_subscription_type, F.data.startswith("edit_word_limit_type:"))
async def choose_word_limit_subscription_type_callback(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    subscription_type_id = int(callback.data.split(":")[1])

    # Получаем все типы подписок, чтобы найти выбранный
    all_types = await get_subscription_types_for_admin()
    selected_type_data = next((t for t in all_types if t['id'] == subscription_type_id), None)

    if not selected_type_data:
        await callback.message.edit_text("Ошибка: Тип подписки не найден.", reply_markup=None)
        await state.clear()
        log(f"ERROR: Админ {callback.from_user.id} выбрал несуществующий тип подписки {subscription_type_id} для изменения лимита слов.", level="error")
        return

    # Сохраняем ID выбранного типа подписки и его текущий лимит слов
    await state.update_data(
        selected_subscription_type_id=subscription_type_id,
        old_word_limit=selected_type_data['word_limit'],
        subscription_type_name=selected_type_data['name']
    )

    await callback.message.edit_text(
        f"Текущий лимит слов для подписки **'{selected_type_data['name']}'**: "
        f"**{selected_type_data['word_limit']}**\n\n"
        "Введите новый лимит слов (только целое положительное число):",
        parse_mode="Markdown",
        reply_markup=None # Убираем кнопки
    )

    await state.set_state(WordLimitEditing.entering_new_word_limit)
    log(f"INFO: Админ {callback.from_user.id} выбрал тип подписки {selected_type_data['name']} ({subscription_type_id}) для изменения лимита слов.", level="info")


# --- Шаг 3: Обработка ввода нового лимита слов ---
@admin_tariffs_router.message(WordLimitEditing.entering_new_word_limit, F.from_user.id.in_(ADMIN_IDS))
async def process_new_word_limit_input(message: Message, state: FSMContext):
    try:
        new_word_limit = int(message.text)
        if new_word_limit < 0: # Лимит не может быть отрицательным
            await message.answer("Лимит слов не может быть отрицательным. Пожалуйста, введите положительное целое число.")
            return
    except ValueError:
        await message.answer("Неверный формат. Пожалуйста, введите только целое число для нового лимита слов.")
        return

    data = await state.get_data()
    old_word_limit = data['old_word_limit']
    subscription_type_name = data['subscription_type_name']

    await state.update_data(new_word_limit_value=new_word_limit)

    confirmation_keyboard = get_confirmation_keyboard() # Используем уже существующую клавиатуру подтверждения

    sent_message = await message.answer(
        f"Подтвердите изменение лимита слов для **'{subscription_type_name}'**:\n"
        f"Старый лимит: **{old_word_limit}**\n"
        f"Новый лимит: **{new_word_limit}**\n",
        reply_markup=confirmation_keyboard,
        parse_mode="Markdown"
    )
    await state.update_data(current_message_id=sent_message.message_id) # Сохраняем ID сообщения для редактирования
    await state.set_state(WordLimitEditing.confirming_word_limit_change)
    log(f"INFO: Админ {message.from_user.id} ввел новый лимит слов ({new_word_limit}) для {subscription_type_name}.", level="info")


# --- Шаг 4: Подтверждение или отмена изменения лимита слов ---
@admin_tariffs_router.callback_query(WordLimitEditing.confirming_word_limit_change, F.data.in_({"confirm_price_change", "cancel_price_change"}), F.from_user.id.in_(ADMIN_IDS))
async def handle_word_limit_confirmation(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    message_to_edit_id = data.get('current_message_id') # Получаем ID сообщения для редактирования

    subscription_type_id = data['selected_subscription_type_id']
    new_word_limit = data['new_word_limit_value']
    subscription_type_name = data['subscription_type_name']

    text = "" # Инициализация переменной text

    if callback.data == "confirm_price_change": # Используем ту же callback_data для подтверждения
        try:
            if await update_subscription_type_word_limit(subscription_type_id, new_word_limit): # Вызываем асинхронную функцию БД
                text = f"Лимит слов для **'{subscription_type_name}'** успешно обновлен до **{new_word_limit}**."
                log(f"INFO: Админ {callback.from_user.id} подтвердил изменение лимита слов для {subscription_type_name} на {new_word_limit}.", level="info")
            else:
                text = "Произошла ошибка при обновлении лимита слов в базе данных."
                log(f"ERROR: Ошибка БД при обновлении лимита слов для {subscription_type_name} админом {callback.from_user.id}.", level="error")
            
            # Попытка редактировать сообщение
            if message_to_edit_id:
                try:
                    await callback.bot.edit_message_text(
                        chat_id=callback.message.chat.id,
                        message_id=message_to_edit_id,
                        text=text,
                        parse_mode="Markdown",
                        reply_markup=None # Убираем клавиатуру после действия
                    )
                except TelegramBadRequest: # Если сообщение не изменилось или уже было изменено
                    await callback.message.answer(text, parse_mode="Markdown")
            else:
                await callback.message.answer(text, parse_mode="Markdown") # Ответ, если не удалось отредактировать

        except Exception as e:
            text = f"Произошла непредвиденная ошибка при обновлении лимита слов: {e}"
            log(f"CRITICAL ERROR: Непредвиденная ошибка при изменении лимита слов админом {callback.from_user.id}: {e}", level="critical")
            if message_to_edit_id:
                try:
                    await callback.bot.edit_message_text(
                        chat_id=callback.message.chat.id,
                        message_id=message_to_edit_id,
                        text=text,
                        reply_markup=None
                    )
                except TelegramBadRequest:
                    await callback.message.answer(text)
            else:
                await callback.message.answer(text)

    else: # Отмена
        text = "Изменение лимита слов отменено."
        log(f"INFO: Админ {callback.from_user.id} отменил изменение лимита слов.", level="info")
        try:
            if message_to_edit_id:
                await callback.bot.edit_message_text(
                    chat_id=callback.message.chat.id,
                    message_id=message_to_edit_id,
                    text=text,
                    reply_markup=None
                )
            else:
                await callback.message.answer(text)
        except TelegramBadRequest:
             await callback.message.answer(text)

    await callback.message.answer("Операция завершена. Выберите следующее действие:", reply_markup=get_admin_price_menu_keyboard())
    await state.clear() # Очищаем состояние после завершения операции

