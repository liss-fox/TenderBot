from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from datetime import datetime
from aiogram.exceptions import TelegramBadRequest


from db_subscriptions import (
    get_active_user_subscription,
    get_subscription_type_info,
    save_pending_operation,
    get_pending_operation,
    get_subscription_by_subscription_id,
    get_base_daily_costs_for_subscription_types,
    get_subscription_price_details,
    get_all_subscription_prices_with_types
)
from db import (
    get_internal_user_id_from_telegram_id_db
)
from db_payment_cards import (
    get_formatted_payment_cards_info
)
from keyboards import (
    get_change_subscription_options_keyboard,
    get_change_purchase_confirmation_keyboard,
    get_change_no_surcharge_confirmation_keyboard
)
from utils.subscription_utils import (
    calculate_change_offer_details,
    calculate_remaining_value_of_current_subscription,
    activate_subscription_change_for_user
)
from handlers.subscriptions.subscription_menu import inform_trial_user_about_upgrade, handle_subscription_menu
from notifications import notify_admin_about_payment_proof
from logger import log
from states import UserSubscription

change_subscription_router = Router()

@change_subscription_router.callback_query(F.data.startswith("change_subscription_plan"))
async def change_subscription_plan_handler(callback_query: CallbackQuery, state: FSMContext):
    user_telegram_id = callback_query.from_user.id
    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)
    await callback_query.answer()

    current_subscription = await get_active_user_subscription(internal_user_id)
    if not current_subscription:
        await callback_query.message.answer("У вас нет активной подписки для смены плана.")
        return

    if current_subscription.get('subscription_type_id') == 1:
        log(f"INFO: Пользователь {user_telegram_id} на пробной подписке пытается сменить план. Перенаправляем на апгрейд.", level="info")
        await inform_trial_user_about_upgrade(callback_query, state)
        return

    daily_costs_map = await get_base_daily_costs_for_subscription_types()
    if not daily_costs_map:
        log("ERROR: Не удалось загрузить базовые стоимости дня для подписок.", level="error")
        await callback_query.message.answer("Произошла ошибка при загрузке информации о тарифах. Попробуйте позже.")
        return

    value_of_remaining_subscription = calculate_remaining_value_of_current_subscription(current_subscription, daily_costs_map)
    if value_of_remaining_subscription == 0:
        await callback_query.message.answer("Не удалось рассчитать оставшуюся стоимость вашей подписки. Пожалуйста, попробуйте позже или обратитесь в поддержку.")
        return

    all_subscription_types_and_prices = await get_all_subscription_prices_with_types()
    if not all_subscription_types_and_prices:
        log("ERROR: Не удалось загрузить все типы подписок и цены.", level="error")
        await callback_query.message.answer("Произошла ошибка при загрузке информации о тарифах. Попробуйте позже.")
        return

    current_sub_type_id = current_subscription['subscription_type_id']
    
    options_for_keyboard = []
    processed_sub_type_ids = set()

    for price_details in all_subscription_types_and_prices:
        sub_type_id = price_details['subscription_type_id']
        
        if sub_type_id == current_sub_type_id or sub_type_id in processed_sub_type_ids:
            continue
        
        offer_details = calculate_change_offer_details(
            value_of_remaining_subscription=value_of_remaining_subscription, # Передаем уже рассчитанное значение
            target_price_details=price_details,
            daily_costs_map=daily_costs_map
        )

        if offer_details:
            options_for_keyboard.append({
                'text_display': offer_details['text_display'],
                'callback_data': offer_details['callback_data_value']
            })
            processed_sub_type_ids.add(sub_type_id)
        else:
            log(f"WARNING: Не удалось рассчитать предложение для типа подписки {sub_type_id}. Пропускаем.", level="warning")

    if not options_for_keyboard:
        await callback_query.message.answer("Нет доступных тарифов для смены с учётом вашей текущей подписки.")
        return

    keyboard = get_change_subscription_options_keyboard(options_for_keyboard)

    text = (
        f"Текущий тариф: **{current_subscription['subscription_name']}**.\n"
        f"Оставшаяся стоимость подписки: **{int(value_of_remaining_subscription)} тг**.\n\n"
        "Выберите новый тариф (баланс текущей подписки будет учтен):"
    )

    await callback_query.message.edit_text(text, reply_markup=keyboard, parse_mode="Markdown")
    await state.set_state(UserSubscription.choosing_change_price)


