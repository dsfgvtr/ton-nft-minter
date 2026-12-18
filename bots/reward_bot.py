# -*- coding: utf-8 -*-
# Бот наград (только NFT/гифты, без игровой логики).
# Живёт в личках: живые партии идут вне Telegram, результат вносит владелец.
#
# Установка:   pip install "aiogram>=3.4"
# Запуск:      python reward_bot.py
#
# Настройка:
# 1) Создай ОТДЕЛЬНОГО бота у @BotFather (напр. "NFT-трофеи"), вставь токен в BOT_TOKEN.
# 2) Команды:
#    Игрок (в личке):      /me Даша            — регистрация (один раз)
#    Владелец (в личке):   /win @Даша @Пётр    — зафиксировать победы живой партии
#                          /week_top           — топ недели
#                          /reward_week        — наградить лучшего недели (week_gift_id)
#                          /gifts              — каталог гифтов + баланс Stars
#                          /topup              — пополнить баланс Stars бота
# 3) gifts_config.json — см. описание ниже (gift_id, week_gift_id, owner_id...).

import html
import json
import logging
import sys
import uuid
from datetime import datetime
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject
from aiogram.methods import GetAvailableGifts, GetMyStarBalance, SendGift
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice, Message, PreCheckoutQuery

BOT_TOKEN = "PASTE_REWARD_BOT_TOKEN_HERE"

BASE_DIR = Path(__file__).resolve().parent
GIFTS_CONFIG_FILE = BASE_DIR / "gifts_config.json"
WEEKLY_FILE = BASE_DIR / "leaderboard.json"
REGISTRY_FILE = BASE_DIR / "registry.json"
TROPHIES_DIR = BASE_DIR.parent / "ton_nft_minter" / "images_gen_flat"

# Витрина трофеев для /trophies: картинка + описание (файлы рядом с проектом NFT)
TROPHY_ITEMS = [
    ("Дон", "trofey_don.png", "🎭 Главный мафиози — федора, плащ, сигара. Трофей роли."),
    ("Комиссар", "trofey_komissar.png", "🕵 Детектив города: находит мафию. Трофей роли."),
    ("Доктор", "trofey_doktor.png", "🩺 Спасает город ночью. Трофей роли."),
    ("Мафия", "trofey_mafiya.png", "🤵 Правая рука Дона. Трофей роли."),
    ("Мирный житель", "trofey_mirnyj.png", "🧑‍🌾 Гражданин города. Трофей роли."),
    ("Маньяк", "trofey_manyak.png", "🌙 Одиночка под красной луной. Трофей роли."),
    ("Победитель города", "trofey_pobeditel_goroda.png", "🏆 Город победил мафию. Трофей звания."),
    ("Победитель мафии", "trofey_pobeditel_mafii.png", "👑 Мафия захватила город. Трофей звания."),
    ("Лучший игрок вечера", "trofey_luchshiy_vechera.png", "⭐ Сиял за столом этой ночью."),
    ("Ветеран стола", "trofey_veteran_stola.png", "🪑 Честь за долгие игры за столом."),
    ("Первая кровь", "trofey_pervaya_krov.png", "🩸 Первый удар в новой партии."),
    ("Легенда арены", "trofey_legenda_arena.png", "🏅 Высшее звание арены мафии."),
    ("Финалист", "trofey_finalist.png", "🥈 Дошёл до финального голосования и выжил."),
    ("Первый подозреваемый", "trofey_podozrevaemyy.png", "❓ Первая цель стола — но выжил и доказал невиновность."),
    ("Снайпер города", "trofey_snayper.png", "🎯 Ни одного промаха по мафии за партию."),
]

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("rewards")

bot = None
dp = Dispatcher()


def load_gifts_config() -> dict:
    cfg = {
        "gifts_enabled": False,
        "gift_id": None,          # гифт за партию (для /win)
        "week_gift_id": None,     # гифт «лучшего недели» (для /reward_week)
        "pay_for_upgrade": False,
        "gift_text": "🏆 Победа в партии мафии! Спасибо за игру.",
        "week_text": "🏆 Лучший игрок недели в мафии!",
        "owner_id": 0,
        "topup_stars": 100,
    }
    if GIFTS_CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(GIFTS_CONFIG_FILE.read_text(encoding="utf-8")))
        except Exception as e:
            log.warning("gifts_config.json не читается: %s", e)
    return cfg


