# Protocol E8: a prediction about muon decay, and a limit where no number exists

Results: [`RESULTS.md`](../../RESULTS.md). The text below is unchanged since the commit made before the run; the folder was called `e8/` then, and `e8/limit.py` is now `tools/lower_limit.py`.

Written 2026-12-23, before any fit or histogram was made of the data below. Author: Claude (AI), for Aleksei Sadovnikov. Program: Laboratory 1.0, code unchanged (commit 52862fe).

**Known beforehand.** File format, number of rows, number of short intervals (1970 and 6155 below 20 microseconds) and running time of both data sets. From the README of the 2022 set: its authors used only times above 2.52 microseconds, because the gain of their detector was unstable below, and reported 2.2 +- 0.3 microseconds. The accepted lifetime of the free muon, 2.197 microseconds. The trial limit in part B had been calculated by hand with follow-up time (75.25 %, article 75.3 %). The scripts were tested on invented data only, except for the simulation in part B: its result had been seen (the limit was wrong in at most 0.07 % of the series), so it is a check and not an expectation. The low error rate means that the limit is cautious for such small numbers.

## A. Prediction

- **2022 set:** four files, github.com/p-mucha/Muon-Lifetime-Experiment.
- **2026 set:** the "Real Measurement" file, github.com/BoogyWinterfell/muon-lifetime-lab.

Both are raw files of student experiments with cosmic-ray muons: time between two signals in nanoseconds; values of 40000 and more mean that no decay was seen. The repositories have no licence, so the files are fetched at fixed commits and not copied here.

1. Count the 2022 decays in 12 bins of 0.5 microseconds from 2.6 to 8.6. Laboratory gives lambda.
2. From this lambda alone predict which share of the 2026 decays falls into each bin, with 95 % bands that include the uncertainty of lambda and the random scatter (20000 simulated repetitions, seed 20261223). The prediction is uploaded **before** the 2026 set is fetched. Only its total number of decays is taken from the 2026 set.
3. Count the 2026 decays, compare, and let Laboratory calculate their lambda.
4. Second analysis, same steps, 14 bins from 1.0 to 8.0 microseconds. It is reported, but the expectations refer to the first.
5. Laboratory has no background term. For information the background per bin is estimated from 12 to 20 microseconds, where hardly any muons are left, and lambda is fitted again with this constant added. This fit is made by `e8/muon.py`, not by Laboratory.

Some muons are captured by nuclei, which shortens the average lifetime in matter by a few percent. No correction is made.

## B. A limit where no number exists

If all S events lie at the first time, no finite lambda exists, but small values can be excluded. Given S, the probability of this outcome is (n0 / sum of exp(-lambda (t - t0)))^S, n0 = number of rows at the first time. The lambda at which it equals 2.5 % is an exact lower limit (one side of a two-sided 95 % interval). The method is standard (Clopper and Pearson 1934). `e8/limit.py` applies it only after Laboratory has reported `NO_FINITE_MLE`.

Cases: the two rows of the vaccine trial from E6 and the invented ONLY_FIRST. Error rate: 20000 simulated series in each of six plans.

## Expectations

| | Expected |
|---|---|
| H8.1 | Laboratory answers for both data sets |
| H8.2 | At least 11 of the 12 bins of 2026 lie inside the predicted 95 % band |
| H8.3 | lambda of 2022 and 2026 differ by less than 2 standard errors |
| H8.4 | Without a background term the 2026 lifetime comes out longer than 2.197 microseconds |
| H8.5 | With the background constant the 2026 lifetime is within 2 standard errors of 2.197 |
| H8.6 | Trial row 1: the limit is within 1 percentage point of the published 75.3 %, although follow-up time is ignored |

A failed prediction is published like a successful one. It can come from the background, from the detectors or from the model; this test cannot tell which. One run; a rerun only for a failure of the service or an error in a script, with the reason recorded.
