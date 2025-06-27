from aiogram import Router
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from states import Registration
from db import add_user
from handlers.admin import notify_admin
from keyboards import get_menu

register_router = Router()

async def start_registration(message: Message, state: FSMContext):
    await message.answer("👋 Привет! Для доступа к боту, пожалуйста, пройди регистрацию.")
    await message.answer("Введите ваше имя:")
    await state.set_state(Registration.first_name)

@register_router.message(Registration.first_name)
async def reg_first_name(message: Message, state: FSMContext):
    await state.update_data(first_name=message.text)
    #запрашиваем фамилию 
    await message.answer("Введите вашу фамилию:")
    await state.set_state(Registration.last_name)

@register_router.message(Registration.last_name)
async def reg_last_name(message: Message, state: FSMContext):
    await state.update_data(last_name=message.text)
    #запрашиваем телефон
    await message.answer("Введите ваш номер телефона:")
    await state.set_state(Registration.phone)

@register_router.message(Registration.phone)
async def reg_phone(message: Message, state: FSMContext):
    await state.update_data(phone=message.text)
    #запрашиваем комментарий
    await message.answer("Оставьте комментарий (если есть):")
    await state.set_state(Registration.comment)

@register_router.message(Registration.comment)
async def reg_comment(message: Message, state: FSMContext):
    await state.update_data(comment=message.text)

    data = await state.get_data()
    telegram_id = message.from_user.id

    add_user(
        telegram_id=telegram_id,
        first_name=data["first_name"],
        last_name=data["last_name"],
        phone=data["phone"],
        comment=data["comment"]
    )
    
    await notify_admin(message.bot, data, telegram_id)
    
    # Сообщение о подписке и кнопка активации пробной
    await message.answer("✅ Спасибо! Вы успешно зарегистрированы.")
    await message.answer(
        "ℹ️ **У вас еще нет активной подписки.**\n"
        "К сожалению, без подписки вы не сможете пользоваться основными функциями бота, такими как создание фильтров и получение уведомлений о новых объявлениях.\n\n"
        "🎁 Но у вас есть возможность **активировать бесплатную пробную подписку** прямо сейчас, чтобы оценить все возможности бота!\n\n"
        "Нажмите кнопку ниже, чтобы начать пользоваться ботом."
    )

    activate_trial_button = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🚀 Активировать пробную подписку", callback_data=f"activate_trial_{telegram_id}")
        ]
    ])
    await message.answer("👇", reply_markup=activate_trial_button) # Отправляем кнопку
    
    await state.clear()

    