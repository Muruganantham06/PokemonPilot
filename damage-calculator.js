const {
  calculate,
  Move,
  Pokemon,
  Generations,
  Field,
  Side,
} = require("@smogon/calc");
let PSDex = null;
try { PSDex = require("pokemon-showdown").Dex; } catch {}

const STATS = ["hp", "atk", "def", "spa", "spd", "spe"];

function cleanEVs(evs) {
  const out = {};
  if (Array.isArray(evs)) evs = evs[0] || {};
  for (const s of STATS) {
    const n = Number(evs?.[s] ?? 0);
    out[s] = Number.isFinite(n) ? Math.max(0, Math.min(252, Math.floor(n))) : 0;
  }
  return out;
}

function cleanIVs(ivs) {
  const out = {};
  if (Array.isArray(ivs)) ivs = ivs[0] || {};
  for (const s of STATS) {
    const n = Number(ivs?.[s] ?? 31);
    out[s] = Number.isFinite(n) ? Math.max(0, Math.min(31, Math.floor(n))) : 31;
  }
  return out;
}

function cleanBoosts(boosts) {
  const out = {};
  for (const s of ["atk", "def", "spa", "spd", "spe"]) {
    const n = Number(boosts?.[s] ?? 0);
    if (Number.isFinite(n) && n !== 0) {
      out[s] = Math.max(-6, Math.min(6, Math.trunc(n)));
    }
  }
  return out;
}

function mapStatus(raw) {
  const s = String(raw || "").toLowerCase().trim();
  const table = {
    brn: "brn", burn: "brn", burned: "brn",
    par: "par", para: "par", paralyzed: "par",
    psn: "psn", poison: "psn", poisoned: "psn",
    tox: "tox", badlypoisoned: "tox", toxic: "tox",
    slp: "slp", sleep: "slp", asleep: "slp",
    frz: "frz", freeze: "frz", frozen: "frz",
  };
  return table[s.replace(/\s+/g, "")] || "";
}

function buildPokemon(gen, raw) {
  const opts = {
    level: Math.max(1, Math.min(100, Number(raw.level ?? 100) || 100)),
    nature: raw.nature || "Serious",
    evs: cleanEVs(raw.evs),
    ivs: cleanIVs(raw.ivs),
    boosts: cleanBoosts(raw.boosts),
  };
  if (raw.ability) opts.ability = raw.ability;
  if (raw.item) opts.item = raw.item;
  if (raw.teraType && raw.teraType !== "Nothing") opts.teraType = raw.teraType;
  const st = mapStatus(raw.status);
  if (st) opts.status = st;

  const mon = new Pokemon(gen, raw.species, opts);
  const maxHP = mon.maxHP();

  if (raw.curHP !== undefined && raw.curHP !== null && raw.curHP !== "") {
    mon.originalCurHP = Math.max(1, Math.min(maxHP, Math.round(Number(raw.curHP))));
  } else if (raw.hpPercent !== undefined && raw.hpPercent !== null && raw.hpPercent !== "") {
    const pct = Math.max(1, Math.min(100, Number(raw.hpPercent)));
    mon.originalCurHP = Math.max(1, Math.round((maxHP * pct) / 100));
  }
  return mon;
}

function buildField(rawField) {
  const f = rawField || {};
  const opts = {};
  if (f.gameType === "Doubles" || f.gameType === "Singles") opts.gameType = f.gameType;
  if (f.weather && f.weather !== "None") opts.weather = f.weather;
  if (f.terrain && f.terrain !== "None") opts.terrain = f.terrain;
  for (const key of ["isMagicRoom", "isWonderRoom", "isGravity", "isBeadsOfRuin", "isSwordOfRuin", "isTabletsOfRuin", "isVesselOfRuin"]) {
    if (f[key]) opts[key] = true;
  }
  if (f.isRuins) opts.isRuins = f.isRuins;
  if (f.attackerSide) opts.attackerSide = new Side(f.attackerSide);
  if (f.defenderSide) opts.defenderSide = new Side(f.defenderSide);
  return new Field(opts);
}

