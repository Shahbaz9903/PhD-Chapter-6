# Chapter 6 registration, Part 0: third addendum, a voltage model with the reactive response of Layer 1, and its check (gate 1c)

Study and author as in Part 0. Written on 24 November 2026, after gate 1a was scored and before the check
defined here was computed. It is deposited before that check is computed. The code that applies it is
ch6_vmodel.py and ch6_gates_vmodel.py of release CH6-R1 (build CH6-R1.B1.dev2); the model's coefficients and
the files the check is tied to are in ch6_vmodel_R1.json of the same build. The release's manifest SHA-256 is
printed by ch6_guard.py and stated beside this file on OSF.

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
- The volt-var curve in force, read from the registered scenario configuration vr_config_week.py (SHA-256
  b5f385161f538daa...): full injection at or below 220 V, none from 228 V to 240 V, full absorption from
  250 V. The network file Innovation Campus.dss (SHA-256 af6f39fb9d093305...) was read on 24 November: it
  defines lines, transformers, loads, PV systems, storage elements and monitors, and no capacitor, no
  regulator and no control object for inverters or storage. Its loads are of constant impedance at power
  factor 0.9, the EV charger of constant power at 0.98.
- The runs and their inputs. The C1 run was made by Chapter 5 release CH5-R17P, the four C4 runs by CH5-R17,
  and the four C4R runs by release CH6-R1.A1 with the Chapter 5 runner CH5-R18. The metadata of all nine
  record the same engine file, configuration file, network file and matrix file, with Layer 1 on.
- The fitting set had been seen in full: the C1 run CH5R17P_C1_pv1_src7_w2 and the four C4 runs of the
  development fortnight at 218, 220, 222 and 224 V. Model M1 was built and fitted on them, and its error on
  them was computed, in sample and with the scored run left out of the fit:

  | C4 run | Active minutes per bus | No model, active minutes | Matrix alone, active minutes | M1, active minutes, in sample | M1, active minutes, run left out | M1, all minutes, run left out |
  |---|---|---|---|---|---|---|
  | 218 V | 573 to 592 | 0.980, 7.966 V | 0.980, 2.827 V | 0.123, 0.826 V | 0.123, 0.826 V | 0.000, 0.000 V |
  | 220 V | 3,583 to 3,845 | 0.656, 5.321 V | 0.768, 4.664 V | 0.052, 0.497 V | 0.052, 0.496 V | 0.000, 0.128 V |
  | 222 V | 9,858 to 9,935 | 0.996, 4.617 V | 1.470, 5.374 V | 0.065, 0.577 V | 0.062, 0.591 V | 0.005, 0.290 V |
  | 224 V | 15,811 to 15,920 | 1.550, 4.614 V | 2.555, 7.062 V | 0.082, 0.417 V | 0.118, 0.401 V | 0.087, 0.380 V |

  Each pair is the median and the 95th percentile of the absolute error at the worst bus. "No model" takes
  the C1 voltage as the prediction. On the fitting set the marks are met at every target. The four runs
  share the reference run, the fortnight and the corrector, so "left out" means one target left out, and
  these figures are on the favourable side.
- The inverters' regulation hides part of the open-loop error. With the logged change in reactive power in
  place of the predicted one, the same matrix and coefficients give a 95th percentile on active minutes of
  1.254, 0.912, 1.117 and 0.964 V at the worst bus (218 to 224 V).
- The error grows with the size of the matrix change. For bus-minutes with a matrix change of 9 V or more
  the 95th percentile is 1.10 V (220 V run), 1.32 V (222 V) and 1.13 V (224 V), all buses pooled.
- A weakness found on the fitting set. At a bus and minute in which the C1 voltage is at or below 220 V
  (the inverters at full injection; 0.98 % of bus-minutes, in 511 of the 20,160 minutes), M1 predicts a
  lower voltage than was observed. Over the four runs, on active minutes with the run left out: mean error
  -0.5 to -0.7 V, median absolute error 0.5 to 0.7 V, 95th percentile 1.0 to 1.2 V. Above 220 V the
  median is 0.05 to 0.11 V and the 95th percentile 0.34 to 0.42 V. The model was not changed to remove this.
