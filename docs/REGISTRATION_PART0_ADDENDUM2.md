# Chapter 6 registration, Part 0: second addendum, on how gate 1a is computed

Study and author as in Part 0. Written on 23 November 2026, before gate 1a was scored, and deposited before
it is scored. It changes no pass mark and no threshold of Part 0. It fixes the points that the Part 0 text
leaves open, so that they cannot be chosen after the numbers are seen, and it adds a stricter reading that
is used for the design only. The code that applies it is ch6_gates_logs.py and ch6_kmap.py of release CH6-R1
(build CH6-R1.B1.dev1); the release's manifest SHA-256 is printed by ch6_guard.py and stated beside this
file on OSF. Gate 1b is not covered here; its method is fixed in a later text, before it is scored.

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
- From the simulator's text and the Chapter 5 code, not from data:
  - The matrix was measured on the plant without Layer 1, in a probe run of the early Chapter 5 release
    CH5-R3 (CH5R3_C0_pv1_src7_smoke_probe5, 5,390 probe samples; the matrix file does not state its dates,
    and it may lie inside the development fortnight). Each entry is a median; the range from the 5th to
    the 95th percentile of the probe values is up to 40 % of the median.
  - The logged voltage of a minute is the voltage after the simulator's volt-var iteration, which stops
    when no bus moves by more than 0.025 V or after 20 passes; reactive power carries over from minute to
    minute.
  - Volt-var gives full reactive support at or below 207 V, falls linearly to none at 220 V and stays at
    none up to 240 V. An inverter's reactive headroom is 30 % of the square root of (kVA squared minus kW
    squared), so it shrinks as its active power rises. A PV inverter gives none at or below 1 kW of output.
  - C4 holds its target plus 1 V, so 223 V here, above the range in which C1 receives reactive support.
    The gate may therefore fail.

## Gate 1a (reconstruction of the no-action voltage)

- Runs: the C4 run of the development fortnight at 222 V, CH5R17_C4_pv1_src7_w2 (or its unchanged copy of
  release R16), and the paired C1 run CH5R17P_C1_pv1_src7_w2. The metadata of each must say: complete, the
  stated controller, source 7 MVA, PV x1, EV seed 42.
