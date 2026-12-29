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

  window.PPTheme = {
    get: getTheme,
    set: applyTheme,
    toggle: function () {
      return applyTheme(getTheme() === "light" ? "dark" : "light");
    },
  };

  document.addEventListener("DOMContentLoaded", function () {
    const nav = document.querySelector("header nav");
    if (nav && !document.getElementById("themeQuickBtn")) {
      const btn = document.createElement("button");
      btn.id = "themeQuickBtn";
      btn.type = "button";
      btn.title = "Toggle Dark / Light Showdown theme";
      btn.style.cssText =
        "margin-left:2px;padding:5px 9px;border-radius:4px;font-size:11.5px;font-weight:bold;cursor:pointer;" +
        "background:#263242;color:#e0e8f5;border:1px solid #4c6485;flex-shrink:0";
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
