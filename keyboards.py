from typing import Optional
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import USERS_PER_PAGE, ITEMS_PER_PAGE
from db import get_shown_lots_by_filter_id, get_shown_announcements_by_filter_id, get_regions_for_filter
from datetime import datetime
from regions_dict import REGION_CODES



def get_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📂 Мои фильтры"), KeyboardButton(text="✨ Создать фильтр")],
            [KeyboardButton(text="💰 Подписка") , KeyboardButton(text="📜 Избранные объявления")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False,
        input_field_placeholder="🚀 Воспользуйтесь меню:"
    )

def admin_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="👥 Пользователи"), KeyboardButton(text="📜 Логи")],
            [KeyboardButton(text="💰 Цены"), KeyboardButton(text="🗝️ Ключевые слова")],
            [KeyboardButton(text="📂 Мои фильтры"), KeyboardButton(text="✨ Создать фильтр")],
            [KeyboardButton(text="📜 Избранные объявления")]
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


#############################################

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


#############################################

def favorites_keyboard(favorites: list[dict], page: int = 0) -> InlineKeyboardMarkup:
    start = page * ITEMS_PER_PAGE
    end = start + ITEMS_PER_PAGE
    total_pages = (len(favorites) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    current_page_items = favorites[start:end]

    buttons = []

    for fav in current_page_items:
        text = f"{fav['name']}"
        cb_data = f"show_favorite_detail:{fav['match_type']}:{fav['match_id']}:{page}"
        buttons.append([InlineKeyboardButton(text=text, callback_data=cb_data)])

    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"show_favorites_page:{page - 1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton(text="➡️ Далее", callback_data=f"show_favorites_page:{page + 1}"))

    if nav_buttons:
        buttons.append(nav_buttons)

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_region_filter_keyboard(filter_id: int, page: int = 0) -> InlineKeyboardMarkup:
    region_items = list(REGION_CODES.items())
    total_pages = (len(region_items) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    start = page * ITEMS_PER_PAGE
    end = start + ITEMS_PER_PAGE
    current_page = region_items[start:end]

    selected_region_codes = get_regions_for_filter(filter_id)

    buttons = []

    for code, name in current_page:
        is_selected = code in selected_region_codes
        text = f"✅ {name}" if is_selected else name
        cb_data = f"select_region_{code}:{page}"
        buttons.append([InlineKeyboardButton(text=text, callback_data=cb_data)])

    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"region_page:{filter_id}:{page - 1}"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton(text="➡️ Далее", callback_data=f"region_page:{filter_id}:{page + 1}"))

    if nav_buttons:
        buttons.append(nav_buttons)

    # Добавляем кнопку "К разделам"
    buttons.append([InlineKeyboardButton(text="↩️ К разделам", callback_data=f"back_to_filters:{filter_id}")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)

#############################################


def get_admin_price_menu_keyboard() -> InlineKeyboardMarkup:
    """Возвращает клавиатуру для меню цен админа."""
    keyboard_buttons = [
        [InlineKeyboardButton(text="📊 Показать все подписки", callback_data="show_all_prices")],
        [InlineKeyboardButton(text="✏️ Редактировать цены", callback_data="edit_prices_start")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

def get_subscription_types_keyboard(subscription_types: list[dict]) -> InlineKeyboardMarkup:
    keyboard_buttons = []
    for sub_type in subscription_types:
        keyboard_buttons.append([InlineKeyboardButton(text=sub_type['name'], callback_data=f"edit_sub_type:{sub_type['id']}")])
    
    keyboard_buttons.append([InlineKeyboardButton(text="↩️ Назад", callback_data="admin_prices_menu")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

def get_subscription_durations_keyboard(prices: list[dict], selected_type_name: str) -> InlineKeyboardMarkup:
    keyboard_buttons = []
    for price_item in prices:
        display_price = f"{price_item['price']} тг"
        keyboard_buttons.append([InlineKeyboardButton(text=f"{price_item['duration_days']} дней ({display_price})",
                                                      callback_data=f"edit_price:{price_item['id']}")])
    
    keyboard_buttons.append([InlineKeyboardButton(text="↩️ Назад", callback_data="edit_prices_start")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

def get_confirmation_keyboard() -> InlineKeyboardMarkup:
    keyboard_buttons = [
        [InlineKeyboardButton(text="✅ Подтвердить", callback_data="confirm_price_change")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_price_change")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

####

def get_available_subscription_types_keyboard(subscription_types: list[dict]) -> InlineKeyboardMarkup:
    keyboard_buttons = []
    for sub_type in subscription_types:
        # Краткое описание для кнопки
        button_text = f"{sub_type['name']} (лимит: {sub_type['word_limit']})"
        keyboard_buttons.append([InlineKeyboardButton(text=button_text, callback_data=f"select_sub_type:{sub_type['id']}")])

    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

def get_subscription_prices_keyboard(prices: list[dict], selected_type_id: int) -> InlineKeyboardMarkup:
    keyboard_buttons = []
    for price_item in prices:
        display_price = f"{price_item['price']} тг"
        button_text = f"{price_item['duration_days']} дней | {display_price}"
        keyboard_buttons.append([InlineKeyboardButton(text=button_text, callback_data=f"select_price:{price_item['id']}")])

    keyboard_buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_select_sub_type")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

def get_purchase_confirmation_keyboard() -> InlineKeyboardMarkup:
    """Возвращает клавиатуру для подтверждения покупки перед оплатой."""
    keyboard_buttons = [
        [InlineKeyboardButton(text="💳 Оплатить", callback_data="proceed_to_payment")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_purchase")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

def get_user_subscription_info_keyboard(
    has_active_subscription: bool = False, 
    current_subscription_id: Optional[int] = None,
    current_subscription_type_id: Optional[int] = None 
) -> InlineKeyboardMarkup:
    buttons = []

    if current_subscription_type_id is not None and current_subscription_type_id != 1:
        buttons.append([InlineKeyboardButton(text="📊 Продлить подписку", callback_data=f"renew_subscription_{current_subscription_id}")])

    buttons.append([InlineKeyboardButton(text="🔄 Сменить план", callback_data="change_subscription_plan")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

###################################


def get_back_to_subscription_menu_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [InlineKeyboardButton(text="🔙 Назад в меню подписки", callback_data="back_to_user_main_subscription_menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def get_change_subscription_options_keyboard(
    options: list[dict]
) -> InlineKeyboardMarkup:
    buttons = []
    for opt in options:
        buttons.append([InlineKeyboardButton(text=opt['text_display'], callback_data=opt['callback_data'])])

    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_user_main_subscription_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_change_purchase_confirmation_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [InlineKeyboardButton(text="💳 Оплатить", callback_data="change_proceed_to_payment")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="change_cancel_purchase")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_renewal_prices_keyboard(prices: list[dict]) -> InlineKeyboardMarkup:
    buttons = []
    for p in prices:
        # Форматируем цену и длительность
        price_text = f"{p['duration_days']} дней - {p['price']} тг"
        buttons.append([InlineKeyboardButton(text=price_text, callback_data=f"select_renewal_price:{p['subscription_price_id']}")])
    
    buttons.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_renewal")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_renewal_confirmation_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="💳 Оплатить", callback_data="proceed_to_renewal_payment")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_renewal")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_trial_upgrade_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 Приобрести платную подписку", callback_data="buy_paid_subscription")],
        [get_back_to_subscription_menu_keyboard().inline_keyboard[0][0]]
    ])
