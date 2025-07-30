import logging
import os
from logging.handlers import TimedRotatingFileHandler

from config import LOG_DIR, LOG_FILENAME, LOG_ROTATE_WHEN, LOG_ROTATE_INTERVAL, LOG_BACKUP_COUNT

LOG_ENCODING = "utf-8"           # Кодировка файла логов
LOG_LEVEL = logging.DEBUG         # Уровень логирования

GENERAL_LOG_FILENAME = LOG_FILENAME
PARSING_LOG_FILENAME = "parsing.log" # Новый файл для парсинга

# === СОЗДАНИЕ ПАПОК ===
os.makedirs(LOG_DIR, exist_ok=True)

# === НАСТРОЙКА ОСНОВНОГО ЛОГГЕРА (GENERAL_LOGGER) ===
general_logger = logging.getLogger("general_logger")
general_logger.setLevel(LOG_LEVEL)

# Формат вывода логов
formatter = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%H:%M")

# Хендлер для записи в файл с ротацией для ОБЩИХ логов
general_log_path = os.path.join(LOG_DIR, GENERAL_LOG_FILENAME)
general_file_handler = TimedRotatingFileHandler(
    general_log_path,
    when=LOG_ROTATE_WHEN,
    interval=LOG_ROTATE_INTERVAL,
    backupCount=LOG_BACKUP_COUNT,
    encoding=LOG_ENCODING
)
general_file_handler.setFormatter(formatter)

# Хендлер для вывода в консоль (общий для всех логгеров, если это нужно)
stream_handler = logging.StreamHandler()
stream_handler.setFormatter(formatter)

# Сброс старых хендлеров и добавление новых для general_logger
general_logger.handlers = []
general_logger.addHandler(general_file_handler)
general_logger.addHandler(stream_handler) # Добавляем StreamHandler к общему логгеру

# === НАСТРОЙКА ЛОГГЕРА ДЛЯ ПАРСИНГА (PARSING_LOGGER) ===
parsing_logger = logging.getLogger("parsing_logger")
parsing_logger.setLevel(LOG_LEVEL)
parsing_logger.propagate = False # Очень важно: предотвращаем передачу логов в родительские логгеры

# Хендлер для записи в файл с ротацией для ЛОГОВ ПАРСИНГА
parsing_log_path = os.path.join(LOG_DIR, PARSING_LOG_FILENAME)
parsing_file_handler = TimedRotatingFileHandler(
    parsing_log_path,
    when=LOG_ROTATE_WHEN,
    interval=LOG_ROTATE_INTERVAL,
    backupCount=LOG_BACKUP_COUNT,
    encoding=LOG_ENCODING
)
parsing_file_handler.setFormatter(formatter)

# Сброс старых хендлеров и добавление нового для parsing_logger
parsing_logger.handlers = []
parsing_logger.addHandler(parsing_file_handler)
parsing_logger.addHandler(stream_handler) # Можно добавить StreamHandler и сюда, если нужно, чтобы логи парсинга тоже шли в консоль

# Отключение логгеров, которые слишком много спамят (если они используются)
logging.getLogger("sqlite3").setLevel(logging.WARNING)
logging.getLogger("aiosqlite").setLevel(logging.WARNING)


# === УНИВЕРСАЛЬНЫЕ ФУНКЦИИ ДЛЯ ЛОГИРОВАНИЯ ===

# Функция для общих логов
def log(message: str, level: str = "info"):
    level = level.lower()
    if level == "info":
        general_logger.info(message)
    elif level == "warning":
        general_logger.warning(message)
    elif level == "error":
        general_logger.error(message)
    elif level == "debug":
        general_logger.debug(message)
    else:
        general_logger.info(message)

# Функция для логов парсинга
def parsing_log(message: str, level: str = "info"):
    level = level.lower()
    if level == "info":
        parsing_logger.info(message)
    elif level == "warning":
        parsing_logger.warning(message)
    elif level == "error":
        parsing_logger.error(message)
    elif level == "debug":
        parsing_logger.debug(message)
    else:
        parsing_logger.info(message)