CFG = load_gifts_config()


def esc(name: str) -> str:
    return html.escape(str(name))


def is_owner(user_id: int) -> bool:
    return bool(CFG.get("owner_id")) and user_id == CFG["owner_id"]


def week_key() -> str:
    return datetime.now().strftime("%G-W%V")


def load_leaderboard() -> dict:
    if WEEKLY_FILE.exists():
        try:
            return json.loads(WEEKLY_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning("leaderboard.json не читается: %s", e)
    return {}


def save_leaderboard(board: dict) -> None:
    WEEKLY_FILE.write_text(json.dumps(board, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- TON: минт трофеев через бота (без ручных скриптов) ----------
# Готовность: pip install tonutils>=2.5.1; файл mnemonic.txt (сид-фраза) — в папке ton_nft_minter.
# Рядом с ботом должна лежать папка ton_nft_minter (как в архиве проекта).
# Команды (только владелец):
#   /ton_status — сеть, адрес коллекции, адрес кошелька;
#   /ton_deploy — деплой коллекции «Трофеи Мафии» (с кнопкой подтверждения);
#   /ton_mint <Трофей> <адрес> — минт трофея на адрес получателя (с подтверждением).
# Сеть берётся из config_mafia.json (network: testnet/mainnet) — пока тестируем, testnet.
TON_DIR = BASE_DIR.parent / "ton_nft_minter"
TON_CONFIG_NAME = "config_mafia.json"
TON_CONFIG_FILE = TON_DIR / TON_CONFIG_NAME
TON_PLACEHOLDER = "ВАШ_ХОСТING"

pending_ton: dict[str, dict] = {}  # op_id -> {"op": ..., "user_id", ...}


def load_mafia_cfg() -> dict:
    if TON_CONFIG_FILE.exists():
        try:
            return json.loads(TON_CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning("config_mafia.json не читается: %s", e)
    return {}


def _ton_ready() -> str | None:
    """Возвращает текст проблемы или None, если всё готово."""
    try:
        import ton_core  # noqa: F401
        from tonutils.contracts import WalletV4R2  # noqa: F401
    except ImportError:
        return "Библиотека tonutils не установлена: pip install tonutils"
    if not TON_CONFIG_FILE.exists():
        return f"Не найден {TON_CONFIG_FILE}"
    if str(TON_DIR) not in sys.path:
        sys.path.insert(0, str(TON_DIR))
    try:
        import common  # noqa: F401
    except ImportError:
        return f"Не найден common.py в {TON_DIR}"
    if not (TON_DIR / "mnemonic.txt").exists():
        return "Нет файла ton_nft_minter/mnemonic.txt — запиши туда сид-фразу (никому её не пересылай, включая меня)."
    return None


def _is_valid_address(s: str) -> bool:
    return bool(s) and (s.startswith("UQ") or s.startswith("EQ") or s.startswith("0:"))


async def ton_deploy() -> tuple[str, str, str]:
    """Деплой коллекции. Возвращает (адрес, tx_hash, текст ошибки или пусто)."""
    from ton_core import (
        Address,
        NFTCollectionContent,
        NFTCollectionData,
        OffchainCommonContent,
        OffchainContent,
        RoyaltyParams,
        to_nano,
    )
    from tonutils.contracts import NFTCollectionStandard, NFTItemStandard
    import common

    cfg = load_mafia_cfg()
    client = common.get_client(cfg)
    await client.connect()
    wallet = await common.get_wallet(client)
    owner = wallet.address

    royalty_value = str(cfg.get("royalty_address", ""))
    royalty_addr = Address(royalty_value) if _is_valid_address(royalty_value) else owner

    royalty_params = RoyaltyParams(
        royalty=int(cfg.get("royalty_numerator", 50)),
        denominator=int(cfg.get("royalty_denominator", 1000)),
        address=royalty_addr,
    )
    content = NFTCollectionContent(
        content=OffchainContent(uri=cfg["collection_uri"]),
        common_content=OffchainCommonContent(prefix_uri=cfg["items_prefix_uri"]),
    )
    data = NFTCollectionData(
        owner_address=owner,
        content=content,
        royalty_params=royalty_params,
        nft_item_code=NFTItemStandard.get_default_code(),
    )
    nft_collection = NFTCollectionStandard.from_data(client=client, data=data.serialize())
    msg = await wallet.transfer(
        destination=nft_collection.address,
        amount=to_nano(0.05),
        state_init=nft_collection.state_init,
    )
    address_str = nft_collection.address.to_str()
    common.save_deployed_address(TON_CONFIG_NAME, address_str, msg.normalized_hash)
    await client.close()
    return address_str, msg.normalized_hash, ""


async def ton_mint_trophy(item: dict, recipient) -> tuple[str, str, str]:
    """Минт одного трофея на адрес. Возвращает (адрес NFT, tx_hash, текст ошибки или пусто)."""
    from ton_core import (
        Address as A,
        NFTCollectionBatchMintItemBody,
        NFTItemStandardMintRef,
        OffchainItemContent,
        to_nano,
    )
    from tonutils.contracts import NFTCollectionStandard, NFTItemStandard
    import common

    cfg = load_mafia_cfg()
    collection_value = str(cfg.get("collection_address", "") or "")
    if not _is_valid_address(collection_value):
        deployed = common.get_deployed_address(TON_CONFIG_NAME)
        if deployed:
            collection_value = deployed
        else:
            return "", "", "Коллекция ещё не деплоена — сначала /ton_deploy."
    collection_address = A(collection_value)

    client = common.get_client(cfg)
    await client.connect()
    wallet = await common.get_wallet(client)

    body = NFTCollectionBatchMintItemBody(
        items_refs=[NFTItemStandardMintRef(
            owner_address=recipient,
            content=OffchainItemContent(suffix_uri=f"{item['index']}.json"),
        ).serialize()],
        from_index=int(item["index"]),
        forward_amount=to_nano(0.01),
    )
    msg = await wallet.transfer(
        destination=collection_address,
        amount=to_nano(0.025),
        body=body.serialize(),
    )
    item_address = NFTCollectionStandard.calculate_nft_item_address(
        index=int(item["index"]),
        nft_item_code=NFTItemStandard.get_default_code(),
        collection_address=collection_address,
    )
    await client.close()
    return item_address.to_str(), msg.normalized_hash, ""


def _collection_ready_check(cfg: dict) -> str | None:
    if TON_PLACEHOLDER in str(cfg.get("collection_uri", "")):
        return "В config_mafia.json collection_uri всё ещё заглушка (ВАШ_ХОСТING). Размести метаданные (generate_metadata.py) на любом хостинге и впиши реальный адрес."
    if TON_PLACEHOLDER in str(cfg.get("items_prefix_uri", "")):
        return "В config_mafia.json items_prefix_uri всё ещё заглушка (ВАШ_ХОСТING). Впиши реальный адрес хостинга метаданных."
    if not cfg.get("items"):
        return "В config_mafia.json нет items — один раз выполни: python generate_metadata.py config_mafia.json"
    return None


def load_registry() -> dict:
    if REGISTRY_FILE.exists():
        try:
            return json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning("registry.json не читается: %s", e)
    return {}


def save_registry(reg: dict) -> None:
    REGISTRY_FILE.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")


def register_user(user_id: int, name: str) -> None:
    reg = load_registry()
    reg[str(user_id)] = name[:64]
    try:
        save_registry(reg)
    except Exception as e:
        log.warning("Не удалось сохранить registry.json: %s", e)


def find_user_by_name(name: str):
    """Ищет по имени в leaderboard, потом в registry. Возвращает (user_id, name) или None."""
    q = name.lstrip("@").lower()
    for uid, entry in load_leaderboard().items():
        if entry.get("name", "").lstrip("@").lower() == q:
            return int(uid), entry.get("name", name)
    for uid, nm in load_registry().items():
        if nm.lstrip("@").lower() == q:
            return int(uid), nm
    return None


def record_wins(winners: list[tuple[int, str]]) -> None:
    board = load_leaderboard()
    wk = week_key()
    for uid, name in winners:
        entry = board.setdefault(str(uid), {"name": name, "wins": {}})
        entry["name"] = name
        entry["wins"][wk] = entry["wins"].get(wk, 0) + 1
    try:
        save_leaderboard(board)
    except Exception as e:
        log.warning("Не удалось сохранить leaderboard.json: %s", e)


def week_top(board: dict, week: str) -> list[tuple[int, str, int]]:
    result = []
    for uid, entry in board.items():
        n = entry.get("wins", {}).get(week, 0)
        if n > 0:
            result.append((int(uid), entry.get("name", f"user{uid}"), n))
    result.sort(key=lambda x: (-x[2], x[1].lower()))
    return result


@dp.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer(
        "🏆 Я бот наград по мафии.\n"
        "Игроки: /me Имя — регистрация (один раз).\n"
        "Владелец: /win @ник — зафиксировать победу, /week_top — топ недели.\n"
        "Награда «лучшего недели» — /reward_week (владелец).\n"
        "Коллекция трофеев — /trophies.\n"
        "TON: /ton_status, /ton_deploy, /ton_mint &lt;Трофей&gt; &lt;адрес&gt; (владелец)."
    )


@dp.message(Command("me"))
async def cmd_me(message: Message, command: CommandObject):
    name = ((command.args or "").strip() or message.from_user.first_name)[:64]
    register_user(message.from_user.id, name)
    await message.answer(
        f"✅ Запомнил: <b>{esc(name)}</b>.\n"
        f"Победы тебе может записать владелец: /win @{esc(name.lstrip('@'))}.\n"
        "Если награждение включено — гифт придёт сюда, в личку."
    )


@dp.message(Command("win"))
async def cmd_win(message: Message, command: CommandObject):
    if not is_owner(message.from_user.id):
        await message.answer("Команда /win только для владельца бота.")
        return
    if not (command.args or "").strip():
        await message.answer("Формат: /win @ник1 @ник2 (можно несколько победителей).")
        return
    winners, failed = [], []
    for arg in (command.args or "").split():
        hit = find_user_by_name(arg)
        if hit:
            winners.append(hit)
        else:
            failed.append(f"@{arg}")
    if not winners:
        reg_preview = "; ".join(f"{uid}={nm}" for uid, nm in list(load_registry().items())[:5])
        await message.answer(
            "Никого не нашёл. Игроки должны один раз написать мне /me Имя, потом повтори /win.\n"
            f"🔍 Искал: «{esc((command.args or '').strip())}». В реестре: {esc(reg_preview) or 'пусто'}"
        )
        return
    record_wins(winners)
    ok, errors = [], []
    gift_id = CFG.get("gift_id")
    if CFG.get("gifts_enabled") and gift_id:
        text = str(CFG.get("gift_text", ""))[:128]
        upgrade = bool(CFG.get("pay_for_upgrade"))
        for uid, name in winners:
            try:
                await bot(SendGift(user_id=uid, gift_id=gift_id, text=text,
                                   pay_for_upgrade=upgrade))
                ok.append(esc(name))
            except Exception as e:
                errors.append(f"{esc(name)} — не доставлен ({type(e).__name__}), проверь /gifts")
    else:
        ok = [esc(n) for _, n in winners]
    parts = ["🏆 Победа записана: " + ", ".join(ok)]
    if failed:
        parts.append("⚠ Не найдены: " + ", ".join(esc(f) for f in failed))
    if errors:
        parts.append("⚠ " + "; ".join(errors))
    if not CFG.get("gifts_enabled") or not gift_id:
        parts.append("(гифты выключены — только статистика; включи в gifts_config.json)")
    await message.answer("\n".join(parts))


@dp.message(Command("week_top"))
async def cmd_week_top(message: Message):
    top = week_top(load_leaderboard(), week_key())
    if not top:
        await message.answer("Побед за эту неделю ещё нет — она появится после /win.")
        return
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>Лучшие игроки недели</b>"]
    for i, (uid, name, wins) in enumerate(top[:10]):
        icon = medals[i] if i < 3 else f"{i + 1}."
        lines.append(f"{icon} {esc(name)} — {wins} побед(ы)")
    await message.answer("\n".join(lines))


@dp.message(Command("reward_week"))
async def cmd_reward_week(message: Message, command: CommandObject):
    if not is_owner(message.from_user.id):
        await message.answer("Команда только для владельца бота.")
        return
    gift_id = CFG.get("week_gift_id") or CFG.get("gift_id")
    if not gift_id:
        await message.answer("Не задан гифт. Сначала /gifts — впиши week_gift_id в gifts_config.json.")
        return
    if not CFG.get("gifts_enabled"):
        await message.answer("Награждение выключено (gifts_enabled: false).")
        return
    top = week_top(load_leaderboard(), week_key())
    if not top:
        await message.answer("За эту неделю побед ещё нет — награждать некого.")
        return
    if len(top) > 1 and top[0][2] == top[1][2]:
        await message.answer(
            "🤝 Лидеры недели делят первое место:\n"
            + ", ".join(esc(n) for _, n, _ in top[:5])
            + "\nВыбери вручную: /reward_week @ник."
        )
        return
    uid, name, wins = top[0]
    text = str(CFG.get("week_text", "🏆 Лучший игрок недели в мафии!"))[:128]
    upgrade = bool(CFG.get("pay_for_upgrade"))
    if (command.args or "").strip():
        manual = find_user_by_name((command.args or "").strip())
        if not manual:
            await message.answer("Игрока не нашёл — пусть напишет мне /me Имя.")
            return
        uid, name = manual
    try:
        await bot(SendGift(user_id=uid, gift_id=gift_id, text=text, pay_for_upgrade=upgrade))
        await message.answer(f"🎁 Награда «Лучший игрок недели» отправлена <b>{esc(name)}</b>!")
    except Exception as e:
        await message.answer(f"Не удалось отправить награду ({type(e).__name__}). Проверь /gifts.")


@dp.message(Command("trophies"))
async def cmd_trophies(message: Message):
    """Витрина трофеев: картинки и описания — для показа команде чата."""
    from aiogram.types import FSInputFile
    shown = 0
    for name, filename, desc in TROPHY_ITEMS:
        path = TROPHIES_DIR / filename
        if not path.exists():
            continue
        try:
            photo = FSInputFile(path)
            caption = f"<b>Трофей Мафии: {esc(name)}</b>\n{esc(desc)}"
            await message.answer_photo(photo, caption=caption)
            shown += 1
        except Exception as e:
            log.warning("Не удалось отправить трофей %s: %s", name, type(e).__name__)
    if shown == 0:
        await message.answer(
            "Картинки трофеев не найдены. Скопируй папку ton_nft_minter/images_gen_flat "
            f"рядом с {BASE_DIR.name} и перезапусти бота."
        )
    else:
        await message.answer(
            f"✅ Показано {shown} из {len(TROPHY_ITEMS)} трофеев коллекции «Трофеи Мафии».\n"
            "Эти трофеи минтятся на блокчейне TON (command award_nft.py) или дарятся "
            "гифтами за Stars с NFT-апгрейдом."
        )


@dp.message(Command("ton_status"))
async def cmd_ton_status(message: Message):
    if not is_owner(message.from_user.id):
        await message.answer("Команда только для владельца бота.")
        return
    problem = _ton_ready()
    if problem:
        await message.answer(f"TON не готов: {problem}")
        return
    import common
    cfg = load_mafia_cfg()
    client = common.get_client(cfg)
    wallet_addr = "—"
    try:
        await client.connect()
        wallet = await common.get_wallet(client)
        wallet_addr = wallet.address.to_str()
    except Exception as e:
        await message.answer(f"Не удалось получить кошелёк: {type(e).__name__} — проверь mnemonic.txt.")
        await client.close()
        return
    await client.close()
    deployed = common.get_deployed_address(TON_CONFIG_NAME)
    await message.answer(
        f"🌐 Сеть: <b>{esc(cfg.get('network', 'testnet'))}</b>\n"
        f"👤 Кошелёк: <code>{esc(wallet_addr)}</code>\n"
        f"🏛 Коллекция «{esc(cfg.get('collection_name', ''))}»: "
        + (f"<code>{esc(deployed)}</code>" if deployed else "не деплоена (/ton_deploy)")
        + f"\n🖼 Трофеев в конфиге: {len(cfg.get('items', [])) or len(cfg.get('trophies', []))}\n\n"
        "Команды: /ton_deploy — деплой, /ton_mint &lt;Трофей&gt; &lt;адрес&gt; — минт."
    )


@dp.message(Command("ton_deploy"))
async def cmd_ton_deploy(message: Message):
    if not is_owner(message.from_user.id):
        await message.answer("Команда только для владельца бота.")
        return
    problem = _ton_ready()
    if problem:
        await message.answer(f"TON не готов: {problem}")
        return
    cfg = load_mafia_cfg()
    issue = _collection_ready_check(cfg)
    if issue:
        await message.answer(f"⚠ {issue}")
        return
    network = str(cfg.get("network", "testnet"))
    op_id = uuid.uuid4().hex[:8]
    pending_ton[op_id] = {"op": "deploy", "user_id": message.from_user.id}
    warn = "\n\n⚠ <b>Это MAINNET — потратится реальный TON.</b>" if network == "mainnet" else ""
    await message.answer(
        f"Подтверди деплой коллекции:\n"
        f"• Название: <b>{esc(cfg.get('collection_name', ''))}</b>\n"
        f"• Трофеев: {len(cfg.get('items', []))}\n"
        f"• Роялти: {cfg.get('royalty_numerator', 50)}/{cfg.get('royalty_denominator', 1000)}\n"
        f"• Сеть: <b>{esc(network)}</b>\n"
        f"• Газ: ~0,05 TON{warn}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Подтверждаю", callback_data=f"tonok:{op_id}"), InlineKeyboardButton(text="❌ Отмена", callback_data=f"toncancel:{op_id}")]]),
    )


