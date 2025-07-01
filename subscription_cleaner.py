import asyncio
from aiogram import Bot
from aiogram.types import Message
from logger import log
from db_subscriptions import (
    get_expired_active_subscriptions,
    deactivate_subscription_by_id,
    get_telegram_id_from_internal_user_id_db
)
from notifications import send_subscription_expired_notification

async def run_subscription_deactivation_logic(bot: Bot):
    try:
        expired_subscriptions = await get_expired_active_subscriptions()
        
        if not expired_subscriptions:
            log("Активных истекших подписок не найдено.", level="debug")
            return

        deactivated_count = 0
        for sub in expired_subscriptions:
            sub_id = sub['id']
            user_id = sub['user_id'] # Внутренний user_id
            end_date_str = sub['end_date']
            sub_type_id = sub['subscription_type_id']
            
            user_telegram_id = await get_telegram_id_from_internal_user_id_db(user_id)
            if user_telegram_id is None:
                log(f"WARNING: Не удалось получить Telegram ID для внутреннего user_id {user_id}. Пропускаем уведомление для подписки {sub_id}.", level="warning")
                continue

            log(f"Деактивирую подписку ID {sub_id} (Тип: {sub_type_id}, Пользователь: {user_id}). Истекла: {end_date_str}", level="info")
            await deactivate_subscription_by_id(sub_id) # Вызываем функцию БД
            deactivated_count += 1
            
            await send_subscription_expired_notification(bot, user_telegram_id)
        
        log(f"Процесс деактивации завершен. Успешно деактивировано {deactivated_count} подписок.", level="info")

    except Exception as e:
        log(f"ОШИБКА в логике деактивации подписок: {e}", level="error")