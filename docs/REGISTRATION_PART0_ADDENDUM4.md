# Chapter 6 registration, Part 0: fourth addendum, on how gate 1b is computed

Study and author as in Part 0. Written on 24 and 25 November 2026, after gate 1c was scored and before gate 1b
was computed. It is registered on OSF before gate 1b is scored. It changes no pass mark, no level, no band and no
cap of Part 0. It fixes the points that Part 0 leaves open: what is forecast, how, which run supplies the
residuals, and how the pass mark is read. The code that applies it is ch6_v0fc.py and ch6_gates_1b.py of
release CH6-R1 (build CH6-R1.B1.dev3), with ch6_tighten.py and ch6_vmodel.py unchanged since Part 0 and the
third addendum. The release's manifest SHA-256 is stated beside this file on OSF.

## What Part 0 fixes (unchanged)

- Gate 1b: "Forecast error small enough to plan with. Lower back-off at alpha = 0.05 from D. At most 2.0 V in
  the 0 to 1 h band and at most 5.0 V in the 4 to 24 h band, in at least three of the four time-of-day
  blocks." If it fails: "The planner runs with the larger back-offs as calibrated; the mechanism arm beta = 0
  becomes mandatory in every evaluation fortnight."
- Tightening (Section 2): alpha = 0.05, and 0.01 for the conservative arm pooled over time of day; lead bands
  0 to 1, 1 to 4, 4 to 24 and 24 to 48 h; time-of-day blocks of six hours from midnight; quantiles as order
  statistics on the conservative side; a cell with fewer than 100 residuals takes its lead band's value
  pooled over the blocks; caps: the level C4 holds minus 216 V on the lower side, 7.5 V on the upper side;
  calibration data: the Chapter 5 logs of the development fortnight D only.

## What was known when this was written

- Every result listed in the third addendum, the result of gate 1c (24 November 2026, 12:16: PASS), and the
  facts recorded with it, including the bias of model M1 where the no-action voltage is at or below 220 V:
  M1 predicts low there, by a mean of 0.5 to 0.7 V on the fitting runs and 0.60 to 0.71 V on the C4R runs.
- Both runs used here (the C1 run and the C4 run at 220 V) are in M1's fitting set and had been seen in full;
  their voltages were plotted on 23 November. So M1's coefficients are in sample for these runs.
- In Chapter 6 no forecast of any voltage had been computed on any run, and no forecast error, residual or
  back-off had been computed on real data. The forecaster and the gate were tested on a synthetic plant
  only. From the real runs only the calendar was used to count forecasts (below).
- An independent review of the code and of a first draft of this text was made on 24 November, on synthetic
  data only; its findings are taken into this text.
- The plans of Part 0 and its addenda were submitted to OSF Registries on 24 November 2026 at 19:43 (Sydney
  time), after gates 2, 4, 7a, 8, 9, 1a and 1c had been scored. This addendum is the first registered before
  the gate it governs.

## What is forecast

The planner's voltage rows take the no-action voltage: the voltage the plant would have with Layer 1 on and
the batteries on their TOU schedule, no EV curtailed, no load shed and the buildings on their baseline. This
is the voltage of the C1 run. Under any other controller it is not measured. Each minute it is reconstructed
from the measured voltage by inverting model M1 with the frozen coefficients of the third addendum:

    measured voltage = v0 + K du + s (Q - Q0(v0)),

where du are the levers' departures from no action, Q the inverters' reactive power at the measured voltage
with the controlled battery powers, and Q0 the same at v0 with the TOU battery powers. With every s positive
the reconstruction is unique and exact: applying M1 to it gives back the measured voltage.

The no-action voltage is then forecast by same-day-type persistence, anchored on the last 15 minutes:

- For a target minute k, forecast at issue minute t, the reference is the same clock minute on the most
  recent earlier day of the same type (weekday, or Saturday and Sunday) that is visible at t, that is at or
  before minute t - 1. If no such day exists in the history, the most recent earlier day of either type is
  used. If none exists, there is no forecast for k.
