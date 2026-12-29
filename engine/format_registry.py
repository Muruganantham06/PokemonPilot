import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORMATS_FILE = ROOT / "data" / "showdown-formats.json"

_CACHE = None


def _load():
    global _CACHE
    if _CACHE is None:
        if not FORMATS_FILE.exists():
            raise FileNotFoundError(
                f"Format registry missing: {FORMATS_FILE}. Run `node export-formats.js` first."
            )
        with FORMATS_FILE.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        by_id = {fmt["id"]: fmt for fmt in raw.get("formats", [])}
        _CACHE = {
            "source": raw.get("source", "pokemon-showdown"),
            "packageVersion": raw.get("packageVersion", ""),
            "totalFormats": raw.get("totalFormats", len(by_id)),
            "generatedAt": raw.get("generatedAt", ""),
            "categories": raw.get("categories", []),
            "formats": raw.get("formats", []),
            "by_id": by_id,
            "unavailableRequested": raw.get("unavailableRequested", []),
        }
    return _CACHE


def normalize_format_id(format_id):
    low = str(format_id or "gen9ou").strip().lower().replace(" ", "")
    if low == "nationaldex":
        return "gen9nationaldex"
    return low


def format_exists(format_id):
    return normalize_format_id(format_id) in _load()["by_id"]


def get_format(format_id):
    return _load()["by_id"].get(normalize_format_id(format_id))


def get_categories():
    return list(_load()["categories"])


def get_unavailable_requested():
    return list(_load()["unavailableRequested"])


def get_format_capabilities(format_id):
    fmt = get_format(format_id)
    if not fmt:
        return None
    return dict(fmt.get("capabilities", {}))


def get_format_rules(format_id):
    fmt = get_format(format_id)
    if not fmt:
        return None
    return {
        "id": fmt["id"],
        "name": fmt["name"],
        "gen": fmt.get("gen", 9),
        "gameType": fmt.get("gameType", "singles"),
        "isRandom": bool(fmt.get("isRandom")),
        "rules": dict(fmt.get("rules") or {}),
        "ruleset": list(fmt.get("ruleset") or []),
        "banlist": list(fmt.get("banlist") or []),
        "unbanlist": list(fmt.get("unbanlist") or []),
        "restricted": list(fmt.get("restricted") or []),
        "capabilities": dict(fmt.get("capabilities") or {}),
    }


def list_formats(category=None, q=None, game_type=None, gen=None, constructed_only=False):
    data = _load()
    cat = str(category or "").strip().lower()
    query = str(q or "").strip().lower()
    gt = str(game_type or "").strip().lower()
    gen_num = int(gen) if gen not in (None, "", "all") else None

    out = []
    for fmt in data["formats"]:
        if cat and cat != "all" and cat not in (fmt.get("categories") or []):
            continue
        if gt and fmt.get("gameType", "").lower() != gt:
            continue
        if gen_num is not None and int(fmt.get("gen", 9)) != gen_num:
            continue
        if constructed_only and fmt.get("isRandom"):
            continue
        if query:
            hay = " ".join([
                fmt.get("id", ""),
                fmt.get("name", ""),
                fmt.get("shortName", ""),
                fmt.get("description", ""),
                " ".join(fmt.get("categories", [])),
            ]).lower()
            if query not in hay:
                continue
        out.append(fmt)
    return out


def get_registry_payload(category=None, q=None, game_type=None, gen=None, constructed_only=False):
    data = _load()
    formats = list_formats(
        category=category,
        q=q,
        game_type=game_type,
        gen=gen,
        constructed_only=constructed_only,
    )
    return {
        "source": data["source"],
        "packageVersion": data["packageVersion"],
        "totalFormats": data["totalFormats"],
        "filteredCount": len(formats),
        "categories": data["categories"],
        "formats": formats,
        "unavailableRequested": data["unavailableRequested"],
    }
