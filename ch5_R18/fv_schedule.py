"""fv_schedule.py - Block FV (R17): registered schedules of HVAC events for
the prospective closed-loop validation of the Chapter 4 flexibility surface
F_b (FV_REGISTRATION.md).

A run of kind C1P is C1 (TOU batteries, Layer 1 inverter control, no
supervisory action) plus the events of one schedule file, released with the
code and hash-checked by ch5_guard like every code file:

  fv_schedule_<ID>.json
  {"id": "<ID>", "period": "jan" | "feb" | "jun", "weeks": 2,
   "events": [{"event": "<ID>-01", "building": "SBRC" | "Ent1", "mode": 5,
               "start_minute": 33720, "duration_min": 60,
               "start": "Mon 23 Jan 2023 10:00"}, ...]}

start_minute is the first engine row (minute 0 = Sun 1 Jan 2023 00:00) in
which the event mode applies to the building twin. The engine applies a mode
returned by the controller at minute t from minute t + 1, so the controller
returns the event mode from start_minute - 1 to start_minute + duration - 2
(modes_for_row is asked about row t + 1). Outside every event each building
is in its Chapter 3 baseline mode (SBRC 3, Enterprise 1 1).

Validation (load): known building and mode (SBRC 1, 2, 4, 5, 6; Enterprise 1
0, 2, the modes F_b characterises), whole numbers for mode, start and
duration (positive), no two events of one building overlapping, every event
inside the logged window of the declared period and weeks with at least
PRE_MIN = 60 logged minutes before its start (the scoring reads the 30
minutes before the decision minute and the 60 minutes before the start),
the id equal to the file name, unique event names.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

SBRC_BASE, ENT1_BASE = 3, 1
PRE_MIN = 60
EVENT_MODES = {"SBRC": (1, 2, 4, 5, 6), "Ent1": (0, 2)}


@dataclass(frozen=True)
class Event:
    event: str
    building: str
    mode: int
    start_minute: int
    duration_min: int
    start: str = ""

    @property
    def end_minute(self) -> int:              # first row after the event
        return self.start_minute + self.duration_min


class FvSchedule:
    def __init__(self, sid: str, period: str, weeks: int, events: List[Event], path: str = ""):
        self.id, self.period, self.weeks, self.events, self.path = sid, period, int(weeks), events, path
        self._by = {b: sorted([e for e in events if e.building == b], key=lambda e: e.start_minute)
                    for b in EVENT_MODES}

    @classmethod
    def load(cls, path, log_from_min: Optional[int] = None, stop_min: Optional[int] = None) -> "FvSchedule":
        path = Path(path)
        d = json.loads(path.read_text(encoding="utf-8"))
        sid = str(d["id"])
        if path.name != f"fv_schedule_{sid}.json":
            raise ValueError(f"{path.name}: id {sid!r} does not match the file name")
        evs = []
        for x in d["events"]:
            for k in ("mode", "start_minute", "duration_min"):
                v = x[k]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v):
                    raise ValueError(f"{x.get('event')}: {k} must be a whole number, got {v!r}")
            e = Event(str(x["event"]), str(x["building"]), int(x["mode"]), int(x["start_minute"]),
                      int(x["duration_min"]), str(x.get("start", "")))
            if e.building not in EVENT_MODES:
                raise ValueError(f"{e.event}: unknown building {e.building!r}")
            if e.mode not in EVENT_MODES[e.building]:
                raise ValueError(f"{e.event}: {e.building} mode {e.mode} is not an F_b event mode "
                                 f"{EVENT_MODES[e.building]}")
            if e.duration_min <= 0:
                raise ValueError(f"{e.event}: duration must be a positive whole number of minutes")
            if log_from_min is not None and e.start_minute < log_from_min + PRE_MIN:
                raise ValueError(f"{e.event}: starts at minute {e.start_minute}; the logged window "
                                 f"({log_from_min}) must hold the {PRE_MIN} minutes before it")
            if stop_min is not None and e.end_minute > stop_min:
                raise ValueError(f"{e.event}: ends at minute {e.end_minute}, after the run ({stop_min})")
            evs.append(e)
        names = [e.event for e in evs]
        if len(set(names)) != len(names):
            raise ValueError("event names are not unique")
        s = cls(sid, d["period"], d["weeks"], evs, str(path))
        for b, lst in s._by.items():
            for a, nxt in zip(lst, lst[1:]):
                if nxt.start_minute < a.end_minute:
                    raise ValueError(f"{a.event} and {nxt.event} overlap ({b})")
        return s

    def event_at(self, building: str, row: int) -> Optional[Event]:
        for e in self._by[building]:
            if e.start_minute <= row < e.end_minute:
                return e
        return None

    def modes_for_row(self, row: int) -> Tuple[int, int, str]:
        """(SBRC mode, Ent1 mode, active event names) applying in engine row `row`."""
        es = self.event_at("SBRC", row)
        ee = self.event_at("Ent1", row)
        names = "/".join(e.event for e in (es, ee) if e is not None)
        return (es.mode if es else SBRC_BASE, ee.mode if ee else ENT1_BASE, names)

    def record(self) -> dict:
        return {"id": self.id, "period": self.period, "weeks": self.weeks, "file": Path(self.path).name,
                "n_events": len(self.events),
                "n_sbrc": len(self._by["SBRC"]), "n_ent1": len(self._by["Ent1"])}
