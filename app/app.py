import ipaddress
import json
import os
import re
import socket
import sqlite3
import time
import unicodedata
from base64 import b64encode
from datetime import datetime, timezone
from html import unescape as html_unescape
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from flask import (Flask, Response, abort, flash, g, has_app_context,
                   redirect, render_template, request, url_for)

from czech import (forms_for as czech_forms, ingredient_display,
                   unit_display, unit_forms as czech_unit_forms)

DB_PATH = os.environ.get("DB_PATH", "/data/recipes.db")
SECRET = os.environ.get("SECRET_KEY", "recipes-dev-secret")

# Optional AI translation backend: an OpenCode server you run yourself.
# Leave OPENCODE_URL empty to disable translation entirely.
OPENCODE_URL = os.environ.get("OPENCODE_URL", "").rstrip("/")
OPENCODE_MODEL = os.environ.get("OPENCODE_MODEL", "")
OPENCODE_TOKEN = os.environ.get("OPENCODE_TOKEN", "")
OPENCODE_USER = os.environ.get("OPENCODE_USER", "opencode")
OPENCODE_TIMEOUT = int(os.environ.get("OPENCODE_TIMEOUT", "600"))
OPENCODE_PROVIDER = os.environ.get("OPENCODE_PROVIDER", "opencode-go")
AI_CHEAP_INPUT_MAX = float(os.environ.get("AI_CHEAP_INPUT_MAX", "0.2"))
AI_CHEAP_OUTPUT_MAX = float(os.environ.get("AI_CHEAP_OUTPUT_MAX", "1.2"))
AI_USAGE_GUARD_PERCENT = int(os.environ.get("AI_USAGE_GUARD_PERCENT", "75"))

LANG_LABELS = {
    "cs": "Czech", "en": "English", "sk": "Slovak", "de": "German",
    "fr": "French", "es": "Spanish", "it": "Italian", "pl": "Polish",
    "nl": "Dutch", "pt": "Portuguese", "uk": "Ukrainian",
}
TRANSLATE_TARGETS = [
    ("en", "English"), ("cs", "Czech"), ("sk", "Slovak"), ("de", "German"),
    ("fr", "French"), ("es", "Spanish"), ("it", "Italian"), ("pl", "Polish"),
    ("nl", "Dutch"), ("pt", "Portuguese"), ("uk", "Ukrainian"),
]

RECIPE_AI_PROMPT = """You are a careful recipe translator. Translate the recipe from its current language into __TARGET__.

Rules:
- Translate the title, description, ingredients, method and notes. If the target is English, use natural British English.
- Keep every number, unit and quantity exactly as given. Never convert units, round amounts, or invent ingredients.
- Ingredients: return one string per input line, in the same order. Keep the quantity and unit at the start of the line and translate only the food name and preparation words (for example "finely chopped").
- Some ingredient lines start with "## ". These are section headings, not ingredients: translate the heading, keep the "## " prefix, and leave it in the same position.
- Method: return one string per input paragraph, in the same order. Keep timings, temperatures, pan sizes and techniques exact.
- Do not add, remove, merge or reorder ingredients or steps. Do not add serving suggestions that are not in the original.
- Translate established dish names naturally; keep a proper name if it is the name of the dish.
- Notes: translate faithfully; use an empty string if there are none.

Reply with JSON only, no commentary and no code fences:
{"title":"...","description":"...","ingredients":["...","..."],"instructions":["...","..."],"notes":"..."}"""

app = Flask(__name__)
app.secret_key = SECRET
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")

SCHEMA = """
CREATE TABLE IF NOT EXISTS recipes (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  title         TEXT NOT NULL,
  category      TEXT NOT NULL DEFAULT '',
  description   TEXT NOT NULL DEFAULT '',
  servings      TEXT NOT NULL DEFAULT '',
  servings_num  REAL,
  prep_time     TEXT NOT NULL DEFAULT '',
  cook_time     TEXT NOT NULL DEFAULT '',
  ingredients   TEXT NOT NULL DEFAULT '',
  instructions  TEXT NOT NULL DEFAULT '',
  notes         TEXT NOT NULL DEFAULT '',
  source_url    TEXT NOT NULL DEFAULT '',
  image_url     TEXT NOT NULL DEFAULT '',
  favorite      INTEGER NOT NULL DEFAULT 0,
  title_fold       TEXT NOT NULL DEFAULT '',
  category_fold    TEXT NOT NULL DEFAULT '',
  ingredients_fold TEXT NOT NULL DEFAULT '',
  instructions_fold TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_recipes_category ON recipes(category);
CREATE INDEX IF NOT EXISTS idx_recipes_fav ON recipes(favorite);

CREATE TABLE IF NOT EXISTS shopping (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  item       TEXT NOT NULL,
  item_fold  TEXT NOT NULL DEFAULT '',
  qty        REAL,
  unit       TEXT NOT NULL DEFAULT '',
  unit_key   TEXT NOT NULL DEFAULT '',
  dimension  TEXT NOT NULL DEFAULT '',
  unit_factor REAL NOT NULL DEFAULT 1,
  group_key  TEXT NOT NULL DEFAULT '',
  canonical_id INTEGER,
  language   TEXT NOT NULL DEFAULT '',
  extras     TEXT NOT NULL DEFAULT '',
  note       TEXT NOT NULL DEFAULT '',
  checked    INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS units (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT NOT NULL,
  name_fold    TEXT NOT NULL DEFAULT '',
  dimension    TEXT NOT NULL DEFAULT '',
  factor       REAL NOT NULL DEFAULT 1,
  aliases      TEXT NOT NULL DEFAULT '',
  aliases_fold TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_units_name ON units(name_fold);

CREATE TABLE IF NOT EXISTS ingredient_catalog (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT NOT NULL,
  name_fold    TEXT NOT NULL DEFAULT '',
  group_key    TEXT NOT NULL DEFAULT '',
  category     TEXT NOT NULL DEFAULT '',
  default_unit TEXT NOT NULL DEFAULT '',
  density      REAL,
  language     TEXT NOT NULL DEFAULT '',
  aliases      TEXT NOT NULL DEFAULT '',
  aliases_fold TEXT NOT NULL DEFAULT '',
  verified     INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_catalog_name
  ON ingredient_catalog(name_fold);
CREATE INDEX IF NOT EXISTS idx_catalog_group
  ON ingredient_catalog(group_key);

CREATE TABLE IF NOT EXISTS recipe_ingredients (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  recipe_id    INTEGER NOT NULL,
  position     INTEGER NOT NULL DEFAULT 0,
  kind         TEXT NOT NULL DEFAULT 'ingredient',
  qty          REAL,
  unit         TEXT NOT NULL DEFAULT '',
  unit_key     TEXT NOT NULL DEFAULT '',
  name         TEXT NOT NULL DEFAULT '',
  name_fold    TEXT NOT NULL DEFAULT '',
  canonical_id INTEGER,
  group_key    TEXT NOT NULL DEFAULT '',
  language     TEXT NOT NULL DEFAULT '',
  raw          TEXT NOT NULL DEFAULT '',
  FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_recipe_ingredients
  ON recipe_ingredients(recipe_id);

CREATE TABLE IF NOT EXISTS recipe_categories (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  recipe_id     INTEGER NOT NULL,
  category      TEXT NOT NULL,
  category_fold TEXT NOT NULL DEFAULT '',
  position      INTEGER NOT NULL DEFAULT 0,
  UNIQUE(recipe_id, category_fold),
  FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_recipe_categories_recipe
  ON recipe_categories(recipe_id);
CREATE INDEX IF NOT EXISTS idx_recipe_categories_fold
  ON recipe_categories(category_fold);

CREATE TABLE IF NOT EXISTS shopping_sources (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  shopping_id  INTEGER NOT NULL,
  recipe_id    INTEGER NOT NULL,
  recipe_title TEXT NOT NULL DEFAULT '',
  UNIQUE(shopping_id, recipe_id),
  FOREIGN KEY(shopping_id) REFERENCES shopping(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_shopping_sources
  ON shopping_sources(shopping_id);

CREATE TABLE IF NOT EXISTS recipe_translations (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  recipe_id        INTEGER NOT NULL,
  language         TEXT NOT NULL,
  title            TEXT NOT NULL DEFAULT '',
  description      TEXT NOT NULL DEFAULT '',
  ingredients      TEXT NOT NULL DEFAULT '',
  instructions     TEXT NOT NULL DEFAULT '',
  notes            TEXT NOT NULL DEFAULT '',
  title_fold       TEXT NOT NULL DEFAULT '',
  ingredients_fold TEXT NOT NULL DEFAULT '',
  instructions_fold TEXT NOT NULL DEFAULT '',
  model            TEXT NOT NULL DEFAULT '',
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  UNIQUE(recipe_id, language),
  FOREIGN KEY(recipe_id) REFERENCES recipes(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_translations_recipe
  ON recipe_translations(recipe_id);
"""


# --------------------------------------------------------------------------
# text folding (accent- and case-insensitive search)
# --------------------------------------------------------------------------
_EXTRA_FOLD = {
    "ł": "l", "ø": "o", "đ": "d", "ı": "i", "ħ": "h", "ŧ": "t",
    "ß": "ss", "æ": "ae", "œ": "oe", "þ": "th", "ð": "d",
}


def fold_char(ch):
    low = ch.lower()
    if low in _EXTRA_FOLD:
        return _EXTRA_FOLD[low]
    decomposed = unicodedata.normalize("NFKD", ch)
    return "".join(c for c in decomposed
                   if not unicodedata.combining(c)).casefold()


def fold(text):
    return "".join(fold_char(c) for c in (text or ""))


# --------------------------------------------------------------------------
# ingredient parsing
# --------------------------------------------------------------------------
_UNITS = {
    "g", "gram", "grams", "kg", "kilo", "kilos", "mg", "ml", "l", "dl", "cl",
    "litre", "litres", "liter", "liters", "tsp", "tbsp", "teaspoon",
    "teaspoons", "tablespoon", "tablespoons", "cup", "cups", "oz", "ounce",
    "ounces", "lb", "lbs", "pound", "pounds", "clove", "cloves", "can", "cans",
    "tin", "tins", "jar", "jars", "packet", "packets", "slice", "slices",
    "piece", "pieces", "pinch", "pinches", "bunch", "bunches", "handful",
    "handfuls", "sprig", "sprigs", "stick", "sticks", "sheet", "sheets",
    "knob", "knobs", "dash", "dashes", "drop", "drops", "head", "heads",
    "fillet", "fillets",
}

_UNIT_ALIASES = {
    "tablespoons": "tbsp", "tablespoon": "tbsp", "teaspoons": "tsp",
    "teaspoon": "tsp", "grams": "g", "gram": "g", "kilograms": "kg",
    "kilogram": "kg", "kilos": "kg", "kilo": "kg", "litres": "l",
    "litre": "l", "liters": "l", "liter": "l", "ounces": "oz", "ounce": "oz",
    "pounds": "lb", "pound": "lb", "lbs": "lb", "cloves": "clove",
    "cans": "can", "tins": "tin", "jars": "jar", "packets": "packet",
    "slices": "slice", "pieces": "piece", "pinches": "pinch",
    "bunches": "bunch", "handfuls": "handful", "sprigs": "sprig",
    "sticks": "stick", "sheets": "sheet", "knobs": "knob",
    "dashes": "dash", "drops": "drop", "heads": "head", "fillets": "fillet",
    # Czech units, normalised to a dictionary form for matching.
    "ks": "ks", "kus": "ks", "kusy": "ks", "kusů": "ks",
    "stroužek": "stroužek", "stroužky": "stroužek", "stroužků": "stroužek",
    "lžíce": "lžíce", "lžic": "lžíce", "lžička": "lžička",
    "lžičky": "lžička", "lžiček": "lžička",
    "hrnek": "hrnek", "hrnky": "hrnek", "hrnků": "hrnek",
    "špetka": "špetka", "špetky": "špetka", "špetek": "špetka",
    "balení": "balení", "balíček": "balíček", "balíčky": "balíček",
    "balíčků": "balíček",
    "plechovka": "plechovka", "plechovky": "plechovka",
    "plechovek": "plechovka",
    "konzerva": "konzerva", "konzervy": "konzerva", "konzerv": "konzerva",
    "svazek": "svazek", "svazky": "svazek", "svazků": "svazek",
    "hrst": "hrst", "hrsti": "hrst", "hrstí": "hrst",
    "plátek": "plátek", "plátky": "plátek", "plátků": "plátek",
    "kulička": "kulička", "kuličky": "kulička", "kuliček": "kulička",
    "list": "list", "listy": "list", "listů": "list",
    "větvička": "větvička", "větvičky": "větvička", "větviček": "větvička",
    "snítka": "snítka", "snítky": "snítka", "snítek": "snítka",
    "stonek": "stonek", "stonky": "stonek", "stonků": "stonek",
    "kousek": "kousek", "kousky": "kousek", "kousků": "kousek",
    "hlava": "hlava", "hlavy": "hlava", "hlav": "hlava",
    "šálek": "šálek", "šálky": "šálek", "šálků": "šálek",
}
_UNITS |= set(_UNIT_ALIASES)

_UNCOUNTABLE = {
    "asparagus", "couscous", "glass", "grass", "hummus", "molasses", "swiss",
    "rice", "pasta", "flour", "sugar", "salt", "pepper", "milk", "butter",
    "cheese", "water", "oil", "stock", "cream", "yoghurt", "yogurt", "honey",
    "bread", "meat", "fish", "chicken", "beef", "pork", "lamb", "bacon",
    "spinach", "sweetcorn", "oats", "quinoa",
}

# Canonical units: (name, dimension, factor to the dimension's base, aliases).
UNIT_SEED = [
    ("g", "mass", 1.0, "g|gram|grams|gr"),
    ("kg", "mass", 1000.0, "kg|kilogram|kilograms|kilo|kilos"),
    ("mg", "mass", 0.001, "mg|milligram|milligrams"),
    ("oz", "mass", 28.3495, "oz|ounce|ounces"),
    ("lb", "mass", 453.592, "lb|lbs|pound|pounds"),
    ("ml", "volume", 1.0, "ml|millilitre|millilitres|milliliter|milliliters"),
    ("cl", "volume", 10.0, "cl|centilitre|centilitres"),
    ("dl", "volume", 100.0, "dl|decilitre|decilitres"),
    ("l", "volume", 1000.0, "l|litre|litres|liter|liters"),
    ("fl oz", "volume", 29.5735, "fl oz|floz|fluid ounce|fluid ounces"),
    ("pint", "volume", 473.176, "pint|pints"),
    ("quart", "volume", 946.353, "quart|quarts"),
    ("gallon", "volume", 3785.41, "gallon|gallons"),
    ("tsp", "volume", 5.0, "tsp|teaspoon|teaspoons"),
    ("tbsp", "volume", 15.0, "tbsp|tablespoon|tablespoons"),
    ("lžička", "volume", 5.0, "lžička|lžičky|lžiček"),
    ("lžíce", "volume", 15.0, "lžíce|lžic"),
    ("cup", "volume", 250.0, "cup|cups"),
    ("hrnek", "volume", 250.0, "hrnek|hrnky|hrnků"),
    ("piece", "count_piece", 1.0, "piece|pieces|pcs"),
    ("ks", "count_piece", 1.0, "ks|kus|kusy|kusů"),
    ("clove", "count_clove", 1.0, "clove|cloves"),
    ("stroužek", "count_clove", 1.0, "stroužek|stroužky|stroužků"),
    ("slice", "count_slice", 1.0, "slice|slices"),
    ("plátek", "count_slice", 1.0, "plátek|plátky|plátků"),
    ("can", "count_can", 1.0, "can|cans|tin|tins"),
    ("plechovka", "count_can", 1.0, "plechovka|plechovky|plechovek"),
    ("konzerva", "count_can", 1.0, "konzerva|konzervy|konzerv"),
    ("jar", "count_jar", 1.0, "jar|jars"),
    ("packet", "count_packet", 1.0, "packet|packets|pack|packs"),
    ("balení", "count_packet", 1.0, "balení"),
    ("balíček", "count_packet", 1.0, "balíček|balíčky|balíčků"),
    ("bunch", "count_bunch", 1.0, "bunch|bunches"),
    ("svazek", "count_bunch", 1.0, "svazek|svazky|svazků"),
    ("handful", "count_handful", 1.0, "handful|handfuls"),
    ("hrst", "count_handful", 1.0, "hrst|hrsti|hrstí"),
    ("pinch", "count_pinch", 1.0, "pinch|pinches"),
    ("špetka", "count_pinch", 1.0, "špetka|špetky|špetek"),
    ("stick", "count_stick", 1.0, "stick|sticks"),
    ("sheet", "count_sheet", 1.0, "sheet|sheets"),
    ("head", "count_head", 1.0, "head|heads"),
    ("fillet", "count_fillet", 1.0, "fillet|fillets"),
    ("knob", "count_knob", 1.0, "knob|knobs"),
    ("dash", "count_dash", 1.0, "dash|dashes"),
    ("drop", "count_drop", 1.0, "drop|drops"),
    ("sprig", "count_sprig", 1.0, "sprig|sprigs"),
    ("větvička", "count_sprig", 1.0, "větvička|větvičky|větviček"),
    ("snítka", "count_sprig", 1.0, "snítka|snítky|snítek"),
    ("leaf", "count_leaf", 1.0, "leaf|leaves"),
    ("list", "count_leaf", 1.0, "list|listy|listů"),
    ("stonek", "count_stick", 1.0, "stonek|stonky|stonků"),
    ("kousek", "count_piece", 1.0, "kousek|kousky|kousků"),
    ("hlava", "count_head", 1.0, "hlava|hlavy|hlav"),
    ("šálek", "volume", 250.0, "šálek|šálky|šálků"),
    ("ball", "count_ball", 1.0, "ball|balls"),
    ("kulička", "count_ball", 1.0, "kulička|kuličky|kuliček"),
]

