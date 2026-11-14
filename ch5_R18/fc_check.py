"""fc_check.py - accuracy of the Enterprise 1 reference-demand forecast on
the uncontrolled runs of the three fortnights (R18, analysis FC;
R18_ANALYSIS_PLAN.md section 3, block V5).

    python fc_check.py [results_dir]

What it does. The forecaster of ent1_forecast.py (as frozen in this
release) is replayed on the C0 runs of the development fortnight (January),
the summer test (February) and the winter test (June) at 7 MVA, PV x1. C0
never acts on Enterprise 1, so its HVAC power IS the reference demand. At
every weekday minute from 08:00 to 18:00 (the controller's occupancy hours)
the script records, for the 60-minute window and, in winter, the 120-minute
window the controller prices:
  - the analog forecast of the mean reference HVAC power over the window,
    and of the minutes above the fan floor;
  - the live HVAC power at the decision minute (version 4's stand-in) and
    the minutes above the floor in the last 30 minutes;
  - the realised mean over the window and the realised active minutes;
  - the version-5 surface's answer to each of the three inputs.
Only logged minutes are available here, so the library starts at the first
logged day. In a controlled run the library also holds the lead-in days of
February and June; this replay therefore has fewer forecasts on the first
logged days than the campaign runs.

Outputs (results_dir): fc_check.csv (one row per decision minute and
window) and fc_check_summary.json. Printed: one block per fortnight. The
January scores are on the data the forecaster's settings were checked on
(development); February and June are held out.

The result does not change any run of the campaign; it is reported as
found (R18_ANALYSIS_PLAN.md: no expectation is stated).
"""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

RUNS = {"jan": "CH5R11_C0_pv1_src7_w2", "feb": "CH5R16_C0_pv1_src7_w2_feb",
        "jun": "CH5R16_C0_pv1_src7_w2_jun"}
FLOOR_ACTIVE = 3.265 + 0.05


def season_of(minute: int) -> str:
    day = minute // 1440
    if day < 59 or day >= 334:
        return "summer"
    if 151 <= day < 243:
        return "winter"
    return "none"


def load_run(out: Path, name: str) -> pd.DataFrame:
    meta = json.loads((out / f"{name}_meta.json").read_text())
    if meta.get("status") != "complete" or meta.get("controller") != "C0":
        raise ValueError(f"{name}: not a complete C0 run (status {meta.get('status')}, "
                         f"controller {meta.get('controller')})")
    df = pd.read_csv(out / f"{name}_results.csv", usecols=["minute", "ent1_hvac_kw", "ent1_t_zone"])
    if not np.all(np.diff(df.minute.values) == 1):
        raise ValueError(f"{name}: minutes are not consecutive")
    return df


def score(df: pd.DataFrame, period: str, surface, ef) -> pd.DataFrame:
    durations = (60,) if period != "jun" else (60, 120)
    rep = ef.replay(df.minute.values, df.ent1_hvac_kw.values, df.ent1_t_zone.values, durations=durations)
    P = dict(zip(df.minute.values.tolist(), df.ent1_hvac_kw.values.tolist()))
    rows = []
    for m, D, fc, y_mean, y_act in rep:
        live = P[m]
        live30 = float(sum(1 for j in range(m - 29, m + 1) if P.get(j, -1.0) > FLOOR_ACTIVE))
        s = season_of(m)

        def ans(ref, act):
            if ref is None or not np.isfinite(ref):
                return None, "no input"
            q = surface.query_ent1(s, float(ref), float(act), duration_min=float(D), weekend=False)
            return (None if q.refused else float(q.dP_kW)), (q.reason if q.refused else "")
        a_fc, r_fc = ans(fc.ref_mean_hvac_kW if fc.available else None, fc.ref_active_min)
        a_lv, r_lv = ans(live, live30)
        a_re, r_re = ans(y_mean, y_act)
        rows.append({"period": period, "minute": m, "duration_min": D, "available": int(fc.available),
                     "fc_mean_kw": fc.ref_mean_hvac_kW, "fc_active_min": fc.ref_active_min,
                     "n_library": fc.n_library, "live_kw": live, "live_active_30": live30,
                     "real_mean_kw": y_mean, "real_active_min": y_act,
                     "dP_fc": a_fc, "dP_live": a_lv, "dP_real": a_re,
                     "refused_fc": r_fc, "refused_live": r_lv, "refused_real": r_re})
    return pd.DataFrame(rows)


