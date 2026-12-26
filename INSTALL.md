# Installation and use

## Requirements

- macOS on an **Intel** processor;
- Python 3.12 or newer for Intel (tested: 3.12.10 from python.org-style framework builds and 3.12.14 standalone);
- internet access during installation. The calculation itself uses no network.

## Get the files

Either choose *Code → Download ZIP* on the repository page, unpack it in Downloads, and go to the new folder:

```bash
cd "$HOME/Downloads/sad-idt-laboratory-main"
```

or, if you have Git:

```bash
cd "$HOME"
git clone https://github.com/alekssad83/sad-idt-laboratory.git
cd sad-idt-laboratory
```

All commands below are run in this folder, the one that contains `README.md`, and in the same Terminal window.

Find Python and check the computer. The last two commands must print `x86_64`:

```bash
PY=$(command -v python3.12)
echo "$PY"
uname -m
"$PY" -c "import platform; print(platform.machine())"
```

If `echo` prints an empty line, install Python 3.12 from [python.org](https://www.python.org/downloads/macos/) first and start again here.

## Install

```bash
bash addon/setup_lab.sh "$PY" "$HOME/lab10"
```

The second argument must be a folder in your home directory that does not exist yet, and its path must not pass through a symbolic link. The script creates a separate Python environment, builds the package from `idt-lab/`, installs fixed versions of its dependencies, checks every program file against the published SHA-256 list, and creates the runtime profile. It changes nothing outside the new folder apart from the usual pip download cache. If it stops, delete only this new installation folder and start again.

To remove everything, delete the installation folder.

## Prepare data

Laboratory reads JSON jobs. The helper converts a table:

```bash
"$PY" tools/csv_to_job.py my-data/example.csv "$HOME/job.json" --unit day
```

Rules: header `t,y`; times as plain decimals; counts as non-negative whole numbers; at least three points. Do not convert rates or percentages into counts: the Poisson model needs the numbers actually counted.

To check a published Poisson regression ln μ = a + b·x with one factor: if b is negative use t = x, then b = −λ; if b is positive use t = −x, then b = λ. In both cases a = ln A.

## Run and check

```bash
"$HOME/lab10/lab" run "$HOME/job.json" --report-root "$HOME/my-report"
"$HOME/lab10/lab" verify "$HOME/my-report"
"$PY" tools/show_result.py "$HOME/my-report"
```

The report folder must not exist beforehand. Always use this `lab` script. Starting the program in another way can leave Python cache files, and every later run is then refused.

| Exit code | Meaning |
|---|---|
| 0 | The calculation was completed as specified (`ORDINARY_PASS`). Read χ²/(n−2) before using the result. |
| 1 | Calculated, but not accepted: outside the decay domain, exact exponential, or a failed criterion. |
| 2 | Refused: invalid input, limit exceeded or internal error. |

`verify` shows that the report was not changed after it was sealed. It does not repeat the calculation. Anyone able to rewrite the whole report can also reseal it, so keep the SHA-256 of its `SHA256SUMS` file elsewhere if this matters, and pass it with `--expected-sha256`.

## If it says `INSTRUMENT_ERROR`

Save the error output and let the helper explain it:

```bash
"$HOME/lab10/lab" run "$HOME/job.json" --report-root "$HOME/new-report" 2> "$HOME/refusal.json"
"$PY" tools/explain_refusal.py "$HOME/refusal.json"
```

It tells "no solution exists for these data" apart from "the calculation failed". If all events lie at the first time, a lower limit for λ can still be given:

```bash
"$PY" tools/lower_limit.py "$HOME/job.json" "$HOME/refusal.json"
```

| Possible cause | What to do |
|---|---|
| Only zeros, or events only at the first or only at the last time | No finite answer exists; check the data |
| Fewer than three points | Two points can have a finite λ, but the fit cannot be tested; Laboratory requires three |
| Times start far from zero, so that A becomes enormous | Subtract a constant from all times; λ stays the same |
| Cache files in the installation | Install again into a new folder |
| Installation folder moved or Python updated | Install again |

## Repeat our tests

On GitHub: *Actions → lab-macos-intel*, *comparison-linux*, *published-and-strict*, *e6-improve*, *e7-ai-check*, *e8-predict*, *e11-separation* and *e13-proposals*. On a Mac:

```bash
"$PY" tools/run_lab_suite.py "$HOME/lab10/lab" comparison expected/LAB_EXPECTED_2026-12-22.json "$HOME/suite"
```

Expected last line: `TOTAL=36 AGREE=36 DIFFER=0`.
