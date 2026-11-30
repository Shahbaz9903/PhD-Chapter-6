"""Tests of ch6_fortnights, ch6_kpi, ch6_rules and ch6_runs on synthetic fixtures. Run: python test_ch6_scoring.py"""
import numpy as np, pandas as pd
import ch6_fortnights as F, ch6_kpi as K, ch6_rules as R, ch6_runs as RUNS

n_ok = 0
def ok(cond, msg):
    global n_ok
    assert cond, msg
    n_ok += 1

# --- fortnights: minute ranges recorded in the Chapter 5 handoff
ok((F.ALL["D"]["start_min"], F.ALL["D"]["end_min"]) == (1440, 21600), "D")
ok((F.ALL["U1"]["start_min"], F.ALL["U1"]["end_min"]) == (31680, 51840), "U1 = Chapter 5 feb")
ok((F.ALL["U4"]["start_min"], F.ALL["U4"]["end_min"]) == (243360, 263520), "U4 = Chapter 5 jun")
ok(F.ALL["W"]["end_min"] == F.ALL["U1"]["start_min"] and F.ALL["W"]["start_min"] == F.ALL["D"]["end_min"], "W sits between D and U1")
ok(F.ALL["D"]["switch_on_min"] == 0 and F.ALL["U1"]["switch_on_min"] == 31680 - 1440, "switch-on")
ok(F.ALL["U1"]["replans"] == 1440 and F.ALL["W"]["replans"] == 768, "re-plans per run as in the budget")
ok([F.ALL[u]["sim_days"] for u in ("U2", "U3", "U5")] == [64, 120, 239], "simulated days as in the budget")
CAMP = [F.ALL[k] for k in ("D", "W") + F.EVALUATION]
ok(F.UNSEEN == ("U2", "U3", "U5") and F.EVALUATION == ("U1", "U2", "U3", "U4", "U5"), "evaluation and unseen sets")
ok((F.ALL["U2"]["start_min"], F.ALL["U3"]["start_min"], F.ALL["U5"]["start_min"]) == (72000, 152640, 324000), "new fortnights")
ok(F.ALL["SMOKE"]["replans"] == 192 and F.ALL["G7B"]["replans"] == 96 and F.ALL["G7B"]["end_min"] == F.ALL["U1"]["start_min"], "gate windows")
for a in CAMP:
    for b in CAMP:
        if a["label"] < b["label"]:
            ok(a["end_min"] <= b["start_min"] or b["end_min"] <= a["start_min"], "windows overlap")

# --- KPIs on a hand-built frame
def frame(start, n, v=0.9, ev_u=10.0, ev_a=10.0, dr=0.0):
    d = {"minute": np.arange(start, start + n)}
    for c in K.VCOLS:
        d[c] = np.full(n, v)
    d.update(ev_uncontrolled_kw=np.full(n, ev_u), ev_actual_kw=np.full(n, ev_a), resp_dr_kw=np.full(n, dr))
    return pd.DataFrame(d)
