from __future__ import annotations

import hashlib
import json
import math
import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys

import pytest

from idt_lab.canonical import (
    MAX_JSON_DEPTH,
    MAX_NUMBER_TOKEN_CHARS,
    CanonicalJSONError,
    JSONResourceLimitError,
    canonical_json_bytes,
    parse_json_bytes,
)
from idt_lab.cli import main
import idt_lab.cli as cli
from idt_lab.contracts import (
    JobResourceLimitError,
    JobValidationError,
    load_job,
    load_job_with_raw_sha256,
)
import idt_lab.contracts as contracts
from idt_lab.admitted_case import admit_and_bind_k9_job


SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src"


def _run_args(job: Path, tmp_path: Path, name: str = "report") -> list[str]:
    return ["run", str(job), "--report-root", str(tmp_path / name)]


def _admission_only(value: dict[str, object], **_bindings: object) -> dict[str, object]:
    admit_and_bind_k9_job(value)
    raise AssertionError("invalid input unexpectedly passed admission")


def test_canonical_json_is_stable_utf8_sorted_compact_lf() -> None:
    first = {"z": [3, 2, 1], "a": "К9", "nested": {"b": True, "a": None}}
    second = {"nested": {"a": None, "b": True}, "a": "К9", "z": [3, 2, 1]}
    expected = (
        '{"a":"К9","nested":{"a":null,"b":true},"z":[3,2,1]}\n'
    ).encode("utf-8")
    assert canonical_json_bytes(first) == canonical_json_bytes(second) == expected


def test_job_raw_sha_is_bound_to_the_single_safe_read(tmp_path: Path) -> None:
    job = tmp_path / "job.json"
    raw = (
        b'{"format_version":"1.0","input":{"case_id":"RAW-BINDING",'
        b'"metadata":{"t_unit":"s"},"t":["0","1","2"],"y":[3,2,1]},'
        b'"instrument_id":"k9-hp-v0.4"}\n'
    )
    job.write_bytes(raw)
    value, raw_sha256 = load_job_with_raw_sha256(job)
    assert value["input"]["case_id"] == "RAW-BINDING"
    assert raw_sha256 == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_canonical_json_rejects_non_finite_numbers(value: float) -> None:
    with pytest.raises(CanonicalJSONError):
        canonical_json_bytes({"value": value})


def test_parser_rejects_duplicate_keys_and_non_finite_tokens() -> None:
    with pytest.raises(CanonicalJSONError):
        parse_json_bytes(b'{"a":1,"a":2}')
    with pytest.raises(CanonicalJSONError):
        parse_json_bytes(b'{"value":NaN}')


@pytest.mark.parametrize(
    ("token", "canonical"),
    [
        ("1e400", "1e400"),
        ("1e-400", "1e-400"),
        (
            "0.12345678901234567890123456789012345678901234567890123456789",
            "0.12345678901234567890123456789012345678901234567890123456789",
        ),
        ("12.500", "12.5"),
        ("0.000001", "0.000001"),
        ("-0.0", "0"),
    ],
)
def test_decimal_tokens_never_pass_through_float(token: str, canonical: str) -> None:
    value = parse_json_bytes(f'{{"value":{token}}}'.encode("ascii"))
    assert isinstance(value["value"], Decimal)
    assert value["value"] == Decimal(token)
    assert canonical_json_bytes(value) == f'{{"value":{canonical}}}\n'.encode("ascii")
    round_trip = parse_json_bytes(canonical_json_bytes(value))
    assert round_trip["value"] == value["value"]


def test_extreme_finite_values_do_not_become_infinity_or_zero() -> None:
    value = parse_json_bytes(b'{"large":1e400,"small":1e-400}')
    assert value["large"].is_finite()
    assert value["small"].is_finite()
    assert value["small"] != 0
    assert canonical_json_bytes(value) == b'{"large":1e400,"small":1e-400}\n'


def test_integer_is_exact_and_not_converted_to_float() -> None:
    token = "1234567890123456789012345678901234567890"
    value = parse_json_bytes(f'{{"value":{token}}}'.encode("ascii"))
    assert type(value["value"]) is int
    assert str(value["value"]) == token
    assert canonical_json_bytes(value) == f'{{"value":{token}}}\n'.encode("ascii")


def test_valid_unicode_round_trips_and_lone_surrogate_is_controlled() -> None:
    value = parse_json_bytes('{"emoji":"🔬","text":"café"}'.encode("utf-8"))
    assert canonical_json_bytes(value) == (
        '{"emoji":"🔬","text":"café"}\n'.encode("utf-8")
    )
    with pytest.raises(CanonicalJSONError, match="lone surrogate"):
        parse_json_bytes(b'{"text":"\\ud800"}')
    with pytest.raises(CanonicalJSONError, match="UTF-8"):
        parse_json_bytes(b'{"text":"\xff"}')


