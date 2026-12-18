# CH6-R1 changelog

Every change ships as a commit; every delivery is a tagged commit built by tools/build_release.py.
Nothing is edited in place after a tag.

## CH6-R1.dev1 (14 Nov 2026)
- Repository, guard (ch6_guard.py, ch6_manifest.json), release builder, commit hook (compile + every test).
- ch6_fortnights.py: windows D, W, U1 to U5.
- ch6_kpi.py: primary quantities S, N216, VM216, VM218, L.
- ch6_rules.py: smallest effect, setting and target selection, fortnight scoring, RQ1 to RQ3 verdicts, fronts.
- ch6_runs.py: the 160-run core matrix (names provisional).
- ch6_planner.py, ch6_tighten.py: planner core and tightening calibration on plain arrays.
- No engine, adapter or Chapter 5 controller code is included or touched.
- After independent review (15 findings, none blocking): rules complete ("no safe setting on D" gives No;
  inputs validated), energy-limit widening restricted to 1 % of capacity, one time budget per re-plan,
  guard refuses shadowing files, a malformed or empty manifest and a different scipy, gate windows defined,
  re-plan counts reproduce the proposal's table (117,312), tests 472 checks.
- docs/REGISTRATION_PART0_DRAFT.md: draft pass marks for gates 1, 2 and 4 for the author to confirm and deposit.
- This is a development snapshot. It contains no entry script and makes no run.

## CH6-R1.dev2 (15 Nov 2026)
- Author's decisions 1A, 2A, 3A, 4B, 5A, 6 recorded (CH6_RECORD.md section 3a).
- ch6_rules.score_fortnight: guard for fortnights in which the comparator cuts under 100 kWh (3A).
- The release now unpacks into its own folder ch6_R1 (5A).
- docs/REGISTRATION_PART0.md replaces the draft (1A).
- Still a development snapshot: no entry script, makes no run.

## CH6-R1.dev3 (15 Nov 2026): drop A, the runs that need no planner
- ch5_R18/: the 90 code files of CH5-R18 and its manifest, byte for byte (run_ch5.py, the adapter, C4).
- run_ch6.py: entry script. Verifies this release and lets the Chapter 5 guard verify its files and the inputs
  in the folder above; adds the Chapter 6 windows to the Chapter 5 driver; names the run by the matrix; for
  C4R installs the rule-based schedule; adds a "ch6" block to the metadata. `--check` does all of that
  without a simulation.
- ch6_c4r.py, ch6_c4r_settings.json, ch6_f0.py: the C4R schedule (spread, floor, ceiling), its four candidate
  settings and the evening floors computed from the Chapter 5 C4 logs of D in three cells.
- ch6_runs.py: final run names, the 17 reused Chapter 5 run names, phase 1 stages and running order.
- ch6_campaign.py (list, run by stage), ch6_select.py (the selection rules applied to open runs),
  ch6_gates.py (gates 7a, 8 and 9).
- test_ch6_dropa.py: 254 checks, including exact agreement of the C4R step with the engine's own
  tou_step when its rules are off.
- Each build now unpacks into its own folder (this one: ch6_R1_dev3), so nothing is overwritten.
- No campaign run may be made with a development build: phase 1 starts after registration Part 1.
- After independent review (10 findings, none blocking): a refused call no longer stamps older metadata; a
  run counts as complete only with its Chapter 6 record, the expected C4R setting and a passed twin check;
  gates 7a and 8 also check the run's status and arguments and fail when nothing was compared; `--check`
  confirms the engine's results folder; console logs of earlier attempts are kept; the selection record is
  written atomically; the smoke window and unsafe optional schedule settings are refused.