df = frame(100, 120)
df.loc[5, "v_17"] = 215.0 / 250       # one minute 1 V below 216
df.loc[6, "v_2"] = 217.5 / 250        # one minute between 216 and 218
df.loc[10:69, "ev_actual_kw"] = 4.0   # 60 minutes of 6 kW curtailed = 6 kWh
df.loc[20:49, "resp_dr_kw"] = -12.0   # 30 minutes of 12 kW shed = 6 kWh (sign-free)
df.loc[80, "ev_actual_kw"] = 11.0     # actual above uncontrolled never counts negative
p = K.primary(df, 100, 220)
ok(abs(p["S_ev"] - 6.0) < 1e-12 and abs(p["S_dr"] - 6.0) < 1e-12 and abs(p["S"] - 12.0) < 1e-12, "services cut")
ok(p["N216"] == 1 and abs(p["VM216"] - 1.0) < 1e-9 and abs(p["L"] - 215.0) < 1e-9, "N216, VM216, L")
ok(abs(p["VM218"] - (3.0 + 0.5)) < 1e-9, "VM218")
e = frame(0, 10)
x216 = 216.0 / 250
assert x216 * 250 == 216.0
e.loc[0, "v_2"] = x216                              # exactly 216 V is not below 216 V
e.loc[1, ["v_2", "v_4"]] = [215.0 / 250, 214.0 / 250]  # two buses low in one minute: the lowest bus counts once
e.loc[2, "v_10"] = 253.0 / 250; e.loc[3, "v_10"] = 253.5 / 250
e.loc[4, "resp_dr_kw"] = 30.0; e.loc[5, "resp_dr_kw"] = -30.0   # either sign is shed energy
pe = K.primary(e, 0, 10)
ok(pe["N216"] == 1 and abs(pe["VM216"] - 2.0) < 1e-9, "exact 216 V is safe; lowest-bus volt-minutes")
ok(pe["N253"] == 1 and abs(pe["S_dr"] - 1.0) < 1e-12, "N253 strictly above 253 V; load shed counts both signs")
for bad in ("gap", "nan", "col"):
    d2 = df.copy()
    if bad == "gap": d2 = d2.drop(index=7)
    if bad == "nan": d2.loc[3, "resp_dr_kw"] = np.nan
    if bad == "col": d2 = d2.drop(columns=["v_4"])
    try:
        K.primary(d2, 100, 220); ok(False, "should refuse " + bad)
    except ValueError:
        ok(True, "")
q = K.primary(df, 110, 170)
ok(abs(q["S_ev"] - 6.0) < 1e-12 and q["N216"] == 0, "window bounds are [start, end)")

# --- smallest effect and selection
ok(R.smallest_effect(100) == 10.0 and R.smallest_effect(8766) == 0.05 * 8766, "smallest effect")
T = lambda t, S, N: {"target": t, "S": S, "N216": N}
ok(R.select_target([T(218, 50, 3), T(220, 900, 0), T(222, 8766, 0), T(224, 20000, 0)]) == {"target": 220, "safe_on_D": True}, "least S among safe")
ok(R.select_target([T(218, 100, 0), T(220, 104, 0), T(222, 300, 0), T(224, 900, 0)])["target"] == 220, "tie within the smallest effect goes higher")
ok(R.select_target([T(218, 100, 0), T(220, 111, 0), T(222, 300, 0), T(224, 900, 0)])["target"] == 218, "outside the smallest effect stays")
ok(R.select_target([T(t, 10, 1) for t in R.TARGETS]) == {"target": 224, "safe_on_D": False}, "no safe target")
ok(R.select_target([T(218, 100, 0), T(220, 110, 0), T(222, 300, 0), T(224, 900, 0)])["target"] == 218, "exactly the smallest effect is not within it")
ok(R.select_target([T(218, 100, 0), T(220, 105, 0), T(222, 109, 0), T(224, 900, 0)])["target"] == 222, "the highest target within the smallest effect")
ok(R.select_setting([{"setting": "a", "S": 5, "N216": 0}, {"setting": "b", "S": 5, "N216": 0}]) == "a", "exact tie goes to the first listed")
for bad in ([], [T(218, float("nan"), 0)], [T(218, 5, -1)]):
    try:
        R.select_target(bad); ok(False, "should refuse")
    except ValueError:
        ok(True, "")
ok(R.select_setting([{"setting": "a", "S": 5, "N216": 2}, {"setting": "b", "S": 9, "N216": 0}, {"setting": "c", "S": 8, "N216": 0}]) == "c", "setting")

