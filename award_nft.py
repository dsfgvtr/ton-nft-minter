"""Награждение участников мафии трофеями NFT.

Трофеи = NFT из коллекции config_mafia.json. Деплой коллекции трофеев:
  python deploy_collection.py config_mafia.json
Метаданные трофеев (12 шт.):
  python generate_metadata.py config_mafia.json

Формат наград — файл awards.json рядом со скриптами:
[
  {"trophy": "Дон", "address": "UQ...", "nick": "Пётр"},
  {"trophy": "Победитель города", "address": "UQ...", "nick": "Мария"}
]

Запуск:
  export MNEMONIC="фраза владельца коллекции трофеев"
  python award_nft.py

Скрипт:
  1) сверяет названия трофеев с config_mafia.json;
  2) батч-минтит по одному трофею на каждый адрес (индексы — свободные,
     начиная с числа уже вручаённых: лог в awards_log.json);
  3) обрабатывает только валидные адреса, остальное — в лог ошибок.

Награждать может только владелец коллекции трофеев.
"""
import asyncio
import json
import sys
from pathlib import Path

from ton_core import (
    Address,
    NFTCollectionBatchMintItemBody,
    NFTItemStandardMintRef,
    OffchainItemContent,
    to_nano,
)
from tonutils.contracts import NFTCollectionStandard, NFTItemStandard

from common import get_client, get_deployed_address, get_wallet, load_config, ROOT


def parse_address(value: str) -> Address | None:
    raw = (value or "").strip()
    if not (raw.startswith("UQ") or raw.startswith("EQ") or raw.startswith("0:")):
        return None
    try:
        return Address(raw)
    except Exception:
        return None


async def main() -> None:
    config_name = sys.argv[1] if len(sys.argv) > 1 else "config_mafia.json"
    cfg = load_config(config_name)
    trophies = {t["name"]: t for t in cfg.get("trophies", [])}

    awards_path = ROOT / "awards.json"
    if not awards_path.exists():
        raise SystemExit(
            "Нет файла awards.json. Формат:\n"
            '[{"trophy": "Дон", "address": "UQ...", "nick": "Пётр"}]'
        )
    awards = json.loads(awards_path.read_text(encoding="utf-8"))

    log_path = ROOT / "awards_log.json"
    log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {}
    used_indexes = {int(v["index"]) for v in log.values()}
    next_index = max(used_indexes, default=-1) + 1

    pending = []
    skipped = []
    for award in awards:
        trophy_name = award.get("trophy", "")
        if trophy_name not in trophies:
            skipped.append({**award, "reason": f"неизвестный трофей «{trophy_name}»"})
            continue
        address = parse_address(award.get("address", ""))
        if address is None:
            skipped.append({**award, "reason": "невалидный TON-адрес"})
            continue
        pending.append((next_index, trophy_name, address, award.get("nick", "")))
        next_index += 1

    if skipped:
        for s in skipped:
            print(f"⚠ Пропущен: {s.get('nick') or s.get('address') or '?'} — {s['reason']}")

    if not pending:
        print("Нечего вручать: все награды обработаны или список пуст.")
        return

    deployed = str(cfg.get("collection_address", "") or "") or get_deployed_address(config_name)
    if not deployed:
        raise SystemExit("Адрес коллекции трофеев не найден: запусти "
                         "python deploy_collection.py config_mafia.json")
    collection_address = Address(deployed)

    client = get_client(cfg)
    await client.connect()
    wallet = await get_wallet(client)

    refs = []
    for idx, trophy_name, address, nick in pending:
        refs.append(NFTItemStandardMintRef(
            owner_address=address,
            content=OffchainItemContent(suffix_uri=f"{idx}.json"),
        ).serialize())

    body = NFTCollectionBatchMintItemBody(
        items_refs=refs,
        from_index=pending[0][0],
        forward_amount=to_nano(0.01),
    )
    msg = await wallet.transfer(
        destination=collection_address,
        amount=to_nano(0.025) * len(refs),
        body=body.serialize(),
    )

    nft_item_code = NFTItemStandard.get_default_code()
    for idx, trophy_name, address, nick in pending:
        item_address = NFTCollectionStandard.calculate_nft_item_address(
            index=idx, nft_item_code=nft_item_code,
            collection_address=collection_address,
        )
        log[str(idx)] = {"trophy": trophy_name, "nick": nick,
                         "address": address.to_str(), "nft": item_address.to_str()}
        print(f"🏅 {trophy_name} → {nick or ''} {address.to_str()}")
        print(f"   NFT: {item_address.to_str()}")
    print(f"Транзакция: {msg.normalized_hash}")

    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    awards_path.write_text(json.dumps(skipped, ensure_ascii=False, indent=2), encoding="utf-8")

    try:
        await client.close()
    except Exception:
        pass


if __name__ == "__main__":
    asyncio.run(main())
