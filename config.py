from dotenv import load_dotenv
import os

load_dotenv()

BOT_TOKEN = os.getenv('BOT_TOKEN')
API_TOKEN = os.getenv('API_TOKEN')
ADMIN_IDS = list(map(int, os.getenv('ADMIN_IDS', '').split(',')))
PAY_CARD_NUMBER = os.getenv('PAY_CARD_NUMBER')
BANK_NAME = "KASPI BANK"

BASE_URL_LOTS = "https://ows.goszakup.gov.kz/v3/lots"
BASE_URL_ANNOUNCEMENTS = "https://ows.goszakup.gov.kz/v3/trd-buy"
BASE_URL_SITE = "https://goszakup.gov.kz/ru/announce/index"
MITWORK_BASE_LOTS_URL = "https://eep.mitwork.kz/ru/publics/lots"
MITWORK_BASE_BUYS_URL = "https://eep.mitwork.kz/ru/publics/buys"
MITWORK_ANNOUNCEMENT_URL = "https://eep.mitwork.kz/ru/publics/buy"


SEM_LIMIT = 5 # Кол-во запросов к сайту за раз
MAX_RETRIES = 3 # Кол-во попыток запросов к сайту
RETRY_DELAY = 2  # Задержки между попытками


GOSZAKUP_TARGET_ANNOUNCEMENTS_COUNT = 2500  # Желаемое общее количество записей
GOSZAKUP_BATCH_SIZE = 200            # Размер пакета для запросов к API
PRIMARY_IMPORT_THRESHOLD = 10  # Если в БД <10 записей — считаем, что это первичный импорт
ID_CHECK_LIMIT = 1000 # Число для выборки из базы
PAGES_TO_FETCH = 1 # Количество страниц получаемых по API для поддержания актуальности
REQUEST_DELAY_SECONDS = 2  # задержка между запросами к API (в секундах)
USERS_PER_PAGE = 5
ITEMS_PER_PAGE = 7

MITWORK_TARGET_ANNOUNCEMENTS_COUNT = 1000
PAGES_TO_FETCH_MITWORK = 1
ID_CHECK_LIMIT_MITWORK_ANNOUNCEMENTS = 250
CONCURRENT_ANNOUNCEMENT_FETCHES = 3

ENABLE_ENRICH_LOGS = False
ENABLE_UPDATE_LOTS_LOGS = False
ENABLE_UPDATE_ANNOUNCEMENTS_LOGS = False

ENABLE_ANNOUNCEMENTS_SYNC = True  # если False — парсинг объявлений отключен

LOG_DIR = "logs"                 # Папка для логов
LOG_FILENAME = "bot.log"         # Имя основного лог-файла
LOG_ROTATE_WHEN = "H"            # "H" = каждый час, "midnight" = каждый день
LOG_ROTATE_INTERVAL = 1          # Интервал ротации (например, 1 час или 1 день)
LOG_BACKUP_COUNT = 48            # Сколько старых логов хранить

HEADERS = {
    "Authorization": f"Bearer {API_TOKEN}",
    "Accept": "application/json"
}

# Настройки обновления
UPDATE_INTERVAL_SECONDS = 5 * 60  # Интервал обновления: 10 минут (в секундах)

CHECK_ACTIVE_SUBSCRIPTIONS_INTERVAL = 1 # In hours

KEYWORD_LIMIT_NOTIFICATION_COOLDOWN_HOURS = 1 # In hours
ALL_PROXIES_DOWN_NOTIFICATION_COOLDOWN_MINUTES = 30 # In minutes

PROXY_MAX_ERROR_COUNT = 5 # Сколько последовательных ошибок прокси выдержит до "бана"
PROXY_COOLDOWN_TIME = 1200 # Время "отдыха" прокси в секундах (20 минут)
PROXY_MANAGER_MAX_WAIT_TIME = 900 # Максимальное время ожидания, если все прокси недоступны (15 минут)
PROXY_RELOAD_PROXIES_INTERVAL = 300 # Как часто перезагружать список прокси из БД в секундах (5 минут)

MITWORK_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
    'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
    'Referer': 'https://www.google.com/',
    'DNT': '1',
    'Connection': 'keep-alive'
}