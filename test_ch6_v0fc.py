"""Tests of the no-action voltage forecaster (ch6_v0fc.py) and of gate 1b (ch6_gates_1b.py).

    python test_ch6_v0fc.py

The forecast is checked against a plain loop written here from the text of the fourth addendum, not through
ch6_v0fc. The gate is run on the synthetic plant of test_ch6_vmodel.py. No real run is read.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ch6_gates_1b as G1B                     # noqa: E402
import ch6_gates_logs as G                     # noqa: E402
import ch6_gates_vmodel as V                   # noqa: E402
import ch6_kmap                                # noqa: E402
import ch6_tighten as T                        # noqa: E402
import ch6_v0fc as F                           # noqa: E402
import ch6_vmodel as M                         # noqa: E402
import test_ch6_vmodel as TV                   # noqa: E402

N = [0]


def ok(cond, what):
    if not cond:
        raise AssertionError(what)
    N[0] += 1


def raises(exc, fn, *a, **k):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fn(*a, **k)
    except exc as e:
        return str(e) or "raised"
    return ""


# ------------------------------------------------------------------ an independent forecaster, from the text
def slow_ref(k, t, first):
    def wkend(m):
        return ((6 + m // 1440) % 7) >= 5
    for same in (True, False):
        n = 1
        while k - 1440 * n > t - 1:
            n += 1
        while k - 1440 * n >= first:
            m = k - 1440 * n
            if (not same) or wkend(m) == wkend(k):
                return m
            n += 1
    return -1


def slow_forecast(v0, minute0, t, last):
    anchor = []
    for j in range(t - 15, t):
        r = slow_ref(j, t, minute0)
        if r < 0 or j < minute0:
            return None
        anchor.append(v0[j - minute0] - v0[r - minute0])
    off = np.mean(anchor, axis=0)
    ks, vals = [], []
    for k in range(t, min(t + 2880, last + 1)):
        r = slow_ref(k, t, minute0)
        if r >= 0:
            ks.append(k)
            vals.append(v0[r - minute0] + off)
    ks, vals = np.array(ks), np.array(vals)
    lo, hi = vals.copy(), vals.copy()
    lead = ks - t
    step = np.where(lead < 1440, lead // 15, 96 + (lead - 1440) // 120)
    for st in set(step.tolist()):
        m = step == st
        if st >= 96:
            lo[m], hi[m] = vals[m].min(axis=0), vals[m].max(axis=0)
        else:
            lo[m] = hi[m] = vals[m].mean(axis=0)
    return ks, vals, lo, hi, off


def test_forecaster():
    ok(F.weekend(0) and not F.weekend(1440) and not F.weekend(5 * 1440) and F.weekend(6 * 1440) and F.weekend(7 * 1440 + 3)
       and not F.weekend(8 * 1440), "1 January 2023 is a Sunday; 2 to 6 January weekdays; 7 and 8 the weekend")
    ok(F.weekend(np.array([20159, 21599])).tolist() == [True, True], "14 and 15 January are the weekend")
    ok(F.HORIZON_MIN == 2880, "48 hours")
    rng = np.random.default_rng(3)
    first, last = 1440, 21599
    v0 = 225.0 + rng.normal(0, 2.0, (last - first + 1, 3)) + np.sin(np.arange(last - first + 1) / 229.0)[:, None]
    # references, against the loop
    for t in (2895, 4320, 7200 + 15, 8640 + 600, 10080 + 45, 15000, 20000, 21540):
        ks = np.arange(t, min(t + 2880, last + 1))
        got = F.ref_minutes(ks, t, first)
        want = np.array([slow_ref(int(k), t, first) for k in ks])
        ok((got == want).all(), "references at issue %d" % t)
        ok(((got < 0) | (got <= t - 1)).all() and ((got < 0) | ((ks - got) % 1440 == 0)).all(),
           "a reference is a whole number of days back and visible at the issue")
    # a Saturday target issued on Friday has no weekend day before it in the first week: the fallback is the latest day
    t = 5 * 1440 + 15 * 40                                  # Friday 6 January, 10:00
    k = 6 * 1440 + 600                                      # Saturday 7 January, 10:00
    ok(F.ref_minutes(np.array([k]), t, first)[0] == 4 * 1440 + 600, "first Saturday, no weekend in history: the latest "
       "day with that clock time visible at the issue (Thursday 10:00)")
    ok(F.ref_minutes(np.array([13 * 1440 + 600]), 12 * 1440 + 900, first)[0] == 7 * 1440 + 600,
       "second Saturday seen from Friday: the latest weekend day, Sunday 8 January, at that clock time")
    ok(F.ref_minutes(np.array([8 * 1440 + 600]), 8 * 1440 + 300, first)[0] == 5 * 1440 + 600,
       "Monday 10:00 seen from Monday 05:00: the previous weekday, Friday 10:00")
    # forecasts against the loop
    for t in (2895, 2910, 5 * 1440 + 600, 6 * 1440 + 15, 9 * 1440 + 1425, 19455, 21585):
        got = F.forecast(v0, first, t, last)
        ks, vals, lo, hi, off = slow_forecast(v0, first, t, last)
        ok(np.array_equal(got["k"], ks) and np.allclose(got["minute"], vals, atol=1e-12) and np.allclose(got["lo"], lo, atol=1e-12)
           and np.allclose(got["hi"], hi, atol=1e-12) and np.allclose(got["offset"], off, atol=1e-12),
           "forecast issued at %d equals the loop" % t)
    ok(F.forecast(v0, first, 2880, last) is None and F.forecast(v0, first, 2894, last) is None
       and F.forecast(v0, first, 2895, last) is not None, "no forecast before an anchor with references exists")
    got = F.forecast(v0, first, 4320, last)
    ok(len(got["k"]) == 2880 and got["k"][0] == 4320 and got["k"][-1] == 4320 + 2879, "a full horizon of 2,880 target minutes")
    st, tail = F.steps_of(got["k"] - 4320)
    ok(len(np.unique(st)) == 108 and tail.sum() == 1440, "96 steps of 15 minutes and 12 of 2 hours")
    ok(np.allclose(got["lo"][:15], got["minute"][:15].mean(axis=0)) and np.allclose(got["lo"][-120:], got["minute"][-120:].min(axis=0))
       and np.allclose(got["hi"][-120:], got["minute"][-120:].max(axis=0)), "step values: mean of a 15-minute step, minimum and "
       "maximum of a 2-hour step")
    near = F.forecast(v0, first, 21000, last)
    ok(near["k"][-1] == last and len(near["k"]) == last - 21000 + 1, "near the end of the window the horizon is cut")
    # leakage: nothing at or after the issue minute changes the forecast
    for t in (2895, 9000, 15015):
        v1 = v0.copy()
        v1[t - first:] = 300.0 + rng.normal(0, 5, v1[t - first:].shape)
        a, b = F.forecast(v0, first, t, last), F.forecast(v1, first, t, last)
        ok(all(np.array_equal(a[x], b[x]) for x in ("k", "minute", "lo", "hi", "offset")), "leakage test at %d" % t)
        v2 = v0.copy()
        v2[t - 1 - first] += 15.0
        c = F.forecast(v2, first, t, last)
        ok(np.allclose(c["offset"] - a["offset"], 1.0), "the last minute before the issue enters the anchor (one fifteenth)")
    # a profile that repeats exactly on days of the same type is forecast exactly
    m = np.arange(first, last + 1)
    prof = 225.0 + 3.0 * np.sin(2 * np.pi * (m % 1440) / 1440.0) + 2.0 * F.weekend(m)
    f = F.forecast(np.repeat(prof[:, None], 2, 1), first, 12 * 1440 + 30, last)
    ok(np.allclose(f["minute"], prof[f["k"] - first][:, None]), "a profile that repeats by day type is forecast exactly")
    f = F.forecast(np.repeat(prof[:, None], 2, 1) + 1.5, first, 12 * 1440 + 30, last)
    ok(np.allclose(f["minute"], prof[f["k"] - first][:, None] + 1.5) and np.allclose(f["offset"], 0.0), "a constant shift, too")
    ok(F.ref_minutes(np.array([15 * 1440 + 600]), 15 * 1440 + 300, 14 * 1440)[0] == 14 * 1440 + 600,
       "a Monday target with only a Sunday in the history: the fallback takes the Sunday (weekday from weekend)")
    iss = F.issue_minutes(1440, 21600)
    ok(iss[0] == 2895 and iss[-1] == 21585 and (np.diff(iss) == 15).all() and (iss % 15 == 0).all(), "issue minutes")
    ok(raises(ValueError, F.steps_of, np.array([2880])) != "" and raises(ValueError, F.steps_of, np.array([-1])) != "",
       "leads outside the 48-hour horizon are refused")
    ok(F.ref_minutes(np.array([2000]), 2900, 1440)[0] == -1 and F.ref_minutes(np.array([2890]), 2895, 1440)[0] == 1450,
       "an anchor minute takes the same rule; none before the first minute")


def test_offset_decay():
    """dev14: tau_h None is the forecast as before, bit for bit; tau_h weights the anchor offset by exp(-lead / tau_h);
    tau_h 0 drops it; the anchor offset itself and the plan steps are unchanged."""
    rng = np.random.default_rng(7)
    first, last = 1440, 21599
    v0 = 224.0 + rng.normal(0, 1.5, (last - first + 1, 4)) + np.sin(np.arange(last - first + 1) / 311.0)[:, None]
    good = True
    for t in (2895, 4335, 9000, 15015, 20000):
        a = F.forecast(v0[:t - first], first, t, last)
        b = F.forecast(v0[:t - first], first, t, last, tau_h=None)
        good &= all(np.array_equal(a[k_], b[k_]) for k_ in ("k", "minute", "lo", "hi", "offset"))
    ok(good, "tau_h None: every array equal to the forecast without the argument")
    worst = 0.0
    for t in (2895, 9000, 15015):
        a = F.forecast(v0[:t - first], first, t, last)
        for tau in (0.0, 2.0, 8.0):
            c = F.forecast(v0[:t - first], first, t, last, tau_h=tau)
            lead = (c["k"] - t) / 60.0
            fac = np.zeros_like(lead) if tau == 0 else np.exp(-lead / tau)
            want = (a["minute"] - a["offset"][None, :]) + a["offset"][None, :] * fac[:, None]
            worst = max(worst, float(np.abs(c["minute"] - want).max()))
            good &= np.array_equal(c["k"], a["k"]) and np.array_equal(c["offset"], a["offset"])
            st, tail = F.steps_of(c["k"] - t)
            for sidx in np.unique(st)[:3].tolist() + np.unique(st)[-2:].tolist():
                msk = st == sidx
                if tail[msk][0]:
                    good &= np.allclose(c["lo"][msk][0], c["minute"][msk].min(axis=0)) and np.allclose(c["hi"][msk][0], c["minute"][msk].max(axis=0))
                else:
                    good &= np.allclose(c["lo"][msk][0], c["minute"][msk].mean(axis=0))
    ok(good and worst < 1e-9, "tau_h 0, 2 and 8 h: the offset weighted by exp(-lead / tau_h), worst %.1e V; steps formed as before" % worst)


def test_reconstruct():
    tmp = tempfile.mkdtemp()
    try:
        eng = TV._write(tmp, "eng.py", TV.FAKE_ENGINE)
        K = ch6_kmap.load(ch6_kmap.k_file(7, 1))
        units, const = M.inverter_units(eng, K["buses"])
        rng = np.random.default_rng(9)
        n = 3000
        H = np.abs(rng.normal(40.0, 25.0, (n, 10)))
        H0 = np.abs(rng.normal(40.0, 25.0, (n, 10)))
        H[:30] = 0.0
        H0[30:60] = 0.0
        v0 = 212.0 + 22.0 * rng.random((n, 9))
        pred = rng.normal(0.0, 3.0, (n, 9))
        s = 0.025 + 0.012 * rng.random(9)
        v = M.predict(v0, pred, H, H0, units, s, TV.CURVE)[0]
        back = F.reconstruct(v, pred, H, H0, units, s, TV.CURVE)
        ok(np.abs(back - v0).max() < 1e-7, "reconstruct inverts predict (largest %.1e V)" % np.abs(back - v0).max())
        again = M.predict(back, pred, H, H0, units, s, TV.CURVE)[0]
        ok(np.abs(again - v).max() < 1e-7, "and predict inverts reconstruct")
        ok(np.abs(F.reconstruct(v0, np.zeros_like(pred), H, H, units, s, TV.CURVE) - v0).max() < 1e-7,
           "no departure and the same headroom: the voltage is its own no-action voltage")
        s0 = np.zeros(9)
        ok(np.allclose(F.reconstruct(v, pred, H, H0, units, s0, TV.CURVE), v - pred), "without reactive response it is v - K du")
        bad = s.copy()
        bad[units[0]["bus_index"]] = -0.01
        ok(raises(ValueError, F.reconstruct, v, pred, H, H0, units, bad, TV.CURVE), "a negative coefficient is refused")
        ok(raises(ValueError, F.reconstruct, v, pred, H, -H0, units, s, TV.CURVE), "negative headroom is refused")
        vn = v.copy()
        vn[3, 3] = np.nan
        ok(raises(ValueError, F.reconstruct, vn, pred, H, H0, units, s, TV.CURVE), "a missing voltage is refused")
        a = F.reconstruct(v, pred, H, H0, units, s, TV.CURVE)
        v2, p2, H2, H02 = v.copy(), pred.copy(), H.copy(), H0.copy()
        v2[1500:] += 7.0
        p2[1500:] -= 2.0
        H2[1500:] *= 0.5
        H02[1500:] *= 1.7
        b = F.reconstruct(v2, p2, H2, H02, units, s, TV.CURVE)
        ok(np.array_equal(a[:1500], b[:1500]), "the reconstruction of a minute uses that minute only (no leakage through it)")
    finally:
        shutil.rmtree(tmp)


def test_tables_and_verdict():
    rng = np.random.default_rng(1)
    n = 40000
    lead = rng.uniform(0, 47.99, n).astype(np.float32)
    tod = rng.uniform(0, 23.99, n).astype(np.float32)
    r_lo = rng.normal(0, 1.0 + lead[:, None] / 10.0, (n, 3)).astype(np.float32)
    r_hi = (r_lo + 0.5).astype(np.float32)
    t = G1B.tables(r_lo, r_hi, lead, tod, 0.05)
    L, D = np.repeat(lead, 3).astype(float), np.repeat(tod, 3).astype(float)
    for h in range(4):
        for d in range(4):
            m = (L >= T.LEAD_EDGES_H[h]) & (L < T.LEAD_EDGES_H[h + 1]) & (D >= T.TOD_EDGES_H[d]) & (D < T.TOD_EDGES_H[d + 1])
            x, y = r_lo.ravel().astype(float)[m], r_hi.ravel().astype(float)[m]
            ok(abs(t["beta_lo"][h, d] - max(0.0, -np.quantile(x, 0.05, method="lower"))) < 1e-12
               and abs(t["beta_hi"][h, d] - max(0.0, np.quantile(y, 0.95, method="higher"))) < 1e-12 and t["n"][h, d] == m.sum(),
               "cell %d,%d: lower from r_lo, upper from r_hi, conservative order statistics, pooled over buses" % (h, d))
    big = G1B.tables(r_lo * 20.0, r_hi * 20.0, lead, tod, 0.05)
    ok(big["beta_lo"].max() > 30.0 and big["beta_hi"].max() > 30.0, "no cap: the gate sees the back-off as calibrated")
    t01 = G1B.tables(r_lo, r_hi, lead, tod, 0.01)
    ok(t01["pooled"].all() and (t01["beta_lo"] >= t["beta_lo"].min()).all(), "alpha = 0.01 is pooled over time of day")
    good = np.array([[1.0, 2.0, 2.0, 9.0], [0, 0, 0, 0], [5.0, 4.0, 1.0, 1.0], [9, 9, 9, 9]])
    ok(G1B.verdict(good) == (True, 3, 3, 4), "pass: 3 of 4 blocks meet both marks, the marks themselves included")
    split = np.array([[9.0, 1.0, 1.0, 1.0], [0] * 4, [1.0, 1.0, 1.0, 9.0], [0] * 4])
    ok(G1B.verdict(split) == (False, 2, 3, 3), "each band meets 3 of 4 blocks, but only 2 blocks meet both: FAIL")
    ok(G1B.verdict(np.array([[1.0, 2.01, 3.0, 1.0], [0] * 4, [1.0] * 4, [0] * 4])) == (False, 2, 2, 4), "fail in the 0 to 1 h band")
    ok(G1B.verdict(np.array([[0.0] * 4, [99.0] * 4, [5.0, 5.0, 5.01, 6.0], [99.0] * 4])) == (False, 2, 4, 2),
       "fail in the 4 to 24 h band; the 1 to 4 h and 24 to 48 h bands do not count")


def test_gate1b():
    tables, truth = TV.plant()
    tmp = tempfile.mkdtemp()
    try:
        res = os.path.join(tmp, "results")
        os.makedirs(res)
        names, mem, eng, cfg = TV.world(res, tables)
        with contextlib.redirect_stdout(io.StringIO()):
            model = V.fit_model(res, eng, cfg)
        model["check"] = V.pin_check_runs(res)
        mp = os.path.join(tmp, "model.json")
        json.dump(model, open(mp, "w"))
        ok(raises(PermissionError, G1B.gate1b, res, eng, cfg, deposited=True, addendum4=False, model_path=mp), "addendum 4 needed")
        ok(raises(PermissionError, G1B.gate1b, res, eng, cfg, deposited=False, addendum4=True, model_path=mp), "Part 0 needed")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code, det = G1B.gate1b(res, eng, cfg, deposited=True, addendum4=True, version="TEST", model_path=mp)
        text = buf.getvalue()
        ok(det["controlled_run"]["name"] == names[("C4", 220)] and det["controlled_run"]["target"] == 220
           and det["reference"]["name"] == G.C1_RUN, "the selected C4 run and the C1 run")
        ok(det["issues"] == len(F.issue_minutes(1440, 21600)) == 1247, "every 15 minutes from 3 January 00:15 to the end of D")
        b05 = np.array(det["alpha_0.05"]["beta_lo"])
        want = G1B.verdict(b05)
        ok(code == (0 if want[0] else 1) and det["registered_verdict"] == ("PASS" if want[0] else "FAIL")
           and (det["blocks_0_1h"], det["blocks_4_24h"]) == want[2:], "verdict from the table")
        ok(("gate 1b: PASS" in text) == want[0] and "lower back-off, alpha = 0.05 (the gate)" in text, "printed")
        ok(det["blocks_both"] == want[1] and all(det[k] is not None for k in ("beside_c1_history_0.05", "beside_c4_222v_0.05",
                                                                            "beside_no_anchor_0.05", "beside_pure_forecast_0.05")),
           "the tables beside the gate are recorded")
        ok("history taken from the C1 run" in text and "the C4 run at 222 V" in text, "and printed")
        ok(all(all(r) for r in det["alpha_0.01"]["pooled_lo"]) and not all(all(r) for r in det["alpha_0.05"]["pooled_lo"]),
           "alpha = 0.01 is pooled over time of day, alpha = 0.05 is not")
        ok(raises(PermissionError, G1B.gate1b, res, eng, cfg, deposited=True, addendum4="yes", model_path=mp), "the flag must be True")
        saved_rec = F.reconstruct
        try:
            F.reconstruct = lambda *a, **k: saved_rec(*a, **k) + 1e-3
            ok("does not invert model M1" in raises(ValueError, G1B.gate1b, res, eng, cfg, deposited=True, addendum4=True, model_path=mp),
               "a reconstruction that does not give back the measured voltage is not scored")
        finally:
            F.reconstruct = saved_rec
        json.dumps(det)
        # recompute a sample of residuals independently: the loop forecaster and M1 directly
        K = truth["K"]
        units, const = M.inverter_units(eng, K["buses"])
        s = np.array(model["s_v_per_kvar"])
        c1 = V.read_run(res, G.C1_RUN, K, units, const)
        c4 = V.read_run(res, names[("C4", 220)], K, units, const)
        pred = G.predicted_change(c4["inj"], c1["inj"], K["K"])
        v0rec = F.reconstruct(c4["v"], pred, c4["H"], c1["H"], units, s, TV.CURVE)
        ok(np.abs(M.predict(v0rec, pred, c4["H"], c1["H"], units, s, TV.CURVE)[0] - c4["v"]).max() < 1e-6, "history reconstructed")
        rl, rh, lead, tod, used = G1B.residuals(c4["v"], pred, c4["H"], c1["H"], v0rec, 1440, units, s, TV.CURVE,
                                                issues=np.array([2895, 9000, 21000]))
        row = 0
        for t in (2895, 9000, 21000):
            ks, vals, lo, hi, off = slow_forecast(v0rec, 1440, t, 21599)
            ix = ks - 1440
            plo = M.predict(lo, pred[ix], c4["H"][ix], c1["H"][ix], units, s, TV.CURVE)[0]
            phi = M.predict(hi, pred[ix], c4["H"][ix], c1["H"][ix], units, s, TV.CURVE)[0]
            n = len(ks)
            ok(np.allclose(rl[row:row + n], c4["v"][ix] - plo, atol=2e-4) and np.allclose(rh[row:row + n], c4["v"][ix] - phi, atol=2e-4)
               and np.allclose(lead[row:row + n], (ks - t) / 60.0, atol=1e-4) and np.allclose(tod[row:row + n], (ks % 1440) / 60.0, atol=1e-4),
               "residuals of the issue at %d recomputed with the loop forecaster" % t)
            row += n
        ok(row == len(lead) and used == 3, "all pairs accounted for")
        # a bus whose history is constant: its 2-hour steps carry one value while the other buses' do not
        flat = v0rec.copy()
        flat[:, 4] = 224.0
        fl, fh, _, _, _ = G1B.residuals(c4["v"], pred, c4["H"], c1["H"], flat, 1440, units, s, TV.CURVE, issues=np.array([9000]))
        ks, vals, lo, hi, off = slow_forecast(flat, 1440, 9000, 21599)
        ix = ks - 1440
        phi = M.predict(hi, pred[ix], c4["H"][ix], c1["H"][ix], units, s, TV.CURVE)[0]
        ok(np.allclose(fh, c4["v"][ix] - phi, atol=2e-4), "upper residuals when one bus's forecast is flat over a step")
        nl, nh, _, _, _ = G1B.residuals(c4["v"], pred, c4["H"], c1["H"], v0rec, 1440, units, s, TV.CURVE,
                                        issues=np.array([9000]), anchor=False)
        ks, vals, lo, hi, off = slow_forecast(v0rec, 1440, 9000, 21599)
        ix = ks - 1440
        plo = M.predict(lo - off[None, :], pred[ix], c4["H"][ix], c1["H"][ix], units, s, TV.CURVE)[0]
        ok(np.allclose(nl, c4["v"][ix] - plo, atol=2e-4), "without the anchor: the forecast less its offset")
        # pure forecast beside: with no departure the residual is the C1 voltage minus its forecast
        pl, ph, pld, ptd, _ = G1B.residuals(c1["v"], np.zeros_like(pred), c1["H"], c1["H"], c1["v"], 1440, units, s, TV.CURVE,
                                            issues=np.array([9000]))
        ks, vals, lo, hi, off = slow_forecast(c1["v"], 1440, 9000, 21599)
        ok(np.allclose(pl, c1["v"][ks - 1440] - lo, atol=2e-4), "with no departure M1 returns the forecast itself")
        # the command line: a FAIL (marks set below what this plant gives) is printed and recorded with its tables
        import ch6_gates
        import ch6_guard
        import ch6_state
        import run_ch6
        root = os.path.join(tmp, "root")
        res2 = os.path.join(root, "OpenDSS_CSV_Exports", "results")
        os.makedirs(os.path.dirname(res2))
        TV.clone(res, res2)

        class _Guard:
            @staticmethod
            def input_path(name, m_):
                return {"g2b_engine.py": eng, "vr_config_week.py": cfg}[name]

            @staticmethod
            def load_manifest():
                return {}
        saved = (ch6_guard.verify, sys.argv, run_ch6.INPUT_ROOT, run_ch6.load_ch5, V.MODEL_FILE, G1B.MARK_4_24H_V)
        try:
            ch6_guard.verify = lambda: {"version": "TEST"}
            run_ch6.load_ch5 = lambda: (_Guard, None)
            run_ch6.INPUT_ROOT = root
            V.MODEL_FILE = mp
            for args in (["1b"], ["1b", "--part0-deposited"], ["1b", "--addendum4-deposited"],
                         ["1b", "--part0-deposited", "--addendum3-deposited"], ["1c", "--part0-deposited", "--addendum4-deposited"]):
                sys.argv = ["ch6_gates.py"] + args
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = ch6_gates.main()
                ok(rc == 2 and "lower back-off, alpha" not in buf.getvalue() and not os.path.isfile(os.path.join(res2, "CH6R1_gates.json")),
                   "command line refused, nothing read or recorded: %s" % " ".join(args))
            G1B.MARK_4_24H_V = 0.5
            sys.argv = ["ch6_gates.py", "1b", "--part0-deposited", "--addendum4-deposited"]
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ch6_gates.main()
            rec = json.load(open(os.path.join(res2, "CH6R1_gates.json")))
            ok(rc == 1 and rec[-1]["gate"] == "1b" and rec[-1]["result"] == "FAIL" and rec[-1]["detail"]["blocks_4_24h"] == 0
               and rec[-1]["detail"]["alpha_0.05"]["beta_lo"] == det["alpha_0.05"]["beta_lo"] and rec[-1]["detail"]["release"] == "TEST"
               and "gate 1b: FAIL" in buf.getvalue() and "beta = 0 runs in every evaluation fortnight" in buf.getvalue(),
               "a FAIL is printed with its consequence and recorded with the same tables")
            ok(ch6_state.gates_passed(res2, ("1b",)) is False, "a failed gate 1b does not count as passed")
            os.remove(os.path.join(res2, "CH6R1_selection.json"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ch6_gates.main()
            rec = json.load(open(os.path.join(res2, "CH6R1_gates.json")))
            ok(rc == 2 and rec[-1]["result"] == "NOT SCORED" and "selected" in rec[-1]["detail"]["reason"]
               and "the attempt is recorded" in buf.getvalue(), "an attempt that cannot be scored is recorded with its reason")
        finally:
            ch6_guard.verify, sys.argv, run_ch6.INPUT_ROOT, run_ch6.load_ch5, V.MODEL_FILE, G1B.MARK_4_24H_V = saved
        # not scored
        def case(what, edit):
            d = os.path.join(tmp, "case")
            if os.path.isdir(d):
                shutil.rmtree(d)
            TV.clone(res, d)
            edit(d)
            buf = io.StringIO()
            msg = ""
            try:
                with contextlib.redirect_stdout(buf):
                    G1B.gate1b(d, eng, cfg, deposited=True, addendum4=True, model_path=mp)
            except ValueError as e:
                msg = str(e)
            ok(msg != "" and "back-off" not in buf.getvalue(), "not scored, nothing printed: " + what)
            return msg
        ok("not been selected" in case("no selection file", lambda d: os.remove(os.path.join(d, "CH6R1_selection.json"))), "says so")
        def sel(t):
            def go(d):
                json.dump({"C4": {"target": t}}, open(TV.fresh(os.path.join(d, "CH6R1_selection.json")), "w"))
            return go
        ok("has no run of D" in case("a selected target without a run", sel(221)), "says so")
        ok("has no run of D" in case("a selected target that is not a number", sel("220")), "says so")
        ok("names 220 V" in case("a selected target other than the one the addendum names", sel(222)), "says so")
        c4n = names[("C4", 220)]
        case("the C4 run missing", lambda d: os.remove(os.path.join(d, c4n + "_results.csv")))
        def meta(nm, fn):
            def go(d):
                p = os.path.join(d, nm + "_meta.json")
                x = json.load(open(p))
                fn(x)
                json.dump(x, open(TV.fresh(p), "w"))
            return go
        case("the C4 run of another controller", meta(c4n, lambda x: x.update(controller="C1")))
        case("the C4 run made with another network file", meta(c4n, lambda x: x["inputs_sha256"].update({"Innovation Campus.dss": "cd" * 32})))
        case("the C4 run made with another configuration", meta(c4n, lambda x: x["inputs_sha256"].update({"vr_config_week.py": "1" * 64})))
        def csv(nm, fn):
            def go(d):
                fn(mem[nm].copy()).to_csv(TV.fresh(os.path.join(d, nm + "_results.csv")), index=False)
            return go
        case("the C4 run not paired with C1", csv(c4n, lambda x: x.assign(resp_base_kw=x["resp_base_kw"] + 0.5)))
        case("a minute missing in the C4 run", csv(c4n, lambda x: x.iloc[1:]))
        case("a fitting file changed (the model no longer refits to the frozen one)",
             csv(names[("C4", 224)], lambda x: x.assign(v_2=x["v_2"] + 0.1 / 250.0)))
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    test_forecaster()
    test_offset_decay()
    test_reconstruct()
    test_tables_and_verdict()
    test_gate1b()
    print("test_ch6_v0fc: %d checks passed" % N[0])
