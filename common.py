"""Общие утилиты для скриптов минта NFT на TON."""
import json
import os
from pathlib import Path

from ton_core import NetworkGlobalID
from tonutils.clients import ToncenterClient

ROOT = Path(__file__).resolve().parent


def load_config(name: str = "config.json") -> dict:
    with open(ROOT / name, encoding="utf-8") as f:
        return json.load(f)


def get_network(cfg: dict) -> int:
    net = str(cfg.get("network", "testnet")).lower()
    if net == "mainnet":
        return NetworkGlobalID.MAINNET
    if net == "tetra":
        return NetworkGlobalID.TETRA
    return NetworkGlobalID.TESTNET


def get_client(cfg: dict) -> ToncenterClient:
    return ToncenterClient(network=get_network(cfg))


def save_deployed_address(config_name: str, address: str, tx_hash: str = "") -> None:
    path = ROOT / "deployed_collection.json"
    store = {}
    if path.exists():
        store = json.loads(path.read_text(encoding="utf-8"))
    store[config_name] = {"address": address, "tx": tx_hash}
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


def get_deployed_address(config_name: str) -> str | None:
    path = ROOT / "deployed_collection.json"
    if not path.exists():
        return None
    store = json.loads(path.read_text(encoding="utf-8"))
    entry = store.get(config_name)
    if isinstance(entry, dict):
        return entry.get("address")
    return None


async def get_wallet(client):
    """Кошелёк из сид-фразы. Фразу НИКОГДА не кладём в config.json и не отправляем куда-либо."""
    mnemonic = os.environ.get("MNEMONIC", "").strip()
    if not mnemonic:
        secret = ROOT / "mnemonic.txt"
        if secret.exists():
            mnemonic = secret.read_text(encoding="utf-8").strip()
    if not mnemonic:
        raise SystemExit(
            "\nСид-фраза не найдена. Два способа её указать:\n"
            '  1) export MNEMONIC="слово1 слово2 ... слово24"   (Linux/macOS)\n'
            "  2) записать фразу в файл mnemonic.txt рядом со скриптами\n"
            "\nВажно: держите фразу только у себя, не коммитьте её и не пересылайте никому,\n"
            "включая AI-ассистентов."
        )
    from tonutils.contracts import WalletV4R2
    wallet, _, _, _ = WalletV4R2.from_mnemonic(client, mnemonic)
    return wallet
