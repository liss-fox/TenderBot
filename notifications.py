import sqlite3
from aiogram import Bot, F, types
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from db import get_internal_user_id_from_telegram_id_db, get_user_info_by_internal_id, get_all_subscriptions_data
from db_notifications import get_last_notification_time, log_notification_sent
from keyboards import get_expired_subscription_keyboard
from config import ADMIN_IDS, KEYWORD_LIMIT_NOTIFICATION_COOLDOWN_HOURS, ALL_PROXIES_DOWN_NOTIFICATION_COOLDOWN_MINUTES
from logger import log
from typing import Optional, Dict, Any, Union, List
from datetime import datetime, timedelta
import time

NOTIFICATION_TYPE_KEYWORD_LIMIT = "keyword_limit_exceeded"
NOTIFICATION_TYPE_ALL_PROXIES_DOWN = "all_proxies_down"

def get_registered_user_name(user_data: Optional[Union[Dict[str, Any], sqlite3.Row]],
                             internal_user_id: Optional[int]) -> str:
    if not user_data:
        return f"Неизвестно (ID в БД: {internal_user_id})"

    # Преобразуем sqlite3.Row в dict, если это необходимо
    if not isinstance(user_data, dict):
        try:
            user_data = dict(user_data)
        except TypeError:
            log(f"WARNING: User data is not dict or sqlite3.Row: {type(user_data)}", level="warning")
            return f"Неизвестно (ID в БД: {internal_user_id})"

    first_name = user_data.get('first_name', '')
    last_name = user_data.get('last_name', '')

    registered_name = f"{first_name} {last_name}".strip()

    if not registered_name:
        return f"Пользователь (ID в БД: {internal_user_id})"
    return registered_name


async def _send_admin_notification(
    bot: Bot,
    admin_id: int,
    text: str,
    buttons: InlineKeyboardMarkup,
    message_with_proof: Message
):
    try:
        if message_with_proof.photo:
            await bot.send_photo(
                chat_id=admin_id,
                photo=message_with_proof.photo[-1].file_id, # Берем самое большое фото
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


async def notify_admin_about_payment_proof(
    bot: Bot,
    user_telegram_id: int,
    user_full_name_telegram: str,
    user_username_telegram: str,
    operation_type: str,
    subscription_name: str,
    duration_days: int,
    price_amount: float,
    message_with_proof: Message,
    old_subscription_name: Optional[str] = None,
    target_price_id: Optional[int] = None
):
    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)
    if not internal_user_id:
        log(f"ERROR: Не удалось получить internal_user_id для Telegram ID {user_telegram_id} при отправке уведомления админу.", level="error")
        return

    user_data_from_db = await get_user_info_by_internal_id(internal_user_id)
    registered_user_name = get_registered_user_name(user_data_from_db, internal_user_id)

    operation_title_map = {
        'purchase': "НОВАЯ ЗАЯВКА НА АКТИВАЦИЮ ПОДПИСКИ!",
        'renewal': "НОВАЯ ЗАЯВКА НА ПРОДЛЕНИЕ ПОДПИСКИ!",
        'change': "НОВАЯ ЗАЯВКА НА СМЕНУ ПОДПИСКИ!"
    }
    operation_title = operation_title_map.get(operation_type, "НОВАЯ ЗАЯВКА НА ОПЕРАЦИЮ С ПОДПИСКОЙ!")

    old_sub_info = ""
    if operation_type == 'change' and old_subscription_name:
        old_sub_info = f"📦 **Текущая подписка:** {old_subscription_name}\n"
        
    amount_label = "Сумма" # По умолчанию
    if operation_type == 'change':
        amount_label = "Доплата"

    text = (
        f"💰 **{operation_title}**\n\n"
        f"👥 **Пользователь:** {registered_user_name}\n"
        f"⚡ **Telegram:** @{user_username_telegram or 'нет'}\n\n"
        f"{old_sub_info}" # Информация о старой подписке для смены
        f"**Выбранная подписка:**\n"
        f"💎 Название: **{subscription_name}**\n"
        f"🗓 Срок: {duration_days} дней\n"
        f"💰 {amount_label} к оплате: **{price_amount} тг**"
    )

    activate_callback_data = f"activate_op_{internal_user_id}_{operation_type}"
    if operation_type in ['purchase', 'renewal']:
        if target_price_id is not None:
            activate_callback_data += f"_{target_price_id}"
        else:
            log(f"ERROR: target_price_id is None for {operation_type} operation for user {user_telegram_id}", level="error")
            return # Прерываем, если нет критически важного ID

    decline_callback_data = f"decline_op_{internal_user_id}_{operation_type}"

    operation_type_map = { # Для текста кнопки
        'purchase': 'покупку',
        'renewal': 'продление',
        'change': 'смену'
    }

    buttons = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"✅ Активировать {operation_type_map.get(operation_type, 'операцию')}", callback_data=activate_callback_data),
            InlineKeyboardButton(text="❌ Отклонить платеж", callback_data=decline_callback_data)
        ],
        [
            InlineKeyboardButton(text="📞 Связаться с пользователем", url=f"tg://user?id={user_telegram_id}")
        ]
    ])



    for admin_id in ADMIN_IDS:
        await _send_admin_notification(bot, admin_id, text, buttons, message_with_proof)