@change_subscription_router.callback_query(UserSubscription.choosing_change_price, F.data.startswith("change_confirm_sub_selection:"))
async def confirm_change_subscription_selection_handler(callback: CallbackQuery, state: FSMContext, bot: Bot):
    user_telegram_id = callback.from_user.id
    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)
    selected_base_price_id_str = callback.data.split(":")[1]
    await callback.answer()

    log(f"DEBUG: confirm_change_subscription_selection_handler: Start for user {user_telegram_id}, selected_price_id_str={selected_base_price_id_str}", level="debug")

    try:
        selected_base_price_id = int(selected_base_price_id_str)
    except ValueError:
        await callback.message.answer("Неверный ID тарифа. Пожалуйста, выберите снова.", show_alert=True)
        log(f"ERROR: confirm_change_subscription_selection_handler: Invalid price ID for user {user_telegram_id}: {selected_base_price_id_str}", level="error")
        return

    current_subscription = await get_active_user_subscription(internal_user_id)
    if not current_subscription:
        await callback.message.answer("У вас нет активной подписки для смены.", show_alert=True)
        await state.clear()
        log(f"WARNING: confirm_change_subscription_selection_handler: No active subscription for user {internal_user_id}", level="warning")
        return

    daily_costs_map = await get_base_daily_costs_for_subscription_types()
    if not daily_costs_map:
        log(f"ERROR: Не удалось получить базовые ежедневные стоимости подписок для расчета смены.", level="error")
        await callback.message.answer("Произошла ошибка при расчете предложения. Пожалуйста, попробуйте позже.", show_alert=True)
        await state.clear()
        return

    value_of_remaining_subscription = calculate_remaining_value_of_current_subscription(current_subscription, daily_costs_map)
    if value_of_remaining_subscription == 0 and current_subscription.get('is_active', 0) == 1:
        log(f"ERROR: Оставшаяся стоимость подписки ID {current_subscription.get('id')} равна 0, но подписка активна для user {internal_user_id}.", level="error")
        await callback.message.answer("Не удалось рассчитать оставшуюся стоимость вашей подписки. Пожалуйста, попробуйте позже или обратитесь в поддержку.", show_alert=True)
        await state.clear()
        return

    selected_price_details = await get_subscription_price_details(selected_base_price_id)
    if not selected_price_details:
        await callback.message.answer("Выбранный тариф недоступен или не найден. Пожалуйста, выберите снова.", show_alert=True)
        log(f"ERROR: confirm_change_subscription_selection_handler: Selected price details not found for ID {selected_base_price_id}", level="error")
        return
    
    offer_details = calculate_change_offer_details(
        value_of_remaining_subscription=value_of_remaining_subscription,
        target_price_details=selected_price_details,
        daily_costs_map=daily_costs_map
    )

    if not offer_details:
        log(f"ERROR: Не удалось рассчитать детали предложения смены подписки для user {internal_user_id}.", level="error")
        await callback.message.answer("Произошла ошибка при расчете предложения. Пожалуйста, попробуйте позже.", show_alert=True)
        await state.clear()
        return

    surcharge_amount = max(0.0, selected_price_details['price'] - value_of_remaining_subscription)
    calculated_duration_days = offer_details['days_on_new_sub'] # ИСПОЛЬЗУЕМ ЭТО ЗНАЧЕНИЕ

    log(f"DEBUG: confirm_change_subscription_selection_handler: Surcharge amount calculated: {surcharge_amount} for user {internal_user_id}", level="debug")

    # ИСПРАВЛЕНИЕ: Добавляем calculated_duration_days
    await save_pending_operation(
        user_id=internal_user_id,
        operation_type='change',
        target_subscription_price_id=selected_base_price_id,
        amount_to_pay=float(surcharge_amount),
        current_user_subscription_id=current_subscription['id'],
        remaining_value=float(value_of_remaining_subscription),
        calculated_duration_days=calculated_duration_days
    )
    log(f"INFO: confirm_change_subscription_selection_handler: Pending operation saved for user {internal_user_id} with amount {surcharge_amount} and calculated duration {calculated_duration_days} days.", level="info")


    if surcharge_amount <= 0:
        log(f"INFO: confirm_change_subscription_selection_handler: Change subscription for user_id={internal_user_id} to {selected_price_details['subscription_name']} ({calculated_duration_days} days) without surcharge. Requesting confirmation.", level="info")
        
        confirmation_text = (
            f"Вы выбрали смену подписки на тариф:\n"
            f"🧾 **{selected_price_details['subscription_name']}** — {calculated_duration_days} дней\n"
            f"📊 Лимит ключевых слов: {selected_price_details['word_limit']}\n"
            f"💰 Доплата: **0 тг** (без доплаты)\n\n"
            f"Подтвердите смену тарифа:"
        )
        
        confirmation_keyboard = get_change_no_surcharge_confirmation_keyboard()

        await callback.message.edit_text(confirmation_text, reply_markup=confirmation_keyboard, parse_mode="Markdown")
        await state.set_state(UserSubscription.confirming_change_purchase) # Переводим в состояние ожидания подтверждения

    else:
        log(f"INFO: confirm_change_subscription_selection_handler: Change subscription for user_id={internal_user_id} to {selected_price_details['subscription_name']} ({calculated_duration_days} days) requires surcharge {surcharge_amount} tg. Proceeding to payment.", level="info")
        
        text = (
            f"Вы выбрали смену подписки на тариф:\n"
            f"🧾 **{selected_price_details['subscription_name']}** — {calculated_duration_days} дней\n" # <-- Используем рассчитанные дни для отображения
            f"📊 Лимит ключевых слов: {selected_price_details['word_limit']}\n"
            f"💰 Доплата: **{int(surcharge_amount)} тг**\n\n"
            f"Подтвердите оплату:"
        )

        keyboard = get_change_purchase_confirmation_keyboard()

        await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="Markdown")
        await state.set_state(UserSubscription.confirming_change_purchase)

