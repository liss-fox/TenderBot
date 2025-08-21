from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from datetime import datetime

from notifications import send_prices_to_user
from db import get_internal_user_id_from_telegram_id_db
from db_subscriptions import get_active_user_subscription
from handlers.subscriptions.buy_subscription import start_buy_subscription
from handlers.subscriptions.info_subscription import show_my_subscription
from states import UserSubscription
from logger import log
from keyboards import get_trial_upgrade_keyboard

subscription_menu_router = Router()

@subscription_menu_router.message(F.text == "/subscription")
@subscription_menu_router.callback_query(F.data == "back_to_user_main_subscription_menu")
async def handle_subscription_menu(update: Message | CallbackQuery, state: FSMContext):
    if isinstance(update, CallbackQuery):
        await update.answer()
        user_telegram_id = update.from_user.id 
        message_to_edit = update.message
        try:
            if message_to_edit: # Проверяем, что сообщение существует
                await message_to_edit.edit_reply_markup(reply_markup=None) # Удаляем старую клавиатуру
        except Exception as e:
            log(f"WARNING: Could not edit message reply markup in handle_subscription_menu (CallbackQuery): {e}", level="warning")
    else:
        # Если это Message, получаем telegram_id из Message
        user_telegram_id = update.from_user.id
        message_to_edit = update # Сообщение, к которому относится обработчик

    internal_user_id = await get_internal_user_id_from_telegram_id_db(user_telegram_id)

    if not internal_user_id:
        log(f"ERROR: User {user_telegram_id} not found in DB when trying to access subscription menu.", level="error")
        await message.answer("Произошла ошибка при получении данных пользователя. Пожалуйста, попробуйте снова.")
        await state.clear()
        return

    await state.update_data(internal_user_id=internal_user_id)

    active_subscription = await get_active_user_subscription(internal_user_id)

    if active_subscription:
        # --- СЦЕНАРИЙ 1: У пользователя ЕСТЬ активная подписка ---
        await show_my_subscription(update, state)
        
    else:
        # --- СЦЕНАРИЙ 2: У пользователя НЕТ активной подписки ---
        await send_prices_to_user(update)
        await start_buy_subscription(update, state)


async def inform_trial_user_about_upgrade(update: Message | CallbackQuery, state: FSMContext):
    message_to_edit = update.message if isinstance(update, CallbackQuery) else update
    user_telegram_id = update.from_user.id 

    if isinstance(update, CallbackQuery):
        await update.answer()

    log(f"INFO: Пользователь {user_telegram_id} на пробной подписке пытается сменить план.", level="info")

    text = (
        "ℹ️ **Вы сейчас используете пробную подписку.**\n\n"
        "Чтобы получить доступ ко всем возможностям бота без ограничений и на больший срок, "
        "вы можете приобрести одну из наших платных подписок."
    )

    keyboard = get_trial_upgrade_keyboard()
    
    if isinstance(update, CallbackQuery):
        try:
            await message_to_edit.edit_text(text, parse_mode="Markdown", reply_markup=keyboard)
        except Exception as e:
            log(f"WARNING: Не удалось отредактировать сообщение в inform_trial_user_about_upgrade: {e}", level="warning")
            await message_to_edit.answer(text, parse_mode="Markdown", reply_markup=keyboard)
    else: # Если это Message
        await message_to_edit.answer(text, parse_mode="Markdown", reply_markup=keyboard)