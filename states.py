from aiogram.fsm.state import State, StatesGroup

class Registration(StatesGroup):
    first_name = State()
    last_name = State()
    phone = State()

class PriceEditing(StatesGroup):
    choosing_subscription_type = State()
    choosing_duration = State()
    entering_new_price = State()
    confirming_price_change = State()

class UserSubscription(StatesGroup):
    # Состояния для процесса ПОКУПКИ новой подписки
    choosing_subscription_type = State()
    choosing_duration_and_price = State()
    confirming_purchase = State()
    waiting_for_payment_proof = State() # Ожидание чека после оплаты покупки

    # Состояния для управления активной подпиской (вместо choosing_action для информационного меню)
    managing_active_subscription = State() # Новое состояние для меню активной подписки

    # Состояния для процесса ИЗМЕНЕНИЯ (смены) существующей подписки
    choosing_change_subscription_type = State()
    choosing_change_price = State()
    confirming_change_purchase = State()
    waiting_for_change_payment_proof = State() # Ожидание чека после доплаты за смену

    # Состояния для процесса ПРОДЛЕНИЯ существующей подписки
    choosing_renewal_price = State() # Выбор срока для продления
    confirming_renewal_purchase = State() # Подтверждение продления
    waiting_for_renewal_payment_proof = State() # Ожидание чека после оплаты продления


class SupportStates(StatesGroup):
    # Состояние для связи с админом
    awaiting_admin_message = State()

class AdminStates(StatesGroup):
    # Состояние для ответа пользователю
    awaiting_user_reply_message = State() # Состояние ожидания ответа админа пользователю

class WordLimitEditing(StatesGroup):
    choosing_subscription_type = State() # Выбор типа подписки, чей лимит слов будем менять
    entering_new_word_limit = State()    # Ввод нового лимита слов
    confirming_word_limit_change = State() # Подтверждение изменения лимита слов

class CardManagementStates(StatesGroup):
    main_menu = State()             # Главное меню управления картами
    adding_bank_name = State()      # Ожидание ввода названия банка
    adding_card_number = State()    # Ожидание ввода номера карты
    confirming_add_card = State()   # Подтверждение добавления карты
    viewing_card_details = State()  # Просмотр деталей конкретной карты
    confirming_delete_card = State() # Подтверждение удаления карты

class FilterPriceStates(StatesGroup):
    awaiting_min_price = State()
    awaiting_max_price = State()