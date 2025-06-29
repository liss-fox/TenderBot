from aiogram import F, Router
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.filters import StateFilter
from logger import log
from config import ADMIN_IDS 
from aiogram.exceptions import TelegramBadRequest # Для обработки ошибок редактирования сообщений

from db_payment_cards import (
    get_all_active_payment_cards, 
    add_payment_card, 
    get_payment_card_by_id, 
    deactivate_payment_card
)
from keyboards import (
    get_payment_cards_list_keyboard, 
    get_confirmation_keyboard, 
    get_card_details_keyboard
)
from states import CardManagementStates

admin_cards_router = Router()



@admin_cards_router.message(F.text == "💳 Карты", F.from_user.id.in_(ADMIN_IDS))
@admin_cards_router.callback_query(F.data == "admin_cards_menu", F.from_user.id.in_(ADMIN_IDS))
async def show_payment_cards_menu(update: Message | CallbackQuery, state: FSMContext):
    admin_id = update.from_user.id
    log(f"INFO: Админ {admin_id} запросил меню управления платежными картами.", level="info")

    if isinstance(update, CallbackQuery):
        await update.answer()
        message_to_edit = update.message
    else:
        message_to_edit = update
    
    # Получаем все активные карты из БД
    active_cards = await get_all_active_payment_cards()

    # Генерируем клавиатуру с существующими картами и кнопками действий
    keyboard = get_payment_cards_list_keyboard(active_cards)

    response_text = "💳 **Управление платежными картами**\n\n"
    if active_cards:
        response_text += "Выберите карту для просмотра или действия, или добавьте новую:"
    else:
        response_text += "В данный момент нет активных платежных карт. Вы можете добавить новую."

    try:
        if isinstance(update, CallbackQuery) and message_to_edit:
            await message_to_edit.edit_text(response_text, reply_markup=keyboard, parse_mode="Markdown")
        else:
            await message_to_edit.answer(response_text, reply_markup=keyboard, parse_mode="Markdown")
    except Exception as e:
        log(f"ERROR: Не удалось отправить/отредактировать сообщение меню карт для админа {admin_id}: {e}", level="error")
        await message_to_edit.answer("Произошла ошибка при загрузке меню карт. Пожалуйста, попробуйте снова.", parse_mode="Markdown")

    await state.set_state(CardManagementStates.main_menu)
    await state.update_data(current_admin_menu_message_id=message_to_edit.message_id)


@admin_cards_router.callback_query(F.data == "add_new_card_start", StateFilter(CardManagementStates.main_menu), F.from_user.id.in_(ADMIN_IDS))
async def add_new_card_start(callback: CallbackQuery, state: FSMContext):
    """
    Начинает процесс добавления новой платежной карты.
    """
    await callback.answer()
    admin_id = callback.from_user.id
    log(f"INFO: Админ {admin_id} инициировал добавление новой карты.", level="info")

    await callback.message.edit_text(
        "📝 Введите название банка (например, Kaspi Bank, Halyk Bank):",
        reply_markup=None # Убираем кнопки
    )
    await state.set_state(CardManagementStates.adding_bank_name)
    await state.update_data(current_message_id_for_edit=callback.message.message_id) # Сохраняем ID сообщения для редактирования

@admin_cards_router.message(StateFilter(CardManagementStates.adding_bank_name), F.from_user.id.in_(ADMIN_IDS))
async def process_add_bank_name(message: Message, state: FSMContext):
    """
    Обрабатывает ввод названия банка и запрашивает номер карты.
    """
    admin_id = message.from_user.id
    bank_name = message.text.strip()

    if not bank_name:
        await message.answer("Название банка не может быть пустым. Пожалуйста, введите название.")
        return
    
    await state.update_data(new_bank_name=bank_name)
    log(f"INFO: Админ {admin_id} ввел название банка: '{bank_name}'.", level="info")

    await message.answer(
        "🔢 Теперь введите номер карты (только цифры, без пробелов и тире):"
    )
    await state.set_state(CardManagementStates.adding_card_number)

@admin_cards_router.message(StateFilter(CardManagementStates.adding_card_number), F.from_user.id.in_(ADMIN_IDS))
async def process_add_card_number(message: Message, state: FSMContext):
    """
    Обрабатывает ввод номера карты, проверяет его и запрашивает подтверждение.
    """
    admin_id = message.from_user.id
    card_number = message.text.strip()

    # Простая валидация: только цифры, типичная длина карты 16 (или 13-19)
    if not card_number.isdigit() or not (13 <= len(card_number) <= 19):
        await message.answer("Неверный формат номера карты. Пожалуйста, введите только цифры (13-19 символов).")
        return

    data = await state.get_data()
    bank_name = data.get('new_bank_name')

    await state.update_data(new_card_number=card_number)
    log(f"INFO: Админ {admin_id} ввел номер карты (последние 4 цифры): '...{card_number[-4:]}'.", level="info")

    confirmation_text = (
        f"Подтвердите добавление новой карты:\n\n"
        f"🏦 **Банк:** {bank_name}\n"
        f"💳 **Номер карты:** `{card_number}`\n"
    )
    
    confirmation_keyboard = get_confirmation_keyboard() # Используем общую клавиатуру подтверждения

    sent_message = await message.answer(
        confirmation_text,
        parse_mode="Markdown",
        reply_markup=confirmation_keyboard
    )
    await state.update_data(current_message_id_for_edit=sent_message.message_id) # Обновляем ID сообщения для редактирования
    await state.set_state(CardManagementStates.confirming_add_card)

