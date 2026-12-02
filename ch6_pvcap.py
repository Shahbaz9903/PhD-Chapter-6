"""ch6_pvcap.py: the PV output cap of the integrated C5 (dev19; docs/C5_INTEGRATED_DESIGN.md Section 2.3,
CH6_RECORD.md 3au).

Where it acts. The engine reads the available PV of every system once a minute, before the controller acts
(g2b_engine.run_cosim, step 3): PVInterpolator.get_all_pu gives the irradiance it writes to OpenDSS, get_all_kw the
power it passes to the batteries' self-consumption signals and to the inverters' control (volt-var headroom and
volt-watt). Both methods are replaced in the run's process; g2b_engine.py is not edited. Everything downstream
therefore sees the capped power, and the inverters' volt-watt (Layer 1) then scales the capped irradiance exactly as
it scales an uncapped one: the irradiance written is the capped one times (1 - vw).

The cap. One cap per PV bus (kW, the sum over that bus's systems before the volt-watt). A cap set during the
controller call of minute t is in force from minute t + 1, since the engine reads PV before the controller acts. In a
minute in which a bus's available power exceeds its cap, every system at that bus is scaled by the same factor
cap / available (irradiance and kW alike), so the bus's power equals the cap; otherwise the engine's own values are
returned unchanged, bit for bit. A cap below zero is taken as zero.

Modes:
  "plan"      the caps are set by the controller (ch6_c5.C5Runtime, from the plan of the current step);
  "identity"  check P1 (a): in every minute every bus is capped at its own available power. The scaling branch is
              never taken, so a run must equal the run without the hook byte for byte;
  "test"      check P1 (b): in the hours [window_h[0], window_h[1]) of every day every PV bus is capped at frac times
              its PV rating (the sum of its systems' kVA at the run's PV scale, the engine's kva_map).

Record: one row per minute in which a cap was in force (minute; available, delivered and cap per bus, kW), and
totals per bus. Energy removed by the cap is available less delivered; the volt-watt's own curtailment is in the
engine's log (pv_curtail_kw), computed by the engine on the capped power.
"""
import json

import numpy as np

MODES = ("plan", "identity", "test")