def summarise(d: pd.DataFrame) -> dict:
    out = {"decisions": int(len(d)), "forecast_available": int(d.available.sum())}
    a = d[d.available == 1]
    for nm, col in (("analog", "fc_mean_kw"), ("live", "live_kw")):
        e = (a[col] - a.real_mean_kw).astype(float)
        out[f"{nm}_mae_kw"] = round(float(e.abs().mean()), 3) if len(e) else None
        out[f"{nm}_bias_kw"] = round(float(e.mean()), 3) if len(e) else None
        out[f"{nm}_rmse_kw"] = round(float(np.sqrt((e ** 2).mean())), 3) if len(e) else None
    real_ans = a.dP_real.notna()
    for nm, col in (("analog", "dP_fc"), ("live", "dP_live")):
        mine = a[col].notna()
        out[f"{nm}_answer_agrees"] = round(float((mine == real_ans).mean()), 4) if len(a) else None
        out[f"{nm}_answered_real_refused"] = int((mine & ~real_ans).sum())
        out[f"{nm}_refused_real_answered"] = int((~mine & real_ans).sum())
        both = a[mine & real_ans]
        out[f"{nm}_both_answered"] = int(len(both))
        out[f"{nm}_dP_mae_kw_both_answered"] = (round(float((both[col] - both.dP_real).abs().mean()), 3)
                                               if len(both) else None)
    out["real_answered"] = int(real_ans.sum())
    return out


def main() -> int:
    m = ch5_guard.require(__file__, inputs=("Fb_Lookup_Table_v5.xlsx",))
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OpenDSS_CSV_Exports" / "results"
    import ent1_forecast as ef
    from fb_query_v5 import FbSurface
    surface = FbSurface.load(ch5_guard.input_path("Fb_Lookup_Table_v5.xlsx", m))
    frames, summary = [], {"release": m["release"], "forecast_config": dataclasses.asdict(ef.ForecastConfig()),
                           "runs": RUNS, "periods": {}}
    for period, name in RUNS.items():
        try:
            df = load_run(out, name)
        except (OSError, ValueError) as exc:
            print(f"FC: {period}: {exc}")
            return 2
        d = score(df, period, surface, ef)
        frames.append(d)
        summary["periods"][period] = {f"D{D}": summarise(d[d.duration_min == D])
                                      for D in sorted(d.duration_min.unique())}
        if period == "jun":
            summary["periods"][period]["D60"]["note"] = ("winter Enterprise 1 rows exist at 120 minutes only, so "
                                                         "every 60-minute answer is refused for duration; read the "
                                                         "June answer agreement at D120")
        for D, s in summary["periods"][period].items():
            print(f"FC {period} {D}: {s['forecast_available']}/{s['decisions']} decisions with a forecast; "
                  f"mean over the window, MAE analog {s['analog_mae_kw']} kW, live {s['live_mae_kw']} kW; "
                  f"v5 answer agrees with the answer at the realised demand: analog {s['analog_answer_agrees']}, "
                  f"live {s['live_answer_agrees']}" + (" (every 60-minute winter answer is refused for duration)"
                                                       if period == "jun" and D == "D60" else ""))
    pd.concat(frames).to_csv(out / "fc_check.csv", index=False)
    (out / "fc_check_summary.json").write_text(json.dumps(summary, indent=1, default=str) + "\n")
    print(f"FC: wrote fc_check.csv and fc_check_summary.json to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
