from typing import Optional
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from typing import Optional, Dict, List, Any, Callable
from aiogram.utils.keyboard import InlineKeyboardBuilder
from config import USERS_PER_PAGE, ITEMS_PER_PAGE
from db import get_regions_for_filter, get_shown_announcements_by_filter_id, get_total_shown_announcements_count
from datetime import datetime
from regions_dict import REGION_CODES
from logger import log


def admin_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="👥 Пользователи"), KeyboardButton(text="💳 Карты")],
            [KeyboardButton(text="⚙️ Настройка тарифов"), KeyboardButton(text="🗝️ Ключевые слова")],
            [KeyboardButton(text="✉️ Подписки"), KeyboardButton(text="📜 Логи")]
        ],
        resize_keyboard=True,
        one_time_keyboard=False,
        input_field_placeholder="⚙️ Меню:"
    )

def filter_options_keyboard():
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔎 Ключевые слова", callback_data="filter_keyword"),
        ],
        [
            InlineKeyboardButton(text="💰 Сумма", callback_data="filter_amount"),
            InlineKeyboardButton(text="🌍 Регион", callback_data="filter_region")
        ],
        [   
            InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_filter_editing"),
            InlineKeyboardButton(text="✅ Применить", callback_data="apply_filter")
        ]
    ])
    return keyboard

def keyword_filter_menu(filter_id: int):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🌟 Добавить", callback_data="keyword_add"),
            InlineKeyboardButton(text="⚡ Удалить", callback_data="keyword_delete")
        ],
        [
            InlineKeyboardButton(text="🧹 Очистить все", callback_data="keyword_clear_confirm"),
            InlineKeyboardButton(text="🔙 Назад", callback_data=f"back_to_filters:{filter_id}")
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


async def create_matches_keyboard(items: List[Dict], operation_id: int, total_count: int, page: int = 1) -> InlineKeyboardMarkup:
    total_pages = (total_count + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE

    keyboard_buttons = []
    for item in items:
        callback_data = f"show_match:{item['announcement_id']}:{item['filter_id']}:{page}:{item['source']}:{operation_id}"
        keyboard_buttons.append([InlineKeyboardButton(text=item["search_text"], callback_data=callback_data)])

    nav_buttons = []
    if page > 1:
        nav_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"filter_matches_page:{operation_id}:{page - 1}"))

    nav_buttons.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data="no_action"))

    if page < total_pages:
        nav_buttons.append(InlineKeyboardButton(text="Вперёд ➡️", callback_data=f"filter_matches_page:{operation_id}:{page + 1}"))

    if nav_buttons:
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


async def get_region_filter_keyboard(filter_id: int, page: int = 0) -> InlineKeyboardMarkup:
    region_items = list(REGION_CODES.items())
    total_pages = (len(region_items) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    start = page * ITEMS_PER_PAGE
    end = start + ITEMS_PER_PAGE
    current_page = region_items[start:end]

    selected_region_codes = await get_regions_for_filter(filter_id)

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

    buttons.append([InlineKeyboardButton(text="↩️ К разделам", callback_data=f"back_to_filters:{filter_id}")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)

#############################################


def get_admin_price_menu_keyboard() -> InlineKeyboardMarkup:
    """Возвращает клавиатуру для меню цен админа."""
    keyboard_buttons = [
        [InlineKeyboardButton(text="📊 Показать все подписки", callback_data="show_all_prices")],
        [InlineKeyboardButton(text="💰 Редактировать цены", callback_data="edit_prices_start")],
        [InlineKeyboardButton(text="✏️ Редактировать лимиты", callback_data="edit_words_count_start")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

def get_subscription_types_keyboard(subscription_types: list[dict], prefix: str = "edit_sub_type") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for sub_type in subscription_types:
        builder.button(
            text=f"{sub_type['name']} (лимит: {sub_type['word_limit']})",
            callback_data=f"{prefix}:{sub_type['id']}"
        )
    builder.button(text="⬅️ Назад", callback_data="admin_prices_menu")
    builder.adjust(1)
    return builder.as_markup()


def get_subscription_durations_keyboard(prices: list[dict], selected_type_name: str) -> InlineKeyboardMarkup:
    keyboard_buttons = []
    for price_item in prices:
        display_price = f"{price_item['price']} тг"
        keyboard_buttons.append([InlineKeyboardButton(text=f"{price_item['duration_days']} дней ({display_price})",
                                                      callback_data=f"edit_price:{price_item['id']}")])
    
    keyboard_buttons.append([InlineKeyboardButton(text="↩️ Назад", callback_data="edit_prices_start")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard_buttons)

def get_confirmation_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Подтвердить", callback_data="confirm_action")
    builder.button(text="❌ Отменить", callback_data="cancel_action")
    builder.adjust(2)
    return builder.as_markup()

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

def get_change_no_surcharge_confirmation_keyboard() -> InlineKeyboardMarkup:
    keyboard = [
        [InlineKeyboardButton(text="✅ Подтвердить", callback_data="confirm_change_no_surcharge")],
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


###################################33

def get_payment_cards_list_keyboard(cards: List[Dict[str, Any]]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    if cards:
        for card in cards:
            builder.button(
                text=f"🏦 {card['bank_name']} | 💳 {card['card_number'][-4:]}", # Показываем последние 4 цифры
                callback_data=f"view_card_details:{card['id']}" # Для просмотра деталей карты
            )
    
    # Кнопки действий (добавить, назад)
    builder.row(InlineKeyboardButton(text="➕ Добавить новую карту", callback_data="add_new_card_start"))
    
    builder.adjust(1) # Все кнопки в один столбец
    return builder.as_markup()


def get_card_details_keyboard(card_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🗑️ Удалить карту", callback_data=f"delete_card_confirm:{card_id}")
    builder.button(text="⬅️ Назад к списку карт", callback_data="admin_cards_menu")
    builder.adjust(1)
    return builder.as_markup()

def get_expired_subscription_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 Приобрести платную подписку", callback_data="buy_paid_subscription")]
    ])

def cancel_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_and_exit_action")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def admin_cancel_reply_keyboard(ticket_id: int) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="❌ Отмена ответа", callback_data=f"admin_cancel_reply:{ticket_id}")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def canceling_the_creation_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_filter_creation")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

###################################

def cancel_filter_price_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_filter_price_input")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)