async def notify_admin_about_subscription_change_activated(bot: Bot, user_telegram_id: int):
    """
    Уведомляет админов об успешной активации смены подписки.
    """
    message_to_admins = (
        f"✅ Активирована смена подписки!\n"
        f"Пользователь Telegram ID: `{user_telegram_id}`\n"
        f"Смена подписки успешно применена."
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                chat_id=admin_id,
                text=message_to_admins,
                parse_mode="Markdown"
            )
        except Exception as e:
            log(f"Ошибка при отправке уведомления админу {admin_id} об активации смены подписки для пользователя {user_telegram_id}: {e}", level="error")


async def send_keyword_limit_exceeded_notification(
    bot: Bot, 
    telegram_id: int, 
    user_word_limit: int, 
    active_keywords_map: Dict[str, List[int]]
):
    if not bot:
        log("Объект Bot не инициализирован для отправки уведомления о лимите.", level="error")
        return

    # Получаем внутренний user_id по telegram_id
    user_internal_id = await get_internal_user_id_from_telegram_id_db(telegram_id)
    if not user_internal_id:
        log(f"Не удалось получить внутренний user_id для Telegram ID {telegram_id}. Невозможно проверить кулдаун/залогировать уведомление.", level="error")
        return

    # Проверяем кулдаун
    last_notified_time = await get_last_notification_time(user_internal_id, NOTIFICATION_TYPE_KEYWORD_LIMIT)
    
    can_notify = True
    if last_notified_time:
        time_since_last_notification = datetime.now() - last_notified_time
        if time_since_last_notification < timedelta(hours=KEYWORD_LIMIT_NOTIFICATION_COOLDOWN_HOURS):
            can_notify = False
            log(f"DEBUG: Пользователь Telegram ID {telegram_id} был недавно уведомлен о лимите ключевых слов. Пропускаем уведомление.", level="debug")
    
    if can_notify:
        active_words = sorted(list(active_keywords_map.keys()))
        active_words_str = ", ".join([f'"{word}"' for word in active_words])

        message_text = (
            f"🚨 **Внимание! Количество ваших активных ключевых слов превышает лимит подписки.**\n\n"
            f"Ваша текущая подписка позволяет отслеживать до **{user_word_limit}** ключевых слов.\n"
            f"Сейчас у вас добавлено больше слов, чем разрешено, поэтому фильтрация объявлений производится только по следующим **{len(active_words)}** из них:\n\n"
            f"*{active_words_str}*\n\n"
            f"Чтобы все ваши слова снова работали:\n"
            f"1. **Отредактируйте свои фильтры** и удалите лишние ключевые слова (доступно в разделе 'Мои фильтры').\n"
            f"2. **Увеличьте лимит слов**, оформив подписку с большим количеством ключевых слов."
        )
        
        # ДОБАВЛЕНИЕ КНОПКИ: "Моя подписка"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Моя подписка", callback_data="back_to_user_main_subscription_menu")]
        ])

        try:
            await bot.send_message(chat_id=telegram_id, text=message_text, parse_mode="Markdown", reply_markup=keyboard)
            log(f"Уведомление о превышении лимита ключевых слов отправлено пользователю Telegram ID: {telegram_id}", level="info")
            # Логируем отправку уведомления
            await log_notification_sent(user_internal_id, NOTIFICATION_TYPE_KEYWORD_LIMIT)
        except Exception as e:
            log(f"Не удалось отправить уведомление о лимите ключевых слов пользователю Telegram ID {telegram_id}: {e}", level="error")


async def send_prices_to_user(update: Message | CallbackQuery):
    if isinstance(update, CallbackQuery):
        await update.answer() 
        message_to_send = update.message
    else:
        message_to_send = update

    subscriptions_data = await get_all_subscriptions_data()

    response_message_parts = ["📊 **Доступные Подписки и Цены:**\n"]
    current_subscription_name = None

    if not subscriptions_data:
        response_message_parts.append("В базе данных пока нет информации о подписках.")
    else:
        for row in subscriptions_data:
            if row['subscription_name'] != current_subscription_name:
                if current_subscription_name is not None:
                    response_message_parts.append("\n")
                response_message_parts.append(f"✨ **{row['subscription_name']}**\n")
                if row['subscription_description']:
                    response_message_parts.append(f"   _Описание:_ {row['subscription_description']}\n")
                response_message_parts.append(f"   _Лимит слов:_ {row['word_limit']}\n")
                current_subscription_name = row['subscription_name']

            display_price = f"{int(row['price'])} тг" 

            response_message_parts.append(
                f"   - Срок: {row['duration_days']} дней | Цена: {display_price}\n"
            )
    
    response_text = "".join(response_message_parts)

    if message_to_send:
        await message_to_send.answer(
            response_text,
            parse_mode="Markdown"
        )
    else:
        log("ERROR: Объект сообщения для ответа (message_to_send) имеет значение None.", level="error")


