"""Selection, scoring and claim rules of the Chapter 6 analysis (proposal v2, Sections 2 and 7).

Pure functions on the primary quantities of ch6_kpi.primary (dicts with S, N216, VM216, L).
Nothing here reads a run file. Readings of the proposal text that needed a choice are
marked CHOICE and listed in CH6_RECORD.md for registration Part 1.
"""
MATERIAL_KWH = 100.0      # a fortnight is material when the comparator's S is at least this
SE_REL, SE_ABS = 0.05, 10.0
TARGETS = (218, 220, 222, 224)
FALLBACK_TARGET = 224


def smallest_effect(s_ref):
    """Smallest effect of interest [kWh] for a reference services cut."""
    return max(SE_REL * s_ref, SE_ABS)


def select_setting(rows):
    """Tuning week W: fewest minutes below 216 V, then least S.
    rows: [{'setting': id, 'S':, 'N216':}]. CHOICE: an exact tie goes to the first listed setting."""
    return min(enumerate(rows), key=lambda ir: (ir[1]["N216"], ir[1]["S"], ir[0]))[1]["setting"]


def select_target(rows):
    """Development fortnight D. rows: [{'target': V, 'S':, 'N216':}], one per target.
    Least S among targets with no minute below 216 V; a higher safe target whose S is within the
    smallest effect of that least S is taken instead (CHOICE: the smallest effect is taken on the
    least S, and the highest such target wins). No safe target: 224 V, flagged."""
    safe = [r for r in rows if r["N216"] == 0]
    if not safe:
        return {"target": FALLBACK_TARGET, "safe_on_D": False}
    s_min = min(r["S"] for r in safe)
    near = [r for r in safe if r["S"] - s_min < smallest_effect(s_min)]
    return {"target": max(r["target"] for r in near), "safe_on_D": True}


def score_fortnight(c5, comp):
    """One evaluation fortnight, safety first, then services.
    Returns one of: 'against_c5' (only C5 has a minute below 216 V, or both are safe and C5 cuts
    more by more than the smallest effect), 'for_c5', 'tie', 'both_unsafe', 'not_material'."""
    u5, uc = c5["N216"] > 0, comp["N216"] > 0
    if u5 and uc:
        return "both_unsafe"
    if u5:
        return "against_c5"
    if uc:
        return "for_c5"
    if comp["S"] < MATERIAL_KWH:
        return "not_material"
    d, se = c5["S"] - comp["S"], smallest_effect(comp["S"])
    if d < -se:
        return "for_c5"
    if d > se:
        return "against_c5"
    return "tie"


def seed_check(pairs):
    """U1 under EV seeds 43 and 44. pairs: [(c5, comp), ...]. The sign holds when every pair
    favours C5: safety first (only the comparator has a minute below 216 V), otherwise C5's S is
    lower. A pair in which only C5 has a minute below 216 V fails."""
    def favours(a, b):
        if a["N216"] > 0 and b["N216"] == 0:
            return False
        if b["N216"] > 0 and a["N216"] == 0:
            return True
        return a["S"] < b["S"]
    return all(favours(a, b) for a, b in pairs)


def verdict_rq1(scores, seeds_hold):
    """scores: {'U1': 'for_c5', ...} for the fortnights judged. Counted = for, tie, against.
    CHOICE: 'No' is checked before 'Not testable', so two fortnights against C5 are never hidden."""
    v = list(scores.values())
    n_for, n_tie, n_against = v.count("for_c5"), v.count("tie"), v.count("against_c5")
    counted = n_for + n_tie + n_against
    if n_against >= 2:
        out = "No"
    elif counted < 3:
        out = "Not testable"
    elif n_against == 0 and n_tie <= 1 and seeds_hold:
        out = "Yes"
    else:
        out = "Mixed"
    return {"verdict": out, "for": n_for, "tie": n_tie, "against": n_against, "counted": counted,
            "seeds_hold": bool(seeds_hold)}


def verdict_rq2(c5, comp):
    """Robustness at the common target. c5, comp: lists over the same perturbations of dicts with
    N216, VM216, S. Returns 'more robust', 'equally robust' or 'not more robust'."""
    assert len(c5) == len(comp) and len(c5) > 0
    if all(a["N216"] == 0 and b["N216"] == 0 for a, b in zip(c5, comp)):
        return "equally robust"
    vm = sum(a["VM216"] for a in c5) < sum(b["VM216"] for b in comp)
    nomore = all(a["N216"] <= b["N216"] for a, b in zip(c5, comp))
    dearer = sum(1 for a, b in zip(c5, comp) if a["S"] - b["S"] > smallest_effect(b["S"]))
    return "more robust" if (vm and nomore and dearer <= 2) else "not more robust"


def rank_rq3(results, proposed="I3", tracking="I1"):
    """results: {interface: {fortnight: {'S':, 'N216':}}}. An interface with a minute below 216 V in
    any fortnight is unsafe and not ranked. Within a fortnight an interface is first or tied first
    when no ranked interface cuts less by more than the smallest effect (taken on the lower S)."""
    fortnights = sorted(next(iter(results.values())).keys())
    unsafe = sorted(i for i, r in results.items() if any(r[f]["N216"] > 0 for f in fortnights))
    ranked = [i for i in results if i not in unsafe]
    out = {"unsafe": unsafe, "order": {}, "claim": False}
    if proposed not in ranked:
        return out
    first_all, beats = True, False
    for f in fortnights:
        out["order"][f] = sorted(ranked, key=lambda i: results[i][f]["S"])
        sp = results[proposed][f]["S"]
        for i in ranked:
            si = results[i][f]["S"]
            if sp - si > smallest_effect(si):
                first_all = False
        if tracking in unsafe:
            beats = True
        elif tracking in ranked:
            st = results[tracking][f]["S"]
            if st - sp > smallest_effect(st):
                beats = True
    out["claim"] = bool(first_all and beats)
    return out


def front(rows, margins=(0.0, 0.5, 1.0, 2.0)):
    """Descriptive front: for each margin, the least S among settings with N216 == 0 and
    L >= 216 + margin; None when there is no such setting."""
    res = {}
    for d in margins:
        ok = [r["S"] for r in rows if r["N216"] == 0 and r["L"] >= 216.0 + d]
        res[d] = min(ok) if ok else None
    return res