@admin_cards_router.callback_query(StateFilter(CardManagementStates.confirming_add_card), F.data.in_({"confirm_action", "cancel_action"}), F.from_user.id.in_(ADMIN_IDS))
async def handle_add_card_confirmation(callback: CallbackQuery, state: FSMContext):
    """
    Обрабатывает подтверждение или отмену добавления новой карты.
    """
    await callback.answer()
    admin_id = callback.from_user.id
    data = await state.get_data()
    message_id_to_edit = data.get('current_message_id_for_edit')

    response_text = ""
    if callback.data == "confirm_action":
        bank_name = data.get('new_bank_name')
        card_number = data.get('new_card_number')

        if not bank_name or not card_number:
            response_text = "⚠️ Ошибка: Данные для добавления карты утеряны. Пожалуйста, попробуйте снова."
            log(f"ERROR: Админ {admin_id} подтвердил добавление, но данные карты не найдены в state.", level="error")
        else:
            new_card_id = await add_payment_card(bank_name, card_number) # Вызов функции БД
            if new_card_id:
                response_text = f"✅ Карта '{bank_name}' (...{card_number[-4:]}) успешно добавлена (ID: {new_card_id})."
                log(f"INFO: Админ {admin_id} успешно добавил карту {new_card_id}.", level="info")
            else:
                response_text = "❌ Произошла ошибка при добавлении карты в базу данных."
                log(f"ERROR: Админ {admin_id} не смог добавить карту в БД.", level="error")
    else:
        response_text = "❌ Добавление карты отменено."
        log(f"INFO: Админ {admin_id} отменил добавление карты.", level="info")
    
    # Редактируем сообщение с подтверждением/отменой
    try:
        if message_id_to_edit:
            await callback.bot.edit_message_text(
                chat_id=callback.message.chat.id,
                message_id=message_id_to_edit,
                text=response_text,
                parse_mode="Markdown",
                reply_markup=None # Убираем кнопки
            )
        else:
            await callback.message.answer(response_text, parse_mode="Markdown")
    except TelegramBadRequest:
        await callback.message.answer(response_text, parse_mode="Markdown")

    # Возвращаемся в главное меню управления картами
    await show_payment_cards_menu(callback, state) # Передаем callback, чтобы он мог использовать message из него


@admin_cards_router.callback_query(F.data.startswith("view_card_details:"), StateFilter(CardManagementStates.main_menu), F.from_user.id.in_(ADMIN_IDS))
async def view_card_details(callback: CallbackQuery, state: FSMContext):
    """
    Отображает детали выбранной платежной карты и опции для её удаления.
    """
    await callback.answer()
    admin_id = callback.from_user.id
    
    _, card_id_str = callback.data.split(":", 1)
    card_id = int(card_id_str)

    log(f"INFO: Админ {admin_id} запросил детали карты ID {card_id}.", level="info")

    card_info = await get_payment_card_by_id(card_id)

    if not card_info:
        await callback.message.edit_text("⚠️ Ошибка: Карта не найдена или уже удалена.", reply_markup=None)
        await show_payment_cards_menu(callback, state) # Возвращаемся в меню
        await state.clear() # Очищаем состояние, так как карта не найдена
        log(f"ERROR: Админ {admin_id} попытался просмотреть несуществующую карту ID {card_id}.", level="error")
        return
    
    response_text = (
        f"💳 **Детали Платежной Карты**\n\n"
        f"**ID Карты:** `{card_info['id']}`\n"
        f"**Банк:** {card_info['bank_name']}\n"
        f"**Номер карты:** `{card_info['card_number']}`\n"
        f"**Активна:** {'✅ Да' if card_info['is_active'] else '❌ Нет'}\n"
    )

    keyboard = get_card_details_keyboard(card_id)

    try:
        await callback.message.edit_text(
            response_text,
            parse_mode="Markdown",
            reply_markup=keyboard
        )
    except TelegramBadRequest as e:
        log(f"WARNING: Не удалось отредактировать сообщение с деталями карты для админа {admin_id}, отправляем новое: {e}", level="warning")
        await callback.message.answer(response_text, parse_mode="Markdown", reply_markup=keyboard)
    
    await state.set_state(CardManagementStates.viewing_card_details)
    # Сохраняем ID карты, которую просматриваем, в состоянии для последующих действий (например, удаления)
    await state.update_data(current_viewing_card_id=card_id)
    await state.update_data(current_message_id_for_edit=callback.message.message_id) # Сохраняем ID сообщения для редактирования
