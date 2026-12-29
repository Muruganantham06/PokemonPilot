"""Authoritative Online PvP Match Manager + SSE real-time push bus + turn/disconnect timers."""

import json
import queue
import threading
import time
import uuid
from pathlib import Path

from engine.node_runner import popen_node_script
import engine.pvp_matchmaker as mm
import engine.pvp_store as store

ROOT = Path(__file__).resolve().parent.parent
PVP_SCRIPT = ROOT / "pvp-match.js"
TURN_TIMEOUT_SEC = 90
DISCONNECT_GRACE_SEC = 45

_LOCK = threading.Lock()
_MATCHES = {}          # match_id -> _PvPMatchWorker
_USER_ACTIVE = {}      # account_id -> match_id
_SUBSCRIBERS = {}      # account_id -> list[queue.Queue]


def subscribe(account_id):
    q = queue.Queue(maxsize=64)
    with _LOCK:
        _SUBSCRIBERS.setdefault(account_id, []).append(q)
    return q


def unsubscribe(account_id, q):
    with _LOCK:
        arr = _SUBSCRIBERS.get(account_id)
        if arr and q in arr:
            arr.remove(q)
            if not arr:
                _SUBSCRIBERS.pop(account_id, None)


def push_event(account_id, event_type, data):
    with _LOCK:
        qs = list(_SUBSCRIBERS.get(account_id, []))
    msg = {"event": event_type, "data": data, "ts": time.time()}
    for q in qs:
        try:
            q.put_nowait(msg)
        except queue.Full:
            pass


def is_online(account_id):
    with _LOCK:
        return bool(_SUBSCRIBERS.get(account_id))


def get_active_match_id(account_id):
    with _LOCK:
        mid = _USER_ACTIVE.get(account_id)
        if mid and mid in _MATCHES and _MATCHES[mid].status != "finished":
            return mid
        return None


