import os
from aiogram import Router, Bot, F, types
from aiogram.types import CallbackQuery, Message
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest
from datetime import datetime, timedelta
from db import approve_user, delete_user_by_id, get_user_by_db_id, get_all_users, get_user_name_by_telegram_id, \
    get_all_keywords,get_all_subscriptions_data, update_subscription_price 
from db import get_user_info_by_internal_id
from keyboards import (
    get_menu, 
    generate_users_keyboard,
    get_payment_cards_list_keyboard
)
from db_subscriptions import (
    add_user_subscription,  
    delete_pending_operation,
    get_pending_operation,
    get_user_subscription_info,
    get_subscription_price_details,
    get_active_user_subscription,
    deactivate_user_subscription,
    get_all_active_subscriptions_for_admin
)
from db_payment_cards import (
    get_all_active_payment_cards
)
from utils.subscription_utils import activate_subscription_change_for_user
from config import ADMIN_IDS
from states import CardManagementStates
from logger import log


admin_router = Router()


async def notify_admin(bot: Bot, data: dict, telegram_id: int):
    text = (
        f"📨 Новый пользователь зарегистрировался:\n\n"
        f"👤 {data['first_name']} {data['last_name']}\n"
        f"📞 {data['phone']}\n"
        f"💬 {data['comment']}\n"
        f"🆔 Telegram ID: {telegram_id}"
    )

    '''
    buttons = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve_{telegram_id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_{telegram_id}")
        ]
    ])
    '''

    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(chat_id=admin_id, text=text, reply_markup=buttons)
        except Exception as e:
            print(f"[Ошибка отправки админу {admin_id}]: {e}")


'''
# 👤 Обработка одобрения
@admin_router.callback_query(F.data.startswith("approve_"))
async def handle_approve(callback: CallbackQuery):
    user_id = int(callback.data.split("_")[1])
    approve_user(user_id)

    user = get_user_name_by_telegram_id(user_id)
    name = f"{user['first_name']} {user['last_name']}" if user else f"ID: {user_id}"

    await callback.bot.send_message(chat_id=user_id, text="✅ Ваша заявка одобрена. Добро пожаловать!")
    await callback.bot.send_message(chat_id=user_id, text="Открываю меню:", reply_markup=get_menu())
    await callback.message.edit_text(f"✅ Заявка одобрена для пользователя: {name}")
    await callback.answer()


# 🚫 Обработка отклонения
@admin_router.callback_query(F.data.startswith("reject_"))
async def handle_reject(callback: CallbackQuery):
    user_id = int(callback.data.split("_")[1])
    delete_user_by_id(user_id)

    await callback.bot.send_message(chat_id=user_id, text="❌ Ваша заявка отклонена.")
    await callback.message.edit_text("❌ Заявка отклонена.")
    await callback.answer()
'''

#####################################################

@admin_router.message(F.text == "👥 Пользователи")
async def show_users(message: Message):
    users = get_all_users()
    page_number = 0
    keyboard = generate_users_keyboard(users, page_number)
    await message.answer("👥 Пользователи (Страница 1):", reply_markup=keyboard)

@admin_router.callback_query(lambda c: c.data.startswith("users_page_"))
async def paginate_users(callback: CallbackQuery):
    page_number = int(callback.data.split("_")[-1])
    users = get_all_users() 
    keyboard = generate_users_keyboard(users, page_number)

    text = f"👥 Пользователи (Страница {page_number + 1}):"

    await callback.bot.edit_message_text(
        chat_id=callback.message.chat.id,
        message_id=callback.message.message_id,
        text=text,
        reply_markup=keyboard
    )
    await callback.answer()

@admin_router.callback_query(F.data.startswith("user_"))
async def show_user_details(callback: CallbackQuery):
    user_id = int(callback.data.split("_")[1])
    user = get_user_by_db_id(user_id)

    if not user:
        await callback.answer("Пользователь не найден.", show_alert=True)
        return

    # Извлечение данных
    id, telegram_id, first_name, last_name, phone, comment, is_approved, created_at = user

    text = (
        f"<b>👤 Информация о пользователе:</b>\n\n"
        f"<b>ID:</b> {id}\n"
        f"<b>Имя:</b> {first_name}\n"
        f"<b>Фамилия:</b> {last_name}\n"
        f"<b>Телефон:</b> {phone}\n"
        f"<b>Комментарий:</b> {comment}\n"
        f"<b>Одобрен:</b> {'✅' if is_approved else '❌'}\n"
        f"<b>Создан:</b> {created_at}"
    )

    # Клавиатура
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"edit_user_{id}"),
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"delete_user_{id}")
        ],
        [
            InlineKeyboardButton(text="🔙 Назад", callback_data="users_page_0")
        ]
    ])

    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode="HTML")
    await callback.answer()


