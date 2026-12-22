from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from idt_lab.canonical import canonical_json_bytes
from idt_lab.admitted_case import admit_and_bind_k9_job
import idt_lab.cli as cli
from idt_lab.cli import main
import idt_lab.contracts as contracts
from idt_lab.instruments import k9_hp_v0_4 as adapter
import hp_v0_4 as frozen_hp


ROOT = Path(__file__).resolve().parents[1]
SOURCE_HASHES = {
    "hp_v0_4.py": "005f5a08ca03f94b88f2b7e130e251f04a29473cea51becd9e11a8352d8a7fca",
    "input_adapter_v0_4.py": "578ce5afd418a95d79d391e1f85c0ac88c653122438a3bce6212325310736277",
    "zero_chi2_v0_4.py": "6629c85166f699c832975414c4f2ac8374c23b7297b1af835f459ce47a4570ab",
}


def _command_args(command: str, job: Path, tmp_path: Path) -> list[str]:
    args = [command, str(job)]
    if command == "run":
        args.extend(("--report-root", str(tmp_path / "report")))
    return args


def _job(payload: dict) -> dict:
    return {
        "format_version": "1.0",
        "instrument_id": "k9-hp-v0.4",
        "input": payload,
    }


def _case(points: int = 4) -> dict:
    return {
        "case_id": "synthetic-001",
        "metadata": {"t_unit": "s"},
        "t": [str(index) for index in range(points)],
        "y": [max(1, points - index) for index in range(points)],
    }


def _real_case(points: int = 4) -> dict:
    base = _case(points)
    return {
        "schema": "idt-k9-v0.3-real-input-1",
        "case_id": base["case_id"],
        "source": {"path": "source.csv", "sha256": "0" * 64},
        "mapping": {"t": "time", "y": "counts"},
        "input": {
            "t_unit": "s",
            "y_unit": "count",
            "t_decimal_strings": base["t"],
            "y_nonnegative_integers": base["y"],
        },
    }


def test_frozen_sources_have_approved_hashes() -> None:
    for name, expected in SOURCE_HASHES.items():
        assert hashlib.sha256((ROOT / "src" / name).read_bytes()).hexdigest() == expected


def test_adapter_passes_exact_payload_object_to_frozen_core(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _case()
    observed: list[dict] = []

    def fake_analyze(value: dict) -> dict:
        observed.append(value)
        return {
            "primary_50": {
                "classification": "NON_NORMATIVE",
                "status": "OK",
                "certification": "NOT_CERTIFIED",
            }
        }

    monkeypatch.setattr(adapter, "analyze_case", fake_analyze)
    result = adapter.execute_k9_hp(_job(payload))
    assert observed == [payload]
    assert observed[0] is payload
    assert result["status"] == "REFERENCE_UNAVAILABLE"
    assert result["instrument_status"] == "OK"
    assert result["verified"] is False
    assert canonical_json_bytes(result) == canonical_json_bytes(
        adapter.execute_k9_hp(_job(payload))
    )


def test_adapter_contains_no_scientific_computation_imports_or_calls() -> None:
    source = Path(adapter.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported.update(
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    )
    assert not ({"math", "decimal", "fractions", "numpy", "scipy"} & imported)
    assert "fast_v0_4" not in source.lower()
    assert "r2" not in source.lower()
    assert "idt_research_institute" not in source.lower()


def test_admission_limit_accepts_31114_without_running_hp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _case(adapter.MAX_POINTS)
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: {"primary_50": {"status": "INCONCLUSIVE"}},
    )
    result = adapter.execute_k9_hp(_job(payload))
    assert result["status"] == "INSTRUMENT_INCONCLUSIVE"


def test_admission_limit_rejects_31115_before_running_hp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _case(adapter.MAX_POINTS + 1)
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: pytest.fail("HP must not run after admission rejection"),
    )
    with pytest.raises(adapter.K9ResourceLimitError, match="point count"):
        adapter.execute_k9_hp(_job(payload))


@pytest.mark.parametrize("payload_factory", [_case, _real_case])
def test_time_token_limit_is_checked_before_k9_parser(
    payload_factory: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = payload_factory()  # type: ignore[operator]
    series = payload["input"] if "schema" in payload else payload
    key = "t_decimal_strings" if "schema" in payload else "t"
    series[key] = ["0" * 4_096] * 4
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: {"primary_50": {"status": "INCONCLUSIVE"}},
    )
    assert adapter.execute_k9_hp(_job(payload))["status"] == "INSTRUMENT_INCONCLUSIVE"
    series[key] = ["0" * 4_097] * 4
    with pytest.raises(adapter.K9ResourceLimitError, match="time token"):
        adapter.execute_k9_hp(_job(payload))


