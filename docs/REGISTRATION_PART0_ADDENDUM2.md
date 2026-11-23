# Chapter 6 registration, Part 0: second addendum, on how gate 1a is computed

Study and author as in Part 0. Written on 23 November 2026, before gate 1a was scored, and deposited before
it is scored. It changes no pass mark and no threshold of Part 0. It fixes the points that the Part 0 text
leaves open, so that they cannot be chosen after the numbers are seen. The code that applies them is
ch6_gates_logs.py and ch6_kmap.py of release CH6-R1 (build CH6-R1.B1.dev1); the release's manifest SHA-256
is printed by ch6_guard.py and stated beside this file on OSF. Gate 1b is not covered here; its method is
fixed in a later text, before it is scored.

## What was known when this was written

- Every Chapter 5 result, and the open results of phase 1 of Chapter 6 (gates 2, 4, 7a and 8; the C4R runs of
  the tuning week and of the development fortnight). The sealed runs of phase 1 had not been opened.
- The results files of the C4 runs of the development fortnight had been read for the checks above and for
  data-health plots, and gate 2 had compared the uncontrolled EV demand of the C1 run with that of two C4
  runs. No reconstruction of a no-action voltage and no comparison of the voltages of a C4 run and the C1
  run had been computed for Chapter 6.
- From Chapter 5: the matrix predicts the voltage change inside one minute, between the solve before and
  the solve after the controller's commands, with a pooled mean absolute error of 0.031 V at 7 MVA (in the
  runs plotted on 23 November the 95th percentile of that error was 0.10 to 0.51 V); and C4's own estimate
  of the uncontrolled voltage lay a median 5.1 V above the voltage of the plant without any control.
- From the simulator's text: the matrix was measured on the plant without Layer 1; the logged voltage of a
  minute is the voltage after the inverters' volt-var action has settled; that action gives full reactive
  support at or below 207 V, falls linearly to none at 220 V and stays at none up to 240 V; an inverter's
  reactive headroom shrinks as its active power rises. The gate may therefore fail, because C4 lifts the
  voltage out of the range in which C1 receives reactive support.

## Gate 1a (reconstruction of the no-action voltage)

- Runs: the C4 run of the development fortnight at 222 V, CH5R17_C4_pv1_src7_w2 (or its unchanged copy of
  release R16), and the paired C1 run CH5R17P_C1_pv1_src7_w2. Both at 7 MVA, PV x1, EV seed 42.
- Matrix: K_probe_src7_pv1.json of release CH5-R18, in volts per kW of net injection (its values times 250 V).
- Minutes and buses: the 20,160 minutes of the development fortnight; the nine monitored buses.
- No-action reference: the C1 run is the no-action plant. A lever's departure from no action in a minute is
  its net injection in the C4 run minus its net injection in the C1 run in that minute. All eleven levers
  of the matrix are used, each from the results files: the seven batteries (bess_name_kw, discharge
  positive), the EV charger (minus ev_actual_kw), the responsive loads as one group (resp_dr_kw, the power
  shed) and the HVAC plant of each building (minus sbrc_hvac_kw, minus ent1_hvac_kw).
- Error, for each minute and bus: (voltage in the C4 run, minus the sum over levers of the matrix entry
  times the lever's departure) minus the voltage in the C1 run. Voltages are the results columns v_bus
  times 250 V.
- Statistics: for each bus, the median and the 95th percentile of the absolute error over the 20,160
  minutes, each taken as an observed value on the high side (no interpolation).
- Pass (Part 0): median at most 0.5 V and 95th percentile at most 1.5 V at every bus.
- Not scored (not a failed gate): a file lacks a minute of the fortnight, repeats one, or holds a value
  that is not a finite number in a column used; the two runs differ in uncontrolled EV demand or in
  responsive load before shedding; resp_dr_kw is negative somewhere; the simulator's volt-var breakpoints
  are not 207 V and 220 V.
- Limit, stated before scoring: this tests the linear model for the departure between two real runs. It
  does not test a forecast of the no-action voltage; that is gate 1b.

## Response if the mark is missed

Part 0: "Regime-specific matrices are fitted on D; if still missed, the gate is failed and claims about the
network rows are narrowed." The fit is fixed here so that it is not designed after the result. It is
applied once.

- Regime of a bus in a minute, by its voltage in the C1 run: at or below 207 V; above 207 V and below
  220 V; 220 V or above. These are the breakpoints of the simulator's volt-var curve.
- For each bus and regime, one gain: the least-squares slope through the origin of the observed difference
  (C4 voltage minus C1 voltage) on the predicted difference (matrix times lever departures), over the
  minutes of that regime in which the absolute predicted difference is at least 0.25 V. A bus and regime
  with fewer than 100 such minutes keeps the gain 1. A fitted gain is used as fitted.
- The error is computed again with each predicted difference multiplied by the gain of its bus and regime,
  and the same pass marks are applied. If they are met, the gate is recorded as "mark met with the regime
  gains" and the planner uses the gains; if not, the gate is recorded as failed.

## Reported beside the gate, with no pass mark

- Mean and largest absolute error at each bus; the mean absolute difference of each lever between the runs.
- The error by regime and by size of the predicted difference (under 0.25 V, 0.25 to 2 V, 2 V or more).
- Mean total inverter reactive power of each run, by regime of the lowest C1 bus voltage.
- Minutes with PV curtailed by Layer 1 in each run (the matrix has no PV lever at PV x1), and the largest
  difference between the runs in building load other than HVAC.
- The gains, whether or not the response is applied.
- The same error for the C4 runs of the development fortnight at 218, 220 and 224 V against the same C1
  run, with the matrix as measured and with the gains fitted at 222 V.
- If the run CH5R17P_C0_pv1_src7_w2 (the same plant without Layer 1) is in the results folder: the same
  error with that run as the reference, over all minutes and over the minutes in which every monitored bus
  of the C4 run lies between 220 and 240 V, where neither run has reactive support.