@admin_router.callback_query(F.data.startswith("delete_user_"))
async def delete_user(callback: CallbackQuery):
    user_id = int(callback.data.split("_")[2])

    delete_user_by_id(user_id)

    await callback.bot.edit_message_text(
        chat_id=callback.message.chat.id,
        message_id=callback.message.message_id,
        text="✅ Пользователь удалён.",
        reply_markup=None
    )

    await callback.answer("Пользователь удалён")

#####################################################


@admin_router.message(F.text == "📜 Логи")
async def send_logs_file(message: types.Message):
    log_file = "logs/bot.log"

    if not os.path.exists(log_file):
        await message.answer("❌ Лог-файл не найден.")
        return

    await message.answer_document(types.FSInputFile(log_file), caption="📁 Текущий лог-файл: `bot.log`")


@admin_router.message(F.text == "🗝️ Ключевые слова")
async def send_all_keywords(message: types.Message):
    keywords = get_all_keywords()

    if not keywords:
        await message.answer("Ключевые слова не найдены.")
        return

    # Объединяем все ключевые слова в одну строку через запятую
    text = ", ".join(keywords)

    # Обрезаем, если слишком длинно
    if len(text) > 4000:
        text = text[:3990] + "\n..."

    await message.answer(f"🗝️ Активные ключевые слова:\n\n{text}")




#########



