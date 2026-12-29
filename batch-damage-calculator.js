
const {
  calculate,
  Move,
  Pokemon,
  Generations,
  Field,
  Side,
} = require("@smogon/calc");

const gen = Generations.get(9);

function normalizeEVs(evs) {
  if (Array.isArray(evs)) evs = evs[0] || {};
  if (!evs || typeof evs !== "object") evs = {};

  const result = {};
  for (const stat of ["hp", "atk", "def", "spa", "spd", "spe"]) {
    const n = Number(evs[stat] ?? 0);
    result[stat] = Number.isFinite(n)
      ? Math.max(0, Math.min(252, Math.floor(n)))
      : 0;
  }
  return result;
}

function normalizeIVs(ivs) {
  const result = {};
  for (const stat of ["hp", "atk", "def", "spa", "spd", "spe"]) {
    const n = Number(ivs?.[stat] ?? 31);
    result[stat] = Number.isFinite(n)
      ? Math.max(0, Math.min(31, Math.floor(n)))
      : 31;
  }
  return result;
}

function calculateOne(input) {
  try {
    const a = input.attacker;
    const d = input.defender;

    const attacker = new Pokemon(gen, a.species, {
      level: a.level ?? 100,
      ability: a.ability,
      item: a.item,
      nature: a.nature,
      evs: normalizeEVs(a.evs),
      ivs: normalizeIVs(a.ivs),
      boosts: a.boosts || {},
      teraType: a.teraType === "Nothing" ? undefined : a.teraType,
    });

    const defender = new Pokemon(gen, d.species, {
      level: d.level ?? 100,
      ability: d.ability,
      item: d.item,
      nature: d.nature,
      evs: normalizeEVs(d.evs),
      ivs: normalizeIVs(d.ivs),
      boosts: d.boosts || {},
      teraType: d.teraType === "Nothing" ? undefined : d.teraType,
    });

    const move = new Move(gen, input.move);

    if (move.category === "Status") {
      return { success: true, skipped: true };
    }

    const fieldOptions = { ...(input.field || {}) };

    if (fieldOptions.attackerSide) {
      fieldOptions.attackerSide = new Side(fieldOptions.attackerSide);
    }

    if (fieldOptions.defenderSide) {
      fieldOptions.defenderSide = new Side(fieldOptions.defenderSide);
    }

    const result = calculate(
      gen,
      attacker,
      defender,
      move,
      new Field(fieldOptions)
    );

    const damage = result.damage;

    if (
      !Array.isArray(damage) ||
      damage.length !== 16 ||
      !damage.every(Number.isFinite)
    ) {
      return { success: false, error: "Invalid damage values" };
    }

    const defenderHP = defender.maxHP();
    const minDamage = Math.min(...damage);
    const maxDamage = Math.max(...damage);
    const ohkoRolls = damage.filter(roll => roll >= defenderHP).length;

    return {
      success: true,
      defenderHP,
      damageRange: [minDamage, maxDamage],
      damagePercentRange: [
        Number((minDamage / defenderHP * 100).toFixed(2)),
        Number((maxDamage / defenderHP * 100).toFixed(2))
      ],
      ohkoRolls,
      ohkoChance: Number((ohkoRolls / damage.length * 100).toFixed(2))
    };
  } catch (error) {
    return { success: false, error: error.message };
  }
}

let input = "";

process.stdin.setEncoding("utf8");
process.stdin.on("data", chunk => input += chunk);

process.stdin.on("end", () => {
  try {
    const requests = JSON.parse(input);
    process.stdout.write(JSON.stringify(requests.map(calculateOne)));
  } catch (error) {
    process.stderr.write(error.message);
    process.exitCode = 1;
  }
});
