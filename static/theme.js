(function () {
  const KEY = "pokemonpilot-theme";

  function getTheme() {
    try {
      return localStorage.getItem(KEY) === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  }

  function applyTheme(theme) {
    const t = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", t);
    try {
      localStorage.setItem(KEY, t);
    } catch {}
    const btn = document.getElementById("themeQuickBtn");
    if (btn) btn.textContent = t === "light" ? "🌙 Dark" : "☀ Light";
    const sel = document.getElementById("themeSelect");
    if (sel) sel.value = t;
    return t;
  }

  // Apply immediately to avoid flash of wrong theme
  document.documentElement.setAttribute("data-theme", getTheme());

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
