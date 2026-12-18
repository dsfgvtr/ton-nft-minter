"""Магазин NFT за Telegram Stars (бот-витрина) с карточками и разбивкой выручки.

Что делает:
  /start — приветствие и каталог
  каталог — NFT «ВкусныйTON» (51 блюдо): тап по блюду открывает карточку
            с картинкой, описанием и кнопкой «Купить за N★»
  покупка — инвойс за Telegram Stars (currency XTR)
  после оплаты бот просит TON-адрес покупателя и передаёт NFT:
    если токен ещё не заминчён — минт сразу на адрес покупателя;
    если уже минчён — перевод (transfer) на адрес покупателя.
  в sales.json пишется разбивка: цена, оценка комиссии Telegram при выводе,
  роялти автору, итог владельцу (оценочно — фактические суммы видно при выводе).

Запуск:
  1) создай бота в @BotFather, получи токен;
  2) export BOT_TOKEN="токен бота"
     export MNEMONIC="фраза кошелька-владельца коллекции"
  3) в config.json: collection_address (после деплоя), prices_stars, dishes;
  4) python shop_bot.py

Реестр продаж — sales.json рядом со скриптами (index -> покупатель, статус, разбивка).
"""
import asyncio
import json
import os
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardRemove,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from ton_core import (
    Address,
    NFTCollectionMintItemBody,
    NFTItemStandardMintRef,
    NFTTransferBody,
    OffchainItemContent,
    to_nano,
)
from tonutils.contracts import NFTCollectionStandard, NFTItemStandard

from common import get_client, get_wallet, load_config, ROOT

SALES_FILE = ROOT / "sales.json"
PAGE_SIZE = 6
CATALOG_EMOJI = {
    "Супы": "🍜", "Горячее": "🍕", "Закуски": "🥗",
    "Выпечка": "🥐", "Десерты": "🍰", "Напитки": "🥤",
}


class Buy(StatesGroup):
    waiting_ton_address = State()


def load_sales() -> dict:
    if SALES_FILE.exists():
        return json.loads(SALES_FILE.read_text(encoding="utf-8"))
    return {}


def save_sales(sales: dict) -> None:
    SALES_FILE.write_text(json.dumps(sales, ensure_ascii=False, indent=2), encoding="utf-8")


def item_attrs(item: dict) -> tuple[str, str]:
    rarity = next((a["value"] for a in item["attributes"] if a["trait_type"] == "Редкость"), "Обычный")
    category = next((a["value"] for a in item["attributes"] if a["trait_type"] == "Категория"), "")
    return rarity, category


def catalog_keyboard(cfg: dict, sales: dict, page: int = 0):
    items = cfg["items"]
    kb = InlineKeyboardBuilder()
    chunk = items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    for item in chunk:
        idx = item["index"]
        rarity, category = item_attrs(item)
        emoji = CATALOG_EMOJI.get(category, "🍽")
        if str(idx) in sales:
            text = f"✅ {item['dish']} — продано"
        else:
            text = f"{emoji} {item['dish']} · {item.get('price_stars', 10)}★"
        kb.button(text=text, callback_data=f"card:{idx}:{page}")
    nav = []
    if page > 0:
        nav.append(("◀ Назад", f"page:{page - 1}"))
    if (page + 1) * PAGE_SIZE < len(items):
        nav.append(("Вперёд ▶", f"page:{page + 1}"))
    for text, cd in nav:
        kb.button(text=text, callback_data=cd)
    kb.adjust(1)
    return kb.as_markup()


def catalog_text(page: int, total: int) -> str:
    return (f"🍽 <b>Витрина NFT-еды</b>\n"
            f"Страница {page + 1} из {(total + PAGE_SIZE - 1) // PAGE_SIZE}\n"
            f"Нажми на блюдо — покажу карточку. Оплата в Telegram Stars, "
            f"NFT придёт на твой TON-кошелёк.")


def revenue_breakdown(cfg: dict, price_stars: int) -> dict:
    """Оценочная разбивка выручки. Фактические суммы Telegram покажет при выводе звёзд."""
    tg_pct = int(cfg.get("tg_fee_estimate_percent", 30))
    author_pct = int(cfg.get("author_royalty_percent", 5))
    tg_cut = round(price_stars * tg_pct / 100)
    royalty = round(price_stars * author_pct / 100)
    owner_net = price_stars - tg_cut - royalty
    return {"price_stars": price_stars, "telegram_fee_est_stars": tg_cut,
            "author_royalty_stars": royalty, "owner_net_est_stars": owner_net}


