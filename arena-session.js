const readline = require("readline");
const { BattleStream, getPlayerStreams, Teams, Dex } = require("pokemon-showdown");
const { calculate, Move, Pokemon, Generations, Field, Side } = require("@smogon/calc");

const CALC_GEN9 = Generations.get(9);

const STAT_FULL = {
  atk: "Attack",
  def: "Defense",
  spa: "Sp. Atk",
  spd: "Sp. Def",
  spe: "Speed",
};

function safeCalcDamage(attackerRaw, defenderRaw, moveName, fieldState = {}) {
  try {
    const atk = new Pokemon(CALC_GEN9, attackerRaw.species, {
      level: attackerRaw.level || 100,
      ability: attackerRaw.ability || undefined,
      item: attackerRaw.item || undefined,
      nature: attackerRaw.nature || "Serious",
      evs: attackerRaw.evs || {},
      ivs: attackerRaw.ivs || {},
      teraType: attackerRaw.teraType || undefined,
    });
    const def = new Pokemon(CALC_GEN9, defenderRaw.species, {
      level: defenderRaw.level || 100,
      ability: defenderRaw.ability || undefined,
      item: defenderRaw.item || undefined,
      nature: defenderRaw.nature || "Serious",
      evs: defenderRaw.evs || {},
      ivs: defenderRaw.ivs || {},
      teraType: defenderRaw.teraType || undefined,
    });
    const mv = new Move(CALC_GEN9, moveName);
    if (mv.category === "Status") return null;
    const fOpts = {};
    if (fieldState.weather) fOpts.weather = fieldState.weather;
    if (fieldState.terrain) fOpts.terrain = fieldState.terrain;
    if (fieldState.defenderSide) fOpts.defenderSide = new Side(fieldState.defenderSide);
    const res = calculate(CALC_GEN9, atk, def, mv, new Field(fOpts));
    const maxHP = def.maxHP();
    const [lo, hi] = res.range();
    return {
      minPct: Number(((lo / maxHP) * 100).toFixed(1)),
      maxPct: Number(((hi / maxHP) * 100).toFixed(1)),
      avgPct: ((lo + hi) / 2 / maxHP) * 100,
    };
  } catch {
    return null;
  }
}

function normalizeTeam(rawTeam, format) {
  const allowTera = !String(format || "").includes("nationaldex") && String(format || "gen9").startsWith("gen9");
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
        hp: Number(evs.hp || 0), atk: Number(evs.atk || 0), def: Number(evs.def || 0),
        spa: Number(evs.spa || 0), spd: Number(evs.spd || 0), spe: Number(evs.spe || 0),
      },
      ivs: {
        hp: Number(ivs.hp ?? 31), atk: Number(ivs.atk ?? 31), def: Number(ivs.def ?? 31),
        spa: Number(ivs.spa ?? 31), spd: Number(ivs.spd ?? 31), spe: Number(ivs.spe ?? 31),
      },
      gender: p.gender || "",
      level: Number(p.level || 100),
      shiny: Boolean(p.shiny),
      teraType: allowTera ? (p.teraType || p.tera || undefined) : undefined,
    };
  });
}

function parseSpecies(details) {
  return String(details || "").split(",")[0].trim();
}

function parseDetailsMeta(details) {
  const parts = String(details || "").split(",").map(s => s.trim()).filter(Boolean);
  const species = parts[0] || "";
  let level = 100;
  let gender = "";
  let shiny = false;
  for (const part of parts.slice(1)) {
    if (/^L\d+$/i.test(part)) level = Number(part.slice(1)) || 100;
    else if (part === "M" || part === "F") gender = part;
    else if (part.toLowerCase() === "shiny") shiny = true;
  }
  return { species, level, gender, shiny };
}

function parseIdentName(ident) {
  const s = String(ident || "");
  const idx = s.indexOf(":");
  return idx >= 0 ? s.slice(idx + 1).trim() : s.trim();
}

function parseSlotId(ident) {
  const m = String(ident || "").match(/^(p[12][a-z]?)/);
  return m ? m[1] : "";
}

function parseHp(condition) {
  if (!condition || String(condition).includes("fnt")) {
    return { cur: 0, max: 100, pct: 0, status: "fnt", fainted: true };
  }
  const parts = String(condition).trim().split(/\s+/);
  const hpPart = parts[0] || "100/100";
  const status = parts[1] || "";
  const m = hpPart.match(/(-?\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)/);
  if (!m) return { cur: 100, max: 100, pct: 100, status, fainted: false };
  const max = Math.max(1, Number(m[2]));
  const cur = Math.max(0, Math.min(max, Number(m[1])));
  const pct = cur <= 0 ? 0 : Math.max(0, Math.min(100, Math.round((cur / max) * 100)));
  const fainted = cur <= 0 || status === "fnt";
  return { cur, max, pct, status: fainted ? "fnt" : status, fainted };
}

function extractTagValue(parts, prefix) {
  for (const part of parts) {
    if (String(part || "").startsWith(prefix)) {
      return String(part).slice(prefix.length).trim();
    }
  }
  return "";
}

function typeMult(dex, moveType, defTypes) {
  if (!moveType || moveType === "Stellar") return 1;
  let mult = 1;
  for (const dt of defTypes || []) {
    const defData = dex.types.get(dt);
    if (!defData?.exists) continue;
    const code = defData.damageTaken[moveType];
    if (code === 1) mult *= 2;
    else if (code === 2) mult *= 0.5;
    else if (code === 3) mult *= 0;
  }
  return mult;
}

const HAZARD_SET = new Set(["stealthrock", "spikes", "toxicspikes", "stickyweb"]);
const SETUP_SET = new Set(["swordsdance", "nastyplot", "calmmind", "dragondance", "bulkup", "quiverdance", "shellsmash"]);
const RECOV_SET = new Set(["recover", "roost", "slackoff", "softboiled", "shoreup", "moonlight", "synthesis", "wish", "strengthsap", "rest", "milkdrink", "morningsun"]);
const STATUS_SET = new Set(["willowisp", "toxic", "thunderwave", "spore", "glare", "encore", "taunt"]);
const REMOVAL_SET = new Set(["rapidspin", "defog", "mortalspin", "tidyup"]);
const PIVOT_SET = new Set(["uturn", "voltswitch", "flipturn", "partingshot", "chillyreception"]);

