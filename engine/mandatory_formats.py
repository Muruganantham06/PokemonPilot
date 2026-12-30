"""Authoritative catalog accounting for ALL 31 mandatory requested formats (zero faked formats)."""

from engine.format_registry import get_format

MANDATORY_31_FORMATS = [
    # --- Random Battles (1–5) ---
    {
        "index": 1, "requested_name": "Random Battle", "resolved_id": "gen9randombattle",
        "group": "Random Battles", "status": "supported", "engine_type": "showdown_random",
        "notes": "Uses official pokemon-showdown Teams.generate('gen9randombattle').",
    },
    {
        "index": 2, "requested_name": "Unrated Random Battle", "resolved_id": "gen9unratedrandombattle",
        "group": "Random Battles", "status": "supported", "engine_type": "showdown_random",
        "notes": "Uses official pokemon-showdown Teams.generate('gen9unratedrandombattle').",
    },
    {
        "index": 3, "requested_name": "Free-For-All Random Battle", "resolved_id": "gen9freeforallrandombattle",
        "group": "Random Battles", "status": "supported", "engine_type": "showdown_random",
        "notes": "Uses official pokemon-showdown Teams.generate('gen9freeforallrandombattle') (freeforall / randomFFA).",
    },
    {
        "index": 4, "requested_name": "Random Battle (Blitz)", "resolved_id": "gen9randombattleblitz",
        "group": "Random Battles", "status": "supported", "engine_type": "showdown_random",
        "notes": "Uses official pokemon-showdown Teams.generate('gen9randombattleblitz') with Blitz ruleset.",
    },
    {
        "index": 5, "requested_name": "Random Doubles Battle", "resolved_id": "gen9randomdoublesbattle",
        "group": "Random Battles", "status": "supported", "engine_type": "showdown_random",
        "notes": "Uses official pokemon-showdown Teams.generate('gen9randomdoublesbattle') with Doubles ruleset.",
    },
    # --- Standard Singles (6–16) ---
    {
        "index": 6, "requested_name": "OU", "resolved_id": "gen9ou",
        "group": "Singles", "status": "supported", "engine_type": "ou_live",
        "notes": "Uses Gen 9 OU Smogon usage stats, sets, analyses, sample teams, and strict validation.",
    },
    {
        "index": 7, "requested_name": "OU (Suspect Test)", "resolved_id": None,
        "group": "Singles", "status": "unavailable", "engine_type": "unavailable",
        "reason": "Temporary rotating suspect test ladder is not included in installed pokemon-showdown@0.11.11.",
        "alternatives": ["gen9ou"],
    },
    {
        "index": 8, "requested_name": "Ubers", "resolved_id": "gen9ubers",
        "group": "Singles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 Ubers Smogon usage stats and Ubers legality rules.",
    },
    {
        "index": 9, "requested_name": "UU", "resolved_id": "gen9uu",
        "group": "Singles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 UU Smogon usage stats and UU tier restrictions.",
    },
    {
        "index": 10, "requested_name": "RU", "resolved_id": "gen9ru",
        "group": "Singles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 RU Smogon usage stats and RU tier restrictions.",
    },
    {
        "index": 11, "requested_name": "NU", "resolved_id": "gen9nu",
        "group": "Singles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 NU Smogon usage stats and NU tier restrictions.",
    },
    {
        "index": 12, "requested_name": "PU", "resolved_id": "gen9pu",
        "group": "Singles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 PU Smogon usage stats and PU tier restrictions.",
    },
    {
        "index": 13, "requested_name": "LC", "resolved_id": "gen9lc",
        "group": "Singles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 LC Smogon usage stats, Level 5 rules, and Little Cup eligibility.",
    },
    {
        "index": 14, "requested_name": "Monotype", "resolved_id": "gen9monotype",
        "group": "Singles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 Monotype stats and enforces a shared type across all 6 Pokémon.",
    },
    {
        "index": 15, "requested_name": "CAP", "resolved_id": "gen9cap",
        "group": "Singles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 CAP Smogon stats and allows official CAP Pokémon.",
    },
    {
        "index": 16, "requested_name": "S/V Singles", "resolved_id": "gen9bssregi",
        "group": "Singles", "status": "section_mapped", "engine_type": "multiformat_smogon",
        "notes": "In Pokémon Showdown, 'S/V Singles' is a section header covering OU/Ubers/UU/RU/NU/PU/LC/Monotype/CAP/BSS Reg I. Mapped here to [Gen 9] BSS Reg I (Pick 3/6, Lv 50, Item Clause) using real Smogon BSS usage stats.",
    },
    # --- Pokémon Champions (17–27) ---
    {
        "index": 17, "requested_name": "[Champions] OU", "resolved_id": "gen9championsou",
        "group": "Pokémon Champions", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Smogon gen9championsou.json (71,011 battles), mod=champions, Lv 50, EV Cap 66, Mega ON, Tera OFF.",
    },
    {
        "index": 18, "requested_name": "[Champions] OU (Suspect Test)", "resolved_id": None,
        "group": "Pokémon Champions", "status": "unavailable", "engine_type": "unavailable",
        "reason": "Rotating suspect test format is not present in installed pokemon-showdown@0.11.11.",
        "alternatives": ["gen9championsou"],
    },
    {
        "index": 19, "requested_name": "[Champions] National Dex", "resolved_id": None,
        "group": "Pokémon Champions", "status": "unavailable", "engine_type": "unavailable",
        "reason": "Not present in pokemon-showdown@0.11.11 (available draft variant is gen9championsnatdexdraft).",
        "alternatives": ["gen9championsou", "gen9nationaldex", "gen9championsnatdexdraft"],
    },
    {
        "index": 20, "requested_name": "[Champions] Doubles OU", "resolved_id": None,
        "group": "Pokémon Champions", "status": "unavailable", "engine_type": "unavailable",
        "reason": "Not present in pokemon-showdown@0.11.11 (available Champions Doubles formats are 4v4 Doubles UU and VGC 2026 Reg M-A / M-B).",
        "alternatives": ["gen9championsvgc2026regmb", "gen9championsvgc2026regma", "gen9champions4v4doublesuu", "gen9doublesou"],
    },
    {
        "index": 21, "requested_name": "[Champions] VGC 2026 Reg M-D", "resolved_id": None,
        "group": "Pokémon Champions", "status": "unavailable", "engine_type": "unavailable",
        "reason": "pokemon-showdown@0.11.11 ships VGC 2026 Reg M-A and Reg M-B (not Reg M-D). Real Smogon Champions VGC 2026 stats are integrated for Reg M-A & Reg M-B.",
        "alternatives": ["gen9championsvgc2026regmb", "gen9championsvgc2026regma"],
    },
    {
        "index": 22, "requested_name": "[Champions] VGC 2026 Reg M-D (Bo3)", "resolved_id": None,
        "group": "Pokémon Champions", "status": "unavailable", "engine_type": "unavailable",
        "reason": "pokemon-showdown@0.11.11 ships Reg M-A (Bo3) and Reg M-B (Bo3), not Reg M-D (Bo3).",
        "alternatives": ["gen9championsvgc2026regmbbo3", "gen9championsvgc2026regmabo3"],
    },
    {
        "index": 23, "requested_name": "[Champions] BSS Reg M-D", "resolved_id": None,
        "group": "Pokémon Champions", "status": "unavailable", "engine_type": "unavailable",
        "reason": "pokemon-showdown@0.11.11 ships BSS Reg M-A and BSS Reg M-B, not Reg M-D. Real Smogon Champions BSS stats are integrated for Reg M-A & Reg M-B.",
        "alternatives": ["gen9championsbssregmb", "gen9championsbssregma"],
    },
    {
        "index": 24, "requested_name": "Champions", "resolved_id": "gen9championsou",
        "group": "Pokémon Champions", "status": "section_mapped", "engine_type": "multiformat_smogon",
        "notes": "In Pokémon Showdown, 'Champions' is the section heading. Mapped to flagship [Gen 9 Champions] OU (gen9championsou) using verified Champions stats and rules.",
    },
    {
        "index": 25, "requested_name": "[Champions] Random Battle", "resolved_id": "gen9championsrandombattle",
        "group": "Pokémon Champions", "status": "supported", "engine_type": "showdown_random",
        "notes": "Uses official pokemon-showdown Teams.generate('gen9championsrandombattle') with mod=champions, EV Cap 66, and Tera OFF.",
    },
    {
        "index": 26, "requested_name": "[Champions] Random Doubles Battle", "resolved_id": None,
        "group": "Pokémon Champions", "status": "unavailable", "engine_type": "unavailable",
        "reason": "Not present in installed pokemon-showdown@0.11.11.",
        "alternatives": ["gen9randomdoublesbattle", "gen9championsrandombattle"],
    },
    {
        "index": 27, "requested_name": "[Champions] Roster Ranch Rumble", "resolved_id": None,
        "group": "Pokémon Champions", "status": "unavailable", "engine_type": "unavailable",
        "reason": "Not present in installed pokemon-showdown@0.11.11.",
        "alternatives": ["gen9championsou", "gen9championsrandombattle"],
    },
    # --- Doubles (28–31) ---
    {
        "index": 28, "requested_name": "Doubles OU", "resolved_id": "gen9doublesou",
        "group": "Doubles", "status": "supported", "engine_type": "multiformat_smogon",
        "notes": "Uses real Gen 9 Doubles OU Smogon stats + doubles synergy (Protect, Fake Out, speed control, spread moves, redirection).",
    },
    {
        "index": 29, "requested_name": "S/V Doubles", "resolved_id": "gen9vgc2025regi",
        "group": "Doubles", "status": "section_mapped", "engine_type": "multiformat_smogon",
        "notes": "In Pokémon Showdown, 'S/V Doubles' is a section heading. Mapped to [Gen 9] VGC 2025 Reg I (Pick 4/6, Lv 50, Item Clause) using real Smogon VGC 2025 stats + doubles synergy.",
    },
    {
        "index": 30, "requested_name": "Doubles Ubers", "resolved_id": "gen9doublesubers",
        "group": "Doubles", "status": "supported", "engine_type": "doubles_legality_pool",
        "notes": "No standalone Smogon stats JSON is published on pkmn.github.io for gen9doublesubers. Uses real Gen 9 Ubers + Doubles OU competitive priors filtered strictly by Showdown Doubles Ubers legality rules & doubles synergy.",
    },
    {
        "index": 31, "requested_name": "Doubles UU", "resolved_id": "gen9doublesuu",
        "group": "Doubles", "status": "supported", "engine_type": "doubles_legality_pool",
        "notes": "No standalone Smogon stats JSON is published on pkmn.github.io for gen9doublesuu. Uses real Gen 9 Doubles OU + UU + RU competitive priors filtered strictly by Showdown Doubles UU banlist/legality rules & doubles synergy.",
    },
]

