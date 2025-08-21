from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from datetime import datetime
from config import PAY_CARD_NUMBER, BANK_NAME

from db_subscriptions import (
    get_active_user_subscription,
    get_subscription_type_info,
    get_subscription_prices_by_type,
    get_subscription_price_info,
    save_pending_operation,
    get_pending_operation,
    delete_pending_operation
)
from keyboards import (
    get_renewal_prices_keyboard,
    get_renewal_confirmation_keyboard
)
from db_payment_cards import (
    get_formatted_payment_cards_info
)
from db import get_full_user_info_by_telegram_id, get_internal_user_id_from_telegram_id_db
from notifications import notify_admin_about_payment_proof
from handlers.subscriptions.subscription_menu import handle_subscription_menu
from logger import log

from states import UserSubscription


renew_subscription_router = Router()


@renew_subscription_router.callback_query(F.data.startswith("renew_subscription_"))
async def renew_subscription_handler(callback: CallbackQuery, state: FSMContext):
    user_telegram_id = callback.from_user.id
    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)
    await callback.answer()

    current_subscription = await get_active_user_subscription(internal_user_id)
    if not current_subscription:
        await callback.message.answer("У вас нет активной подписки для продления.")
        await state.clear()
        return

    await state.update_data(
        current_active_subscription_id=current_subscription['id'],
        current_subscription_type_id=current_subscription['subscription_type_id']
    )

    if current_subscription.get('subscription_type_id') == 1:
        log(f"INFO: Пользователь {user_telegram_id} попытался продлить пробную подписку.", level="info")
        await callback.message.edit_text(
            "Пробная подписка не подлежит продлению. "
            "Пожалуйста, выберите другой план, чтобы продолжить использование."
        )
        await state.clear()
        return

    prices = await get_subscription_prices_by_type(current_subscription['subscription_type_id'])

    if not prices:
        await callback.message.answer("Для вашего текущего тарифа нет доступных вариантов продления.")
        await state.clear()
        return

    keyboard = get_renewal_prices_keyboard(prices)

    end_date_obj = datetime.strptime(current_subscription['end_date'], '%Y-%m-%dT%H:%M:%S.%f')

    text = (
        f"Текущий тариф: {current_subscription['subscription_name']}.\n"
        f"Срок действия до: {end_date_obj.strftime('%d.%m.%Y')}.\n\n"
        "Выберите срок, на который хотите продлить подписку:"
    )

    await callback.message.edit_text(text, reply_markup=keyboard)
    await state.set_state(UserSubscription.choosing_renewal_price)


@renew_subscription_router.callback_query(UserSubscription.choosing_renewal_price, F.data.startswith("select_renewal_price:"))
async def select_renewal_price_handler(callback: CallbackQuery, state: FSMContext):
    user_telegram_id = callback.from_user.id
    price_id_str = callback.data.split(":")[1]
    await callback.answer()

    try:
        selected_price_id = int(price_id_str)
    except ValueError:
        await callback.message.answer("Неверный ID цены.")
        return

    state_data = await state.get_data()
    current_subscription_type_id = state_data.get('current_subscription_type_id')
    current_active_subscription_id = state_data.get('current_active_subscription_id')

    if not current_subscription_type_id:
        await callback.message.answer("Произошла ошибка, не удалось определить тип подписки. Пожалуйста, начните заново.")
        await state.clear()
        return

    price_info = await get_subscription_price_info(selected_price_id)
    if not price_info or price_info['subscription_type_id'] != current_subscription_type_id:
        await callback.message.answer("Выбранный срок недоступен для вашего тарифа.")
        return

    type_info = await get_subscription_type_info(current_subscription_type_id)
    
    user_info = await get_full_user_info_by_telegram_id(user_telegram_id)
    if not user_info:
        log(f"ERROR: No user info found for telegram_user_id: {user_telegram_id}", level="error")
        await callback.answer("Произошла внутренняя ошибка. Попробуйте снова.", show_alert=True)
        return
    internal_user_id = user_info['id']

    await save_pending_operation(
        user_id=internal_user_id,
        operation_type='renewal', # <--- Указываем тип операции
        target_subscription_price_id=selected_price_id,
        amount_to_pay=float(price_info['price']), # Для продления это полная цена
        current_user_subscription_id=current_active_subscription_id, # ID текущей подписки для продления
        remaining_value=None, # Для продления оставшаяся стоимость не применяется
        calculated_duration_days=price_info['duration_days'] # <-- ДОБАВЛЕНО: Длительность для продления
    )
    
    await state.update_data(internal_user_id=internal_user_id) # Сохраняем internal_user_id в состояние

    text = (
        f"Вы выбрали продление подписки на тариф:\n"
        f"🧾 {type_info['name']} — {price_info['duration_days']} дней\n"
        f"💰 Стоимость: {price_info['price']} тг\n\n"
        f"Подтвердите оплату:"
    )

    keyboard = get_renewal_confirmation_keyboard()

    await callback.message.edit_text(text, reply_markup=keyboard)
    await state.set_state(UserSubscription.confirming_renewal_purchase)


