from datetime import datetime
from typing import Optional, Dict, Any, Tuple
from aiogram import Bot
from aiogram.types import Message, InlineKeyboardMarkup

from logger import log
from db_subscriptions import (
    deactivate_user_subscription,
    get_pending_operation,
    add_user_subscription,
    delete_pending_operation,
    get_user_subscription_info,
    get_active_user_subscription,
    get_telegram_id_from_internal_user_id_db,
    get_subscription_type_info
)
from db import (
    get_user_unique_keywords_set
)

def get_registered_user_name(user_data: Optional[Dict[str, Any]], internal_user_id: Optional[int]) -> str:
    """
    Формирует отображаемое имя пользователя из данных БД.
    """
    if not user_data:
        return "Неизвестно (пользователь не найден в БД)"

    first_name = user_data.get('first_name', '')
    last_name = user_data.get('last_name', '')
    registered_name = f"{first_name} {last_name}".strip()

    if not registered_name:
        return f"Пользователь (ID в БД: {internal_user_id})"
    return registered_name


async def send_admin_notification(
    bot: Bot,
    admin_id: int,
    text: str,
    buttons: InlineKeyboardMarkup,
    message_with_proof: Message
):
    """
    Отправляет уведомление конкретному администратору, включая медиафайл.
    """
    try:
        if message_with_proof.photo:
            await bot.send_photo(
                chat_id=admin_id,
                photo=message_with_proof.photo[-1].file_id,
                caption=text,
                reply_markup=buttons,
                parse_mode="Markdown"
            )
        elif message_with_proof.document:
            await bot.send_document(
                chat_id=admin_id,
                document=message_with_proof.document.file_id,
                caption=text,
                reply_markup=buttons,
                parse_mode="Markdown"
            )
        else:
            await bot.send_message(
                chat_id=admin_id,
                text=text,
                reply_markup=buttons,
                parse_mode="Markdown"
            )
    except Exception as e:
        log(f"[Ошибка отправки уведомления админу {admin_id}]: {e}", level="error")