- The matrix and s are not identified separately by the fit. On active minutes the matrix change and the
  change in reactive power are correlated at -0.91 to -0.99 in the runs at 220, 222 and 224 V (-0.57 to
  -0.62 at 218 V). A fit with a gain on the matrix beside s gives a gain of 1.16 to 1.22 with s of 0.038 to
  0.040 V per kvar at eight buses, and 0.91 with 0.030 at bus 17.
- Forms that were tried on the fitting set and not adopted, each judged with the scored run left out, by
  the largest 95th percentile on active minutes over the four runs. M1 as below, nine values: 0.83 V.
  (a) The reactive term taken as a ratio per bus times the matrix's battery column of each inverter bus
  times that bus's reactive change: 0.90 V. (b) The same with one ratio for all buses: 1.11 V. (c) A
  coefficient for each bus and inverter bus, 54 values: 0.84 V, with values that differ by a factor of three
  between neighbouring inverter buses. (d) M1 with a gain per bus on the matrix: 1.93 V, with a smaller
  error at or below 220 V (mean -0.06 to -0.32 V). (e) M1 with one gain on the matrix: 0.87 V, and larger
  errors at 222 and 224 V. No form was tried on any other run.
- An idling battery delivers its commanded reactive power: s fitted on minutes in which most of the
  reactive change comes from batteries at zero power in both runs is 0.030 to 0.031 V per kvar at bus 2,
  against 0.027 to 0.031 on the minutes in which little of it does.
- The four C4R runs of the development fortnight (CH6R1_C4R_pv1_src7_D_uv218, uv220, uv222, uv224, made
  on 16 November 2026, schedule setting 3). They are open runs. Their KPIs were computed for the selection
  of the C4R level on 16 November, and their traces, voltages included, were plotted for the data check of
  23 November. On 24 November their uncontrolled inputs (EV demand, responsive load before shedding,
  available PV) were compared with those of the C1 run and found identical, their column names were
  listed, their metadata were read and their results files were hashed. No voltage or reactive power of a
  C4R run had been compared with the C1 run, M1 had not been applied to a C4R run, and no error of any
  model on a C4R run had been computed.
- One point cannot be excluded. When the curve in force was confirmed on 24 November (erratum), one of the
  five runs used was a run of release CH6-R1.A1, and the record does not name it. It may have been a C4R
  run of the development fortnight. That computation set a battery inverter's logged reactive power, as a
  share of its headroom, against its own bus voltage within one run. It is the inverter rule of M1 applied
  inside a single run, and it compared nothing with the C1 run.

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
- The inverter rule is written in ch6_vmodel.py after the engine's. The units, their ratings and the two
  constants are read from the text of g2b_engine.py: the seven batteries, each at its bus, with headroom
  H = 0.30 x sqrt((1.20 x rated kW)^2 - (commanded kW)^2); and the PV systems, grouped by bus (17, 12 and
  11), with the same rule per system. The results file gives PV output per bus and not per system, so the
  systems of a bus are taken to run at one common share of their ratings, and a system counts only while
  its own output is above 1 kW, as in the engine. The rule holds at PV x1 only.
- s[b], volts per kvar of total inverter reactive power, one value per bus, fitted as below:
  bus 2 0.02945, bus 4 0.02964, bus 10 0.02974, bus 11 0.02955, bus 12 0.02954, bus 13 0.02965,
  bus 14 0.02954, bus 16 0.02986, bus 17 0.03511.
