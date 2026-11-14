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
for a in F.ALL.values():
    for b in F.ALL.values():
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
ok(R.select_setting([{"setting": "a", "S": 5, "N216": 2}, {"setting": "b", "S": 9, "N216": 0}, {"setting": "c", "S": 8, "N216": 0}]) == "c", "setting")

# --- fortnight scoring
P = lambda S, N=0: {"S": S, "N216": N, "VM216": float(N), "L": 216.5}
ok(R.score_fortnight(P(10, 1), P(9999)) == "against_c5", "unsafe C5 loses whatever its S")
ok(R.score_fortnight(P(9999), P(10, 2)) == "for_c5", "unsafe comparator")
ok(R.score_fortnight(P(1, 1), P(1, 1)) == "both_unsafe", "both unsafe")
ok(R.score_fortnight(P(0), P(99.9)) == "not_material", "below the floor")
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
ok(R.seed_check([(P(90), P(100)), (P(99), P(100))]) and not R.seed_check([(P(90), P(100)), (P(101), P(100))]), "seed sign")
ok(not R.seed_check([(P(1, 1), P(100))]) and R.seed_check([(P(500), P(100, 1))]), "seed safety first")

# --- RQ2
ok(R.verdict_rq2([P(10)] * 9, [P(10)] * 9) == "equally robust", "all safe")
ok(R.verdict_rq2([P(10)] * 8 + [P(10, 0)], [P(10)] * 8 + [P(10, 32)]) == "more robust", "fewer volt-minutes")
ok(R.verdict_rq2([P(10, 1)] + [P(10)] * 8, [P(10, 0)] * 8 + [P(10, 32)]) == "not more robust", "worse in one perturbation")
ok(R.verdict_rq2([P(200)] * 3 + [P(10)] * 6, [P(10)] * 8 + [P(10, 32)]) == "not more robust", "services guard")

# --- RQ3
I = lambda s1, s2, n=0: {"U1": P(s1, n), "U2": P(s2)}
ok(R.rank_rq3({"I1": I(1000, 1000), "I2": I(990, 995), "I3": I(900, 990)})["claim"], "first or tied first, better than tracking once")
ok(not R.rank_rq3({"I1": I(1000, 1000), "I2": I(800, 995), "I3": I(900, 990)})["claim"], "I2 clearly better in U1")
ok(not R.rank_rq3({"I1": I(1000, 1000), "I2": I(990, 995), "I3": I(990, 990)})["claim"], "never better than tracking")
ok(R.rank_rq3({"I1": I(1000, 1000, 5), "I2": I(990, 995), "I3": I(990, 990)}) == {"unsafe": ["I1"], "order": {"U1": ["I2", "I3"], "U2": ["I3", "I2"]}, "claim": True}, "unsafe tracking")
ok(not R.rank_rq3({"I1": I(1000, 1000), "I2": I(990, 995), "I3": I(100, 100, 1)})["claim"], "unsafe corridor")

# --- front
rows = [{"S": 50, "N216": 0, "L": 216.2}, {"S": 400, "N216": 0, "L": 217.1}, {"S": 10, "N216": 3, "L": 215.0}]
ok(R.front(rows) == {0.0: 50, 0.5: 400, 1.0: 400, 2.0: None}, "front")

# --- run matrix counts equal the proposal (Section 6 block table and Section 10)
M = RUNS.matrix()
for b, n in RUNS.EXPECTED.items():
    ok(sum(1 for r in M if r["block"] == b) == n, "block %s" % b)
ok(len(M) == 160 and len({r["name"] for r in M}) == 160, "160 core runs with unique names")
ok(sum(1 for r in M if r["phase"] == 1) == 69 and sum(1 for r in M if r["phase"] == 2) == 91, "phase split")
print("test_ch6_scoring: %d checks passed" % n_ok)