def card_markup(cfg: dict, idx: int, page: int):
    kb = InlineKeyboardBuilder()
    item = next(i for i in cfg["items"] if i["index"] == idx)
    kb.button(text=f"🍽 Купить за {item.get('price_stars', 10)}★", callback_data=f"buynow:{idx}:{page}")
    kb.button(text="◀ К каталогу", callback_data=f"page:{page}")
    kb.adjust(1)
    return kb.as_markup()


def card_caption(cfg: dict, item: dict) -> str:
    rarity, category = item_attrs(item)
    return (f"{CATALOG_EMOJI.get(category, '🍽')} <b>{item['name']}</b>\n"
            f"{item['description']}\n\n"
            f"Категория: {category} · Редкость: {rarity}\n"
            f"Цена: <b>{item.get('price_stars', 10)} Stars</b>")


def card_image_url(cfg: dict, item: dict) -> str | None:
    base = cfg.get("images_base_uri", "").rstrip("/")
    if base.startswith("https://") and "ВАШ_ХОСТ" not in base:
        return f"{base}/{item['image']}"
    return None


async def deliver_nft(cfg: dict, item: dict, buyer_address: str) -> str:
    """Минта на покупателя, если токен не выпущен; иначе transfer. Возвращает адрес NFT."""
    collection_address = Address(cfg["collection_address"])
    buyer = Address(buyer_address)
    nft_item_code = NFTItemStandard.get_default_code()

    client = get_client(cfg)
    await client.connect()
    wallet = await get_wallet(client)

    if not item.get("mined", False):
        item_ref = NFTItemStandardMintRef(
            owner_address=buyer,
            content=OffchainItemContent(suffix_uri=f"{item['index']}.json"),
        )
        body = NFTCollectionMintItemBody(
            item_index=item["index"],
            item_ref=item_ref.serialize(),
            forward_amount=to_nano(0.01),
        )
        msg = await wallet.transfer(
            destination=collection_address,
            amount=to_nano(0.03),
            body=body.serialize(),
        )
        await asyncio.sleep(5)
    else:
        item_address = NFTCollectionStandard.calculate_nft_item_address(
            index=item["index"], nft_item_code=nft_item_code,
            collection_address=collection_address,
        )
        transfer = NFTTransferBody(destination=buyer, response_address=wallet.address, forward_amount=0)
        msg = await wallet.transfer(
            destination=item_address,
            amount=to_nano(0.05),
            body=transfer.serialize(),
        )
        await asyncio.sleep(5)

    item_address = NFTCollectionStandard.calculate_nft_item_address(
        index=item["index"], nft_item_code=nft_item_code,
        collection_address=collection_address,
    )
    try:
        await client.close()
    except Exception:
        pass
    return item_address.to_str()


async def cmd_start(message: Message, cfg: dict, sales: dict) -> None:
    await message.answer(
        "👋 Привет! Это витрина NFT-коллекции «{}».\n"
        "Выбирай блюдо в каталоге — оплата в Telegram Stars, NFT придёт на твой TON-кошелёк.".format(
            cfg["collection_name"]
        ),
        reply_markup=InlineKeyboardBuilder().button(
            text="🍽 Открыть каталог", callback_data="page:0").as_markup(),
    )