# --- fortnight scoring
P = lambda S, N=0: {"S": S, "N216": N, "VM216": float(N), "L": 216.5}
ok(R.score_fortnight(P(10, 1), P(9999)) == "against_c5", "unsafe C5 loses whatever its S")
ok(R.score_fortnight(P(9999), P(10, 2)) == "for_c5", "unsafe comparator")
ok(R.score_fortnight(P(1, 1), P(1, 1)) == "both_unsafe", "both unsafe")
ok(R.score_fortnight(P(0), P(99.9)) == "not_material" and R.score_fortnight(P(99.9), P(5)) == "not_material", "below the floor")
ok(R.score_fortnight(P(5000), P(99)) == "against_c5" and R.score_fortnight(P(100), P(5)) == "against_c5", "guard: C5 at or above 100 kWh where the comparator is below counts against C5")
ok(R.score_fortnight(P(105), P(99)) == "not_material", "guard needs more than the smallest effect")
ok(R.score_fortnight(P(940), P(1000)) == "for_c5" and R.score_fortnight(P(950), P(1000)) == "tie", "edge of the smallest effect")
ok(R.score_fortnight(P(1050), P(1000)) == "tie" and R.score_fortnight(P(1051), P(1000)) == "against_c5", "upper edge")
ok(R.score_fortnight(P(89), P(100)) == "for_c5" and R.score_fortnight(P(90), P(100)) == "tie", "10 kWh floor")

# --- verdicts
V = lambda *s: dict(zip(F.EVALUATION, s))
ok(R.verdict_rq1(V("for_c5", "for_c5", "for_c5", "for_c5", "tie"), True)["verdict"] == "Yes", "yes")
ok(R.verdict_rq1(V("for_c5", "for_c5", "tie", "tie", "for_c5"), True)["verdict"] == "Mixed", "two ties")
ok(R.verdict_rq1(V("for_c5", "for_c5", "for_c5", "for_c5", "for_c5"), False)["verdict"] == "Mixed", "seed check fails")
ok(R.verdict_rq1(V("for_c5", "for_c5", "for_c5", "against_c5", "for_c5"), True)["verdict"] == "Mixed", "one against")
ok(R.verdict_rq1(V("for_c5", "against_c5", "for_c5", "against_c5", "for_c5"), True)["verdict"] == "No", "two against")
ok(R.verdict_rq1(V("for_c5", "not_material", "not_material", "both_unsafe", "for_c5"), True)["verdict"] == "Not testable", "two counted")
ok(R.verdict_rq1(V("against_c5", "not_material", "not_material", "not_material", "against_c5"), True)["verdict"] == "No", "No is not hidden by Not testable")
ok(R.verdict_rq1(V("for_c5", "for_c5", "for_c5", "not_material", "both_unsafe"), True)["verdict"] == "Yes", "three counted")
ok(R.verdict_rq1(V("for_c5", "for_c5", "for_c5", "for_c5", "for_c5"), True, c5_safe_on_D=False)["verdict"] == "No", "no safe setting on D is No")
ok(not R.seed_check([(P(90), P(100)), (P(100), P(100))]), "equal S in one seed does not keep the sign")
for n_pairs in (1, 3):
    try:
        R.seed_check([(P(90), P(100))] * n_pairs); ok(False, "the seed check takes exactly two pairs")
    except ValueError:
        ok(True, "")
ok(R.seed_check([(P(90, 1), P(100, 1)), (P(90), P(100))]) and not R.seed_check([(P(100, 1), P(90, 1)), (P(90), P(100))]),
   "a seed in which both arms are unsafe is decided on S")
for bad in (lambda: R.seed_check([]), lambda: R.verdict_rq1({"U1": "for_C5"}, True), lambda: R.verdict_rq1({}, True),
            lambda: R.score_fortnight(P(float("nan")), P(5)), lambda: R.verdict_rq2([P(1)] * 3, [P(1)] * 3), lambda: R.rank_rq3({}),
            lambda: R.rank_rq3({"I1": {"U1": P(1)}, "I3": {"U1": P(1), "U2": P(1)}})):
    try:
        bad(); ok(False, "should refuse")
    except ValueError:
        ok(True, "")
