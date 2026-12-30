(() => {
  const TYPE_COLORS = {
    Normal: "#9ca3af", Fire: "#f97316", Water: "#3b82f6", Electric: "#eab308",
    Grass: "#22c55e", Ice: "#06b6d4", Fighting: "#dc2626", Poison: "#a855f7",
    Ground: "#ca8a04", Flying: "#818cf8", Psychic: "#ec4899", Bug: "#84cc16",
    Rock: "#a16207", Ghost: "#7c3aed", Dragon: "#6366f1", Dark: "#78716c",
    Steel: "#64748b", Fairy: "#f472b6", Stellar: "#38bdf8",
  };

  const BACKGROUNDS = [
    // Painted Arenas (Optimized WebP — ~90% smaller for instant mobile & PC loads!)
    { id: "stadium", label: "Pokémon Stadium", group: "Competitive", desc: "Futuristic competitive blue arena (default)" },
    { id: "champion", label: "Champion League", group: "Painted Arenas", desc: "Royal marble & gold hall with spotlights", img: "/static/art/bg/champion.webp" },
    { id: "volcano", label: "Volcano Crater", group: "Painted Arenas", desc: "Molten magma & basalt cliffs (Hoenn/Stark Mt.)", img: "/static/art/bg/volcano.webp" },
    { id: "cave", label: "Crystal Cavern", group: "Painted Arenas", desc: "Glowing underground crystal cave", img: "/static/art/bg/cave.webp" },
    { id: "beach", label: "Tropical Beach", group: "Painted Arenas", desc: "Sunny Alola-style coast & golden sand", img: "/static/art/bg/beach.webp" },
    { id: "sky", label: "Sky Pillar", group: "Painted Arenas", desc: "Floating marble arena above sunset clouds", img: "/static/art/bg/sky.webp" },
    { id: "ruins", label: "Ancient Ruins", group: "Painted Arenas", desc: "Overgrown mossy pillars & mystic runes", img: "/static/art/bg/ruins.webp" },
    // Regional & Classic Showdown Themes
    { id: "classic", label: "Classic Showdown", group: "Competitive", desc: "Clean sky-blue & grass-oval style" },
    { id: "dark", label: "Dark Competitive", group: "Competitive", desc: "Sleek obsidian tournament floor" },
    { id: "tournament", label: "Worlds Gold Stage", group: "Competitive", desc: "Championship spotlight arena in royal gold" },
    { id: "grass", label: "Grass Field", group: "Environments", desc: "Sunlit emerald meadow & turf" },
    { id: "meadow", label: "Wildflower Meadow", group: "Environments", desc: "Bright spring field with floral hues" },
    { id: "forest", label: "Forest Clearing", group: "Environments", desc: "Deep woodland canopy & mossy floor" },
    { id: "rocky", label: "Rocky Canyon", group: "Environments", desc: "Canyon stone terrace & slate cliffs" },
    { id: "desert", label: "Golden Desert", group: "Environments", desc: "Warm sand dunes & sunlit horizon" },
    { id: "snow", label: "Snow Summit", group: "Environments", desc: "Alpine frost peaks & icy ring" },
    { id: "glacier", label: "Glacier Shrine", group: "Environments", desc: "Crystalline aurora ice arena" },
    { id: "water", label: "Open Ocean", group: "Environments", desc: "Deep sea surface & sparkling waves" },
    { id: "coral", label: "Coral Reef", group: "Environments", desc: "Bright turquoise reef shallow arena" },
    { id: "night", label: "Moonlit Night", group: "Environments", desc: "Starry midnight courtyard" },
    { id: "haunted", label: "Haunted Manor", group: "Environments", desc: "Eerie violet fog & lantern courtyard" },
    { id: "thunder", label: "Thunder Plains", group: "Environments", desc: "Stormy golden-lit electric field" },
    { id: "volcanic_gym", label: "Lava Gym", group: "Regional", desc: "Heated obsidian battle court" },
    { id: "sakura", label: "Johto Sakura", group: "Regional", desc: "Traditional blossom shrine courtyard" },
    { id: "dojo", label: "Kanto Dojo Gym", group: "Regional", desc: "Wooden martial arts gym arena" },
    { id: "city", label: "Unova Neon City", group: "Regional", desc: "Modern skyline & glowing lights" },
    { id: "sky_city", label: "Kalos Lumiose Rooftop", group: "Regional", desc: "Dusk skyline & tower glow" },
    { id: "space", label: "Ultra Space", group: "Regional", desc: "Cosmic nebula & warp rings" },
  ];

  const STAT_LABELS = { atk: "Atk", def: "Def", spa: "SpA", spd: "SpD", spe: "Spe", accuracy: "Acc", evasion: "Eva" };
  const STORE_KEY = "pokemonpilot-battle-fx";
  const SETTINGS_KEY = "pokemonpilot-battle-settings";

  const DEFAULT_SETTINGS = {
    fxEnabled: true,
    speed: 1.0, // 0.6 fast, 1.0 normal, 1.5 slow
    reducedMotion: false,
    soundEnabled: true,
    background: "stadium",
    spriteStyle: "animated", // "animated" | "gen5"
  };

  let settings = { ...DEFAULT_SETTINGS };
  try {
    const legacy = localStorage.getItem(STORE_KEY);
    if (legacy === "0") settings.fxEnabled = false;
    const saved = JSON.parse(localStorage.getItem(SETTINGS_KEY) || "null");
    if (saved && typeof saved === "object") {
      settings = { ...DEFAULT_SETTINGS, ...saved };
    }
    if (!BACKGROUNDS.some(b => b.id === settings.background)) settings.background = "stadium";
  } catch {}

  let queueToken = 0;
  let activeTimers = [];
  let audioCtx = null;

  function saveSettings() {
    try {
      localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
      localStorage.setItem(STORE_KEY, settings.fxEnabled ? "1" : "0");
    } catch {}
  }

  function getSettings() { return { ...settings }; }
  function updateSettings(patch = {}) {
    settings = { ...settings, ...patch };
    if (!BACKGROUNDS.some(b => b.id === settings.background)) settings.background = "stadium";
    settings.speed = Math.max(0.35, Math.min(2.0, Number(settings.speed) || 1.0));
    saveSettings();
    return getSettings();
  }
  function resetSettings() {
    settings = { ...DEFAULT_SETTINGS };
    saveSettings();
    return getSettings();
  }
  function getBackgrounds() { return BACKGROUNDS.map(b => ({ ...b })); }
  function isEnabled() { return Boolean(settings.fxEnabled); }
  function setEnabled(val) { return updateSettings({ fxEnabled: Boolean(val) }).fxEnabled; }

  function ensureAudio() {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      if (!audioCtx) audioCtx = new AC();
      if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
      return audioCtx;
    } catch {
      return null;
    }
  }

  function playTone(freq = 440, dur = 0.09, type = "sine", vol = 0.05, delay = 0, freqEnd = null) {
    if (!settings.soundEnabled || !settings.fxEnabled) return;
    try {
      const ctx = ensureAudio();
      if (!ctx) return;
      const t0 = ctx.currentTime + delay;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, t0);
      if (freqEnd !== null) osc.frequency.exponentialRampToValueAtTime(Math.max(40, freqEnd), t0 + dur);
      gain.gain.setValueAtTime(0.0001, t0);
      gain.gain.linearRampToValueAtTime(vol, t0 + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t0);
      osc.stop(t0 + dur + 0.02);
    } catch {}
  }

  const SFX = {
    faint() {
      playTone(420, 0.22, "sawtooth", 0.06, 0, 140);
      playTone(280, 0.34, "triangle", 0.07, 0.16, 75);
      playTone(130, 0.28, "sine", 0.06, 0.38, 52);
    },
    switchIn() {
      playTone(300, 0.08, "triangle", 0.045, 0, 560);
      playTone(580, 0.11, "sine", 0.04, 0.07, 820);
    },
    hit() { playTone(210, 0.11, "square", 0.045, 0, 95); },
    superEffective() {
      playTone(520, 0.09, "sawtooth", 0.055, 0, 740);
      playTone(760, 0.14, "sawtooth", 0.055, 0.08, 1020);
    },
    crit() {
      playTone(660, 0.07, "square", 0.06, 0, 980);
      playTone(990, 0.16, "sawtooth", 0.06, 0.06, 520);
    },
    heal() {
      playTone(523, 0.12, "sine", 0.05, 0);
      playTone(659, 0.12, "sine", 0.05, 0.09);
      playTone(784, 0.18, "sine", 0.05, 0.18);
    },
    boost() {
      playTone(392, 0.1, "triangle", 0.045, 0, 523);
      playTone(523, 0.14, "triangle", 0.05, 0.09, 784);
    },
    unboost() {
      playTone(460, 0.1, "triangle", 0.045, 0, 340);
      playTone(320, 0.14, "triangle", 0.045, 0.09, 210);
    },
    status() { playTone(310, 0.14, "sine", 0.045, 0, 440); },
    mega() {
      playTone(440, 0.16, "sawtooth", 0.05, 0, 880);
      playTone(660, 0.22, "triangle", 0.06, 0.12, 1320);
    },
    zmove() {
      playTone(330, 0.18, "sawtooth", 0.06, 0, 990);
      playTone(554, 0.25, "square", 0.045, 0.14, 1108);
    },
    tera() {
      playTone(660, 0.18, "sine", 0.055, 0, 1320);
      playTone(990, 0.26, "triangle", 0.055, 0.1, 1480);
    },
  };

  function clearPendingFX(stageEl) {
    queueToken += 1;
    while (activeTimers.length) clearTimeout(activeTimers.pop());
    if (stageEl) {
      stageEl.classList.remove("anim-screen-shake");
      const fxLayer = stageEl.querySelector(".bfx-fx-layer");
      if (fxLayer) fxLayer.innerHTML = "";
    }
  }

  function animMs(baseMs) {
    if (!settings.fxEnabled) return 0;
    if (settings.reducedMotion) return Math.min(180, Math.round(baseMs * 0.35));
    return Math.round(baseMs * (Number(settings.speed) || 1.0));
  }

  function later(fn, baseMs) {
    const ms = animMs(baseMs);
    const id = setTimeout(() => {
      activeTimers = activeTimers.filter(t => t !== id);
      fn();
    }, ms);
    activeTimers.push(id);
    return id;
  }

  function wait(ms, token) {
    const scaled = animMs(ms);
    return new Promise(resolve => {
      if (!settings.fxEnabled || scaled <= 0 || token !== queueToken) return resolve(false);
      const id = setTimeout(() => {
        activeTimers = activeTimers.filter(t => t !== id);
        resolve(token === queueToken);
      }, scaled);
      activeTimers.push(id);
    });
  }

  function escapeHTML(v) {
    return String(v ?? "").replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function weatherKey(w) {
    const low = String(w || "").toLowerCase();
    if (low.includes("rain") || low.includes("primordial")) return "rain";
    if (low.includes("sun") || low.includes("desolate")) return "sun";
    if (low.includes("sand")) return "sand";
    if (low.includes("snow") || low.includes("hail")) return "snow";
    return "";
  }

  function terrainKey(t) {
    const low = String(t || "").toLowerCase();
    if (low.includes("electric")) return "electric";
    if (low.includes("grass")) return "grassy";
    if (low.includes("psychic")) return "psychic";
    if (low.includes("mist")) return "misty";
    return "";
  }

  function animatedSpriteURL(slug, isBack = false, shiny = false) {
    if (!slug) return "";
    if (settings.spriteStyle === "gen5") {
      const folder = isBack
        ? (shiny ? "gen5-back-shiny" : "gen5-back")
        : (shiny ? "gen5-shiny" : "gen5");
      return `https://play.pokemonshowdown.com/sprites/${folder}/${encodeURIComponent(slug)}.png`;
    }
    const folder = isBack
      ? (shiny ? "ani-back-shiny" : "ani-back")
      : (shiny ? "ani-shiny" : "ani");
    return `https://play.pokemonshowdown.com/sprites/${folder}/${encodeURIComponent(slug)}.gif`;
  }

  function handleSpriteError(img, slug, isBack = false, shiny = false) {
    if (!img || !slug) return;
    const step = Number(img.dataset.fbStep || "0");
    if (step === 0 && isBack) {
      img.dataset.fbStep = "1";
      img.src = `https://play.pokemonshowdown.com/sprites/${shiny ? "ani-shiny" : "ani"}/${encodeURIComponent(slug)}.gif`;
    } else if (step <= 1) {
      img.dataset.fbStep = "2";
      img.classList.add("pixel-fallback");
      img.src = `https://play.pokemonshowdown.com/sprites/${shiny ? "gen5-shiny" : "gen5"}/${encodeURIComponent(slug)}.png`;
    } else {
      img.style.visibility = "hidden";
    }
  }

  function buildPartyBallsHTML(partyList, totalSlots = 6) {
    const html = [];
    for (let i = 0; i < totalSlots; i++) {
      const pk = partyList && partyList[i];
      if (!pk) html.push(`<span class="bfx-ball unknown" title="Unrevealed"></span>`);
      else if (pk.pct <= 0 || pk.status === "fnt" || pk.fainted) html.push(`<span class="bfx-ball fainted" title="${escapeHTML(pk.species || "Fainted")} (Fainted)"></span>`);
      else if (pk.status) html.push(`<span class="bfx-ball status" title="${escapeHTML(pk.species || "")} (${escapeHTML(pk.status.toUpperCase())})"></span>`);
      else html.push(`<span class="bfx-ball" title="${escapeHTML(pk.species || "Healthy")}"></span>`);
    }
    return `<div class="bfx-balls">${html.join("")}</div>`;
  }

  function buildWeatherParticles(wKey) {
    if (!wKey || !settings.fxEnabled || settings.reducedMotion) return "";
    if (wKey === "rain") {
      return Array.from({ length: 24 }, (_, i) => {
        const left = (i * 4.3 + (i % 3) * 1.4) % 100;
        const dur = (0.55 + (i % 5) * 0.08).toFixed(2);
        const delay = (-((i * 0.17) % 1.2)).toFixed(2);
        return `<span class="bfx-rain-drop" style="left:${left}%;animation-duration:${dur}s;animation-delay:${delay}s"></span>`;
      }).join("");
    }
    if (wKey === "sand") {
      return Array.from({ length: 20 }, (_, i) => {
        const top = (i * 5 + (i % 4) * 2) % 96;
        const w = 18 + (i % 4) * 10;
        const dur = (0.85 + (i % 5) * 0.18).toFixed(2);
        const delay = (-((i * 0.21) % 1.5)).toFixed(2);
        return `<span class="bfx-sand-grain" style="top:${top}%;width:${w}px;animation-duration:${dur}s;animation-delay:${delay}s"></span>`;
      }).join("");
    }
    if (wKey === "snow") {
      return Array.from({ length: 22 }, (_, i) => {
        const left = (i * 4.7 + (i % 4) * 1.5) % 100;
        const sz = 4 + (i % 4) * 2;
        const dur = (2.1 + (i % 5) * 0.45).toFixed(2);
        const delay = (-((i * 0.35) % 3)).toFixed(2);
        return `<span class="bfx-snow-flake" style="left:${left}%;width:${sz}px;height:${sz}px;animation-duration:${dur}s;animation-delay:${delay}s"></span>`;
      }).join("");
    }
    return "";
  }

  function buildScreensHTML(sideEffects) {
    const low = (sideEffects || []).map(s => String(s || "").toLowerCase());
    let html = "";
    if (low.some(s => s.includes("reflect"))) html += `<span class="bfx-screen reflect" title="Reflect"></span>`;
    if (low.some(s => s.includes("light screen"))) html += `<span class="bfx-screen lightscreen" title="Light Screen"></span>`;
    if (low.some(s => s.includes("aurora veil"))) html += `<span class="bfx-screen auroraveil" title="Aurora Veil"></span>`;
    if (low.some(s => s.includes("tailwind"))) html += `<span class="bfx-tailwind" title="Tailwind"></span>`;
    return html;
  }

  function buildHazardsHTML(sideEffects) {
    const low = (sideEffects || []).map(s => String(s || "").toLowerCase());
    let html = "";
    if (low.some(s => s.includes("stealth rock"))) {
      html += `<span class="bfx-rock" style="animation-delay:0s"></span><span class="bfx-rock" style="animation-delay:.4s"></span><span class="bfx-rock" style="animation-delay:.8s"></span>`;
    }
    if (low.some(s => s.includes("spikes") && !s.includes("toxic"))) {
      html += `<span class="bfx-spike"></span><span class="bfx-spike"></span><span class="bfx-spike"></span>`;
    }
    if (low.some(s => s.includes("toxic spikes"))) {
      html += `<span class="bfx-tspike"></span><span class="bfx-tspike"></span>`;
    }
    if (low.some(s => s.includes("sticky web"))) {
      html += `<span class="bfx-web"></span>`;
    }
    return html ? `<div class="bfx-hazards">${html}</div>` : "";
  }

  function buildBoostsHTML(boosts) {
    if (!boosts || typeof boosts !== "object") return "";
    return Object.entries(boosts)
      .filter(([, v]) => v && v !== 0)
      .map(([k, v]) => `<span class="bfx-boost ${v > 0 ? "up" : "down"}">${v > 0 ? "+" : ""}${v} ${STAT_LABELS[k] || k.toUpperCase()}</span>`)
      .join("");
  }

  function buildStatusHTML(status) {
    const s = String(status || "").toLowerCase().trim();
    if (!s || s === "fnt") return "";
    return `<span class="bfx-status-pill ${s}">${s}</span>`;
  }

  function buildVolatilesHTML(volatiles) {
    if (!Array.isArray(volatiles) || !volatiles.length) return "";
    return volatiles
      .filter(v => !String(v).endsWith("(used)"))
      .map(v => {
        const isBooster = /quark drive|protosynthesis/i.test(v);
        return `<span class="bfx-vol-pill ${isBooster ? "booster" : ""}">${escapeHTML(v)}</span>`;
      }).join("");
  }

  function buildFieldChipsHTML(state) {
    const chips = [];
    if (state.weather) chips.push(`<span class="bfx-chip weather">Weather: ${escapeHTML(state.weather)}</span>`);
    if (state.terrain) chips.push(`<span class="bfx-chip terrain">${escapeHTML(state.terrain)}</span>`);
    if (state.trick_room) chips.push(`<span class="bfx-chip trick">Trick Room</span>`);
    (state.p2_hazards || []).forEach(h => {
      const isScr = /reflect|light screen|aurora veil|tailwind|safeguard|mist/i.test(h);
      chips.push(`<span class="bfx-chip ${isScr ? "screen" : "hazard"}">Opp: ${escapeHTML(h)}</span>`);
    });
    (state.p1_hazards || []).forEach(h => {
      const isScr = /reflect|light screen|aurora veil|tailwind|safeguard|mist/i.test(h);
      chips.push(`<span class="bfx-chip ${isScr ? "screen" : "hazard"}">You: ${escapeHTML(h)}</span>`);
    });
    return chips.join("") || `<span class="bfx-chip">Clear Stadium</span>`;
  }

  function spriteCenter(stageEl, spriteEl) {
    const sr = stageEl.getBoundingClientRect();
    const target = (spriteEl.parentElement && spriteEl.getBoundingClientRect().width < 4)
      ? spriteEl.parentElement
      : spriteEl;
    const mr = target.getBoundingClientRect();
    return { x: mr.left - sr.left + mr.width / 2, y: mr.top - sr.top + mr.height / 2 };
  }

  function triggerSpriteAnim(el, cls, ms = 480) {
    if (!el || !settings.fxEnabled) return;
    el.classList.remove(cls);
    void el.offsetWidth;
    el.classList.add(cls);
    const id = setTimeout(() => {
      activeTimers = activeTimers.filter(t => t !== id);
      el.classList.remove(cls);
    }, animMs(ms));
    activeTimers.push(id);
  }

  function spawnCallout(fxLayer, x, y, text, color = "#fff", isDmg = false) {
    if (!fxLayer || !settings.fxEnabled) return;
    const el = document.createElement("div");
    el.className = isDmg ? "bfx-dmg-float" : "bfx-callout";
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
    el.style.color = color;
    el.textContent = text;
    fxLayer.appendChild(el);
    later(() => el.remove(), isDmg ? 1400 : 1650);
  }

  function spawnEventBanner(fxLayer, side, label, subtext = "", variant = "ability") {
    if (!fxLayer || !settings.fxEnabled) return;
    const el = document.createElement("div");
    el.className = `bfx-event-banner ${side} ${variant}`;
    el.innerHTML = `<b>${escapeHTML(label)}</b>${subtext ? `<span>${escapeHTML(subtext)}</span>` : ""}`;
    fxLayer.appendChild(el);
    later(() => el.remove(), 2500);
  }

  function spawnSparks(fxLayer, x, y, color = "#fde047", count = 8) {
    if (!fxLayer || !settings.fxEnabled || settings.reducedMotion) return;
    for (let i = 0; i < count; i++) {
      const sp = document.createElement("div");
      sp.className = "bfx-spark";
      const angle = (Math.PI * 2 * i) / count + (i % 2) * 0.25;
      const dist = 34 + (i % 3) * 18;
      sp.style.left = `${x}px`;
      sp.style.top = `${y}px`;
      sp.style.color = color;
      sp.style.setProperty("--dx", `${(Math.cos(angle) * dist).toFixed(1)}px`);
      sp.style.setProperty("--dy", `${(Math.sin(angle) * dist).toFixed(1)}px`);
      fxLayer.appendChild(sp);
      const id = setTimeout(() => {
        activeTimers = activeTimers.filter(t => t !== id);
        sp.remove();
      }, 520);
      activeTimers.push(id);
    }
  }

  function screenShake(stageEl, strong = false) {
    if (!stageEl || !settings.fxEnabled || settings.reducedMotion) return;
    stageEl.classList.remove("anim-screen-shake", "anim-screen-shake-strong");
    void stageEl.offsetWidth;
    stageEl.classList.add(strong ? "anim-screen-shake-strong" : "anim-screen-shake");
    const id = setTimeout(() => {
      activeTimers = activeTimers.filter(t => t !== id);
      stageEl.classList.remove("anim-screen-shake", "anim-screen-shake-strong");
    }, 420);
    activeTimers.push(id);
  }

  function spawnBeam(fxLayer, start, end, color, thickness = 16, cls = "bfx-beam") {
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const dist = Math.hypot(dx, dy);
    const angle = (Math.atan2(dy, dx) * 180) / Math.PI;
    const el = document.createElement("div");
    el.className = cls;
    el.style.left = `${start.x}px`;
    el.style.top = `${start.y}px`;
    el.style.width = `${dist}px`;
    el.style.height = `${thickness}px`;
    el.style.color = color;
    el.style.background = `linear-gradient(90deg, ${color}, #fff 50%, ${color})`;
    el.style.transform = `translateY(-50%) rotate(${angle}deg)`;
    fxLayer.appendChild(el);
    later(() => el.remove(), 820);
  }

  /* ===== Individual Move Animation Resolver (Move ID → Archetype → Category Fallback) ===== */
  const MOVE_STYLE_MAP = {
    // Fire
    flamethrower: "beam_fire",
    fireblast: "blast_fire",
    overheat: "eruption_fire",
    willowisp: "wisp_flame",
    flareblitz: "rush_fire",
    heatwave: "blast_fire",
    lavaplume: "eruption_fire",
    sacredfire: "blast_fire",
    pyroball: "orb_heavy",
    // Water
    hydropump: "beam_water",
    surf: "wave_water",
    waterfall: "cascade_water",
    liquidation: "splash_phys",
    scald: "beam_water",
    flipturn: "pivot_water",
    aquajet: "rush_phys",
    // Electric
    thunderbolt: "bolt_beam",
    thunder: "sky_strike",
    voltswitch: "pivot_elec",
    wildcharge: "rush_elec",
    discharge: "nova_ring",
    thunderwave: "status_zap",
    // Ghost
    shadowball: "orb_ghost",
    shadowsneak: "shadow_dash",
    poltergeist: "poltergeist",
    shadowclaw: "claw_slash",
    hex: "orb_ghost",
    phantomforce: "shadow_dash",
    // Dragon
    dracometeor: "meteor_shower",
    dragonclaw: "claw_slash",
    dragonpulse: "beam_energy",
    outrage: "rush_phys",
    dragondance: "boost_aura",
    // Ground / Rock
    earthquake: "quake",
    headlongrush: "rush_phys",
    earthpower: "eruption_ground",
    stoneedge: "rock_pillars",
    rockslide: "meteor_shower",
    // Ice
    icebeam: "beam_ice",
    blizzard: "wave_ice",
    icespinner: "slash_phys",
    iceshard: "shard_burst",
    // Grass / Drain
    gigadrain: "drain_beam",
    drainingkiss: "drain_beam",
    drainpunch: "drain_phys",
    leechlife: "drain_phys",
    leafstorm: "wave_grass",
    energyball: "orb_energy",
    solarbeam: "beam_energy",
    // Utility / Status / Healing / Hazards
    stealthrock: "hazard_toss",
    spikes: "hazard_toss",
    toxicspikes: "hazard_toss",
    stickyweb: "hazard_toss",
    recover: "heal_pulse",
    roost: "heal_pulse",
    slackoff: "heal_pulse",
    softboiled: "heal_pulse",
    shoreup: "heal_pulse",
    wish: "heal_pulse",
    moonlight: "heal_pulse",
    synthesis: "heal_pulse",
    rest: "heal_pulse",
    morningsun: "heal_pulse",
    milkdrink: "heal_pulse",
    strengthsap: "drain_beam",
    swordsdance: "boost_aura",
    nastyplot: "boost_aura",
    calmmind: "boost_aura",
    bulkup: "boost_aura",
    quiverdance: "boost_aura",
    shellsmash: "boost_aura",
    agility: "boost_aura",
    irondefense: "boost_aura",
    protect: "shield_aura",
    detect: "shield_aura",
    spikyshield: "shield_aura",
    kingsshield: "shield_aura",
    uturn: "pivot_phys",
    partingshot: "status_debuff",
    knockoff: "slash_dark",
    closecombat: "multi_slash",
    machpunch: "rush_phys",
    bulletpunch: "rush_phys",
    extremespeed: "rush_phys",
    suckerpunch: "shadow_dash",
    makeitrain: "sparkle_storm",
    moonblast: "orb_energy",
    dazzlinggleam: "nova_ring",
    darkpulse: "nova_ring",
    sludgebomb: "orb_heavy",
    hurricane: "wave_wind",
    bravebird: "rush_phys",
    rapidspin: "nova_ring",
    defog: "wave_wind",
    toxic: "status_debuff",
    encore: "status_debuff",
    taunt: "status_debuff",
    glare: "status_zap",
    spore: "status_spore",
    sunnyday: "weather_cast",
    raindance: "weather_cast",
    sandstorm: "weather_cast",
    snowscape: "weather_cast",
    electricterrain: "terrain_cast",
    grassyterrain: "terrain_cast",
    psychicterrain: "terrain_cast",
    mistyterrain: "terrain_cast",
    // Expanded signature & competitive coverage (Psychic, Steel, Dark, Fairy, Fighting, Poison, Bug, Flying, Normal, etc.)
    psychic: "orb_energy", psyshock: "beam_energy", psychoboost: "eruption_ground", futureSight: "nova_ring", futuresight: "nova_ring",
    expandingforce: "nova_ring", storedpower: "sparkle_storm", photongeyser: "beam_energy", psystrike: "beam_energy", trickroom: "terrain_cast",
    trick: "status_debuff", teleport: "pivot_elec", calmMind: "boost_aura", luminaCrash: "beam_energy", luminacrash: "beam_energy",
    ironhead: "rush_phys", heavyslam: "quake", flashcannon: "beam_energy", tachyoncutter: "multi_slash", steelbeam: "beam_energy",
    bulletPunch: "rush_phys", gigatonhammer: "quake", kingambit: "slash_dark", kowtowcleave: "slash_dark",
    suckerPunch: "shadow_dash", crunch: "claw_slash", foulplay: "shadow_dash", ceaselssedge: "slash_dark", ceaselessedge: "slash_dark",
    bitterMalice: "orb_ghost", bittermalice: "orb_ghost", ruination: "eruption_ground", throatslash: "slash_dark", throttop: "slash_dark", throatchop: "slash_dark",
    playrough: "multi_slash", spiritbreak: "slash_phys", drainingkiss: "drain_beam", fleurcannon: "beam_energy", mistyexplosion: "nova_ring",
    highjumpkick: "rush_phys", superPower: "rush_phys", superpower: "rush_phys", focusblast: "orb_heavy", aurasphere: "orb_energy",
    bodypress: "quake", sacredsword: "slash_phys", secretSword: "beam_energy", secretsword: "beam_energy", collisioncourse: "rush_fire",
    poisonjab: "slash_phys", gunkshot: "orb_heavy", sludgewave: "wave_water", toxicSpikes: "hazard_toss", mortalspin: "nova_ring",
    barbbarrage: "orb_heavy", direclaw: "claw_slash", acidarmor: "boost_aura",
    xscissor: "claw_slash", bugbuzz: "nova_ring", firstimpression: "shadow_dash", lunge: "rush_phys", megahorn: "rush_phys", stickyWeb: "hazard_toss",
    acrobatics: "rush_phys", dualwingbeat: "multi_slash", airslash: "slash_phys", bleakwindstorm: "wave_wind", tailwind: "weather_cast",
    roost: "heal_pulse", aeroblast: "beam_energy", dragonascent: "sky_strike",
    bodyslam: "quake", doubleedge: "rush_phys", facade: "rush_phys", hypervoice: "nova_ring", boomburst: "nova_ring",
    explosion: "nova_ring", selfdestruct: "nova_ring", bloodmoon: "orb_heavy", teraStarstorm: "sparkle_storm", terastarstorm: "sparkle_storm",
    fakeout: "rush_phys", populationbomb: "multi_slash", rapidSpin: "nova_ring", tidyup: "boost_aura",
    astralbarrage: "meteor_shower", ragefist: "rush_phys", bitterblade: "drain_phys", armorcannon: "blast_fire",
    flowertrick: "sparkle_storm", aquastep: "cascade_water", torchsong: "eruption_fire", glaiverush: "rush_phys",
    electrodrift: "rush_elec", thunderclap: "sky_strike", ragingbolt: "sky_strike", ivycudgel: "slash_phys",
    mightyCleave: "slash_phys", mightycleave: "slash_phys", tachyonCutter: "multi_slash",
    wavecrash: "cascade_water", jetsPunch: "rush_phys", jetpunch: "rush_phys", tripleraxel: "multi_slash", tripleaxel: "multi_slash",
    freezedry: "beam_ice", iciclecrash: "rock_pillars", mountaingale: "wave_ice", snowscape: "weather_cast", auroraveil: "shield_aura",
    chillyreception: "pivot_water", saltcure: "rock_pillars", powergem: "sparkle_storm", diamondstorm: "sparkle_storm",
    reflect: "shield_aura", lightscreen: "shield_aura", substitute: "shield_aura", haze: "wave_wind", whirlwind: "wave_wind",
    roar: "nova_ring", encore: "status_debuff", destinybond: "wisp_flame", painsplit: "status_debuff",
  };

  function resolveMoveAnimProfile(moveInput) {
    const isObj = moveInput && typeof moveInput === "object";
    const name = isObj ? (moveInput.move || moveInput.name || "") : String(moveInput || "");
    const id = (isObj && moveInput.id) ? String(moveInput.id).toLowerCase() : name.toLowerCase().replace(/[^a-z0-9]/g, "");
    const category = isObj ? (moveInput.category || "Physical") : "Physical";
    const type = isObj ? (moveInput.type || "Normal") : "Normal";

    if (MOVE_STYLE_MAP[id]) return { id, style: MOVE_STYLE_MAP[id], category, type, move: name };
    if (isObj) {
      if (moveInput.isHazard) return { id, style: "hazard_toss", category, type, move: name };
      if (moveInput.heal) return { id, style: "heal_pulse", category, type, move: name };
      if (moveInput.drain) return { id, style: category === "Physical" ? "drain_phys" : "drain_beam", category, type, move: name };
      if (moveInput.weather) return { id, style: "weather_cast", category, type, move: name };
      if (moveInput.terrain) return { id, style: "terrain_cast", category, type, move: name };
      if (moveInput.isSetup) return { id, style: "boost_aura", category, type, move: name };
      if (moveInput.selfSwitch) return { id, style: category === "Physical" ? "pivot_phys" : "pivot_elec", category, type, move: name };
      if (moveInput.isSpread && category !== "Status") {
        if (type === "Water") return { id, style: "wave_water", category, type, move: name };
        if (type === "Ground") return { id, style: "quake", category, type, move: name };
        if (type === "Ice") return { id, style: "wave_ice", category, type, move: name };
        if (type === "Fire") return { id, style: "blast_fire", category, type, move: name };
        if (type === "Rock" || type === "Dragon") return { id, style: "meteor_shower", category, type, move: name };
        return { id, style: "nova_ring", category, type, move: name };
      }
      if (moveInput.multihit && category === "Physical") return { id, style: "multi_slash", category, type, move: name };
      if (moveInput.priority > 0 && category === "Physical") return { id, style: "rush_phys", category, type, move: name };
    }
    if (category === "Status") {
      return { id, style: "status_generic", category, type, move: name };
    }
    if (category === "Special") {
      const spMap = {
        Fire: "beam_fire", Water: "beam_water", Electric: "bolt_beam", Ice: "beam_ice",
        Ghost: "orb_ghost", Dragon: "meteor_shower", Ground: "eruption_ground", Rock: "rock_pillars",
        Fairy: "sparkle_storm", Psychic: "beam_energy", Flying: "wave_wind", Grass: "wave_grass",
        Dark: "nova_ring", Steel: "beam_energy", Poison: "orb_heavy", Bug: "nova_ring",
      };
      return { id, style: spMap[type] || "orb_energy", category, type, move: name };
    }
    const phMap = {
      Fire: "rush_fire", Electric: "rush_elec", Water: "cascade_water", Ground: "quake",
      Rock: "rock_pillars", Dark: "slash_dark", Ghost: "shadow_dash", Dragon: "claw_slash",
      Fighting: "multi_slash", Bug: "claw_slash", Ice: "slash_phys", Fairy: "sparkle_storm",
    };
    return { id, style: phMap[type] || "slash_phys", category, type, move: name };
  }

  function playMoveEffect(stageEl, attackerSide, moveType = "Normal", category = "Physical", moveName = "", moveMeta = null) {
    if (!stageEl || !settings.fxEnabled) return;
    const fxLayer = stageEl.querySelector(".bfx-fx-layer");
    const p1El = stageEl.querySelector(".bfx-sprite-p1");
    const p2El = stageEl.querySelector(".bfx-sprite-p2");
    if (!fxLayer || !p1El || !p2El) return;

    const atkEl = attackerSide === "p1" ? p1El : p2El;
    const defEl = attackerSide === "p1" ? p2El : p1El;
    const profile = resolveMoveAnimProfile(moveMeta || { move: moveName, type: moveType, category });
    const color = TYPE_COLORS[profile.type] || TYPE_COLORS[moveType] || "#ffffff";
    const start = spriteCenter(stageEl, atkEl);
    const end = spriteCenter(stageEl, defEl);

    if (profile.move) spawnCallout(fxLayer, start.x, start.y - 38, profile.move, color);
    const style = profile.style;

    // --- Strictly NON-damaging Status / Heal / Boost / Hazard / Field animations ---
    if (style === "heal_pulse") {
      playTone(620, 0.2, "triangle", 0.05);
      triggerSpriteAnim(atkEl, "anim-heal", animMs(900));
      spawnSparks(fxLayer, start.x, start.y, "#4ade80", 12);
      const ring = document.createElement("div");
      ring.className = "bfx-ring";
      ring.style.left = `${start.x}px`; ring.style.top = `${start.y}px`; ring.style.color = "#4ade80";
      fxLayer.appendChild(ring);
      later(() => ring.remove(), 860);
      return;
    }
    if (style === "boost_aura") {
      playTone(540, 0.18, "sine", 0.05);
      triggerSpriteAnim(atkEl, "anim-boost-aura", animMs(880));
      const ring = document.createElement("div");
      ring.className = "bfx-ring";
      ring.style.left = `${start.x}px`; ring.style.top = `${start.y}px`; ring.style.color = color;
      fxLayer.appendChild(ring);
      later(() => ring.remove(), 860);
      return;
    }
    if (style === "shield_aura") {
      const sh = document.createElement("div");
      sh.className = "bfx-shield-bubble";
      sh.style.left = `${start.x}px`; sh.style.top = `${start.y}px`;
      fxLayer.appendChild(sh);
      later(() => sh.remove(), 880);
      return;
    }
    if (style === "hazard_toss") {
      for (let i = 0; i < 4; i++) {
        later(() => {
          const rock = document.createElement("div");
          rock.className = "bfx-projectile";
          rock.style.width = "16px"; rock.style.height = "16px";
          rock.style.color = color;
          rock.style.background = color;
          rock.style.setProperty("--sx", `${start.x}px`);
          rock.style.setProperty("--sy", `${start.y}px`);
          rock.style.setProperty("--tx", `${end.x + (i - 1.5) * 30}px`);
          rock.style.setProperty("--ty", `${end.y + 42}px`);
          fxLayer.appendChild(rock);
          later(() => rock.remove(), 700);
        }, i * 110);
      }
      return;
    }
    if (style === "status_zap" || style === "wisp_flame" || style === "status_debuff" || style === "status_spore") {
      const orb = document.createElement("div");
      orb.className = style === "wisp_flame" ? "bfx-wisp" : "bfx-projectile";
      orb.style.color = style === "wisp_flame" ? "#c084fc" : color;
      orb.style.background = style === "wisp_flame"
        ? "radial-gradient(circle, #fff 10%, #a855f7 55%, #3b0764 90%)"
        : `radial-gradient(circle, #fff 10%, ${color} 65%, transparent 90%)`;
      orb.style.setProperty("--sx", `${start.x}px`);
      orb.style.setProperty("--sy", `${start.y}px`);
      orb.style.setProperty("--tx", `${end.x}px`);
      orb.style.setProperty("--ty", `${end.y}px`);
      fxLayer.appendChild(orb);
      later(() => {
        orb.remove();
        spawnSparks(fxLayer, end.x, end.y, style === "wisp_flame" ? "#c084fc" : color, 8);
      }, 640);
      return;
    }
    if (style === "status_generic" || style === "weather_cast" || style === "terrain_cast") {
      const ring = document.createElement("div");
      ring.className = "bfx-ring";
      ring.style.left = `${start.x}px`; ring.style.top = `${start.y}px`; ring.style.color = color;
      fxLayer.appendChild(ring);
      later(() => ring.remove(), 860);
      return;
    }

    // --- Damaging Bespoke Archetypes (speed-scaled Showdown pacing) ---
    playTone(profile.category === "Special" ? 500 : 210, 0.1, profile.category === "Special" ? "triangle" : "square", 0.045);

    if (style === "beam_fire" || style === "beam_water" || style === "beam_ice" || style === "beam_energy" || style === "bolt_beam" || style === "drain_beam") {
      triggerSpriteAnim(atkEl, attackerSide === "p1" ? "anim-lunge-p1" : "anim-lunge-p2", animMs(560));
      spawnBeam(fxLayer, start, end, color, style === "beam_water" ? 22 : (style === "bolt_beam" ? 13 : 17));
      later(() => {
        spawnSparks(fxLayer, end.x, end.y, color, 12);
        triggerSpriteAnim(defEl, "anim-hit", animMs(620));
        if (style === "drain_beam") {
          spawnBeam(fxLayer, end, start, "#4ade80", 9);
          triggerSpriteAnim(atkEl, "anim-heal", animMs(720));
        }
      }, 360);
      return;
    }

    if (style === "blast_fire" || style === "eruption_fire" || style === "eruption_ground") {
      spawnBeam(fxLayer, start, end, color, 15);
      later(() => {
        const blast = document.createElement("div");
        blast.className = "bfx-blast";
        blast.style.left = `${end.x}px`; blast.style.top = `${end.y}px`;
        blast.style.color = color;
        fxLayer.appendChild(blast);
        later(() => blast.remove(), 900);
        spawnSparks(fxLayer, end.x, end.y, "#fde047", 16);
        screenShake(stageEl, style === "eruption_fire");
        triggerSpriteAnim(defEl, "anim-hit", animMs(640));
      }, 300);
      return;
    }

    if (style === "wave_water" || style === "wave_ice" || style === "wave_grass" || style === "wave_wind" || style === "cascade_water") {
      const wave = document.createElement("div");
      wave.className = style === "cascade_water" ? "bfx-cascade" : "bfx-wave";
      wave.style.color = color;
      wave.style.background = `linear-gradient(180deg, rgba(255,255,255,0.78), ${color} 45%, transparent)`;
      fxLayer.appendChild(wave);
      later(() => {
        wave.remove();
        spawnSparks(fxLayer, end.x, end.y, color, 12);
        triggerSpriteAnim(defEl, "anim-hit", animMs(620));
      }, 820);
      return;
    }

    if (style === "sky_strike") {
      const bolt = document.createElement("div");
      bolt.className = "bfx-lightning-strike";
      bolt.style.left = `${end.x}px`;
      fxLayer.appendChild(bolt);
      screenShake(stageEl, true);
      later(() => {
        bolt.remove();
        spawnSparks(fxLayer, end.x, end.y, "#fef08a", 16);
        triggerSpriteAnim(defEl, "anim-hit", animMs(640));
      }, 680);
      return;
    }

    if (style === "meteor_shower") {
      for (let i = 0; i < 4; i++) {
        later(() => {
          const met = document.createElement("div");
          met.className = "bfx-meteor";
          met.style.setProperty("--mx", `${end.x + (i - 1.5) * 32}px`);
          met.style.setProperty("--my", `${end.y + (i % 2) * 14}px`);
          met.style.color = color;
          fxLayer.appendChild(met);
          later(() => {
            met.remove();
            spawnSparks(fxLayer, end.x + (i - 1.5) * 20, end.y, color, 8);
            if (i === 2) {
              screenShake(stageEl, true);
              triggerSpriteAnim(defEl, "anim-hit", animMs(640));
            }
          }, 560);
        }, i * 160);
      }
      return;
    }

    if (style === "quake") {
      screenShake(stageEl, true);
      const wave = document.createElement("div");
      wave.className = "bfx-quake-ring";
      wave.style.left = `${end.x}px`; wave.style.top = `${end.y + 38}px`;
      fxLayer.appendChild(wave);
      later(() => wave.remove(), 880);
      triggerSpriteAnim(defEl, "anim-hit", animMs(680));
      return;
    }

    if (style === "rock_pillars") {
      for (let i = 0; i < 3; i++) {
        later(() => {
          const p = document.createElement("div");
          p.className = "bfx-pillar";
          p.style.left = `${end.x + (i - 1) * 22}px`; p.style.top = `${end.y + 30}px`;
          fxLayer.appendChild(p);
          later(() => p.remove(), 680);
        }, i * 110);
      }
      screenShake(stageEl);
      triggerSpriteAnim(defEl, "anim-hit", animMs(620));
      return;
    }

    if (style === "poltergeist") {
      for (let i = 0; i < 3; i++) {
        const g = document.createElement("div");
        g.className = "bfx-wisp";
        g.style.color = "#a855f7";
        g.style.background = "radial-gradient(circle, #fff 10%, #7c3aed 65%, transparent 95%)";
        g.style.setProperty("--sx", `${end.x + Math.cos(i * 2.1) * 65}px`);
        g.style.setProperty("--sy", `${end.y + Math.sin(i * 2.1) * 50}px`);
        g.style.setProperty("--tx", `${end.x}px`);
        g.style.setProperty("--ty", `${end.y}px`);
        fxLayer.appendChild(g);
        later(() => g.remove(), 700);
      }
      later(() => triggerSpriteAnim(defEl, "anim-hit", animMs(620)), 380);
      return;
    }

    if (style === "shadow_dash" || style === "rush_fire" || style === "rush_elec" || style === "rush_phys" || style === "pivot_phys" || style === "pivot_water" || style === "pivot_elec") {
      triggerSpriteAnim(atkEl, attackerSide === "p1" ? "anim-lunge-p1" : "anim-lunge-p2", animMs(560));
      const streak = document.createElement("div");
      streak.className = "bfx-projectile";
      streak.style.color = color;
      streak.style.background = `radial-gradient(circle, #fff 12%, ${color} 60%, transparent 92%)`;
      streak.style.setProperty("--sx", `${start.x}px`);
      streak.style.setProperty("--sy", `${start.y}px`);
      streak.style.setProperty("--tx", `${end.x}px`);
      streak.style.setProperty("--ty", `${end.y}px`);
      fxLayer.appendChild(streak);
      later(() => {
        streak.remove();
        spawnSparks(fxLayer, end.x, end.y, color, 10);
        triggerSpriteAnim(defEl, "anim-hit", animMs(600));
        if (style.startsWith("pivot_")) triggerSpriteAnim(atkEl, "anim-switch-out", animMs(420));
      }, 340);
      return;
    }

    if (style === "claw_slash" || style === "slash_phys" || style === "slash_dark" || style === "multi_slash" || style === "drain_phys") {
      triggerSpriteAnim(atkEl, attackerSide === "p1" ? "anim-lunge-p1" : "anim-lunge-p2", animMs(520));
      const strikes = style === "multi_slash" ? 2 : 1;
      for (let i = 0; i < strikes; i++) {
        later(() => {
          const hit = document.createElement("div");
          hit.className = "bfx-slash";
          hit.style.left = `${end.x + (i ? 14 : 0)}px`; hit.style.top = `${end.y - (i ? 10 : 0)}px`;
          hit.style.color = color;
          fxLayer.appendChild(hit);
          later(() => hit.remove(), 680);
          triggerSpriteAnim(defEl, "anim-hit", animMs(580));
        }, 220 + i * 240);
      }
      if (style === "drain_phys") {
        later(() => { spawnBeam(fxLayer, end, start, "#4ade80", 8); triggerSpriteAnim(atkEl, "anim-heal", animMs(720)); }, 480);
      }
      return;
    }

    if (style === "nova_ring" || style === "sparkle_storm") {
      const ring = document.createElement("div");
      ring.className = "bfx-ring";
      ring.style.left = `${start.x}px`; ring.style.top = `${start.y}px`; ring.style.color = color;
      fxLayer.appendChild(ring);
      later(() => {
        ring.remove();
        spawnSparks(fxLayer, end.x, end.y, color, 14);
        triggerSpriteAnim(defEl, "anim-hit", animMs(620));
      }, 420);
      return;
    }

    // Default projectile/orb for Special / Ghost / Heavy Orb moves
    triggerSpriteAnim(atkEl, attackerSide === "p1" ? "anim-lunge-p1" : "anim-lunge-p2", animMs(540));
    const proj = document.createElement("div");
    proj.className = "bfx-projectile";
    proj.style.width = style === "orb_heavy" || style === "orb_ghost" ? "38px" : "28px";
    proj.style.height = style === "orb_heavy" || style === "orb_ghost" ? "38px" : "28px";
    proj.style.color = color;
    proj.style.background = `radial-gradient(circle, #fff 15%, ${color} 60%, transparent 90%)`;
    proj.style.setProperty("--sx", `${start.x}px`);
    proj.style.setProperty("--sy", `${start.y}px`);
    proj.style.setProperty("--tx", `${end.x}px`);
    proj.style.setProperty("--ty", `${end.y}px`);
    fxLayer.appendChild(proj);
    later(() => proj.remove(), 680);
    later(() => {
      const hit = document.createElement("div");
      hit.className = profile.category === "Physical" ? "bfx-slash" : "bfx-ring";
      hit.style.left = `${end.x}px`; hit.style.top = `${end.y}px`; hit.style.color = color;
      fxLayer.appendChild(hit);
      later(() => hit.remove(), 820);
      triggerSpriteAnim(defEl, "anim-hit", animMs(620));
    }, 360);
  }

  /**
   * Sequential Promise-based Animation Queue:
   * Handles Move -> Impact/Sparks/Shake/Damage -> Booster Energy / Item / Ability banners -> Tera / Mega / Faint / Switch!
   * ALWAYS syncs final fainted-out class to real active state so replacements never sink off-screen.
   */
  async function playEventQueue(stageEl, events, onStep = null) {
    clearPendingFX(stageEl);
    if (!stageEl || !settings.fxEnabled || !Array.isArray(events) || !events.length) {
      if (onStep) onStep({ done: true });
      return;
    }
    const token = queueToken;
    const fxLayer = stageEl.querySelector(".bfx-fx-layer");
    const p1El = stageEl.querySelector(".bfx-sprite-p1");
    const p2El = stageEl.querySelector(".bfx-sprite-p2");
    if (!fxLayer || !p1El || !p2El) return;

    const p1FaintedAtEnd = Boolean(stageEl.dataset.p1Fainted === "1");
    const p2FaintedAtEnd = Boolean(stageEl.dataset.p2Fainted === "1");

    for (const ev of events.slice(-18)) {
      if (token !== queueToken || !stageEl.isConnected) return;
      const targetEl = ev.side === "p1" ? p1El : p2El;
      const pt = spriteCenter(stageEl, targetEl);

      if (ev.kind === "move") {
        playMoveEffect(stageEl, ev.side, ev.type, ev.category, ev.move, ev);
        if (!(await wait(ev.category === "Status" ? 760 : 980, token))) return;
      } else if (ev.kind === "damage") {
        SFX.hit();
        triggerSpriteAnim(targetEl, "anim-hit", animMs(620));
        if (ev.deltaPct > 0) spawnCallout(fxLayer, pt.x, pt.y - 26, `-${ev.deltaPct}%`, "#f87171", true);
        if (onStep) onStep(ev);
        if (!(await wait(520, token))) return;
      } else if (ev.kind === "heal") {
        SFX.heal();
        triggerSpriteAnim(targetEl, "anim-heal", animMs(780));
        spawnCallout(fxLayer, pt.x, pt.y - 26, ev.deltaPct > 0 ? `+${ev.deltaPct}%` : "+HP", "#4ade80", true);
        if (onStep) onStep(ev);
        if (!(await wait(560, token))) return;
      } else if (ev.kind === "supereffective") {
        SFX.superEffective();
        screenShake(stageEl);
        spawnSparks(fxLayer, pt.x, pt.y, "#fde047", 12);
        spawnCallout(fxLayer, pt.x, pt.y - 44, "SUPER EFFECTIVE!", "#fde047");
        if (!(await wait(580, token))) return;
      } else if (ev.kind === "crit") {
        SFX.crit();
        screenShake(stageEl, true);
        spawnSparks(fxLayer, pt.x, pt.y, "#f87171", 12);
        spawnCallout(fxLayer, pt.x, pt.y - 60, "CRITICAL HIT!", "#fca5a5");
        if (!(await wait(580, token))) return;
      } else if (ev.kind === "immune") {
        spawnCallout(fxLayer, pt.x, pt.y - 28, "NO EFFECT!", "#cbd5e1");
        if (!(await wait(540, token))) return;
      } else if (ev.kind === "resisted") {
        spawnCallout(fxLayer, pt.x, pt.y - 28, "Resisted", "#93c5fd");
        if (!(await wait(440, token))) return;
      } else if (ev.kind === "boost") {
        SFX.boost();
        spawnCallout(fxLayer, pt.x, pt.y - 30, `+${ev.amt} ${STAT_LABELS[ev.stat] || ev.stat}`, "#4ade80");
        if (!(await wait(460, token))) return;
      } else if (ev.kind === "unboost") {
        SFX.unboost();
        spawnCallout(fxLayer, pt.x, pt.y - 30, `-${ev.amt} ${STAT_LABELS[ev.stat] || ev.stat}`, "#f87171");
        if (!(await wait(460, token))) return;
      } else if (ev.kind === "status") {
        SFX.status();
        spawnCallout(fxLayer, pt.x, pt.y - 30, String(ev.status || "").toUpperCase(), "#d8b4fe");
        if (!(await wait(480, token))) return;
      } else if (ev.kind === "booster") {
        SFX.boost();
        triggerSpriteAnim(targetEl, "anim-boost-aura", animMs(920));
        spawnSparks(fxLayer, pt.x, pt.y, "#38bdf8", 14);
        spawnEventBanner(
          fxLayer,
          ev.side,
          ev.fromBooster ? `Booster Energy · ${ev.ability}` : ev.ability,
          `${ev.species} boosted ${ev.statLabel}!`,
          "booster"
        );
        spawnCallout(fxLayer, pt.x, pt.y - 46, `${ev.statLabel} ↑`, "#38bdf8");
        if (!(await wait(960, token))) return;
      } else if (ev.kind === "ability") {
        spawnEventBanner(fxLayer, ev.side, `${ev.species}'s ${ev.ability}`, "", "ability");
        if (!(await wait(640, token))) return;
      } else if (ev.kind === "enditem" || ev.kind === "item_effect" || ev.kind === "item") {
        spawnEventBanner(fxLayer, ev.side, ev.item, `${ev.species}${ev.kind === "enditem" ? " consumed!" : ""}`, ev.isBooster ? "booster" : "item");
        if (!(await wait(640, token))) return;
      } else if (ev.kind === "mega") {
        SFX.mega();
        triggerSpriteAnim(targetEl, "anim-tera", animMs(980));
        spawnSparks(fxLayer, pt.x, pt.y, "#f472b6", 16);
        spawnEventBanner(fxLayer, ev.side, "MEGA EVOLUTION!", ev.item ? `${ev.species} · ${ev.item}` : ev.species, "tera");
        if (!(await wait(980, token))) return;
      } else if (ev.kind === "zmove") {
        SFX.zmove();
        triggerSpriteAnim(targetEl, "anim-tera", animMs(920));
        spawnSparks(fxLayer, pt.x, pt.y, "#facc15", 16);
        spawnEventBanner(fxLayer, ev.side, "Z-POWER UNLEASHED!", ev.species, "booster");
        if (!(await wait(920, token))) return;
      } else if (ev.kind === "tera") {
        SFX.tera();
        triggerSpriteAnim(targetEl, "anim-tera", animMs(1020));
        spawnSparks(fxLayer, pt.x, pt.y, "#67e8f9", 16);
        spawnCallout(fxLayer, pt.x, pt.y - 40, `TERA ${String(ev.type || "").toUpperCase()}!`, "#67e8f9");
        if (!(await wait(960, token))) return;
      } else if (ev.kind === "switch" || ev.kind === "replace") {
        SFX.switchIn();
        const ball = document.createElement("div");
        ball.className = "bfx-pokeball-flash";
        ball.style.left = `${pt.x}px`; ball.style.top = `${pt.y}px`;
        fxLayer.appendChild(ball);
        later(() => ball.remove(), 680);
        targetEl.classList.remove("fainted-out");
        triggerSpriteAnim(targetEl, "anim-switch", animMs(680));
        if (!(await wait(660, token))) return;
      } else if (ev.kind === "faint") {
        SFX.faint();
        triggerSpriteAnim(targetEl, "anim-faint", animMs(880));
        if (!(await wait(860, token))) return;
        targetEl.classList.add("fainted-out");
      }
    }

    // Reconcile final fainted state so replacements NEVER remain hidden!
    p1El.classList.toggle("fainted-out", p1FaintedAtEnd);
    p2El.classList.toggle("fainted-out", p2FaintedAtEnd);
    if (onStep) onStep({ done: true });
  }

  window.PokemonPilotFX = {
    TYPE_COLORS,
    BACKGROUNDS,
    getBackgrounds,
    getSettings,
    updateSettings,
    resetSettings,
    isEnabled,
    setEnabled,
    clearPendingFX,
    weatherKey,
    terrainKey,
    animatedSpriteURL,
    handleSpriteError,
    buildPartyBallsHTML,
    buildWeatherParticles,
    buildScreensHTML,
    buildHazardsHTML,
    buildBoostsHTML,
    buildStatusHTML,
    buildVolatilesHTML,
    buildFieldChipsHTML,
    resolveMoveAnimProfile,
    playMoveEffect,
    playEvents: playEventQueue,
    playEventQueue,
  };
})();
