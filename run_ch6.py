"""run_ch6.py: make one registered Chapter 6 run that needs no planner (drop A: arms C4 and C4R).

    python run_ch6.py --check                 verify the release, the Chapter 5 files and the inputs; no simulation
    python run_ch6.py --run <matrix name>     make the run (refused if its files exist; nothing is overwritten)

How it works. The Chapter 5 release CH5-R18 is shipped unchanged in the folder ch5_R18 and does the
run: its driver run_ch5.py, its adapter and its C4. This script only
  1. verifies this release (ch6_guard) and lets the Chapter 5 guard verify its own 90 files;
  2. tells the Chapter 5 guard that the inputs (g2b_engine.py, the network, the tables) are in the
     folder above this one, where they have always been; every input is still hash-checked;
  3. adds the Chapter 6 windows to the driver's period table (D, U1 and U4 equal jan, feb and jun);
  4. names the run by the Chapter 6 matrix;
  5. for C4R, replaces the engine's TOU battery schedule by the C4R schedule (ch6_c4r.py);
  6. adds a "ch6" block to the run's metadata.
g2b_engine.py and every Chapter 5 file stay byte for byte as released.
"""
import argparse
import hashlib
import json
import time
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
R18 = os.path.join(ROOT, "ch5_R18")
INPUT_ROOT = os.path.dirname(ROOT)                 # the folder that holds g2b_engine.py
SELECTION = "CH6R1_selection.json"
CH5_MANIFEST_SHA256 = "a7b14e96735829f04bbe2115468d36018ddefb67fe21737c1da2fcdaf3057d48"

import ch6_guard                                    # noqa: E402
import ch6_runs                                     # noqa: E402
from ch6_fortnights import ALL                      # noqa: E402

_LABEL = {"D": "Mon 2 Jan 2023", "W": "Mon 16 Jan 2023", "U1": "Mon 23 Jan 2023", "U2": "Mon 20 Feb 2023",
          "U3": "Mon 17 Apr 2023", "U4": "Mon 19 Jun 2023", "U5": "Mon 14 Aug 2023"}


