from typing import Optional
from datetime import datetime
from logger import log
from bs4 import BeautifulSoup
import re

def clean_and_convert_sum(sum_text: str) -> float:
    """Очищает текстовое представление суммы и конвертирует в float."""
    if not sum_text:
        return 0.0
    # Удаляем все, кроме цифр, точек и запятых, затем заменяем запятые на точки
    cleaned_text = re.sub(r'[^\d.,]', '', sum_text).replace(',', '.')
    # Удаляем лишние точки, оставляя только одну для десятичной части
    parts = cleaned_text.split('.')
    if len(parts) > 1:
        cleaned_text = parts[0] + '.' + ''.join(parts[1:])
    try:
        return float(cleaned_text)
    except ValueError:
        return 0.0

def format_date_string(date_str: str) -> Optional[str]:
    """
    Форматирует строку даты из 'ДД.ММ.ГГГГ ЧЧ:ММ:СС' или 'ГГГГ-ММ-ДД ЧЧ:ММ:СС'
    в формат 'ГГГГ-ММ-ДД ЧЧ:ММ:СС', игнорируя лишний текст после времени.
    """
    if not date_str:
        return None
    
    match = re.search(r'(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})|(\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2})', date_str)
    
    if not match:
        log(f"WARNING: Не удалось найти корректный формат даты и времени в строке: '{date_str}'", level="warning")
        return None

    clean_date_time_str = match.group(1) or match.group(2)
    
    try:
        dt_obj = datetime.strptime(clean_date_time_str, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            dt_obj = datetime.strptime(clean_date_time_str, "%d.%m.%Y %H:%M:%S")
        except ValueError:
            log(f"КРИТИЧЕСКАЯ ОШИБКА: Не удалось распарсить очищенную дату: '{clean_date_time_str}'. Это не должно произойти, если regex сработал корректно.", level="error")
            return None
            
    return dt_obj.strftime("%Y-%m-%d %H:%M:%S")


'''
async def calculate_total_sum_from_lots_table(soup: BeautifulSoup, announcement_url: str) -> float:
    total_sum = 0.0
    lots_header = soup.find('h3', string=re.compile(r"Лоты в объявлении", re.IGNORECASE))
    if lots_header:
        lots_table_container = soup.find('div', id='w3', class_='grid-view') 
        if lots_table_container:
            inner_table = lots_table_container.find('table', class_='table table-striped table-bordered')
            if inner_table:
                header_row = inner_table.find('thead').find('tr')
                total_sum_column_index = -1
                if header_row:
                    headers = header_row.find_all('th')
                    for i, th in enumerate(headers):
                        if "Общая сумма, без НДС" in th.text.strip():
                            total_sum_column_index = i
                            log(f"DEBUG: Найден заголовок 'Общая сумма, без НДС' по индексу: {total_sum_column_index}", level="debug")
                            break
                
                if total_sum_column_index == -1:
                    log(f"WARNING: Заголовок 'Общая сумма, без НДС' не найден в таблице лотов объявления на странице {announcement_url}. Сумма будет 0.", level="warning")
                    return 0.0
                tbody = inner_table.find('tbody')
                if tbody:
                    rows = tbody.find_all('tr')
                    for row in rows:
                        cols = row.find_all('td')
                        if len(cols) > total_sum_column_index: 
                            lot_total_sum_text = cols[total_sum_column_index].text.strip()

                            sum_for_current_lot = clean_and_convert_sum(lot_total_sum_text)
                            total_sum += sum_for_current_lot
                            log(f"DEBUG: Извлечена сумма лота: '{lot_total_sum_text}', Добавлено: {sum_for_current_lot}, Текущая общая сумма: {total_sum}", level="debug")
                        else:
                            log(f"DEBUG: Недостаточно колонок в строке таблицы лотов объявления на странице {announcement_url} для индекса {total_sum_column_index}.", level="debug")
                else:
                    log(f"DEBUG: tbody не найден в таблице лотов объявления на странице {announcement_url}", level="debug")
            else:
                log(f"DEBUG: Внутренняя таблица лотов (table.table) не найдена в div#w3 на странице {announcement_url}", level="debug")
        else:
            log(f"DEBUG: div#w3 (Лоты в объявлении) не найден на странице {announcement_url}", level="debug")
    else:
        log(f"DEBUG: Заголовок 'Лоты в объявлении' не найден на странице {announcement_url}", level="debug")

    log(f"DEBUG: Final calculated total_sum for announcement at {announcement_url}: {total_sum}", level="debug")
    return total_sum
'''