function effectiveSpeed(mon, sideObj, weather) {
  let spe = Number(mon.stats?.spe || 0);
  if (sideObj?.isTailwind) spe *= 2;
  const item = String(mon.item || "").toLowerCase();
  if (item === "choice scarf") spe = Math.floor(spe * 1.5);
  else if (item === "iron ball" || item.startsWith("power ")) spe = Math.floor(spe * 0.5);
  if (mon.status === "par") spe = Math.floor(spe * 0.5);
  const ab = String(mon.ability || "").toLowerCase();
  const w = String(weather || "").toLowerCase();
  if ((ab === "swift swim" && w.includes("rain")) || (ab === "chlorophyll" && w.includes("sun")) || (ab === "sand rush" && w.includes("sand")) || (ab === "slush rush" && (w.includes("snow") || w.includes("hail")))) {
    spe *= 2;
  }
  return Math.max(1, Math.floor(spe));
}

function computeSpeedComparison(gen, attackerRaw, defenderRaw, fieldRaw) {
  const atk = buildPokemon(gen, attackerRaw);
  const def = buildPokemon(gen, defenderRaw);
  const f = fieldRaw || {};
  const atkSpe = effectiveSpeed(atk, f.attackerSide, f.weather);
  const defSpe = effectiveSpeed(def, f.defenderSide, f.weather);
  const tr = Boolean(f.isTrickRoom);
  let faster = "tie";
  if (atkSpe !== defSpe) {
    const atkFirst = tr ? atkSpe < defSpe : atkSpe > defSpe;
    faster = atkFirst ? "attacker" : "defender";
  }
  return {
    attackerSpeed: atkSpe,
    defenderSpeed: defSpe,
    trickRoom: tr,
    faster,
  };
}

function getEffectiveness(gen, moveType, defTypes, isGrounded = true) {
  let mult = 1;
  if (!moveType || moveType === "Stellar") return 1;
  const chart = gen.types.get(moveType.toLowerCase());
  if (!chart || !chart.effectiveness) return 1;
  for (const dt of defTypes || []) {
    if (!dt) continue;
    const val = chart.effectiveness[dt];
    if (typeof val === "number") mult *= val;
  }
  return mult;
}

function extractRolls(damageVal, hits = 1) {
  if (typeof damageVal === "number") {
    return [damageVal * (hits > 1 ? hits : 1)];
  }
  if (Array.isArray(damageVal)) {
    if (damageVal.length && Array.isArray(damageVal[0])) {
      // Multi-hit / Parental Bond nested array: sum corresponding rolls
      return damageVal[0].map((v, i) => Number(v) + Number(damageVal[1]?.[i] ?? 0));
    }
    const mult = hits > 1 ? hits : 1;
    return damageVal.map(v => Number(v) * mult).filter(Number.isFinite);
  }
  return [];
}