ok(R.seed_check([(P(90), P(100)), (P(99), P(100))]) and not R.seed_check([(P(90), P(100)), (P(101), P(100))]), "seed sign")
ok(not R.seed_check([(P(1, 1), P(100)), (P(90), P(100))]) and R.seed_check([(P(500), P(100, 1)), (P(90), P(100))]),
   "seed safety first")

# --- RQ2
ok(R.verdict_rq2([P(10)] * 9, [P(10)] * 9) == "equally robust", "all safe")
ok(R.verdict_rq2([P(10)] * 8 + [P(10, 0)], [P(10)] * 8 + [P(10, 32)]) == "more robust", "fewer volt-minutes")
ok(R.verdict_rq2([P(10, 1)] + [P(10)] * 8, [P(10, 0)] * 8 + [P(10, 32)]) == "not more robust", "worse in one perturbation")
ok(R.verdict_rq2([P(200)] * 3 + [P(10)] * 6, [P(10)] * 8 + [P(10, 32)]) == "not more robust", "services guard")

Q = lambda S, N, VM: {"S": S, "N216": N, "VM216": VM, "L": 216.0}
base = [Q(100, 0, 0.0)] * 8
ok(R.verdict_rq2(base + [Q(100, 5, 9.0)], base + [Q(100, 5, 9.0)]) == "not more robust", "equal volt-minutes is not more robust")
ok(R.verdict_rq2(base + [Q(100, 5, 8.0)], base + [Q(100, 5, 9.0)]) == "more robust", "equal minutes, fewer volt-minutes")
ok(R.verdict_rq2([Q(200, 0, 0.0)] * 2 + [Q(100, 0, 0.0)] * 6 + [Q(100, 0, 0.0)], base + [Q(100, 5, 9.0)]) == "more robust", "dearer in two perturbations is allowed")
ok(R.verdict_rq2([Q(200, 0, 0.0)] * 3 + [Q(100, 0, 0.0)] * 5 + [Q(100, 0, 0.0)], base + [Q(100, 5, 9.0)]) == "not more robust", "dearer in three is not")
ok(R.verdict_rq2([P(10)] * 7, [P(10)] * 7) == "equally robust", "seven perturbations accepted")

# --- RQ3
I = lambda s1, s2, n=0: {"U1": P(s1, n), "U2": P(s2)}
ok(R.rank_rq3({"I1": I(1000, 1000), "I2": I(990, 995), "I3": I(900, 990)})["claim"], "first or tied first, better than tracking once")
ok(not R.rank_rq3({"I1": I(1000, 1000), "I2": I(800, 995), "I3": I(900, 990)})["claim"], "I2 clearly better in U1")
ok(not R.rank_rq3({"I1": I(1000, 1000), "I2": I(990, 995), "I3": I(990, 990)})["claim"], "never better than tracking")
ok(R.rank_rq3({"I1": I(1000, 1000, 5), "I2": I(990, 995), "I3": I(990, 990)}) == {"unsafe": ["I1"], "order": {"U1": ["I2", "I3"], "U2": ["I3", "I2"]}, "claim": True}, "unsafe tracking")
ok(not R.rank_rq3({"I1": I(1000, 1000), "I2": I(990, 995), "I3": I(100, 100, 1)})["claim"], "unsafe corridor")

ok(R.rank_rq3({"I1": I(1052, 1000), "I3": I(1000, 1000)})["claim"] and not R.rank_rq3({"I1": I(1050, 1000), "I3": I(1000, 1000)})["claim"], "better than tracking: smallest effect on the lower S, strict")
ok(not R.rank_rq3({"I1": I(2000, 2000), "I2": I(1000, 1000), "I3": I(1051, 1000)})["claim"] and R.rank_rq3({"I1": I(2000, 2000), "I2": I(1000, 1000), "I3": I(1050, 1000)})["claim"], "tied first: within the smallest effect")

