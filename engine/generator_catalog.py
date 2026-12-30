"""Centralized generator format catalog derived from the verified Showdown registry.

This module is the single source of truth for the Team Generator selector UI and the
generator API.  Every format record contains the registry rules, structured ban
categories, availability summary, special mechanics and honest support status.
Nothing here invents format IDs: supported entries come from real Showdown formats
with verified stats/random generation support, and unavailable requested entries are
explicitly marked unsupported with a reason and verified alternatives.
"""

from engine.format_registry import _load as _load_registry, get_format
from engine.mandatory_formats import MANDATORY_31_FORMATS, STATS_SOURCE_ALIAS, COMPOSITE_POOL_SOURCES

# Requested selector categories, in display order.  Popular is first and is the
# default view; every category contains unique format IDs.
SELECTOR_CATEGORIES = [
    {
        "id": "popular",
        "label": "Popular",
        "icon": "★",
        "description": "Most-played competitive formats across singles, National Dex, Champions, and doubles.",
    },
    {
        "id": "gen9_singles",
        "label": "Gen 9 Singles",
        "icon": "⚔",
        "description": "Gen 9 standard singles tiers, Little Cup, Monotype, Anything Goes, BSS, and random singles.",
    },
    {
        "id": "nationaldex",
        "label": "National Dex",
        "icon": "🌐",
        "description": "National Dex rules with all-generation rosters, Mega Evolution, and Z-Moves where legal.",
    },
    {
        "id": "champions",
        "label": "Pokémon Champions",
        "icon": "👑",
        "description": "Verified Pokémon Champions formats only: Champions roster, Mega Evolution, EV cap 66, no Tera or Z-Moves.",
    },
    {
        "id": "doubles",
        "label": "Doubles",
        "icon": "👥",
        "description": "Doubles OU, VGC regulations, National Dex Doubles, and doubles random battles.",
    },
    {
        "id": "other",
        "label": "Other Formats",
        "icon": "✨",
        "description": "Other Metagames, 1v1, past-generation formats, and additional verified Showdown formats.",
    },
]

POPULAR_IDS = [
    "gen9ou",
    "gen9randombattle",
    "gen9nationaldex",
    "gen9championsou",
    "gen9doublesou",
    "gen9vgc2025regi",
    "gen9championsvgc2026regma",
    "gen9ubers",
    "gen9uu",
    "gen9monotype",
    "gen9lc",
    "gen9nationaldexubers",
    "gen9nationaldexag",
    "gen9championsvgc2026regmb",
    "gen9anythinggoes",
    "gen9bssregi",
]

GEN9_SINGLES_IDS = [
    "gen9ou",
    "gen9ubers",
    "gen9uu",
    "gen9ru",
    "gen9nu",
    "gen9pu",
    "gen9lc",
    "gen9monotype",
    "gen9cap",
    "gen9anythinggoes",
    "gen9bssregi",
    "gen9ubersuu",
    "gen9randombattle",
    "gen9randombattleblitz",
    "__unavailable_7",
    "__unavailable_gen9uu_suspect",
]

NATIONALDEX_IDS = [
    "gen9nationaldex",
    "gen9nationaldexubers",
    "gen9nationaldexuu",
    "gen9nationaldexru",
    "gen9nationaldexmonotype",
    "gen9nationaldexag",
]

CHAMPIONS_IDS = [
    "gen9championsou",
    "gen9championsuu",
    "gen9championsrandombattle",
    "gen9championsbssregma",
    "gen9championsbssregmb",
    "gen9championsvgc2026regma",
    "gen9championsvgc2026regmabo3",
    "gen9championsvgc2026regmb",
    "gen9championsvgc2026regmbbo3",
    "gen9champions4v4doublesuu",
    "__unavailable_18",
    "__unavailable_19",
    "__unavailable_20",
    "__unavailable_21",
    "__unavailable_22",
    "__unavailable_23",
    "__unavailable_26",
    "__unavailable_27",
    "__unavailable_champions_ubers",
    "gen9championsnatdexdraft",
]

