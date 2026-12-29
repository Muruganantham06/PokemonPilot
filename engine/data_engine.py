import json
import re
from engine.node_runner import run_node_script
from engine.fuzzy_search import fold_text as fuzzy_fold_text, normalize_id as fuzzy_norm_id, score_match as fuzzy_score_match
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DEX_FILE = DATA_DIR / "showdown-gen9.json"
SPRITE_MAP_FILE = DATA_DIR / "sprite-map.json"
LEARNSET_SCRIPT = ROOT / "get-learnset.js"
STATS_FILES = [
    DATA_DIR / "competitive" / "stats" / "gen9ou.json",
    DATA_DIR / "competitive" / "stats" / "gen9nationaldex.json",
]

STANDARD_TYPES = [
    "Normal", "Fire", "Water", "Electric", "Grass", "Ice",
    "Fighting", "Poison", "Ground", "Flying", "Psychic", "Bug",
    "Rock", "Ghost", "Dragon", "Dark", "Steel", "Fairy", "Stellar",
]

TIER_ORDER = [
    "AG", "Uber", "OU", "UUBL", "UU", "RUBL", "RU",
    "NUBL", "NU", "PUBL", "PU", "ZUBL", "ZU", "NFE", "LC",
]

STAT_MAP = {
    "hp": "hp",
    "atk": "atk",
    "def": "def",
    "spa": "spa",
    "spd": "spd",
    "spe": "spe",
}

_CACHE = {
    "loaded": False,
    "species": [],
    "species_by_key": {},
    "moves": [],
    "moves_by_key": {},
    "abilities": [],
    "items": [],
    "natures": [],
    "tiers": [],
    "sprite_map": {},
    "usage_boost": {},
    "learnsets": {},
}


