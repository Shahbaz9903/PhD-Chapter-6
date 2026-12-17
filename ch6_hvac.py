"""ch6_hvac.py: the HVAC events of the integrated C5 (dev20; CH6_RECORD.md 3ay), the parts that do not touch the engine.

Candidate types (TYPES): a building, a setpoint mode and a duration, in the order the planner's binaries hold them.
  SBRC (index 0): modes 1 and 2 (pre-cooling, -2 and -1 K from the Chapter 3 setpoint) and 4, 5 and 6 (sheds, +1, +2
      and +3 K), durations 60, 120 and 240 minutes. The surface has winter rows for mode 6 only, and refuses winter
      durations above 120 minutes (rule R3); every other pair is refused by its query.
  Enterprise 1 (index 1): mode 2 (C4's shed mode; 2 K in C3's comfort proxy), durations 60, 120 and 240 minutes; in
      winter only 120 is sampled.
Durations are the measured ones; the surface's interpolation between them is not offered to the planner.

Timing. A mode decided at minute m acts on the twin from minute m + 1 (the engine steps the twins at m + 1 with the
mode chosen at m). An event decided at minute t0 with duration D therefore changes the building's load in minutes
t0 + 1 .. t0 + D (zero before the onset, then dP) and its payback follows in t0 + D + 1 .. t0 + D + 240, as in the
Chapter 4 logs, whose event window starts at the first minute the twin runs in the event's mode.

load_minutes() gives a candidate's change by minute on three sides (up: the most load the band and the measured payback
allow, used by the lower voltage rows; down: the least, used by the upper rows; mid: the estimate, used by the import
balance and the reconstruction); to_steps() averages minutes into plan steps.
"""
import json

import numpy as np

import ch6_hvac_profiles as HP

BUILDINGS = ("sbrc", "ent1")
SBRC_MODE_STEP_K = {1: -2.0, 2: -1.0, 4: +1.0, 5: +2.0, 6: +3.0}      # ch5_R18/vr_c3.py (C3 and C4)
SBRC_BASE, ENT1_BASE, ENT1_SHED = 3, 1, 2
ENT1_DK = 2.0                                                         # C3's comfort proxy for Enterprise 1's mode 2
DURATIONS = (60, 120, 240)
PRECOOL = (1, 2)
SHEDS_SBRC = (4, 5, 6)
OCC_START_MIN, OCC_END_MIN = 8 * 60, 18 * 60                          # C3Config occ_start_h, occ_end_h
GAP_MIN = 240                                                         # 3ay, answer 2
POST_MIN = HP.POST_MIN
C4_PRICE_DUR_MIN = 60                                                 # C3Config thermal_price_duration_min
ENT1_FAN_FLOOR_KW = 3.265
ENT1_ACTIVE_MARGIN_KW = 0.05                                          # the adapter's activity test


def types():
    out = []
    for m in (1, 2, 4, 5, 6):
        for d in DURATIONS:
            out.append({"g": 0, "building": "sbrc", "mode": m, "dur_min": d, "dk": abs(SBRC_MODE_STEP_K[m])})
    for d in DURATIONS:
        out.append({"g": 1, "building": "ent1", "mode": ENT1_SHED, "dur_min": d, "dk": ENT1_DK})
    return out


TYPES = types()


def is_shed(building, mode):
    return building == "ent1" or int(mode) in SHEDS_SBRC


def deeper(building, mode_a, mode_b):
    """True if mode_a is deeper than mode_b in mode_b's direction (a higher shed mode, a lower pre-cool mode)."""
    if building == "ent1":
        return False                                                  # one shed mode
    if mode_b in SHEDS_SBRC:
        return mode_a in SHEDS_SBRC and mode_a > mode_b
    if mode_b in PRECOOL:
        return mode_a in PRECOOL and mode_a < mode_b
    return False


