import asyncio
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from html_parser import enrich_lots_with_region

async def test_real_announcement():
    print("Тестируем обогащение РЕАЛЬНОГО объявления Goszakup:\n"
          "→ https://goszakup.gov.kz/ru/announce/index/15803614\n")

    # Имитируем одно объявление, как будто его спарсили
    test_item = {
        "number_anno": "15803614",           # ← твоя ссылка
        "name_ru": "Поставка медицинского оборудования",
        "source": "goszakup"
    }

    # Оборачиваем в список, как требует функция
    result = await enrich_lots_with_region([test_item], "announcement")

    enriched = result[0]

    print("Результат обогащения:")
    print(f"Название: {enriched['name_ru']}")
    print(f"Регион: {enriched.get('region_name', 'НЕТ')} (код: {enriched.get('region_code', '—')})")
    print(f"Признаки: {enriched.get('signs', '—')}")

    # Проверка
    if enriched.get("region_name"):
        print("\nУСПЕХ! Регион успешно определён")
    else:
        print("\nРегион не найден — возможно, все прокси в бане, но функция не упала!")


async def test_no_proxies_spam():
    print("🧪 ТЕСТ: Все прокси выключены — проверяем спам админа")
    print("Ожидаем: РОВНО ОДНО сообщение админу за весь тест\n")

    # 5 объявлений — имитируем массовый парсинг
    test_items = [
        {"number_anno": f"FAKE_{i}", "name_ru": f"Тест {i}"}
        for i in range(1, 6)
    ]

    # Первый вызов — ждём уведомление админа
    print("1. Первый вызов enrich_lots_with_region...")
    result1 = await enrich_lots_with_region(test_items, "announcement")
    print(f"✅ Завершён. Регионов: {sum(1 for i in result1 if i.get('region_code'))}")

    # Второй вызов через 2 секунды — НЕ должно быть уведомления
    print("\n2. Второй вызов через 2 сек...")
    await asyncio.sleep(2)
    result2 = await enrich_lots_with_region(test_items, "announcement")
    print(f"✅ Завершён. Регионов: {sum(1 for i in result2 if i.get('region_code'))}")

    print("\n🎉 ТЕСТ УСПЕШЕН, если админ получил РОВНО ОДНО сообщение!")
# Запуск

asyncio.run(test_no_proxies_spam())