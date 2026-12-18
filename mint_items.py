"""Батч-минт NFT из конфига коллекции.

Запуск:
  python mint_items.py                  # основная коллекция (config.json)
  python mint_items.py config_mafia.json   # трофеи мафии

Перед запуском:
  1) деплой коллекции должен быть выполнен (deploy_collection.py) —
     адрес подхватится из deployed_collection.json;
  2) recipient у каждого item — адрес получателя NFT (пусто = владелец кошелька).

Минтовать может только владелец коллекции (кошелёк из сид-фразы).
"""
import asyncio
import sys

from ton_core import (
    Address,
    NFTCollectionBatchMintItemBody,
    NFTItemStandardMintRef,
    OffchainItemContent,
    to_nano,
)
from tonutils.contracts import NFTCollectionStandard, NFTItemStandard

from common import get_client, get_wallet, get_deployed_address, load_config


async def main() -> None:
    config_name = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    cfg = load_config(config_name)

    collection_value = str(cfg.get("collection_address", "") or "")
    if not (collection_value.startswith("UQ") or collection_value.startswith("EQ")
            or collection_value.startswith("0:")):
        deployed = get_deployed_address(config_name)
        if deployed:
            collection_value = deployed
        else:
            raise SystemExit("Адрес коллекции не найден: заполни collection_address "
                             "или сначала запусти deploy_collection.py")
    collection_address = Address(collection_value)

    client = get_client(cfg)
    await client.connect()
    wallet = await get_wallet(client)

    nft_item_code = NFTItemStandard.get_default_code()

    items_refs = []
    for item in cfg.get("items", []):
        recipient_value = item.get("recipient", "").strip()
        owner = Address(recipient_value) if (
            recipient_value.startswith("UQ") or recipient_value.startswith("EQ")
            or recipient_value.startswith("0:")
        ) else wallet.address
        items_refs.append(
            NFTItemStandardMintRef(
                owner_address=owner,
                content=OffchainItemContent(suffix_uri=f"{item['index']}.json"),
            ).serialize()
        )

    if not items_refs:
        raise SystemExit("Нет items для минта: запусти generate_metadata.py")

    count = len(items_refs)
    from_index = min(i["index"] for i in cfg["items"])

    body = NFTCollectionBatchMintItemBody(
        items_refs=items_refs,
        from_index=from_index,
        forward_amount=to_nano(0.01),
    )

    msg = await wallet.transfer(
        destination=collection_address,
        amount=to_nano(0.025) * count,
        body=body.serialize(),
    )

    print(f"[{config_name}] Минтим {count} шт., индексы {from_index}–{from_index + count - 1}")
    print(f"Транзакция: {msg.normalized_hash}")
    for idx in range(from_index, from_index + count):
        item_address = NFTCollectionStandard.calculate_nft_item_address(
            index=idx,
            nft_item_code=nft_item_code,
            collection_address=collection_address,
        )
        print(f"  NFT #{idx}: {item_address.to_str()}")

    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