@change_subscription_router.callback_query(UserSubscription.confirming_change_purchase, F.data == "change_proceed_to_payment")
async def change_proceed_to_payment_handler(callback: CallbackQuery, state: FSMContext):
    user_telegram_id = callback.from_user.id
    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)
    await callback.answer() # Отвечаем на колбэк сразу, чтобы убрать "часики" на кнопке

    pending_operation = await get_pending_operation(internal_user_id, operation_type='change')

    if not pending_operation:
        log(f"ERROR: No pending 'change' operation found for user {internal_user_id} during proceed to payment.", level="error")
        await callback.message.answer("Не удалось найти информацию о вашей операции смены подписки. Пожалуйста, попробуйте выбрать тариф заново.")
        await state.clear()
        return

    amount_to_pay = pending_operation['amount_to_pay']
    target_price_id = pending_operation['target_subscription_price_id']

    target_price_details = await get_subscription_price_details(target_price_id)
    if not target_price_details:
        log(f"ERROR: Target price details not found for ID {target_price_id} for user {internal_user_id}.", level="error")
        await callback.message.answer("Произошла ошибка при получении информации о тарифе. Пожалуйста, попробуйте выбрать тариф заново.")
        await state.clear()
        return

    payment_cards_info = await get_formatted_payment_cards_info()
    
    payment_info_text = (
        f"Для смены текущего тарифа на **{target_price_details['subscription_name']}** переведите **{int(amount_to_pay)} тг** на одну из следующих карт:\n\n"
        f"{payment_cards_info}\n" # Вставляем информацию о картах
        f"После оплаты, пожалуйста, **отправьте скриншот или фото чека** в этот чат."
    )
    
    await callback.message.answer(payment_info_text, parse_mode="Markdown")
    await state.set_state(UserSubscription.waiting_for_change_payment_proof)