class PVCap:
    def __init__(self, cosim, mode="plan", window_h=None, frac=None):
        if mode not in MODES:
            raise ValueError("pv cap mode %r is not one of %s" % (mode, MODES))
        self.cosim = cosim
        self.mode = mode
        self.bus_of = {str(row[0]): str(row[1]) for row in cosim.PV_SYSTEMS}
        self.buses = sorted(set(self.bus_of.values()), key=lambda b: (len(b), b))
        if mode == "test":
            if window_h is None or frac is None:
                raise ValueError("the test mode needs window_h [start, end) in hours of the day and frac")
            self.window = (float(window_h[0]), float(window_h[1]))
            self.frac = float(frac)
            if not (0.0 <= self.window[0] < self.window[1] <= 24.0 and 0.0 <= self.frac < 1.0):
                raise ValueError("test mode: 0 <= start < end <= 24 and 0 <= frac < 1")
        self.cap = {}                  # bus -> kW, set by the controller in mode "plan"
        self.rows = []
        self.removed_kwh = {b: 0.0 for b in self.buses}
        self.capped_minutes = {b: 0 for b in self.buses}
        self.binding_minutes = {b: 0 for b in self.buses}
        self._minute = None            # the minute of the cached factors
        self._factor = {}              # system -> factor for that minute
        self.avail_kw = None           # the engine's own get_all_kw output of the latest minute (available power)
        self.deliv_kw = None           # what the engine was given for that minute
        self.installed = False

    # ------------------------------------------------------------------ the caps in force
    def set_caps(self, caps):
        """mode "plan": {bus: kW} for the minutes from the next PV read (an empty dict or None: no cap)."""
        if self.mode != "plan":
            raise ValueError("caps are set by the controller only in mode 'plan'")
        out = {}
        for b, c in (caps or {}).items():
            b = str(b)
            if b not in self.buses:
                raise ValueError("bus %s carries no PV system" % b)
            c = float(c)
            if not np.isfinite(c):
                raise ValueError("a cap must be finite")
            out[b] = max(0.0, c)
        self.cap = out

    def _caps_now(self, minute, avail_bus, rating_bus):
        if self.mode == "plan":
            return dict(self.cap)
        if self.mode == "identity":
            return dict(avail_bus)
        if self.window[0] <= (minute % 1440) / 60.0 < self.window[1]:
            return {b: self.frac * rating_bus[b] for b in self.buses}
        return {}

    def _factors(self, pv, minute, pu):
        """Factors per system for this minute (cached, so both methods use the same caps)."""
        if self._minute == minute:
            return self._factor
        avail, rating = {b: 0.0 for b in self.buses}, {b: 0.0 for b in self.buses}
        for n, x in pu.items():
            b = self.bus_of[n]
            avail[b] += x * pv.kva_map[n]
            rating[b] += pv.kva_map[n]
        caps = self._caps_now(minute, avail, rating)
        fac, deliv = {}, dict(avail)
        for b, c in caps.items():
            self.capped_minutes[b] += 1
            if avail[b] > c:
                x = c / avail[b]
                for n in pu:
                    if self.bus_of[n] == b:
                        fac[n] = x
                deliv[b] = c
                self.binding_minutes[b] += 1
                self.removed_kwh[b] += (avail[b] - c) / 60.0
        if caps:
            self.rows.append({"minute": int(minute), "avail": {b: round(avail[b], 6) for b in self.buses},
                              "deliv": {b: round(deliv[b], 6) for b in self.buses},
                              "cap": {b: round(c, 6) for b, c in caps.items()}})
        self._minute, self._factor = minute, fac
        return fac

    # ------------------------------------------------------------------ installation
    def install(self):
        """Replace the engine's two PV profile methods in this process. Returns a record for the run's summary."""
        if self.installed:
            raise ValueError("the PV cap is installed once")
        cls = self.cosim.PVInterpolator
        orig_pu, orig_kw = cls.get_all_pu, cls.get_all_kw
        hk = self

        def get_all_pu(self_pv, abs_minute):
            out = orig_pu(self_pv, abs_minute)
            f = hk._factors(self_pv, abs_minute, out)
            if not f:
                return out
            out = dict(out)
            for n, x in f.items():
                out[n] = out[n] * x
            return out

        def get_all_kw(self_pv, abs_minute):
            out = orig_kw(self_pv, abs_minute)
            hk.avail_kw = dict(out)
            if hk._minute != abs_minute:                       # not read through get_all_pu first (not the engine's order)
                hk._factors(self_pv, abs_minute, orig_pu(self_pv, abs_minute))
            f = hk._factor
            if f:
                out = dict(out)
                for n, x in f.items():
                    out[n] = out[n] * x
            hk.deliv_kw = dict(out)
            return out

        cls.get_all_pu = get_all_pu
        cls.get_all_kw = get_all_kw
        self.installed = True
        return {"pv_cap_mode": self.mode, "pv_buses": list(self.buses),
                "test_window_h": list(self.window) if self.mode == "test" else None,
                "test_frac": self.frac if self.mode == "test" else None}

    # ------------------------------------------------------------------ record
    def summary(self):
        return {"mode": self.mode, "removed_kwh_by_bus": {b: float(v) for b, v in self.removed_kwh.items()},
                "removed_kwh": float(sum(self.removed_kwh.values())),
                "capped_minutes_by_bus": dict(self.capped_minutes), "binding_minutes_by_bus": dict(self.binding_minutes),
                "rows": len(self.rows)}

    def removed_kwh_window(self, start_min, end_min):
        """kWh removed by the cap in the minutes [start_min, end_min), from the rows."""
        return float(sum(sum(r["avail"][b] - r["deliv"][b] for b in self.buses) for r in self.rows
                         if start_min <= r["minute"] < end_min) / 60.0)

    def write(self, path):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            for r in self.rows:
                f.write(json.dumps(r) + "\n")
