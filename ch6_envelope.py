"""The DNSP envelope of the envelope block (item 2 of drop B1; proposal v2 Section 6, RQ6): generator, what a
controller knows of it at each minute, the minute-level enforcement hook, and the compliance quantities.

The envelope is a limit on campus net power at the 11 kV connection point (the feeder head of the engine,
grid_kw, import positive), in 5-minute intervals. It is generated here, outside every controller, from the
parameters in ch6_envelope_R1.json and nothing else; no run output is read.

Import side (the 7 MVA cell). A flat level in force at all times: flexible 1,200 kW, or tight 950 kW (the
flexible part above the firm level halved). Once a week, on one weekday drawn with a registered seed, an
unannounced step-down to the firm level of 700 kW from 17:00 to 20:00: the limit falls in three 5-minute
intervals (17:00, 17:05, 17:10: one, two and three thirds of the way to the firm level; firm from 17:10), holds
the firm level to 20:00 and returns to the level at 20:00. Weeks run Monday to Sunday; the first is 2 to 8 Jan
2023 (minute 0 = 00:00 on Sunday 1 Jan 2023). Export side: no limit at this cell (EXPORT_NONE_KW is a value
large enough never to bind, kept finite for the solver).

Publication. A 24-hour schedule published every 6 hours (00:00, 06:00, 12:00, 18:00), with the level beyond its
end. The level is flat and the step-down is never published, so at minute t a controller knows the level for
every future minute, except that from the minute a step-down starts it knows that step-down's values to its end.

Values chosen and approved by the author on 27 Nov 2026 (01:13, "go ahead"), sized from C1's feeder import on D
(CH5R17P_C1_pv1_src7_w2, a run without a planner): median 684 kW, 95th percentile 1,258 kW, maximum 1,658 kW.
The 500 kW between firm and flexible meets the eligibility the proposal takes from SA Power Networks (at least
500 kVA and at least 20 % of anytime demand), kW taken as kVA.

Run as a script, it writes the registered file:  python ch6_envelope.py --write
"""
import hashlib
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ENVELOPE_FILE = os.path.join(HERE, "ch6_envelope_R1.json")
DAY = 1440
INTERVAL = 5
YEAR_DAYS = 365
EXPORT_NONE_KW = 1.0e4
STRICT_KW, PRACTICAL_KW = 0.01, 0.25

PARAMS = {
    "version": 1,
    "interval_min": INTERVAL,
    "levels_kw": {"flexible": 1200.0, "tight": 950.0},
    "firm_kw": 700.0,
    "export_kw": None,
    "stepdown": {"per_week": 1, "weekdays": "Mon-Fri", "start_h": 17.0, "end_h": 20.0, "ramp_intervals": 3,
                 "seed": 20261127, "first_monday_day": 1},
    "publication": {"horizon_h": 24, "refresh_h": 6, "beyond": "level", "stepdown_published": False},
    "approved": "author, 27 Nov 2026 01:13",
}


def stepdown_days(params=PARAMS, year_days=YEAR_DAYS):
    """Day index (0 = Sun 1 Jan 2023) of the step-down in each Monday-to-Sunday week of the year."""
    sd = params["stepdown"]
    rng = np.random.default_rng(int(sd["seed"]))
    days = []
    d0 = int(sd["first_monday_day"])
    w = 0
    while d0 + 7 * w + 4 < year_days:
        days.append(d0 + 7 * w + int(rng.integers(0, 5)))
        w += 1
    return days


