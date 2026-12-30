const fs = require("fs");
const path = require("path");
const { Dex, TeamValidator } = require("pokemon-showdown");

const OUT_PATH = path.join(__dirname, "data", "showdown-formats.json");
const PS_PKG = require("./node_modules/pokemon-showdown/package.json");

const CATEGORIES = [
  { id: "featured", label: "Featured Competitive", icon: "🏆", ids: [
    "gen9ou", "gen9ubers", "gen9uu", "gen9ru", "gen9nu", "gen9pu", "gen9lc", "gen9monotype", "gen9cap", "gen9anythinggoes",
  ]},
  { id: "nationaldex", label: "National Dex", icon: "🌐", ids: [
    "gen9nationaldex", "gen9nationaldexubers", "gen9nationaldexuu", "gen9nationaldexmonotype", "gen9nationaldexdoubles",
  ]},
  { id: "champions", label: "Pokémon Champions", icon: "👑", ids: [
    "gen9championsou", "gen9championsuu", "gen9championsrandombattle",
    "gen9championsvgc2026regma", "gen9championsvgc2026regmabo3",
    "gen9championsvgc2026regmb", "gen9championsvgc2026regmbbo3",
    "gen9championsbssregma", "gen9championsbssregmb", "gen9champions4v4doublesuu",
  ]},
  { id: "singles", label: "Singles", icon: "⚔", ids: [
    "gen9ou", "gen9ubers", "gen9uu", "gen9ru", "gen9nu", "gen9pu", "gen9lc", "gen9monotype", "gen9cap", "gen9randombattle", "gen9randombattleblitz",
  ]},
  { id: "doubles", label: "Doubles & VGC", icon: "👥", ids: [
    "gen9doublesou", "gen9doublesubers", "gen9doublesuu", "gen92v2doubles", "gen9randomdoublesbattle", "gen9nationaldexdoubles",
  ]},
  { id: "om", label: "Other Metagames", icon: "✨", ids: [
    "gen9almostanyability", "gen9balancedhackmons", "gen9mixandmega", "gen9stabmons", "gen9camomons",
    "gen9sharedpower", "gen9pokebilitiesaaa", "gen9pokebilities", "gen9nfe", "gen9godlygift",
    "gen9zu", "gen91v1", "gen9metronomebattle", "gen9freeforall", "gen9hackmonscup", "gen9brokencup", "gen9voltturnmayhem",
  ]},
  { id: "randomized", label: "Randomized Formats", icon: "🎲", ids: [
    "gen9randombattle", "gen9randombattleblitz", "gen9randomdoublesbattle", "gen9randombattlemayhem",
    "gen9battlefactory", "gen91v1factory", "gen9babyrandombattle", "gen9bssfactory",
  ]},
  { id: "little_cup", label: "Little Cup (LC Cups)", icon: "🐣", ids: [
    "gen9lc", "gen8lc", "gen7lc", "gen6lc", "gen5lc", "gen4lc", "gen3lc",
  ]},
  { id: "past_gens", label: "Past Generations", icon: "🕰", ids: [
    "gen8ou", "gen7ou", "gen6ou", "gen5ou", "gen4ou", "gen3ou", "gen2ou", "gen1ou", "gen7doublesou",
    "gen8lc", "gen7lc", "gen6lc", "gen5lc", "gen4lc", "gen3lc",
    "gen8randombattle", "gen7randombattle", "gen6randombattle", "gen5randombattle", "gen4randombattle", "gen3randombattle", "gen2randombattle", "gen1randombattle",
  ]},
];