async def activate_subscription_change_for_user(internal_user_id: int, bot: Bot) -> bool:
    try:
        log(f"[SUB_CHANGE] Запуск активации смены подписки для internal_user_id={internal_user_id}", level="info")

        user_telegram_id = await get_telegram_id_from_internal_user_id_db(internal_user_id)
        if not user_telegram_id:
            log(f"[SUB_CHANGE] Telegram ID not found for internal_user_id: {internal_user_id}", level="warning")
            return False

        current_sub = await get_active_user_subscription(internal_user_id)
        if not current_sub:
            log(f"[SUB_CHANGE] Нет активной подписки для Telegram ID: {user_telegram_id} (internal_id: {internal_user_id})", level="warning")
            # Можно отправить пользователю сообщение, что у него нет активной подписки
            return False

        await deactivate_user_subscription(current_sub['id'])
        log(f"[SUB_CHANGE] Подписка с ID {current_sub['id']} деактивирована", level="info") 

        pending_change = await get_pending_operation(internal_user_id, operation_type='change')
        if not pending_change:
            log(f"[SUB_CHANGE] Нет ожидающей смены подписки для internal_id={internal_user_id}", level="warning")
            return False

        subscription_price_id = pending_change['target_subscription_price_id']
        
        # <-- ИЗВЛЕКАЕМ РАССЧИТАННУЮ ДЛИТЕЛЬНОСТЬ ИЗ PENDING_CHANGE -->
        calculated_effective_duration = pending_change.get('calculated_duration_days') 
        if calculated_effective_duration is None:
            log(f"ERROR: calculated_duration_days не найден в pending_operation для user_id {internal_user_id}. Использование дефолтной длительности.", level="error")
            return False

        new_start_date_for_change = datetime.now() 

        new_subscription_id = await add_user_subscription(
            internal_user_id, 
            subscription_price_id, 
            operation_type='change', 
            start_date=new_start_date_for_change,
            effective_duration_days=calculated_effective_duration # <-- ПЕРЕДАЕМ РАССЧИТАННУЮ ДЛИТЕЛЬНОСТЬ
        )
        
        if not new_subscription_id:
            log(f"[SUB_CHANGE] Не удалось создать новую подписку для смены для пользователя {internal_user_id}", level="error")
            return False

        log(f"[SUB_CHANGE] Создана новая подписка ID {new_subscription_id} для смены: цена_id={subscription_price_id}, рассчитанная длительность: {calculated_effective_duration} дней", level="info")

        await delete_pending_operation(internal_user_id, operation_type='change')
        log(f"[SUB_CHANGE] Удалена запись pending_subscription_change для internal_id={internal_user_id}", level="info")


        user_subscriptions = await get_user_subscription_info(user_telegram_id)

        if not user_subscriptions:
            log(f"No active/future subscriptions found for Telegram user_id: {user_telegram_id}", level="warning")
            await bot.send_message(chat_id=user_telegram_id, text="У вас нет активной или будущей подписки.")
            return False

        new_sub_info = user_subscriptions[0]

        new_subscription_type_id = new_sub_info.get('subscription_type_id')
        if not new_subscription_type_id:
            log(f"subscription_type_id not found in first subscription for user {user_telegram_id}", level="error")
            await bot.send_message(chat_id=user_telegram_id, text="Ошибка при определении типа новой подписки.")
            return False

        final_message_part_words_limit = ""

        if new_subscription_type_id:
            final_message_part_words_limit, is_limit_exceeded = \
                await check_and_format_subscription_limit_message(user_telegram_id, new_subscription_type_id)
            
        else:
            log(f"WARNING: Не удалось получить subscription_type_id для новой подписки {new_subscription_id}.", level="warning")
            final_message_part_words_limit = "Не удалось проверить лимит слов."


        try:
            end_date_str = ""
            if new_sub_info and new_sub_info.get('end_date'):
                try:
                    end_date_obj = datetime.strptime(new_sub_info['end_date'], '%Y-%m-%dT%H:%M:%S.%f')
                    end_date_str = f" до {end_date_obj.strftime('%d.%m.%Y')}"
                except ValueError as e:
                    log(f"WARNING: Could not parse end_date for user {user_telegram_id} during change activation: {new_sub_info['end_date']}. Error: {e}", level="warning")
            
            final_message_text = (
                f"🥳 **Ваша смена подписки успешно активирована!**\n"
                f"Ваша новая подписка: {new_sub_info.get('subscription_name', 'Неизвестный тариф')}{end_date_str}.\n\n"
                f"{final_message_part_words_limit}"
            )

            await bot.send_message(
                chat_id=user_telegram_id, 
                text=final_message_text,
                parse_mode="Markdown",
                # reply_markup=get_menu() 
            )
            return True
        except Exception as e:
            log(f"Ошибка при отправке финального уведомления пользователю {user_telegram_id} после смены подписки: {e}", level="error")
            return False 

    except Exception as e:
        log(f"[SUB_CHANGE] Неожиданная ошибка в activate_subscription_change_for_user для internal_user_id={internal_user_id}: {e}", level="error")
        return False



def calculate_remaining_value_of_current_subscription(
    current_subscription: Dict,
    daily_costs_map: Dict[int, float]
) -> float:
    bought_price = current_subscription.get('bought_price_amount')
    bought_duration = current_subscription.get('bought_duration_days')
    end_date_str = current_subscription.get('end_date')
    subscription_type_id = current_subscription.get('subscription_type_id')

    if not all([bought_price, bought_duration, end_date_str]):
        # Логируем ошибку, если необходимые данные отсутствуют
        log(f"ERROR: Неполные данные для расчета оставшейся стоимости текущей подписки: {current_subscription}", level="error")
        return 0.0
    
    actual_daily_cost = daily_costs_map.get(subscription_type_id)
    if actual_daily_cost is None or actual_daily_cost <= 0:
        log(f"WARNING: Базовая стоимость дня для типа подписки ID {subscription_type_id} не найдена или равна нулю. Невозможно рассчитать оставшуюся стоимость.", level="warning")
        return 0.0

    try:
        current_sub_end_date = datetime.strptime(end_date_str, '%Y-%m-%dT%H:%M:%S.%f')
    except ValueError:
        log(f"ERROR: Неверный формат даты '{end_date_str}' для подписки ID {current_subscription.get('id')}", level="error")
        return 0.0

    if datetime.now() >= current_sub_end_date:
        return 0.0

    time_left = current_sub_end_date - datetime.now()
    remaining_days = max(0, time_left.days)

    if bought_duration <= 0:
        log(f"WARNING: Длительность купленной подписки {current_subscription.get('id')} равна нулю или отрицательна. Невозможно рассчитать стоимость дня.", level="warning")
        return 0.0

    # Фактическая стоимость одного дня для ЭТОЙ конкретной купленной подписки
    value_of_remaining_subscription = remaining_days * actual_daily_cost
    
    log(f"DEBUG: Calculated remaining value for sub {current_subscription.get('id')} (type {subscription_type_id}): {value_of_remaining_subscription:.2f} tg (from {remaining_days} days * {actual_daily_cost:.2f} tg/day)", level="debug")

    return value_of_remaining_subscription