function computeMoveResult(gen, attackerRaw, defenderRaw, moveName, fieldRaw, options = {}) {
  const moveOpts = {};
  if (options.isCrit || options.crit) moveOpts.isCrit = true;
  if (options.useZ) moveOpts.useZ = true;
  if (options.hits && Number(options.hits) >= 1) moveOpts.hits = Math.min(10, Math.floor(Number(options.hits)));

  const attacker = buildPokemon(gen, attackerRaw);
  const defender = buildPokemon(gen, defenderRaw);
  const field = buildField(fieldRaw);
  const move = new Move(gen, moveName, moveOpts);

  const defMaxHP = defender.maxHP();
  const defCurHP = defender.originalCurHP;

  // Type effectiveness (account for Tera defending type)
  const effectiveDefTypes = defenderRaw.teraType && defenderRaw.teraType !== "Nothing"
    ? [defenderRaw.teraType]
    : defender.types;
  const effectiveness = move.category === "Status"
    ? null
    : getEffectiveness(gen, move.type, effectiveDefTypes);

  const result = calculate(gen, attacker, defender, move, field);
  const actualHits = result.move?.hits || move.hits || 1;
  const range = result.range();
  const rolls = extractRolls(result.damage, actualHits);
  const minDmg = Number(range[0] || 0);
  const maxDmg = Number(range[1] || 0);
  const minPct = defMaxHP > 0 ? Number(((minDmg / defMaxHP) * 100).toFixed(1)) : 0;
  const maxPct = defMaxHP > 0 ? Number(((maxDmg / defMaxHP) * 100).toFixed(1)) : 0;

  let koChanceObj = { chance: 0, n: 0, text: "" };
  if (move.category !== "Status" && maxDmg > 0) {
    try {
      koChanceObj = result.kochance(false) || koChanceObj;
    } catch {}
  }

  const ohkoCount = rolls.length ? rolls.filter(r => r >= defCurHP).length : 0;
  const ohkoPct = rolls.length ? Number(((ohkoCount / rolls.length) * 100).toFixed(1)) : 0;
  const guaranteedKO = maxDmg > 0 && minDmg >= defCurHP;
  const possibleKO = maxDmg >= defCurHP && defCurHP > 0;

  let twoHkoChance = null;
  let threeHkoChance = null;
  if (koChanceObj.n === 2) twoHkoChance = Number(((koChanceObj.chance || 0) * 100).toFixed(1));
  else if (koChanceObj.n === 3) threeHkoChance = Number(((koChanceObj.chance || 0) * 100).toFixed(1));
  else if (guaranteedKO || ohkoPct >= 100) { twoHkoChance = 100; threeHkoChance = 100; }

  const metaMove = (PSDex && PSDex.moves.get(move.name)) || gen.moves.get(String(move.name || "").toLowerCase().replace(/[^a-z0-9]/g, "")) || {};
  const isSpread = field.gameType === "Doubles" && (move.target === "allAdjacent" || move.target === "allAdjacentFoes" || metaMove.target === "allAdjacent" || metaMove.target === "allAdjacentFoes");
  const moveAccuracy = metaMove.accuracy === true ? 100 : (typeof metaMove.accuracy === "number" ? metaMove.accuracy : null);
  const movePriority = Number(move.priority || metaMove.priority || 0);
  const recoil = move.recoil || metaMove.recoil || null;
  const drain = move.drain || metaMove.drain || null;

  // Always compute crit comparison unless already forced crit
  let critRange = null;
  let critPercentRange = null;
  if (move.category !== "Status" && !moveOpts.isCrit) {
    try {
      const critMove = new Move(gen, moveName, { ...moveOpts, isCrit: true });
      const critRes = calculate(gen, attacker, defender, critMove, field);
      const cRange = critRes.range();
      critRange = [cRange[0], cRange[1]];
      critPercentRange = [
        Number(((cRange[0] / defMaxHP) * 100).toFixed(1)),
        Number(((cRange[1] / defMaxHP) * 100).toFixed(1)),
      ];
    } catch {}
  } else if (moveOpts.isCrit) {
    critRange = [minDmg, maxDmg];
    critPercentRange = [minPct, maxPct];
  }

  // Desc fallback for safe serialization
  let description = "";
  try {
    description = result.desc();
  } catch {
    description = `${attacker.name} ${move.name} vs. ${defender.name}: ${minDmg}-${maxDmg} (${minPct} - ${maxPct}%)`;
  }

  let hitsRequired = koChanceObj.n || 0;
  if (!hitsRequired && maxDmg > 0) {
    hitsRequired = Math.ceil(defCurHP / ((minDmg + maxDmg) / 2));
  }

  return {
    success: true,
    generation: gen.num,
    attacker: attacker.name,
    defender: defender.name,
    move: move.name,
    moveType: move.type,
    category: move.category,
    basePower: move.bp || 0,
    accuracy: moveAccuracy,
    priority: movePriority,
    isSpread,
    recoil,
    drain,
    hits: move.hits || 1,
    isCrit: Boolean(moveOpts.isCrit),
    useZ: Boolean(moveOpts.useZ),
    defenderMaxHP: defMaxHP,
    defenderCurHP: defCurHP,
    attackerStats: attacker.stats,
    defenderStats: defender.stats,
    damageRange: [minDmg, maxDmg],
    damagePercentRange: [minPct, maxPct],
    effectiveness,
    rolls,
    guaranteedKO,
    possibleKO,
    ohkoChance: ohkoPct,
    twoHkoChance,
    threeHkoChance,
    koChance: koChanceObj.chance ? Number((koChanceObj.chance * 100).toFixed(1)) : ohkoPct,
    hitsRequired,
    koText: move.category === "Status" ? "Status move" : (koChanceObj.text || (guaranteedKO ? "guaranteed OHKO" : "")),
    critRange,
    critPercentRange,
    description,
  };
}