function createMonRecord(dex, species, extra = {}) {
  const spData = dex?.species?.get(species);
  const originalTypes = spData?.exists ? [...spData.types] : (extra.originalTypes || []);
  return {
    species,
    nickname: extra.nickname || species,
    level: extra.level || 100,
    gender: extra.gender || "",
    shiny: Boolean(extra.shiny),
    cur: extra.cur ?? 100,
    max: extra.max ?? 100,
    pct: extra.pct ?? 100,
    status: extra.status || "",
    fainted: Boolean(extra.fainted),
    active: Boolean(extra.active),
    boosts: {},
    originalTypes,
    teraType: extra.teraType || "",
    terastallized: Boolean(extra.terastallized),
    ability: extra.ability || "",
    abilityConfidence: extra.abilityConfidence || (extra.ability ? "confirmed" : "unknown"),
    item: extra.item || "",
    itemConfidence: extra.itemConfidence || (extra.item ? "confirmed" : "unknown"),
    revealedMoves: Array.isArray(extra.revealedMoves) ? [...extra.revealedMoves] : [],
    volatiles: [],
    entryCount: Number(extra.entryCount || 0),
    dynamaxed: false,
    megaEvolved: false,
  };
}

function buildMoveMeta(dex, mvName) {
  const mvInfo = dex?.moves?.get(mvName);
  if (!mvInfo?.exists) {
    return { id: String(mvName || "").toLowerCase().replace(/[^a-z0-9]/g, ""), move: mvName, type: "Normal", category: "Physical", basePower: 0 };
  }
  return {
    id: mvInfo.id,
    move: mvInfo.name,
    type: mvInfo.type,
    category: mvInfo.category,
    basePower: mvInfo.basePower || 0,
    accuracy: mvInfo.accuracy === undefined ? true : mvInfo.accuracy,
    priority: mvInfo.priority || 0,
    multihit: Boolean(mvInfo.multihit),
    recoil: Boolean(mvInfo.recoil),
    drain: Boolean(mvInfo.drain),
    selfSwitch: Boolean(mvInfo.selfSwitch),
    heal: Boolean(mvInfo.heal),
    sideCondition: mvInfo.sideCondition || "",
    weather: mvInfo.weather || "",
    terrain: mvInfo.terrain || "",
    hasBoosts: Boolean(mvInfo.boosts || mvInfo.self?.boosts),
    isHazard: HAZARD_SET.has(mvInfo.id),
    isRemoval: REMOVAL_SET.has(mvInfo.id),
    isSetup: SETUP_SET.has(mvInfo.id),
    isSpread: ["allAdjacent", "allAdjacentFoes"].includes(mvInfo.target),
  };
}

