const { Teams, Dex } = require("pokemon-showdown");

function readInput() {
  return new Promise((resolve, reject) => {
    let raw = "";
    process.stdin.setEncoding("utf8");
    process.stdin.on("data", chunk => (raw += chunk));
    process.stdin.on("end", () => {
      try {
        resolve(raw.trim() ? JSON.parse(raw) : {});
      } catch (e) {
        reject(e);
      }
    });
    process.stdin.on("error", reject);
  });
}

function normalizeRandomSet(s, dex, fmt) {
  const sp = dex.species.get(s.species || s.name);
  const types = sp?.exists ? [...sp.types] : [];
  const baseStats = sp?.exists ? { ...sp.baseStats } : {};
  const evs = s.evs || { hp: 85, atk: 85, def: 85, spa: 85, spd: 85, spe: 85 };
  const ivs = s.ivs || { hp: 31, atk: 31, def: 31, spa: 31, spd: 31, spe: 31 };
  const allowTera = fmt.id.startsWith("gen9") && !fmt.id.includes("nationaldex") && !fmt.id.includes("champions");
  return {
    name: s.name || s.species,
    species: s.species || s.name,
    level: Number(s.level || 100),
    gender: s.gender || "",
    shiny: Boolean(s.shiny),
    item: s.item || "",
    ability: s.ability || "",
    nature: s.nature || "Serious",
    teraType: allowTera ? (s.teraType || "") : "",
    evs: {
      hp: Number(evs.hp ?? 0),
      atk: Number(evs.atk ?? 0),
      def: Number(evs.def ?? 0),
      spa: Number(evs.spa ?? 0),
      spd: Number(evs.spd ?? 0),
      spe: Number(evs.spe ?? 0),
    },
    ivs: {
      hp: Number(ivs.hp ?? 31),
      atk: Number(ivs.atk ?? 31),
      def: Number(ivs.def ?? 31),
      spa: Number(ivs.spa ?? 31),
      spd: Number(ivs.spd ?? 31),
      spe: Number(ivs.spe ?? 31),
    },
    moves: (s.moves || []).slice(0, 4).map(mv => {
      const m = dex.moves.get(mv);
      return m?.exists ? m.name : String(mv);
    }),
    types,
    baseStats,
    role: s.role || "",
    gigantamax: Boolean(s.gigantamax),
  };
}

async function main() {
  const input = await readInput();
  const formatId = String(input.format || "gen9randombattle").toLowerCase().trim();
  const count = Math.max(1, Math.min(5, Number(input.count || 1)));
  const fmt = Dex.formats.get(formatId);
  if (!fmt || !fmt.exists || fmt.effectType !== "Format") {
    process.stdout.write(JSON.stringify({ error: `Unknown format '${formatId}' in pokemon-showdown.` }));
    process.exit(1);
  }
  if (!fmt.team) {
    process.stdout.write(JSON.stringify({ error: `Format '${formatId}' is not a Random Battle format.` }));
    process.exit(1);
  }
  const dex = fmt.mod ? Dex.mod(fmt.mod) : Dex;
  const teams = [];
  for (let i = 0; i < count; i++) {
    const rawTeam = Teams.generate(fmt.id);
    const sets = rawTeam.map(s => normalizeRandomSet(s, dex, fmt));
    const paste = Teams.export(rawTeam).trim();
    teams.push({
      rank: i + 1,
      name: `${fmt.name} Team #${i + 1}`,
      pokemon: sets,
      showdown_paste: paste,
      team_size: sets.length,
    });
  }
  process.stdout.write(JSON.stringify({
    ok: true,
    format: fmt.id,
    name: fmt.name,
    gameType: fmt.gameType,
    teamMode: fmt.team,
    mod: fmt.mod || "gen9",
    generator_engine: `pokemon-showdown:Teams.generate(${fmt.team})`,
    teams,
  }));
}

main().catch(err => {
  process.stdout.write(JSON.stringify({ error: err.message || String(err) }));
  process.exit(1);
});
