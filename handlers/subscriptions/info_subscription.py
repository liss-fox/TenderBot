from aiogram import F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from datetime import datetime

from db_subscriptions import get_user_subscription_info
from keyboards import get_user_subscription_info_keyboard
from states import UserSubscription
from logger import log


async def show_my_subscription(update: Message | CallbackQuery, state: FSMContext):
    if isinstance(update, CallbackQuery):
        await update.answer()
        message = update.message
    else:
        message = update

    user_id = message.from_user.id
    
    all_active_subscriptions = await get_user_subscription_info(user_id) 
    response_parts = []
    
    final_keyboard = None

    if all_active_subscriptions:
        active_subscription_info = all_active_subscriptions[0] 
        
        current_time = datetime.now()
        end_date_obj = datetime.fromisoformat(str(active_subscription_info['end_date']))
        start_date_obj = datetime.fromisoformat(str(active_subscription_info['start_date']))

        response_parts.append(f"ℹ️ **Ваша текущая подписка:**\n")
        response_parts.append(f"💎 Название: **{active_subscription_info['subscription_name']}**")
        response_parts.append(f"📝 Описание: _{active_subscription_info['subscription_description']}_")
        response_parts.append(f"🔢 Лимит слов: {active_subscription_info['word_limit']}\n")
        response_parts.append(f"🗓 Начало: {start_date_obj.strftime('%d.%m.%Y')}")
        response_parts.append(f"🗓 Окончание: {end_date_obj.strftime('%d.%m.%Y')}")
        
        if end_date_obj > current_time:
            remaining_days = (end_date_obj - current_time).days
            response_parts.append(f"**⏰ Осталось дней: {remaining_days}**\n")
        else:
            response_parts.append(f"⚠️ **Эта подписка истекла.**\n") 
        
        final_keyboard = get_user_subscription_info_keyboard()
        await state.set_state(UserSubscription.managing_active_subscription)

    else:
        response_parts.append(
            f"🤷‍♂️ **У вас пока нет активных подписок.**\n\n"
            "Приобретите подписку, чтобы пользоваться всеми возможностями бота."
        )
        await state.clear()
    
    final_response_text = "\n".join(response_parts)

    if isinstance(update, CallbackQuery):
        await message.edit_text(
            final_response_text,
            reply_markup=final_keyboard,
            parse_mode="Markdown"
        )
    else:
        await message.answer(
            final_response_text,
            reply_markup=final_keyboard,
            parse_mode="Markdown"
        )