from aiogram import Router, F
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from states import Registration
from db import add_user
from handlers.admin import notify_admin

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
    
    await message.answer("✅ Спасибо! Ваша заявка отправлена на рассмотрение.")
    await state.clear()

    