@admin_router.callback_query(F.data.startswith("activate_op_"))
async def handle_activate_operation(callback: CallbackQuery, bot: Bot):
    await callback.answer()
    
    parts = callback.data.split("_")
    if len(parts) < 4:
        log(f"ERROR: Incorrect callback data format for activation: {callback.data}", level="error")
        await callback.message.answer("Ошибка: некорректные данные для активации.")
        return

    try:
        internal_user_id = int(parts[2]) # internal_user_id
        operation_type = parts[3] # 'purchase', 'renewal', 'change'
        target_price_id = int(parts[4]) if len(parts) > 4 else None # target_price_id (может отсутствовать для 'change')
    except (ValueError, IndexError) as e:
        log(f"ERROR: Failed to parse callback data for activation: {callback.data}. Error: {e}", level="error")
        await callback.message.answer("Ошибка: не удалось распознать данные для активации.")
        return

    pending_operation = await get_pending_operation(internal_user_id, operation_type)
    if not pending_operation:
        await callback.message.answer(f"⚠️ Ожидающая операция '{operation_type}' для пользователя {internal_user_id} не найдена или уже обработана.")
        return

    user_db_info = await get_user_info_by_internal_id(internal_user_id)
    if not user_db_info:
        log(f"ERROR: User not found in DB for internal_user_id: {internal_user_id}", level="error")
        await callback.message.answer(f"⚠️ Пользователь с ID {internal_user_id} не найден в базе данных.")
        return
    user_telegram_id = user_db_info['telegram_id']

    activation_success = False
    message_to_user = ""
    message_to_admin = ""
    
    if operation_type == 'purchase':
        if await add_user_subscription(internal_user_id, pending_operation['target_subscription_price_id']):
            activation_success = True
            message_to_user = "🎉 **Ваша подписка успешно активирована!**\nТеперь вы можете пользоваться всеми функциями бота."
            message_to_admin = f"✅ Подписка активирована для пользователя с ID: {internal_user_id} (Покупка)."
            # Отправляем детали новой подписки пользователю
            sub_info = await get_user_subscription_info(internal_user_id) # Получаем инфо о новой активной подписке
            if sub_info and sub_info.get('end_date'):
                try:
                    end_date_obj = datetime.strptime(sub_info['end_date'], '%Y-%m-%dT%H:%M:%S.%f')
                    await bot.send_message(
                        chat_id=user_telegram_id, 
                        text=f"Ваша новая подписка: {sub_info['subscription_name']} до {end_date_obj.strftime('%d.%m.%Y')}.",
                        parse_mode="Markdown"
                    )
                except ValueError as e:
                    log(f"WARNING: Could not parse end_date for user {user_telegram_id}: {sub_info['end_date']}. Error: {e}", level="warning")

        else:
            message_to_admin = f"⚠️ Ошибка при активации покупки подписки для пользователя с ID: {internal_user_id}. Проверьте логи."

    elif operation_type == 'renewal':
        # --- Измененная логика для продления ---
        price_details = await get_subscription_price_details(pending_operation['target_subscription_price_id'])
        if not price_details:
            message_to_admin = f"⚠️ Ошибка: не найдены детали цены для продления {pending_operation['target_subscription_price_id']} для пользователя {internal_user_id}."
        else:
            current_active_sub = await get_active_user_subscription(internal_user_id)
            if not current_active_sub:
                message_to_admin = f"⚠️ Ошибка: активная подписка для пользователя {internal_user_id} не найдена для продления."
            else:
                # 1. Деактивируем текущую активную подписку
                deactivation_successful = await deactivate_user_subscription(current_active_sub['id'])

                if deactivation_successful:
                    # 2. Определяем start_date для новой подписки (конец старой или текущее время)
                    new_start_date = datetime.now() # Дата начала новой подписки - всегда текущий момент

                    renewal_term_days = price_details['duration_days']

                    try:
                        current_end_date_obj = datetime.fromisoformat(current_active_sub['end_date'])
                    except ValueError as e:
                        log(f"WARNING: Не удалось распарсить end_date текущей подписки {current_active_sub['id']}: {e}. Считаем ее истекшей для расчета end_date новой подписки.", level="warning")
                        # Если не парсится, считаем, что она истекла и не влияет на продление от своей даты
                        current_end_date_obj = datetime.now() 

                    effective_start_for_renewal_calc = max(datetime.now(), current_end_date_obj)

                    desired_final_end_date = effective_start_for_renewal_calc + timedelta(days=renewal_term_days)

                    duration_delta_for_new_record = desired_final_end_date - new_start_date
                    calculated_effective_duration_days = max(0, duration_delta_for_new_record.days + (1 if duration_delta_for_new_record.microseconds > 0 or duration_delta_for_new_record.seconds > 0 else 0))

                    if calculated_effective_duration_days <= 0:
                        log(f"ERROR: Рассчитанная эффективная длительность для новой записи продления составила 0 или меньше дней для user {internal_user_id}. Desired end date: {desired_final_end_date}, New start date: {new_start_date_for_new_record}", level="error")
                        message_to_admin = f"⚠️ Ошибка: Рассчитанная длительность для продления равна 0. Проверьте логи для пользователя {internal_user_id}."
                        await bot.send_message(chat_id=user_telegram_id, text="Произошла ошибка при расчете длительности продления. Пожалуйста, свяжитесь с администратором.")
                        return activation_success, message_to_user, message_to_admin

                    # 3. Создаем новую запись подписки с operation_type='renewal'
                    new_subscription_id = await add_user_subscription(
                        internal_user_id,
                        pending_operation['target_subscription_price_id'],
                        operation_type='renewal',
                        start_date=new_start_date, # Передаем рассчитанную дату начала
                        effective_duration_days=calculated_effective_duration_days
                    )

                    if new_subscription_id:
                        activation_success = True
                        message_to_user = "🥳 **Ваша подписка успешно продлена!**"
                        message_to_admin = f"✅ Подписка продлена для пользователя с ID: {internal_user_id} (Продление). Новая подписка ID: {new_subscription_id}"
                        
                        # Информируем пользователя о новой дате окончания
                        sub_info = await get_user_subscription_info(new_subscription_id) # Получаем инфо о только что созданной подписке
                        if sub_info and sub_info.get('end_date'):
                            try:
                                end_date_obj = datetime.strptime(sub_info['end_date'], '%Y-%m-%dT%H:%M:%S.%f')
                                await bot.send_message(
                                    chat_id=user_telegram_id, 
                                    text=f"Ваша подписка теперь активна до: {end_date_obj.strftime('%d.%m.%Y')}.",
                                    parse_mode="Markdown"
                                )
                            except ValueError as e:
                                log(f"WARNING: Could not parse end_date for user {user_telegram_id}: {sub_info['end_date']}. Error: {e}", level="warning")
                    else:
                        message_to_admin = f"⚠️ Ошибка при создании новой записи подписки для пользователя {internal_user_id} при продлении. Проверьте логи."
                else:
                    message_to_admin = f"⚠️ Ошибка при деактивации текущей подписки {current_active_sub['id']} для пользователя {internal_user_id} при продлении. Проверьте логи."

    elif operation_type == 'change':
        activation_success = await activate_subscription_change_for_user(internal_user_id, bot)
        if activation_success:
            message_to_user = "🥳 **Ваша смена подписки успешно активирована!** Можете пользоваться новым тарифом."
            message_to_admin = f"✅ Смена подписки активирована для пользователя с ID: {internal_user_id}."
        else:
            message_to_admin = f"⚠️ Ошибка при активации смены подписки для пользователя с ID: {internal_user_id}. Проверьте логи."
    
    if activation_success:
        await delete_pending_operation(internal_user_id, operation_type) # Удаляем ожидающую операцию после успешной активации
        try:
            await bot.send_message(chat_id=user_telegram_id, text=message_to_user, parse_mode="Markdown", reply_markup=get_menu())
        except Exception as e:
            log(f"ERROR: Could not notify user {user_telegram_id} about successful {operation_type} activation: {e}", level="error")
        await callback.message.answer(message_to_admin)
    else:
        await callback.message.answer(message_to_admin) # Отвечаем админу об ошибке

    original_text = callback.message.caption if callback.message.caption else callback.message.text
    contact_button = InlineKeyboardButton(
        text="📞 Связаться с пользователем",
        url=f"tg://user?id={user_telegram_id}"
    )
    status_emoji = "✅" if activation_success else "❌"
    updated_caption = f"{status_emoji} {original_text.splitlines()[0]}\n\n" \
                      f"**Статус: {'Активировано' if activation_success else 'Ошибка активации'}**\n" \
                      f"{original_text[original_text.find('👥'):]}" # Сохраняем остальную часть оригинального текста

    updated_buttons = InlineKeyboardMarkup(inline_keyboard=[[contact_button]])

    try:
        if callback.message.photo or callback.message.document:
            await callback.message.edit_caption(
                caption=updated_caption,
                reply_markup=updated_buttons,
                parse_mode="Markdown"
            )
        else:
            await callback.message.edit_text(
                text=updated_caption,
                reply_markup=updated_buttons,
                parse_mode="Markdown"
            )
    except TelegramBadRequest as e:
        log(f"WARNING: Could not edit admin message {callback.message.message_id} after {operation_type} activation: {e}", level="warning")



