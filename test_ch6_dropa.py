"""Tests of drop A: the C4R schedule, the Chapter 6 windows in the Chapter 5 driver, the run definitions,
the driver's wiring, the campaign runner, the selection script and the gate comparison.

The tests of the C4R schedule use the battery class of g2b_engine.py itself. The engine is read, not
imported: its battery class, tariff function and constants are taken from the source text, so the test
runs without the network or the building twins. The engine is looked for in the folder above this one
(the PC layout), then in CH6_ENGINE. Without it those tests are reported as SKIPPED.
"""
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ch6_c4r
import ch6_runs
from ch6_fortnights import ALL

N = [0]
ENGINE_SHA = "698c6d741e7841053724d708adde705246d0af5619d558c7dc6bcd161104fb8b"


def ok(cond, what):
    N[0] += 1
    if not cond:
        raise AssertionError(what)


def engine_path():
    for p in (os.path.join(os.path.dirname(HERE), "g2b_engine.py"), os.environ.get("CH6_ENGINE", ""),
              "/mnt/user-data/uploads/Downloads/g2b_engine.py"):
        if p and os.path.isfile(p) and hashlib.sha256(open(p, "rb").read()).hexdigest() == ENGINE_SHA:
            return p
    return None


from ch6_engine_read import engine_namespace          # noqa: E402


def _mk(cosim, cfg):
    return cosim.BESSController(cfg["name"], cfg["bus"], cfg["kw_rated"], cfg["kwh_rated"],
                                soc_init_pct=cfg["soc_init_pct"], soc_min_pct=cfg["soc_min_pct"],
                                soc_max_pct=cfg["soc_max_pct"], eta=cfg["eta"], has_pv=cfg["has_pv"])


def engine_equivalence(cosim, minutes=3 * 7 * 1440, seed=7):
    """With its three rules off, the C4R step must equal the engine's tou_step exactly, for every battery,
    under random load, PV surplus and corrector overrides. Returns the number of steps compared.
    Works on the imported engine (run_ch6.py --check) and on engine_namespace()."""
    orig = cosim.BESSController.__dict__["tou_step"]
    off = ch6_c4r.make_step(cosim, ch6_c4r.C4RParams(floor_kwh={}, ceiling_pct=1e9, spread=False))
    n = 0
    for cfg in cosim.BESS_CONFIGS:
        rng = random.Random(seed)
        a, b = _mk(cosim, cfg), _mk(cosim, cfg)
        net, camp = 0.0, 0.0
        for minute in range(minutes):
            if minute % 30 == 0:
                net = rng.uniform(-1.5, 1.5) * cfg["kw_rated"]
                camp = rng.choice((0.0, 0.0, rng.uniform(0.0, 400.0)))
            for x in (a, b):
                x.local_net_kw, x.campus_excess_kw = net, camp
            orig(a, minute, 1.0)
            off(b, minute, 1.0)
            if rng.random() < 0.05:                       # a corrector override, the same for both
                kw = rng.uniform(0.0, cfg["kw_rated"])
                if rng.random() < 0.5:
                    a.set_voltage_discharge(kw); b.set_voltage_discharge(kw)
                else:
                    a.set_voltage_charge(kw); b.set_voltage_charge(kw)
            a.update_soc(1.0); b.update_soc(1.0)
            if not (a.cmd_kw == b.cmd_kw and a.soc_pct == b.soc_pct and a.mode == b.mode
                    and a._prev_cmd == b._prev_cmd and a._net_f == b._net_f):
                raise AssertionError("C4R step with rules off differs from tou_step: %s minute %d" % (cfg["name"], minute))
            n += 1
    return n


def _drive(cosim, step, cfg, soc0, start_min, minutes, net=0.0, camp=0.0, override=None):
    b = _mk(cosim, cfg)
    b.soc_pct = soc0
    trace = []
    for minute in range(start_min, start_min + minutes):
        b.local_net_kw, b.campus_excess_kw = net, camp
        step(b, minute, 1.0)
        if override:
            override(b, minute)
        trace.append((minute, b.cmd_kw, b.soc_pct))
        b.update_soc(1.0)
    return b, trace


