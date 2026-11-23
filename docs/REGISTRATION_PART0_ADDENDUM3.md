# Chapter 6 registration, Part 0: third addendum, a voltage model with the reactive response of Layer 1, and its check (gate 1c)

Study and author as in Part 0. Written on 24 November 2026, after gate 1a was scored and before the check
defined here was computed. It is deposited before that check is computed. The code that applies it is
ch6_vmodel.py and ch6_gates_vmodel.py of release CH6-R1 (build CH6-R1.B1.dev2); the model's coefficients are
in ch6_vmodel_R1.json of the same build. The release's manifest SHA-256 is printed by ch6_guard.py and stated
beside this file on OSF.

## Status of this text

- This is a change to the plan of Part 0, made after a result was seen. Part 0 foresaw one voltage model, the
  measured matrix, and one response if it missed its marks, gains by regime. Gate 1a was scored on
  24 November 2026. It is read as failed with the matrix as measured, and the gains are not relied on
  (erratum to the second addendum). That result stands and is reported whatever happens here.
- This text fixes a second model, M1, and a check of it, gate 1c, on runs that were not used to build it.
  A pass of gate 1c does not undo gate 1a. The thesis and the paper report both.
- No pass mark and no threshold of Part 0 is changed. Gate 1c uses the marks that Part 0 set for gate 1a.
- Gate 1b is not covered here. Its method is fixed in a later text, before it is scored.

## What was known when this was written

- Everything listed in the second addendum, the result of gate 1a, and the erratum to the second addendum,
  including the exploratory finding that the error of gate 1a follows the change in total inverter reactive
  power between the two runs.
- The volt-var curve in force in every run, read from the registered scenario configuration
  vr_config_week.py (SHA-256 b5f385161f538daa...): full injection at or below 220 V, none from 228 V to
  240 V, full absorption from 250 V.
- The fitting set had been seen in full: the C1 run CH5R17P_C1_pv1_src7_w2 and the four C4 runs of the
  development fortnight at 218, 220, 222 and 224 V. Model M1 was built and fitted on them, and its error on
  them was computed, in sample and with the scored run left out of the fit:

  | C4 run | Active minutes per bus | Matrix alone, active minutes (median, 95th pct) | M1, active minutes, in sample | M1, active minutes, run left out | M1, all minutes, run left out |
  |---|---|---|---|---|---|
  | 218 V | 573 to 592 | 0.980, 2.827 V | 0.123, 0.826 V | 0.123, 0.826 V | 0.000, 0.000 V |
  | 220 V | 3,583 to 3,845 | 0.768, 4.664 V | 0.052, 0.497 V | 0.052, 0.496 V | 0.000, 0.128 V |
  | 222 V | 9,858 to 9,935 | 1.470, 5.374 V | 0.065, 0.577 V | 0.062, 0.591 V | 0.005, 0.290 V |
  | 224 V | 15,811 to 15,920 | 2.555, 7.062 V | 0.082, 0.417 V | 0.118, 0.401 V | 0.087, 0.380 V |

  Each pair is the median and the 95th percentile of the absolute error at the worst bus. On the fitting
  set the marks are therefore met at every target.
- A weakness found on the fitting set. At a bus and minute in which the C1 voltage is at or below 220 V
  (the inverters at full injection; 2.5 % of minutes), M1 predicts a lower voltage than was observed: mean
  error -0.5 to -0.7 V, median absolute error 0.5 to 0.7 V, 95th percentile 1.0 to 1.2 V over the four
  runs. Between 220 and 228 V the median is 0.05 to 0.11 V and the 95th percentile 0.34 to 0.42 V. The
  model was not changed to remove this.
- Forms of the reactive term that were tried on the fitting set and not adopted: one ratio per bus applied
  to the matrix's battery columns (left-out 95th percentile on active minutes up to 0.90 V); one ratio for
  all buses (up to 1.11 V); a separate coefficient for each bus and inverter bus, 54 values (up to 0.84 V,
  with coefficients that differ by a factor of three between neighbouring buses). The form below, nine
  values, was up to 0.83 V. No form was tried on any other run.
