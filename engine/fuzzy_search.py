"""Fast, zero-dependency typo-tolerant fuzzy matching for Pokémon, items, moves & formats."""

import unicodedata


def fold_text(value):
    s = str(value or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u02bc", "'")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.lower().strip()


def normalize_id(value):
    return "".join(ch for ch in fold_text(value) if ch.isalnum())


def damerau_distance(a, b, max_dist=None):
    """Optimal string alignment (Damerau-Levenshtein) distance with optional early exit."""
    la, lb = len(a), len(b)
    if max_dist is not None and abs(la - lb) > max_dist:
        return max_dist + 1
    if la == 0:
        return lb
    if lb == 0:
        return la
    if a == b:
        return 0

    prev2 = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        ca = a[i - 1]
        cur = [i] + [0] * lb
        row_min = i
        for j in range(1, lb + 1):
            cb = b[j - 1]
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                val = min(val, prev2[j - 2] + cost)
            cur[j] = val
            if val < row_min:
                row_min = val
        if max_dist is not None and row_min > max_dist:
            return max_dist + 1
        prev2 = prev
        prev = cur
    return prev[lb]


def _bigrams(s):
    if len(s) < 2:
        return {s} if s else set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def dice_similarity(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ba, bb = _bigrams(a), _bigrams(b)
    if not ba or not bb:
        return 0.0
    return (2.0 * len(ba & bb)) / (len(ba) + len(bb))


def _is_subsequence(q, target):
    it = iter(target)
    return all(ch in it for ch in q)


def score_match(query, name, item_id="", aliases=()):
    """
    Returns (tier, similarity, is_fuzzy) or None if unrelated.
      tier 0: exact / prefix
      tier 1: word prefix / substring
      tier 2: subsequence / acronym
      tier 3: fuzzy typo match (Damerau-Levenshtein / bigram Dice)
    """
    q_low = fold_text(query)
    q_norm = normalize_id(query)
    if not q_norm:
        return (0, 1.0, False)

    candidates = [name, *aliases]
    best = None
    for cand in candidates:
        c_low = fold_text(cand)
        c_norm = normalize_id(item_id if cand is name and item_id else cand)
        if not c_norm:
            continue

        # Tier 0: exact / prefix
        if c_low == q_low or c_norm == q_norm:
            return (0, 1.0, False)
        if c_low.startswith(q_low) or c_norm.startswith(q_norm):
            cand_res = (0, 0.96, False)
            if best is None or (cand_res[0], -cand_res[1]) < (best[0], -best[1]):
                best = cand_res
            continue

        words = [normalize_id(w) for w in c_low.replace("-", " ").split() if w]

        # Tier 1: word prefix or substring
        if any(w.startswith(q_norm) for w in words):
            cand_res = (1, 0.9, False)
        elif q_low in c_low or q_norm in c_norm:
            cand_res = (1, 0.84, False)
        else:
            # Tier 2: compact acronym / ordered subsequence (for >= 3 chars or exact initials)
            initials = "".join(w[0] for w in words if w)
            if len(q_norm) >= 2 and initials.startswith(q_norm):
                cand_res = (2, 0.78, True)
            elif len(q_norm) >= 3 and _is_subsequence(q_norm, c_norm) and (len(q_norm) / len(c_norm)) >= 0.42:
                cand_res = (2, 0.72 + 0.1 * (len(q_norm) / len(c_norm)), True)
            else:
                # Tier 3: fuzzy typo match against full id, prefixes, and individual words
                max_len = max(len(q_norm), len(c_norm))
                # Full-string edit distance
                allowed = max(1, min(4, int(round(max_len * 0.38))))
                d_full = damerau_distance(q_norm, c_norm, max_dist=allowed)
                sim = 1.0 - (d_full / max(1, max_len)) if d_full <= allowed else 0.0

                # Also compare against prefix/suffix/inner window for partial mistyped names ("gambti" -> "kingambit")
                if len(c_norm) > len(q_norm) >= 4:
                    q_l = len(q_norm)
                    d_pre = damerau_distance(q_norm, c_norm[:min(len(c_norm), q_l + 1)], max_dist=max(1, allowed - 1))
                    if d_pre <= max(1, allowed - 1):
                        sim = max(sim, 0.92 * (1.0 - d_pre / min(len(c_norm), q_l + 1)))
                    # Suffix check (last q_l chars)
                    d_suf = damerau_distance(q_norm, c_norm[-q_l:], max_dist=2)
                    if d_suf <= 2:
                        sim = max(sim, 0.88 * (1.0 - d_suf / q_l))

                # Also compare against each word ("grate" vs "great" in "Great Tusk")
                q_words = [normalize_id(w) for w in q_low.replace("-", " ").split() if w]
                for w in words:
                    if len(w) >= 3 and len(q_norm) >= 3:
                        dw = damerau_distance(q_norm, w, max_dist=max(1, min(3, len(w) // 2)))
                        if dw <= max(1, min(3, len(w) // 2)):
                            sim = max(sim, 0.88 * (1.0 - dw / max(len(q_norm), len(w))))
                if len(q_words) >= 2 and len(words) >= 2:
                    pair_sims = []
                    for qw in q_words:
                        best_w = max(
                            (1.0 - damerau_distance(qw, cw, max_dist=3) / max(1, len(qw), len(cw)) for cw in words),
                            default=0.0,
                        )
                        pair_sims.append(max(0.0, best_w))
                    avg_w = sum(pair_sims) / len(pair_sims)
                    if avg_w >= 0.62:
                        sim = max(sim, avg_w * 0.92)

                # Bigram Dice boost for transposed/dropped vowels
                dice = dice_similarity(q_norm, c_norm)
                if dice >= 0.56:
                    sim = max(sim, dice * 0.88)

                threshold = 0.58 if len(q_norm) >= 4 else 0.62
                if sim >= threshold:
                    cand_res = (3, round(sim, 4), True)
                else:
                    cand_res = None

        if cand_res is not None and (best is None or (cand_res[0], -cand_res[1]) < (best[0], -best[1])):
            best = cand_res
    return best
