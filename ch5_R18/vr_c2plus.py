"""vr_c2plus.py - C2+ : the conference ladder (vr_c2.py, unchanged) applied
ADDITIVELY on top of the battery schedule (release R9; author decision
4 Oct 2026).

Why: under a TOU background the faithful ladder (C2) REPLACES each battery's
scheduled command with s x gain x rating. Gate 3b showed that at 7 MVA PV x1
it cancelled 17,817 kWh of scheduled discharge during daytime undervoltage
and overrode 12,779 kWh of night charging. Comparing C3 only with C2 would
confound two differences (replace versus add; C3's knowledge-based
allocation). C2+ removes the first, so C3 against C2+ isolates the second.

The ONE change: in an event state the battery target becomes
    clip(P_TOU + d * s * gain * rating, -rating, +rating)
instead of d * s * gain * rating. Front end, gains, EV, DR, HVAC rules,
ramps and conditioning are inherited unchanged from C2Controller. C2+
borrows nothing from C3 (no schedule suspension, no cost order, no matrix).
P_TOU is bat.cmd_kw at the moment of the call: the adapter runs tou_step for
every battery before the controller, and C2 calls _background only in
NORMAL, so in an event state bat.cmd_kw still holds this minute's TOU command.
"""
from __future__ import annotations

import numpy as np

from vr_c2 import C2Controller


class C2PlusController(C2Controller):
    """Conference ladder, additive on the schedule (comparator C2+)."""

    def _apply_bess(self, bat, target_kw):
        p_tou = float(bat.cmd_kw)
        total = float(np.clip(p_tou + float(target_kw), -bat.kw_rated, bat.kw_rated))
        super()._apply_bess(bat, total)
