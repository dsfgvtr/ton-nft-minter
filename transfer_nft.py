"""Перевод (подарок) NFT другому человеку.

Запуск:
  python transfer_nft.py <адрес_NFT> <адрес_нового_владельца>

Пример:
  python transfer_nft.py EQD... NFTITEM UQAbC...
Адрес NFT печатается mint_items.py или виден в эксплорере (tonviewer.org).

Переводить NFT может любой его владелец — не только создатель коллекции.
"""
import asyncio
import sys

from ton_core import Address, NFTTransferBody, to_nano

from common import get_client, get_wallet, load_config


async def main() -> None:
    if len(sys.argv) < 3:
        print("Использование: python transfer_nft.py <адрес_NFT> <адрес_нового_владельца>")
        sys.exit(1)

    item_address = Address(sys.argv[1].strip())
    new_owner = Address(sys.argv[2].strip())

    cfg = load_config()
    client = get_client(cfg)
    await client.connect()
    wallet = await get_wallet(client)

    body = NFTTransferBody(
        destination=new_owner,
        response_address=wallet.address,  # куда вернётся сдача
        forward_amount=0,
        forward_payload=None,
    )

    msg = await wallet.transfer(
        destination=item_address,
        amount=to_nano(0.05),
        body=body.serialize(),
    )

    print(f"NFT {item_address.to_str()} передаётся новому владельцу {new_owner.to_str()}")
    print(f"Транзакция: {msg.normalized_hash}")

    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
