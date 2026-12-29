
import json
from engine.node_runner import run_node_script
from pathlib import Path
from itertools import product

ROOT = Path(__file__).resolve().parent.parent
GENERATED = ROOT / "data" / "competitive" / "generated"
JS_CALCULATOR = ROOT / "batch-damage-calculator.js"


def load_json(path):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def get_damage_requests(team):
    requests = []

    for attacker, defender in product(team["pokemon"], repeat=2):
        if attacker["species"] == defender["species"]:
            continue

        for move in attacker.get("moves", []):
            requests.append({
                "attacker": attacker,
                "defender": defender,
                "move": move
            })

    return requests


def calculate_batch(requests):
    results = []

    for start in range(0, len(requests), 100):
        chunk = requests[start:start + 100]

        process = run_node_script(JS_CALCULATOR, json.dumps(chunk), timeout=60, cwd=ROOT)

        if process.returncode != 0:
            raise RuntimeError(process.stderr)

        results.extend(json.loads(process.stdout))

    return results


def analyze_team(team):
    requests = get_damage_requests(team)
    results = calculate_batch(requests)

    successful = []
    failed = 0
    skipped = 0

    for request, result in zip(requests, results):
        if not result.get("success"):
            failed += 1
            continue

        if result.get("skipped"):
            skipped += 1
            continue

        damage = result.get("damageRange")

        if not isinstance(damage, list) or len(damage) != 2:
            failed += 1
            continue

        successful.append({
            "attacker": request["attacker"]["species"],
            "defender": request["defender"]["species"],
            "move": request["move"],
            "min_damage": damage[0],
            "max_damage": damage[1],
            "description": result.get(
                "description",
                f"{damage[0]}-{damage[1]} damage"
            )
        })

    return {
        "name": team["name"],
        "format": team["format"],
        "matchups_tested": len(successful),
        "failed": failed,
        "skipped_status_moves": skipped,
        "matchups": successful
    }


def main():
    for format_id in ["gen9ou", "gen9nationaldex"]:
        path = GENERATED / f"{format_id}_legal_candidates.json"
        teams = load_json(path)
        reports = []

        print(f"\nAnalyzing {format_id}...")

        for index, team in enumerate(teams, start=1):
            report = analyze_team(team)
            reports.append(report)

            print(
                f"{index}/{len(teams)}: {team['name']} "
                f"- {report['matchups_tested']} matchups "
                f"- {report['failed']} failed"
            )

        output = GENERATED / f"{format_id}_damage_analysis.json"

        with open(output, "w", encoding="utf-8") as file:
            json.dump(reports, file, indent=2)

        print(f"Saved: {output}")

    print("\nBATCH DAMAGE ANALYSIS COMPLETE!")


if __name__ == "__main__":
    main()
