"""k_matrix.py - Build the lever-by-bus voltage sensitivity matrix K.

Convention: K[bus][lever] is the worst-case-bus voltage change in pu (250 V
base) per kW of NET INJECTION by the lever. A load reduction of x kW is a net
injection of +x kW, so responsive-DR and building-shed coefficients are
sign-flipped from the CSV's load-change convention.

Sources, in order of authority:
  own-bus storage terms   Fb_Lookup_Table v4, sheet dVdP_Network (summer mean
                          per unit), the Gate-1-validated values;
  cross-bus storage terms flex_map_full_v4.csv, qualified summer probes
                          (tier != 5, no partial/imbalance/drift/no_resource,
                          not winter), taken as the RATIO cross/own from the
                          CSV and applied to the workbook own-bus value;
  responsive-DR fleet     flex_map_full_v4.csv resp_dr rows without the
                          storage_shift flag, mean of dv_<bus>/dP per bus;
  buildings               SBRC HVAC acts at bus 17, Ent1 at bus 14: their
                          voltage effect per kW is the own-bus storage term
                          of the co-located unit (a kW is a kW at the same
                          bus; Ch.4 Table 4.12 shows this to 0.4 %%).
Buses 2 and 4 were not instrumented in Chapter 4 and carry NaN for every
lever until Block E measures them (proposal decision 6).

Usage (from the release folder):
  python k_matrix.py           rebuild K in memory from the registered inputs
                               and CHECK it against the released K_matrix.json
  python k_matrix.py --write   overwrite K_matrix.json (only when building a
                               new release; the guard will then flag it until
                               the manifest is reissued)
Output is LF-terminated and rounded to 10 significant figures, so the file is
byte-identical across Windows/Linux and pandas builds.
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
UNIT_BUS = {"SBRC": "17", "MikeCodd": "12", "SciSpace": "12", "iAccel": "11",
            "AIIM": "10", "Central": "13", "Ent1": "14"}
CSV_NAME = {u: f"BESS_{u}" for u in UNIT_BUS}


def build(workbook: Path, csv: Path) -> dict:
    # own-bus from the workbook's network sheet (summer row per unit)
    net = pd.read_excel(workbook, sheet_name="dVdP_Network", header=None)
    hdr = net.index[net[0].astype(str).str.strip() == "Unit"][0]
    tab = net.iloc[hdr + 1:, :5].copy()
    tab.columns = ["unit", "bus", "summer_mean_1e5", "n", "rel_bus14"]
    tab = tab.dropna(subset=["unit", "summer_mean_1e5"])
    own = {str(r.unit).strip(): float(r.summer_mean_1e5) * 1e-5
           for _, r in tab.iterrows() if str(r.unit).strip() in UNIT_BUS}
    missing = [u for u in UNIT_BUS if u not in own]
    if missing:
        raise SystemExit(f"own-bus terms missing in dVdP_Network: {missing}")

    fm = pd.read_csv(csv)
    fm["qa_flags"] = fm.qa_flags.fillna("")
    dvcols = {c[3:-5]: c for c in fm.columns if c.startswith("dv_") and c.endswith("_mean")}
    probes = fm[(fm.kind == "bess_pulse") & (fm.tier != 5)
                & ~fm.qa_flags.str.contains("partial|imbalance|drift|no_resource")
                & ~fm.winter.astype(str).str.lower().eq("true")]

    K = {b: {} for b in BUSES}
    prov = {}
    # storage units
    for u, b_own in UNIT_BUS.items():
        p = probes[probes.bess_name == CSV_NAME[u]]
        if len(p) == 0:
            raise SystemExit(f"no qualified probes for {u} in CSV")
        k_csv = (p[[dvcols[b] for b in dvcols]].div(p.dP_evt_kw, axis=0)).mean()
        k_csv.index = list(dvcols)
        k_own_csv = float(k_csv[b_own])
        for b in BUSES:
            if b in dvcols:
                ratio = float(k_csv[b]) / k_own_csv
                K[b][f"bess:{u}"] = own[u] * ratio
            else:
                K[b][f"bess:{u}"] = float("nan")
        prov[f"bess:{u}"] = (f"own-bus {own[u]:.4e} pu/kW (workbook dVdP_Network, "
                             f"summer); cross terms as CSV ratios from "
                             f"{len(p)} qualified probes; csv own {k_own_csv:.4e} "
                             f"({100*(k_own_csv/own[u]-1):+.2f} %% vs workbook)")
    # responsive fleet (load-change -> net injection: sign flip)
    r = fm[(fm.kind == "resp_dr") & ~fm.qa_flags.str.contains("storage_shift")]
    k_resp = (r[[dvcols[b] for b in dvcols]].div(r.dP_evt_kw, axis=0)).mean()
    k_resp.index = list(dvcols)
    for b in BUSES:
        K[b]["resp_dr"] = -float(k_resp[b]) if b in dvcols else float("nan")
    prov["resp_dr"] = (f"fleet coefficient per bus from {len(r)} resp_dr rows "
                       f"(storage_shift excluded), sign flipped to net injection")
    # buildings: co-located unit's coefficient at every bus
    for b in BUSES:
        K[b]["sbrc_hvac"] = K[b]["bess:SBRC"]
        K[b]["ent1_hvac"] = K[b]["bess:Ent1"]
    prov["sbrc_hvac"] = "co-located with BESS_SBRC at bus 17: same coefficients"
    prov["ent1_hvac"] = "co-located with BESS_Ent1 at bus 14: same coefficients"
    for b in BUSES:
        K[b]["ev"] = K[b]["bess:SBRC"]
    prov["ev"] = "EV charger at bus 17: same coefficients as BESS_SBRC"
    return {"convention": "pu per kW of NET INJECTION, 250 V L-N base",
            "buses": BUSES, "K": K, "provenance": prov,
            "unmeasured_buses": [b for b in BUSES if b not in dvcols]}


def _r10(x: float) -> float:
    return float("nan") if math.isnan(x) else float(f"{x:.10g}")


def serialise(k: dict) -> bytes:
    k = dict(k)
    k["K"] = {b: {l: _r10(v) for l, v in row.items()} for b, row in k["K"].items()}
    return (json.dumps(k, indent=1) + "\n").encode("utf-8")   # LF on every OS


def main():
    write = "--write" in sys.argv[1:]
    ch5_guard.require(__file__, inputs=("Fb_Lookup_Table_v4.xlsx",
                                        "flex_map_full_v4.csv"))
    k = build(ch5_guard.input_path("Fb_Lookup_Table_v4.xlsx"),
              ch5_guard.input_path("flex_map_full_v4.csv"))
    blob = serialise(k)
    df = pd.DataFrame(k["K"]).T * 1e5
    pd.set_option("display.width", 220)
    print("K in 1e-5 pu/kW of net injection (rows: bus observed)")
    print(df.round(4).to_string())
    print(f"unmeasured buses: {k['unmeasured_buses']}")
    out = HERE / "K_matrix.json"
    if write:
        out.write_bytes(blob)
        print(f"WRITTEN {out} (sha256 {ch5_guard.sha256(out)[:12]}...)")
        return 0
    same = out.is_file() and out.read_bytes() == blob
    print("REBUILD CHECK: " + ("IDENTICAL to released K_matrix.json" if same
                               else "DIFFERS from released K_matrix.json"))
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
