"""gate2_check.py - Gate 2 (release R3): the adapter does not alter the plant.

Four smoke runs first, each in its own process (see GATE2_PROCEDURE.md):
    python run_ch5.py --gate2-reference --smoke
    python run_ch5.py --controller C0 --features off   --smoke
    python run_ch5.py --controller C0 --features solve --smoke
    python run_ch5.py --controller C0 --features on    --smoke
then:
    python gate2_check.py

2a    reference vs adapter (off): engine results IDENTICAL, every cell.
2b-i  adapter off vs solve: the post-dispatch solve alone. No SoC clip, so no
      trajectory can diverge: every control channel must be IDENTICAL at every
      minute and voltages may differ only by solver noise, bound 1e-4 pu (the
      engine's own fixed-point tolerance VV_TOL_PU).
2b-ii adapter on: the SoC clip. Every battery's logged SoC change must equal
      its logged command integrated over the step (energy closure) at every
      logged minute, using update_soc's own rules (no change below 1e-3 kW);
      the off run is checked the same way and its breaks are reported as the
      engine defect the clip removes.

R2 defects corrected: clip columns matched EXACTLY ('_clip_kw', not
'_pre_clip_kw'); warm-up clips read from the metadata; the two features are
judged on separate runs.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

TOL_PU = 1e-4
CLOSE_TOL = 1e-9          # SoC percentage points


def load(out, name, m):
    p, mp = out / f"{name}_results.csv", out / f"{name}_meta.json"
    if not p.is_file() or not mp.is_file():
        print(f"missing {p.name} or its meta - run the four smoke runs first")
        raise SystemExit(1)
    meta = json.loads(mp.read_text())
    if meta.get("status") != "complete" or meta.get("release") != m["release"]:
        print(f"{name}: status {meta.get('status')}, release {meta.get('release')} "
              f"- not usable for {m['release']}")
        raise SystemExit(1)
    return pd.read_csv(p), meta


def bess_configs(m):
    """BESS_CONFIGS read from the registered engine file (text, not import)."""
    src = ch5_guard.input_path("g2b_engine.py", m).read_text(encoding="utf-8")
    start = src.index("BESS_CONFIGS = [")
    end = src.index("\n]\n", start) + 2
    ns: dict = {}
    exec(src[start:end], {}, ns)
    return ns["BESS_CONFIGS"]


def closure_breaks(df, cfgs):
    out = {}
    for cfg in cfgs:
        n = cfg["name"].lower()
        soc, kw = df[f"{n}_soc"].to_numpy(), df[f"{n}_kw"].to_numpy()
        bad = 0
        for i in range(1, len(df)):
            if abs(kw[i]) < 1e-3:                       # update_soc returns early
                exp = 0.0
            else:
                e = kw[i] / 60.0
                exp = (-100 * (e / cfg["eta"]) / cfg["kwh_rated"] if e > 0
                       else 100 * (-e * cfg["eta"]) / cfg["kwh_rated"])
            if abs((soc[i] - soc[i - 1]) - exp) > CLOSE_TOL:
                bad += 1
        out[cfg["name"]] = bad
    return out


def main() -> int:
    m = ch5_guard.require(__file__)
    rel = m["release"].split("-")[-1]
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    base = f"CH5{rel}_{{}}_pv6_src25_smoke"
    ref, _ = load(out, base.format("GATE2REF"), m)
    off, _ = load(out, base.format("C0") + "_featoff", m)
    sol, msol = load(out, base.format("C0") + "_featsolve", m)
    on, mon = load(out, base.format("C0"), m)
    ok = True

    # 2a
    same_shape = list(ref.columns) == list(off.columns) and len(ref) == len(off)
    diffs = []
    if same_shape:
        for c in ref.columns:
            eq = (ref[c] == off[c]) | (ref[c].isna() & off[c].isna())
            if not bool(eq.all()):
                diffs.append((c, int((~eq).sum())))
    ok2a = same_shape and not diffs
    print(f"2a    reference vs adapter(off): {len(ref)} rows x {ref.shape[1]} cols -> "
          + ("IDENTICAL" if ok2a else f"DIFFERENT {diffs[:8]}"))
    ok &= ok2a

    # 2b-i
    vcols = [c for c in off.columns if c.startswith("v_")]
    ctl = [c for c in off.columns if c not in vcols
           and c not in ("grid_kw", "losses_kw", "worst_v")]
    ctl_bad = []
    for c in ctl:
        eq = (off[c] == sol[c]) | (off[c].isna() & sol[c].isna())
        if not bool(eq.all()):
            ctl_bad.append((c, int((~eq).sum())))
    dv = float(np.nanmax((sol[vcols] - off[vcols]).abs().to_numpy()))
    dgrid = float(np.nanmax((sol["grid_kw"] - off["grid_kw"]).abs().to_numpy()))
    ok2bi = (not ctl_bad and dv <= TOL_PU
             and msol.get("soc_clip_battery_minutes", 0) == 0)
    print("2b-i  post-dispatch solve only: control channels "
          + ("IDENTICAL" if not ctl_bad else f"DIFFER {ctl_bad[:8]}")
          + f"; max |dV| {dv:.2e} pu ({dv * 250:.6f} V), bound {TOL_PU:.0e}; "
          f"max |d grid| {dgrid:.2e} kW -> {'PASS' if ok2bi else 'FAIL'}")
    ok &= ok2bi

    # 2b-ii
    cfgs = bess_configs(m)
    b_on, b_off = closure_breaks(on, cfgs), closure_breaks(off, cfgs)
    ok2bii = all(v == 0 for v in b_on.values())
    print(f"2b-ii SoC clip: energy-closure breaks in the logged day: on "
          f"{sum(b_on.values())} (must be 0) | off {sum(b_off.values())} "
          f"(engine defect, informational) {dict((k, v) for k, v in b_off.items() if v)}")
    print(f"      clip activity, whole run: {mon.get('soc_clip_battery_minutes')} "
          f"battery-min ({mon.get('soc_clip_battery_minutes_logged')} logged), first at "
          f"minute {mon.get('soc_first_clip_minute')}, {mon.get('soc_clipped_kwh')} kWh "
          f"-> {'PASS' if ok2bii else 'FAIL'}")
    ok &= ok2bii

    print("GATE 2: " + ("PASSED" if ok else "NOT PASSED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
