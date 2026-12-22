Internal technical candidate. Results are produced by two separately implemented instruments (HP working instrument and non-normative R2 reference) for the same model; their agreement is not demonstrated while ADD-1 is open, and scientific certification is not performed (verified=false, NOT_CERTIFIED).

# IDT Laboratory 1.0

IDT Laboratory 1.0 is an independent command-line product for bounded analysis of decay-count data. It does not import the IDT Research Institute controller or require that repository at runtime.

The internal technical acceptance (HD-LAB-1.0-INTERNAL-TECHNICAL-ACCEPTANCE-001) is limited to controlled ORDINARY execution on macOS Intel x86_64 and binds specific qualified artifacts; a distribution rebuilt after this README change requires its own qualification and acceptance.

`ORDINARY_PASS` is an operational result, not scientific verification or certification.

The following limitations always apply:

- `verified=false`;
- `add1_closed=false`;
- `R2=NON_NORMATIVE`;
- `certification_status=NOT_CERTIFIED`;
- Comparator result for an `ORDINARY_PASS` run is `NOT_DEMONSTRATED`;
- global/public activation is not authorized by the internal technical acceptance.

## Qualified runtime

The qualified internal runtime profile uses:

- macOS Intel x86_64;
- standalone CPython 3.12.14;
- a non-editable installed `idt-lab` wheel;
- pinned offline dependencies;
- a canonical `ordinary-runtime-profile.json` bound to the installed interpreter, wheel, dependencies, workers, mathematical cores, performance evidence, and timeout policy.

`lab run` checks the profile's canonical form and verifies, against the running environment, the platform, interpreter SHA-256, HP/R2 core and worker SHA-256, performance-evidence SHA-256 and the fixed timeout policy. Wheel, dependency-lock and runtime-manifest hashes are recorded in the report as `CALLER_CLAIMED_UNVERIFIED`; they are verified by the external qualification evidence, not at run time. A missing, malformed, or inconsistent runtime profile fails closed.

Exact artifact hashes belong in the external qualification evidence and runtime profile rather than this README, because rebuilding the distribution after a documentation change creates a new wheel hash.

## Input format

A K9 job contains exactly these top-level fields:

- `format_version`, equal to `"1.0"`;
- `instrument_id`, equal to `"k9-hp-v0.4"`;
- `input`, containing one admitted K9 case.

The base K9 case contains exactly these four fields:

- a non-empty `case_id`;
- `metadata` with a non-empty `t_unit`;
- `t`, an array of plain decimal strings (optional sign, no exponent);
- `y`, an equally sized array of non-negative JSON integers.

Times are parsed exactly from decimal strings. JSON integers remain arbitrary-precision integers during admission. Decimal and exponent tokens elsewhere in admitted JSON are parsed directly as `Decimal`, never through binary floating point.

The following keys are rejected anywhere in the case, including inside `metadata`: `A`, `amplitude`, `chi2`, `chi_square`, `lambda`, `expected_A`, `expected_chi2`, `expected_lambda`, `reference_A`, `reference_chi2`, `reference_lambda`.

### Synthetic example

This example is synthetic and is not experimental evidence:

```json
{
  "format_version": "1.0",
  "instrument_id": "k9-hp-v0.4",
  "input": {
    "case_id": "README-SYNTHETIC-001",
    "metadata": {
      "t_unit": "s"
    },
    "t": ["0", "1", "2", "3", "4", "5", "6", "7"],
    "y": [1000, 819, 670, 549, 449, 368, 301, 247]
  }
}
```

## Commands

### Run an ORDINARY analysis

```text
lab run JOB --report-root ABSOLUTE_NEW_PATH
```

`JOB` must be a safe regular JSON file. The job bytes are read once and bound by SHA-256 before admission and execution.

`--report-root` is mandatory. It must name a safe, absolute, previously absent directory. Its basename becomes the `run_id`. Existing paths, relative paths, symbolic links, unsafe parents, and paths that cannot be created exclusively are rejected.

