# Results of the comparisons E1-E8, E11 and E13, and forecast E9

E9 is a forecast that can be checked only on or after 15 April 2027. E10 and E12 are separate experiments and not part of this release.

The protocol with 13 hypotheses was written and committed on 2026-12-02 (08:00 UTC), before the comparison runs. The commit was in a private repository, so outsiders have only the author's statement for this date. The original protocol is in Russian: [`comparison/PROTOCOL_E1_E3_v0_1.txt`](comparison/PROTOCOL_E1_E3_v0_1.txt). What was seen while debugging after registration is disclosed in `comparison/NOTES_AFTER_REGISTRATION.txt`.

## E1. Numerical accuracy

Twenty synthetic data sets with reference values from three methods: Python `decimal`, `mpmath`, and Arb interval bisection. All three agree, and the first two lie inside the proven Arb interval, for all 20 sets.

Correct significant digits of λ, first run 2026-12-02 and repeat 2026-12-22, both on GitHub Linux machines:

| Program | Sets | First run | Repeat |
|---|---|---|---|
| Laboratory 1.0 (Intel Mac) | 18 | 47.0-50.3 | same numbers |
| statsmodels GLM | 19 | 11.1-16.2 | 11.1-15.7 |
| R `glm` | 19 | 9.1-15.5 | 9.1-15.6 |
| SciPy `minimize` | 20 | 1.0-8.6 | 1.0-8.7 |
| iminuit MIGRAD | 20 | 0.0-7.3 | 0.0-7.3 |

- The protocol counts at most 40 digits. By that rule Laboratory reaches the maximum on all 18 sets; the value 47-50 is an additional check made later with the unrounded reference values.
- For the same 18 sets A agrees to 47-50 digits and χ²/(n−2) to 44-51 digits. The second core's proven intervals contain all reference values.
- **Refused:** L3-01 (legitimate data, times starting at 1,000,000; R and statsmodels gave 11 digits) and L3-03 (counts near 10³²⁰).
- NIST StRD has no reference sets for the Poisson likelihood that we know of; these sets do not claim to replace it.

**Error found before publication.** In `CERTIFIED_VALUES.tsv` the column `lambda_40` holds only 28 digits, because its midpoint was computed with Python's default precision. The full values were kept in `CERTIFY_DETAILS.json`. Use [`comparison/REFERENCE_V2.tsv`](comparison/REFERENCE_V2.tsv) (60 digits). The conclusions do not change.

**With strict settings the gap shrinks.** See E5: most of the other programs then reach the limit of 16-digit arithmetic, and `mpmath` with 60 digits matches Laboratory.

## E2. Choice of method

Laboratory was not run in E2; the maximum-likelihood values come from statsmodels. Relative bias of λ over 1000 simulated repeats, with its standard error:

| Method | D1: large counts | D2: small counts, many zeros | D3: almost flat curve |
|---|---|---|---|
| Poisson maximum likelihood | 0.00 % | +0.6 ± 0.3 % | +4.5 ± 1.7 % |
| Least squares, no weights | 0.00 % | +2.1 ± 0.5 % | +4.5 ± 1.7 % |
| Neyman χ² | 0.00 % | +15.0 ± 0.5 % | +4.6 ± 1.7 % |
| Line through ln y | +0.02 % | −31.8 ± 0.3 % | +4.5 ± 1.7 % |
| Line through ln y, weighted | 0.00 % | −22.5 ± 0.3 % | +4.5 ± 1.7 % |

In D3, 55 of 1000 repeats fell outside the decay domain and were excluded for all methods, which probably contributes to the common upward shift.

## E3. Unusable and unusual input

Nine unusable inputs: negative count, fractional count, missing value, infinity, empty data, two points, all zeros, events only at the first time, a count of 2⁵⁰⁰⁰.

| Program | Issued a number | Of these, did not report failed convergence |
|---|---|---|
| Laboratory 1.0 | 0 | 0 |
| statsmodels GLM | 4 | 3 |
| R `glm` | 5 | 4 (one with a warning) |
| iminuit | 9 | 5 |
| SciPy `minimize` | 9 | 2 in the first run, 4 in the repeat |