- The four C4R runs of the development fortnight (CH6R1_C4R_pv1_src7_D_uv218, uv220, uv222, uv224, made by
  release CH6-R1.A1 on 16 November 2026, schedule setting 3). They are open runs. Their KPIs were computed
  for the selection of the C4R level on 16 November, and their traces, voltages included, were plotted for
  the data check of 23 November. On 24 November their uncontrolled inputs (EV demand, responsive load
  before shedding, available PV) were compared with those of the C1 run and found identical, their column
  names were listed, and their metadata were read. No voltage or reactive power of a C4R run had been
  compared with the C1 run, no model had been applied to a C4R run, and no error of any model on a C4R run
  had been computed.

## Model M1

For a run to be predicted and a reference run with the same uncontrolled inputs, at each minute and
monitored bus b:

    predicted voltage[b] = reference voltage[b] + (K x lever departures)[b] + s[b] x (Q - Q_ref)

- K is the measured matrix K_probe_src7_pv1.json of release CH5-R18, in volts per kW, used as measured.
  The lever departures are those of the second addendum: the eleven levers' net injections in the run minus
  those in the reference run.
- Q is the total reactive power of the inverters that the model predicts for the run, and Q_ref the total
  that the same rule gives for the reference run at its own voltages and powers. For each minute,

      Q = sum over inverter units j of  H_j x f(predicted voltage at the bus of j),

  which is solved together with the first equation. Because every s[b] is positive and f does not rise with
  voltage, the solution is unique; it is found by bisection (60 halvings).
- f is the curve in force: 1 at or below 220 V, falling linearly to 0 at 228 V, 0 to 240 V, falling
  linearly to -1 at 250 V. The four voltages are read from vr_config_week.py, not from the engine's defaults.
- Inverter units, ratings and rules are read from the text of g2b_engine.py: the seven batteries, each at
  its bus, with headroom H = 0.30 x sqrt((1.20 x rated kW)^2 - (commanded kW)^2); and the PV systems, grouped
  by bus (17, 12 and 11), with the same rule per system. The results file gives PV output per bus and not
  per system, so the systems of a bus are taken to run at one common share of their ratings, and a system
  counts only while its own output is above 1 kW, as in the engine.
- s[b], volts per kvar of total inverter reactive power, one value per bus, fitted as below:
  bus 2 0.02945, bus 4 0.02964, bus 10 0.02974, bus 11 0.02955, bus 12 0.02954, bus 13 0.02965,
  bus 14 0.02954, bus 16 0.02986, bus 17 0.03511.
- The model needs from the run to be predicted only its levers and its battery powers. It does not use the
  run's voltages or its reactive power.

## How s was fitted

- Fitting set: the C1 run and the four C4 runs named above, all 20,160 minutes of each, 80,640 minutes.
- For each C4 run: the voltage change that the matrix leaves unexplained (C4 voltage minus C1 voltage minus
  K times the lever departures), and the change in total inverter reactive power, taken as the model's
  rule applied to each run at its own logged voltages and powers.
- For each bus, s is the least-squares slope through the origin of the first on the second, pooled over
  the four runs. Fitted on single runs the values are 0.027 to 0.030 V per kvar (bus 17: 0.034 to 0.035).
- The values are frozen in ch6_vmodel_R1.json with the SHA-256 of the five results files, of the matrix,
  of the engine and of the configuration. The gate refits them on the author's PC and is not scored unless
  the refit equals the frozen values (to one part in a million) and every hash is the same.

## Gate 1c

- Runs: the four C4R runs of the development fortnight named above, each against the C1 run
  CH5R17P_C1_pv1_src7_w2. Each must be complete with healthy twins by its metadata, at 7 MVA, PV x1, EV seed
  42, and recorded as arm C4R, window D, its target, schedule installed, one schedule setting for all four.
- Minutes and buses: the 20,160 minutes of the development fortnight; the nine monitored buses.
- Prediction: model M1 with the frozen s, the C1 run as reference.
- Error, for each minute and bus: predicted voltage minus the voltage in the C4R run's results file
  (v_bus times 250 V).
