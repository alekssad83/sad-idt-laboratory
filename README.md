# SAD-IDT Laboratory 1.0.0

**A command-line checker for one well-defined calculation: the Poisson maximum-likelihood fit of exponential decay to count data, μ(t) = A·exp(−λt).** It either returns λ, A and χ² computed by two separately implemented numerical cores that agree to dozens of digits, or it refuses.

Research release. Author: Aleksei Sadovnikov ([ORCID 0009-0002-2167-8737](https://orcid.org/0009-0002-2167-8737)), independent researcher, Jamaica. License: Apache-2.0.

> **`PASS` means that the arithmetic was completed as specified. It does not mean that the model fits your data.** Always read χ²/(n−2). In our own test, real data with χ²/(n−2) = 2854 also returned `PASS`.

## What it is good for

- refusing data for which no λ exists, where other programs print one;
- checking a λ, or a published Poisson regression with one factor, against an exact calculation;
- producing reference values for testing statistical software;
- keeping a sealed report in which a later change is detected, provided that you keep the checksum of the seal somewhere else.

## What it is not

- Not certified and not scientifically validated: every report says `NOT_CERTIFIED`, `verified=false`.
- Not a general fitting package: one model, no background term, no uncertainties of λ and A.
- Not evidence for or against any physical theory, including the author's own.
- Not a replacement for R, statsmodels, SciPy or iminuit. For most work their precision is more than sufficient.

## Main results

Reference values: 20 data sets computed by three independent methods (decimal, mpmath, and proven intervals in Arb).

| Program (default settings) | Sets with a result, of 20 | Correct significant digits of λ |
|---|---|---|
| **Laboratory 1.0** | 18 (2 refused) | **at least 40; 47-50 in an additional check** |
| statsmodels 0.15.0 GLM | 19 | 11-16 |
| R 4.6.2 `glm` | 19 | 9-16 |
| SciPy 1.18.1 `minimize` | 20 | 1-9 |
| iminuit 2.33.0 MIGRAD | 20 | 0-7 |

The other programs calculate in 16-digit arithmetic and were never meant to give 50 digits. The comparison shows how far a printed number can be trusted, not which program is better science. One of the two refused sets was legitimate data that R and statsmodels handled with 11 correct digits.

On eight unusable inputs (negative counts, missing values, empty data and so on) Laboratory issued no estimate. statsmodels issued a number in 3 of the eight cases, R in 4, SciPy and iminuit in all 8, often but not always with a sign of failure. For two points only, a ninth case, the others gave the correct λ; Laboratory refuses, because it requires at least three.

**Reproduced on another machine.** On 2026-12-22 all 36 test jobs gave the same exit codes, statuses and exact numbers on GitHub's Intel Mac (macOS 15.8.3, two Python builds) as on the author's Mac (macOS 13.7.8). The author prepared that run; no independent person has repeated it yet. If you do, please open an issue.

**A false answer avoided.** In a published vaccine trial 0 of 1005 vaccinated adolescents and 16 of 978 given a placebo fell ill. For such data the likelihood has no maximum, so no finite λ exists. With default settings and without any warning, scikit-learn printed 4.9, iminuit 12.9, SciPy 14.8, R 18.2 and statsmodels 23.4. Laboratory refused, and `tools/explain_refusal.py` shows its reason: `NO_FINITE_MLE`. The article itself is correct. The effect is known in the literature; we measured it in current versions. For models with several factors use a specialized tool, for example the R package [detectseparation](https://github.com/ikosmidis/detectseparation), which covers Poisson models since version 0.5.0 (December 2026).

**A problem found in another program.** We compared Laboratory with `detectseparation` 0.5.0 on 288 tables. When time was written as a day number or in seconds since 1970, the package missed 27 cases without a finite estimate; after subtracting the first time it was right everywhere. We reported this in [issue 30](https://github.com/ikosmidis/detectseparation/issues/30); its author thanked for the report and on 25 December 2026 added warnings to the development version. Laboratory gave no wrong answer, but with such times it also refused to give the number λ in 43 of 48 solvable tables, among them 7 of 12 with calendar years. The package handles several factors, which Laboratory cannot, and is far faster.

**Answers of AI systems checked.** Three AI chat systems got six new problems. Without code, two of the three had five of six wrong and the third had all right. With code, both systems that ran code were right everywhere. One system, without code, accepted a wrong value as correct. Six questions and one attempt each: a demonstration, not a ranking.

**A prediction tested on real data.** From raw muon decay times measured by one student group in 2022, Laboratory's λ predicted how the decays of another group in 2026 would be distributed; the prediction was stored before the 2026 data were fetched. In the main time window 11 of 12 intervals fell into the predicted 95 % bands. In a wider window that includes early times only 10 of 14 did, so the simple model fails there. Laboratory has no background term.

**A limit where no number exists.** For the vaccine data above, `tools/lower_limit.py` adds: the lower end of the 95 % interval for the reduction of risk is 74.8 %. This is a calculation from the four counts that ignores follow-up time, **not a statement about how well the vaccine works**; the article, which uses follow-up time, gives 75.3 %.

**Published numbers checked.** Three textbook Poisson regressions (elephants, horseshoe crabs, Philippine households) were confirmed in every printed digit. A fourth, a classic X-ray experiment fitted by another method, gave a slightly different value, as expected from the method.

**What is not unique.** With strict settings R, statsmodels and SciPy reach about 15 digits, and a short `mpmath` script reaches 55. Poisson regression in R also avoids the errors of a trend line through logarithms. Laboratory's point is not the number of digits alone but two separately written cores, refusal of unusable input and a sealed report.

Details, including the expectations that failed: [RESULTS.md](RESULTS.md).

## Try it

**Without a Mac.** Fork this repository, enable Actions in your fork, open *Actions → run-my-data → Run workflow*. To use your own numbers, first add a CSV file with the header `t,y` to `my-data/`. In a public fork your data and results are visible to everyone.

**On an Intel Mac** with Python 3.12 or newer:

```bash
bash addon/setup_lab.sh /path/to/python3.12 "$HOME/lab10"
python3 tools/csv_to_job.py my-data/example.csv "$HOME/job.json" --unit day
"$HOME/lab10/lab" run "$HOME/job.json" --report-root "$HOME/my-report"
"$HOME/lab10/lab" verify "$HOME/my-report"
python3 tools/show_result.py "$HOME/my-report"
```

Apple Silicon, Linux and Windows are not supported for `lab run`. `lab verify` also worked on Linux in our tests. More: [INSTALL.md](INSTALL.md).

**Privacy.** Every report contains your computer's name, folder paths and user ID numbers (`run_meta.json`, `execution_log.json`). Look at them before you share a report.

## What is in this repository

| Path | Content |
|---|---|
| `idt-lab/` | The program: 51 unchanged files of the author's internal commit `52862fef…a8fae`. Package name and number inside: `idt-lab` 0.1.0. |
| `addon/` | Installer and runtime-profile helper, written for this release. Not part of the originally tested program. |
| `comparison/` | Protocols, data, scripts and raw results of the comparisons. |
| `expected/`, `results/` | Results on the author's Mac and on GitHub. |
| `tools/`, `my-data/` | Scripts for repeating the tests and using your own data. |

"Laboratory 1.0.0" is the name of this release. The package inside keeps its original number 0.1.0, because changing it would change the tested code. The README inside `idt-lab/` is the original internal document. Its statements about release authorization describe the status before this publication.

## Please read

- [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md)
- [AI_USE.md](AI_USE.md): developed jointly by the author, as source of the idea, chief controller and orchestrator, with ChatGPT, Claude, Claude Code and Codex. The AI systems wrote the code.
- [RELEASE_CHECK.md](RELEASE_CHECK.md): what a check by another AI system found before the release
- [HISTORY.md](HISTORY.md): dates of the first comparisons
- [CHANGELOG.md](CHANGELOG.md), [NOTICE](NOTICE), [CITATION.cff](CITATION.cff)
