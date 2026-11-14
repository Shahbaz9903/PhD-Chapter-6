"""build_k_probe.py - Block E: measured sensitivity matrices from probe runs,
and Gate 4.

Reads every probe run of this release in OpenDSS_CSV_Exports\\results
(<run>_probelog.csv with its <run>_meta.json), and for each writes
K_probe_src<source>_pv<scale>.json beside this script: same schema as
K_matrix.json (pu per kW of NET INJECTION, nine buses), value = median over all
probe samples (both directions) at that source condition and PV scale.

Probe sample: dV_b / dP_inj for one lever, one minute (perturb-solve-restore
inside the minute; see ch5_adapter._probe). Samples with |dP_inj| < 10 kW are
discarded (rating caps, empty EV sessions).

Gate 4 (registered in the proposal: transfer of the Chapter 4 coefficients
within 5 %) is evaluated on the as-built source at PV x1, the condition
Chapter 4 measured under:
  own-bus storage terms within 5 % of K_matrix.json;
  cross terms within 0.05 x the unit's own-bus term (absolute);
  responsive fleet coefficient reported, not gated (fleet composition varies).
Also reported per condition: the common-mode term (median storage cross term,
excluding the SBRC-bus 16 shared-transformer pair) against the physics
estimate R_s / V^2 from the source actually in force (metadata), and the
operating-point spread (p05-p95)/|median| of every own-bus term.

Usage:
  python build_k_probe.py                     build from this release's probe logs
  python build_k_probe.py --from-release R3   build from another release's logs
  python build_k_probe.py --verify            rebuild every REGISTERED matrix
                                              (manifest k_matrices) from its probe
                                              log and require byte identity
A matrix records the release its probes were MEASURED under and the SHA-256
of its probe log; nothing about the build (time, machine, building release),
so a rebuild anywhere is byte-identical. A registered matrix is never
overwritten with different bytes; such a rebuild is written as
<name>.candidate.json and reported.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

BUSES = ["2", "4", "10", "11", "12", "13", "14", "16", "17"]
OWN = {"bess:SBRC": "17", "bess:MikeCodd": "12", "bess:SciSpace": "12",
       "bess:iAccel": "11", "bess:AIIM": "10", "bess:Central": "13",
       "bess:Ent1": "14", "ev": "17", "sbrc_hvac": "17", "ent1_hvac": "14"}
MIN_DP = 10.0


def r10(x):
    return float("nan") if (x is None or not np.isfinite(x)) else float(f"{x:.10g}")


def coefficients(probe: pd.DataFrame) -> tuple[dict, dict]:
    """(K[bus][lever] medians, stats[lever][bus])"""
    p = probe[probe.dp_inj_kw.abs() >= MIN_DP]
    K = {b: {} for b in BUSES}
    stats = {}
    for lever, g in p.groupby("lever"):
        stats[lever] = {}
        for b in BUSES:
            col = f"dv_{b}"
            if col not in g:
                continue
            c = (g[col] / g.dp_inj_kw).replace([np.inf, -np.inf], np.nan).dropna()
            if len(c) == 0:
                continue
            med = float(c.median())
            K[b][lever] = med
            pos = g[g.dir > 0]
            neg = g[g.dir < 0]
            cp = (pos[col] / pos.dp_inj_kw).median() if len(pos) else np.nan
            cn = (neg[col] / neg.dp_inj_kw).median() if len(neg) else np.nan
            stats[lever][b] = {
                "median": med, "n": int(len(c)),
                "p05": float(c.quantile(0.05)), "p95": float(c.quantile(0.95)),
                "spread_rel": float((c.quantile(0.95) - c.quantile(0.05)) / abs(med)) if med else float("nan"),
                "sym_rel": float(abs(cp - cn) / abs(med)) if (med and np.isfinite(cp) and np.isfinite(cn)) else float("nan")}
    return K, stats


def physics_common(meta) -> float | None:
    src = meta.get("source", {}).get("in_force", {})
    try:
        mva = float(src["MVAsc3"]); xr = float(src["X1R1"]); kv = float(src["basekv"])
    except Exception:
        return None
    z = kv ** 2 / mva
    r = z / math.sqrt(1.0 + xr ** 2)
    return r * 1e3 / (kv * 1e3) ** 2          # pu per kW of active injection


def make_doc(run: str, meta: dict, probe: pd.DataFrame, log_sha: str) -> tuple[bytes, dict, dict]:
    K, stats = coefficients(probe)
    doc = {"convention": "pu per kW of NET INJECTION, 250 V L-N base",
           "buses": BUSES,
           "K": {b: {l: r10(v) for l, v in row.items()} for b, row in K.items()},
           "provenance": {"run": run, "measured_under": meta.get("release"),
                          "probe_log_sha256": log_sha,
                          "source_in_force": meta["source"].get("in_force"),
                          "source": meta["source"], "pv_scale": meta["pv_scale"],
                          "samples": int(len(probe)), "min_dp_kw": MIN_DP,
                          "estimator": "median of dV/dP_inj over all probe minutes, both directions"},
           "stats": {l: {b: {k: r10(v) if isinstance(v, float) else v for k, v in s.items()}
                         for b, s in d.items()} for l, d in stats.items()}}
    return (json.dumps(doc, indent=1) + "\n").encode("utf-8"), K, stats


def verify(m: dict, out: Path) -> int:
    reg = m.get("k_matrices", {})
    if not reg:
        print(f"{m['release']} registers no matrices")
        return 1
    ok = True
    for cell, spec in sorted(reg.items()):
        lp = out / f"{spec['run']}_probelog.csv"
        mp = out / f"{spec['run']}_meta.json"
        if not lp.is_file() or not mp.is_file():
            print(f"   FAIL {cell}: probe log or meta not found ({lp.name})")
            ok = False
            continue
        h = ch5_guard.sha256(lp)
        if h != spec["probe_log_sha256"]:
            print(f"   FAIL {cell}: probe log sha256 {h[:12]}..., registered {spec['probe_log_sha256'][:12]}...")
            ok = False
            continue
        blob, _, _ = make_doc(spec["run"], json.loads(mp.read_text()), pd.read_csv(lp), h)
        same = blob == (HERE / spec["file"]).read_bytes()
        ok &= same
        print(f"   {'PASS' if same else 'FAIL'} {cell:16s} {spec['file']} rebuilt from {lp.name}: "
              + ("byte-identical" if same else "DIFFERENT"))
    print("VERIFY: " + ("all registered matrices reproduced exactly" if ok else "FAILED"))
    return 0 if ok else 1


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("results_dir", nargs="?", default=None)
    ap.add_argument("--from-release", default=None, help="e.g. R3")
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    m = ch5_guard.require(__file__)
    out = Path(a.results_dir) if a.results_dir else HERE / "OpenDSS_CSV_Exports" / "results"
    if a.verify:
        return verify(m, out)
    rel = (a.from_release or m["release"].split("-")[-1]).upper()
    logs = sorted(out.glob(f"CH5{rel}_C0_*_probe*_probelog.csv"))
    if not logs:
        print(f"no probe logs for CH5-{rel} in {out}")
        return 1
    registered = {spec["file"]: spec for spec in m.get("k_matrices", {}).values()}
    k4 = json.loads((HERE / "K_matrix.json").read_text())["K"]
    results = {}
    for lp in logs:
        run = lp.name[:-len("_probelog.csv")]
        meta = json.loads((out / f"{run}_meta.json").read_text())
        if meta.get("status") != "complete" or meta.get("release") != f"CH5-{rel}":
            print(f"skip {run}: status {meta.get('status')}, release {meta.get('release')}")
            continue
        probe = pd.read_csv(lp)
        blob, K, stats = make_doc(run, meta, probe, ch5_guard.sha256(lp))
        label = f"src{meta['source']['label']}_pv{meta['pv_scale']:g}"
        name = f"K_probe_{label}.json"
        path = HERE / name
        if name in registered and path.is_file() and path.read_bytes() != blob:
            path = HERE / f"K_probe_{label}.candidate.json"
            print(f"   NOTE {name} is registered and this rebuild differs: written to {path.name}")
        path.write_bytes(blob)
        results[label] = (K, stats, meta, path)
        print(f"\n=== {label}  ({run}, {len(probe)} probe samples) -> {path.name}")
        own = [(l, OWN[l]) for l in OWN if l in K[OWN[l]]]
        print("   own-bus terms (1e-5 pu/kW): " + "  ".join(
            f"{l.replace('bess:', '')}@{b} {K[b][l] * 1e5:.3f}" for l, b in own))
        print("   operating-point spread p05-p95 (rel): " + "  ".join(
            f"{l.replace('bess:', '')} {stats[l][b]['spread_rel'] * 100:.1f}%" for l, b in own))
        cross = [K[b][l] for l in OWN if l.startswith("bess:") for b in BUSES
                 if b != OWN[l] and not (l == "bess:SBRC" and b == "16")
                 and l in K[b] and np.isfinite(K[b][l])]
        cm = float(np.median(cross)) if cross else float("nan")
        ph = physics_common(meta)
        print(f"   common-mode term (median storage cross): {cm * 1e5:.4f} e-5 pu/kW; "
              f"physics R_s/V^2 from source in force: "
              + (f"{ph * 1e5:.4f} e-5" if ph is not None else "n/a (source not readable)"))

    print("\n=== GATE 4 (transfer of Chapter 4 coefficients, as-built source, PV x1)")
    g = results.get("srcstiff_pv1")
    if g is None:
        print("   (as-built PV x1 probe run not among these logs; Gate 4 not evaluated)")
        return 0
    K = g[0]
    ok = True
    for l, b in OWN.items():
        if not l.startswith("bess:"):
            continue
        meas, ref = K[b][l], k4[b][l]
        e = abs(meas / ref - 1)
        ok &= e <= 0.05
        crossbad = [bb for bb in BUSES if bb != b and bb in k4 and l in k4[bb]
                    and np.isfinite(k4[bb][l]) and l in K[bb]
                    and abs(K[bb][l] - k4[bb][l]) > 0.05 * abs(ref)]
        ok &= not crossbad
        print(f"   {l.replace('bess:', ''):9s} own bus {b}: Ch.4 {ref * 1e5:.4f}  probe "
              f"{meas * 1e5:.4f}  ({100 * e:.2f} %)  cross terms outside 5 %: {crossbad or 'none'}")
    print("GATE 4: " + ("PASSED" if ok else "NOT PASSED (see GATE4_STATUS.md for the recorded cause)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
