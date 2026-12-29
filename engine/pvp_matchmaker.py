"""Real-time human-vs-human matchmaking queue (30s window, expanding Elo range, NO bots!)."""

import threading
import time

QUEUE_TIMEOUT_SEC = 30.0
BASE_RATING_RANGE = 150
RANGE_STEP = 100
RANGE_STEP_EVERY_SEC = 5.0
MAX_RATING_RANGE = 800

_LOCK = threading.Lock()
_QUEUE = {}  # account_id -> ticket dict


def _allowed_rating_diff(wait_sec):
    steps = int(max(0.0, wait_sec) // RANGE_STEP_EVERY_SEC)
    return min(MAX_RATING_RANGE, BASE_RATING_RANGE + steps * RANGE_STEP)


def cleanup_expired(now=None):
    """Expire tickets past 30s and return list of expired tickets."""
    now = time.monotonic() if now is None else now
    expired = []
    with _LOCK:
        for aid in list(_QUEUE.keys()):
            if now >= _QUEUE[aid]["expires_at"]:
                expired.append(_QUEUE.pop(aid))
    return expired


def join_queue(account, format_id, mode, team, timeout_sec=QUEUE_TIMEOUT_SEC):
    """
    Place a real authenticated player into the matchmaking queue.
    Immediately returns (matched_pair_or_None, ticket_dict).
    NEVER matches a player against themselves or against a bot!
    """
    now = time.monotonic()
    aid = account["id"]
    fmt = str(format_id or "gen9ou").strip().lower()
    mode = "casual" if str(mode or "ranked").lower() == "casual" else "ranked"
    rating = int(account.get("rating", 1000))

    with _LOCK:
        # Expire stale tickets first
        for k in list(_QUEUE.keys()):
            if now >= _QUEUE[k]["expires_at"]:
                _QUEUE.pop(k)

        # Prevent duplicate queue entry
        if aid in _QUEUE:
            existing = _QUEUE[aid]
            return None, _public_ticket(existing, now)

        # Search for best compatible real human opponent
        best_id = None
        best_diff = 10**9
        for cand_id, cand in _QUEUE.items():
            if cand_id == aid:
                continue
            if cand["format"] != fmt or cand["mode"] != mode:
                continue
            diff = abs(rating - cand["rating"])
            if mode == "ranked":
                wait_c = now - cand["joined_at"]
                if diff > max(_allowed_rating_diff(0.0), _allowed_rating_diff(wait_c)):
                    continue
            if diff < best_diff:
                best_diff = diff
                best_id = cand_id

        ticket = {
            "account_id": aid,
            "username": account["username"],
            "rating": rating,
            "format": fmt,
            "mode": mode,
            "team": team,
            "joined_at": now,
            "expires_at": now + float(timeout_sec),
        }

        if best_id is not None:
            opp = _QUEUE.pop(best_id)
            return (opp, ticket), None

        _QUEUE[aid] = ticket
        return None, _public_ticket(ticket, now)


def get_ticket_status(account_id):
    now = time.monotonic()
    with _LOCK:
        t = _QUEUE.get(account_id)
        if not t:
            return None
        if now >= t["expires_at"]:
            _QUEUE.pop(account_id, None)
            return {"status": "timeout", "remaining_sec": 0}
        return _public_ticket(t, now)


def cancel_queue(account_id):
    with _LOCK:
        removed = _QUEUE.pop(account_id, None)
        return removed is not None


def queue_count(format_id=None):
    cleanup_expired()
    with _LOCK:
        if not format_id:
            return len(_QUEUE)
        fl = str(format_id).lower()
        return sum(1 for t in _QUEUE.values() if t["format"] == fl)


def _public_ticket(t, now):
    rem = max(0, int(round(t["expires_at"] - now)))
    return {
        "status": "searching",
        "account_id": t["account_id"],
        "username": t["username"],
        "format": t["format"],
        "mode": t["mode"],
        "rating": t["rating"],
        "remaining_sec": rem,
        "rating_range": _allowed_rating_diff(now - t["joined_at"]) if t["mode"] == "ranked" else None,
    }


def reset_queue():
    with _LOCK:
        _QUEUE.clear()