- From the run to be predicted the model takes its levers, its battery powers and its PV output per bus
  (which equals the reference run's). It does not use the run's voltages or its reactive power.

## How s was fitted

- Fitting set: the C1 run and the four C4 runs named above, all 20,160 minutes of each, 80,640 minutes.
- For each C4 run: the voltage change that the matrix leaves unexplained (C4 voltage minus C1 voltage minus
  K times the lever departures), and the change in total inverter reactive power, taken as the model's
  rule applied to each run at its own logged voltages and powers.
- For each bus, s is the least-squares slope through the origin of the first on the second, pooled over
  the four runs. Fitted on single runs the values are 0.027 to 0.030 V per kvar (bus 17: 0.034 to 0.035).
- The values are frozen in ch6_vmodel_R1.json with the SHA-256 of the five results files, of the matrix,
  of the engine, of the configuration and of the network file. The gate refits them on the author's PC and
  is not scored unless the refit equals the frozen values (to one part in a million) and every hash is the
  same.

## Gate 1c

- Runs: the four C4R runs of the development fortnight named above, each against the C1 run
  CH5R17P_C1_pv1_src7_w2. The results files are those that existed when this was written, by SHA-256:
  - uv218: 86432cfe39b53146e4dca9379825cf322e098d83827559cd6aad3f641aa40f7a
  - uv220: 4bb544d1a43b38a74070b875d09eac35337ae672e5782f6b040785832606787f
  - uv222: c2a0952f541a0263e0bbe89d8b5cc80f637fc92f94c36d68c8ec5a452c7a2a00
  - uv224: 86341f6366617c09ada7bc2cf7ec89fb79f9daf457ebc7afac7821f2e9d58a74
- Each run must be complete with healthy twins by its metadata, at 7 MVA, PV x1, EV seed 42, recorded as arm
  C4R, window D, its target, schedule installed, one schedule setting for all four. Each run, and each run
  of the fitting set, must record Layer 1 on, the engine file and the configuration file that the gate
  reads, the matrix file used here, and the network file of the fitting set.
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
  above; a results file of a C4R run is not the file named above; a file lacks a minute of the fortnight,
  repeats one, lacks a column used, or holds a value that is not a finite number in a column used; a run
  differs from the C1 run in uncontrolled EV demand, in responsive load before shedding or in available PV;
  resp_dr_kw is negative somewhere; the curve cannot be read from the configuration as four rising
  voltages, each set once as a plain statement of apply(); the configuration sets the inverter constants;
  the refit differs from the frozen model; or, for the C1 run or a C4 run of the fitting set, the model's
  reactive power at the run's own voltages differs from the logged total (inv_q_kvar) by more than 1 kvar
  in the median or 6 kvar at the 95th percentile (on the fitting set these are 0.13 to 0.14 kvar and 2.3 to
  2.6 kvar).
- The code also refuses when the files do not form what the release expects: no selection file or another
  schedule setting in it, a later attempt beside the complete run, a run name or attempt number that does
  not match the run matrix, an unreadable model file, engine constants out of range, an inverter at a bus
  that is not monitored. These are not scored either.
- Every file is read and checked before anything is computed for any run, so a refusal never follows a
  result. Every attempt, scored or not, is appended to the record with its reason. If the gate is not
  scored, the cause is recorded and removed where it lies in the handling of files, and the gate is scored
  with the same model, runs and marks. A change to the gate's code is a new build with a note beside this
  file. The model, the runs and the marks are not changed.
- What the last guard covers. It ties the curve, the ratings and the headroom rule read here to the five
  fitting runs, over the voltages they visit (209 to 234 V, so the injecting side of the curve and the dead
  band only) and mainly through the batteries, which hold about four fifths of the headroom at rest (421 of
  517 kvar). For the
  C4R runs the guard is not applied before scoring; that they ran under the same curve rests on the hashes
  of the engine and the configuration in their metadata.

## What follows from the verdict (fixed before scoring)

- In either case the planner's network rows use M1. This is a choice between M1 and the matrix alone, which
  on the fitting set is worse than M1 at every target and, at 222 and 224 V, worse than no model. If the
  matrix alone has a lower 95th percentile on active minutes than M1 at the worst bus of any C4R run, that
  is reported with the verdict, and Part 1b states which model the planner uses and why, as a choice made
  after this check.
- In either case no claim that a plan keeps a voltage limit rests on the model alone. The marks allow one
  minute in twenty beyond 1.5 V, and the minutes in which the undervoltage limit acts are fewer than that
  and are those of the known weakness. Such claims rest on the back-offs of gate 1b and on the voltages of
  the plant in the runs.
- PASS: statements about the network rows say that the model was revised after gate 1a and checked on four
  runs of one fortnight that share one reference run.
- FAIL: the gate stays failed. M1 is not refitted on the C4R runs to turn the result. The thesis and the
  paper report the model's error by target and bus. The miss is read from one diagnostic fixed here: if
  the matrix with s times the logged change in reactive power also misses the marks on active minutes, the
  miss lies in the linear part (the matrix and s); if it meets them, the miss lies in the predicted
  reactive power.
- Gate 1c checks a reconstruction, with the levers as they were and a real reference run. It does not
  check a forecast, and it does not check any simpler form that the planner's rows may need. Part 1b
  reports the error of the form the planner uses on the same four runs, and the method of gate 1b states
  how the error of M1 enters the back-offs.
- Any later change to the model is labelled as made after this check. No pair of runs of the development
  fortnight remains unseen for a further blind check.

## Limits, stated before scoring

- The check is on the same fortnight, the same reference run and the same plant condition (7 MVA, PV x1)
  as the fit. It says nothing about other windows or conditions.
- The four runs are four targets of one corrector under one schedule, with the same disturbances. They are
  not four independent tests.
- The C4R runs differ from the C4 runs in the battery schedule; the corrector is the same. The check
  therefore tests the model under other battery powers and their timing, and less under other uses of the
  EV charger, the responsive loads and the buildings.
- An error of the matrix that is proportional to its own prediction cannot be told from s in the fit (see
  the correlation above). Where the inverters are at full injection the two no longer cancel.
- One coefficient per bus on the total reactive power cannot represent a shift of reactive power from one
  inverter bus to another.
- The common share of the PV systems of a bus fails near dawn and dusk. In the C1 run, in 101 minutes the
  log holds PV reactive power (up to 38 kvar) where the model gives none. The error mostly cancels between
  the run and the reference, whose PV output is the same.
- The headroom of a battery is computed from its logged command. In a minute in which the simulator stops
  a battery at a rail the logged command is zero and differs from the command the inverter rule used. The
  five fitting runs have no such minute; the count for each C4R run is reported.
- PV curtailed by Layer 1 (volt-watt, from 246 V) is not in the model; the fitting runs have no such
  minute, and voltages above 240 V do not occur in them. The simulator stops its reactive iteration when
  no bus moves by more than 0.025 V, or after 20 passes, and reactive power carries from minute to minute;
  the model takes the settled value.
- The tests of the code use a synthetic network that is linear, so they cannot show an error that grows
  with the size of the change.
- The known weakness at or below 220 V, stated above, lies where an undervoltage limit acts. For an action
  that raises the voltage the error is on the cautious side; for one that lowers it, it is not.

## Reported beside the gate, with no pass mark

- For each run and bus, on active minutes: the same statistics for no model (the C1 voltage), for the
  matrix alone, and for the matrix with s times the logged change in reactive power (which uses the run's
  own reactive power and is therefore no prediction).
- For each run: the error on active minutes by the C1 voltage of the bus (at or below 220 V; between 220
  and 228 V; 228 V or above) and by the size of the matrix change (0.25 to 3 V; 3 to 9 V; 9 V or more),
  each with its mean; the 95th percentile and the 5th percentile of the signed error at the worst bus; the
  predicted against the logged total reactive power; the model's reactive power at the run's own voltages
  against the logged total; the share of minutes with every inverter bus at or below 220 V; the minutes
  with PV curtailed by Layer 1; the minutes with a battery stopped at a rail.

## Scoring and record

The gate is scored with `python ch6_gates.py 1c --part0-deposited --addendum3-deposited`. The second flag is
the author's statement that this addendum is on OSF. Each scoring is appended to CH6R1_gates.json in the
results folder with the verdict, the statistics per run and bus, the frozen model, the SHA-256 of every
results file used, of the model file and of this addendum, and the build that scored it. An attempt that is
not scored is appended with its reason.
