const readline = require("readline");
const { BattleStream, getPlayerStreams, Teams, Dex } = require("pokemon-showdown");
const { calculate, Move, Pokemon, Generations, Field, Side } = require("@smogon/calc");

const CALC_GEN9 = Generations.get(9);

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

function parseHp(condition) {
  if (!condition || String(condition).includes("fnt")) return { cur: 0, max: 100, pct: 0, status: "fnt" };
  const parts = String(condition).trim().split(/\s+/);
  const hpPart = parts[0] || "100/100";
  const status = parts[1] || "";
  const m = hpPart.match(/(\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)/);
  if (!m) return { cur: 100, max: 100, pct: 100, status };
  const cur = Number(m[1]), max = Math.max(1, Number(m[2]));
  return { cur, max, pct: Math.max(0, Math.min(100, Math.round((cur / max) * 100))), status };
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

    // Also evaluate switching when not trapped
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

  // Tera decision for high/expert bots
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
    this.state = {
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
      p1Active: "",
      p2Active: "",
      p1Request: null,
      p2TeamSeen: [],
      p1Side: [],
      p2Side: {},
      events: [],
      log: [],
      turnHistory: [],
    };
    this.pendingEval = null;
    this.lastP1Action = null;
    this.lastP2Action = null;
  }

  emitState() {
    process.stdout.write(JSON.stringify({ type: "state", state: this.state }) + "\n");
  }

  start(cfg) {
    this.format = cfg.format || "gen9ou";
    this.botLevel = cfg.botLevel || "balanced";
    this.dex = Dex.forFormat(this.format);
    this.battleStream = new BattleStream();
    this.streams = getPlayerStreams(this.battleStream);

    this.p1TeamMap = {};
    this.p2TeamMap = {};
    for (const pk of normalizeTeam(cfg.playerTeam, this.format)) {
      this.p1TeamMap[String(pk.species).toLowerCase()] = pk;
    }
    for (const pk of normalizeTeam(cfg.botTeam, this.format)) {
      this.p2TeamMap[String(pk.species).toLowerCase()] = pk;
    }

    const p1Packed = Teams.pack(normalizeTeam(cfg.playerTeam, this.format));
    const p2Packed = Teams.pack(normalizeTeam(cfg.botTeam, this.format));

    this.state.status = "active";
    this.state.log = [];
    this.state.turnHistory = [];

    this._listenOmni();
    this._listenPlayer(this.streams.p1, true);
    this._listenPlayer(this.streams.p2, false);

    this.streams.omniscient.write(`>start ${JSON.stringify({ formatid: this.format })}`);
    this.streams.omniscient.write(`>player p1 ${JSON.stringify({ name: cfg.playerName || "Player", team: p1Packed })}`);
    this.streams.omniscient.write(`>player p2 ${JSON.stringify({ name: cfg.botName || `Bot (${this.botLevel})`, team: p2Packed })}`);
  }

  _listenOmni() {
    (async () => {
      for await (const chunk of this.streams.omniscient) {
        for (const line of chunk.split("\n")) {
          if (!line) continue;
          if (line.startsWith("|turn|")) {
            this.state.turn = Number(line.split("|")[2]) || this.state.turn;
            this.state.log.push(`— Turn ${this.state.turn} —`);
          } else if (line.startsWith("|switch|p1") || line.startsWith("|drag|p1")) {
            const p = line.split("|");
            this.state.p1Active = parseSpecies(p[3]);
            this.state.p1Boosts = {};
            this.state.events.push({ kind: "switch", side: "p1", species: this.state.p1Active });
            this.state.log.push(`You sent out ${this.state.p1Active}!`);
          } else if (line.startsWith("|switch|p2") || line.startsWith("|drag|p2")) {
            const p = line.split("|");
            const sp = parseSpecies(p[3]);
            this.state.p2Active = sp;
            this.state.p2Boosts = {};
            const hp = parseHp(p[4]);
            this.state.p2Side[sp] = hp;
            if (!this.state.p2TeamSeen.includes(sp)) this.state.p2TeamSeen.push(sp);
            this.state.events.push({ kind: "switch", side: "p2", species: sp });
            this.state.log.push(`Opponent sent out ${sp}!`);
          } else if (line.startsWith("|move|")) {
            const p = line.split("|");
            const side = p[2].startsWith("p1") ? "p1" : "p2";
            const who = side === "p1" ? "Your" : "Opp's";
            const mon = p[2].split(":")[1]?.trim() || "";
            const mvName = p[3] || "";
            const mvInfo = this.dex?.moves?.get(mvName);
            this.state.events.push({
              kind: "move",
              side,
              move: mvName,
              type: mvInfo?.exists ? mvInfo.type : "Normal",
              category: mvInfo?.exists ? mvInfo.category : "Physical",
            });
            this.state.log.push(`${who} ${mon} used ${mvName}!`);
            if (side === "p2") this.lastP2Action = mvName;
          } else if (line.startsWith("|-damage|")) {
            const p = line.split("|");
            const side = p[2].startsWith("p1") ? "p1" : "p2";
            if (side === "p2" && this.state.p2Active) this.state.p2Side[this.state.p2Active] = parseHp(p[3]);
            this.state.events.push({ kind: "damage", side });
          } else if (line.startsWith("|-heal|")) {
            const p = line.split("|");
            const side = p[2].startsWith("p1") ? "p1" : "p2";
            if (side === "p2" && this.state.p2Active) this.state.p2Side[this.state.p2Active] = parseHp(p[3]);
            this.state.events.push({ kind: "heal", side });
          } else if (line.startsWith("|-supereffective|")) {
            const side = line.split("|")[2]?.startsWith("p1") ? "p1" : "p2";
            this.state.events.push({ kind: "supereffective", side });
            this.state.log.push("It's super effective!");
          } else if (line.startsWith("|-resisted|")) {
            const side = line.split("|")[2]?.startsWith("p1") ? "p1" : "p2";
            this.state.events.push({ kind: "resisted", side });
          } else if (line.startsWith("|-immune|")) {
            const side = line.split("|")[2]?.startsWith("p1") ? "p1" : "p2";
            this.state.events.push({ kind: "immune", side });
            this.state.log.push("It had no effect!");
          } else if (line.startsWith("|-crit|")) {
            const side = line.split("|")[2]?.startsWith("p1") ? "p1" : "p2";
            this.state.events.push({ kind: "crit", side });
            this.state.log.push("A critical hit!");
          } else if (line.startsWith("|-boost|") || line.startsWith("|-unboost|")) {
            const p = line.split("|");
            const side = p[2]?.startsWith("p1") ? "p1" : "p2";
            const stat = p[3] || "";
            const amt = Number(p[4] || 1);
            const isUp = line.startsWith("|-boost|");
            const target = side === "p1" ? this.state.p1Boosts : this.state.p2Boosts;
            if (stat) target[stat] = Math.max(-6, Math.min(6, (target[stat] || 0) + (isUp ? amt : -amt)));
            this.state.events.push({ kind: isUp ? "boost" : "unboost", side, stat, amt });
          } else if (line.startsWith("|-status|")) {
            const p = line.split("|");
            const side = p[2]?.startsWith("p1") ? "p1" : "p2";
            this.state.events.push({ kind: "status", side, status: p[3] || "" });
          } else if (line.startsWith("|-terastallize|")) {
            const p = line.split("|");
            const side = p[2]?.startsWith("p1") ? "p1" : "p2";
            const tType = p[3] || "";
            if (side === "p1") this.state.p1Tera = tType;
            else this.state.p2Tera = tType;
            this.state.events.push({ kind: "tera", side, type: tType });
            this.state.log.push(`${p[2].split(":")[1]?.trim() || "Pokémon"} Terastallized into ${tType}!`);
          } else if (line.startsWith("|faint|")) {
            const p = line.split("|");
            const side = p[2].startsWith("p1") ? "p1" : "p2";
            if (side === "p2" && this.state.p2Active) this.state.p2Side[this.state.p2Active].pct = 0;
            this.state.events.push({ kind: "faint", side });
            this.state.log.push(`${p[2].split(":")[1]?.trim() || "Pokémon"} fainted!`);
          } else if (line.startsWith("|-weather|")) {
            const w = line.split("|")[2];
            this.state.weather = w === "none" ? "" : w;
            this.state.events.push({ kind: "weather", weather: this.state.weather });
          } else if (line.startsWith("|-fieldstart|")) {
            const f = line.split("|")[2];
            if (f.includes("Terrain")) {
              this.state.terrain = f.replace("move: ", "");
              this.state.events.push({ kind: "terrain", terrain: this.state.terrain });
            } else if (f.includes("Trick Room")) {
              this.state.trickRoom = true;
              this.state.events.push({ kind: "trickroom", active: true });
            }
          } else if (line.startsWith("|-fieldend|")) {
            const f = line.split("|")[2] || "";
            if (f.includes("Terrain")) this.state.terrain = "";
            else if (f.includes("Trick Room")) this.state.trickRoom = false;
          } else if (line.startsWith("|-sidestart|")) {
            const p = line.split("|");
            const side = p[2].startsWith("p1") ? "p1" : "p2";
            const h = p[3].replace("move: ", "");
            const arr = side === "p1" ? this.state.p1Hazards : this.state.p2Hazards;
            if (!arr.includes(h)) arr.push(h);
            const isScreen = /reflect|light screen|aurora veil|tailwind|safeguard|mist/i.test(h);
            this.state.events.push({ kind: isScreen ? "screen" : "hazard", side, name: h });
          } else if (line.startsWith("|-sideend|")) {
            const p = line.split("|");
            const h = p[3].replace("move: ", "");
            if (p[2].startsWith("p1")) this.state.p1Hazards = this.state.p1Hazards.filter(x => x !== h);
            else this.state.p2Hazards = this.state.p2Hazards.filter(x => x !== h);
          } else if (line.startsWith("|win|")) {
            this.state.winner = line.split("|")[2].trim();
            this.state.status = "finished";
            this.state.p1Request = null;
            this.state.log.push(`🏆 ${this.state.winner} won the battle!`);
            this.emitState();
          } else if (line === "|tie" || line.startsWith("|tie|")) {
            this.state.winner = "tie";
            this.state.status = "finished";
            this.state.p1Request = null;
            this.state.log.push("The battle ended in a tie!");
            this.emitState();
          }
        }
        if (this.state.log.length > 140) {
          this.state.log = this.state.log.slice(-140);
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
          } else if (line.startsWith("|request|")) {
            const raw = line.slice("|request|".length);
            if (!raw) continue;
            const req = JSON.parse(raw);
            if (isP1) {
              this.state.p1Side = (req.side?.pokemon || []).map((pk, idx) => ({
                slot: idx + 1,
                species: parseSpecies(pk.details),
                active: Boolean(pk.active),
                item: pk.item || "",
                ability: pk.baseAbility || pk.ability || "",
                ...parseHp(pk.condition),
              }));
              if (req.teamPreview) {
                // Auto-send default lead smoothly so battle starts immediately
                stream.write("default");
                continue;
              }
              if (req.wait) {
                this.state.p1Request = null;
                continue;
              }
              this.state.p1Request = req;
              // Snapshot @smogon/calc expert evaluation BEFORE player chooses (info available at the time!)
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
              const p1Obj = this.state.p1Side?.find(p => p.active);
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

  act(action) {
    if (this.state.status !== "active") {
      this.emitState();
      return;
    }
    const clean = String(action || "").trim();
    if (clean === "forfeit") {
      this.streams.omniscient.write(">forcewin " + (this.state.botName || "Bot"));
      this.state.winner = "Opponent";
      this.state.status = "finished";
      this.state.p1Request = null;
      this.state.log.push("You forfeited the battle.");
      this.emitState();
      return;
    }

    // Record player's turn decision + info-at-the-time recommendation for Post-Battle AI Coach
    if (this.pendingEval && this.state.p1Request) {
      const baseChoice = clean.replace(" terastallize", "").trim();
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
