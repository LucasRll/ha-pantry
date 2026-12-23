# <img src="pantry/icon.png" alt="" width="40" align="center"> Pantry for Home Assistant

[![CI](https://github.com/LucasRll/ha-pantry/actions/workflows/ci.yml/badge.svg)](https://github.com/LucasRll/ha-pantry/actions/workflows/ci.yml)

A Home Assistant app that keeps track of groceries and household items. Scan a product when you put it away, scan it again when it is used up.

> [!NOTE]
> This app is 100% AI-generated. Claude (Anthropic) wrote the code and the documentation. A human defined the requirements.

> [!IMPORTANT]
> The user interface, the in-app documentation and the built-in article list are in **German**.

## Features

- **Continuous barcode scanner** for putting away and using up products
- **Works without https too:** the live camera needs a secure connection, otherwise the app reads the barcode from a photo
- **Uniform article names:** brand, size and marketing words are dropped, varieties stay separate (smoked tofu and silken tofu are two articles). Every confirmed name is remembered
- **Manual entry** with suggestions, including whole lists such as `2x Penne, Spinat`
- **Counts packages**, or only "there / gone" for loose fruit and vegetables
- **Minimum stock** with a default and a value per article, and a view of everything that is missing
- **History with undo**, renaming and merging articles
- Warning when Open Food Facts marks a new product as not vegan

## Roadmap

1. Pantry (this version)
2. Shopping: Bring! list and Picnic cart, replacing [ha-picnic-bring-sync](https://github.com/LucasRll/ha-picnic-bring-sync)
3. Cooking: recipe ideas from the pantry, replacing [ha-ai-kochassistent](https://github.com/LucasRll/ha-ai-kochassistent)
4. Photo recognition for fruit and vegetables, running locally
5. Taking over a delivery in one step

## Installation

1. In Home Assistant, go to **Settings → Apps → App store → ⋮ → Repositories** and add `https://github.com/LucasRll/ha-pantry`.
2. Install **Vorrat** and start it.
3. Turn on **Show in sidebar**.

Home Assistant OS or Supervised is required.

## Configuration

| Option | Default | Description |
|---|---|---|
| `min_stock` | `1` | An article is missing when fewer packages are left. Can be changed per article |
| `claude_api_key` | – | Optional. Only asked when the local rules find no reliable name for a new barcode |
| `claude_model` | `claude-haiku-5-5` | Model for these name suggestions |

## Data and privacy

- Everything is stored in a SQLite database in `/data` and is part of Home Assistant backups. The app stops briefly during a backup.
- Camera pictures never leave the device. Barcodes are decoded in the browser.
- For an unknown barcode, only its number is sent to [Open Food Facts](https://world.openfoodfacts.org).
- With an API key, the product data and your article names are sent to the Claude API when a name is uncertain.
- The app is only reachable through Home Assistant Ingress and runs with its own AppArmor profile.

## Development

The app uses only the Python standard library. The barcode decoder [zxing-wasm](https://github.com/Sec-ant/zxing-wasm) (MIT) is bundled unmodified.

```bash
# Run locally on http://localhost:8099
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
| `openfoodfacts.py` | Product lookup by barcode |
| `claude.py` | Optional name suggestions |
| `static/` | User interface and barcode scanner |

## License

MIT, see [LICENSE](LICENSE).