# (group key, category, default unit, English names, Czech names).
# The first name in each pipe-separated list is the canonical display name;
# the rest are aliases used for matching. A shared group key is what makes
# translations and inflections collapse onto one shopping-list line.
CATALOG_SEED = [
    ("onion", "Produce", "piece", "onion", "cibule|cibulka|cibuli"),
    ("garlic", "Produce", "clove", "garlic", "česnek|česneku"),
    ("potato", "Produce", "piece", "potato|potatoes", "brambora|brambory|brambor"),
    ("carrot", "Produce", "piece", "carrot|carrots", "mrkev|mrkve"),
    ("tomato", "Produce", "piece", "tomato|tomatoes", "rajče|rajčata|rajčat"),
    ("bell pepper", "Produce", "piece", "bell pepper|sweet pepper",
     "sladká paprika|paprika|papriky"),
    ("cucumber", "Produce", "piece", "cucumber|cucumbers", "okurka|okurky"),
    ("courgette", "Produce", "piece", "courgette|courgettes|zucchini",
     "cuketa|cukety"),
    ("aubergine", "Produce", "piece", "aubergine|aubergines|eggplant",
     "lilek|lilky"),
    ("mushroom", "Produce", "piece", "mushroom|mushrooms", "houba|houby|hub"),
    ("spinach", "Produce", "g", "spinach", "špenát|špenátu"),
    ("lettuce", "Produce", "head", "lettuce", "salát|salátu"),
    ("cabbage", "Produce", "head", "cabbage", "zelí"),
    ("broccoli", "Produce", "piece", "broccoli", "brokolice"),
    ("cauliflower", "Produce", "piece", "cauliflower", "květák|květáku"),
    ("leek", "Produce", "piece", "leek|leeks", "pórek|pórku|pórky"),
    ("celery", "Produce", "piece", "celery", "celer|celeru"),
    ("parsley", "Herbs", "bunch", "parsley",
     "petržel|petržele|petrželová nať"),
    ("dill", "Herbs", "bunch", "dill", "kopr|kopru"),
    ("chives", "Herbs", "bunch", "chives", "pažitka|pažitky"),
    ("lovage", "Herbs", "bunch", "lovage", "libeček|libečku"),
    ("marjoram", "Herbs", "tsp", "marjoram", "majoránka|majoránky"),
    ("thyme", "Herbs", "tsp", "thyme", "tymián|tymiánu"),
    ("rosemary", "Herbs", "tsp", "rosemary", "rozmarýn|rozmarýnu"),
    ("basil", "Herbs", "tsp", "basil", "bazalka|bazalky"),
    ("oregano", "Herbs", "tsp", "oregano", "oregano"),
    ("lemon", "Produce", "piece", "lemon|lemons", "citron|citrony"),
    ("lime", "Produce", "piece", "lime|limes", "limeta|limety"),
    ("apple", "Produce", "piece", "apple|apples", "jablko|jablka"),
    ("pear", "Produce", "piece", "pear|pears", "hruška|hrušky"),
    ("banana", "Produce", "piece", "banana|bananas", "banán|banány"),
    ("orange", "Produce", "piece", "orange|oranges", "pomeranč|pomeranče"),
    ("strawberry", "Produce", "g", "strawberry|strawberries", "jahoda|jahody"),
    ("blueberry", "Produce", "g", "blueberry|blueberries", "borůvka|borůvky"),
    ("avocado", "Produce", "piece", "avocado|avocados", "avokádo|avokáda"),
    ("ginger", "Produce", "piece", "ginger", "zázvor|zázvoru"),
    ("chilli", "Produce", "piece", "chilli|chili|chilli pepper",
     "chilli|chilli paprička"),
    ("spring onion", "Produce", "bunch",
     "spring onion|spring onions|scallion", "jarní cibulka|jarní cibulky"),
    ("green beans", "Produce", "g", "green beans|green bean",
     "fazolky|zelené fazolky"),
    ("peas", "Frozen", "g", "peas", "hrách|hrášek"),
    ("sweetcorn", "Frozen", "g", "sweetcorn|corn", "kukuřice"),
    ("pumpkin", "Produce", "piece", "pumpkin", "dýně"),
    ("beetroot", "Produce", "piece", "beetroot|beets", "červená řepa|řepa"),
    ("radish", "Produce", "piece", "radish|radishes", "ředkvička|ředkvičky"),
    ("milk", "Dairy", "ml", "milk", "mléko|mléka"),
    ("butter", "Dairy", "g", "butter", "máslo|másla"),
    ("egg", "Dairy", "piece", "egg|eggs", "vejce|vajíčka"),
    ("cream", "Dairy", "ml", "cream|double cream|single cream",
     "smetana|smetany"),
    ("sour cream", "Dairy", "ml", "sour cream|crème fraîche",
     "zakysaná smetana|kysaná smetana"),
    ("yoghurt", "Dairy", "ml", "yoghurt|yogurt|yoghurts", "jogurt|jogurtu"),
    ("cheese", "Dairy", "g", "cheese", "sýr|sýra"),
    ("cheddar", "Dairy", "g", "cheddar", "čedar"),
    ("parmesan", "Dairy", "g", "parmesan", "parmazán"),
    ("mozzarella", "Dairy", "g", "mozzarella", "mozzarella"),
    ("cream cheese", "Dairy", "g", "cream cheese",
     "smetanový sýr|krémový sýr"),
    ("cottage cheese", "Dairy", "g", "cottage cheese|quark",
     "tvaroh|tvarohu"),
    ("buttermilk", "Dairy", "ml", "buttermilk", "podmáslí"),
    ("condensed milk", "Dairy", "ml", "condensed milk", "kondenzované mléko"),
    ("chicken", "Meat", "g", "chicken", "kuře|kuřecí|kuřete"),
    ("chicken breast", "Meat", "g", "chicken breast|chicken breasts",
     "kuřecí prsa|kuřecích prsou"),
    ("beef", "Meat", "g", "beef", "hovězí|hovězího"),
    ("pork", "Meat", "g", "pork", "vepřové|vepřového"),
    ("lamb", "Meat", "g", "lamb", "jehněčí|jehněčího"),
    ("bacon", "Meat", "g", "bacon", "slanina|slaniny"),
    ("sausage", "Meat", "piece", "sausage|sausages", "klobása|klobásy"),
    ("ham", "Meat", "g", "ham", "šunka|šunky"),
    ("salmon", "Fish", "g", "salmon", "losos|lososa"),
    ("tuna", "Fish", "g", "tuna", "tuňák|tuňáka"),
    ("cod", "Fish", "g", "cod", "treska|tresky"),
    ("prawns", "Fish", "g", "prawns|shrimp", "krevety|krevety"),
    ("minced meat", "Meat", "g", "minced meat|mince|ground meat",
     "mleté maso|mletého masa"),
    ("bread", "Bakery", "piece", "bread", "chléb|chléb"),
    ("baguette", "Bakery", "piece", "baguette", "bageta|bagety"),
    ("roll", "Bakery", "piece", "roll|rolls", "rohlík|rohlíky"),
    ("flour", "Bakery", "g", "flour", "mouka|mouky"),
    ("flour", "Bakery", "g", "plain flour|all-purpose flour",
     "hladká mouka|hladké mouky"),
    ("wholemeal flour", "Bakery", "g", "wholemeal flour|whole wheat flour",
     "celozrnná mouka|celozrnné mouky"),
    ("breadcrumbs", "Bakery", "g", "breadcrumbs|bread crumbs",
     "strouhanka|strouhanky"),
    ("pasta", "Pantry", "g", "pasta", "těstoviny|těstovin"),
    ("rice", "Pantry", "g", "rice", "rýže"),
    ("oats", "Pantry", "g", "oats|oatmeal", "ovesné vločky|ovesných vloček"),
    ("tortilla", "Bakery", "piece", "tortilla|tortillas",
     "tortilla|tortilly"),
    ("pastry", "Bakery", "g", "pastry|puff pastry",
     "lístkové těsto|lístkového těsta"),
    ("sugar", "Pantry", "g", "sugar", "cukr|cukru"),
    ("brown sugar", "Pantry", "g", "brown sugar", "hnědý cukr|hnědého cukru"),
    ("salt", "Pantry", "tsp", "salt", "sůl|soli"),
    ("black pepper", "Pantry", "tsp", "black pepper|pepper",
     "černý pepř|pepř|pepře"),
    ("oil", "Pantry", "ml", "oil", "olej|oleje"),
    ("olive oil", "Pantry", "ml", "olive oil",
     "olivový olej|olivového oleje"),
    ("vinegar", "Pantry", "ml", "vinegar", "ocet|octa"),
    ("balsamic vinegar", "Pantry", "ml", "balsamic vinegar",
     "balzamikový ocet"),
    ("soy sauce", "Pantry", "ml", "soy sauce", "sójová omáčka|sójové omáčky"),
    ("honey", "Pantry", "g", "honey", "med|medu"),
    ("jam", "Pantry", "g", "jam", "džem|džemu"),
    ("peanut butter", "Pantry", "g", "peanut butter", "arašídové máslo"),
    ("tomato puree", "Pantry", "g", "tomato puree|tomato purée",
     "rajčatové pyré"),
    ("chopped tomatoes", "Pantry", "can", "chopped tomatoes|tinned tomatoes",
     "krájená rajčata|krájených rajčat"),
    ("tomato paste", "Pantry", "g", "tomato paste",
     "rajčatový protlak|rajčatového protlaku"),
    ("passata", "Pantry", "ml", "passata", "pasírovaná rajčata"),
    ("stock", "Pantry", "ml", "stock|broth|vegetable stock",
     "vývar|zeleninový vývar|vývaru"),
    ("stock", "Pantry", "ml", "chicken stock",
     "kuřecí vývar|kuřecího vývaru|drůbeží vývar|drůbežího vývaru"),
    ("lemon juice", "Produce", "ml", "lemon juice",
     "citronová šťáva|citronové šťávy"),
    ("chicken liver", "Meat", "g", "chicken liver|chicken livers",
     "kuřecí játra|kuřecích jater"),
    ("stock cube", "Pantry", "piece", "stock cube|bouillon cube",
     "bujón|bujónu|bujóny"),
    ("baking powder", "Pantry", "tsp", "baking powder", "prášek do pečiva"),
    ("bicarbonate of soda", "Pantry", "tsp",
     "bicarbonate of soda|baking soda", "jedlá soda"),
    ("yeast", "Pantry", "g", "yeast", "droždí"),
    ("vanilla extract", "Pantry", "tsp", "vanilla extract|vanilla",
     "vanilkový extrakt|vanilka"),
    ("cocoa powder", "Pantry", "g", "cocoa powder",
     "kakaový prášek|kakao"),
    ("chocolate", "Pantry", "g", "chocolate", "čokoláda|čokolády"),
    ("dark chocolate", "Pantry", "g", "dark chocolate", "hořká čokoláda"),
    ("nuts", "Pantry", "g", "nuts|mixed nuts", "ořechy|ořechů"),
    ("walnuts", "Pantry", "g", "walnuts|walnut",
     "vlašské ořechy|vlašských ořechů"),
    ("almonds", "Pantry", "g", "almonds|almond", "mandle|mandlí"),
    ("raisins", "Pantry", "g", "raisins|raisin", "rozinky|rozinek"),
    ("lentils", "Pantry", "g", "lentils|lentil", "čočka|čočky"),
    ("chickpeas", "Pantry", "g", "chickpeas|chickpea", "cizrna|cizrny"),
    ("beans", "Pantry", "g", "beans|bean", "fazole|fazolí"),
    ("coconut milk", "Pantry", "ml", "coconut milk", "kokosové mléko"),
    ("curry paste", "Pantry", "g", "curry paste", "kari pasta"),
    ("mustard", "Pantry", "tsp", "mustard", "hořčice"),
    ("mayonnaise", "Pantry", "g", "mayonnaise|mayo",
     "majonéza|majonézy"),
    ("ketchup", "Pantry", "ml", "ketchup", "kečup|kečupu"),
    ("worcestershire sauce", "Pantry", "ml", "worcestershire sauce",
     "worcesterská omáčka"),
    ("wine", "Drinks", "ml", "wine", "víno|vína"),
    ("beer", "Drinks", "ml", "beer", "pivo|piva"),
    ("water", "Drinks", "ml", "water", "voda|vody|vodu"),
    ("coffee", "Drinks", "g", "coffee", "káva|kávy"),
    ("tea", "Drinks", "piece", "tea|tea bag|tea bags", "čaj|čaje"),
    ("cumin", "Spices", "tsp", "cumin|ground cumin", "římský kmín"),
    ("caraway", "Spices", "tsp", "caraway|caraway seeds", "kmín|kmínu"),
    ("paprika", "Spices", "tsp", "paprika|ground paprika|sweet paprika",
     "mletá paprika|sladká paprika"),
    ("cinnamon", "Spices", "tsp", "cinnamon", "skořice"),
    ("nutmeg", "Spices", "piece", "nutmeg",
     "muškátový oříšek|muškátového oříšku"),
    ("cloves", "Spices", "piece", "cloves|clove spice",
     "hřebíček|hřebíčku"),
    ("bay leaf", "Spices", "piece", "bay leaf|bay leaves",
     "bobkový list|bobkového listu|bobkové listy"),
    ("allspice", "Spices", "piece", "allspice",
     "nové koření|nového koření|kuličky nového koření"),
    ("turmeric", "Spices", "tsp", "turmeric", "kurkuma|kurkumy"),
    ("ground ginger", "Spices", "tsp", "ground ginger|ginger powder",
     "mletý zázvor"),
    ("chilli powder", "Spices", "tsp", "chilli powder|chili powder",
     "chilli prášek|mleté chilli"),
    ("coriander", "Spices", "tsp", "coriander|ground coriander",
     "koriandr|koriandru"),
    ("saffron", "Spices", "pinch", "saffron", "šafrán|šafránu"),
    ("cardamom", "Spices", "tsp", "cardamom", "kardamom|kardamomu"),
    ("frozen peas", "Frozen", "g", "frozen peas",
     "mražený hrách|mraženého hrášku"),
    ("frozen sweetcorn", "Frozen", "g", "frozen sweetcorn",
     "mražená kukuřice"),
    ("frozen berries", "Frozen", "g", "frozen berries|mixed berries",
     "mražené lesní plody"),
]

