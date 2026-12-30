/**
 * Export authoritative competitive mechanics metadata from the installed
 * Pokémon Showdown package into data/showdown-mechanics.json.
 *
 * The file is consumed by engine/battle_intelligence.py (weather/terrain
 * mechanics, move evaluation, Mega Evolution and Z-Move compatibility).
 * Only real Showdown data is written — nothing is invented.
 */
const fs = require("fs");
const path = require("path");
const { Dex, TeamValidator } = require("pokemon-showdown");

const OUT_PATH = path.join(__dirname, "data", "showdown-mechanics.json");
const PS_PKG = require("./node_modules/pokemon-showdown/package.json");

const dex = Dex.mod("gen9");

function norm(name) {
    return String(name || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

function cleanZMove(zm) {
    if (!zm) return null;
    const out = {};
    for (const key of ["basePower", "boost", "effect", "heal", "self", "from"]) {
        if (zm[key] !== undefined) out[key] = zm[key];
    }
    return out;
}

function cleanSecondary(sec) {
    if (!sec || typeof sec !== "object") return null;
    const out = {};
    for (const key of ["chance", "status", "volatileStatus", "boosts", "self", "drain", "recoil"]) {
        if (sec[key] !== undefined) out[key] = sec[key];
    }
    return out;
}

// Event-only IV data (used to keep event Pokémon such as Raging Bolt / Iron Crown
// Showdown-legal when sample sets omit IVs).
let natdexValidator = null;
try {
    natdexValidator = TeamValidator.get("gen9nationaldex");
} catch (e) {
    natdexValidator = null;
}

function getEventInfo(species) {
    let eventData = null;
    if (natdexValidator) {
        try {
            const data = natdexValidator.getEventOnlyData(species);
            if (data && Array.isArray(data.eventData)) eventData = data.eventData;
        } catch (e) {
            eventData = null;
        }
    }
    if (!eventData || !eventData.length) return { eventOnly: false, eventIVs: null };
    let best = null;
    for (const ev of eventData) {
        if (ev && ev.ivs) {
            if (!best || (ev.generation || 0) >= (best.generation || 0)) best = ev;
        }
    }
    if (!best) return { eventOnly: true, eventIVs: null };
    const ivs = {};
    for (const stat of ["hp", "atk", "def", "spa", "spd", "spe"]) {
        ivs[stat] = Number(best.ivs[stat] !== undefined ? best.ivs[stat] : 31);
    }
    return { eventOnly: true, eventIVs: ivs, eventGeneration: best.generation || null };
}

function main() {
    const moves = [];
    for (const m of dex.moves.all()) {
        if (!m || !m.exists) continue;
        const multihit = Array.isArray(m.multihit)
            ? m.multihit
            : (typeof m.multihit === "number" ? [m.multihit, m.multihit] : null);
        moves.push({
            id: m.id,
            name: m.name,
            type: m.type,
            category: m.category,
            basePower: Number(m.basePower || 0),
            accuracy: m.accuracy === true ? true : (m.accuracy === false ? false : Number(m.accuracy || 0)),
            pp: Number(m.pp || 0),
            maxPP: m.noPPBoosts || m.pp === 1 ? Number(m.pp || 0) : Math.floor(Number(m.pp || 0) * 8 / 5),
            priority: Number(m.priority || 0),
            target: m.target || "normal",
            flags: m.flags || {},
            multihit,
            zMove: cleanZMove(m.zMove),
            isZ: Boolean(m.isZ),
            isMax: Boolean(m.isMax),
            isNonstandard: m.isNonstandard || null,
            gen: m.gen || 9,
            shortDesc: m.shortDesc || m.desc || "",
            weather: m.weather || null,
            terrain: m.terrain || null,
            selfSwitch: m.selfSwitch || null,
            forceSwitch: Boolean(m.forceSwitch),
            status: m.status || null,
            volatileStatus: m.volatileStatus || null,
            boosts: m.boosts || null,
            self: m.self || null,
            drain: m.drain || null,
            recoil: m.recoil || null,
            heal: m.heal || null,
            critRatio: Number(m.critRatio || 1),
            secondaries: Array.isArray(m.secondaries)
                ? m.secondaries.map(cleanSecondary).filter(Boolean)
                : (m.secondary ? [cleanSecondary(m.secondary)].filter(Boolean) : []),
            hasSheerForceBoost: Boolean(m.secondary || m.secondaries),
            ignoreImmunity: m.ignoreImmunity || null,
            breaksProtect: Boolean(m.breaksProtect),
            overrideOffensiveStat: m.overrideOffensiveStat || null,
            overrideDefensiveStat: m.overrideDefensiveStat || null,
        });
    }

    const items = [];
    for (const it of dex.items.all()) {
        if (!it || !it.exists) continue;
        const megaStone = it.megaStone && typeof it.megaStone === "object" ? it.megaStone : null;
        items.push({
            id: it.id,
            name: it.name,
            shortDesc: it.shortDesc || it.desc || "",
            isNonstandard: it.isNonstandard || null,
            gen: it.gen || 9,
            megaStone,
            megaEvolves: it.megaEvolves || (megaStone ? Object.keys(megaStone)[0] : null),
            zMove: typeof it.zMove === "string" ? it.zMove : Boolean(it.zMove),
            zMoveType: it.zMoveType || null,
            zMoveFrom: it.zMoveFrom || null,
            itemUser: it.itemUser || null,
            isChoice: Boolean(it.isChoice),
            isBerry: Boolean(it.isBerry),
            isGem: Boolean(it.isGem),
        });
    }

    const abilities = [];
    for (const a of dex.abilities.all()) {
        if (!a || !a.exists) continue;
        abilities.push({
            id: a.id,
            name: a.name,
            shortDesc: a.shortDesc || a.desc || "",
            rating: a.rating === undefined ? null : a.rating,
            isNonstandard: a.isNonstandard || null,
            gen: a.gen || 9,
        });
    }

    const species = [];
    for (const s of dex.species.all()) {
        if (!s || !s.exists) continue;
        const ev = getEventInfo(s);
        species.push({
            id: s.id,
            name: s.name,
            types: s.types || [],
            baseStats: s.baseStats || {},
            abilities: s.abilities || {},
            isNonstandard: s.isNonstandard || null,
            gen: s.gen || 9,
            forme: s.forme || "",
            changesFrom: s.changesFrom || null,
            requiredItem: s.requiredItem || null,
            requiredItems: s.requiredItems || null,
            baseSpecies: s.baseSpecies || s.name,
            tier: s.tier || "",
            weightkg: s.weightkg || 0,
            num: s.num || 0,
            eventOnly: ev.eventOnly,
            eventIVs: ev.eventIVs,
            eventGeneration: ev.eventGeneration || null,
        });
    }

    const payload = {
        source: "pokemon-showdown",
        packageVersion: PS_PKG.version || "",
        mod: "gen9",
        generatedAt: new Date().toISOString(),
        counts: {
            moves: moves.length,
            items: items.length,
            abilities: abilities.length,
            species: species.length,
            megaStones: items.filter((i) => i.megaStone).length,
            zCrystals: items.filter((i) => i.zMove).length,
        },
        moves,
        items,
        abilities,
        species,
    };
    fs.writeFileSync(OUT_PATH, JSON.stringify(payload));
    console.log(
        `Wrote ${OUT_PATH}: ${payload.counts.moves} moves, ${payload.counts.items} items ` +
        `(${payload.counts.megaStones} Mega Stones, ${payload.counts.zCrystals} Z-Crystals), ` +
        `${payload.counts.abilities} abilities, ${payload.counts.species} species`
    );
}

main();
