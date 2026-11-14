"""test_r14_driver.py - The run driver's own construction of every controller
kind (run_ch5.build_core, sensing_of, the capture rule used by main()),
exercised against the REAL engine loop with the fakes of test_adapter_mock.py.

Tests
  D1 Every kind in run_ch5.CONTROLLERS is built by build_core and completes a
     3-day mock run through ch5_adapter, with the sensing and final-voltage
     capture main() would give it. R17: the block FS kinds are included; C1P
     (block FV) needs a registered schedule and is tested in test_r17.py.
  D2 Configuration of the built cores: C3a-C3d carry their ablation flags;
     C4xF, C4xZ, C4xP, C4xM (R16) and C4OPT carry exactly one change from C4; C4xS
     differs from C4 only in sensing and, following from it, in omitting the
     curtailment restore term (pv_restore False).
  D3 Sensing and capture: C0/C1 none (no capture); C2/C2P/C3* pre by default
     and post on request; C4, C4xF, C4xZ, C4xP, C4xM, C4OPT post; C4xS pre; every
     C4 kind captures final voltages and curtailment (C4xS needs the
     curtailment of the previous minute too).
  D4 Run names: the R11 names are unchanged for January runs with default
     sensing; the period and _sp suffixes appear only where they should.
  D5 Campaign state (review finding 5): a finished run whose name extends
     another (..._w2_feb, ..._w2_sp, ..._w2_rep2) does not make the shorter
     name look partial; the shorter run's own partial files still do.
  D6 Periods (R15): every period starts at minute 0; January keeps the R11
     window exactly (start 0, log from 1440, stop 21600, 15 days, FMUs
     declared to 15 days); feb logs Mon 23 Jan to Sun 5 Feb (FMUs 36 days)
     and jun logs Mon 19 Jun to Sun 2 Jul (FMUs 183 days); every two-week
     run fits its period's declared FMU stop; dec no longer exists.
  D8 Twin check (R15): run_ch5.twin_check passes a healthy mock run and marks
     INVALID a run whose wrapper reports a dead FMU, whose zone temperature
     freezes for 10 minutes or more, or whose Enterprise 1 twin is missing.
  D7 Optional blocks (R15; R16 adds D4M): without --blocks the runner selects
     every block except the plan's optional ones (D4M, TJ2); --blocks TJ2 and
     --blocks D4M select them; status counts required and optional runs
     separately; the G2B plan has 71 required and 16 optional runs and the
     12/24 winter split by cell.
  D9 R16 plan and driver: the plan is bound to CH5-R16; every block DS run
     names as twin the same run made under R15 (block G keeps its R11 twins);
     D4M runs C4xM at the four development cells; --ev-cost-class other than
     1 is refused for every C4 kind and accepted for C3.
"""
from __future__ import annotations

import dataclasses
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    ch5_guard.require(__file__, inputs=("g2b_engine.py", "Fb_Lookup_Table_v4.xlsx"))
import test_adapter_mock as tam  # noqa: E402
import ch5_adapter as ad  # noqa: E402
import run_ch5  # noqa: E402

check, quiet = tam.check, tam.quiet


def build_and_run(kind, sensing_req=None):
    eng = tam.fresh_engine(src_pu=0.97)
    eng.PU_BASE_V_LN = 250.0
    sensing = run_ch5.sensing_of(kind, sensing_req)
    capture = run_ch5.capture_final_for(kind, sensing)                 # the rule main() uses
    h = ad.Hooks()
    h.install(eng, 0.97, capture_final=capture)
    # the fake network is built on K_matrix.json; C3-RLS needs a measured matrix
    # with probe statistics, so it is built on the 7 MVA, PV x1 matrix (construction only)
    kf = HERE / ("K_probe_src7_pv1.json" if kind == "C3RLS" else "K_matrix.json")
    core, K, cfg = run_ch5.build_core(kind, eng, h, tam.M, kf)
    if K is None:
        from vr_c3 import load_k
        K = load_k(HERE / "K_matrix.json")
    ctl = ad.Ch5Controller(kind, eng, h, ad.Features(True, True), core=core, k_matrix=K,
                           log_from_min=eng.LOG_FROM_MIN, sensing=("pre" if sensing == "none" else sensing))
    df = quiet(eng.run_cosim, f"drv_{kind}", ctl, volt_var=kind != "C0")
    return core, cfg, ctl, h, df


