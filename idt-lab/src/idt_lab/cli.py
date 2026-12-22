"""Public ``lab`` command with no route to internal live capabilities."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any, Sequence

from .canonical import canonical_json_bytes
from .contracts import (
    EXIT_NOT_PERFORMED,
    EXIT_OK,
    FORMAT_VERSION,
    INSTRUMENTS,
    JobResourceLimitError,
    JobValidationError,
    load_job,
    load_job_with_raw_sha256,
)


def _emit(value: Any, *, error: bool = False) -> None:
    stream = sys.stderr.buffer if error else sys.stdout.buffer
    stream.write(canonical_json_bytes(value))
    stream.flush()


def _diagnostic_message(error: Exception) -> str:
    """Preserve invalid code points as printable escapes in JSON diagnostics."""

    return "".join(
        f"\\u{ord(character):04x}"
        if 0xD800 <= ord(character) <= 0xDFFF
        else character
        for character in str(error)
    )


def _not_implemented(command: str) -> int:
    _emit(
        {
            "command": command,
            "format_version": FORMAT_VERSION,
            "message": "instrument implementation is scheduled for a later task",
            "status": "NOT_IMPLEMENTED",
            "verified": False,
        },
        error=True,
    )
    return EXIT_NOT_PERFORMED


def orchestrate_job(command: str, job: dict[str, Any]) -> dict[str, Any]:
    """Load T3 integration lazily while preserving the public test seam."""

    from .t3_integration import orchestrate_job as _orchestrate_job

    return _orchestrate_job(command, job)


def execute_ordinary_job(
    job: dict[str, Any],
    *,
    raw_job_sha256: str,
    report_root: Path,
    launcher_argv: tuple[str, ...],
) -> dict[str, Any]:
    """Load the fixed-profile public ORDINARY caller lazily."""

    from .t3_integration import execute_public_ordinary

    return execute_public_ordinary(
        job,
        raw_job_sha256=raw_job_sha256,
        report_root=report_root,
        launcher_argv=launcher_argv,
    )


def _job_command(
    command: str,
    job_path: str,
    *,
    report_root: str | None,
    launcher_argv: tuple[str, ...],
) -> int:
    from .instruments.k9_hp_v0_4 import K9InputError, K9ResourceLimitError

    try:
        if command == "run":
            if report_root is None:
                raise RuntimeError("run report root is unavailable")
            job, raw_job_sha256 = load_job_with_raw_sha256(
                job_path, k9_resource_preflight=True
            )
            result = execute_ordinary_job(
                job,
                raw_job_sha256=raw_job_sha256,
                report_root=Path(report_root),
                launcher_argv=launcher_argv,
            )
        else:
            job = load_job(job_path, k9_resource_preflight=True)
            result = orchestrate_job(command, job)
        exit_code = result["exit_code"]
        if type(exit_code) is not int or exit_code not in {0, 1, 2}:
            raise RuntimeError("T3 integration returned an invalid exit code")
        _emit(result, error=exit_code != EXIT_OK)
        return exit_code
    except (JobResourceLimitError, K9ResourceLimitError) as exc:
        _emit(
            {
                "command": command,
                "format_version": FORMAT_VERSION,
                "message": _diagnostic_message(exc),
                "status": "RESOURCE_LIMIT_EXCEEDED",
                "verified": False,
            },
            error=True,
        )
        return EXIT_NOT_PERFORMED
    except (JobValidationError, K9InputError) as exc:
        _emit(
            {
                "command": command,
                "format_version": FORMAT_VERSION,
                "message": _diagnostic_message(exc),
                "status": "INVALID_INPUT",
                "verified": False,
            },
            error=True,
        )
        return EXIT_NOT_PERFORMED
    except Exception:
        _emit(
            {
                "command": command,
                "format_version": FORMAT_VERSION,
                "instrument_result": None,
                "instrument_status": None,
                "message": "working instrument failed with a controlled internal error",
                "status": "INSTRUMENT_ERROR",
                "verified": False,
            },
            error=True,
        )
        return EXIT_NOT_PERFORMED
    return _not_implemented(command)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lab",
        description="IDT Laboratory 1.0 independent command-line product",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run the working instrument")
    run.add_argument("job", help="path to a Laboratory 1.0 JSON job")
    run.add_argument(
        "--report-root",
        required=True,
        help="absolute path of a new sealed report directory",
    )

    verify = commands.add_parser("verify", help="verify a sealed report directory")
    verify.add_argument("report", help="path to a report directory")
    verify.add_argument(
        "--expected-sha256",
        help="external SHA-256 of the report SHA256SUMS exact bytes",
    )

    reference = commands.add_parser(
        "reference",
        help=(
            "admit a reference job "
            "(the internal one-shot capability is unavailable to the CLI)"
        ),
    )
    reference.add_argument("job", help="path to a Laboratory 1.0 JSON job")

    commands.add_parser("list-instruments", help="list product instruments")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    launcher_argv = tuple(sys.argv if argv is None else ("lab", *argv))
    args = build_parser().parse_args(argv)
    if args.command == "list-instruments":
        _emit(
            {
                "format_version": FORMAT_VERSION,
                "instruments": list(INSTRUMENTS),
            }
        )
        return EXIT_OK
    if args.command in {"run", "reference"}:
        return _job_command(
            args.command,
            args.job,
            report_root=getattr(args, "report_root", None),
            launcher_argv=launcher_argv,
        )
    if args.command == "verify":
        from .t4_reporting import verify_report_directory

        result = verify_report_directory(
            Path(args.report), expected_sha256=args.expected_sha256
        )
        _emit(
            {
                "command": "verify",
                "diagnostic": result.diagnostic,
                "exit_code": result.exit_code,
                "format_version": FORMAT_VERSION,
                "report_id": result.report_id,
                "run_id": result.run_id,
                "status": result.status,
                "verified": False,
            },
            error=result.exit_code != EXIT_OK,
        )
        return result.exit_code
    raise RuntimeError("unreachable command")


def entrypoint() -> None:
    raise SystemExit(main())
