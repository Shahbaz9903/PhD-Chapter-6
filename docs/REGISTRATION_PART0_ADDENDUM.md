# Chapter 6 registration, Part 0: addendum on how gates 2 and 4 are computed

Study and author as in Part 0. Written on 15 November 2026 and deposited together with Part 0, before gate 1,
2 or 4 was scored. It changes no pass mark and no threshold of Part 0. It fixes the points that the Part 0
text leaves open, so that they cannot be chosen after the numbers are seen. The code that applies them is
ch6_gates_logs.py of release CH6-R1 (development build 6); the release's manifest SHA-256 is printed by
ch6_guard.py and stated beside this file on OSF.

## Gate 2 (common random numbers)
- Runs: the C1 run CH5R17P_C1_pv1_src7_w2, the C4 run at 222 V and the C4 run at 220 V, all of the
  development fortnight at 7 MVA, PV x1, EV seed 42.
- Minutes compared: the 20,160 minutes of the development fortnight (2 to 15 January 2023).
- A file that lacks one of these minutes, repeats one, or holds a value that is not a finite number is
  reported as "not scored"; it is not a failed gate.

## Gate 4 (battery model)
- Power: the logged one-minute battery command (results column bess_name_kw, discharge positive).
- State of charge: results column bess_name_soc, which the simulator logs after its update, so it is the
  state at the end of the same minute.
- Model: stored energy rises by 0.95 times the energy charged and falls by the energy discharged divided
  by 0.95. This is the planner's equation.
- Starts: every 15 minutes, with the whole 24 hours inside the fortnight. A start needs the state of charge
  at the end of the minute before it, so the first start is 15 minutes into the fortnight: 1,248 starts.
- Error: predicted minus logged state of charge at the 24-hour point, in per cent of the battery's rated
  energy capacity.
- 95th percentile: of the absolute error, taken as an observed value on the high side (no interpolation).
- Known limit, stated before scoring: the simulator integrates the same equation with the same efficiency,
  so the registered check can fail only through the state-of-charge rails or the logging order. When the
  simulator stops a battery at a rail it sets the logged command of that minute to zero, so that minute's
  energy is missing from the log. The number of such minutes is reported for each battery. If the gate
  fails and such minutes are present, this is recorded as the cause beside the failed gate; the pass mark
  is not changed.
- Reported beside the gate, with no pass mark: the same error when the power is first averaged over the
  planner's 15-minute steps. Charging and discharging inside one step cancel in the average but both lose
  energy in the plant, so this is the error the planner's model actually carries.

## Corridor half-width (output of gate 4, no pass mark)
- For each battery: the absolute value of the sum of (command minus scheduled command) over a 4-hour
  window, divided by 60, in kWh at the terminals, with no efficiency applied. The value is net over the
  window, because the corridor is a band on energy.
- Windows: every 4-hour window that lies inside the fortnight, one starting each minute.
- Runs: the C4 runs of the development fortnight at 218, 220, 222 and 224 V, pooled.
- 95th percentile: an observed value on the high side.
