# Cookbook

A self-hosted recipe library with a shopping list, unit converter, printing, and optional
AI translation. Flask + SQLite, packaged as a small Docker image. No accounts or external
services are required for the core app.

## Features

- **Recipe library** grouped by category, with favourites and category filters.
- **Instant search** across titles, ingredients, method and category; accent- and
  case-insensitive (`creme` finds `Crème`).
- **Recipe view** with parsed ingredient amounts, method, notes and source link, plus
  portion scaling (fractions shown as `1½`, `2¼`).
- **Ingredient sections** — add headings like “Sauce” or “Meatballs” with **+ Add section**.
  They render as small headings and group the ingredients below them. Reorder rows by
  dragging the grip or with the ↑/↓ buttons.
- **Standard ingredient catalogue** — common ingredients and units with aliases and
  plurals; imported lines are matched automatically. Editable at `/ingredients`.
- **Czech inflection** — ingredient lines are declined by quantity for Czech recipes
  (`1 stroužek`, `3 stroužky`, `5 stroužků`); English recipes are left unchanged.
- **Add to shopping list** — merges equivalent ingredients across recipes and sums
  compatible units (`500 g` + `1 kg`); incompatible ones stay on the same line.
- **Shopping list** — tick items off, keep checked items, clear, add free-text items;
  understands fractions and decimals.
- **Unit converter** — metric-first conversions both ways, with per-ingredient densities
  for weight↔volume. Also inline on each recipe page.
- **Import from URL** — reads schema.org Recipe JSON-LD (with a microdata fallback),
  blocks private/loopback addresses, and can detect ingredient sections from grouped
  lists, line cues, or embedded category metadata. Toggle with **Detect ingredient
  sections** (on by default).
- **Print** — clean single-sheet layout scaled to the chosen portions and translation.
- **Export** everything as JSON at `/export.json`.
- **Optional AI translation** — translate a recipe and switch between the original and
  translations. Bring your own AI backend (see below); disabled when unconfigured.

## Quick start

```bash
git clone https://github.com/keller2m/cookbook.git
cd cookbook
cp .env.example .env
# edit .env and set SECRET_KEY (openssl rand -hex 32)
docker compose up -d --build
```

Open <http://localhost:8091> (or the `PORT` you set). The database is created on first
start under `./data`.

### Behind a reverse proxy

The app serves plain HTTP on port 8000 inside the container. Put it behind Caddy, Nginx,
Traefik or similar if you want a hostname and TLS.

## Configuration

Everything is environment variables (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | `change-me-please` | Flask session secret — set a random value. |
| `DB_PATH` | `/data/recipes.db` | SQLite path inside the container. |
| `DATA_DIR` | `./data` | Host directory mounted at `/data`. |
| `PORT` | `8091` | Host port mapped to the container's 8000. |
| `PUID` / `PGID` | `1000` | UID/GID the container runs as; set to own `./data`. |
| `TZ` | `UTC` | Container timezone. |

## Optional AI translation (bring your own)

Translation is the only feature that talks to an external service, and it is **off by
default**. Point it at an **OpenCode server you run yourself**:

```env
OPENCODE_URL=http://127.0.0.1:4096
OPENCODE_TOKEN=your-server-password
OPENCODE_MODEL=provider/model-id
OPENCODE_PROVIDER=provider
```

Without `OPENCODE_URL`, the app works fully; the recipe page simply shows that
translation is not configured. Model selection favours free/cheap models by default —
adjust `AI_CHEAP_INPUT_MAX`, `AI_CHEAP_OUTPUT_MAX` and `AI_USAGE_GUARD_PERCENT` if your
server differs. `OPENCODE_TIMEOUT` (seconds) bounds a translation request.

## Data & backup

Everything lives in the SQLite database at `/data/recipes.db` (host `./data/recipes.db`).
Back up that file and your `.env`. No external services or accounts are needed for the
core app.

## Development

The app is a single Flask module plus templates and static assets:

```text
app/
  app.py          routes, schema, ingredient parsing, importer, translation
  templates/      index, recipe, edit, print, shopping, import, convert, ingredients
  static/         style.css, search.js, recipe.js, editor.js
```

Run locally:

```bash
cd app
pip install -r requirements.txt
DB_PATH=./recipes.db SECRET_KEY=dev flask --app app run
```

## License

MIT — see [LICENSE](LICENSE).