- The anchor is the mean, over the 15 minutes before t, of the no-action voltage minus its reference, per
  bus. It is added at every lead, without decay. Its length (15 minutes, one plan interval) and the absence
  of decay were fixed here without computing any forecast or forecast error. Holding it keeps the forecast
  free of a further tuned constant; a transient in the last 15 minutes is carried over the whole horizon,
  which can only widen the back-offs. The same forecast without the anchor is reported beside the gate.
- The minute t - 1 is taken as visible at t, as for C4, whose telemetry is one minute old. Under the
  perturbation with telemetry five minutes old this does not hold.
- The plan's steps are 96 of 15 minutes and then 12 of 2 hours. A 15-minute step carries the mean of its
  minute forecasts. A 2-hour step carries their minimum for the lower rows and their maximum for the upper
  rows, as the planner's tail does.
- The simulator has no holiday calendar, so 2 and 26 January 2023 are ordinary weekdays, as in the plant.

Deviation from proposal v2. The proposal forecasts uncontrolled quantities (PV, load, EV demand) and does
not say how the no-action voltage is formed from them. A network model that gives the voltage from those
forecasts has not been built or validated, so the no-action voltage is forecast directly, by the same
persistence the proposal names for load. The planner's V0 is this forecaster in every arm whose V0 is
forecast; if Part 1b changes it, the back-offs are calibrated again for the new forecaster, by this code.
The forecasts of PV, load and EV demand that the planner's other rows use are fixed in Part 1b and are not
judged by this gate.

## Gate 1b

- Runs: the C4 run of D at the selected C4 target (CH6R1_selection.json: 220 V; CH5R17_C4_pv1_src7_w2_uv220)
  as the controlled plant, and the C1 run CH5R17P_C1_pv1_src7_w2, which supplies the no-action levers and the
  no-action headroom. Both must pass the checks of the third addendum (metadata, input files, pairing), and
  the model refitted from the fitting set must equal the frozen model.
- History: the reconstructed no-action voltage of the C4 run, every minute of D.
- Issues: every 15 minutes from midnight, from the first issue whose anchor minutes all have a reference
  (3 January 2023, 00:15) to the last minute of D: 1,247 issues. Targets: every minute from the issue to 48
  hours later, cut at the end of D.
- Residual, for each issue, target minute and bus: the voltage measured in the C4 run minus the voltage that
  model M1 gives from the forecast no-action voltage with the levers and the headroom realised at that
  minute. The lower residual uses the forecast of the lower rows, the upper residual that of the upper rows.
  It carries the forecast error. M1's error enters only through its change between the reference minute and
  the target, because the history was reconstructed with M1 from the same run; under C4's actions, which
  repeat from day to day, much of it cancels. The same calculation with the C1 voltage as history, which
  carries M1's whole error at the target, is reported beside the gate.
- Back-offs: ch6_tighten.calibrate of Part 0, pooled over the nine buses, lead band by target minute minus
  issue minute, time-of-day block by the clock time of the target minute; the lower back-off from the lower
  residuals, the upper from the upper residuals; at alpha = 0.05 per band and block, and at alpha = 0.01
  pooled over time of day.
- Pass mark, read as follows: at least three of the four time-of-day blocks meet both marks, that is in the
  same block the lower back-off at alpha = 0.05, without the cap of Part 0 Section 2, is at most 2.0 V in the
  0 to 1 h band and at most 5.0 V in the 4 to 24 h band. The counts for each band alone are reported too. The
  cap is not applied for the gate because it depends on the level the planner holds, which Part 1b fixes,
  and because a capped value could meet the 5.0 V mark only by being capped.
- The verdict is that of the first attempt that is scored. Every attempt stays in the record.
- Verdict: PASS or FAIL. The tables at both levels are recorded with the verdict.
- Not scored (not a failed gate): every condition of the third addendum for the C1 run and a C4 run, applied
  to the C4 run used here; no selection file, a selected C4 target other than 220 V, or no file of the run
  named above; a reconstruction that does not give back the measured voltage to 1e-6 V; no forecast that can
  be issued; a lead band with fewer than 100 residuals, or a residual that is not a finite number. Every file
  is read and checked before anything is printed. Every attempt that ends without a verdict is recorded with
  its reason, whatever the cause.

