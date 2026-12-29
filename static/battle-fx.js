(() => {
  const TYPE_COLORS = {
    Normal: "#c6c6a7", Fire: "#ff6b35", Water: "#4f9cff", Electric: "#ffde2e",
    Grass: "#5ce064", Ice: "#7ce8ff", Fighting: "#d94136", Poison: "#c85ae0",
    Ground: "#d9a94e", Flying: "#9e94ff", Psychic: "#ff5ca8", Bug: "#a8c72a",
    Rock: "#bfa35c", Ghost: "#8b66c4", Dragon: "#7c4dff", Dark: "#806652",
    Steel: "#a8b2c4", Fairy: "#ff8fd1", Stellar: "#b8f2ff",
  };

  const STAT_LABELS = { atk: "Atk", def: "Def", spa: "SpA", spd: "SpD", spe: "Spe", accuracy: "Acc", evasion: "Eva" };
  const STORE_KEY = "pokemonpilot-battle-fx";

  let fxEnabled = true;
  try {
    const saved = localStorage.getItem(STORE_KEY);
    if (saved === "0") fxEnabled = false;
  } catch {}

  function isEnabled() {
    return fxEnabled;
  }

  function setEnabled(val) {
    fxEnabled = Boolean(val);
    try { localStorage.setItem(STORE_KEY, fxEnabled ? "1" : "0"); } catch {}
    return fxEnabled;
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

  function buildWeatherParticles(wKey) {
    if (!wKey || !fxEnabled) return "";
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
    const arr = sideEffects || [];
    const low = arr.map(s => String(s || "").toLowerCase());
    let html = "";
    if (low.some(s => s.includes("reflect"))) html += `<span class="bfx-screen reflect" title="Reflect"></span>`;
    if (low.some(s => s.includes("light screen"))) html += `<span class="bfx-screen lightscreen" title="Light Screen"></span>`;
    if (low.some(s => s.includes("aurora veil"))) html += `<span class="bfx-screen auroraveil" title="Aurora Veil"></span>`;
    if (low.some(s => s.includes("tailwind"))) html += `<span class="bfx-tailwind" title="Tailwind"></span>`;
    return html;
  }

  function buildHazardsHTML(sideEffects) {
    const arr = sideEffects || [];
    const low = arr.map(s => String(s || "").toLowerCase());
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

  function escapeHTML(v) {
    return String(v ?? "").replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function spriteCenter(stageEl, spriteEl) {
    const sr = stageEl.getBoundingClientRect();
    const mr = spriteEl.getBoundingClientRect();
    return {
      x: mr.left - sr.left + mr.width / 2,
      y: mr.top - sr.top + mr.height / 2,
    };
  }

  function triggerSpriteAnim(el, cls, ms = 500) {
    if (!el || !fxEnabled) return;
    el.classList.remove(cls);
    void el.offsetWidth;
    el.classList.add(cls);
    setTimeout(() => el.classList.remove(cls), ms);
  }

  function spawnCallout(fxLayer, x, y, text, color = "#fff") {
    if (!fxLayer || !fxEnabled) return;
    const el = document.createElement("div");
    el.className = "bfx-callout";
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
    el.style.color = color;
    el.textContent = text;
    fxLayer.appendChild(el);
    setTimeout(() => el.remove(), 1200);
  }

  function playMoveEffect(stageEl, attackerSide, moveType = "Normal", category = "Physical", moveName = "") {
    if (!stageEl || !fxEnabled) return;
    const fxLayer = stageEl.querySelector(".bfx-fx-layer");
    const p1El = stageEl.querySelector(".bfx-sprite-p1");
    const p2El = stageEl.querySelector(".bfx-sprite-p2");
    if (!fxLayer || !p1El || !p2El) return;

    const atkEl = attackerSide === "p1" ? p1El : p2El;
    const defEl = attackerSide === "p1" ? p2El : p1El;
    const color = TYPE_COLORS[moveType] || "#ffffff";
    const start = spriteCenter(stageEl, atkEl);
    const end = spriteCenter(stageEl, defEl);

    if (moveName) {
      spawnCallout(fxLayer, start.x, start.y - 34, moveName, color);
    }

    if (category === "Status") {
      const ring = document.createElement("div");
      ring.className = "bfx-ring";
      ring.style.left = `${start.x}px`;
      ring.style.top = `${start.y}px`;
      ring.style.color = color;
      fxLayer.appendChild(ring);
      setTimeout(() => ring.remove(), 600);
      return;
    }

    triggerSpriteAnim(atkEl, attackerSide === "p1" ? "anim-lunge-p1" : "anim-lunge-p2", 420);

    // Projectile / beam from attacker to defender
    const proj = document.createElement("div");
    proj.className = "bfx-projectile";
    proj.style.color = color;
    proj.style.background = `radial-gradient(circle, #fff 15%, ${color} 60%, transparent 90%)`;
    proj.style.setProperty("--sx", `${start.x}px`);
    proj.style.setProperty("--sy", `${start.y}px`);
    proj.style.setProperty("--tx", `${end.x}px`);
    proj.style.setProperty("--ty", `${end.y}px`);
    fxLayer.appendChild(proj);
    setTimeout(() => proj.remove(), 460);

    setTimeout(() => {
      const hit = document.createElement("div");
      hit.className = category === "Physical" ? "bfx-slash" : "bfx-ring";
      hit.style.left = `${end.x}px`;
      hit.style.top = `${end.y}px`;
      hit.style.color = color;
      fxLayer.appendChild(hit);
      setTimeout(() => hit.remove(), 580);
      triggerSpriteAnim(defEl, "anim-hit", 460);
    }, 220);
  }

  function playEvents(stageEl, events) {
    if (!stageEl || !fxEnabled || !Array.isArray(events) || !events.length) return;
    const fxLayer = stageEl.querySelector(".bfx-fx-layer");
    const p1El = stageEl.querySelector(".bfx-sprite-p1");
    const p2El = stageEl.querySelector(".bfx-sprite-p2");
    if (!fxLayer || !p1El || !p2El) return;

    let delay = 0;
    events.slice(-8).forEach(ev => {
      const targetEl = ev.side === "p1" ? p1El : p2El;
      setTimeout(() => {
        const pt = spriteCenter(stageEl, targetEl);
        if (ev.kind === "move") {
          playMoveEffect(stageEl, ev.side, ev.type, ev.category, ev.move);
        } else if (ev.kind === "supereffective") {
          spawnCallout(fxLayer, pt.x, pt.y - 24, "SUPER EFFECTIVE!", "#ffde59");
        } else if (ev.kind === "crit") {
          spawnCallout(fxLayer, pt.x, pt.y - 44, "CRITICAL HIT!", "#ff7676");
        } else if (ev.kind === "immune") {
          spawnCallout(fxLayer, pt.x, pt.y - 24, "NO EFFECT!", "#b8c7dc");
        } else if (ev.kind === "resisted") {
          spawnCallout(fxLayer, pt.x, pt.y - 24, "Resisted", "#a8c7e8");
        } else if (ev.kind === "boost") {
          spawnCallout(fxLayer, pt.x, pt.y - 28, `+${ev.amt} ${STAT_LABELS[ev.stat] || ev.stat}`, "#66f2b0");
        } else if (ev.kind === "unboost") {
          spawnCallout(fxLayer, pt.x, pt.y - 28, `-${ev.amt} ${STAT_LABELS[ev.stat] || ev.stat}`, "#ff9aa3");
        } else if (ev.kind === "status") {
          spawnCallout(fxLayer, pt.x, pt.y - 26, String(ev.status || "").toUpperCase(), "#d99bff");
        } else if (ev.kind === "heal") {
          triggerSpriteAnim(targetEl, "anim-heal", 700);
          spawnCallout(fxLayer, pt.x, pt.y - 26, "+HP", "#62ebac");
        } else if (ev.kind === "tera") {
          triggerSpriteAnim(targetEl, "anim-tera", 800);
          spawnCallout(fxLayer, pt.x, pt.y - 34, `TERA ${String(ev.type || "").toUpperCase()}!`, "#8cf0ff");
        } else if (ev.kind === "switch") {
          triggerSpriteAnim(targetEl, "anim-switch", 460);
        } else if (ev.kind === "faint") {
          triggerSpriteAnim(targetEl, "anim-faint", 700);
        }
      }, delay);
      if (ev.kind === "move") delay += 460;
      else if (ev.kind === "switch" || ev.kind === "tera") delay += 260;
      else delay += 110;
    });
  }

  function animatedSpriteURL(slug, isBack = false, shiny = false) {
    if (!slug) return "";
    const folder = isBack
      ? (shiny ? "ani-back-shiny" : "ani-back")
      : (shiny ? "ani-shiny" : "ani");
    return `https://play.pokemonshowdown.com/sprites/${folder}/${encodeURIComponent(slug)}.gif`;
  }

  function handleSpriteError(img, slug, isBack = false, shiny = false) {
    if (!img || !slug) return;
    const step = Number(img.dataset.fbStep || "0");
    if (step === 0 && isBack) {
      // Fallback 1: animated front GIF if back animation doesn't exist
      img.dataset.fbStep = "1";
      img.src = `https://play.pokemonshowdown.com/sprites/${shiny ? "ani-shiny" : "ani"}/${encodeURIComponent(slug)}.gif`;
    } else if (step <= 1) {
      // Fallback 2: Showdown Gen 5 PNG (covers 100% of species/forms)
      img.dataset.fbStep = "2";
      img.classList.add("pixel-fallback");
      img.src = `https://play.pokemonshowdown.com/sprites/${shiny ? "gen5-shiny" : "gen5"}/${encodeURIComponent(slug)}.png`;
    } else {
      img.style.visibility = "hidden";
    }
  }

  window.PokemonPilotFX = {
    TYPE_COLORS,
    isEnabled,
    setEnabled,
    weatherKey,
    terrainKey,
    animatedSpriteURL,
    handleSpriteError,
    buildWeatherParticles,
    buildScreensHTML,
    buildHazardsHTML,
    buildBoostsHTML,
    buildStatusHTML,
    buildFieldChipsHTML,
    playMoveEffect,
    playEvents,
  };
})();