def floor_mode(building, plan_mode, c4_mode):
    """The applied mode under a plan event (3at decision 3): C4's if deeper in the plan's direction, else the plan's."""
    return int(c4_mode) if deeper(building, int(c4_mode), int(plan_mode)) else int(plan_mode)


def in_occupied(start_min, dur_min):
    """The whole event lies in the occupied hours of one day (start at or after 08:00, end at or before 18:00)."""
    tod = int(start_min) % 1440
    return tod >= OCC_START_MIN and tod + int(dur_min) <= OCC_END_MIN


def season_of(minute):
    """The adapter's season rule (ch5_adapter.Ch5Controller._season)."""
    day = int(minute) // 1440
    if day < 59 or day >= 334:
        return "summer"
    if 151 <= day < 243:
        return "winter"
    return "none"


def in_event_sides(dP, band, onset_min, dur_min, shed):
    """(up, down, mid) kW in the event's D effect minutes: zero before the onset, then the clipped sides of dP."""
    band = max(0.0, float(band or 0.0))
    if shed:
        up, down = min(dP + band, 0.0), dP - band
    else:
        up, down = dP + band, max(dP - band, 0.0)
    n0 = int(min(max(0, round(float(onset_min or 0.0))), dur_min))
    out = np.zeros((3, int(dur_min)))
    out[0, n0:], out[1, n0:], out[2, n0:] = up, down, dP
    return out


def payback_sides(prof):
    """(3, 240) kW per minute from the (up, down, mid) bins of ch6_hvac_profiles.profile."""
    up, down, mid = prof
    rep = HP.BIN_MIN
    return np.vstack([np.repeat(up, rep), np.repeat(down, rep), np.repeat(mid, rep)])


def load_minutes(dP, band, onset_min, dur_min, shed, prof):
    """(3, D + 240) kW by effect minute (effect minute 0 = decision minute + 1)."""
    return np.hstack([in_event_sides(dP, band, onset_min, dur_min, shed), payback_sides(prof)])


def step_edges(dt_h):
    return np.concatenate([[0], np.cumsum(np.round(np.asarray(dt_h, float) * 60.0).astype(int))])


def to_steps(lm, first_lead, edges):
    """Average a minute profile lm (3, L) whose first value falls at lead first_lead (minutes after the re-plan) over
    the plan steps with the given minute edges. Leads beyond the horizon are dropped."""
    K = len(edges) - 1
    out = np.zeros((lm.shape[0], K))
    L = lm.shape[1]
    lead = first_lead + np.arange(L)
    keep = (lead >= 0) & (lead < edges[-1])
    if not keep.any():
        return out
    st = np.searchsorted(edges, lead[keep], side="right") - 1
    for i in range(lm.shape[0]):
        out[i] = np.bincount(st, weights=lm[i, keep], minlength=K)
    return out / np.diff(edges)[None, :]