function evaluateChoices(req, dex, oppSpeciesName, iq = "high", myHazards = [], oppHazards = [], ctx = {}) {
  const sidePokemon = req.side?.pokemon || [];
  const aliveIndices = [];
  for (let i = 0; i < sidePokemon.length; i++) {
    if (!sidePokemon[i].active && !String(sidePokemon[i].condition || "").includes("fnt")) {
      aliveIndices.push(i + 1);
    }
  }
  if (req.teamPreview) {
    return { bestChoice: "default", bestLabel: "Lead slot 1", bestScore: 50, reason: "Standard lead", ranked: [] };
  }
  const oppSp = oppSpeciesName ? dex.species.get(oppSpeciesName) : null;
  const oppTypes = oppSp?.exists ? oppSp.types : [];
  const activeMon = sidePokemon.find(p => p.active);
  const mySp = activeMon ? dex.species.get(parseSpecies(activeMon.details)) : null;
  const myTypes = mySp?.exists ? mySp.types : [];
  const myHp = activeMon ? parseHp(activeMon.condition).pct / 100 : 1;
  const oppHpPct = ctx.oppHpPct ?? 100;
  const mySpe = mySp?.exists ? mySp.baseStats.spe : 80;
  const oppSpe = oppSp?.exists ? oppSp.baseStats.spe : 80;
  const faster = mySpe >= oppSpe;
  const useCalc = (iq === "expert" || iq === "high") && mySp?.exists && oppSp?.exists;
  const myFull = ctx.myTeamMap?.[mySp?.name?.toLowerCase()] || { species: mySp?.name, ability: activeMon?.baseAbility || activeMon?.ability, item: activeMon?.item };
  const oppFull = ctx.oppTeamMap?.[oppSp?.name?.toLowerCase()] || { species: oppSp?.name };
  const fieldState = { weather: ctx.weather || "", terrain: ctx.terrain || "" };

  const ranked = [];

  if (req.forceSwitch && req.forceSwitch[0]) {
    for (const idx of aliveIndices) {
      const spName = parseSpecies(sidePokemon[idx - 1].details);
      const sp = dex.species.get(spName);
      const hp = parseHp(sidePokemon[idx - 1].condition).pct / 100;
      let score = hp * 25;
      let reason = "Healthy switch-in";
      if (sp?.exists && iq !== "low") {
        let resists = 0, weak = 0;
        for (const ot of oppTypes) {
          const m = typeMult(dex, ot, sp.types);
          if (m === 0) { score += 32; resists++; }
          else if (m < 1) { score += 16; resists++; }
          else if (m > 1) { score -= 16; weak++; }
        }
        for (const mt of sp.types) {
          if (typeMult(dex, mt, oppTypes) > 1) score += 12;
        }
        if (iq === "high" || iq === "expert") {
          score += (sp.baseStats.spe || 80) * 0.08;
        }
        reason = resists > 0 && weak === 0 ? `Resists/immune to ${oppSpeciesName}` : (weak > 0 ? `Risky vs ${oppSpeciesName}'s STAB` : "Neutral switch-in");
      }
      ranked.push({ choice: `switch ${idx}`, label: `Switch → ${spName}`, score: Math.round(score), reason });
    }
  } else {
    const activeData = req.active?.[0];
    const moves = activeData?.moves || [];
    for (let i = 0; i < moves.length; i++) {
      const mv = moves[i];
      if (mv.disabled || (mv.pp !== undefined && mv.pp <= 0)) continue;
      const mInfo = dex.moves.get(mv.id || mv.move);
      let score = 15;
      let reason = "Usable move";
      let isImmune = false;

      if (mInfo?.exists) {
        if (mInfo.category === "Physical" || mInfo.category === "Special") {
          let bp = Number(mInfo.basePower || 65);
          if (bp === 0) bp = 65;
          const mult = typeMult(dex, mInfo.type, oppTypes);
          const stab = myTypes.includes(mInfo.type) ? 1.5 : 1.0;
          const acc = mInfo.accuracy === true ? 1.0 : Number(mInfo.accuracy || 90) / 100;
          if (mult === 0) {
            score = -20;
            isImmune = true;
            reason = `${oppSpeciesName} is immune to ${mInfo.type}!`;
          } else if (useCalc) {
            const calc = safeCalcDamage(myFull, oppFull, mInfo.name, fieldState);
            if (calc && calc.maxPct === 0) {
              score = -20;
              isImmune = true;
              reason = `${oppSpeciesName} is immune to ${mInfo.name} (0%)!`;
            } else if (calc) {
              score = Math.min(92, 18 + calc.avgPct * 0.72 * acc);
              if (calc.minPct >= oppHpPct) {
                score = Math.min(100, score + (faster || mInfo.priority > 0 ? 28 : 14));
                reason = `Guaranteed KO (${calc.minPct}–${calc.maxPct}%)`;
              } else if (calc.maxPct >= oppHpPct) {
                score = Math.min(98, score + (faster || mInfo.priority > 0 ? 18 : 8));
                reason = `KO roll (${calc.minPct}–${calc.maxPct}%)`;
              } else if (calc.avgPct * 2 >= oppHpPct) {
                score = Math.min(90, score + 10);
                reason = `2HKO (${calc.minPct}–${calc.maxPct}%)`;
              } else {
                reason = `Deals ${calc.minPct}–${calc.maxPct}%`;
              }
              if (mInfo.priority > 0 && !faster) { score += 10; reason += " · Priority"; }
              if (PIVOT_SET.has(mInfo.id)) { score += iq === "expert" ? 16 : 9; reason += " · Pivot momentum"; }
            } else {
              score = Math.min(100, bp * mult * stab * acc * 0.55);
              reason = mult >= 2 ? `Super effective (${mult}×)` : `Neutral (${bp} BP)`;
            }
          } else {
            score = Math.min(100, bp * mult * stab * acc * 0.55);
            if (mult >= 2) reason = `Super effective (${mult}×) ${stab > 1 ? "+ STAB" : ""}`;
            else if (mult <= 0.5) reason = `Resisted (${mult}×)`;
            else reason = stab > 1 ? `Strong STAB (${bp} BP)` : `Neutral coverage (${bp} BP)`;

            if (iq === "high" || iq === "expert") {
              if (mInfo.priority > 0 && !faster) { score += 16; reason += " · Priority advantage"; }
              if (PIVOT_SET.has(mInfo.id)) { score += iq === "expert" ? 18 : 11; reason += " · Keeps momentum"; }
            }
          }
        } else {
          if (iq === "low") {
            score = 18;
            reason = "Status/utility move";
          } else if (HAZARD_SET.has(mInfo.id)) {
            const already = oppHazards.some(h => h.toLowerCase().replace(/\s+/g, "") === mInfo.id);
            score = already ? 5 : (myHp > 0.55 ? 62 : 25);
            reason = already ? "Hazard already active" : "Sets valuable entry hazards";
          } else if (REMOVAL_SET.has(mInfo.id)) {
            score = myHazards.length ? (myHp > 0.45 ? 66 : 38) : 12;
            reason = myHazards.length ? "Clears hazards from your side" : "No hazards to clear";
          } else if (RECOV_SET.has(mInfo.id)) {
            score = myHp <= 0.55 ? 76 : (myHp <= 0.72 ? 42 : 10);
            reason = myHp <= 0.55 ? "Good turn to recover HP" : "Already healthy";
          } else if (SETUP_SET.has(mInfo.id)) {
            score = myHp >= 0.7 ? (iq === "expert" ? 68 : 58) : 16;
            reason = myHp >= 0.7 ? "Strong setup opportunity" : "Too low HP to safely set up";
          } else if (STATUS_SET.has(mInfo.id)) {
            score = myHp >= 0.45 ? 52 : 22;
            reason = "Disrupts opponent progress";
          } else {
            score = 26;
            reason = "Utility move";
          }
        }
      }

      ranked.push({
        choice: `move ${i + 1}`,
        label: mv.move || mv.id,
        score: Math.round(score),
        reason,
        isImmune,
      });
    }

    if (iq !== "low" && !activeData?.trapped && aliveIndices.length) {
      const myMaxMoveScore = Math.max(-99, ...ranked.map(r => r.score));
      const threatened = oppTypes.some(ot => typeMult(dex, ot, myTypes) >= 2) && !faster;
      for (const swIdx of aliveIndices) {
        const spName = parseSpecies(sidePokemon[swIdx - 1].details);
        const sp = dex.species.get(spName);
        if (!sp?.exists) continue;
        const hp = parseHp(sidePokemon[swIdx - 1].condition).pct / 100;
        if (hp < 0.3) continue;
        let resistsAll = true;
        let hasResist = false;
        for (const ot of oppTypes) {
          const m = typeMult(dex, ot, sp.types);
          if (m >= 2) resistsAll = false;
          if (m <= 0.5) hasResist = true;
        }
        let swScore = 22 + hp * 10;
        if (resistsAll && hasResist) swScore += 28;
        if (threatened && resistsAll) swScore += 20;
        if (myMaxMoveScore < 30 && resistsAll) swScore += 18;
        if (iq === "expert" && !threatened && myMaxMoveScore >= 60) swScore -= 10;
        ranked.push({
          choice: `switch ${swIdx}`,
          label: `Switch → ${spName}`,
          score: Math.round(swScore),
          reason: resistsAll && hasResist ? `Safe defensive check to ${oppSpeciesName}` : "Alternative pivot",
        });
      }
    }
  }

  ranked.sort((a, b) => b.score - a.score);
  const top = ranked[0] || { choice: "default", label: "Default", score: 50, reason: "Fallback action" };

  let bestChoice = top.choice;
  if ((iq === "high" || iq === "expert") && req.active?.[0]?.canTerastallize && bestChoice.startsWith("move ") && top.score >= 62 && myHp > 0.45 && Math.random() < (iq === "expert" ? 0.35 : 0.2)) {
    bestChoice = `${bestChoice} terastallize`;
  }

  return { bestChoice, bestLabel: top.label, bestScore: top.score, reason: top.reason, ranked };
}

class ArenaSession {
  constructor() {
    this.battleStream = null;
    this.streams = null;
    this.dex = null;
    this.format = "gen9ou";
    this.botLevel = "balanced";
    this.useTeamPreview = false;
    this.p1Mons = {}; // independent per-Pokémon records keyed by species
    this.p2Mons = {};
    this.p1SlotSpecies = {}; // e.g. { p1a: "Dragapult" }
    this.p2SlotSpecies = {};
    this.p1TeamMap = {};
    this.p2TeamMap = {};
    this.state = this._emptyState();
    this.pendingEval = null;
    this.lastP1Action = null;
    this.lastP2Action = null;
  }

  _emptyState() {
    return {
      status: "idle",
      turn: 0,
      winner: null,
      weather: "",
      terrain: "",
      trickRoom: false,
      p1Hazards: [],
      p2Hazards: [],
      p1Boosts: {},
      p2Boosts: {},
      p1Tera: "",
      p2Tera: "",
      p1UsedTera: false,
      p2UsedTera: false,
      p1Active: "",
      p2Active: "",
      p1ActiveMeta: null,
      p2ActiveMeta: null,
      p1Preview: [],
      p2Preview: [],
      teamPreview: null,
      p1Request: null,
      p2TeamSeen: [],
      p1Side: [],
      p2Side: {},
      events: [],
      log: [],
      turnHistory: [],
    };
  }

