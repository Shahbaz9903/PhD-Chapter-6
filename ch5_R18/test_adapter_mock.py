"""test_adapter_mock.py - Integration test of the R2 adapter against the REAL
g2b_engine.run_cosim loop (release-verified engine file), in seconds.

Only the parts that need external files or FMUs are replaced, inside the
imported module object (the engine FILE is untouched):
  OpenDSSWrapper   -> FakeDSS: voltage = base + K x injections, where K is
                      the released K_matrix.json (so a correct adapter must
                      predict dv exactly up to the fake's solver noise);
  FMUDualBuilding  -> FakeTwin (mode-dependent HVAC power, zone temperature);
  PVInterpolator   -> FakePV (engine PV_SYSTEMS, daytime half-sine);
  ResponsiveBuildingManager -> FakeResp (engine interface).
BESSController, EVFleetModel, is_tou_peak, _set_bess_signals,
_apply_inverter_control and the whole minute loop are the engine's own.

Tests
  M1 Gate 2a analogue: plain TOU reference vs adapter C0 (features off)
     -> identical engine DataFrames.
  M2 SoC clip: SBRC started near the top rail. Features off reproduce the
     engine defect (logged command zeroed after the network absorbed it);
     features on conserve energy every minute.
  M3 C2 uses tou_step(minute, dt): peak-window discharge appears on weekdays.
  M4 C3 bookkeeping: dv_pred equals dv_meas to the fake's noise on every
     dispatch minute (sign conventions end to end).
  M5 Mode encoding: the modes C3 commands at minute t are the modes the
     engine logs at t+1, for both twins independently.
  M6 Delivery check: a storage unit that silently delivers nothing is
     excluded within the 15-minute window.
  M7 Determinism: two C3 runs give identical engine and side logs.
  M8 Block E prober: probing every 5 minutes leaves every control channel
     identical and voltages within the fake's solver noise, and the measured
     sensitivities equal the fake network's own K (signs and units end to end).
  M9 As-built source override, against the REAL engine's _apply_weak_grid:
     exactly the Vsource edit is suppressed; every PV and storage edit passes.
  M10 Warm-up transparency (R6): state minutes cover every simulated minute;
     logged counts equal the engine's logged states; SoC at log start equals
     the first logged row's SoC minus that minute's energy step.
  M11 Horizon independence (R7, mock analogue of Gate W): a 5-day C3 run
     reproduces a 3-day run over their shared logged days, bit for bit
     (real EV generator, real engine loop, adapter; FMUs are faked here).
"""
from __future__ import annotations

import copy
import importlib.util
import json
import math
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    M = ch5_guard.require(__file__, inputs=("g2b_engine.py", "Fb_Lookup_Table_v4.xlsx"))
else:
    M = ch5_guard.load_manifest()
import ch5_adapter as ad  # noqa: E402
from vr_c3 import C3Controller, C3Config, load_k  # noqa: E402
from vr_c2 import C2Controller, LadderConfig  # noqa: E402
from vr_frontend import FrontEndConfig, ConditioningConfig  # noqa: E402
from fb_query import FbSurface  # noqa: E402

K = load_k(HERE / "K_matrix.json")
UNIT_BUS = {"SBRC": "17", "MikeCodd": "12", "SciSpace": "12", "iAccel": "11",
            "AIIM": "10", "Central": "13", "Ent1": "14"}
BUS_LEVER = {"17": "bess:SBRC", "16": "bess:SBRC", "12": "bess:MikeCodd",
             "11": "bess:iAccel", "10": "bess:AIIM", "13": "bess:Central",
             "14": "bess:Ent1"}


def kval(bus, lever):
    v = K["K"][bus].get(lever, float("nan"))
    if np.isfinite(v):
        return v
    return 1.5e-5 if lever == f"own:{bus}" else 0.0


# ------------------------------------------------------------------ fakes
class _Circuit:
    def __init__(self, owner):
        self.o = owner

    def set_active_element(self, name):
        self.o._active = name

    @property
    def total_power(self):
        return [-self.o._grid, 0.0]

    @property
    def losses(self):
        return [1000.0 * 1e-5 * self.o._grid ** 2, 0.0]


