"""ch6_c5_campaign.py: C5 as registered in Part 1b (docs/REGISTRATION_PART1B.md), for one campaign run.

C5 is the design frozen at build CH6-R1.B1.dev16 (CH6_RECORD.md 3ap): interface I1, the idle no-action reference,
services before the target tier, the voltage rows of form L2, the hedged target tier from 1 hour ahead, the measured
import gains, a 60 s budget per re-plan, the LP plan kept when a battery charges and discharges in one step. Part 1b
Section 4 crosses two elements chosen on D into four candidate settings, tried on W:

    setting   battery gates (effectiveness 0.15 / 5 min, price 1.0 / 5 min)   anchor decay
    1         on                                                             tau = 2 h
    2         on                                                             none
    3         off                                                            tau = 2 h
    4         off                                                            none

config() turns a run of the matrix (ch6_runs) with its resolved target and setting into the cfg of
ch6_c5.C5Runtime and the envelope that run carries. Every calibration file it needs must exist (Part 1b Section 9);
none is computed here.
"""
import json
import os

import numpy as np

import ch6_kmap
from ch6_fortnights import ALL

ROOT = os.path.dirname(os.path.abspath(__file__))
GATE1B_FILE = os.path.join(ROOT, "ch6_backoffs_1b.json")
BACKOFFS_FILE = os.path.join(ROOT, "ch6_backoffs_R1.json")           # second calibration, Part 1b Section 7
GAINS_CELLS_FILE = os.path.join(ROOT, "ch6_import_gains_cells_R1.json")  # 9 and 25 MVA, Part 1b Section 9
EXPORT_FILE = os.path.join(ROOT, "ch6_envelope_export_R1.json")      # 25 MVA export limit, Part 1b Section 9
QGUARD_FILE = os.path.join(ROOT, "ch6_qguard_R1.json")               # 25 MVA inverter check, Part 1b Section 9

SETTINGS = {1: {"gates": True, "decay_h": 2.0}, 2: {"gates": True, "decay_h": None},
            3: {"gates": False, "decay_h": 2.0}, 4: {"gates": False, "decay_h": None}}
GATE = {"ratio": 0.15, "n_on": 5, "step_kw": 5.0}
PRICE_GATE = {"ratio": 1.0, "n_on": 5, "v_need": 224.0}
HEDGE = {"min_lead_h": 1.0}
EVENING = {"omega_factor": 1.5}
ENV_MARGIN_KW = 2.0
TIME_BUDGET_S = 60.0
NOISE_SEED_C5 = 2
SETTING_FOR_GATE_RUNS = 1
MECH = ("planner_alone", "beta0", "alpha001", "h24_notail", "no_reserve", "fc_perfect", "fc_ar1", "gates_toggled")
IFACE = {"I2_floors": ("I2", 1.0), "I3_width1": ("I3", 1.0), "I3_width0": ("I3", 0.0), "I3_width2": ("I3", 2.0)}
ENV = {"env_flexible": "flexible", "env_tight": "tight", "env_export": "export"}
PLANNER_ARMS = ("C5", "C5NV")
HOOK_ARMS = ("C4E", "C4RE")                             # B2 (3bt W3): C4RE is C4R's schedule with the minute hook
DEFAULT_INTERFACE = ("I2", 1.0)                         # B2 (3bt W3): interface I2 adopted (CH6_RECORD.md 3bq)
INTEGRATED_ARMS = ("C5", "C5NV")                        # B2 (3bt W3), B2.2 (3ca): the arms with the HVAC lever and the PV cap
PV_COLUMNS_FILE = os.path.join(ROOT, "ch6_pv_columns_R1.json")
DUMP_DAY_SMOKE = 1                                      # gate 6 (a): every re-plan of the smoke runs' second day


def forecaster(decay_h):
    return "decay_none" if decay_h is None else "decay_%gh" % float(decay_h)


def _json(path, what):
    if not os.path.isfile(path):
        raise FileNotFoundError("%s is missing: %s (registration Part 1b Section 9; computed after the deposit)"
                                % (os.path.basename(path), what))
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def backoffs(decay_h, alpha="0.05"):
    """Part 1b Section 7: cell by cell the larger of gate 1b's table and the second calibration's for this
    forecaster, uncapped (the caps are applied at run time)."""
    g = _json(GATE1B_FILE, "gate 1b's back-offs")
    c = _json(BACKOFFS_FILE, "the second calibration of the back-offs")
    if c.get("lead_edges_h") != g["lead_edges_h"] or c.get("tod_edges_h") != g["tod_edges_h"]:
        raise ValueError("the two back-off calibrations do not share their bands and blocks")
    key, a = forecaster(decay_h), "alpha_" + str(alpha)
    if key not in c or a not in c[key] or a not in g:
        raise ValueError("no back-off table for forecaster %s at %s" % (key, a))
    out = {"lead_edges_h": g["lead_edges_h"], "tod_edges_h": g["tod_edges_h"]}
    for s in ("beta_lo", "beta_hi"):
        x, y = np.asarray(g[a][s], float), np.asarray(c[key][a][s], float)
        if x.shape != y.shape or not (np.isfinite(x).all() and np.isfinite(y).all()):
            raise ValueError("back-off tables of unequal shape or not finite (%s, %s)" % (key, a))
        out[s] = np.maximum(x, y).tolist()
    out["source"] = {"gate1b": a, "second": "%s %s" % (key, a), "second_sha256": c.get("sha256_of_tables")}
    return out


