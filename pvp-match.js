const readline = require("readline");
const { BattleStream, getPlayerStreams, Teams, Dex } = require("pokemon-showdown");

function parseSpecies(details) {
  return String(details || "").split(",")[0].trim();
}
function parseDetailsMeta(details) {
  const parts = String(details || "").split(",").map(s => s.trim()).filter(Boolean);
  const species = parts[0] || "";
  let level = 100, gender = "", shiny = false;
  for (const part of parts.slice(1)) {
    if (/^L\d+$/i.test(part)) level = Number(part.slice(1)) || 100;
    else if (part === "M" || part === "F") gender = part;
    else if (part.toLowerCase() === "shiny") shiny = true;
  }
  return { species, level, gender, shiny };
}
function parseIdentName(ident) {
  const s = String(ident || "");
  const i = s.indexOf(":");
  return i >= 0 ? s.slice(i + 1).trim() : s.trim();
}
function parseSlotId(ident) {
  const m = String(ident || "").match(/^(p[12][a-z]?)/);
  return m ? m[1] : "";
}
function parseHp(cond) {
  if (!cond || String(cond).includes("fnt")) return { cur: 0, max: 100, pct: 0, status: "fnt", fainted: true };
  const parts = String(cond).trim().split(/\s+/);
  const m = (parts[0] || "100/100").match(/(-?\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)/);
  if (!m) return { cur: 100, max: 100, pct: 100, status: parts[1] || "", fainted: false };
  const max = Math.max(1, Number(m[2]));
  const cur = Math.max(0, Math.min(max, Number(m[1])));
  const pct = cur <= 0 ? 0 : Math.max(0, Math.min(100, Math.round((cur / max) * 100)));
  const fainted = cur <= 0 || parts[1] === "fnt";
  return { cur, max, pct, status: fainted ? "fnt" : (parts[1] || ""), fainted };
}
function extractTag(parts, prefix) {
  for (const x of parts) {
    if (String(x || "").startsWith(prefix)) return String(x).slice(prefix.length).trim();
  }
  return "";
}
function normalizeTeam(rawTeam, format) {
  const fmt = String(format || "gen9ou").toLowerCase();
  const allowTera = fmt.startsWith("gen9") && !fmt.includes("nationaldex");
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
      evs: { hp: Number(evs.hp || 0), atk: Number(evs.atk || 0), def: Number(evs.def || 0), spa: Number(evs.spa || 0), spd: Number(evs.spd || 0), spe: Number(evs.spe || 0) },
      ivs: { hp: Number(ivs.hp ?? 31), atk: Number(ivs.atk ?? 31), def: Number(ivs.def ?? 31), spa: Number(ivs.spa ?? 31), spd: Number(ivs.spd ?? 31), spe: Number(ivs.spe ?? 31) },
      gender: p.gender || "",
      level: Number(p.level || 100),
      shiny: Boolean(p.shiny),
      teraType: allowTera ? (p.teraType || p.tera || undefined) : undefined,
    };
  });
}

const STAT_FULL = { atk: "Attack", def: "Defense", spa: "Sp. Atk", spd: "Sp. Def", spe: "Speed" };

class PvPMatch {
  constructor() {
    this.dex = null;
    this.format = "gen9ou";
    this.battleStream = null;
    this.streams = null;
    this.mons = { p1: {}, p2: {} };
    this.slotSp = { p1: {}, p2: {} };
    this.preview = { p1: [], p2: [] };
    this.ready = { p1: false, p2: false };
    this.req = { p1: null, p2: null };
    this.sideRaw = { p1: [], p2: [] };
    this.activeSp = { p1: "", p2: "" };
    this.usedTera = { p1: false, p2: false };
    this.hazards = { p1: [], p2: [] };
    this.weather = "";
    this.terrain = "";
    this.trickRoom = false;
    this.turn = 0;
    this.status = "idle";
    this.winnerSide = "";
    this.winnerName = "";
    this.p1Name = "Player 1";
    this.p2Name = "Player 2";
    this.log = [];
    this.rawProtocol = [];
    this.events = [];
    this.submittedTurn = { p1: -1, p2: -1 };
  }

