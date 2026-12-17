"""The registered run matrix of CH6-R1 (proposal v2, Section 6 and Section 10).

Each run is a dict: block, phase, arm, src (MVA), pv, window, target (V or 'sel' = the arm's
selected target, known at registration Part 2), seed, variant, perturbation. Chapter 5 runs that
are reused are listed by reused() and are not part of the matrix.
Choices recorded in CH6_RECORD.md (C-11): gate and smoke runs use the 222 V target; the 25 MVA runs
use 222 V (no undervoltage there, so no target is selected); C4E runs at C4's selected target.
Run names: CH6R1_<arm>_pv<n>_src<MVA>_<window>_uv<target>[_evs<seed>][_<variant>][_<perturbation>].
A matrix name with 'uvsel' is the run's identity before selection; its files carry the selected target.
"""
from ch6_fortnights import EVALUATION

TARGETS = (218, 220, 222, 224)
PERT_R17 = ("ks0.7", "ks1.3", "kp0.3s1", "vn0.5", "vn1", "age2", "age5")
PERT_NEW = ("ks0.5", "ks1.5")
PERT = PERT_R17 + PERT_NEW
HARSH = ("age5", "vn1")
MECH = ("planner_alone", "beta0", "alpha001", "h24_notail", "no_reserve", "fc_perfect", "fc_ar1", "gates_toggled")
IFACE = ("I2_floors", "I3_width1", "I3_width0", "I3_width2")     # registration Part 1b Section 8: I1 is C5's own
BETA0_ALL = ("U3", "U4", "U5")                                    # gate 1b's response: beta = 0 in every fortnight
SMOKE_VARIANTS = ("planner_alone", "I2_floors", "I3_width1", "h24_notail", "fc_perfect")
SMOKE_PERTS = ("ks0.7", "age5", "vn1")


def _r(block, phase, arm, window, target, src=7, pv=1, seed=42, variant="", pert="", core=True):
    return {"block": block, "phase": phase, "arm": arm, "src": src, "pv": pv, "window": window,
            "target": target, "seed": seed, "variant": variant, "pert": pert, "core": core}


def matrix():
    R = []
    # gates and smoke
    R.append(_r("gates", 1, "C4", "D", 222, variant="gate7a_carryover"))
    R.append(_r("gates", 1, "C4", "D", 222, variant="gate8_passthrough", pert="age5"))
    R.append(_r("gates", 2, "C5", "G7B", 222, variant="gate7b_switch_on"))
    R.append(_r("gates", 2, "C4", "G7B", 222, variant="gate7b_reference"))
    R.append(_r("gates", 2, "C5", "W", 222, variant="setting1_repeat"))
    R.append(_r("gates", 2, "C5", "SMOKE", 222, variant="smoke"))
    R.append(_r("gates", 2, "C5", "SMOKE", 222, src=25, pv=9, variant="smoke"))
    R.append(_r("gates", 2, "C4R", "SMOKE", 222, variant="smoke"))
    # gate 10 (registration Part 1b Section 14): one smoke run of each code path the other gate runs do not reach
    for v in SMOKE_VARIANTS:
        R.append(_r("gates", 2, "C5", "SMOKE", 222, variant=v))
    for p in SMOKE_PERTS:
        R.append(_r("gates", 2, "C5", "SMOKE", 222, variant="smoke", pert=p))
    R.append(_r("gates", 2, "C5NV", "SMOKE", 222, variant="smoke"))
    R.append(_r("gates", 2, "C4E", "SMOKE", 222, variant="env_flexible"))
    R.append(_r("gates", 2, "C5", "SMOKE", 222, variant="env_flexible"))
    R.append(_r("gates", 2, "C5", "SMOKE", 222, src=25, pv=9, variant="env_export"))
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
    R += [_r("mechanism", 2, "C5", u, "sel", variant="beta0") for u in BETA0_ALL]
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
    """Run name (identity in the matrix)."""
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
    """Chapter 5 C4 runs the analysis reuses (7 MVA, PV x1, seed 42 unless stated)."""
    out = [("primary", "D", t) for t in TARGETS] + [("primary", "U1", t) for t in TARGETS] + [("primary", "U4", 222)]
    out += [("robustness", "D", 222, p) for p in PERT_R17]
    out += [("source_pv", "D", 222, "src9")]
    return out