def periods():
    """Chapter 6 windows in the Chapter 5 driver's form: (first logged day, label, name suffix,
    declared FMU stop in days = the window's last simulated day)."""
    out = {}
    for k, lab in _LABEL.items():
        w = ALL[k]
        out[k] = (w["start_min"] // 1440, lab, "_" + k, w["end_min"] // 1440)
    return out


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_ch5():
    """Import the Chapter 5 guard and driver from ch5_R18, with inputs looked up in INPUT_ROOT."""
    from pathlib import Path
    if _sha(os.path.join(R18, "ch5_manifest.json")) != CH5_MANIFEST_SHA256:
        print("[ch6] ABORT: ch5_R18/ch5_manifest.json is not the CH5-R18 manifest")
        raise SystemExit(2)
    if R18 not in sys.path:
        sys.path.insert(0, R18)
    import ch5_guard

    def find_input(name, m):
        spec = m["inputs"].get(name)
        if spec is None:
            return None, "%s is not a registered input of %s" % (name, m["release"])
        tried = []
        for sub in spec["search"]:
            p = Path(INPUT_ROOT) / name if sub == "." else Path(INPUT_ROOT) / sub / name
            tried.append(str(p))
            if p.is_file():
                got = ch5_guard.sha256(p)
                if got != spec["sha256"]:
                    return None, "%s has sha256 %s..., expected %s... (%s)" % (
                        p, got[:12], spec["sha256"][:12], spec["what"])
                return p, ""
        return None, "not found in %s (%s)" % ("; ".join(tried), spec["what"])

    ch5_guard.find_input = find_input
    import run_ch5
    run_ch5.PERIODS.update(periods())
    return ch5_guard, run_ch5


def campaign_build(man):
    """True for a release build (tagged, and not a development snapshot such as CH6-R1.dev6)."""
    return ".dev" not in str(man.get("version", ".dev")) and not man.get("dev_build", False)


def read_selection(out_dir):
    p = os.path.join(out_dir, SELECTION)
    if not os.path.isfile(p):
        return {}
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def resolve(r, selection):
    """(target V, C4R setting or None) of a matrix run; aborts if a needed selection is missing."""
    target, setting = r["target"], None
    if target == "sel":
        try:
            target = int(selection[r["arm"]]["target"])
        except Exception:
            print("[ch6] ABORT: %s needs the selected target of %s; run ch6_select.py first" % (r["name"], r["arm"]))
            raise SystemExit(2)
    if r["arm"] == "C4R":
        if r["variant"].startswith("setting"):
            setting = int(r["variant"][len("setting"):])
        else:
            try:
                setting = int(selection["C4R"]["setting"])
            except Exception:
                print("[ch6] ABORT: %s needs C4R's selected setting; run ch6_select.py c4r-setting first" % r["name"])
                raise SystemExit(2)
    return int(target), setting


def check(man):
    """Everything short of a simulation."""
    ch5_guard, run_ch5 = load_ch5()
    m = ch5_guard.require(os.path.join(R18, "run_ch5.py"),
                          inputs=("g2b_engine.py", "vr_config_week.py", "Innovation Campus.dss",
                                  "Fb_Lookup_Table_v4.xlsx"))
    cosim = run_ch5.load_module("g2b_engine", ch5_guard.input_path("g2b_engine.py", m))
    import ch6_c4r
    import test_ch6_dropa
    n = test_ch6_dropa.engine_equivalence(cosim)
    print("[ch6] C4R schedule equals the engine's TOU schedule when its three rules are off (%d steps compared)" % n)
    st = ch6_c4r.load_settings()
    names = {c["name"] for c in cosim.BESS_CONFIGS}
    for cell in ("src7_pv1", "src9_pv1", "src25_pv9"):
        for k in ("1", "2", "3", "4"):
            if set(ch6_c4r.params_for(cell, k, st).floor_kwh) != names:
                print("[ch6] ABORT: C4R floors of %s do not name the engine's batteries" % cell)
                return 2
    out_dir = os.path.join(INPUT_ROOT, "OpenDSS_CSV_Exports", "results")
    if os.path.normcase(os.path.abspath(cosim.OUTPUT_DIR)) != os.path.normcase(os.path.abspath(out_dir)):
        print("[ch6] ABORT: the engine writes to %s, not %s" % (cosim.OUTPUT_DIR, out_dir))
        return 2
    print("[ch6] results folder: %s" % out_dir)
    miss = 0
    for label, cands in sorted(ch6_runs.reused_names().items()):
        have = [n_ for n_ in cands if os.path.isfile(os.path.join(out_dir, n_ + "_results.csv"))
                and os.path.isfile(os.path.join(out_dir, n_ + "_meta.json"))]
        miss += not have
        print("   reused %-22s %s" % (label, have[0] if have else "NOT FOUND (%s)" % " or ".join(cands)))
    print("[ch6] check complete: %d of %d reused Chapter 5 runs found; phase 1 has %d runs to make"
          % (len(ch6_runs.reused_names()) - miss, len(ch6_runs.reused_names()), len(ch6_runs.phase1())))
    return 0 if miss == 0 else 1


DEV_C5 = {"smoke7": ("7", "1", ["--smoke", "--period", "jan"]),
          "smoke25": ("25", "9", ["--smoke", "--period", "jan"]),
          "smoke7_c4only": ("7", "1", ["--smoke", "--period", "jan"]),     # the same run with the planner never on
          "D7": ("7", "1", ["--weeks", "2"]),                                # the development fortnight D, logged 2 to 15 Jan
          "D7w1": ("7", "1", ["--weeks", "1"]),                              # B2 (3bt W1): the first week of D, 2 to 8 Jan
          "D25w1": ("25", "9", ["--weeks", "1"])}                            # B2 (3bt W2): the first week of D at 25 MVA, PV x9
# B2 (3bt W2): development keys at the 25 MVA, PV x9 cell whose PV cap uses the measured PV columns of check P2
DEV_PV_K = {"D25w1": "src25_pv9"}
PV_COLUMNS_FILE = os.path.join(ROOT, "ch6_pv_columns_R1.json")


def planner_sha256():
    return ch6_guard.sha256(os.path.join(ROOT, "ch6_planner.py"))


def reference_solve():
    """B2 (3bt R6): seconds HiGHS's dual simplex takes for one fixed linear programme (seeded, 4,000 columns and
    3,000 rows, about 2 s in the workspace), timed at the start and the end of a run so that the PC's speed during
    the run can be read. Its result is checked against itself only; it touches nothing of the run."""
    import numpy as np
    from scipy import sparse
    from scipy.optimize import linprog
    rng = np.random.default_rng(20261217)
    n, m = 4000, 3000
    A = sparse.random(m, n, density=0.002, random_state=rng, format="csr")
    x0 = rng.uniform(0.0, 1.0, n)
    b = A @ x0 + rng.uniform(0.0, 1.0, m)
    c = -rng.uniform(0.0, 1.0, n)
    t0 = time.perf_counter()
    r = linprog(c, A_ub=A, b_ub=b, bounds=(0.0, 1.0), method="highs-ds")
    return {"seconds": time.perf_counter() - t0, "status": int(r.status),
            "objective": None if r.fun is None else float(r.fun), "n": n, "m": m}


def merge_summary(summ, rec):
    """B2 (3bt R3, review M5): the installation record joins the runtime's summary without replacing any of its keys;
    a key the summary already has is kept under "install_<key>"."""
    for k, v in (rec or {}).items():
        summ["install_" + k if k in summ else k] = v
    return summ


def ch6_provenance(man, options=None):
    """B2 (3bt R1): what a run's metadata says of the Chapter 6 build, the planner and the environment."""
    return {"version": man.get("version"), "git_commit": man.get("git_commit"),
            "manifest_sha256": (ch6_guard.sha256(os.path.join(ROOT, ch6_guard.MANIFEST))
                                if os.path.isfile(os.path.join(ROOT, ch6_guard.MANIFEST)) else None),
            "planner_sha256": planner_sha256(), "environment": ch6_guard.environment(), "options": options}


def amend_meta(out_dir, tag, t_before, block):
    """Write block under "ch6" into the metadata this run has just written (never an older run's)."""
    mpath = os.path.join(out_dir, tag + "_meta.json")
    if not os.path.isfile(mpath):
        return False
    with open(mpath, "r", encoding="utf-8") as f:
        meta = json.load(f)
    if meta.get("run") != tag or "ch6" in meta or str(meta.get("started", "")) < t_before:
        return False
    meta["ch6"] = block
    with open(mpath, "wb") as f:
        f.write((json.dumps(meta, indent=1, default=str) + "\n").encode("utf-8"))
    return True


def dev_c5(which, attempt_label, interface="I1", width_mult=1.0, reference="idle", tier_order="services_first",
           envelope=None, c4_only=False, voltage_rows=True, gains="measured", env_margin_kw=2.0,
           evening_reserve=False, eve_omega_factor=1.5, plan_traj=False, hedge=False, hedge_min_lead=1.0, dump_at=None,
           offset_decay=None, gate_ratio=None, gate_n_on=5, price_gate=None, price_gate_n_on=5, pv_cap="off",
           hvac=False, man=None, options=None):
    """A development run of C5 (not a campaign run): C4 at 222 V with the planner above it from minute 0.
    Its files are named DEV_C5_<which>_<label>, never a campaign name, and nothing is overwritten.
    envelope: None, "flexible" or "tight" (ch6_envelope.py): the planner's envelope rows and the minute hook.
    c4_only: the planner is never switched on (with an envelope: the C4E arm). voltage_rows=False: C5-NV.
    gains (dev10): "measured" uses the registered import gains (ch6_import_gains_R1.json) in the planner's feeder-head
    balance, its no-action import and the minute hook; "unit" uses 1.0 each (dev9 and earlier).
    env_margin_kw (dev10): the minute hook holds the import this far below the limit (0 in dev9).
    evening_reserve (dev11, needs an envelope): the planner keeps the energy for the published step-down window
    (ch6_c5.C5Runtime._evening); eve_omega_factor prices its shortfall in multiples of the peak price.
    plan_traj (dev12): every solved plan's whole horizon is written to <tag>_c5_traj.jsonl (diagnostic; no change of
    behaviour).
    hedge (dev13): the planner's hedged target tier AH (ch6_planner, ch6_c5), hedging steps at least hedge_min_lead hours
    ahead. dump_at (dev13): minutes at which the planner's inputs are written as <tag>_plan_t<minute>.npz/.json.
    offset_decay (dev14): hours; the no-action forecast's anchor offset decays as exp(-lead / offset_decay).
    gate_ratio (dev15): the effectiveness gate on C4's battery capability (ch6_c5), with gate_n_on consecutive minutes;
    the gate's per-minute record is written to <tag>_c5_gate.jsonl.
    price_gate (dev16): the shadow-price gate with that ratio and price_gate_n_on consecutive minutes (ch6_c5).
    pv_cap (dev19; ch6_pvcap.py, CH6_RECORD.md 3au): "off"; "plan" (the PV output cap as a planner lever, PV import gain
    from ch6_import_gains.pv_gain with measured gains); "identity" (check P1 (a): every bus capped at its available
    power); "test" (check P1 (b): every PV bus capped at half its rating from 10:00 to 14:00 every day). The hook's rows
    are written to <tag>_pvcap.jsonl.
    hvac (dev20; ch6_hvac.py, CH6_RECORD.md 3ay and 3az): HVAC events through the version-5 surface (the registered
    input Fb_Lookup_Table_v5.xlsx), the measured payback profiles (ch6_hvac_payback_R1.json) and tier T; needs the
    planner. Execution queries and episodes are written to <tag>_c5_hvac.jsonl."""
    import ch6_c5
    import ch6_kmap
    import ch6_import_gains
    if gains not in ("measured", "unit") or not 0.0 <= float(env_margin_kw) <= 20.0:
        print("[ch6] ABORT: gains must be measured or unit, and the envelope margin between 0 and 20 kW")
        return 2
    if evening_reserve and (not envelope or c4_only or not 0.0 < float(eve_omega_factor) <= 10.0):
        print("[ch6] ABORT: the evening reserve needs an envelope and the planner, and a factor in (0, 10]")
        return 2
    if pv_cap not in ("off", "plan", "identity", "test") or (pv_cap == "plan" and c4_only):
        print("[ch6] ABORT: pv_cap must be off, plan, identity or test, and plan needs the planner")
        return 2
    if hvac and c4_only:
        print("[ch6] ABORT: the HVAC lever needs the planner")
        return 2
    if gains == "measured":
        g_imp, g_reg = ch6_import_gains.load()
        g_rec = {"gains": g_imp, "fitted_on": g_reg.get("fitted_on"), "sha256": g_reg.get("sha256")}
        g_pv = ch6_import_gains.pv_gain()
    else:
        g_imp, g_rec = {"bess": 1.0, "ev": 1.0, "dr": 1.0}, {"gains": "unit"}
        g_pv = 1.0
    src, pv, extra = DEV_C5[which]
    ch5_guard, run_ch5 = load_ch5()
    man5 = ch5_guard.load_manifest()
    eng = str(ch5_guard.input_path("g2b_engine.py", man5))
    out_dir = os.path.join(os.path.dirname(eng), "OpenDSS_CSV_Exports", "results")
    tag = "DEV_C5_%s_%s" % (which, attempt_label)
    if any(f.startswith(tag) for f in os.listdir(out_dir)):
        print("[ch6] ABORT: files named %s exist; nothing is overwritten (give another --label)" % tag)
        return 2
    with open(os.path.join(ROOT, "ch6_vmodel_R1.json"), "r", encoding="utf-8") as f:
        model = json.load(f)
    with open(os.path.join(ROOT, "ch6_backoffs_1b.json"), "r", encoding="utf-8") as f:
        bk = json.load(f)
    k7 = ch6_kmap.load(ch6_kmap.k_file(7, 1))["K"]
    kc = ch6_kmap.load(ch6_kmap.k_file(int(src), int(pv)))["K"]
    scale = float(abs(kc).mean() / abs(k7).mean())            # s fitted at 7 MVA; scaled with the matrix elsewhere
    cfg = {"engine_path": eng, "s": model["s_v_per_kvar"], "curve_v": model["curve_v"],
           "k_file": ch6_kmap.k_file(int(src), int(pv)),
           "switch_on_min": 10 ** 9 if (which.endswith("c4only") or c4_only) else 0, "target_v": 222.0,
           "backoffs": {"lead_edges_h": bk["lead_edges_h"], "tod_edges_h": bk["tod_edges_h"],
                        "beta_lo": bk["alpha_0.05"]["beta_lo"], "beta_hi": bk["alpha_0.05"]["beta_hi"]},
           "voltage_rows": bool(voltage_rows), "time_budget_s": 60.0, "stop_min": (2 if "--smoke" in extra else 15) * 1440, "scale_s": scale,
           "pv_scale": float(pv),                               # B2.2 (3ca): the run's PV scale, as the campaign's
           "simultaneous": "allow", "interface": interface, "width_mult": float(width_mult),
           "reference": reference, "tier_order": tier_order,
           "envelope": {"level": envelope} if envelope else None,
           "import_gain": dict(g_imp), "fail_dir": out_dir, "fail_prefix": tag,
           "evening_reserve": {"omega_factor": float(eve_omega_factor), "margin_kw": float(env_margin_kw)}
           if evening_reserve else None, "plan_trajectories": bool(plan_traj),
           "hedge": {"min_lead_h": float(hedge_min_lead)} if hedge else None, "dump_at": list(dump_at or []),
           "offset_decay_h": None if offset_decay is None else float(offset_decay),
           "gate": None if gate_ratio is None else {"ratio": float(gate_ratio), "n_on": int(gate_n_on)},
           "price_gate": None if price_gate is None else {"ratio": float(price_gate), "n_on": int(price_gate_n_on)}}
    if pv_cap != "off":
        cfg["pv_cap"] = {"mode": pv_cap}
        if pv_cap == "test":
            cfg["pv_cap"].update({"window_h": [10.0, 14.0], "frac": 0.5})
        cfg["import_gain_pv"] = g_pv
        if which in DEV_PV_K:                                    # B2 (3bt W2): the measured PV columns of the cell
            import ch6_c5_campaign
            pk = ch6_c5_campaign.measured_pv_k(DEV_PV_K[which], ch6_kmap.load(cfg["k_file"])["buses"], PV_COLUMNS_FILE)
            if pk:
                cfg["pv_k"] = pk
    if hvac:
        import ch6_hvac_profiles
        cfg["hvac"] = {"surface": str(ch5_guard.input_path("Fb_Lookup_Table_v5.xlsx", man5)),
                       "surface_sha256": man5["inputs"]["Fb_Lookup_Table_v5.xlsx"]["sha256"],
                       "profiles": ch6_hvac_profiles.DATA_FILE, "profiles_sha256": ch6_hvac_profiles.DATA_SHA256}
        if gains == "unit":
            cfg["hvac"]["import_gain"] = [1.0, 1.0]
    import ch5_adapter
    base_load = run_ch5.load_module
    holder = {}

    def load_module(name, path):
        mod = base_load(name, path)
        if name == "g2b_engine":
            rt = ch6_c5.C5Runtime(mod, cfg)
            holder["rt"] = rt
            holder["rec"] = rt.install(ch5_adapter)
            if envelope:
                import ch6_envelope
                hk = ch6_envelope.EnvelopeHook(mod, rt.env, gains=g_imp, margin_kw=float(env_margin_kw))
                holder["hook"] = hk
                holder["rec"]["envelope_hook"] = hk.install(ch5_adapter)
                print("[ch6] DEV envelope installed: %s" % json.dumps(holder["rec"]["envelope_hook"]))
            print("[ch6] DEV C5 installed: interface %s, width x%g, reference %s, tiers %s, switch-on minute %s, "
                  "m = %.1f V, s scaled by %.3f, import gains %s, evening reserve %s, PV cap %s, HVAC %s"
                  % (interface, float(width_mult), reference, tier_order, cfg["switch_on_min"], rt.m, scale,
                     json.dumps(g_imp), json.dumps(cfg["evening_reserve"]), json.dumps(cfg.get("pv_cap")),
                     json.dumps(holder["rec"].get("hvac"))))
        return mod
    run_ch5.load_module = load_module
    run_ch5.run_tag = lambda *x, **k: tag
    sys.argv = [os.path.join(R18, "run_ch5.py"), "--controller", "C4", "--source", src, "--pv-scale", pv] + extra
    import datetime
    ref0 = reference_solve()
    t_before = datetime.datetime.now().isoformat(timespec="seconds")
    t0 = time.time()
    rc = run_ch5.main()
    ref1 = reference_solve()
    rt = holder.get("rt")
    if rt is not None:
        rt.write(os.path.join(out_dir, tag + "_c5_plans.jsonl"))
        rt.write_traj(os.path.join(out_dir, tag + "_c5_traj.jsonl"))
        rt.write_gate(os.path.join(out_dir, tag + "_c5_gate.jsonl"))
        if rt.pvcap is not None:
            rt.pvcap.write(os.path.join(out_dir, tag + "_pvcap.jsonl"))
        if rt.hv is not None:
            rt.write_hvac(os.path.join(out_dir, tag + "_c5_hvac.jsonl"))
        summ = merge_summary(rt.summary(), holder.get("rec", {}))
        summ["wall_seconds"] = time.time() - t0
        summ["reference_solve"] = {"start": ref0, "end": ref1}
        summ["dev_key"] = which
        if which in DEV_PV_K:
            summ["cell_stand_ins"] = {"import_gains": "the 7 MVA gains (ch6_import_gains_R1.json); the cell's own are "
                                      "a calibration of Part 1b Section 9", "inverter_check": "not made"}
        summ["c4_only"] = bool(c4_only)
        summ["import_gains"] = g_rec
        summ["evening_reserve"] = cfg["evening_reserve"]
        if holder.get("hook") is not None:
            summ["envelope_hook_counts"] = holder["hook"].summary()
            holder["hook"].write_log(os.path.join(out_dir, tag + "_envelope_hook.jsonl"))
        with open(os.path.join(out_dir, tag + "_c5_summary.json"), "w", encoding="utf-8") as f:
            json.dump(summ, f, indent=1, default=str)
        print("[ch6] DEV C5 summary: %s" % json.dumps(summ, default=str))
    if man is not None:
        amend_meta(out_dir, tag, t_before, dict(ch6_provenance(man, options), dev_key=which,
                                                reference_solve={"start": ref0, "end": ref1}))
    return rc


PV_PROBE_CELLS = {"7": "1", "9": "1", "25": "9"}


def dev_pvprobe(src, attempt_label):
    """Check P2 (dev19; ch6_pvprobe.py, CH6_RECORD.md 3au): a probe run of controller C0 at a cell, on the smoke window
    with --probe-every 5, as Chapter 5 Block E measured the registered matrices, with the PV probe after the adapter's
    probe in every probe minute. Files DEV_PVPROBE_src<S>_pv<P>_<label>_*; nothing is overwritten. Score with
    python ch6_pvprobe.py <probelog> ... --out <verdict.json>."""
    import ch6_pvprobe
    pv = PV_PROBE_CELLS[str(src)]
    ch5_guard, run_ch5 = load_ch5()
    man5 = ch5_guard.load_manifest()
    eng = str(ch5_guard.input_path("g2b_engine.py", man5))
    out_dir = os.path.join(os.path.dirname(eng), "OpenDSS_CSV_Exports", "results")
    tag = "DEV_PVPROBE_src%s_pv%s_%s" % (src, pv, attempt_label)
    if any(f.startswith(tag) for f in os.listdir(out_dir)):
        print("[ch6] ABORT: files named %s exist; nothing is overwritten (give another --label)" % tag)
        return 2
    import ch5_adapter
    base_load = run_ch5.load_module
    probe = ch6_pvprobe.PVProbe()

    def load_module(name, path):
        mod = base_load(name, path)
        if name == "g2b_engine":
            rec = probe.install(mod, ch5_adapter)
            print("[ch6] DEV PV probe installed: %s" % json.dumps(rec))
        return mod
    run_ch5.load_module = load_module
    run_ch5.run_tag = lambda *x, **k: tag
    sys.argv = [os.path.join(R18, "run_ch5.py"), "--controller", "C0", "--source", str(src), "--pv-scale", pv,
                "--probe-every", "5", "--smoke"]
    rc = run_ch5.main()
    print("[ch6] DEV PV probe: %d PV probe rows written with the adapter's probe log; %d probe minutes without PV state"
          % (probe.n_rows, probe.n_skipped))
    return rc


def _write_c5_files(holder, out_dir, tag, r, c5meta, t0):
    """The C5 side files of a campaign run: plans, gate log, history record, summary, envelope hook log."""
    rt = holder.get("rt")
    if rt is None:
        return
    rt.write(os.path.join(out_dir, tag + "_c5_plans.jsonl"))
    if rt.gating:
        rt.write_gate(os.path.join(out_dir, tag + "_c5_gate.jsonl"))
    if r["arm"] not in ("C4E", "C4RE"):
        rt.write_hist(os.path.join(out_dir, tag + "_c5_hist.npz"))
    summ = merge_summary(rt.summary(), holder.get("rec", {}))
    summ.update({"wall_seconds": time.time() - t0, "arm": r["arm"], "c5": c5meta})
    if holder.get("hook") is not None:
        summ["envelope_hook_counts"] = holder["hook"].summary()
        holder["hook"].write_log(os.path.join(out_dir, tag + "_envelope_hook.jsonl"))
    with open(os.path.join(out_dir, tag + "_c5_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summ, f, indent=1, default=str)


def campaign_c5(r, a, man):
    """A registered run of a planner arm (C5, C5-NV) or of C4E (registration Part 1b), made by a release build.
    C5's configuration comes from ch6_c5_campaign; the planner switches on 24 hours before the logged window.
    Runs of the stages before Part 2 need --part1b-deposited, the others --part2-deposited, each with the time
    the author gave for that deposit; drop B2's runs are refused by this build."""
    import datetime
    import ch6_c5
    import ch6_c5_campaign as CC
    import ch6_kmap
    import ch6_state
    stg = ch6_runs.stage2(r)
    need = "part1b" if stg in ch6_runs.PART1B_STAGES else "part2"
    when = a.part1b_deposited if need == "part1b" else a.part2_deposited
    if not when:
        print("[ch6] ABORT: %s is a run of stage %s and needs --%s-deposited with the deposit's time"
              % (r["name"], stg, need))
        return 2
    ch5_guard, run_ch5 = load_ch5()
    eng = ch5_guard.input_path("g2b_engine.py", ch5_guard.load_manifest())
    out_dir = os.path.join(os.path.dirname(str(eng)), "OpenDSS_CSV_Exports", "results")
    selection = read_selection(out_dir)
    try:
        target = int(selection[ch6_runs.sel_key(r["arm"])]["target"]) if r["target"] == "sel" else int(r["target"])
        setting = CC.run_setting(r, selection) if r["arm"] not in CC.HOOK_ARMS else CC.SETTING_FOR_GATE_RUNS
        c4r_params, c4r_setting = None, None
        if r["arm"] == "C4RE":                                 # B2 (3bt W3): C4R's kept setting below the hook
            import ch6_c4r
            c4r_setting = int(selection["C4R"]["setting"])
            c4r_params = ch6_c4r.params_for("src%d_pv%d" % (r["src"], r["pv"]), c4r_setting)
    except Exception as e:
        print("[ch6] ABORT: %s needs a selection that is not written yet (%s); run ch6_select.py first" % (r["name"], e))
        return 2
    tag = ch6_runs.file_tag(r, target, a.attempt)
    st_now, _, att_now = ch6_state.latest(r, out_dir, selection)
    if a.attempt == 1 and st_now != "missing":
        print("[ch6] ABORT: %s already has files (attempt %d: %s); nothing is overwritten" % (r["name"], att_now, st_now))
        return 2
    if a.attempt > 1 and not (att_now == a.attempt - 1 and st_now not in ("missing", "complete")
                              and not ch6_state.is_broken(st_now)):
        print("[ch6] ABORT: attempt %d is made only after attempt %d has left files and did not end complete "
              "(now: attempt %d, %s)" % (a.attempt, a.attempt - 1, att_now, st_now))
        return 2
    perfect_file = None
    if r["variant"] == "fc_perfect":
        prim = ch6_runs.by_name().get("CH6R1_C5_pv%d_src%d_%s_uv%d%s" % (r["pv"], r["src"], r["window"], target,
                                                                         "_smoke" if r["window"] == "SMOKE" else ""))
        pst, ptag, _ = ch6_state.latest(prim, out_dir, selection) if prim else ("missing", None, 0)
        if pst != "complete":
            print("[ch6] ABORT: fc_perfect needs the complete primary run of %s at %d V (%s)" % (r["window"], target, pst))
            return 2
        perfect_file = os.path.join(out_dir, ptag + "_c5_hist.npz")
    with open(os.path.join(ROOT, "ch6_vmodel_R1.json"), "r", encoding="utf-8") as f:
        model = json.load(f)
    k7 = ch6_kmap.load(ch6_kmap.k_file(7, 1))["K"]
    kc = ch6_kmap.load(ch6_kmap.k_file(int(r["src"]), int(r["pv"])))["K"]
    scale = float(abs(kc).mean() / abs(k7).mean())
    pert = ch6_runs.pert_args(r)
    hvac_cfg = None
    if r["arm"] in CC.INTEGRATED_ARMS:                         # B2 (3bt W3): the HVAC lever's registered inputs
        import ch6_hvac_profiles
        man5 = ch5_guard.load_manifest()
        hvac_cfg = {"surface": str(ch5_guard.input_path("Fb_Lookup_Table_v5.xlsx", man5)),
                    "surface_sha256": man5["inputs"]["Fb_Lookup_Table_v5.xlsx"]["sha256"],
                    "profiles": ch6_hvac_profiles.DATA_FILE, "profiles_sha256": ch6_hvac_profiles.DATA_SHA256}
    try:
        cfg, env, c5meta = CC.config(r, target, setting, engine_path=str(eng), s=model["s_v_per_kvar"],
                                     curve_v=model["curve_v"], scale_s=scale, out_dir=out_dir, tag=tag, pert_args=pert,
                                     perturbed_k=run_ch5.perturbed_k, perfect_file=perfect_file, hvac_cfg=hvac_cfg)
    except (ValueError, LookupError, FileNotFoundError) as e:
        print("[ch6] ABORT: %s" % e)
        return 2
    import ch5_adapter
    base_load = run_ch5.load_module
    holder = {}

    def load_module(name, path):
        mod = base_load(name, path)
        if name == "g2b_engine":
            if os.path.normcase(os.path.abspath(mod.OUTPUT_DIR)) != os.path.normcase(os.path.abspath(out_dir)):
                print("[ch6] ABORT: the engine writes to %s, not %s" % (mod.OUTPUT_DIR, out_dir))
                raise SystemExit(2)
            if c4r_params is not None:          # C4R's schedule first, so that the run-time layer wraps it (it keeps
                holder["c4r"] = dict(ch6_c4r.install(mod, c4r_params), setting=c4r_setting)   # the schedule it finds)
            rt = ch6_c5.C5Runtime(mod, cfg)
            holder["rt"] = rt
            holder["rec"] = rt.install(ch5_adapter)
            if env is not None:
                import ch6_envelope
                hk = ch6_envelope.EnvelopeHook(mod, rt.env, gains=cfg["import_gain"], margin_kw=float(env["margin_kw"]))
                holder["hook"] = hk
                holder["rec"]["envelope_hook"] = hk.install(ch5_adapter)
            print("[ch6] C5 installed: arm %s, setting %d (%s), variant %s, switch-on minute %d, m = %.1f V"
                  % (r["arm"], setting, json.dumps(CC.SETTINGS[setting]), r["variant"] or "none",
                     cfg["switch_on_min"], rt.m))
        return mod
    run_ch5.load_module = load_module
    run_ch5.run_tag = lambda *x, **k: tag
    argv = ch6_runs.ch5_args(r, target)
    print("[ch6] %s: %s at %d V, window %s (minutes %d to %d), files %s"
          % (man["version"], r["arm"], target, r["window"], ALL[r["window"]]["start_min"],
             ALL[r["window"]]["end_min"] - 1, tag))
    sys.argv = [os.path.join(R18, "run_ch5.py")] + argv
    t_before = datetime.datetime.now().isoformat(timespec="seconds")
    t0 = time.time()
    rc = None
    try:
        rc = run_ch5.main()
    finally:                                         # the C5 files are written even if the driver raises
        _write_c5_files(holder, out_dir, tag, r, c5meta, t0)
    rt = holder.get("rt")
    cosim = sys.modules.get("g2b_engine")
    if cosim is None or rc not in (0, 1):
        return rc
    mpath = os.path.join(cosim.OUTPUT_DIR, tag + "_meta.json")
    if os.path.isfile(mpath) and rt is not None:
        with open(mpath, "r", encoding="utf-8") as f:
            meta = json.load(f)
        if meta.get("run") == tag and "ch6" not in meta and str(meta.get("started", "")) >= t_before:
            meta["ch6"] = {"version": man["version"], "git_commit": man["git_commit"],
                           "manifest_sha256": ch6_guard.sha256(os.path.join(ROOT, ch6_guard.MANIFEST)),
                           "matrix_name": r["name"], "arm": r["arm"], "block": r["block"], "window": r["window"],
                           "target_v": target, "stage": ch6_runs.stage2(r), "attempt": a.attempt,
                           "c5": c5meta, "ch5_args": argv, "deposit_given": {need: when},
                           "planner_sha256": planner_sha256(), "environment": ch6_guard.environment(),
                           "c4r": holder.get("c4r"),
                           "selection_used": {k: selection.get(k) for k in ("C4", "C4R", "C5", "C5NV") if k in selection}}
            with open(mpath, "wb") as f:
                f.write((json.dumps(meta, indent=1, default=str) + "\n").encode("utf-8"))
    return rc


def main():
    ap = argparse.ArgumentParser(description="Chapter 6 run driver (drop A)")
    ap.add_argument("--run", help="a run name of the registered matrix (python ch6_campaign.py list)")
    ap.add_argument("--check", action="store_true", help="verify everything; no simulation")
    ap.add_argument("--attempt", type=int, default=1, choices=(1, 2, 3),
                    help="2 or 3 makes the run again under a new name (suffix _a2, _a3); used by the campaign runner")
    ap.add_argument("--dev-c5", choices=sorted(DEV_C5), help="a development run of C5 (not a campaign run)")
    ap.add_argument("--label", default="1", help="with --dev-c5: a label for the files (default 1)")
    ap.add_argument("--interface", default="I1", choices=("I1", "I2", "I3", "I3F"),
                    help="with --dev-c5: how the plan reaches C4 (default I1)")
    ap.add_argument("--width", type=float, default=1.0, choices=(0.0, 1.0, 2.0),
                    help="with --dev-c5 and I3 or I3F: the corridor width multiplier (default 1)")
    ap.add_argument("--reference", default="idle", choices=("idle", "tou"),
                    help="with --dev-c5: the planner's no-action reference for the batteries (default idle)")
    ap.add_argument("--tier-order", default="services_first", choices=("services_first", "target_first"),
                    help="with --dev-c5: the planner's tier order (default services_first)")
    ap.add_argument("--envelope", choices=("flexible", "tight"),
                    help="with --dev-c5: the DNSP import envelope (ch6_envelope.py) in the planner and every minute")
    ap.add_argument("--c4-only", action="store_true",
                    help="with --dev-c5: the planner is never switched on (with --envelope: the C4E arm)")
    ap.add_argument("--no-voltage-rows", action="store_true",
                    help="with --dev-c5: the planner without its voltage rows and voltage tier (C5-NV)")
    ap.add_argument("--gains", default="measured", choices=("measured", "unit"),
                    help="with --dev-c5: import gains of the levers (default measured, ch6_import_gains_R1.json; "
                         "unit = dev9)")
    ap.add_argument("--env-margin", type=float, default=2.0,
                    help="with --dev-c5 and --envelope: kW below the limit the minute hook aims for (default 2; dev9: 0)")
    ap.add_argument("--evening-reserve", default="off", choices=("on", "off"),
                    help="with --dev-c5 and --envelope (planner on): keep energy for the published step-down window "
                         "(dev11; default off = dev10)")
    ap.add_argument("--eve-omega-factor", type=float, default=1.5,
                    help="with --evening-reserve on: price of its shortfall in multiples of the peak price (default 1.5)")
    ap.add_argument("--hedge", default="off", choices=("on", "off"),
                    help="with --dev-c5 (planner on): the hedged target tier AH (dev13; default off)")
    ap.add_argument("--hedge-min-lead", type=float, default=1.0,
                    help="with --hedge on: hours ahead from which a step is hedged (default 1.0)")
    ap.add_argument("--dump-at", default="",
                    help="with --dev-c5: comma-separated minutes at which the planner's inputs are written (dev13)")
    ap.add_argument("--offset-decay", type=float, default=None,
                    help="with --dev-c5: hours over which the forecast's anchor offset decays (dev14; default: none)")
    ap.add_argument("--gate-ratio", type=float, default=None,
                    help="with --dev-c5 (planner on): the effectiveness gate on C4's battery capability (dev15; "
                         "default: none)")
    ap.add_argument("--gate-n-on", type=int, default=5,
                    help="with --gate-ratio: consecutive minutes below the ratio before a battery is gated (default 5)")
    ap.add_argument("--price-gate", type=float, default=None,
                    help="with --dev-c5 (planner on): the shadow-price gate on C4's battery capability, with this ratio "
                         "of value to price (dev16; default: none)")
    ap.add_argument("--price-gate-n-on", type=int, default=5,
                    help="with --price-gate: consecutive minutes below the price before a battery is gated (default 5)")
    ap.add_argument("--plan-traj", default="off", choices=("on", "off"),
                    help="with --dev-c5 (planner on): write every plan's whole horizon to <tag>_c5_traj.jsonl "
                         "(dev12; diagnostic, no change of behaviour; default off)")
    ap.add_argument("--pv-cap", default="off", choices=("off", "plan", "identity", "test"),
                    help="with --dev-c5: the PV output cap (dev19): plan = a planner lever; identity and test = checks "
                         "P1 (a) and P1 (b) (default off)")
    ap.add_argument("--hvac", default="off", choices=("on", "off"),
                    help="with --dev-c5 (planner on): HVAC events through the version-5 surface and tier T (dev20; "
                         "default off)")
    ap.add_argument("--dev-pvprobe", choices=sorted(PV_PROBE_CELLS),
                    help="check P2 (dev19): the PV probe run of controller C0 at source 7, 9 or 25 MVA")
    ap.add_argument("--part1b-deposited", default=None,
                    help="the time the author gave for the OSF deposit of registration Part 1b (planner runs before Part 2)")
    ap.add_argument("--part2-deposited", default=None,
                    help="the time the author gave for the OSF deposit of registration Part 2 (planner runs after it)")
    a = ap.parse_args()
    if a.dev_pvprobe:
        if a.run or a.check or a.dev_c5:
            ap.error("--dev-pvprobe is given alone")
        ch6_guard.verify()
        return dev_pvprobe(a.dev_pvprobe, a.label)
    if a.dev_c5:
        if a.run or a.check:
            ap.error("--dev-c5 is given alone")
        man = ch6_guard.verify()
        return dev_c5(a.dev_c5, a.label, a.interface, a.width, a.reference, a.tier_order, a.envelope, a.c4_only,
                      not a.no_voltage_rows, a.gains, a.env_margin, a.evening_reserve == "on", a.eve_omega_factor,
                      a.plan_traj == "on", a.hedge == "on", a.hedge_min_lead,
                      [int(x) for x in a.dump_at.split(",") if x.strip()], a.offset_decay, a.gate_ratio, a.gate_n_on,
                      a.price_gate, a.price_gate_n_on, a.pv_cap, a.hvac == "on", man=man, options=vars(a))
    if bool(a.run) == bool(a.check):
        ap.error("give exactly one of --run or --check")
    man = ch6_guard.verify()
    if a.check:
        return check(man)
    if not campaign_build(man):
        print("[ch6] ABORT: %s is a development build; campaign runs are made with a release build only"
              % man.get("version"))
        return 2
    runs = ch6_runs.by_name()
    if a.run not in runs:
        print("[ch6] ABORT: %s is not a run of the registered matrix" % a.run)
        return 2
    r = runs[a.run]
    if r["arm"] in ch6_runs.PLANNER_RUN_ARMS:
        return campaign_c5(r, a, man)
    if r["arm"] not in ch6_runs.DROP_A_ARMS:
        print("[ch6] ABORT: arm %s belongs to drop B2, which this build does not hold" % r["arm"])
        return 2
    if r["window"] not in _LABEL and r["window"] not in ("G7B", "SMOKE", "D1W"):
        print("[ch6] ABORT: window %s is not a window of this build" % r["window"])
        return 2
    if r["phase"] == 2 and not a.part1b_deposited:
        print("[ch6] ABORT: %s is a phase 2 run and needs --part1b-deposited with the deposit's time" % r["name"])
        return 2
    ch5_guard, run_ch5 = load_ch5()
    eng = ch5_guard.input_path("g2b_engine.py", ch5_guard.load_manifest())
    out_dir = os.path.join(os.path.dirname(str(eng)), "OpenDSS_CSV_Exports", "results")
    selection = read_selection(out_dir)
    target, setting = resolve(r, selection)
    tag = ch6_runs.file_tag(r, target, a.attempt)
    import ch6_state
    st_now, _, att_now = ch6_state.latest(r, out_dir, selection)
    if a.attempt == 1 and st_now != "missing":
        print("[ch6] ABORT: %s already has files (attempt %d: %s); nothing is overwritten" % (r["name"], att_now, st_now))
        return 2
    if a.attempt > 1 and not (att_now == a.attempt - 1 and st_now not in ("missing", "complete")
                              and not ch6_state.is_broken(st_now)):
        print("[ch6] ABORT: attempt %d is made only after attempt %d has left files and did not end complete "
              "(now: attempt %d, %s)" % (a.attempt, a.attempt - 1, att_now, st_now))
        return 2
    sealed = ch6_runs.stage(r) == "sealed"
    c4r_rec, params, cell = None, None, "src%d_pv%d" % (r["src"], r["pv"])
    if r["arm"] == "C4R":
        import ch6_c4r
        params = ch6_c4r.params_for(cell, setting)
    base_load = run_ch5.load_module

    def load_module(name, path):
        mod = base_load(name, path)
        if name == "g2b_engine":
            if os.path.normcase(os.path.abspath(mod.OUTPUT_DIR)) != os.path.normcase(os.path.abspath(out_dir)):
                print("[ch6] ABORT: the engine writes to %s, not %s" % (mod.OUTPUT_DIR, out_dir))
                raise SystemExit(2)
            if sealed:
                # a sealed run's results are not summarised anywhere until Part 2 is deposited
                if not callable(getattr(mod, "print_summary", None)):
                    print("[ch6] ABORT: the engine has no print_summary to switch off for a sealed run")
                    raise SystemExit(2)
                mod.print_summary = lambda *x, **k: print("[ch6] summary not printed: sealed run")
            if params is not None:
                rec = ch6_c4r.install(mod, params)
                rec.update({"setting": setting, "cell": cell})
                load_module.record = rec
                print("[ch6] C4R schedule installed: setting %d, top-up %s %%, reserve floor %s %%, ceiling %.0f %%"
                      % (setting, params.topup_pct, params.floor_soc, params.ceiling_pct))
        return mod
    run_ch5.load_module = load_module
    run_ch5.run_tag = lambda *x, **k: tag
    argv = ch6_runs.ch5_args(r, target)
    print("[ch6] %s: %s at %d V, window %s (minutes %d to %d), files %s"
          % (man["version"], r["arm"], target, r["window"], ALL[r["window"]]["start_min"],
             ALL[r["window"]]["end_min"] - 1, tag))
    sys.argv = [os.path.join(R18, "run_ch5.py")] + argv
    import datetime
    t_before = datetime.datetime.now().isoformat(timespec="seconds")
    rc = run_ch5.main()
    cosim = sys.modules.get("g2b_engine")
    if cosim is None or rc not in (0, 1):          # refused before the simulation: no metadata of this call
        return rc
    if r["arm"] == "C4R":
        c4r_rec = getattr(run_ch5.load_module, "record", None)
        if c4r_rec is None:                         # the metadata then carries no C4R record: never "complete"
            print("[ch6] ABORT: the C4R schedule was not installed")
            rc = 2
    mpath = os.path.join(cosim.OUTPUT_DIR, tag + "_meta.json")
    if os.path.isfile(mpath):
        with open(mpath, "r", encoding="utf-8") as f:
            meta = json.load(f)
        # only the metadata this call has just written is amended, never an older run's
        if meta.get("run") == tag and "ch6" not in meta and str(meta.get("started", "")) >= t_before:
            meta["ch6"] = {"version": man["version"], "git_commit": man["git_commit"],
                           "manifest_sha256": ch6_guard.sha256(os.path.join(ROOT, ch6_guard.MANIFEST)),
                           "matrix_name": r["name"], "arm": r["arm"], "block": r["block"],
                           "window": r["window"], "target_v": target, "stage": ch6_runs.stage(r) or ch6_runs.stage2(r),
                           "attempt": a.attempt,
                           "c4r": c4r_rec, "ch5_args": argv, "environment": ch6_guard.environment(),   # B2 (3bt R1)
                           "selection_used": {k: selection.get(k) for k in ("C4", "C4R") if k in selection}}
            with open(mpath, "wb") as f:
                f.write((json.dumps(meta, indent=1, default=str) + "\n").encode("utf-8"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
