
import json
import random
import math
from pathlib import Path
from collections import Counter
from itertools import combinations


ROOT = Path(__file__).resolve().parent.parent

COMPETITIVE_DIR = ROOT / "data" / "competitive"
GENERATED_DIR = COMPETITIVE_DIR / "generated"

FORMATS = {
    "gen9ou": {
        "pool": GENERATED_DIR / "gen9ou_pokemon_pool.json",
        "stats": COMPETITIVE_DIR / "stats" / "gen9ou.json",
        "teams": COMPETITIVE_DIR / "teams" / "gen9ou.json",
        "output": GENERATED_DIR / "gen9ou_original_candidates.json",
    },
    "gen9nationaldex": {
        "pool": GENERATED_DIR / "gen9nationaldex_pokemon_pool.json",
        "stats": COMPETITIVE_DIR / "stats" / "gen9nationaldex.json",
        "teams": COMPETITIVE_DIR / "teams" / "gen9nationaldex.json",
        "output": GENERATED_DIR / "gen9nationaldex_original_candidates.json",
    },
}

CANDIDATES_PER_FORMAT = 50
MAX_ATTEMPTS = 10000

HAZARDS = {
    "Stealth Rock", "Spikes", "Toxic Spikes", "Sticky Web"
}

REMOVAL = {
    "Rapid Spin", "Defog", "Mortal Spin"
}

RECOVERY = {
    "Recover", "Roost", "Slack Off", "Moonlight",
    "Synthesis", "Wish", "Shore Up", "Soft-Boiled",
    "Strength Sap", "Rest", "Pain Split"
}

SETUP = {
    "Swords Dance", "Nasty Plot", "Calm Mind",
    "Dragon Dance", "Bulk Up", "Quiver Dance",
    "Iron Defense", "Curse", "Shell Smash",
    "Agility", "Growth"
}

PIVOT = {
    "U-turn", "Volt Switch", "Flip Turn", "Parting Shot",
    "Teleport"
}

SPEED_CONTROL = {
    "Thunder Wave", "Icy Wind", "Electroweb",
    "Sticky Web", "Tailwind", "Trick Room"
}

WEATHER_MOVES = {
    "Sunny Day", "Rain Dance", "Sandstorm", "Snowscape"
}


def load_json(path):
    if not path.exists():
        raise FileNotFoundError(f"Missing file: {path}")

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def get_usage(species, stats):
    record = stats.get("pokemon", {}).get(species, {})
    usage = record.get("usage", {})

    return usage.get(
        "weighted",
        usage.get("real", usage.get("raw", 0))
    )


def get_teammates(species, stats):
    record = stats.get("pokemon", {}).get(species, {})
    teammates = record.get("teammates", {})

    if not isinstance(teammates, dict):
        return {}

    return teammates


def get_team_species(sample):
    data = sample.get("data", [])

    if not isinstance(data, list):
        return []

    return [
        pokemon.get("species")
        for pokemon in data
        if isinstance(pokemon, dict) and pokemon.get("species")
    ]


def detect_roles(pokemon_set):
    moves = set(pokemon_set.get("moves", []))
    roles = set()

    if moves & HAZARDS:
        roles.add("hazards")

    if moves & REMOVAL:
        roles.add("removal")

    if moves & RECOVERY:
        roles.add("recovery")

    if moves & SETUP:
        roles.add("setup")

    if moves & PIVOT:
        roles.add("pivot")

    if moves & SPEED_CONTROL:
        roles.add("speed_control")

    if moves & WEATHER_MOVES:
        roles.add("weather")

    return roles


def prepare_pool(pool_data):
    prepared = {}

    for species, sets in pool_data.get("pokemon", {}).items():
        valid_sets = []

        for pokemon_set in sets:
            if len(pokemon_set.get("moves", [])) != 4:
                continue

            if not pokemon_set.get("ability"):
                continue

            if not pokemon_set.get("item"):
                continue

            valid_sets.append(pokemon_set)

        if valid_sets:
            prepared[species] = valid_sets

    return prepared


def build_sample_pair_scores(sample_teams):
    pair_scores = Counter()

    for sample in sample_teams:
        species = sorted(set(get_team_species(sample)))

        for first, second in combinations(species, 2):
            pair_scores[(first, second)] += 1

    return pair_scores


def get_pair_score(first, second, stats, sample_pair_scores):
    first_teammates = get_teammates(first, stats)
    second_teammates = get_teammates(second, stats)

    statistical_score = (
        first_teammates.get(second, 0)
        + second_teammates.get(first, 0)
    ) / 2

    pair = tuple(sorted((first, second)))
    sample_score = sample_pair_scores.get(pair, 0)

    return statistical_score + (sample_score * 0.12)


def team_synergy_score(team, stats, sample_pair_scores):
    species = [pokemon["species"] for pokemon in team]

    scores = []

    for first, second in combinations(species, 2):
        scores.append(
            get_pair_score(
                first,
                second,
                stats,
                sample_pair_scores
            )
        )

    return sum(scores) / max(len(scores), 1)


def role_score(team):
    roles = set()

    for pokemon in team:
        roles.update(detect_roles(pokemon))

    score = 0

    if "hazards" in roles:
        score += 12

    if "removal" in roles:
        score += 12

    if "recovery" in roles:
        score += 8

    if "setup" in roles:
        score += 8

    if "pivot" in roles:
        score += 8

    if "speed_control" in roles:
        score += 8

    if "weather" in roles:
        score += 3

    return score, sorted(roles)


def select_set(species, pool, stats):
    options = pool[species]

    # Prefer sets supported by stronger usage data.
    weights = []

    for pokemon_set in options:
        usage = get_usage(species, stats)

        # Small variation prevents every candidate from
        # receiving exactly the same set.
        weights.append(max(0.01, 1 + usage * 2))

    return dict(random.choices(options, weights=weights, k=1)[0])


