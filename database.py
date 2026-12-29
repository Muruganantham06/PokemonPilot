import json
from pathlib import Path

ROOT = Path(__file__).parent
DATABASE_PATH = ROOT / "data" / "showdown-gen9.json"
SPRITE_MAP_PATH = ROOT / "data" / "sprite-map.json"
STATS_FILES = [
    ROOT / "data" / "competitive" / "stats" / "gen9ou.json",
    ROOT / "data" / "competitive" / "stats" / "gen9nationaldex.json",
]

with open(DATABASE_PATH, "r", encoding="utf-8") as file:
    DATABASE = json.load(file)

SPRITE_MAP = {}
if SPRITE_MAP_PATH.exists():
    with open(SPRITE_MAP_PATH, "r", encoding="utf-8") as file:
        SPRITE_MAP = json.load(file)

USAGE_BOOST = {}
for sf in STATS_FILES:
    if sf.exists():
        try:
            with open(sf, "r", encoding="utf-8") as f:
                st = json.load(f).get("pokemon", {})
            for name, rec in st.items():
                u = float(rec.get("usage", {}).get("weighted", rec.get("usage", {}).get("real", 0)) or 0)
                k = name.lower().strip()
                if u > USAGE_BOOST.get(k, 0):
                    USAGE_BOOST[k] = u
        except Exception:
            pass

# Small classic boost so iconic Pokémon like Pikachu also rank high for prefix queries
for iconic, val in {"pikachu": 0.05, "charizard": 0.03, "gengar": 0.03, "garchomp": 0.05}.items():
    if USAGE_BOOST.get(iconic, 0) < val:
        USAGE_BOOST[iconic] = val


def _sprite_id(pokemon):
    name = str(pokemon.get("name", "")).lower().strip()
    pid = str(pokemon.get("id", "")).lower().strip()
    return SPRITE_MAP.get(name) or SPRITE_MAP.get(pid) or pid


def get_species():
    return DATABASE["species"]


def get_moves():
    return DATABASE["moves"]


def get_abilities():
    return DATABASE["abilities"]


def get_items():
    return DATABASE["items"]


def get_natures():
    return DATABASE["natures"]


def search_species(query):
    """Showdown-style search: prefix matches sorted by competitive usage first (e.g. 'pi' -> Pikachu, 'gr' -> Great Tusk)."""
    q = query.lower().strip()
    q_norm = "".join(ch for ch in q if ch.isalnum())

    matches = []
    for pokemon in get_species():
        name = pokemon.get("name", "")
        name_low = name.lower()
        pid = pokemon.get("id", "")
        if q in name_low or (q_norm and q_norm in pid):
            if name_low.startswith(q) or pid.startswith(q_norm):
                rank = 0
            elif any(part.startswith(q) for part in name_low.replace("-", " ").split()):
                rank = 1
            else:
                rank = 2
            usage = USAGE_BOOST.get(name_low, 0.0)
            is_alt_form = 1 if ("-" in name and usage < 0.01) else 0
            entry = dict(pokemon)
            entry["sprite"] = _sprite_id(pokemon)
            entry["usage"] = round(usage * 100, 2)
            matches.append(((rank, -usage, is_alt_form, len(name), name_low), entry))

    matches.sort(key=lambda item: item[0])
    return [item[1] for item in matches[:30]]


if __name__ == "__main__":
    print("PokémonPilot database loaded!")
    print("Pokémon:", len(get_species()))
    print("Moves:", len(get_moves()))
    print("Items:", len(get_items()))