class _Elem:
    def __init__(self, owner):
        self.o = owner

    @property
    def powers(self):
        kind, name = self.o._active.split(".", 1)
        if kind == "Storage":
            p = self.o.storage_actual(name)
        else:
            p = self.o.pv_kw(name)
        return [-p / 3, 0.0] * 3


class FakeDSS:
    base_pu = {"2": 0.96, "4": 0.96, "10": 0.935, "11": 0.95, "12": 0.95,
               "13": 0.95, "14": 0.93, "16": 0.965, "17": 0.965}
    trip: set = set()                     # storage names that deliver nothing
    dip: dict = {}                        # evening (17:00-23:00) depression, pu

    def __init__(self, path):
        self.loads, self.storage, self.irr = {}, {}, {}
        self.pvq, self.stq = {}, {}
        self.src = 0.0
        self._prev = None
        self._v = {}
        self._grid = 0.0
        self.dss = type("D", (), {})()
        self.dss.circuit = _Circuit(self)
        self.dss.cktelement = _Elem(self)
        self.minute = 0

    def cmd(self, s):
        if s.startswith("Vsource.Source.pu="):
            self.src = float(s.split("=")[1]) - 1.0

    def set_time_minute(self, m):
        self.minute = m

    def update_load_kw(self, name, kw, pf=None):
        self.loads[name] = float(kw)

    def update_pv_irrad(self, name, pu):
        self.irr[name] = float(pu)

    def update_storage_kw(self, name, kw):
        self.storage[name] = float(kw)

    def set_pv_kvar(self, name, q):
        self.pvq[name] = float(q)

    def set_storage_kvar(self, name, q):
        self.stq[name] = float(q)

    def storage_actual(self, name):
        return 0.0 if name in type(self).trip else self.storage.get(name, 0.0)

    def pv_kw(self, name):
        kva = PV_KVA[name]
        return kva * self.irr.get(name, 0.0)

    def solve(self):
        cos = ENG
        inj = {}
        for n, kw in self.storage.items():
            inj[f"bess:{ad.UNIT_OF[n]}"] = inj.get(f"bess:{ad.UNIT_OF[n]}", 0.0) + self.storage_actual(n)
        inj["ev"] = -self.loads.get(cos.EV_LOAD_NAME, 0.0)
        inj["sbrc_hvac"] = -self.loads.get(cos.SBRC_LOAD_NAME, 0.0)
        inj["ent1_hvac"] = -self.loads.get(cos.ENT1_LOAD_NAME, 0.0)
        inj["resp_dr"] = -sum(v for n, v in self.loads.items() if n.startswith("R_"))
        pv_bus = {}
        for n, b, kva, f in cos.PV_SYSTEMS:
            pv_bus[b] = pv_bus.get(b, 0.0) + self.pv_kw(n)
        exact = {}
        h = (self.minute % 1440) / 60.0
        evening = 17.0 <= h < 23.0
        for bus in cos.MONITOR_BUSES:
            v = type(self).base_pu[bus] + self.src
            if evening:
                v -= type(self).dip.get(bus, 0.0)
            for lev, u in inj.items():
                v += kval(bus, lev) * u
            for b, kw in pv_bus.items():
                v += kval(bus, BUS_LEVER[b]) * kw
            exact[bus] = v
        if self._prev is None:
            self._v = exact
        else:                                   # initial-guess dependence
            self._v = {b: exact[b] + 1e-3 * (self._prev[b] - exact[b]) for b in exact}
        self._prev = dict(self._v)
        self._grid = -sum(inj.values()) - sum(pv_bus.values())

    def get_voltages_pu(self, buses=None):
        return dict(self._v)

    def get_total_power_kw(self):
        return self._grid

    def get_losses_kw(self):
        return 1e-5 * self._grid ** 2

    def get_pv_kw(self, name):
        return self.pv_kw(name)