def main() -> int:
    ok = []
    built, fails = {}, []
    kinds = [k for k in run_ch5.CONTROLLERS if k != "C1P"]          # R17: C1P in test_r17.py
    for kind in kinds:
        try:
            core, cfg, ctl, h, df = build_and_run(kind)
            built[kind] = (core, cfg, ctl, h, df)
            if len(df) != 2880:
                fails.append(f"{kind}: {len(df)} rows")
        except Exception as e:                                   # pragma: no cover
            fails.append(f"{kind}: {type(e).__name__}: {e}")
    ok.append(check("D1 every controller kind is built by build_core and completes a mock run",
                    not fails, f"{len(built)}/{len(kinds)} kinds; failures {fails}"))

    c4 = {k: built[k][0].c4 for k in run_ch5.C4_KINDS if k in built}
    base = dataclasses.asdict(c4.get("C4"))
    want = {"C4xS": {"pv_restore": False}, "C4xF": {"feedforward": False}, "C4xZ": {"full_sizing": False},
            "C4xP": {"pv_recovery": False}, "C4xM": {"service_last": False}, "C4OPT": {"optimal": True}}
    bad = []
    for k, ch in want.items():
        d = {f: v for f, v in dataclasses.asdict(c4[k]).items() if base[f] != v}
        if d != ch:
            bad.append(f"{k}: {d}")
    c3f = {k: built[k][0].cfg for k in ("C3a", "C3b", "C3c", "C3d")}
    c3ok = (c3f["C3a"].no_locational and c3f["C3b"].no_band and c3f["C3c"].no_refusal and c3f["C3d"].ladder_order)
    c4c3 = dataclasses.asdict(built["C4"][0].cfg) == dataclasses.asdict(built["C3"][0].cfg)
    ok.append(check("D2 configurations: each ablation differs from its parent in exactly its own setting",
                    not bad and c3ok and c4c3 and "c4" in built["C4"][1],
                    f"C4 ablation differences ok: {not bad} {bad}; C3a-d flags {c3ok}; C4's C3 settings = C3's: {c4c3}"))

    sens = {k: (built[k][2].sensing, built[k][3].capture_final) for k in built}
    exp = {"C0": ("pre", False), "C1": ("pre", False), "C2": ("pre", False), "C2P": ("pre", False),
           "C3": ("pre", False), "C4": ("post", True), "C4xS": ("pre", True), "C4xF": ("post", True),
           "C4xZ": ("post", True), "C4xP": ("post", True), "C4xM": ("post", True), "C4OPT": ("post", True)}
    wrong = {k: sens[k] for k in exp if sens.get(k) != exp[k]}
    _, _, ctl_sp, h_sp, _ = build_and_run("C3", "post")
    post_ok = ctl_sp.sensing == "post" and h_sp.capture_final
    names = {"C0": "none", "C1": "none", "C3": "pre", "C4": "post", "C4xS": "pre"}
    so = all(run_ch5.sensing_of(k) == v for k, v in names.items())
    ok.append(check("D3 sensing and capture as main() assigns them", not wrong and post_ok and so,
                    f"mismatches {wrong}; C3 --sensing post -> {ctl_sp.sensing}, capture {h_sp.capture_final}"))

    rt = run_ch5.run_tag
    cases = [(rt("CH5-R11", "C3", 1, "7", 2, False), "CH5R11_C3_pv1_src7_w2"),
             (rt("CH5-R11", "C2P", 6, "25", 1, False), "CH5R11_C2P_pv6_src25"),
             (rt("CH5-R11", "C1", 9, "stiff", 2, False, ev_seed=43, replicate=2), "CH5R11_C1_pv9_srcstiff_w2_evs43_rep2"),
             (rt("CH5-R14", "C3", 1, "7", 2, False, sensing="pre"), "CH5R14_C3_pv1_src7_w2"),
             (rt("CH5-R14", "C3", 1, "7", 2, False, sensing="post"), "CH5R14_C3_pv1_src7_w2_sp"),
             (rt("CH5-R14", "C4", 1, "7", 2, False), "CH5R14_C4_pv1_src7_w2"),
             (rt("CH5-R14", "C4xS", 1, "7", 2, False), "CH5R14_C4xS_pv1_src7_w2"),
             (rt("CH5-R15", "C4", 9, "25", 2, False, period="jun"), "CH5R15_C4_pv9_src25_w2_jun"),
             (rt("CH5-R15", "C2P", 6, "25", 2, False, period="feb", sensing="post"), "CH5R15_C2P_pv6_src25_w2_feb_sp"),
             (rt("CH5-R15", "C0", 1, "7", 1, True, period="feb"), "CH5R15_C0_pv1_src7_smoke_feb")]
    badn = [(a, b) for a, b in cases if a != b]
    ok.append(check("D4 run names: R11 names unchanged; period and _sp suffixes only where due", not badn,
                    f"{len(cases)} cases; wrong {badn}"))
    import tempfile
    import campaign_runner as cr
    out = Path(tempfile.mkdtemp(prefix="r14_state_"))
    base = "CH5R14_C4_pv1_src7_w2"
    for ext in ("_feb", "_sp", "_rep2"):
        (out / f"{base}{ext}_results.csv").write_text("minute\n")
        (out / f"{base}{ext}_meta.json").write_text('{"status": "complete"}')
    s1 = cr.state_of(out, base)
    (out / f"{base}_results.csv").write_text("minute\n")
    s2 = cr.state_of(out, base)
    (out / f"{base}_meta.json").write_text('{"status": "complete"}')
    s3 = cr.state_of(out, base)
    ok.append(check("D5 campaign state: longer names do not make a run look partial", (s1, s2, s3) == ("todo", "partial", "done"),
                    f"with only longer names done: {s1}; own results only: {s2}; own meta complete: {s3}"))
    import datetime as _dt
    W = run_ch5.window
    d0 = _dt.date(2023, 1, 1)
    lab = lambda mnt: f"{d0 + _dt.timedelta(days=mnt // 1440):%a %d %b}"
    want = {"jan": ((15, 21600, 1440, "_w2"), 15, "Mon 02 Jan", "Sun 15 Jan"),
            "feb": ((36, 51840, 31680, "_w2_feb"), 36, "Mon 23 Jan", "Sun 05 Feb"),
            "jun": ((183, 263520, 243360, "_w2_jun"), 183, "Mon 19 Jun", "Sun 02 Jul")}
    bad6 = []
    for per, (win, fd, first, last) in want.items():
        got = W(2, False, per)
        if got != win or run_ch5.start_minute(per) != 0 or run_ch5.fmu_declared_days(per) != fd:
            bad6.append(per)
        if lab(got[2]) != first or lab(got[1] - 1) != last or got[1] > fd * 1440:
            bad6.append(per + " dates")
    r11 = W(1, False, "jan") == (8, 11520, 1440, "") and W(1, True, "jan") == (2, 2880, 1440, "_smoke")
    ok.append(check("D6 periods: start at minute 0; January window = R11; feb and jun windows and FMU stops",
                    not bad6 and r11 and "dec" not in run_ch5.PERIODS,
                    f"problems {bad6}; R11 one-week and smoke windows unchanged: {r11}; periods {list(run_ch5.PERIODS)}"))

    doc = cr.load_plan_doc(HERE / "campaign_plan_g2b.json")
    M15 = dict(tam.M, release=doc["campaign_release"])
    calls = []
    out7 = Path(tempfile.mkdtemp(prefix="r15_opt_"))
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        cr.run_campaign(out7, M15, doc["runs"], executor=lambda a, l: calls.append(a) or 1, dry_run=True, doc=doc)
    sel_default = buf.getvalue()
    n_default = sel_default.count("python run_ch5.py")
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        cr.run_campaign(out7, M15, doc["runs"], blocks={"TJ2"}, dry_run=True, doc=doc)
    n_tj2 = buf.getvalue().count("python run_ch5.py")
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        cr.run_campaign(out7, M15, doc["runs"], blocks={"D4M"}, dry_run=True, doc=doc)
    n_d4m = buf.getvalue().count("python run_ch5.py")
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        cr.status(out7, M15, doc["runs"], doc)
    st = buf.getvalue()
    tj = [r for r in doc["runs"] if r["block"] == "TJ"]
    tj2 = [r for r in doc["runs"] if r["block"] == "TJ2"]
    split = ({(r["source"], r["pv"]) for r in tj} == {("7", 1), ("7", 6)}
             and {(r["source"], r["pv"]) for r in tj2} == {("25", 6), ("25", 9)}
             and all(r["period"] == "jun" for r in tj + tj2) and len(tj) == len(tj2) == 12)
    ok.append(check("D7 optional blocks: default selects 71 required runs, --blocks TJ2 12, --blocks D4M 4; status splits them",
                    n_default == 71 and n_tj2 == 12 and n_d4m == 4 and doc.get("optional_blocks") == ["D4M", "TJ2"]
                    and split and "0/71 required runs complete; optional 0/16" in st
                    and "D4M, TJ2 not selected" in sel_default,
                    f"default {n_default}, TJ2 {n_tj2}, D4M {n_d4m}; split by cell {split}; status line: "
                    f"{[ln for ln in st.splitlines() if 'required' in ln]}"))
    from types import SimpleNamespace
    import numpy as _np
    df8 = built["C1"][4].copy()               # the fake twins settle to a constant; give them a healthy wobble
    df8["sbrc_t_zone"] = 22.0 + 0.5 * _np.sin(df8["minute"] / 37.0)
    df8["ent1_t_zone"] = 23.0 + 0.5 * _np.cos(df8["minute"] / 41.0)
    good = run_ch5.twin_check(df8, {"Simulation_function": SimpleNamespace(), "Simulation_function_E1": SimpleNamespace()})
    dead = run_ch5.twin_check(df8, {"Simulation_function": SimpleNamespace(_fmu_dead=True)})
    fr = df8.copy()
    fr.loc[(fr["minute"] >= 2000) & (fr["minute"] < 2010), "sbrc_t_zone"] = 21.0
    frozen = run_ch5.twin_check(fr, {})
    ms = df8.copy()
    ms.loc[ms["minute"] >= 2500, "ent1_t_zone"] = float("nan")
    missing = run_ch5.twin_check(ms, {})
    ok.append(check("D8 twin check: healthy passes; dead FMU, 10-minute freeze and missing twin are INVALID",
                    good[1] is None and dead[1] and frozen[1] and missing[1]
                    and frozen[0]["frozen_from"] == 2000 and missing[0]["frozen_from"] == 2500,
                    f"healthy {good[1]}; dead -> {str(dead[1])[:40]}...; frozen from {frozen[0].get('frozen_from')}; "
                    f"missing from {missing[0].get('frozen_from')}"))
    runs = doc["runs"]
    ds = [r for r in runs if r["block"] == "DS"]
    twin_ok = all(r.get("twin") == run_ch5.run_tag("CH5-R15", r["controller"], r["pv"], r["source"], r["weeks"],
                                                   False, period=r["period"], sensing=r.get("sensing"))
                  for r in ds) and len(ds) == 8
    g_ok = [r["twin"] for r in runs if r["block"] == "G"] == ["CH5R11_C3_pv1_src7_w2", "CH5R11_C2P_pv1_src7_w2"]
    d4m = [r for r in runs if r["block"] == "D4M"]
    d4m_ok = ({(r["source"], r["pv"]) for r in d4m} == {("7", 1), ("7", 6), ("25", 6), ("25", 9)}
              and all(r["controller"] == "C4xM" and r["period"] == "jan" and r["weeks"] == 2 for r in d4m))
    refused, accepted = [], None
    saved_argv = sys.argv
    try:
        for k in run_ch5.C4_KINDS:
            sys.argv = ["run_ch5.py", "--controller", k, "--source", "7", "--pv-scale", "1", "--ev-cost-class", "0"]
            with contextlib.redirect_stderr(io.StringIO()):
                try:
                    run_ch5.parse_args()
                except SystemExit:
                    refused.append(k)
        sys.argv = ["run_ch5.py", "--controller", "C3", "--source", "7", "--pv-scale", "1", "--ev-cost-class", "0"]
        accepted = run_ch5.parse_args().ev_cost_class == 0
    finally:
        sys.argv = saved_argv
    ok.append(check("D9 R16 plan: bound to CH5-R16; DS twins are the R15 runs; D4M = C4xM at four cells; "
                    "--ev-cost-class refused for C4 kinds",
                    doc["campaign_release"] == "CH5-R16" and twin_ok and g_ok and d4m_ok
                    and refused == list(run_ch5.C4_KINDS) and accepted,
                    f"release {doc['campaign_release']}; DS twins ok {twin_ok}; G twins ok {g_ok}; D4M ok {d4m_ok}; "
                    f"refused for {len(refused)}/{len(run_ch5.C4_KINDS)} C4 kinds; C3 accepted {accepted}"))
    print("=" * 74)
    print(f"R14 driver construction (real engine loop, fake network): {sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
