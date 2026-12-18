# NFT на TON: «ВкусныйTON» + «Трофеи Мафии»

Два набора в одном проекте:

| | Коллекция 1: ВкусныйTON | Коллекция 2: Трофеи Мафии |
|---|---|---|
| Конфиг | `config.json` | `config_mafia.json` |
| Список | 54 блюда (`dishes`) | 15 трофеев (`trophies`) |
| Метаданные | `generate_metadata.py` → `metadata/` | `generate_metadata.py config_mafia.json` → `metadata_mafia/` |
| Назначение | продавать (Stars/Getgems) | дарить победителям партий |

Стандарты: TEP-62 (NFT) + TEP-64 (метаданные), библиотека tonutils.
Все скрипты принимают имя конфига первым аргументом; без аргумента — `config.json`.

## Состав

- `config.json`, `config_mafia.json` — настройки обеих коллекций
- `common.py` — общий код (кошелёк, сеть, реестр деплоев)
- `generate_metadata.py` — метаданные (TEP-64) + картинки-заглушки
- `deploy_collection.py` — деплой коллекции
- `mint_items.py` — батч-минт из конфига
- `transfer_nft.py` — дарение/перевод NFT
- `award_nft.py` — вручение трофеев мафии по списку `awards.json`
- `shop_bot.py` — бот-витрина: каталог с карточками NFT (фото + описание),
  оплата в Stars → передача NFT покупателю; в sales.json пишется разбивка
  выручки (оценка комиссии Telegram при выводе, роялти автору, итог владельцу).
- `bots/reward_bot.py` — бот наград: реестр игроков, победы живых партий,
  топ недели, гифты за Stars (с NFT-апгрейдом), витрина трофеев `/trophies`,
  деплой и минт трофеев прямо из бота (`/ton_status`, `/ton_deploy`, `/ton_mint`).
- `bots/gifts_config.json` — настройки награждения (gift_id, week_gift_id, owner_id).
- `sales.json` — реестр продаж (создаётся автоматически)

## Установка

```
pip install -r requirements.txt
pip install aiogram   # для shop_bot.py и reward_bot.py
```

## Быстрый порядок запуска

### 1. Заполни конфиги
- `network`: `"testnet"` — пока тестируешь! Тестовые TON: @testgiver_ton_bot.
- `owner_address`, `royalty_address` — твой адрес `UQ...`.
- ВкусныйTON: правь `dishes` и `prices_stars` (10/25/100 ★ по умолчанию).
- Трофеи Мафии: список трофеев уже набран (роли + звания), добавляй свои.

### 2. Метаданные
```
python generate_metadata.py
python generate_metadata.py config_mafia.json
```
Создаст `metadata/` и `metadata_mafia/`. Заглушки `images/*.png` замени
своими картинками (или попроси Алису нагенерить арты).

### 3. Хостинг
Выложи обе папки на публичный URL (GitHub Pages / IPFS), впиши адреса
в конфиги: `collection_uri`, `items_prefix_uri`, `images_base_uri`.

### 4. Деплой
```
export MNEMONIC="слово1 ... слово24"    # или файл mnemonic.txt
python deploy_collection.py
python deploy_collection.py config_mafia.json
```
Адреса сохранятся в `deployed_collection.json` — минт-скрипты подхватят сами.

### 5. Минт и продажа (ВкусныйTON)
**Бот-витрина за Stars:**
```
export BOT_TOKEN="токен из @BotFather"
python shop_bot.py
```
Каталог 54 блюда, покупка инвойсом в Stars, после оплаты бот спрашивает
TON-адрес покупателя и передаёт NFT. Звёзды остаются на балансе бота.

**За TON:** выкладывай коллекцию на Getgems — там покупатели платят TON,
роялти (5% по умолчанию) и комиссия площадки считаются автоматически.
Прямая продажа за TON из бота потребовала бы отдельного sale-контракта.

### 6. Трофеи мафии: вручение победителям
```
# awards.json:
[{"trophy": "Дон", "address": "UQ...", "nick": "Пётр"}]

python award_nft.py
```
Батч-минтит трофеи сразу на адреса победителей. Дважды один и тот же трофей
не выдаётся — индексы продолжаются автоматически (лог: `awards_log.json`).

Tон-адреса участников: человек присылает адрес в чат (или из Telegram Wallet:
Настройки → Кошельки → показать адрес). NFT появится в его кошельке
(Telegram Wallet / Tonkeeper) и на tonviewer.org.

> Кастомные NFT на TON видны в кошельке и маркетплейсах, но НЕ в блоке
> «Подарки» профиля Telegram — там только официальные гифты Telegram.
> Если хочется «подарков в профиле», их можно дарить из бота-ведущего
> за Stars (Gift API) — Алиса может встроить в ведущего мафии.

### 7. Дарение вручную
```
python transfer_nft.py <адрес_NFT> <адрес_нового_владельца>
```

## Безопасность

- Сид-фраза = полный доступ к кошельку. Только локально:
  `export MNEMONIC="..."` или файл `mnemonic.txt`. Никому не пересылай, не коммить.
- Тестируй всё на testnet: деплой → минт → покупку → награждение.
- NFT — не инвестиция с гарантией: цены могут падать до нуля.