## CH6-R1.dev4 (15 Nov 2026): one correction after the first check on the PC
- On the PC, dev3 verified, `run_ch6.py --check` passed against the real engine (90 Chapter 5 files and four
  inputs verified, C4R step equal to the engine's schedule over 211,680 steps, 17 of 17 reused runs found) and
  the campaign list showed 69 runs (24 missing, 45 needing a selection).
- test_ch6_dropa.py stopped at "inputs are looked up above the release". Cause: the "not found" message printed
  the list of folders tried as a Python list, which doubles every backslash, so the test's comparison with the
  plain path failed on Windows only. The lookup itself was right. The message now prints plain paths.
- The commit hook runs test_ch6_dropa.py a second time with a temporary folder whose name holds a backslash
  and a space; this reproduces the failure on the build machine and now passes.
- No change to any run, schedule, rule or name.

## CH6-R1.dev5 (15 Nov 2026): scoring code for gates 2 and 4
- dev4 on the PC: guard, `--check` and all 254 drop A checks passed.
- ch6_gates_logs.py: gate 2 (identical EV demand across C1, C4 at 222 V and C4 at 220 V on D) and gate 4
  (24-hour open-loop battery energy against the logged state of charge; corridor half-width), from
  Chapter 5 logs, read only. `python ch6_gates.py 2 --part0-deposited` and `... 4 --part0-deposited`;
  without the flag nothing is read.
- ch6_engine_read.py: reads the battery definitions from g2b_engine.py without importing it.
- test_ch6_gatelogs.py: 53 checks on synthetic logs. Neither gate has been scored on a real log.
- After independent review (seven findings, none blocking, all fixed; see CH6_RECORD.md).
- Readings C-23 and C-24 and note D-7 recorded before scoring.

## CH6-R1.dev6 (15 Nov 2026): the stronger C4R, and the Part 0 addendum
- Author's second set of decisions recorded (CH6_RECORD.md section 3b).
- ch6_c4r_settings.json: the four C4R candidates are now top-up 90 % with reserve floors of 25, 50 and 75 %,
  and top-up 70 % with a 50 % floor; spread charging in all; morning ceiling 90 % at the PV-bus batteries.
  The same candidates in every cell. The proposal's F0 values stay in the file as a record and are not used.
- ch6_c4r.py: the top-up level may not exceed 90 % (5 points under the upper rail).
- test_ch6_dropa.py: 463 checks, including a 14-day closed loop of every candidate on every battery (full by
  07:00, no chatter, the schedule alone stays at its reserve, the corrector can use the reserve).
- docs/REGISTRATION_PART0_ADDENDUM.md: how gates 2 and 4 are computed, to be deposited with Part 0.
- ch6_gates_logs.py is unchanged from dev5. No independent review of this build: the changes are a settings
  file, one limit and tests.

## CH6-R1.A (15 Nov 2026): built, not delivered; superseded by A1 below
- docs/REGISTRATION_PART1A.md: the registration that covers phase 1 (to be deposited before any run).
- ch6_state.py (new): state of a run on disk, shared by the driver, the runner, the selection script and the
  gates. A run that does not end complete is made again under a new name (_a2, _a3); nothing is overwritten;
  run_ch6.py no longer has an overwrite option.
- ch6_campaign.py: `--retry`; no later stage before gates 7a and 8 are recorded as passed on the present
  files; a try that leaves no files is started three times at most.
- ch6_gates.py: every scoring appended to CH6R1_gates.json with the files it was made on; gates 7a and 8
  need the run's metadata; gate 9 needs every phase 1 run of the new windows and fails after three attempts.
- run_ch6.py: the engine's end-of-run summary is switched off for sealed runs; development builds make no
  campaign run.
- ch6_select.py: a second call must find the same result files, not only the same answer.
- ch6_rules.py: the seed check takes exactly the two pairs of seeds 43 and 44. ch6_kpi.py and ch6_tighten.py
  are unchanged since Part 0.
- Tests: 131 (scoring), 346 (planner), 510 (drop A), 53 (gates 2 and 4).

## CH6-R1.A1 (15 Nov 2026): the release that makes phase 1
- Identical to CH6-R1.A in every code file. docs/REGISTRATION_PART1A.md has blank lines added around its
  lists (in A, paragraphs that followed a list were rendered as part of its last item) and names this
  release. CH6-R1.A was never delivered.

## CH6-R1.B1.dev1 (23 Nov 2026): first step of drop B1, a development build (makes no campaign run)
- ch6_kmap.py (new): the measured matrix of a cell in volts per kW and, for each lever, the results column
  and sign that give its net injection.
- ch6_gates_logs.py: gate 1a (the linear voltage model across the C4 and C1 runs of D): the registered
  verdict of Part 0, a stricter design reading on active minutes, the response fixed in
  docs/REGISTRATION_PART0_ADDENDUM2.md, and diagnostics. ch6_gates.py: `1a --part0-deposited
  --addendum2-deposited`; each scoring is appended to CH6R1_gates.json.
- ch6_engine_read.py: constants() reads plain constants from the engine's text (the volt-var breakpoints).
- ch6_planner.py: comment and message say "1 % of the upper energy limit", which is what the code computes
  (reading C-10). No change of behaviour.
- CH6_RECORD.md: sections 3e to 3h (phase 1 results, the sealed stage, the data check, gate 1a).
- docs/REGISTRATION_PART0_ADDENDUM2.md (new): to be deposited before gate 1a is scored.
- Tests: 148 checks for the log gates (53 before), the others unchanged. Independent review: CH6_RECORD.md, section 6.
- Phase 1 code is unchanged: run_ch6.py, ch6_campaign.py, ch6_runs.py, ch6_state.py, ch6_select.py, ch6_c4r.py,
  ch6_kpi.py, ch6_rules.py and the folder ch5_R18 are byte for byte those of CH6-R1.A1.

## CH6-R1.B1.dev2 (24 Nov 2026): voltage model M1 and gate 1c
- ch6_vmodel.py (new): voltage model M1, the measured matrix plus the reactive response of Layer 1 solved to
  its fixed point. The volt-var curve is read from vr_config_week.py (the curve in force), the inverter
  ratings and the headroom rule from the engine's text. Nothing imports or runs the simulator.
- ch6_vmodel_R1.json (new): the nine reactive coefficients, fitted on the C1 run and the four C4 runs of D,
  with the hashes of what they were fitted on. tools/freeze_vmodel.py writes it.
- ch6_gates_vmodel.py (new): the fit, and gate 1c, the check of M1 on the four C4R runs of D against the
  marks of Part 0. ch6_gates.py: `1c --part0-deposited --addendum3-deposited`.
- docs/REGISTRATION_PART0_ADDENDUM3.md (new): to be deposited before gate 1c is scored.
  docs/REGISTRATION_PART0_ADDENDUM2_ERRATUM.md: to be placed beside the second addendum.
- Gate 1a: its computation is unchanged. Scoring it now prints a note on the erratum (the regimes rest on
  the engine's default curve) and stores the note in the record.
- CH6_RECORD.md: sections 3i (gates 9 and 1a scored, E-1, F-7) and 3j (M1, gate 1c, F-8, F-9).
- After independent review: every run must record the engine, configuration, matrix and network file used
  here; the four C4R results files are pinned by hash in the model file; all files are checked before any
  result is computed or printed; an attempt that is not scored is recorded; benchmarks (no model, matrix
  alone, logged reactive power), the error by size of the matrix change, rail-clamp and curtailment counts
  and the reading of a miss are reported beside the gate.
- Tests: test_ch6_vmodel.py (new) with a synthetic plant written from the simulator's rules; the other test
  files are unchanged. Independent review: CH6_RECORD.md, section 6.
- Phase 1 code is unchanged: run_ch6.py, ch6_campaign.py, ch6_runs.py, ch6_state.py, ch6_select.py, ch6_c4r.py,
  ch6_kpi.py, ch6_rules.py and the folder ch5_R18 are byte for byte those of CH6-R1.A1.

## CH6-R1.B1.dev3 (25 Nov 2026): the no-action voltage forecast and gate 1b
- ch6_v0fc.py (new): reconstruction of the no-action voltage (inverse of M1) and its forecast.
- ch6_gates_1b.py (new): gate 1b; ch6_gates.py: `1b --part0-deposited --addendum4-deposited`; any exception in
  gates 1b and 1c is recorded before it is raised.
- docs/REGISTRATION_PART0_ADDENDUM4.md (new), to be registered on OSF before gate 1b is scored.
- CH6_RECORD.md: sections 3k (gate 1c, PASS), 3l (the OSF registration, and the correction that nothing had
  been deposited before 24 Nov 19:43), 3m (gate 1b).
- Tests: test_ch6_v0fc.py (new). ch6_vmodel.py, ch6_gates_vmodel.py, ch6_tighten.py and all phase 1 code are
  unchanged.

## CH6-R1.B1.dev4 (25 Nov 2026): planner voltage rows with the reactive response; C5 at run time (development)
- ch6_vrows.py (new), ch6_planner.py (option "reactive", option "simultaneous", throughput term in tier C).
- ch6_c5.py (new), ch6_backoffs_1b.json (new), run_ch6.py --dev-c5.
- Tests: test_ch6_vrows.py, test_ch6_c5.py (new). Phase 1 runs are unaffected: run_ch6.py --run is unchanged.

## CH6-R1.B1.dev5 (25 Nov 2026, development)
- ch6_c5.py: terminal reserve from the TOU forecast; run_ch6.py --dev-c5 smoke7_c4only (C4 with the planner never on).

## CH6-R1.B1.dev6 (25 Nov 2026, development)
- run_ch6.py --dev-c5 D7 (development run over D); CH6_RECORD.md: the dev5 runs.

## CH6-R1.B1.dev7 (25 Nov 2026, development): interfaces I2, I3 and I3F
- ch6_c5.py: cfg "interface" (I1, I2, I3, I3F), "width_mult", "corridor_frac", "tube_tighten". I2 applies the
  plan's EV curtailment and load shed of the current step as floors after C4's decision (adapter _apply). I3
  keeps each battery within +/- w of a nominal energy advanced by the schedule's own command, through the
  adapter's soc_capability (signed bounds), with the planner's energy limits tightened by w and a voltage
  override. I3F is I3 with the floors. With no plan every interface leaves C4 as it is.
- run_ch6.py --dev-c5 ... --interface I1|I2|I3|I3F --width 0|1|2.
- Tests: test_ch6_c5.py, a stand-in corrector; identity with no plan for all four interfaces, the corridor
  held, the nominal equal to the measured energy without a corrector, the override, the floors.
- PV curtailment is not passed to C4 (no actuator in C4, no PV lever in the matrix): CH6_RECORD.md 3q.

## CH6-R1.B1.dev8 (26 Nov 2026, development): services first, a corridor that only restricts, an idle reference
- ch6_planner.py: static "tier_order" ("target_first" default, "services_first").
- ch6_c5.py: cfg "reference" ("idle" default, "tou"), "tier_order" (default "services_first"); corridor bounds
  never below zero; plans record the current step's reference, forecast TOU power, no-action forecast and
  matrix-only planned voltage.
- run_ch6.py --dev-c5 ... --reference idle|tou --tier-order services_first|target_first.
- CH6_RECORD.md 3r: the I3F development run, its diagnosis (D-10 to D-12, M1 at deep undervoltage).

## CH6-R1.B1.dev9 (27 Nov 2026, development): the DNSP envelope (item 2)
- ch6_envelope.py (new): generator, knowledge at each minute, EnvelopeHook (minute layer and the C4E arm),
  compliance; ch6_envelope_R1.json (registered parameters and digests).
- ch6_c5.py: cfg "envelope" (level); the planner built with its envelope rows and given the tightest known
  5-minute value per step; plans record the step's limit, the planned import and the no-action import forecast;
  the no-action import without the one-minute lag.
- run_ch6.py --dev-c5 ... --envelope flexible|tight, --c4-only, --no-voltage-rows.
- test_ch6_envelope.py (new).

## CH6-R1.B1.dev10 (27 Nov 2026, development): import gains, hook margin, planner fallback
- ch6_import_gains.py (new) and ch6_import_gains_R1.json: kW of feeder import per kW of battery, EV and
  demand-response shed, fitted on CH5R17_C4_pv1_src7_w2 (0.966, 0.851, 0.780).
- ch6_planner.py: static "import_gain" in the feeder-head balance (1.0 each by default); a failed tier A or C after
  the tiers above it keeps their plan and reports stopped_at.
- ch6_c5.py: the gains in the no-action import and passed to the planner; the inputs of every failed or stopped
  solve written to cfg "fail_dir".
- ch6_envelope.py: EnvelopeHook(gains, margin_kw); each lever's kW is the import to remove over its gain; the hook
  aims margin_kw below the limit; write_log (one line per acting minute).
- run_ch6.py --dev-c5 ... --gains measured|unit (default measured), --env-margin (default 2 kW); the hook log and
  failure dumps go to the results folder.
- Tests: planner gains and fallback, hook gains, margin and log, gains fit, failure dump.
- Record 3w (D-13 and the basis of the margin).

## CH6-R1.B1.dev11 (28 Nov 2026, development): the evening reserve
- ch6_planner.py: optional static "evening_reserve": rows sum_j e[j,k] + sev_k >= eve_req_k, shortfall priced in
  tier C (eve_cost); output "sev".
- ch6_c5.py: cfg "evening_reserve" {omega_factor, margin_kw} (needs an envelope); _evening builds eve_req and
  eve_cost for the published weekday window from the forecast no-action import and the firm level; plan records
  eve_rows, eve_req_max_kwh, eve_short_max_kwh.
- run_ch6.py --evening-reserve on|off (default off), --eve-omega-factor (default 1.5).
- Tests: planner rows, the requirement and its timing, two simulated days with the reserve.
- Record 3y.

## Record only (28 Nov 2026): CH6_RECORD.md 3z
- The check of deck v9 against B1.dev11; open point D-14 (persistence forecasts in the development builds);
  section 5 updated. No code change.

## Record only (28 Nov 2026): CH6_RECORD.md 3aa and 3ab
- 3aa: the four dev11 runs on D; finding F-3.
- 3ab: the target-first run (cause (d) not supported); the F-3 diagnosis from the files (forecast without material
  bias, 69 % of C4's extra daytime discharge where the plan accepted a shortfall, the L2 rows credit 62 % of M1's
  battery gain); open point D-15; a correction to 3aa (two stopped tier-C plans in the flexible run). Analysis
  scripts outside the repository (b1report/f3_diag.py, f3_v0fc.py, f3_l2gap.py). No code change.

## CH6-R1.B1.dev12 (28 Nov 2026, development): plan trajectories
- ch6_c5.py: static "plan_trajectories" (default off) keeps every solved plan's whole horizon (powers, energies,
  cuts, import, forecast and certified voltages, tier A by step, prices, reserves); write_traj writes them.
- run_ch6.py --plan-traj on|off (default off): <tag>_c5_traj.jsonl.
- Tests: test_trajectories (behaviour unchanged bit for bit; contents checked against the plan records).
- Record 3ac (plan of the energy account), 3ad (its result; finding F-4), 3ae (this build; a revision of 3ad's
  proposal and a correction to 3ab).

## Record only (29 Nov 2026): CH6_RECORD.md 3af
- The dev12 run on D: identical to the dev11 run (first repeat of a C5 run); the trajectories show the plans see no
  same-day need on days the persistence forecast reads high (finding F-5); proposed dev13 (hedged target tier). No code
  change. Analysis scripts outside the repository (b1report/f3_traj.py, f3_traj2.py, f3_dayfc.py).

## CH6-R1.B1.dev13 (29 Nov 2026, development): hedged target tier, plan dumps
- ch6_planner.py: static "hedge": rows VH (target rows raised by beta_hedge), slack sH, tier AH after A and B and
  before C.
- ch6_c5.py: cfg "hedge" {"min_lead_h"} (beta_hedge = the hard rows' lower back-off from min_lead_h on, 0 before);
  cfg "dump_at" (the planner's inputs at listed minutes); trajectories carry A_H and beta_hedge.
- run_ch6.py: --hedge, --hedge-min-lead, --dump-at.
- Tests: planner hedge checks (427 in all); C5 test_hedge.
- Record 3ag (this build; the hedge starts 1 h ahead, decided before any run).

## CH6-R1.B1.dev14 (29 Nov 2026, development): anchor decay of the no-action forecast
- ch6_v0fc.py forecast(tau_h): the anchor offset weighted by exp(-lead / tau_h); default none, as before.
- ch6_c5.py cfg "offset_decay_h"; run_ch6.py --offset-decay.
- Tests: test_offset_decay; test_hedge extended.
- Record 3ah (the dev13 run; the open point of 3af settled offline; finding F-6; open point D-16), 3ai (this build).

## Record only (29 Nov 2026): CH6_RECORD.md 3aj
- The dev14 run on D (S 4,136 kWh; the expectation not met on S and on the open-point plans; the decay removed the
  short-night view and the stopped plans); next, fixed before the runs: I3F with the current planner, and a dev14
  repeat with plan dumps. No code change.

## CH6-R1.B1.dev15 (30 Nov 2026, development): the effectiveness gate
- ch6_c5.py cfg "gate" {"ratio", "n_on", "step_kw"}: each minute, at the previous minute's operating point, each
  battery's M1 gain at the lowest bus against its matrix gain; a battery below the ratio for n_on minutes has its
  discharge capability as C4 reads it (the adapter's _observe) limited to its schedule (falling at C4's ramp); the
  clip at injection, the charge capability, EV and shed untouched. Counts in the summary; write_gate writes
  <tag>_c5_gate.jsonl. Off by default.
- run_ch6.py --gate-ratio, --gate-n-on.
- Tests: test_gate.
- Record 3ak (the I3F run: expectation not met, I1 stays; the dev14 repeat: identical; the dumps; finding F-7;
  the dev15 run fixed before it is made), 3al (this build); open point D-17.

## Record only (30 Nov 2026): CH6_RECORD.md 3am
- The dev15 gate run on D: all six items of the expectation fixed in 3ak met (S 3,714 kWh against 4,136; S with
  bus 17 lowest 566 against 1,159; cost +0.2 %). dev15 with the gate on becomes the development reference. Next:
  the energy account of 3ac and 3ad repeated on dev15, offline.

## CH6-R1.B1.dev16 (30 Nov 2026, development): the shadow-price gate
- ch6_planner.py static "shadow_prices": tier A solved again with linprog for its duals; each battery's price of
  stored energy at the first step (mu_e0), kept when linprog reproduces tier A. The plan is unchanged.
- ch6_c5.py cfg "price_gate" {"ratio", "n_on", "v_need"}: a battery whose value of discharging now (0.95 x the sum of
  its M1 gain over the buses below 224 V) stays below ratio x its price for n_on minutes gets the dev15 gate's
  discharge limit; with both gates on, either test gates. Prices in the plan records, values and prices in the gate
  file, price counts in the summary. Off by default.
- run_ch6.py --price-gate, --price-gate-n-on.
- Tests: planner prices against finite differences of tier A; test_price_gate.
- Record 3an (the energy account on dev15; the decision; the dev16 run fixed before it is made), 3ao (this build).

## Record only (30 Nov 2026): CH6_RECORD.md 3an (freeze rule), 3ap
- The freeze rule for drop B1, added to 3an before the dev16 run's files were read.
- 3ap: the dev16 price-gate run on D; all five items met, S 13 kWh below dev15 (a tie by the smallest effect);
  by the freeze rule dev16 is carried into Part 1b and drop B1 is frozen for its design.

## CH6-R1.B1.dev18 (30 Nov 2026): phase 2 campaign code for registration Part 1b (development build)
- Assembled first as dev17 (not committed) and revised after an independent review (record 3ar): PV scale in C5's
  inverter model, the 25 MVA inverter check, twelve more smoke runs for gate 10, first scoring as verdict, gate 6 (a)
  timing as verdict, disabled planner not complete, barred runs skipped, tools/manifest_diff.py.
- docs/REGISTRATION_PART1B.md: draft of registration Part 1b (record 3aq, 3ar); not deposited.
- ch6_c5.py: campaign options horizon (24 h, no tail), perfect (fc_perfect), planner_alone, k_factor, v_age_min,
  v_noise_sd_v / v_noise_seed; write_hist; plan dumps also carry the planner's exact inputs (pickle) for gate 6 (a).
  Every option off: unchanged behaviour (test_ch6_c5_p1b.test_defaults_unchanged).
- ch6_c5_campaign.py (new): the frozen C5, settings 1 to 4 (battery gates x anchor decay), the phase 2 variants.
- ch6_runs.py, ch6_fortnights.py: the 109 phase 2 runs of Part 1b (178 in all), phase 2 stages, gate windows G7B and SMOKE.
- run_ch6.py: campaign path for C5, C5-NV and C4E; deposit times required (--part1b-deposited, --part2-deposited).
- ch6_state.py, ch6_select.py (c5-setting, c5-target, c5nv-target), ch6_campaign.py (phase 2 stages).
- ch6_gates_p2.py (new): gates 3, 6 (a), 6 (b), 7b, 10. ch6_calib_p1b.py (new): back-offs, gains at 9 and 25 MVA,
  export limit at 25 MVA; check-gate1b reproduces gate 1b's tables. ch6_envelope.py: per_week 0 (no step-down).
- Tests: test_ch6_c5_p1b.py and test_ch6_campaign.py (new); matrix tests updated.
- Campaign runs still need a release build, which is made after the calibrations (Part 1b Section 9).

## Record only (2 Dec 2026): CH6_RECORD.md 3as, 3at; docs/C5_INTEGRATED_DESIGN.md
- 3as: the author's decision to make C5 a fully integrated G2B controller before Part 1b is deposited.
- 3at and docs/C5_INTEGRATED_DESIGN.md: the integrated design, approved with four decisions.

## CH6-R1.B1.dev19 (2 Dec 2026, development): the PV output cap
- ch6_pvcap.py (new): the PV cap hook on PVInterpolator.get_all_pu and get_all_kw (modes plan, identity, test).
- ch6_c5.py cfg "pv_cap" (and "pv_k", "import_gain_pv"): available and delivered PV recorded; with mode plan, PV
  columns (the battery column at each PV bus) and the forecast available PV in the planner, and the plan's curtailment
  of the current step handed over as a cap per PV bus; the withheld PV in the reconstruction, the gates' operating
  point and the no-action import. Off by default: unchanged behaviour.
- ch6_planner.py: PV import gain in the feeder-head row (import_gain "pv", default 1.0).
- ch6_import_gains.pv_gain (0.966 from the registered fit). ch6_kpi.g2b: comfort degree-hours and PV removed.
- ch6_pvprobe.py (new): the PV probe and the P2 scorer. ch6_p1.py (new): the P1 scorer.
- run_ch6.py --pv-cap, --dev-pvprobe.
- Tests: test_ch6_pvcap.py (new).
- Record 3au (this build; the pass marks of P1 and P2, fixed before either is run); design Section 6 corrected.

## Record only (3 Dec 2026): CH6_RECORD.md 3av
- 3av: run R of P1 made; C5's planner is off at 25 MVA, PV x9 in development runs (cfg "pv_scale" not passed by
  run_ch6.dev_c5), so the plan clause of P1 (a) is met trivially; P1 (c), an identity pair at 7 MVA where the planner
  runs, added with its pass mark before either run is made.

## Record only (3 Dec 2026): CH6_RECORD.md 3aw
- 3aw: check P1 passed on five development runs of dev19 ((a), (b) and (c) against the pass marks of 3au and 3av).

## Record and data (3 Dec 2026): CH6_RECORD.md 3ax; ch6_pv_columns_R1.json
- 3ax: check P2 passed at 7 and 9 MVA, PV x1 and failed at 25 MVA, PV x9 on all three PV buses; by the rule of 3au,
  C5 uses the measured PV columns at 25 MVA (a deviation). Diagnosis reported: in matched minutes the PV and battery
  sensitivities agree (median ratio 0.9999); the battery column is a day and night median, and the sensitivity at
  PV x9 falls in the hours with PV.
- ch6_pv_columns_R1.json (new): the P2 verdicts by cell and bus, the probe logs' SHA-256, and the measured PV columns
  (pv_k) for 25 MVA, PV x9.

## Record (3 Dec 2026): CH6_RECORD.md 3ay; design text corrected
- 3ay: the author's four answers on the HVAC lever (measured payback profile; gap of the duration plus 240 minutes;
  the predicted effect of executed HVAC episodes removed from the reconstructed no-action voltage; Enterprise 1
  planned), the facts read before asking (event_traces_v1.csv: the surface's rebound is the 240 minutes after the
  event), and build dev20 specified with its tests and the pass mark of T1, before any of it is built.
- docs/C5_INTEGRATED_DESIGN.md: status line; Section 2.1 payback and gap as corrected in 3ay; Section 6 T1 on the
  dev13 and dev14 dumps.

## CH6-R1.B1.dev20 (3 Dec 2026; development; not released): HVAC events, the HVAC floor and tier T; record 3az and 3ba
- ch6_hvac.py, ch6_hvac_profiles.py, ch6_hvac_payback_R1.json (new): the HVAC lever specified in 3ay (corrections in
  3az: C5 loads the version-5 surface and runs its own Enterprise 1 forecaster; the no-action import also has the
  predicted HVAC change removed). ch6_planner.py static "hvac" and tier T; ch6_c5.py cfg "hvac";
  ch6_import_gains.building_gains; run_ch6.py --hvac. With the option off, dev19 bit for bit.
- test_ch6_hvac.py (new; 93 checks).
- 3ba: check T1 not passed (12 of 14 re-plans stopped at the 60 s budget); dev20 is not used in any run and no release
  is built. Diagnosis and exploration on the seven T1 states (now a development set) reported.

## CH6-R1.B1.dev21 (3 Dec 2026; development; not released until check T1b passes): the HVAC events chosen by relax-and-fix; record 3bb
- 3bb: the author's decision after T1 (relax-and-fix), build dev21 and check T1b with its pass mark, fixed before its
  eight states (one short dev19 dump run on the PC, DEV_C5_smoke7_t1b_dump) are read.
- ch6_planner.py static hvac "method": "relax_fix" (default) or "milp" (dev20's exact cascade, offline comparison
  only). Pass 1 with the event variables in [0, 1]; events at 0.5 or more taken in order of value within the gap rule,
  none if pass 1 does not complete tier T; pass 2 with the events fixed and T left out. One 60 s budget for both.
- ch6_hvac.py, ch6_c5.py: cfg hvac "method"; plan records gain hvac_relax_fix; the summary counts re-plans whose pass 1
  was incomplete.
- test_ch6_hvac.py: test_relax_fix added (102 checks). With the option off, dev19 bit for bit (b1report/offcmp.py,
  four configurations); test_ch6_planner.py 443 checks.
- docs/C5_INTEGRATED_DESIGN.md: status line (dev20 built, T1 not passed, dev21 by the author's decision).

## Record (4 Dec 2026): CH6_RECORD.md 3bc and 3bd; release CH6-R1.B1.dev21
- 3bc: check T1b passed (16 of 16 re-plans within 30 s, median 7.58 s, largest 12.12 s; the exact cascade took the same
  events in all eight states of configuration (ii)); the limit that its states come from a day with almost no
  shortfall. dev21 tagged at 6d4ad0c and released (CH6-R1_B1_dev21.zip, SHA-256 5d9ff095f0b3e975).
- 3bd: the author's choices (four runs on D; check S1 with a pass mark), the runs with their commands, expectations
  E0 to E5 and the pass mark of S1, fixed before any run is made; reading script b1report/dev21_eval.py
  (dcc39b62695f5927).

## Record (5 Dec 2026): CH6_RECORD.md 3be
- 3be: the dev21 development runs on D read by b1report/dev21_eval.py as fixed in 3bd. E0 met (dev21 with its options
  off is dev16 byte for byte on the PC); E1, E3, E4 and E5 met in both pairs; E2 not met in either pair (pass 1's tier
  T returned status 4 in 9 re-plans of F_int and 2 of N_int, one of them 58.40 s); check S1 passed (21 eligible
  events, 66.7 % within band, 100 % with the sign). S fell by 266.3 and 274.0 kWh, all in the responsive load shed,
  with Enterprise 1's payback after its events reported. dev21 is not carried into Part 1b until E2's cause is found.
- Diagnosis D-E2 fixed before its states are read: the author's F_int dump run (nine minutes) and
  b1report/de2_diag.py (94d8408cdc35b76b).

## CH6-R1.B1.dev22 (5 Dec 2026; development; used in runs only if check T2 passes): tier T of pass 1 by milp with a time cap, then interior point; record 3bf
- 3bf: diagnosis D-E2 read (workspace and PC). Tier T's status 4 is HiGHS's dual simplex breaking down on a feasible
  LP that tier AH has already solved within T's tolerance; repeatable on the PC in all nine dumped states; interior
  point solved all nine on both machines. Erratum to 3be (F_int's hash). The author's decision: a time cap on T, then
  interior point. Check T2 (b1report/t2_check.py, 25e47e628b703188) and the dev22 runs on D (E1 to E6, S1) fixed
  before they are run.
- ch6_planner.py: in pass 1 of relax-and-fix tier T gets milp with T_CAP_S (10 s); if it does not end optimal, the
  same LP by linprog "highs-ipm" in the time left, accepted only if optimal, within IPM_ACCEPT (1e-6) of every row and
  bound and not above the incumbent's T value by more than T's tolerance. Stage records keep HiGHS's message when a
  stage does not end optimal and the method of tier T; pass 1's facts gain pass1_T_method.
- ch6_c5.py, ch6_hvac.py: plan records gain stage_detail and stage_seconds; an incomplete pass 1 writes its exact
  inputs (kind pass1, at most 25 per run); the HVAC summary counts tier T solved by interior point.
- With the HVAC option off, dev21 bit for bit (b1report/offcmp.py and offcmp22.py, four configurations).
- test_ch6_hvac.py: test_t_ipm_fallback and test_stage_detail_and_pass1_dumps added; 124 checks.
- test_ch6_c5.py: test_trajectories leaves out every time field of the plan records (stage_seconds among them).

## Record (6 Dec 2026): CH6_RECORD.md 3bg
- Check T2 passed on the PC (nine of nine; tier T by interior point in all nine; re-plans 8.8 to 20.4 s). dev22's runs
  on D made. Evaluation script b1report/dev22_eval.py (a98083d63bfc8b32) fixed before their files are read. The
  author's instruction: analyse, and do not develop the next build yet.

## Record (6 Dec 2026): CH6_RECORD.md 3bh
- The runs labelled dev22 (F_int22, N_int22) were made with dev21's Chapter 6 code: no plan record has dev22's fields
  and N's results file is byte for byte dev21's. Their evaluation therefore does not test dev22; 3bf's expectations
  for dev22 on D stay unjudged. The PC ran about 1.6 times slower than on 4 Dec, and F's re-plan at 5130 ran out of
  its 60 s budget. Evaluation script b1report/dev22_eval_b.py (efc4a767a48e62e2), with a provenance check, fixed
  before any re-run. No new build.

## Record (7 Dec 2026): CH6_RECORD.md 3bi
- dev22's runs on D made again from the dev22 folder (F_int22b, N_int22b); both carry dev22's fields. The F pair meets
  E1 to E6: every re-plan solved with pass 1 complete, the longest 19.70 s; tier T went to interior point in 15
  re-plans, all accepted. N_int22b is invalid: both building twins froze at 00:28 on 7 Dec in the lead-in (EnergyPlus
  socket error -1, the signature of the October network failures), so the N pair and check S1 are not judged. The N
  run is to be made again as NoEnv_C5_dev22_int_b2, its evaluation fixed in 3bi. The PC ran in two speed states, one
  about 1.6 times slower. No new build.

## Record (8 Dec 2026): CH6_RECORD.md 3bj
- The N run made again (NoEnv_C5_dev22_int_b2) is valid: complete, both building twins healthy. The F pair's output
  equals 3bi's. The N pair meets E1, E3, E4, E5 and E6 and not E2: every re-plan with a forecast was solved and pass 1
  completed tier T in each (interior point rescued minutes 4935 and 5115, where dev21 failed), but the re-plan at
  18540 stopped at tier C with HiGHS status 4 in both passes and kept the plan of the tiers above it. Check S1 met
  (21 eligible events, 12 distinct; 67 % within band, all with the predicted sign). By 3bd dev22 is not carried into
  Part 1b until the stop's cause is found; the failure dump is not read. No new build.

## Record (14 Dec 2026): CH6_RECORD.md 3bk
- The work continues in a new chat and workspace from the handover pack of 8 Dec (hashes checked). The author's
  stopping rule: at most one further development build (dev23), only on his request after the diagnosis, changing only
  how a tier's problem is solved, judged once; no dev24; in Part 1b a re-plan that stops at a later tier with the plan
  of the tiers above it kept is a counted event with a limit. An independent review by a separate reviewer agent is
  approved and follows the diagnosis. Diagnosis D-C of the stop at minute 18540 is fixed before its failure file is
  read: the state rebuilt from the failure file and a D-E2 static record with the envelope and evening-reserve flags
  off, script b1report/dc_diag.py (f01b9739a69ce9b3), validity checks and four classes of finding. No new build.

## Record (14 Dec 2026): CH6_RECORD.md 3bl
- Diagnosis D-C: on the PC and in the workspace the stop at minute 18540 is a breakdown of HiGHS on a feasible
  linear programme (class (a) of 3bk); interior point fails there too and presolve off solves it; the plan kept was
  0.0027 above the optimum of tier C's objective. E2 of the N pair stays failed. Erratum to 3bk (102 of the 109 phase
  2 runs have the planner). numpy in the PC's environment was replaced by an installation of scipy-stubs on 14 Dec
  at 15:47 (2.3.0 to 2.5.5) and put back at 18:52; no simulation run was made in between. The author decides on
  dev23 after the independent review, whose brief is fixed in the entry. An open point on scope is recorded: the
  integrated runs used interface I1. No new build.

## Record (15 Dec 2026): CH6_RECORD.md 3bm
- The independent review of the integrated C5 (two blocking findings: S does not count the HVAC lever; the campaign
  code cannot make an integrated run) and what the main session checked of it; most of the fall of S on D is one
  afternoon. The author's decisions: no dev23; a campaign build as a class of its own (wiring and records); an HVAC
  account and an arm with the HVAC lever off in Part 1b; interface I2 tested once; one earlier run made again after
  the restore of numpy. Checks R1 and I2 fixed before their runs, with their evaluation scripts. No new build.

## Record (15 Dec 2026): CH6_RECORD.md 3bn
- Check R1 failed: the repeat of N_off is valid and not identical (S 15.9 kWh lower; first difference at minute
  1446 in the last digit of the responsive load). The numpy put back on 14 Dec was PyPI's build of 2.3.0 with its own
  OpenBLAS; N_off was made with conda-forge's build with MKL. The author installed the original build again from
  conda's cache on 15 Dec at 22:00 and it was verified. Corrections to 3bl and 3bm (PyCharm, not PowerShell; the
  version was put back, not the build). Check R2 (N_off made again under the original build) fixed before its run.
  The I2 run of 15 Dec was made before R1 was evaluated and is set aside unread. No new build.

## Record (16 Dec 2026): CH6_RECORD.md 3bo
- Check R2 met: N_off made again under the original conda-forge build of numpy 2.3.0 is identical to the run of
  4 Dec, byte for byte (results file ec97d592f37e...); the build of numpy was the cause of R1's difference. One clause
  of R2-a (the launcher's line in the console log) could not be checked as written and is recorded as not checked.
  The I2 run is to be made again under that build with new labels and judged by the marks of 3bm. No new build.

## Record (16 Dec 2026): CH6_RECORD.md 3bp
- Check I2 met on the F pair under the original build of numpy: S +6.1 kWh against I1 (smallest effect 172.4), no
  minute below 216 V, cost at equal end state -0.006 %, every re-plan a plan. The floors moved cuts from load shed
  to EV curtailment. The I2 run of 15 Dec (PyPI build) read as a description of the build's effect. I2 becomes C5's
  interface unless the N pair's I2 run, fixed here and made only if the author decides so, fails a mark. No new build.

## Record (17 Dec 2026): CH6_RECORD.md 3bq
- Check I2 met on the N pair: the run with I2 and no envelope is identical to N_int22b2 in its results (the floors
  never acted). Every I2 run made meets J1 to J5, so interface I2 is adopted as C5's interface; the campaign build is
  to pass the plan with I2 and the design document is to be corrected with it. No new build.

## Record (17 Dec 2026): CH6_RECORD.md 3br
- The author's choices A1, B1, C1 and D1 on the proposal of 15 Dec (no change to the controller; limits stated; one
  development run at 25 MVA before Part 1b is final). Runs of one week from now on, for computational cost: read as
  the first week of each window, with the FMU stop of the period kept; a deviation from the deposited Part 1a, to be
  declared in Part 1b. Its consequences for the sealed runs, Part 1a's thresholds and the campaign build are listed.
  No new build.

## Record (17 Dec 2026): CH6_RECORD.md 3bs
- The author's decision on run length, replacing 3br's reading: runs on D log one week; the evaluation windows U1 to
  U5 stay fortnights as Part 1a fixes them, so no deviation from Part 1a arises there. Which week of D is logged is
  left to Part 1b. No new build.

## Record (17 Dec 2026): CH6_RECORD.md 3bt
- The campaign build CH6-R1.B2 specified before it is built: wiring (one-week D window, 25 MVA development cell, the
  integrated levers and I2 in the campaign configuration, a C5 arm with the HVAC lever off, C4R-E, a phase 2 window
  for the first week of D, the design document corrected) and records (provenance and package builds in metadata, a
  guard on the build of numpy, summary keys, exact inputs at a stop, event estimates and solver details in the plan
  record, a timed reference solve). Checks K1 (mock runs, bit identity with dev22) and K2, K3 (one week on D on the
  PC, identity with the first week of the dev22 I2 runs) with their pass marks. Nothing built.

## CH6-R1.B2 (17 Dec 2026): the campaign build, wiring and records only (CH6_RECORD.md 3bt, 3bu)
- Wiring: development keys D7w1 (one week of D) and D25w1 (one week at 25 MVA, PV x9, the cell's measured PV
  columns); window D1W for phase 2 runs on D; in the campaign configuration interface I2 by default, the PV cap and
  the HVAC lever for C5 (variant hvac_off without HVAC), the cell's own PV and building gains at 9 and 25 MVA, and the
  arm C4RE (C4R below the envelope's minute hook). Design document Sections 1, 2 and 2.2 corrected.
- Records: a "ch6" block in a development run's metadata (version, commit, planner hash, options, environment,
  reference solves); the guard checks Python, numpy, pandas, scipy and the conda build of numpy from
  ch6_environment.json; the summary keeps the lever counts; a failure or stop writes the exact inputs (.pkl); each
  chosen HVAC event carries its plan-time estimate; a fixed reference solve is timed at a run's start and end.
- ch6_planner.py unchanged. Tests: test_ch6_b2.py (new); test_ch6_c5.py and test_ch6_campaign.py follow the changes.

## Record (17 Dec 2026): CH6_RECORD.md 3bu
- Build CH6-R1.B2 made (a1cd514); check K1 met (46 mock runtimes in each tree, no file differing); release zip
  CH6-R1_B2.zip (7dc39336996bb8df); the launcher of checks K2 and K3 (run6_k2_k3.py, 87dc13e7e0e72cd5) and their
  evaluation script. Two points for Part 1b found while building.

## CH6-R1.B2.1 (18 Dec 2026): two errors of B2 corrected (CH6_RECORD.md 3bv)
- The measured PV columns are read by bus name into the matrix's bus order (ch6_c5_campaign.measured_pv_k), for D25w1
  and for campaign C5 runs at 25 MVA; B2 passed the stored records as values and such a run would have stopped.
- C4RE: C4R's schedule is installed before the run-time layer wraps the battery schedule (B2 installed it after,
  replacing the wrapper). ch6_state checks C4R's setting for C4RE and asks no planner setting of it.