def _fold_text(value):
    s = str(value or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u02bc", "'")
    return s.lower().strip()


def normalize_key(value):
    return "".join(ch.lower() for ch in _fold_text(value) if ch.isalnum())


def _ensure_loaded():
    if _CACHE["loaded"]:
        return

    with DEX_FILE.open("r", encoding="utf-8") as f:
        dex = json.load(f)

    if SPRITE_MAP_FILE.exists():
        with SPRITE_MAP_FILE.open("r", encoding="utf-8") as f:
            _CACHE["sprite_map"] = json.load(f)

    usage = {}
    for sf in STATS_FILES:
        if sf.exists():
            try:
                with sf.open("r", encoding="utf-8") as f:
                    st = json.load(f).get("pokemon", {})
                for name, rec in st.items():
                    u = float(rec.get("usage", {}).get("weighted", rec.get("usage", {}).get("real", 0)) or 0)
                    k = name.lower().strip()
                    if u > usage.get(k, 0.0):
                        usage[k] = u
            except Exception:
                pass
    for iconic, val in {"pikachu": 0.05, "charizard": 0.03, "gengar": 0.03, "garchomp": 0.05}.items():
        if usage.get(iconic, 0.0) < val:
            usage[iconic] = val
    _CACHE["usage_boost"] = usage

    _CACHE["species"] = dex.get("species", [])
    _CACHE["species_by_key"] = {
        normalize_key(sp["name"]): sp
        for sp in _CACHE["species"]
        if sp.get("name")
    }
    _CACHE["moves"] = dex.get("moves", [])
    _CACHE["moves_by_key"] = {
        normalize_key(mv["name"]): mv
        for mv in _CACHE["moves"]
        if mv.get("name")
    }
    _CACHE["abilities"] = dex.get("abilities", [])
    _CACHE["items"] = dex.get("items", [])
    _CACHE["natures"] = dex.get("natures", [])

    tier_set = {sp.get("tier") for sp in _CACHE["species"] if sp.get("tier")}
    ordered = [t for t in TIER_ORDER if t in tier_set]
    extras = sorted(t for t in tier_set if t not in ordered and t not in ("Illegal", "CAP", "CAP NFE", "CAP LC"))
    _CACHE["tiers"] = ordered + extras
    _CACHE["loaded"] = True


def get_sprite_id(name_or_species):
    _ensure_loaded()
    if isinstance(name_or_species, dict):
        name = str(name_or_species.get("name", "")).lower().strip()
        pid = str(name_or_species.get("id", "")).lower().strip()
    else:
        name = str(name_or_species or "").lower().strip()
        pid = normalize_key(name)
    smap = _CACHE["sprite_map"]
    return smap.get(name) or smap.get(pid) or pid


def get_available_tiers():
    _ensure_loaded()
    return list(_CACHE["tiers"])


def get_move_types():
    return list(STANDARD_TYPES)


def search_species(query="", type_filter="", tier_filter="", limit=30, include_all=False):
    _ensure_loaded()
    q = _fold_text(query)
    q_norm = normalize_key(q)
    q_num = int(q.lstrip("#")) if q.lstrip("#").isdigit() else None
    t_filter = str(type_filter or "").strip().lower()
    tr_filter = str(tier_filter or "").strip().lower()
    limit = max(1, min(2000, int(limit or 30)))

    matches = []
    fuzzy_pool = []
    for sp in _CACHE["species"]:
        name = sp.get("name", "")
        if not name:
            continue
        # Skip pure CAP/unreleased glitches only when not explicitly requesting all species
        if not include_all and not q and sp.get("isNonstandard") in ("CAP", "Custom", "Unobtainable"):
            continue
        name_low = _fold_text(name)
        pid = sp.get("id", "")
        sp_num = sp.get("num")

        if t_filter and t_filter not in [t.lower() for t in sp.get("types", [])]:
            continue
        if tr_filter and str(sp.get("tier", "")).lower() != tr_filter:
            continue

        usage = _CACHE["usage_boost"].get(name.lower().strip(), _CACHE["usage_boost"].get(name_low, 0.0))
        is_alt = 1 if ("-" in name and usage < 0.01) else 0

        if q:
            if q_num is not None:
                if sp_num != q_num:
                    continue
                rank = 0
            elif name_low.startswith(q) or (q_norm and pid.startswith(q_norm)):
                rank = 0
            elif q in name_low or (q_norm and q_norm in pid):
                rank = 1
            else:
                # Defer expensive edit-distance scoring unless exact/prefix matches are scarce
                fuzzy_pool.append((sp, name, name_low, pid, usage, is_alt))
                continue
        else:
            rank = 0

        entry = dict(sp)
        entry["sprite"] = get_sprite_id(sp)
        entry["usage"] = round(usage * 100, 2)
        if q:
            entry["fuzzy"] = False
        matches.append(((rank, -usage, is_alt, len(name), name_low), entry))

    matches.sort(key=lambda item: item[0])
    out = [item[1] for item in matches[:limit]]
    if q and q_num is None and len(out) < min(limit, 10) and fuzzy_pool:
        fuzzy_matches = []
        for sp, name, name_low, pid, usage, is_alt in fuzzy_pool:
            f_res = fuzzy_score_match(query, name, pid)
            if f_res is None:
                continue
            rank, sim, _ = f_res
            entry = dict(sp)
            entry["sprite"] = get_sprite_id(sp)
            entry["usage"] = round(usage * 100, 2)
            entry["fuzzy"] = True
            entry["similarity"] = round(sim, 3)
            fuzzy_matches.append(((rank, -sim, -usage, is_alt, len(name), name_low), entry))
        fuzzy_matches.sort(key=lambda item: item[0])
        out.extend(item[1] for item in fuzzy_matches[: max(0, limit - len(out))])
    return out


def search_items(query="", allow_mega=True, allow_z=True, limit=100):
    """Search complete battle item database including competitive items, Mega Stones & Z-Crystals."""
    _ensure_loaded()
    from engine.generator_service import get_item_flags
    flags = get_item_flags()
    q = _fold_text(query)
    q_norm = normalize_key(q)
    limit = max(1, min(1000, int(limit or 100)))
    exact = []
    fuzzy = []
    for it in _CACHE["items"]:
        if not isinstance(it, dict):
            continue
        name = it.get("name", "")
        if not name:
            continue
        iid = str(it.get("id", "")).lower()
        fl = flags.get(name.lower()) or flags.get(iid) or {}
        is_mega = bool(it.get("megaStone") or fl.get("megaStone")) or (iid.endswith(("itex", "itey", "ite")) and "charizardite" in iid)
        is_z = bool(it.get("zMove") or fl.get("zMove")) or iid.endswith("iumz")
        if is_mega and not allow_mega:
            continue
        if is_z and not allow_z:
            continue
        if q:
            f_res = fuzzy_score_match(query, name, iid)
            if f_res is None:
                continue
            rank, sim, is_fuzzy = f_res
            row = {**it, "isMega": is_mega, "isZ": is_z, "fuzzy": is_fuzzy}
            if is_fuzzy:
                fuzzy.append(((rank, -sim, name), row))
            else:
                exact.append(((rank, -sim, name), row))
        else:
            exact.append(((0, -1.0, name), {**it, "isMega": is_mega, "isZ": is_z, "fuzzy": False}))
    exact.sort(key=lambda x: x[0])
    out = [x[1] for x in exact[:limit]]
    if q and len(out) < min(limit, 10) and fuzzy:
        fuzzy.sort(key=lambda x: x[0])
        out.extend(x[1] for x in fuzzy[: max(0, limit - len(out))])
    return out


def get_learnset(format_id, species_name):
    _ensure_loaded()
    fmt = "gen9nationaldex" if str(format_id or "").lower() in ("gen9nationaldex", "nationaldex") else "gen9ou"
    key = (fmt, normalize_key(species_name))
    if key in _CACHE["learnsets"]:
        return _CACHE["learnsets"][key]

    try:
        proc = run_node_script(LEARNSET_SCRIPT, json.dumps({"format": fmt, "species": species_name}), timeout=15, cwd=ROOT)
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            move_ids = set(data.get("moves", []))
            _CACHE["learnsets"][key] = move_ids
            return move_ids
    except Exception:
        pass
    return set()


def search_moves(
    query="",
    type_filter="",
    category="",
    sort_by="name",
    sort_order="asc",
    min_pow=None,
    max_pow=None,
    min_acc=None,
    min_pp=None,
    species="",
    format_id="gen9ou",
    legal_only=False,
    limit=150,
):
    """Advanced Showdown-style move search, filtering, and multi-column sorting."""
    _ensure_loaded()
    q = str(query or "").lower().strip()
    t_filter = str(type_filter or "").strip().lower()
    cat_filter = str(category or "").strip().lower()
    fmt = "gen9nationaldex" if str(format_id or "").lower() in ("gen9nationaldex", "nationaldex") else "gen9ou"
    sort_by = str(sort_by or "name").strip().lower()
    reverse = str(sort_order or "asc").strip().lower() == "desc"
    limit = max(1, min(960, int(limit or 150)))

    learnset = get_learnset(fmt, species) if species else None

    rows = []
    for mv in _CACHE["moves"]:
        name = mv.get("name", "")
        if not name or mv.get("isZ") or mv.get("isMax"):
            continue
        if fmt == "gen9ou" and mv.get("isNonstandard") in ("Past", "Unobtainable", "CAP"):
            continue
        if fmt == "gen9nationaldex" and mv.get("isNonstandard") in ("Unobtainable", "CAP"):
            continue

        m_id = mv.get("id") or normalize_key(name)
        is_legal = (m_id in learnset) if learnset is not None else True

        if legal_only and species and not is_legal:
            continue
        if q:
            in_desc = q in str(mv.get("shortDesc", "")).lower()
            f_res = fuzzy_score_match(query, name, m_id)
            if not in_desc and f_res is None:
                continue
        if t_filter and str(mv.get("type", "")).lower() != t_filter:
            continue
        if cat_filter and str(mv.get("category", "")).lower() != cat_filter:
            continue

        cat = mv.get("category", "Status")
        raw_bp = int(mv.get("basePower", 0) or 0)
        var_pow = bool(mv.get("hasVariablePower", False))
        # Numeric power only when Physical/Special, non-variable, and > 0
        num_pow = raw_bp if (cat in ("Physical", "Special") and not var_pow and raw_bp > 0) else None

        if min_pow is not None and (num_pow is None or num_pow < int(min_pow)):
            continue
        if max_pow is not None and (num_pow is None or num_pow > int(max_pow)):
            continue

        acc = mv.get("accuracy")
        acc_num = 101 if acc is True else (int(acc) if isinstance(acc, (int, float)) else 0)
        if min_acc is not None and acc_num < int(min_acc):
            continue

        max_pp = int(mv.get("maxPP", mv.get("pp", 0)) or 0)
        if min_pp is not None and max_pp < int(min_pp):
            continue

        rows.append({
            "id": m_id,
            "name": name,
            "type": mv.get("type", "Normal"),
            "category": cat,
            "basePower": num_pow,
            "powerDisplay": str(num_pow) if num_pow is not None else "N/A",
            "hasVariablePower": var_pow,
            "accuracy": True if acc is True else (int(acc) if isinstance(acc, (int, float)) else None),
            "accuracyDisplay": "—" if acc is True else (f"{int(acc)}%" if isinstance(acc, (int, float)) else "—"),
            "accuracySort": acc_num,
            "pp": int(mv.get("pp", 0) or 0),
            "maxPP": max_pp,
            "priority": int(mv.get("priority", 0) or 0),
            "shortDesc": mv.get("shortDesc", ""),
            "legal": is_legal,
        })

    # Accurate column sorting (keeping N/A power moves cleanly at bottom for power sorts)
    if sort_by == "type":
        rows.sort(key=lambda r: (r["type"].lower(), r["name"].lower()), reverse=reverse)
    elif sort_by in ("cat", "category"):
        rows.sort(key=lambda r: (r["category"].lower(), r["name"].lower()), reverse=reverse)
    elif sort_by in ("pow", "power", "basepower"):
        with_pow = [r for r in rows if r["basePower"] is not None]
        no_pow = [r for r in rows if r["basePower"] is None]
        with_pow.sort(key=lambda r: (r["basePower"], r["name"].lower()), reverse=reverse)
        no_pow.sort(key=lambda r: r["name"].lower())
        rows = with_pow + no_pow
    elif sort_by in ("acc", "accuracy"):
        rows.sort(key=lambda r: (r["accuracySort"], r["name"].lower()), reverse=reverse)
    elif sort_by == "pp":
        rows.sort(key=lambda r: (r["maxPP"], r["name"].lower()), reverse=reverse)
    else:
        rows.sort(key=lambda r: r["name"].lower(), reverse=reverse)

    total = len(rows)
    return {
        "total": total,
        "format": fmt,
        "species": species,
        "has_learnset": learnset is not None and len(learnset) > 0,
        "moves": rows[:limit],
    }


def parse_showdown_team_paste(paste_text, format_id="gen9ou"):
    """Parse a standard Pokémon Showdown paste into enriched builder objects."""
    _ensure_loaded()
    fmt = "gen9nationaldex" if str(format_id or "").lower() in ("gen9nationaldex", "nationaldex") else "gen9ou"
    allow_tera = fmt != "gen9nationaldex"

    raw_text = str(paste_text or "").replace("\r\n", "\n").strip()
    if not raw_text:
        return []

    blocks = [b.strip() for b in re.split(r"\n\s*\n", raw_text) if b.strip()]
    team = []

    for block in blocks[:6]:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue

        header = lines[0]
        item = ""
        if " @ " in header:
            header, item = header.split(" @ ", 1)
            item = item.strip()

        gender = ""
        m_gender = re.search(r"\((M|F)\)\s*$", header)
        if m_gender:
            gender = m_gender.group(1)
            header = header[:m_gender.start()].strip()

        nickname = ""
        species_raw = header
        m_nick = re.match(r"^(.*?)\s*\(([^()]+)\)\s*$", header)
        if m_nick:
            nickname = m_nick.group(1).strip()
            species_raw = m_nick.group(2).strip()

        if "://" in species_raw or not species_raw:
            continue

        sp_info = _CACHE["species_by_key"].get(normalize_key(species_raw), {})
        species_name = sp_info.get("name") or species_raw
        abilities_map = sp_info.get("abilities", {})
        abilities = list(abilities_map.values()) if isinstance(abilities_map, dict) else []

        ability = abilities[0] if abilities else ""
        level = 100
        shiny = False
        tera = ""
        nature = "Serious"
        evs = {"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0}
        ivs = {"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31}
        moves = []

        for line in lines[1:]:
            low = line.lower()
            if low.startswith("ability:"):
                ability = line.split(":", 1)[1].strip()
            elif low.startswith("level:"):
                try:
                    level = max(1, min(100, int(line.split(":", 1)[1].strip())))
                except ValueError:
                    level = 100
            elif low.startswith("shiny:"):
                shiny = line.split(":", 1)[1].strip().lower() == "yes"
            elif low.startswith("tera type:"):
                if allow_tera:
                    tera = line.split(":", 1)[1].strip()
            elif low.startswith("evs:"):
                parts = line.split(":", 1)[1].split("/")
                for pt in parts:
                    m = re.match(r"(\d+)\s+([A-Za-z]+)", pt.strip())
                    if m and m.group(2).lower() in STAT_MAP:
                        evs[STAT_MAP[m.group(2).lower()]] = max(0, min(252, int(m.group(1))))
            elif low.startswith("ivs:"):
                parts = line.split(":", 1)[1].split("/")
                for pt in parts:
                    m = re.match(r"(\d+)\s+([A-Za-z]+)", pt.strip())
                    if m and m.group(2).lower() in STAT_MAP:
                        ivs[STAT_MAP[m.group(2).lower()]] = max(0, min(31, int(m.group(1))))
            elif low.endswith(" nature"):
                nature = line[:-7].strip()
            elif line.startswith("-"):
                mv = line[1:].strip()
                if mv and len(moves) < 4:
                    moves.append(mv)

        if ability and ability not in abilities:
            abilities.insert(0, ability)

        while len(moves) < 4:
            moves.append("")

        team.append({
            "name": species_name,
            "species": species_name,
            "nickname": nickname,
            "id": sp_info.get("id") or normalize_key(species_name),
            "sprite": get_sprite_id(sp_info or species_name),
            "types": sp_info.get("types", []),
            "tier": sp_info.get("tier", ""),
            "baseStats": sp_info.get("baseStats", {}),
            "abilities": abilities,
            "ability": ability,
            "item": item,
            "nature": nature,
            "level": level,
            "gender": gender,
            "shiny": shiny,
            "tera": tera if allow_tera else "",
            "teraType": tera if allow_tera else "",
            "moves": moves,
            "evs": evs,
            "ivs": ivs,
        })

    return team