// Honest record of items from user spec not present in pokemon-showdown@0.11.11
const UNAVAILABLE_REQUESTED = [
  { label: "[Gen 9] OU (Suspect Test)", reason: "Active suspect tests rotate temporarily and are not bundled in pokemon-showdown 0.11.11." },
  { label: "[Gen 9] UU (Suspect Test)", reason: "Active suspect tests rotate temporarily and are not bundled in pokemon-showdown 0.11.11." },
  { label: "[Champions] OU (Suspect Test)", reason: "Not present in pokemon-showdown 0.11.11 registry." },
  { label: "[Champions] Ubers", reason: "No official [Champions] Ubers format exists in pokemon-showdown 0.11.11." },
  { label: "[Champions] National Dex / Doubles OU / NatDex Doubles OU", reason: "Not present in pokemon-showdown 0.11.11 (available Champions formats are OU, UU, Random Battle, VGC 2026 Reg M-A/M-B, BSS Reg M-A/M-B, 4v4 Doubles UU)." },
  { label: "[Champions] VGC 2026 Reg M-D / Reg M-D (Bo3) / BSS Reg M-D", reason: "pokemon-showdown 0.11.11 includes Reg M-A and Reg M-B (including Bo3) — Reg M-D is not in this package version." },
  { label: "9 for 9 Random Battle", reason: "Not present in pokemon-showdown 0.11.11 registry." },
];

const COMPETITIVE_STATS_FORMATS = new Set([
  "gen9ou", "gen9nationaldex", "gen9ubers", "gen9uu", "gen9ru", "gen9nu", "gen9pu", "gen9zu",
  "gen9lc", "gen8lc", "gen7lc", "gen6lc", "gen5lc", "gen4lc", "gen3lc",
  "gen9monotype", "gen9anythinggoes", "gen9cap", "gen9doublesou", "gen9doublesubers", "gen9doublesuu",
  "gen9bssregi", "gen9vgc2025regi", "gen9vgc2024regg", "gen9vgc2023regd", "gen9vgc2023regc", "gen9ubersuu",
  "gen9championsou", "gen9championsuu",
  "gen9championsvgc2026regma", "gen9championsvgc2026regmb",
  "gen9championsvgc2026regmabo3", "gen9championsvgc2026regmbbo3",
  "gen9championsbssregma", "gen9championsbssregmb", "gen9champions4v4doublesuu",
  "gen9nationaldexubers", "gen9nationaldexuu", "gen9nationaldexru",
  "gen9nationaldexmonotype", "gen9nationaldexdoubles", "gen9nationaldexag",
  "gen9almostanyability", "gen9balancedhackmons", "gen9mixandmega", "gen9stabmons", "gen91v1",
  "gen8ou", "gen7ou", "gen6ou", "gen5ou", "gen4ou", "gen3ou", "gen2ou", "gen1ou",
]);

function inferGen(fmt) {
  const m = String(fmt.id || "").match(/^gen(\d)/);
  if (m) return Number(m[1]);
  const m2 = String(fmt.mod || "").match(/gen(\d)/);
  return m2 ? Number(m2[1]) : 9;
}

const NON_TIER_TAGS = new Set([
  "unobtainable", "nonexistent", "unreleased", "mythical", "restrictedlegendary",
  "sublegendary", "paradox", "mega", "gigantamax", "past", "future", "cap", "custom",
  "allpokemon", "allitems", "allmoves", "allabilities", "lgpe", "letsgo", "pokebank",
  "partner", "noability", "nonexistent", "unreleased", "unobtainable", "sketch",
]);

