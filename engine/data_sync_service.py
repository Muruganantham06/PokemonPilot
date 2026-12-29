import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

import engine.history_store as history_store
from engine.data_updater import BASE_URL, DATA_DIR, SNAPSHOT_DIR, atomic_write_json, download_json

_SYNC_LOCK = threading.Lock()
_RUNNING = False

SYNC_FORMATS = ["gen9ou", "gen9nationaldex", "gen9uu", "gen9ubers", "gen9doublesou"]


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _connect():
    history_store.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(history_store.DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS data_sync_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            format_id TEXT NOT NULL,
            dataset TEXT NOT NULL,
            status TEXT NOT NULL,
            sha256 TEXT DEFAULT '',
            records INTEGER NOT NULL DEFAULT 0,
            message TEXT DEFAULT ''
        )
    """)
    conn.commit()
    return conn


def _sha256_of(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _validate_dataset(dataset, data):
    if dataset == "stats":
        if not isinstance(data, dict) or not isinstance(data.get("pokemon"), dict) or len(data["pokemon"]) < 10:
            raise ValueError("Stats JSON invalid or fewer than 10 Pokémon tracked.")
        return len(data["pokemon"])
    if dataset == "teams":
        if not isinstance(data, list) or len(data) == 0:
            raise ValueError("Sample teams JSON must be a non-empty list.")
        return len(data)
    if not isinstance(data, (dict, list)):
        raise ValueError("Unexpected dataset JSON structure.")
    return len(data)


def _record_log(format_id, dataset, status, sha="", records=0, message=""):
    with _SYNC_LOCK:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO data_sync_logs (created_at, format_id, dataset, status, sha256, records, message) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_now_iso(), str(format_id), str(dataset), str(status), str(sha), int(records or 0), str(message or "")[:400]),
            )
            conn.commit()
        finally:
            conn.close()


def sync_single_dataset(format_id, dataset="stats", fetcher=None):
    """
    Download, validate, SHA-256 compare, snapshot, and atomically replace a dataset.
    Preserves previous valid dataset on ANY download or validation failure (safe rollback).
    """
    fmt = str(format_id).strip().lower()
    current_path = DATA_DIR / dataset / f"{fmt}.json"
    old_sha = ""
    if current_path.exists():
        try:
            old_sha = _sha256_of(json.loads(current_path.read_text(encoding="utf-8")))
        except Exception:
            old_sha = ""

    url = f"{BASE_URL}/{dataset}/{fmt}.json"
    try:
        fn = fetcher or download_json
        data = fn(url)
        records = _validate_dataset(dataset, data)
        new_sha = _sha256_of(data)
        if old_sha and old_sha == new_sha:
            _record_log(fmt, dataset, "unchanged", new_sha, records, "Matches current validated snapshot.")
            return {"format": fmt, "dataset": dataset, "status": "unchanged", "sha256": new_sha, "records": records}

        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        snap_path = SNAPSHOT_DIR / fmt / f"{dataset}_{ts}.json"
        atomic_write_json(snap_path, data)
        atomic_write_json(current_path, data)
        _record_log(fmt, dataset, "updated", new_sha, records, f"Saved snapshot {snap_path.name}")
        return {"format": fmt, "dataset": dataset, "status": "updated", "sha256": new_sha, "records": records, "snapshot": snap_path.name}
    except Exception as exc:
        _record_log(fmt, dataset, "failed_retained_previous", old_sha, 0, f"Retained previous valid dataset: {exc}")
        return {"format": fmt, "dataset": dataset, "status": "failed_retained_previous", "error": str(exc), "retained_previous": current_path.exists()}


def run_sync_cycle(formats=None):
    global _RUNNING
    if _RUNNING:
        return {"status": "already_running", "results": []}
    _RUNNING = True
    try:
        results = [sync_single_dataset(fmt, "stats") for fmt in (formats or SYNC_FORMATS)]
        return {"status": "completed", "completed_at": _now_iso(), "results": results}
    finally:
        _RUNNING = False


def start_sync_background(formats=None):
    if _RUNNING:
        return False
    t = threading.Thread(target=run_sync_cycle, args=(formats,), daemon=True)
    t.start()
    return True


def get_sync_status(limit=25):
    with _SYNC_LOCK:
        conn = _connect()
        try:
            logs = conn.execute("SELECT * FROM data_sync_logs ORDER BY id DESC LIMIT ?", (max(1, min(100, int(limit))),)).fetchall()
            last_ok = conn.execute(
                "SELECT created_at, format_id, dataset, sha256 FROM data_sync_logs WHERE status IN ('updated','unchanged') ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return {
                "running": _RUNNING,
                "tracked_formats": SYNC_FORMATS,
                "source": "data.pkmn.cc (Smogon Usage Statistics)",
                "last_successful_update": dict(last_ok) if last_ok else None,
                "history": [dict(r) for r in logs],
            }
        finally:
            conn.close()
