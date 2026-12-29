
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

FORMATS = ["gen9ou", "gen9nationaldex"]


def load_json(path):
    if not path.exists():
        print("NOT FOUND:", path)
        return None

    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def print_usage_record(name, record):
    print("\nPokemon:", name)
    print("Available fields:", list(record.keys()))

    for field in ["usage", "viability", "abilities"]:
        if field in record:
            print(field + ":", record[field])

    for field in ["items", "moves", "spreads", "teammates"]:
        values = record.get(field, {})

        if isinstance(values, dict):
            top = sorted(
                values.items(),
                key=lambda item: item[1] if isinstance(item[1], (int, float)) else 0,
                reverse=True
            )[:8]

            print(field + " (top 8):", top)


def inspect_stats(format_id):
    path = ROOT / "data" / "competitive" / "stats" / f"{format_id}.json"
    data = load_json(path)

    print("\n" + "=" * 65)
    print("STATISTICS:", format_id)
    print("=" * 65)

    if not isinstance(data, dict):
        print("Unexpected data structure.")
        return

    print("Root keys:", list(data.keys()))

    pokemon = data.get("pokemon", {})

    if not isinstance(pokemon, dict):
        print("Pokemon data is not a dictionary.")
        return

    print("Pokemon records:", len(pokemon))

    preferred = ["Great Tusk", "Gholdengo", "Kingambit"]

    shown = 0

    for name in preferred:
        if name in pokemon:
            print_usage_record(name, pokemon[name])
            shown += 1

    if shown == 0 and pokemon:
        name = next(iter(pokemon))
        print_usage_record(name, pokemon[name])


def inspect_sets(format_id):
    path = ROOT / "data" / "competitive" / "sets" / f"{format_id}.json"
    data = load_json(path)

    print("\n" + "=" * 65)
    print("COMPETITIVE SETS:", format_id)
    print("=" * 65)

    if data is None:
        return

    print("Root type:", type(data).__name__)

    if isinstance(data, dict):
        print("Root keys:", list(data.keys())[:15])

        for name, value in data.items():
            if isinstance(value, (dict, list)):
                print("\nExample Pokemon:", name)
                print("Set structure:")

                if isinstance(value, dict):
                    print("Fields:", list(value.keys()))
                    print("Example:", str(value)[:2500])
                else:
                    print("Number of sets:", len(value))
                    if value:
                        print("First set:", str(value[0])[:2500])

                break

    elif isinstance(data, list):
        print("Number of entries:", len(data))
        if data:
            print("First entry:", str(data[0])[:2500])


def inspect_teams(format_id):
    path = ROOT / "data" / "competitive" / "teams" / f"{format_id}.json"
    data = load_json(path)

    print("\n" + "=" * 65)
    print("SAMPLE TEAMS:", format_id)
    print("=" * 65)

    if not isinstance(data, list):
        print("Unexpected team structure.")
        return

    print("Number of sample teams:", len(data))

    if data:
        team = data[0]

        print("Team name:", team.get("name"))
        print("Author:", team.get("author"))

        for pokemon in team.get("data", []):
            print(
                pokemon.get("species"),
                "|",
                pokemon.get("ability"),
                "|",
                pokemon.get("item"),
                "|",
                pokemon.get("moves")
            )


def main():
    print("POKEMONPILOT - COMPETITIVE DATA INSPECTION")

    for format_id in FORMATS:
        inspect_stats(format_id)
        inspect_sets(format_id)
        inspect_teams(format_id)


if __name__ == "__main__":
    main()