  _ensureMon(side, sp, meta = {}) {
    if (!sp) return null;
    if (!this.mons[side][sp]) {
      const spData = this.dex?.species?.get(sp);
      this.mons[side][sp] = {
        species: sp,
        level: meta.level || 100,
        gender: meta.gender || "",
        shiny: Boolean(meta.shiny),
        cur: 100, max: 100, pct: 100, status: "", fainted: false, active: false,
        boosts: {}, volatiles: [],
        originalTypes: spData?.exists ? [...spData.types] : [],
        teraType: "", terastallized: false,
        ability: "", abilityConfidence: "unknown",
        item: "", itemConfidence: "unknown",
        revealedMoves: [],
      };
    }
    return this.mons[side][sp];
  }

  _monForIdent(side, ident) {
    const slot = parseSlotId(ident);
    const sp = (slot && this.slotSp[side][slot]) || this.activeSp[side];
    return sp ? this._ensureMon(side, sp) : null;
  }

  _publicOppMon(m) {
    if (!m) return null;
    return {
      species: m.species, level: m.level, gender: m.gender, shiny: m.shiny,
      pct: m.pct, status: m.status, fainted: m.fainted,
      boosts: { ...m.boosts }, volatiles: [...m.volatiles],
      originalTypes: [...m.originalTypes],
      teraType: m.terastallized ? m.teraType : "",
      terastallized: m.terastallized,
      ability: m.abilityConfidence === "confirmed" ? m.ability : "",
      abilityConfidence: m.abilityConfidence,
      item: m.itemConfidence === "confirmed" ? m.item : "",
      itemConfidence: m.itemConfidence,
      revealedMoves: [...m.revealedMoves],
    };
  }

  buildView(side) {
    const opp = side === "p1" ? "p2" : "p1";
    const myActive = this.activeSp[side] ? this.mons[side][this.activeSp[side]] : null;
    const oppActive = this.activeSp[opp] ? this.mons[opp][this.activeSp[opp]] : null;
    const myParty = (this.sideRaw[side] || []).map((pk, idx) => {
      const sp = parseSpecies(pk.details);
      const m = this._ensureMon(side, sp, parseDetailsMeta(pk.details));
      const hp = parseHp(pk.condition);
      return {
        slot: idx + 1,
        species: sp,
        active: Boolean(pk.active),
        level: m?.level || 100,
        gender: m?.gender || "",
        shiny: Boolean(m?.shiny),
        item: pk.item || m?.item || "",
        ability: pk.baseAbility || pk.ability || m?.ability || "",
        stats: pk.stats || {},
        moves: (pk.moves || []).slice(0, 4).map(mv => {
          const mi = this.dex?.moves?.get(mv);
          return mi?.exists ? mi.name : String(mv);
        }),
        originalTypes: m ? [...m.originalTypes] : [],
        teraType: m?.terastallized ? m.teraType : "",
        terastallized: Boolean(m?.terastallized),
        volatiles: m ? [...m.volatiles] : [],
        boosts: m ? { ...m.boosts } : {},
        ...hp,
      };
    });
    const oppParty = Object.values(this.mons[opp]).map(m => this._publicOppMon(m));
    const reqObj = this.req[side];
    return {
      side,
      status: this.status,
      format: this.format,
      turn: this.turn,
      winner_side: this.winnerSide,
      winner_name: this.winnerName,
      weather: this.weather,
      terrain: this.terrain,
      trick_room: this.trickRoom,
      my_hazards: [...this.hazards[side]],
      opp_hazards: [...this.hazards[opp]],
      my_used_tera: this.usedTera[side],
      opp_used_tera: this.usedTera[opp],
      my_active: this.activeSp[side],
      opp_active: this.activeSp[opp],
      my_active_meta: myActive ? { ...myActive, boosts: { ...myActive.boosts }, volatiles: [...myActive.volatiles] } : null,
      opp_active_meta: this._publicOppMon(oppActive),
      my_party: myParty,
      opp_party: oppParty,
      preview: this.status === "preview" ? { my: this.preview[side], opp: this.preview[opp], myReady: this.ready[side], oppReady: this.ready[opp] } : null,
      request: reqObj,
      waiting_for_opponent: this.status === "active" && !reqObj,
      events: this.events.slice(-30),
      log: this.log.slice(-60),
    };
  }