def choose_seed_pair(sample_teams, available_species):
    possible_pairs = []

    for sample in sample_teams:
        species = [
            name for name in get_team_species(sample)
            if name in available_species
        ]

        for pair in combinations(sorted(set(species)), 2):
            possible_pairs.append(pair)

    if possible_pairs:
        return random.choice(possible_pairs)

    return None


def choose_next_species(team, pool, stats, sample_pair_scores):
    selected = {pokemon["species"] for pokemon in team}

    remaining = [
        species for species in pool
        if species not in selected
    ]

    if not remaining:
        return None

    ranked = []

    for species in remaining:
        synergy = sum(
            get_pair_score(
                species,
                member,
                stats,
                sample_pair_scores
            )
            for member in selected
        )

        usage = get_usage(species, stats)

        existing_roles = set()

        for pokemon in team:
            existing_roles.update(detect_roles(pokemon))

        possible_sets = pool[species]

        best_role_bonus = 0

        for pokemon_set in possible_sets:
            new_roles = detect_roles(pokemon_set) - existing_roles
            best_role_bonus = max(
                best_role_bonus,
                len(new_roles)
            )

        # Synergy matters most; usage is only a supporting signal.
        score = (
            synergy * 5
            + best_role_bonus * 0.8
            + math.log1p(max(0, usage) * 100) * 0.15
        )

        # Controlled variation explores different combinations.
        score *= random.uniform(0.85, 1.15)

        ranked.append((species, score))

    ranked.sort(key=lambda item: item[1], reverse=True)

    shortlist = ranked[:min(8, len(ranked))]

    return random.choice(shortlist)[0]


def build_team(pool, stats, sample_teams, sample_pair_scores):
    seed_pair = choose_seed_pair(
        sample_teams,
        set(pool.keys())
    )

    if seed_pair:
        first, second = seed_pair
    else:
        first, second = random.sample(list(pool.keys()), 2)

    team = [
        select_set(first, pool, stats),
        select_set(second, pool, stats)
    ]

    while len(team) < 6:
        species = choose_next_species(
            team,
            pool,
            stats,
            sample_pair_scores
        )

        if not species:
            return None

        team.append(select_set(species, pool, stats))

    species = [pokemon["species"] for pokemon in team]

    if len(set(species)) != 6:
        return None

    return team


def evaluate_team(team, stats, sample_pair_scores):
    synergy = team_synergy_score(
        team,
        stats,
        sample_pair_scores
    )

    roles_value, roles = role_score(team)

    species = [pokemon["species"] for pokemon in team]

    usage_value = sum(
        math.log1p(get_usage(name, stats) * 100)
        for name in species
    )

    # Preliminary ranking score, not a win-rate prediction.
    score = (
        synergy * 100
        + roles_value
        + usage_value * 0.5
    )

    return {
        "score": round(score, 3),
        "synergy_score": round(synergy, 4),
        "role_score": roles_value,
        "usage_score": round(usage_value, 3),
        "roles": roles,
    }


def generate_candidates(format_id, config):
    print("\n" + "=" * 65)
    print("GENERATING ORIGINAL TEAMS:", format_id)
    print("=" * 65)

    pool_data = load_json(config["pool"])
    stats_data = load_json(config["stats"])
    sample_teams = load_json(config["teams"])

    pool = prepare_pool(pool_data)

    sample_pair_scores = build_sample_pair_scores(sample_teams)

    print("Available Pokemon:", len(pool))
    print("Competitive sample teams:", len(sample_teams))
    print("Target candidates:", CANDIDATES_PER_FORMAT)

    candidates = []
    seen_teams = set()
    attempts = 0

    while (
        len(candidates) < CANDIDATES_PER_FORMAT
        and attempts < MAX_ATTEMPTS
    ):
        attempts += 1

        team = build_team(
            pool,
            stats_data,
            sample_teams,
            sample_pair_scores
        )

        if not team:
            continue

        species = tuple(sorted(
            pokemon["species"] for pokemon in team
        ))

        if species in seen_teams:
            continue

        seen_teams.add(species)

        evaluation = evaluate_team(
            team,
            stats_data,
            sample_pair_scores
        )

        candidate = {
            "name": f"PokemonPilot Original {len(candidates) + 1}",
            "format": format_id,
            "source": "original_generated",
            "score": evaluation["score"],
            "evaluation": evaluation,
            "pokemon": team,
        }

        candidates.append(candidate)

    candidates.sort(
        key=lambda candidate: candidate["score"],
        reverse=True
    )

    for index, candidate in enumerate(candidates, start=1):
        candidate["rank"] = index

    config["output"].parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with config["output"].open("w", encoding="utf-8") as file:
        json.dump(
            candidates,
            file,
            indent=2,
            ensure_ascii=False
        )

    print("\nGeneration complete.")
    print("Attempts:", attempts)
    print("Unique original teams:", len(candidates))
    print("Saved:", config["output"])

    if candidates:
        best = candidates[0]

        print("\nTOP GENERATED TEAM")
        print("Name:", best["name"])
        print("Score:", best["score"])

        for pokemon in best["pokemon"]:
            print(
                pokemon["species"],
                "|",
                pokemon["item"],
                "|",
                pokemon["role"]
            )

    return candidates


def main():
    print("=" * 65)
    print("POKEMONPILOT - ORIGINAL TEAM GENERATOR")
    print("=" * 65)

    random.seed()

    for format_id, config in FORMATS.items():
        try:
            generate_candidates(format_id, config)

        except Exception as error:
            print(f"\nERROR in {format_id}: {error}")

    print("\nORIGINAL TEAM GENERATION FINISHED")


if __name__ == "__main__":
    main()