# --- front
rows = [{"S": 50, "N216": 0, "L": 216.2}, {"S": 400, "N216": 0, "L": 217.1}, {"S": 10, "N216": 3, "L": 215.0}]
ok(R.front(rows) == {0.0: 50, 0.5: 400, 1.0: 400, 2.0: None}, "front")
ok(R.front([{"S": 5, "N216": 1, "L": 219.0}, {"S": 70, "N216": 0, "L": 216.5}]) == {0.0: 70, 0.5: 70, 1.0: None, 2.0: None}, "front needs N216 = 0 and L at or above the margin")

# --- run matrix counts equal the proposal (Section 6 block table and Section 10)
M = RUNS.matrix()
for b, n in RUNS.EXPECTED.items():
    ok(sum(1 for r in M if r["block"] == b) == n, "block %s" % b)
# content, written out here independently of the module
key = lambda r: (r["arm"], r["src"], r["pv"], r["window"], r["target"], r["seed"], r["variant"], r["pert"])
S = {key(r) for r in M}
blk = lambda b: [r for r in M if r["block"] == b]
ok({(r["arm"], r["window"], r["target"]) for r in blk("primary") if r["arm"] == "C4"} ==
   {("C4", "U4", t) for t in (218, 220, 224)} | {("C4", u, t) for u in ("U2", "U3", "U5") for t in (218, 220, 222, 224)}, "new C4 primary runs")
ok(all(("C5", 7, 1, u, t, 42, "", "") in S and ("C4R", 7, 1, u, t, 42, "", "") in S for u in F.EVALUATION for t in (218, 220, 222, 224)), "C5 and C4R: four targets in five fortnights")
ok({(r["arm"], r["window"], r["target"], r["variant"]) for r in blk("development")} ==
   {(a, "W", 222, "setting%d" % i) for a in ("C5", "C4R") for i in (1, 2, 3, 4)} | {(a, "D", t, "") for a in ("C5", "C4R") for t in (218, 220, 222, 224)}, "development runs")
ok({(r["arm"], r["seed"], r["window"], r["target"]) for r in blk("seeds")} == {(a, s, "U1", "sel") for a in ("C5", "C4R", "C4") for s in (43, 44)}, "seed runs")
nine = {"ks0.7", "ks1.3", "kp0.3s1", "vn0.5", "vn1", "age2", "age5", "ks0.5", "ks1.5"}
rb = blk("robustness")
ok({r["pert"] for r in rb if r["arm"] == "C5" and r["window"] == "D"} == nine and {r["pert"] for r in rb if r["arm"] == "C4R" and r["window"] == "D"} == nine, "nine perturbations for C5 and C4R on D")
ok({r["pert"] for r in rb if r["arm"] == "C4" and r["window"] == "D"} == {"ks0.5", "ks1.5"} and all(r["target"] == 222 for r in rb if r["window"] == "D"), "C4: two new perturbations; common 222 V target")
ok({(r["arm"], r["pert"]) for r in rb if r["window"] == "U1"} == {(a, p) for a in ("C5", "C4R", "C4") for p in ("age5", "vn1")} and all(r["target"] == "sel" for r in rb if r["window"] == "U1"), "two harshest at selected settings in U1")
# registration Part 1b Sections 8, 11 and 17: I1 is C5's own interface (its runs are the primary runs); gates_toggled
# added; beta = 0 in every evaluation fortnight (gate 1b's response)
ok({(r["window"], r["variant"]) for r in blk("interface")} == {(u, v) for u in ("U1", "U2") for v in ("I2_floors", "I3_width1", "I3_width0", "I3_width2")}, "interface runs")
ok({(r["window"], r["variant"]) for r in blk("mechanism")} == {(u, v) for u in ("U1", "U2") for v in ("planner_alone", "beta0", "alpha001", "h24_notail", "no_reserve", "fc_perfect", "fc_ar1", "gates_toggled")} | {(u, "beta0") for u in ("U3", "U4", "U5")}, "mechanism runs")
ok({(r["arm"], r["src"], r["window"], r["variant"], r["pert"]) for r in blk("gates") if r["phase"] == 2} ==
   {("C5", 7, "G7B", "gate7b_switch_on", ""), ("C4", 7, "G7B", "gate7b_reference", ""), ("C5", 7, "W", "setting1_repeat", ""),
    ("C5", 7, "SMOKE", "smoke", ""), ("C5", 25, "SMOKE", "smoke", ""), ("C4R", 7, "SMOKE", "smoke", "")}
   | {("C5", 7, "SMOKE", v, "") for v in ("planner_alone", "I2_floors", "I3_width1", "h24_notail", "fc_perfect", "env_flexible")}
   | {("C5", 7, "SMOKE", "smoke", p) for p in ("ks0.7", "age5", "vn1")}
   | {("C5NV", 7, "SMOKE", "smoke", ""), ("C4E", 7, "SMOKE", "env_flexible", ""), ("C5", 25, "SMOKE", "env_export", "")}
   and sum(1 for r in blk("gates") if r["phase"] == 2) == 18, "phase 2 gate runs (Part 1b Section 14: 2 + 15 + 1)")