// Parse the Showdown RuleTable into structured ban categories used by both UI and generator backend.
function resolveStructuredBans(fmt, rt) {
  const direct = {
    pokemon: [], moves: [], abilities: [], items: [], tiers: [], tags: [], rules: [],
  };
  const add = (arr, val) => {
    const clean = String(val || "").trim();
    if (clean && !arr.includes(clean)) arr.push(clean);
  };
  const lookupName = (kind, id) => {
    try {
      const mod = Dex.mod(fmt.mod || "gen9");
      if (kind === "species") return (mod.species.get(id) || Dex.species.get(id) || {}).name || id;
      if (kind === "move") return (mod.moves.get(id) || Dex.moves.get(id) || {}).name || id;
      if (kind === "ability") return (mod.abilities.get(id) || Dex.abilities.get(id) || {}).name || id;
      if (kind === "item") return (mod.items.get(id) || Dex.items.get(id) || {}).name || id;
    } catch {}
    return id;
  };

  let keys = [];
  try { keys = [...rt.keys()]; } catch { keys = []; }
  for (const rawKey of keys) {
    const key = String(rawKey || "");
    if (key.startsWith("-pokemon:")) add(direct.pokemon, lookupName("species", key.slice(9)));
    else if (key.startsWith("-basepokemon:")) add(direct.pokemon, lookupName("species", key.slice(13)));
    else if (key.startsWith("-move:")) add(direct.moves, lookupName("move", key.slice(6)));
    else if (key.startsWith("-ability:")) add(direct.abilities, lookupName("ability", key.slice(9)));
    else if (key.startsWith("-item:")) add(direct.items, lookupName("item", key.slice(6)));
    else if (key.startsWith("-tag:")) {
      const tag = key.slice(5).toLowerCase();
      if (NON_TIER_TAGS.has(tag)) add(direct.tags, tag);
      else add(direct.tiers, tag);
    } else if (key.startsWith("-")) {
      add(direct.rules, key.slice(1));
    }
  }

  // Also classify raw banlist entries (keeps values even if RuleTable represents them via a composite rule).
  const rawBanlist = Array.isArray(fmt.banlist) ? fmt.banlist : [];
  for (const entry of rawBanlist) {
    const s = String(entry || "").trim();
    if (!s) continue;
    const low = s.toLowerCase();
    if (low.startsWith("!")) continue;
    const sp = Dex.species.get(s);
    const mv = Dex.moves.get(s);
    const ab = Dex.abilities.get(s);
    const it = Dex.items.get(s);
    if (sp && sp.exists && sp.name === s) add(direct.pokemon, sp.name);
    else if (mv && mv.exists && mv.name === s) add(direct.moves, mv.name);
    else if (ab && ab.exists && ab.name === s) add(direct.abilities, ab.name);
    else if (it && it.exists && it.name === s) add(direct.items, it.name);
    else if (/^(uber|ag|ou|uu|ru|nu|pu|zu|lc|nfe|uubl|rubl|nubl|publ|zubl|duber|dou|duu|dnu|nd\s?[a-z]+|monotype|cap|1v1|2v2)$/i.test(s)) {
      add(direct.tiers, low.replace(/\s+/g, ""));
    } else if (low.includes("clause") || low.includes("mod") || low.includes("limit")) {
      add(direct.rules, s);
    } else {
      const tag = low.replace(/[^a-z0-9]/g, "");
      if (NON_TIER_TAGS.has(tag)) add(direct.tags, tag);
    }
  }

  const prettyTier = t => {
    const map = {
      uber: "Uber", ag: "AG", ou: "OU", uubl: "UUBL", uu: "UU", rubl: "RUBL",
      ru: "RU", nubl: "NUBL", nu: "NU", publ: "PUBL", pu: "PU", zu: "ZU", lc: "LC",
      nfe: "NFE", duber: "Doubles Ubers", dou: "Doubles OU", duu: "Doubles UU", dnu: "Doubles NU",
      nduber: "NatDex Uber", ndag: "NatDex AG", ndou: "NatDex OU", nduu: "NatDex UU",
      ndru: "NatDex RU", ndnu: "NatDex NU", ndpu: "NatDex PU", ndzu: "NatDex ZU",
    };
    return map[t] || t.toUpperCase();
  };
  const prettyTag = t => String(t)
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replace(/^./, c => c.toUpperCase());
  const tierRestrictions = [];
  for (const t of direct.tiers) add(tierRestrictions, prettyTier(t));
  for (const t of direct.tags) {
    if (["mythical", "restrictedlegendary", "sublegendary", "paradox", "mega", "gigantamax", "cap"].includes(t)) {
      add(tierRestrictions, prettyTag(t));
    }
  }
  for (const r of (Array.isArray(fmt.restricted) ? fmt.restricted : [])) {
    add(tierRestrictions, `Limit: ${r}`);
  }
  const restrictTags = keys.filter(k => String(k).startsWith("*tag:")).map(k => prettyTag(String(k).slice(5)));
  for (const t of restrictTags) add(tierRestrictions, `Limited: ${t}`);

  return {
    bannedPokemon: direct.pokemon,
    bannedMoves: direct.moves,
    bannedAbilities: direct.abilities,
    bannedItems: direct.items,
    bannedTags: direct.tags,
    bannedTiers: direct.tiers.map(prettyTier),
    bannedRules: direct.rules,
    tierRestrictions,
  };
}