@pytest.mark.parametrize("payload_factory", [_case, _real_case])
def test_count_bit_limit_precedes_k9_parser(
    payload_factory: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = payload_factory()  # type: ignore[operator]
    series = payload["input"] if "schema" in payload else payload
    key = "y_nonnegative_integers" if "schema" in payload else "y"
    series[key] = [1 << 4_095] * 4
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: {"primary_50": {"status": "INCONCLUSIVE"}},
    )
    assert adapter.execute_k9_hp(_job(payload))["status"] == "INSTRUMENT_INCONCLUSIVE"
    series[key] = [1 << 4_096] * 4
    with pytest.raises(adapter.K9ResourceLimitError, match="count"):
        adapter.execute_k9_hp(_job(payload))


@pytest.mark.parametrize(
    "payload, message",
    [
        ({**_case(), "t": ["1" * 4097] * 4}, "time token"),
        ({**_case(), "y": [1 << 4096] * 4}, "count"),
        ({**_case(), "t": ["0." + "0" * 1300 + "1"] * 4}, "exact time"),
    ],
)
def test_numeric_admission_limits(payload: dict, message: str) -> None:
    with pytest.raises(adapter.K9ResourceLimitError, match=message):
        adapter.execute_k9_hp(_job(payload))


def test_exact_time_fraction_component_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: {"primary_50": {"status": "INCONCLUSIVE"}},
    )
    admitted = _case()
    admitted["t"] = ["0." + "0" * 1_232 + "1"] * 4
    assert adapter.execute_k9_hp(_job(admitted))["status"] == "INSTRUMENT_INCONCLUSIVE"
    rejected = _case()
    rejected["t"] = ["0." + "0" * 1_233 + "1"] * 4
    with pytest.raises(adapter.K9ResourceLimitError, match="exact time"):
        adapter.execute_k9_hp(_job(rejected))


@pytest.mark.parametrize("payload_factory", [_case, _real_case])
def test_5000_digit_json_counter_is_configuration_independent(
    payload_factory: object, tmp_path: Path
) -> None:
    payload = payload_factory()  # type: ignore[operator]
    encoded = json.dumps(_job(payload), separators=(",", ":"))
    marker = '"y":[' if "schema" not in payload else '"y_nonnegative_integers":['
    start = encoded.index(marker) + len(marker)
    end = encoded.index(",", start)
    encoded = encoded[:start] + ("9" * 5_000) + encoded[end:]
    job = tmp_path / "job.json"
    job.write_text(encoded, encoding="utf-8")
    script = (
        "import sys; "
        f"sys.path.insert(0, {str(ROOT / 'src')!r}); "
        "from idt_lab.cli import main; "
        "raise SystemExit(main(['run', sys.argv[1], "
        "'--report-root', sys.argv[2]]))"
    )
    outputs: list[str] = []
    for setting in ("4300", "0"):
        environment = os.environ.copy()
        environment["PYTHONINTMAXSTRDIGITS"] = setting
        result = subprocess.run(
            [
                sys.executable, "-I", "-c", script, str(job),
                str(tmp_path / "report"),
            ],
            capture_output=True,
            check=False,
            text=True,
            env=environment,
        )
        assert result.returncode == 2
        assert "Traceback" not in result.stderr
        record = json.loads(result.stderr)
        assert record["status"] == "RESOURCE_LIMIT_EXCEEDED"
        assert record["verified"] is False
        outputs.append(result.stderr)
    assert outputs[0] == outputs[1]


