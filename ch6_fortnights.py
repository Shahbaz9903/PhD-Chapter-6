"""Logged windows of the Chapter 6 campaign (proposal v2, Section 4).

Minute 0 is Sun 1 Jan 2023 00:00. Every run starts at minute 0. A window is
[start_min, end_min). The planner switches on 1,440 minutes before the logged
window (at minute 0 for D).
"""
from datetime import date

EPOCH = date(2023, 1, 1)
#        label: (first day, days, role, used before)
_DEF = {
    "D":  (date(2023, 1, 2), 14, "development", "Chapter 5 development fortnight"),
    "W":  (date(2023, 1, 16), 7, "tuning", "never evaluated"),
    "U1": (date(2023, 1, 23), 14, "evaluation", "Chapter 5 summer test"),
    "U2": (date(2023, 2, 20), 14, "evaluation", "never"),
    "U3": (date(2023, 4, 17), 14, "evaluation", "never"),
    "U4": (date(2023, 6, 19), 14, "evaluation", "Chapter 5 winter test"),
    "U5": (date(2023, 8, 14), 14, "evaluation", "never"),
}
# gate windows (never analysed): smoke runs log 1 to 2 January; the switch-on gate stops one day after
# the planner switches on for U1, at the start of U1
_GATE = {"SMOKE": (0, 2880, 0), "G7B": (30240, 31680, 30240)}      # start, end, switch-on
EVALUATION = ("U1", "U2", "U3", "U4", "U5")
UNSEEN = ("U2", "U3", "U5")


def window(label):
    first, days, role, used = _DEF[label]
    assert first.weekday() == 0, "%s does not start on a Monday" % label
    start = (first - EPOCH).days * 1440
    end = start + days * 1440
    return {"label": label, "first_day": first.isoformat(), "days": days, "role": role,
            "used_before": used, "start_min": start, "end_min": end,
            "switch_on_min": max(0, start - 1440), "sim_days": end // 1440,
            "replans": (end - max(0, start - 1440)) // 15}


def gate_window(label):
    start, end, on = _GATE[label]
    return {"label": label, "role": "gate", "start_min": start, "end_min": end, "switch_on_min": on,
            "sim_days": end // 1440, "replans": (end - on) // 15}


ALL = {k: window(k) for k in _DEF}
ALL.update({k: gate_window(k) for k in _GATE})
