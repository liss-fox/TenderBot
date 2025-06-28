import os
from aiogram import Router, Bot, F, types
from aiogram.types import CallbackQuery, Message
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest
from datetime import datetime
from db import approve_user, delete_user_by_id, get_user_by_db_id, get_all_users, get_user_name_by_telegram_id, \
    get_all_keywords,get_all_subscriptions_data, get_subscription_types_for_admin, get_prices_for_subscription_type, \
    update_subscription_price 
from db import get_user_info_by_internal_id
from keyboards import get_menu, generate_users_keyboard, get_admin_price_menu_keyboard, \
    get_subscription_types_keyboard, get_subscription_durations_keyboard, get_confirmation_keyboard
from db_subscriptions import (
    add_user_subscription,  
    delete_pending_operation,
    get_pending_operation,
    get_user_subscription_info,
    get_subscription_price_details,
    get_active_user_subscription,
    deactivate_user_subscription
)
from utils.subscription_utils import activate_subscription_change_for_user
from config import ADMIN_IDS
from states import PriceEditing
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

@admin_router.message(F.text == "💰 Цены")
@admin_router.callback_query(F.data == "admin_prices_menu")
async def show_admin_price_menu(update: Message | CallbackQuery, state: FSMContext):
    if isinstance(update, Message):
        chat_id = update.chat.id
        message = update
    else: # It's a CallbackQuery
        await update.answer() # Answer the callback query to remove the loading spinner
        chat_id = update.message.chat.id
        message = update.message # Get the message object from the callback query

    sent_message = await message.answer("Выберите действие:", reply_markup=get_admin_price_menu_keyboard())
    await state.update_data(current_admin_menu_message_id=sent_message.message_id)

@admin_router.callback_query(F.data == "show_all_prices")
async def show_all_subscriptions_for_admin_callback(callback: CallbackQuery):
    await callback.answer()
    subscriptions_data = await get_all_subscriptions_data()

    if not subscriptions_data:
        await callback.message.answer("В базе данных пока нет информации о подписках.")
        return

    response_message = "📊 **Доступные Подписки и Цены:**\n\n"
    current_subscription_name = None

    for row in subscriptions_data:
        if row['subscription_name'] != current_subscription_name:
            if current_subscription_name is not None:
                response_message += "\n"
            response_message += f"✨ **{row['subscription_name']}**\n"
            response_message += f"   _Описание:_ {row['subscription_description']}\n"
            response_message += f"   _Лимит слов:_ {row['word_limit']}\n"
            current_subscription_name = row['subscription_name']

        display_price = f"{row['price']} тг"

        response_message += (
            f"   - Срок: {row['duration_days']} дней | Цена: {display_price}\n"
        )

    await callback.message.answer(response_message, parse_mode="Markdown")

