"""test_r7_tools.py - prove the R7 checkers before they judge real runs.

R1 Gate W comparison: identical frames pass; one altered cell in week 1 is
   found with its column and minute; a difference in week 2 is ignored.
R2 Block E window rule: identical matrices KEEP; a 6 % change in one own-bus
   coefficient, or in every cross term (shared source term), RE-MEASURE; a
   4 % change everywhere KEEPs.
R3 Gate 3b checker on six mock-engine runs (C1, C2, C3 at two fake 7 MVA
   cells, written exactly as run_ch5 writes them, in a TEMPORARY folder):
   all eight criteria evaluated; integrity, physical validity and response
   direction pass (real battery and EV models; undervoltage on the fake
   network). The rest are printed: on the fake network they are informative.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ch5_guard  # noqa: E402

if __name__ == "__main__":
    M = ch5_guard.require(__file__, inputs=("g2b_engine.py", "Fb_Lookup_Table_v4.xlsx"))
else:
    M = ch5_guard.load_manifest()
import gatew_check as gw  # noqa: E402
import blocke_window_check as bw  # noqa: E402
import gate3b_check as g3b  # noqa: E402


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    return ok


def r1():
    ref = pd.DataFrame({"minute": range(1440, 11520), "v_17": 1.0, "state": "NORMAL"})
    test = pd.concat([ref, pd.DataFrame({"minute": range(11520, 21600), "v_17": 0.9,
                                         "state": "UNDERVOLTAGE"})], ignore_index=True)
    a = gw.compare(ref, test)
    t2 = test.copy()
    t2.loc[t2["minute"] == 5000, "v_17"] = 1.0000001
    b = gw.compare(ref, t2)
    return check("R1 Gate W comparison", a is None and b is not None and "v_17" in b and "5000" in b,
                 f"identical -> {a}; altered -> {b}")


def r2():
    K = json.loads((HERE / M["k_matrices"]["src7_pv1"]["file"]).read_text())["K"]
    keep, _ = bw.decide(K, K)
    k1 = copy.deepcopy(K); k1["10"]["bess:AIIM"] *= 1.06
    own6, _ = bw.decide(K, k1)
    k2 = copy.deepcopy(K)
    for b in k2:
        for u in bw.UNITS:
            if u in k2[b] and b != bw.bk.OWN[u]:
                k2[b][u] *= 1.06
    src6, _ = bw.decide(K, k2)
    k3 = {b: {l: v * 1.04 for l, v in row.items()} for b, row in K.items()}
    all4, _ = bw.decide(K, k3)
    return check("R2 Block E 5 % rule", keep and not own6 and not src6 and all4,
                 f"identical KEEP {keep}; own +6 % KEEP {own6}; source +6 % KEEP {src6}; all +4 % KEEP {all4}")


def r3():
    import test_adapter_mock as T
    import ch5_adapter as ad
    from vr_c2 import C2Controller, LadderConfig
    from vr_frontend import FrontEndConfig, ConditioningConfig
    out = Path(tempfile.mkdtemp(prefix="gate3b_mock_"))
    rel = M["release"].split("-")[-1]
    for pv in ("1", "6"):
        for kind in ("C1", "C2", "C3"):
            eng = T.fresh_engine(pv_scale=float(pv), src_pu=0.97)
            h = ad.Hooks(); h.install(eng, 0.97)
            core = None
            if kind == "C2":
                fe = FrontEndConfig(pu_base_v_ln=250.0, v_stat_lo=216 / 250, v_stat_hi=253 / 250)
                core = C2Controller(LadderConfig(background_rule="tou_shadow"), fe, ConditioningConfig(),
                                    zone_temps=lambda: [h.twin.get("SBRC", {}).get("T_zone_C"),
                                                        h.twin.get("Ent1", {}).get("T_zone_C")])
            elif kind == "C3":
                core = T.c3_core(eng)
            ctl = ad.Ch5Controller(kind, eng, h, ad.Features(True, True), core=core,
                                   k_matrix=T.K, log_from_min=eng.LOG_FROM_MIN)
            name = g3b.run_name(rel, kind, pv)
            with contextlib.redirect_stdout(io.StringIO()):
                eng.run_cosim(name, ctl, volt_var=True)
            shutil.copy(Path(eng.OUTPUT_DIR) / f"{name}_results.csv", out / f"{name}_results.csv")
            ctl.write_side_log(out / f"{name}_ch5log.csv")
            cell = g3b.CELLS[pv]
            reg = M["k_matrices"][cell]
            meta = {"release": M["release"], "status": "complete", "run": name, "weeks": 2,
                    "k_matrix": {"cell": cell, "file": reg["file"], "sha256": reg["sha256"], "measured": True},
                    "delivery_exclusions": core.delivery_events if kind == "C3" else []}
            (out / f"{name}_meta.json").write_text(json.dumps(meta))
    res = g3b.evaluate(out, M)
    for n, ok, d in res:
        print(f"    {'pass' if ok else 'fail'}  {n:36s} {d}")
    by = {n.split()[0]: ok for n, ok, _ in res}
    shutil.rmtree(out, ignore_errors=True)
    return check("R3 Gate 3b checker on six mock runs: 8 criteria; G3b.1, G3b.3, G3b.8 pass",
                 len(res) == 8 and by.get("G3b.1") and by.get("G3b.3") and by.get("G3b.8"),
                 f"{len(res)} criteria evaluated")


def main() -> int:
    ok = [r1(), r2(), r3()]
    print("=" * 74)
    print(f"R7 tools: {sum(ok)}/{len(ok)} passed")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