@admin_router.callback_query(F.data.startswith("decline_op_"))
async def handle_decline_operation(callback: CallbackQuery, bot: Bot):
    
    operation_type_map_ru = {
    'purchase': 'покупку подписки',
    'renewal': 'продление подписки',
    'change': 'смену подписки'
    }
    await callback.answer()

    parts = callback.data.split("_")
    # Ожидаемый формат: decline_op_{internal_user_id}_{operation_type}
    if len(parts) < 4:
        log(f"ERROR: Incorrect callback data format for decline: {callback.data}", level="error")
        await callback.message.answer("Ошибка: некорректные данные для отклонения.")
        return

    try:
        internal_user_id = int(parts[2]) # internal_user_id
        operation_type = parts[3] # 'purchase', 'renewal', 'change'
    except (ValueError, IndexError) as e:
        log(f"ERROR: Failed to parse callback data for decline: {callback.data}. Error: {e}", level="error")
        await callback.message.answer("Ошибка: не удалось распознать данные для отклонения.")
        return

    user_db_info = await get_user_info_by_internal_id(internal_user_id)
    user_telegram_id = None
    if user_db_info:
        user_telegram_id = user_db_info['telegram_id']
    else:
        log(f"WARNING: User not found in DB for internal_user_id: {internal_user_id} during decline operation.", level="warning")

    # Удаляем ожидающую операцию из БД
    deletion_success = await delete_pending_operation(internal_user_id, operation_type)

    message_to_user = ""
    if deletion_success:
        message_to_user = (
            f"❌ **Ваш платеж за {operation_type_map_ru.get(operation_type, 'операцию с подпиской')} был отклонен.**\n\n"
            f"Пожалуйста, свяжитесь с администратором для уточнения информации "
            f"или предоставьте другой чек, если предыдущий был недействителен."
        )
        await callback.message.answer(f"❌ Платеж отклонен для пользователя с ID: {internal_user_id} ({operation_type}). Заявка удалена.")
    else:
        message_to_user = (
            f"❌ **Ваш платеж за {operation_type_map_ru.get(operation_type, 'операцию с подпиской')} был отклонен.** "
            f"При обработке произошла ошибка, возможно, заявка уже была удалена."
        )
        await callback.message.answer(f"⚠️ Не удалось отклонить платеж для пользователя с ID: {internal_user_id} ({operation_type}). Возможно, заявка уже обработана.")
        log(f"WARNING: Failed to delete pending operation type '{operation_type}' for user {internal_user_id} during decline.", level="warning")

    if user_telegram_id:
        try:
            await bot.send_message(
                chat_id=user_telegram_id,
                text=message_to_user,
                parse_mode="Markdown",
                reply_markup=get_menu()
            )
        except Exception as e:
            log(f"ERROR: Could not notify user {user_telegram_id} about declined {operation_type} payment: {e}", level="error")

    original_text = callback.message.caption if callback.message.caption else callback.message.text
    contact_button = InlineKeyboardButton(
        text="📞 Связаться с пользователем",
        url=f"tg://user?id={user_telegram_id}"
    ) if user_telegram_id else InlineKeyboardButton(text="Пользователь не найден", callback_data="no_action")

    status_emoji = "❌"
    updated_caption = f"{status_emoji} {original_text.splitlines()[0]}\n\n" \
                      f"**Статус: Отклонено**\n" \
                      f"{original_text[original_text.find('👥'):]}"

    updated_buttons = InlineKeyboardMarkup(inline_keyboard=[[contact_button]])

    try:
        if callback.message.photo or callback.message.document:
            await callback.message.edit_caption(
                caption=updated_caption,
                reply_markup=updated_buttons,
                parse_mode="Markdown"
            )
        else:
            await callback.message.edit_text(
                text=updated_caption,
                reply_markup=updated_buttons,
                parse_mode="Markdown"
            )
    except TelegramBadRequest as e:
        log(f"WARNING: Could not edit admin message {callback.message.message_id} after {operation_type} decline: {e}", level="warning")

