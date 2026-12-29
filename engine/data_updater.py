
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import requests


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "competitive"
SNAPSHOT_DIR = DATA_DIR / "snapshots"
METADATA_DIR = DATA_DIR / "metadata"

BASE_URL = "https://data.pkmn.cc"

FORMATS = {
    "gen9ou": "Gen 9 OU",
    "gen9nationaldex": "National Dex OU",
}

DATASETS = {
    "teams": True,
    "stats": False,
    "sets": False,
    "analyses": False,
}

HEADERS = {
    "User-Agent": "PokemonPilot/0.1 (local competitive research project)"
}

TIMEOUT = 60


def current_time():
    return datetime.now(timezone.utc).isoformat()


def atomic_write_json(path, data):
    """Write JSON safely without leaving a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary_path = tempfile.mkstemp(
        dir=path.parent,
        suffix=".tmp"
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)

        os.replace(temporary_path, path)

    except Exception:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)
        raise


def download_json(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=TIMEOUT
    )

    response.raise_for_status()

    data = response.json()

    if not isinstance(data, (dict, list)):
        raise ValueError("Unexpected JSON structure")

    return data


def update_format(format_id, format_name):
    print(f"\nUpdating {format_name} ({format_id})")

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d_%H%M%S"
    )

    report = {
        "format": format_id,
        "format_name": format_name,
        "updated_at": current_time(),
        "datasets": {}
    }

    for dataset, required in DATASETS.items():
        url = f"{BASE_URL}/{dataset}/{format_id}.json"

        print(f"  Downloading {dataset}...")

        try:
            data = download_json(url)

            # Sample teams must contain a list of teams.
            if dataset == "teams":
                if not isinstance(data, list):
                    raise ValueError("Sample teams should be a JSON list")

                if not data:
                    raise ValueError("Sample team list is empty")

            # Save a timestamped snapshot.
            snapshot_path = (
                SNAPSHOT_DIR
                / format_id
                / f"{dataset}_{timestamp}.json"
            )

            atomic_write_json(snapshot_path, data)

            # Save the current version used by the engine.
            current_path = (
                DATA_DIR
                / dataset
                / f"{format_id}.json"
            )

            atomic_write_json(current_path, data)

            report["datasets"][dataset] = {
                "status": "updated",
                "url": url,
                "snapshot": str(snapshot_path.relative_to(ROOT)),
                "records": len(data) if isinstance(data, list) else len(data)
            }

            print(f"  SUCCESS: {dataset}")

        except Exception as error:
            status = "failed" if required else "unavailable"

            report["datasets"][dataset] = {
                "status": status,
                "url": url,
                "error": str(error)
            }

            print(f"  {status.upper()}: {dataset} - {error}")

    report["completed_at"] = current_time()

    metadata_path = (
        METADATA_DIR / f"{format_id}_update.json"
    )

    atomic_write_json(metadata_path, report)

    teams_status = report["datasets"]["teams"]["status"]

    report["overall_status"] = (
        "success" if teams_status == "updated"
        else "failed"
    )

    return report


def update_all():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    METADATA_DIR.mkdir(parents=True, exist_ok=True)

    results = {
        "started_at": current_time(),
        "formats": {}
    }

    for format_id, format_name in FORMATS.items():
        results["formats"][format_id] = update_format(
            format_id,
            format_name
        )

    results["completed_at"] = current_time()

    return results


def get_update_status():
    status = {
        "formats": {},
        "checked_at": current_time()
    }

    for format_id in FORMATS:
        metadata_path = (
            METADATA_DIR / f"{format_id}_update.json"
        )

        if metadata_path.exists():
            try:
                with open(metadata_path, "r", encoding="utf-8") as file:
                    status["formats"][format_id] = json.load(file)
            except (OSError, json.JSONDecodeError):
                status["formats"][format_id] = {
                    "error": "Could not read update metadata"
                }
        else:
            status["formats"][format_id] = {
                "status": "not_downloaded"
            }

    return status


if __name__ == "__main__":
    result = update_all()
    print("\n========== UPDATE SUMMARY ==========")
    print(json.dumps(result, indent=2))