There is no user timeout override and no user-selectable Python or execution runtime.

A technically successful controlled run returns:

- `status=ORDINARY_PASS`;
- exit code `0`;
- a sealed T4 report directory.

For this result, both workers must terminate successfully; their bindings, intervals, terminal states, and cleanup must be valid; the HP self-check and per-metric criterion 3a checks must pass; HP and R2 must report the same domain status `OK`; and the Comparator must end at rule 11 with `ADD1_NOT_CLOSED`.

The Comparator nevertheless remains:

- `comparator_status=NOT_DEMONSTRATED`;
- `comparator_rule=11`;
- `comparator_diagnostic=ADD1_NOT_CLOSED`.

Therefore `ORDINARY_PASS` means that the bounded ORDINARY procedure completed and met its technical acceptance conditions. It does not mean `VERIFIED`, ADD-1 closure, normative R2 evidence, or scientific certification.

### Verify a sealed report

```text
lab verify REPORT
lab verify REPORT --expected-sha256 SHA256
```

`lab verify` checks report bytes, the manifest, checksums, and recorded bindings. With `--expected-sha256`, it also checks the externally supplied SHA-256 of the exact `SHA256SUMS` bytes.

`lab verify` reports `status` (`PASS`, `FAIL` or `INDETERMINATE`), a diagnostic such as `INTEGRITY_VERIFIED`, and `verified=false`. The sealed ORDINARY report itself records `integrity_scope=REPORT_BYTES_AND_BINDINGS_ONLY`. A `PASS` is integrity-only.

It does not repeat HP/R2 computation, validate the scientific model, make R2 normative, close ADD-1, or set `verified=true`.

### Reference command

```text
lab reference JOB
```

The public reference route is `DENY_ONLY`. It does not expose the sealed certified/reference launcher. It returns `REFERENCE_UNAVAILABLE` with exit code `2`.

### List instruments

```text
lab list-instruments
```

The `list-instruments` output retains legacy T3 fields (`live_execution_status=NOT_AUTHORIZED`, `reference_status=REFERENCE_UNAVAILABLE` for `k9-hp-v0.4`) that have not been updated for the ORDINARY path. They do not describe `lab run` ORDINARY behaviour and do not convert any result into scientific or certified evidence.

## Result and exit-code semantics

- `0`: the requested operation completed successfully. For `lab run`, the accepted status is `ORDINARY_PASS`.
- `1`: computation was performed but its requested comparison or criterion was not demonstrated or failed.
- `2`: computation was refused, could not be safely completed, timed out, exceeded a resource limit, or encountered a controlled integrity, runtime, input, or instrument error.

Exit-1 statuses of `lab run` are:

- `FAIL`;
- `NOT_DEMONSTRATED`.

Common exit-2 statuses include:

- `INVALID_INPUT`;
- `RESOURCE_LIMIT_EXCEEDED`;
- `REFERENCE_UNAVAILABLE`;
- `TIMEOUT`;
- `INSTRUMENT_INCONCLUSIVE`;
- `INSTRUMENT_ERROR`.

Results with exit code `0` are written to stdout; all other results are written to stderr.

Errors that occur before a safe sealed report can be created are emitted as canonical CLI diagnostics. The program does not fabricate a sealed report for such failures.

Workers are not automatically re-executed.

## Mathematical model

The working model is

```text
μ(t) = A · exp(−λt)
```

with non-negative integer observations treated under a Poisson likelihood.

For admitted observations `(t_i, y_i)`:

- at least three points are required for the two-parameter goodness-of-fit calculation;
- total observed count must be positive;
- at least two distinct times are required;
- the observed count-weighted time is
  `Σ(t_i y_i) / Σy_i`;
- a finite unconstrained exponential MLE requires that weighted time to lie strictly between the minimum and maximum observed times.

