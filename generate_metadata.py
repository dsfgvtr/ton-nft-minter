"""Генерация метаданных коллекции (TEP-64) и плейсхолдер-картинок.

Работает с любой коллекцией проекта:
  python generate_metadata.py                # config.json  -> metadata/
  python generate_metadata.py config_mafia.json   # -> metadata_mafia/

Собирает items из списка dishes/trophies: индексы 0..N-1, редкость, цены
в Stars. Создаёт:
  <metadata_dir>/collection.json
  <metadata_dir>/items/<i>.json
  <metadata_dir>/images/<i>.png      — плейсхолдеры (замени своими!)

После запуска выложи содержимое папки на публичный URL (например GitHub Pages)
и впиши реальные адреса в config: collection_uri, items_prefix_uri,
images_base_uri.
"""
import json
import sys
from pathlib import Path

from common import ROOT, load_config

CATEGORY_COLORS = {
    "Супы": (196, 74, 46),
    "Горячее": (224, 138, 36),
    "Закуски": (58, 140, 66),
    "Выпечка": (196, 148, 40),
    "Десерты": (214, 92, 148),
    "Напитки": (48, 122, 190),
    "Роль": (86, 60, 150),
    "Звание": (180, 130, 30),
    "Трофей": (86, 60, 150),
}
CATEGORY_EMOJI = {
    "Супы": "🍜", "Горячее": "🍕", "Закуски": "🥗",
    "Выпечка": "🥐", "Десерты": "🍰", "Напитки": "🥤",
    "Роль": "🎭", "Звание": "🏅", "Трофей": "🏅",
}


def rarity_for(index: int) -> str:
    if index % 17 == 0:
        return "Эпик"
    if index % 5 == 0:
        return "Редкий"
    return "Обычный"


def make_placeholder(index: int, title: str, category: str, path: Path) -> None:
    """Заглушка: цвет фона по категории, название и номер. Замени своим файлом."""
    try:
        from PIL import Image, ImageDraw, ImageFont
        font_big = font_small = None
        for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                     "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"):
            if Path(cand).exists():
                font_big = ImageFont.truetype(cand, 54)
                font_small = ImageFont.truetype(cand, 30)
                break
        r, g, b = CATEGORY_COLORS.get(category, (120, 120, 120))
        img = Image.new("RGB", (640, 640), (r, g, b))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([60, 200, 580, 440], radius=32, fill=(255, 250, 240))
        draw.text((320, 60), CATEGORY_EMOJI.get(category, "🍽"), anchor="mm",
                  fill="white", font=font_small)
        if font_big:
            draw.text((320, 300), title, anchor="mm", fill=(40, 30, 20), font=font_big)
        if font_small:
            draw.text((320, 400), f"NFT #{index}", anchor="mm", fill=(90, 70, 50), font=font_small)
        path.parent.mkdir(parents=True, exist_ok=True)
        img.save(path)
    except Exception:
        return  # Pillow/шрифт недоступны — картинку можно положить руками


def build_items(cfg: dict) -> list[dict]:
    prices = cfg.get("prices_stars", {})
    source = cfg.get("dishes") or cfg.get("trophies") or []
    collection = cfg["collection_name"]
    items = []
    for index, entry in enumerate(source):
        rarity = rarity_for(index)
        category = entry.get("category", "Трофей")
        description = entry.get("description") or (
            f"{entry['name']} из коллекции «{collection}» ({category})"
        )
        items.append({
            "index": index,
            "name": f"{entry['name']} #{index}",
            "dish": entry["name"],
            "description": description,
            "image": f"{index}.png",
            "attributes": [
                {"trait_type": "Категория", "value": category},
                {"trait_type": "Редкость", "value": rarity},
            ],
            "price_stars": int(prices.get(rarity, 10)),
            "recipient": "",
        })
    return items


def main() -> None:
    config_name = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    cfg = load_config(config_name)
    if not (cfg.get("dishes") or cfg.get("trophies")):
        raise SystemExit(f"В {config_name} нет dishes/trophies — добавь список.")

    metadata_dir = ROOT / cfg.get("metadata_dir", "metadata")

    items = build_items(cfg)
    cfg["items"] = items
    with open(ROOT / config_name, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

    images_base = cfg["images_base_uri"].rstrip("/")

    (metadata_dir / "items").mkdir(parents=True, exist_ok=True)
    (metadata_dir / "images").mkdir(parents=True, exist_ok=True)

    collection_json = {
        "name": cfg["collection_name"],
        "description": cfg["collection_description"],
        "image": f"{images_base}/{cfg['collection_image']}",
    }
    if cfg.get("cover_image"):
        collection_json["cover_image"] = f"{images_base}/{cfg['cover_image']}"
    with open(metadata_dir / "collection.json", "w", encoding="utf-8") as f:
        json.dump(collection_json, f, ensure_ascii=False, indent=2)

    for item in items:
        idx = item["index"]
        make_placeholder(idx, item["dish"], item["attributes"][0]["value"],
                         metadata_dir / "images" / f"{idx}.png")
        item_json = {
            "name": item["name"],
            "description": item["description"],
            "image": f"{images_base}/{item['image']}",
            "attributes": item["attributes"],
        }
        with open(metadata_dir / "items" / f"{idx}.json", "w", encoding="utf-8") as f:
            json.dump(item_json, f, ensure_ascii=False, indent=2)

    by_rarity = {}
    for i in items:
        by_rarity[i["attributes"][1]["value"]] = by_rarity.get(i["attributes"][1]["value"], 0) + 1
    print(f"[{config_name}] Готово: {len(items)} NFT. Редкости: {by_rarity}")
    print(f"  {metadata_dir / 'collection.json'}")
    print(f"  {metadata_dir / 'items'}/, {metadata_dir / 'images'}/ — заглушки замени своими")
    print("\nДальше: выложи папку на публичный хостинг, обнови URI в конфиге.")
    print("Продажа за Stars: запусти shop_bot.py (см. README).")


if __name__ == "__main__":
    main()