DOUBLES_IDS = [
    "gen9doublesou",
    "gen9doublesubers",
    "gen9doublesuu",
    "gen9vgc2025regi",
    "gen9vgc2024regg",
    "gen9vgc2023regd",
    "gen9vgc2023regc",
    "gen9nationaldexdoubles",
    "gen9randomdoublesbattle",
    "gen92v2doubles",
]

OTHER_EXPLICIT_IDS = [
    "gen9zu",
    "gen91v1",
    "gen9almostanyability",
    "gen9balancedhackmons",
    "gen9mixandmega",
    "gen9stabmons",
    "gen9unratedrandombattle",
    "gen9freeforallrandombattle",
    "gen9multirandombattle",
]

# Requested formats that are honestly not in pokemon-showdown 0.11.11 and not in
# MANDATORY_31_FORMATS.  Synthetic IDs are rejected by the generator with 400 + reason.
EXTRA_UNAVAILABLE = [
    {
        "id": "__unavailable_gen9uu_suspect",
        "label": "[Gen 9] UU (Suspect Test)",
        "category": "gen9_singles",
        "reason": "Active suspect tests rotate temporarily and are not bundled in pokemon-showdown@0.11.11.",
        "alternatives": ["gen9uu", "gen9ou"],
    },
    {
        "id": "__unavailable_champions_ubers",
        "label": "[Champions] Ubers",
        "category": "champions",
        "reason": "No official [Champions] Ubers format exists in pokemon-showdown@0.11.11.",
        "alternatives": ["gen9championsou", "gen9championsuu", "gen9ubers"],
    },
]

# Real Showdown registry formats that exist but cannot be generated correctly yet.
EXTRA_UNSUPPORTED_REAL = {
    "gen9championsnatdexdraft": {
        "category": "champions",
        "reason": "Only a draft-mode Champions NatDex variant exists in pokemon-showdown@0.11.11; standard [Champions] National Dex is unavailable and draft-mode generation is not supported.",
        "alternatives": ["gen9championsou", "gen9nationaldex", "gen9championsrandombattle"],
    },
    "gen92v2doubles": {
        "category": "doubles",
        "reason": "No competitive usage stats snapshot is bundled for [Gen 9] 2v2 Doubles, so the stats-based generator cannot build correct teams yet.",
        "alternatives": ["gen9doublesou", "gen9vgc2025regi", "gen9champions4v4doublesuu"],
    },
}


def _support_engine(fid, is_random):
    if fid in ("gen9ou", "gen9nationaldex"):
        return "ou_live"
    if is_random:
        return "showdown_random"
    if fid in COMPOSITE_POOL_SOURCES:
        return "doubles_legality_pool"
    return "multiformat_smogon"


def _category_label(cat_id):
    for c in SELECTOR_CATEGORIES:
        if c["id"] == cat_id:
            return c["label"]
    return cat_id