  emitViews() {
    process.stdout.write(JSON.stringify({
      type: "views",
      status: this.status,
      turn: this.turn,
      winnerSide: this.winnerSide,
      winnerName: this.winnerName,
      log: this.log,
      rawProtocol: this.rawProtocol.join("\n"),
      p1: this.buildView("p1"),
      p2: this.buildView("p2"),
    }) + "\n");
  }

  applyLine(line) {
    if (!line) return;
    this.rawProtocol.push(line);
    const p = line.split("|");
    const cmd = p[1];
    if (cmd === "poke") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const meta = parseDetailsMeta(p[3]);
      const mon = this._ensureMon(side, meta.species, meta);
      if (this.preview[side].length < 6) {
        this.preview[side].push({ species: meta.species, level: meta.level, gender: meta.gender, shiny: meta.shiny, types: mon ? [...mon.originalTypes] : [] });
      }
    } else if (cmd === "turn") {
      this.turn = Number(p[2]) || this.turn;
      this.events = [];
      this.log.push(`— Turn ${this.turn} —`);
    } else if (cmd === "switch" || cmd === "drag" || cmd === "replace") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const slot = parseSlotId(p[2]) || (side + "a");
      const meta = parseDetailsMeta(p[3]);
      const prevSp = this.slotSp[side][slot];
      if (prevSp && this.mons[side][prevSp] && prevSp !== meta.species) {
        this.mons[side][prevSp].active = false;
        this.mons[side][prevSp].boosts = {};
        this.mons[side][prevSp].volatiles = [];
      }
      const m = this._ensureMon(side, meta.species, meta);
      const hp = parseHp(p[4]);
      Object.assign(m, hp, { active: true, boosts: {}, volatiles: [] });
      this.slotSp[side][slot] = meta.species;
      this.activeSp[side] = meta.species;
      this.events.push({ kind: "switch", side, species: meta.species });
      this.log.push(`${side === "p1" ? this.p1Name : this.p2Name} sent out ${meta.species}!`);
    } else if (cmd === "move") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      const mv = this.dex?.moves?.get(p[3] || "");
      const mvName = mv?.exists ? mv.name : (p[3] || "");
      if (m && mvName && !m.revealedMoves.includes(mvName)) m.revealedMoves.push(mvName);
      this.events.push({
        kind: "move", side, move: mvName,
        id: mv?.exists ? mv.id : mvName.toLowerCase().replace(/[^a-z0-9]/g, ""),
        type: mv?.exists ? mv.type : "Normal",
        category: mv?.exists ? mv.category : "Physical",
      });
      this.log.push(`${parseIdentName(p[2])} used ${mvName}!`);
    } else if (cmd === "-damage" || cmd === "-heal") {
      const isDmg = cmd === "-damage";
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      const prevPct = m ? m.pct : 100;
      const hp = parseHp(p[3]);
      if (m) Object.assign(m, hp);
      const fromItem = extractTag(p.slice(4), "[from] item: ");
      const fromAbil = extractTag(p.slice(4), "[from] ability: ");
      if (fromItem && m) { m.item = fromItem; m.itemConfidence = "confirmed"; this.events.push({ kind: "item_effect", side, species: m.species, item: fromItem }); }
      if (fromAbil && m) { m.ability = fromAbil; m.abilityConfidence = "confirmed"; this.events.push({ kind: "ability", side, species: m.species, ability: fromAbil }); }
      const deltaPct = isDmg ? Math.max(0, prevPct - hp.pct) : Math.max(0, hp.pct - prevPct);
      this.events.push({ kind: isDmg ? "damage" : "heal", side, deltaPct, newPct: hp.pct });
    } else if (cmd === "-supereffective") {
      this.events.push({ kind: "supereffective", side: p[2]?.startsWith("p1") ? "p1" : "p2" });
      this.log.push("It's super effective!");
    } else if (cmd === "-resisted") {
      this.events.push({ kind: "resisted", side: p[2]?.startsWith("p1") ? "p1" : "p2" });
    } else if (cmd === "-immune") {
      this.events.push({ kind: "immune", side: p[2]?.startsWith("p1") ? "p1" : "p2" });
      this.log.push("It had no effect!");
    } else if (cmd === "-crit") {
      this.events.push({ kind: "crit", side: p[2]?.startsWith("p1") ? "p1" : "p2" });
      this.log.push("A critical hit!");
    } else if (cmd === "-boost" || cmd === "-unboost") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      const stat = p[3] || "", amt = Number(p[4] || 1);
      if (m && stat) m.boosts[stat] = Math.max(-6, Math.min(6, (m.boosts[stat] || 0) + (cmd === "-boost" ? amt : -amt)));
      this.events.push({ kind: cmd === "-boost" ? "boost" : "unboost", side, stat, amt });
    } else if (cmd === "-ability") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      if (m && p[3]) { m.ability = p[3]; m.abilityConfidence = "confirmed"; }
      this.events.push({ kind: "ability", side, species: m?.species || parseIdentName(p[2]), ability: p[3] || "" });
      this.log.push(`${parseIdentName(p[2])}'s ${p[3]}!`);
    } else if (cmd === "-item" || cmd === "-enditem") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      if (m && p[3]) { m.item = p[3]; m.itemConfidence = "confirmed"; }
      this.events.push({ kind: cmd === "-enditem" ? "enditem" : "item", side, species: m?.species || parseIdentName(p[2]), item: p[3] || "", isBooster: (p[3] || "").toLowerCase() === "booster energy" });
      this.log.push(`${parseIdentName(p[2])} ${cmd === "-enditem" ? "consumed" : "revealed"} ${p[3]}!`);
    } else if (cmd === "-start") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      const eff = p[3] || "";
      const qm = eff.match(/^(quarkdrive|protosynthesis)(atk|def|spa|spd|spe)$/i);
      if (qm && m) {
        const ab = qm[1].toLowerCase() === "quarkdrive" ? "Quark Drive" : "Protosynthesis";
        const sl = STAT_FULL[qm[2].toLowerCase()] || qm[2].toUpperCase();
        const fromBooster = extractTag(p.slice(4), "[from] item: ").toLowerCase() === "booster energy";
        m.ability = ab; m.abilityConfidence = "confirmed";
        if (fromBooster) { m.item = "Booster Energy"; m.itemConfidence = "confirmed"; }
        m.volatiles = [...m.volatiles.filter(v => !v.startsWith(ab + ":")), `${ab}: ${sl}`];
        this.events.push({ kind: "booster", side, species: m.species, ability: ab, stat: qm[2].toLowerCase(), statLabel: sl, fromBooster });
        this.log.push(`${parseIdentName(p[2])} activated ${fromBooster ? "Booster Energy (" + ab + ")" : ab} — ${sl} boosted!`);
      }
    } else if (cmd === "-terastallize") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      if (m) { m.terastallized = true; m.teraType = p[3] || ""; }
      this.usedTera[side] = true;
      this.events.push({ kind: "tera", side, species: m?.species || parseIdentName(p[2]), type: p[3] || "" });
      this.log.push(`${parseIdentName(p[2])} Terastallized into ${p[3]}!`);
    } else if (cmd === "-mega") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      if (m && p[4]) { m.item = p[4]; m.itemConfidence = "confirmed"; }
      this.events.push({ kind: "mega", side, species: m?.species || parseIdentName(p[2]), item: p[4] || "" });
      this.log.push(`${parseIdentName(p[2])} Mega Evolved!`);
    } else if (cmd === "-zpower") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      this.events.push({ kind: "zmove", side, species: parseIdentName(p[2]) });
      this.log.push(`${parseIdentName(p[2])} unleashed Z-Power!`);
    } else if (cmd === "faint") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const m = this._monForIdent(side, p[2]);
      if (m) { m.cur = 0; m.pct = 0; m.status = "fnt"; m.fainted = true; m.boosts = {}; m.volatiles = []; }
      this.events.push({ kind: "faint", side, species: m?.species || parseIdentName(p[2]) });
      this.log.push(`${parseIdentName(p[2])} fainted!`);
    } else if (cmd === "-weather") {
      this.weather = p[2] === "none" ? "" : (p[2] || "");
    } else if (cmd === "-fieldstart") {
      if ((p[2] || "").includes("Terrain")) this.terrain = p[2].replace("move: ", "");
      else if ((p[2] || "").includes("Trick Room")) this.trickRoom = true;
    } else if (cmd === "-fieldend") {
      if ((p[2] || "").includes("Terrain")) this.terrain = "";
      else if ((p[2] || "").includes("Trick Room")) this.trickRoom = false;
    } else if (cmd === "-sidestart") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const h = (p[3] || "").replace("move: ", "");
      if (h && !this.hazards[side].includes(h)) this.hazards[side].push(h);
    } else if (cmd === "-sideend") {
      const side = p[2]?.startsWith("p1") ? "p1" : "p2";
      const h = (p[3] || "").replace("move: ", "");
      this.hazards[side] = this.hazards[side].filter(x => x !== h);
    } else if (cmd === "win") {
      this.status = "finished";
      this.winnerName = (p[2] || "").trim();
      this.winnerSide = this.winnerName === this.p1Name ? "p1" : (this.winnerName === this.p2Name ? "p2" : "");
      this.req.p1 = null; this.req.p2 = null;
      this.log.push(`🏆 ${this.winnerName} won the battle!`);
      this.emitViews();
    } else if (cmd === "tie") {
      this.status = "finished";
      this.winnerName = "Tie"; this.winnerSide = "tie";
      this.req.p1 = null; this.req.p2 = null;
      this.log.push("The battle ended in a tie!");
      this.emitViews();
    }
  }

  start(cfg) {
    this.format = cfg.format || "gen9ou";
    this.p1Name = cfg.p1Name || "Player 1";
    this.p2Name = cfg.p2Name || "Player 2";
    this.dex = Dex.forFormat(this.format);
    this.battleStream = new BattleStream();
    this.streams = getPlayerStreams(this.battleStream);
    this.status = "active";

    const p1Spec = { name: this.p1Name };
    const p2Spec = { name: this.p2Name };
    if (!cfg.isRandom) {
      p1Spec.team = Teams.pack(normalizeTeam(cfg.p1Team, this.format));
      p2Spec.team = Teams.pack(normalizeTeam(cfg.p2Team, this.format));
    }

    (async () => {
      for await (const chunk of this.streams.omniscient) {
        for (const ln of chunk.split("\n")) this.applyLine(ln);
      }
    })();

    for (const side of ["p1", "p2"]) {
      (async () => {
        for await (const chunk of this.streams[side]) {
          for (const ln of chunk.split("\n")) {
            if (ln.startsWith("|error|")) {
              process.stdout.write(JSON.stringify({ type: "error", side, message: ln.slice(7) }) + "\n");
              this.emitViews();
            } else if (ln.startsWith("|request|")) {
              const raw = ln.slice("|request|".length);
              if (!raw) continue;
              const req = JSON.parse(raw);
              this.sideRaw[side] = req.side?.pokemon || [];
              if (req.teamPreview) {
                this.status = "preview";
                this.req[side] = req;
                this.emitViews();
                continue;
              }
              if (req.wait) {
                this.req[side] = null;
                this.emitViews();
                continue;
              }
              if (this.status === "preview") this.status = "active";
              if (req.active?.[0]?.moves) {
                req.active[0].moves = req.active[0].moves.map(mv => {
                  const mi = this.dex?.moves?.get(mv.id || mv.move);
                  return {
                    ...mv,
                    type: mi?.exists ? mi.type : "Normal",
                    category: mi?.exists ? mi.category : "Physical",
                    basePower: mi?.exists ? mi.basePower : 0,
                  };
                });
              }
              this.req[side] = req;
              this.emitViews();
            }
          }
        }
      })();
    }

    this.streams.omniscient.write(`>start ${JSON.stringify({ formatid: this.format })}`);
    this.streams.omniscient.write(`>player p1 ${JSON.stringify(p1Spec)}`);
    this.streams.omniscient.write(`>player p2 ${JSON.stringify(p2Spec)}`);
  }

  validateAction(side, action) {
    const clean = String(action || "").trim();
    if (clean === "forfeit") return { ok: true, clean };
    if (this.status === "preview") {
      if (this.ready[side]) return { ok: false, error: "You already confirmed your lead." };
      if (clean === "default" || /^team\s+[1-6]{1,6}$/.test(clean)) return { ok: true, clean };
      return { ok: false, error: "Select a valid Team Preview order." };
    }
    if (this.status !== "active") return { ok: false, error: "Match is not active." };
    const req = this.req[side];
    if (!req) return { ok: false, error: "Waiting for opponent's move." };
    if (this.submittedTurn[side] === this.turn && !req.forceSwitch?.[0]) {
      return { ok: false, error: "You already submitted an action for this turn." };
    }
    const party = this.sideRaw[side] || [];
    const active = party.find(pk => pk.active);
    const activeHp = active ? parseHp(active.condition) : { fainted: false, pct: 100 };
    if (clean.startsWith("move ")) {
      if (req.forceSwitch?.[0] || activeHp.fainted || activeHp.pct <= 0) {
        return { ok: false, error: "Your active Pokémon has fainted (0 HP) — pick a switch!" };
      }
      const idx = Number(clean.split(/\s+/)[1]) - 1;
      const mv = req.active?.[0]?.moves?.[idx];
      if (!mv || mv.disabled || (mv.pp !== undefined && mv.pp <= 0)) {
        return { ok: false, error: "Illegal or disabled move." };
      }
      if (clean.includes("terastallize") && (this.usedTera[side] || !req.active?.[0]?.canTerastallize)) {
        return { ok: false, error: "Terastallization is not available." };
      }
      if (clean.includes("mega") && !req.active?.[0]?.canMegaEvo) {
        return { ok: false, error: "Mega Evolution is not available." };
      }
      if (clean.includes("zmove") && !req.active?.[0]?.canZMove) {
        return { ok: false, error: "Z-Move is not available." };
      }
    } else if (clean.startsWith("switch ")) {
      const slot = Number(clean.split(/\s+/)[1]);
      const t = party[slot - 1];
      if (!t) return { ok: false, error: "Invalid switch slot." };
      if (t.active) return { ok: false, error: "That Pokémon is already active." };
      if (parseHp(t.condition).fainted) return { ok: false, error: "Cannot switch in a fainted Pokémon." };
    } else {
      return { ok: false, error: "Unsupported battle action." };
    }
    return { ok: true, clean };
  }

  act(side, action) {
    if (this.status === "finished" || (side !== "p1" && side !== "p2")) return;
    const chk = this.validateAction(side, action);
    if (!chk.ok) {
      process.stdout.write(JSON.stringify({ type: "error", side, message: chk.error }) + "\n");
      this.emitViews();
      return;
    }
    if (chk.clean === "forfeit") {
      try { this.streams.omniscient.write(`>forcelose ${side}`); } catch {}
      return;
    }
    if (this.status === "preview") {
      this.ready[side] = true;
      this.req[side] = null;
      this.streams[side].write(chk.clean);
      this.emitViews();
      return;
    }
    this.submittedTurn[side] = this.turn;
    this.req[side] = null;
    this.streams[side].write(chk.clean);
    this.emitViews();
  }
}

const match = new PvPMatch();
const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on("line", line => {
  try {
    const cmd = JSON.parse(line);
    if (cmd.cmd === "start") match.start(cmd);
    else if (cmd.cmd === "act") match.act(cmd.side, cmd.action);
    else if (cmd.cmd === "state") match.emitViews();
    else if (cmd.cmd === "forcelose") { try { match.streams?.omniscient.write(`>forcelose ${cmd.side}`); } catch {} }
    else if (cmd.cmd === "quit") { try { match.battleStream?.destroy(); } catch {} process.exit(0); }
  } catch (err) {
    process.stdout.write(JSON.stringify({ type: "error", message: err.message }) + "\n");
  }
});