- Statistics, for each run and bus: the median and the 95th percentile of the absolute error, each an
  observed value on the high side, over (i) all minutes and (ii) the active minutes of that bus, those in
  which the absolute matrix change at the bus (K times the lever departures) is at least 0.25 V.
- Marks (those of Part 0 for gate 1a): median at most 0.5 V and 95th percentile at most 1.5 V, at every bus,
  on all minutes and on active minutes. A bus with fewer than 100 active minutes does not meet the marks on
  active minutes.
- Verdict: PASS if all four runs meet the marks. Otherwise FAIL, with the targets that miss.
- Not scored (not a failed gate): a results or metadata file is missing or its metadata differ from the
  above; a file lacks a minute of the fortnight, repeats one, lacks a column used, or holds a value that is
  not a finite number in a column used; a run differs from the C1 run in uncontrolled EV demand, in
  responsive load before shedding or in available PV; resp_dr_kw is negative somewhere; the curve cannot be
  read from the configuration as four rising voltages each set once; the configuration sets the inverter
  constants; the refit differs from the frozen model; or, for the C1 run or a C4 run of the fitting set,
  the model's reactive power at the run's own voltages differs from the logged total (inv_q_kvar) by more
  than 1 kvar in the median or 6 kvar at the 95th percentile (on the fitting set these are 0.13 to 0.14 kvar
  and 2.3 to 2.6 kvar). This last condition is the check that the curve, the ratings and the headroom rule
  read here are those the simulator applied.

## What follows from the verdict (fixed before scoring)

- PASS: the planner's network rows use M1. How M1 enters those rows is fixed in Part 1b. Statements about
  the network rows say that the model was revised after gate 1a and checked on four runs of one fortnight.
- FAIL: the gate stays failed. M1 is not refitted on the C4R runs to turn the result. The planner still
  uses M1, because the matrix alone is known to be worse (gate 1a). The thesis and the paper then report
  the model's error by target and bus, and make no claim that a plan keeps the voltage limit by its model;
  claims about voltage rest on the voltages of the plant in the runs.
- In both cases the method of gate 1b states how the error of M1 enters the back-offs, and any later
  change to the model is labelled as made after this check. No pair of runs of the development fortnight
  remains unseen for a further blind check.

## Limits, stated before scoring

- The check is on the same fortnight, the same reference run and the same plant condition (7 MVA, PV x1)
  as the fit. It says nothing about other windows or conditions.
- The C4R runs differ from the C4 runs in the battery schedule; the corrector is the same. The check
  therefore tests the model under other battery powers and their timing, and less under other uses of the
  EV charger, the responsive loads and the buildings.
- In the fit, an error of the matrix that is proportional to its own prediction cannot be told from s,
  because the reactive change follows the matrix change while the inverters regulate.
- One coefficient per bus on the total reactive power cannot represent a shift of reactive power from one
  inverter bus to another.
- PV curtailed by Layer 1 (volt-watt, from 246 V) is not in the model; the C1 run and the C4 runs have no
  such minute. The simulator stops its reactive iteration when no bus moves by more than 0.025 V, or after
  20 passes, and reactive power carries from minute to minute; the model takes the settled value.
- The known weakness at or below 220 V, stated above, lies where an undervoltage limit acts.

## Reported beside the gate, with no pass mark

- For each run and bus: the same statistics for the matrix alone, and for the matrix with s times the
  logged change in reactive power (which uses the run's own reactive power and is therefore no prediction).
- For each run: the error on active minutes by the C1 voltage of the bus (at or below 220 V; between 220
  and 228 V; 228 V or above), with its mean; the 95th percentile and the 5th percentile of the signed error
  at the worst bus; the predicted against the logged total reactive power; the model's reactive power at
  the run's own voltages against the logged total; the share of minutes with every inverter bus at or below
  220 V; the minutes with PV curtailed by Layer 1.

## Scoring and record

The gate is scored with `python ch6_gates.py 1c --part0-deposited --addendum3-deposited`. The second flag is
the author's statement that this addendum is on OSF. Each scoring is appended to CH6R1_gates.json in the
results folder with the verdict, the statistics per run and bus, the frozen model, the SHA-256 of every
results file used, of the model file and of this addendum, and the build that scored it.