###########################################

@admin_router.message(F.text == "✉️ Подписки", F.from_user.id.in_(ADMIN_IDS))
async def show_active_subscriptions_for_admin(message: Message, state: FSMContext):
    admin_id = message.from_user.id
    log(f"INFO: Админ {admin_id} запросил список активных подписок.", level="info")

    active_subscriptions = await get_all_active_subscriptions_for_admin()

    if not active_subscriptions:
        await message.answer("ℹ️ В данный момент нет активных подписок.")
        log(f"INFO: Нет активных подписок для отображения для админа {admin_id}.", level="info")
        return

    response_parts = ["📊 **Активные Подписки:**"]
    
    for sub in active_subscriptions:
        user_info = ""
        if sub.get('user_username'):
            user_info = f"@{sub['user_username']}"
        elif sub.get('user_first_name') or sub.get('user_last_name'):
            user_info = f"{sub.get('user_first_name', '')} {sub.get('user_last_name', '')}".strip()
        
        # Если username и имя отсутствуют, используем Telegram ID
        if not user_info:
            user_info = f"ID: {sub['user_telegram_id']}"
        else:
            user_info += f" (ID: {sub['user_telegram_id']})" # Добавляем ID в скобках

        end_date_obj = datetime.fromisoformat(sub['end_date'])
        
        response_parts.append(
            f"\n👤 **{user_info}**\n"
            f"✨ **{sub['subscription_type_name']}** ({sub['word_limit']} слов)\n"
            f"🗓 До: **{end_date_obj.strftime('%d.%m.%Y %H:%M')}**\n" 
            f"💰 {int(sub['bought_price_amount'])} тг ({sub['bought_duration_days']} дней.)"
        )
    
    final_response_text = "\n".join(response_parts)

    await message.answer(final_response_text, parse_mode="Markdown")
    log(f"INFO: Админу {admin_id} отправлен список из {len(active_subscriptions)} активных подписок.", level="info")


###########################################