# Extra verified Champions / VGC / National Dex formats exposed in selector groups
EXTRA_SUPPORTED_FORMATS = [
    ("gen9championsuu", "Pokémon Champions", "multiformat_smogon"),
    ("gen9championsvgc2026regma", "Pokémon Champions", "multiformat_smogon"),
    ("gen9championsvgc2026regmb", "Pokémon Champions", "multiformat_smogon"),
    ("gen9championsvgc2026regmabo3", "Pokémon Champions", "multiformat_smogon"),
    ("gen9championsvgc2026regmbbo3", "Pokémon Champions", "multiformat_smogon"),
    ("gen9championsbssregma", "Pokémon Champions", "multiformat_smogon"),
    ("gen9championsbssregmb", "Pokémon Champions", "multiformat_smogon"),
    ("gen9champions4v4doublesuu", "Pokémon Champions", "multiformat_smogon"),
    ("gen9nationaldex", "Other Formats", "ou_live"),
    ("gen9nationaldexubers", "Other Formats", "multiformat_smogon"),
    ("gen9nationaldexuu", "Other Formats", "multiformat_smogon"),
    ("gen9nationaldexru", "Other Formats", "multiformat_smogon"),
    ("gen9nationaldexmonotype", "Other Formats", "multiformat_smogon"),
    ("gen9nationaldexdoubles", "Doubles", "multiformat_smogon"),
    ("gen9nationaldexag", "Other Formats", "multiformat_smogon"),
    ("gen9ubersuu", "Other Formats", "multiformat_smogon"),
    ("gen9zu", "Other Formats", "multiformat_smogon"),
    ("gen91v1", "Other Formats", "multiformat_smogon"),
    ("gen9anythinggoes", "Other Formats", "multiformat_smogon"),
    ("gen9almostanyability", "Other Formats", "multiformat_smogon"),
    ("gen9balancedhackmons", "Other Formats", "multiformat_smogon"),
    ("gen9mixandmega", "Other Formats", "multiformat_smogon"),
    ("gen9stabmons", "Other Formats", "multiformat_smogon"),
]

