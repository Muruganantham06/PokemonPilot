// ==UserScript==
// @name         PokemonPilot Private Live Battle Coach (Read-Only)
// @namespace    http://127.0.0.1:5000/
// @version      2.0
// @description  Strictly read-only observation, movable overlay & notifications for your authorized Pokémon Showdown battles. Never clicks moves or controls battles.
// @match        https://play.pokemonshowdown.com/*
// @grant        GM_xmlhttpRequest
// @grant        GM_notification
// @connect      127.0.0.1
// ==/UserScript==

(function () {
  "use strict";

  const BASE = "http://127.0.0.1:5000";
  let monitoring = false;
  let paused = false;
  let minimized = false;
  let registeredBattleId = null;
  let lastDigest = "";
  let seenNotifs = new Set();
  let observer = null;
  let timer = null;

  const panel = document.createElement("div");
  panel.style.cssText =
    "position:fixed;bottom:16px;right:16px;z-index:2147483000;width:300px;background:#1b2029;" +
    "color:#edf2f9;border:1px solid #5f82b0;border-radius:10px;font:12px/1.4 Verdana,Arial,sans-serif;" +
    "box-shadow:0 10px 28px rgba(0,0,0,.55);overflow:hidden;";
  panel.innerHTML =
    '<div id="pp-u-head" style="display:flex;justify-content:space-between;align-items:center;padding:7px 10px;background:#2f3e54;cursor:move;user-select:none">' +
    '<b style="color:#fff">⚡ Live Coach <span style="font-size:9px;color:#8cf0be;font-weight:normal">(Read-Only)</span></b>' +
    '<span><button id="pp-u-min" style="background:#243040;color:#dce8fa;border:1px solid #4c6485;border-radius:3px;padding:1px 6px;cursor:pointer">_</button> ' +
    '<button id="pp-u-close" style="background:#243040;color:#ff9aa3;border:1px solid #6b4148;border-radius:3px;padding:1px 6px;cursor:pointer">×</button></span>' +
    '</div>' +
    '<div id="pp-u-body" style="padding:9px 10px">' +
    '<div style="display:flex;gap:4px;margin-bottom:6px">' +
    '<button id="pp-u-start" style="flex:1;background:#4e78b5;color:#fff;border:0;border-radius:4px;padding:4px;cursor:pointer;font-weight:bold">START</button>' +
    '<button id="pp-u-pause" style="flex:1;background:#374050;color:#fff;border:0;border-radius:4px;padding:4px;cursor:pointer;font-weight:bold">PAUSE</button>' +
    '<button id="pp-u-stop" style="flex:1;background:#662d35;color:#fff;border:0;border-radius:4px;padding:4px;cursor:pointer;font-weight:bold">STOP</button>' +
    '</div>' +
    '<div id="pp-u-status" style="color:#9eb5d4;font-size:11px">Turn OFF "Allow spectators" in Showdown settings, then click START.</div>' +
    '<div id="pp-u-rec" style="margin-top:6px;font-size:11px"></div>' +
    '</div>';
  document.body.appendChild(panel);

  // Draggable header
  const head = panel.querySelector("#pp-u-head");
  let dragging = false, sx = 0, sy = 0, sl = 0, st = 0;
  head.addEventListener("mousedown", e => {
    if (e.target.tagName === "BUTTON") return;
    dragging = true;
    const r = panel.getBoundingClientRect();
    sx = e.clientX; sy = e.clientY; sl = r.left; st = r.top;
    panel.style.right = "auto"; panel.style.bottom = "auto";
    panel.style.left = r.left + "px"; panel.style.top = r.top + "px";
  });
  document.addEventListener("mousemove", e => {
    if (!dragging) return;
    panel.style.left = Math.max(4, Math.min(window.innerWidth - panel.offsetWidth - 4, sl + e.clientX - sx)) + "px";
    panel.style.top = Math.max(4, Math.min(window.innerHeight - 40, st + e.clientY - sy)) + "px";
  });
  document.addEventListener("mouseup", () => { dragging = false; });

  panel.querySelector("#pp-u-min").addEventListener("click", () => {
    minimized = !minimized;
    panel.querySelector("#pp-u-body").style.display = minimized ? "none" : "block";
  });
  panel.querySelector("#pp-u-close").addEventListener("click", () => {
    panel.style.display = "none";
  });

  function getBattleId() {
    const m = String(window.location.hash || "").match(/(battle-[a-z0-9-]+)/i);
    return m ? m[1].toLowerCase() : null;
  }

  function post(path, body, cb) {
    GM_xmlhttpRequest({
      method: "POST",
      url: BASE + path,
      headers: { "Content-Type": "application/json" },
      data: JSON.stringify(body),
      onload: resp => {
        try { cb(resp.status < 400, JSON.parse(resp.responseText)); }
        catch { cb(false, { error: "Bad response from PokémonPilot." }); }
      },
      onerror: () => cb(false, { error: "Cannot reach http://127.0.0.1:5000." })
    });
  }

  function observeOnce() {
    if (!monitoring || paused) return;
    const battleId = getBattleId();
    const logEl = document.querySelector(".battle-log");
    const logText = logEl ? String(logEl.innerText || "") : "";
    if (!battleId || !logText) return;
    const digest = `${battleId}:${logText.length}:${logText.slice(-120)}`;
    if (digest === lastDigest) return;
    lastDigest = digest;

    const statusEl = panel.querySelector("#pp-u-status");
    const recEl = panel.querySelector("#pp-u-rec");

    const doObserve = () => {
      post(`/api/live-coach/session/${encodeURIComponent("us-" + battleId)}/observe`, { battle_log: logText }, (ok, data) => {
        if (!ok) { statusEl.textContent = data.error || "Observation error."; return; }
        const stInfo = data.state || {};
        const best = data.recommendation?.best_action;
        const alt = data.recommendation?.alternative;
        const wp = data.win_probability;
        statusEl.textContent = `Turn ${stInfo.turn || 0} · ${stInfo.player_active || "?"} (${stInfo.player_hp}%) vs ${stInfo.opp_active || "?"} (${stInfo.opp_hp}%)`;
        if (best) {
          recEl.innerHTML =
            `<div style="color:#8cf0be;font-weight:bold">Best: ${best.label} (${best.score}/100)</div>` +
            `<div style="color:#ffd08a">${best.damage_range || ""} ${best.ko_note ? "· " + best.ko_note : ""}</div>` +
            `<div style="color:#9eb5d4">${alt ? "Alt: " + alt.label : ""}</div>` +
            (wp ? `<div style="color:#b8cde8">Win: ${wp.player_win_pct}% / ${wp.opponent_win_pct}% (${wp.model_confidence_label})</div>` : "");
        }
        (data.notifications || []).forEach(ev => {
          const k = `${battleId}:${ev.turn}:${ev.kind}:${ev.title}`;
          if (!seenNotifs.has(k) && typeof GM_notification === "function") {
            seenNotifs.add(k);
            GM_notification({ title: `PokémonPilot: ${ev.title}`, text: ev.message, timeout: 5000 });
          }
        });
      });
    };

    if (registeredBattleId !== battleId) {
      const fmtMatch = battleId.match(/^battle-([a-z0-9]+)-/i);
      post("/api/live-coach/session/register", {
        tab_id: "us-" + battleId,
        battle_id: battleId,
        format_id: fmtMatch ? fmtMatch[1].toLowerCase() : "gen9ou"
      }, (ok, data) => {
        if (!ok) { statusEl.textContent = data.error || "Complete Privacy Checklist at /live-coach."; return; }
        registeredBattleId = battleId;
        doObserve();
      });
    } else {
      doObserve();
    }
  }

  panel.querySelector("#pp-u-start").addEventListener("click", () => {
    monitoring = true; paused = false;
    panel.querySelector("#pp-u-status").textContent = "Monitoring active (read-only)...";
    if (observer) observer.disconnect();
    observer = new MutationObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(observeOnce, 350);
    });
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    observeOnce();
  });
  panel.querySelector("#pp-u-pause").addEventListener("click", () => {
    paused = !paused;
    panel.querySelector("#pp-u-status").textContent = paused ? "Paused (read-only)." : "Resumed (read-only).";
    if (!paused) observeOnce();
  });
  panel.querySelector("#pp-u-stop").addEventListener("click", () => {
    monitoring = false; paused = false;
    if (observer) { observer.disconnect(); observer = null; }
    panel.querySelector("#pp-u-status").textContent = "Stopped (read-only).";
  });
})();
