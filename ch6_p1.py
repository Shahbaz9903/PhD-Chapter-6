"""ch6_p1.py: score check P1 of the PV output cap (dev19; CH6_RECORD.md 3au, where the pass marks are written).

Three development runs of the same build, cell and window (smoke25: 25 MVA, PV x9, the smoke window):
  R  run_ch6.py --dev-c5 smoke25 --label p1_ref                       (no hook)
  I  run_ch6.py --dev-c5 smoke25 --label p1_id   --pv-cap identity    (every bus capped at its available power)
  T  run_ch6.py --dev-c5 smoke25 --label p1_test --pv-cap test        (every PV bus at half its rating, 10:00 to 14:00)

P1 (a), identity: I's results file is R's byte for byte (SHA-256), and I's plan records equal R's apart from solve times.
P1 (b), the cap on the plant (T):
  b1  in every row of T's hook log, each bus's delivered PV is the lower of its cap and its available PV (to 1e-5 kW);
  b2  in every minute of T's results file the engine's PV (pv_bus17_kw, pv_bus12_kw, pv_total_kw) is the hook's
      delivered PV where the hook has a row (to 1e-4 kW), and R's value bit for bit where it has none;
  b3  the plant never exceeds the cap: in every capped minute the solved PV of each capped bus (side log
      final_pv_bus<b>_solved_kw, which holds the previous minute's final solve) is at most the delivered PV of that
      minute times 1.005 plus 0.1 kW. The ratio of solved to delivered PV is reported, not judged.
    python ch6_p1.py <results folder> --out <verdict.json>
"""
import hashlib
import json
import os

import numpy as np

TAGS = {"R": "DEV_C5_smoke25_p1_ref", "I": "DEV_C5_smoke25_p1_id", "T": "DEV_C5_smoke25_p1_test"}
TOL_B1, TOL_B2 = 1e-5, 1e-4
B3_REL, B3_ABS = 0.005, 0.1


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def plans(path):
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            p = json.loads(line)
            out.append({k: v for k, v in p.items() if "seconds" not in k})
    return out


def rows(path):
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def p1a(d):
    r_res, i_res = (os.path.join(d, TAGS[k] + "_results.csv") for k in ("R", "I"))
    r_pl, i_pl = (os.path.join(d, TAGS[k] + "_c5_plans.jsonl") for k in ("R", "I"))
    s_r, s_i = sha(r_res), sha(i_res)
    same_plans = plans(r_pl) == plans(i_pl)
    return {"pass": bool(s_r == s_i and same_plans), "results_sha256_R": s_r, "results_sha256_I": s_i,
            "plans_equal_apart_from_solve_times": bool(same_plans)}


def p1b(d):
    import pandas as pd
    hk = rows(os.path.join(d, TAGS["T"] + "_pvcap.jsonl"))
    res = pd.read_csv(os.path.join(d, TAGS["T"] + "_results.csv"))
    ref = pd.read_csv(os.path.join(d, TAGS["R"] + "_results.csv"))
    side = pd.read_csv(os.path.join(d, TAGS["T"] + "_ch5log.csv"))
    out = {}
    # b1
    bad1 = 0
    for r in hk:
        for b, c in r["cap"].items():
            if abs(r["deliv"][b] - min(c, r["avail"][b])) > TOL_B1:
                bad1 += 1
    out["b1"] = {"pass": bad1 == 0 and len(hk) > 0, "rows": len(hk), "violations": bad1}
    # b2
    by = {int(r["minute"]): r for r in hk}
    res = res.set_index("minute")
    ref = ref.set_index("minute")
    bad2, checked, same_ref = 0, 0, True
    for m in res.index:
        r = by.get(int(m))
        if r is None:
            for c in ("pv_bus17_kw", "pv_bus12_kw", "pv_total_kw"):
                if not (m in ref.index and res.at[m, c] == ref.at[m, c]):
                    same_ref = False
            continue
        checked += 1
        want = {"pv_bus17_kw": r["deliv"]["17"], "pv_bus12_kw": r["deliv"]["12"],
                "pv_total_kw": sum(r["deliv"].values())}
        for c, v in want.items():
            if abs(float(res.at[m, c]) - v) > TOL_B2:
                bad2 += 1
    out["b2"] = {"pass": bad2 == 0 and checked > 0 and same_ref, "minutes_with_rows": checked, "violations": bad2,
                 "uncapped_minutes_equal_reference": bool(same_ref)}
    # b3
    side = side.set_index("minute")
    bad3, n3, ratios = 0, 0, []
    for m, r in by.items():
        if m + 1 not in side.index:
            continue
        for b, c in r["cap"].items():
            col = "final_pv_bus%s_solved_kw" % b
            if col not in side.columns or r["avail"][b] <= c:          # only buses the cap bound
                continue
            sv = float(side.at[m + 1, col])
            if not np.isfinite(sv):
                continue
            n3 += 1
            dl = r["deliv"][b]
            if sv > dl * (1.0 + B3_REL) + B3_ABS:
                bad3 += 1
            if dl > 1.0:
                ratios.append(sv / dl)
    q = np.percentile(ratios, [5, 50, 95]).tolist() if ratios else None
    out["b3"] = {"pass": bad3 == 0 and n3 > 0, "bus_minutes_binding": n3, "violations": bad3,
                 "solved_over_delivered_p05_p50_p95": q}
    out["pass"] = all(out[k]["pass"] for k in ("b1", "b2", "b3"))
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Score check P1 (CH6_RECORD.md 3au)")
    ap.add_argument("results_dir")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if os.path.exists(a.out):
        raise SystemExit("%s exists; nothing is overwritten" % a.out)
    v = {"check": "P1 (CH6_RECORD.md 3au)", "runs": TAGS, "a": p1a(a.results_dir), "b": p1b(a.results_dir)}
    v["pass"] = bool(v["a"]["pass"] and v["b"]["pass"])
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(v, f, indent=1)
    print(json.dumps(v, indent=1))
    print("P1: %s" % ("PASS" if v["pass"] else "NOT PASSED"))