  _ensureMon(side, species, detailsMeta = {}) {
    if (!species) return null;
    const map = side === "p1" ? this.p1Mons : this.p2Mons;
    if (!map[species]) {
      const known = side === "p1" ? this.p1TeamMap[species.toLowerCase()] : null;
      map[species] = createMonRecord(this.dex, species, {
        level: detailsMeta.level || known?.level || 100,
        gender: detailsMeta.gender || known?.gender || "",
        shiny: Boolean(detailsMeta.shiny || known?.shiny),
        ability: side === "p1" ? (known?.ability || "") : "",
        abilityConfidence: side === "p1" && known?.ability ? "confirmed" : "unknown",
        item: side === "p1" ? (known?.item || "") : "",
        itemConfidence: side === "p1" && known?.item ? "confirmed" : "unknown",
      });
    }
    return map[species];
  }

  _activeMonFor(side, ident = "") {
    const slotId = parseSlotId(ident);
    const slotMap = side === "p1" ? this.p1SlotSpecies : this.p2SlotSpecies;
    const sp = (slotId && slotMap[slotId]) || (side === "p1" ? this.state.p1Active : this.state.p2Active);
    if (!sp) return null;
    return this._ensureMon(side, sp);
  }

  _syncActiveSnapshots() {
    const p1m = this.state.p1Active ? this.p1Mons[this.state.p1Active] : null;
    const p2m = this.state.p2Active ? this.p2Mons[this.state.p2Active] : null;
    // CRITICAL: Tera state belongs strictly to the active Pokémon's own record!
    this.state.p1Tera = p1m && p1m.terastallized ? p1m.teraType : "";
    this.state.p2Tera = p2m && p2m.terastallized ? p2m.teraType : "";
    this.state.p1Boosts = p1m ? { ...p1m.boosts } : {};
    this.state.p2Boosts = p2m ? { ...p2m.boosts } : {};
    this.state.p1ActiveMeta = p1m ? { ...p1m, boosts: { ...p1m.boosts }, volatiles: [...p1m.volatiles], originalTypes: [...p1m.originalTypes], revealedMoves: [...p1m.revealedMoves] } : null;
    this.state.p2ActiveMeta = p2m ? { ...p2m, boosts: { ...p2m.boosts }, volatiles: [...p2m.volatiles], originalTypes: [...p2m.originalTypes], revealedMoves: [...p2m.revealedMoves] } : null;

    // Mirror authoritative p2Side HP/status/tera records
    for (const [sp, m] of Object.entries(this.p2Mons)) {
      this.state.p2Side[sp] = {
        cur: m.cur,
        max: m.max,
        pct: m.pct,
        status: m.status,
        fainted: m.fainted,
        level: m.level,
        gender: m.gender,
        shiny: m.shiny,
        originalTypes: [...m.originalTypes],
        teraType: m.terastallized ? m.teraType : "",
        terastallized: m.terastallized,
        ability: m.ability,
        abilityConfidence: m.abilityConfidence,
        item: m.item,
        itemConfidence: m.itemConfidence,
        revealedMoves: [...m.revealedMoves],
        volatiles: [...m.volatiles],
        boosts: { ...m.boosts },
      };
    }

    // Mirror authoritative independent flags onto p1Side entries
    this.state.p1Side = (this.state.p1Side || []).map(pk => {
      const m = this.p1Mons[pk.species];
      if (!m) return pk;
      return {
        ...pk,
        cur: m.cur,
        max: m.max,
        pct: m.pct,
        status: m.status,
        fainted: m.fainted,
        originalTypes: [...m.originalTypes],
        teraType: m.terastallized ? m.teraType : "",
        terastallized: m.terastallized,
        ability: m.ability || pk.ability,
        item: m.item || pk.item,
        volatiles: [...m.volatiles],
        boosts: { ...m.boosts },
      };
    });
  }

  applyProtocolLine(line) {
    if (!line) return;
    const p = line.split("|");
    const cmd = p[1];

    if (cmd === "poke") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const meta = parseDetailsMeta(p[3]);
      if (!meta.species) return;
      const mon = this._ensureMon(side, meta.species, meta);
      const entry = {
        species: meta.species,
        level: meta.level,
        gender: meta.gender,
        shiny: meta.shiny,
        types: [...(mon?.originalTypes || [])],
      };
      const arr = side === "p1" ? this.state.p1Preview : this.state.p2Preview;
      if (arr.length < 6) arr.push(entry);
    } else if (cmd === "turn") {
      this.state.turn = Number(p[2]) || this.state.turn;
      this.state.log.push(`— Turn ${this.state.turn} —`);
    } else if (cmd === "switch" || cmd === "drag" || cmd === "replace") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const slotId = parseSlotId(p[2]) || (side === "p1" ? "p1a" : "p2a");
      const meta = parseDetailsMeta(p[3]);
      const monMap = side === "p1" ? this.p1Mons : this.p2Mons;
      const slotMap = side === "p1" ? this.p1SlotSpecies : this.p2SlotSpecies;

      // Clear previous active mon on this slot (preserving its Tera, HP, revealed item/ability!)
      const prevSp = slotMap[slotId];
      if (prevSp && monMap[prevSp] && prevSp !== meta.species) {
        monMap[prevSp].active = false;
        monMap[prevSp].boosts = {};
        monMap[prevSp].volatiles = [];
      }

      const mon = this._ensureMon(side, meta.species, meta);
      const hp = parseHp(p[4]);
      mon.cur = hp.cur;
      mon.max = hp.max;
      mon.pct = hp.pct;
      mon.status = hp.status;
      mon.fainted = hp.fainted;
      mon.active = true;
      mon.boosts = {};
      mon.volatiles = [];
      mon.entryCount += 1;
      slotMap[slotId] = meta.species;