@pytest.mark.parametrize("command", ["run", "reference"])
@pytest.mark.parametrize("depth", [65, 9_998, 500_000])
def test_excessive_depth_precedes_k9_preflight_and_execution(
    command: str,
    depth: int,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = tmp_path / f"depth-{depth}.json"
    job.write_bytes((b"[" * depth) + b"0" + (b"]" * depth))
    assert job.stat().st_size <= 1_048_576
    monkeypatch.setattr(
        contracts,
        "_preflight_k9_resource_tokens",
        lambda data: pytest.fail("K9 preflight must not run after depth rejection"),
    )
    monkeypatch.setattr(
        cli,
        "orchestrate_job",
        lambda command, value: pytest.fail(
            "T3 orchestration must not run after depth rejection"
        ),
    )
    assert main(_command_args(command, job, tmp_path)) == 2
    streams = capsys.readouterr()
    assert not streams.out
    assert "Traceback" not in streams.err
    result = json.loads(streams.err)
    assert result["status"] == "RESOURCE_LIMIT_EXCEEDED"
    assert result["verified"] is False
    assert result["message"] == "JSON nesting exceeds 64 levels"


@pytest.mark.parametrize("command", ["run", "reference"])
def test_depth_64_is_not_rejected_as_excessive(
    command: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    job = tmp_path / "depth-64.json"
    job.write_bytes((b"[" * 64) + b"0" + (b"]" * 64))
    assert main(_command_args(command, job, tmp_path)) == 2
    result = json.loads(capsys.readouterr().err)
    assert result["status"] == "INVALID_INPUT"
    assert "nesting exceeds" not in result["message"]


def test_reference_and_run_apply_admission_counter_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    oversized_for_k9 = "9" * 1_235
    job = tmp_path / "reference.json"
    job.write_text(
        '{"format_version":"1.0","instrument_id":"k9-hp-v0.4",'
        '"input":{"case_id":"C","metadata":{"t_unit":"s"},'
        '"t":["0","1","2"],"y":['
        + oversized_for_k9
        + ",2,1]}}",
        encoding="utf-8",
    )
    assert main(["reference", str(job)]) == 2
    reference_result = json.loads(capsys.readouterr().err)
    assert reference_result["status"] == "RESOURCE_LIMIT_EXCEEDED"
    assert reference_result["message"] == "count exceeds 4096-bit admission limit"

    assert main(_command_args("run", job, tmp_path)) == 2
    run_result = json.loads(capsys.readouterr().err)
    assert run_result["status"] == "RESOURCE_LIMIT_EXCEEDED"
    assert run_result["message"] == "count exceeds 4096-bit admission limit"


def test_cli_run_fails_closed_without_fixed_runtime_profile(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def forbidden_analyze(value: dict) -> dict:
        nonlocal calls
        calls += 1
        pytest.fail("live hp_v0_4.analyze_case must not be called")

    monkeypatch.setattr(frozen_hp, "analyze_case", forbidden_analyze)
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        forbidden_analyze,
    )
    monkeypatch.setattr(
        adapter,
        "execute_k9_hp",
        lambda value: pytest.fail("the live HP adapter must not execute"),
    )
    job = tmp_path / "job.json"
    job.write_text(json.dumps(_job(_case())), encoding="utf-8")
    assert main(_command_args("run", job, tmp_path)) == 2
    streams = capsys.readouterr()
    assert not streams.out
    result = json.loads(streams.err)
    assert result["status"] == "INSTRUMENT_ERROR"
    assert result["verified"] is False
    assert result["instrument_result"] is None
    assert calls == 0
    assert "/Users/" not in json.dumps(result)


def test_cli_resource_limit_is_controlled(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = tmp_path / "job.json"
    job.write_text(json.dumps(_job(_case(adapter.MAX_POINTS + 1))), encoding="utf-8")
    monkeypatch.setattr(
        cli,
        "execute_ordinary_job",
        lambda value, **bindings: admit_and_bind_k9_job(value),
    )
    assert main(_command_args("run", job, tmp_path)) == 2
    result = json.loads(capsys.readouterr().err)
    assert result["status"] == "RESOURCE_LIMIT_EXCEEDED"
    assert result["verified"] is False


def test_cli_unexpected_instrument_error_is_controlled(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = tmp_path / "job.json"
    job.write_text(json.dumps(_job(_case())), encoding="utf-8")
    monkeypatch.setattr(
        cli,
        "execute_ordinary_job",
        lambda value, **bindings: (_ for _ in ()).throw(
            RuntimeError("private detail")
        ),
    )
    assert main(_command_args("run", job, tmp_path)) == 2
    result = json.loads(capsys.readouterr().err)
    assert result["status"] == "INSTRUMENT_ERROR"
    assert result["instrument_result"] is None
    assert result["verified"] is False
    assert "private detail" not in json.dumps(result)


@pytest.mark.parametrize("unknown_status", ["VERIFIED", "FUTURE_STATUS"])
def test_unknown_scientific_status_fails_closed(
    unknown_status: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: {
            "classification": "NON_NORMATIVE",
            "primary_50": {"status": unknown_status, "numeric": "must-not-escape"},
        },
    )
    result = adapter.execute_k9_hp(_job(_case()))
    assert result == {
        "format_version": "1.0",
        "instrument_id": "k9-hp-v0.4",
        "instrument_result": None,
        "instrument_status": unknown_status,
        "status": "INSTRUMENT_ERROR",
        "verified": False,
    }
    job = tmp_path / "job.json"
    job.write_text(json.dumps(_job(_case())), encoding="utf-8")
    assert main(_command_args("run", job, tmp_path)) == 2
    cli_result = json.loads(capsys.readouterr().err)
    assert cli_result["status"] == "INSTRUMENT_ERROR"
    assert cli_result["verified"] is False


def test_instrument_card_is_packaged_and_truthful() -> None:
    card = adapter.load_instrument_card()
    assert card["instrument_id"] == "k9-hp-v0.4"
    assert card["reference_status"] == "REFERENCE_UNAVAILABLE"
    assert card["scientific_classification"] == "NON_NORMATIVE"
