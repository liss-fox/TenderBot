import asyncio
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from html_parser import enrich_lots_with_region

async def test_fake_announcement():
    print("Тестируем несуществующее объявление (должно вернуть без региона, но НЕ упасть)\n")

    test_item = {
        "number_anno": "99999999",  # ← 100% не существует
        "name_ru": "Фейковое объявление для теста",
        "source": "goszakup"
    }

    result = await enrich_lots_with_region([test_item], "announcement")
    enriched = result[0]

    print("Результат:")
    print(f"Название: {enriched['name_ru']}")
    print(f"Регион: {enriched.get('region_name', 'НЕТ')} (код: {enriched.get('region_code', '—')})")
    print(f"Признаки: {enriched.get('signs', 'НЕТ')}")

    if not enriched.get("region_name"):
        print("\nУСПЕХ! Объявление обработано, но регион не найден — всё по плану!")
    else:
        print("\nОшибка: нашёл регион на несуществующей странице — это баг!")

asyncio.run(test_fake_announcement())