def _base_entry(fmt, supported, engine=None, label=None):
    rules = dict(fmt.get("rules") or {})
    availability = dict(fmt.get("availability") or {})
    special = dict(fmt.get("specialMechanics") or {})
    bans = {
        "pokemon": list(fmt.get("bannedPokemon") or []),
        "moves": list(fmt.get("bannedMoves") or []),
        "abilities": list(fmt.get("bannedAbilities") or []),
        "items": list(fmt.get("bannedItems") or []),
        "tiers": list(fmt.get("tierRestrictions") or []),
        "tags": list(fmt.get("bannedTags") or []),
    }
    entry = {
        "id": fmt["id"],
        "name": label or fmt.get("displayName") or fmt.get("name") or fmt["id"],
        "displayName": fmt.get("displayName") or fmt.get("name") or fmt["id"],
        "label": label or fmt.get("name") or fmt["id"],
        "shortName": fmt.get("shortName") or fmt.get("name") or fmt["id"],
        "gen": int(fmt.get("gen") or 9),
        "gameCategory": fmt.get("gameCategory") or ("Random Battle" if fmt.get("isRandom") else "Standard Singles"),
        "gameType": fmt.get("gameType") or "singles",
        "isRandom": bool(fmt.get("isRandom")),
        "isChampions": bool(fmt.get("isChampions") or "champions" in str(fmt.get("id", ""))),
        "isNationalDex": bool(fmt.get("isNationalDex") or "nationaldex" in str(fmt.get("id", ""))),
        "isVGC": bool(fmt.get("isVGC") or "vgc" in str(fmt.get("id", ""))),
        "rules": rules,
        "ruleSummary": list(rules.get("ruleSummary") or []),
        "ruleset": list(fmt.get("ruleset") or []),
        "banlist": list(fmt.get("banlist") or []),
        "unbanlist": list(fmt.get("unbanlist") or []),
        "restricted": list(fmt.get("restricted") or []),
        "bannedPokemon": bans["pokemon"],
        "bannedMoves": bans["moves"],
        "bannedAbilities": bans["abilities"],
        "bannedItems": bans["items"],
        "bannedTags": bans["tags"],
        "tierRestrictions": bans["tiers"],
        "bans": bans,
        "availability": availability,
        "specialMechanics": special,
        "mechanics": special,
        "allowTera": bool(fmt.get("allowTera", rules.get("allowTera", False))),
        "allowMega": bool(fmt.get("allowMega", rules.get("allowMega", False))),
        "allowZ": bool(fmt.get("allowZ", rules.get("allowZ", False))),
        "allowDynamax": bool(fmt.get("allowDynamax", rules.get("allowDynamax", False))),
        "allowAbilities": fmt.get("allowAbilities", rules.get("allowAbilities", True)) is not False,
        "allowItems": fmt.get("allowItems", rules.get("allowItems", True)) is not False,
        "maxTeamSize": int(fmt.get("maxTeamSize") or rules.get("maxTeamSize") or 6),
        "pickedTeamSize": int(fmt.get("pickedTeamSize") or rules.get("pickedTeamSize") or fmt.get("maxTeamSize") or 6),
        "defaultLevel": int(fmt.get("defaultLevel") or rules.get("defaultLevel") or 100),
        "maxLevel": int(fmt.get("maxLevel") or rules.get("maxLevel") or 100),
        "evLimit": fmt.get("evLimit") if fmt.get("evLimit") is not None else rules.get("evLimit"),
        "mod": fmt.get("mod") or f"gen{fmt.get('gen', 9)}",
        "description": fmt.get("description") or "",
        "status": "supported" if supported else "unsupported",
        "supported": bool(supported),
        "support": {
            "supported": bool(supported),
            "status": "supported" if supported else "unsupported",
            "engine": engine or "",
            "generatorReady": bool(supported),
        },
    }
    return entry


def _placeholder_entry(pid, label, category, reason, alternatives, status="unavailable", is_random=False, game_type="singles"):
    entry = {
        "id": pid,
        "name": label,
        "displayName": label,
        "label": label,
        "shortName": label.replace("[Gen 9] ", "").replace("[Gen 9 Champions] ", "").replace("[Champions] ", ""),
        "gen": 9,
        "gameCategory": _category_label(category),
        "gameType": game_type,
        "isRandom": is_random,
        "isChampions": category == "champions",
        "isNationalDex": "National Dex" in label,
        "isVGC": "VGC" in label,
        "rules": {},
        "ruleSummary": [],
        "ruleset": [],
        "banlist": [],
        "unbanlist": [],
        "restricted": [],
        "bannedPokemon": [],
        "bannedMoves": [],
        "bannedAbilities": [],
        "bannedItems": [],
        "bannedTags": [],
        "tierRestrictions": [],
        "bans": {"pokemon": [], "moves": [], "abilities": [], "items": [], "tiers": [], "tags": []},
        "availability": {
            "mode": "unavailable",
            "legalCount": 0,
            "restrictedCount": 0,
            "restrictedPokemon": [],
            "sample": [],
            "notes": [reason],
        },
        "specialMechanics": {},
        "mechanics": {},
        "allowTera": False,
        "allowMega": False,
        "allowZ": False,
        "allowDynamax": False,
        "allowAbilities": False,
        "allowItems": False,
        "maxTeamSize": 0,
        "pickedTeamSize": 0,
        "defaultLevel": 0,
        "maxLevel": 0,
        "evLimit": None,
        "mod": "",
        "description": reason,
        "status": status,
        "supported": False,
        "reason": reason,
        "alternatives": list(alternatives or []),
        "support": {
            "supported": False,
            "status": status,
            "engine": "unavailable" if status == "unavailable" else "unsupported",
            "generatorReady": False,
            "reason": reason,
            "alternatives": list(alternatives or []),
        },
    }
    return entry