function computeAvailability(fmt, rt, isChampions, isNatDex, isVGC, isRandom, gen) {
  const mode = isRandom ? "random_pool"
    : isChampions ? "champions_roster"
    : isNatDex ? "national_dex_all_generations"
    : rt.has("littlecup") || /lc$/i.test(fmt.id) || /little cup/i.test(fmt.name) ? "little_cup_first_stage"
    : isVGC ? "vgc_regulation_roster"
    : fmt.gameType === "doubles" ? "doubles_roster"
    : /monotype/i.test(fmt.id) ? "monotype_roster"
    : gen < 9 ? `gen${gen}_roster`
    : "standard_roster";

  if (isRandom) {
    return {
      mode,
      legalCount: null,
      restrictedCount: 0,
      restrictedPokemon: [],
      sample: [],
      notes: ["Official Pokémon Showdown random set pool generated by Teams.generate()."],
    };
  }

  let validator = null;
  try { validator = TeamValidator.get(fmt.id); } catch { validator = null; }
  if (!validator) {
    return { mode, legalCount: 0, restrictedCount: 0, restrictedPokemon: [], sample: [], notes: ["Validator unavailable."] };
  }
  const dex = validator.dex;
  const toID = Dex.toID;
  const isLC = mode === "little_cup_first_stage";
  const legal = [];
  const banned = [];
  const restricted = [];
  for (const s of dex.species.all()) {
    if (!s.exists) continue;
    const setHas = {};
    setHas["tag:" + toID(s.tier)] = true;
    setHas["tag:" + toID(s.doublesTier === "(DUU)" ? "DNU" : s.doublesTier)] = true;
    setHas["tag:nd" + toID(s.natDexTier)] = true;
    if (Array.isArray(s.tags)) for (const t of s.tags) setHas["tag:" + toID(t)] = true;
    let problem = null;
    try { problem = validator.checkSpecies({ name: s.name, species: s.name }, s, s, setHas); }
    catch { problem = "validation error"; }
    if (problem) {
      if (/banned|tagged/i.test(problem) && !/does not exist|not obtainable|unreleased|unobtainable/i.test(problem)) {
        banned.push(s.name);
      }
      continue;
    }
    if (isLC) {
      if (s.prevo && dex.species.get(s.prevo).gen <= dex.gen) continue;
      if (!s.nfe) continue;
    }
    legal.push(s.name);
    try {
      if (rt.isRestrictedSpecies && rt.isRestrictedSpecies(s, {})) restricted.push(s.name);
    } catch {}
  }
  const notes = [];
  if (isChampions) notes.push("Champions roster only (mod=champions); National Dex species and Mega/Z mechanics are not automatically available.");
  if (isNatDex) notes.push("National Dex all-generation roster allowed by Showdown National Dex rules; banned tiers/species remain excluded.");
  if (isLC) notes.push("Little Cup: only first-stage Pokémon that can still evolve; Level 5 enforced by Showdown.");
  if (isVGC) notes.push("VGC regulation roster and restricted limits are enforced by the Showdown RuleTable.");
  if (fmt.gameType === "doubles") notes.push("Doubles format (4 active slots unless the format specifies otherwise).");
  return {
    mode,
    legalCount: legal.length,
    restrictedCount: restricted.length,
    restrictedPokemon: restricted.slice(0, 40),
    sample: legal.slice(0, 12),
    notes,
    banned: banned,
  };
}

function gameCategoryFor(fmt, { isChampions, isNatDex, isVGC, isRandom, isOM, gen, gameType }) {
  if (isChampions) return "Pokémon Champions";
  if (isNatDex) return gameType === "doubles" ? "National Dex Doubles" : "National Dex";
  if (isVGC) return "VGC Doubles";
  if (isRandom) return "Random Battle";
  if (gameType === "doubles") return "Doubles";
  if (gameType === "freeforall") return "Free-For-All";
  if (gen < 9) return `Past Generation (Gen ${gen})`;
  if (isOM) return "Other Metagame";
  return "Standard Singles";
}

