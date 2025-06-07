import logging
import os
from logging.handlers import TimedRotatingFileHandler

from config import LOG_DIR, LOG_FILENAME, LOG_ROTATE_WHEN, LOG_ROTATE_INTERVAL, LOG_BACKUP_COUNT

LOG_ENCODING = "utf-8"           # Кодировка файла логов
LOG_LEVEL = logging.INFO         # Уровень логирования

# === СОЗДАНИЕ ПАПКИ ===
os.makedirs(LOG_DIR, exist_ok=True)

# === НАСТРОЙКА ЛОГГЕРА ===
logger = logging.getLogger()
logger.setLevel(LOG_LEVEL)

# Формат вывода логов
formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%H:%M")

# Хендлер для записи в файл с ротацией
log_path = os.path.join(LOG_DIR, LOG_FILENAME)
file_handler = TimedRotatingFileHandler(
    log_path,
    when=LOG_ROTATE_WHEN,
    interval=LOG_ROTATE_INTERVAL,
    backupCount=LOG_BACKUP_COUNT,
    encoding=LOG_ENCODING
)
file_handler.setFormatter(formatter)

# Хендлер для вывода в консоль
stream_handler = logging.StreamHandler()
stream_handler.setFormatter(formatter)

# Сброс старых хендлеров, если уже были
logger.handlers = []
logger.addHandler(file_handler)
logger.addHandler(stream_handler)

# === УНИВЕРСАЛЬНАЯ ФУНКЦИЯ ДЛЯ ЛОГИРОВАНИЯ ===
def log(message: str, level: str = "info"):
    level = level.lower()
    if level == "info":
        logger.info(message)
    elif level == "warning":
        logger.warning(message)
    elif level == "error":
        logger.error(message)
    elif level == "debug":
        logger.debug(message)
    else:
        logger.info(message)