def zero_backoffs():
    g = _json(GATE1B_FILE, "gate 1b's back-offs")
    z = np.zeros_like(np.asarray(g["alpha_0.05"]["beta_lo"], float)).tolist()
    return {"lead_edges_h": g["lead_edges_h"], "tod_edges_h": g["tod_edges_h"], "beta_lo": z, "beta_hi": z,
            "source": "beta0: every back-off zero"}


def gains(src, pv):
    """Import gains of the cell (kW of import per kW of lever)."""
    if (int(src), int(pv)) == (7, 1):
        import ch6_import_gains
        g, reg = ch6_import_gains.load()
        return dict(g), {"cell": "src7_pv1", "sha256": reg.get("sha256")}
    reg = _json(GAINS_CELLS_FILE, "the import gains at 9 and 25 MVA")
    cell = "src%d_pv%d" % (int(src), int(pv))
    if cell not in reg.get("cells", {}):
        raise ValueError("no import gains registered for %s" % cell)
    g = reg["cells"][cell]["gains"]
    return {k: float(g[k]) for k in ("bess", "ev", "dr")}, {"cell": cell, "sha256": reg["cells"][cell].get("sha256")}


def k_factor(perturbed_k, src, pv, pert_args):
    """Element factors that turn C5's copy of the cell's matrix into the copy C4 receives (run_ch5.perturbed_k)."""
    def arg(name, default):
        return float(pert_args[pert_args.index(name) + 1]) if name in pert_args else default
    scale, frac = arg("--k-scale", 1.0), arg("--k-perturb", 0.0)
    seed = int(arg("--k-seed", 1))
    if scale == 1.0 and frac == 0.0:
        return None
    path = ch6_kmap.k_file(int(src), int(pv))
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    kp = perturbed_k(raw, scale, frac, seed)
    K = ch6_kmap.load(path)
    out = np.ones(np.shape(K["K"]))
    for i, b in enumerate(K["buses"]):
        for j, lev in enumerate(K["levers"]):
            x, y = float(raw["K"][b][lev]), float(kp["K"][b][lev])
            out[i, j] = y / x if x != 0.0 else 1.0
    return out


def telemetry(pert_args):
    """(v_age_min, v_noise_sd_v) C5 reads under the run's perturbation."""
    age = int(pert_args[pert_args.index("--v-age-min") + 1]) if "--v-age-min" in pert_args else 1
    sd = float(pert_args[pert_args.index("--v-noise-sd") + 1]) if "--v-noise-sd" in pert_args else 0.0
    return age, sd


def run_setting(r, selection):
    """C5's setting for a run: the variant's on W, setting 1 for the gate runs, the kept one otherwise."""
    if r["variant"].startswith("setting"):
        return int(r["variant"][len("setting"):len("setting") + 1])
    if r["block"] == "gates":
        return SETTING_FOR_GATE_RUNS
    try:
        return int(selection["C5"]["setting"])
    except Exception:
        raise LookupError("%s needs C5's kept setting; run ch6_select.py c5-setting first" % r["name"])


def barred(r):
    """Why a registered run is not made (Part 1b Section 9), or None: a C5 or C5-NV run at a PV scale other than 1 whose
    inverter check is recorded as failed, or an export run whose export limit is 0 kW. A missing file bars nothing here
    (config refuses the run)."""
    try:
        if r["arm"] in PLANNER_ARMS and int(r["pv"]) != 1 and os.path.isfile(QGUARD_FILE):
            cell = "src%d_pv%d" % (int(r["src"]), int(r["pv"]))
            if _json(QGUARD_FILE, "")["cells"][cell]["pass"] is not True:
                return "the inverter check of %s failed" % cell
        if r["variant"] == "env_export" and os.path.isfile(EXPORT_FILE):
            if not float(_json(EXPORT_FILE, "").get("export_limit_kw", 0.0)) > 0.0:
                return "the export limit is 0 kW"
    except (KeyError, ValueError):
        return None
    return None