function resolveRules(fmt) {
  const ruleset = Array.isArray(fmt.ruleset) ? fmt.ruleset : [];
  const banlist = Array.isArray(fmt.banlist) ? fmt.banlist : [];
  const unbanlist = Array.isArray(fmt.unbanlist) ? fmt.unbanlist : [];
  const restricted = Array.isArray(fmt.restricted) ? fmt.restricted : [];
  const gen = inferGen(fmt);
  const rt = Dex.formats.getRuleTable(fmt);
  const bansLow = banlist.map(b => String(b).toLowerCase()).join(" | ");

  const isNatDex = fmt.id.includes("nationaldex");
  const isChampions = fmt.id.includes("champions");
  const isVGC = fmt.id.includes("vgc");
  const isRandom = Boolean(fmt.team);
  const isOM = CATEGORIES.find(c => c.id === "om").ids.includes(fmt.id);

  // Accurate per-format mechanic flags resolved directly from RuleTable
  const hasTeraClause = rt.has("terastalclause") || bansLow.includes("terastal");
  const hasDynamaxClause = rt.has("dynamaxclause");
  const allowTera = gen === 9 && !isNatDex && !isChampions && !hasTeraClause;
  const allowMega = (gen === 6 || gen === 7 || isNatDex || isChampions || fmt.id === "gen9mixandmega") && !bansLow.includes("mega stone");
  const allowZ = (gen === 7 || isNatDex) && !bansLow.includes("z-move");
  const allowDynamax = gen === 8 && !hasDynamaxClause;
  const allowAbilities = gen >= 3;
  const allowItems = gen >= 2;

  // Authoritative team size, level, EV cap, and clause flags from RuleTable
  const maxTeamSize = rt.maxTeamSize || 6;
  const minTeamSize = rt.minTeamSize || (fmt.gameType === "doubles" ? 2 : 1);
  const pickedTeamSize = rt.pickedTeamSize || (fmt.gameType === "doubles" && (isVGC || fmt.id.includes("4v4")) ? 4 : maxTeamSize);
  const adjustLevel = rt.adjustLevel || null;
  const adjustLevelDown = rt.adjustLevelDown || null;
  const defaultLevel = adjustLevel || rt.defaultLevel || 100;
  const maxLevel = rt.maxLevel || 100;
  const evLimit = typeof rt.evLimit === "number" ? rt.evLimit : null;

  const rules = {
    maxTeamSize,
    minTeamSize,
    pickedTeamSize,
    adjustLevel,
    adjustLevelDown,
    defaultLevel,
    maxLevel,
    evLimit,
    speciesClause: rt.has("speciesclause"),
    itemClause: rt.has("itemclause"),
    sleepClause: rt.has("sleepclausemod"),
    sleepMovesClause: rt.has("sleepmovesclause"),
    ohkoClause: rt.has("ohkoclause"),
    evasionClause: rt.has("evasionclauses") || rt.has("evasionmovesclause") || rt.has("evasionitemsclause") || rt.has("evasionclause"),
    endlessBattleClause: rt.has("endlessbattleclause"),
    openTeamSheets: rt.has("openteamsheets"),
    abilityClause: rt.has("abilityclause"),
    obtainable: rt.has("obtainable"),
    terastalClause: hasTeraClause,
    dynamaxClause: hasDynamaxClause,
    allowTera,
    allowMega,
    allowZ,
    allowDynamax,
    allowAbilities,
    allowItems,
  };

  const ruleSummary = [];
  if (adjustLevel) ruleSummary.push(`Auto Lv ${adjustLevel}`);
  else if (maxLevel < 100) ruleSummary.push(`Max Lv ${maxLevel}`);
  else ruleSummary.push(`Lv ${defaultLevel}`);

  if (evLimit !== null) ruleSummary.push(`EV Cap ${evLimit}`);
  else ruleSummary.push(gen <= 2 ? "DVs / Stat Exp" : "No EV Cap");

  ruleSummary.push(pickedTeamSize < maxTeamSize ? `Pick ${pickedTeamSize}/${maxTeamSize}` : `${maxTeamSize}v${maxTeamSize}`);
  if (rules.speciesClause) ruleSummary.push("Species Clause");
  if (rules.itemClause) ruleSummary.push("Item Clause");
  if (rules.sleepClause) ruleSummary.push("Sleep Clause");
  if (rules.sleepMovesClause) ruleSummary.push("Sleep Moves Ban");
  if (rules.abilityClause) ruleSummary.push("Ability Clause");
  if (rules.openTeamSheets) ruleSummary.push("Open Team Sheets");
  if (allowTera) ruleSummary.push("Tera ON");
  if (allowMega) ruleSummary.push("Mega ON");
  if (allowZ) ruleSummary.push("Z-Moves ON");
  if (allowDynamax) ruleSummary.push("Dynamax ON");
  if (!allowAbilities) ruleSummary.push("No Abilities");
  if (!allowItems) ruleSummary.push("No Items");
  rules.ruleSummary = ruleSummary;

  const descParts = [];
  if (isChampions) descParts.push("Pokémon Champions ruleset");
  else if (isNatDex) descParts.push("All-generation Pokémon & Mega/Z mechanics");
  else if (isVGC) descParts.push("Official VGC Doubles format");
  else if (isRandom) descParts.push("Auto-generated random team format");
  else if (isOM) descParts.push("Other Metagame custom ruleset");
  else if (gen < 9) descParts.push(`Generation ${gen} historical mechanics`);
  else descParts.push("Standard Smogon competitive format");
  descParts.push(fmt.gameType === "doubles" ? "Doubles (4 active slots)" : fmt.gameType === "freeforall" ? "Free-For-All" : "Singles");

  const LC_CUP_LABELS = {
    gen3lc: "ADV LC Cup (Generation 3 Little Cup — Lv 5, Pomeg Glitch & Sleep Moves Clauses)",
    gen4lc: "DPP LC Cup (Generation 4 Little Cup — Lv 5, Pomeg Glitch & Evasion Abilities Clauses)",
    gen5lc: "BW LC Cup (Generation 5 Little Cup — Lv 5, Pomeg Glitch & Sleep Moves Clauses)",
    gen6lc: "ORAS LC Cup (Generation 6 Little Cup — Lv 5, Pomeg Glitch Clause)",
    gen7lc: "SM LC Cup (Generation 7 Little Cup — Lv 5, Z-Moves legal where unbanned)",
    gen8lc: "SWSH LC Cup (Generation 8 Little Cup — Lv 5, Dynamax Clause)",
    gen9lc: "SV LC (Generation 9 Little Cup — Lv 5, Terastallization legal where unbanned)",
  };
  if (LC_CUP_LABELS[fmt.id]) {
    descParts.unshift(LC_CUP_LABELS[fmt.id]);
  }

  const structured = resolveStructuredBans(fmt, rt);
  const availabilityRaw = computeAvailability(fmt, rt, isChampions, isNatDex, isVGC, isRandom, gen);
  const availabilityBanned = availabilityRaw.banned || [];
  const bannedPokemon = [...new Set([...(structured.bannedPokemon || []), ...availabilityBanned])].sort();
  const availability = { ...availabilityRaw };
  delete availability.banned;
  const gameCategory = gameCategoryFor(fmt, {
    isChampions, isNatDex, isVGC, isRandom, isOM, gen, gameType: fmt.gameType || "singles",
  });
  const specialMechanics = {
    tera: allowTera,
    mega: allowMega,
    zMoves: allowZ,
    dynamax: allowDynamax,
    abilities: allowAbilities,
    items: allowItems,
    level: defaultLevel,
    maxLevel,
    evLimit,
    teamPreview: !isRandom,
    pickedTeamSize,
    maxTeamSize,
    clauses: ruleSummary.filter(x => /Clause|Ban|Sheets|Tera|Mega|Z-Moves|Dynamax/.test(x)),
  };

  return {
    id: fmt.id,
    name: fmt.name,
    displayName: fmt.name,
    shortName: fmt.name.replace(/^\[Gen \d+(?: Champions)?\]\s*/i, ""),
    section: fmt.section || "",
    gen,
    mod: fmt.mod || `gen${gen}`,
    gameType: fmt.gameType || "singles",
    gameCategory,
    teamType: isRandom ? "random" : "constructed",
    teamMode: fmt.team || "constructed",
    isRandom,
    isVGC,
    isChampions,
    isNationalDex: isNatDex,
    isOM,
    allowTera,
    allowMega,
    allowZ,
    allowDynamax,
    allowAbilities,
    allowItems,
    maxTeamSize,
    pickedTeamSize,
    defaultLevel,
    maxLevel,
    adjustLevel,
    evLimit,
    rules,
    ruleset: ruleset.slice(0, 20),
    banlist: banlist.slice(0, 30),
    unbanlist: unbanlist.slice(0, 15),
    restricted: restricted.slice(0, 20),
    bannedPokemon,
    bannedMoves: structured.bannedMoves,
    bannedAbilities: structured.bannedAbilities,
    bannedItems: structured.bannedItems,
    bannedTags: structured.bannedTags,
    bannedTiers: structured.bannedTiers,
    bannedRules: structured.bannedRules,
    tierRestrictions: structured.tierRestrictions,
    availability,
    specialMechanics,
    description: descParts.join(" · "),
    hasCompetitiveStats: COMPETITIVE_STATS_FORMATS.has(fmt.id),
    capabilities: {
      validator: true,
      builder: !isRandom,
      calculator: true,
      arena: fmt.gameType === "singles",
      generator: isRandom || COMPETITIVE_STATS_FORMATS.has(fmt.id),
      live_coach: true,
      analytics: COMPETITIVE_STATS_FORMATS.has(fmt.id),
    },
  };
}

