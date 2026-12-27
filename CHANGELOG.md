# Changelog

## 1.0.0 - first public release

- Program code: 51 files of internal commit `52862fef09752eb27da30555e3e1dcb7f89a8fae` (2026-11-27), unchanged. Package inside: `idt-lab` 0.1.0.
- Left out: two internal acceptance records (`evidence/`), which contain private folder paths and are not used by the code.
- Added: installer and profile helper, tools, comparisons E1-E8, E11 and E13, results, documentation, license text.
- Corrected before release: reference table with 60 digits (`REFERENCE_V2.tsv`) in place of a column that held only 28.
- Corrected after a check on 26 December 2026: findings in texts, evaluation scripts and one helper, see [`RELEASE_CHECK.md`](RELEASE_CHECK.md). The program in `idt-lab/` did not change; `tools/explain_refusal.py` got clearer messages.
- Added on 27 December 2026: forecast E9 for January to March 2027 ([`comparison/e9/README.md`](comparison/e9/README.md)). It cannot be checked before 15 April 2027. The program for that check was replaced on the same day by `check_e9.py`, which only reads and prints.
- Corrected on 27 December 2026: wording in `RESULTS.md`, `KNOWN_LIMITATIONS.md` (10, new 22) and `RELEASE_CHECK.md`. No number changed.
- Known limitations are listed, not fixed.

Later development continues separately and will appear as new versions.