@change_subscription_router.callback_query(UserSubscription.confirming_change_purchase, F.data == "change_cancel_purchase")
@change_subscription_router.callback_query(UserSubscription.waiting_for_change_payment_proof, F.data == "change_cancel_purchase")
async def change_cancel_purchase_handler(callback: CallbackQuery, state: FSMContext):
    if callback.message:
        try:
            await callback.message.delete()
        except Exception as e:
            log(f"WARNING: Не удалось удалить сообщение {callback.message.message_id} в чате {callback.message.chat.id}: {e}", level="warning")

    await state.clear()
    await handle_subscription_menu(callback, state)
    await callback.answer()


@change_subscription_router.message(UserSubscription.waiting_for_change_payment_proof, (F.photo | F.document))
async def receive_change_payment_proof_handler(message: Message, state: FSMContext, bot: Bot):
    user_telegram_id = message.from_user.id
    state_data = await state.get_data()
    internal_user_id = state_data.get('internal_user_id')

    if not internal_user_id:
        await message.answer("Произошла ошибка при обработке запроса. Пожалуйста, начните процесс смены подписки заново.")
        await state.clear()
        return

    pending_operation = await get_pending_operation(internal_user_id, operation_type='change') 
    if not pending_operation:
        await message.answer("У вас нет активных ожиданий оплаты смены подписки. Пожалуйста, выберите тариф заново.")
        await state.clear()
        return

    target_price_details = await get_subscription_price_details(pending_operation['target_subscription_price_id'])
    if not target_price_details:
        log(f"ERROR: Target price details not found for pending operation target_subscription_price_id: {pending_operation['target_subscription_price_id']} for user {user_telegram_id}", level="error")
        await message.answer("Выбранный тариф недоступен. Попробуйте выбрать заново.")
        await state.clear()
        return

    subscription_name_for_admin_notification = target_price_details['subscription_name']
    duration_days_for_admin_notification = target_price_details['duration_days']
    word_limit_for_admin_notification = target_price_details['word_limit']


    old_subscription_id = pending_operation.get('current_user_subscription_id')
    old_subscription_name = "Неизвестно"
    if old_subscription_id:
        # Здесь все верно, current_sub_info из subscriptions, а там есть subscription_type_id
        current_sub_info = await get_subscription_by_subscription_id(old_subscription_id)
        if current_sub_info:
            old_sub_type_info = await get_subscription_type_info(current_sub_info['subscription_type_id'])
            if old_sub_type_info:
                old_subscription_name = old_sub_type_info['name']


    await notify_admin_about_payment_proof(
        bot=bot,
        user_telegram_id=user_telegram_id,
        user_full_name_telegram=message.from_user.full_name,
        user_username_telegram=message.from_user.username or "нет",
        operation_type='change', 
        subscription_name=subscription_name_for_admin_notification, # Используем название из target_price_details
        duration_days=duration_days_for_admin_notification, # Используем длительность из target_price_details
        price_amount=pending_operation['amount_to_pay'],
        message_with_proof=message,
        old_subscription_name=old_subscription_name
    )

    await message.answer("✅ Ваш чек на смену подписки отправлен на проверку администратору. Ожидайте подтверждения!")
    await state.clear()

@change_subscription_router.callback_query(UserSubscription.confirming_change_purchase, F.data == "confirm_change_no_surcharge")
async def process_change_no_surcharge_confirmation(callback: CallbackQuery, state: FSMContext, bot: Bot):
    await callback.answer()
    user_telegram_id = callback.from_user.id
    internal_user_id = (await state.get_data()).get('internal_user_id')

    success = await activate_subscription_change_for_user(internal_user_id, bot) # Передаем bot

    response_text = ""
    if success:
        response_text = "✅ **Ваш тариф успешно изменен!**"
        log(f"INFO: Пользователь {user_telegram_id} успешно сменил тариф без доплаты.", level="info")
    else:
        response_text = "❌ Произошла ошибка при смене тарифа. Пожалуйста, свяжитесь с поддержкой."
        log(f"ERROR: Пользователь {user_telegram_id} не смог сменить тариф без доплаты.", level="error")

    try:
        await callback.message.edit_text(response_text, reply_markup=None, parse_mode="Markdown")
    except TelegramBadRequest:
        await callback.message.answer(response_text, parse_mode="Markdown")

    await state.clear()