# Approximate grams per millilitre, used only when converting between mass
# and volume for a named ingredient. Values are typical kitchen averages.
DENSITY_SEED = {
    "water": 1.0, "milk": 1.03, "cream": 1.0, "sour cream": 1.02,
    "yoghurt": 1.03, "buttermilk": 1.03, "condensed milk": 1.28,
    "coconut milk": 0.98, "oil": 0.92, "olive oil": 0.91, "honey": 1.42,
    "vinegar": 1.01, "soy sauce": 1.16, "ketchup": 1.1, "passata": 1.04,
    "wine": 0.99, "beer": 1.01, "stock": 1.0,
    "sugar": 0.85, "brown sugar": 0.93, "salt": 1.2, "flour": 0.53,
    "plain flour": 0.53, "wholemeal flour": 0.55, "rice": 0.85,
    "pasta": 0.5, "oats": 0.4, "cocoa powder": 0.42, "butter": 0.96,
    "breadcrumbs": 0.45, "lentils": 0.85, "chickpeas": 0.8,
    "beans": 0.8, "raisins": 0.6, "nuts": 0.6, "walnuts": 0.5,
    "almonds": 0.6, "jam": 1.3, "peanut butter": 1.09,
    "tomato puree": 1.05, "tomato paste": 1.1, "mustard": 1.05,
    "mayonnaise": 0.95, "curry paste": 1.0, "yeast": 0.7,
}

# English default units mapped to their natural Czech equivalents.
CS_UNIT_DEFAULTS = {
    "piece": "ks", "clove": "stroužek", "bunch": "svazek", "cup": "hrnek",
    "tsp": "lžička", "tbsp": "lžíce", "head": "ks", "can": "plechovka",
    "packet": "balení", "pinch": "špetka", "slice": "plátek",
    "sprig": "větvička", "leaf": "list", "ball": "kulička",
}


_FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3,
              "⅛": 0.125}

_QTY_RE = re.compile(r"^(\d+\s+\d+/\d+|\d+/\d+|\d+(?:[.,]\d+)?|[½¼¾⅓⅔⅛])")


def _to_number(value):
    s = str(value).strip().replace(",", ".")
    if s in _FRACTIONS:
        return _FRACTIONS[s]
    if " " in s:
        head, tail = s.split(None, 1)
        a, b = _to_number(head), _to_number(tail)
        return None if a is None or b is None else a + b
    if "/" in s:
        a, b = s.split("/", 1)
        try:
            return float(a) / float(b)
        except (ValueError, ZeroDivisionError):
            return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_ingredient(line):
    raw = (line or "").strip()
    text = raw
    qty = None
    match = _QTY_RE.match(text)
    if match:
        qty = _to_number(match.group(1))
        text = text[match.end():].strip()

    unit = ""
    unit_raw = ""
    unit_match = re.match(r"^([A-Za-zÀ-ž]+)\.?(?:\s+|$)", text)
    if unit_match and unit_match.group(1).lower() in _UNITS:
        unit_raw = unit_match.group(1).strip()
        unit = _UNIT_ALIASES.get(unit_match.group(1).lower(),
                                 unit_match.group(1).lower())
        text = text[unit_match.end():].strip()

    item = re.sub(r"^of\s+", "", text, flags=re.I).strip() or raw
    return {"qty": qty, "unit": unit, "unit_raw": unit_raw or unit,
            "item": item, "name": item, "raw": raw}


def singular(word):
    """Crude singular form, used only for merging shopping-list lines."""
    low = word.lower()
    if low in _UNCOUNTABLE:
        return low
    if len(low) > 4 and low.endswith("ies"):
        return low[:-3] + "y"
    if len(low) > 4 and low.endswith("oes"):
        return low[:-2]
    for ending in ("ches", "shes", "sses", "xes", "zes"):
        if len(low) > 4 and low.endswith(ending):
            return low[:-2]
    if len(low) > 3 and low.endswith("s") and not low.endswith(("ss", "us", "is")):
        return low[:-1]
    return low


def format_ingredient(row):
    parts = []
    if row["qty"] is not None:
        parts.append(format_qty(row["qty"]))
    if row["unit"]:
        parts.append(row["unit"])
    parts.append(row["item"])
    return " ".join(parts)


_UNICODE_FRACTIONS = [
    (0.125, "⅛"), (0.25, "¼"), (1 / 3, "⅓"), (0.375, "⅜"),
    (0.5, "½"), (0.625, "⅝"), (2 / 3, "⅔"), (0.75, "¾"), (0.875, "⅞"),
]


def format_qty(value):
    """Render a scaled quantity compactly, preferring common fractions."""
    if value is None:
        return ""
    value = float(value)
    if abs(value - round(value)) < 0.02:
        return str(int(round(value)))
    whole = int(value)
    frac = value - whole
    for size, glyph in _UNICODE_FRACTIONS:
        if abs(frac - size) < 0.02:
            return (str(whole) if whole else "") + glyph
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text


app.jinja_env.filters["qty"] = format_qty


def format_qty_cs(value):
    return format_qty(value).replace(".", ",")


def method_blocks(text):
    """Split method text into paragraphs and explicit divider lines."""
    blocks = []
    buffer = []

    def flush():
        if buffer:
            blocks.append({"type": "p", "text": "\n".join(buffer)})
            buffer.clear()

    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped in ("---", "***", "___"):
            flush()
            blocks.append({"type": "hr"})
        elif not stripped:
            flush()
        else:
            buffer.append(stripped)
    flush()
    return blocks


def czech_fields(name, unit, unit_key, qty, language):
    """Return display unit/name and forms for a Czech ingredient line."""
    if language != "cs":
        return {"display_unit": unit or "", "display_name": name or "",
                "forms": None, "unit_forms": None, "prep": ""}
    base, prep = split_name_parts(name)
    forms = czech_forms(base)
    unit_forms_value = czech_unit_forms(unit_key or unit)
    display_unit = unit_display(unit_forms_value, qty, unit or "")
    display_name = ingredient_display(forms, qty, bool(display_unit),
                                      unit_key or unit, prep)
    return {"display_unit": display_unit, "display_name": display_name,
            "forms": forms, "unit_forms": unit_forms_value, "prep": prep,
            "base": base}


def parse_servings(text):
    """Pull a number out of labels like 'Makes 8 pancakes' or 'Serves 4-6'."""
    match = re.search(r"\d+(?:[.,]\d+)?", text or "")
    if not match:
        return None
    try:
        return float(match.group(0).replace(",", "."))
    except ValueError:
        return None


def servings_context(recipe, raw):
    """Return (chosen, base, factor) or (None, None, None) when unknown."""
    base = recipe["servings_num"]
    if not base or float(base) <= 0:
        return None, None, None
    base = float(base)
    try:
        chosen = float(raw) if raw not in (None, "") else base
    except (TypeError, ValueError):
        chosen = base
    chosen = max(0.5, min(99.0, chosen))
    return chosen, base, chosen / base


def scaled_ingredients(lines, factor):
    out = []
    for line in lines:
        if not (line or "").strip():
            continue
        item = parse_ingredient(line)
        if item["qty"] is not None and factor != 1:
            item["qty"] = round(item["qty"] * factor, 4)
        out.append(item)
    return out


# --------------------------------------------------------------------------
# standard ingredients, units and conversion
# --------------------------------------------------------------------------
def seed_reference_data(conn):
    for name, dimension, factor, aliases in UNIT_SEED:
        conn.execute(
            "INSERT OR IGNORE INTO units (name, name_fold, dimension, factor, "
            "aliases, aliases_fold) VALUES (?,?,?,?,?,?)",
            (name, fold(name), dimension, factor, aliases, fold(aliases)))
    for group, category, unit, english, czech in CATALOG_SEED:
        for language_code, names in (("en", english), ("cs", czech)):
            parts = [p.strip() for p in (names or "").split("|") if p.strip()]
            if not parts:
                continue
            name = parts[0]
            aliases = "|".join(parts[1:])
            default_unit = unit
            language = language_code
            if language == "cs":
                default_unit = CS_UNIT_DEFAULTS.get(unit, unit)
            conn.execute(
                "INSERT INTO ingredient_catalog "
                "(name, name_fold, group_key, category, default_unit, language, "
                "aliases, aliases_fold, verified) VALUES (?,?,?,?,?,?,?,?,1) "
                "ON CONFLICT(name_fold) DO UPDATE SET "
                "aliases=excluded.aliases, aliases_fold=excluded.aliases_fold, "
                "default_unit=excluded.default_unit, "
                "group_key=excluded.group_key, verified=1",
                (name, fold(name), group, category, default_unit, language,
                 aliases, fold(aliases)))
            conn.execute(
                "UPDATE ingredient_catalog SET language=? "
                "WHERE name_fold=? AND language=''",
                (language, fold(name)))
    for group, density in DENSITY_SEED.items():
        conn.execute(
            "UPDATE ingredient_catalog SET density=? "
            "WHERE group_key=? AND density IS NULL", (density, group))
    conn.commit()


_PREP_WORDS = {
    "fresh", "frozen", "dried", "large", "small", "medium", "whole",
    "chopped", "finely", "roughly", "diced", "sliced", "grated", "ground",
    "minced", "peeled", "boneless", "skinless", "cooked", "raw", "extra",
    "virgin", "light", "dark", "sweet", "hot", "mild", "plain", "self",
    "raising", "caster", "icing", "granulated", "unsalted", "salted",
    "velká", "velké", "velký", "malá", "malé", "malý", "čerstvý", "čerstvé",
    "mletý", "mleté", "sušený", "sušené", "nakrájený", "nakrájené",
    "vařený", "vařené", "pečený", "pečené", "jemně", "nasekaný",
}


def clean_ingredient_name(text):
    value = re.sub(r"\s+", " ", (text or "")).strip()
    value = re.sub(r"^of\s+", "", value, flags=re.I)
    return value


def split_name_parts(text):
    """Split an ingredient into its base noun and preparation/parenthetical."""
    value = clean_ingredient_name(text)
    match = re.search(r"[,()]", value)
    if not match:
        return value, ""
    base = value[:match.start()].strip()
    rest = value[match.start():].strip()
    if rest.startswith("("):
        rest = " " + rest
    return base, rest