class _PvPMatchWorker:
    def __init__(self, match_id, format_id, mode, p1_ticket, p2_ticket):
        self.match_id = match_id
        self.format_id = format_id
        self.mode = mode
        self.p1 = {"id": p1_ticket["account_id"], "username": p1_ticket["username"], "rating": p1_ticket["rating"]}
        self.p2 = {"id": p2_ticket["account_id"], "username": p2_ticket["username"], "rating": p2_ticket["rating"]}
        self.status = "starting"
        self.started_at = time.time()
        self.turn_deadline = time.time() + TURN_TIMEOUT_SEC
        self.views = {"p1": None, "p2": None}
        self.last_error = {"p1": "", "p2": ""}
        self.saved = False
        self.rating_result = None
        self.last_turn = 0
        self.raw_protocol = ""
        self.full_log = []

        self.proc = popen_node_script(PVP_SCRIPT, cwd=ROOT)
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

        self._send({
            "cmd": "start",
            "format": format_id,
            "isRandom": "random" in format_id,
            "p1Name": self.p1["username"],
            "p2Name": self.p2["username"],
            "p1Team": p1_ticket["team"],
            "p2Team": p2_ticket["team"],
        })

    def _send(self, obj):
        if self.proc.poll() is None and self.proc.stdin:
            self.proc.stdin.write(json.dumps(obj) + "\n")
            self.proc.stdin.flush()

    def side_for(self, account_id):
        if account_id == self.p1["id"]:
            return "p1"
        if account_id == self.p2["id"]:
            return "p2"
        return None

    def _read_loop(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if msg.get("type") == "error":
                    side = msg.get("side")
                    if side in ("p1", "p2"):
                        self.last_error[side] = msg.get("message", "Invalid action.")
                        uid = self.p1["id"] if side == "p1" else self.p2["id"]
                        push_event(uid, "match_error", {"match_id": self.match_id, "error": self.last_error[side]})
                elif msg.get("type") == "views":
                    self.status = msg.get("status", self.status)
                    new_turn = int(msg.get("turn", 0) or 0)
                    if new_turn != self.last_turn:
                        self.last_turn = new_turn
                        self.turn_deadline = time.time() + TURN_TIMEOUT_SEC
                    self.views["p1"] = msg.get("p1")
                    self.views["p2"] = msg.get("p2")
                    self.raw_protocol = msg.get("rawProtocol", self.raw_protocol)
                    self.full_log = msg.get("log", self.full_log)

                    if self.status == "finished" and not self.saved:
                        self._finalize(msg.get("winnerSide", ""), "battle")
                    push_event(self.p1["id"], "match_state", self.view_for(self.p1["id"]))
                    push_event(self.p2["id"], "match_state", self.view_for(self.p2["id"]))
        except Exception:
            pass

    def _finalize(self, winner_side, reason="battle"):
        self.saved = True
        self.status = "finished"
        dur = max(1, int(time.time() - self.started_at))
        self.rating_result = store.record_completed_match(
            match_id=self.match_id,
            format_id=self.format_id,
            mode=self.mode,
            p1_account_id=self.p1["id"],
            p2_account_id=self.p2["id"],
            winner_side=winner_side,
            result_reason=reason,
            turns=self.last_turn,
            duration_sec=dur,
            battle_log=self.full_log,
            raw_protocol=self.raw_protocol,
        )
        with _LOCK:
            _USER_ACTIVE.pop(self.p1["id"], None)
            _USER_ACTIVE.pop(self.p2["id"], None)
        try:
            self._send({"cmd": "quit"})
        except Exception:
            pass

    def view_for(self, account_id):
        side = self.side_for(account_id)
        if not side:
            return None
        opp_key = "p2" if side == "p1" else "p1"
        me_meta = self.p1 if side == "p1" else self.p2
        opp_meta = self.p2 if side == "p1" else self.p1
        base = self.views.get(side) or {"side": side, "status": self.status, "turn": self.last_turn}
        return {
            **base,
            "match_id": self.match_id,
            "mode": self.mode,
            "format": self.format_id,
            "me": {**me_meta, "online": is_online(me_meta["id"])},
            "opp": {**opp_meta, "online": is_online(opp_meta["id"])},
            "turn_remaining_sec": max(0, int(self.turn_deadline - time.time())),
            "rating_result": self.rating_result,
            "error": self.last_error.get(side) or None,
        }

    def submit_action(self, account_id, action):
        side = self.side_for(account_id)
        if not side:
            raise ValueError("You are not a participant in this match.")
        if self.status == "finished":
            raise ValueError("Match has already finished.")
        self.last_error[side] = ""
        self._send({"cmd": "act", "side": side, "action": action})
        # Wait briefly for node stream to emit updated views
        time.sleep(0.15)
        return self.view_for(account_id)

    def forfeit(self, account_id):
        side = self.side_for(account_id)
        if not side:
            raise ValueError("You are not a participant in this match.")
        if self.status == "finished":
            return self.view_for(account_id)
        self._send({"cmd": "forcelose", "side": side})
        time.sleep(0.2)
        if not self.saved:
            opp = "p2" if side == "p1" else "p1"
            self._finalize(opp, "forfeit")
            push_event(self.p1["id"], "match_state", self.view_for(self.p1["id"]))
            push_event(self.p2["id"], "match_state", self.view_for(self.p2["id"]))
        return self.view_for(account_id)


def create_match_from_pair(p1_ticket, p2_ticket):
    mid = f"pvp_{uuid.uuid4().hex[:10]}"
    worker = _PvPMatchWorker(mid, p1_ticket["format"], p1_ticket["mode"], p1_ticket, p2_ticket)
    with _LOCK:
        _MATCHES[mid] = worker
        _USER_ACTIVE[p1_ticket["account_id"]] = mid
        _USER_ACTIVE[p2_ticket["account_id"]] = mid
    # Notify both real players immediately!
    time.sleep(0.25)
    push_event(p1_ticket["account_id"], "match_found", worker.view_for(p1_ticket["account_id"]))
    push_event(p2_ticket["account_id"], "match_found", worker.view_for(p2_ticket["account_id"]))
    return worker


def get_match(match_id):
    with _LOCK:
        return _MATCHES.get(match_id)


def _janitor_loop():
    """Background daemon expiring 30s matchmaking queues (no fake bot matches!)."""
    while True:
        time.sleep(1.0)
        for exp in mm.cleanup_expired():
            push_event(exp["account_id"], "queue_timeout", {
                "status": "timeout",
                "format": exp["format"],
                "message": "No Opponent Found within 30 seconds. Retry or cancel.",
            })


threading.Thread(target=_janitor_loop, daemon=True).start()