@pytest.mark.parametrize(
    "payload",
    [
        b'{"\\ud800":1}',
        b'{"value":"\\udfff"}',
        b'{"format_version":"1.0","\\ud800":1,"\\ud800":2}',
    ],
)
def test_invalid_unicode_diagnostics_are_json_safe(
    payload: bytes, tmp_path: Path
) -> None:
    job = tmp_path / "unicode.json"
    job.write_bytes(payload)
    result = _module_cli(*_run_args(job, tmp_path))
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    record = json.loads(result.stderr)
    assert record["status"] == "INVALID_INPUT"
    assert record["verified"] is False
    assert "surrogate" in record["message"] or "\\ud800" in record["message"]


def test_resource_limits_are_distinct_from_invalid_json(tmp_path: Path) -> None:
    long_number = "1" * (MAX_NUMBER_TOKEN_CHARS + 1)
    with pytest.raises(JSONResourceLimitError, match="integer token"):
        parse_json_bytes(f'{{"value":{long_number}}}'.encode("ascii"))

    nested = ("[" * (MAX_JSON_DEPTH + 1)) + "0" + ("]" * (MAX_JSON_DEPTH + 1))
    with pytest.raises(JSONResourceLimitError, match="nesting"):
        parse_json_bytes(nested.encode("ascii"))

    job = tmp_path / "job.json"
    job.write_text(
        f'{{"format_version":"1.0","value":{long_number}}}\n',
        encoding="utf-8",
    )
    with pytest.raises(JobResourceLimitError):
        load_job(job)


def test_numeric_boundary_canonical_round_trip_is_idempotent() -> None:
    integer_token = "9" * MAX_NUMBER_TOKEN_CHARS
    integer_value = parse_json_bytes(integer_token.encode("ascii"))
    integer_canonical = canonical_json_bytes(integer_value).rstrip(b"\n")
    assert len(integer_canonical) == MAX_NUMBER_TOKEN_CHARS
    assert parse_json_bytes(integer_canonical) == integer_value

    fraction_token = "0." + ("0" * 4089) + "12345"
    assert len(fraction_token) == MAX_NUMBER_TOKEN_CHARS
    fraction_value = parse_json_bytes(fraction_token.encode("ascii"))
    fraction_canonical = canonical_json_bytes(fraction_value)
    assert len(fraction_canonical.rstrip(b"\n")) <= MAX_NUMBER_TOKEN_CHARS
    assert parse_json_bytes(fraction_canonical) == fraction_value
    assert canonical_json_bytes(parse_json_bytes(fraction_canonical)) == fraction_canonical
    assert fraction_value == Decimal(fraction_token)
    assert fraction_value != 0


def test_decimal_falls_back_to_plain_when_scientific_would_exceed_limit() -> None:
    token = "9" * MAX_NUMBER_TOKEN_CHARS
    value = Decimal(token)
    canonical = canonical_json_bytes(value).rstrip(b"\n")
    assert len(canonical) == MAX_NUMBER_TOKEN_CHARS
    assert b"e" not in canonical
    assert parse_json_bytes(canonical) == value


def test_full_length_coefficient_with_exponent_remains_admissible() -> None:
    token = ("9" * (MAX_NUMBER_TOKEN_CHARS - 4)) + "e999"
    assert len(token) == MAX_NUMBER_TOKEN_CHARS
    value = parse_json_bytes(token.encode("ascii"))
    canonical = canonical_json_bytes(value).rstrip(b"\n")
    assert len(canonical) <= MAX_NUMBER_TOKEN_CHARS
    assert parse_json_bytes(canonical) == value
    assert canonical_json_bytes(parse_json_bytes(canonical)).rstrip(b"\n") == canonical


def test_job_requires_supported_format_version(tmp_path: Path) -> None:
    valid = tmp_path / "valid.json"
    valid.write_bytes(b'{"format_version":"1.0"}\n')
    assert load_job(valid) == {"format_version": "1.0"}

    for index, content in enumerate(
        (b"{}\n", b'{"format_version":"2.0"}\n', b"[]\n")
    ):
        invalid = tmp_path / f"invalid-{index}.json"
        invalid.write_bytes(content)
        with pytest.raises(JobValidationError):
            load_job(invalid)