- Matrix: K_probe_src7_pv1.json of release CH5-R18, in volts per kW of net injection (its values times 250 V).
- Minutes and buses: the 20,160 minutes of the development fortnight; the nine monitored buses.
- No-action reference: the C1 run is the no-action plant. A lever's departure from no action in a minute is
  its net injection in the C4 run minus its net injection in the C1 run in that minute. All eleven levers
  of the matrix are used, each from the two results files:
  - the seven batteries: bess_name_kw, discharge positive (the command of the minute; the matrix was
    measured per kW of the storage element's solved power);
  - the EV charger: minus ev_actual_kw;
  - the responsive loads as one group: resp_dr_kw, the power shed;
  - the two building twins: minus sbrc_bldg_kw and minus ent1_bldg_kw. The matrix names these levers after
    HVAC, but they were measured on the building's whole load, which is what the simulator writes into the
    network, so the whole load is used. Any change of other building load with the HVAC mode is so inside
    the lever.
- Error, for each minute and bus: (voltage in the C4 run, minus the sum over levers of the matrix entry
  times the lever's departure) minus the voltage in the C1 run. Voltages are the results columns v_bus
  times 250 V.
- Statistics: for each bus, the median and the 95th percentile of the absolute error over the 20,160
  minutes, each taken as an observed value on the high side (no interpolation).
- Pass (Part 0): median at most 0.5 V and 95th percentile at most 1.5 V at every bus. This is the
  registered verdict.
- Not scored (not a failed gate): a results or metadata file is missing or its metadata differs from the
  above; a file lacks a minute of the fortnight, repeats one, lacks a column used, or holds a value that is
  not a finite number in a column used; the two runs differ in uncontrolled EV demand, in responsive load
  before shedding or in available PV; resp_dr_kw is negative somewhere; the simulator's volt-var
  breakpoints are not 207, 220 and 240 V.

## A stricter reading, used for the design

In a minute in which the two runs' levers are equal the error is zero whatever the matrix, so the
registered marks could be met without the model having been tested. Therefore:

- A minute is active at a bus when the absolute predicted difference at that bus (matrix times lever
  departures) is at least 0.25 V.
- The same two marks are applied at each bus to its active minutes. A bus with fewer than 100 active
  minutes has no reading.
- The planner uses the matrix as measured only if the registered verdict is a pass and the marks are also
  met on active minutes at every bus. Otherwise the response below is applied.
- The registered verdict is reported as Part 0 defines it, whatever the stricter reading says.

## Response if the marks are missed

Part 0: "Regime-specific matrices are fitted on D; if still missed, the gate is failed and claims about the
network rows are narrowed." The fit is fixed here so that it is not designed after the result. It is
applied once, when the registered marks or the marks on active minutes are missed.

- Regime of a bus in a minute, by its voltage in the C1 run: at or below 207 V; above 207 V and below
  220 V; 220 V or above. These are breakpoints of the simulator's volt-var curve.
- For each bus and regime, one gain: the least-squares slope through the origin of the observed difference
  (C4 voltage minus C1 voltage) on the predicted difference, over the active minutes of that bus in that
  regime. A bus and regime with fewer than 100 such minutes keeps the gain 1. A fitted gain is used as
  fitted.
- The error is computed again with each predicted difference multiplied by the gain of its bus and regime,
  and the same marks are applied to all minutes and to active minutes.
- Registered verdict after the response: "mark met with the regime gains" if the Part 0 marks are met on
  all minutes, otherwise failed. For the design, the planner uses the gains only if the marks are met on
  all minutes and on active minutes; if not, claims about the network rows are narrowed and the planner's
  voltage reference is reconsidered before gate 1b is fixed.
- Limits, stated before scoring. The gains are scored on the minutes they were fitted on, so this is an
  in-sample check. A gain that depends on the C1 voltage alone cannot represent reactive support that is
  lost according to where C4 takes the voltage. The other targets below are the only check of the gains on
  runs they were not fitted on, and they are still runs of the same fortnight.

## Limits of the gate, stated before scoring

- It tests the linear model for the departure between two real runs. It does not test a forecast of the
  no-action voltage; that is gate 1b.
- Inverter reactive power and PV curtailed by Layer 1 are not levers of the matrix; their effect is part
  of the error.
- The simulator sets the logged command of a battery to zero in a minute in which it stops the battery at
  a rail; such minutes are counted for both runs and reported.
- The C4 run was made by release CH5-R17 and the C1 run by release CH5-R17P. The pairing checks above are
  what the gate relies on.

## Reported beside the gate, with no pass mark

- Mean signed error and largest absolute error at each bus; the number of active minutes at each bus; the
  mean absolute difference of each lever between the runs.
- The error by regime and by size of the predicted difference (under 0.25 V, 0.25 to 2 V, 2 V or more).
- Mean total inverter reactive power of each run, by regime of the lowest C1 bus voltage.
- Minutes with PV curtailed by Layer 1 in each run; the largest difference between the runs in building
  load other than HVAC and in outdoor temperature; the rail-clamp minutes of each run.
- The gains, whether or not the response is applied.
- The same errors for the C4 runs of the development fortnight at 218, 220 and 224 V against the same C1
  run, on all minutes and on active minutes, with the matrix as measured and with the gains fitted at 222 V.
- If a run of the same plant without Layer 1 is in the results folder (CH5R17P_C0_pv1_src7_w2, or
  CH5R11_C0_pv1_src7_w2 of the earlier release CH5-R11, used only if it passes the same metadata and
  pairing checks): the same error with that run as the reference, over all minutes and over the active
  minutes in which every monitored bus of the C4 run lies between 220 and 240 V, where neither run has
  reactive support (no reading if there are fewer than 100 such minutes).

## Scoring and record

The gate is scored with `python ch6_gates.py 1a --part0-deposited --addendum2-deposited`. The second flag is
the author's statement that this addendum is on OSF. Each scoring is appended to CH6R1_gates.json in the
results folder with the registered verdict, the design reading, the statistics per bus, the gains, the
SHA-256 of every results file used, of the matrix file and of this addendum, and the build that scored it.
