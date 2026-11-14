"""test_c2plus.py - C2+ is the conference ladder applied additively (R9).

P1 TOU command 0 every minute: C2+ and C2 issue identical battery, EV, DR
   and HVAC outputs at every minute of a synthetic event trace.
P2 TOU command non-zero (discharging by day, charging by night): the target
   C2+ hands to the inherited ladder logic equals clip(P_TOU + C2's own
   target, -rating, +rating) at every call, on the same severity trace.
P3 Real engine loop (fake network, undervoltage cell): C2+ discharges beyond
   the TOU schedule over its UNDERVOLTAGE minutes (the criterion C2 failed
   in Gate 3b) with no SoC-closure break.
P4 gate3c_check on four mock-engine runs (two C2P, two C1 baselines named as
   R8 runs) in a TEMPORARY folder: six criteria evaluated; integrity,
   physical validity and response direction pass.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    M = ch5_guard.require(__file__, inputs=("g2b_engine.py",))
else:
    M = ch5_guard.load_manifest()
import vr_c2  # noqa: E402
from vr_c2 import C2Controller, LadderConfig  # noqa: E402
from vr_c2plus import C2PlusController  # noqa: E402
from vr_frontend import FrontEndConfig, ConditioningConfig  # noqa: E402

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]


class Bat:
    def __init__(self, name, bus, rating):
        self.name, self.bus, self.kw_rated, self.cmd_kw = name, bus, rating, 0.0
        self.out = []

    def set_voltage_discharge(self, p): self.cmd_kw = p; self.out.append(p)
    def set_voltage_charge(self, p): self.cmd_kw = -p; self.out.append(-p)
    def set_idle(self): self.cmd_kw = 0.0; self.out.append(0.0)


class EV:
    def __init__(self): self.limits = []
    def set_limit(self, x): self.limits.append(round(x, 9))


class Resp:
    def __init__(self): self.dr = []
    def set_dr(self, x): self.dr.append(round(x, 9))


def trace(n=600):
    """Normal, then undervoltage deepening, then overvoltage, then normal (pu)."""
    v = []
    for t in range(n):
        if t < 60:
            base = 0.94
        elif t < 300:
            base = 0.94 - 0.06 * min(1.0, (t - 60) / 120)
        elif t < 360:
            base = 0.94
        elif t < 540:
            base = 1.0 + 0.012 * min(1.0, (t - 360) / 60)
        else:
            base = 0.95
        v.append({b: base + 0.001 * i for i, b in enumerate(BUSES)})
    return v


def run(cls, tou_fn):
    fe = FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
    c = cls(LadderConfig(background_rule="tou_shadow", enable_hvac=True), fe, ConditioningConfig(),
            zone_temps=lambda: [23.0, 23.0])
    bats = [Bat("BESS_SBRC", "17", 400.0), Bat("BESS_AIIM", "10", 220.0), Bat("BESS_Ent1", "14", 110.0)]
    ev, resp, hv = EV(), Resp(), []
    for t, v in enumerate(trace()):
        for b in bats:
            b.cmd_kw = tou_fn(t, b)                  # the adapter's tou_step, before the controller
        r = c(v, 0, 600 + t, bats, ev, resp)          # minute 600+ : occupied hours
        hv.append(r.get("hvac_dr"))
    return bats, ev, resp, hv


def p1():
    a = run(C2Controller, lambda t, b: 0.0)
    b = run(C2PlusController, lambda t, b: 0.0)
    same = (all(x.out == y.out for x, y in zip(a[0], b[0])) and a[1].limits == b[1].limits
            and a[2].dr == b[2].dr and a[3] == b[3])
    n_ev = sum(1 for x in a[3] if x not in (0, None))
    return same, f"identical outputs over {len(a[3])} minutes (HVAC levels engaged in {n_ev} minutes)"


def p2():
    rec = []
    orig = C2Controller._apply_bess

    def spy(self, bat, target):
        rec.append((type(self).__name__, bat.name, float(target), float(bat.cmd_kw)))
        return orig(self, bat, target)
    vr_c2.C2Controller._apply_bess = spy
    try:
        tou = lambda t, b: (0.5 * b.kw_rated if t < 300 else -0.6 * b.kw_rated)
        run(C2Controller, tou)
        run(C2PlusController, tou)
    finally:
        vr_c2.C2Controller._apply_bess = orig
    c2 = [r for r in rec if r[0] == "C2Controller"]
    cp = [r for r in rec if r[0] == "C2PlusController"]
    rating = {"BESS_SBRC": 400.0, "BESS_AIIM": 220.0, "BESS_Ent1": 110.0}
    worst = max(abs(p[2] - float(np.clip(p[3] + q[2], -rating[p[1]], rating[p[1]])))
                for p, q in zip(cp, c2)) if cp else float("inf")
    return (len(cp) == len(c2) > 0 and worst < 1e-9,
            f"{len(cp)} event-state calls; max |C2+ target - clip(P_TOU + C2 target)| = {worst:.1e} kW")


def p3():
    import test_adapter_mock as T
    import ch5_adapter as ad
    import gate3_check as g3
    eng = T.fresh_engine(src_pu=0.97)
    h = ad.Hooks(); h.install(eng, 0.97)
    fe = FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
    core = C2PlusController(LadderConfig(background_rule="tou_shadow"), fe, ConditioningConfig(),
                            zone_temps=lambda: [h.twin.get("SBRC", {}).get("T_zone_C"),
                                                h.twin.get("Ent1", {}).get("T_zone_C")])
    ctl = ad.Ch5Controller("C2P", eng, h, ad.Features(True, True), core=core,
                           k_matrix=T.K, log_from_min=eng.LOG_FROM_MIN)
    df = T.quiet(eng.run_cosim, "p3", ctl, volt_var=True)
    import pandas as pd
    lg = pd.DataFrame(ctl.rows)
    U = ["sbrc", "mikecodd", "scispace", "iaccel", "aiim", "central", "ent1"]
    j = df[["minute", "state"] + [f"bess_{u}_kw" for u in U]].merge(
        lg[["minute"] + [f"bess_{u}_bg_kw" for u in U]], on="minute")
    uv = j[j["state"] == "UNDERVOLTAGE"]
    net = float(sum((uv[f"bess_{u}_kw"] - uv[f"bess_{u}_bg_kw"]).sum() for u in U) / 60.0)
    breaks = g3.closure_breaks(df, eng.BESS_CONFIGS)
    return (len(uv) > 0 and net > 0 and breaks == 0,
            f"{len(uv)} UV minutes; net beyond TOU {net:+.1f} kWh; closure breaks {breaks}")


def p4():
    import contextlib, io, json, shutil, tempfile
    import test_adapter_mock as T
    import ch5_adapter as ad
    import gate3c_check as g3c
    out = Path(tempfile.mkdtemp(prefix="gate3c_mock_"))
    rel = M["release"].split("-")[-1]
    hf = {"resp_jitter_reference_minutes": 525600, "fmu_declared_stop_days": 15}
    for pv in ("1", "6"):
        for kind, name in (("C2P", f"CH5{rel}_C2P_pv{pv}_src7_w2"), ("C1", f"CH5{g3c.BASE_REL}_C1_pv{pv}_src7_w2")):
            eng = T.fresh_engine(pv_scale=float(pv), src_pu=0.97)
            h = ad.Hooks(); h.install(eng, 0.97)
            core = None
            if kind == "C2P":
                fe = FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
                core = C2PlusController(LadderConfig(background_rule="tou_shadow"), fe, ConditioningConfig(),
                                        zone_temps=lambda: [h.twin.get("SBRC", {}).get("T_zone_C"),
                                                            h.twin.get("Ent1", {}).get("T_zone_C")])
            ctl = ad.Ch5Controller(kind, eng, h, ad.Features(True, True), core=core,
                                   k_matrix=T.K, log_from_min=eng.LOG_FROM_MIN)
            with contextlib.redirect_stdout(io.StringIO()):
                eng.run_cosim(name, ctl, volt_var=True)
            shutil.copy(Path(eng.OUTPUT_DIR) / f"{name}_results.csv", out / f"{name}_results.csv")
            ctl.write_side_log(out / f"{name}_ch5log.csv")
            meta = {"release": M["release"] if kind == "C2P" else f"CH5-{g3c.BASE_REL}", "status": "complete",
                    "run": name, "controller": kind, "weeks": 2, "horizon_fixes": hf,
                    "controller_config": {"battery_composition": "additive on TOU (C2+)"} if kind == "C2P" else {}}
            (out / f"{name}_meta.json").write_text(json.dumps(meta))
    res = g3c.evaluate(out, M)
    for n, ok, d in res:
        print(f"    {'pass' if ok else 'fail'}  {n:36s} {d}")
    by = {n.split()[0]: ok for n, ok, _ in res}
    shutil.rmtree(out, ignore_errors=True)
    return (len(res) == 6 and by.get("G3c.1") and by.get("G3c.3") and by.get("G3c.6"),
            f"{len(res)} criteria evaluated")


def main() -> int:
    res = [("P1 TOU = 0: C2+ identical to C2", *p1()),
           ("P2 C2+ target = clip(P_TOU + C2 target)", *p2()),
           ("P3 real engine loop: C2+ discharges beyond TOU in undervoltage", *p3()),
           ("P4 gate3c_check on mock runs: 6 criteria; G3c.1, G3c.3, G3c.6 pass", *p4())]
    for n, ok, d in res:
        print(f"{'PASS' if ok else 'FAIL'}  {n}  {d}")
    print("=" * 74)
    k = sum(1 for _, ok, _ in res if ok)
    print(f"C2+ tests: {k}/{len(res)} passed")
    return 0 if k == len(res) else 1


if __name__ == "__main__":
    sys.exit(main())