async def main() -> None:
    cfg = load_config()
    sales = load_sales()

    bot = Bot(token=os.environ["BOT_TOKEN"],
              default=DefaultBotProperties(parse_mode="HTML"))
    dp = Dispatcher()
    dp["cfg"] = cfg
    dp["sales"] = sales

    @dp.message(Command("start"))
    async def _start(message: Message) -> None:
        await cmd_start(message, cfg, sales)

    @dp.callback_query(F.data.startswith("page:"))
    async def _page(call: CallbackQuery) -> None:
        page = int(call.data.split(":")[1])
        await call.message.edit_text(
            catalog_text(page, len(cfg["items"])),
            reply_markup=catalog_keyboard(cfg, sales, page),
        )
        await call.answer()

    @dp.callback_query(F.data.startswith("card:"))
    async def _card(call: CallbackQuery) -> None:
        _, idx, page = call.data.split(":")
        idx, page = int(idx), int(page)
        if str(idx) in sales:
            await call.answer("Уже продано 🙈", show_alert=True)
            return
        item = next(i for i in cfg["items"] if i["index"] == idx)
        image_url = card_image_url(cfg, item)
        caption = card_caption(cfg, item)
        markup = card_markup(cfg, idx, page)
        if image_url:
            await call.message.answer_photo(photo=image_url, caption=caption, reply_markup=markup)
        else:
            await call.message.answer(caption, reply_markup=markup)
        await call.answer()

    @dp.callback_query(F.data.startswith("buynow:"))
    async def _buy(call: CallbackQuery) -> None:
        _, idx, page = call.data.split(":")
        idx = int(idx)
        if str(idx) in sales:
            await call.answer("Уже продано 🙈", show_alert=True)
            return
        item = next(i for i in cfg["items"] if i["index"] == idx)
        price = item.get("price_stars", 10)
        await call.message.answer_invoice(
            title=item["name"],
            description=item["description"],
            payload=f"nft:{idx}",
            currency="XTR",
            prices=[LabeledPrice(label=item["dish"], amount=price)],
        )
        await call.answer()

    @dp.pre_checkout_query()
    async def _pre_checkout(query: PreCheckoutQuery) -> None:
        idx = int(query.invoice_payload.split(":")[1])
        if str(idx) in sales:
            await query.answer(ok=False, error_message="Увы, этот NFT уже купили.")
            return
        await query.answer(ok=True)

    @dp.message(F.successful_payment)
    async def _paid(message: Message, state: FSMContext) -> None:
        sp = message.successful_payment
        idx = int(sp.invoice_payload.split(":")[1])
        item = next(i for i in cfg["items"] if i["index"] == idx)
        breakdown = revenue_breakdown(cfg, sp.total_amount)
        sales[str(idx)] = {"buyer_id": message.from_user.id,
                           "buyer_name": message.from_user.full_name,
                           **breakdown,
                           "delivered": False}
        save_sales(sales)
        await state.set_state(Buy.waiting_ton_address)
        await state.update_data(index=idx)
        await message.answer(
            f"Спасибо! ⭐ {sp.total_amount} получены за «{item['name']}».\n"
            f"Разбивка (оценка):\n"
            f"  Цена: {breakdown['price_stars']}★\n"
            f"  Комиссия Telegram при выводе: ~{breakdown['telegram_fee_est_stars']}★\n"
            f"  Роялти автору: {breakdown['author_royalty_stars']}★\n"
            f"  Итог владельцу: ~{breakdown['owner_net_est_stars']}★\n"
            f"Фактические суммы Telegram покажет при выводе звёзд.\n\n"
            "Теперь пришли TON-адрес кошелька, куда отправить NFT "
            "(формат UQ…/EQ…). Если адреса нет — создай кошелёк в Telegram: "
            "Настройки → Кошельки, и пришли его адрес."
        )

    @dp.message(Buy.waiting_ton_address)
    async def _ton_address(message: Message, state: FSMContext) -> None:
        raw = (message.text or "").strip()
        try:
            Address(raw)
        except Exception:
            await message.answer("Адрес не похож на TON-кошелёк. Формат: UQ… или EQ…, 48 символов. Попробуй ещё раз.")
            return
        data = await state.get_data()
        idx = data["index"]
        item = next(i for i in cfg["items"] if i["index"] == idx)
        await message.answer("⏳ Передаю NFT на блокчейне, это занимает минуту-другую…",
                             reply_markup=ReplyKeyboardRemove())
        try:
            nft_address = await deliver_nft(cfg, item, raw)
            sales[str(idx)]["delivered"] = True
            sales[str(idx)]["ton_address"] = raw
            sales[str(idx)]["nft_address"] = nft_address
            save_sales(sales)
            await state.clear()
            await message.answer(
                f"🎉 Готово! «{item['name']}» теперь твой.\n"
                f"NFT: <code>{nft_address}</code>\n"
                "Проверить можно на tonviewer.org. Приятного аппетита! 🍽"
            )
        except Exception as e:
            await message.answer(
                "Не удалось передать NFT (возможно, кончился газ или нет связи с сетью). "
                "Оплата сохранена в sales.json, повторить передачу можно позже: "
                "python transfer_nft.py <адрес_NFT> <адрес_покупателя>.\n"
                f"Детали: {type(e).__name__}"
            )
            await state.clear()

    print("Бот-витрина запущен. Ctrl+C — остановить.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
