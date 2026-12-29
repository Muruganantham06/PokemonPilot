(() => {
  function foldText(v) {
    return String(v ?? "")
      .replace(/[\u2018\u2019\u02bc]/g, "'")
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .trim();
  }

  function normId(v) {
    return foldText(v).replace(/[^a-z0-9]/g, "");
  }

  function damerau(a, b, maxDist = 4) {
    const la = a.length, lb = b.length;
    if (Math.abs(la - lb) > maxDist) return maxDist + 1;
    if (!la) return lb;
    if (!lb) return la;
    if (a === b) return 0;

    let prev2 = null;
    let prev = Array.from({ length: lb + 1 }, (_, i) => i);
    for (let i = 1; i <= la; i++) {
      const ca = a[i - 1];
      const cur = new Array(lb + 1);
      cur[0] = i;
      let rowMin = i;
      for (let j = 1; j <= lb; j++) {
        const cb = b[j - 1];
        const cost = ca === cb ? 0 : 1;
        let val = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
        if (prev2 && i > 1 && j > 1 && ca === b[j - 2] && a[i - 2] === cb) {
          val = Math.min(val, prev2[j - 2] + cost);
        }
        cur[j] = val;
        if (val < rowMin) rowMin = val;
      }
      if (rowMin > maxDist) return maxDist + 1;
      prev2 = prev;
      prev = cur;
    }
    return prev[lb];
  }

  function dice(a, b) {
    if (!a || !b) return 0;
    if (a === b) return 1;
    if (a.length < 2 || b.length < 2) return 0;
    const map = new Map();
    for (let i = 0; i < a.length - 1; i++) {
      const bg = a.slice(i, i + 2);
      map.set(bg, (map.get(bg) || 0) + 1);
    }
    let hit = 0;
    for (let i = 0; i < b.length - 1; i++) {
      const bg = b.slice(i, i + 2);
      const cnt = map.get(bg) || 0;
      if (cnt > 0) { hit++; map.set(bg, cnt - 1); }
    }
    return (2 * hit) / ((a.length - 1) + (b.length - 1));
  }

  function isSubseq(q, t) {
    let j = 0;
    for (let i = 0; i < t.length && j < q.length; i++) {
      if (t[i] === q[j]) j++;
    }
    return j === q.length;
  }

  function scoreMatch(query, name, id = "") {
    const qLow = foldText(query);
    const qNorm = normId(query);
    if (!qNorm) return { tier: 0, sim: 1, fuzzy: false };

    const cLow = foldText(name);
    const cNorm = normId(id || name);
    if (!cNorm) return null;

    if (cLow === qLow || cNorm === qNorm) return { tier: 0, sim: 1, fuzzy: false };
    if (cLow.startsWith(qLow) || cNorm.startsWith(qNorm)) return { tier: 0, sim: 0.96, fuzzy: false };

    const words = cLow.replace(/-/g, " ").split(/\s+/).map(normId).filter(Boolean);
    if (words.some(w => w.startsWith(qNorm))) return { tier: 1, sim: 0.9, fuzzy: false };
    if (cLow.includes(qLow) || cNorm.includes(qNorm)) return { tier: 1, sim: 0.84, fuzzy: false };

    const initials = words.map(w => w[0]).join("");
    if (qNorm.length >= 2 && initials.startsWith(qNorm)) return { tier: 2, sim: 0.78, fuzzy: true };
    if (qNorm.length >= 3 && isSubseq(qNorm, cNorm) && (qNorm.length / cNorm.length) >= 0.42) {
      return { tier: 2, sim: 0.72 + 0.1 * (qNorm.length / cNorm.length), fuzzy: true };
    }

    const maxLen = Math.max(qNorm.length, cNorm.length);
    const allowed = Math.max(1, Math.min(4, Math.round(maxLen * 0.38)));
    const dFull = damerau(qNorm, cNorm, allowed);
    let sim = dFull <= allowed ? 1 - dFull / Math.max(1, maxLen) : 0;

    if (cNorm.length > qNorm.length && qNorm.length >= 4) {
      const ql = qNorm.length;
      const sliceLen = Math.min(cNorm.length, ql + 1);
      const dPre = damerau(qNorm, cNorm.slice(0, sliceLen), Math.max(1, allowed - 1));
      if (dPre <= Math.max(1, allowed - 1)) sim = Math.max(sim, 0.92 * (1 - dPre / sliceLen));
      const dSuf = damerau(qNorm, cNorm.slice(-ql), 2);
      if (dSuf <= 2) sim = Math.max(sim, 0.88 * (1 - dSuf / ql));
    }

    for (const w of words) {
      if (w.length >= 3 && qNorm.length >= 3) {
        const allowW = Math.max(1, Math.min(3, Math.floor(w.length / 2)));
        const dw = damerau(qNorm, w, allowW);
        if (dw <= allowW) sim = Math.max(sim, 0.88 * (1 - dw / Math.max(qNorm.length, w.length)));
      }
    }

    const qWords = qLow.replace(/-/g, " ").split(/\s+/).map(normId).filter(Boolean);
    if (qWords.length >= 2 && words.length >= 2) {
      const avg = qWords.reduce((sum, qw) => {
        const bw = Math.max(0, ...words.map(cw => 1 - damerau(qw, cw, 3) / Math.max(1, qw.length, cw.length)));
        return sum + bw;
      }, 0) / qWords.length;
      if (avg >= 0.62) sim = Math.max(sim, avg * 0.92);
    }

    const dc = dice(qNorm, cNorm);
    if (dc >= 0.56) sim = Math.max(sim, dc * 0.88);

    const thr = qNorm.length >= 4 ? 0.58 : 0.62;
    return sim >= thr ? { tier: 3, sim, fuzzy: true } : null;
  }

  function rankMatches(list, query, getName, getId = null, getBoost = null, limit = 12) {
    const q = String(query || "").trim();
    if (!q) return [];
    const scored = [];
    for (const item of list || []) {
      const name = getName(item);
      if (!name) continue;
      const m = scoreMatch(q, name, getId ? getId(item) : "");
      if (!m) continue;
      const boost = getBoost ? (Number(getBoost(item)) || 0) : 0;
      scored.push({ item, ...m, boost });
    }
    scored.sort((a, b) =>
      a.tier - b.tier ||
      (a.tier >= 2 ? (b.sim - a.sim) : (b.boost - a.boost || b.sim - a.sim)) ||
      String(getName(a.item)).localeCompare(String(getName(b.item)))
    );
    return scored.slice(0, limit);
  }

  window.PPFuzzy = { foldText, normId, damerau, dice, scoreMatch, rankMatches };
})();
