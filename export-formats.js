const fs = require("fs");
const path = require("path");
const { Dex } = require("pokemon-showdown");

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
  { label: "[Champions] OU (Suspect Test)", reason: "Not present in pokemon-showdown 0.11.11 registry." },
  { label: "[Champions] National Dex / Doubles OU / NatDex Doubles OU", reason: "Not present in pokemon-showdown 0.11.11 (available Champions formats are OU, UU, Random Battle, VGC 2026 Reg M-A/M-B, BSS Reg M-A/M-B, 4v4 Doubles UU)." },
  { label: "[Champions] VGC 2026 Reg M-D / Reg M-D (Bo3) / BSS Reg M-D", reason: "pokemon-showdown 0.11.11 includes Reg M-A and Reg M-B (including Bo3) — Reg M-D is not in this package version." },
  { label: "9 for 9 Random Battle", reason: "Not present in pokemon-showdown 0.11.11 registry." },
];

const COMPETITIVE_STATS_FORMATS = new Set([
  "gen9ou", "gen9nationaldex", "gen9ubers", "gen9uu", "gen9ru", "gen9nu", "gen9pu", "gen9zu",
  "gen9lc", "gen8lc", "gen7lc", "gen6lc", "gen5lc", "gen4lc", "gen3lc",
  "gen9monotype", "gen9anythinggoes", "gen9cap", "gen9doublesou", "gen9doublesubers", "gen9doublesuu",
  "gen9bssregi", "gen9vgc2025regi", "gen9ubersuu",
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

  return {
    id: fmt.id,
    name: fmt.name,
    shortName: fmt.name.replace(/^\[Gen \d+(?: Champions)?\]\s*/i, ""),
    section: fmt.section || "",
    gen,
    mod: fmt.mod || `gen${gen}`,
    gameType: fmt.gameType || "singles",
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