def test_c4r(cosim):
    ok(engine_equivalence(cosim, minutes=7 * 1440) == 7 * 7 * 1440, "equivalence steps")
    cfgs = {c["name"]: c for c in cosim.BESS_CONFIGS}
    central, sbrc = cfgs["BESS_Central"], cfgs["BESS_SBRC"]
    tou = cosim.BESSController.__dict__["tou_step"]
    mon22 = 1 * 1440 + 22 * 60                              # Mon 2 Jan 22:00
    # SPREAD: top-up from 30 % finishes by 07:00 at a small steady power; the TOU schedule runs at rated
    P = ch6_c4r.C4RParams(floor_kwh={}, ceiling_pct=1e9, spread=True)
    b, tr = _drive(cosim, ch6_c4r.make_step(cosim, P), central, 30.0, mon22, 9 * 60)
    b0, tr0 = _drive(cosim, tou, central, 30.0, mon22, 9 * 60)
    need = (50.0 - 30.0) / 100 * central["kwh_rated"] / central["eta"]
    ok(abs(min(c for _, c, _ in tr) + need / 9.0) < 0.15, "spread power is energy over hours left")
    ok(min(c for _, c, _ in tr0) == -central["kw_rated"], "TOU charges at rated")
    ok(49.4 <= b.soc_pct <= 50.0 and 49.4 <= b0.soc_pct <= 50.4, "both reach the top-up level by 07:00")
    ok(max(abs(tr[i + 1][1] - tr[i][1]) for i in range(60, len(tr) - 60)) < 0.5, "spread power is steady")
    ok(ch6_c4r.hours_to_topup_end(mon22) == 9.0 and ch6_c4r.hours_to_topup_end(7 * 60) == 24.0
       and abs(ch6_c4r.hours_to_topup_end(6 * 60 + 59) - 1 / 60) < 1e-12, "hours to 07:00")
    # a late start cannot exceed rated
    b, tr = _drive(cosim, ch6_c4r.make_step(cosim, P), central, 12.0, 2 * 1440 + 6 * 60 + 30, 30)
    ok(min(c for _, c, _ in tr) == -central["kw_rated"], "spread is capped at rated")
    # FLOOR: scheduled peak discharge stops at the floor; the corrector can still discharge below it
    F = 100.0
    Pf = ch6_c4r.C4RParams(floor_kwh={"BESS_Central": F}, ceiling_pct=1e9, spread=True)
    fs = ch6_c4r.floor_soc_pct(_mk(cosim, central), F)
    ok(abs(fs - (10.5 + 100 * F / (455.0 * 0.95))) < 1e-9, "floor state of charge")
    tue9 = 2 * 1440 + 9 * 60
    b, tr = _drive(cosim, ch6_c4r.make_step(cosim, Pf), central, 60.0, tue9, 8 * 60, net=200.0)
    b0, _ = _drive(cosim, tou, central, 60.0, tue9, 8 * 60, net=200.0)
    ok(fs - 1.5 <= b.soc_pct <= fs and b0.soc_pct < 16.0, "floor holds the schedule (less its ramp-down); TOU runs to the rail")
    ok(tr[-1][1] == 0.0, "no scheduled discharge at the floor")
    b, tr = _drive(cosim, ch6_c4r.make_step(cosim, Pf), central, fs - 1.0, tue9, 60, net=200.0,
                   override=lambda x, m: x.set_voltage_discharge(50.0))
    ok(all(c == 50.0 for _, c, _ in tr) and b.soc_pct < fs - 2.0, "corrector discharge is not bound by the floor")
    # the top-up level covers a floor above 50 %
    Pb = ch6_c4r.C4RParams(floor_kwh={"BESS_Central": 200.0}, ceiling_pct=1e9, spread=False)
    fs2 = ch6_c4r.floor_soc_pct(_mk(cosim, central), 200.0)
    b, _ = _drive(cosim, ch6_c4r.make_step(cosim, Pb), central, 30.0, mon22, 9 * 60)
    ok(fs2 > 50.0 and fs2 - 0.01 <= b.soc_pct <= fs2 + 1.0, "top-up reaches the floor level")
    ok(ch6_c4r.floor_soc_pct(_mk(cosim, central), 1e6) == 95.0 - 5.5 and
       ch6_c4r.floor_soc_pct(_mk(cosim, central), 0.0) is None, "floor limits")
    # optional parameters: a floor as a state of charge and a higher top-up level
    Po = ch6_c4r.C4RParams(floor_kwh={}, ceiling_pct=1e9, spread=True, floor_soc=40.0, topup_pct=90.0)
    b, tr = _drive(cosim, ch6_c4r.make_step(cosim, Po), central, 30.0, mon22, 9 * 60)
    ok(89.4 <= b.soc_pct <= 90.0 and min(c for _, c, _ in tr) > -40.0, "top-up to 90 % spread over the night")
    b, tr = _drive(cosim, ch6_c4r.make_step(cosim, Po), central, 60.0, tue9, 8 * 60, net=200.0)
    ok(38.5 <= b.soc_pct <= 40.0, "floor given as a state of charge")
    st2 = json.loads(json.dumps(ch6_c4r.load_settings()))
    st2["candidates"]["1"] = {"floor_soc": 40.0, "topup_pct": 90.0, "ceiling_pct": 90.0}
    p2 = ch6_c4r.params_for("src7_pv1", 1, st2)
    ok(p2.floor_soc == 40.0 and p2.topup_pct == 90.0 and all(v == 0.0 for v in p2.floor_kwh.values()), "optional candidate")
    for bad in ({"floor_soc": 40.0, "floor_mult": 1.0, "ceiling_pct": 90.0}, {"ceiling_pct": 90.0},
                {"floor_soc": 99.0, "ceiling_pct": 90.0}, {"floor_mult": 1.0, "topup_pct": 5.0, "ceiling_pct": 90.0},
                {"floor_soc": 50.0, "topup_pct": 95.0, "ceiling_pct": 95.0},
                {"floor_soc": 46.0, "ceiling_pct": 90.0}, {"floor_soc": 76.0, "topup_pct": 90.0, "ceiling_pct": 80.0},
                {"floor_soc": 86.0, "topup_pct": 90.0, "ceiling_pct": 95.0}):
        st2["candidates"]["1"] = bad
        try:
            ch6_c4r.params_for("src7_pv1", 1, st2)
            ok(False, "bad candidate must be refused")
        except ValueError:
            ok(True, "")
    # CEILING: PV-bus battery at 85 % with local surplus does not charge before 13:00 above 80 %, does after
    Pc = ch6_c4r.C4RParams(floor_kwh={}, ceiling_pct=80.0, spread=True)
    stepc = ch6_c4r.make_step(cosim, Pc)
    b, tr = _drive(cosim, stepc, sbrc, 85.0, 2 * 1440 + 10 * 60, 120, net=-150.0)
    ok(all(c == 0.0 for _, c, _ in tr), "ceiling blocks morning charging")
    b, tr = _drive(cosim, stepc, sbrc, 85.0, 2 * 1440 + 13 * 60, 60, net=-150.0)
    ok(min(c for _, c, _ in tr) < -100.0, "charging resumes at 13:00")
    b, tr = _drive(cosim, stepc, sbrc, 70.0, 2 * 1440 + 10 * 60, 400, net=-150.0)
    ok(any(c < -100 for _, c, _ in tr[:30]) and 80.0 <= [s for m, _, s in tr if m % 1440 == 12 * 60 + 59][0] < 80.6,
       "charging below the ceiling stops at it")
    b, tr = _drive(cosim, stepc, central, 85.0, 6 * 1440 + 10 * 60, 60, camp=300.0)     # Saturday, no PV at bus
    ok(min(c for _, c, _ in tr) == -central["kw_rated"], "ceiling does not apply to a battery without PV")
    # settings file and install
    st = ch6_c4r.load_settings()
    ok(set(st["candidates"]) == {"1", "2", "3", "4"} and set(st["f0"]) == {"src7_pv1", "src9_pv1", "src25_pv9"},
       "settings cells and candidates")
    ok([(st["candidates"][k]["topup_pct"], st["candidates"][k]["floor_soc"], st["candidates"][k]["ceiling_pct"])
        for k in ("1", "2", "3", "4")] == [(90.0, 25.0, 90.0), (90.0, 50.0, 90.0), (90.0, 75.0, 90.0), (70.0, 50.0, 90.0)],
       "the four registered candidates, in their registered order")
    for cell in st["f0"]:
        for k in ("1", "2", "3", "4"):
            q = ch6_c4r.params_for(cell, k, st)
            ok(q.floor_soc == st["candidates"][k]["floor_soc"] and q.topup_pct == st["candidates"][k]["topup_pct"]
               and q.spread and all(v == 0.0 for v in q.floor_kwh.values()) and set(q.floor_kwh) == set(cfgs),
               "candidate %s in %s" % (k, cell))
    stm = json.loads(json.dumps(st)); stm["candidates"]["3"] = {"floor_mult": 1.25, "ceiling_pct": 80.0}
    p = ch6_c4r.params_for("src7_pv1", 3, stm)
    ok(set(p.floor_kwh) == set(cfgs) and p.ceiling_pct == 80.0 and p.spread, "params names")
    ok(abs(p.floor_kwh["BESS_SBRC"] - 1.25 * st["f0"]["src7_pv1"]["f0_kwh"]["sbrc"]) < 1e-12, "floor = multiplier x F0")
    # the four registered candidates in closed loop, every battery, 14 days from Mon 2 Jan:
    # a local deficit through the working day, and a corrector that draws 40 % of rated from 09:00 to 15:00 on weekdays
    for k in ("1", "2", "3", "4"):
        q = ch6_c4r.params_for("src7_pv1", k, st)
        step = ch6_c4r.make_step(cosim, q)
        for cfg in cosim.BESS_CONFIGS:
            for with_corrector in (False, True):
                b = _mk(cosim, cfg)
                flips, prev_sign, low, at7, at22 = 0, 0, 100.0, [], []
                for minute in range(1440, 15 * 1440):
                    hod, dow = (minute % 1440) / 60.0, (minute // 1440) % 7          # day 1 = Monday -> dow 1
                    weekday = dow in (1, 2, 3, 4, 5)
                    b.local_net_kw = 0.8 * cfg["kw_rated"] if (weekday and 7 <= hod < 22) else 0.0
                    b.campus_excess_kw = 0.0
                    step(b, minute, 1.0)
                    if with_corrector and weekday and 9 <= hod < 15 and b.soc_pct > cfg["soc_min_pct"] + 1.0:
                        b.set_voltage_discharge(0.4 * cfg["kw_rated"])
                    sign = (b.cmd_kw > 1e-9) - (b.cmd_kw < -1e-9)
                    if sign and prev_sign and sign != prev_sign:
                        flips += 1
                    prev_sign = sign or prev_sign
                    if minute % 1440 == 7 * 60 and minute > 2 * 1440:
                        at7.append(b.soc_pct)
                    if minute % 1440 == 22 * 60 - 1 and weekday:
                        at22.append(b.soc_pct)
                    b.update_soc(1.0)
                    if minute > 2 * 1440:                             # after the first night's top-up
                        low = min(low, b.soc_pct)
                tag = "candidate %s, %s%s" % (k, cfg["name"], ", corrector" if with_corrector else "")
                ok(min(at7) >= q.topup_pct - 1.0 and max(at7) <= q.topup_pct + 0.5, "full by 07:00 every day: " + tag)
                ok(flips <= 2 * 14, "no chatter (at most one charge and one discharge spell a day): " + tag)
                if not with_corrector:
                    ok(q.floor_soc - 2.5 <= min(at22) and low >= q.floor_soc - 2.5,
                       "the schedule alone stays within 2.5 points of the reserve (its last step and ramp-down): " + tag)
                else:
                    ok(low < q.floor_soc - 3.0 or q.floor_soc <= 25.0, "the corrector uses the reserve: " + tag)
                    ok(low >= cfg["soc_min_pct"], "never under the rail: " + tag)
    saved = cosim.BESSController.tou_step
    try:
        rec = ch6_c4r.install(cosim, p)
        ok(rec["installed"] and cosim.BESSController.tou_step is not saved, "install replaces the schedule")
        try:
            ch6_c4r.install(cosim, ch6_c4r.C4RParams(floor_kwh={"BESS_SBRC": 1.0}, ceiling_pct=80.0))
            ok(False, "install must refuse missing batteries")
        except ValueError:
            ok(True, "")
    finally:
        cosim.BESSController.tou_step = saved


def test_f0():
    import numpy as np
    import pandas as pd
    import ch6_f0
    mins = np.arange(1440, 1440 + 3 * 1440)
    d = {"minute": mins}
    for u in ch6_f0.UNITS:
        d["final_bess_%s_actual_kw" % u] = np.zeros(len(mins))
        d["bess_%s_bg_kw" % u] = np.zeros(len(mins))
    df = pd.DataFrame(d)
    hod = (mins % 1440) / 60.0
    day = mins // 1440
    eve = (hod >= 16) & (hod < 22)
    df.loc[eve & (day == 1), "final_bess_sbrc_actual_kw"] = 60.0               # 360 kWh beyond a zero schedule
    df.loc[eve & (day == 2), "final_bess_sbrc_actual_kw"] = 60.0
    df.loc[eve & (day == 2), "bess_sbrc_bg_kw"] = 20.0                         # 240 kWh beyond
    df.loc[eve & (day == 3), "final_bess_sbrc_actual_kw"] = 0.0
    df.loc[eve & (day == 3), "bess_sbrc_bg_kw"] = -50.0                        # charging less is not delivery
    df.loc[(hod < 16) & (day == 1), "final_bess_aiim_actual_kw"] = 99.0        # outside the hours
    x = ch6_f0.daily_extra_kwh(df, 1440, 1440 + 3 * 1440)
    ok(np.allclose(x["sbrc"], [360.0, 240.0, 0.0]) and x["aiim"].sum() == 0.0, "daily extra energy")
    ok(ch6_f0.f0(df, 1440, 1440 + 3 * 1440)["sbrc"] == 360.0, "90th percentile is an observed day")
    try:
        ch6_f0.daily_extra_kwh(df.iloc[:-1], 1440, 1440 + 3 * 1440)
        ok(False, "incomplete window must be refused")
    except ValueError:
        ok(True, "")


def test_runs():
    R = ch6_runs.matrix()
    p1 = ch6_runs.phase1()
    ok(len(R) == 178 and len(p1) == 69, "matrix 178 (registration Part 1b), phase 1 69")
    st = [ch6_runs.stage(r) for r in p1]
    ok([st.count(s) for s in ("gates", "c4r_W", "c4r_D", "sealed")] == [2, 4, 4, 59], "stage counts")
    ok(st == sorted(st, key=("gates", "c4r_W", "c4r_D", "sealed").index), "stages in order")
    ok(all(r["arm"] in ("C4", "C4R") for r in p1) and
       all(ch6_runs.stage(r) is None for r in R if r["phase"] == 2), "drop A arms only")
    by = ch6_runs.by_name()
    g7 = by["CH6R1_C4_pv1_src7_D_uv222_gate7a_carryover"]
    ok(ch6_runs.ch5_args(g7, 222) == ["--controller", "C4", "--source", "7", "--pv-scale", "1", "--weeks", "2",
                                      "--period", "D"], "gate 7a arguments are the R17 run's plus the period")
    g8 = by["CH6R1_C4_pv1_src7_D_uv222_gate8_passthrough_age5"]
    ok(ch6_runs.ch5_args(g8, 222)[-2:] == ["--v-age-min", "5"], "gate 8 arguments")
    w = by["CH6R1_C4R_pv1_src7_W_uv222_setting2"]
    ok(ch6_runs.ch5_args(w, 222)[6:10] == ["--weeks", "1", "--period", "W"], "W is one week")
    s = [r for r in p1 if r["block"] == "seeds" and r["arm"] == "C4" and r["seed"] == 44][0]
    ok(ch6_runs.ch5_args(s, 220)[-4:] == ["--uv-target", "220", "--ev-seed", "44"] and
       ch6_runs.file_tag(s, 220) == "CH6R1_C4_pv1_src7_U1_uv220_evs44", "selected target enters arguments and name")
    ok(ch6_runs._PERT_ARGS == {
        "ks0.5": ["--k-scale", "0.5"], "ks0.7": ["--k-scale", "0.7"], "ks1.3": ["--k-scale", "1.3"],
        "ks1.5": ["--k-scale", "1.5"], "kp0.3s1": ["--k-perturb", "0.3", "--k-seed", "1"],
        "vn0.5": ["--v-noise-sd", "0.5"], "vn1": ["--v-noise-sd", "1"],
        "age2": ["--v-age-min", "2"], "age5": ["--v-age-min", "5"]}, "perturbation arguments")
    for r in p1:
        if r["pert"]:
            ok(ch6_runs.ch5_args(r, 222)[-len(ch6_runs._PERT_ARGS[r["pert"]]):] == ch6_runs._PERT_ARGS[r["pert"]],
               "perturbation arguments of " + r["name"])
    ok(set(ch6_runs._PERT_ARGS) == set(ch6_runs.PERT), "every perturbation has arguments")
    for t4 in ch6_runs.TARGETS:
        for t4r in ch6_runs.TARGETS:
            tags = [ch6_runs.file_tag(r, {"C4": t4, "C4R": t4r}[r["arm"]] if r["target"] == "sel" else r["target"])
                    for r in p1]
            ok(len(set(tags)) == 69, "file names are unique for selected targets %d, %d" % (t4, t4r))
    rn = ch6_runs.reused_names()
    ok(len(rn) == 17 == len(ch6_runs.reused()), "17 reused runs")
    ok(rn["C4_D_uv222"][0] == "CH5R17_C4_pv1_src7_w2" and rn["C4_U1_uv220"] == ("CH5R17_C4_pv1_src7_w2_feb_uv220",)
       and rn["C4_D_uv222_age5"] == ("CH5R17_C4_pv1_src7_w2_age5",) and "CH5R16_C4_pv1_src7_w2_jun" in rn["C4_U4_uv222"],
       "reused names follow the Chapter 5 grammar")
    # registration Part 1b: planner runs are made with C4 below C5, so the planner arms take C4's driver arguments
    ok(ch6_runs.ch5_args(by["CH6R1_C5_pv1_src7_D_uv222"], 222) ==
       ["--controller", "C4", "--source", "7", "--pv-scale", "1", "--weeks", "2", "--period", "D"],
       "C5 runs C4 below it with C4's driver arguments")
    rm = ch6_runs.matrix()
    ofo = [r for r in rm if r["arm"] not in ch6_runs.DROP_A_ARMS + ch6_runs.PLANNER_RUN_ARMS]
    ok(sorted(r["arm"] for r in ofo) == ["C5_OFO", "OFO"], "only drop B2's feedback-optimisation arms are outside this build")
    for r in ofo:
        try:
            ch6_runs.ch5_args(r, 222)
            ok(False, "%s is not an arm this build makes" % r["arm"])
        except ValueError:
            ok(True, "")


def test_vendored_and_periods():
    import run_ch6
    man = json.load(open(os.path.join(run_ch6.R18, "ch5_manifest.json"), encoding="utf-8"))
    ok(man["release"] == "CH5-R18" and len(man["code"]) == 90, "CH5-R18 manifest")
    for f, h in man["code"].items():
        ok(hashlib.sha256(open(os.path.join(run_ch6.R18, f), "rb").read()).hexdigest() == h, "vendored " + f)
    ok(man["inputs"]["g2b_engine.py"]["sha256"] == ENGINE_SHA, "engine hash")
    P = run_ch6.periods()
    ok(P["D"] == (1, "Mon 2 Jan 2023", "_D", 15) and P["W"][0] == 15 and P["W"][3] == 22, "D and W")
    ok([P[k][0] for k in ("U1", "U2", "U3", "U4", "U5")] == [22, 50, 106, 169, 225] and
       [P[k][3] for k in ("U1", "U2", "U3", "U4", "U5")] == [36, 64, 120, 183, 239], "evaluation windows")
    tmp = tempfile.mkdtemp()
    old_root = run_ch6.INPUT_ROOT
    try:
        run_ch6.INPUT_ROOT = tmp
        ch5_guard, run_ch5 = run_ch6.load_ch5()
        for a_, b_ in (("D", "jan"), ("U1", "feb"), ("U4", "jun")):
            ok(run_ch5.PERIODS[a_][0] == run_ch5.PERIODS[b_][0] and run_ch5.PERIODS[a_][3] == run_ch5.PERIODS[b_][3]
               and run_ch5.window(2, False, a_)[:3] == run_ch5.window(2, False, b_)[:3], "%s equals %s" % (a_, b_))
        for k in ("D", "U1", "U2", "U3", "U4", "U5"):
            days, stop, log_from, _ = run_ch5.window(2, False, k)
            ok((log_from, stop, days) == (ALL[k]["start_min"], ALL[k]["end_min"], ALL[k]["sim_days"]), "window " + k)
            ok(run_ch5.fmu_declared_days(k) == ALL[k]["end_min"] // 1440, "declared stop " + k)
        days, stop, log_from, _ = run_ch5.window(1, False, "W")
        ok((log_from, stop) == (21600, 31680), "window W")
        m = ch5_guard.load_manifest()
        p, why = ch5_guard.find_input("g2b_engine.py", m)
        ok(p is None and "not found" in why and tmp in why, "inputs are looked up above the release")
        open(os.path.join(tmp, "g2b_engine.py"), "w").write("x = 1\n")
        p, why = ch5_guard.find_input("g2b_engine.py", m)
        ok(p is None and "expected 698c6d741e78" in why, "a different engine is refused")
        os.makedirs(os.path.join(tmp, "OpenDSS_CSV_Exports"))
        open(os.path.join(tmp, "OpenDSS_CSV_Exports", "Innovation Campus.dss"), "w").write("x")
        p, why = ch5_guard.find_input("Innovation Campus.dss", m)
        ok(p is None and "expected" in why, "the network file is looked up in OpenDSS_CSV_Exports and checked")
        ok(ch5_guard.find_input("nothing.txt", m)[0] is None, "unregistered input")
    finally:
        run_ch6.INPUT_ROOT = old_root
        shutil.rmtree(tmp)


FAKE_ENGINE = '''
import os
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "OpenDSS_CSV_Exports", "results")
OFFPEAK_SOC_TARGET = 50.0
BESS_CONFIGS = [{"name": n} for n in ("BESS_SBRC", "BESS_MikeCodd", "BESS_SciSpace", "BESS_iAccel", "BESS_AIIM",
                                      "BESS_Central", "BESS_Ent1")]
def is_tou_peak(m):
    return False
class BESSController:
    def tou_step(self, minute, dt_min=1.0):
        pass
def print_summary(df, title):
    pass
'''


def meta_of(out, tag):
    with open(os.path.join(out, tag + "_meta.json")) as f:
        return json.load(f)


def test_driver_wiring():
    """run_ch6.main with the Chapter 5 driver's main replaced by a stand-in that records what it was given."""
    import ch6_guard
    import run_ch6
    tmp = tempfile.mkdtemp()
    out = os.path.join(tmp, "OpenDSS_CSV_Exports", "results")
    os.makedirs(out)
    open(os.path.join(tmp, "g2b_engine.py"), "w").write(FAKE_ENGINE)
    fake_sha = hashlib.sha256(open(os.path.join(tmp, "g2b_engine.py"), "rb").read()).hexdigest()
    saved = (run_ch6.INPUT_ROOT, ch6_guard.verify, ch6_guard.sha256, list(sys.argv))
    ch5_guard, run_ch5 = run_ch6.load_ch5()
    saved5 = (ch5_guard.load_manifest, run_ch5.main, run_ch5.load_module, run_ch5.run_tag)
    real_manifest = ch5_guard.load_manifest()
    seen = {}

    def fake_manifest():
        m = json.loads(json.dumps(real_manifest))
        m["inputs"]["g2b_engine.py"]["sha256"] = fake_sha
        return m

    def fake_main():
        seen["argv"] = list(sys.argv)
        seen["tag"] = run_ch5.run_tag("CH5-R18", "C4", 1, "7", 2, False)
        cosim = run_ch5.load_module("g2b_engine", ch5_guard.input_path("g2b_engine.py", fake_manifest()))
        seen["step"] = cosim.BESSController.tou_step
        seen["summary"] = getattr(cosim, "print_summary", None)
        mp = os.path.join(cosim.OUTPUT_DIR, seen["tag"] + "_meta.json")
        if os.path.exists(mp) and "--overwrite" not in sys.argv:
            return 2                                      # as the Chapter 5 driver: results already exist
        import datetime
        with open(mp, "w") as f:
            json.dump({"run": seen["tag"], "status": "complete", "release": "CH5-R18",
                       "started": datetime.datetime.now().isoformat(timespec="seconds"),
                       "twin_check": {"fmu_dead": {"a": False}, "frozen_from": None}}, f)
        open(os.path.join(cosim.OUTPUT_DIR, seen["tag"] + "_results.csv"), "w").write("minute\n")
        return 0

    def run(name, extra=()):
        seen.clear()
        sys.modules.pop("g2b_engine", None)
        run_ch5.load_module, run_ch5.run_tag = saved5[2], saved5[3]
        sys.argv = ["run_ch6.py", "--run", name] + list(extra)
        try:
            return run_ch6.main()
        except SystemExit as e:
            return e.code

    try:
        run_ch6.INPUT_ROOT = tmp
        ch6_guard.verify = lambda *a, **k: {"version": "TEST", "git_commit": "0" * 40}
        ch6_guard.sha256 = lambda p: "m" * 64 if p.endswith("ch6_manifest.json") else saved[2](p)
        ch5_guard.load_manifest = fake_manifest
        run_ch5.main = fake_main
        # C4 gate run
        name = "CH6R1_C4_pv1_src7_D_uv222_gate7a_carryover"
        ok(run(name) == 0, "C4 run returns 0")
        ok(seen["tag"] == name and seen["argv"][1:] == ["--controller", "C4", "--source", "7", "--pv-scale", "1",
                                                        "--weeks", "2", "--period", "D"], "C4 tag and arguments")
        ok(seen["step"].__name__ == "tou_step" and seen["summary"].__name__ == "print_summary",
           "C4 keeps the engine's schedule; an open run keeps its summary")
        ok(meta_of(out, name)["ch6"]["attempt"] == 1, "first attempt recorded")
        ok(run(name) == 2 and not seen, "a run that has files is not made again under the same name")
        ok(run(name, ["--overwrite"]) == 2 and not seen, "overwriting is not offered")
        # attempts, on a sealed run
        import ch6_state
        u3 = "CH6R1_C4_pv1_src7_U3_uv218"
        ok(run(u3, ["--attempt", "2"]) == 2 and not seen, "no second attempt without a first")
        ok(run(u3) == 0 and callable(seen["summary"]) and seen["summary"].__name__ == "<lambda>", "a sealed run prints no summary")
        ok(run(u3, ["--attempt", "2"]) == 2 and not seen, "no second attempt after a complete first")
        m_ = meta_of(out, u3); m_["status"] = "INVALID: building twin failed"
        json.dump(m_, open(os.path.join(out, u3 + "_meta.json"), "w"))
        ok(run(u3, ["--attempt", "3"]) == 2 and not seen, "no third attempt without a second")
        ok(run(u3, ["--attempt", "2"]) == 0 and seen["tag"] == u3 + "_a2" and meta_of(out, u3 + "_a2")["ch6"]["attempt"] == 2
           and meta_of(out, u3)["status"].startswith("INVALID"), "a second attempt gets a new name; the first stays")
        ok(ch6_state.latest(ch6_runs.by_name()[u3], out, {}) == ("complete", u3 + "_a2", 2), "the remade run is the run")
        ok(run(u3, ["--attempt", "3"]) == 2 and not seen, "no third attempt after a complete second")
        json.dump(m_, open(os.path.join(out, u3 + "_a2_meta.json"), "w"))            # a2 not complete, a1 put back as complete
        json.dump(dict(m_, status="complete"), open(os.path.join(out, u3 + "_meta.json"), "w"))
        st_ = ch6_state.latest(ch6_runs.by_name()[u3], out, {})[0]
        ok(st_.startswith("a later attempt exists") and ch6_state.is_broken(st_) and run(u3, ["--attempt", "3"]) == 2,
           "an attempt beside a complete one is never built on")
        os.remove(os.path.join(out, u3 + "_meta.json")); os.remove(os.path.join(out, u3 + "_results.csv"))
        st_ = ch6_state.latest(ch6_runs.by_name()[u3], out, {})[0]
        ok(st_.startswith("attempts are not numbered") and ch6_state.is_broken(st_) and run(u3, ["--attempt", "3"]) == 2
           and run(u3) == 2, "a gap in the attempts is never built on")
        for f_ in os.listdir(out):
            if f_.startswith(u3):
                os.remove(os.path.join(out, f_))
        open(os.path.join(tmp, "g2b_engine.py"), "w").write(FAKE_ENGINE.replace("def print_summary", "def a_summary_under_another_name"))
        fake_sha = hashlib.sha256(open(os.path.join(tmp, "g2b_engine.py"), "rb").read()).hexdigest()
        ok(run(u3) == 2, "a sealed run is refused when the engine's summary cannot be switched off")
        open(os.path.join(tmp, "g2b_engine.py"), "w").write(FAKE_ENGINE)
        fake_sha = hashlib.sha256(open(os.path.join(tmp, "g2b_engine.py"), "rb").read()).hexdigest()
        for f_ in os.listdir(out):
            if f_.startswith(u3):
                os.remove(os.path.join(out, f_))
        meta = json.load(open(os.path.join(out, name + "_meta.json")))
        ok(meta["ch6"]["version"] == "TEST" and meta["ch6"]["manifest_sha256"] == "m" * 64 and
           meta["ch6"]["c4r"] is None and meta["ch6"]["target_v"] == 222 and meta["ch6"]["stage"] == "gates" and
           meta["release"] == "CH5-R18", "ch6 block added to the metadata")
        # C4R setting run installs the schedule
        name = "CH6R1_C4R_pv1_src7_W_uv222_setting4"
        ok(run(name) == 0 and seen["step"].__name__ == "c4r_step", "C4R installs its schedule")
        meta = json.load(open(os.path.join(out, name + "_meta.json")))
        f0 = ch6_c4r.load_settings()["f0"]["src7_pv1"]["f0_kwh"]["sbrc"]
        ok(meta["ch6"]["c4r"]["setting"] == 4 and meta["ch6"]["c4r"]["ceiling_pct"] == 90.0 and
           meta["ch6"]["c4r"]["floor_soc"] == 50.0 and meta["ch6"]["c4r"]["topup_pct"] == 70.0 and
           meta["ch6"]["c4r"]["spread"] is True and f0 > 0, "C4R record in the metadata")
        # an older run's metadata is never stamped by a refused call
        old = "CH6R1_C4_pv1_src7_D_uv222_gate8_passthrough_age5"
        json.dump({"run": old, "status": "complete", "started": "2020-01-01T00:00:00"},
                  open(os.path.join(out, old + "_meta.json"), "w"))
        ok(run(old) == 2 and "ch6" not in json.load(open(os.path.join(out, old + "_meta.json"))),
           "a refused call leaves existing metadata alone")
        import ch6_campaign as _cc
        open(os.path.join(out, old + "_results.csv"), "w").write("minute\n")
        ok(_cc.state(ch6_runs.by_name()[old], out, {})[0] == "no Chapter 6 record in the metadata",
           "a run without the Chapter 6 record is not complete")
        os.remove(os.path.join(out, old + "_results.csv"))
        os.remove(os.path.join(out, old + "_meta.json"))
        ok(run("CH6R1_C4R_pv1_src7_SMOKE_uv222_smoke") == 2 and not seen, "the smoke window is not a drop A window")
        real_sha = run_ch6.CH5_MANIFEST_SHA256
        run_ch6.CH5_MANIFEST_SHA256 = "0" * 64
        ok(run("CH6R1_C4_pv1_src7_D_uv222_gate7a_carryover") == 2 and not seen, "another Chapter 5 manifest is refused")
        run_ch6.CH5_MANIFEST_SHA256 = real_sha
        # selections
        ok(run("CH6R1_C4R_pv1_src7_D_uv220") == 2 and not seen, "C4R on D needs the kept setting")
        ok(run("CH6R1_C4_pv1_src7_U1_uvsel_evs43") == 2 and not seen, "a selected target needs the selection")
        json.dump({"C4": {"target": 220}, "C4R": {"setting": 2, "target": 218}},
                  open(os.path.join(out, run_ch6.SELECTION), "w"))
        ok(run("CH6R1_C4R_pv1_src7_D_uv220") == 0 and
           json.load(open(os.path.join(out, "CH6R1_C4R_pv1_src7_D_uv220_meta.json")))["ch6"]["c4r"]["setting"] == 2,
           "kept setting is used")
        ok(run("CH6R1_C4_pv1_src7_U1_uvsel_evs43") == 0 and callable(seen["summary"]), "a sealed run prints no summary")
        for f_ in os.listdir(out):
            if f_.startswith("CH6R1_C4_pv1_src7_U1_uv220_evs43"):
                os.remove(os.path.join(out, f_))
        ok(run("CH6R1_C4_pv1_src7_U1_uvsel_evs43") == 0 and seen["tag"] == "CH6R1_C4_pv1_src7_U1_uv220_evs43"
           and seen["argv"][-4:] == ["--uv-target", "220", "--ev-seed", "43"], "selected target resolved")
        ok(run("CH6R1_C4R_pv9_src25_U1_uv222") == 0 and seen["argv"][1:7] ==
           ["--controller", "C4", "--source", "25", "--pv-scale", "9"], "25 MVA cell")
        ok(run("CH6R1_C5_pv1_src7_D_uv222") == 2 and run("nonsense") == 2, "planner arms and unknown names refused")
        for bad_man in ({"version": "CH6-R1.dev6", "git_commit": "0" * 40}, {"version": "CH6-R1.A", "dev_build": True}, {}):
            ch6_guard.verify = lambda *a, **k: bad_man
            ok(run("CH6R1_C4_pv1_src7_D_uv222_gate8_passthrough_age5") == 2 and not seen, "a development build makes no campaign run")
        ok(run_ch6.campaign_build({"version": "CH6-R1.A", "dev_build": False}) and run_ch6.campaign_build({"version": "CH6-R1"}),
           "a release build may run")
        ch6_guard.verify = lambda *a, **k: {"version": "TEST", "git_commit": "0" * 40}
        # the engine must write where the selection was read
        open(os.path.join(tmp, "g2b_engine.py"), "w").write(FAKE_ENGINE.replace('"results"', '"elsewhere"'))
        fake_sha = hashlib.sha256(open(os.path.join(tmp, "g2b_engine.py"), "rb").read()).hexdigest()
        ok(run("CH6R1_C4_pv1_src7_D_uv222_gate8_passthrough_age5") == 2, "another output folder is refused")
        open(os.path.join(tmp, "g2b_engine.py"), "w").write(FAKE_ENGINE)
        fake_sha = hashlib.sha256(open(os.path.join(tmp, "g2b_engine.py"), "rb").read()).hexdigest()
        # campaign runner states and gate 9
        import ch6_campaign
        import ch6_gates
        sel = run_ch6.read_selection(out)
        by = ch6_runs.by_name()
        ok(ch6_campaign.state(by["CH6R1_C4_pv1_src7_D_uv222_gate7a_carryover"], out, sel)[0] == "complete", "state complete")
        ok(ch6_campaign.state(by["CH6R1_C4_pv1_src7_U5_uv222"], out, sel)[0] == "missing", "state missing")
        ok(ch6_campaign.state(by["CH6R1_C4_pv1_src7_U1_uvsel_evs44"], out, {})[0] == "needs selection", "state needs selection")
        ok(ch6_campaign.twin_ok(out, "CH6R1_C4R_pv1_src7_W_uv222_setting4"), "twin ok")
        mp4 = os.path.join(out, "CH6R1_C4R_pv1_src7_W_uv222_setting4_meta.json")
        m4 = json.load(open(mp4)); keep4 = json.dumps(m4)
        m4["ch6"]["c4r"]["setting"] = 1; json.dump(m4, open(mp4, "w"))
        ok(ch6_campaign.state(by["CH6R1_C4R_pv1_src7_W_uv222_setting4"], out, sel)[0].startswith("C4R schedule record"),
           "a C4R run made with another setting is not complete")
        m4["ch6"]["c4r"] = None; json.dump(m4, open(mp4, "w"))
        ok(ch6_campaign.state(by["CH6R1_C4R_pv1_src7_W_uv222_setting4"], out, sel)[0].startswith("C4R schedule record"),
           "a C4R run without its schedule record is not complete")
        open(mp4, "w").write(keep4)
        # the runner: stage c4r_W has setting 4 complete; the stand-in makes the others
        import subprocess
        real_call, calls, mode = subprocess.call, [], ["ok"]

        def fake_call(cmd, cwd=None, stdout=None, stderr=None):
            nm = cmd[cmd.index("--run") + 1]
            att = int(cmd[cmd.index("--attempt") + 1])
            tag = nm + ("" if att == 1 else "_a%d" % att)
            calls.append(tag)
            if mode[0] == "rc":
                return 3
            twin = {"fmu_dead": {"a": mode[0] == "twin"}, "frozen_from": None}
            json.dump({"run": tag, "status": "complete", "twin_check": twin,
                       "ch6": {"matrix_name": nm, "attempt": att, "c4r": {"setting": int(nm[-1])}}},
                      open(os.path.join(out, tag + "_meta.json"), "w"))
            if mode[0] != "nofile":
                open(os.path.join(out, tag + "_results.csv"), "w").write("minute\n")
            return 0
        subprocess.call = fake_call

        def wipe(nm):
            for f_ in os.listdir(out):
                if f_.startswith(nm) and "_console" not in f_:
                    os.remove(os.path.join(out, f_))
        try:
            W = ["CH6R1_C4R_pv1_src7_W_uv222_setting%d" % k for k in (1, 2, 3, 4)]
            run_w = lambda mx=None, retry=False: ch6_campaign.cmd_run(out, "c4r_W", mx, retry)
            ok(run_w() == 1 and calls == [], "no later stage before gates 7a and 8 are scored")
            healthy_ = {"fmu_dead": {"a": False}, "frozen_from": None}

            def gate_ready(g):
                nm = ch6_gates.PAIRS[g][0]
                if ch6_campaign.state(by[nm], out, {})[0] != "complete":
                    json.dump({"run": nm, "status": "complete", "twin_check": healthy_, "ch6": {"matrix_name": nm, "attempt": 1}},
                              open(os.path.join(out, nm + "_meta.json"), "w"))
                    open(os.path.join(out, nm + "_results.csv"), "w").write("minute\n1\n")
                return ch6_state.gate_binding(out, g)
            ch6_gates.record(out, "7a", "PASS", gate_ready("7a")); ch6_gates.record(out, "8", "FAIL", gate_ready("8"))
            ok(run_w() == 1 and calls == [] and not ch6_campaign.gates_passed(out), "a failed gate 8 holds the later stages")
            ch6_gates.record(out, "8", "PASS", {})
            ok(not ch6_campaign.gates_passed(out), "a pass that names no files does not count")
            ch6_gates.record(out, "8", "PASS", gate_ready("8"))
            ok(ch6_campaign.gates_passed(out), "the latest scoring of each gate decides")
            g8 = os.path.join(out, ch6_gates.PAIRS["8"][0])
            open(g8 + "_results.csv", "w").write("minute\n2\n")
            ok(not ch6_campaign.gates_passed(out), "a pass holds only for the files it was scored on")
            open(g8 + "_results.csv", "w").write("minute\n1\n")
            json.dump({"status": "INVALID"}, open(g8 + "_a2_meta.json", "w"))
            ok(not ch6_campaign.gates_passed(out), "a pass does not survive a later attempt of the gate run")
            os.remove(g8 + "_a2_meta.json")
            ok(ch6_campaign.gates_passed(out) and not ch6_campaign.gates_passed(os.path.join(out, "nowhere")), "pass restored; no record, no pass")
            keep_rec = open(os.path.join(out, ch6_campaign.GATE_RECORD)).read()
            for junk in ("{}", "[1, 2]", "not json"):
                open(os.path.join(out, ch6_campaign.GATE_RECORD), "w").write(junk)
                ok(not ch6_campaign.gates_passed(out), "a damaged record is no pass")
            open(os.path.join(out, ch6_campaign.GATE_RECORD), "w").write(keep_rec)
            mode[0] = "rc"
            ok(run_w() == 1 and calls == W[:1], "a non-zero exit stops the campaign")
            mode[0] = "twin"
            ok(run_w() == 1 and calls == W[:1] * 2, "a failed twin stops the campaign")
            ok(ch6_campaign.state(by[W[0]], out, sel)[0] == "building twin check failed or absent", "a dead twin is not complete")
            calls.clear(); mode[0] = "ok"
            ok(run_w() == 1 and calls == [], "without --retry a run in a bad state is neither made again nor skipped")
            mode[0] = "nofile"
            ok(run_w(retry=True) == 1 and calls == [W[0] + "_a2"], "--retry makes it again under a new name")
            ok(ch6_campaign.latest(by[W[0]], out, sel) == ("results file missing", W[0] + "_a2", 2), "the latest attempt decides")
            mode[0] = "twin"
            ok(run_w(retry=True) == 1 and calls == [W[0] + "_a2", W[0] + "_a3"], "third attempt")
            mode[0] = "ok"
            ok(run_w(retry=True) == 1 and len(calls) == 2, "three attempts at most")
            ok(all(os.path.isfile(os.path.join(out, W[0] + s + "_meta.json")) for s in ("", "_a2", "_a3")), "every attempt's files stay")
            wipe(W[0])
            calls.clear()
            ok(run_w(mx=1) == 0 and calls == W[:1], "--max limits the runs made")
            open(os.path.join(out, W[1] + "_ch5log.csv"), "w").write("minute\n")       # an interrupted run: files, no metadata
            ok(ch6_campaign.state(by[W[1]], out, sel)[0].startswith("files without metadata") and run_w() == 1 and calls == W[:1],
               "an interrupted run is seen and not overwritten")
            ok(run_w(retry=True) == 0 and calls == [W[0], W[1] + "_a2", W[2]], "complete runs are skipped, the interrupted one remade, missing ones made")
            ok(ch6_campaign.state(by[W[1]], out, sel) == ("complete", W[1] + "_a2"), "the remade run is the run")
            ok(len([f_ for f_ in os.listdir(out) if f_.startswith(W[0] + "_console")]) >= 3, "console logs of earlier tries are kept")
            calls.clear(); mode[0] = "rc"                                        # a run that never leaves files
            run_d = lambda: ch6_campaign.cmd_run(out, "c4r_D", None)
            ok([run_d(), run_d(), run_d()] == [1, 1, 1] and len(calls) == 3 and len(set(calls)) == 1, "started three times")
            ok(run_d() == 1 and len(calls) == 3, "not started a fourth time")
            calls.clear(); mode[0] = "ok"
            json.dump({}, open(os.path.join(out, run_ch6.SELECTION), "w"))
            ok(ch6_campaign.cmd_run(out, "c4r_D", None) == 1 and calls == [], "a stage that needs a selection stops and says so")
            json.dump(sel, open(os.path.join(out, run_ch6.SELECTION), "w"))
            open(ch6_campaign.STOP_FILE, "w").close()
            try:
                ok(ch6_campaign.cmd_run(out, "c4r_D", None) == 0 and calls == [], "STOP_CH6 stops before the next run")
            finally:
                os.remove(ch6_campaign.STOP_FILE)
        finally:
            subprocess.call = real_call
        # gate 9
        u2 = "CH6R1_C4_pv1_src7_U2_uv222"
        bad_meta = {"run": "x", "status": "INVALID: building twin failed", "twin_check": {"fmu_dead": {"a": True}, "frozen_from": 5}}
        ok(ch6_gates.gate9(out) == 2, "gate 9 is not scored while runs of the new windows are missing")
        json.dump(bad_meta, open(os.path.join(out, u2 + "_meta.json"), "w"))
        ok(ch6_campaign.state(by[u2], out, sel)[0].startswith("INVALID") and not ch6_campaign.twin_ok(out, u2), "a failed twin is seen")
        ok(ch6_gates.gate9(out) == 2, "one failed attempt does not fail gate 9: the run is made again")
        json.dump(bad_meta, open(os.path.join(out, u2 + "_a2_meta.json"), "w"))
        json.dump(bad_meta, open(os.path.join(out, u2 + "_a3_meta.json"), "w"))
        ok(ch6_gates.gate9(out) == 1 and not ch6_campaign.gates_passed(out, ("9",)), "three failed attempts fail gate 9")
        for s in ("", "_a2", "_a3"):
            os.remove(os.path.join(out, u2 + s + "_meta.json"))
        for r in ch6_runs.phase1():
            if r["window"] in ch6_gates.NEW_WINDOWS:
                st, tag = ch6_campaign.state(r, out, sel)
                if st != "complete":
                    c6 = {"matrix_name": r["name"], "attempt": 1, "c4r": {"setting": sel["C4R"]["setting"]} if r["arm"] == "C4R" else None}
                    json.dump({"status": "complete", "twin_check": {"fmu_dead": {"a": False}, "frozen_from": None}, "ch6": c6},
                              open(os.path.join(out, tag + "_meta.json"), "w"))
                    open(os.path.join(out, tag + "_results.csv"), "w").write("minute\n")
        ok(ch6_gates.gate9(out) == 0 and ch6_campaign.gates_passed(out, ("9",)), "gate 9 passes when every run of the new windows is complete")
        os.remove(os.path.join(out, "CH6R1_C4R_pv1_src7_U5_uv224_results.csv"))
        ok(ch6_gates.gate9(out) == 2, "one incomplete run of a new window withholds gate 9")
    finally:
        run_ch6.INPUT_ROOT, ch6_guard.verify, ch6_guard.sha256 = saved[0], saved[1], saved[2]
        sys.argv = saved[3]
        ch5_guard.load_manifest, run_ch5.main, run_ch5.load_module, run_ch5.run_tag = saved5
        sys.modules.pop("g2b_engine", None)
        shutil.rmtree(tmp)


def _results(path, s_dr, vmin_pu, start, end):
    import numpy as np
    import pandas as pd
    import ch6_kpi
    m = np.arange(start, end)
    d = {"minute": m, "ev_uncontrolled_kw": 0.0, "ev_actual_kw": 0.0, "resp_dr_kw": s_dr * 60.0 / len(m)}
    for c in ch6_kpi.VCOLS:
        d[c] = 0.9
    df = pd.DataFrame(d)
    df.loc[0, "v_17"] = vmin_pu
    df.to_csv(path, index=False)


def test_select_and_gates():
    import ch6_guard
    import ch6_select
    import ch6_gates
    import run_ch6
    import pandas as pd
    tmp = tempfile.mkdtemp()
    saved = ch6_guard.verify
    try:
        ch6_guard.verify = lambda *a, **k: {"version": "TEST", "git_commit": "0" * 40}
        D, W = ALL["D"], ALL["W"]
        # Chapter 5 C4 runs of D: 218 unsafe, 220 safe 500, 222 safe 9000, 224 safe 28000 -> 220
        for t, s, v in ((218, 20.0, 0.85), (220, 500.0, 0.866), (222, 9000.0, 0.87), (224, 28000.0, 0.88)):
            n = ch6_runs.reused_names()["C4_D_uv%d" % t][0]
            _results(os.path.join(tmp, n + "_results.csv"), s, v, D["start_min"], D["end_min"])
            json.dump({"status": "complete"}, open(os.path.join(tmp, n + "_meta.json"), "w"))
        ok(ch6_select.main(["c4-target"], tmp) == 0, "c4-target runs")
        sel = run_ch6.read_selection(tmp)
        ok(sel["C4"]["target"] == 220 and sel["C4"]["safe_on_D"] is True and len(sel["C4"]["rows"]) == 4, "C4 selects 220 V")
        ok(ch6_select.main(["c4-target"], tmp) == 0, "a second call confirms")
        n224 = ch6_runs.reused_names()["C4_D_uv224"][0]
        _results(os.path.join(tmp, n224 + "_results.csv"), 27000.0, 0.88, D["start_min"], D["end_min"])
        ok(ch6_select.main(["c4-target"], tmp) == 1, "the same answer from other files is not confirmed")
        _results(os.path.join(tmp, n224 + "_results.csv"), 28000.0, 0.88, D["start_min"], D["end_min"])
        ok(ch6_select.main(["c4-target"], tmp) == 0, "the original files confirm again")
        try:
            ch6_select.main(["c4r-target"], tmp)
            ok(False, "c4r-target needs the setting first")
        except SystemExit:
            ok(True, "")
        # C4R settings on W: setting 3 has no unsafe minute and least S
        for k, s, v in ((1, 100.0, 0.85), (2, 300.0, 0.87), (3, 250.0, 0.87), (4, 250.0, 0.87)):
            n = "CH6R1_C4R_pv1_src7_W_uv222_setting%d" % k
            _results(os.path.join(tmp, n + "_results.csv"), s, v, W["start_min"], W["end_min"])
            json.dump({"status": "complete", "twin_check": {"fmu_dead": {"a": False}, "frozen_from": None},
                       "ch6": {"matrix_name": n, "attempt": 1, "c4r": {"setting": k}}}, open(os.path.join(tmp, n + "_meta.json"), "w"))
        ok(ch6_select.main(["c4r-setting"], tmp) == 0 and run_ch6.read_selection(tmp)["C4R"]["setting"] == 3,
           "C4R keeps setting 3 (safe, least S, first listed on a tie)")
        for t, s, v, used in ((218, 10.0, 0.87, 3), (220, 400.0, 0.87, 3), (222, 405.0, 0.87, 3), (224, 9000.0, 0.87, 3)):
            n = "CH6R1_C4R_pv1_src7_D_uv%d" % t
            _results(os.path.join(tmp, n + "_results.csv"), s, v, D["start_min"], D["end_min"])
            json.dump({"status": "complete", "twin_check": {"fmu_dead": {"a": False}, "frozen_from": None},
                       "ch6": {"matrix_name": n, "attempt": 1, "c4r": {"setting": used}}}, open(os.path.join(tmp, n + "_meta.json"), "w"))
        ok(ch6_select.main(["c4r-target"], tmp) == 0, "c4r-target runs")
        sel = run_ch6.read_selection(tmp)
        ok(sel["C4R"]["target"] == 218 and sel["C4R"]["setting"] == 3 and sel["C4"]["target"] == 220, "C4R target; C4 kept")
        # a changed input is caught, nothing rewritten
        n = "CH6R1_C4R_pv1_src7_D_uv218"
        _results(os.path.join(tmp, n + "_results.csv"), 10.0, 0.85, D["start_min"], D["end_min"])
        before = open(os.path.join(tmp, run_ch6.SELECTION)).read()
        ok(ch6_select.main(["c4r-target"], tmp) == 1 and open(os.path.join(tmp, run_ch6.SELECTION)).read() == before,
           "a different recomputation stops and writes nothing")
        # a D run made with another setting is refused
        json.dump({"status": "complete", "twin_check": {"fmu_dead": {"a": False}, "frozen_from": None},
                   "ch6": {"matrix_name": n, "attempt": 1, "c4r": {"setting": 1}}}, open(os.path.join(tmp, n + "_meta.json"), "w"))
        try:
            ch6_select.main(["c4r-target"], tmp)
            ok(False, "wrong setting must be refused")
        except SystemExit:
            ok(True, "")
        # an incomplete run is refused
        json.dump({"status": "INVALID"}, open(os.path.join(tmp, "CH6R1_C4R_pv1_src7_W_uv222_setting1_meta.json"), "w"))
        try:
            ch6_select.main(["c4r-setting"], tmp)
            ok(False, "incomplete run must be refused")
        except SystemExit:
            ok(True, "")
        # gate comparison
        a, b = os.path.join(tmp, "a.csv"), os.path.join(tmp, "b.csv")
        df = pd.DataFrame({"minute": [1, 2, 3], "x": [0.1, float("nan"), 0.3], "mode": ["A", "B", "C"], "run": ["p", "p", "p"]})
        df.to_csv(a, index=False)
        df.assign(run="q").to_csv(b, index=False)
        cells, diff = ch6_gates.compare_csv(a, b)
        ok(cells == 9 and diff == [], "equal files, name column ignored, NaN equals NaN")
        d2 = df.copy(); d2.loc[2, "x"] = 0.3000000001; d2.to_csv(b, index=False)
        cells, diff = ch6_gates.compare_csv(a, b)
        ok(len(diff) == 1 and diff[0].startswith("x: 1 rows differ, first at minute 3"), "one differing cell is found")
        d3 = df.copy(); d3.loc[0, "mode"] = "Z"; d3.to_csv(b, index=False)
        ok(len(ch6_gates.compare_csv(a, b)[1]) == 1, "a differing text cell is found")
        df.iloc[:2].to_csv(b, index=False)
        ok("row counts differ" in ch6_gates.compare_csv(a, b)[1][0], "row counts")
        df.drop(columns=["x"]).to_csv(b, index=False)
        ok("columns differ" in ch6_gates.compare_csv(a, b)[1][0], "column sets")
        d4 = df.copy(); d4.loc[1, "x"] = 0.2; d4.to_csv(b, index=False)
        ok(len(ch6_gates.compare_csv(a, b)[1]) == 1, "a number against a missing value differs")
        ok(ch6_gates.gate_pair(tmp, "7a") == 2, "gate 7a is not scored before its run exists")
        new, oldn = ch6_gates.PAIRS["7a"][0], "CH5R17_C4_pv1_src7_w2"
        args = ch6_runs.ch5_args(ch6_runs.by_name()[new], 222)

        def put(res_new, log_new, meta):
            for nm, r_, l_ in ((new, res_new, log_new), (oldn, df, df)):
                r_.to_csv(os.path.join(tmp, nm + "_results.csv"), index=False)
                l_.to_csv(os.path.join(tmp, nm + "_ch5log.csv"), index=False)
            json.dump(meta, open(os.path.join(tmp, new + "_meta.json"), "w"))
        healthy = {"fmu_dead": {"a": False}, "frozen_from": None}
        good = {"status": "complete", "twin_check": healthy, "ch6": {"matrix_name": new, "attempt": 1, "ch5_args": args}}
        put(df, df, good)
        ok(ch6_gates.gate_pair(tmp, "7a") == 0, "gate 7a passes on equal files")
        put(df, d2, good)
        ok(ch6_gates.gate_pair(tmp, "7a") == 1, "gate 7a fails on a differing side log")
        put(d2, df, good)
        ok(ch6_gates.gate_pair(tmp, "7a") == 1, "gate 7a fails on differing results")
        import ch6_campaign
        ok(json.load(open(os.path.join(tmp, ch6_campaign.GATE_RECORD)))[-1]["result"] == "FAIL" and
           not ch6_campaign.gates_passed(tmp, ("7a",)), "each scoring is recorded; the latest decides")
        put(df, df, {"status": "INVALID", "twin_check": healthy, "ch6": {"matrix_name": new, "attempt": 1, "ch5_args": args}})
        ok(ch6_gates.gate_pair(tmp, "7a") == 1, "gate 7a fails on an incomplete run")
        put(df, df, {"status": "complete", "twin_check": healthy,
                     "ch6": {"matrix_name": new, "attempt": 1, "ch5_args": args + ["--uv-target", "220"]}})
        ok(ch6_gates.gate_pair(tmp, "7a") == 1, "gate 7a fails on other arguments")
        put(df.iloc[:0], df.iloc[:0], good)
        df.iloc[:0].to_csv(os.path.join(tmp, oldn + "_results.csv"), index=False)
        df.iloc[:0].to_csv(os.path.join(tmp, oldn + "_ch5log.csv"), index=False)
        ok(ch6_gates.gate_pair(tmp, "7a") == 1, "gate 7a fails when nothing is compared")
        put(df, df, good)
        os.remove(os.path.join(tmp, new + "_meta.json"))
        ok(ch6_gates.gate_pair(tmp, "7a") == 2, "gate 7a is not scored without the run's metadata")
        put(df, df, good)
        ok(ch6_gates.gate_pair(tmp, "7a") == 0 and ch6_campaign.gates_passed(tmp, ("7a",)), "gate 7a passes again and is recorded")
        d2.to_csv(os.path.join(tmp, new + "_a2_results.csv"), index=False)
        df.to_csv(os.path.join(tmp, new + "_a2_ch5log.csv"), index=False)
        json.dump(dict(good, ch6=dict(good["ch6"], attempt=2)), open(os.path.join(tmp, new + "_a2_meta.json"), "w"))
        ok(ch6_gates.gate_pair(tmp, "7a") == 1 and not ch6_campaign.gates_passed(tmp, ("7a",)),
           "a second attempt beside a complete first fails the gate")
        json.dump(dict(good, status="INVALID"), open(os.path.join(tmp, new + "_meta.json"), "w"))
        ok(ch6_gates.gate_pair(tmp, "7a") == 1, "the gate is scored on the latest attempt (which differs)")
        df.to_csv(os.path.join(tmp, new + "_a2_results.csv"), index=False)
        ok(ch6_gates.gate_pair(tmp, "7a") == 0 and ch6_campaign.gates_passed(tmp, ("7a",)), "and passes when the latest attempt is equal")
    finally:
        ch6_guard.verify = saved
        shutil.rmtree(tmp)


if __name__ == "__main__":
    test_f0()
    test_runs()
    test_vendored_and_periods()
    test_driver_wiring()
    test_select_and_gates()
    ep = engine_path()
    if ep:
        test_c4r(engine_namespace(ep))
        print("engine found: %s" % ep)
    else:
        print("SKIPPED: the C4R schedule tests (g2b_engine.py with the registered SHA-256 was not found)")
    print("test_ch6_dropa: %d checks passed" % N[0])