def test_job_reader_rejects_symlink_without_following_it(tmp_path: Path) -> None:
    target = tmp_path / "target.json"
    target.write_bytes(b'{"format_version":"1.0"}\n')
    link = tmp_path / "job.json"
    link.symlink_to(target)
    with pytest.raises(JobValidationError, match="regular file"):
        load_job(link)


@pytest.mark.parametrize(
    "mode",
    [stat_mode for stat_mode in (0o010000, 0o020000, 0o060000, 0o140000)],
)
def test_job_reader_rejects_special_types_before_open(
    mode: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate = tmp_path / "special"
    fake = SimpleNamespace(st_mode=mode, st_size=0, st_dev=1, st_ino=2)
    monkeypatch.setattr(contracts.os, "lstat", lambda path: fake)

    def forbidden_open(*args: object, **kwargs: object) -> int:
        raise AssertionError("special input must not be opened")

    monkeypatch.setattr(contracts.os, "open", forbidden_open)
    with pytest.raises(JobValidationError, match="regular file"):
        load_job(candidate)


def test_job_reader_rejects_fifo_before_read(tmp_path: Path) -> None:
    fifo = tmp_path / "job.fifo"
    os.mkfifo(fifo)
    with pytest.raises(JobValidationError, match="regular file"):
        load_job(fifo)


def test_job_reader_uses_required_nonblocking_posix_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b'{"format_version":"1.0"}\n')
    real_open = contracts.os.open
    observed_flags: list[int] = []

    def record_open(path: object, flags: int) -> int:
        observed_flags.append(flags)
        return real_open(path, flags)

    monkeypatch.setattr(contracts.os, "open", record_open)
    assert load_job(job) == {"format_version": "1.0"}
    assert len(observed_flags) == 1
    for required in (os.O_NONBLOCK, os.O_NOFOLLOW, os.O_CLOEXEC):
        assert observed_flags[0] & required == required


@pytest.mark.parametrize("missing_flag", ["O_NONBLOCK", "O_NOFOLLOW", "O_CLOEXEC"])
def test_job_reader_fails_closed_without_required_posix_flag(
    missing_flag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b'{"format_version":"1.0"}\n')
    monkeypatch.delattr(contracts.os, missing_flag, raising=False)
    monkeypatch.setattr(
        contracts.os,
        "open",
        lambda *args: (_ for _ in ()).throw(
            AssertionError("open must not run without all required safety flags")
        ),
    )
    with pytest.raises(JobValidationError, match=missing_flag):
        load_job(job)


def test_fifo_substitution_is_nonblocking_and_never_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b'{"format_version":"1.0"}\n')
    real_open = contracts.os.open

    def substitute_fifo_then_open(path: object, flags: int) -> int:
        job.unlink()
        os.mkfifo(job)
        assert flags & os.O_NONBLOCK == os.O_NONBLOCK
        return real_open(path, flags)

    monkeypatch.setattr(contracts.os, "open", substitute_fifo_then_open)
    monkeypatch.setattr(
        contracts.os,
        "read",
        lambda *args: (_ for _ in ()).throw(
            AssertionError("FIFO descriptor must be rejected before read")
        ),
    )
    with pytest.raises(JobValidationError, match="opened job file type"):
        load_job(job)


def test_cli_fifo_substitution_finishes_with_controlled_error(tmp_path: Path) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b'{"format_version":"1.0"}\n')
    script = f"""
import os
from pathlib import Path
import sys

sys.path.insert(0, {str(SOURCE_ROOT)!r})

from idt_lab import contracts
from idt_lab.cli import main

job = Path(sys.argv[1])
real_open = os.open

def substitute_fifo_then_open(path, flags):
    job.unlink()
    os.mkfifo(job)
    return real_open(path, flags)

contracts.os.open = substitute_fifo_then_open
raise SystemExit(main(["run", str(job), "--report-root", sys.argv[2]]))
"""
    result = subprocess.run(
        [
            sys.executable, "-I", "-B", "-c", script, str(job),
            str(tmp_path / "report"),
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=5,
    )
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    record = json.loads(result.stderr)
    assert record["status"] == "INVALID_INPUT"
    assert record["verified"] is False
    assert "regular file" in record["message"]


def test_job_reader_rechecks_open_descriptor_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b'{"format_version":"1.0"}\n')
    actual = os.lstat(job)
    real_open = contracts.os.open

    monkeypatch.setattr(
        contracts.os,
        "fstat",
        lambda descriptor: SimpleNamespace(
            st_mode=0o140000,
            st_size=actual.st_size,
            st_dev=actual.st_dev,
            st_ino=actual.st_ino,
            st_mtime_ns=actual.st_mtime_ns,
        ),
    )
    monkeypatch.setattr(
        contracts.os,
        "read",
        lambda *args: (_ for _ in ()).throw(
            AssertionError("non-regular descriptor must not be read")
        ),
    )
    monkeypatch.setattr(contracts.os, "open", lambda path, flags: real_open(path, flags))
    with pytest.raises(JobValidationError, match="opened job file type"):
        load_job(job)


