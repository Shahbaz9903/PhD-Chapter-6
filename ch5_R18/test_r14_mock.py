"""test_r14_mock.py - Integration tests of the R14 additions against the REAL
g2b_engine.run_cosim loop, with the fakes of test_adapter_mock.py (fake
network = base + K x injections, fake twins, fake PV and responsive loads;
BESSController, EVFleetModel, _apply_inverter_control and the minute loop are
the engine's own). Runs in a few minutes.

Tests
  N1 Post sensing: at every minute after the first, the voltages the core
     reads (vin_*) are exactly the engine's logged final voltages (v_*) of
     the previous minute; only the first simulated minute falls back to the
     step-5 voltages.
  N2 Curtailment capture (H4): the per-bus curtailment C4 receives at minute
     t sums to the engine's logged pv_curtail_kw at t-1, and is non-zero in
     some minutes.
  N3 Test periods from 1 January (R15): a smoke run of the summer test
     period (run_ch5.window, run_ch5.fmu_declared_days) runs the loop from
     minute 0, initialises the twins at 0 with the FMU stop declared 36 days
     later, logs exactly its logged day (Mon 23 Jan 2023), classifies the
     minutes as summer, and keeps TOU discharge inside weekday peaks (plus
     the TOU command's own ramp-down after 22:00, at most 15 minutes). The
     engine's real EV generator gives the same June profile whatever the
     horizon (SIM_DAYS = stop day is safe).
  N10 Winter code path: C3 and C4 run through the adapter on two June days
     with the real F_b surface (the fake twins accept any start; real runs
     start at 0). Every logged minute is classified winter, both surfaces
     (SBRC and Enterprise 1) are queried with the winter season, and both
     runs complete and engage. Enterprise 1 (R15 review): C3 is refused for
     duration in winter (60-minute rows do not exist); C4 follows its
     ent1_duration_retry setting (refused if False, offered at 120 minutes if
     True).
  N4 C4 end to end (real F_b surface, thermal levers enabled): engages; the
     dispatch-accuracy log confirms the sign conventions (dv_pred = dv_meas
     within the fake's solver noise); in continuing UNDERVOLTAGE minutes the
     realised final voltage at the worst bus equals what C4 planned
     (223 V minus its logged residual) up to the plant's change in the
     one-minute sensing delay. Minutes at the dip edges (17:00, 23:00) and minutes
     whose battery command the SoC clip changed are excluded and counted.
  N5 C4-OPT end to end: every engaged minute is solved to optimality (no
     greedy fallback); decide() timing is reported.
  N6 Ablations through the adapter: C4xS reads the step-5 voltages and its PV
     requirement has no curtailment restore term (the step-5 voltage already
     carries the uncurtailed PV); C4xF never shapes; C4xP never enters
     PV_RECOVERY; C4xZ logs C3's severity.
  N7 PV recovery. (a) With the engine's battery fleet, as in the R11 PV x9
     run, the PV-bus batteries are full when curtailment starts and this
     fake's Chapter 4 matrix has almost no cross-bus sensitivity, so C4 has
     no lever: reported, not asserted. (b) Fixture with headroom: SBRC is
     declared without local PV (has_pv False, SoC 30 % at start), so the
     TOU rule does not fill it from local surplus. C4 then charges in the
     lowering direction only (every allocated battery at or below its shaped
     schedule, SBRC thermal action only pre-cooling) and curtails less PV
     energy than C4xP on the same fixture. (The fixture also gives SBRC a
     60 MWh store, because the TOU rule otherwise fills it from the
     off-peak campus excess before 07:00, as in the R11 run.)
  N8 Determinism: two C4 runs identical (engine and side log).
  N11 (R16) Storage before service curtailment through the real engine loop.
     The fake network's Chapter 4 matrix gives the EV chargers and the SBRC
     battery the same sensitivity at bus 17, where the one-class order
     already takes the battery first. The test therefore raises the EV
     sensitivity at buses 16 and 17 to 1.16 x the battery's (the ratio
     measured at 7 MVA, PV x1) in the plant and in the controllers, then
     restores the matrix. (a) Moderate evening event (source 0.985 pu): C4
     curtails at most half the EV energy C4xM curtails, discharges more
     battery energy above schedule, and its lowest voltage is within 0.25 V
     of C4xM's. (b) Saturated event (source 0.97 pu, every lever used):
     reported, not asserted. Battery-first can empty the battery before the
     deepest minutes, which the one-class order avoids by spending EV first.
     (c) The adapter passes each battery's remaining energy, so C4's depletion
     taper acts in the saturated run (c4_taper_kw non-empty in some minute);
     C4xM never tapers.
  N9 Carry-over (needs --prev <R13 release folder>): C0, C2, C3, C3d and C2P
     with pre sensing give identical engine results and side logs under the
     R13 and the R14 adapter. Skipped, and reported as skipped, without --prev.

Usage: python test_r14_mock.py [--prev <folder holding the R13 ch5_adapter.py>]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    M = ch5_guard.require(__file__, inputs=("g2b_engine.py", "Fb_Lookup_Table_v4.xlsx"))
import test_adapter_mock as tam  # noqa: E402
import ch5_adapter as ad  # noqa: E402
import run_ch5  # noqa: E402
from vr_c3 import C3Config  # noqa: E402
from vr_c4 import C4Controller, C4Config  # noqa: E402
from vr_frontend import FrontEndConfig, ConditioningConfig  # noqa: E402
from fb_query import FbSurface  # noqa: E402

V = 250.0
FE = lambda: FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
check, quiet = tam.check, tam.quiet
_SURF = {}


def surface():
    if "s" not in _SURF:
        _SURF["s"] = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", tam.M))
    return _SURF["s"]


def c4_core(kind="C4"):
    c4 = C4Config(feedforward=kind != "C4xF", full_sizing=kind != "C4xZ",
                  pv_recovery=kind != "C4xP", optimal=kind == "C4OPT",
                  pv_restore=run_ch5.sensing_of(kind) == "post", service_last=kind != "C4xM")
    return C4Controller(C3Config(), c4, FE(), ConditioningConfig(), surface(), tam.K)


def run(kind, src_pu=0.97, pv_scale=6.0, core=None, sensing=None, adapter_mod=None,
        pv_high=False, engine_setup=None):
    eng = tam.fresh_engine(pv_scale=pv_scale, src_pu=src_pu)
    if pv_high:                                   # push the PV buses into volt-watt at midday
        eng.OpenDSSWrapper.base_pu = dict(eng.OpenDSSWrapper.base_pu, **{"17": 0.972, "16": 0.97})
    if engine_setup:
        engine_setup(eng)
    A = adapter_mod or ad
    sensing = sensing or run_ch5.sensing_of(kind)
    h = A.Hooks()
    if adapter_mod is None:
        h.install(eng, src_pu, capture_final=(sensing == "post" or kind in run_ch5.C4_KINDS))
        ctl = A.Ch5Controller(kind, eng, h, A.Features(True, True), core=core, k_matrix=tam.K,
                              log_from_min=eng.LOG_FROM_MIN,
                              sensing="pre" if sensing == "none" else sensing)
    else:                                         # the previous release's adapter
        h.install(eng, src_pu)
        ctl = A.Ch5Controller(kind, eng, h, A.Features(True, True), core=core, k_matrix=tam.K,
                              log_from_min=eng.LOG_FROM_MIN)
    df = quiet(eng.run_cosim, f"r14_{kind}", ctl, volt_var=kind not in ("C0",))
    return eng, ctl, df, pd.DataFrame(ctl.rows)


def same_frame(x, y):
    return list(x.columns) == list(y.columns) and len(x) == len(y) and all(
        bool(((x[c] == y[c]) | (x[c].isna() & y[c].isna())).all()) for c in x.columns)


def c3_core():
    return tam.c3_core(None)


def c2p_core(h_twin):
    from vr_c2 import LadderConfig
    from vr_c2plus import C2PlusController
    return C2PlusController(LadderConfig(background_rule="tou_shadow"), FE(), ConditioningConfig(),
                            zone_temps=lambda: [h_twin().get("SBRC", {}).get("T_zone_C"),
                                                h_twin().get("Ent1", {}).get("T_zone_C")])


def main(prev=None) -> int:
    ok = []
    buses = list(tam.ENG.MONITOR_BUSES) if tam.ENG else ["2", "4", "10", "11", "12", "13", "14", "16", "17"]

    # N1 ----------------------------------------------------------------
    eng, ctl, df, log = run("C3", core=c3_core(), sensing="post")
    buses = list(eng.MONITOR_BUSES)
    d = df.set_index("minute")
    lg = log.set_index("minute")
    worst, n = 0.0, 0
    for m in lg.index[1:]:
        for b in buses:
            worst = max(worst, abs(lg.at[m, f"vin_{b}"] - d.at[m - 1, f"v_{b}"]))
            n += 1
    ok.append(check("N1 post sensing: core reads the previous minute's final voltages",
                    n > 1000 and worst == 0.0 and ctl.n_sensing_fallback == 1,
                    f"{n} bus-minutes, largest difference {worst:.1e} pu; first-minute fallbacks "
                    f"{ctl.n_sensing_fallback}"))

    # N2 / N7 -----------------------------------------------------------
    eng, ctl, df, log = run("C4", core=c4_core("C4"), pv_high=True)
    d = df.set_index("minute")
    lg = log.set_index("minute")
    ccols = [c for c in log.columns if c.startswith("curt_in_bus")]
    tot_in = lg[ccols].fillna(0.0).sum(axis=1) if ccols else pd.Series(0.0, index=lg.index)
    diffs = [abs(tot_in.at[m] - d.at[m - 1, "pv_curtail_kw"]) for m in lg.index[1:]]
    n_pos = int((tot_in > 1e-6).sum())
    ok.append(check("N2 curtailment capture: per-bus curtailment at t sums to the engine's pv_curtail_kw at t-1",
                    n_pos > 10 and max(diffs) < 1e-9,
                    f"{n_pos} minutes with curtailment; largest difference {max(diffs):.1e} kW; "
                    f"buses {sorted(c[11:-3] for c in ccols)}"))
    e_c4 = float(df["pv_curtail_kw"].sum()) / 60.0
    socs = df.loc[df["pv_curtail_kw"] > 1, ["bess_sbrc_soc", "bess_mikecodd_soc", "bess_iaccel_soc"]]
    n_pvr_a = int((log["state"] == "PV_RECOVERY").sum())
    _, _, dfp, logp = run("C4xP", core=c4_core("C4xP"), pv_high=True)
    e_xp = float(dfp["pv_curtail_kw"].sum()) / 60.0

    def headroom(e):
        import copy as _c
        e.BESS_CONFIGS = _c.deepcopy(e.BESS_CONFIGS)
        e.BESS_CONFIGS[0]["has_pv"] = False
        e.BESS_CONFIGS[0]["soc_init_pct"] = 30.0
        e.BESS_CONFIGS[0]["kwh_rated"] = 60000.0      # off-peak campus-excess charging cannot fill it
    _, _, dh, lh = run("C4", core=c4_core("C4"), pv_high=True, engine_setup=headroom)
    _, _, dhp, _ = run("C4xP", core=c4_core("C4xP"), pv_high=True, engine_setup=headroom)
    pvr = lh[lh["state"] == "PV_RECOVERY"]
    n_pvr, n_act, bad = len(pvr), 0, 0
    for _, r in pvr.iterrows():
        al = json.loads(r["c3_alloc"])
        s = json.loads(r["c4_s_kw"])
        for key in al:
            lever = key.split("|")[0]
            if lever.startswith("bess:"):
                u = lever.split(":", 1)[1]
                n_act += 1
                bad += int(r[f"bess_{u.lower()}_pre_clip_kw"] > s[u] + 1e-6)
        bad += int(r.get("sbrc_mode", 3) > 3)
    eh, ehp = float(dh["pv_curtail_kw"].sum()) / 60.0, float(dhp["pv_curtail_kw"].sum()) / 60.0
    ok.append(check("N7 PV recovery: lowering direction only; with headroom, less curtailment than C4xP",
                    n_pvr > 0 and n_act > 0 and bad == 0 and eh < ehp,
                    f"(b) PV_RECOVERY minutes {n_pvr}, battery allocations {n_act}, wrong-direction {bad}; "
                    f"curtailed C4 {eh:.1f} vs C4xP {ehp:.1f} kWh. (a, info) engine fleet: C4 {e_c4:.1f} vs "
                    f"C4xP {e_xp:.1f} kWh, {n_pvr_a} PV_RECOVERY minutes, median SoC of PV-bus batteries "
                    f"while curtailing {socs.median().round(1).to_dict()}"))
    pvr_bad = int((logp["state"] == "PV_RECOVERY").sum()) + int(
        logp["c4_r_pv_v"].map(lambda s: bool(json.loads(s))).sum())

    # N3 ----------------------------------------------------------------
    days, stop, log_from, suf = run_ch5.window(1, True, "feb")
    start = run_ch5.start_minute("feb")
    fdays = run_ch5.fmu_declared_days("feb")
    rec = {}

    def setup(e):
        e.SIM_DAYS, e.STOP_TIME_MIN, e.LOG_FROM_MIN = days, stop, log_from
        e.START_TIME_MIN = start
        rec["h"] = ad.install_horizon_fixes(e, fmu_days=fdays)
        base = e.FMUDualBuilding

        class Rec(base):
            def initialize(self_, t0, t1):
                rec.setdefault("init", []).append((t0, t1))
        e.FMUDualBuilding = Rec
    eng, ctl, df, log = run("C3", core=c3_core(), engine_setup=setup)
    peak = df["minute"].map(lambda mm: eng.is_tou_peak(int(mm)))
    tou_dis = df[[c for c in df.columns if c.endswith("_mode") and c.startswith("bess_")]] \
        .apply(lambda r: (r == "TOU_DISCH").any(), axis=1)
    off = df.loc[tou_dis & ~peak, "minute"].astype(int).tolist()
    off_far = [mm for mm in off if not any(eng.is_tou_peak(mm - j) for j in range(1, 16))]
    n_states = sum(sum(v.values()) for v in ctl.state_minutes.values())
    init_ok = rec.get("init") and all(t0 == 0.0 and t1 == fdays * 86400.0 for t0, t1 in rec["init"])
    seasons = {ad.Ch5Controller._season(int(m)) for m in df["minute"]}
    jd = run_ch5.window(2, False, "jun")[0]
    ev_a = eng.EVFleetModel(n_days=jd)
    ev_b = eng.EVFleetModel(n_days=jd + 10)
    jlo = run_ch5.window(2, False, "jun")[2]
    ev_same = all(ev_a.get_uncontrolled_power(m) == ev_b.get_uncontrolled_power(m)
                  for m in range(jlo, jd * 1440))
    ok.append(check("N3 summer test period from 1 January: loop from minute 0, logs Mon 23 Jan 2023",
                    start == 0 and df["minute"].iloc[0] == log_from == 22 * 1440 and df["minute"].iloc[-1] == stop - 1
                    and len(df) == 1440 and n_states == stop and init_ok
                    and seasons == {"summer"} and int((tou_dis & peak).sum()) > 0
                    and not off_far and ev_same and suf == "_smoke_feb",
                    f"minutes {df['minute'].iloc[0]}-{df['minute'].iloc[-1]} ({len(df)} rows), loop minutes "
                    f"{n_states}; FMU init {rec.get('init', [None])[0]}; seasons {seasons}; "
                    f"TOU discharge peak {int((tou_dis & peak).sum())}, ramp-down after peak {len(off) - len(off_far)}, "
                    f"elsewhere {len(off_far)}; June EV profile horizon-independent {ev_same}"))

    # N10 ---------------------------------------------------------------
    def june(e):
        e.START_TIME_MIN, e.LOG_FROM_MIN = 168 * 1440, 169 * 1440
        e.SIM_DAYS, e.STOP_TIME_MIN = 171, 171 * 1440
    res10, ent10 = {}, {}
    for kind, core in (("C3", c3_core()), ("C4", c4_core("C4"))):
        seen, e1 = [], []
        o_s, o_e = core.surface.query_sbrc, core.surface.query_ent1

        def q(season, *a_, _o=o_s, _s=seen, **k_):
            _s.append(season)
            return _o(season, *a_, **k_)

        def qe(season, *a_, _o=o_e, _s=seen, _e=e1, **k_):
            _s.append(season)
            r_ = _o(season, *a_, **k_)
            _e.append((k_.get("duration_min", 60.0), bool(r_.refused), "not sampled" in (r_.reason or "")))
            return r_
        core.surface.query_sbrc, core.surface.query_ent1 = q, qe
        _, c10, d10, l10 = run(kind, core=core, engine_setup=june)
        core.surface.query_sbrc, core.surface.query_ent1 = o_s, o_e
        res10[kind] = (len(d10), {ad.Ch5Controller._season(int(m)) for m in d10["minute"]},
                       sorted(set(seen)), int((l10["state"] == "UNDERVOLTAGE").sum()))
        ent10[kind] = e1
    ok10 = all(n == 2880 and s == {"winter"} and q == ["winter"] and uvm > 0 for n, s, q, uvm in res10.values())
    retry = C4Config().ent1_duration_retry
    e60 = {k: [x for x in v if x[0] == 60.0] for k, v in ent10.items()}
    e120 = {k: [x for x in v if x[0] == 120.0] for k, v in ent10.items()}
    ent_ok = (len(e60["C3"]) > 0 and all(r and ns for _, r, ns in e60["C3"]) and not e120["C3"]
              and all(r and ns for _, r, ns in e60["C4"])
              and ((not retry and not e120["C4"]) or (retry and any(not r for _, r, _n in e120["C4"]))))
    ok.append(check("N10 winter code path: C3 and C4 complete on June days; surfaces queried for winter; "
                    "Enterprise 1 as configured",
                    ok10 and ent_ok,
                    "; ".join(f"{k}: {n} rows, seasons {s}, surface seasons {q}, UNDERVOLTAGE min {u}"
                              for k, (n, s, q, u) in res10.items())
                    + "; Ent1 queries at 60/120 min (offered): "
                    + ", ".join(f"{k} {len(e60[k])}/{len(e120[k])} ({sum(1 for _, r, _n in e120[k] if not r)})"
                                for k in ent10) + f"; C4 ent1_duration_retry {retry}"))

    # N4 ----------------------------------------------------------------
    eng, ctl, df, log = run("C4", core=c4_core("C4"))
    d = df.set_index("minute")
    rel = []
    for c in [c for c in log.columns if c.startswith("dv_pred_")]:
        bus = c[8:]
        p, mm = log[c], log[f"dv_meas_{bus}"]
        sel = p.abs() >= 0.1 / V
        if sel.any():
            rel.extend(((mm[sel] - p[sel]) / p[sel]).abs().tolist())
    rel = np.array(rel)
    uv = log["state"] == "UNDERVOLTAGE"
    vfin = df.set_index("minute")
    clipcols = [c for c in log.columns if c.endswith("_clip_kw") and not c.endswith("_pre_clip_kw")]
    err, held, excl = [], 0, {"dip edges 17:00/23:00": 0, "soc clip": 0}
    for i in range(1, len(log)):
        if not (uv.iat[i] and uv.iat[i - 1]):
            continue
        m = int(log["minute"].iat[i])
        if min(abs((m % 1440) / 60.0 - 17.0), abs((m % 1440) / 60.0 - 23.0)) < 2.5 / 60:
            excl["dip edges 17:00/23:00"] += 1
            continue
        if any(abs(log[c].iat[i]) > 1e-6 for c in clipcols):
            excl["soc clip"] += 1
            continue
        need = json.loads(log["c3_need"].iat[i])
        resid = json.loads(log["c3_residual"].iat[i])
        b = max(need, key=need.get)
        planned = 223.0 - max(0.0, resid.get(b, 0.0))
        realised = vfin.at[m, f"v_{b}"] * V
        err.append(realised - planned)
        held += int(realised >= 223.0 - 0.1)
    err = np.array(err)
    ok.append(check("N4 C4 end to end: engages, sign conventions hold, realised voltage = planned voltage",
                    int(uv.sum()) > 20 and len(rel) > 50 and np.median(rel) < 0.005 and rel.max() < 0.02
                    and len(err) > 50 and np.median(np.abs(err)) < 0.05 and np.percentile(np.abs(err), 95) < 0.5,
                    f"{int(uv.sum())} UNDERVOLTAGE min; dv_pred median rel err {100 * np.median(rel):.3f} %; "
                    f"realised - planned over {len(err)} continuing minutes: median {np.median(err):+.3f} V, "
                    f"p95 |.| {np.percentile(np.abs(err), 95):.3f} V, max |.| {np.abs(err).max():.3f} V; "
                    f"held >= 222.9 V {held}; excluded {excl}; states {dict(log['state'].value_counts())}"))

    # N5 ----------------------------------------------------------------
    core = c4_core("C4OPT")
    eng, ctl, df, log = run("C4OPT", core=core)
    eng_min = log[log["state"].isin(["UNDERVOLTAGE", "PV_RECOVERY"])]
    st = eng_min["c4_opt_status"].value_counts().to_dict()
    tm = ctl.decide_timing()
    ok.append(check("N5 C4-OPT end to end: every engaged minute solved to optimality",
                    len(eng_min) > 20 and core.n_opt_fail == 0 and set(st) <= {"optimal", "no need"},
                    f"{len(eng_min)} engaged minutes, statuses {st}; decide() mean {tm.get('mean_ms')} ms, "
                    f"p99 {tm.get('p99_ms')} ms, max {tm.get('max_ms')} ms"))

    # N6 ----------------------------------------------------------------
    _, cs, _, ls = run("C4xS", core=c4_core("C4xS"), pv_high=True)
    _, _, _, lf = run("C4xF", core=c4_core("C4xF"))
    _, _, _, lz = run("C4xZ", core=c4_core("C4xZ"))
    xs_err, xs_n = 0.0, 0
    for _, r in ls.iterrows():
        rp, vu = json.loads(r["c4_r_pv_v"]), json.loads(r["c4_vunc_v"])
        for b, x in rp.items():
            xs_err = max(xs_err, abs(x - max(0.0, vu[b] - 245.5)))
            xs_n += x > 0
    xs_ok = (not any(c.startswith("vin_") for c in ls.columns) and cs.sensing == "pre"
             and xs_n > 0 and xs_err < 2e-4)
    xf_ok = bool((lf["c4_ff_alpha"] == 1.0).all()) and float(lf["c4_ff_req_kw"].abs().max()) == 0.0
    xz_ok = float(lz["c4_severity_c3"].max()) > 0.0
    ok.append(check("N6 ablations through the adapter (xS pre sensing, xF unshaped, xP no PV requirement, "
                    "xZ C3 sizing)", xs_ok and xf_ok and xz_ok and pvr_bad == 0,
                    f"xS {xs_ok} (pre sensing; r_pv = V_unc - 245.5 V without restore over {xs_n} bus-minutes, "
                    f"max deviation {xs_err:.1e} V), xF {xf_ok}, xP violations {pvr_bad}, xZ max severity "
                    f"{float(lz['c4_severity_c3'].max()):.2f}"))

    # N8 ----------------------------------------------------------------
    _, _, da, la = run("C4", core=c4_core("C4"))
    _, _, db, lb = run("C4", core=c4_core("C4"))
    ok.append(check("N8 determinism: two C4 runs identical (engine and side log)",
                    same_frame(da, db) and same_frame(la, lb)))

    # N11 (R16) ---------------------------------------------------------
    import copy as _copy
    saved_k = tam.K
    kmod = _copy.deepcopy(saved_k)
    for b in ("16", "17"):
        kmod["K"][b]["ev"] = 1.16 * kmod["K"][b]["bess:SBRC"]
    units = ["sbrc", "mikecodd", "scispace", "iaccel", "aiim", "central", "ent1"]
    n11 = {}
    tam.K = kmod
    try:
        for src in (0.985, 0.97):
            for kind in ("C4", "C4xM"):
                _, _, dfn, lgn = run(kind, src_pu=src, core=c4_core(kind))
                dd, ll = dfn.set_index("minute"), lgn.set_index("minute")
                vmin = dfn[[c for c in dfn.columns if c.startswith("v_")]].min(axis=1) * V
                up = sum((dd[f"bess_{u}_kw"] - ll[f"bess_{u}_bg_kw"]).clip(lower=0) for u in units)
                n11[(kind, src)] = {"ev": float((dfn.ev_uncontrolled_kw - dfn.ev_actual_kw).sum()) / 60.0,
                                    "bess": float(up.sum()) / 60.0, "vmin": float(vmin.min()),
                                    "lt222": int((vmin < 222.0).sum()),
                                    "taper": int((lgn["c4_taper_kw"].fillna("{}") != "{}").sum())}
    finally:
        tam.K = saved_k
    a, b = n11[("C4", 0.985)], n11[("C4xM", 0.985)]
    sa, sb = n11[("C4", 0.97)], n11[("C4xM", 0.97)]
    ok.append(check("N11 storage before service curtailment through the engine loop (EV sensitivity raised "
                    "to the measured ratio)",
                    b["ev"] > 1.0 and a["ev"] <= 0.5 * b["ev"] and a["bess"] > b["bess"]
                    and abs(a["vmin"] - b["vmin"]) <= 0.25 and sa["taper"] > 0 and sb["taper"] == 0,
                    f"(a) EV not delivered C4 {a['ev']:.1f} vs C4xM {b['ev']:.1f} kWh; battery above schedule "
                    f"{a['bess']:.1f} vs {b['bess']:.1f} kWh; lowest V {a['vmin']:.3f} vs {b['vmin']:.3f}; "
                    f"minutes < 222 V {a['lt222']} vs {b['lt222']}. (b, info) saturated: EV {sa['ev']:.1f} vs "
                    f"{sb['ev']:.1f} kWh; lowest V {sa['vmin']:.3f} vs {sb['vmin']:.3f}. (c) minutes with a taper: "
                    f"C4 {sa['taper']}, C4xM {sb['taper']}"))

    # N9 ----------------------------------------------------------------
    if prev:
        spec = importlib.util.spec_from_file_location("ch5_adapter_prev", str(Path(prev) / "ch5_adapter.py"))
        A0 = importlib.util.module_from_spec(spec)
        sys.modules["ch5_adapter_prev"] = A0           # dataclasses need the module registered
        spec.loader.exec_module(A0)
        res = []
        for kind in ("C0", "C2", "C3", "C3d", "C2P"):
            holder = {}

            def mk():
                if kind == "C3":
                    return c3_core()
                if kind == "C3d":
                    return tam.c3_core(None, ladder_order=True)
                if kind == "C0":
                    return None
                if kind == "C2":
                    from vr_c2 import C2Controller, LadderConfig
                    return C2Controller(LadderConfig(background_rule="tou_shadow"), FE(), ConditioningConfig(),
                                        zone_temps=lambda: [holder["h"].twin.get("SBRC", {}).get("T_zone_C"),
                                                            holder["h"].twin.get("Ent1", {}).get("T_zone_C")])
                return c2p_core(lambda: holder["h"].twin if "h" in holder else {})
            # the C2P core reads zone temperatures through the hooks object
            e0, c0, d0, l0 = _run_with_holder(kind, mk, holder, A0)
            e1, c1, d1, l1 = _run_with_holder(kind, mk, holder, None)
            res.append((kind, same_frame(d0, d1), same_frame(l0, l1), len(d0)))
        ok.append(check("N9 carry-over: R13 and R14 adapters identical for C0, C2, C3, C3d and C2P with pre sensing",
                        all(a and b for _, a, b, _ in res),
                        "; ".join(f"{k}: engine {a}, side log {b} ({n} rows)" for k, a, b, n in res)))
    else:
        print("SKIP  N9 carry-over: pass --prev <folder with the R13 ch5_adapter.py> to run it")

    print("=" * 74)
    print(f"R14 adapter integration (real engine loop, fake network): {sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


def _run_with_holder(kind, mk, holder, A0):
    """Like run(), but lets the C2P core read the hooks object it is wired to."""
    eng = tam.fresh_engine(pv_scale=6.0, src_pu=0.97)
    A = A0 or ad
    h = A.Hooks()
    holder["h"] = h
    if A0 is None:
        h.install(eng, 0.97, capture_final=False)
        ctl = A.Ch5Controller(kind, eng, h, A.Features(True, True), core=mk(), k_matrix=tam.K,
                              log_from_min=eng.LOG_FROM_MIN, sensing="pre")
    else:
        h.install(eng, 0.97)
        ctl = A.Ch5Controller(kind, eng, h, A.Features(True, True), core=mk(), k_matrix=tam.K,
                              log_from_min=eng.LOG_FROM_MIN)
    df = quiet(eng.run_cosim, f"n9_{kind}", ctl, volt_var=kind != "C0")
    return eng, ctl, df, pd.DataFrame(ctl.rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prev", default=None, help="folder holding the previous release's ch5_adapter.py")
    sys.exit(main(ap.parse_args().prev))