# ===================================================================================================== run time
def _weekend(minute):
    return ((int(minute) // 1440) + 6) % 7 >= 5                       # the engine's and the adapter's formula


def _sides_of(q, dur_min, shed):
    return in_event_sides(float(q["dP"]), float(q["band"]), float(q["onset"]), int(dur_min), shed)


class HVACLever:
    """The HVAC lever of C5 at run time (CH6_RECORD.md 3ay, 3az). One per simulation process; the C5 runtime calls
    observe() before C4 acts in each minute, plan_inputs() and take() at each re-plan, apply() after C4's decision
    (the adapter's _apply), and w_mid() in the reconstruction.

    The surface is version 5 (fb_query_v5 on Fb_Lookup_Table_v5.xlsx), loaded here and checked against its registered
    SHA-256: Chapter 6's C4 (controller C4 of CH5-R18) holds version 4 and no forecaster. Enterprise 1's reference
    demand at execution is C5's own analog forecast (ent1_forecast.AnalogReferenceForecast, R18's default
    configuration), fed every minute with Enterprise 1's power and zone temperature and told which observations follow
    a decision that held Enterprise 1 off its base mode (C4's or the plan's), as C4v5 tells its own.

    Arrays by minute m: zone and hvac (2, n): the twins' zone temperature and HVAC power observed at m; applied (2, n):
    the mode decided at m (acting from m + 1); dL (3, 2, n): the predicted building-load change in effect minute m
    (up, down, mid) of every closed episode and of the minutes an open episode has already run; eff (2, n): minutes
    inside an executed episode's effect window (its first effect minute to its end plus 240 minutes)."""

    def __init__(self, cfg, K, n_minutes, gains):
        cfg = dict(cfg or {})
        self.data_path = cfg.get("profiles", HP.DATA_FILE)
        self.data = HP.load(self.data_path, cfg.get("profiles_sha256"))
        lev = list(K["levers"])
        Km = np.asarray(K["K"], float)
        self.Kh = Km[:, [lev.index("sbrc_hvac"), lev.index("ent1_hvac")]]
        self.gi = [float(gains[0]), float(gains[1])]
        self.gap = float(cfg.get("gap_min", GAP_MIN))
        self.method = str(cfg.get("method", "relax_fix"))         # dev21: the planner's event method (3bb)
        self.surface_sha = cfg.get("surface_sha256")
        self.surface = cfg.get("surface_obj")
        if self.surface is None:
            import fb_query_v5                                          # ch5_R18 on the path (run_ch6.load_ch5)
            self.surface = fb_query_v5.FbSurface.load(cfg["surface"])
            if getattr(fb_query_v5, "FB_VERSION", None) != 5:
                raise ValueError("hvac: the surface module is not version 5")
        if self.surface_sha is not None and getattr(self.surface, "workbook_sha256", None) != self.surface_sha:
            raise ValueError("hvac: the surface's workbook is not the registered one (SHA-256 %s)" % self.surface_sha)
        self.fc = cfg.get("fc_obj")
        if self.fc is None:
            import ent1_forecast
            self.fc = ent1_forecast.AnalogReferenceForecast(ent1_forecast.ForecastConfig())
        self.types = TYPES
        self.n = int(n_minutes)
        self.zone = np.full((2, self.n), np.nan)
        self.hvac = np.full((2, self.n), np.nan)
        self.applied = np.full((2, self.n), -1, int)
        self.dL = np.zeros((3, 2, self.n))
        self.eff = np.zeros((2, self.n), bool)
        self.open_ep = [None, None]
        self.active = [None, None]              # the executed plan event at each building
        self.pending = []                       # (type index) chosen with start step 0 at this minute's re-plan
        self.pending_t = None
        self.block_until = [-10 ** 9, -10 ** 9]
        self.cache = {}
        self.rows = []
        self.n_ct = {"exec_ok": 0, "exec_refused": 0, "episodes_plan": 0, "episodes_c4": 0, "floor_minutes": 0,
                     "unpredicted_episode_minutes": 0, "payback_missing": 0, "queries": 0, "cache_hits": 0,
                     "plans_with_event": 0, "events_planned_now": 0}
        self.offered_codes = {}

    # ------------------------------------------------------------------ planner static
    def static(self):
        return {"Kh": self.Kh, "types": [dict(t) for t in self.types], "n_start": 96, "gap_min": self.gap,
                "import_gain": list(self.gi), "method": self.method}

    # ------------------------------------------------------------------ surface
    @staticmethod
    def _q(r):
        if r is None or r.refused:
            return None
        return {"dP": float(r.dP_kW), "band": float(r.band_kW or 0.0), "onset": float(r.onset_min or 0.0)}

    def _query(self, surf, g, mode, dur, season, weekend, zone=None, ref_kw=None, act_min=None):
        """(q or None, code). q: dP, band, onset; a refused or wrong-signed answer is None."""
        self.n_ct["queries"] += 1
        if g == 0:
            if zone is None or not np.isfinite(zone):
                return None, "state"
            r = surf.query_sbrc(season, int(mode), float(dur), float(zone), ref_mean_hvac_kW=float(ref_kw))
        else:
            r = surf.query_ent1(season, float(ref_kw), float(act_min), duration_min=float(dur), weekend=bool(weekend))
        if r.refused:
            return None, (r.code or "refused")
        q = self._q(r)
        if (is_shed(BUILDINGS[g], mode) and q["dP"] >= 0.0) or (not is_shed(BUILDINGS[g], mode) and q["dP"] <= 0.0):
            return None, "sign"
        return q, "ok"

    # ------------------------------------------------------------------ record
    def observe(self, ad, t):
        """The twins' outputs of minute t (stepped with the modes decided at t - 1), for the record and the forecaster."""
        if not 0 <= t < self.n:
            return
        for g, key in ((0, "SBRC"), (1, "Ent1")):
            self.zone[g, t] = float(ad._twin(key, "T_zone_C"))
            self.hvac[g, t] = float(ad._twin(key, "P_HVAC_kW"))
        p, tz = self.hvac[1, t], self.zone[1, t]
        engaged = t >= 1 and self.applied[1, t - 1] not in (-1, ENT1_BASE)
        self.fc.observe(int(t), p if np.isfinite(p) else 0.0, tz if np.isfinite(tz) else None, season_of(t),
                        _weekend(t), bool(engaged))

    # ------------------------------------------------------------------ plan inputs
    def _reference(self, g, ms, dur, t):
        """The latest earlier same-day-type minute r with a clean, recorded window [r, r + dur) ending by t - 1."""
        wk = _weekend(ms)
        r = ms - 1440
        while r >= 0:
            if _weekend(r) == wk and r + dur <= t:
                w = slice(r, r + dur)
                if (np.isfinite(self.zone[g, r]) and np.isfinite(self.hvac[g, w]).all()
                        and not self.eff[g, w].any()):
                    return r
            r -= 1440
        return None

    def _projection(self, g, t, H):
        """(3, H) predicted change in minutes t .. t + H - 1 of building g: the dL already written (paybacks of closed
        episodes) plus the rest of an open episode (to its assumed end) and its payback."""
        out = np.zeros((3, H))
        hi = min(self.n, t + H)
        if hi > t:
            out[:, :hi - t] = self.dL[:, g, t:hi]
        ep = self.open_ep[g]
        if ep is None:
            return out
        end = self._assumed_end(g, t)
        mode = ep["mode_now"]
        q = ep["q"].get(mode)
        if q is not None:                                  # in-event effect minutes t + 1 .. end
            sides = _sides_of(q, max(1, end - ep["first"][mode]), is_shed(BUILDINGS[g], mode))
            for m in range(t + 1, end + 1):
                i = m - (ep["first"][mode] + 1)
                if 0 <= i < sides.shape[1] and 0 <= m - t < H:
                    out[:, m - t] += sides[:, i]
        minutes = dict(ep["minutes"])
        minutes[mode] = minutes.get(mode, 0) + max(0, end - t)
        pb = self._payback(g, ep, minutes, end - ep["start"])
        if pb is not None:
            for j in range(POST_MIN):
                m = end + 1 + j
                if 0 <= m - t < H:
                    out[:, m - t] += pb[:, j]
        return out

    def _assumed_end(self, g, t):
        """The decision minute an open episode is assumed to end: a plan event's start plus its duration; a C4
        episode's start plus 60 minutes (C4's pricing duration), and not before t."""
        ep, act = self.open_ep[g], self.active[g]
        end = (act["start"] + act["dur"]) if act is not None else ep["start"] + C4_PRICE_DUR_MIN
        return max(int(end), int(t))

    def _block(self, g, t):
        """No new start at building g before this minute: the end of its last episode plus the gap, or of the open
        one at its assumed end."""
        b = self.block_until[g]
        if self.open_ep[g] is not None:
            b = max(b, self._assumed_end(g, t) + int(self.gap))
        return b

    def plan_inputs(self, ad, t, edges):
        """dyn keys hvac_ok, hvac_L, hvac_fix for the re-plan at t; info for the plan record."""
        K = len(edges) - 1
        C, S = len(self.types), 96
        ok_ = np.zeros((C, S))
        Ls = np.zeros((3, C, S, K))
        codes = {}
        surf = self.surface
        H = int(edges[-1])
        fix = np.zeros((3, 2, K))
        for g in (0, 1):
            fix[:, g, :] = to_steps(self._projection(g, t, H), 0, edges)
        blk = [self._block(g, t) for g in (0, 1)]
        self._est = {}                                           # B2 (3bt R5): each offered candidate's estimate
        for c, ty in enumerate(self.types):
            g, mode, dur = ty["g"], ty["mode"], ty["dur_min"]
            b = BUILDINGS[g]
            for s in range(S):
                ms = t + 15 * s
                if not in_occupied(ms, dur):
                    continue
                if ms < blk[g]:
                    codes["block"] = codes.get("block", 0) + 1
                    continue
                season = season_of(ms)
                if season == "none":
                    codes["season"] = codes.get("season", 0) + 1
                    continue
                if HP.cell_key(b, season, mode, dur) not in self.data["cells"]:
                    codes["cell"] = codes.get("cell", 0) + 1
                    continue
                wk = _weekend(ms)
                r = self._reference(g, ms, dur, t)
                if r is None:
                    codes["reference"] = codes.get("reference", 0) + 1
                    continue
                key = (g, mode, dur, r, season, wk)
                if key in self.cache:
                    q, code = self.cache[key]
                    self.n_ct["cache_hits"] += 1
                else:
                    w = slice(r, r + dur)
                    ref_kw = float(np.mean(self.hvac[g, w]))
                    act = float((self.hvac[g, w] > ENT1_FAN_FLOOR_KW + ENT1_ACTIVE_MARGIN_KW).sum())
                    q, code = self._query(surf, g, mode, dur, season, wk, zone=self.zone[g, r], ref_kw=ref_kw,
                                          act_min=act)
                    self.cache[key] = (q, code)
                if q is None:
                    codes[code] = codes.get(code, 0) + 1
                    continue
                prof = HP.profile(self.data, b, season, mode, dur, q["dP"])
                lm = load_minutes(q["dP"], q["band"], q["onset"], dur, is_shed(b, mode), prof)
                Ls[:, c, s, :] = to_steps(lm, 15 * s + 1, edges)
                ok_[c, s] = 1.0
                self._est[(c, s)] = {"dP_kw": float(q["dP"]), "band_kw": float(q["band"]),
                                     "onset_min": float(q["onset"]),
                                     "payback_kwh": None if prof is None else
                                     {k: float(np.sum(prof[i]) * HP.BIN_MIN / 60.0)
                                      for i, k in enumerate(("up", "down", "mid"))}}
                codes["offered"] = codes.get("offered", 0) + 1
        for k_, v_ in codes.items():
            self.offered_codes[k_] = self.offered_codes.get(k_, 0) + v_
        return {"hvac_ok": ok_, "hvac_L": Ls, "hvac_fix": fix}, {"hvac_candidates": codes}

    def take(self, t, out):
        """The plan's events; those starting now (step 0) wait for execution after C4's decision in this minute."""
        hv = out.get("hvac") or {}
        chosen = list(hv.get("chosen", []))
        self.pending = [c for c, s in chosen if s == 0]
        self.pending_t = int(t)
        if chosen:
            self.n_ct["plans_with_event"] += 1
        self.n_ct["events_planned_now"] += len(self.pending)
        rf = hv.get("relax_fix")
        if rf is not None and not rf.get("complete"):
            self.n_ct["pass1_incomplete"] = self.n_ct.get("pass1_incomplete", 0) + 1
        if rf is not None and rf.get("pass1_T_method") == "ipm":              # dev22: tier T by interior point
            self.n_ct["pass1_T_ipm"] = self.n_ct.get("pass1_T_ipm", 0) + 1
        est = getattr(self, "_est", {})
        return {"hvac_events": [{"type": int(c), "building": self.types[c]["building"], "mode": self.types[c]["mode"],
                                 "dur_min": self.types[c]["dur_min"], "start_step": int(s),
                                 "estimate": est.get((int(c), int(s)))} for c, s in chosen],
                "hvac_relax_fix": rf}

    # ------------------------------------------------------------------ execution, floors, episodes
    def _measured_query(self, ad, g, mode, dur, t):
        surf = self.surface
        season, wk = season_of(t), _weekend(t)
        if season == "none":
            return None, "season", {}
        if g == 0:
            hist = [x for x in getattr(ad, "_sbrc_hist", []) if np.isfinite(x)]
            ref = float(np.mean(hist)) if hist else 0.0
            zone = float(ad._twin("SBRC", "T_zone_C"))
            q, code = self._query(surf, 0, mode, dur, season, wk, zone=zone, ref_kw=ref)
            return q, code, {"zone": zone, "ref_kw": ref}
        f = self.fc.forecast(int(t), int(dur))
        if not f.available:
            return None, "forecast", {"reason": f.reason}
        q, code = self._query(surf, 1, mode, dur, season, wk, ref_kw=f.ref_mean_hvac_kW, act_min=f.ref_active_min)
        return q, code, {"ref_kw": float(f.ref_mean_hvac_kW), "act_min": float(f.ref_active_min)}

    def _payback(self, g, ep, minutes, length):
        """(3, 240) payback of an episode: the mode applied longest (ties to the deeper), the measured duration nearest
        its length (ties to the longer), scaled by that mode's estimate. None without a cell or an estimate."""
        b = BUILDINGS[g]
        best = None
        for m, n_ in minutes.items():
            if best is None or n_ > minutes[best] or (n_ == minutes[best] and deeper(b, m, best)):
                best = m
        q = ep["q"].get(best)
        dur = min(DURATIONS, key=lambda d: (abs(d - length), -d))
        prof = HP.profile(self.data, b, ep["season"], best, dur, q["dP"]) if q is not None else None
        if prof is None:
            return None
        return payback_sides(prof)

    def apply(self, ad, dec, t):
        """After C4's decision at minute t: execute the plan's events starting now, apply the floors, update the
        episodes. Returns the decision with the modes applied."""
        base = (SBRC_BASE, ENT1_BASE)
        c4 = (int(dec.sbrc_mode), int(dec.ent1_mode))
        if self.pending and self.pending_t == t:
            for c in self.pending:
                ty = self.types[c]
                g = ty["g"]
                q, code, state = self._measured_query(ad, g, ty["mode"], ty["dur_min"], t)
                row = {"kind": "exec", "t": int(t), "building": BUILDINGS[g], "mode": ty["mode"],
                       "dur_min": ty["dur_min"], "code": code, "state": state, "q": q}
                if q is not None and self.active[g] is None:
                    self.active[g] = {"start": int(t), "mode": ty["mode"], "dur": ty["dur_min"], "q": q, "type": c}
                    self.block_until[g] = max(self.block_until[g], int(t) + ty["dur_min"] + int(self.gap))
                    self.n_ct["exec_ok"] += 1
                else:
                    if q is not None:
                        row["code"] = "busy"
                    self.n_ct["exec_refused"] += 1
                self.rows.append(row)
        self.pending = []
        applied = list(c4)
        for g in (0, 1):
            a = self.active[g]
            if a is not None and t >= a["start"] + a["dur"]:
                self.active[g] = a = None
            if a is not None:
                applied[g] = floor_mode(BUILDINGS[g], a["mode"], c4[g])
                if applied[g] != c4[g]:
                    self.n_ct["floor_minutes"] += 1
        for g in (0, 1):
            if t < self.n:
                self.applied[g, t] = applied[g]
            self._episode(ad, g, applied[g], base[g], t)
        if tuple(applied) == c4:
            return dec
        import dataclasses
        if dataclasses.is_dataclass(dec):
            return dataclasses.replace(dec, sbrc_mode=applied[0], ent1_mode=applied[1])
        new = type(dec)(**vars(dec)) if hasattr(dec, "__dict__") else dec
        new.sbrc_mode, new.ent1_mode = applied[0], applied[1]
        return new

    def _episode(self, ad, g, mode, base, t):
        ep = self.open_ep[g]
        if mode != base:
            if ep is None:
                ep = self.open_ep[g] = {"start": int(t), "season": season_of(t), "q": {}, "first": {}, "minutes": {},
                                        "plan": self.active[g] is not None, "codes": {}}
                if ep["plan"]:
                    self.n_ct["episodes_plan"] += 1
                else:
                    self.n_ct["episodes_c4"] += 1
            if mode not in ep["first"]:
                ep["first"][mode] = int(t)
                a = self.active[g]
                if a is not None and a["mode"] == mode and a["start"] == t:
                    q, code = a["q"], "exec"
                else:
                    dur = a["dur"] if (a is not None and a["mode"] == mode) else C4_PRICE_DUR_MIN
                    q, code, _ = self._measured_query(ad, g, mode, dur, t)
                ep["q"][mode], ep["codes"][mode] = q, code
            ep["mode_now"] = mode
            ep["minutes"][mode] = ep["minutes"].get(mode, 0) + 1
            m = t + 1                                               # the mode acts from the next minute
            if m < self.n:
                self.eff[g, m] = True
                q = ep["q"][mode]
                if q is None:
                    self.n_ct["unpredicted_episode_minutes"] += 1
                else:
                    i = t - ep["first"][mode]
                    if i >= int(max(0, round(q["onset"]))):
                        s_ = in_event_sides(q["dP"], q["band"], 0, 1, is_shed(BUILDINGS[g], mode))[:, 0]
                        self.dL[:, g, m] = s_
            return
        if ep is None:
            return
        length = int(t) - ep["start"]                               # decisions start .. t - 1
        pb = self._payback(g, ep, ep["minutes"], length)
        lo, hi = t + 1, min(self.n, t + 1 + POST_MIN)
        if hi > lo:
            self.eff[g, lo:hi] = True
            if pb is not None:
                self.dL[:, g, lo:hi] += pb[:, :hi - lo]
        if pb is None:
            self.n_ct["payback_missing"] += 1
        self.block_until[g] = max(self.block_until[g], int(t) + int(self.gap))
        self.rows.append({"kind": "episode", "building": BUILDINGS[g], "start": ep["start"], "end": int(t),
                          "plan": ep["plan"], "minutes_by_mode": {str(k): v for k, v in ep["minutes"].items()},
                          "q_by_mode": {str(k): v for k, v in ep["q"].items()},
                          "codes": {str(k): v for k, v in ep["codes"].items()}, "payback": pb is not None})
        self.open_ep[g] = None

    # ------------------------------------------------------------------ reconstruction
    def w_mid(self, t):
        """(2,) predicted building-load change (mid) in effect minute t."""
        if 0 <= t < self.n:
            return self.dL[2, :, t]
        return np.zeros(2)

    def summary(self):
        return {"counts": dict(self.n_ct), "candidates_by_code": dict(self.offered_codes),
                "surface": None if self.surface is None else getattr(self.surface, "workbook_sha256", None),
                "profiles_sha256": HP.file_sha(self.data_path) if hasattr(self, "data_path") else None,
                "import_gain": list(self.gi), "gap_min": self.gap, "method": self.method}

    def write(self, path):
        with open(path, "w", encoding="utf-8") as f:
            for r in self.rows:
                f.write(json.dumps(r, default=float) + "\n")