- The metadata of C4 and C4R campaign runs also records the environment.
- test_ch6_b2.py: the measured columns and the runner's new paths end to end on a stand-in driver (37 checks).

## Record (18 Dec 2026): CH6_RECORD.md 3bw
- CH6-R1.B2.1 released (CH6-R1_B2_1.zip, 0926885100...) and the launcher of checks K2 and K3 (run7_k2_k3_b21.py)
  fixed before the runs. No new build.

## Record (18 Dec 2026): CH6_RECORD.md 3bx
- Checks K2 and K3 met on the PC: one week of D with B2.1 equals the first week of dev22's I2 runs, without and with
  the envelope (all results rows equal; one plan record differs only in the text of a time-limited solver message).
  No new build.

## Record (18 Dec 2026): CH6_RECORD.md 3by
- Run D1 fixed before it is made: one week of D at 25 MVA, PV x9 from B2.1, C4 alone and the integrated C5; marks
  D1-a to D1-c and the decision rule on the PV lever. No new build.

## Record (18 Dec 2026): CH6_RECORD.md 3bz
- Run D1 not met: the development runner does not pass the run's PV scale, so at PV x9 the planner disabled itself at
  its first minute (D1-b: no plan in 768 re-plans); the PV lever was not exercised. The author's decision on the
  rule of 3by is asked. No new build.

