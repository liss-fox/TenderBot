from dotenv import load_dotenv
import os

load_dotenv()

BOT_TOKEN = os.getenv('BOT_TOKEN')
API_TOKEN = os.getenv('API_TOKEN')
ADMIN_IDS = list(map(int, os.getenv('ADMIN_IDS', '').split(',')))

BASE_URL_LOTS = "https://ows.goszakup.gov.kz/v3/lots"
BASE_URL_ANNOUNCEMENTS = "https://ows.goszakup.gov.kz/v3/trd-buy"
TARGET_LOTS_COUNT = 2500  # Желаемое общее количество записей
TARGET_ANNOUNCEMENTS_COUNT = 2500  # Желаемое общее количество записей
BATCH_SIZE = 500            # Размер пакета для запросов к API
PRIMARY_IMPORT_THRESHOLD = 10  # Если в БД <10 записей — считаем, что это первичный импорт
ID_CHECK_LIMIT = 1500 # Число для выборки из базы
PAGES_TO_FETCH = 2 # Количество страниц получаемых по API для поддержания актуальности
REQUEST_DELAY_SECONDS = 3  # задержка между запросами к API (в секундах)
USERS_PER_PAGE = 5
ITEMS_PER_PAGE = 7

HEADERS = {
    "Authorization": f"Bearer {API_TOKEN}",
    "Accept": "application/json"
}

# Настройки обновления
UPDATE_INTERVAL_SECONDS = 5 * 60  # Интервал обновления: 10 минут (в секундах)

