
import json
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data" / "competitive"

for format_id in ["gen9ou", "gen9nationaldex"]:
    print("\n" + "=" * 60)
    print("FORMAT:", format_id)
    print("=" * 60)

    for dataset in ["stats", "teams"]:
        path = DATA / dataset / f"{format_id}.json"
        print("\nDATASET:", dataset)

        if not path.exists():
            print("File missing")
            continue

        with open(path, encoding="utf-8") as file:
            data = json.load(file)

        print("Root type:", type(data).__name__)

        if isinstance(data, dict):
            print("Root keys:", list(data.keys())[:15])

            for key, value in list(data.items())[:2]:
                print("\nExample:", key)
                print(json.dumps(value, indent=2)[:2500])

        elif isinstance(data, list):
            print("Number of records:", len(data))

            if data:
                print(json.dumps(data[0], indent=2)[:2500])

print("\nInspection finished!")