The decay domain is `λ ≥ 0`. At `λ=0`, the model-weighted time is the arithmetic mean of the sample times.

If the observed count-weighted time is greater than or equal to that arithmetic mean, the unconstrained solution is non-decaying. HP and R2 classify such a case as `OUT_OF_DECAY_DOMAIN` with a `λ=0` boundary diagnostic. `lab run` then returns `status=NOT_DEMONSTRATED`, exit code `1` (Comparator rule 14), with `domain_status=OUT_OF_DECAY_DOMAIN`; it is never reported as `ORDINARY_PASS`.

Here, “out of decay domain” is a precise model-domain result. It is not a general-purpose distribution-shift or machine-learning OOD detector.

Within the decay domain, the implementation solves the Poisson profile-likelihood moment equation at bounded high precision. For fixed `λ`, amplitude is determined from total observed count:

```text
A = Σy_i / Σexp(−λt_i)
```

The implementation uses an algebraically equivalent shifted-time calculation for numerical stability.

It reports Pearson chi-square,

```text
χ² = Σ (y_i − μ_i)² / μ_i
```

and reduced Pearson chi-square,

```text
χ² / (n − 2).
```

An exact exponential relation is handled by the bounded exact-zero proof path and may classify the case as `ZERO_CHI2`. Because `ORDINARY_PASS` requires `domain_status=OK`, such a case is reported as `NOT_DEMONSTRATED` or `FAIL` (exit code `1`), not as `ORDINARY_PASS`.

Degenerate, non-identifiable, non-finite-MLE, unresolved, or out-of-domain cases retain their explicit domain or instrument statuses and are not silently converted into ordinary success.

HP and R2 are separately implemented instruments for the same model. R2 remains `NON_NORMATIVE`. The Comparator checks their intervals and metric criteria but, while ADD-1 remains open, their agreement remains `NOT_DEMONSTRATED`.

## Resource and process limits

The active Laboratory 1.0 ORDINARY profile enforces:

| Resource | Limit |
|---|---:|
| JSON input file | 1,048,576 bytes |
| JSON numeric token | 4,096 characters |
| K9 time token | 4,096 characters |
| JSON nesting | 64 levels |
| JSON value nodes | 100,000 |
| K9 observations | 31,114 points |
| K9 count; exact time numerator and denominator | 4,096 bits |
| Serialized worker request | 65,536 bytes |
| Admitted worker projection | 65,536 bytes |
| Worker stdout | 65,536 bytes |
| Worker stderr | 16,384 bytes |
| Timeout | 30 seconds per worker |
| Maximum permitted timeout | 30 seconds per worker |
| Termination grace | 0.5 seconds |

Both HP and R2 requests are serialized and size-checked before any worker starts. A confirmed request or projection overflow returns `RESOURCE_LIMIT_EXCEEDED` with exit code `2` and starts neither worker.

HP runs before R2. If the HP worker fails or its response is invalid, R2 is not started. A valid HP response containing a scientific terminal status does not, by itself, mean that the HP worker failed; the ORDINARY orchestration may still run R2 to classify the common domain outcome.

Timeout and failure paths are fail-closed and require terminal-state and cleanup evidence.

## Local execution, network, and AI

The ORDINARY computation path is local. It starts bounded local worker subprocesses and does not call a network service, paid API, or embedded AI model.

A qualified installation can be built and installed offline from the pinned wheelhouse. This runtime statement does not imply that arbitrary third-party installation commands are offline; use only the qualified installation procedure and pinned artifacts.

## Scope and provenance

Laboratory 1.0 is an internal technical candidate for controlled ORDINARY use on the qualified macOS Intel profile.

It is not:

- a scientifically verified result generator;
- a certified reference rail;
- a public release authorization;
- an Ubuntu-qualified build;
- evidence that B3 backup verification is complete.

Historical reference artifacts, retractions, failed runs, alternative branches, and scientific archives retain their original classifications.