async def send_subscription_expired_notification(bot: Bot, user_telegram_id: int):
    log(f"INFO: Отправляю уведомление об истечении подписки пользователю {user_telegram_id}.", level="info")

    text = (
        "⚠️ **Ваша подписка истекла!**\n\n"
        "К сожалению, срок действия вашей подписки завершился. "
        "Для продолжения использования всех функций бота, пожалуйста, приобретите новую подписку."
    )
    
    keyboard = get_expired_subscription_keyboard()

    try:
        await bot.send_message(
            chat_id=user_telegram_id,
            text=text,
            parse_mode="Markdown",
            reply_markup=keyboard
        )
        log(f"INFO: Уведомление об истечении подписки успешно отправлено пользователю {user_telegram_id}.", level="info")
    except Exception as e:
        log(f"ERROR: Не удалось отправить уведомление об истечении подписки пользователю {user_telegram_id}: {e}", level="error")


async def notify_admin_about_proxy_cooldown(bot: Bot, proxy_url: str, error_count: int, cooldown_end_time: float):
    """
    Уведомляет админов, что конкретный прокси отправлен на кулдаун.
    """
    message_to_admins = (
        f"⚠️ Прокси отправлен на кулдаун!\n"
        f"Адрес: `{proxy_url}`\n"
        f"Причина: Достигнуто {error_count} ошибок.\n"
        f"Снова будет доступен: `{time.ctime(cooldown_end_time)}`"
    )
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                chat_id=admin_id,
                text=message_to_admins,
                parse_mode="Markdown"
            )
        except Exception as e:
            log(f"Ошибка при отправке уведомления админу {admin_id} о кулдауне прокси {proxy_url}: {e}", level="error")


async def notify_admin_all_proxies_down(bot: Bot, proxy_urls: List[str], manager):
    """
    Уведомляет админов о критической ситуации, когда все прокси в пуле недоступны.
    Принимает список URL-адресов и экземпляр ProxyManager для получения состояний.
    """
    proxy_list_text = ""
    current_time = time.time()
    
    for proxy_url in proxy_urls:
        
        state = manager.proxy_states.get(proxy_url, {})
        
        error_count = state.get('error_count', 0)
        banned_until = state.get('banned_until', 0)
        
        status_text = "Активен (но недоступен)"
        if banned_until > current_time:
            status_text = f"🚫 На кулдауне до **{time.strftime('%H:%M:%S %d.%m', time.localtime(banned_until))}**"
        elif error_count > 0:
            status_text = f"⚠️ Ошибок: {error_count}/{manager.PROXY_MAX_ERROR_COUNT}"
        
        # Добавляем информацию о прокси в список
        proxy_list_text += f" - `{proxy_url}`: {status_text}\n"

    message_to_admins = (
        f"🚨 КРИТИЧЕСКАЯ ОШИБКА: Все прокси в пуле недоступны!\n"
        f"Бот не сможет выполнять запросы, требующие прокси.\n\n"
        f"Текущий статус **{len(proxy_urls)}** известных прокси:\n"
        f"{proxy_list_text}"
        f"\nНеобходим срочный ручной мониторинг."
    )
    
    # 2. Отправка сообщения админам
    for admin_id in ADMIN_IDS:
        last_sent = await get_last_notification_time(admin_id, NOTIFICATION_TYPE_ALL_PROXIES_DOWN)

        if last_sent and (datetime.now() - last_sent) < timedelta(minutes=ALL_PROXIES_DOWN_NOTIFICATION_COOLDOWN_MINUTES):
            log(f"Уведомление 'all_proxies_down' админу {admin_id} уже отправлялось недавно ({last_sent}). Пропускаем.", level="info")
            continue

        try:
            await bot.send_message(
                chat_id=admin_id,
                text=message_to_admins,
                parse_mode="Markdown"
            )
            await log_notification_sent(admin_id, NOTIFICATION_TYPE_ALL_PROXIES_DOWN)
            log(f"Критическое уведомление о прокси отправлено админу {admin_id}", level="critical")
        except Exception as e:
            log(f"Ошибка при отправке критического уведомления админу {admin_id}: {e}", level="error")