def cell_fit(src, pv):
    """B2 (3bt W3): the registered import fit's coefficients of a cell other than 7 MVA, PV x1 (Part 1b Section 9)."""
    reg = _json(GAINS_CELLS_FILE, "the import gains at 9 and 25 MVA")
    cell = "src%d_pv%d" % (int(src), int(pv))
    c = reg.get("cells", {}).get(cell, {}).get("stats", {}).get("coefficients")
    if not c:
        raise ValueError("no import fit registered for %s" % cell)
    return c


def _plausible(x, what):
    if not 0.3 <= x <= 1.2:
        raise ValueError("%s = %s is outside the plausible range" % (what, x))
    return x


def pv_lever(src, pv):
    """B2 (3bt W3): the PV cap as a planner lever in a cell: (import gain of PV, measured PV columns or None). The gain
    is minus the fit's coefficient of pv_total_kw, as ch6_import_gains.pv_gain takes it at 7 MVA."""
    cell = "src%d_pv%d" % (int(src), int(pv))
    if (int(src), int(pv)) == (7, 1):
        import ch6_import_gains
        g = float(ch6_import_gains.pv_gain())
    else:
        g = _plausible(round(-float(cell_fit(src, pv)["pv_total_kw"]), 3), "the PV gain of %s" % cell)
    return g, measured_pv_k(cell, ch6_kmap.load(ch6_kmap.k_file(int(src), int(pv)))["buses"])


def measured_pv_k(cell, buses, path=None):
    """B2 (3bt W2, W3): pv_k for C5 ({bus: V/kW in the matrix's bus order}) from ch6_pv_columns_R1.json, where each
    measured column is stored as {"bus_order": [...], "v_per_kw": [...]}; None where the cell has none (check P2
    passed). Each value is taken by bus name, never by position."""
    cols = _json(path or PV_COLUMNS_FILE, "the measured PV columns (check P2)")["cells"].get(cell)
    if cols is None:
        raise ValueError("no PV columns recorded for %s" % cell)
    out = {}
    for bus, rec in (cols.get("pv_k") or {}).items():
        order = [str(b) for b in rec["bus_order"]]
        vals = [float(v) for v in rec["v_per_kw"]]
        if len(order) != len(vals) or sorted(order) != sorted(str(b) for b in buses):
            raise ValueError("the PV column of bus %s in %s does not cover the matrix's buses" % (bus, cell))
        out[str(bus)] = [vals[order.index(str(b))] for b in buses]
    return out or None


def building_gains(src, pv):
    """B2 (3bt W3): kW of import per kW of building load at SBRC and Enterprise 1 in a cell; None at 7 MVA, PV x1, where
    the runtime takes ch6_import_gains.building_gains() itself."""
    if (int(src), int(pv)) == (7, 1):
        return None
    c = cell_fit(src, pv)
    return [_plausible(round(float(c[k]), 3), "the building gain %s" % k) for k in ("sbrc_bldg_kw", "ent1_bldg_kw")]