def match_name(text):
    """The part of an ingredient name worth matching against the catalogue."""
    value = clean_ingredient_name(text)
    value = re.sub(r"\s*\([^)]*\)", " ", value)
    value = re.sub(r"\s*[,;].*$", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _catalog_index(db):
    cached = getattr(g, "_catalog_index", None) if has_app_context() else None
    if cached is not None:
        return cached
    exact, terms = {}, []
    for row in db.execute("SELECT * FROM ingredient_catalog"):
        for text in [row["name"]] + (row["aliases"] or "").split("|"):
            key = fold(text.strip())
            if not key:
                continue
            exact.setdefault(key, row)
            terms.append((key, row))
    terms.sort(key=lambda pair: len(pair[0]), reverse=True)
    result = (exact, terms)
    if has_app_context():
        g._catalog_index = result
    return result


def match_ingredient(db, text):
    exact, terms = _catalog_index(db)
    candidate = match_name(text)
    if not candidate:
        return None
    variants = [fold(candidate), fold(singular(candidate))]
    stripped = " ".join(
        word for word in candidate.split() if fold(word) not in _PREP_WORDS)
    if stripped:
        variants.append(fold(stripped))
        variants.append(fold(singular(stripped)))
    for variant in variants:
        if variant in exact:
            return exact[variant]
    padded = " " + fold(candidate) + " "
    best = None
    for term, row in terms:
        if len(term) < 3:
            continue
        if " " + term + " " in padded:
            if best is None or len(term) > len(best[0]):
                best = (term, row)
    return best[1] if best else None


def match_ingredient_exact(db, text):
    """Exact catalogue match for explicit user actions.

    Looks only for the folded full name (or its crude singular) among catalogue
    names and aliases. Unlike match_ingredient(), it never falls back to a
    word-substring search, so a new compound name such as "vepřové sádlo" is
    not collapsed onto an existing shorter entry like "vepřové".
    """
    exact, _ = _catalog_index(db)
    value = clean_ingredient_name(text)
    if not value:
        return None
    for variant in (fold(value), fold(singular(value))):
        if variant in exact:
            return exact[variant]
    return None


def ensure_catalog(db, name, unit=""):
    match = match_ingredient(db, name)
    if match:
        return match
    display = clean_ingredient_name(match_name(name)) or clean_ingredient_name(name)
    if not display:
        return None
    key = fold(display)
    existing = db.execute(
        "SELECT * FROM ingredient_catalog WHERE name_fold=?", (key,)).fetchone()
    if existing:
        return existing
    db.execute(
        "INSERT OR IGNORE INTO ingredient_catalog "
        "(name, name_fold, group_key, category, default_unit, language, "
        "aliases, aliases_fold, verified) VALUES (?,?,?,?,?,?,?,?,0)",
        (display, key, singular(key), "Other", unit or "",
         detect_language(display), "", ""))
    if has_app_context():
        g.pop("_catalog_index", None)
    return db.execute(
        "SELECT * FROM ingredient_catalog WHERE name_fold=?", (key,)).fetchone()


def resolve_unit(db, raw):
    value = (raw or "").strip()
    if not value:
        return {"name": "", "key": "", "dimension": "count_piece",
                "factor": 1.0}
    key = fold(value)
    row = db.execute(
        "SELECT * FROM units WHERE name_fold=? OR "
        "('|' || aliases_fold || '|') LIKE ? LIMIT 1",
        (key, "%|" + key + "|%")).fetchone()
    if row:
        return {"name": row["name"], "key": row["name"],
                "dimension": row["dimension"], "factor": row["factor"] or 1.0}
    return {"name": value, "key": value, "dimension": "unit:" + key,
            "factor": 1.0}


def detect_language(text):
    value = (text or "").lower()
    if re.search(r"[áčďéěíňóřšťúůýž]", value):
        return "cs"
    return "en"


def normalize_ingredient(db, qty, unit_raw, name, canonical_id=None,
                         create=False):
    display = clean_ingredient_name(name)
    match = None
    if canonical_id:
        match = db.execute("SELECT * FROM ingredient_catalog WHERE id=?",
                           (canonical_id,)).fetchone()
    if match is None and display:
        match = match_ingredient(db, display)
    if match is None and create and display:
        match = ensure_catalog(db, display, unit_raw)
    unit = resolve_unit(db, unit_raw)
    language = (match["language"] if match and match["language"]
                else detect_language(display))
    if match and language == "cs":
        base, rest = split_name_parts(display)
        display = match["name"] + rest
    key_name = match_name(display) or display
    group = match["group_key"] if match else singular(fold(key_name))
    return {
        "qty": qty,
        "unit": (unit_raw or "").strip() or unit["name"],
        "unit_key": unit["key"],
        "dimension": unit["dimension"],
        "unit_factor": unit["factor"],
        "name": display,
        "name_fold": fold(display),
        "canonical_id": match["id"] if match else None,
        "group_key": group,
        "catalog_name": match["name"] if match else display,
        "density": match["density"] if match else None,
        "language": language,
    }


def ingredient_text(rows):
    lines = []
    for row in rows:
        if row.get("kind") == "section":
            title = (row.get("name") or "").strip()
            if title:
                lines.append("## " + title)
            continue
        parts = []
        if row["qty"] is not None:
            parts.append(format_qty(row["qty"]))
        if row["unit"]:
            parts.append(row["unit"])
        if row["name"]:
            parts.append(row["name"])
        line = " ".join(parts).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def ingredients_from_text(text):
    """Parse the legacy ingredients text, treating "## Title" lines as sections."""
    items = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("## "):
            title = line.lstrip()[3:].strip()
            items.append({"kind": "section", "name": title, "title": title,
                          "qty": None, "unit": "", "unit_key": ""})
            continue
        item = parse_ingredient(line)
        item["kind"] = "ingredient"
        items.append(item)
    return items


def load_ingredient_rows(db, rid):
    rows = db.execute(
        "SELECT * FROM recipe_ingredients WHERE recipe_id=? ORDER BY position, id",
        (rid,)).fetchall()
    if rows:
        return [dict(row) for row in rows]
    # Legacy rows are migrated on startup; this is a safety net.
    recipe = db.execute("SELECT ingredients FROM recipes WHERE id=?", (rid,)).fetchone()
    parsed = []
    for position, line in enumerate((recipe["ingredients"] or "").splitlines()):
        if not line.strip():
            continue
        if line.lstrip().startswith("## "):
            title = line.lstrip()[3:].strip()
            parsed.append({"kind": "section", "position": position, "qty": None,
                           "unit": "", "unit_key": "", "name": title,
                           "name_fold": fold(title), "canonical_id": None,
                           "group_key": "", "language": "", "raw": line})
            continue
        item = normalize_ingredient(db, *parse_ingredient_values(line))
        item["kind"] = "ingredient"
        item["position"] = position
        item["raw"] = line
        parsed.append(item)
    return parsed


def parse_ingredient_values(line):
    item = parse_ingredient(line)
    return item["qty"], item["unit_raw"], item["item"]


def unit_conversion(db, qty, from_unit, to_unit, ingredient=None):
    """Convert a quantity, returning (value, note) or (None, error)."""
    source = resolve_unit(db, from_unit)
    target = resolve_unit(db, to_unit)
    if not from_unit or not to_unit:
        return None, "Pick both units"
    if source["dimension"] == target["dimension"]:
        value = qty * source["factor"] / target["factor"]
        return value, ""
    mass = {"mass"}
    volume = {"volume"}
    if ({source["dimension"], target["dimension"]} <= (mass | volume)
            and source["dimension"] != target["dimension"]):
        density = None
        if ingredient:
            row = db.execute(
                "SELECT density FROM ingredient_catalog WHERE "
                "name_fold=? OR group_key=? LIMIT 1",
                (fold(ingredient), fold(ingredient))).fetchone()
            if row:
                density = row["density"]
        if not density:
            return None, ("Converting between weight and volume needs a "
                          "known ingredient density")
        if source["dimension"] == "mass":
            grams = qty * source["factor"]
        else:
            grams = qty * source["factor"] * density
        if target["dimension"] == "mass":
            return grams / target["factor"], ""
        return grams / density / target["factor"], ""
    return None, "These units measure different things"


# --------------------------------------------------------------------------
# recipe import
# --------------------------------------------------------------------------
def _iso_minutes(value):
    if not value:
        return ""
    match = re.match(r"^P(?:\d+D)?T(?:(\d+)H)?(?:(\d+)M)?", str(value))
    if not match:
        return ""
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    if hours and minutes:
        return f"{hours} h {minutes} min"
    if hours:
        return f"{hours} h"
    if minutes:
        return f"{minutes} min"
    return ""


def _flatten(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(_flatten(v) for v in value)
    if isinstance(value, dict):
        return str(value.get("name") or value.get("text") or "")
    return ""


def _flatten_values(value):
    """Flatten schema.org values into a list without losing item boundaries."""
    out = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, list):
        for item in value:
            out.extend(_flatten_values(item))
    elif isinstance(value, dict):
        for key in ("name", "title", "text"):
            if value.get(key):
                out.append(str(value[key]))
                break
    return out


def _image_url(value, base=""):
    if isinstance(value, str):
        return urljoin(base, value)
    if isinstance(value, list) and value:
        return _image_url(value[0], base)
    if isinstance(value, dict):
        return _image_url(value.get("url") or "", base)
    return ""


_SECTION_STOPWORDS = {
    "ingredients", "ingredient", "ingredient list", "method", "instructions",
    "directions", "notes", "note", "nutrition", "equipment", "recipe",
    "video", "print", "save", "share", "advertisement", "jump to recipe",
    "jump to video", "us", "metric", "servings", "serving", "tips",
    "storage", "make ahead", "shop ingredients", "add to shopping list",
}

_LIST_BULLETS = "□☐▢✓✔•·‣▪▸-–—* \t"


def _normalise_space(text):
    return re.sub(r"\s+", " ", (text or "")).strip()


def section_heading_name(text, from_heading=False):
    """Return the clean section title for a likely heading, or None.

    Line rules are deliberately narrow: a trailing colon, or an opening
    "For ..." / "To make ..." cue. HTML heading elements get slightly more
    latitude, but never for text that starts with a quantity.
    """
    value = _normalise_space(text)
    if not value or len(value) > 70:
        return None
    lowered = value.lower().rstrip(":")
    if lowered in _SECTION_STOPWORDS:
        return None
    name = value.rstrip(":").strip(" -–—")
    if not name or len(name) > 60:
        return None
    if re.search(r"[.!?]$", name):
        return None
    if re.match(r"^\d", name):
        return None
    if re.search(r"\bfor \d", lowered):
        return None
    if value.endswith(":"):
        return name
    if re.match(r"^(for|to make|to assemble|to finish|to serve)\b", lowered):
        if re.search(r"\d", name) or len(name.split()) > 8:
            return None
        return name
    if from_heading:
        if re.search(r"\d", name) or len(name.split()) > 8:
            return None
        return name
    return None


def _ingredient_key(text):
    value = fold(re.sub(r"[^0-9A-Za-z]+", " ", text or ""))
    return _normalise_space(value)


def _item_matches_ingredient(item, keys):
    key = _ingredient_key(item)
    if not key:
        return False
    for expected in keys:
        if key == expected:
            return True
        if (len(key) >= 15 and len(expected) >= 15
                and (key.startswith(expected[:15])
                     or expected.startswith(key[:15]))):
            return True
        left, right = set(key.split()), set(expected.split())
        if left and right and len(left & right) / len(left | right) >= 0.75:
            return True
    return False


def _list_heading_text(list_tag):
    sibling = list_tag.previous_sibling
    while sibling is not None:
        text = _normalise_space(sibling if isinstance(sibling, str)
                                else sibling.get_text(" ", strip=True))
        if text:
            return text
        sibling = sibling.previous_sibling
    parent = list_tag.parent
    if parent is not None:
        sibling = parent.find_previous_sibling()
        if sibling is not None:
            text = _normalise_space(sibling.get_text(" ", strip=True))
            if text:
                return text
    return ""


def grouped_html_ingredients(soup, expected):
    """Extract ordered section/ingredient items from the visible ingredient lists.

    Only lists whose items substantially match the page's published ingredients
    are used, so navigation, product and nutrition lists are ignored. Returns a
    list of (\"section\", title) / (\"ingredient\", text) pairs, or None.
    """
    keys = [_ingredient_key(text) for text in expected if _ingredient_key(text)]
    if not keys:
        return None
    kept = []
    total = matched = 0
    for list_tag in soup.find_all(["ul", "ol"]):
        items = []
        for li in list_tag.find_all("li"):
            if li.find("li"):
                continue
            if li.find_parent(["script", "style", "nav", "footer"]):
                continue
            text = _normalise_space(li.get_text(" ", strip=True))
            text = text.lstrip(_LIST_BULLETS).strip()
            if text:
                items.append(text)
        if not items:
            continue
        hits = sum(1 for item in items
                   if _item_matches_ingredient(item, keys))
        if hits / len(items) < 0.5:
            continue
        raw_heading = _list_heading_text(list_tag)
        heading = (section_heading_name(raw_heading, from_heading=True)
                   if raw_heading else None)
        kept.append((heading, items))
        total += len(items)
        matched += hits
    if len(kept) < 2 or not any(heading for heading, _ in kept):
        return None
    if not (0.7 * len(keys) <= total <= 1.3 * len(keys)):
        return None
    if matched / len(keys) < 0.6:
        return None

    items = []
    for heading, lines in kept:
        if heading:
            items.append(("section", heading))
        for line in lines:
            inline = section_heading_name(line)
            items.append(("section", inline) if inline
                         else ("ingredient", line))
    return items


def join_ingredient_items(items):
    out = []
    last_heading = None
    for kind, text in items:
        if kind == "section":
            if text == last_heading:
                continue
            out.append("## " + text)
            last_heading = text
        else:
            out.append(text)
            last_heading = None
    return "\n".join(out)


def _embedded_name(item):
    ingredient = item.get("ingredient")
    if isinstance(ingredient, dict):
        value = ingredient.get("title") or ingredient.get("name")
        if value:
            return _normalise_space(str(value))
    for key in ("name", "title", "text"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return _normalise_space(value)
    return ""


def _embedded_category(item):
    for key in ("category", "group", "section", "sectionTitle"):
        value = item.get(key)
        if isinstance(value, dict):
            value = value.get("title") or value.get("name")
        if isinstance(value, str) and value.strip():
            return _normalise_space(value)
    return None


def _embedded_record(item):
    name = _embedded_name(item)
    if not name:
        return None
    amount = item.get("amount", item.get("qty", item.get("quantity")))
    if isinstance(amount, (int, float)):
        amount = f"{amount:g}"
    unit = item.get("unit")
    if isinstance(unit, dict):
        unit = unit.get("title") or unit.get("name")
    return {
        "name": name,
        "amount": _normalise_space(str(amount)) if amount not in (None, "") else "",
        "unit": _normalise_space(str(unit)) if unit else "",
        "category": _embedded_category(item),
    }


def _record_text(record):
    parts = [record.get("amount"), record.get("unit"), record.get("name")]
    return _normalise_space(" ".join(part for part in parts if part))


def _is_ingredient_record_list(value):
    if not isinstance(value, list) or len(value) < 2:
        return False
    items = [item for item in value[:80] if isinstance(item, dict)]
    if len(items) < 2:
        return False
    named = sum(1 for item in items if _embedded_name(item))
    tagged = sum(1 for item in items if _embedded_category(item))
    return named / len(items) >= 0.6 and tagged >= 1


def embedded_ingredient_records(soup):
    """Read ingredient groups from embedded JSON (Apollo/Next.js etc.).

    Looks for a list of ingredient-like objects that also carry a category or
    group field, which is how sites like vareni.cz publish their headings.
    """
    found = []

    def walk(node):
        if isinstance(node, dict):
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            if _is_ingredient_record_list(node):
                found.append(node)
                return
            for child in node:
                walk(child)

    for tag in soup.find_all("script"):
        raw = tag.string or tag.get_text() or ""
        text = raw.strip()
        if not text.startswith(("{", "[")):
            continue
        lowered = text[:4000].lower()
        if "ingredient" not in lowered and "category" not in lowered:
            continue
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            continue
        walk(data)
        if found:
            break
    if not found:
        return None
    items = max(found, key=len)
    records = [record for record in (_embedded_record(item) for item in items)
               if record]
    return records if len(records) >= 2 else None


def _group_item_texts(container):
    """Short item texts directly inside an ingredient group container."""
    children = container.find_all(True, recursive=False)
    texts = [_normalise_space(child.get_text(" ", strip=True))
             for child in children]
    texts = [text for text in texts
             if text and len(text) <= 160
             and not (len(text) > 60 and text.endswith("."))]
    if len(texts) >= 2:
        return texts
    if len(children) == 1:
        return _group_item_texts(children[0])
    return texts


def _html_record_groups(soup, records):
    """Order embedded records by the page's visible ingredient headings."""
    keyed = {}
    for record in records:
        key = fold(record["name"])
        if key:
            keyed.setdefault(key, record)
    if len(keyed) < 2:
        return None
    used = set()
    groups = []
    for heading in soup.find_all(["h2", "h3", "h4", "h5"]):
        name = section_heading_name(heading.get_text(" ", strip=True),
                                    from_heading=True)
        if not name:
            continue
        container = heading.find_next_sibling()
        while container is not None and not getattr(container, "name", None):
            container = container.next_sibling
        if container is None:
            continue
        texts = _group_item_texts(container)
        matched = []
        for text in texts:
            key = fold(text)
            for title_key, record in keyed.items():
                if title_key in key and id(record) not in used:
                    matched.append(record)
                    break
        if not matched:
            continue
        for record in matched:
            used.add(id(record))
        groups.append((name, matched))
    matched_total = sum(len(items) for _, items in groups)
    if not groups or matched_total < max(2, 0.5 * len(records)):
        return None
    out = []
    for name, items in groups:
        out.append(("section", name))
        out.extend(("ingredient", _record_text(record)) for record in items)
    for record in records:
        if id(record) not in used:
            out.append(("ingredient", _record_text(record)))
    return out


def embedded_section_items(soup):
    """Fallback section detection from embedded category metadata or HTML groups."""
    records = embedded_ingredient_records(soup)
    if not records:
        return None
    grouped = _html_record_groups(soup, records)
    if grouped:
        return grouped
    out = []
    last_category = None
    for record in records:
        category = record.get("category")
        if category and fold(category) != fold(last_category or ""):
            out.append(("section", category))
            last_category = category
        out.append(("ingredient", _record_text(record)))
    has_section = any(kind == "section" for kind, _ in out)
    return out if has_section else None


def _detect_import_items(soup, expected):
    """Try the import section strategies in order; None means use line rules."""
    grouped = grouped_html_ingredients(soup, expected)
    if grouped:
        return grouped
    if any(section_heading_name(text) for text in expected):
        return None
    return embedded_section_items(soup)


def _instructions_text(value):
    out = []

    def walk(node):
        if isinstance(node, str):
            out.append(node)
        elif isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            if node.get("@type") == "HowToSection":
                if node.get("name"):
                    out.append(str(node["name"]).strip())
                walk(node.get("itemListElement"))
            elif node.get("text"):
                out.append(str(node["text"]))
            elif node.get("itemListElement"):
                walk(node["itemListElement"])
            elif node.get("name"):
                out.append(str(node["name"]))

    walk(value)
    cleaned = [re.sub(r"<[^>]+>", "", str(x)).strip() for x in out]
    return "\n\n".join(x for x in cleaned if x)


def _find_recipe_jsonld(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text() or ""
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict) and isinstance(data.get("@graph"), list):
            items = data["@graph"]
        elif isinstance(data, dict):
            items = [data]
        else:
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            kind = item.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if any(str(k).lower() == "recipe" for k in kinds):
                return item
    return None


def import_recipe(url, detect_sections=True):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Please enter a full http(s) URL")
    try:
        for info in socket.getaddrinfo(parsed.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if (ip.is_private or ip.is_loopback or ip.is_link_local
                    or ip.is_reserved or ip.is_multicast):
                raise ValueError("That URL resolves to a private address, which is blocked")
    except socket.gaierror:
        raise ValueError("Could not resolve that hostname")

    resp = requests.get(url, timeout=25, headers={
        "User-Agent": UA, "Accept-Language": "en-GB,en;q=0.9"})
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    data = _find_recipe_jsonld(soup)
    if data:
        raw_ingredients = data.get("recipeIngredient") or data.get("ingredients") or []
        if isinstance(raw_ingredients, str):
            raw_ingredients = [raw_ingredients]
        expected = [_normalise_space(_flatten(x)) for x in raw_ingredients]
        expected = [text for text in expected if text]
        ingredients_text = None
        if detect_sections:
            grouped = _detect_import_items(soup, expected)
            if grouped:
                ingredients_text = join_ingredient_items(grouped)
        if ingredients_text is None:
            lines = []
            for text in expected:
                name = section_heading_name(text) if detect_sections else None
                lines.append("## " + name if name else text)
            ingredients_text = "\n".join(lines)
        categories = parse_categories(_flatten_values(
            data.get("recipeCategory") or data.get("recipeCategories") or ""))
        return {
            "title": str(data.get("name") or "").strip(),
            "description": re.sub(r"<[^>]+>", "", str(data.get("description") or "")).strip(),
            "servings": _flatten(data.get("recipeYield")).strip(),
            "servings_num": parse_servings(_flatten(data.get("recipeYield"))),
            "prep_time": _iso_minutes(data.get("prepTime")),
            "cook_time": _iso_minutes(data.get("cookTime") or data.get("totalTime")),
            "category": categories[0] if categories else "",
            "categories": categories,
            "ingredients": ingredients_text,
            "instructions": _instructions_text(data.get("recipeInstructions")),
            "image_url": _image_url(data.get("image"), url),
            "source_url": url,
        }

    # microdata fallback
    ingredient_nodes = soup.select("[itemprop=recipeIngredient]")
    ingredients = [_normalise_space(el.get_text(" ", strip=True))
                   for el in ingredient_nodes]
    ingredients = [text for text in ingredients if text]
    instructions = [el.get_text("\n", strip=True)
                    for el in soup.select("[itemprop=recipeInstructions]")]
    if ingredients:
        ingredients_text = None
        if detect_sections:
            grouped = grouped_html_ingredients(soup, ingredients)
            if grouped:
                ingredients_text = join_ingredient_items(grouped)
        if ingredients_text is None:
            lines = []
            for text in ingredients:
                name = section_heading_name(text) if detect_sections else None
                lines.append("## " + name if name else text)
            ingredients_text = "\n".join(lines)
        h1 = soup.find("h1")
        return {
            "title": (h1.get_text(" ", strip=True) if h1 else
                      (soup.title.string.strip() if soup.title and soup.title.string else "")),
            "description": "",
            "servings": "",
            "servings_num": None,
            "prep_time": "",
            "cook_time": "",
            "category": "",
            "categories": [],
            "ingredients": ingredients_text,
            "instructions": "\n\n".join(instructions),
            "image_url": "",
            "source_url": url,
        }

    raise ValueError("No recipe data found on that page (no schema.org Recipe markup)")


# --------------------------------------------------------------------------
# database
# --------------------------------------------------------------------------
def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    parent = os.path.dirname(DB_PATH)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(recipes)")}
        added = False
        for col in ("title_fold", "category_fold", "ingredients_fold",
                    "instructions_fold"):
            if col not in cols:
                conn.execute(
                    f"ALTER TABLE recipes ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
                added = True
        if added:
            for rid, title, category, ingredients, instructions in conn.execute(
                    "SELECT id, title, category, ingredients, instructions FROM recipes"):
                conn.execute(
                    "UPDATE recipes SET title_fold=?, category_fold=?, "
                    "ingredients_fold=?, instructions_fold=? WHERE id=?",
                    (fold(title), fold(category), fold(ingredients),
                     fold(instructions), rid))

        if "servings_num" not in cols:
            conn.execute("ALTER TABLE recipes ADD COLUMN servings_num REAL")
            for rid, servings in conn.execute(
                    "SELECT id, servings FROM recipes WHERE servings <> ''"):
                number = parse_servings(servings)
                if number:
                    conn.execute("UPDATE recipes SET servings_num=? WHERE id=?",
                                 (number, rid))

        shopping_cols = {row[1] for row in
                         conn.execute("PRAGMA table_info(shopping)")}
        for col, ddl in (
                ("unit_key", "TEXT NOT NULL DEFAULT ''"),
                ("dimension", "TEXT NOT NULL DEFAULT ''"),
                ("unit_factor", "REAL NOT NULL DEFAULT 1"),
                ("group_key", "TEXT NOT NULL DEFAULT ''"),
                ("canonical_id", "INTEGER"),
                ("language", "TEXT NOT NULL DEFAULT ''"),
                ("extras", "TEXT NOT NULL DEFAULT ''")):
            if col not in shopping_cols:
                conn.execute(f"ALTER TABLE shopping ADD COLUMN {col} {ddl}")

        catalog_cols = {row[1] for row in
                        conn.execute("PRAGMA table_info(ingredient_catalog)")}
        if "density" not in catalog_cols:
            conn.execute("ALTER TABLE ingredient_catalog ADD COLUMN density REAL")
        if "language" not in catalog_cols:
            conn.execute("ALTER TABLE ingredient_catalog "
                         "ADD COLUMN language TEXT NOT NULL DEFAULT ''")

        ri_cols = {row[1] for row in
                   conn.execute("PRAGMA table_info(recipe_ingredients)")}
        if "language" not in ri_cols:
            conn.execute("ALTER TABLE recipe_ingredients "
                         "ADD COLUMN language TEXT NOT NULL DEFAULT ''")
        if "kind" not in ri_cols:
            try:
                conn.execute("ALTER TABLE recipe_ingredients "
                             "ADD COLUMN kind TEXT NOT NULL DEFAULT 'ingredient'")
            except sqlite3.OperationalError:
                # Another worker added it between the check and the ALTER.
                pass

        seed_reference_data(conn)

        # Keep the category join table and the legacy first-category column in
        # step. Existing databases migrate their single category into one row.
        grouped = {}
        for recipe_id, category in conn.execute(
                "SELECT recipe_id, category FROM recipe_categories "
                "ORDER BY recipe_id, position, id"):
            grouped.setdefault(recipe_id, []).append(category)
        for rid, legacy in conn.execute("SELECT id, category FROM recipes"):
            current = grouped.get(rid) or []
            if not current and (legacy or "").strip():
                conn.execute(
                    "INSERT OR IGNORE INTO recipe_categories "
                    "(recipe_id, category, category_fold, position) "
                    "VALUES (?,?,?,0)", (rid, legacy.strip(), fold(legacy)))
            elif current and legacy != current[0]:
                conn.execute(
                    "UPDATE recipes SET category=?, category_fold=? WHERE id=?",
                    (current[0], fold(current[0]), rid))

        known = {row[0] for row in conn.execute(
            "SELECT DISTINCT recipe_id FROM recipe_ingredients")}
        for rid, text in conn.execute(
                "SELECT id, ingredients FROM recipes WHERE ingredients <> ''"):
            if rid in known:
                continue
            for position, line in enumerate((text or "").splitlines()):
                if not line.strip():
                    continue
                if line.lstrip().startswith("## "):
                    title = line.lstrip()[3:].strip()
                    conn.execute(
                        "INSERT INTO recipe_ingredients (recipe_id, position, "
                        "kind, qty, unit, unit_key, name, name_fold, raw) "
                        "VALUES (?,?,'section',NULL,'','',?,?,?)",
                        (rid, position, title, fold(title), line))
                    continue
                qty, unit_raw, name = parse_ingredient_values(line)
                item = normalize_ingredient(conn, qty, unit_raw, name)
                conn.execute(
                    "INSERT INTO recipe_ingredients (recipe_id, position, kind, "
                    "qty, unit, unit_key, name, name_fold, canonical_id, "
                    "group_key, language, raw) "
                    "VALUES (?,?,'ingredient',?,?,?,?,?,?,?,?,?)",
                    (rid, position, item["qty"], item["unit"],
                     item["unit_key"], item["name"], item["name_fold"],
                     item["canonical_id"], item["group_key"],
                     item["language"], line))

        for row in conn.execute(
                "SELECT ri.*, c.name AS cname, c.language AS clang "
                "FROM recipe_ingredients ri LEFT JOIN ingredient_catalog c "
                "ON c.id = ri.canonical_id"):
            language = row["clang"] or detect_language(row["name"])
            name = row["name"]
            if row["clang"] == "cs" and row["cname"]:
                base, rest = split_name_parts(name)
                name = row["cname"] + rest
            if (name != row["name"] or language != row["language"]):
                conn.execute(
                    "UPDATE recipe_ingredients SET name=?, name_fold=?, "
                    "language=? WHERE id=?",
                    (name, fold(name), language, row["id"]))

        auto_ids = {row[0] for row in conn.execute(
            "SELECT id FROM ingredient_catalog WHERE verified=0")}
        if auto_ids:
            for row in conn.execute("SELECT * FROM recipe_ingredients"):
                if row["kind"] == "section":
                    continue
                if row["canonical_id"] not in auto_ids:
                    continue
                match = match_ingredient(conn, row["name"])
                if not match or match["id"] == row["canonical_id"]:
                    continue
                base, rest = split_name_parts(row["name"])
                name = (match["name"] + rest if match["language"] == "cs"
                        else row["name"])
                conn.execute(
                    "UPDATE recipe_ingredients SET canonical_id=?, group_key=?, "
                    "language=?, name=?, name_fold=? WHERE id=?",
                    (match["id"], match["group_key"],
                     match["language"] or detect_language(name), name,
                     fold(name), row["id"]))
            for row in conn.execute("SELECT * FROM shopping"):
                if row["canonical_id"] not in auto_ids:
                    continue
                match = match_ingredient(conn, row["item"])
                if not match or match["id"] == row["canonical_id"]:
                    continue
                item_name = (match["name"] if match["language"] == "cs"
                             else row["item"])
                conn.execute(
                    "UPDATE shopping SET canonical_id=?, group_key=?, "
                    "language=?, item=?, item_fold=? WHERE id=?",
                    (match["id"], match["group_key"],
                     match["language"] or detect_language(item_name),
                     item_name, singular(fold(item_name)), row["id"]))

        for row in conn.execute(
                "SELECT * FROM shopping WHERE language = '' "
                "OR group_key = '' OR dimension = ''"):
            item = normalize_ingredient(conn, row["qty"], row["unit"],
                                        row["item"])
            name = item["name"]
            if item["language"] == "cs" and item["canonical_id"]:
                name = item["catalog_name"]
            conn.execute(
                "UPDATE shopping SET item=?, item_fold=?, group_key=?, "
                "canonical_id=?, unit_key=?, dimension=?, unit_factor=?, "
                "language=? WHERE id=?",
                (name, singular(fold(name)), item["group_key"],
                 item["canonical_id"], item["unit_key"], item["dimension"],
                 item["unit_factor"], item["language"], row["id"]))
        conn.commit()


init_db()


@app.context_processor
def inject_asset_version():
    stamp = 1
    try:
        files = [os.path.join(app.static_folder, name)
                 for name in os.listdir(app.static_folder)]
        stamps = [int(os.path.getmtime(path)) for path in files
                  if os.path.isfile(path)]
        if stamps:
            stamp = max(stamps)
    except OSError:
        pass
    return {"asset_version": str(stamp)}


@app.after_request
def _no_store_html(resp):
    if resp.mimetype == "text/html":
        resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


def row_to_dict(row):
    return {k: row[k] for k in row.keys()}


def _like(value):
    return "%" + (value.replace("\\", "\\\\").replace("%", "\\%")
                  .replace("_", "\\_")) + "%"


def parse_categories(value):
    """Split a category string or list, trimming blanks and case-insensitive dups."""
    if isinstance(value, (list, tuple)):
        parts = []
        for item in value:
            parts.extend(re.split(r"[,;]", str(item or "")))
    else:
        parts = re.split(r"[,;]", str(value or ""))
    out = []
    seen = set()
    for part in parts:
        name = _normalise_space(part)
        if not name:
            continue
        key = fold(name)
        if key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def _recipe_categories(db, rid):
    rows = db.execute(
        "SELECT category FROM recipe_categories WHERE recipe_id=? "
        "ORDER BY position, id", (rid,)).fetchall()
    categories = [row["category"] for row in rows if row["category"]]
    if not categories:
        row = db.execute("SELECT category FROM recipes WHERE id=?",
                         (rid,)).fetchone()
        if row and row["category"]:
            categories = [row["category"]]
    return categories


def _replace_recipe_categories(db, rid, categories):
    db.execute("DELETE FROM recipe_categories WHERE recipe_id=?", (rid,))
    for position, name in enumerate(categories):
        db.execute(
            "INSERT INTO recipe_categories (recipe_id, category, category_fold, "
            "position) VALUES (?,?,?,?)",
            (rid, name, fold(name), position))


def _categories():
    rows = get_db().execute(
        "SELECT category FROM recipe_categories WHERE category <> '' "
        "UNION SELECT category FROM recipes WHERE category <> ''").fetchall()
    values = []
    seen = set()
    for row in rows:
        name = row[0]
        key = fold(name)
        if not key or key in seen:
            continue
        seen.add(key)
        values.append(name)
    values.sort(key=lambda value: fold(value))
    return values


def catalog_categories():
    rows = get_db().execute(
        "SELECT DISTINCT category FROM ingredient_catalog "
        "WHERE category <> '' ORDER BY category COLLATE NOCASE").fetchall()
    values = [row[0] for row in rows]
    for fallback in ("Produce", "Dairy", "Meat", "Fish", "Bakery", "Pantry",
                     "Spices", "Herbs", "Frozen", "Drinks", "Other"):
        if fallback not in values:
            values.append(fallback)
    return values


def catalog_unit_names():
    return [row[0] for row in get_db().execute(
        "SELECT name FROM units ORDER BY name COLLATE NOCASE")]


def _apply_catalog_references(db, item_id, name, group_key, language):
    rows = db.execute(
        "SELECT id, name FROM recipe_ingredients WHERE canonical_id=?",
        (item_id,)).fetchall()
    for row in rows:
        base, rest = split_name_parts(row["name"])
        display = name + rest
        db.execute(
            "UPDATE recipe_ingredients SET name=?, name_fold=?, group_key=?, "
            "language=? WHERE id=?",
            (display, fold(display), group_key, language, row["id"]))
    db.execute(
        "UPDATE shopping SET item=?, item_fold=?, group_key=?, language=? "
        "WHERE canonical_id=?",
        (name, singular(fold(name)), group_key, language, item_id))
    if has_app_context():
        g.pop("_catalog_index", None)


def _catalog_form_values(form, item=None):
    values = {
        "name": (form.get("name") or "").strip(),
        "language": (form.get("language") or "cs").strip().lower()[:2],
        "category": (form.get("category") or "").strip(),
        "group_key": (form.get("group_key") or "").strip(),
        "default_unit": (form.get("default_unit") or "").strip(),
        "aliases": (form.get("aliases") or "").strip(),
        "density": (form.get("density") or "").strip(),
    }
    if item is None and values["name"]:
        values["group_key"] = values["group_key"] or singular(
            fold(match_name(values["name"])))
    return values


def _save_catalog(item_id):
    db = get_db()
    form = request.form
    values = _catalog_form_values(form)
    name = clean_ingredient_name(values["name"])
    if not name:
        flash("An ingredient needs a name", "error")
        return render_template(
            "ingredient_edit.html", item=values, item_id=item_id,
            categories=catalog_categories(), units=catalog_unit_names()), 400

    language = values["language"] if values["language"] in ("cs", "en") \
        else detect_language(name)
    group_key = values["group_key"] or singular(fold(match_name(name)))
    category = values["category"] or "Other"
    unit_key = resolve_unit(db, values["default_unit"])["key"] \
        if values["default_unit"] else ""
    aliases = "|".join(
        part.strip() for part in re.split(r"[|,]", values["aliases"])
        if part.strip())
    aliases_fold = fold(aliases)
    try:
        density = float(values["density"].replace(",", ".")) \
            if values["density"] else None
    except ValueError:
        density = None

    duplicate = db.execute(
        "SELECT id, name FROM ingredient_catalog WHERE name_fold=? "
        "AND id <> ?", (fold(name), item_id or 0)).fetchone()
    if duplicate:
        values.update(name=name, language=language, group_key=group_key,
                      category=category, default_unit=unit_key,
                      aliases=aliases)
        flash(f'“{duplicate["name"]}” already exists in the database', "error")
        return render_template(
            "ingredient_edit.html", item=values, item_id=item_id,
            categories=catalog_categories(), units=catalog_unit_names()), 400

    if item_id is None:
        cur = db.execute(
            "INSERT INTO ingredient_catalog (name, name_fold, group_key, "
            "category, default_unit, density, language, aliases, aliases_fold, "
            "verified) VALUES (?,?,?,?,?,?,?,?,?,1)",
            (name, fold(name), group_key, category, unit_key, density,
             language, aliases, aliases_fold))
        item_id = cur.lastrowid
    else:
        db.execute(
            "UPDATE ingredient_catalog SET name=?, name_fold=?, group_key=?, "
            "category=?, default_unit=?, density=?, language=?, aliases=?, "
            "aliases_fold=?, verified=1 WHERE id=?",
            (name, fold(name), group_key, category, unit_key, density,
             language, aliases, aliases_fold, item_id))
    _apply_catalog_references(db, item_id, name, group_key, language)
    db.commit()
    flash("Ingredient saved")
    return redirect(url_for("ingredients_list"))


@app.route("/ingredients")
def ingredients_list():
    db = get_db()
    q = (request.args.get("q") or "").strip()
    language = (request.args.get("language") or "").strip().lower()[:2]
    category = (request.args.get("category") or "").strip()
    clauses, args = [], []
    if q:
        like = _contains(fold(q))
        clauses.append(
            "(name_fold LIKE ? ESCAPE '\\' OR aliases_fold LIKE ? ESCAPE '\\' "
            "OR group_key LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\')")
        args += [like] * 4
    if language in ("cs", "en"):
        clauses.append("language = ?")
        args.append(language)
    if category:
        clauses.append("category = ?")
        args.append(category)
    sql = (
        "SELECT c.*, "
        "(SELECT COUNT(DISTINCT ri.recipe_id) FROM recipe_ingredients ri "
        " WHERE ri.canonical_id = c.id) AS recipe_count, "
        "(SELECT COUNT(*) FROM shopping s WHERE s.canonical_id = c.id) "
        "AS shopping_count FROM ingredient_catalog c")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY c.name COLLATE NOCASE"
    rows = db.execute(sql, args).fetchall()
    return render_template("ingredients.html", rows=rows, q=q,
                           language=language, category=category,
                           categories=catalog_categories(), total=len(rows))


@app.route("/ingredients/new", methods=["GET", "POST"])
def ingredient_new():
    if request.method == "POST":
        return _save_catalog(None)
    return render_template("ingredient_edit.html", item=None, item_id=None,
                           categories=catalog_categories(),
                           units=catalog_unit_names())


@app.route("/ingredients/<int:item_id>/edit", methods=["GET", "POST"])
def ingredient_edit(item_id):
    db = get_db()
    row = db.execute("SELECT * FROM ingredient_catalog WHERE id=?",
                     (item_id,)).fetchone()
    if not row:
        abort(404)
    if request.method == "POST":
        return _save_catalog(item_id)
    return render_template("ingredient_edit.html", item=row_to_dict(row),
                           item_id=item_id, categories=catalog_categories(),
                           units=catalog_unit_names())


@app.route("/ingredients/<int:item_id>/delete", methods=["POST"])
def ingredient_delete(item_id):
    db = get_db()
    row = db.execute("SELECT * FROM ingredient_catalog WHERE id=?",
                     (item_id,)).fetchone()
    if not row:
        abort(404)
    recipe_uses = db.execute(
        "SELECT COUNT(DISTINCT recipe_id) FROM recipe_ingredients "
        "WHERE canonical_id=?", (item_id,)).fetchone()[0]
    shopping_uses = db.execute(
        "SELECT COUNT(*) FROM shopping WHERE canonical_id=?",
        (item_id,)).fetchone()[0]
    if recipe_uses or shopping_uses:
        flash("This ingredient is still used by recipes or the shopping list",
              "error")
        return redirect(url_for("ingredient_edit", item_id=item_id))
    db.execute("DELETE FROM ingredient_catalog WHERE id=?", (item_id,))
    db.commit()
    if has_app_context():
        g.pop("_catalog_index", None)
    flash("Ingredient deleted")
    return redirect(url_for("ingredients_list"))


@app.route("/api/ingredients/create", methods=["POST"])
def api_ingredient_create():
    data = request.get_json(silent=True) or request.form
    name = clean_ingredient_name(data.get("name") or "")
    if not name:
        return {"ok": False, "error": "Give the ingredient a name"}, 400
    db = get_db()
    existing = match_ingredient_exact(db, name)
    if existing:
        return {"ok": True, "existing": True,
                "item": {"id": existing["id"], "name": existing["name"],
                         "language": existing["language"]}}
    language = (data.get("language") or "").strip().lower()[:2]
    if language not in ("cs", "en"):
        language = detect_language(name)
    category = (data.get("category") or "").strip() or "Other"
    unit_key = resolve_unit(db, (data.get("default_unit") or "").strip())["key"]
    aliases = "|".join(
        part.strip() for part in re.split(r"[|,]", data.get("aliases") or "")
        if part.strip())
    group_key = singular(fold(match_name(name)))
    db.execute(
        "INSERT OR IGNORE INTO ingredient_catalog (name, name_fold, group_key, "
        "category, default_unit, language, aliases, aliases_fold, verified) "
        "VALUES (?,?,?,?,?,?,?,?,1)",
        (name, fold(name), group_key, category, unit_key, language, aliases,
         fold(aliases)))
    if has_app_context():
        g.pop("_catalog_index", None)
    row = db.execute("SELECT * FROM ingredient_catalog WHERE name_fold=?",
                     (fold(name),)).fetchone()
    db.commit()
    return {"ok": True, "item": {"id": row["id"], "name": row["name"],
                                 "language": row["language"]}}


# --------------------------------------------------------------------------
# routes
# --------------------------------------------------------------------------
@app.route("/")
def index():
    q = (request.args.get("q") or "").strip()
    category = (request.args.get("category") or "").strip()
    favorites = request.args.get("fav") == "1"
    db = get_db()

    clauses, args = [], []
    if q:
        like = _like(fold(q))
        clauses.append(
            "(r.title_fold LIKE ? ESCAPE '\\' OR "
            "r.ingredients_fold LIKE ? ESCAPE '\\' OR "
            "r.instructions_fold LIKE ? ESCAPE '\\' OR "
            "r.category_fold LIKE ? ESCAPE '\\' OR EXISTS ("
            "SELECT 1 FROM recipe_categories rc WHERE rc.recipe_id = r.id "
            "AND rc.category_fold LIKE ? ESCAPE '\\') OR EXISTS ("
            "SELECT 1 FROM recipe_translations t WHERE t.recipe_id = r.id AND ("
            "t.title_fold LIKE ? ESCAPE '\\' OR "
            "t.ingredients_fold LIKE ? ESCAPE '\\' OR "
            "t.instructions_fold LIKE ? ESCAPE '\\')))")
        args += [like] * 8
    if category:
        key = fold(category)
        clauses.append(
            "(EXISTS (SELECT 1 FROM recipe_categories rc "
            "WHERE rc.recipe_id = r.id AND rc.category_fold = ?) "
            "OR r.category_fold = ?)")
        args += [key, key]
    if favorites:
        clauses.append("r.favorite = 1")
    sql = ("SELECT r.*, (SELECT GROUP_CONCAT(language) FROM recipe_translations t "
           "WHERE t.recipe_id = r.id) AS languages FROM recipes r")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += (" ORDER BY CASE WHEN r.category = '' THEN 1 ELSE 0 END, "
            "r.category COLLATE NOCASE, r.title COLLATE NOCASE")
    rows = db.execute(sql, args).fetchall()

    tree = {}
    for r in rows:
        tree.setdefault(category or r["category"] or "Unsorted", []).append(r)

    return render_template("index.html", tree=tree, categories=_categories(),
                           q=q, category=category, favorites=favorites,
                           total=len(rows))


@app.route("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return {"query": q, "results": []}
    needle = fold(q)
    like = _like(needle)
    db = get_db()
    rows = db.execute(
        "SELECT id, title, category, servings, ingredients FROM recipes "
        "WHERE title_fold LIKE ? ESCAPE '\\' "
        "   OR ingredients_fold LIKE ? ESCAPE '\\' "
        "   OR instructions_fold LIKE ? ESCAPE '\\' "
        "   OR EXISTS (SELECT 1 FROM recipe_categories rc "
        "              WHERE rc.recipe_id = recipes.id "
        "                AND rc.category_fold LIKE ? ESCAPE '\\') "
        "   OR EXISTS (SELECT 1 FROM recipe_translations t "
        "              WHERE t.recipe_id = recipes.id AND ("
        "                t.title_fold LIKE ? ESCAPE '\\' OR "
        "                t.ingredients_fold LIKE ? ESCAPE '\\' OR "
        "                t.instructions_fold LIKE ? ESCAPE '\\')) "
        "LIMIT 12", (like, like, like, like, like, like, like)).fetchall()
    out = []
    for r in rows:
        snippet = ""
        for line in (r["ingredients"] or "").splitlines():
            if needle in fold(line):
                snippet = line.strip()
                break
        if not snippet:
            translation = db.execute(
                "SELECT title, ingredients FROM recipe_translations "
                "WHERE recipe_id=? AND (title_fold LIKE ? ESCAPE '\\' "
                "OR ingredients_fold LIKE ? ESCAPE '\\') LIMIT 1",
                (r["id"], like, like)).fetchone()
            if translation:
                for line in (translation["ingredients"] or "").splitlines():
                    if needle in fold(line):
                        snippet = line.strip()
                        break
                if not snippet and needle in fold(translation["title"]):
                    snippet = translation["title"]
        categories = _recipe_categories(db, r["id"])
        out.append({"id": r["id"], "title": r["title"],
                    "category": categories[0] if categories
                    else (r["category"] or ""),
                    "categories": categories,
                    "servings": r["servings"] or "",
                    "snippet": snippet})
    return {"query": q, "results": out}


def _contains(value):
    escaped = (value.replace("\\", "\\\\").replace("%", "\\%")
               .replace("_", "\\_"))
    return "%" + escaped + "%"


def _prefix(value):
    escaped = (value.replace("\\", "\\\\").replace("%", "\\%")
               .replace("_", "\\_"))
    return escaped + "%"


def _word_prefix(value):
    escaped = (value.replace("\\", "\\\\").replace("%", "\\%")
               .replace("_", "\\_"))
    return "% " + escaped + "%"


@app.route("/api/ingredients")
def api_ingredients():
    q = (request.args.get("q") or "").strip()
    if len(q) < 1:
        return {"items": []}
    key = fold(q)
    prefix, word = _prefix(key), _word_prefix(key)
    rows = get_db().execute(
        "SELECT id, name, default_unit, category, group_key FROM "
        "ingredient_catalog WHERE name_fold LIKE ? ESCAPE '\\' "
        "OR name_fold LIKE ? ESCAPE '\\' "
        "OR aliases_fold LIKE ? ESCAPE '\\' "
        "OR aliases_fold LIKE ? ESCAPE '\\' "
        "ORDER BY CASE WHEN name_fold LIKE ? ESCAPE '\\' THEN 0 "
        "WHEN name_fold LIKE ? ESCAPE '\\' THEN 1 "
        "WHEN aliases_fold LIKE ? ESCAPE '\\' THEN 2 ELSE 3 END, "
        "verified DESC, length(name), name COLLATE NOCASE LIMIT 12",
        (prefix, word, prefix, word, prefix, word, prefix)).fetchall()
    return {"items": [{"id": r["id"], "name": r["name"],
                       "default_unit": r["default_unit"] or "",
                       "category": r["category"] or "",
                       "group_key": r["group_key"] or ""} for r in rows]}


@app.route("/api/units")
def api_units():
    q = (request.args.get("q") or "").strip()
    if len(q) < 1:
        return {"items": []}
    key = fold(q)
    prefix, word = _prefix(key), _word_prefix(key)
    rows = get_db().execute(
        "SELECT name, dimension, factor FROM units "
        "WHERE name_fold LIKE ? ESCAPE '\\' "
        "OR name_fold LIKE ? ESCAPE '\\' "
        "OR aliases_fold LIKE ? ESCAPE '\\' "
        "OR aliases_fold LIKE ? ESCAPE '\\' "
        "ORDER BY CASE WHEN name_fold LIKE ? ESCAPE '\\' THEN 0 "
        "WHEN name_fold LIKE ? ESCAPE '\\' THEN 1 "
        "WHEN aliases_fold LIKE ? ESCAPE '\\' THEN 2 ELSE 3 END, "
        "length(name), name COLLATE NOCASE LIMIT 12",
        (prefix, word, prefix, word, prefix, word, prefix)).fetchall()
    return {"items": [{"name": r["name"], "dimension": r["dimension"],
                       "factor": r["factor"]} for r in rows]}


def _translations(rid):
    return get_db().execute(
        "SELECT * FROM recipe_translations WHERE recipe_id=? "
        "ORDER BY language", (rid,)).fetchall()


def _translation(rid, lang):
    if not lang:
        return None
    return get_db().execute(
        "SELECT * FROM recipe_translations WHERE recipe_id=? AND language=?",
        (rid, lang)).fetchone()


def _display_recipe(row, translation):
    shown = row_to_dict(row)
    if translation:
        for key in ("title", "description", "ingredients",
                    "instructions", "notes"):
            shown[key] = translation[key]
    return shown


@app.route("/recipe/<int:rid>")
def recipe_view(rid):
    db = get_db()
    row = db.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
    if not row:
        abort(404)
    lang = (request.args.get("lang") or "").strip().lower()[:5]
    translation = _translation(rid, lang)
    if lang and not translation:
        lang = ""
    shown = _display_recipe(row, translation)
    categories = _recipe_categories(db, rid)
    chosen, base, factor = servings_context(row_to_dict(row),
                                            request.args.get("servings"))
    if translation:
        ings = ingredients_from_text(shown["ingredients"])
        for item in ings:
            if item.get("kind") == "section":
                continue
            item["unit_key"] = item.get("unit") or item.get("unit_raw") or ""
            item["unit"] = item.get("unit_raw") or item.get("unit") or ""
            item["dimension"] = resolve_unit(
                db, item["unit_key"] or item["unit"])["dimension"]
    else:
        ings = load_ingredient_rows(db, rid)
        for item in ings:
            item.setdefault("kind", "ingredient")
            if item["kind"] == "section":
                item["title"] = item.get("title") or item.get("name") or ""
                continue
            item["dimension"] = resolve_unit(
                db, item.get("unit_key") or item.get("unit") or "")["dimension"]

    display_language = translation["language"] if translation else None
    for item in ings:
        if item.get("kind") == "section":
            item["title"] = item.get("title") or item.get("name") or ""
            continue
        language = (display_language or item.get("language")
                    or detect_language(item.get("name") or item.get("item")))
        qty = item.get("qty")
        if qty is not None and factor and factor != 1:
            qty = round(qty * factor, 4)
        fields = czech_fields(item.get("name") or item.get("item") or "",
                              item.get("unit") or "",
                              item.get("unit_key") or "",
                              qty, language)
        item.update(fields)
        item["language"] = language
        item["display_qty"] = qty
        item["display_qty_text"] = (
            format_qty_cs(qty) if language == "cs" and qty is not None
            else format_qty(qty))

    convert_units = db.execute(
        "SELECT name, dimension, factor FROM units "
        "ORDER BY CASE dimension WHEN 'volume' THEN 0 WHEN 'mass' THEN 1 "
        "ELSE 2 END, name").fetchall()
    convert_groups = {}
    for unit in convert_units:
        convert_groups.setdefault(unit["dimension"], []).append(unit)
    convert_catalog = db.execute(
        "SELECT name FROM ingredient_catalog WHERE density IS NOT NULL "
        "ORDER BY name COLLATE NOCASE").fetchall()
    return render_template(
        "recipe.html", recipe=shown, categories=categories,
        original=row_to_dict(row),
        ingredients=ings, translation=translation, translations=_translations(rid),
        lang=lang, chosen=chosen, base=base, factor=factor or 1.0,
        targets=TRANSLATE_TARGETS, lang_labels=LANG_LABELS,
        convert_groups=convert_groups, convert_catalog=convert_catalog,
        ai_ready=bool(OPENCODE_URL))


@app.route("/recipe/<int:rid>/print")
def recipe_print(rid):
    db = get_db()
    row = db.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
    if not row:
        abort(404)
    lang = (request.args.get("lang") or "").strip().lower()[:5]
    translation = _translation(rid, lang)
    if lang and not translation:
        lang = ""
    shown = _display_recipe(row, translation)
    categories = _recipe_categories(db, rid)
    chosen, base, factor = servings_context(row_to_dict(row),
                                            request.args.get("servings"))
    if translation:
        ings = ingredients_from_text(shown["ingredients"])
        for item in ings:
            if item.get("kind") == "section":
                continue
            if item["qty"] is not None and (factor or 1.0) != 1:
                item["qty"] = round(item["qty"] * (factor or 1.0), 4)
            item["unit"] = item.get("unit_raw") or item.get("unit") or ""
    else:
        ings = load_ingredient_rows(db, rid)
        for item in ings:
            item.setdefault("kind", "ingredient")
            if item["kind"] == "section":
                item["title"] = item.get("title") or item.get("name") or ""
                continue
            if item["qty"] is not None and factor and factor != 1:
                item["qty"] = round(item["qty"] * factor, 4)
    display_language = translation["language"] if translation else None
    for item in ings:
        if item.get("kind") == "section":
            item["title"] = item.get("title") or item.get("name") or ""
            continue
        language = (display_language or item.get("language")
                    or detect_language(item.get("name") or item.get("item")))
        qty = item.get("qty")
        fields = czech_fields(item.get("name") or item.get("item") or "",
                              item.get("unit") or "",
                              item.get("unit_key") or "",
                              qty, language)
        item.update(fields)
        item["language"] = language
        item["display_qty_text"] = (
            format_qty_cs(qty) if language == "cs" and qty is not None
            else format_qty(qty))
    return render_template("print.html", recipe=shown, ingredients=ings,
                           categories=categories, chosen=chosen, base=base,
                           lang=lang)


def _form_ingredients(f):
    """Read parallel ingredient arrays from the editor, in row order.

    Each row carries an ``ing_type``: ``section`` rows are headings with only a
    title, ``ingredient`` rows keep the existing qty/unit/name fields. The
    hidden inputs on section rows keep every array index-aligned.
    """
    names = f.getlist("ing_name")
    if not names:
        # Legacy textarea fallback. "## Title" lines are sections.
        text = (f.get("ingredients") or "").replace("\r\n", "\n").strip()
        rows = []
        for line in text.splitlines():
            if not line.strip():
                continue
            if line.lstrip().startswith("## "):
                rows.append({"kind": "section",
                             "name": line.lstrip()[3:].strip()})
            else:
                item = parse_ingredient(line)
                item["kind"] = "ingredient"
                rows.append(item)
        return rows
    types = f.getlist("ing_type")
    qtys = f.getlist("ing_qty")
    units = f.getlist("ing_unit")
    canons = f.getlist("ing_canonical")
    rows = []
    for index, name in enumerate(names):
        kind = types[index] if index < len(types) else "ingredient"
        if kind == "section":
            title = re.sub(r"\s+", " ", name or "").strip()
            if not title:
                continue
            rows.append({"kind": "section", "name": title})
            continue
        name = clean_ingredient_name(name)
        if not name:
            continue
        qty = _to_number(qtys[index]) if index < len(qtys) else None
        unit_raw = units[index] if index < len(units) else ""
        canonical = canons[index] if index < len(canons) else ""
        canonical = int(canonical) if str(canonical).isdigit() else None
        rows.append({"kind": "ingredient", "qty": qty, "unit_raw": unit_raw,
                     "item": name, "canonical": canonical})
    return rows


def _save(rid):
    f = request.form
    title = (f.get("title") or "").strip() or "Untitled recipe"
    servings_label = (f.get("servings") or "").strip()
    try:
        servings_num = float((f.get("servings_num") or "").replace(",", "."))
    except (TypeError, ValueError):
        servings_num = parse_servings(servings_label)
    if servings_num is not None and servings_num <= 0:
        servings_num = None

    db = get_db()
    parsed_rows = _form_ingredients(f)
    structured = []
    for position, row in enumerate(parsed_rows):
        if row.get("kind") == "section":
            item = {"kind": "section", "qty": None, "unit": "",
                    "unit_key": "", "name": row["name"],
                    "name_fold": fold(row["name"]), "canonical_id": None,
                    "group_key": "", "language": "", "raw": "## " + row["name"]}
        else:
            item = normalize_ingredient(
                db, row.get("qty"), row.get("unit_raw") or row.get("unit"),
                row.get("item") or row.get("name"),
                canonical_id=row.get("canonical"), create=True)
            item["kind"] = "ingredient"
        item["position"] = position
        structured.append(item)
    ingredients_text = ingredient_text(structured)

    categories = parse_categories(f.get("category") or "")
    data = {
        "title": title,
        "category": categories[0] if categories else "",
        "description": (f.get("description") or "").strip(),
        "servings": servings_label,
        "servings_num": servings_num,
        "prep_time": (f.get("prep_time") or "").strip(),
        "cook_time": (f.get("cook_time") or "").strip(),
        "ingredients": ingredients_text,
        "instructions": (f.get("instructions") or "").replace("\r\n", "\n").strip(),
        "notes": (f.get("notes") or "").strip(),
        "source_url": (f.get("source_url") or "").strip(),
        "image_url": (f.get("image_url") or "").strip(),
    }
    folds = (fold(data["title"]), fold(data["category"]),
             fold(data["ingredients"]), fold(data["instructions"]))

    if rid is None:
        cur = db.execute(
            "INSERT INTO recipes (title, category, description, servings, "
            "servings_num, prep_time, cook_time, ingredients, instructions, "
            "notes, source_url, image_url, title_fold, category_fold, "
            "ingredients_fold, instructions_fold, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (data["title"], data["category"], data["description"], data["servings"],
             data["servings_num"], data["prep_time"], data["cook_time"],
             data["ingredients"], data["instructions"], data["notes"],
             data["source_url"], data["image_url"], *folds, now(), now()))
        rid = cur.lastrowid
    else:
        db.execute(
            "UPDATE recipes SET title=?, category=?, description=?, servings=?, "
            "servings_num=?, prep_time=?, cook_time=?, ingredients=?, "
            "instructions=?, notes=?, source_url=?, image_url=?, title_fold=?, "
            "category_fold=?, ingredients_fold=?, instructions_fold=?, "
            "updated_at=? WHERE id=?",
            (data["title"], data["category"], data["description"], data["servings"],
             data["servings_num"], data["prep_time"], data["cook_time"],
             data["ingredients"], data["instructions"], data["notes"],
             data["source_url"], data["image_url"], *folds, now(), rid))

    db.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?", (rid,))
    _replace_recipe_categories(db, rid, categories)
    for item in structured:
        db.execute(
            "INSERT INTO recipe_ingredients (recipe_id, position, kind, qty, "
            "unit, unit_key, name, name_fold, canonical_id, group_key, "
            "language, raw) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, item["position"], item["kind"], item["qty"], item["unit"],
             item["unit_key"], item["name"], item["name_fold"],
             item["canonical_id"], item["group_key"], item["language"],
             item.get("raw") or item["name"]))
    db.commit()
    flash("Saved")
    return redirect(url_for("recipe_view", rid=rid))


@app.route("/new", methods=["GET", "POST"])
def new_recipe():
    if request.method == "POST":
        return _save(None)
    return render_template("edit.html", recipe=None, ingredient_rows=[],
                           categories=_categories(), categories_text="",
                           catalog_categories=catalog_categories(),
                           unit_names=catalog_unit_names())


@app.route("/recipe/<int:rid>/edit", methods=["GET", "POST"])
def edit_recipe(rid):
    db = get_db()
    row = db.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
    if not row:
        abort(404)
    if request.method == "POST":
        return _save(rid)
    return render_template("edit.html", recipe=row_to_dict(row),
                           ingredient_rows=load_ingredient_rows(db, rid),
                           categories=_categories(),
                           categories_text=", ".join(_recipe_categories(db, rid)),
                           catalog_categories=catalog_categories(),
                           unit_names=catalog_unit_names())


@app.route("/recipe/<int:rid>/delete", methods=["POST"])
def delete_recipe(rid):
    db = get_db()
    db.execute("DELETE FROM recipe_translations WHERE recipe_id=?", (rid,))
    db.execute("DELETE FROM recipe_ingredients WHERE recipe_id=?", (rid,))
    db.execute("DELETE FROM recipe_categories WHERE recipe_id=?", (rid,))
    db.execute("DELETE FROM recipes WHERE id=?", (rid,))
    db.commit()
    flash("Recipe deleted")
    return redirect(url_for("index"))


@app.route("/recipe/<int:rid>/favorite", methods=["POST"])
def favorite(rid):
    db = get_db()
    row = db.execute("SELECT favorite FROM recipes WHERE id=?", (rid,)).fetchone()
    if not row:
        abort(404)
    db.execute("UPDATE recipes SET favorite=? WHERE id=?",
               (0 if row["favorite"] else 1, rid))
    db.commit()
    return redirect(request.form.get("next") or url_for("recipe_view", rid=rid))


@app.route("/import", methods=["GET", "POST"])
def import_page():
    if request.method == "GET":
        return render_template("import.html")
    url = (request.form.get("url") or "").strip()
    detect_sections = True
    if request.form.get("detect_sections_present"):
        detect_sections = request.form.get("detect_sections") == "1"
    try:
        data = import_recipe(url, detect_sections=detect_sections)
    except Exception as exc:  # noqa: BLE001
        return render_template("import.html", error=str(exc), url=url), 400
    recipe = row_to_dict({
        "id": None, "title": data["title"],
        "category": data.get("category") or "",
        "description": data["description"],
        "servings": data["servings"], "servings_num": data.get("servings_num"),
        "prep_time": data["prep_time"],
        "cook_time": data["cook_time"], "ingredients": data["ingredients"],
        "instructions": data["instructions"], "notes": "", "source_url": data["source_url"],
        "image_url": data["image_url"],
    })
    db = get_db()
    ingredient_rows = []
    for position, parsed in enumerate(
            ingredients_from_text(data["ingredients"])):
        if parsed.get("kind") == "section":
            name = parsed.get("name") or ""
            ingredient_rows.append({
                "kind": "section", "position": position, "qty": None,
                "unit": "", "unit_key": "", "name": name,
                "name_fold": fold(name), "canonical_id": None,
                "group_key": "", "language": "", "raw": "## " + name})
            continue
        item = normalize_ingredient(db, parsed["qty"], parsed["unit_raw"],
                                    parsed["item"])
        item["kind"] = "ingredient"
        item["position"] = position
        ingredient_rows.append(item)
    return render_template("edit.html", recipe=recipe, categories=_categories(),
                           categories_text=", ".join(data.get("categories") or []),
                           ingredient_rows=ingredient_rows, imported=True,
                           catalog_categories=catalog_categories(),
                           unit_names=catalog_unit_names())


# --------------------------------------------------------------------------
# translation
# --------------------------------------------------------------------------
def _opencode_headers():
    headers = {"Content-Type": "application/json"}
    if OPENCODE_TOKEN:
        token = b64encode((OPENCODE_USER + ":" + OPENCODE_TOKEN).encode()).decode()
        headers["Authorization"] = "Basic " + token
    return headers


def _opencode_get(path, timeout=20):
    resp = requests.get(OPENCODE_URL + path, headers=_opencode_headers(),
                        timeout=timeout)
    resp.raise_for_status()
    return resp.json()


_MODEL_CACHE = {"at": 0.0, "models": []}


def opencode_models(ttl=300):
    """Free models on any provider, plus cheap ones on the Go plan."""
    if not OPENCODE_URL:
        return []
    if _MODEL_CACHE["models"] and time.time() - _MODEL_CACHE["at"] < ttl:
        return _MODEL_CACHE["models"]
    try:
        data = _opencode_get("/api/model").get("data") or []
    except Exception:  # noqa: BLE001
        return _MODEL_CACHE["models"]

    found = {}
    for model in data:
        if (model.get("type") or "chat") != "chat":
            continue
        provider = model.get("providerID")
        cost = model.get("cost") or []
        if isinstance(cost, list):
            base = cost[0] if cost else {}
        elif isinstance(cost, dict):
            base = cost
        else:
            base = {}
        try:
            inp = float(base.get("input") or 0)
            outp = float(base.get("output") or 0)
        except (TypeError, ValueError):
            continue
        is_free = inp == 0 and outp == 0
        is_cheap_plan = (provider == OPENCODE_PROVIDER
                         and inp <= AI_CHEAP_INPUT_MAX
                         and outp <= AI_CHEAP_OUTPUT_MAX)
        if not (is_free or is_cheap_plan):
            continue
        entry = {"id": model.get("id"), "providerID": provider,
                 "name": model.get("name") or model.get("id"),
                 "input": inp, "output": outp, "free": is_free}
        prev = found.get(entry["id"])
        if prev is None or (provider == OPENCODE_PROVIDER
                            and prev["providerID"] != OPENCODE_PROVIDER):
            found[entry["id"]] = entry
    out = sorted(found.values(),
                 key=lambda x: (not x["free"], x["input"], x["output"], x["name"]))
    _MODEL_CACHE["models"] = out
    _MODEL_CACHE["at"] = time.time()
    return out


def opencode_default_model(models):
    pref = OPENCODE_MODEL.split("/")[-1] if OPENCODE_MODEL else ""
    for model in models:
        if model["id"] == pref:
            return model
    for model in models:
        if model["id"] == "deepseek-v4.1-flash":
            return model
    return models[0] if models else None


def opencode_usage():
    if not OPENCODE_URL:
        return None
    try:
        return _opencode_get("/api/experimental/usage/limits").get("data")
    except Exception:  # noqa: BLE001
        return None


def usage_exhausted(usage):
    go = (usage or {}).get("go") or {}
    for key in ("rolling", "weekly", "monthly"):
        meter = go.get(key) or {}
        if meter.get("limited"):
            return True
        if (meter.get("percent") or 0) >= AI_USAGE_GUARD_PERCENT:
            return True
    return False


def _opencode_text(prompt_text, model):
    session_id = None
    try:
        payload = {"title": "Recipe translator"}
        if model:
            payload["model"] = {"providerID": model["providerID"],
                                "id": model["id"]}
        resp = requests.post(OPENCODE_URL + "/api/session", json=payload,
                             headers=_opencode_headers(), timeout=30)
        resp.raise_for_status()
        session_id = (resp.json().get("data") or {}).get("id")
        if not session_id:
            return None, "OpenCode returned no session id"
        gen = requests.post(
            OPENCODE_URL + f"/api/session/{session_id}/generate",
            json={"prompt": prompt_text}, headers=_opencode_headers(),
            timeout=OPENCODE_TIMEOUT)
        gen.raise_for_status()
        text = ((gen.json().get("data") or {}).get("text") or "").strip()
        if not text:
            return None, "The translation model returned an empty reply"
        return text, None
    except Exception as exc:  # noqa: BLE001
        return None, "OpenCode: " + str(exc)[:180]
    finally:
        if session_id:
            try:
                requests.delete(OPENCODE_URL + f"/api/session/{session_id}",
                                headers=_opencode_headers(), timeout=10)
            except Exception:  # noqa: BLE001 - cleanup only
                pass


def _extract_recipe_json(text):
    cleaned = re.sub(r"```(?:json)?", "", text or "", flags=re.I)
    match = re.search(r"\{.*\}", cleaned, re.S)
    try:
        return json.loads(match.group(0) if match else cleaned)
    except (ValueError, TypeError):
        return None


def translate_recipe(recipe, target_language):
    """Translate one recipe through OpenCode, returning (data, error)."""
    if not OPENCODE_URL:
        return None, "No AI endpoint is configured for the recipe app"
    models = opencode_models()
    chosen = None
    requested = OPENCODE_MODEL
    for model in models:
        if requested in (model["id"], model["providerID"] + "/" + model["id"]):
            chosen = model
            break
    if chosen is None:
        chosen = opencode_default_model(models)
    if not models:
        return None, "Could not reach the AI model list — try again"
    if chosen is None:
        return None, "No free or cheap model is available on the Go plan"
    if usage_exhausted(opencode_usage()):
        return None, ("OpenCode Go usage is close to its limit — try again "
                      "after it resets")

    system = RECIPE_AI_PROMPT.replace(
        "__TARGET__", LANG_LABELS.get(target_language, target_language))
    instructions = [p.strip() for p in (recipe["instructions"] or "").split("\n\n")
                    if p.strip()]
    payload = {
        "title": recipe["title"],
        "description": recipe["description"],
        "ingredients": [line.strip() for line in
                        (recipe["ingredients"] or "").splitlines() if line.strip()],
        "instructions": instructions,
        "notes": recipe["notes"],
    }
    text, error = _opencode_text(
        system + "\n\n" + json.dumps(payload, ensure_ascii=False), chosen)
    if error:
        return None, error
    data = _extract_recipe_json(text)
    if not isinstance(data, dict):
        return None, "The model did not return usable JSON — try again"

    title = str(data.get("title") or "").strip()
    ingredients = data.get("ingredients")
    if isinstance(ingredients, str):
        ingredients = ingredients.splitlines()
    if not isinstance(ingredients, list):
        ingredients = []
    ingredients = [str(x).strip() for x in ingredients if str(x).strip()]
    steps = data.get("instructions")
    if isinstance(steps, str):
        steps = [p.strip() for p in steps.split("\n\n") if p.strip()]
    if not isinstance(steps, list):
        steps = []
    steps = [str(x).strip() for x in steps if str(x).strip()]

    if not title:
        return None, "The model returned no translated title"
    if len(ingredients) != len(payload["ingredients"]):
        return None, ("The model changed the number of ingredients — "
                      "try again")
    if len(steps) != len(payload["instructions"]):
        return None, "The model changed the number of method steps — try again"

    return {
        "title": title,
        "description": str(data.get("description") or "").strip(),
        "ingredients": "\n".join(ingredients),
        "instructions": "\n\n".join(steps),
        "notes": str(data.get("notes") or "").strip(),
        "model": chosen["providerID"] + "/" + chosen["id"],
    }, None


@app.route("/recipe/<int:rid>/translate", methods=["POST"])
def translate(rid):
    row = get_db().execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
    if not row:
        abort(404)
    language = (request.form.get("language") or "").strip().lower()[:5]
    if language not in LANG_LABELS:
        flash("Pick a language to translate into", "error")
        return redirect(url_for("recipe_view", rid=rid))
    recipe = row_to_dict(row)
    data, error = translate_recipe(recipe, language)
    if error:
        flash(error, "error")
        return redirect(url_for("recipe_view", rid=rid,
                                lang=language if _translation(rid, language) else None))
    db = get_db()
    db.execute(
        "INSERT INTO recipe_translations (recipe_id, language, title, description, "
        "ingredients, instructions, notes, title_fold, ingredients_fold, "
        "instructions_fold, model, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(recipe_id, language) DO UPDATE SET "
        "title=excluded.title, description=excluded.description, "
        "ingredients=excluded.ingredients, instructions=excluded.instructions, "
        "notes=excluded.notes, title_fold=excluded.title_fold, "
        "ingredients_fold=excluded.ingredients_fold, "
        "instructions_fold=excluded.instructions_fold, "
        "model=excluded.model, updated_at=excluded.updated_at",
        (rid, language, data["title"], data["description"], data["ingredients"],
         data["instructions"], data["notes"], fold(data["title"]),
         fold(data["ingredients"]), fold(data["instructions"]), data["model"],
         now(), now()))
    db.commit()
    flash(f"Translated into {LANG_LABELS[language]}")
    servings = (request.form.get("servings") or "").strip()
    return redirect(url_for("recipe_view", rid=rid, lang=language,
                            servings=servings or None))


@app.route("/recipe/<int:rid>/translation/<language>/delete", methods=["POST"])
def delete_translation(rid, language):
    db = get_db()
    db.execute("DELETE FROM recipe_translations WHERE recipe_id=? AND language=?",
               (rid, language))
    db.commit()
    flash("Translation removed")
    return redirect(url_for("recipe_view", rid=rid))


# --------------------------------------------------------------------------
# shopping list
# --------------------------------------------------------------------------
def _can_convert(source_dim, target_dim, density):
    if source_dim == target_dim:
        return True
    return bool(density) and {source_dim, target_dim} <= {"mass", "volume"}


def _to_grams(qty, dimension, factor, density):
    if qty is None:
        return 0.0
    if dimension == "mass":
        return qty * factor
    return qty * factor * density


def _extras_load(row):
    try:
        value = json.loads(row["extras"] or "[]")
    except (ValueError, TypeError):
        return []
    if not isinstance(value, list):
        return []
    out = []
    for comp in value:
        if not isinstance(comp, dict):
            continue
        out.append({
            "qty": comp.get("qty"),
            "unit": comp.get("unit") or "",
            "unit_key": comp.get("unit_key") or "",
            "dimension": comp.get("dimension") or "",
            "factor": comp.get("factor") or 1.0,
        })
    return out


def _extras_display(row, db):
    parts = []
    language = row["language"] if row["language"] else detect_language(row["item"])
    for comp in _extras_load(row):
        qty = comp["qty"]
        unit = comp["unit"]
        if language == "cs":
            key = comp["unit_key"] or resolve_unit(db, unit)["key"]
            unit = unit_display(czech_unit_forms(key), qty, unit)
        text = ""
        if qty is not None:
            text = format_qty_cs(qty) if language == "cs" else format_qty(qty)
        if unit:
            text = (text + " " + unit).strip()
        if text:
            parts.append(text)
    return " + ".join(parts)


def _shopping_row_matches(db, item):
    return db.execute(
        "SELECT * FROM shopping WHERE checked=0 AND group_key=? "
        "ORDER BY id LIMIT 1", (item["group_key"],)).fetchone()


def add_ingredients(items, source=None):
    """Add parsed or normalised ingredient dicts, one line per ingredient."""
    db = get_db()
    added = 0
    for raw in items:
        if isinstance(raw, dict) and raw.get("kind") == "section":
            continue
        if isinstance(raw, str):
            parsed = parse_ingredient(raw)
            item = normalize_ingredient(db, parsed["qty"],
                                        parsed["unit_raw"], parsed["item"],
                                        create=True)
        else:
            item = dict(raw)
            if not item.get("unit_key") or not item.get("dimension"):
                unit = resolve_unit(
                    db, item.get("unit") or item.get("unit_key") or "")
                item.update(unit_key=unit["key"], dimension=unit["dimension"],
                            unit_factor=unit["factor"])
            if not item.get("group_key"):
                canonical = normalize_ingredient(
                    db, item.get("qty"), item.get("unit") or "",
                    item.get("name") or item.get("item") or "", create=True)
                item.update(canonical)
            if "density" not in item:
                density = None
                if item.get("canonical_id"):
                    row = db.execute(
                        "SELECT density FROM ingredient_catalog WHERE id=?",
                        (item["canonical_id"],)).fetchone()
                    density = row["density"] if row else None
                item["density"] = density
        name = (item.get("name") or item.get("catalog_name")
                or item.get("item") or "").strip()
        language = item.get("language") or detect_language(name)
        if language == "cs" and item.get("canonical_id"):
            catalog = db.execute(
                "SELECT name FROM ingredient_catalog WHERE id=?",
                (item["canonical_id"],)).fetchone()
            name = catalog["name"] if catalog else (match_name(name) or name)
        else:
            name = match_name(name) or name
        if not name:
            continue
        key = singular(fold(name))
        new_qty = item.get("qty")
        new_dim = item.get("dimension") or "count_piece"
        new_factor = item.get("unit_factor") or 1.0
        new_unit = item.get("unit") or ""
        new_key = item.get("unit_key") or new_unit
        density = item.get("density")
        existing = _shopping_row_matches(db, item)
        if existing:
            qty = existing["qty"]
            dimension = existing["dimension"] or "count_piece"
            factor = existing["unit_factor"] or 1.0
            unit = existing["unit"] or ""
            unit_key = existing["unit_key"] or ""
            extras = _extras_load(existing)

            # A quantity-less line ("salt", "butter") takes the first real
            # quantity that arrives for that ingredient.
            if qty is None and new_qty is not None:
                qty, dimension, factor = new_qty, new_dim, new_factor
                unit, unit_key = new_unit, new_key
                new_qty = None

            if new_qty is not None and qty is not None:
                if _can_convert(dimension, new_dim, density):
                    if dimension == new_dim:
                        qty = qty + new_qty * new_factor / factor
                    else:
                        grams = (_to_grams(qty, dimension, factor, density) +
                                 _to_grams(new_qty, new_dim, new_factor, density))
                        qty, dimension, factor = grams, "mass", 1.0
                        unit, unit_key = "g", "g"
                    new_qty = None
                else:
                    merged = False
                    for comp in extras:
                        if not _can_convert(comp["dimension"], new_dim, density):
                            continue
                        if comp["dimension"] == new_dim:
                            comp["qty"] = (comp["qty"] +
                                           new_qty * new_factor / comp["factor"])
                        else:
                            grams = (_to_grams(comp["qty"], comp["dimension"],
                                               comp["factor"], density) +
                                     _to_grams(new_qty, new_dim, new_factor,
                                               density))
                            comp.update(qty=grams, unit="g", unit_key="g",
                                        dimension="mass", factor=1.0)
                        merged = True
                        break
                    if not merged:
                        extras.append({"qty": new_qty, "unit": new_unit,
                                       "unit_key": new_key,
                                       "dimension": new_dim,
                                       "factor": new_factor})
                    new_qty = None

            db.execute(
                "UPDATE shopping SET qty=?, unit=?, unit_key=?, dimension=?, "
                "unit_factor=?, extras=?, language=?, updated_at=? WHERE id=?",
                (qty, unit, unit_key, dimension, factor,
                 json.dumps(extras, ensure_ascii=False), language, now(),
                 existing["id"]))
            shopping_id = existing["id"]
        else:
            cur = db.execute(
                "INSERT INTO shopping (item, item_fold, qty, unit, unit_key, "
                "dimension, unit_factor, group_key, canonical_id, language, "
                "extras, note, checked, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,?,?)",
                (name, key, new_qty, new_unit, new_key, new_dim, new_factor,
                 item.get("group_key") or key, item.get("canonical_id"),
                 language, "", "", now(), now()))
            shopping_id = cur.lastrowid
        if source:
            db.execute(
                "INSERT INTO shopping_sources (shopping_id, recipe_id, "
                "recipe_title) VALUES (?,?,?) "
                "ON CONFLICT(shopping_id, recipe_id) DO UPDATE SET "
                "recipe_title=excluded.recipe_title",
                (shopping_id, source["id"], source["title"]))
        added += 1
    db.commit()
    return added


@app.route("/shopping")
def shopping():
    db = get_db()
    rows = [dict(row) for row in db.execute(
        "SELECT * FROM shopping ORDER BY checked, item COLLATE NOCASE")]
    for row in rows:
        language = row["language"] or detect_language(row["item"])
        fields = czech_fields(row["item"], row["unit"], row["unit_key"],
                              row["qty"], language)
        row["display_item"] = fields["display_name"] or row["item"]
        row["display_unit"] = fields["display_unit"]
        row["display_qty_text"] = (
            format_qty_cs(row["qty"]) if language == "cs"
            and row["qty"] is not None else format_qty(row["qty"]))
        row["extra_display"] = _extras_display(row, db)
        row["language"] = language
    unchecked = [r for r in rows if not r["checked"]]
    checked = [r for r in rows if r["checked"]]
    sources = {}
    for source in db.execute(
            "SELECT s.shopping_id, COALESCE(r.title, s.recipe_title) AS title "
            "FROM shopping_sources s LEFT JOIN recipes r "
            "ON r.id = s.recipe_id ORDER BY title COLLATE NOCASE"):
        titles = sources.setdefault(source["shopping_id"], [])
        if source["title"] not in titles:
            titles.append(source["title"])
    return render_template("shopping.html", unchecked=unchecked, checked=checked,
                           total=len(rows), sources=sources)


@app.route("/shopping/add", methods=["POST"])
def shopping_add():
    text = (request.form.get("item") or "").strip()
    if text:
        add_ingredients([text])
    return redirect(url_for("shopping"))


@app.route("/shopping/<int:item_id>/toggle", methods=["POST"])
def shopping_toggle(item_id):
    db = get_db()
    row = db.execute("SELECT checked FROM shopping WHERE id=?", (item_id,)).fetchone()
    if row:
        db.execute("UPDATE shopping SET checked=?, updated_at=? WHERE id=?",
                   (0 if row["checked"] else 1, now(), item_id))
        db.commit()
    return redirect(url_for("shopping"))


@app.route("/shopping/<int:item_id>/delete", methods=["POST"])
def shopping_delete(item_id):
    db = get_db()
    db.execute("DELETE FROM shopping_sources WHERE shopping_id=?", (item_id,))
    db.execute("DELETE FROM shopping WHERE id=?", (item_id,))
    db.commit()
    return redirect(url_for("shopping"))


@app.route("/shopping/clear-checked", methods=["POST"])
def shopping_clear_checked():
    db = get_db()
    db.execute("DELETE FROM shopping_sources WHERE shopping_id IN "
               "(SELECT id FROM shopping WHERE checked=1)")
    db.execute("DELETE FROM shopping WHERE checked=1")
    db.commit()
    return redirect(url_for("shopping"))


@app.route("/shopping/clear", methods=["POST"])
def shopping_clear():
    db = get_db()
    db.execute("DELETE FROM shopping_sources")
    db.execute("DELETE FROM shopping")
    db.commit()
    return redirect(url_for("shopping"))


@app.route("/recipe/<int:rid>/add-to-shopping", methods=["POST"])
def add_recipe_to_shopping(rid):
    db = get_db()
    row = db.execute("SELECT * FROM recipes WHERE id=?", (rid,)).fetchone()
    if not row:
        abort(404)
    lang = (request.form.get("lang") or "").strip().lower()[:5]
    translation = _translation(rid, lang)
    shown = _display_recipe(row, translation)
    chosen, base, factor = servings_context(row_to_dict(row),
                                            request.form.get("servings"))
    if translation:
        items = []
        for parsed in ingredients_from_text(shown["ingredients"]):
            if parsed.get("kind") == "section":
                continue
            items.append(normalize_ingredient(
                db, parsed["qty"], parsed["unit_raw"], parsed["item"],
                create=True))
    else:
        items = [item for item in load_ingredient_rows(db, rid)
                 if item.get("kind") != "section"]
    for item in items:
        if item.get("qty") is not None and factor and factor != 1:
            item["qty"] = round(item["qty"] * factor, 4)
    added = add_ingredients(items, source={"id": rid, "title": shown["title"]})
    extra = f" for {format_qty(chosen)} portions" if chosen and chosen != base else ""
    flash(f"Added {added} ingredient{'s' if added != 1 else ''} "
          f"to the shopping list{extra}")
    return redirect(url_for("shopping"))


def format_conversion(value):
    if value is None:
        return ""
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.4g}"


app.jinja_env.filters["number"] = format_conversion
app.jinja_env.filters["qty_cs"] = format_qty_cs
app.jinja_env.filters["method_blocks"] = method_blocks


@app.route("/api/convert")
def api_convert():
    qty_raw = (request.args.get("qty") or "").strip().replace(",", ".")
    from_unit = (request.args.get("from") or "").strip()
    to_unit = (request.args.get("to") or "").strip()
    ingredient = (request.args.get("ingredient") or "").strip()
    try:
        qty = float(qty_raw)
    except ValueError:
        return {"ok": False, "error": "Enter a number to convert"}
    value, error = unit_conversion(get_db(), qty, from_unit, to_unit,
                                   ingredient)
    if error:
        return {"ok": False, "error": error}
    return {"ok": True, "value": value,
            "formatted": format_conversion(value),
            "from": from_unit, "to": to_unit}


@app.route("/convert")
def convert_page():
    db = get_db()
    units = db.execute(
        "SELECT name, dimension, factor FROM units "
        "ORDER BY CASE dimension WHEN 'volume' THEN 0 WHEN 'mass' THEN 1 "
        "ELSE 2 END, name").fetchall()
    groups = {}
    for unit in units:
        groups.setdefault(unit["dimension"], []).append(unit)
    catalog = db.execute(
        "SELECT name, group_key, density FROM ingredient_catalog "
        "WHERE density IS NOT NULL ORDER BY name COLLATE NOCASE").fetchall()

    qty_raw = (request.args.get("qty") or "1").strip().replace(",", ".")
    from_unit = (request.args.get("from") or "cup").strip()
    to_unit = (request.args.get("to") or "ml").strip()
    ingredient = (request.args.get("ingredient") or "").strip()
    result = None
    error = ""
    try:
        qty = float(qty_raw)
    except ValueError:
        qty = None
        error = "Enter a number to convert"
    if qty is not None and from_unit and to_unit:
        result, error = unit_conversion(db, qty, from_unit, to_unit, ingredient)
    return render_template("convert.html", units=units, groups=groups,
                           catalog=catalog, qty=qty_raw, from_unit=from_unit,
                           to_unit=to_unit, ingredient=ingredient,
                           result=format_conversion(result) if result is not None else "",
                           error=error)


@app.route("/export.json")
def export_json():
    db = get_db()
    rows = []
    for row in db.execute(
            "SELECT * FROM recipes ORDER BY category COLLATE NOCASE, "
            "title COLLATE NOCASE"):
        recipe = row_to_dict(row)
        recipe["categories"] = _recipe_categories(db, row["id"])
        recipe["ingredient_rows"] = [
            row_to_dict(item) for item in db.execute(
                "SELECT position, kind, qty, unit, unit_key, name, canonical_id, "
                "group_key FROM recipe_ingredients WHERE recipe_id=? "
                "ORDER BY position, id", (row["id"],))]
        recipe["translations"] = [
            row_to_dict(t) for t in db.execute(
                "SELECT language, title, description, ingredients, "
                "instructions, notes, model, created_at, updated_at "
                "FROM recipe_translations WHERE recipe_id=? ORDER BY language",
                (row["id"],))]
        rows.append(recipe)
    return Response(json.dumps(rows, indent=2, ensure_ascii=False),
                    mimetype="application/json",
                    headers={"Content-Disposition":
                             "attachment; filename=recipes.json"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=True)
