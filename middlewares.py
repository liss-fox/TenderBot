from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from states import Registration, UserSubscription
from db import is_user_approved
from config import ADMIN_IDS

class UserCheckMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Message, data: dict):
        telegram_id = event.from_user.id

        if telegram_id in ADMIN_IDS:
            return await handler(event, data)

        state: FSMContext = data.get("state")
        current_state = await state.get_state()

        # Разрешённые состояния — регистрация
        allowed_states = {
            Registration.first_name.state,
            Registration.last_name.state,
            Registration.phone.state,
            Registration.comment.state,
            UserSubscription.waiting_for_payment_proof.state,
        }

        # Разрешённые команды (например, /start)
        allowed_texts = {"/start"}

        if current_state in allowed_states:
            return await handler(event, data)
        elif event.text and event.text.lower() in allowed_texts:
            return await handler(event, data)
        
        if is_user_approved(telegram_id):
            return await handler(event, data)

        # Иначе — блокируем
        await event.answer("⛔️ Доступ запрещён. Вы не зарегистрированы или не одобрены.")
