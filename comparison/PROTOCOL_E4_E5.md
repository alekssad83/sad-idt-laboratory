# Protocol E4-E5: checking published numbers, and a fairer comparison

Results: [`RESULTS.md`](../RESULTS.md). The text below is unchanged since the commit made before the runs.

Written 2026-12-22, before Laboratory 1.0 or any other program was run on the E4 data in this project and before the strict settings of E5 were run on the reference sets. Author: Claude (AI), for Aleksei Sadovnikov.

**Known beforehand.** The published answers of E4 are known; that is the point of the test. While writing, only column names, sizes and a few first rows of the E4 files were looked at. The default-setting results of E1 are known. The E5 scripts were tried on one invented five-point series only; there iminuit gave 6 digits and the other ordinary programs 14 to 16. The settings and expectations below were written before that trial and were not changed.

## E4. Can Laboratory check numbers printed by others?

A Poisson regression with one factor, ln μ = a + b·x, is the Laboratory model with t = x, λ = −b, A = eᵃ. If b is positive, t = −x is used, then λ = b.

| Case | Data | n | Published | Method in the source |
|---|---|---|---|---|
| ELEPHANTS | matings and age of male elephants (Poole 1989; Ramsey and Schafer, *Statistical Sleuth*) | 41 | a = −1.58201, b = 0.06869 | Poisson likelihood |
| CRABS | satellites and shell width of horseshoe crabs (Brockmann 1996; Agresti) | 173 | a = −3.30476, b = 0.16405 | Poisson likelihood |
| HOUSEHOLDS | household size and age of head, Philippines (Roback and Legler, *Beyond Multiple Linear Regression*) | 1500 | a = 1.549942, b = −0.004706 | Poisson likelihood |
| XRAY | surviving bacteria after X-rays, in hundreds (Chatterjee and Hadi, *Regression Analysis by Example*) | 15 | a = 5.97316, b = −0.21843 | straight line through ln y |

Links to the pages with the printed numbers: `published/PUBLISHED.tsv`. Third-party files are not copied here because of their licenses; `published/prepare_jobs.py` downloads fixed versions and checks their SHA-256.

The four cases were chosen because the raw data and the printed answer were both openly reachable and one factor was used. They are not a random sample, and no conclusion about published science in general is possible.

| | Expected |
|---|---|
| H4.1 | ELEPHANTS, CRABS, HOUSEHOLDS: the Laboratory values, rounded, equal every printed digit of a and b |
| H4.2 | XRAY: the likelihood estimate of λ differs from 0.21843 by more than the printed standard error 0.00657. This would show an effect of the method, not an error in the book |
| H4.3 | CRABS: χ²/(n−2) is above 2, so the Poisson model fits poorly although every digit is confirmed |
| H4.4 | None of the four jobs is refused |

XRAY uses counts in hundreds. They are not true single counts, so its χ² and any uncertainty have no Poisson meaning; λ is unaffected by the unit.

## E5. The other programs with strict settings

E1 used default settings. That is what most users see, but a careful user can ask for more. The same 20 reference sets, the same digit measure, one fixed strict setting per program:

| Program | Setting |
|---|---|
| R `glm` | `epsilon = 1e-14`, `maxit = 200` |
| statsmodels GLM | `tol = 1e-14`, `maxiter = 200` |
| SciPy | `optimize.root` on the two score equations with exact derivatives, `tol = 1e-14` |
| iminuit | strategy 2, `tol = 1e-8`, exact gradient |
| scikit-learn `PoissonRegressor` | `alpha = 0`, `solver = "newton-cholesky"`, `tol = 1e-14`, `max_iter = 1000` |
| mpmath | root of the score equation with 60 digits |

SciPy, iminuit and mpmath start from the weighted straight line through ln y. If a program fails, the failure is the result; settings are not tuned afterwards.

| | Expected |
|---|---|
| H5.1 | R and statsmodels: at least 13 digits on all level 1-2 sets |
| H5.2 | SciPy and iminuit improve: median at least 10 digits |
| H5.3 | No program working in ordinary 16-digit arithmetic reaches 18 digits |
| H5.4 | mpmath reaches at least 40 digits on at least 18 of 20 sets: high precision is available without Laboratory to anyone who writes a few lines |

## Rules

One run per job. No run is dropped or repeated to get a better result; a rerun is allowed only for a failure of the service or an error in a script, with the reason recorded. Failed expectations are published. The program code is not changed.
