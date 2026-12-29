def generate_coaching_report(turn_history, result="loss", bot_level="balanced"):
    """
    Analyze every turn using ONLY information available at the time the player moved.
    Distinguishes:
      - excellent: matched or exceeded top strategic option
      - reasonable: solid viable play within small margin
      - suboptimal: noticeably weaker play
      - mistake: clearly incorrect play (immunity, big value loss)
    """
    counts = {"excellent": 0, "reasonable": 0, "suboptimal": 0, "mistake": 0}
    turns_out = []
    recurring_tags = []
    score_sum = 0.0

    for item in turn_history or []:
        chosen_score = float(item.get("chosen_score", 50))
        best_score = float(item.get("best_score", chosen_score))
        delta = round(best_score - chosen_score, 1)
        is_immune = bool(item.get("chosen_is_immune", False))
        chosen_label = item.get("chosen_label", "")
        best_label = item.get("best_label", "")
        best_reason = item.get("best_reason", "Higher expected strategic value.")

        if is_immune:
            verdict = "mistake"
            impact = "High"
            confidence = "High"
            why = f"Target was immune to {chosen_label}. {best_label} ({best_reason}) avoids wasting a turn."
            recurring_tags.append("Attacked into immunity")
            turn_pts = 15
        elif delta <= 5 or item.get("chosen_choice") == item.get("best_choice"):
            verdict = "excellent"
            impact = "Low"
            confidence = "High"
            why = f"Strong play — matched top recommendation ({best_reason})."
            turn_pts = 98
        elif delta <= 16:
            verdict = "reasonable"
            impact = "Low"
            confidence = "Medium"
            why = f"Viable line; {best_label} scored slightly higher ({best_reason}), though outcomes can vary."
            turn_pts = 80
        elif delta <= 32:
            verdict = "suboptimal"
            impact = "Medium"
            confidence = "Medium"
            why = f"{best_label} offered stronger value ({best_reason})."
            if "switch" in best_label.lower():
                recurring_tags.append("Missed defensive switch")
            elif "rock" in best_label.lower() or "spikes" in best_label.lower():
                recurring_tags.append("Missed hazard setup")
            elif "recover" in best_label.lower() or "roost" in best_label.lower():
                recurring_tags.append("Missed recovery window")
            else:
                recurring_tags.append("Suboptimal move choice")
            turn_pts = 56
        else:
            verdict = "mistake"
            impact = "High"
            confidence = "High"
            why = f"Significant value gap (-{delta} pts). {best_label} was strongly favored: {best_reason}."
            if "switch" in best_label.lower():
                recurring_tags.append("Missed defensive switch")
            elif "setup" in best_reason.lower():
                recurring_tags.append("Missed setup opportunity")
            else:
                recurring_tags.append("Major matchup misread")
            turn_pts = 30

        counts[verdict] += 1
        score_sum += turn_pts
        turns_out.append({
            "turn": item.get("turn", 1),
            "player_active": item.get("player_active", ""),
            "opp_active": item.get("opp_active", ""),
            "actual_action": chosen_label,
            "better_alternative": best_label,
            "verdict": verdict,
            "impact": impact,
            "confidence": confidence,
            "score_delta": delta,
            "why": why,
        })

    n = len(turns_out)
    perf_score = round(score_sum / n) if n else (75 if result == "win" else 50)

    # Unique concise training recommendations based on actual recurring issues
    unique_tags = []
    for tag in recurring_tags:
        if tag not in unique_tags:
            unique_tags.append(tag)

    recs = []
    if "Attacked into immunity" in unique_tags:
        recs.append("Double-check opponent types, abilities (Levitate/Good as Gold), and Tera types before attacking.")
    if "Missed defensive switch" in unique_tags:
        recs.append("Preserve key Pokémon by switching into resistances when facing a poor matchup.")
    if "Missed hazard setup" in unique_tags:
        recs.append("Look for free turns to set Stealth Rock/Spikes for permanent chip damage.")
    if "Missed recovery window" in unique_tags:
        recs.append("Use reliable recovery moves when under ~55% HP and safe from a KO.")
    if "Major matchup misread" in unique_tags or "Suboptimal move choice" in unique_tags:
        recs.append("Use the Damage Calculator (/calculator) to compare your strongest attacks before locking in a move.")
    if not recs:
        recs.append(f"Great consistency against {bot_level.title()} IQ! Try stepping up to the next bot difficulty.")

    return {
        "performance_score": perf_score,
        "result": result,
        "bot_level": bot_level,
        "turns_analyzed": n,
        "counts": counts,
        "turns": turns_out,
        "recurring_tags": unique_tags[:5],
        "recommendations": recs[:4],
        "note": "Decisions are evaluated using information available at the time of each turn; reasonable reads with unlucky rolls are not marked as mistakes.",
    }