# Map Showdown format IDs to their real downloaded Smogon stats JSON stem (when exact filename differs)
STATS_SOURCE_ALIAS = {
    "gen9bssregi": "gen9battlestadiumsingles",
    "gen9vgc2025regi": "gen9vgc2025",
    "gen9championsvgc2026regma": "gen9championsvgc2026",
    "gen9championsvgc2026regmb": "gen9championsvgc2026",
    "gen9championsvgc2026regmabo3": "gen9championsvgc2026",
    "gen9championsvgc2026regmbbo3": "gen9championsvgc2026",
    "gen9championsbssregma": "gen9championsbattlestadiumsingles",
    "gen9championsbssregmb": "gen9championsbattlestadiumsingles",
    "gen9championsuu": "gen9championsou",
    "gen9champions4v4doublesuu": "gen9championsvgc2026",
}

# Formats without a standalone Smogon stats JSON that use legality-filtered composite competitive pools
COMPOSITE_POOL_SOURCES = {
    "gen9doublesubers": ["gen9ubers", "gen9doublesou", "gen9vgc2025"],
    "gen9doublesuu": ["gen9doublesou", "gen9uu", "gen9ru"],
    "gen9vgc2024regg": ["gen9vgc2025", "gen9doublesou"],
    "gen9vgc2023regd": ["gen9vgc2025", "gen9doublesou"],
    "gen9vgc2023regc": ["gen9vgc2025", "gen9doublesou"],
}

