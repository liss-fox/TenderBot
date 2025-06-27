import asyncio
from logger import log
from db_subscriptions import (
    get_expired_active_subscriptions,
    deactivate_subscription_by_id
)

async def run_subscription_deactivation_logic():
    try:
        expired_subscriptions = await get_expired_active_subscriptions()
        
        if not expired_subscriptions:
            log("Активных истекших подписок не найдено.", level="debug")
            return

        deactivated_count = 0
        for sub in expired_subscriptions:
            sub_id = sub['id']
            user_id = sub['user_id']
            end_date_str = sub['end_date']
            sub_type_id = sub['subscription_type_id']

            log(f"Деактивирую подписку ID {sub_id} (Тип: {sub_type_id}, Пользователь: {user_id}). Истекла: {end_date_str}", level="info")
            await deactivate_subscription_by_id(sub_id) # Вызываем функцию БД
            deactivated_count += 1
        
        log(f"Процесс деактивации завершен. Успешно деактивировано {deactivated_count} подписок.", level="info")

    except Exception as e:
        log(f"ОШИБКА в логике деактивации подписок: {e}", level="error")


if __name__ == '__main__':
    log("Запуск процесса деактивации подписок вручную (через subscription_cleaner.py)...")
    asyncio.run(run_subscription_deactivation_logic())
    log("Ручной запуск деактивации подписок завершен.")