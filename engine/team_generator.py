
import json
import math
import random
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = ROOT / "data"
COMPETITIVE_DIR = DATA_DIR / "competitive"
ANALYSIS_DIR = COMPETITIVE_DIR / "analysis"
OUTPUT_DIR = COMPETITIVE_DIR / "generated"

FORMATS = {
    "1": "gen9ou",
    "2": "gen9nationaldex",
}

# Basic move categories used for preliminary role detection.
HAZARD_MOVES = {
    "Stealth Rock", "Spikes", "Toxic Spikes", "Sticky Web"
}

REMOVAL_MOVES = {
    "Rapid Spin", "Defog", "Mortal Spin"
}

RECOVERY_MOVES = {
    "Recover", "Roost", "Slack Off", "Moonlight",
    "Synthesis", "Wish", "Shore Up", "Soft-Boiled",
    "Strength Sap", "Rest"
}

SETUP_MOVES = {
    "Swords Dance", "Nasty Plot", "Calm Mind",
    "Dragon Dance", "Bulk Up", "Quiver Dance",
    "Iron Defense", "Curse", "Shell Smash"
}

PIVOT_MOVES = {
    "U-turn", "Volt Switch", "Flip Turn", "Parting Shot"
}


def load_json(path):
    if not path.exists():
        raise FileNotFoundError(f"Missing file: {path}")

    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def load_format_data(format_id):
    report = load_json(
        ANALYSIS_DIR / f"{format_id}_report.json"
    )

    sample_teams = load_json(
        COMPETITIVE_DIR / "teams" / f"{format_id}.json"
    )

    stats = load_json(
        COMPETITIVE_DIR / "stats" / f"{format_id}.json"
    )

    dex = load_json(DATA_DIR / "showdown-gen9.json")

    return report, sample_teams, stats, dex


def build_dex_index(dex):
    return {
        pokemon["name"].lower(): pokemon
        for pokemon in dex.get("species", [])
    }


def get_species_info(name, dex_index):
    return dex_index.get(name.lower())


def get_usage(name, stats):
    pokemon = stats.get("pokemon", {})
    info = pokemon.get(name, {})

    usage = info.get("usage", {})

    return usage.get("real", 0)


def detect_roles(team):
    roles = set()

    for pokemon in team:
        moves = pokemon.get("moves", [])

        for move in moves:
            if not isinstance(move, str):
                continue

            if move in HAZARD_MOVES:
                roles.add("hazards")

            if move in REMOVAL_MOVES:
                roles.add("hazard_removal")

            if move in RECOVERY_MOVES:
                roles.add("recovery")

            if move in SETUP_MOVES:
                roles.add("setup")

            if move in PIVOT_MOVES:
                roles.add("pivot")

    return roles


def get_team_types(team, dex_index):
    types = set()
    unknown = []

    for pokemon in team:
        info = get_species_info(
            pokemon.get("species", ""),
            dex_index
        )

        if info:
            types.update(info.get("types", []))
        else:
            unknown.append(pokemon.get("species", "Unknown"))

    return types, unknown


def score_team(team, stats, dex_index):
    if len(team) != 6:
        return None

    species = [
        pokemon.get("species", "")
        for pokemon in team
    ]

    if len(set(species)) != 6:
        return None

    usage_score = sum(
        math.log1p(get_usage(name, stats) * 100)
        for name in species
    )

    roles = detect_roles(team)

    role_score = len(roles) * 3

    types, unknown = get_team_types(team, dex_index)

    # Reward reasonable type diversity without pretending
    # that type diversity alone proves defensive synergy.
    type_score = min(len(types), 12) * 1.5

    # Penalise missing species data because matchups
    # cannot be evaluated accurately for those Pokémon.
    unknown_penalty = len(unknown) * 2

    total = (
        usage_score
        + role_score
        + type_score
        - unknown_penalty
    )

    return {
        "score": round(total, 3),
        "usage_score": round(usage_score, 3),
        "role_score": role_score,
        "type_score": round(type_score, 3),
        "unknown_penalty": unknown_penalty,
        "roles": sorted(roles),
        "types": sorted(types),
        "unknown_species": unknown,
    }


def generate_candidates(
    format_id,
    sample_teams,
    stats,
    dex,
    limit=10
):
    dex_index = build_dex_index(dex)

    candidates = []

    for sample in sample_teams:
        team = sample.get("data", [])

        if not isinstance(team, list):
            continue

        result = score_team(
            team,
            stats,
            dex_index
        )

        if result is None:
            continue

        candidates.append({
            "name": sample.get("name", "Unnamed team"),
            "author": sample.get("author", "Unknown"),
            "format": format_id,
            "score": result["score"],
            "evaluation": result,
            "pokemon": team,
            "source": "curated_sample_team",
        })

    candidates.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    return candidates[:limit]


def print_candidates(candidates):
    print("\n" + "=" * 60)
    print("POKEMONPILOT TEAM GENERATOR")
    print("Build. Test. Pilot.")
    print("=" * 60)

    if not candidates:
        print("No valid six-Pokemon sample teams found.")
        return

    for index, candidate in enumerate(candidates, start=1):
        print(f"\nRANK {index}: {candidate['name']}")
        print("Author:", candidate["author"])
        print("Score:", candidate["score"])

        print("Pokemon:")

        for pokemon in candidate["pokemon"]:
            print(
                " -",
                pokemon.get("species", "Unknown"),
                "|",
                pokemon.get("item", "No item")
            )

        print("Detected roles:",
              ", ".join(candidate["evaluation"]["roles"]))

        if candidate["evaluation"]["unknown_species"]:
            print(
                "Missing Dex information:",
                ", ".join(
                    candidate["evaluation"]["unknown_species"]
                )
            )


def save_candidates(format_id, candidates):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output_file = OUTPUT_DIR / f"{format_id}_candidates.json"

    with open(output_file, "w", encoding="utf-8") as file:
        json.dump(
            candidates,
            file,
            indent=2,
            ensure_ascii=False
        )

    print("\nSaved:", output_file)


def main():
    print("Choose your format:")
    print("1. Gen 9 OU")
    print("2. National Dex OU")

    choice = input("\nEnter 1 or 2: ").strip()

    if choice not in FORMATS:
        print("Invalid choice.")
        return

    format_id = FORMATS[choice]

    try:
        report, sample_teams, stats, dex = load_format_data(
            format_id
        )

        print("\nFormat:", format_id)
        print("Available sample teams:", len(sample_teams))
        print("Battle records:", report["battle_count"])

        candidates = generate_candidates(
            format_id,
            sample_teams,
            stats,
            dex,
            limit=10
        )

        print_candidates(candidates)
        save_candidates(format_id, candidates)

    except (FileNotFoundError, json.JSONDecodeError, KeyError) as error:
        print("\nGenerator error:", error)


if __name__ == "__main__":
    main()
