"""The planner's no-action voltage: its reconstruction from measurements and its forecast (fourth addendum
to registration Part 0; gate 1b).

No-action voltage: the voltage the plant would have with Layer 1 on and the batteries on their TOU schedule,
no EV curtailed, no load shed and the buildings on their baseline, that is the voltage of the C1 run. Under
any other controller it is not measured. It is reconstructed each minute by inverting model M1
(ch6_vmodel.py, unchanged):

    v_obs = v0 + K du + s (Q_obs - Q0(v0)),   Q_obs = sum_j H_j f(v_obs),   Q0(v0) = sum_j H0_j f(v0)

with du the levers' departure from no action, H and H0 the inverter headroom with the controlled and the
no-action battery powers. With every s >= 0 and f non-increasing, v0 = A + s Q0 with A = v_obs - K du - s Q_obs,
and Q0 is the unique root of Q0 - sum_j H0_j f(A + s Q0), found by bisection.

Forecast (same-day-type persistence anchored on the last 15 minutes), issued at minute t for target minute k >= t:

    ref(k | t) = k - 1440 n, the smallest n >= 1 with k - 1440 n <= t - 1, k - 1440 n >= first minute of
                 history, and the same day type as k (weekday or weekend). If no such minute exists, the same
                 without the day-type condition. If none exists then, there is no forecast for k.
    offset(t)  = mean over j = t-15 .. t-1 of (v0[j] - v0[ref(j | t)]), per bus.
    v0_hat(k | t) = v0[ref(k | t)] + offset(t).

The plan's steps from t are 96 of 15 minutes then 12 of 2 hours (ch6_planner.horizon). The value a step
carries is the mean of its minute forecasts for a 15-minute step, and the minimum (lower rows) or maximum
(upper rows) over a 2-hour step. Minute 0 is 1 January 2023 00:00, a Sunday; the simulator has no holiday
calendar, so 2 and 26 January are ordinary weekdays here as in the plant.

Nothing here imports or runs the simulator.
"""
import numpy as np

import ch6_vmodel as M

DAY = 1440
ANCHOR_MIN = 15
STEP15, N15, STEP_TAIL, N_TAIL = 15, 96, 120, 12
HORIZON_MIN = STEP15 * N15 + STEP_TAIL * N_TAIL          # 2,880 minutes = 48 hours
FIRST_WEEKDAY = 6                                        # minute 0 is a Sunday (Monday = 0)


def weekend(minute):
    """True where the minute falls on a Saturday or a Sunday."""
    day = np.asarray(minute, np.int64) // DAY
    return (FIRST_WEEKDAY + day) % 7 >= 5


def reconstruct(v_obs, pred_k, H, H0, units, s, curve):
    """No-action voltage (N, B) from observed voltage v_obs (N, B), K du (N, B), headroom H (controlled) and H0
    (no action), each (N, U). The inverse of ch6_vmodel.predict: predict(reconstruct(v), K du, H, H0) = v."""
    v_obs, pred_k, H, H0, s = (np.asarray(x, float) for x in (v_obs, pred_k, H, H0, s))
    idx = [u["bus_index"] for u in units]
    if (s[idx] < 0.0).any() or not np.isfinite(s).all():
        raise ValueError("a reactive coefficient at an inverter bus is negative or not a number")
    if (H < 0.0).any() or (H0 < 0.0).any() or not (np.isfinite(H).all() and np.isfinite(H0).all()
                                                    and np.isfinite(v_obs).all() and np.isfinite(pred_k).all()):
        raise ValueError("headroom, voltage or matrix change is negative where it may not be, or not a number")
    q_obs = M.unit_q(v_obs, H, units, curve).sum(axis=1)
    A = v_obs - pred_k - s[None, :] * q_obs[:, None]
    tot = H0.sum(axis=1)
    lo, hi = -tot, tot.copy()
    for _ in range(M.BISECTIONS):
        mid = 0.5 * (lo + hi)
        v0 = A[:, idx] + s[idx][None, :] * mid[:, None]
        up = mid - (H0 * M.vv_fraction(v0, curve)).sum(axis=1) > 0.0
        hi = np.where(up, mid, hi)
        lo = np.where(up, lo, mid)
    q0 = 0.5 * (lo + hi)
    return A + s[None, :] * q0[:, None]