## Record (18 Dec 2026): CH6_RECORD.md 3ca
- The author's decisions on 3bz: D1 is made again from a corrected build as a declared second attempt; C5-NV gets the
  integrated levers. Build CH6-R1.B2.2 specified (the development runner passes the PV scale; C5-NV's levers), with
  checks KC1 and KC2 and the second attempt's marks D1-a to D1-e. No new build.

## CH6-R1.B2.2 (18 Dec 2026): two wiring errors of B2 corrected (CH6_RECORD.md 3bz, 3ca)
- run_ch6.dev_c5 passes the run's PV scale to the run-time layer (cfg "pv_scale"), as the campaign does. Under B2 and
  B2.1 a development run at PV x9 (D25w1, smoke25) had its planner disabled at the first minute (run D1, 3bz).
- ch6_c5_campaign.INTEGRATED_ARMS = ("C5", "C5NV"): C5-NV has the HVAC lever and the PV cap, as
  docs/C5_INTEGRATED_DESIGN.md Section 5 sets, so that C5 against C5-NV differs only in the voltage rows.
- test_ch6_b2.py: the stand-in engine takes the run's PV scale and the planner's must equal it; C5-NV with the HVAC
  lever on a simulated day (41 checks).

## Record (19 Dec 2026): CH6_RECORD.md 3cb
- B2.2: KC1 met; KC2 not met by a fault of its script (paths holding the tree's folder); KC2r fixed in its place;
  the release (CH6-R1_B2_2.zip, d06ff092b2...) and the launcher of D1's second attempt recorded. No new build.
