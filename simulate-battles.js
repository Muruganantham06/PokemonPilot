const fs = require("fs");
const { BattleStream, getPlayerStreams, Teams, Dex } = require("pokemon-showdown");

function normalizeTeam(rawTeam, format) {
  const allowTera = format !== "gen9nationaldex";
  return (rawTeam || []).map(p => {
    let evs = p.evs || {};
    if (Array.isArray(evs)) evs = evs[0] || {};
    let ivs = p.ivs || {};
    if (Array.isArray(ivs)) ivs = ivs[0] || {};
    return {
      name: p.nickname || p.species || p.name,
      species: p.species || p.name,
      item: p.item || "",
      ability: p.ability || "",
      moves: (p.moves || []).filter(Boolean).slice(0, 4),
      nature: p.nature || "Serious",
      evs: {
        hp: Number(evs.hp || 0),
        atk: Number(evs.atk || 0),
        def: Number(evs.def || 0),
        spa: Number(evs.spa || 0),
        spd: Number(evs.spd || 0),
        spe: Number(evs.spe || 0),
      },
      ivs: {
        hp: Number(ivs.hp ?? 31),
        atk: Number(ivs.atk ?? 31),
        def: Number(ivs.def ?? 31),
        spa: Number(ivs.spa ?? 31),
        spd: Number(ivs.spd ?? 31),
        spe: Number(ivs.spe ?? 31),
      },
      gender: p.gender || "",
      level: Number(p.level || 100),
      shiny: Boolean(p.shiny),
      teraType: allowTera ? (p.teraType || p.tera || undefined) : undefined,
    };
  });
}

function typeMultiplier(dex, moveType, defTypes) {
  if (!moveType || moveType === "Stellar") return 1;
  const typeData = dex.types.get(moveType);
  if (!typeData || !typeData.exists) return 1;
  let mult = 1;
  for (const dt of defTypes || []) {
    const code = typeData.damageTaken ? undefined : null;
    const defData = dex.types.get(dt);
    if (!defData || !defData.exists) continue;
    const taken = defData.damageTaken[moveType];
    if (taken === 1) mult *= 2;
    else if (taken === 2) mult *= 0.5;
    else if (taken === 3) mult *= 0;
  }
  return mult;
}

function parseSpeciesFromIdent(details) {
  return String(details || "").split(",")[0].trim();
}

function parseHpRatio(condition) {
  if (!condition || String(condition).includes("fnt")) return 0;
  const m = String(condition).match(/(\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)/);
  if (!m) return 1;
  return Number(m[1]) / Math.max(Number(m[2]), 1);
}

const HAZARD_SET = new Set(["stealthrock", "spikes", "toxicspikes", "stickyweb"]);
const SETUP_SET = new Set(["swordsdance", "nastyplot", "calmmind", "dragondance", "bulkup", "quiverdance", "shellsmash"]);
const RECOV_SET = new Set(["recover", "roost", "slackoff", "softboiled", "shoreup", "moonlight", "synthesis", "wish", "strengthsap", "rest", "milkdrink", "morningsun"]);
const STATUS_SET = new Set(["willowisp", "toxic", "thunderwave", "spore", "glare", "encore", "taunt"]);