@dp.message(Command("ton_mint"))
async def cmd_ton_mint(message: Message, command: CommandObject):
    if not is_owner(message.from_user.id):
        await message.answer("Команда только для владельца бота.")
        return
    problem = _ton_ready()
    if problem:
        await message.answer(f"TON не готов: {problem}")
        return
    args = (command.args or "").split()
    if len(args) < 2:
        await message.answer("Формат: /ton_mint &lt;Трофей&gt; &lt;адрес&gt; — например:\n/ton_mint Дон UQ...")
        return
    trophy_name = args[0]
    recipient_value = args[1]
    if not _is_valid_address(recipient_value):
        await message.answer("Адрес получателя не похож на TON-адрес (UQ.../EQ.../0:...). Проверь.")
        return
    cfg = load_mafia_cfg()
    issue = _collection_ready_check(cfg)
    if issue:
        await message.answer(f"⚠ {issue}")
        return
    item = next((i for i in cfg.get("items", []) if str(i.get("name", "")).lower() == trophy_name.lower()), None)
    if not item:
        known = ", ".join(i.get("name", "") for i in cfg.get("items", []))
        await message.answer(f"Трофей «{esc(trophy_name)}» не найден. Доступные: {esc(known)}")
        return
    from ton_core import Address
    try:
        recipient = Address(recipient_value)
    except Exception:
        await message.answer("Адрес не распознан как валидный TON-адрес.")
        return
    network = str(cfg.get("network", "testnet"))
    op_id = uuid.uuid4().hex[:8]
    pending_ton[op_id] = {"op": "mint", "item": item, "recipient": recipient_value,
                          "user_id": message.from_user.id}
    warn = "\n\n⚠ <b>Это MAINNET — потратится реальный TON.</b>" if network == "mainnet" else ""
    await message.answer(
        f"Подтверди минт:\n"
        f"• Трофей: <b>{esc(item.get('name', ''))}</b>\n"
        f"• Кому: <code>{esc(recipient_value)}</code>\n"
        f"• Сеть: <b>{esc(network)}</b>\n"
        f"• Газ: ~0,03 TON{warn}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Подтверждаю", callback_data=f"tonok:{op_id}"), InlineKeyboardButton(text="❌ Отмена", callback_data=f"toncancel:{op_id}")]]),
    )