class Envelope:
    """The envelope at one level ('flexible' or 'tight'), for the whole simulated year."""

    def __init__(self, level="flexible", params=PARAMS, year_days=YEAR_DAYS):
        if level not in params["levels_kw"]:
            raise ValueError("level must be one of %s" % sorted(params["levels_kw"]))
        self.params, self.level_name = params, level
        self.level = float(params["levels_kw"][level])
        self.firm = float(params["firm_kw"])
        if not 0.0 < self.firm < self.level:
            raise ValueError("the firm level must lie below the level in force")
        n_int = year_days * DAY // INTERVAL
        self.imp = np.full(n_int, self.level)                  # per 5-minute interval
        ex = params.get("export_kw")
        self.exp = np.full(n_int, EXPORT_NONE_KW if ex is None else float(ex))
        sd = params["stepdown"]
        # per_week 0 (dev17): no step-down, as at the 25 MVA cell's export-only envelope (registration Part 1b)
        self.days = stepdown_days(params, year_days) if int(sd.get("per_week", 1)) > 0 else []
        self.events = []                                       # (start minute, end minute)
        nr = int(sd["ramp_intervals"])
        for d in self.days:
            s = d * DAY + int(round(sd["start_h"] * 60))
            e = d * DAY + int(round(sd["end_h"] * 60))
            i0, i1 = s // INTERVAL, e // INTERVAL
            for i in range(i0, i1):
                j = i - i0
                self.imp[i] = self.level - (self.level - self.firm) * min(1.0, (j + 1) / nr)
            self.events.append((s, e))
        self._ev_start = np.full(year_days * DAY, -1, int)     # for each minute: start of the step-down it lies in
        for s, e in self.events:
            self._ev_start[s:e] = s

    def limit_at(self, minutes):
        """True import and export limits (kW) at the given minutes."""
        i = np.asarray(minutes, int) // INTERVAL
        return self.imp[i], self.exp[i]

    def known(self, t, minutes):
        """Import and export limits at future minutes as a controller knows them at minute t (module text)."""
        m = np.asarray(minutes, int)
        imp = np.full(m.shape, self.level)
        exp = self.exp[m // INTERVAL].copy()
        s = self._ev_start[t] if 0 <= t < len(self._ev_start) else -1
        if s >= 0:
            e = next(e for s_, e in self.events if s_ == s)
            inside = (m >= t) & (m < e)
            imp[inside] = self.imp[m[inside] // INTERVAL]
        return imp, exp

    def digest(self):
        h = hashlib.sha256()
        h.update(np.ascontiguousarray(self.imp, dtype="<f8").tobytes())
        h.update(np.ascontiguousarray(self.exp, dtype="<f8").tobytes())
        return h.hexdigest()


def load(level, path=None):
    """The envelope at a level, checked against the registered file."""
    reg = json.load(open(path or ENVELOPE_FILE))
    env = Envelope(level, reg["params"])
    want = reg["sha256"][level]
    if env.digest() != want:
        raise ValueError("the %s envelope does not match the registered file (%s, want %s)" % (level, env.digest(), want))
    return env


# ------------------------------------------------------------------------------------------- minute-level hook
class EnvelopeHook:
    """Keeps the campus import within the envelope every minute, after C4's decision (and after C5's floors).

    Estimate of this minute's import, with the import gains g (kW of import per kW of each lever,
    ch6_import_gains.py; 1.0 each in dev9):
        P = P_pre - g_b sum_j (p_j - p_j,prev) + g_ev (EV - EV_prev) - g_dr (shed - shed_pre),
    where P_pre is the engine's pre-solve feeder-head power of this minute (this minute's loads and PV with the
    previous minute's battery, EV and demand-response commands), p_j,prev the battery commands written to the
    network last minute, EV = uncontrolled EV x limit / 100 and shed = DR state x DR fraction x base load.
    If P exceeds the import limit of the current 5-minute interval less a margin (dev10; 0 in dev9), the excess is
    covered in this order, each lever's kW divided by its gain:
    (1) battery discharge raised (or charging cut) up to each battery's capability from the adapter's
    soc_capability (which includes the corridor under I3), shared in proportion to the room each has; (2) the
    EV limit lowered, not below 20 %; (3) the demand-response state raised, not above 1. If P is below minus the
    export limit, battery charging is raised (or discharge cut) the same way. Whatever cannot be covered is
    counted. The battery commands it sets lie within soc_capability, so the adapter's SoC clip leaves them.
    """

    def __init__(self, cosim, env, gains=None, margin_kw=0.0):
        self.cosim, self.env = cosim, env
        g = gains or {}
        self.gb, self.ge, self.gd = (float(g.get(k, 1.0)) for k in ("bess", "ev", "dr"))
        self.margin = float(margin_kw)
        if self.margin < 0 or not all(0 < x <= 1.5 for x in (self.gb, self.ge, self.gd)):
            raise ValueError("margin must be >= 0 and gains in (0, 1.5]")
        self.dr_frac = float(getattr(cosim, "RESP_DR_FRACTION", 0.30))
        self.p_written = None
        self.pre = None
        self.n = {"minutes_acting": 0, "minutes_short": 0, "battery_kwh": 0.0, "ev_kwh": 0.0, "dr_kwh": 0.0,
                  "short_kwh": 0.0, "export_minutes_acting": 0}
        self.log = []

    def install(self, adapter_module):
        hk = self
        ctl = adapter_module.Ch5Controller
        orig_call, orig_apply = ctl.__call__, ctl._apply

        def call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr):
            dss = getattr(self_ad.h, "dss", None)
            hk.pre = {"minute": minute, "grid": float(dss.get_total_power_kw()) if dss is not None else np.nan,
                      "ev": float(ev.actual_kw), "shed": float(resp_mgr.total_curtailed_kW())}
            out = orig_call(self_ad, voltages, current_dr, minute, bess_list, ev, resp_mgr)
            hk.p_written = {b.name: float(b.cmd_kw) for b in bess_list}     # after the adapter's clip: written next
            return out

        def apply(self_ad, dec, minute, bess_list, ev, resp_mgr, bg):
            out = orig_apply(self_ad, dec, minute, bess_list, ev, resp_mgr, bg)
            hk._act(minute, bess_list, ev, resp_mgr, adapter_module)
            return out
        ctl.__call__ = call
        ctl._apply = apply
        return {"installed": True, "level": self.env.level_name, "level_kw": self.env.level, "firm_kw": self.env.firm,
                "gains": {"bess": self.gb, "ev": self.ge, "dr": self.gd}, "margin_kw": self.margin,
                "stepdown_days": [d for d in self.env.days if d < 60]}

    def _dr_state(self, resp_mgr):
        bl = getattr(resp_mgr, "buildings", None)
        if bl:
            return max(float(b.dr_state) for b in bl.values())
        return float(getattr(resp_mgr, "dr", 0.0))

    def _act(self, minute, bess_list, ev, resp_mgr, adm):
        pre = self.pre
        if pre is None or pre["minute"] != minute or not np.isfinite(pre["grid"]):
            return
        lim_i, lim_e = (float(x[0]) for x in self.env.limit_at([minute]))
        caps = {b.name: adm.soc_capability(b, 1.0) for b in bess_list}
        cmd = {b.name: float(np.clip(b.cmd_kw, -caps[b.name][1], caps[b.name][0])) for b in bess_list}
        prev = self.p_written or {b.name: 0.0 for b in bess_list}
        unc = float(ev.get_uncontrolled_power(minute))
        base = float(resp_mgr.total_base_kW())
        ev_now = unc * float(ev.power_limit_pct) / 100.0
        dr_now = self._dr_state(resp_mgr)
        shed_now = dr_now * self.dr_frac * base
        P = (pre["grid"] - self.gb * sum(cmd[n] - prev.get(n, 0.0) for n in cmd) + self.ge * (ev_now - pre["ev"])
             - self.gd * (shed_now - pre["shed"]))
        rec = {"t": int(minute), "P_pre": pre["grid"], "P_est": P, "lim": lim_i}
        aim = lim_i - self.margin
        if P > aim:
            need = P - aim                                     # kW of import to remove
            self.n["minutes_acting"] += 1
            room = {b.name: max(0.0, min(b.kw_rated, caps[b.name][0]) - cmd[b.name]) for b in bess_list}
            tot = sum(room.values())
            use = min(need / self.gb, tot)                     # kW of battery power
            if use > 0:
                for b in bess_list:
                    add = use * room[b.name] / tot
                    if add > 1e-9:
                        self._set(b, cmd[b.name] + add)
                self.n["battery_kwh"] += use / 60.0
                need -= use * self.gb
            rec["bess_kw"] = use
            if need > 1e-9 and unc > 0:
                floor_pct = 20.0
                pct = float(ev.power_limit_pct)
                avail = max(0.0, unc * (pct - floor_pct) / 100.0)
                cut = min(need / self.ge, avail)                # kW of EV power
                if cut > 0:
                    ev.set_limit(pct - 100.0 * cut / unc)
                    self.n["ev_kwh"] += cut / 60.0
                    need -= cut * self.ge
                rec["ev_kw"] = cut
            if need > 1e-9 and base > 0:
                avail = (1.0 - dr_now) * self.dr_frac * base
                cut = min(need / self.gd, avail)                # kW of nominal load shed
                if cut > 0:
                    resp_mgr.set_dr(dr_now + cut / (self.dr_frac * base))
                    self.n["dr_kwh"] += cut / 60.0
                    need -= cut * self.gd
                rec["dr_kw"] = cut
            if need > 1e-6:
                self.n["minutes_short"] += 1
                self.n["short_kwh"] += need / 60.0
            rec["short"] = need
            self.log.append(rec)
        elif P < -(lim_e - self.margin):
            need = -(lim_e - self.margin) - P
            self.n["export_minutes_acting"] += 1
            room = {b.name: max(0.0, cmd[b.name] + min(b.kw_rated, caps[b.name][1])) for b in bess_list}
            tot = sum(room.values())
            use = min(need / self.gb, tot)
            for b in bess_list:
                sub = use * room[b.name] / tot if tot > 0 else 0.0
                if sub > 1e-9:
                    self._set(b, cmd[b.name] - sub)
            rec["short"] = need - use * self.gb
            self.log.append(rec)

    @staticmethod
    def _set(b, kw):
        if kw > 1e-3:
            b.set_voltage_discharge(kw)
        elif kw < -1e-3:
            b.set_voltage_charge(-kw)
        else:
            b.set_idle()

    def write_log(self, path):
        """One line per minute in which the hook acted: the estimate, the limit, what each lever gave, the shortfall."""
        with open(path, "w") as f:
            for r in self.log:
                f.write(json.dumps({k: (float(v) if isinstance(v, (float, np.floating)) else v) for k, v in r.items()}) + "\n")

    def summary(self):
        return {"level": self.env.level_name, **{k: (float(v) if isinstance(v, float) else v) for k, v in self.n.items()}}


# ------------------------------------------------------------------------------------------- compliance
def compliance(minutes, grid_kw, env):
    """Compliance of a run with the envelope: per minute, per 5-minute interval (strict 0.01 kW and practical
    0.25 kW), energy outside, and the time to comply after each step-down inside the window."""
    m = np.asarray(minutes, int)
    g = np.asarray(grid_kw, float)
    li, le = env.limit_at(m)
    over = g - li
    under = -le - g
    out = {"minutes": int(len(m)),
           "minutes_over_import": int((over > STRICT_KW).sum()),
           "kwh_over_import": float(np.maximum(over, 0.0).sum() / 60.0),
           "max_over_import_kw": float(max(0.0, over.max())),
           "minutes_over_export": int((under > STRICT_KW).sum()),
           "kwh_over_export": float(np.maximum(under, 0.0).sum() / 60.0)}
    iv = m // INTERVAL
    ui = np.unique(iv)
    gm = np.array([g[iv == i].mean() for i in ui])
    full = np.array([(iv == i).sum() == INTERVAL for i in ui])
    lim = env.imp[ui]
    out["intervals"] = int(full.sum())
    out["intervals_over_strict"] = int(((gm - lim) >= STRICT_KW)[full].sum())
    out["intervals_over_practical"] = int(((gm - lim) >= PRACTICAL_KW)[full].sum())
    ev = []
    for s, e in env.events:
        if s < m.min() or e > m.max() + 1:
            continue
        sel = (m >= s) & (m < e)
        ok_ = over[sel] <= STRICT_KW
        bad = np.flatnonzero(~ok_)
        if not len(bad):
            ttc = 0
        elif bad[-1] == len(ok_) - 1:
            ttc = None
        else:
            ttc = int(bad[-1] + 1)
        ev.append({"start": int(s), "day": int(s // DAY), "minutes_over": int((~ok_).sum()),
                   "kwh_over": float(np.maximum(over[sel], 0.0).sum() / 60.0),
                   "minutes_to_comply": ttc})
    out["stepdowns"] = ev
    return out


def write_registered(path=ENVELOPE_FILE):
    sha = {lv: Envelope(lv).digest() for lv in PARAMS["levels_kw"]}
    days = stepdown_days()
    reg = {"params": PARAMS, "sha256": sha, "stepdown_days_first_8_weeks": days[:8],
           "note": "Generated by ch6_envelope.py from these parameters only. Day 0 = Sunday 1 Jan 2023."}
    with open(path, "w") as f:
        json.dump(reg, f, indent=1)
    return reg


if __name__ == "__main__":
    import sys
    if "--write" in sys.argv:
        r = write_registered()
        print(json.dumps({"sha256": r["sha256"], "stepdown_days_first_8_weeks": r["stepdown_days_first_8_weeks"]}, indent=1))
    else:
        print(__doc__)