_CH5_SUF = {"D": "_w2", "U1": "_w2_feb", "U4": "_w2_jun"}


def reused_names():
    """{label: tuple of acceptable Chapter 5 run names}, 17 entries. The 222 V runs of R16 were carried
    into R17 unchanged, so either release's name is accepted where both may exist."""
    out = {}
    for w in ("D", "U1"):
        for t in TARGETS:
            if t == 222:
                out["C4_%s_uv222" % w] = tuple("CH5%s_C4_pv1_src7%s" % (r, _CH5_SUF[w]) for r in ("R17", "R16"))
            else:
                out["C4_%s_uv%d" % (w, t)] = ("CH5R17_C4_pv1_src7%s_uv%d" % (_CH5_SUF[w], t),)
    out["C4_U4_uv222"] = tuple("CH5%s_C4_pv1_src7_w2_jun" % r for r in ("R16", "R17"))
    for p in PERT_R17:
        out["C4_D_uv222_" + p] = ("CH5R17_C4_pv1_src7_w2_" + p,)
    out["C4_src9_D_uv222"] = ("CH5R17_C4_pv1_src9_w2",)
    return out


# ---------------------------------------------------------------- drop A: the runs that need no planner
DROP_A_ARMS = ("C4", "C4R")
_PERT_ARGS = {"ks0.5": ["--k-scale", "0.5"], "ks0.7": ["--k-scale", "0.7"], "ks1.3": ["--k-scale", "1.3"],
              "ks1.5": ["--k-scale", "1.5"], "kp0.3s1": ["--k-perturb", "0.3", "--k-seed", "1"],
              "vn0.5": ["--v-noise-sd", "0.5"], "vn1": ["--v-noise-sd", "1"],
              "age2": ["--v-age-min", "2"], "age5": ["--v-age-min", "5"]}


def by_name():
    return {r["name"]: r for r in matrix()}


def stage(r):
    """Stage of a phase 1 run. Order of work: gates, C4R settings on W, C4R targets on D, then the rest.
    Runs of stage 'sealed' are checked for completion and twin health only until Part 2 is deposited."""
    if r["phase"] != 1 or r["arm"] not in DROP_A_ARMS:
        return None
    if r["block"] == "gates":
        return "gates"
    if r["block"] == "development":
        return "c4r_W" if r["window"] == "W" else "c4r_D"
    return "sealed"


def phase1(stage_name=None):
    """Phase 1 runs in running order: by stage, then shortest simulation first."""
    from ch6_fortnights import ALL
    order = {"gates": 0, "c4r_W": 1, "c4r_D": 2, "sealed": 3}
    rows = [r for r in matrix() if stage(r) and (stage_name is None or stage(r) == stage_name)]
    return sorted(rows, key=lambda r: (order[stage(r)], ALL[r["window"]]["sim_days"], r["name"]))


PLANNER_RUN_ARMS = ("C5", "C5NV", "C4E", "C4RE")   # made through C5's run-time layer (C4E, C4RE: the envelope hook,
#                                                    no planner; C4RE is C4R's schedule with the hook, B2 3bt W3)


def sel_key(arm):
    """The arm whose selection a run's 'sel' target takes: C4E runs at C4's, the OFO arms at C5's."""
    return {"C4E": "C4", "C4RE": "C4R", "OFO": "C5", "C5_OFO": "C5"}.get(arm, arm)


