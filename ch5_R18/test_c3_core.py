"""test_c3_core.py - Gate 3 stub tests for the C3 dispatcher core.

A stub plant applies the controller's own measured matrix K to its commands
(v_b = v_dist_b + sum_j K[b][j] u_j) so the closed loop can be exercised
without the co-simulation. Uses the real surface and the real K matrix.

Usage (from the release folder): python test_c3_core.py
Workbook and K_matrix.json are the released, hash-verified files.
"""
from __future__ import annotations

import copy
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402
if __name__ == "__main__":
    ch5_guard.require(__file__, inputs=("Fb_Lookup_Table_v4.xlsx",))
from fb_query import FbSurface  # noqa: E402
from vr_frontend import FrontEndConfig, ConditioningConfig  # noqa: E402
from vr_c3 import C3Controller, C3Config, PlantObservation, load_k, PU_PER_V  # noqa: E402

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
RATED = {"SBRC": 400, "MikeCodd": 110, "SciSpace": 110, "iAccel": 110,
         "AIIM": 220, "Central": 110, "Ent1": 110}


def obs(bg=None, ev=60.0, resp=900.0, zone=22.0, hvac=20.0, ent1_kw=60.0,
        ent1_act=30.0, headroom=None):
    bg = bg or {u: 0.0 for u in RATED}
    hr = headroom or {u: RATED[u] for u in RATED}
    return PlantObservation("summer", False, bg, dict(RATED), dict(hr), dict(hr),
                            ev, resp, zone, hvac, 23.5, ent1_kw, ent1_act)


def make(surface, K, **cfg):
    return C3Controller(C3Config(**cfg), FrontEndConfig(), ConditioningConfig(),
                        surface, K)


def volts(**over):
    v = {b: 0.96 for b in BUSES}
    v.update(over)
    return v


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")
    return bool(cond)