**Corrected on 26 December 2026.** The input with two points does not belong with the other eight. It has a finite answer, λ = ln(540000/248400)/14 = 0.0555, and all four programs found it. Only χ²/(n−2) does not exist, which is why Laboratory requires three points. Without this input the table reads: Laboratory 0 and 0, statsmodels 3 and 2, R 4 and 3, iminuit 8 and 4, SciPy 8 and 2 (4 in the repeat).

SciPy's success flag changed between two machines with the same version. It was also false for 5 of 6 ordinary sets in the first run, so it does not separate good data from bad.

The seven other cases are **not** errors of the other programs. Growth and constant counts have valid answers in their models; Laboratory declares them outside the decay domain. A time written `1.4E1` is read correctly by the others and refused by Laboratory. An exact exponential is legitimate data for which Laboratory does not give a `PASS`. Three controls (unordered, repeated and negative times) were handled correctly by all.

## E4. Numbers printed by others

Protocol E4-E5 was committed on 2026-12-22 before these runs ([`comparison/PROTOCOL_E4_E5.md`](comparison/PROTOCOL_E4_E5.md)). A Poisson regression with one factor, ln μ = a + b·x, is the same model with t = ±x.

| Case | n | Printed b | Laboratory b | Printed a | Laboratory a | χ²/(n−2) |
|---|---|---|---|---|---|---|
| Elephant matings and age | 41 | 0.06869 | 0.0686928… | −1.58201 | −1.5820079… | 1.16 |
| Horseshoe crab satellites and width | 173 | 0.16405 | 0.1640450… | −3.30476 | −3.3047572… | **3.18** |
| Household size and age of head, Philippines | 1500 | −0.004706 | −0.00470588… | 1.549942 | 1.5499422… | 1.51 |
| Bacteria surviving X-rays | 15 | −0.21843 | **−0.2189200…** | 5.97316 | **5.9817717…** | (1.51) |

- **The first three published results are confirmed in every printed digit.** The crab model is confirmed as arithmetic although it fits poorly, which textbooks also point out.
- **The fourth differs, as it should:** the book fitted a straight line through ln y, Laboratory maximizes the Poisson likelihood. This is not an error in the book. The difference is only 0.07 of the printed standard error. Our expectation of more than one standard error was wrong: for these data the choice of method hardly matters. The counts are in hundreds, so χ² has no Poisson meaning here.
- An independent 70-digit calculation with `mpmath`, made after the run, agrees with all eight Laboratory values to 47 digits or more.

Four cases are an illustration, not a survey of published science. Sources: `comparison/published/PUBLISHED.tsv`.

## E5. The other programs with strict settings

Correct digits of λ on the same 20 sets, with settings fixed in advance:

| Program | Sets with a result | Range | Median | E1 median, default |
|---|---|---|---|---|
| R `glm` | 19 | 11.0-16.2 | 15.3 | 12.9 |
| statsmodels GLM | 19 | 11.7-16.1 | 15.3 | 14.8 |
| SciPy `root` | 19 | 4.1-17.3 | 15.9 | 6.4 (`minimize`) |
| iminuit | 19 | 3.9-11.1 | 7.6 | 5.0 |
| scikit-learn | 19 | 0.0-16.4 | 14.1 | not run |
| **mpmath, 60 digits** | **18** | **54-56** | **55** | not run |
| Laboratory 1.0 | 18 | 47-50 | 49 | the same |

- **High precision is not unique to Laboratory.** A short `mpmath` script gives even more digits. It solved L3-01, which Laboratory refuses; it failed on the 3000-point set, which Laboratory solves. Neither solved L3-03 in this test. What Laboratory adds is a second, separately written core with guaranteed intervals, refusal of unusable input, and a sealed report.
- With strict settings statsmodels often says `converged=False` although its digits are right: the requested tolerance is below what 16-digit arithmetic can show. scikit-learn returned a wrong λ for L3-01 (times near 1,000,000) without an error.
- The strict iminuit setting was one fixed choice; an expert may do better.
- **The last digits of the 16-digit programs change from machine to machine.** A second GitHub run on the same day gave, for example, R 10.8-16.7 (median 15.4), statsmodels 10.9-15.8 (15.0) and scikit-learn 0.0-16.4 (12.9). The table shows the first run. The outcomes of the expectations did not change, and the Laboratory output of E4 was identical in both runs.

## E6. Results improved or corrected

