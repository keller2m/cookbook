# Cookbook

A self-hosted recipe library with a shopping list, unit converter, printing, and optional
AI translation. Flask + SQLite, packaged as a small Docker image. No accounts or external
services are required for the core app.

## Features

- **Recipe library** with favourites and category filters — a recipe can have several
  categories (e.g. Dessert, Czech, Quick) and shows up under each.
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

## Installation

Two ways to run it: **Docker** (recommended) or a **local Python install**.

### Option A — Docker (recommended)

**Prerequisites**

- Docker Engine 24+ with the Compose v2 plugin (`docker compose version`).
- `git`.

**1. Clone the repository**

```bash
git clone https://github.com/keller2m/cookbook.git
cd cookbook
```

**2. Create your environment file**

```bash
cp .env.example .env
```

**3. Generate a secret key and add it to `.env`**

```bash
openssl rand -hex 32
```

Set `SECRET_KEY=` in `.env` to the generated value.

**4. (Recommended) run as your user so `./data` is writable**

```bash
id -u   # use as PUID
id -g   # use as PGID
```

Set `PUID=` and `PGID=` in `.env` (they default to `1000`). Optionally change `PORT`
(default `8091`).

**5. (Optional) enable AI translation**

Only needed if you want the translate button. Point it at an OpenCode server you run
yourself — see [Optional AI translation](#optional-ai-translation-bring-your-own). Leave
these unset to skip translation.

**6. Build and start**

```bash
docker compose up -d --build
```

**7. Open the app**

Visit <http://localhost:8091> (or the `PORT` you set).

**8. Data and logs**

- Database: `./data/recipes.db` on the host (created on first start).
- Logs: `docker compose logs -f`.

**Updating**

```bash
git pull
docker compose up -d --build
```

**Stop / remove**

```bash
docker compose down
```

Your data is kept: the database is a bind mount in `./data`, not an anonymous volume.

**Backup**

Copy `./data/recipes.db` (and your `.env`) somewhere safe.

### Option B — Local install (no Docker)

**Prerequisites:** Python 3.10+ (3.12 recommended) and `git`.

**1. Clone the repository and enter the app directory**

```bash
git clone https://github.com/keller2m/cookbook.git
cd cookbook/app
```

**2. Create and activate a virtual environment**

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
```

**3. Install dependencies**

```bash
pip install -r requirements.txt
```

**4. Configure environment variables**

```bash
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export DB_PATH="$PWD/recipes.db"
# Optional AI translation:
# export OPENCODE_URL=http://127.0.0.1:4096
# export OPENCODE_TOKEN=your-server-password
# export OPENCODE_MODEL=provider/model-id
# export OPENCODE_PROVIDER=provider
```

On Windows PowerShell:

```powershell
$env:SECRET_KEY = "change-me"
$env:DB_PATH = "$PWD\recipes.db"
```

**5. Run the app**

Development server:

```bash
flask --app app run --host 0.0.0.0 --port 8000
```

Or a production-style server (gunicorn is installed with the requirements):

```bash
gunicorn -b 0.0.0.0:8000 app:app
```

**6. Open the app**

Visit <http://127.0.0.1:8000>.

The SQLite database is created at `DB_PATH` (here `./recipes.db`) on first start. For
anything beyond local use, put it behind a reverse proxy and run it with gunicorn or
another WSGI server.

### Behind a reverse proxy

Both installs serve plain HTTP (port 8000 inside the container, or the gunicorn port
locally). Put it behind Caddy, Nginx, Traefik or similar for a hostname and HTTPS.

## Configuration

Everything is environment variables. With Docker they come from `.env`; with a local
install, export them in your shell.

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | `change-me-please` | Flask session secret — set a random value. |
| `DB_PATH` | `/data/recipes.db` | SQLite path (Docker uses `/data`; local installs set their own). |
| `DATA_DIR` | `./data` | Docker only: host directory mounted at `/data`. |
| `PORT` | `8091` | Docker only: host port mapped to the container's 8000. |
| `PUID` / `PGID` | `1000` | Docker only: UID/GID the container runs as; set to own `./data`. |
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

Everything lives in the SQLite database (`/data/recipes.db` in Docker, or `DB_PATH`
locally). Back up that file and your `.env`/environment. No external services or accounts
are needed for the core app.

## Development

The app is a single Flask module plus templates and static assets:

```text
app/
  app.py          routes, schema, ingredient parsing, importer, translation
  templates/      index, recipe, edit, print, shopping, import, convert, ingredients
  static/         style.css, search.js, recipe.js, editor.js
```

Run locally from `app/` as described in [Option B](#option-b--local-install-no-docker).

## License

[Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)](LICENSE) —
free to use, share and adapt for **noncommercial** purposes with attribution, and
adaptations must be shared under the same license. Commercial use requires separate
permission from the author.
See [LICENSE](LICENSE) or <https://creativecommons.org/licenses/by-nc-sa/4.0/>.
