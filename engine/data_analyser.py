
import json
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "competitive"
OUTPUT_DIR = DATA_DIR / "analysis"

FORMATS = ["gen9ou", "gen9nationaldex"]


def load_json(path):
    if not path.exists():
        return None

    try:
        with open(path, "r", encoding="utf-8") as file:
            return json.load(file)
    except (json.JSONDecodeError, OSError) as error:
        print(f"Could not read {path.name}: {error}")
        return None


def top_entries(data, limit=15):
    """Return the most common entries from a frequency dictionary."""
    if not isinstance(data, dict):
        return []

    return sorted(
        data.items(),
        key=lambda item: item[1] if isinstance(item[1], (int, float)) else 0,
        reverse=True
    )[:limit]


def analyse_stats(stats):
    pokemon_data = stats.get("pokemon", {})
    results = []

    for name, info in pokemon_data.items():
        if not isinstance(info, dict):
            continue

        usage = info.get("usage", {})

        results.append({
            "name": name,
            "usage_raw": usage.get("raw", 0),
            "usage_real": usage.get("real", 0),
            "usage_weighted": usage.get("weighted", 0),
            "count": info.get("count", 0),
            "weight": info.get("weight", 0),
            "abilities": top_entries(info.get("abilities", {}), 5),
            "items": top_entries(info.get("items", {}), 5),
            "moves": top_entries(info.get("moves", {}), 8),
            "tera_types": top_entries(info.get("teraTypes", {}), 5),
            "spreads": top_entries(info.get("spreads", {}), 5),
        })

    results.sort(
        key=lambda item: item["usage_real"],
        reverse=True
    )

    return results


def analyse_sets(sets_data):
    """Read curated sets, including alternative moves and items."""
    results = {}

    if not isinstance(sets_data, dict):
        return results

    for pokemon, roles in sets_data.items():
        if not isinstance(roles, dict):
            continue

        pokemon_sets = []

        for role, details in roles.items():
            if not isinstance(details, dict):
                continue

            pokemon_sets.append({
                "role": role,
                "moves": details.get("moves", []),
                "ability": details.get("ability"),
                "item": details.get("item"),
                "nature": details.get("nature"),
                "evs": details.get("evs", {}),
                "ivs": details.get("ivs", {}),
                "tera_types": details.get("teratypes", []),
            })

        if pokemon_sets:
            results[pokemon] = pokemon_sets

    return results


def analyse_sample_teams(teams_data):
    """Count Pokémon appearing in the sample-team dataset."""
    species_count = Counter()
    team_count = 0

    def walk(value):
        nonlocal team_count

        if isinstance(value, list):
            # A list of Pokémon records is treated as one team.
            if (
                len(value) >= 2
                and all(
                    isinstance(item, dict)
                    and isinstance(item.get("species"), str)
                    for item in value
                )
            ):
                team_count += 1

                for item in value:
                    species_count[item["species"]] += 1
                return

            for item in value:
                walk(item)

        elif isinstance(value, dict):
            # Also support objects containing a team list.
            if (
                isinstance(value.get("species"), str)
                and len(value) == 1
            ):
                species_count[value["species"]] += 1
                return

            for item in value.values():
                walk(item)

    if teams_data is not None:
        walk(teams_data)

    return {
        "detected_teams": team_count,
        "pokemon_frequency": species_count.most_common(20)
    }


def analyse_format(format_id):
    print("\n" + "=" * 55)
    print("ANALYSING:", format_id.upper())
    print("=" * 55)

    stats = load_json(DATA_DIR / "stats" / f"{format_id}.json")
    sets_data = load_json(DATA_DIR / "sets" / f"{format_id}.json")
    teams_data = load_json(DATA_DIR / "teams" / f"{format_id}.json")

    if not isinstance(stats, dict):
        print("Statistics file missing or invalid.")
        return None

    pokemon_results = analyse_stats(stats)
    set_results = analyse_sets(sets_data)
    team_results = analyse_sample_teams(teams_data)

    report = {
        "format": format_id,
        "battle_count": stats.get("battles", 0),
        "pokemon_count": len(pokemon_results),
        "top_pokemon": pokemon_results[:30],
        "competitive_sets": set_results,
        "sample_teams": team_results,
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output_file = OUTPUT_DIR / f"{format_id}_report.json"

    with open(output_file, "w", encoding="utf-8") as file:
        json.dump(report, file, indent=2, ensure_ascii=False)

    print("Battles:", report["battle_count"])
    print("Pokémon analysed:", report["pokemon_count"])
    print("Competitive sets:", len(set_results))
    print("Detected sample teams:", team_results["detected_teams"])

    print("\nTOP 10 POKEMON:")

    for index, pokemon in enumerate(pokemon_results[:10], start=1):
        usage = pokemon["usage_real"] * 100
        print(f"{index}. {pokemon['name']} - {usage:.2f}% usage")

    print("\nReport saved:", output_file)

    return report


def main():
    print("POKEMONPILOT COMPETITIVE DATA ANALYSER")
    print("Build. Test. Pilot.")

    for format_id in FORMATS:
        analyse_format(format_id)

    print("\nAnalysis completed!")


if __name__ == "__main__":
    main()
