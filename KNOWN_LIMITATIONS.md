# Known limitations of Laboratory 1.0.0

These apply to the code in `idt-lab/` (commit `52862fe`). They are recorded, not fixed, so that the published code stays the code that was tested.

## Meaning of the result

1. **`PASS` says nothing about model fit.** There is no warning when the scatter is larger than Poisson counting allows. Real power-outage counts after Hurricane Melissa returned `ORDINARY_PASS` with χ²/(n−2) = 2854 and 6661. The numbers were computed correctly; the model does not describe those data.
2. **No standard errors** of λ and A are given. Fifty digits describe the evaluation of the formula, not how well the data determine λ.
3. **One model only:** a single exponential with independent Poisson counts and λ ≥ 0. No background, dead time, weights or growth.
4. **The two cores are not fully independent.** They were implemented separately, but follow one specification and share the input admission step. The program itself therefore reports their agreement as `NOT_DEMONSTRATED` (`ADD1_NOT_CLOSED`) even when the run ends with `ORDINARY_PASS`.
5. **Not certified.** `verified=false`; the second core (R2) is non-normative.

## Data it refuses although an answer exists

6. **A larger than about 1.8·10³⁰⁸.** This can happen with ordinary counts when times start far from zero, because A is the value at t = 0 (set L3-01, times from 1,000,000). Both cores finish, then the final layer refuses. Shifting the time origin avoids it and leaves λ unchanged. In E11 this happened with 7 of 12 tables with calendar years and with all 36 tables with day numbers or seconds since 1970.
7. **Counts around 10³⁰⁸ and more at t = 0:** the second core stops (set L3-03 and two large-data tests).
8. **An exact exponential (χ² = 0)** gives `ZERO_CHI2` and `NOT_DEMONSTRATED`, exit code 1, although the correct λ is in the report.
9. **Times with an exponent**, for example `1.4E1`, are rejected as invalid input.

## Precision

10. **`PASS` is about 30 digits, not the 50 that are printed.** For λ and A it means that the two calculations agree within a relative 1e-30. For χ²/(n−2) the same holds, except when the interval of the second core contains zero (an almost perfect fit): then the value of the first core must lie inside that interval and at most 1e-30 from each of its ends. This rule is absolute, so a tiny χ² may have fewer correct digits or none. Agreement is not a proof that both are right. In a test of our own with 700 artificial traps, not part of this release, all 356 results with `PASS` had at least 30 correct digits; for the smallest rates, near 1e-20, hardly more.
    **χ² with extremely large counts is not proven accurate.** In set L3-03 the first core returned about 7.6·10²²¹ instead of 1.175. Its own 50/70-digit self-check caught this and the run was refused. Accuracy also depends on the data: the project records report an internal run in October 2026 of version 0.4 of the first core on 175 other cases, where the lowest agreement with the second core was 32.7 digits. That run is not part of this release.

## Messages

11. **Unhelpful error label.** Empty data, two points, all-zero counts and events only at the first time are correctly refused, but reported as `INSTRUMENT_ERROR` instead of invalid input. A missing profile or Python cache files give the same general message. The first core's exact reason, for example `NO_FINITE_MLE`, is stored in the error output in encoded form; `tools/explain_refusal.py` shows it.
12. The reason for a crash of the second core is not saved.

## Installation

13. **Intel Mac only** (macOS, x86_64). Tested on macOS 13.7.8 and 15.8.3 with Python 3.12.10 and 3.12.14. Intel Macs are being phased out by Apple.
14. **The program needs a runtime profile that it cannot create itself.** `addon/` creates one. A self-made profile describes your installation; it is not the author's qualification. One field refers to the author's timing evidence and is fixed in the code.
15. **Python cache files break an installation.** Start the program only through the `lab` script made by the installer.
16. The environment must be a full copy (`--copies`); report folders must not lie under a symbolic link such as `/tmp`.
17. About 2.5 seconds per data set and about 11 seconds for 3000 points.

## Privacy

18. **Reports contain machine data:** computer name, folder paths, user and group ID, process number.
19. The source contains the author's Mac account name and that account's local identifier, in an exception for one early internal experiment (`t3_live_launcher.py`). The `lab` command does not use this file. It was left in place to keep the code identical to the tested code.

## Project

20. One author; code written by AI agents; no review by a person outside the project and no independent replication yet. An AI system checked the release: [RELEASE_CHECK.md](RELEASE_CHECK.md).
## Added after the first check

21. **On Linux, which is not supported, a finished calculation can be lost in rare cases** (once in 770 runs in a stress test of our own, not part of this release): a waiting time in `subprocess_safety.py` can become negative. The run then ends with `INSTRUMENT_ERROR` and gives no number. The function is not used on a Mac.
22. **The bounds of the second core are printed cut off after 50 digits, not rounded outwards.** The printed interval can therefore miss the true value, by less than one unit of the last printed digit. The comparison is not affected: for λ, A and χ²/(n−2) it uses only the exact fractions. The second core leaves a fraction out when its denominator has 4000 bits or more, and gives none for ln A, which it prints when A is too large or too small (see 6). The comparison code has a second way for left-out fractions, but the `lab` command does not reach it. Without exact fractions a run is refused, so no `PASS` depends on the printed bounds.