def config(r, target, setting, *, engine_path, s, curve_v, scale_s, out_dir, tag, pert_args=(), perturbed_k=None,
           perfect_file=None, hvac_cfg=None):
    """(cfg for ch6_c5.C5Runtime, envelope dict or None for the minute hook, the record of the configuration written to
    the run's metadata). Raises for an arm or variant that this build does not make (fc_ar1 and the OFO arms belong to
    drop B2), for a 25 MVA planner run whose inverter check (Part 1b Section 9) is missing or failed, and for an export
    run whose export limit is 0 kW."""
    arm, v = r["arm"], r["variant"]
    if arm not in PLANNER_ARMS + HOOK_ARMS:
        raise ValueError("%s is not a planner or hook arm" % arm)
    if v == "fc_ar1" or arm in ("OFO", "C5_OFO"):
        raise ValueError("%s belongs to drop B2, which this build does not hold" % r["name"])
    st = dict(SETTINGS[int(setting)])
    if v == "gates_toggled":
        st["gates"] = not st["gates"]
    w = ALL[r["window"]]
    planner_arm = arm in PLANNER_ARMS
    if planner_arm and int(r["pv"]) != 1:
        qg = _json(QGUARD_FILE, "the inverter check at PV x%d" % int(r["pv"]))
        cell = "src%d_pv%d" % (int(r["src"]), int(r["pv"]))
        if not (qg.get("cells", {}).get(cell, {}).get("pass") is True):
            raise ValueError("the inverter check of %s is not passed (%s); no C5 or C5-NV run is made there"
                             % (cell, QGUARD_FILE))
    g_imp, g_rec = gains(r["src"], r["pv"])
    if v == "beta0":
        bk = zero_backoffs()
    else:
        bk = backoffs(st["decay_h"], "0.01" if v == "alpha001" else "0.05")
    # B2: the mechanism arm planner_alone is defined for I1 only (ch6_c5); it keeps I1 under the I2 default
    iface, width = IFACE.get(v, ("I1", 1.0) if v == "planner_alone" else DEFAULT_INTERFACE)
    planner = arm in PLANNER_ARMS
    cfg = {"engine_path": engine_path, "s": s, "curve_v": curve_v, "k_file": ch6_kmap.k_file(int(r["src"]), int(r["pv"])),
           "switch_on_min": int(w["switch_on_min"]) if planner else 10 ** 9, "target_v": float(target),
           "backoffs": {k: bk[k] for k in ("lead_edges_h", "tod_edges_h", "beta_lo", "beta_hi")},
           "voltage_rows": arm == "C5", "time_budget_s": TIME_BUDGET_S,
           # B2 (3bt W1, W4): a one-week window on D keeps D's history length, so that it equals D's first week
           "stop_min": int(ALL["D"]["end_min"] if r["window"] == "D1W" else w["end_min"]),
           "scale_s": float(scale_s), "simultaneous": "allow", "interface": iface, "width_mult": float(width),
           "reference": "idle", "tier_order": "services_first", "import_gain": dict(g_imp),
           "fail_dir": out_dir, "fail_prefix": tag, "plan_trajectories": False,
           "hedge": dict(HEDGE) if arm == "C5" else None,
           "dump_at": list(range(DUMP_DAY_SMOKE * 1440, (DUMP_DAY_SMOKE + 1) * 1440, 15))
           if (r["window"] == "SMOKE" and arm == "C5" and r["variant"] == "smoke" and not r["pert"]) else [],
           "pv_scale": float(r["pv"]),
           "offset_decay_h": st["decay_h"],
           "gate": dict(GATE) if (st["gates"] and planner) else None,
           "price_gate": dict(PRICE_GATE) if (st["gates"] and arm == "C5") else None,
           "envelope": None, "evening_reserve": None}
    integrated = arm in INTEGRATED_ARMS and v != "hvac_off"
    if arm in INTEGRATED_ARMS:                                    # B2 (3bt W3): the integrated levers
        g_pv, pv_k = pv_lever(r["src"], r["pv"])
        cfg["pv_cap"] = {"mode": "plan"}
        cfg["import_gain_pv"] = g_pv
        if pv_k:
            cfg["pv_k"] = pv_k
        if v != "hvac_off":
            if not hvac_cfg:
                raise ValueError("%s needs the HVAC lever's configuration (surface and profiles)" % r["name"])
            cfg["hvac"] = dict(hvac_cfg)
            bg = building_gains(r["src"], r["pv"])
            if bg is not None:
                cfg["hvac"]["import_gain"] = bg
    if v == "planner_alone":
        cfg["planner_alone"] = True
    if v == "h24_notail":
        cfg["horizon"] = {"n_tail": 0}
    if v == "no_reserve":
        cfg["omega"] = 0.0
    if v == "fc_perfect":
        if not perfect_file or not os.path.isfile(perfect_file):
            raise FileNotFoundError("fc_perfect needs the history record of the primary run (%s)" % perfect_file)
        cfg["perfect"] = {"file": perfect_file}
    kf = k_factor(perturbed_k, r["src"], r["pv"], list(pert_args)) if perturbed_k is not None else None
    if kf is not None:
        cfg["k_factor"] = kf
    age, sd = telemetry(list(pert_args))
    if age > 1:
        cfg["v_age_min"] = age
    if sd > 0:
        cfg["v_noise_sd_v"], cfg["v_noise_seed"] = sd, NOISE_SEED_C5
    env = None
    if v in ENV:
        lvl = ENV[v]
        env = {"level": lvl, "file": EXPORT_FILE if lvl == "export" else None, "margin_kw": ENV_MARGIN_KW}
        if lvl == "export":
            ex = _json(EXPORT_FILE, "the export limit at 25 MVA")
            if not float(ex.get("export_limit_kw", 0.0)) > 0.0:
                raise ValueError("the export limit is 0 kW: the export runs are not made (Part 1b Section 9)")
        cfg["envelope"] = {"level": lvl, "file": env["file"]}
        if planner and lvl != "export":
            cfg["evening_reserve"] = {"omega_factor": EVENING["omega_factor"], "margin_kw": ENV_MARGIN_KW}
    elif arm in HOOK_ARMS:
        raise ValueError("%s: the C4E arm runs only with an envelope" % r["name"])
    meta = {"setting": int(setting) if planner else None, "setting_def": SETTINGS[int(setting)] if planner else None,
            "variant": v, "interface": iface, "hvac": bool(integrated), "pv_cap": arm in INTEGRATED_ARMS,
            "width_mult": float(width), "backoffs": bk["source"], "import_gains": g_rec, "envelope": env,
            "perfect_file": os.path.basename(perfect_file) if v == "fc_perfect" else None,
            "pert_args": list(pert_args)}
    return cfg, env, meta