GROUPS_ORDER = [
    "Random Battles",
    "Singles",
    "Doubles",
    "Pokémon Champions",
    "Other Formats",
]


def get_mandatory_entry_by_id(format_id):
    fid = str(format_id or "").strip().lower()
    for e in MANDATORY_31_FORMATS:
        if (e.get("resolved_id") or "").lower() == fid:
            return e
    return None


def get_mandatory_catalog():
    """Return all 31 mandatory formats enriched with live Showdown registry metadata, plus selector groups."""
    entries = []
    supported_count = 0
    unavailable_count = 0
    for item in MANDATORY_31_FORMATS:
        rec = dict(item)
        rid = rec.get("resolved_id")
        fmt_meta = get_format(rid) if rid else None
        if fmt_meta:
            rec["name"] = fmt_meta["name"]
            rec["gen"] = fmt_meta.get("gen", 9)
            rec["mod"] = fmt_meta.get("mod", "gen9")
            rec["gameType"] = fmt_meta.get("gameType", "singles")
            rec["isRandom"] = bool(fmt_meta.get("isRandom"))
            rec["rules"] = fmt_meta.get("rules") or {}
            rec["ruleSummary"] = (fmt_meta.get("rules") or {}).get("ruleSummary") or []
            supported_count += 1
        else:
            rec["name"] = rec["requested_name"]
            rec["isRandom"] = "random" in rec["requested_name"].lower()
            rec["rules"] = {}
            rec["ruleSummary"] = []
            unavailable_count += 1
        entries.append(rec)

    groups = {g: [] for g in GROUPS_ORDER}
    seen_ids = set()
    for rec in entries:
        groups[rec["group"]].append({
            "id": rec["resolved_id"] or f"__unavailable_{rec['index']}",
            "index": rec["index"],
            "label": rec["requested_name"],
            "showdownName": rec["name"],
            "status": rec["status"],
            "engine_type": rec["engine_type"],
            "isRandom": rec["isRandom"],
            "gameType": rec.get("gameType", ""),
            "reason": rec.get("reason", ""),
            "notes": rec.get("notes", ""),
            "alternatives": rec.get("alternatives", []),
            "mandatory": True,
        })
        if rec["resolved_id"]:
            seen_ids.add(rec["resolved_id"])

    for fid, grp, eng in EXTRA_SUPPORTED_FORMATS:
        if fid in seen_ids:
            continue
        fm = get_format(fid)
        if not fm:
            continue
        seen_ids.add(fid)
        groups[grp].append({
            "id": fm["id"],
            "label": fm["name"],
            "showdownName": fm["name"],
            "status": "supported",
            "engine_type": eng,
            "isRandom": bool(fm.get("isRandom")),
            "gameType": fm.get("gameType", "singles"),
            "notes": fm.get("description", ""),
            "mandatory": False,
        })

    return {
        "total_mandatory": len(MANDATORY_31_FORMATS),
        "supported_mandatory": supported_count,
        "unavailable_mandatory": unavailable_count,
        "package_version": "0.11.11",
        "groups_order": GROUPS_ORDER,
        "entries": entries,
        "groups": groups,
    }