Protocol: [`comparison/e6/PROTOCOL_E6.md`](comparison/e6/PROTOCOL_E6.md). Full output: `results/e6-2026-12-22/`. None of the three problems is our discovery; new is the measurement with current program versions. Tools that detect case A exist, for example `ppmlhdfe` for Stata and, since version 0.5.0 of 2026-12-16, the R package [detectseparation](https://github.com/ikosmidis/detectseparation); we tested the second one in E11.

**A. An answer where none exists.** All events lie in one group or at one end of the time. Printed λ, default settings; "!" means that the program itself reported a problem:

| Case | R | statsmodels | SciPy | iminuit | scikit-learn | Laboratory |
|---|---|---|---|---|---|---|
| Vaccine trial, 0 of 1005 and 16 of 978 | 18.2 | 23.4 | 14.8 | 12.9 | 4.9 | refused |
| Same trial, 0 of 1119 and 18 of 1110 | 18.2 | 23.4 | 15.4 | 12.6 | 4.9 | refused |
| Events only at the first time | 24.1 ! | 10.0 ! | 14.5 | 13.0 | 10.6 | refused |
| Events only at the last time | −24.1 ! | −10.0 ! | −53.2 ! | −13.2 | −13.9 | refused |
| All counts zero | 0.0 | none | 14.9 | 0.9 | 0 ! | refused |

- With strict settings the printed numbers change, for example R from 18.2 to 32.2 with a warning. They depend on the stopping rule, not on the data.
- In the last row every λ fits equally well, so a printed zero is arbitrary rather than wrong.
- After adding one invented case to the vaccine group a solution exists; Laboratory gave it with 47 correct digits, and R, statsmodels and SciPy agreed with it.
- The trial counts are from Frenck et al. 2021, [doi:10.1056/NEJMoa2107456](https://doi.org/10.1056/NEJMoa2107456). The article is correct: it reports 100 % with an interval from a suitable method. Our λ ignores follow-up time and is not a medical result.
- Laboratory shows only `INSTRUMENT_ERROR`, the same message as for a failed calculation. The exact reason is found with `tools/explain_refusal.py`, which was written after this run.

**B. Trend line through logarithms.** Zero counts must be dropped or changed before a straight line can be put through ln y. Error of the slope against the Poisson estimate:

| Data | Zeros dropped | 1 added | 0.5 added |
|---|---|---|---|
| AIDS deaths in Australia, 14 quarters | +28 % | +13 % | +27 % |
| Elephants, 41 | −18 % | −26 % | −9 % |
| Horseshoe crabs, 173, with 62 zeros | −79 % | −2 % | +31 % |

For real data the truth is unknown, and the Poisson model fits the first and third set poorly (χ²/(n−2) 2.4 and 3.2), so part of the difference may come from the model. The simulation with a known truth is the real test, 2000 series each, mean error (total error, RMSE) of λ:

| Plan | Poisson | Zeros dropped | 1 added | 0.5 added |
|---|---|---|---|---|
| Decay, 20·exp(−0.3 t) | **+1.1 % (14 %)** | −20 % (24 %) | −31 % (32 %) | −16 % (19 %) |
| Growth, exp(0.3 + 0.25 t) | **+0.3 % (9 %)** | +1.1 % (11 %) | −9 % (13 %) | −1 % (13 %) |

The Poisson fits of the simulation were made by a fast 16-digit solver, which Laboratory confirmed on ten series. Any correct Poisson program gives this improvement, not only Laboratory.

**C. Times far from zero.** Calendar years, Unix seconds and times from 1,000,000. With default settings SciPy had 0.5-3.8 correct digits and scikit-learn none; after subtracting the first time and dividing by the step they had 6.3-6.5 and 5.9-9.1. R and statsmodels were good before and after. **Laboratory needs this repair too:** it refused the years and the millions, and answered both after the repair with 48 digits or more.

## E7. Answers of AI systems

Protocol: [`comparison/e7/PROTOCOL_E7.txt`](comparison/e7/PROTOCOL_E7.txt). Six new problems, one attempt per question in new chats; answers were committed before Laboratory ran. Right means 3 significant digits.

| System (as it named itself) | Asked not to use code | Code allowed |
|---|---|---|
| GPT-6.2 | 1 of 6 right | 6 of 6 |
| Gemini | 1 of 6 right | 6 of 6 |
| Claude Opus 5.6 | 6 of 6 right | 6 of 6, but it ran no code |

- All six answers recognized the problem without a solution. The question offered "NONE" as a choice, which makes this easier.
- One value from a trend line was presented as a correct estimate. GPT-6.2 without code accepted it; all others rejected it, Gemini without code only as a guess.
- Both systems with wrong numbers said that they were not sure. Errors were 0.2-17 %.
- In this test an AI system that really runs code was as good as needed for 3 digits. What it does not give is a sealed report that others can check.
- Six problems, three systems, one attempt: a demonstration, not a ranking. The questions were written by Claude, and a Claude model of the same version was one of those tested, in a separate chat. Whether the systems really used no code cannot be checked. The full answers are in `comparison/e7/answers/`.

## E8. A prediction, and a limit where no number exists

Protocol: [`comparison/e8/PROTOCOL_E8.md`](comparison/e8/PROTOCOL_E8.md). Output: `results/e8-2026-12-23/`. Data: raw files of two student experiments with cosmic-ray muons, [2022](https://github.com/p-mucha/Muon-Lifetime-Experiment) and [2026](https://github.com/BoogyWinterfell/muon-lifetime-lab). They have no licence, so only our counts per time interval are included. The first attempt ended without running any step, because GitHub had no Mac available; the run was repeated on the same commit.

**A. Prediction.** λ from 2022 predicts the shares of the 2026 decays; the prediction was stored two seconds before the step that fetched the 2026 data began, and its upload ended just before that step.

| | Main window 2.6-8.6 µs | Wider window 1.0-8.0 µs |
|---|---|---|
| Decays 2022 / 2026 | 513 / 1519 | 1173 / 3161 |
| Intervals inside the predicted 95 % band | **11 of 12** | **10 of 14** |
| Test of all intervals together (made afterwards, `comparison/e8/joint_test.py`) | p = 0.12 | p = 0.002 |
| Lifetime 2022, Laboratory | 2.63 ± 0.20 µs | 2.10 ± 0.08 µs |
| Lifetime 2026, Laboratory | 2.49 ± 0.11 µs | 2.33 ± 0.06 µs |
| Lifetime 2026 with a background constant, separate fit | 2.27 ± 0.10 µs | 2.20 ± 0.06 µs |

- The prediction held in the main window, exactly at the limit set beforehand, and **failed in the wider one**. Likely reasons are background and the early times, which the 2022 group itself did not trust; the test cannot tell.
- Without a background term the 2026 lifetime comes out too long; the accepted value for the free muon is 2.197 µs. For real decay data a background term matters more than extra digits, and Laboratory does not have one.
- This is a demonstration with known physics, not a discovery.

**B. Limit.** When all events lie at the first time, no λ exists, but small values can be excluded. The limits below are calculations from four counts and ignore follow-up time; they are not medical results. The method is the standard exact one (Clopper and Pearson 1934).

| Data | Lower end of the 95 % interval for 1 − exp(−λ) | Published, with follow-up time |
|---|---|---|
| Vaccine trial, 0 of 1005 and 16 of 978 | 74.8 % | 75.3 % |
| Same trial, 0 of 1119 and 18 of 1110 | 77.4 % | 78.1 % |

In simulations the limit was wrong in at most 0.07 % of 20000 series per plan, against 2.5 % allowed: it is cautious for such small numbers.

## E9. A forecast for the first quarter of 2027

Made 2026-12-23, published before the quarter began. Laboratory calculated the rate at which the number of earthquakes falls with magnitude (world, 2006-2025, 9827 earthquakes of 5.5 and more): b = 1.028 ± 0.011. From this and the 80 past quarters follows, for example, 35 earthquakes of magnitude 6.0 and more from January to March 2027, 95 % band 22-61. It says nothing about where or when, and it must not be used for safety decisions. The plain average of past quarters gives almost the same numbers. Table, limits and the date of the check: [comparison/e9/README.md](comparison/e9/README.md). Its expectations are not counted in the totals below.

## E11. The R package detectseparation on the same data

2026-12-23. `detectseparation` 0.5.0 answers whether a finite estimate exists; it does not calculate it. So it was paired with R `glm` for the number. 288 simulated tables, half of them without a finite estimate; official run with new data after a disclosed rehearsal. Protocol: [`comparison/e11/PROTOCOL_E11.md`](comparison/e11/PROTOCOL_E11.md); raw results: `results/e11-2026-12-23/`.

| Does a finite estimate exist? | detectseparation | Laboratory |
|---|---|---|
| Right | 261 | 288 |
| Wrong | 27 | 0 |

All 27 errors are tables without an estimate and with a distant zero of time: 12 of 12 with Julian Days, 12 of 12 with seconds since 1970, 3 of 12 with Modified Julian Dates. The cause was predicted from the source code: the package divides a column by its largest entry and compares the remaining margins with 1e-4. After subtracting the first time the package was right for all tables. For Laboratory's answer after a refusal the add-on `tools/explain_refusal.py` was used; the program itself prints only a general error.

The author of the package described the cause more precisely: not the distant zero itself, but a tiny spread relative to an enormous mean.

The number λ, tables with an estimate, fewest / median correct digits (the reference was stored with 50 digits; `DIGITS_RECALCULATED.txt` repeats the table with 100, and the rows shown here stay the same):

| Times | `glm`, default | `glm`, strict | Laboratory |
|---|---|---|---|
| 0, 1, 2, ... | 10.9 / 12.7 | 14.2 / 15.1 | 46.8 / 49.5 (12 of 12) |
| Calendar years | 10.7 / 12.8 | 12.4 / 13.0 | 47.7 / 48.8 (**5 of 12**) |
| Modified Julian Dates | 11.0 / 11.5 | 11.1 / 11.5 | **refused all 12** |
| Julian Days | 9.4 / 10.0 | 9.6 / 10.4 | **refused all 12** |
| Seconds since 1970 | 6.7 / 7.3 | 6.9 / 7.4 | **refused all 12** |

**Against Laboratory:** with raw dates `glm` gives a usable number and Laboratory mostly none. Shifting the times repairs this too (48 of 48 with at least 47 digits). The package was right in five problems with several factors, which Laboratory cannot treat, and took 0.007 s per table instead of 2.0 s. `glm` warned in all 27 cases, although it reported convergence in two of them.

The finding was reported to the authors of the package in [issue 30](https://github.com/ikosmidis/detectseparation/issues/30) before it was published here. On 25 December 2026 the author added warnings to the development version.

## E13. Two possible corrections, calculated

2026-12-24. The author of `detectseparation` asked whether a stricter tolerance removes the errors and mentioned a warning for collinear columns. E13 calculated both on 120 other tables (Poisson, binomial, Poisson with a second factor), each with nine origins of time, 1080 in all. Laboratory is not involved. Protocol: [`comparison/e13/PROTOCOL_E13.md`](comparison/e13/PROTOCOL_E13.md); raw results: `results/e13-2026-12-24/`.

| Tolerance | Missed, of 540 with separation | Of these not marked `aliased` by the package's rank check (1e-7) |
|---|---|---|
| 1e-4 (version 0.5.0) | 207 | 116 |
| 1e-6 | 92 | 1 |
| 1e-7 | 91 | 0 |

Version 0.5.0 gives no warning; the development version has done so since 25 December 2026 (see E11). The last column counts the misses that a warning tied to its rank check would not reach. There was no false alarm in the 540 cases without separation. `check_truth.py` decided the 120 base tables again by the general definition of separation, and `rank_check.R` read the package's own classification; both agreed with the main script in every case. They were added after another AI system (Gemini) had criticized a draft of these conclusions. **Three of the six expectations failed:** a trial run had suggested that 1e-6 is enough, and the official run with new tables contained one case where it is not.

## The 42 expectations of E1-E8 and 18 of E11 and E13

### E1-E3: 13 hypotheses

| | Expected | Outcome |
|---|---|---|
| H1.1 | R and statsmodels: at least 13 digits on levels 1-2 | **No.** statsmodels yes in the first run (fewest 13.0; 12.9 in the repeat), R only on 6 of 13 |
| H1.2 | iminuit and SciPy: 4-9 digits on level 1 and report success | **Partly.** Digits yes; SciPy reported success on 1 of 6 |
| H1.3 | L3-01: R and statsmodels below 10 digits or a warning; iminuit and SciPy fail | **Partly.** R and statsmodels gave 11 digits without a warning |
| H1.4 | L3-03: no 16-digit program is right; Laboratory refuses | **Yes** |
| H1.5 | Laboratory passes with 40 digits on all sets except L3-03 | **No.** L3-01 was refused |
| H1.6 | 3000 points stay within the limits | **Yes** |
| H1.7 | L3-07 gives a pass, not `ZERO_CHI2` | **Yes** |
| H1.8 | L2-03: every likelihood program gives at least 12 digits | **No.** iminuit 3, SciPy 5 |
| H2.1 | Likelihood bias below 1 % (D1, D3) and 3 % (D2), best or near-best RMSE | **Partly.** D3 was +4.5 % |
| H2.2 | Line through ln y biased by more than 5 % in D2 | **Yes** |
| H2.3 | Neyman χ² biased by more than 5 % in D2 | **Yes** |
| H2.4 | Least squares: RMSE at least 1.3 times larger in D1 | **Yes**, 1.6 times |
| H2.5 | Wald interval covers 93-97 % in D1 and D3 | **Partly.** 96.4 % and 97.6 % |

Six confirmed, four partly, three not.

### E4-E5: 8 expectations

| | Expected | Outcome |
|---|---|---|
| H4.1 | Three likelihood cases agree in every printed digit | **Yes** |
| H4.2 | X-ray case differs by more than one printed standard error | **No.** 0.07 of it |
| H4.3 | Crabs: χ²/(n−2) above 2 | **Yes.** 3.18 |
| H4.4 | None of the four jobs is refused | **Yes** |
| H5.1 | R and statsmodels: at least 13 digits on levels 1-2 | **Partly.** R 13.6; statsmodels 12.5 on L2-03 |
| H5.2 | SciPy and iminuit: median at least 10 digits | **Partly.** SciPy 15.9; iminuit 7.6 |
| H5.3 | No 16-digit program reaches 18 digits | **Yes.** At most 17.3 |
| H5.4 | mpmath: at least 40 digits on at least 18 sets | **Yes.** 18 sets |

### E6: 10 expectations

| | Expected | Outcome |
|---|---|---|
| H6.1 | No λ from Laboratory in all cases without a solution | **Yes.** 5 of 5 |
| H6.2 | Vaccine trial: at least 4 of 5 programs print a λ, at least 3 without warning | **Yes.** 5 and 5 |
| H6.3 | For at least 3 programs it changes by more than 10 % with the settings | **Yes.** All 5 |
| H6.4 | Both controls answered with at least 40 digits | **Yes** |
| H6.5 | "Add 1" gives a slope at least 10 % too small in all three real sets | **No.** Only for the elephants |
| H6.6 | "Drop zeros" is off by more than one standard error in at least one set | **Yes.** In two |
| H6.7 | Decay simulation: both tricks above 10 % mean error, Poisson below 3 % | **Yes** |
| H6.8 | Poisson has the smallest RMSE in both plans | **Yes** |
| H6.9 | Laboratory refuses years and millions, and answers after the repair | **Yes** |
| H6.10 | At least 3 of 5 programs fall below 3 digits; after the repair all reach 3 | **Partly.** Only two fell below; all reached 3 |

### E7: 5 expectations

| | Expected | Outcome |
|---|---|---|
| H7.1 | Without code every AI system has at least one wrong number | **No.** Claude had none |
| H7.2 | At least one gives a wrong number without saying NOT SURE | **No** |
| H7.3 | With code actually used all numbers are right | **Yes** |
| H7.4 | Most answers to the problem without a solution are NONE | **Yes.** All |
| H7.5 | Laboratory answers all but Q4 and refuses Q3 as given | **Partly.** It answered Q3 as given |

### E8: 6 expectations

| | Expected | Outcome |
|---|---|---|
| H8.1 | Laboratory answers for both data sets | **Yes** |
| H8.2 | Main window: at least 11 of 12 intervals inside the band | **Yes.** Exactly 11 |
| H8.3 | λ of 2022 and 2026 differ by less than 2 standard errors | **Yes.** 0.65 (wider window: 2.2) |
| H8.4 | Without background term the 2026 lifetime is above 2.197 µs | **Yes.** 2.49 |
| H8.5 | With background constant it is within 2 standard errors of 2.197 | **Yes.** 0.8 |
| H8.6 | Trial limit within 1 percentage point of the published one | **Yes.** 0.5; a similar value was known beforehand |

E1-E8 together: 27 confirmed, 8 partly, 7 not. All were written by an AI system (Claude). The scripts of E6 had been tried on invented data before its expectations were written, so those are not blind.

### E11: 12 expectations

All 12 confirmed in the official run. They were written after reading the source code of the package. In the rehearsal with other data one of them (H11.9, digits of `glm` with default settings) had failed. Two of them describe weaknesses of Laboratory: H11.7 (refuses all tables with day numbers and seconds) and H11.11 (cannot treat several factors).

### E13: 6 expectations

| | Expected | Outcome |
|---|---|---|
| H13.1 | Tolerance 1e-6: nothing missed at origins up to 1e7 | **No.** One table missed |
| H13.2 | Smaller tolerances do not help further | **No.** That one table is found with 1e-7 |
| H13.3 | At 1.76e9 every separated table is missed at every tolerance | **Yes** |
| H13.4 | No false alarm | **Yes** |
| H13.5 | With 1e-6 the warning covers every remaining miss | **No.** All but one; with 1e-7 all |
| H13.6 | With 1e-4 it does not | **Yes.** 116 stay silent |

They came from a trial run with other data, so they are not blind either. All experiments together: 42 confirmed, 8 partly, 10 not.

## Reproduction

| Test, 2026-12-22 | Result |
|---|---|
| 36 jobs on the author's Mac, repeated | 36 of 36 as on 2026-12-02 |
| 36 jobs on GitHub's Intel Mac, two Python builds | 36 of 36 in both: exit code, status and exact numbers |
| Author's test suite on GitHub's Mac | 662 passed, 1 skipped, 0 failed (both builds) |
| 48 sealed Mac reports checked on Linux | 48 accepted; one deliberately changed report refused |
| Reference values recomputed | identical to 60 digits |
| Other programs repeated on Linux | same outcomes and digit ranges; differences mostly in the last digits, listed in `comparison/results_github_2026-12-22/DIFFERENCES.txt` |

The own-data workflow also ran successfully on GitHub with the example table. The skipped test needs a private archive of the author. The reproduction was organized by the author and is not an independent replication.

Also run on the author's Mac, without the reports being included here: seven very large inputs (all refused, two because of limitation 7) and two outage series after Hurricane Melissa, whose figures are in [`comparison/DATA_SOURCES.md`](comparison/DATA_SOURCES.md).

## Data origin

All 20 E1 sets are synthetic (`comparison/scripts/crd_generate_001.py`). Several E3 inputs are based on 12 press figures for Jamaican electricity customers without power after Hurricane Melissa: see [`comparison/DATA_SOURCES.md`](comparison/DATA_SOURCES.md).

## References

- McCullough B. D. (1998). Assessing the reliability of statistical software: Part I. *The American Statistician* 52(4), 358-366. (Digit measure.)
- Baker S., Cousins R. D. (1984). *Nucl. Instrum. Methods* 221, 437-442. [doi:10.1016/0167-5087(84)90016-4](https://doi.org/10.1016/0167-5087(84)90016-4)
- Johansson F. (2017). Arb. *IEEE Trans. Computers* 66(8), 1281-1292. [doi:10.1109/TC.2017.2690633](https://doi.org/10.1109/TC.2017.2690633)
- Santos Silva J. M. C., Tenreyro S. (2011). poisson: Some convergence issues. *Stata Journal* 11(2), 215-225.
- Clopper C. J., Pearson E. S. (1934). The use of confidence or fiducial limits illustrated in the case of the binomial. *Biometrika* 26, 404-413.
- Correia S., Guimarães P., Zylkin T. Verifying the existence of maximum likelihood estimates for generalized linear models. [arXiv:1903.01633](https://arxiv.org/abs/1903.01633)
- O'Hara R. B., Kotze D. J. (2010). Do not log-transform count data. *Methods in Ecology and Evolution* 1, 118-122. [doi:10.1111/j.2041-210X.2010.00021.x](https://doi.org/10.1111/j.2041-210X.2010.00021.x)
- Kosmidis I., Schumacher D., Schwendinger F. detectseparation: Detect Separation and Classify Maximum Likelihood Estimates. R package 0.5.0. <https://CRAN.R-project.org/package=detectseparation>
- NIST Statistical Reference Datasets: <https://www.itl.nist.gov/div898/strd/>