ok({(r["arm"], r["src"], r["pv"], r["window"], r["target"]) for r in blk("source_pv")} ==
   {("C5", 9, 1, "D", 220), ("C5", 9, 1, "D", 222), ("C4R", 9, 1, "D", 220), ("C4R", 9, 1, "D", 222), ("C4", 9, 1, "D", 220),
    ("C5", 25, 9, "D", 222), ("C5", 25, 9, "U1", 222), ("C4R", 25, 9, "D", 222), ("C4R", 25, 9, "U1", 222)}, "stiffer source and PV runs; no 11 MVA")
ok({(r["arm"], r["window"], r["target"]) for r in blk("c5nv")} == {("C5NV", "D", t) for t in (218, 220, 222, 224)} | {("C5NV", u, "sel") for u in F.EVALUATION}, "C5-NV runs")
ok({(r["arm"], r["src"], r["variant"]) for r in blk("envelope")} == {(a, 7, v) for a in ("C5", "C5NV", "C4E") for v in ("env_flexible", "env_tight")} | {("C5", 25, "env_export"), ("C4E", 25, "env_export")}, "envelope runs")
ok(all(r["src"] == 7 and r["pv"] == 1 for r in M if r["block"] not in ("source_pv", "envelope", "gates")), "everything else at 7 MVA, PV x1")
# re-plans by Section 10 row (numbers typed from the proposal's table; gates and mechanism as in Part 1b Section 17)
rp = lambda sel: sum(RUNS.replans(r) for r in M if sel(r))
ok(rp(lambda r: r["block"] == "gates") == 96 + 768 + 13 * 192 and rp(lambda r: r["block"] == "development") == 8832, "re-plans: gates 3,360; development 8,832")
ok(rp(lambda r: r["block"] == "mechanism") == 19 * 1440, "re-plans: mechanism 27,360")
ok(rp(lambda r: r["block"] == "primary") == 28800 and rp(lambda r: r["block"] == "c5nv") == 12960 and rp(lambda r: r["block"] == "robustness") == 15840, "re-plans: primary, C5-NV, robustness")
ok(rp(lambda r: True) == 117312 - 1920 + 3360 - 20160 + 27360, "125,952 re-plans in the core (Part 1b)")
ok(len(RUNS.reused()) == 17, "seventeen reused Chapter 5 runs listed")
ok(len(M) == 178 and len({r["name"] for r in M}) == 178, "178 core runs with unique names")
ok(sum(1 for r in M if r["phase"] == 1) == 69 and sum(1 for r in M if r["phase"] == 2) == 109, "phase split (Part 1b: 109 in phase 2)")
print("test_ch6_scoring: %d checks passed" % n_ok)