function pickAction(req, dex, oppSpeciesName, rng, iq = "balanced") {
  if (req.wait) return null;
  if (req.teamPreview) return "default";

  const sidePokemon = req.side?.pokemon || [];
  const aliveIndices = [];
  for (let i = 0; i < sidePokemon.length; i++) {
    if (!sidePokemon[i].active && !String(sidePokemon[i].condition || "").includes("fnt")) {
      aliveIndices.push(i + 1);
    }
  }

  // Forced switch after faint / pivot
  if (req.forceSwitch && req.forceSwitch[0]) {
    if (!aliveIndices.length) return "pass";
    if (iq === "low" || !oppSpeciesName) {
      return `switch ${aliveIndices[Math.floor(rng() * aliveIndices.length)]}`;
    }
    const oppSp = dex.species.get(oppSpeciesName);
    const oppTypes = oppSp?.exists ? oppSp.types : [];
    let bestIdx = aliveIndices[0];
    let bestScore = -999;
    for (const idx of aliveIndices) {
      const spName = parseSpeciesFromIdent(sidePokemon[idx - 1].details);
      const sp = dex.species.get(spName);
      if (!sp?.exists) continue;
      let score = parseHpRatio(sidePokemon[idx - 1].condition) * 20;
      for (const ot of oppTypes) {
        const m = typeMultiplier(dex, ot, sp.types);
        if (m === 0) score += 25;
        else if (m < 1) score += 12;
        else if (m > 1) score -= 12;
      }
      for (const mt of sp.types) {
        const m = typeMultiplier(dex, mt, oppTypes);
        if (m > 1) score += 10;
      }
      score += (sp.baseStats?.spe || 80) * 0.05 + rng() * 6;
      if (score > bestScore) { bestScore = score; bestIdx = idx; }
    }
    return `switch ${bestIdx}`;
  }

  const activeData = req.active?.[0];
  if (!activeData) return "default";

  const moves = activeData.moves || [];
  const usable = [];
  for (let i = 0; i < moves.length; i++) {
    const mv = moves[i];
    if (!mv.disabled && (mv.pp === undefined || mv.pp > 0)) {
      usable.push({ idx: i + 1, mv });
    }
  }
  if (!usable.length) {
    return aliveIndices.length ? `switch ${aliveIndices[0]}` : "move 1";
  }

  const oppSp = oppSpeciesName ? dex.species.get(oppSpeciesName) : null;
  const oppTypes = oppSp?.exists ? oppSp.types : [];
  const activeMon = sidePokemon.find(p => p.active);
  const mySp = activeMon ? dex.species.get(parseSpeciesFromIdent(activeMon.details)) : null;
  const myTypes = mySp?.exists ? mySp.types : [];
  const myHp = activeMon ? parseHpRatio(activeMon.condition) : 1;

  let bestChoice = `move ${usable[0].idx}`;
  let bestScore = -999;

  for (const { idx, mv } of usable) {
    const mInfo = dex.moves.get(mv.id || mv.move);
    let score = 10 + rng() * 8;
    if (mInfo?.exists) {
      if (mInfo.category === "Physical" || mInfo.category === "Special") {
        let bp = Number(mInfo.basePower || 60);
        if (bp === 0) bp = 65;
        const mult = typeMultiplier(dex, mInfo.type, oppTypes);
        const stab = myTypes.includes(mInfo.type) ? 1.5 : 1.0;
        score = bp * mult * stab * (mInfo.accuracy === true ? 1 : (Number(mInfo.accuracy || 90) / 100));
        if (mult === 0) score = -50;
        if (mInfo.priority > 0 && iq !== "low") score += 12;
      } else {
        // Status move intelligence
        if (iq === "low") {
          score = 18 + rng() * 18;
        } else {
          if (HAZARD_SET.has(mInfo.id)) score = myHp > 0.5 ? 55 : 18;
          else if (RECOV_SET.has(mInfo.id)) score = myHp < 0.55 ? 78 : 12;
          else if (SETUP_SET.has(mInfo.id)) score = myHp > 0.65 ? 52 : 15;
          else if (STATUS_SET.has(mInfo.id)) score = myHp > 0.45 ? 46 : 16;
          else score = 26;
        }
      }
    }
    if (score > bestScore) { bestScore = score; bestChoice = `move ${idx}`; }
  }

  // Defensive switch if terrible matchup and not trapped
  if (iq !== "low" && !activeData.trapped && aliveIndices.length && bestScore < 28 && rng() < (iq === "expert" ? 0.65 : 0.42)) {
    const oppTypesNow = oppTypes;
    for (const swIdx of aliveIndices) {
      const sp = dex.species.get(parseSpeciesFromIdent(sidePokemon[swIdx - 1].details));
      if (!sp?.exists || parseHpRatio(sidePokemon[swIdx - 1].condition) < 0.35) continue;
      let defGood = true;
      for (const ot of oppTypesNow) {
        if (typeMultiplier(dex, ot, sp.types) >= 2) defGood = false;
      }
      if (defGood) return `switch ${swIdx}`;
    }
  }

  // Small chance of Tera on high/expert IQ when available
  if ((iq === "high" || iq === "expert") && activeData.canTerastallize && bestScore >= 60 && myHp > 0.4 && rng() < 0.35) {
    if (bestChoice.startsWith("move ")) return `${bestChoice} terastallize`;
  }

  return bestChoice;
}

