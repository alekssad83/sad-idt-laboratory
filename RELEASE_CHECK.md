# Check before the release

On 26 December 2026 the release candidate 8 of this release (commit `4ff9bed`) was checked by ChatGPT (GPT-6.2) in a new chat, from the files alone. According to the author, ChatGPT had taken part in the design of Laboratory, but not in the comparisons and texts, which were prepared by Claude. **It is a check by one AI system of the work of another, not a review by a person.** Laboratory was not run again.

It recalculated the main tables of E1-E8, E11 and E13 with its own code. **Among the accepted results of Laboratory that it recalculated it found no wrong one.** This says nothing about results that it did not compare or about other data. Its verdict was "fix first". We agreed with all nine findings:

| | Finding | Change |
|---|---|---|
| 1 | We wrote that no finite answer exists for two points. It does exist; only χ²/(n−2) does not. | `INSTALL.md`, `README.md`, `RESULTS.md` (E3), `KNOWN_LIMITATIONS.md`, `tools/explain_refusal.py` |
| 2 | E8: two p values without their method | `comparison/e8/joint_test.py`; the values are confirmed |
| 3 | E8: "uploaded two seconds before" described the storing, not the end of the upload | `RESULTS.md` (E8) |
| 4 | E11: the reference was stored with 50 digits, not 60, so one row showed "60.0" correct digits | `comparison/e11/recalculate_digits.py`; no number in `RESULTS.md` changes |
| 5 | The lower limit for the vaccine data could be read as a medical statement | `README.md`, `RESULTS.md` (E8) |
| 6 | Missing steps for beginners | `INSTALL.md` |
| 7 | One rounding in the main table; one sentence of H1.1 too broad | `README.md`, `RESULTS.md` |
| 8 | A seal shows every later change only if its checksum is kept elsewhere | `README.md` |
| 9 | A wrong sign in one sentence of protocol E6 | `comparison/e6/CORRECTION_2026-12-26.md` |

**Second round, same day.** ChatGPT compared candidate 9 with candidate 8, confirmed that `idt-lab/`, all protocols and all earlier results are unchanged, recalculated the new numbers, and named six remaining points, again with the verdict "fix first". The important one: our new sentence that `PASS` guarantees 30 digits was too strong, because the rule for χ²/(n−2) is absolute, not relative, when the interval of the second core contains zero. All six are corrected here (`KNOWN_LIMITATIONS.md` 10 and 21, `INSTALL.md`, `CHANGELOG.md`, `tools/explain_refusal.py`, `comparison/e6/CORRECTION_2026-12-26.md` and this file).

**Third round, same day.** ChatGPT compared candidate 10 (commit `f1d2d4b`) with the two before it. It found the six points corrected and no new serious error; its verdict was "ready to release". It named two small points of wording, corrected on 27 December 2026 (`KNOWN_LIMITATIONS.md` 10 and this file).

Protocols and raw results of the runs were not edited. In the first round two numbers could not be traced (χ²/(n−2) of 2854 and 6661); the data were in `comparison/DATA_SOURCES.md`, which now says so. In the second round ChatGPT recalculated both from these data and confirmed them.

Not checked: every single number in the texts, the source code of `detectseparation`, issue 30, the text of some sources, the installation on a Mac, and the dates of the private repository. Added at the same time from our own later tests: `KNOWN_LIMITATIONS.md`, numbers 10 and 21.

Added on 27 December 2026, after the third round: the files of forecast E9, two corrected sentences in `RESULTS.md` (E13 and the runs on the author's Mac), and number 22 of `KNOWN_LIMITATIONS.md`, which goes back to a later check by another AI system (Codex).

**Fourth to sixth round, 27 December 2026.** ChatGPT checked these additions (candidate 12, commit `a5fc329`). It recalculated forecast E9 with its own code and confirmed its numbers, and confirmed from the code that the printed bounds (number 22) cannot lead to a wrong `PASS`. Its verdict was "fix first" because of one serious point: the program for the check in April 2027 could overwrite its first result. We replaced the program (candidate 13, not published). In the fifth round ChatGPT tested the new program with artificial answers and found three serious points in it: damaged tables were accepted, the forecast could change between check and use, and an interrupted run could leave a half-written result. The verdict was again "fix first". The program was then made much simpler: `comparison/e9/check_e9.py` only reads files and prints, and the steps for April are fixed in `comparison/e9/AMENDMENT_2026-12-27.md`. The forecast and its protocol were not changed. In the sixth round (candidate 14, not published) ChatGPT confirmed that the program reads each file once and writes nothing, and found one more serious point: a table in which one event is repeated and another is missing was accepted. Such a table is now refused, and so are impossible times. The small points of wording of all three rounds were corrected too. These last corrections were made after the sixth round and are not covered by it.
