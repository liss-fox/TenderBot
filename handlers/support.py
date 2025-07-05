from aiogram import F, Router
from aiogram.types import Message, ReplyKeyboardRemove, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.filters import StateFilter
from states import SupportStates 
from logger import log
from config import ADMIN_IDS

support_router = Router()

from db_support import (
    create_support_ticket, 
    get_support_ticket_by_id, 
    update_support_ticket_status_and_reply
)
from db import (
    get_full_user_info_by_telegram_id
)
from keyboards import (
    cancel_keyboard, 
    admin_cancel_reply_keyboard
)
from states import AdminStates

@support_router.message(F.text == "✉️ Связь с поддержкой")
async def contact_admin_start(message: Message, state: FSMContext):
    user_telegram_id = message.from_user.id
    log(f"Пользователь {user_telegram_id} инициировал связь с поддержкой.", level="info")
    
    await message.answer(
        "📝 Пожалуйста, введите ваше сообщение для администратора. "
        "Опишите проблему или вопрос как можно подробнее.\n\n"
        "Мы свяжемся с Вами в ближайшее время.",
        reply_markup=cancel_keyboard()
    )
    await state.set_state(SupportStates.awaiting_admin_message)


@support_router.callback_query(F.data == "cancel_and_exit_action", SupportStates.awaiting_admin_message)
async def cancel_support_callback(callback_query: CallbackQuery, state: FSMContext):
    user_telegram_id = callback_query.from_user.id
    log(f"Пользователь {user_telegram_id} отменил связь с поддержкой через колбэк.", level="info")

    await state.clear()
    await callback_query.answer("Отправка сообщения отменена.")
    await callback_query.message.edit_text("✅ Отправка сообщения отменена.")  


@support_router.message(StateFilter(SupportStates.awaiting_admin_message))
async def process_user_admin_message(message: Message, state: FSMContext):
    user_telegram_id = message.from_user.id
    user_username = message.from_user.username
    user_first_name = message.from_user.first_name
    user_last_name = message.from_user.last_name

    user_info_str = f"От пользователя: {user_telegram_id}"
    if user_username:
        user_info_str += f" (@{user_username})"
    if user_first_name:
        user_info_str += f", Имя: {user_first_name}"
    if user_last_name:
        user_info_str += f" {user_last_name}"
    
    ticket_id = await create_support_ticket(user_telegram_id, message.text)
    if ticket_id is None:
        await message.answer("Произошла ошибка при регистрации вашего сообщения. Пожалуйста, попробуйте позже.")
        await state.clear()
        log(f"ERROR: Не удалось создать тикет поддержки для пользователя {user_telegram_id}.", level="error")
        return

    admin_message_text = (
        f"✉️ **НОВОЕ СООБЩЕНИЕ В ПОДДЕРЖКЕ**\n\n"
        f"**{user_info_str}**\n\n"
        f"**Сообщение:**\n{message.text}\n\n"
        f"_{{ID тикета: {ticket_id}}}_" # Добавляем ID тикета для админа
    )

    reply_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="➡️ Ответить пользователю",
                callback_data=f"admin_reply_ticket:{ticket_id}" # Передаем ID тикета
            )
        ]
    ])

    for admin_id in ADMIN_IDS:
        try:
            await message.bot.send_message(
                chat_id=admin_id,
                text=admin_message_text,
                parse_mode="Markdown",
                reply_markup=reply_keyboard
            )
            log(f"INFO: Сообщение от пользователя {user_telegram_id} (тикет {ticket_id}) переслано админу {admin_id}.", level="info")
        except Exception as e:
            log(f"ERROR: Не удалось переслать сообщение от {user_telegram_id} (тикет {ticket_id}) админу {admin_id}: {e}", level="error")


    await message.answer("✅ Ваше сообщение отправлено администрации. Мы свяжемся с вами в ближайшее время.")
    await state.clear()
    log(f"INFO: Пользователь {user_telegram_id} успешно отправил сообщение в поддержку.", level="info")


