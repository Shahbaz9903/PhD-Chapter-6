# Chapter 6 registration, Part 0: erratum to the second addendum, and the result of gate 1a

Written on 24 November 2026, AFTER gate 1a was scored. It corrects a statement of fact in the second addendum,
records the result, and says how the result is read. Nothing in it was fixed before the numbers were seen,
and it is labelled so. The second addendum is left as deposited.

## The error

The second addendum says that the simulator's volt-var curve gives full reactive support at or below 207 V,
none from 220 V, and a dead band from 220 to 240 V. Those are the default values in the text of
g2b_engine.py. They are not the values in force in any run. The registered scenario configuration
vr_config_week.py (SHA-256 b5f385161f538daa...), which the Chapter 5 runner applies before every run, sets:

- full reactive injection at or below 220 V;
- injection falling linearly to zero at 228 V;
- a dead band from 228 to 240 V, and absorption from 240 to 250 V.

The error was made by reading the engine's text alone. The independent review of 23 November checked the
same text and did not find the override either. It was found on 24 November, after scoring, because the
diagnostics did not fit the stated curve: the inverters inject about 150 kvar on average while every bus is
at or above 220 V. The curve in force was then confirmed from five open runs (two of Chapter 5 release R17
and R17P, one of R16, one at 9 MVA, one of release CH6-R1.A1): in each, a battery inverter's reactive power
as a share of its headroom is 1 at 220.0 V and 0 at 228.0 V of its own bus voltage (correlation 0.9997 or
higher).

## What the error touches

1. The error statistics of the gate with the matrix as measured use no breakpoint. They are not touched.
2. The regimes of the response (at or below 207 V; 207 to 220 V; 220 V or above) were fixed as numbers and
   applied as written. Their stated basis is wrong: 220 V is where full injection ends, not where the dead
   band starts, and 207 V has no meaning in the curve in force.
3. The "not scored" condition "the simulator's volt-var breakpoints are not 207, 220 and 240 V" was checked
   against the engine file's defaults, and passed. Against the curve in force (220, 228, 240 V) it would
   not have passed.
4. The diagnostic "minutes in which every bus of the C4 run lies between 220 and 240 V, where neither run
   has reactive support" does not isolate such minutes. Its numbers have no use.
5. The statement that C4 holds 223 V "above the range in which C1 receives reactive support" is wrong. 223 V
   lies inside the range in which the inverters regulate (220 to 228 V), in the C1 run and in the C4 run.

## The result as scored (release CH6-R1.B1.dev1, 24 November 2026, 00:32 and again 00:33, same output)

Runs CH5R17_C4_pv1_src7_w2 and CH5R17P_C1_pv1_src7_w2, matrix K_probe_src7_pv1.json, 20,160 minutes.

| Reading | Median abs. error, worst bus | 95th percentile, worst bus | Marks (0.5 V, 1.5 V) |
|---|---|---|---|
| Matrix as measured, all minutes (Part 0) | 0.149 V | 4.511 V | not met |
| Matrix as measured, active minutes | 1.470 V | 5.374 V | not met |
| With the regime gains, all minutes (in sample) | 0.022 V | 0.979 V | met |
| With the regime gains, active minutes (in sample) | 0.241 V | 1.233 V | met |

Gains fitted: 0.35 to 0.43 where the C1 voltage is at or above 220 V; 0.68 to 0.90 between 207 and 220 V; no
bus has 100 active minutes at or below 207 V. The gains fitted at 222 V, applied to the other C4 runs of
the fortnight (active minutes, worst bus, median and 95th percentile): 220 V 0.160 and 1.435 V; 224 V 0.334
and 1.576 V; 218 V 0.273 and 4.401 V, against 0.980 and 2.827 V with the matrix as measured.

Recorded verdict: "mark met with the regime gains". Recorded design reading: "the planner may use the matrix
with the regime gains".

## How the result is read (decided after the result; conservative in every point)

- The gate is FAILED with the matrix as measured. That stands, and it is the finding: the matrix alone
  overstates the voltage change between two runs by a factor of about 2.5 while the inverters regulate.
- The recorded "mark met with the regime gains" is reported and is not relied on, for three reasons: its
  regimes rest on a mis-stated curve; by the addendum's own condition the gate should not have been scored
  against these regimes; and the gains do not transfer to the run at 218 V, where they make the error worse.
- The planner therefore does not use the regime gains.

## What the data show about the cause (exploratory, computed after scoring on the same open runs)

- With the curve in force, C1's voltage sits between 220 and 228 V in most minutes (median of the lowest
  inverter bus 224.8 V), and so does C4's. In that range the inverters hold the voltage: when C4 injects
  active power, they withdraw reactive power. The gains of 0.35 to 0.43 are what such a loop gives.
- The gate's error follows the change in total inverter reactive power between the two runs: correlation
  0.98 at 222 V (0.85 to 0.99 over the four targets). One coefficient per bus, 0.027 to 0.035 V per kvar,
  nearly the same at all four targets, brings the 95th percentile of the absolute error on active minutes
  to 1.10 V at 222 V, 1.26 V at 218 V, 0.92 V at 220 V and 0.98 V at 224 V (from 5.37, 2.83, 4.66 and
  7.06 V). The coefficient was fitted on each run it is judged on, so these are not test results.
- Reading: the measured matrix is sound for active power. What the planner's voltage model lacks is the
  reactive response of Layer 1.

## What follows

A voltage model that carries the reactive response of Layer 1, and the way it is checked, will be fixed in
a third addendum before the check is computed. The four C4 runs of the development fortnight have now been
seen for this purpose, so they can serve for fitting only. The check will be made on runs whose voltages
have not been compared with the C1 run by anyone: the four C4R runs of the development fortnight made by
release CH6-R1.A1 (open runs, a different battery schedule). Gate 1b follows that check.