def build_generator_catalog():
    """Build the deduplicated generator catalog from the central Showdown registry."""
    from engine.multiformat_generator import list_generator_formats

    reg = _load_registry()
    by_id = dict(reg["by_id"])
    supported_list = list_generator_formats()
    supported_ids = []
    labels = {}
    for item in supported_list:
        fid = item["id"]
        if fid not in supported_ids:
            supported_ids.append(fid)
        labels[fid] = item.get("label") or item.get("name") or fid

    entries = {}
    for fid in supported_ids:
        fmt = by_id.get(fid)
        if not fmt:
            continue
        entry = _base_entry(fmt, True, engine=_support_engine(fid, bool(fmt.get("isRandom"))), label=labels.get(fid))
        entry["support"]["notes"] = (
            "Generated with official Pokémon Showdown random team generation."
            if fmt.get("isRandom")
            else ("Validated with Pokémon Showdown TeamValidator and the format's real rules/stats."
                  if fid not in COMPOSITE_POOL_SOURCES
                  else "Composite stats pool filtered and validated against the official Showdown format rules.")
        )
        entries[fid] = entry

    # Legacy mandatory unavailable entries (never faked, always 400 on generation)
    mandatory_by_index = {e["index"]: e for e in MANDATORY_31_FORMATS}
    for idx in sorted(mandatory_by_index):
        m = mandatory_by_index[idx]
        if m.get("status") != "unavailable":
            continue
        pid = f"__unavailable_{idx}"
        grp = m.get("group", "Other Formats")
        cat = {
            "Singles": "gen9_singles",
            "Pokémon Champions": "champions",
            "Doubles": "doubles",
            "Random Battles": "other",
            "Other Formats": "other",
        }.get(grp, "other")
        label = m.get("requested_name") or pid
        gt = "doubles" if ("Doubles" in label or "VGC" in label) else "singles"
        entries[pid] = _placeholder_entry(
            pid, label, cat, m.get("reason") or "Not present in installed pokemon-showdown registry.",
            m.get("alternatives") or [], status="unavailable", is_random=False, game_type=gt,
        )

    for extra in EXTRA_UNAVAILABLE:
        entries[extra["id"]] = _placeholder_entry(
            extra["id"], extra["label"], extra["category"], extra["reason"], extra["alternatives"],
            status="unavailable",
            game_type="doubles" if "Doubles" in extra["label"] or "VGC" in extra["label"] else "singles",
        )

    for fid, meta in EXTRA_UNSUPPORTED_REAL.items():
        fmt = by_id.get(fid)
        if fmt:
            entry = _base_entry(fmt, False, engine="unsupported")
            entry["status"] = "unsupported"
            entry["supported"] = False
            entry["reason"] = meta["reason"]
            entry["alternatives"] = list(meta.get("alternatives") or [])
            entry["support"] = {
                "supported": False,
                "status": "unsupported",
                "engine": "unsupported",
                "generatorReady": False,
                "reason": meta["reason"],
                "alternatives": list(meta.get("alternatives") or []),
            }
            entries[fid] = entry

    # Category membership: non-overlapping primary categories, Popular as curated subset.
    category_lists = {
        "popular": [],
        "gen9_singles": [],
        "nationaldex": [],
        "champions": [],
        "doubles": [],
        "other": [],
    }
    category_of = {}

    def assign(cat_id, ids, allow_placeholders=True):
        for fid in ids:
            if fid not in entries:
                continue
            if not entries[fid].get("supported") and not allow_placeholders:
                continue
            if fid not in category_lists[cat_id]:
                category_lists[cat_id].append(fid)
            if cat_id != "popular":
                category_of[fid] = cat_id

    assign("popular", POPULAR_IDS, allow_placeholders=False)
    assign("gen9_singles", GEN9_SINGLES_IDS)
    assign("nationaldex", NATIONALDEX_IDS)
    assign("champions", CHAMPIONS_IDS)
    assign("doubles", DOUBLES_IDS)
    assign("other", OTHER_EXPLICIT_IDS)
    # Every remaining supported format falls into Other Formats (zero formats lost).
    for fid in supported_ids:
        if fid in category_of:
            continue
        if fid in entries and entries[fid].get("supported"):
            if fid not in category_lists["other"]:
                category_lists["other"].append(fid)
            category_of[fid] = "other"
    # Any unsupported extra (real registry placeholders) not assigned -> their declared category.
    for extra in EXTRA_UNAVAILABLE:
        if extra["id"] in entries and extra["id"] not in category_of:
            cid = extra["category"]
            if extra["id"] not in category_lists[cid]:
                category_lists[cid].append(extra["id"])
            category_of[extra["id"]] = cid
    for fid, meta in EXTRA_UNSUPPORTED_REAL.items():
        if fid in entries and fid not in category_of:
            cid = meta["category"]
            if fid not in category_lists[cid]:
                category_lists[cid].append(fid)
            category_of[fid] = cid

    # Annotate selector categories (and handle any leftover entries safely)
    for fid, entry in entries.items():
        if fid not in category_of:
            category_lists["other"].append(fid)
            category_of[fid] = "other"
        entry["primaryCategory"] = category_of[fid]
        entry["primaryCategoryLabel"] = _category_label(category_of[fid])
        cats = [category_of[fid]]
        if fid in category_lists["popular"]:
            cats.insert(0, "popular")
        entry["selectorCategories"] = cats
        if fid in category_lists["popular"]:
            entry["popularRank"] = category_lists["popular"].index(fid) + 1
        entry["categoryLabel"] = _category_label(category_of[fid])

    # Deduplicate / verify category IDs and build ordered format array (popular first)
    categories = []
    for cat in SELECTOR_CATEGORIES:
        ids = []
        seen = set()
        for fid in category_lists[cat["id"]]:
            if fid in entries and fid not in seen:
                seen.add(fid)
                ids.append(fid)
        c = dict(cat)
        c["formatIds"] = ids
        c["count"] = len(ids)
        c["supportedCount"] = sum(1 for fid in ids if entries[fid].get("supported"))
        categories.append(c)

    ordered_ids = []
    seen_ids = set()
    for cat in categories:
        for fid in cat["formatIds"]:
            if fid not in seen_ids:
                seen_ids.add(fid)
                ordered_ids.append(fid)
    for fid in entries:
        if fid not in seen_ids:
            seen_ids.add(fid)
            ordered_ids.append(fid)

    formats = [entries[fid] for fid in ordered_ids]
    supported_count = sum(1 for f in formats if f.get("supported"))
    unsupported_count = len(formats) - supported_count

    unavailable_requested = list(reg.get("unavailableRequested") or [])
    extra_labels = {u["label"] for u in unavailable_requested}
    for extra in EXTRA_UNAVAILABLE:
        if extra["label"] not in extra_labels:
            unavailable_requested.append({
                "label": extra["label"],
                "reason": extra["reason"],
            })
            extra_labels.add(extra["label"])

    return {
        "source": reg.get("source", "pokemon-showdown"),
        "packageVersion": reg.get("packageVersion", ""),
        "generatedAt": reg.get("generatedAt", ""),
        "categories": categories,
        "formats": formats,
        "totalFormats": len(formats),
        "supportedCount": supported_count,
        "unsupportedCount": unsupported_count,
        "unavailableRequested": unavailable_requested,
        "rules": {
            "uniqueFormatRecords": len({f["id"] for f in formats}) == len(formats),
            "categoriesOrder": [c["id"] for c in categories],
        },
    }


def get_generator_catalog():
    return build_generator_catalog()


def find_catalog_entry(format_id):
    """Find a catalog entry by ID (or unavailable requested label) for API validation."""
    raw = str(format_id or "").strip()
    if not raw:
        return None
    low = raw.lower()
    cat = get_generator_catalog()
    for f in cat["formats"]:
        if f["id"].lower() == low:
            return f
    for f in cat["formats"]:
        if str(f.get("label", "")).lower() == low or str(f.get("name", "")).lower() == low:
            return f
    return None


def get_catalog_categories():
    return list(build_generator_catalog()["categories"])