@support_router.callback_query(F.data.startswith("admin_reply_ticket:"))
async def admin_reply_callback(callback: CallbackQuery, state: FSMContext):
    admin_telegram_id = callback.from_user.id
    
    if admin_telegram_id not in ADMIN_IDS:
        await callback.answer("У вас нет прав для выполнения этой операции.", show_alert=True)
        log(f"WARNING: Неадмин {admin_telegram_id} попытался использовать кнопку admin_reply_ticket.", level="warning")
        return

    _, ticket_id_str = callback.data.split(":", 1)
    ticket_id = int(ticket_id_str)

    ticket_info = await get_support_ticket_by_id(ticket_id)
    if not ticket_info:
        await callback.answer("Ошибка: Тикет не найден или уже удален.", show_alert=True)
        log(f"ERROR: Админ {admin_telegram_id} попытался ответить на несуществующий тикет ID {ticket_id}.", level="error")
        await state.clear()
        return
        
    if ticket_info['status'] != 'open':
        await callback.answer(f"Этот тикет уже '{ticket_info['status']}'. Отвечать можно только на открытые тикеты.", show_alert=True)
        log(f"INFO: Админ {admin_telegram_id} попытался ответить на тикет {ticket_id} со статусом '{ticket_info['status']}'.", level="info")
        return

    await update_support_ticket_status_and_reply(ticket_id, 'in_progress', admin_telegram_id=admin_telegram_id)

    log(f"INFO: Админ {admin_telegram_id} инициировал ответ по тикету {ticket_id} (пользователю {ticket_info['user_telegram_id']}).", level="info")

    await state.set_state(AdminStates.awaiting_user_reply_message)
    await state.update_data(current_ticket_id=ticket_id)

    await callback.message.answer(
        f"💬 Введите сообщение для пользователя `{ticket_info['user_telegram_id']}` (Тикет ID: `{ticket_id}`).\n\n"
        f"**Сообщение пользователя:**\n_{ticket_info['user_message_text']}_\n\n" # Показываем админу исходное сообщение
        f"Бот перешлет ваш ответ напрямую этому пользователю."
        , parse_mode="Markdown",
        reply_markup=admin_cancel_reply_keyboard(ticket_id)
    )
    await callback.answer()

@support_router.callback_query(F.data.startswith("admin_cancel_reply:"), AdminStates.awaiting_user_reply_message)
async def admin_cancel_reply_callback(callback_query: CallbackQuery, state: FSMContext):
    admin_telegram_id = callback_query.from_user.id

    _, ticket_id_str = callback_query.data.split(":", 1)
    ticket_id = int(ticket_id_str)

    log(f"INFO: Админ {admin_telegram_id} отменил ответ на тикет {ticket_id} через колбэк.", level="info")
    await update_support_ticket_status_and_reply(ticket_id, 'open', admin_telegram_id=admin_telegram_id)

    await state.clear()
    await callback_query.answer("Отправка ответа отменена.")
    await callback_query.message.edit_text("✅ Отправка ответа пользователю отменена. Статус тикета возвращен на 'open'.")


@support_router.message(StateFilter(AdminStates.awaiting_user_reply_message), F.from_user.id.in_(ADMIN_IDS))
async def process_admin_reply_message(message: Message, state: FSMContext):
    admin_telegram_id = message.from_user.id
    state_data = await state.get_data()
    current_ticket_id = state_data.get("current_ticket_id")

    if not current_ticket_id:
        await message.answer("⚠️ Ошибка: не удалось определить тикет для ответа. Пожалуйста, попробуйте снова.")
        await state.clear()
        log(f"ERROR: Админ {admin_telegram_id} попытался ответить, но current_ticket_id не найден в state.", level="error")
        return

    # Получаем информацию о тикете, чтобы узнать user_telegram_id
    ticket_info = await get_support_ticket_by_id(current_ticket_id)
    if not ticket_info:
        await message.answer("⚠️ Ошибка: оригинальный тикет не найден. Возможно, он был удален.")
        await state.clear()
        log(f"ERROR: Админ {admin_telegram_id} пытался ответить на тикет {current_ticket_id}, но он не найден в БД.", level="error")
        return
    
    target_user_telegram_id = ticket_info['user_telegram_id']

    reply_text = f"✉️ **Ответ от администрации:**\n\n{message.text}"

    try:
        await message.bot.send_message(
            chat_id=target_user_telegram_id,
            text=reply_text,
            parse_mode="Markdown"
        )
        await update_support_ticket_status_and_reply(
            current_ticket_id,
            'closed',
            admin_telegram_id=admin_telegram_id,
            admin_reply_text=message.text
        )
        await message.answer(f"✅ Сообщение успешно отправлено пользователю `{target_user_telegram_id}` (Тикет ID: `{current_ticket_id}`).")
        log(f"INFO: Админ {admin_telegram_id} успешно ответил пользователю {target_user_telegram_id} по тикету {current_ticket_id}.", level="info")
    except Exception as e:
        await message.answer(f"❌ Не удалось отправить сообщение пользователю `{target_user_telegram_id}` (Тикет ID: `{current_ticket_id}`): {e}")
        log(f"ERROR: Админ {admin_telegram_id} не смог ответить пользователю {target_user_telegram_id} по тикету {current_ticket_id}: {e}", level="error")
    
    await state.clear()


@support_router.message(F.text == "/cancel", StateFilter(AdminStates.awaiting_user_reply_message), F.from_user.id.in_(ADMIN_IDS))
async def cancel_admin_reply(message: Message, state: FSMContext):
    admin_telegram_id = message.from_user.id
    state_data = await state.get_data()
    current_ticket_id = state_data.get("current_ticket_id")

    if current_ticket_id:
        await update_support_ticket_status_and_reply(current_ticket_id, 'open')
        log(f"INFO: Админ {admin_telegram_id} отменил ответ по тикету {current_ticket_id}. Статус тикета изменен на 'open'.", level="info")
    else:
        log(f"INFO: Админ {admin_telegram_id} отменил ответ, но тикет ID не был найден в состоянии.", level="info")

    await state.clear()
    await message.answer("Отправка ответа пользователю отменена.")