@dp.callback_query(F.data.startswith("tonok:"))
async def on_ton_confirm(call: CallbackQuery):
    op_id = call.data.split(":")[1]
    op = pending_ton.pop(op_id, None)
    if not op:
        await call.answer("Операция не найдена (устарела).", show_alert=True)
        return
    if call.from_user.id != op.get("user_id"):
        await call.answer("Подтвердить может только инициатор.", show_alert=True)
        return
    await call.answer("Выполняю...")
    if op["op"] == "deploy":
        try:
            address, tx, err = await ton_deploy()
        except Exception as e:
            await call.message.answer(f"❌ Деплой не удался: {type(e).__name__} — {esc(str(e)[:200])}")
            return
        if err:
            await call.message.answer(f"❌ {esc(err)}")
            return
        await call.message.answer(
            f"🏛 Коллекция деплоится!\nАдрес: <code>{esc(address)}</code>\nTx: <code>{esc(tx)}</code>\n\n"
            "Теперь минтуй трофеи: /ton_mint &lt;Трофей&gt; &lt;адрес&gt;"
        )
    else:
        from ton_core import Address
        try:
            item_address, tx, err = await ton_mint_trophy(op["item"], Address(op["recipient"]))
        except Exception as e:
            await call.message.answer(f"❌ Минт не удался: {type(e).__name__} — {esc(str(e)[:200])}")
            return
        if err:
            await call.message.answer(f"❌ {esc(err)}")
            return
        await call.message.answer(
            f"🎁 Трофей «<b>{esc(op['item'].get('name', ''))}</b>» минтится!\n"
            f"NFT: <code>{esc(item_address)}</code>\nTx: <code>{esc(tx)}</code>"
        )


