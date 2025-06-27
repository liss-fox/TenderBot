from aiogram.fsm.state import State, StatesGroup

class Registration(StatesGroup):
    first_name = State()
    last_name = State()
    phone = State()
    comment = State()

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