def driver_window(window):
    """The Chapter 5 driver's window arguments: SMOKE is its smoke window (1 and 2 January, 2 January logged); G7B
    logs W, as the switch-on gate needs (registration Part 1b Section 14)."""
    if window == "SMOKE":
        return ["--smoke", "--period", "jan"]
    if window in ("W", "G7B"):
        return ["--weeks", "1", "--period", "W"]
    if window == "D1W":                          # B2 (3bt W4): one week in D's period, so the FMU stop stays D's
        return ["--weeks", "1", "--period", "D"]
    return ["--weeks", "2", "--period", window]


def ch5_args(r, target):
    """Arguments of the Chapter 5 driver for a run at a resolved target (V); planner arms run C4 below C5."""
    if r["arm"] not in DROP_A_ARMS + PLANNER_RUN_ARMS:
        raise ValueError("%s is not an arm this build makes" % r["arm"])
    a = ["--controller", "C4", "--source", "%d" % r["src"], "--pv-scale", "%d" % r["pv"]] + driver_window(r["window"])
    if int(target) != 222:                       # 222 V is the driver's default; omitted as in the R17 runs
        a += ["--uv-target", "%d" % int(target)]
    if r["seed"] != 42:
        a += ["--ev-seed", "%d" % r["seed"]]
    if r["pert"]:
        a += _PERT_ARGS[r["pert"]]
    return a


def pert_args(r):
    return list(_PERT_ARGS[r["pert"]]) if r["pert"] else []


STAGES2 = ("p2_gates", "p2_gates_perfect", "c5_W", "p2_gates_repeat", "c5_D", "c5nv_D", "primary", "seeds", "c5nv",
           "robustness", "interface", "mechanism", "mechanism_perfect", "source_pv", "envelope", "b2")
PART1B_STAGES = ("p2_gates", "p2_gates_perfect", "c5_W", "p2_gates_repeat", "c5_D", "c5nv_D")   # before Part 2


def stage2(r):
    """Stage of a phase 2 run (registration Part 1b Section 17)."""
    if r["phase"] != 2:
        return None
    b = r["block"]
    if b == "gates":
        if r["variant"] == "fc_perfect":
            return "p2_gates_perfect"                   # reads the record of the 7 MVA smoke run
        return "p2_gates_repeat" if r["variant"] == "setting1_repeat" else "p2_gates"
    if b == "development":
        return "c5_W" if r["window"] == "W" else "c5_D"
    if b == "c5nv" and r["window"] == "D":
        return "c5nv_D"
    if b == "ofo" or r["variant"] == "fc_ar1":
        return "b2"
    if r["variant"] == "fc_perfect":
        return "mechanism_perfect"
    return b


def phase2(stage_name=None):
    """Phase 2 runs in running order: by stage, then shortest simulation first."""
    from ch6_fortnights import ALL
    rows = [r for r in matrix() if stage2(r) and (stage_name is None or stage2(r) == stage_name)]
    return sorted(rows, key=lambda r: (STAGES2.index(stage2(r)), ALL[r["window"]]["sim_days"], r["name"]))


MAX_ATTEMPTS = 3


def file_tag(r, target, attempt=1):
    """Name of the run's files: the matrix name with the resolved target. A run that did not end complete
    is made again under a new name (suffix _a2, then _a3); nothing is overwritten."""
    if not 1 <= int(attempt) <= MAX_ATTEMPTS:
        raise ValueError("attempt must be 1 to %d" % MAX_ATTEMPTS)
    return r["name"].replace("_uvsel", "_uv%d" % int(target)) + ("" if int(attempt) == 1 else "_a%d" % int(attempt))


EXPECTED = {"gates": 20, "development": 16, "primary": 55, "seeds": 6, "c5nv": 9, "robustness": 26,
            "interface": 8, "ofo": 2, "mechanism": 19, "source_pv": 9, "envelope": 8}     # Part 1b Section 17

if __name__ == "__main__":
    R = matrix()
    for b in EXPECTED:
        print("%-12s %3d" % (b, sum(1 for r in R if r["block"] == b)))
    print("core total  %d" % len(R))