def calculate_change_offer_details(
    value_of_remaining_subscription: float, # <-- Теперь передаем уже рассчитанное значение
    target_price_details: Dict,
    daily_costs_map: Dict[int, float] # Это все еще нужно для расчета surcharge/days на *новом* тарифе
) -> Dict[str, Any]:
    base_price_amount = target_price_details['price']
    base_duration_days = target_price_details['duration_days']
    base_price_id = target_price_details['price_id']
    sub_type_name = target_price_details['subscription_name']
    word_limit = target_price_details['word_limit']

    new_sub_daily_cost = daily_costs_map.get(target_price_details['subscription_type_id'])
    if new_sub_daily_cost is None or new_sub_daily_cost == 0:
        log(f"WARNING: Стоимость дня для целевого типа подписки {target_price_details['subscription_type_id']} не найдена или равна нулю. Невозможно рассчитать.", level="warning")
        return {} # Индикатор ошибки

    surcharge = max(0.0, base_price_amount - value_of_remaining_subscription)

    text_display = ""
    days_on_new_sub = 0

    if surcharge > 0:
        days_on_new_sub = base_duration_days # <-- ИСПРАВЛЕНИЕ ЗДЕСЬ!
        text_display = f"{sub_type_name} ({word_limit} сл.)"
    else:
        # Если доплаты нет, сколько дней получит на новом тарифе исходя из его "дневной" цены
        if new_sub_daily_cost > 0:
            days_on_new_sub = int(value_of_remaining_subscription / new_sub_daily_cost)
        else:
            days_on_new_sub = 0 # Избегаем деления на ноль, если new_sub_daily_cost оказался 0
        text_display = f"{sub_type_name} ({word_limit} сл.)"

    return {
        'surcharge': surcharge,
        'days_on_new_sub': days_on_new_sub,
        'text_display': text_display,
        'callback_data_value': f"change_confirm_sub_selection:{base_price_id}"
    }



async def check_and_format_subscription_limit_message(
    user_telegram_id: int, 
    new_subscription_type_id: int
) -> Tuple[str, bool]:
    
    new_sub_type_details = await get_subscription_type_info(new_subscription_type_id)
    new_word_limit = new_sub_type_details.get('word_limit', 0) if new_sub_type_details else 0
    new_sub_name = new_sub_type_details.get('name', 'новый тариф') if new_sub_type_details else 'новый тариф'

    log(f"[SUB_CHANGE_UTIL] Новый лимит слов по подписке (type_id={new_subscription_type_id}): {new_word_limit}", level="debug")

    # 2. Получаем текущее количество уникальных слов пользователя
    current_unique_keywords_set = await get_user_unique_keywords_set(user_telegram_id)
    current_unique_keywords_count = len(current_unique_keywords_set)
    log(f"[SUB_CHANGE_UTIL] Текущее количество уникальных слов пользователя: {current_unique_keywords_count}", level="debug")

    message_content = ""
    is_limit_exceeded = False

    if current_unique_keywords_count > new_word_limit:
        is_limit_exceeded = True
        excess_words_count = current_unique_keywords_count - new_word_limit
        message_content = (
            f"⚠️ **Внимание!** По новому тарифу вы можете использовать только **{new_word_limit}** уникальных ключевых слов, "
            f"а у вас сейчас **{current_unique_keywords_count}**.\n"
            f"Пожалуйста, **удалите {excess_words_count} лишних слов** из своих фильтров, чтобы продолжить полноценное использование бота. "
            f"До тех пор, пока количество слов не будет соответствовать лимиту, некоторые функции (например, рассылка новых объявлений) могут быть ограничены."
        )
        log(f"[SUB_CHANGE_UTIL] Пользователь {user_telegram_id} превысил лимит слов. Текущее: {current_unique_keywords_count}, Новый лимит: {new_word_limit}", level="warning")
    else:
        message_content = (
            f"Ваш текущий лимит слов: **{new_word_limit}**. У вас {current_unique_keywords_count} уникальных слов."
        )
        log(f"[SUB_CHANGE_UTIL] Пользователь {user_telegram_id} не превысил лимит слов. Текущее: {current_unique_keywords_count}, Новый лимит: {new_word_limit}", level="info")
            
    return message_content, is_limit_exceeded

