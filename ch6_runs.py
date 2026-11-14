"""The registered run matrix of CH6-R1 (proposal v2, Section 6 and Section 10).

Each run is a dict: block, phase, arm, src (MVA), pv, window, target (V or 'sel' = the arm's
selected target, known at registration Part 2), seed, variant, perturbation. Chapter 5 runs that
are reused are listed by reused() and are not part of the matrix.
Choices recorded in CH6_RECORD.md (C-11): gate and smoke runs use the 222 V target; the 25 MVA runs
use 222 V (no undervoltage there, so no target is selected); C4E runs at C4's selected target.
Run NAMES are provisional until the CH5-R18 runner's name grammar has been read; the matrix
and its counts are what Part 1 registers.
"""
from ch6_fortnights import EVALUATION

TARGETS = (218, 220, 222, 224)
PERT_R17 = ("ks0.7", "ks1.3", "kp0.3s1", "vn0.5", "vn1", "age2", "age5")
PERT_NEW = ("ks0.5", "ks1.5")
PERT = PERT_R17 + PERT_NEW
HARSH = ("age5", "vn1")
MECH = ("planner_alone", "beta0", "alpha001", "h24_notail", "no_reserve", "fc_perfect", "fc_ar1")
IFACE = ("I1_track", "I2_floors", "I3_width0", "I3_width2")


def _r(block, phase, arm, window, target, src=7, pv=1, seed=42, variant="", pert="", core=True):
    return {"block": block, "phase": phase, "arm": arm, "src": src, "pv": pv, "window": window,
            "target": target, "seed": seed, "variant": variant, "pert": pert, "core": core}


def matrix():
    R = []
    # gates and smoke
    R.append(_r("gates", 1, "C4", "D", 222, variant="gate7a_carryover"))
    R.append(_r("gates", 1, "C4", "D", 222, variant="gate8_passthrough", pert="age5"))
    R.append(_r("gates", 2, "C5", "G7B", 222, variant="gate7b_switch_on"))
    R.append(_r("gates", 2, "C5", "D", 222, variant="determinism_repeat"))
    R.append(_r("gates", 2, "C5", "SMOKE", 222, variant="smoke"))
    R.append(_r("gates", 2, "C5", "SMOKE", 222, src=25, pv=9, variant="smoke"))
    R.append(_r("gates", 2, "C4R", "SMOKE", 222, variant="smoke"))
    # development: four settings on W at 222 V, then the kept setting at four targets on D
    for arm, ph in (("C4R", 1), ("C5", 2)):
        R += [_r("development", ph, arm, "W", 222, variant="setting%d" % i) for i in (1, 2, 3, 4)]
        R += [_r("development", ph, arm, "D", t) for t in TARGETS]
    # primary: C5 and C4R at four targets in U1..U5; C4 where no Chapter 5 run exists
    for u in EVALUATION:
        R += [_r("primary", 2, "C5", u, t) for t in TARGETS]
        R += [_r("primary", 1, "C4R", u, t) for t in TARGETS]
    R += [_r("primary", 1, "C4", "U4", t) for t in (218, 220, 224)]
    for u in ("U2", "U3", "U5"):
        R += [_r("primary", 1, "C4", u, t) for t in TARGETS]
    # seeds in U1 at selected settings
    for arm, ph in (("C5", 2), ("C4R", 1), ("C4", 1)):
        R += [_r("seeds", ph, arm, "U1", "sel", seed=s) for s in (43, 44)]
    # C5 without voltage rows
    R += [_r("c5nv", 2, "C5NV", "D", t) for t in TARGETS]
    R += [_r("c5nv", 2, "C5NV", u, "sel") for u in EVALUATION]
    # robustness: common 222 V target on D (C4's seven R17 runs are reused), plus two at selected settings in U1
    R += [_r("robustness", 2, "C5", "D", 222, pert=p) for p in PERT]
    R += [_r("robustness", 1, "C4R", "D", 222, pert=p) for p in PERT]
    R += [_r("robustness", 1, "C4", "D", 222, pert=p) for p in PERT_NEW]
    for arm, ph in (("C5", 2), ("C4R", 1), ("C4", 1)):
        R += [_r("robustness", ph, arm, "U1", "sel", pert=p) for p in HARSH]
    # interface and width sensitivity, U1 and U2
    R += [_r("interface", 2, "C5", u, "sel", variant=v) for u in ("U1", "U2") for v in IFACE]
    # feedback-optimisation corrector, U1, at C5's selected target
    R += [_r("ofo", 2, a, "U1", "sel_c5") for a in ("OFO", "C5_OFO")]
    # mechanism, U1 and U2
    R += [_r("mechanism", 2, "C5", u, "sel", variant=v) for u in ("U1", "U2") for v in MECH]
    # stiffer source and PV recovery
    R += [_r("source_pv", 2, "C5", "D", t, src=9) for t in (220, 222)]
    R += [_r("source_pv", 1, "C4R", "D", t, src=9) for t in (220, 222)]
    R.append(_r("source_pv", 1, "C4", "D", 220, src=9))
    for w in ("D", "U1"):
        R.append(_r("source_pv", 2, "C5", w, 222, src=25, pv=9))
        R.append(_r("source_pv", 1, "C4R", w, 222, src=25, pv=9))
    # envelope
    for lvl in ("env_flexible", "env_tight"):
        R += [_r("envelope", 2, a, "D", "sel", variant=lvl) for a in ("C5", "C5NV", "C4E")]
    R += [_r("envelope", 2, a, "D", 222, src=25, pv=9, variant="env_export") for a in ("C5", "C4E")]
    for r in R:
        r["name"] = name(r)
    return R


def name(r):
    """Provisional run name (final grammar follows the CH5-R18 runner once it has been read)."""
    parts = ["CH6R1", r["arm"], "pv%d" % r["pv"], "src%d" % r["src"], r["window"], "uv%s" % r["target"]]
    if r["seed"] != 42:
        parts.append("evs%d" % r["seed"])
    if r["variant"]:
        parts.append(r["variant"])
    if r["pert"]:
        parts.append(r["pert"])
    return "_".join(parts)


PLANNER_ARMS = ("C5", "C5NV", "C5_OFO")


def replans(r):
    """Re-plans of one run: planner arms only; the planner-alone variant still plans."""
    from ch6_fortnights import ALL
    return ALL[r["window"]]["replans"] if r["arm"] in PLANNER_ARMS else 0


def reused():
    """Chapter 5 C4 runs the analysis reuses (7 MVA, PV x1, seed 42 unless stated). Names follow the
    Chapter 5 grammar and are confirmed against the PC's results folder before Part 1."""
    out = [("primary", "D", t) for t in TARGETS] + [("primary", "U1", t) for t in TARGETS] + [("primary", "U4", 222)]
    out += [("robustness", "D", 222, p) for p in PERT_R17]
    out += [("source_pv", "D", 222, "src9")]
    return out


EXPECTED = {"gates": 7, "development": 16, "primary": 55, "seeds": 6, "c5nv": 9, "robustness": 26,
            "interface": 8, "ofo": 2, "mechanism": 14, "source_pv": 9, "envelope": 8}

if __name__ == "__main__":
    R = matrix()
    for b in EXPECTED:
        print("%-12s %3d" % (b, sum(1 for r in R if r["block"] == b)))
    print("core total  %d" % len(R))