function handleRequest(input) {
  const generation = Math.max(1, Math.min(9, Number(input.generation || 9) || 9));
  const gen = Generations.get(generation);
  if (!gen) {
    throw new Error(`Generation ${generation} is not supported.`);
  }

  // vs-Team Matchup Matrix mode
  if (Array.isArray(input.defenderTeam) && input.defenderTeam.length) {
    const moves = Array.isArray(input.moves) ? input.moves.filter(m => m && String(m).trim()).slice(0, 4) : [];
    const matchups = [];
    for (const defMon of input.defenderTeam.slice(0, 6)) {
      const defMoves = [];
      let best = null;
      for (const mv of moves) {
        try {
          const r = computeMoveResult(gen, input.attacker, defMon, String(mv).trim(), input.field, input.options || {});
          defMoves.push({
            move: r.move,
            damagePercentRange: r.damagePercentRange,
            koText: r.koText,
            ohkoChance: r.ohkoChance,
            effectiveness: r.effectiveness,
          });
          if (!best || r.damagePercentRange[1] > best.damagePercentRange[1]) best = r;
        } catch (err) {
          defMoves.push({ move: String(mv), error: err.message });
        }
      }
      matchups.push({
        defender: defMon.species || defMon.name,
        bestMove: best ? best.move : "",
        bestPercentRange: best ? best.damagePercentRange : [0, 0],
        bestKoText: best ? best.koText : "",
        moves: defMoves,
        speed: computeSpeedComparison(gen, input.attacker, defMon, input.field),
      });
    }
    return {
      success: true,
      generation,
      attacker: input.attacker?.species,
      matchups,
    };
  }

  // Multi-move mode (used by Calculator UI & engines)
  if (Array.isArray(input.moves)) {
    const results = [];
    for (const mv of input.moves) {
      if (!mv || !String(mv).trim()) continue;
      try {
        results.push(computeMoveResult(gen, input.attacker, input.defender, String(mv).trim(), input.field, input.options || {}));
      } catch (err) {
        results.push({ success: false, move: String(mv), error: err.message });
      }
    }
    let reverseResults = null;
    if (input.includeReverse && Array.isArray(input.defenderMoves)) {
      const revField = {
        ...(input.field || {}),
        attackerSide: input.field?.defenderSide || {},
        defenderSide: input.field?.attackerSide || {},
      };
      reverseResults = [];
      for (const mv of input.defenderMoves.slice(0, 4)) {
        if (!mv || !String(mv).trim()) continue;
        try {
          reverseResults.push(computeMoveResult(gen, input.defender, input.attacker, String(mv).trim(), revField, {}));
        } catch (err) {
          reverseResults.push({ success: false, move: String(mv), error: err.message });
        }
      }
    }
    return {
      success: true,
      generation,
      attacker: input.attacker?.species,
      defender: input.defender?.species,
      speedComparison: computeSpeedComparison(gen, input.attacker, input.defender, input.field),
      results,
      reverseResults,
    };
  }

  // Legacy single-move mode (preserves full backward compatibility)
  return computeMoveResult(gen, input.attacker, input.defender, input.move, input.field, {
    useZ: input.useZ,
    isCrit: input.isCrit,
    hits: input.hits,
  });
}

let input = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", chunk => (input += chunk));
process.stdin.on("end", () => {
  try {
    const req = JSON.parse(input);
    const out = handleRequest(req);
    process.stdout.write(JSON.stringify(out));
  } catch (error) {
    process.stdout.write(JSON.stringify({ success: false, error: error.message }));
    process.exitCode = 1;
  }
});
