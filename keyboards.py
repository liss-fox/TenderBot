from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import USERS_PER_PAGE, ITEMS_PER_PAGE
from db import get_shown_lots_by_filter_id, get_shown_announcements_by_filter_id
from datetime import datetime


def get_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📂 Мои фильтры")],
            [KeyboardButton(text="✨ Создать фильтр")]
        ],
        resize_keyboard=True,  # чтобы кнопки подгонялись под экран
        one_time_keyboard=False, # оставить клавиатуру после нажатия
        input_field_placeholder="🚀 Воспользуйтесь меню:"
    )

def admin_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="👥 Пользователи")],
            [KeyboardButton(text="📜 Логи")],
            [KeyboardButton(text="🔄 Синхронизировать категории")],
            [KeyboardButton(text="🗝️ Ключевые слова")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False,
        input_field_placeholder="⚙️ Воспользуйтесь меню:"
    )

def filter_options_keyboard():
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔎 Ключевое слово", callback_data="filter_keyword")
        ],
        [
            InlineKeyboardButton(text="💰 Сумма", callback_data="filter_amount"),
            InlineKeyboardButton(text="🌍 Регион", callback_data="filter_region")
        ],
        [
            InlineKeyboardButton(text="📌 Статус", callback_data="filter_status"),
            InlineKeyboardButton(text="⚠️ Демпинг", callback_data="filter_dumping")
        ],
        [
            InlineKeyboardButton(text="📂 Категория", callback_data="filter_category"),
            InlineKeyboardButton(text="📞 Консультации", callback_data="filter_consulting")
        ]
    ])
    return keyboard



def keyword_filter_menu():
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🌟 Добавить", callback_data="keyword_add"),
            InlineKeyboardButton(text="⚡ Удалить", callback_data="keyword_delete")
        ],
        [
            InlineKeyboardButton(text="🧹 Очистить все", callback_data="keyword_clear_confirm"),
            InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_filters")
        ]
    ])
    return keyboard




#############################################3

def generate_users_keyboard(users, page: int) -> InlineKeyboardMarkup:
    start = page * USERS_PER_PAGE
    end = start + USERS_PER_PAGE
    page_users = users[start:end]

    keyboard_buttons = []

    for user in page_users:
        user_id = user[0]         # id из БД
        first_name = user[2]      # first_name
        last_name = user[3]

        callback = f"user_{user_id}"
        button_text = f"{first_name} ({last_name})"

        keyboard_buttons.append([
            InlineKeyboardButton(text=button_text, callback_data=callback)
        ])


    navigation_buttons = []
    if page > 0:
        navigation_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"users_page_{page - 1}"))
    if end < len(users):
        navigation_buttons.append(InlineKeyboardButton(text="Вперед ➡️", callback_data=f"users_page_{page + 1}"))

    if navigation_buttons:
        keyboard_buttons.append(navigation_buttons)

    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)


def user_filters_keyboard(filters: list[dict]) -> InlineKeyboardMarkup:
    keyboard_buttons = []

    for f in filters:
        button_text = f.get("name") or "Без названия"
        callback_data = f"select_filter:{f['id']}"
        keyboard_buttons.append([
            InlineKeyboardButton(text=button_text, callback_data=callback_data)
        ])

    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)


def get_matches_keyboard(user_id: int, filter_id: int, page: int = 1) -> InlineKeyboardMarkup:
    lots = get_shown_lots_by_filter_id(user_id, filter_id)
    announcements = get_shown_announcements_by_filter_id(user_id, filter_id)

    matches = lots + announcements

    def parse_date(item):
        if isinstance(item['shown_at'], str):
            return datetime.fromisoformat(item['shown_at'])
        return item['shown_at']

    matches.sort(key=parse_date, reverse=True)

    total_pages = (len(matches) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE

    start = (page - 1) * ITEMS_PER_PAGE
    end = start + ITEMS_PER_PAGE
    current_items = matches[start:end]

    keyboard_buttons = []
    for item in current_items:
        callback_data = f"show_match:{item['type']}:{item['id']}:{filter_id}:{page}"
        keyboard_buttons.append([InlineKeyboardButton(text=item["title"], callback_data=callback_data)])

    def get_nav_callback_data(direction: str):
        if direction == "prev":
            return f"no_action:prev" if page == 1 else f"filter_matches_page:{filter_id}:{page - 1}"
        else:  # direction == "next"
            return f"no_action:next" if page == total_pages else f"filter_matches_page:{filter_id}:{page + 1}"

    nav_buttons = [
        InlineKeyboardButton(text="⬅️ Назад", callback_data=get_nav_callback_data("prev")),
        InlineKeyboardButton(text="Вперёд ➡️", callback_data=get_nav_callback_data("next"))
    ]
    keyboard_buttons.append(nav_buttons)

    keyboard_buttons.append([InlineKeyboardButton(text="🔙 Вернуться к фильтрам", callback_data="back_to_filter_list")])

    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)