def ref_minutes(k, t, first):
    """ref(k | t) for an array of minutes k (targets, or anchor minutes before t) and one issue minute t; -1 where
    there is none. A reference is always at least one day before k and at or before t - 1."""
    k = np.asarray(k, np.int64)
    n0 = np.maximum(1, -((t - 1 - k) // DAY))            # smallest n >= 1 with k - 1440 n <= t - 1
    out = np.full(k.shape, -1, np.int64)
    wk = weekend(k)
    for same in (True, False):
        n = n0.copy()
        found = np.full(k.shape, -1, np.int64)
        while True:
            m = k - DAY * n
            alive = (found < 0) & (m >= first)
            if not alive.any():
                break
            hit = alive & ((weekend(m) == wk) | (not same))
            found = np.where(hit, m, found)
            n = n + 1
        out = np.where(out < 0, found, out)
    return out


def steps_of(lead_min):
    """Plan step of each lead (minutes after the issue): index, and whether it is a 2-hour tail step."""
    lead_min = np.asarray(lead_min, np.int64)
    if (lead_min < 0).any() or (lead_min >= HORIZON_MIN).any():
        raise ValueError("a lead lies outside the 48-hour horizon")
    first = STEP15 * N15
    step = np.where(lead_min < first, lead_min // STEP15, N15 + (lead_min - first) // STEP_TAIL)
    return step, lead_min >= first


def forecast(v0, minute0, t, last, tau_h=None):
    """Forecast issued at minute t from the no-action history v0 (N, B) whose first row is minute minute0, for
    every target minute t .. min(t + 2880, last + 1) - 1. Only rows of minutes <= t - 1 are read.
    tau_h (dev13 build dev14; default None): the anchor offset is weighted by exp(-lead / tau_h), lead in hours from t
    to the target (0 drops the offset); None adds it undiminished to every lead, as before.
    Returns dict with 'k' (targets with a forecast), 'minute' (N_k, B) minute values, 'lo' and 'hi' (N_k, B)
    the values of the plan step that holds each target, and 'offset' (B,). None if no anchor can be formed."""
    v0 = np.asarray(v0, float)
    if t - ANCHOR_MIN < minute0 or t - 1 > minute0 + len(v0) - 1:
        return None
    hist = v0[:t - minute0]                               # minutes minute0 .. t-1: nothing after t-1 is visible
    j = np.arange(t - ANCHOR_MIN, t)
    rj = ref_minutes(j, t, minute0)
    if (rj < 0).any():
        return None
    offset = (hist[j - minute0] - hist[rj - minute0]).mean(axis=0)
    k = np.arange(t, min(t + HORIZON_MIN, last + 1))
    rk = ref_minutes(k, t, minute0)
    ok = rk >= 0
    k, rk = k[ok], rk[ok]
    if tau_h is None:
        val = hist[rk - minute0] + offset[None, :]
    else:
        lead = (k - t) / 60.0
        fac = np.zeros_like(lead) if float(tau_h) <= 0.0 else np.exp(-lead / float(tau_h))
        val = hist[rk - minute0] + offset[None, :] * fac[:, None]
    step, tail = steps_of(k - t)
    lo, hi = np.empty_like(val), np.empty_like(val)
    for st in np.unique(step):
        m = step == st
        if tail[m][0]:
            lo[m], hi[m] = val[m].min(axis=0), val[m].max(axis=0)
        else:
            lo[m] = hi[m] = val[m].mean(axis=0)
    return {"k": k, "minute": val, "lo": lo, "hi": hi, "offset": offset}


def issue_minutes(start, end):
    """Issue minutes of the calibration: every 15 minutes from midnight, from the first one whose anchor
    minutes all have a reference (start + 1 day + 15 minutes) to the last minute of the window."""
    first = start + DAY + ANCHOR_MIN
    first = first + (-first) % STEP15
    return np.arange(first, end, STEP15)