# --- Начать процесс редактирования цен (шаг 1: выбор типа подписки) ---
@admin_router.callback_query(F.data == "edit_prices_start")
async def choose_subscription_type(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    types = get_subscription_types_for_admin()

    if not types:
        await callback.message.edit_text("Типы подписок не найдены.", reply_markup=None) 
        await state.clear()
        return

    keyboard = get_subscription_types_keyboard(types)

    await callback.message.edit_text(
        "Выберите тип подписки для редактирования:",
        reply_markup=keyboard
    )

    await state.update_data(current_message_id=callback.message.message_id)
    await state.set_state(PriceEditing.choosing_subscription_type)


# --- Выбор срока подписки (шаг 2) ---
@admin_router.callback_query(PriceEditing.choosing_subscription_type, F.data.startswith("edit_sub_type:"))
async def choose_duration(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    subscription_type_id = int(callback.data.split(":")[1])

    selected_type_data = next((t for t in get_subscription_types_for_admin() if t['id'] == subscription_type_id), None)
    if not selected_type_data:
        await callback.message.edit_text("Ошибка: Тип подписки не найден.", reply_markup=None)
        await state.clear()
        return

    prices = get_prices_for_subscription_type(subscription_type_id)

    if not prices:
        await callback.message.edit_text(
            f"Для подписки '{selected_type_data['name']}' нет ценовых предложений.",
            reply_markup=None #
        )
        await state.clear()

        types = get_subscription_types_for_admin()
        keyboard = get_subscription_types_keyboard(types)
        await callback.message.answer(
            "Пожалуйста, выберите другой тип подписки или отмените действие:",
            reply_markup=keyboard
        )
        await state.set_state(PriceEditing.choosing_subscription_type) 
        return

    keyboard = get_subscription_durations_keyboard(prices, selected_type_data['name'])
    await callback.message.edit_text(
        f"Выберите срок для '{selected_type_data['name']}':",
        reply_markup=keyboard
    )
    await state.update_data(selected_subscription_type_id=subscription_type_id)
    await state.update_data(prev_callback_data="edit_prices_start")
    await state.set_state(PriceEditing.choosing_duration)


# --- Ввод новой цены (шаг 3) ---
@admin_router.callback_query(PriceEditing.choosing_duration, F.data.startswith("edit_price:"))
async def ask_for_new_price(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    price_id = int(callback.data.split(":")[1])

    data = await state.get_data()
    selected_subscription_type_id = data.get('selected_subscription_type_id')

    prices = get_prices_for_subscription_type(selected_subscription_type_id)
    selected_price_item = next((p for p in prices if p['id'] == price_id), None)

    if not selected_price_item:
        await callback.message.edit_text("Ошибка: Ценовое предложение не найдено.", reply_markup=None)
        await state.clear()
        return

    await state.update_data(
        editing_price_id=price_id,
        old_price_value=selected_price_item['price'],
        duration_days=selected_price_item['duration_days']
    )

    await callback.message.edit_text(
        f"Текущая цена для {selected_price_item['duration_days']} дней: "
        f"**{selected_price_item['price']} TG**\n\n"
        "Введите новую цену (только целое число):",
        parse_mode="Markdown",
        reply_markup=None 
    )

    await state.update_data(prev_callback_data=f"edit_sub_type:{selected_subscription_type_id}")
    await state.set_state(PriceEditing.entering_new_price)


# --- Обработка ввода новой цены (шаг 4) ---
@admin_router.message(PriceEditing.entering_new_price)
async def process_new_price_input(message: Message, state: FSMContext):
    try:
        new_price = int(message.text)
        if new_price < 0:
            await message.answer("Цена не может быть отрицательной. Пожалуйста, введите положительное целое число.")
            return
    except ValueError:
        await message.answer("Неверный формат. Пожалуйста, введите только целое число для новой цены.")
        return

    data = await state.get_data()
    old_price_value = data['old_price_value']
    duration_days = data['duration_days']

    await state.update_data(new_price_value=new_price)

    confirmation_keyboard = get_confirmation_keyboard()

    sent_message = await message.answer(
        f"Подтвердите изменение цены для {duration_days} дней:\n"
        f"Старая цена: **{old_price_value} TG**\n"
        f"Новая цена: **{new_price} TG**\n",
        reply_markup=confirmation_keyboard,
        parse_mode="Markdown"
    )
    await state.update_data(current_message_id=sent_message.message_id)
    await state.set_state(PriceEditing.confirming_price_change)


# --- Подтверждение или отмена (шаг 5) ---
@admin_router.callback_query(PriceEditing.confirming_price_change, F.data.in_({"confirm_price_change", "cancel_price_change"}))
async def handle_price_confirmation(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    message_to_edit_id = data.get('current_message_id') # Получаем ID сообщения для редактирования

    if callback.data == "confirm_price_change":
        price_id = data['editing_price_id']
        new_price = data['new_price_value']
        duration_days = data['duration_days']

        try:
            if update_subscription_price(price_id, new_price):
                text = f"Цена для {duration_days} дней успешно обновлена на **{new_price} TG**."
            else:
                text = "Произошла ошибка при обновлении цены."
            if message_to_edit_id:
                await callback.bot.edit_message_text(
                    chat_id=callback.message.chat.id,
                    message_id=message_to_edit_id,
                    text=text,
                    parse_mode="Markdown",
                    reply_markup=None # Убираем клавиатуру после действия
                )
            else:
                await callback.message.answer(text, parse_mode="Markdown") # Ответ, если не удалось отредактировать
        except TelegramBadRequest:
            await callback.message.answer(text, parse_mode="Markdown") # Если сообщение не изменилось или старое
    else: # Отмена
        text = "Изменение цены отменено."
        try:
            if message_to_edit_id:
                await callback.bot.edit_message_text(
                    chat_id=callback.message.chat.id,
                    message_id=message_to_edit_id,
                    text=text,
                    reply_markup=None
                )
            else:
                await callback.message.answer(text)
        except TelegramBadRequest:
             await callback.message.answer(text)

    await callback.message.answer("Операция завершена. Выберите следующее действие:", reply_markup=get_admin_price_menu_keyboard())
    await state.clear()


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
                    try:
                        current_end_date_obj = datetime.strptime(current_active_sub['end_date'], '%Y-%m-%dT%H:%M:%S.%f')
                        # Новая подписка начинается сразу после окончания старой
                        new_start_date = current_end_date_obj 
                        # Если текущая дата уже позже даты окончания, начинаем с текущего момента
                        if new_start_date < datetime.now():
                             new_start_date = datetime.now()
                    except ValueError as e:
                        log(f"WARNING: Не удалось распарсить end_date текущей подписки {current_active_sub['id']}: {e}. Используем текущее время как start_date для новой подписки.", level="warning")
                        new_start_date = datetime.now()

                    # 3. Создаем новую запись подписки с operation_type='renewal'
                    new_subscription_id = await add_user_subscription(
                        internal_user_id,
                        pending_operation['target_subscription_price_id'],
                        operation_type='renewal',
                        start_date=new_start_date # Передаем рассчитанную дату начала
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


