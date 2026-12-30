(function () {
  const KEY = "pokemonpilot-theme";
  let _deferredInstallPrompt = null;

  function getMode() {
    try {
      const v = localStorage.getItem(KEY);
      if (v === "light" || v === "dark" || v === "auto") return v;
      return "auto";
    } catch {
      return "auto";
    }
  }

  function resolveEffectiveTheme(mode) {
    if (mode === "light" || mode === "dark") return mode;
    try {
      if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) {
        return "light";
      }
    } catch {}
    return "dark";
  }

  function getTheme() {
    return resolveEffectiveTheme(getMode());
  }

  function applyTheme(mode) {
    const m = mode === "light" || mode === "dark" || mode === "auto" ? mode : "auto";
    const eff = resolveEffectiveTheme(m);
    document.documentElement.setAttribute("data-theme", eff);
    document.documentElement.setAttribute("data-theme-mode", m);
    try { localStorage.setItem(KEY, m); } catch {}
    const btn = document.getElementById("themeQuickBtn");
    if (btn) {
      btn.textContent = m === "auto" ? `◐ Auto (${eff === "light" ? "☀" : "🌙"})` : (eff === "light" ? "☀ Light" : "🌙 Dark");
      btn.title = "Theme mode: Auto / Light / Dark (click to cycle)";
    }
    const sel = document.getElementById("themeSelect");
    if (sel) sel.value = m;
    const tc = document.querySelector('meta[name="theme-color"]');
    if (tc) tc.content = eff === "light" ? "#cfe0f0" : "#0f172a";
    return eff;
  }

  // Apply immediately to avoid flash of wrong theme
  document.documentElement.setAttribute("data-theme", getTheme());
  document.documentElement.setAttribute("data-theme-mode", getMode());

  // Follow device color-scheme changes automatically when in "auto" mode
  try {
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    if (mq && mq.addEventListener) {
      mq.addEventListener("change", () => {
        if (getMode() === "auto") applyTheme("auto");
      });
    }
  } catch {}

  // Ensure PWA manifest, apple-touch-icon & theme-color are injected on every page
  if (!document.querySelector('link[rel="manifest"]')) {
    const mf = document.createElement("link");
    mf.rel = "manifest";
    mf.href = "/static/manifest.json";
    document.head.appendChild(mf);
  }
  if (!document.querySelector('link[rel="apple-touch-icon"]')) {
    const ati = document.createElement("link");
    ati.rel = "apple-touch-icon";
    ati.href = "/static/art/icon-192.png";
    document.head.appendChild(ati);
  }
  if (!document.querySelector('meta[name="theme-color"]')) {
    const tc = document.createElement("meta");
    tc.name = "theme-color";
    tc.content = getTheme() === "light" ? "#cfe0f0" : "#0f172a";
    document.head.appendChild(tc);
  }

  // Register Service Worker for PWA installability & offline fallback
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }

  function showInstallGuide() {
    let modal = document.getElementById("ppInstallGuideModal");
    if (!modal) {
      modal = document.createElement("div");
      modal.id = "ppInstallGuideModal";
      modal.style.cssText = "position:fixed;inset:0;z-index:999;background:rgba(0,0,0,.62);display:grid;place-items:center;padding:16px;";
      const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream;
      const tip = isIOS
        ? "On <b>iPhone / iPad (Safari)</b>: tap the <b>Share</b> button (square with arrow ↑), then tap <b>Add to Home Screen</b>."
        : "On <b>PC (Chrome / Edge)</b>: click the <b>Install</b> icon in the address bar (or menu ⋮ → <i>Install PokémonPilot</i>).<br><br>On <b>Android (Chrome)</b>: tap menu ⋮ → <b>Add to Home screen</b> or <b>Install app</b>.<br><br>On <b>iOS (Safari)</b>: tap <b>Share ↑</b> → <b>Add to Home Screen</b>.";
      modal.innerHTML = `<div style="max-width:420px;width:100%;background:var(--ps-surface,#1e293b);color:var(--ps-text,#f8fafc);border:1.5px solid #60a5fa;border-radius:12px;padding:18px 20px;box-shadow:0 20px 50px rgba(0,0,0,.55);font-family:Verdana,Arial,sans-serif">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:10px">
          <img src="/static/art/icon-192.png" alt="PokémonPilot" style="width:44px;height:44px;border-radius:10px;object-fit:contain">
          <div><b style="font-size:15px">Add PokémonPilot to Home Screen</b><div style="font-size:11px;opacity:.75">Fast app launch on Mobile & PC</div></div>
        </div>
        <div style="font-size:12.5px;line-height:1.55;margin-bottom:14px">${tip}</div>
        <button type="button" onclick="document.getElementById('ppInstallGuideModal').remove()" style="width:100%;padding:9px;border-radius:7px;background:#0ea5e9;border:none;color:#fff;font-weight:bold;cursor:pointer">Got it</button>
      </div>`;
      modal.addEventListener("click", e => { if (e.target === modal) modal.remove(); });
      document.body.appendChild(modal);
    }
  }

  // Capture browser Install App prompt
  window.addEventListener("beforeinstallprompt", e => {
    e.preventDefault();
    _deferredInstallPrompt = e;
    const installBtn = document.getElementById("ppInstallAppBtn");
    if (installBtn) {
      installBtn.hidden = false;
      installBtn.textContent = "📲 Install App";
    }
    window.dispatchEvent(new CustomEvent("pp:install-available"));
  });

  window.PPInstallApp = async function () {
    if (!_deferredInstallPrompt) {
      showInstallGuide();
      return false;
    }
    _deferredInstallPrompt.prompt();
    try { await _deferredInstallPrompt.userChoice; } catch {}
    _deferredInstallPrompt = null;
    return true;
  };

  // Auto-load centralized Global Format Selector assets on every page
  if (!document.querySelector('link[href="/static/format-selector.css"]')) {
    const lnk = document.createElement("link");
    lnk.rel = "stylesheet";
    lnk.href = "/static/format-selector.css";
    document.head.appendChild(lnk);
  }
  if (!window.PPFormats && !document.querySelector('script[src="/static/format-selector.js"]')) {
    const sc = document.createElement("script");
    sc.src = "/static/format-selector.js";
    sc.defer = true;
    document.head.appendChild(sc);
  }

  window.PPTheme = {
    get: getTheme,
    getMode: getMode,
    set: applyTheme,
    toggle: function () {
      const m = getMode();
      const next = m === "auto" ? "light" : (m === "light" ? "dark" : "auto");
      return applyTheme(next);
    },
  };

  document.addEventListener("DOMContentLoaded", function () {
    // Inject subtle cosmic Arceus/Mewtwo backdrop on inner pages to match the Home Lobby
    if (!document.querySelector(".lobby-stage") && !document.getElementById("pp-global-backdrop")) {
      const bgId = (function () {
        try { return localStorage.getItem("pokemonpilot-hero-bg") || "arceus-mewtwo"; }
        catch { return "arceus-mewtwo"; }
      })();
      const primarySrc = bgId === "mewtwo-rayquaza" ? "/static/art/rayquaza.webp" : "/static/art/arceus.webp";
      const secondarySrc = bgId === "arceus-rayquaza" ? "/static/art/rayquaza.webp" : "/static/art/mewtwo.webp";

      const wrap = document.createElement("div");
      wrap.id = "pp-global-backdrop";
      wrap.setAttribute("aria-hidden", "true");
      wrap.innerHTML =
        `<img class="pp-bg-art pp-bg-a" src="${primarySrc}" loading="lazy" decoding="async" alt="">` +
        `<img class="pp-bg-art pp-bg-b" src="${secondarySrc}" loading="lazy" decoding="async" alt="">`;
      document.body.prepend(wrap);
      document.body.classList.add("pp-unified-ui");
    }

    const nav = document.querySelector("header nav");
    if (nav && !document.getElementById("themeQuickBtn")) {
      const btn = document.createElement("button");
      btn.id = "themeQuickBtn";
      btn.type = "button";
      btn.addEventListener("click", function () {
        window.PPTheme.toggle();
      });
      nav.appendChild(btn);
      applyTheme(getMode());
    }
    const isStandalone = window.matchMedia && window.matchMedia("(display-mode: standalone)").matches;
    if (nav && !isStandalone && !document.getElementById("ppInstallAppBtn")) {
      const ib = document.createElement("button");
      ib.id = "ppInstallAppBtn";
      ib.type = "button";
      ib.textContent = "📲 Home Screen";
      ib.title = "Add PokémonPilot to Home Screen (PC & Mobile)";
      ib.style.cssText = "padding:5px 9px;border-radius:5px;border:1px solid #0284c7;background:#0ea5e9;color:#fff;font-size:11px;font-weight:bold;cursor:pointer;flex-shrink:0";
      ib.addEventListener("click", () => window.PPInstallApp());
      nav.appendChild(ib);
    } else if (document.getElementById("ppInstallAppBtn") && !isStandalone) {
      document.getElementById("ppInstallAppBtn").hidden = false;
    }
    const sel = document.getElementById("themeSelect");
    if (sel) sel.value = getMode();
  });
})();