const formatsById = {};
const categoriesOut = [];

for (const cat of CATEGORIES) {
  const validIds = [];
  for (const id of cat.ids) {
    const f = Dex.formats.get(id);
    if (!f || !f.exists || f.effectType !== "Format") {
      console.warn(`SKIPPED non-existent format ID: ${id}`);
      continue;
    }
    if (!formatsById[f.id]) {
      formatsById[f.id] = { ...resolveRules(f), categories: [] };
    }
    if (!formatsById[f.id].categories.includes(cat.id)) {
      formatsById[f.id].categories.push(cat.id);
    }
    if (!validIds.includes(f.id)) validIds.push(f.id);
  }
  categoriesOut.push({
    id: cat.id,
    label: cat.label,
    icon: cat.icon,
    formatIds: validIds,
  });
}

// Include ALL remaining real formats from pokemon-showdown (no fake IDs!)
const otherIds = [];
for (const f of Dex.formats.all()) {
  if (!f || !f.exists || f.effectType !== "Format") continue;
  if (formatsById[f.id]) continue;
  const resolved = { ...resolveRules(f), categories: [] };
  const pushCat = catId => {
    if (!resolved.categories.includes(catId)) resolved.categories.push(catId);
    const co = categoriesOut.find(c => c.id === catId);
    if (co && !co.formatIds.includes(f.id)) co.formatIds.push(f.id);
  };
  if (resolved.isChampions) pushCat("champions");
  else if (resolved.isNationalDex) pushCat("nationaldex");
  if (resolved.isRandom) pushCat("randomized");
  if (resolved.gameType === "doubles") pushCat("doubles");
  if (resolved.gen < 9) pushCat("past_gens");
  if (resolved.id.includes("lc")) pushCat("little_cup");
  if (resolved.gameType === "singles" && resolved.gen === 9 && !resolved.isChampions && !resolved.isNationalDex && !resolved.isRandom) {
    pushCat("singles");
  }
  if (!resolved.categories.length) {
    resolved.categories.push("om");
    const om = categoriesOut.find(c => c.id === "om");
    if (om && !om.formatIds.includes(f.id)) om.formatIds.push(f.id);
  }
  formatsById[f.id] = resolved;
  otherIds.push(f.id);
}

const payload = {
  source: "pokemon-showdown",
  packageVersion: PS_PKG.version,
  totalFormats: Object.keys(formatsById).length,
  generatedAt: new Date().toISOString(),
  categories: categoriesOut,
  formats: Object.values(formatsById),
  unavailableRequested: UNAVAILABLE_REQUESTED,
};

fs.mkdirSync(path.dirname(OUT_PATH), { recursive: true });
fs.writeFileSync(OUT_PATH, JSON.stringify(payload, null, 2), "utf8");
console.log(`Exported ${payload.totalFormats} verified formats (+${otherIds.length} extended Showdown formats) across ${categoriesOut.length} categories -> ${OUT_PATH}`);
