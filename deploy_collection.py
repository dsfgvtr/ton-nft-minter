"""Деплой NFT-коллекции (стандарт TEP-62) на TON.

Запуск:
  python deploy_collection.py                  # основная коллекция (config.json)
  python deploy_collection.py config_mafia.json   # трофеи мафии

Перед запуском:
  1) заполни config (имя, адреса owner/royalty, префиксы URI);
  2) выложи метаданные в интернет (generate_metadata.py);
  3) укажи сид-фразу через export MNEMONIC="..." (или файл mnemonic.txt);
  4) проверь, что в config стоит network: "testnet", пока тестируешь.

На тестнете нужны тестовые TON: телеграм-бот @testgiver_ton_bot раздаёт их бесплатно.
"""
import asyncio
import sys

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

from common import get_client, get_wallet, load_config, save_deployed_address


async def main() -> None:
    config_name = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    cfg = load_config(config_name)

    client = get_client(cfg)
    await client.connect()

    wallet = await get_wallet(client)
    owner = wallet.address  # владелец коллекции — кошелёк из сид-фразы

    royalty_value = str(cfg["royalty_address"])
    if royalty_value.startswith("UQ") or royalty_value.startswith("EQ") or royalty_value.startswith("0:"):
        royalty_addr = Address(royalty_value)
    else:
        royalty_addr = owner

    royalty_params = RoyaltyParams(
        royalty=int(cfg["royalty_numerator"]),
        denominator=int(cfg["royalty_denominator"]),
        address=royalty_addr,
    )

    content = NFTCollectionContent(
        content=OffchainContent(uri=cfg["collection_uri"]),
        common_content=OffchainCommonContent(prefix_uri=cfg["items_prefix_uri"]),
    )

    nft_collection_data = NFTCollectionData(
        owner_address=owner,
        content=content,
        royalty_params=royalty_params,
        nft_item_code=NFTItemStandard.get_default_code(),
    )

    nft_collection = NFTCollectionStandard.from_data(
        client=client,
        data=nft_collection_data.serialize(),
    )

    msg = await wallet.transfer(
        destination=nft_collection.address,
        amount=to_nano(0.05),
        state_init=nft_collection.state_init,
    )

    address_str = nft_collection.address.to_str()
    save_deployed_address(config_name, address_str, msg.normalized_hash)

    print(f"[{config_name}] Коллекция деплоится по адресу: {address_str}")
    print(f"Транзакция: {msg.normalized_hash}")
    print("Адрес сохранён в deployed_collection.json — mint_items.py подхватит его сам.")

    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