def main():
    wb = ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx")
    kp = HERE / "K_matrix.json"                 # released artifact, verified
    S = FbSurface.load(wb)
    K = load_k(kp)
    ok = []
    k17 = K["K"]["17"]["bess:SBRC"]

    # ---- T1: NORMAL passes the background through, no deviation ------------
    c = make(S, K)
    dec = c.decide(volts(), 0, obs(bg={"SBRC": -100.0, **{u: 0.0 for u in RATED if u != "SBRC"}}))
    ok.append(check("T1 NORMAL -> background command passed through",
                    dec.state == "NORMAL" and dec.bess_target_kw["SBRC"] == -100.0
                    and dec.sbrc_mode == 3 and dec.ev_limit_pct == 100.0))

    # ---- T2: UV at bus 17, SBRC charging in background --------------------
    c = make(S, K, enable_hvac=False)
    o = obs(bg={"SBRC": -100.0, **{u: 0.0 for u in RATED if u != "SBRC"}})
    v = volts(**{"17": 0.870, "16": 0.90})
    for t in range(40):                     # let severity build (unfiltered UV)
        dec = c.decide(v, t, o)
    cands = {(x["lever"], x["tag"]): x for x in dec.log["candidates"]}
    susp = cands[("bess:SBRC", "suspend")]["alloc_kw"]
    ev_a = cands[("ev", "ev")]["alloc_kw"]
    act = cands[("bess:SBRC", "active")]["alloc_kw"]
    ok.append(check("T2a cost order (R2, EV costed): suspend own charging, then discharge, EV last",
                    susp == 100.0 and act > 0 and (ev_a == 0 or act >= 392.0 - 1e-6),
                    f"suspend {susp}, active {act:.1f}, ev {ev_a:.1f}"))
    c0 = make(S, K, enable_hvac=False, ev_cost_class=0)          # option (b) / R1
    for t in range(40):
        d0 = c0.decide(v, t, o)
    c0c = {(x["lever"], x["tag"]): x for x in d0.log["candidates"]}
    ok.append(check("T2e ev_cost_class=0 restores R1 order: EV taken before active discharge",
                    c0c[("ev", "ev")]["alloc_kw"] > 0 and c0c[("ev", "ev")]["cost"] == 0,
                    f"ev {c0c[('ev', 'ev')]['alloc_kw']:.1f} kW"))
    far = sum(x["alloc_kw"] for x in dec.log["candidates"] if x["lever"] in
              ("bess:MikeCodd", "bess:AIIM", "bess:Central", "bess:iAccel", "bess:SciSpace"))
    ok.append(check("T2b decision 2: distant units (< 0.1 V at bus 17) not dispatched",
                    far == 0.0, f"far units allocated {far:.1f} kW; excluded "
                    f"{len([e for e in dec.log['excluded'] if e[3].startswith('below')])} below floor"))
    # regression for the onset-budget defect found by trace audit (30 Sep):
    # with a plant that ignores the controller, the command must never reverse
    c2 = make(S, K, enable_hvac=False)
    traj = [c2.decide(v, t, o).bess_target_kw["SBRC"] for t in range(40)]
    ok.append(check("T2d unresponsive plant: command ramps monotonically, no exclusion after breach",
                    all(b >= a - 1e-9 for a, b in zip(traj, traj[1:])) and traj[-1] > 300,
                    f"final {traj[-1]:.1f} kW"))
    pred = dec.log["predicted_dV_pu"]["17"]
    ok.append(check("T2c predicted dV at bus 17 equals K x commanded deviation",
                    abs(pred - sum(K["K"]["17"][l] * u for l, u in c._u_prev.items()
                                   if not math.isnan(K["K"]["17"][l]))) < 1e-12,
                    f"{pred / PU_PER_V:.2f} V predicted"))

    # ---- T3: UV at bus 10 alone -> AIIM serves it, SBRC does not ---------
    c = make(S, K, enable_hvac=False)
    v = volts(**{"10": 0.875})
    for t in range(40):
        dec = c.decide(v, t, obs())
    a = {x["lever"]: x["alloc_kw"] for x in dec.log["candidates"]}
    ok.append(check("T3 per-bus: AIIM dispatched for bus 10, SBRC left alone",
                    a.get("bess:AIIM", 0) > 0 and a.get("bess:SBRC", 0) == 0,
                    f"AIIM {a.get('bess:AIIM', 0):.1f} kW, SBRC {a.get('bess:SBRC', 0):.1f} kW"))

    # ---- T4: simultaneous UV at 17 and 14 -> both served (decision 1) -----
    c = make(S, K, enable_hvac=False)
    v = volts(**{"17": 0.875, "14": 0.878})
    for t in range(40):
        dec = c.decide(v, t, obs())
    a = {x["lever"]: x["alloc_kw"] for x in dec.log["candidates"]}
    ok.append(check("T4 decision 1: both violating buses receive their own lever",
                    a.get("bess:SBRC", 0) > 0 and a.get("bess:Ent1", 0) > 0,
                    f"SBRC {a.get('bess:SBRC', 0):.1f} kW, Ent1 {a.get('bess:Ent1', 0):.1f} kW; "
                    f"need 17 {dec.log['need_pu']['17'] / PU_PER_V:.2f} V, 14 {dec.log['need_pu']['14'] / PU_PER_V:.2f} V"))

    # ---- T5: unmeasured bus 2 -> logged, nothing dispatched (decision 6) --
    c = make(S, K, enable_hvac=False)
    v = volts(**{"2": 0.870})
    for t in range(40):
        dec = c.decide(v, t, obs())
    total = sum(x["alloc_kw"] for x in dec.log["candidates"])
    ok.append(check("T5 decision 6: violation at unmeasured bus 2 logged, no blind dispatch",
                    dec.log["unmeasured_bus_need"] and dec.log["unmeasured_bus_need"][0][0] == "2"
                    and total == 0.0, f"logged {dec.log['unmeasured_bus_need']}"))

    # ---- T6: closed loop through K: command holds, voltage settles at the threshold
    c = make(S, K, enable_hvac=False)
    dist = volts(**{"17": 0.875, "16": 0.93})      # uncontrolled voltages
    u = {}
    cmds, vf = [], []
    for t in range(240):
        v = dict(dist)
        for b in BUSES:
            for l, uu in u.items():
                k = K["K"][b][l]
                if not math.isnan(k):
                    v[b] += k * uu
        dec = c.decide(v, t, obs())
        u = dict(c._u_prev)
        cmds.append(dec.bess_target_kw["SBRC"])
        vf.append(v["17"])
    thr = 222.0 / 250.0
    settled_v = sum(vf[-30:]) / 30
    reversals = sum(1 for i in range(1, len(cmds)) if (cmds[i] - cmds[i - 1]) * (cmds[i - 1] - cmds[max(0, i - 2)]) < -1e-9)
    ok.append(check("T6 decision 3: action holds under a constant disturbance (no self-withdrawal)",
                    cmds[-1] > 0.9 * max(cmds) and abs(settled_v - thr) < 1.0 * PU_PER_V,
                    f"final cmd {cmds[-1]:.1f} kW (peak {max(cmds):.1f}), settled V17 "
                    f"{settled_v / PU_PER_V:.2f} V vs threshold 222, reversals {reversals}"))
    ok.append(check("T6b no command chatter", reversals <= 2, f"{reversals} reversals in 240 min"))

    # ---- T7: OV at 17, SBRC discharging in background -> suspend then charge
    c = make(S, K, enable_hvac=False)
    o = obs(bg={"SBRC": 150.0, **{u: 0.0 for u in RATED if u != "SBRC"}})
    v = volts(**{"17": 1.005, "16": 0.99})
    for t in range(40):
        dec = c.decide(v, t, o)
    cands = {(x["lever"], x["tag"]): x for x in dec.log["candidates"]}
    ok.append(check("T7 OV: suspend own discharge first, then charge",
                    cands[("bess:SBRC", "suspend")]["alloc_kw"] == 150.0
                    and cands[("bess:SBRC", "active")]["alloc_kw"] > 0
                    and dec.bess_target_kw["SBRC"] < 150.0,
                    f"target {dec.bess_target_kw['SBRC']:.1f} kW (ramped)"))

    # ---- T8: thermal path: candidates appear when gated; refusal -> fallback
    c = make(S, K)
    v = volts(**{"17": 0.870})
    o = obs(zone=22.0, hvac=20.0, ev=0.0, resp=0.0)
    for t in range(600, 640):                  # 10:00-10:40, occupied
        dec = c.decide(v, t, o)
    modes = [x for x in dec.log["candidates"] if x["lever"] == "sbrc_hvac"]
    ok.append(check("T8a SBRC modes queried from the surface when gates pass",
                    len(modes) >= 1, f"{[m['tag'] for m in modes]} bands {[m['band_kw'] for m in modes]}"))
    c2 = make(S, K)
    o2 = obs(zone=27.5, hvac=20.0, ev=0.0, resp=0.0, headroom={u: 0.0 for u in RATED})
    for t in range(600, 640):
        dec2 = c2.decide(v, t, o2)
    ok.append(check("T8b comfort ceiling blocks shed (zone 27.5 C >= 26 C): no thermal candidate",
                    not any(x["lever"] == "sbrc_hvac" for x in dec2.log["candidates"])))
    c3 = make(S, K)
    o3 = obs(zone=19.7, hvac=20.0, ev=0.0, resp=0.0, headroom={u: 0.0 for u in RATED})
    for t in range(600, 640):
        dec3 = c3.decide(v, t, o3)
    ok.append(check("T8c decision A: refused SBRC at bus 17 does NOT fall back (below 0.1 V floor)",
                    len(dec3.log["refusals"]) == 3 and not dec3.log["fallback"] and dec3.sbrc_mode == 3,
                    f"refusals {len(dec3.log['refusals'])}, fallback {len(dec3.log['fallback'])}, "
                    f"mode {dec3.sbrc_mode}; fb estimate "
                    f"{max(r['fb_dependable_kw'] for r in dec3.log['refusals']):.2f} kW"))
    import copy as _copy
    Kbig = _copy.deepcopy(K)
    Kbig["K"]["17"]["sbrc_hvac"] = 1.0e-3            # synthetic: a strong building lever
    c5 = make(S, Kbig)
    for t in range(600, 640):
        dec5 = c5.decide(v, t, o3)
    ok.append(check("T8e decision A positive case: a refused lever that clears the floor DOES fall back",
                    dec5.log["fallback"] and dec5.sbrc_mode in (4, 5),
                    f"fallback {len(dec5.log['fallback'])}, mode {dec5.sbrc_mode}"))
    c4 = make(S, K, no_refusal=True)
    for t in range(600, 640):
        dec4 = c4.decide(v, t, o3)
    ok.append(check("T8d C3c ablation: no refusal, extrapolated candidate returned",
                    not dec4.log["refusals"] and any(x["lever"] == "sbrc_hvac" for x in dec4.log["candidates"])))

    # ---- T10: headroom measured from the background command (R2 fix) ------
    c = make(S, K, enable_hvac=False)
    o10 = obs(bg={"SBRC": 300.0, **{u: 0.0 for u in RATED if u != "SBRC"}})
    for t in range(40):
        d10 = c.decide(volts(**{"17": 0.870}), t, o10)
    a10 = {(x["lever"], x["tag"]): x for x in d10.log["candidates"]}
    act10 = a10.get(("bess:SBRC", "active"), {}).get("mag_kw", 0.0)
    ok.append(check("T10 TOU already discharging 300 kW: extra headroom offered is 100 kW, target <= rating",
                    abs(act10 - 100.0) < 1e-9 and d10.bess_target_kw["SBRC"] <= 400.0 + 1e-9,
                    f"offered {act10:.1f} kW, target {d10.bess_target_kw['SBRC']:.1f} kW"))

    # ---- T11: date outside the surface's seasons -> thermal refused --------
    c = make(S, K)
    o11 = obs(zone=22.0, hvac=20.0, ev=0.0, resp=0.0)
    o11.season = "none"
    for t in range(600, 640):
        d11 = c.decide(volts(**{"17": 0.870}), t, o11)
    ok.append(check("T11 season outside surface: thermal refused with explicit reason",
                    any("season not characterised" in r["reason"] for r in d11.log["refusals"])
                    and not any(x["lever"] == "sbrc_hvac" for x in d11.log["candidates"])))

    # ---- T12: delivery check excludes after 15 strikes, resets at NORMAL ---
    c = make(S, K, enable_hvac=False)
    v12 = volts(**{"10": 0.870})
    for t in range(40):
        c.decide(v12, t, obs())
        c.report_delivery(t, {"bess:AIIM": 100.0}, {"bess:AIIM": 10.0})
    excluded = "bess:AIIM" in c._excluded
    d12 = c.decide(v12, 41, obs())
    aiim = {x["lever"]: x["alloc_kw"] for x in d12.log["candidates"]}.get("bess:AIIM", 0.0)
    for t in range(42, 400):
        c.decide(volts(), t, obs())                     # recover -> NORMAL
    ok.append(check("T12 decision 5: non-delivering lever excluded after 15 min, restored at NORMAL",
                    excluded and aiim == 0.0 and not c._excluded
                    and c.delivery_events and c.delivery_events[0]["minute"] == 14,
                    f"excluded at minute {c.delivery_events[0]['minute'] if c.delivery_events else None}; "
                    f"AIIM offered after exclusion {aiim:.1f} kW; restored: {not c._excluded}"))

    # ---- T13: decision B - 60 min where possible, 120 only on duration refusal
    z60 = z120 = None
    for z in [round(21.5 + 0.05 * i, 2) for i in range(50)]:
        q60 = S.query_sbrc("summer", 5, 60, z, ref_mean_hvac_kW=20.0)
        q120 = S.query_sbrc("summer", 5, 120, z, ref_mean_hvac_kW=20.0)
        if not q60.refused and z60 is None:
            z60 = z
        if q60.refused and q60.code == "duration" and not q120.refused and z120 is None:
            z120 = z
    durs = {}
    for z in (z60, z120):
        cz = make(S, K)
        oz = obs(zone=z, hvac=20.0, ev=0.0, resp=0.0, headroom={u: 0.0 for u in RATED})
        for t in range(600, 640):
            dz = cz.decide(volts(**{"17": 0.870}), t, oz)
        durs[z] = {x["tag"]: x["dur"] for x in dz.log["candidates"] if x["lever"] == "sbrc_hvac"}
    ok.append(check("T13 decision B: priced at 60 min where the surface answers, 120 only after a duration refusal",
                    z60 is not None and z120 is not None
                    and durs[z60].get("mode5") == 60 and durs[z120].get("mode5") == 120,
                    f"zone {z60} C -> {durs.get(z60)}; zone {z120} C -> {durs.get(z120)}"))

    # ---- T14/T15: measured matrices (R4) change behaviour with the source --
    import json as _json
    def kload(name):
        p = HERE / name
        return _json.loads(p.read_text()) if p.is_file() else None
    Ks, Kw = kload("K_probe_srcstiff_pv6.json"), kload("K_probe_src7_pv6.json")
    if Ks is None or Kw is None:
        ok.append(check("T14/T15 measured matrices present in the release", False,
                        "K_probe_srcstiff_pv6.json / K_probe_src7_pv6.json missing"))
    else:
        far = ("bess:MikeCodd", "bess:SciSpace", "bess:iAccel", "bess:Central", "bess:Ent1")

        def run_cell(KK, v, minute0=0, n=40):
            cc = make(S, KK, enable_hvac=False)
            dd = None
            for t in range(minute0, minute0 + n):
                dd = cc.decide(v, t, obs())
            return dd
        ds = run_cell(Ks, volts(**{"10": 0.870}))
        dw = run_cell(Kw, volts(**{"10": 0.870}))
        ex_s = {e[1] for e in ds.log["excluded"] if e[0] == "10" and e[3].startswith("below")}
        ex_w = {e[1] for e in dw.log["excluded"] if e[0] == "10" and e[3].startswith("below")}
        ok.append(check("T14 bus-10 UV: distant batteries ineligible on the as-built network, eligible at 7 MVA",
                        set(far) <= ex_s and not (set(far) & ex_w),
                        f"as-built excludes {len(set(far) & ex_s)}/5 distant units; 7 MVA excludes "
                        f"{len(set(far) & ex_w)}/5"))
        ds2 = run_cell(Ks, volts(**{"2": 0.870}))
        dw2 = run_cell(Kw, volts(**{"2": 0.870}))
        a_s = sum(x["alloc_kw"] for x in ds2.log["candidates"])
        a_w = sum(x["alloc_kw"] for x in dw2.log["candidates"])
        ok.append(check("T15 bus 2 now measured: no lever reaches it as-built; the fleet reaches it at 7 MVA",
                        not ds2.log["unmeasured_bus_need"] and not dw2.log["unmeasured_bus_need"]
                        and a_s == 0.0 and a_w > 0.0,
                        f"as-built allocated {a_s:.1f} kW (residual need logged: "
                        f"{round(ds2.log['residual_need_pu'].get('2', 0) / PU_PER_V, 2)} V); "
                        f"7 MVA allocated {a_w:.1f} kW"))

    # ---- T16: exact-cell matrix selection (run_ch5.select_k) --------------
    import run_ch5 as _rc
    man = ch5_guard.load_manifest()
    reg = sorted(man.get("k_matrices", {}))
    c_ok, _, f_ok, e_ok = _rc.select_k(man, "25", 6, "C3")
    c_bad, _, _, e_bad = _rc.select_k(man, "25", 5, "C3")
    c_c2, kr_c2, f_c2, e_c2 = _rc.select_k(man, "25", 5, "C2")
    ok.append(check("T16 exact-cell selection: C3 refuses an unmeasured cell, uses the measured file otherwise",
                    e_ok is None and f_ok.name == "K_probe_src25_pv6.json"
                    and e_bad is not None and "src25_pv5" in e_bad
                    and e_c2 is None and kr_c2 is None and f_c2.name == "K_matrix.json",
                    f"{len(reg)} registered cells; C3 src25_pv6 -> {f_ok.name if f_ok else None}; "
                    f"C3 src25_pv5 refused: {e_bad is not None}; C2 src25_pv5 -> {f_c2.name}"))

    # ---- T17: decision B - the as-built anchor runs C0 and C1 only --------
    blocked = [k for k in ("C2", "C3", "C3a", "C3b", "C3c", "C3d") if _rc.scenario_error(k, "stiff")]
    allowed = [k for k in ("C0", "C1") if _rc.scenario_error(k, "stiff") is None]
    weak_ok = all(_rc.scenario_error(k, s) is None for k in ("C2", "C3") for s in ("25", "15", "7"))
    ok.append(check("T17 decision B: C2/C3 refused on the as-built anchor, allowed on weak sources",
                    len(blocked) == 6 and allowed == ["C0", "C1"] and weak_ok,
                    f"refused at stiff: {blocked}; allowed at stiff: {allowed}"))

    # ---- T18: run window (R7) -------------------------------------------
    w1, w2, ws = _rc.window(1, False), _rc.window(2, False), _rc.window(1, True)
    try:
        _rc.window(2, True)
        excl = False
    except ValueError:
        excl = True
    ok.append(check("T18 run window: 1 week, 2 weeks, smoke; smoke + weeks refused",
                    w1 == (8, 11520, 1440, "") and w2 == (15, 21600, 1440, "_w2")
                    and ws == (2, 2880, 1440, "_smoke") and excl,
                    f"1 week {w1}; 2 weeks {w2}; smoke {ws}; smoke+2 weeks refused {excl}"))

    # ---- T9: determinism --------------------------------------------------
    def run_once():
        cc = make(S, K)
        outs = []
        for t in range(300):
            vv = volts(**{"17": 0.875 + 0.002 * math.sin(t / 7)})
            outs.append(cc.decide(vv, t, obs()).log)
        return outs
    ok.append(check("T9 determinism: two identical runs produce identical logs",
                    run_once() == run_once()))

    print("=" * 70)
    print(f"C3 core stub tests: {sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
