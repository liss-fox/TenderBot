from aiogram import F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from datetime import datetime

from db_subscriptions import get_user_subscription_info, get_active_user_subscription
from keyboards import get_user_subscription_info_keyboard, get_back_to_subscription_menu_keyboard
from states import UserSubscription
from logger import log


async def show_my_subscription(update: Message | CallbackQuery, state: FSMContext):
    if isinstance(update, CallbackQuery):
        await update.answer()
        message = update.message
    else:
        message = update

    user_telegram_id = message.from_user.id
    internal_user_id = (await state.get_data()).get('internal_user_id')

    if not internal_user_id:
        log(f"ERROR: internal_user_id не найден в state для show_my_subscription. Telegram ID: {user_telegram_id}", level="error")
        message_to_send = update.message if isinstance(update, CallbackQuery) else update
        await message_to_send.answer("Произошла ошибка при получении данных пользователя. Пожалуйста, попробуйте снова.")
        await state.clear()
        return

    active_subscription = await get_active_user_subscription(internal_user_id)
    if active_subscription is None:
        active_subscription = await get_active_user_subscription(internal_user_id) 

    final_response_text = ""
    keyboard = None 

    if not active_subscription:
        message_to_send = update.message if isinstance(update, CallbackQuery) else update
        await message_to_send.edit_text("У вас нет активной подписки.")
        return

    current_subscription_type_id = active_subscription.get('subscription_type_id')
    
    #all_active_subscriptions = await get_user_subscription_info(user_telegram_id) 
    response_parts = []

    if active_subscription:

        current_time = datetime.now()
        end_date_obj = datetime.fromisoformat(str(active_subscription['end_date']))
        start_date_obj = datetime.fromisoformat(str(active_subscription['start_date']))

        response_parts.append(f"ℹ️ **Ваша текущая подписка:**\n")
        response_parts.append(f"💎 Название: **{active_subscription['subscription_name']}**")
        response_parts.append(f"📝 Описание: _{active_subscription['subscription_description']}_")
        response_parts.append(f"🔢 Лимит слов: {active_subscription['word_limit']}\n")
        response_parts.append(f"🗓 Начало: {start_date_obj.strftime('%d.%m.%Y')}")
        response_parts.append(f"🗓 Окончание: {end_date_obj.strftime('%d.%m.%Y')}")
        
        if end_date_obj > current_time:
            remaining_days = (end_date_obj - current_time).days
            response_parts.append(f"**⏰ Осталось дней: {remaining_days}**\n")
        else:
            response_parts.append(f"⚠️ **Эта подписка истекла.**\n") 

        current_subscription_type_id = active_subscription.get('subscription_type_id')

        keyboard = get_user_subscription_info_keyboard(
            has_active_subscription=True,
            current_subscription_id=active_subscription['id'],
            current_subscription_type_id=current_subscription_type_id 
        )
        await state.set_state(UserSubscription.managing_active_subscription)

    else:
        # --- СЦЕНАРИЙ 2: У пользователя НЕТ активной подписки ---
        response_parts.append(
            f"🤷‍♂️ **У вас пока нет активных подписок.**\n\n"
            "Приобретите подписку, чтобы пользоваться всеми возможностями бота."
        )
        keyboard = get_back_to_subscription_menu_keyboard()
        await state.clear() 
    
    final_response_text = "\n".join(response_parts)

    if isinstance(update, CallbackQuery):
        message_to_edit = update.message
        if message_to_edit:
            try:
                await message_to_edit.edit_text(final_response_text, parse_mode="Markdown", reply_markup=keyboard)
            except Exception as e:
                if "message to edit not found" in str(e):
                    await message_to_edit.answer(final_response_text, parse_mode="Markdown", reply_markup=keyboard)
                    log("INFO: Сообщение было удалено, отправлено новое.", level="info")
                else:
                    log(f"ERROR: Ошибка при редактировании сообщения: {e}", level="error")
        else:
            # Если message_to_edit не существует, просто отправляем новое сообщение
            await update.answer(final_response_text, parse_mode="Markdown", reply_markup=keyboard)
            
    else: # Если это Message (т.е. обычный текст или команда)
        await update.answer(final_response_text, parse_mode="Markdown", reply_markup=keyboard)