function mulberry32(a) {
  return function () {
    let t = (a += 0x6d2b79f5);
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

async function runOneBattle(format, dex, team1Packed, team2Packed, seedNum, maxTurns = 100, botLevel = "balanced") {
  const rng = mulberry32(seedNum);
  const battleStream = new BattleStream();
  const streams = getPlayerStreams(battleStream);

  let winner = null;
  let turns = 0;
  let p1Active = "";
  let p2Active = "";
  const p1Hps = {};
  const p2Hps = {};
  const p2Seen = new Set();

  const updateHp = (line, map) => {
    const parts = line.split("|");
    if (parts.length < 4) return;
    const slot = parts[2].split(":")[0];
    map[parts[2]] = parseHpRatio(parts[3]);
    return slot;
  };

  let done = false;

  const omniPromise = (async () => {
    for await (const chunk of streams.omniscient) {
      if (done) break;
      for (const line of chunk.split("\n")) {
        if (line.startsWith("|turn|")) {
          turns = Number(line.split("|")[2]) || turns;
        } else if (line.startsWith("|switch|p1") || line.startsWith("|drag|p1")) {
          const parts = line.split("|");
          p1Active = parseSpeciesFromIdent(parts[3]);
          updateHp(line, p1Hps);
        } else if (line.startsWith("|switch|p2") || line.startsWith("|drag|p2")) {
          const parts = line.split("|");
          p2Active = parseSpeciesFromIdent(parts[3]);
          p2Seen.add(p2Active);
          updateHp(line, p2Hps);
        } else if (line.startsWith("|-damage|p1") || line.startsWith("|-heal|p1")) {
          updateHp(line, p1Hps);
        } else if (line.startsWith("|-damage|p2") || line.startsWith("|-heal|p2")) {
          updateHp(line, p2Hps);
        } else if (line.startsWith("|faint|p1")) {
          p1Hps[line.split("|")[2]] = 0;
        } else if (line.startsWith("|faint|p2")) {
          p2Hps[line.split("|")[2]] = 0;
        } else if (line.startsWith("|win|")) {
          winner = line.split("|")[2].trim();
          done = true;
        } else if (line === "|tie" || line.startsWith("|tie|")) {
          winner = "tie";
          done = true;
        }
      }
      if (done || (turns >= maxTurns && !winner)) {
        done = true;
        break;
      }
    }
  })();

  const makePlayerLoop = (stream, isP1) => (async () => {
    try {
      for await (const chunk of stream) {
        if (done || winner || turns >= maxTurns) break;
        for (const line of chunk.split("\n")) {
          if (line.startsWith("|error|")) {
            if (!done && !winner && turns < maxTurns) void stream.write("default");
          } else if (line.startsWith("|request|")) {
            const raw = line.slice("|request|".length);
            if (!raw) continue;
            const req = JSON.parse(raw);
            const action = pickAction(req, dex, isP1 ? p2Active : p1Active, rng, botLevel);
            if (action && !done && !winner && turns < maxTurns) {
              void stream.write(action);
            }
          }
        }
      }
    } catch {}
  })();

  void makePlayerLoop(streams.p1, true);
  void makePlayerLoop(streams.p2, false);

  const seedArr = [seedNum & 0xffff, (seedNum >>> 8) & 0xffff, (seedNum >>> 16) & 0xffff, 0x1234];
  void streams.omniscient.write(`>start {"formatid":"${format}","seed":[${seedArr.join(",")}]}`);
  void streams.omniscient.write(`>player p1 {"name":"Candidate","team":"${team1Packed}"}`);
  void streams.omniscient.write(`>player p2 {"name":"Opponent","team":"${team2Packed}"}`);

  let timer;
  await Promise.race([
    omniPromise,
    new Promise(resolve => { timer = setTimeout(resolve, 2500); }),
  ]);
  clearTimeout(timer);
  done = true;
  try { battleStream.pushEnd(); } catch {}
  try { battleStream.destroy(); } catch {}

  let result = "tie";
  let timedOut = false;
  if (winner === "Candidate") result = "win";
  else if (winner === "Opponent") result = "loss";
  else if (winner === "tie") result = "tie";
  else {
    timedOut = true;
    const p1Alive = Object.values(p1Hps).filter(v => v > 0).length;
    const p2Alive = Object.values(p2Hps).filter(v => v > 0).length;
    if (p1Alive > p2Alive) result = "win";
    else if (p2Alive > p1Alive) result = "loss";
    else {
      const s1 = Object.values(p1Hps).reduce((a, b) => a + b, 0);
      const s2 = Object.values(p2Hps).reduce((a, b) => a + b, 0);
      result = s1 > s2 ? "win" : s2 > s1 ? "loss" : "tie";
    }
  }

  return { result, turns, timedOut, oppSpecies: [...p2Seen] };
}

async function main() {
  const input = JSON.parse(fs.readFileSync(0, "utf8"));
  const format = input.format || "gen9ou";
  const dex = Dex.forFormat(format);
  const battles = Math.max(1, Math.min(500, Number(input.battles || 25)));
  const maxTurns = Math.max(30, Math.min(200, Number(input.maxTurns || 90)));
  const baseSeed = Number(input.seed || 1337);
  const botLevel = input.botLevel || "balanced";

  const candidatePacked = Teams.pack(normalizeTeam(input.candidateTeam, format));
  const opponents = (input.opponents || []).map(opp => ({
    name: opp.name || "Opponent",
    archetype: opp.archetype || "Balance",
    packed: Teams.pack(normalizeTeam(opp.team, format)),
  }));

  if (!opponents.length) {
    throw new Error("At least one opponent team is required.");
  }

  let wins = 0;
  let losses = 0;
  let ties = 0;
  let totalTurns = 0;
  let timeouts = 0;
  const byArchetype = {};
  const lossThreats = {};

  for (let i = 0; i < battles; i++) {
    const opp = opponents[i % opponents.length];
    const r = await runOneBattle(format, dex, candidatePacked, opp.packed, baseSeed + i * 7919, maxTurns, botLevel);
    totalTurns += r.turns;
    if (r.timedOut) timeouts++;

    if (!byArchetype[opp.archetype]) {
      byArchetype[opp.archetype] = { archetype: opp.archetype, wins: 0, losses: 0, ties: 0, total: 0 };
    }
    byArchetype[opp.archetype].total++;

    if (r.result === "win") { wins++; byArchetype[opp.archetype].wins++; }
    else if (r.result === "loss") {
      losses++;
      byArchetype[opp.archetype].losses++;
      for (const sp of r.oppSpecies) {
        lossThreats[sp] = (lossThreats[sp] || 0) + 1;
      }
    } else {
      ties++;
      byArchetype[opp.archetype].ties++;
    }
  }

  const matchups = Object.values(byArchetype).map(m => ({
    ...m,
    win_rate: Number(((m.wins / Math.max(m.total, 1)) * 100).toFixed(1)),
  }));
  const topLossThreats = Object.entries(lossThreats)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 6)
    .map(([species, count]) => ({ species, losses_seen: count }));

  process.stdout.write(JSON.stringify({
    success: true,
    format,
    total: battles,
    wins,
    losses,
    ties,
    win_rate: Number(((wins / battles) * 100).toFixed(1)),
    avg_turns: Number((totalTurns / battles).toFixed(1)),
    timeouts,
    matchups,
    top_loss_threats: topLossThreats,
  }));
}

main().catch(err => {
  process.stdout.write(JSON.stringify({ success: false, error: err.message }));
  process.exitCode = 1;
});