@dp.callback_query(F.data.startswith("toncancel:"))
async def on_ton_cancel(call: CallbackQuery):
    op_id = call.data.split(":")[1]
    pending_ton.pop(op_id, None)
    await call.answer("Отменено.")
    await call.message.edit_reply_markup(reply_markup=None)


@dp.message(Command("gifts"))
async def cmd_gifts(message: Message):
    if not is_owner(message.from_user.id):
        await message.answer("Команда только для владельца бота.")
        return
    balance = await bot(GetMyStarBalance())
    catalog = await bot(GetAvailableGifts())
    lines = [f"⭐ Баланс бота: {balance.amount} Stars.", ""]
    for g in catalog.gifts[:40]:
        upgrade = f", апгрейд +{g.upgrade_star_count}★" if g.upgrade_star_count else ""
        lines.append(f"• id: <code>{g.id}</code> — {g.star_count}★{upgrade}")
    if len(catalog.gifts) > 40:
        lines.append(f"… всего гифтов: {len(catalog.gifts)}, показаны первые 40")
    lines += ["",
              "Впиши id в gifts_config.json: gift_id (за партию) и week_gift_id (лучший недели),",
              "затем gifts_enabled: true. Пополнить звёзды: /topup"]
    await message.answer("\n".join(lines))


@dp.message(Command("topup"))
async def cmd_topup(message: Message):
    if not is_owner(message.from_user.id):
        await message.answer("Команда только для владельца бота.")
        return
    amount = int(CFG.get("topup_stars", 100))
    await message.answer_invoice(
        title="Пополнение звёзд бота",
        description=f"{amount} Stars на баланс бота — пойдут на награды",
        payload=f"topup:{amount}",
        currency="XTR",
        prices=[LabeledPrice(label="Stars", amount=amount)],
    )


@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    await query.answer(ok=query.invoice_payload.startswith("topup:"))


@dp.message()
async def fallback(message: Message):
    await message.answer("Я бот наград. Команды: /me, /win, /week_top, /reward_week, /trophies, /ton_status, /ton_deploy, /ton_mint, /gifts, /topup.")


async def main():
    global bot
    if BOT_TOKEN.startswith("PASTE_"):
        raise SystemExit("Вставь токен бота в BOT_TOKEN.")
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