def test_job_reader_blocks_symlink_substitution_during_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b'{"format_version":"1.0"}\n')
    target = tmp_path / "target.json"
    target.write_bytes(b'{"format_version":"1.0","secret":"not-read"}\n')
    real_open = contracts.os.open

    def substitute_then_open(path: object, flags: int) -> int:
        job.unlink()
        job.symlink_to(target)
        return real_open(path, flags)

    monkeypatch.setattr(contracts.os, "open", substitute_then_open)
    with pytest.raises(JobValidationError, match="cannot read job"):
        load_job(job)


def test_job_reader_enforces_bounded_read_when_stat_size_is_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = tmp_path / "oversize.json"
    job.write_bytes(b" " * (contracts.MAX_JSON_BYTES + 1))
    actual = os.lstat(job)

    def reported_stat(size: int) -> SimpleNamespace:
        return SimpleNamespace(
            st_mode=actual.st_mode,
            st_size=size,
            st_dev=actual.st_dev,
            st_ino=actual.st_ino,
            st_mtime_ns=actual.st_mtime_ns,
        )

    monkeypatch.setattr(contracts.os, "lstat", lambda path: reported_stat(0))
    monkeypatch.setattr(contracts.os, "fstat", lambda descriptor: reported_stat(0))
    with pytest.raises(JobResourceLimitError, match="input limit"):
        load_job(job)


def _module_cli(*args: str) -> subprocess.CompletedProcess[str]:
    script = (
        "import runpy,sys;"
        f"sys.path.insert(0,{str(SOURCE_ROOT)!r});"
        "sys.argv=['idt_lab',*sys.argv[1:]];"
        "runpy.run_module('idt_lab',run_name='__main__')"
    )
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, *args],
        capture_output=True,
        check=False,
        text=True,
    )


def test_cli_help_lists_four_commands() -> None:
    result = _module_cli("--help")
    assert result.returncode == 0
    for command in ("run", "verify", "reference", "list-instruments"):
        assert command in result.stdout


def test_run_exposes_no_timeout_override(tmp_path: Path) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b"{}\n")
    result = _module_cli(
        "run",
        str(job),
        "--report-root",
        str(tmp_path / "report"),
        "--timeout",
        "1",
    )
    assert result.returncode == 2
    assert "unrecognized arguments: --timeout 1" in result.stderr


def test_list_instruments_is_truthful_and_stable() -> None:
    first = _module_cli("list-instruments")
    second = _module_cli("list-instruments")
    assert first.returncode == second.returncode == 0
    assert first.stdout.encode() == second.stdout.encode()
    value = json.loads(first.stdout)
    assert [item["id"] for item in value["instruments"]] == [
        "k9-hp-v0.4",
        "r2-v3",
    ]
    statuses = {
        item["id"]: item["implementation_status"] for item in value["instruments"]
    }
    assert statuses == {"k9-hp-v0.4": "IMPLEMENTED", "r2-v3": "IMPLEMENTED"}
    assert {
        item["id"]: item["live_execution_status"]
        for item in value["instruments"]
    } == {"k9-hp-v0.4": "NOT_AUTHORIZED", "r2-v3": "NOT_AUTHORIZED"}
    r2 = next(item for item in value["instruments"] if item["id"] == "r2-v3")
    assert r2["scientific_classification"] == "NON_NORMATIVE"
    assert r2["reference_status"] == "SEALED_TA_P1_AVAILABLE_LIVE_LOCKED"
    assert r2["sealed_case_id"] == "TA-P1"
    assert r2["sealed_input_sha256"] == (
        "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e"
    )
    assert r2["sealed_result_sha256"] == (
        "2b3bbf5c48d0f79803a0d975ac87356e635777253587971f5ea426d3fd34cac7"
    )


def test_reference_command_remains_deny_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(
        b'{"format_version":"1.0","input":{"case_id":"T1-LIVE-LOCK",'
        b'"metadata":{"t_unit":"s"},"t":["0","1","2"],"y":[3,2,1]},'
        b'"instrument_id":"k9-hp-v0.4"}\n'
    )
    assert main(["reference", str(job)]) == 2
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "REFERENCE_UNAVAILABLE"
    assert record["diagnostic"] == "LIVE_EXECUTION_NOT_AUTHORIZED"
    assert record["hp_execution_status"] == "NOT_AUTHORIZED"
    assert record["r2_execution_status"] == "NOT_AUTHORIZED"
    assert record["r2_normative_status"] == "NON_NORMATIVE"
    assert record["verified"] is False


