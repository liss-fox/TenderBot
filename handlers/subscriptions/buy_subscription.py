from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext

from config import PAY_CARD_NUMBER, BANK_NAME
from states import UserSubscription
from db_subscriptions import (
    get_available_subscription_types_for_user,
    get_prices_for_subscription_type_user,
    get_subscription_price_details,
    save_pending_operation,
    delete_pending_operation,
    get_pending_operation,
    get_subscription_price_info,
    get_subscription_type_info,
    add_user_subscription
)
from db import (
    get_full_user_info_by_telegram_id,
    has_user_used_trial_subscription,
    get_all_subscriptions_data
)
from db_payment_cards import (
    get_formatted_payment_cards_info
)
from keyboards import (
    get_available_subscription_types_keyboard,
    get_subscription_prices_keyboard,
    get_purchase_confirmation_keyboard,
    get_back_to_subscription_menu_keyboard # <-- Новая универсальная клавиатура назад
)
from notifications import notify_admin_about_payment_proof
from logger import log


buy_subscription_router = Router()


@buy_subscription_router.callback_query(F.data == "buy_paid_subscription")
async def handle_buy_paid_subscription(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await start_buy_subscription(callback, state) # Передаем callback, чтобы сохранить контекст

@buy_subscription_router.callback_query(F.data == "activate_trial_from_reg")
async def handle_activate_trial_from_registration(callback: CallbackQuery, state: FSMContext):
    await callback.answer("Активация пробной подписки...")
    telegram_user_id = callback.from_user.id
    user_info = await get_full_user_info_by_telegram_id(telegram_user_id)
    if not user_info:
        log(f"ERROR: No user info found for telegram_user_id: {telegram_user_id} when activating trial from registration.", level="error")
        await callback.message.edit_text("Произошла внутренняя ошибка. Пожалуйста, попробуйте позже.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return
    internal_user_id = user_info['id']
    await state.update_data(internal_user_id=internal_user_id) # Устанавливаем internal_user_id в состояние
    
    # Теперь вызываем существующую логику активации
    await activate_trial_subscription(callback, state)

async def start_buy_subscription(update: Message | CallbackQuery, state: FSMContext):
    if isinstance(update, CallbackQuery):
        await update.answer()
        message = update.message
        try:
            await message.edit_reply_markup(reply_markup=None)
        except Exception as e:
            log(f"WARNING: Could not edit message reply markup in start_buy_subscription (CallbackQuery): {e}", level="warning")
    else:
        message = update
    
    telegram_user_id = update.from_user.id
    user_info = await get_full_user_info_by_telegram_id(telegram_user_id)
    if not user_info:
        log(f"ERROR: No user info found for telegram_user_id: {telegram_user_id} when starting buy subscription.", level="error")
        await message.answer("Произошла внутренняя ошибка. Пожалуйста, попробуйте позже.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return
    internal_user_id = user_info['id']
    await state.update_data(internal_user_id=internal_user_id)

    has_used_trial = await has_user_used_trial_subscription(internal_user_id)
    show_trial_option = not has_used_trial

    types = await get_available_subscription_types_for_user(show_trial_option)

    if not types:
        await message.answer(
            "В данный момент нет доступных подписок для покупки.",
            reply_markup=get_back_to_subscription_menu_keyboard() # Используем новую клавиатуру
        )
        await state.clear() 
        return

    keyboard = get_available_subscription_types_keyboard(types)
    await message.answer( # Используем message.answer, так как это может быть новый вход по команде
        "Выберите тип подписки:",
        reply_markup=keyboard
    )
    await state.set_state(UserSubscription.choosing_subscription_type)
    await state.update_data(prev_user_callback_data="back_to_user_main_subscription_menu")


@buy_subscription_router.callback_query(UserSubscription.choosing_subscription_type, F.data.startswith("select_sub_type:"))
async def select_subscription_type(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    subscription_type_id = int(callback.data.split(":")[1])

    if subscription_type_id == 1:
        await activate_trial_subscription(callback, state)
        return

    prices = await get_prices_for_subscription_type_user(subscription_type_id)
    if not prices:
        await callback.message.edit_text(
            "Для этого типа подписки пока нет доступных ценовых предложений. Пожалуйста, выберите другой.",
            reply_markup=get_back_to_subscription_menu_keyboard() # Используем новую клавиатуру
        )
        await state.clear()
        return

    # Если это находится внутри async def функции:
    available_types = await get_available_subscription_types_for_user()
    selected_type_info = next((t for t in available_types if t['id'] == subscription_type_id), None)
    
    type_name = selected_type_info['name'] if selected_type_info else "Выбранная подписка"
    type_description = selected_type_info['description'] if selected_type_info and selected_type_info['description'] else "Описание отсутствует."
    word_limit = selected_type_info['word_limit'] if selected_type_info else "N/A"

    keyboard = get_subscription_prices_keyboard(prices, subscription_type_id)
    await callback.message.edit_text(
        f"**{type_name}**\n"
        f"_{type_description}_\n"
        f"Лимит слов: {word_limit}\n\n"
        f"Выберите срок действия и цену:",
        reply_markup=keyboard,
        parse_mode="Markdown"
    )
    await state.update_data(selected_subscription_type_id=subscription_type_id)
    await state.update_data(prev_user_callback_data="back_to_select_sub_type")
    await state.set_state(UserSubscription.choosing_duration_and_price)
    

@buy_subscription_router.callback_query(UserSubscription.choosing_duration_and_price, F.data == "back_to_select_sub_type")
async def back_from_duration_selection(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    
    data = await state.get_data()
    internal_user_id = data.get('internal_user_id')

    if not internal_user_id:
        log(f"ERROR: internal_user_id not found in state when returning from duration selection, Telegram ID: {callback.from_user.id}", level="error")
        await callback.message.edit_text("Произошла ошибка. Пожалуйста, попробуйте снова.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return

    has_used_trial = await has_user_used_trial_subscription(internal_user_id)
    show_trial_option = not has_used_trial
    
    types = await get_available_subscription_types_for_user(include_trial=show_trial_option) 

    if not types:
        await callback.message.edit_text(
            "В данный момент нет доступных подписок для покупки.",
            reply_markup=get_back_to_subscription_menu_keyboard()
        )
        await state.clear()
        return

    keyboard = get_available_subscription_types_keyboard(types)
    await callback.message.edit_text(
        "Выберите тип подписки:",
        reply_markup=keyboard
    )
    
    await state.set_state(UserSubscription.choosing_subscription_type)
    await state.update_data(prev_user_callback_data="back_to_user_main_subscription_menu") # Обновляем prev_user_callback_data для этого состояния




@buy_subscription_router.callback_query(UserSubscription.choosing_duration_and_price, F.data.startswith("select_price:"))
async def confirm_purchase_details(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    price_id = int(callback.data.split(":")[1])

    price_details = await get_subscription_price_details(price_id)
    if not price_details:
        log(f"Error getting price details for price_id: {price_id}", level="error")
        await callback.message.edit_text(
            "Произошла ошибка при получении деталей подписки. Пожалуйста, попробуйте еще раз.",
            reply_markup=get_back_to_subscription_menu_keyboard() # Используем новую клавиатуру
        )
        await state.clear()
        return

    await state.update_data(
        selected_price_id=price_id,
        selected_sub_name=price_details['subscription_name'],
        selected_duration_days=price_details['duration_days'],
        selected_price=price_details['price']
    )

    confirmation_text = (
        f"✅ **Подтверждение покупки**\n\n"
        f"💎 Подписка: **{price_details['subscription_name']}**\n"
        f"🗓 Срок действия: {price_details['duration_days']} дней\n"
        f"💰 Цена: {price_details['price']} тг\n\n"
        f"Пожалуйста, убедитесь, что все верно, прежде чем продолжить."
    )

    await callback.message.edit_text(
        confirmation_text,
        reply_markup=get_purchase_confirmation_keyboard(),
        parse_mode="Markdown"
    )
    await state.set_state(UserSubscription.confirming_purchase)


@buy_subscription_router.callback_query(UserSubscription.confirming_purchase, F.data == "proceed_to_payment")
async def send_payment_instructions(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    selected_price = data.get('selected_price')
    selected_price_id = data.get('selected_price_id')
    internal_user_id = data.get('internal_user_id')

    if not internal_user_id or not selected_price or not selected_price_id:
        log(f"ERROR: Missing data for pending purchase. User: {callback.from_user.id}, Data: {data}", level="error")
        await callback.message.edit_text("Произошла ошибка при подготовке к оплате. Попробуйте начать сначала.", reply_markup=get_back_to_subscription_menu_keyboard()) # Используем новую клавиатуру
        await state.clear()
        return
    
    price_details = await get_subscription_price_details(selected_price_id)
    if not price_details:
        log(f"ERROR: Could not find price details for selected_price_id: {selected_price_id}. User: {callback.from_user.id}", level="error")
        await callback.message.edit_text("Ошибка: Не удалось получить данные о выбранной подписке. Попробуйте начать сначала.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return

    calculated_duration_days = price_details['duration_days']

    await save_pending_operation(
        user_id=internal_user_id,
        operation_type='purchase',
        target_subscription_price_id=selected_price_id,
        amount_to_pay=float(selected_price),
        calculated_duration_days=calculated_duration_days,
        current_user_subscription_id=None,
        remaining_value=None
    )

    payment_cards_info = await get_formatted_payment_cards_info()

    payment_instructions = (
        f"💳 **Для оплаты переведите {selected_price} тг на одну из следующих карт:**\n\n"
        f"{payment_cards_info}\n" # Вставляем информацию о картах
        f"**Важно:** После перевода, пожалуйста, **пришлите скриншот или PDF-файл чека** в этот чат. "
        f"Администратор проверит ваш платеж и активирует подписку."
    )

    await callback.message.edit_text(
        payment_instructions,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_payment")]
        ]),
        parse_mode="Markdown"
    )
    await state.set_state(UserSubscription.waiting_for_payment_proof)
    await state.update_data(selected_price_id_for_purchase=selected_price_id)


@buy_subscription_router.callback_query(UserSubscription.confirming_purchase, F.data == "cancel_payment")
@buy_subscription_router.callback_query(UserSubscription.waiting_for_payment_proof, F.data == "cancel_payment")
async def cancel_purchase_process(callback: CallbackQuery, state: FSMContext):
    await callback.answer("Покупка отменена.")
    data = await state.get_data()
    internal_user_id = data.get('internal_user_id')
    if internal_user_id:
        await delete_pending_operation(internal_user_id, operation_type='purchase')
        log(f"Pending purchase for user {internal_user_id} cancelled and removed from DB.", level="info")

    await callback.message.edit_text(
        "Вы отменили процесс покупки подписки.",
        reply_markup=get_back_to_subscription_menu_keyboard(),
        parse_mode="Markdown"
    )
    await state.clear()


@buy_subscription_router.message(UserSubscription.waiting_for_payment_proof, (F.photo | F.document))
async def handle_payment_proof(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    internal_user_id = data.get('internal_user_id')
    
    if not internal_user_id:
        log(f"ERROR: No internal_user_id in state for payment proof. User: {message.from_user.id}", level="error")
        await message.answer("Произошла ошибка при обработке чека. Пожалуйста, попробуйте начать процесс покупки заново.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return

    pending_operation = await get_pending_operation(internal_user_id, operation_type='purchase')

    if not pending_operation:
        await message.answer("У вас нет активной ожидающей покупки подписки. Пожалуйста, начните процесс заново.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return

    price_info = await get_subscription_price_info(pending_operation['target_subscription_price_id'])
    if not price_info:
        log(f"ERROR: Price info not found for pending purchase target_subscription_price_id: {pending_operation['target_subscription_price_id']} for user {internal_user_id}", level="error")
        await message.answer("Ошибка: не удалось найти детали выбранной подписки. Пожалуйста, выберите тариф заново.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return
    
    type_info = await get_subscription_type_info(price_info['subscription_type_id'])
    if not type_info:
        log(f"ERROR: Type info not found for subscription_type_id: {price_info['subscription_type_id']} for user {internal_user_id}", level="error")
        await message.answer("Ошибка: не удалось найти тип подписки. Пожалуйста, выберите тариф заново.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return


    user_telegram_id = message.from_user.id
    user_full_name = message.from_user.full_name
    user_username = message.from_user.username if message.from_user.username else "нет"

    await notify_admin_about_payment_proof(
        bot=bot,
        user_telegram_id=user_telegram_id,
        user_full_name_telegram=user_full_name,
        user_username_telegram=user_username,
        operation_type='purchase',
        subscription_name=type_info['name'], 
        duration_days=price_info['duration_days'],
        price_amount=pending_operation['amount_to_pay'],
        message_with_proof=message,
        target_price_id=pending_operation['target_subscription_price_id'],
    )

    await message.answer("✅ Ваш чек отправлен на проверку администратору. Ожидайте подтверждения!")
    await state.clear()


async def activate_trial_subscription(callback: CallbackQuery, state: FSMContext):
    await callback.answer("Активация пробной подписки...", show_alert=False)
    
    data = await state.get_data()
    internal_user_id = data.get('internal_user_id')

    if not internal_user_id:
        log(f"ERROR: internal_user_id не найден в state для активации пробной подписки, Telegram ID: {callback.from_user.id}", level="error")
        await callback.message.edit_text("Произошла ошибка при получении данных пользователя. Пожалуйста, попробуйте снова.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return
    
    # Повторная проверка на всякий случай
    if await has_user_used_trial_subscription(internal_user_id):
        log(f"WARNING: Пользователь {internal_user_id} пытался повторно активировать пробную подписку.", level="warning")
        await callback.message.edit_text(
            "Вы уже использовали пробную подписку. Пожалуйста, выберите другую опцию.",
            reply_markup=get_back_to_subscription_menu_keyboard()
        )
        await state.clear()
        return
    
    all_subscription_prices = await get_all_subscriptions_data()
    trial_price_details = next(
        (p for p in all_subscription_prices if p['subscription_type_id'] == 1 and p['price'] == 0),
        None
    )

    if not trial_price_details:
        log(f"ERROR: Активные данные для пробной подписки (type_id=1, price=0) не найдены в БД. Убедитесь, что есть запись 'trial' с ценой 0.", level="error")
        await callback.message.edit_text("Произошла ошибка: не найдены данные пробной подписки. Пожалуйста, свяжитесь с поддержкой.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()
        return

    # Активируем пробную подписку
    success = await add_user_subscription(
        user_id=internal_user_id,
        subscription_price_id=trial_price_details['subscription_price_id'], # Передаем ID цены пробной подписки
        operation_type='trial', # Тип операции "trial"
        effective_duration_days=trial_price_details['duration_days'] # Передаем длительность из найденной записи
    )

    if success:
        await callback.message.edit_text(
            f"🎉 Поздравляем! Ваша пробная подписка на {trial_price_details['duration_days']} дней успешно активирована.\n"
            f"Начните использовать бот и наслаждайтесь всеми возможностями!"
        )
        await state.clear() # Очищаем состояние
    else:
        await callback.message.edit_text("Произошла ошибка при активации пробной подписки. Пожалуйста, попробуйте позже.", reply_markup=get_back_to_subscription_menu_keyboard())
        await state.clear()