class FakeTwin:
    def __init__(self, name, *a, **k):
        self.name, self._use_sf, self._sf = name, False, None
        self.T = 23.0

    def initialize(self, *a):
        pass

    def finalize(self):
        pass

    def step(self, t_s, mode):
        minute = int(t_s // 60)
        h = (minute % 1440) / 60.0
        wk = ((minute // 1440) + 6) % 7 < 5
        occ = wk and 8 <= h < 18
        if self.name == "SBRC":
            hvac = (6.0 - 1.2 * (mode - 3)) if occ else 0.4
            hvac = max(0.2, hvac)
            base = 60.0
        else:
            hvac = 60.0 if occ else 3.265
            if mode in (0, 2) and occ:
                hvac = 3.265
            base = 40.0
        self.T += 0.02 * (24.0 - self.T)
        return {"P_total_kW": base + hvac, "P_HVAC_kW": hvac,
                "T_zone_C": self.T, "T_out_C": 25.0}


class FakePV:
    def __init__(self, n_days=2, **k):
        self.kva_map = dict(PV_KVA)
        self.bus_map = {n: b for n, b, kva, f in ENG.PV_SYSTEMS}
        self._vv_qprev = {n: 0.0 for n in self.kva_map}
        self._vw_prev = {n: 0.0 for n in self.kva_map}

    def _pu(self, minute):
        h = (minute % 1440) / 60.0
        return max(0.0, math.sin((h - 6) / 12 * math.pi)) if 6 <= h <= 18 else 0.0

    def get_all_pu(self, minute):
        return {n: self._pu(minute) for n in self.kva_map}

    def get_all_kw(self, minute):
        return {n: self.kva_map[n] * self._pu(minute) for n in self.kva_map}


class _RB:
    def __init__(self, name, bus, kw):
        self.name, self.bus, self.kw = name, bus, kw
        self.dr_state, self.dr_fraction = 0.0, 0.30
        self._last_base_kw = self._last_cmd_kw = 0.0


class FakeResp:
    def __init__(self, dss, csv_dir=None, n_days=2):
        self.dss = dss
        self.buildings = {n: _RB(n, b, kw) for n, b, kw in
                          (("R_SciCentre", "2", 150), ("R_AIIM1", "10", 200),
                           ("R_iAccel", "11", 120), ("R_MikeCodd", "12", 180),
                           ("R_Central", "13", 160), ("R_Ent2", "14", 140),
                           ("R_CampEast", "16", 220))}

    def build_from_dss(self, exclude=()):
        pass

    def initialise_zip(self):
        pass

    def set_dr(self, f, only=None):
        for b in self.buildings.values():
            b.dr_state = float(f)

    def step(self, minute):
        h = (minute % 1440) / 60.0
        shape = 0.6 + 0.4 * max(0.0, math.sin((h - 7) / 12 * math.pi))
        for b in self.buildings.values():
            base = b.kw * shape
            new = base * (1.0 - b.dr_fraction * b.dr_state)
            self.dss.update_load_kw(b.name, new)
            b._last_base_kw, b._last_cmd_kw = base, new

    def total_base_kW(self):
        return sum(b._last_base_kw for b in self.buildings.values())

    def total_commanded_kW(self):
        return sum(b._last_cmd_kw for b in self.buildings.values())

    def total_curtailed_kW(self):
        return self.total_base_kW() - self.total_commanded_kW()

    def load_by_bus(self):
        d = {}
        for b in self.buildings.values():
            d[b.bus] = d.get(b.bus, 0.0) + b._last_cmd_kw
        return d


# --------------------------------------------------------------- harness
ENG = None
PV_KVA = {}


def fresh_engine(pv_scale=6.0, src_pu=1.0, sbrc_soc0=None):
    """Load the release-verified engine afresh, patch fakes into the module."""
    global ENG, PV_KVA
    for k in ("g2b_engine",):
        sys.modules.pop(k, None)
    path = ch5_guard.input_path("g2b_engine.py", M)
    spec = importlib.util.spec_from_file_location("g2b_engine", str(path))
    eng = importlib.util.module_from_spec(spec)
    sys.modules["g2b_engine"] = eng
    spec.loader.exec_module(eng)
    ENG = eng
    eng.PV_SCALE = pv_scale
    PV_KVA = {n: kva * pv_scale for n, b, kva, f in eng.PV_SYSTEMS}
    # fresh subclasses per engine so hooks never accumulate across runs
    # (the real driver runs one process per run; this mirrors that)
    base = dict(FakeDSS.base_pu)
    dip = {}
    if src_pu < 1.0:                     # contingency: evening event at 17 and 10
        base.update({"17": 0.950, "16": 0.955, "10": 0.950})
        dip = {"17": 0.030, "16": 0.010, "10": 0.035}
    eng.OpenDSSWrapper = type("FakeDSS_run", (FakeDSS,),
                              {"base_pu": base, "dip": dip, "trip": set()})
    eng.FMUDualBuilding = type("FakeTwin_run", (FakeTwin,), {})
    eng.PVInterpolator = FakePV
    eng.ResponsiveBuildingManager = FakeResp
    eng.SIM_DAYS, eng.STOP_TIME_MIN, eng.LOG_FROM_MIN = 3, 3 * 1440, 1440
    eng.START_TIME_MIN, eng.TIMESTEP_MIN = 0, 1
    eng.OUTPUT_DIR = tempfile.mkdtemp()
    eng.USE_ENT1_FMU = True
    eng.V_LIMIT_LOWER, eng.V_LIMIT_UPPER = 216 / 250, 253 / 250
    eng.VV_V1, eng.VV_V2, eng.VV_V3, eng.VV_V4 = 220 / 250, 228 / 250, 240 / 250, 250 / 250
    eng.VW_V_START, eng.VW_V_END = 246 / 250, 253 / 250
    eng.plot_power_flows = lambda *a, **k: None
    eng.plot_control_voltage = lambda *a, **k: None
    eng.print_summary = lambda *a, **k: None
    if sbrc_soc0 is not None:
        eng.BESS_CONFIGS = copy.deepcopy(eng.BESS_CONFIGS)
        eng.BESS_CONFIGS[0]["soc_init_pct"] = sbrc_soc0
    ad.install_mode_tables(eng)
    return eng


def reference_controller(eng):
    def ctl(voltages, current_dr, minute, bess_list, ev, resp_mgr):
        for b in bess_list:
            b.tou_step(minute, 1.0)
        ev.set_limit(100.0)
        resp_mgr.set_dr(0.0)
        return {"state": "NORMAL", "worst_v": float("nan"), "worst_bus": "N/A", "hvac_dr": 0}
    return ctl


def adapter(eng, kind, feats, src_pu=1.0, core=None):
    h = ad.Hooks()
    h.install(eng, src_pu)
    return ad.Ch5Controller(kind, eng, h, feats, core=core, k_matrix=K,
                            log_from_min=eng.LOG_FROM_MIN), h


def quiet(fn, *a, **k):
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")
    return bool(cond)


def c3_core(eng, **cfg):
    surf = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx", M))
    fe = FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
    return C3Controller(C3Config(**cfg), fe, ConditioningConfig(), surf, K)


def main() -> int:
    ok = []

    # M1 -----------------------------------------------------------------
    eng = fresh_engine()
    ref = quiet(eng.run_cosim, "ref", reference_controller(eng), volt_var=False)
    eng = fresh_engine()
    ctl, _ = adapter(eng, "C0", ad.Features(False, False))
    off = quiet(eng.run_cosim, "off", ctl, volt_var=False)
    same = ref.shape == off.shape and all(
        bool(((ref[c] == off[c]) | (ref[c].isna() & off[c].isna())).all()) for c in ref.columns)
    ok.append(check("M1 Gate 2a analogue: reference == adapter C0 (features off), every cell",
                    same, f"{ref.shape[0]} rows x {ref.shape[1]} cols"))

    # M2 -----------------------------------------------------------------
    def energy_breaks(df, cfg0):
        soc, kw = df["bess_sbrc_soc"].to_numpy(), df["bess_sbrc_kw"].to_numpy()
        kwh, eta = cfg0["kwh_rated"], cfg0["eta"]
        bad = 0
        for i in range(1, len(df)):
            e = kw[i] / 60.0
            exp = -100 * (e / eta) / kwh if e > 0 else 100 * (-e * eta) / kwh
            if abs((soc[i] - soc[i - 1]) - exp) > 1e-9:
                bad += 1
        return bad
    eng = fresh_engine(sbrc_soc0=94.2)
    ctl, _ = adapter(eng, "C0", ad.Features(False, False))
    d_off = quiet(eng.run_cosim, "m2off", ctl, volt_var=False)
    b_off = energy_breaks(d_off, eng.BESS_CONFIGS[0])
    eng = fresh_engine(sbrc_soc0=94.2)
    ctl, _ = adapter(eng, "C0", ad.Features(False, True))
    d_on = quiet(eng.run_cosim, "m2on", ctl, volt_var=False)
    b_on = energy_breaks(d_on, eng.BESS_CONFIGS[0])
    ok.append(check("M2 SoC clip: engine defect reproduced with clip off, energy conserved with clip on",
                    b_off > 0 and b_on == 0 and ctl.n_clip_min > 0,
                    f"energy-balance breaks: off {b_off}, on {b_on}; clip minutes {ctl.n_clip_min}"))

    # M3 -----------------------------------------------------------------
    eng = fresh_engine(src_pu=0.97)
    fe = FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
    h = ad.Hooks(); h.install(eng, 0.97)
    core = C2Controller(LadderConfig(background_rule="tou_shadow"), fe, ConditioningConfig(),
                        zone_temps=lambda: [h.twin.get("SBRC", {}).get("T_zone_C"),
                                            h.twin.get("Ent1", {}).get("T_zone_C")])
    ctl = ad.Ch5Controller("C2", eng, h, ad.Features(True, True), core=core,
                           k_matrix=K, log_from_min=eng.LOG_FROM_MIN)
    d2 = quiet(eng.run_cosim, "c2", ctl, volt_var=True)
    peak = d2["minute"].map(lambda mm: eng.is_tou_peak(int(mm)))
    tou_dis = d2[[c for c in d2.columns if c.endswith("_mode") and c.startswith("bess_")]] \
        .apply(lambda r: (r == "TOU_DISCH").any(), axis=1)
    n_peak, n_off = int((tou_dis & peak).sum()), int((tou_dis & ~peak).sum())
    ok.append(check("M3 C2 tou_shadow: TOU discharge only inside weekday peak (real minute reaches tou_step)",
                    n_peak > 0 and n_off == 0 and len(set(d2["state"])) >= 2,
                    f"TOU_DISCH minutes: peak {n_peak}, off-peak {n_off}; "
                    f"states {sorted(set(d2['state']))}"))

    # M4/M5 --------------------------------------------------------------
    eng = fresh_engine(src_pu=0.97)
    core = c3_core(eng)
    ctl, _ = adapter(eng, "C3", ad.Features(True, True), src_pu=0.97, core=core)
    d3 = quiet(eng.run_cosim, "c3", ctl, volt_var=True)
    log = pd.DataFrame(ctl.rows)
    rel = []
    for c in [c for c in log.columns if c.startswith("dv_pred_")]:
        bus = c[8:]
        p, mm = log[c], log[f"dv_meas_{bus}"]
        sel = p.abs() >= 0.1 / 250
        if sel.any():
            rel.extend(((mm[sel] - p[sel]) / p[sel]).abs().tolist())
    disp = int((log["state"] != "NORMAL").sum())
    rel = np.array(rel)
    ok.append(check("M4 C3 bookkeeping: predicted dV matches measured dV (sign conventions end to end)",
                    len(rel) > 50 and disp > 0 and np.median(rel) < 0.005 and rel.max() < 0.02,
                    f"{len(rel)} bus-minutes with |pred| >= 0.1 V; median rel err "
                    f"{100*np.median(rel):.3f} %, max {100*rel.max():.3f} %; {disp} non-normal minutes"))
    th = log[log.get("sbrc_mode", pd.Series(3, index=log.index)) != 3]
    n_alloc = int(th.c3_alloc.str.contains("sbrc_hvac").sum()) if len(th) else 0
    n_fb = int((th.c3_fallback > 0).sum()) if len(th) else 0
    print(f"      (info) SBRC away from baseline: {len(th)} min (surface-allocated {n_alloc}, "
          f"fallback {n_fb}, held {len(th) - n_alloc - n_fb})")
    eng = fresh_engine()
    pairs = [(s, e) for s in ad.SBRC_MODES for e in ad.ENT1_MODES]
    sent = {}

    def scripted(voltages, current_dr, minute, bess_list, ev, resp_mgr):
        for b in bess_list:
            b.tou_step(minute, 1.0)
        s, e = pairs[(minute // 7) % len(pairs)]
        sent[minute] = (s, e)
        return {"state": "NORMAL", "worst_v": float("nan"), "worst_bus": "N/A",
                "hvac_dr": ad.mode_code(s, e)}
    dm = quiet(eng.run_cosim, "m5", scripted, volt_var=False)
    hits = [(sent[m - 1], (int(r.hvac_mode), int(r.hvac_mode_ent1)))
            for m, r in zip(dm.minute, dm.itertuples()) if m - 1 in sent]
    match = all(a == b for a, b in hits)
    seen = {b for a, b in hits}
    ok.append(check("M5 mode encoding: every (SBRC, Ent1) pair commanded at t is applied at t+1",
                    match and seen == set(pairs),
                    f"{len(hits)} minutes; {len(seen)}/18 pairs exercised; baseline code "
                    f"{ad.mode_code(3, 1)}"))

    # M6 -----------------------------------------------------------------
    eng = fresh_engine(src_pu=0.97)
    eng.OpenDSSWrapper.trip = {"BESS_AIIM"}
    core = c3_core(eng)
    ctl, _ = adapter(eng, "C3", ad.Features(True, True), src_pu=0.97, core=core)
    quiet(eng.run_cosim, "m6", ctl, volt_var=True)
    ev_ = [e for e in core.delivery_events if e["lever"] == "bess:AIIM"]
    others = [e for e in core.delivery_events if e["lever"] != "bess:AIIM"]
    ok.append(check("M6 delivery check: silent non-delivery (AIIM) excluded; no healthy lever excluded",
                    len(ev_) >= 1 and not others,
                    f"AIIM exclusions {len(ev_)} (first at minute {ev_[0]['minute'] if ev_ else None}); "
                    f"other exclusions {len(others)}"))

    # M7 -----------------------------------------------------------------
    def c3_run():
        e = fresh_engine(src_pu=0.97)
        cc = c3_core(e)
        c, _ = adapter(e, "C3", ad.Features(True, True), src_pu=0.97, core=cc)
        d = quiet(e.run_cosim, "m7", c, volt_var=True)
        return d, pd.DataFrame(c.rows)
    (da, la), (db, lb) = c3_run(), c3_run()
    ok.append(check("M7 determinism: two C3 runs identical (engine and side log)",
                    da.equals(db) and la.equals(lb)))

    # M8 -----------------------------------------------------------------
    import build_k_probe as bk
    eng = fresh_engine()
    ca, _ = adapter(eng, "C0", ad.Features(True, True))
    da = quiet(eng.run_cosim, "m8a", ca, volt_var=False)
    eng = fresh_engine()
    cb, _ = adapter(eng, "C0", ad.Features(True, True))
    cb.probe_every = 5
    db = quiet(eng.run_cosim, "m8b", cb, volt_var=False)
    vcols = [c for c in da.columns if c.startswith("v_")]
    ctl = [c for c in da.columns if c not in vcols and c not in ("grid_kw", "losses_kw")]
    ctl_same = all(bool(((da[c] == db[c]) | (da[c].isna() & db[c].isna())).all()) for c in ctl)
    dvmax = float(np.nanmax((da[vcols] - db[vcols]).abs().to_numpy()))
    Kp, st = bk.coefficients(pd.DataFrame(cb.probe_rows))
    worst = 0.0
    for lever in ("bess:SBRC", "bess:MikeCodd", "bess:iAccel", "bess:AIIM", "bess:Central",
                  "bess:Ent1", "ev", "sbrc_hvac", "ent1_hvac", "resp_dr"):
        for b in ("10", "11", "12", "13", "14", "16", "17"):
            if lever in Kp[b]:
                ref = kval(b, lever)
                worst = max(worst, abs(Kp[b][lever] - ref) / max(abs(ref), 1e-9))
    ok.append(check("M8 Block E prober: plant untouched by probing; measured K = network K",
                    ctl_same and dvmax < 1e-5 and worst < 0.01 and len(cb.probe_rows) > 1000,
                    f"control identical {ctl_same}; max |dV| from probing {dvmax:.1e} pu; "
                    f"{len(cb.probe_rows)} samples; worst rel. error vs fake K {100 * worst:.3f} %"))

    # M9 -----------------------------------------------------------------
    def weak_grid_commands(override):
        path = ch5_guard.input_path("g2b_engine.py", M)
        sp = importlib.util.spec_from_file_location("g2b_engine_m9", str(path))
        real = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(real)
        real.PV_SCALE = 6.0
        rec = ad.install_source_override(real, keep_as_built=override)
        obj = real.OpenDSSWrapper.__new__(real.OpenDSSWrapper)
        log = []
        obj.dss = type("D", (), {})()
        obj.dss.text = lambda txt: log.append(txt)
        quiet(real.OpenDSSWrapper._apply_weak_grid, obj)
        return log, rec, real
    log_off, rec_off, real = weak_grid_commands(False)
    log_on, rec_on, _ = weak_grid_commands(True)
    vs = lambda L: sum(1 for x in L if x.lower().startswith("edit vsource.source"))
    pv = lambda L: sum(1 for x in L if x.lower().startswith("edit pvsystem."))
    st_ = lambda L: sum(1 for x in L if x.lower().startswith("edit storage."))
    ok.append(check("M9 as-built override on the real _apply_weak_grid: only the Vsource edit removed",
                    vs(log_off) == 1 and vs(log_on) == 0 and rec_on["suppressed"] == 1
                    and pv(log_on) == pv(log_off) == len(real.PV_SYSTEMS)
                    and st_(log_on) == st_(log_off) == len(real.BESS_CONFIGS),
                    f"Vsource edits: weak {vs(log_off)}, as-built {vs(log_on)}; PV edits "
                    f"{pv(log_on)}/{len(real.PV_SYSTEMS)}; storage edits {st_(log_on)}/{len(real.BESS_CONFIGS)}"))

    # M10 ----------------------------------------------------------------
    eng = fresh_engine(src_pu=0.97)
    c10, _ = adapter(eng, "C3", ad.Features(True, True), core=c3_core(eng))
    d10 = quiet(eng.run_cosim, "m10", c10, volt_var=True)
    total = sum(sum(v.values()) for v in c10.state_minutes.values())
    logged_ok = c10.state_minutes["logged"] == {k: int(v) for k, v in d10["state"].value_counts().items()}
    worst = 0.0
    for cfg in eng.BESS_CONFIGS:
        n = cfg["name"].lower()
        kw, soc1 = float(d10[f"{n}_kw"].iloc[0]), float(d10[f"{n}_soc"].iloc[0])
        if abs(kw) < 1e-3:
            step = 0.0
        else:
            e = kw / 60.0
            step = (-100 * (e / cfg["eta"]) / cfg["kwh_rated"] if e > 0
                    else 100 * (-e * cfg["eta"]) / cfg["kwh_rated"])
        worst = max(worst, abs((soc1 - step) - c10.soc_at_log_start[cfg["name"]]))
    ok.append(check("M10 warm-up transparency: state minutes, logged counts, SoC at log start",
                    total == eng.STOP_TIME_MIN and logged_ok and worst < 1e-9,
                    f"{total} state-minutes for {eng.STOP_TIME_MIN} simulated; warm-up "
                    f"{c10.state_minutes['warmup']}; logged counts match engine: {logged_ok}; "
                    f"SoC snapshot error {worst:.1e} %-pts"))

    # M11 ----------------------------------------------------------------
    def horizon_run(days):
        e = fresh_engine(src_pu=0.97)
        e.SIM_DAYS, e.STOP_TIME_MIN = days, days * 1440
        c, _ = adapter(e, "C3", ad.Features(True, True), core=c3_core(e))
        return quiet(e.run_cosim, f"m11_{days}", c, volt_var=True), pd.DataFrame(c.rows)
    d3, l3 = horizon_run(3)
    d5, l5 = horizon_run(5)
    d5s, l5s = d5[d5["minute"] < 3 * 1440].reset_index(drop=True), l5[l5["minute"] < 3 * 1440].reset_index(drop=True)
    def same(x, y):
        return list(x.columns) == list(y.columns) and len(x) == len(y) and all(
            bool(((x[c] == y[c]) | (x[c].isna() & y[c].isna())).all()) for c in x.columns)
    ok.append(check("M11 horizon independence: 5-day run reproduces the 3-day run over shared days",
                    same(d3, d5s) and same(l3, l5s) and len(d5) > len(d3),
                    f"engine {len(d3)} shared rows identical: {same(d3, d5s)}; side log identical: "
                    f"{same(l3, l5s)}; longer run rows {len(d5)}"))

    print("=" * 74)
    print(f"Adapter integration (real engine loop, fake network): {sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
