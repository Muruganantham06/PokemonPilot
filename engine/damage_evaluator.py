
import json
from engine.node_runner import run_node_script
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
CALCULATOR = PROJECT_ROOT / "damage-calculator.js"


def calculate_damage(attacker, defender, move, generation=9, field=None):
    request = {
        "generation": generation,
        "attacker": attacker,
        "defender": defender,
        "move": move,
        "field": field or {}
    }

    result = run_node_script(CALCULATOR, json.dumps(request), timeout=30, cwd=PROJECT_ROOT)

    if result.returncode != 0:
        raise RuntimeError(result.stdout or result.stderr)

    return json.loads(result.stdout)


if __name__ == "__main__":
    attacker = {
        "species": "Garchomp",
        "ability": "Rough Skin",
        "item": "Life Orb",
        "nature": "Jolly",
        "evs": {"atk": 252, "spe": 252}
    }

    defender = {
        "species": "Great Tusk",
        "ability": "Protosynthesis",
        "item": "Leftovers",
        "nature": "Impish",
        "evs": {"hp": 252, "def": 252}
    }

    result = calculate_damage(
        attacker,
        defender,
        "Earthquake"
    )

    print(json.dumps(result, indent=2))
