import os
from aiogram import Router, Bot, F, types
from aiogram.types import CallbackQuery, Message
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from db import approve_user, delete_user_by_id, get_user_by_db_id, get_all_users, get_user_by_telegram_id, \
    get_all_users_keywords
from keyboards import get_menu, admin_menu, generate_users_keyboard


from config import ADMIN_IDS

admin_router = Router()

async def notify_admin(bot: Bot, data: dict, telegram_id: int):

    text = (
        f"📨 Новая заявка на регистрацию:\n\n"
        f"👤 {data['first_name']} {data['last_name']}\n"
        f"📞 {data['phone']}\n"
        f"💬 {data['comment']}\n"
        f"🆔 Telegram ID: {telegram_id}"
    )

    buttons = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve_{telegram_id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_{telegram_id}")
        ]
    ])

    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(chat_id=admin_id, text=text, reply_markup=buttons)
        except Exception as e:
            print(f"[Ошибка отправки админу {admin_id}]: {e}")



# 👤 Обработка одобрения
@admin_router.callback_query(F.data.startswith("approve_"))
async def handle_approve(callback: CallbackQuery):
    user_id = int(callback.data.split("_")[1])
    approve_user(user_id)

    user = get_user_by_telegram_id(user_id)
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
@admin_router.message(F.text == "🔄 Синхронизировать категории")
async def sync_categories_handler(message: Message):
    await message.answer("🔄 Синхронизация категорий запущена...")

    try:
        test_fetch_categories()
        #count = sync_categories_from_api()
        #await message.answer(f"✅ Категории успешно синхронизированы. Обновлено {count} категорий.")
    except Exception as e:
        await message.answer(f"❌ Ошибка при синхронизации: {e}")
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
    logs_dir = "logs"
    files = sorted(
        [f for f in os.listdir(logs_dir) if f.endswith(".txt")],
        key=lambda x: os.path.getmtime(os.path.join(logs_dir, x)),
        reverse=True
    )

    if not files:
        await message.answer("⚠️ Логи пока не созданы.")
        return

    latest_log = os.path.join(logs_dir, files[0])
    await message.answer_document(types.FSInputFile(latest_log), caption=f"🧾 Последние логи: {files[0]}")


@admin_router.message(F.text == "🗝️ Ключевые слова")
async def send_all_keywords(message: types.Message):
    users_keywords = get_all_users_keywords()

    if not users_keywords:
        await message.answer("Ключевые слова не найдены.")
        return

    result_lines = []
    for full_name, keywords in users_keywords:
        keywords_str = ", ".join(keywords)
        result_lines.append(f"{full_name}: {keywords_str}")

    text = "\n".join(result_lines)
    if len(text) > 4000:
        text = text[:3990] + "\n..."

    await message.answer(f"🗝️ Ключевые слова пользователей:\n\n{text}")