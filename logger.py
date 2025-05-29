import logging
import os
from datetime import datetime

# Папка для логов
LOG_DIR = "logs"
os.makedirs(LOG_DIR, exist_ok=True)

# Формируем имя файла: logs/2025-05-27_14.txt
log_filename = datetime.now().strftime("%Y-%m-%d_%H") + ".txt"
log_path = os.path.join(LOG_DIR, log_filename)

# Настройка логгера
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%H:%M",
    handlers=[
        logging.FileHandler(log_path, encoding='utf-8'),
        logging.StreamHandler()
    ]
)


def log(message: str, level: str = "info"):
    """ Универсальный логгер: пишет и в консоль, и в файл """
    #print(message)  # как ты хочешь — остаётся

    level = level.lower()
    if level == "info":
        logging.info(message)
    elif level == "warning":
        logging.warning(message)
    elif level == "error":
        logging.error(message)
    elif level == "debug":
        logging.debug(message)
    else:
        logging.info(message)
