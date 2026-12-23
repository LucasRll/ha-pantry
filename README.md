# <img src="pantry/icon.png" alt="" width="40" align="center"> Pantry for Home Assistant

[![CI](https://github.com/LucasRll/ha-pantry/actions/workflows/ci.yml/badge.svg)](https://github.com/LucasRll/ha-pantry/actions/workflows/ci.yml)

A Home Assistant app that keeps track of groceries and household items. Scan a product when you put it away, scan it again when it is used up. Whatever runs out lands on your Bring! list and from there in your Picnic cart.

> [!NOTE]
> This app is 100% AI-generated. Claude (Anthropic) wrote the code and the documentation. A human defined the requirements.

> [!IMPORTANT]
> The user interface, the in-app documentation and the built-in article list are in **German**.

## Features

- **Continuous barcode scanner** for putting away and using up products
- **Works without https too:** the live camera needs a secure connection, otherwise the app reads the barcode from a photo
- **Uniform article names:** brand, size and marketing words are dropped, varieties stay separate (smoked tofu and silken tofu are two articles). Every confirmed name is remembered
- **Photo recognition** for fruit and vegetables, running locally. It learns from every photo you confirm, and Claude can optionally help with unclear ones
- **Manual entry** with suggestions, including whole lists such as `2x Penne, Spinat`
- **Counts packages**; after a scan set the number with plus and minus
- **Traffic light** for loose fruit and vegetables: there, running out, gone
- **Automatic categories** from the name, from Open Food Facts and optionally from Claude
- **Minimum stock** with a default and a value per article, and a view of everything that is missing
- **Bring! list:** missing articles are added automatically and checked off when you put them away
- **Picnic cart:** send the Bring! list with one tap, with selection, quantities, search terms, progress and history. The exact product bought last is used if Picnic knows its barcode
- **Cooking:** vegan recipe ideas from what is in the pantry, researched by Claude, plus your own recipes from Tandoor 2.x. Missing ingredients go to Bring! with one tap, and used-up ones are booked after cooking
- **History with undo**, renaming and merging articles
- Warning when Open Food Facts marks a new product as not vegan

## Roadmap

1. Pantry (done)
2. Shopping: Bring! list and Picnic cart, replacing [ha-picnic-bring-sync](https://github.com/LucasRll/ha-picnic-bring-sync) (done)
3. Cooking: recipe ideas from the pantry, replacing [ha-ai-kochassistent](https://github.com/LucasRll/ha-ai-kochassistent) (done)
4. Photo recognition for fruit and vegetables, running locally (done)
5. Taking over a delivery in one step

## Installation

1. In Home Assistant, go to **Settings → Apps → App store → ⋮ → Repositories** and add `https://github.com/LucasRll/ha-pantry`.
2. Install **Vorrat** and start it.
3. Turn on **Show in sidebar**.

Home Assistant OS or Supervised is required. For shopping, set up the [Bring!](https://www.home-assistant.io/integrations/bring/) and optionally the [Picnic](https://www.home-assistant.io/integrations/picnic/) integration, then choose the lists in the settings of the app (icon at the top right).

## Configuration

| Option | Default | Description |
|---|---|---|
| `min_stock` | `1` | An article is missing when fewer packages are left. Can be changed per article |
| `claude_api_key` | – | Optional. For recipe ideas, and for article names and photos when the local recognition is unsure |
| `claude_model` | `claude-haiku-5-5` | Model for name suggestions and unclear photos |
| `photo_claude` | `true` | Send unclear photos to Claude. Only has an effect with an API key |
| `max_quantity` | `10` | Maximum quantity per item sent to Picnic |
| `notification` | `false` | Create a Home Assistant notification after each transfer |
| `notify_service` | – | Optional additional notify service |
| `recipe_model` | `claude-sonnet-5-6` | Model for recipe ideas and full recipes |
| `suggestion_count` | `4` | 3–5 dishes per request |
| `max_web_searches` | `3` | Limits cost and waiting time |
| `recipe_web_search` | `false` | Read the source again for the full recipe |
| `pantry_basics` | Salt, pepper, oil … | Always counts as available when cooking |
| `tandoor_url`, `tandoor_token` | – | Tandoor 2.x address and API token (scope "read write") |
| `tandoor_keyword` | `KI-Vorschlag` | Added to recipes saved from the app |

## How Picnic is used

The app talks to Home Assistant only and needs no Bring! or Picnic credentials. It fills the cart but never places an order.

Picnic drops idle connections, and the Home Assistant integration then fails once and shows the cart as unavailable until its next refresh. The app therefore refreshes the cart before a transfer and reloads the integration only if that does not help. If a request ends in an unclear state, it is reported and not repeated, so nothing is added twice.

## Data and privacy

- Everything is stored in a SQLite database in `/data` and is part of Home Assistant backups. The app stops briefly during a backup.
- Barcodes are decoded in the browser, those pictures never leave the device.
- Photos of articles are recognised on your Home Assistant machine and not stored, only a numeric fingerprint is. They are sent to the Claude API only with an API key and `photo_claude` turned on, when the local result is unsure or you ask for it.
- Shopping lists and carts are only accessed through your Home Assistant integrations.
- For an unknown barcode, only its number is sent to [Open Food Facts](https://world.openfoodfacts.org). Known barcodes are looked up there once more if their article has no category.
- With an API key, the product data and your article names are sent to the Claude API when a name is uncertain, and the names of articles for which no category was found. Recipe ideas send the names of the food in stock and your wishes.
- The usage statistics that ONNX Runtime sends to Microsoft by default are turned off.
- The app is only reachable through Home Assistant Ingress and runs with its own AppArmor profile.

## Photo recognition

A frozen EfficientNet-Lite2 with a small classifier on top recognises 46 kinds of fruit and vegetables and tells packaged goods apart. It runs with ONNX Runtime on the CPU.

| Measured on photos not used for training | First suggestion right | Among the three suggestions |
|---|---|---|
| 1,704 phone photos from real shops | 89 % | 97 % |
| 50 studio photos | 62 % | 78 % |

Six of the 46 kinds (such as broccoli and strawberries) come from the original ImageNet classifier and are not part of these numbers. Kinds the model has never seen are often mistaken for similar ones, until you have confirmed a few photos of them. That is why nothing is booked without a confirmation.

`tools/train_produce.py` creates the model. It uses weights by [ML Illustrated](https://github.com/ml-illustrated/efficientnet_lite2_pytorch_model) (Apache 2.0) and the [GroceryStoreDataset](https://github.com/marcusklasson/GroceryStoreDataset) by Marcus Klasson (MIT). The licenses are in `pantry/app/model`.

## Development

Apart from the photo recognition, the app uses only the Python standard library. The barcode decoder [zxing-wasm](https://github.com/Sec-ant/zxing-wasm) (MIT) is bundled unmodified.

```bash
# Run locally on http://localhost:8099
pip install -r pantry/requirements.txt
cd pantry/app && DATA_DIR=/tmp/pantry python3 server.py

# Lint, types and tests
pip install -r requirements-dev.txt
ruff check . && mypy pantry/app && pytest
npx eslint@9 pantry/app/static
```

| File | Purpose |
|---|---|
| `server.py` | HTTP server and JSON API |
| `store.py` | SQLite database: articles, spellings, products, bookings |
| `names.py`, `catalog.py` | Local rules and article list for uniform names |
| `sorting.py` | Finds categories for new articles |
| `shopping.py`, `quantity.py` | Bring! list and transfer to Picnic |
| `ha.py` | Home Assistant REST API |
| `kitchen.py`, `cook.py` | Recipe ideas and recipes, prompts |
| `tandoor.py` | Tandoor 2.x API |
| `openfoodfacts.py` | Product lookup by barcode |
| `vision.py`, `model/` | Local photo recognition |
| `claude.py` | Claude Messages API |
| `static/` | User interface and barcode scanner |

## License

MIT, see [LICENSE](LICENSE).