@renew_subscription_router.callback_query(UserSubscription.confirming_renewal_purchase, F.data == "proceed_to_renewal_payment")
async def proceed_to_renewal_payment_handler(callback: CallbackQuery, state: FSMContext):
    await callback.answer()

    state_data = await state.get_data()
    internal_user_id = state_data.get('internal_user_id')

    if not internal_user_id:
        log(f"Internal user ID not found in state for callback from {callback.from_user.id}", level="error")
        await callback.message.answer("Произошла ошибка. Пожалуйста, попробуйте начать процесс заново.")
        await state.clear()
        return

    # Fetch the pending operation to get the amount to pay
    pending_renewal = await get_pending_operation(internal_user_id, operation_type='renewal')
    if not pending_renewal:
        await callback.message.answer("У вас нет активных ожиданий оплаты продления подписки. Пожалуйста, выберите тариф заново.")
        await state.clear()
        return

    selected_price = pending_renewal['amount_to_pay'] # Get the amount from the pending operation

    payment_cards_info = await get_formatted_payment_cards_info()

    payment_instructions = (
        f"💳 **Для оплаты продления переведите {selected_price} тг на одну из следующих карт:**\n\n"
        f"{payment_cards_info}\n" # Вставляем информацию о картах
        f"**Важно:** После перевода, пожалуйста, **пришлите скриншот или PDF-файл чека** в этот чат. "
        f"Администратор проверит ваш платеж и продлит подписку."
    )

    try:
        await callback.message.edit_text(
            payment_instructions,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_renewal")] # Отдельный callback для отмены продления
            ]),
            parse_mode="Markdown"
        )
    except TelegramBadRequest as e:
        log(f"Failed to edit message in confirm_renewal_purchase_and_show_payment: {e}. Sending new message instead.", level="warning")
        await callback.message.answer(
            payment_instructions,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_renewal")]
            ]),
            parse_mode="Markdown"
        )
    
    await state.set_state(UserSubscription.waiting_for_renewal_payment_proof)



@renew_subscription_router.callback_query(UserSubscription.confirming_renewal_purchase, F.data == "cancel_renewal")
@renew_subscription_router.callback_query(UserSubscription.choosing_renewal_price, F.data == "cancel_renewal")
@renew_subscription_router.callback_query(UserSubscription.waiting_for_renewal_payment_proof, F.data == "cancel_renewal")
async def cancel_renewal_handler(callback: CallbackQuery, state: FSMContext):
    if callback.message:
        try:
            await callback.message.delete()
        except Exception as e:
            log(f"WARNING: Не удалось удалить сообщение {callback.message.message_id} в чате {callback.message.chat.id}: {e}", level="warning")
    
    user_telegram_id = callback.from_user.id
    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)
    if not internal_user_id:
        log(f"ERROR: Не удалось получить внутренний user_id для Telegram ID: {user_telegram_id} при отмене продления.", level="error")
        await callback.message.answer("❌ Произошла ошибка. Пожалуйста, попробуйте позже.")
        await callback.answer()
        return

    operation_type = 'renewal'
    pending_op = await get_pending_operation(internal_user_id, operation_type)

    if pending_op:
        # Если запись существует, удаляем её
        await delete_pending_operation(internal_user_id, operation_type)
        log(f"Отложенная операция '{operation_type}' для пользователя {user_telegram_id} успешно удалена.", level="info")
    else:
        log(f"Отложенная операция '{operation_type}' для пользователя {user_telegram_id} не найдена.", level="debug")

    await state.clear()
    await callback.answer()
    await handle_subscription_menu(callback, state)
    



@renew_subscription_router.message(UserSubscription.waiting_for_renewal_payment_proof, (F.photo | F.document))
async def receive_renewal_payment_proof_handler(message: Message, state: FSMContext, bot: Bot):
    user_telegram_id = message.from_user.id
    state_data = await state.get_data()
    internal_user_id = state_data.get('internal_user_id')

    if not internal_user_id:
        await message.answer("Произошла ошибка при обработке запроса. Пожалуйста, начните процесс продления заново.")
        await state.clear()
        return

    pending_renewal = await get_pending_operation(internal_user_id, operation_type='renewal')
    if not pending_renewal:
        await message.answer("У вас нет активных ожиданий оплаты продления подписки. Пожалуйста, выберите тариф заново.")
        return

    price_info = await get_subscription_price_info(pending_renewal['target_subscription_price_id'])
    if not price_info:
        await message.answer("Выбранный тариф недоступен. Попробуйте выбрать заново.")
        return
    
    type_info = await get_subscription_type_info(price_info['subscription_type_id'])
    if not type_info:
        log(f"ERROR: Type info not found for subscription_type_id: {price_info['subscription_type_id']} for user {user_telegram_id}", level="error")
        await message.answer("Выбранный тариф недоступен. Попробуйте выбрать заново.")
        await state.clear()
        return

    await notify_admin_about_payment_proof( # <-- Новый унифицированный вызов
        bot=bot,
        user_telegram_id=user_telegram_id,
        user_full_name_telegram=message.from_user.full_name,
        user_username_telegram=message.from_user.username or "нет",
        operation_type='renewal', # <--- Важно: указываем тип операции
        subscription_name=type_info['name'],
        duration_days=price_info['duration_days'],
        price_amount=pending_renewal['amount_to_pay'], # <--- Используем сумму из pending_operation
        message_with_proof=message,
        target_price_id=pending_renewal['target_subscription_price_id'] # <--- Передаем ID цены для активации
    )
    await message.answer("✅ Ваш чек на продление подписки отправлен на проверку администратору. Ожидайте подтверждения!")
    await state.clear()