      if (side === "p1") {
        this.state.p1Active = meta.species;
        this.state.log.push(`You sent out ${meta.species}!`);
      } else {
        this.state.p2Active = meta.species;
        if (!this.state.p2TeamSeen.includes(meta.species)) this.state.p2TeamSeen.push(meta.species);
        this.state.log.push(`Opponent sent out ${meta.species}!`);
      }
      this.state.events.push({ kind: cmd === "replace" ? "replace" : "switch", side, species: meta.species, prevSpecies: prevSp || "" });
      this._syncActiveSnapshots();
    } else if (cmd === "detailschange" || cmd === "-formechange") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const oldMon = this._activeMonFor(side, p[2]);
      const newMeta = parseDetailsMeta(p[3]);
      if (oldMon && newMeta.species) {
        const spData = this.dex?.species?.get(newMeta.species);
        if (spData?.exists) oldMon.originalTypes = [...spData.types];
        if (cmd === "detailschange" && newMeta.species !== oldMon.species) {
          const map = side === "p1" ? this.p1Mons : this.p2Mons;
          const slotId = parseSlotId(p[2]);
          const slotMap = side === "p1" ? this.p1SlotSpecies : this.p2SlotSpecies;
          oldMon.species = newMeta.species;
          map[newMeta.species] = oldMon;
          if (slotId) slotMap[slotId] = newMeta.species;
          if (side === "p1") this.state.p1Active = newMeta.species;
          else this.state.p2Active = newMeta.species;
        }
        this._syncActiveSnapshots();
      }
    } else if (cmd === "move") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const who = side === "p1" ? "Your" : "Opp's";
      const monName = parseIdentName(p[2]) || mon?.species || "";
      const mvName = p[3] || "";
      const mvMeta = buildMoveMeta(this.dex, mvName);
      if (mon && mvName && !mon.revealedMoves.includes(mvMeta.move)) {
        mon.revealedMoves.push(mvMeta.move);
      }
      this.state.events.push({ kind: "move", side, species: mon?.species || monName, ...mvMeta });
      this.state.log.push(`${who} ${monName} used ${mvMeta.move}!`);
      if (side === "p2") this.lastP2Action = mvMeta.move;
    } else if (cmd === "-damage" || cmd === "-heal") {
      const isDmg = cmd === "-damage";
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const nextHp = parseHp(p[3]);
      const prevPct = mon ? mon.pct : (isDmg ? 100 : 0);
      if (mon) {
        mon.cur = nextHp.cur;
        mon.max = nextHp.max;
        mon.pct = nextHp.pct;
        mon.status = nextHp.status;
        mon.fainted = nextHp.fainted;
      }
      const fromItem = extractTagValue(p.slice(4), "[from] item: ");
      const fromAbil = extractTagValue(p.slice(4), "[from] ability: ");
      const fromOther = extractTagValue(p.slice(4), "[from] ");
      const who = side === "p1" ? "Your" : "Opp's";
      const monName = parseIdentName(p[2]) || mon?.species || "";

      if (fromItem && mon) {
        mon.item = fromItem;
        mon.itemConfidence = "confirmed";
        this.state.events.push({ kind: "item_effect", side, species: mon.species, item: fromItem, effect: isDmg ? "damage" : "heal" });
        this.state.log.push(`${who} ${monName} ${isDmg ? "took damage" : "recovered HP"} from ${fromItem}!`);
      } else if (fromAbil && mon) {
        mon.ability = fromAbil;
        mon.abilityConfidence = "confirmed";
        this.state.events.push({ kind: "ability", side, species: mon.species, ability: fromAbil });
        this.state.log.push(`${who} ${monName}'s ${fromAbil} ${isDmg ? "activated" : "restored HP"}!`);
      } else if (fromOther && !fromOther.startsWith("item:") && !fromOther.startsWith("ability:")) {
        if (/recoil|psn|tox|brn|sandstorm|stealth rock|spikes|leech seed|salt cure/i.test(fromOther)) {
          this.state.log.push(`${who} ${monName} was hurt by ${fromOther}!`);
        }
      }

      const deltaPct = isDmg ? Math.max(0, prevPct - nextHp.pct) : Math.max(0, nextHp.pct - prevPct);
      this.state.events.push({
        kind: isDmg ? "damage" : "heal",
        side,
        species: mon?.species || monName,
        deltaPct,
        newPct: nextHp.pct,
        cur: nextHp.cur,
        max: nextHp.max,
        fainted: nextHp.fainted,
        source: fromItem || fromAbil || fromOther || "",
      });
      this._syncActiveSnapshots();
    } else if (cmd === "-supereffective") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      this.state.events.push({ kind: "supereffective", side });
      this.state.log.push("It's super effective!");
    } else if (cmd === "-resisted") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      this.state.events.push({ kind: "resisted", side });
    } else if (cmd === "-immune") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      this.state.events.push({ kind: "immune", side });
      this.state.log.push("It had no effect!");
    } else if (cmd === "-crit") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      this.state.events.push({ kind: "crit", side });
      this.state.log.push("A critical hit!");
    } else if (cmd === "-boost" || cmd === "-unboost") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const stat = p[3] || "";
      const amt = Number(p[4] || 1);
      const isUp = cmd === "-boost";
      const mon = this._activeMonFor(side, p[2]);
      if (mon && stat) {
        mon.boosts[stat] = Math.max(-6, Math.min(6, (mon.boosts[stat] || 0) + (isUp ? amt : -amt)));
      }
      const fromItem = extractTagValue(p.slice(5), "[from] item: ");
      if (fromItem && mon) {
        mon.item = fromItem;
        mon.itemConfidence = "confirmed";
        this.state.events.push({ kind: "item_effect", side, species: mon.species, item: fromItem, effect: "boost" });
      }
      this.state.events.push({ kind: isUp ? "boost" : "unboost", side, species: mon?.species || "", stat, amt });
      this._syncActiveSnapshots();
    } else if (cmd === "-status") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      if (mon && !mon.fainted) mon.status = p[3] || "";
      this.state.events.push({ kind: "status", side, species: mon?.species || "", status: p[3] || "" });
      this._syncActiveSnapshots();
    } else if (cmd === "-curestatus") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      if (mon && !mon.fainted) mon.status = "";
      this._syncActiveSnapshots();
    } else if (cmd === "-ability") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const abil = p[3] || "";
      const who = side === "p1" ? "Your" : "Opp's";
      const monName = parseIdentName(p[2]) || mon?.species || "";
      if (mon && abil) {
        mon.ability = abil;
        mon.abilityConfidence = "confirmed";
      }
      this.state.events.push({ kind: "ability", side, species: mon?.species || monName, ability: abil });
      this.state.log.push(`${who} ${monName}'s ${abil}!`);
      this._syncActiveSnapshots();
    } else if (cmd === "-item") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const item = p[3] || "";
      const who = side === "p1" ? "Your" : "Opp's";
      const monName = parseIdentName(p[2]) || mon?.species || "";
      if (mon && item) {
        mon.item = item;
        mon.itemConfidence = "confirmed";
      }
      this.state.events.push({ kind: "item", side, species: mon?.species || monName, item });
      this.state.log.push(`${who} ${monName} revealed ${item}!`);
      this._syncActiveSnapshots();
    } else if (cmd === "-enditem") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const item = p[3] || "";
      const who = side === "p1" ? "Your" : "Opp's";
      const monName = parseIdentName(p[2]) || mon?.species || "";
      if (mon && item) {
        mon.item = item;
        mon.itemConfidence = "confirmed";
        if (!mon.volatiles.includes(`${item} (used)`)) mon.volatiles.push(`${item} (used)`);
      }
      const isBooster = item.toLowerCase() === "booster energy";
      this.state.events.push({ kind: "enditem", side, species: mon?.species || monName, item, isBooster });
      this.state.log.push(`${who} ${monName} used its ${item}!`);
      this._syncActiveSnapshots();
    } else if (cmd === "-activate") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const eff = p[3] || "";
      const who = side === "p1" ? "Your" : "Opp's";
      const monName = parseIdentName(p[2]) || mon?.species || "";
      if (eff.startsWith("ability: ") && mon) {
        const ab = eff.slice(9).trim();
        mon.ability = ab;
        mon.abilityConfidence = "confirmed";
        this.state.events.push({ kind: "ability", side, species: mon.species, ability: ab });
        this.state.log.push(`${who} ${monName}'s ${ab} activated!`);
      } else if (eff.startsWith("item: ") && mon) {
        const it = eff.slice(6).trim();
        mon.item = it;
        mon.itemConfidence = "confirmed";
        this.state.events.push({ kind: "item_effect", side, species: mon.species, item: it, effect: "activate" });
        this.state.log.push(`${who} ${monName}'s ${it} activated!`);
      }
      this._syncActiveSnapshots();
    } else if (cmd === "-start") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const eff = p[3] || "";
      const who = side === "p1" ? "Your" : "Opp's";
      const monName = parseIdentName(p[2]) || mon?.species || "";
      const fromItem = extractTagValue(p.slice(4), "[from] item: ");
      const qm = eff.match(/^(quarkdrive|protosynthesis)(atk|def|spa|spd|spe)$/i);
      if (qm && mon) {
        const abName = qm[1].toLowerCase() === "quarkdrive" ? "Quark Drive" : "Protosynthesis";
        const statKey = qm[2].toLowerCase();
        const statLabel = STAT_FULL[statKey] || statKey.toUpperCase();
        mon.ability = abName;
        mon.abilityConfidence = "confirmed";
        const fromBooster = fromItem.toLowerCase() === "booster energy" || mon.volatiles.includes("Booster Energy (used)");
        if (fromItem) {
          mon.item = fromItem;
          mon.itemConfidence = "confirmed";
        }
        const vTag = `${abName}: ${statLabel}`;
        mon.volatiles = mon.volatiles.filter(v => !v.startsWith(`${abName}:`));
        mon.volatiles.push(vTag);
        this.state.events.push({
          kind: "booster",
          side,
          species: mon.species,
          ability: abName,
          stat: statKey,
          statLabel,
          fromBooster,
          item: fromItem || (fromBooster ? "Booster Energy" : ""),
        });
        this.state.log.push(
          fromBooster
            ? `⚡ ${who} ${monName} activated Booster Energy! (${abName} boosted ${statLabel}!)`
            : `⚡ ${who} ${monName}'s ${abName} activated! (${statLabel} boosted!)`
        );
        this._syncActiveSnapshots();
      } else if (eff === "Dynamax" && mon) {
        mon.dynamaxed = true;
        this.state.events.push({ kind: "dynamax", side, species: mon.species });
        this.state.log.push(`${who} ${monName} Dynamaxed!`);
        this._syncActiveSnapshots();
      }
    } else if (cmd === "-end") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const eff = p[3] || "";
      if (mon) {
        if (/^quarkdrive/i.test(eff)) mon.volatiles = mon.volatiles.filter(v => !v.startsWith("Quark Drive:"));
        if (/^protosynthesis/i.test(eff)) mon.volatiles = mon.volatiles.filter(v => !v.startsWith("Protosynthesis:"));
        if (eff === "Dynamax") mon.dynamaxed = false;
        this._syncActiveSnapshots();
      }
    } else if (cmd === "-mega") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      const stone = p[4] || "";
      if (mon) {
        mon.megaEvolved = true;
        if (stone) { mon.item = stone; mon.itemConfidence = "confirmed"; }
      }
      this.state.events.push({ kind: "mega", side, species: mon?.species || parseIdentName(p[2]), item: stone });
      this.state.log.push(`${side === "p1" ? "Your" : "Opp's"} ${parseIdentName(p[2])} Mega Evolved${stone ? ` with ${stone}` : ""}!`);
      this._syncActiveSnapshots();
    } else if (cmd === "-zpower") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      this.state.events.push({ kind: "zmove", side, species: mon?.species || parseIdentName(p[2]) });
      this.state.log.push(`${side === "p1" ? "Your" : "Opp's"} ${parseIdentName(p[2])} unleashed Z-Power!`);
    } else if (cmd === "-terastallize") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const tType = p[3] || "";
      const mon = this._activeMonFor(side, p[2]);
      if (mon) {
        // Strictly mark ONLY this exact Pokémon as Terastallized
        mon.terastallized = true;
        mon.teraType = tType;
      }
      if (side === "p1") this.state.p1UsedTera = true;
      else this.state.p2UsedTera = true;
      this.state.events.push({ kind: "tera", side, species: mon?.species || parseIdentName(p[2]), type: tType });
      this.state.log.push(`${parseIdentName(p[2]) || "Pokémon"} Terastallized into ${tType}!`);
      this._syncActiveSnapshots();
    } else if (cmd === "faint") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const mon = this._activeMonFor(side, p[2]);
      if (mon) {
        mon.cur = 0;
        mon.pct = 0;
        mon.status = "fnt";
        mon.fainted = true;
        mon.boosts = {};
        mon.volatiles = [];
      }
      this.state.events.push({ kind: "faint", side, species: mon?.species || parseIdentName(p[2]) });
      this.state.log.push(`${parseIdentName(p[2]) || "Pokémon"} fainted!`);
      this._syncActiveSnapshots();
    } else if (cmd === "-weather") {
      const w = p[2] || "";
      this.state.weather = w === "none" ? "" : w;
      this.state.events.push({ kind: "weather", weather: this.state.weather });
    } else if (cmd === "-fieldstart") {
      const f = p[2] || "";
      if (f.includes("Terrain")) {
        this.state.terrain = f.replace("move: ", "");
        this.state.events.push({ kind: "terrain", terrain: this.state.terrain });
      } else if (f.includes("Trick Room")) {
        this.state.trickRoom = true;
        this.state.events.push({ kind: "trickroom", active: true });
      }
    } else if (cmd === "-fieldend") {
      const f = p[2] || "";
      if (f.includes("Terrain")) this.state.terrain = "";
      else if (f.includes("Trick Room")) this.state.trickRoom = false;
    } else if (cmd === "-sidestart") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const h = (p[3] || "").replace("move: ", "");
      const arr = side === "p1" ? this.state.p1Hazards : this.state.p2Hazards;
      if (h && !arr.includes(h)) arr.push(h);
      const isScreen = /reflect|light screen|aurora veil|tailwind|safeguard|mist/i.test(h);
      this.state.events.push({ kind: isScreen ? "screen" : "hazard", side, name: h });
    } else if (cmd === "-sideend") {
      const h = (p[3] || "").replace("move: ", "");
      if (p[2]?.startsWith("p1")) this.state.p1Hazards = this.state.p1Hazards.filter(x => x !== h);
      else this.state.p2Hazards = this.state.p2Hazards.filter(x => x !== h);
    } else if (cmd === "win") {
      if (this.state.status === "finished") return;
      this.state.winner = (p[2] || "").trim();
      this.state.status = "finished";
      this.state.p1Request = null;
      this.state.log.push(`🏆 ${this.state.winner} won the battle!`);
      this.emitState();
    } else if (cmd === "tie") {
      if (this.state.status === "finished") return;
      this.state.winner = "tie";
      this.state.status = "finished";
      this.state.p1Request = null;
      this.state.log.push("The battle ended in a tie!");
      this.emitState();
    }
  }

  emitState() {
    this._syncActiveSnapshots();
    process.stdout.write(JSON.stringify({ type: "state", state: this.state }) + "\n");
  }

  start(cfg) {
    this.format = cfg.format || "gen9ou";
    this.botLevel = cfg.botLevel || "balanced";
    this.botName = cfg.botName || `Bot (${this.botLevel})`;
    this.useTeamPreview = Boolean(cfg.teamPreview);
    this.p1Mons = {};
    this.p2Mons = {};
    this.p1SlotSpecies = {};
    this.p2SlotSpecies = {};
    this.dex = Dex.forFormat(this.format);
    this.battleStream = new BattleStream();
    this.streams = getPlayerStreams(this.battleStream);

    this.p1TeamMap = {};
    this.p2TeamMap = {};
    const isRandom = Boolean(cfg.isRandom);
    const p1Spec = { name: cfg.playerName || "Player" };
    const p2Spec = { name: cfg.botName || `Bot (${this.botLevel})` };
    if (!isRandom) {
      for (const pk of normalizeTeam(cfg.playerTeam, this.format)) {
        this.p1TeamMap[String(pk.species).toLowerCase()] = pk;
      }
      for (const pk of normalizeTeam(cfg.botTeam, this.format)) {
        this.p2TeamMap[String(pk.species).toLowerCase()] = pk;
      }
      p1Spec.team = Teams.pack(normalizeTeam(cfg.playerTeam, this.format));
      p2Spec.team = Teams.pack(normalizeTeam(cfg.botTeam, this.format));
    }

    this.state = this._emptyState();
    this.state.status = "active";

    this._listenOmni();
    this._listenPlayer(this.streams.p1, true);
    this._listenPlayer(this.streams.p2, false);

    this.streams.omniscient.write(`>start ${JSON.stringify({ formatid: this.format })}`);
    this.streams.omniscient.write(`>player p1 ${JSON.stringify(p1Spec)}`);
    this.streams.omniscient.write(`>player p2 ${JSON.stringify(p2Spec)}`);
  }

  _listenOmni() {
    (async () => {
      for await (const chunk of this.streams.omniscient) {
        for (const line of chunk.split("\n")) {
          if (!line) continue;
          this.applyProtocolLine(line);
        }
        if (this.state.log.length > 180) {
          this.state.log = this.state.log.slice(-180);
        }
      }
    })();
  }

  _listenPlayer(stream, isP1) {
    (async () => {
      for await (const chunk of stream) {
        for (const line of chunk.split("\n")) {
          if (line.startsWith("|error|") && isP1) {
            process.stdout.write(JSON.stringify({ type: "error", message: line.slice(7) }) + "\n");
            this.emitState();
          } else if (line.startsWith("|request|")) {
            const raw = line.slice("|request|".length);
            if (!raw) continue;
            const req = JSON.parse(raw);
            if (isP1) {
              this.state.p1Side = (req.side?.pokemon || []).map((pk, idx) => {
                const sp = parseSpecies(pk.details);
                const full = this.p1TeamMap[sp.toLowerCase()] || {};
                const hp = parseHp(pk.condition);
                const m = this._ensureMon("p1", sp, parseDetailsMeta(pk.details));
                if (m) {
                  m.cur = hp.cur; m.max = hp.max; m.pct = hp.pct;
                  m.status = hp.status; m.fainted = hp.fainted; m.active = Boolean(pk.active);
                  if (pk.item) { m.item = pk.item; m.itemConfidence = "confirmed"; }
                  if (pk.baseAbility || pk.ability) { m.ability = pk.baseAbility || pk.ability; m.abilityConfidence = "confirmed"; }
                }
                return {
                  slot: idx + 1,
                  species: sp,
                  active: Boolean(pk.active),
                  item: pk.item || full.item || "",
                  ability: pk.baseAbility || pk.ability || full.ability || "",
                  nature: full.nature || "",
                  stats: pk.stats || {},
                  originalTypes: m ? [...m.originalTypes] : [],
                  teraType: m && m.terastallized ? m.teraType : "",
                  terastallized: Boolean(m && m.terastallized),
                  moves: (pk.moves || full.moves || []).slice(0, 4).map(mv => {
                    const mInfo = this.dex?.moves?.get(mv);
                    return mInfo?.exists ? mInfo.name : String(mv);
                  }),
                  ...hp,
                };
              });

              if (req.teamPreview) {
                if (this.useTeamPreview) {
                  const maxSize = Number(req.maxTeamSize || this.state.p1Preview.length || this.state.p1Side.length || 6);
                  this.state.status = "preview";
                  this.state.p1Request = req;
                  this.state.teamPreview = {
                    maxTeamSize: maxSize,
                    p1: this.state.p1Preview.length ? this.state.p1Preview : this.state.p1Side.map(pk => ({ species: pk.species, level: pk.level, gender: pk.gender, shiny: pk.shiny, types: pk.originalTypes })),
                    p2: this.state.p2Preview,
                  };
                  this.emitState();
                } else {
                  stream.write("default");
                }
                continue;
              }
              if (req.wait) {
                this.state.p1Request = null;
                continue;
              }

              this.state.status = "active";
              this.state.teamPreview = null;

              if (req.active?.[0]?.moves) {
                req.active[0].moves = req.active[0].moves.map(mv => {
                  const mInfo = this.dex?.moves?.get(mv.id || mv.move);
                  return {
                    ...mv,
                    type: mInfo?.exists ? mInfo.type : "Normal",
                    category: mInfo?.exists ? mInfo.category : "Physical",
                    basePower: mInfo?.exists ? mInfo.basePower : 0,
                    accuracy: mInfo?.exists ? mInfo.accuracy : true,
                  };
                });
              }
              this.state.p1Request = req;
              const oppHpPct = this.state.p2Side?.[this.state.p2Active]?.pct ?? 100;
              this.pendingEval = evaluateChoices(req, this.dex, this.state.p2Active, "expert", this.state.p1Hazards, this.state.p2Hazards, {
                oppHpPct, weather: this.state.weather, terrain: this.state.terrain,
                myTeamMap: this.p1TeamMap, oppTeamMap: this.p2TeamMap,
              });
              this.state.recommendation = {
                action: this.pendingEval.bestChoice,
                label: this.pendingEval.bestLabel,
                score: this.pendingEval.bestScore,
                reason: this.pendingEval.reason,
                engine: "smogon_calc_expert",
              };
              this.emitState();
            } else {
              if (req.wait) continue;
              const p1Obj = this.state.p1Side?.find(pk => pk.active);
              const botEval = evaluateChoices(req, this.dex, this.state.p1Active, this.botLevel, this.state.p2Hazards, this.state.p1Hazards, {
                oppHpPct: p1Obj?.pct ?? 100, weather: this.state.weather, terrain: this.state.terrain,
                myTeamMap: this.p2TeamMap, oppTeamMap: this.p1TeamMap,
              });
              stream.write(botEval.bestChoice);
            }
          }
        }
      }
    })();
  }

  validateAction(action) {
    const clean = String(action || "").trim();
    if (clean === "forfeit") return { ok: true, clean };
    if (this.state.status === "preview") {
      if (clean === "default" || /^team\s+[1-6]{1,6}$/.test(clean)) {
        return { ok: true, clean };
      }
      return { ok: false, error: "Choose your Team Preview order (e.g. 'team 123456' or 'default')." };
    }
    if (this.state.status !== "active") {
      return { ok: false, error: "Battle is not active." };
    }
    const forced = Boolean(this.state.p1Request?.forceSwitch?.[0]);
    const activeMon = this.state.p1Side.find(pk => pk.active);
    const activeIsFainted = Boolean(activeMon && (activeMon.fainted || activeMon.pct <= 0 || activeMon.cur <= 0));

    if (clean.startsWith("move ")) {
      if (forced || activeIsFainted) {
        return { ok: false, error: `${activeMon?.species || "Your Pokémon"} has fainted (0 HP) and cannot execute a move! Pick a switch.` };
      }
      const mIdx = Number(clean.split(/\s+/)[1]) - 1;
      const mv = this.state.p1Request?.active?.[0]?.moves?.[mIdx];
      if (!mv || mv.disabled || (mv.pp !== undefined && mv.pp <= 0)) {
        return { ok: false, error: "That move is disabled or out of PP." };
      }
      if (clean.includes("terastallize") && (this.state.p1UsedTera || !this.state.p1Request?.active?.[0]?.canTerastallize)) {
        return { ok: false, error: "Terastallization is not available right now." };
      }
      if (clean.includes("mega") && !this.state.p1Request?.active?.[0]?.canMegaEvo) {
        return { ok: false, error: "Mega Evolution is not available right now." };
      }
      if (clean.includes("zmove") && !this.state.p1Request?.active?.[0]?.canZMove) {
        return { ok: false, error: "Z-Move is not available right now." };
      }
      if (clean.includes("dynamax") && !this.state.p1Request?.active?.[0]?.canDynamax) {
        return { ok: false, error: "Dynamax is not available right now." };
      }
    } else if (clean.startsWith("switch ")) {
      const slot = Number(clean.split(/\s+/)[1]);
      const target = this.state.p1Side.find(pk => pk.slot === slot);
      if (!target) return { ok: false, error: "Invalid switch slot." };
      if (target.active) return { ok: false, error: `${target.species} is already in battle.` };
      if (target.fainted || target.pct <= 0 || target.cur <= 0) {
        return { ok: false, error: `${target.species} has fainted (0 HP) and cannot switch in!` };
      }
    }
    return { ok: true, clean };
  }

  act(action) {
    if (this.state.status === "finished" || this.state.status === "idle") {
      this.emitState();
      return;
    }
    const check = this.validateAction(action);
    if (!check.ok) {
      process.stdout.write(JSON.stringify({ type: "error", message: check.error }) + "\n");
      this.emitState();
      return;
    }
    const clean = check.clean;
    if (clean === "forfeit") {
      this.state.winner = "Opponent";
      this.state.status = "finished";
      this.state.p1Request = null;
      this.state.events = [];
      this.state.log.push("You forfeited the battle.");
      try { this.streams.omniscient.write(">forcelose p1"); } catch {}
      this.emitState();
      return;
    }

    if (this.state.status === "preview") {
      this.state.events = [];
      this.state.p1Request = null;
      this.streams.p1.write(clean);
      return;
    }

    if (this.pendingEval && this.state.p1Request) {
      const baseChoice = clean.replace(/\s+(terastallize|mega|zmove|dynamax)\b/g, "").trim();
      const chosenObj = this.pendingEval.ranked.find(r => r.choice === baseChoice) || {
        choice: baseChoice, label: baseChoice, score: 40, reason: "", isImmune: false,
      };
      this.state.turnHistory.push({
        turn: this.state.turn || 1,
        player_active: this.state.p1Active,
        opp_active: this.state.p2Active,
        chosen_choice: clean,
        chosen_label: chosenObj.label,
        chosen_score: chosenObj.score,
        chosen_is_immune: Boolean(chosenObj.isImmune),
        best_choice: this.pendingEval.bestChoice,
        best_label: this.pendingEval.bestLabel,
        best_score: this.pendingEval.bestScore,
        best_reason: this.pendingEval.reason,
        alternatives: this.pendingEval.ranked.slice(0, 3),
      });
    }

    this.state.p1Request = null;
    this.state.events = [];
    this.streams.p1.write(clean);
  }
}

if (require.main === module) {
  const session = new ArenaSession();
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  rl.on("line", line => {
    try {
      const cmd = JSON.parse(line);
      if (cmd.cmd === "start") {
        session.start(cmd);
      } else if (cmd.cmd === "act") {
        session.act(cmd.action);
      } else if (cmd.cmd === "state") {
        session.emitState();
      } else if (cmd.cmd === "quit") {
        try { session.battleStream?.destroy(); } catch {}
        process.exit(0);
      }
    } catch (err) {
      process.stdout.write(JSON.stringify({ type: "error", message: err.message }) + "\n");
    }
  });
}

module.exports = { ArenaSession, parseHp, parseDetailsMeta, buildMoveMeta };