## What follows (Part 0, with the reading fixed here)

- In either case the planner uses the back-offs as calibrated here, at the level of its arm, with the caps of
  Part 0 Section 2 applied when the planner's level is known.
- Before any planner run, Part 1b calibrates the back-offs a second time, by this code and on the same runs,
  with what the planner will have in operation: the no-action levers as the planner estimates them (its rule
  for the TOU battery powers and the building baseline), and the voltage model in the form the planner's
  rows use. The planner then uses, cell by cell, the larger of the two back-offs. The verdict of this gate
  stays as scored.
- FAIL: the mechanism arm beta = 0 runs in every evaluation fortnight, as Part 0 states.
- In every evaluation fortnight the share of forecasts whose realised voltage falls below the tightened lower
  bound (and above the upper), per band and block, is reported with its interval (proposal v2, Section 7).

## Limits, stated before scoring

- D has 14 days. Issues every 15 minutes with 48-hour horizons overlap heavily, so the residuals are far
  from independent, and the quantiles are coarse. Weekend targets rest on four days.
- The fallback reference. From the calendar alone: 12.5 % of the 3,316,320 forecast pairs use it (7.7 % of
  the 0 to 1 h band, 17.4 % of the 24 to 48 h band). All are weekend targets on 7 and 8 January forecast from
  weekdays. A weekday target forecast from weekend history never occurs in D, so its error is not in these
  back-offs. It does occur in evaluation windows that start on a Sunday, and on the lower side it is the
  more dangerous case.
- The no-action levers (the TOU battery powers and the building baseline) and the no-action headroom are
  taken from the C1 run. In a planner run they are not measured: the TOU powers follow a state of charge the
  planner has changed, and the building baseline a thermal history it has changed. They are estimated there,
  and over the horizon they are forecast. The error of that estimate is not in these back-offs; the second
  calibration above covers it.
- The levers and headroom at the target minute are those C4 applied, minute by minute. In a planner run they
  are the plan's, held over each step, and PV headroom rests on a PV forecast.
- M1 is used as the planner's model here. The planner's linear rows cannot take M1 exactly; the error of the
  form they use is not in these back-offs; the second calibration above covers it.
- Where the no-action voltage is at or below 220 V, M1 is known to be biased. Under C4's repeating actions
  much of that bias cancels in the residual; under a planner's actions less may cancel. The table with the
  C1 voltage as history shows the size of the whole error.
- The calibration run is the C4 run at 220 V. The planner may hold another level; its voltages, and the
  minutes in which the inverters are at full injection, will differ.
- The first day of a run has no forecast here. In a planner run the first day uses a fallback fixed in
  Part 1b, and forecast error is reported by day since switch-on.
- The model of the tests is linear and synthetic; it checks the arithmetic, not the plant.

## Reported beside the gate, with no pass mark

- The upper back-offs at both levels.
- The lower back-off at alpha = 0.05 for the pure forecast error: the C1 run, its own history, no model.
- The lower back-off at alpha = 0.05 with the same forecast without its 15-minute anchor.
- The lower back-off at alpha = 0.05 with the C1 voltage as history (M1's whole error at the target).
- The lower back-off at alpha = 0.05 with the C4 run at 222 V (CH5R17_C4_pv1_src7_w2) as the controlled plant,
  if that file is present; it has more minutes in which C4 acts.
- The reconstructed no-action voltage of the C4 run against the C1 voltage, all minutes and buses.
- The median, 95th percentile and mean of the absolute lower residual by lead band.

## Scoring and record

The gate is scored with `python ch6_gates.py 1b --part0-deposited --addendum4-deposited`. The second flag is
the author's statement that this addendum is registered on OSF. Each attempt is appended to CH6R1_gates.json
with the verdict, the tables, the SHA-256 of both results files, of the model file and of this addendum, and
the build that scored it. The release guard checks this file against the build's manifest before scoring.
On the PC the gate needs a few minutes and about 3 GB of memory.
