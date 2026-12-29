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
    if (btn) btn.textContent = eff === "light" ? "🌙 Dark" : "☀ Light";
    const sel = document.getElementById("themeSelect");
    if (sel) sel.value = m;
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

  // Ensure PWA manifest & theme-color are injected on every page
  if (!document.querySelector('link[rel="manifest"]')) {
    const mf = document.createElement("link");
    mf.rel = "manifest";
    mf.href = "/static/manifest.json";
    document.head.appendChild(mf);
  }
  if (!document.querySelector('meta[name="theme-color"]')) {
    const tc = document.createElement("meta");
    tc.name = "theme-color";
    tc.content = "#2e3b4f";
    document.head.appendChild(tc);
  }

  // Register Service Worker for PWA installability & offline fallback
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }

  // Capture browser Install App prompt
  window.addEventListener("beforeinstallprompt", e => {
    e.preventDefault();
    _deferredInstallPrompt = e;
    const installBtn = document.getElementById("ppInstallAppBtn");
    if (installBtn) installBtn.hidden = false;
    window.dispatchEvent(new CustomEvent("pp:install-available"));
  });

  window.PPInstallApp = async function () {
    if (!_deferredInstallPrompt) return false;
    _deferredInstallPrompt.prompt();
    try { await _deferredInstallPrompt.userChoice; } catch {}
    _deferredInstallPrompt = null;
    const installBtn = document.getElementById("ppInstallAppBtn");
    if (installBtn) installBtn.hidden = true;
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
      return applyTheme(getTheme() === "light" ? "dark" : "light");
    },
  };

  document.addEventListener("DOMContentLoaded", function () {
    // Inject subtle cosmic Arceus/Mewtwo backdrop on inner pages to match the Home Lobby
    if (!document.querySelector(".lobby-stage") && !document.getElementById("pp-global-backdrop")) {
      const bgId = (function () {
        try { return localStorage.getItem("pokemonpilot-hero-bg") || "arceus-mewtwo"; }
        catch { return "arceus-mewtwo"; }
      })();
      const primarySrc = bgId === "mewtwo-rayquaza" ? "/static/art/rayquaza.png" : "/static/art/arceus.png";
      const secondarySrc = bgId === "arceus-rayquaza" ? "/static/art/rayquaza.png" : "/static/art/mewtwo.png";

      const wrap = document.createElement("div");
      wrap.id = "pp-global-backdrop";
      wrap.setAttribute("aria-hidden", "true");
      wrap.innerHTML =
        `<img class="pp-bg-art pp-bg-a" src="${primarySrc}" alt="">` +
        `<img class="pp-bg-art pp-bg-b" src="${secondarySrc}" alt="">`;
      document.body.prepend(wrap);
      document.body.classList.add("pp-unified-ui");
    }

    const nav = document.querySelector("header nav");
    if (nav && !document.getElementById("themeQuickBtn")) {
      const btn = document.createElement("button");
      btn.id = "themeQuickBtn";
      btn.type = "button";
      btn.title = "Toggle Dark / Light Showdown theme";
      btn.textContent = getTheme() === "light" ? "🌙 Dark" : "☀ Light";
      btn.addEventListener("click", function () {
        window.PPTheme.toggle();
      });
      nav.appendChild(btn);
    }
    const sel = document.getElementById("themeSelect");
    if (sel) sel.value = getTheme();
  });
})();