def test_run_uses_report_root_and_public_ordinary_seam(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = tmp_path / "job.json"
    job_bytes = (
        b'{"format_version":"1.0","input":{"case_id":"PUBLIC-ORDINARY",'
        b'"metadata":{"t_unit":"s"},"t":["0","1","2"],"y":[3,2,1]},'
        b'"instrument_id":"k9-hp-v0.4"}\n'
    )
    job.write_bytes(job_bytes)
    report_root = tmp_path / "public-report"
    observed: dict[str, object] = {}

    def execute(value: dict[str, object], **bindings: object) -> dict[str, object]:
        observed.update(bindings)
        return {
            "status": "ORDINARY_PASS",
            "exit_code": 0,
            "verified": False,
            "add1_closed": False,
            "r2_normative_status": "NON_NORMATIVE",
        }

    monkeypatch.setattr("idt_lab.cli.execute_ordinary_job", execute)
    assert main(_run_args(job, tmp_path, "public-report")) == 0
    record = json.loads(capsys.readouterr().out)
    assert record["status"] == "ORDINARY_PASS"
    assert record["verified"] is False
    assert observed["raw_job_sha256"] == hashlib.sha256(job_bytes).hexdigest()
    assert observed["report_root"] == report_root
    assert "--report-root" in observed["launcher_argv"]


def test_run_rejects_incomplete_t1_only_job(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b'{"format_version":"1.0"}\n')
    monkeypatch.setattr(cli, "execute_ordinary_job", _admission_only)
    assert main(_run_args(job, tmp_path)) == 2
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "INVALID_INPUT"
    assert record["verified"] is False


def test_verify_fails_closed(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    assert main(["verify", str(tmp_path)]) == 2
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "INDETERMINATE"
    assert record["diagnostic"] == "INCOMPLETE_NO_SHA256SUMS"
    assert record["verified"] is False
    assert record["verified"] is False


def test_verify_rejects_invalid_external_sha256(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert main(
        ["verify", str(tmp_path), "--expected-sha256", "not-a-sha256"]
    ) == 1
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "FAIL"
    assert record["diagnostic"] == "EXPECTED_SHA256_INVALID"
    assert record["verified"] is False


def test_invalid_job_is_not_reported_as_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(b"{}\n")
    assert main(_run_args(job, tmp_path)) == 2
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "INVALID_INPUT"
    assert record["verified"] is False


@pytest.mark.parametrize(
    "payload",
    [
        b'{"format_version":"1.0","value":}',
        b'{"format_version":"1.0","text":"\\ud800"}',
        b'{"format_version":"1.0","value":Infinity}',
    ],
)
def test_invalid_json_has_controlled_explanation(
    payload: bytes, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    job = tmp_path / "job.json"
    job.write_bytes(payload)
    assert main(_run_args(job, tmp_path)) == 2
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "INVALID_INPUT"
    assert record["verified"] is False
    assert record["message"]


@pytest.mark.parametrize(
    "token",
    [
        "1e400",
        "1e-400",
        "0.12345678901234567890123456789012345678901234567890",
        "12.5",
    ],
)
def test_unstructured_numeric_input_is_not_a_k9_job(
    token: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = tmp_path / "job.json"
    job.write_text(
        f'{{"format_version":"1.0","value":{token}}}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(cli, "execute_ordinary_job", _admission_only)
    assert main(_run_args(job, tmp_path)) == 2
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "INVALID_INPUT"
    assert record["verified"] is False


def test_cli_reports_resource_limit_separately(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    job = tmp_path / "job.json"
    job.write_text(
        '{"format_version":"1.0","value":' +
        ("1" * (MAX_NUMBER_TOKEN_CHARS + 1)) + "}\n",
        encoding="utf-8",
    )
    assert main(_run_args(job, tmp_path)) == 2
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "RESOURCE_LIMIT_EXCEEDED"
    assert record["verified"] is False


def test_cli_reports_oversized_job_file_as_resource_limit(
    tmp_path: Path,
) -> None:
    job = tmp_path / "oversized.json"
    job.write_bytes(b" " * (contracts.MAX_JSON_BYTES + 1))
    result = _module_cli(*_run_args(job, tmp_path))
    assert result.returncode == 2
    assert "Traceback" not in result.stderr
    record = json.loads(result.stderr)
    assert record["status"] == "RESOURCE_LIMIT_EXCEEDED"
    assert record["verified"] is False
