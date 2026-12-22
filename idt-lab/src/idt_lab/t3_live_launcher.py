"""Internal engine for a separately pinned TA-P1 run-specific launcher.

This module deliberately has no CLI, environment-variable authority, secret
token or module-global activation state. The security boundary is a future
Human-approved, hash-pinned launcher executed as a dedicated ``python -I -B``
process. Arbitrary code already executing in that same process is trusted;
no Python object is represented as protection from hostile same-process code.
"""

from __future__ import annotations

import base64
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import importlib.metadata
import importlib.util
import io
import math
import os
from pathlib import Path
import stat
import subprocess
import sys
from typing import Callable, Mapping
import zipfile

from .canonical import canonical_json_bytes, parse_json_bytes
from .contracts import (
    TA_P1_CASE_ID,
    TA_P1_INPUT_SHA256,
    TA_P1_R2_CORE_SHA256,
    TA_P1_R2_WORKER_SHA256,
    TA_P1_SCIENTIFIC_RESULT_SHA256,
)
from .hp_core_identity import build_hp_core_manifest
from . import fixed_fixture_profile_v1 as _fixed_fixture_profile
from .fixed_fixture_profile_v1 import FIXTURE_SET_SHA256, fixed_fixture
from .t3_integration import (
    FIXED_FIXTURE_PROFILE_SHA256,
    FIXED_FIXTURE_R2_WORKER_SHA256,
    HP_CORE_AGGREGATE_SHA256,
    TA_P1_HP_WORKER_SHA256,
    T3IntegrationError,
    _GuardAlreadyClaimedError,
    _GuardClaimedExecutionError,
    _OneShotReferenceCapability,
    _execute_live_reference,
    _open_directory_without_symlinks,
    _sync_regular_file,
)


AUTHORITY_SCHEMA = "idt-t3-ta-p1-live-authority-4"
FIXED_FIXTURE_AUTHORITY_SCHEMA = "idt-lab-fixed-fixture-live-authority-1"
APPROVAL_SCHEMA = "idt-lab-pre-run-approval-1"
OUTCOME_SCHEMA = "idt-t3-ta-p1-terminal-outcome-1"
MAX_AUTHORITY_BYTES = 65_536
MAX_IDENTITY_FILE_BYTES = 67_108_864
MAX_JOB_BYTES = 16_777_216

_AUTHORITY_KEYS = frozenset(
    {
        "add1_closed", "approval_path", "approval_sha256", "approved_by",
        "authority_record_path", "authority_schema",
        "build_report_path", "build_report_sha256", "case_id", "core_path",
        "core_sha256", "cwd", "decision_id", "decision_path",
        "decision_sha256", "evidence_directory", "execution_class",
        "guard_path", "import_origins", "input_path", "input_sha256",
        "hp_core_sha256", "hp_source_root", "hp_worker_path",
        "hp_worker_sha256",
        "installed_package_root", "installed_wheel_path",
        "installed_wheel_sha256", "job_bytes_sha256", "launcher_path",
        "launcher_sha256", "live_scope", "one_shot_count", "outcome_path",
        "python_executable", "python_executable_link_target",
        "python_executable_sha256", "python_resolved_executable", "pyvenv_cfg_path",
        "pyvenv_cfg_sha256", "result_path", "run_id", "run_root",
        "runtime_wheels", "sealed_result_path", "sealed_result_sha256",
        "site_packages_root", "source_git_head", "termination_grace_seconds",
        "timeout_seconds", "venv_root", "verified_available", "worker_path",
        "worker_sha256",
    }
)
_FIXED_FIXTURE_AUTHORITY_KEYS = frozenset(
    (_AUTHORITY_KEYS - {"sealed_result_path", "sealed_result_sha256"})
    | {"fixture_profile_sha256", "fixture_set_sha256"}
)
_APPROVAL_KEYS = frozenset(
    {
        "approval_schema", "decision_id", "approved_by", "approved_scope",
        "run_id", "case_id", "input_sha256", "source_git_head",
        "installed_wheel_sha256", "launcher_sha256", "timeout_seconds",
        "termination_grace_seconds", "run_once_no_retry", "add1_closed",
        "t3_accepted", "r2_normative", "verified_available", "limitations",
    }
)
_RUNTIME_WHEEL_KEYS = frozenset({"name", "path", "sha256", "version"})
_IMPORT_KEYS = frozenset(
    {"idt_lab", "idt_lab._hp_worker", "idt_lab._r2_worker", "r2_reference_v3"}
)

# Host- and release-specific exception for the first internal TA-P1 experiment.
# It does not make a group-writable Homebrew path equivalent to an immutable
# path: Python and its loader dependencies have already been loaded before
# these checks run. The explicitly accepted residual risk is bounded by exact
# host identities and by the authority, wheel, RECORD and runtime checks below.
_TA_P1_HOMEBREW_SOURCE_HEAD = "150f2366ca8b679e736eccae18908597f237ac2a"
_TA_P1_HOMEBREW_PREFIX = Path("/usr/local")
_TA_P1_HOMEBREW_CELLAR = _TA_P1_HOMEBREW_PREFIX / "Cellar"
_TA_P1_HOMEBREW_PYTHON_ROOT = (
    _TA_P1_HOMEBREW_CELLAR / "python@3.12" / "3.12.14"
)
_TA_P1_HOMEBREW_OPT = _TA_P1_HOMEBREW_PREFIX / "opt"
_TA_P1_HOMEBREW_OPT_LINK = _TA_P1_HOMEBREW_OPT / "python@3.12"
_TA_P1_HOMEBREW_OPT_LINK_TARGET = "../Cellar/python@3.12/3.12.14"
_TA_P1_HOMEBREW_PYTHON = (
    _TA_P1_HOMEBREW_PYTHON_ROOT
    / "Frameworks/Python.framework/Versions/3.12/bin/python3.12"
)
_TA_P1_HOMEBREW_FRAMEWORK = (
    _TA_P1_HOMEBREW_PYTHON_ROOT
    / "Frameworks/Python.framework/Versions/3.12/Python"
)
_TA_P1_HOMEBREW_PYTHON_SHA256 = (
    "9c60d209b5b6c903073bfa60f32be69b2cfb5069c04dbdf4ccd4884030ec8646"
)
_TA_P1_HOMEBREW_FRAMEWORK_SHA256 = (
    "6838037cd8095dbd8848761ba89c8cea421fd0291222b9984c17b71f759d819f"
)
_TA_P1_HOMEBREW_PREFIX_UID = 0
_TA_P1_HOMEBREW_PREFIX_GID = 0
_TA_P1_HOMEBREW_ADMIN_GID = 80
_TA_P1_HOMEBREW_ADMIN_NAMES = frozenset({"root", "aleksei"})
_TA_P1_HOMEBREW_ADMIN_GUIDS = frozenset(
    {
        "FFFFEEEE-DDDD-CCCC-BBBB-AAAA00000000",
        "6DBC66C8-DA06-487C-9755-6A23097E84EC",
    }
)
_IDENTITY_COMMAND_MAX_BYTES = 65_536


def _is_sha256(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(
        character in "0123456789abcdef" for character in value
    )


def _is_git_sha1(value: object) -> bool:
    return type(value) is str and len(value) == 40 and all(
        character in "0123456789abcdef" for character in value
    )


def _bounded_string(value: object, name: str, *, maximum: int = 512) -> str:
    if type(value) is not str or not value or len(value) > maximum:
        raise T3IntegrationError(f"authority {name} is invalid")
    return value


def _absolute_path(value: object, name: str) -> Path:
    path = Path(_bounded_string(value, name, maximum=4096))
    if not path.is_absolute() or ".." in path.parts:
        raise T3IntegrationError(f"authority {name} path is unsafe")
    return path


def _read_regular_file_no_symlinks(path: Path, *, maximum_bytes: int) -> bytes:
    candidate = Path(path)
    if maximum_bytes <= 0 or not candidate.is_absolute() or candidate.name in {"", ".", ".."}:
        raise T3IntegrationError("identity file path or bound is unsafe")
    directory = _open_directory_without_symlinks(candidate.parent)
    descriptor: int | None = None
    try:
        if any(not hasattr(os, name) for name in ("O_NOFOLLOW", "O_CLOEXEC")):
            raise T3IntegrationError("safe identity file access unsupported")
        try:
            descriptor = os.open(
                candidate.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=directory,
            )
        except OSError as exc:
            raise T3IntegrationError("identity file is missing or unsafe") from exc
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_size > maximum_bytes
            or metadata.st_uid not in {0, os.geteuid()}
            or metadata.st_mode & 0o022
        ):
            raise T3IntegrationError("identity file metadata is invalid")
        chunks: list[bytes] = []
        remaining = metadata.st_size
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        value = b"".join(chunks)
        if len(value) != metadata.st_size:
            raise T3IntegrationError("identity file changed while reading")
        return value
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(directory)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_authority(path: Path, expected_sha256: str) -> tuple[dict[str, object], bytes]:
    if not _is_sha256(expected_sha256):
        raise T3IntegrationError("expected authority SHA-256 is invalid")
    data = _read_regular_file_no_symlinks(path, maximum_bytes=MAX_AUTHORITY_BYTES)
    if _sha256(data) != expected_sha256:
        raise T3IntegrationError("authority record SHA-256 mismatch")
    try:
        value = parse_json_bytes(data)
    except Exception as exc:
        raise T3IntegrationError("authority record is invalid JSON") from exc
    if type(value) is not dict or set(value) != _authority_keys(value):
        raise T3IntegrationError("authority record schema fields mismatch")
    if canonical_json_bytes(value) != data:
        raise T3IntegrationError("authority record is not canonical JSON")
    return value, data


def _authority_keys(value: Mapping[str, object]) -> frozenset[str]:
    schema = value.get("authority_schema")
    if schema == AUTHORITY_SCHEMA:
        return _AUTHORITY_KEYS
    if schema == FIXED_FIXTURE_AUTHORITY_SCHEMA:
        return _FIXED_FIXTURE_AUTHORITY_KEYS
    raise T3IntegrationError("authority schema version mismatch")


def _normalized_distribution_name(value: str) -> str:
    return value.lower().replace("_", "-").replace(".", "-")


def _validate_runtime_wheel_records(value: object) -> list[dict[str, object]]:
    if type(value) is not list or not value:
        raise T3IntegrationError("authority runtime_wheels is invalid")
    records: list[dict[str, object]] = []
    names: set[str] = set()
    for item in value:
        if type(item) is not dict or set(item) != _RUNTIME_WHEEL_KEYS:
            raise T3IntegrationError("authority runtime wheel fields mismatch")
        name = _normalized_distribution_name(
            _bounded_string(item["name"], "runtime_wheels.name", maximum=128)
        )
        _bounded_string(item["version"], "runtime_wheels.version", maximum=128)
        _absolute_path(item["path"], "runtime_wheels.path")
        if not _is_sha256(item["sha256"]):
            raise T3IntegrationError("authority runtime wheel SHA-256 is invalid")
        if name in names:
            raise T3IntegrationError("authority runtime wheel name is duplicated")
        names.add(name)
        records.append(item)
    if "idt-lab" not in names:
        raise T3IntegrationError("authority idt-lab runtime wheel is missing")
    return records


def _validate_static_authority(value: Mapping[str, object]) -> None:
    schema = value["authority_schema"]
    _authority_keys(value)
    for name in ("decision_id", "approved_by", "run_id"):
        _bounded_string(value[name], name, maximum=256)
    if value["approved_by"] != "Human":
        raise T3IntegrationError("authority approver mismatch")
    if value["execution_class"] != "LIVE_QUALIFIED_HP_R2_T3":
        raise T3IntegrationError("authority live execution class mismatch")
    if type(value["one_shot_count"]) is not int or value["one_shot_count"] != 1:
        raise T3IntegrationError("authority one-shot count mismatch")
    if value["add1_closed"] is not False or value["verified_available"] is not False:
        raise T3IntegrationError("authority attempts a scientific status promotion")
    expected_hashes: dict[str, str] = {
        "input_sha256": TA_P1_INPUT_SHA256,
        "hp_core_sha256": HP_CORE_AGGREGATE_SHA256,
        "hp_worker_sha256": TA_P1_HP_WORKER_SHA256,
        "core_sha256": TA_P1_R2_CORE_SHA256,
        "worker_sha256": TA_P1_R2_WORKER_SHA256,
        "sealed_result_sha256": TA_P1_SCIENTIFIC_RESULT_SHA256,
    }
    if schema == AUTHORITY_SCHEMA:
        if value["case_id"] != TA_P1_CASE_ID:
            raise T3IntegrationError("authority case ID mismatch")
        if value["live_scope"] != "TA_P1_HP_R2_T3":
            raise T3IntegrationError("authority legacy scope binding mismatch")
    else:
        if value["live_scope"] != "FIXED_FIXTURE_HP_R2_T3":
            raise T3IntegrationError("authority fixed-fixture scope mismatch")
        try:
            record = fixed_fixture(
                case_id=str(value["case_id"]),
                canonical_sha256=str(value["input_sha256"]),
                raw_sha256=str(value["job_bytes_sha256"]),
            )
        except ValueError as exc:
            raise T3IntegrationError("authority fixed-fixture binding mismatch") from exc
        if record.status != "FROZEN_INPUT_NO_RUN_GRANT":
            raise T3IntegrationError("authority fixed-fixture lifecycle status denied")
        if (
            value["fixture_set_sha256"] != FIXTURE_SET_SHA256
            or value["fixture_profile_sha256"] != FIXED_FIXTURE_PROFILE_SHA256
        ):
            raise T3IntegrationError("authority fixed-fixture profile identity mismatch")
        expected_hashes = {
            "input_sha256": record.canonical_sha256,
            "hp_core_sha256": HP_CORE_AGGREGATE_SHA256,
            "hp_worker_sha256": TA_P1_HP_WORKER_SHA256,
            "core_sha256": TA_P1_R2_CORE_SHA256,
            "worker_sha256": FIXED_FIXTURE_R2_WORKER_SHA256,
        }
        if (
            _exact_limit(value["timeout_seconds"], "timeout_seconds", positive=True) != 30.0
            or _exact_limit(
                value["termination_grace_seconds"],
                "termination_grace_seconds", positive=False,
            ) != 0.5
        ):
            raise T3IntegrationError("authority fixed-fixture time bounds mismatch")
    for name, expected in expected_hashes.items():
        if value[name] != expected:
            raise T3IntegrationError(f"authority {name} mismatch")
    for name in (
        "approval_sha256", "build_report_sha256", "decision_sha256", "installed_wheel_sha256",
        "job_bytes_sha256", "launcher_sha256", "python_executable_sha256",
        "pyvenv_cfg_sha256",
    ):
        if not _is_sha256(value[name]):
            raise T3IntegrationError(f"authority {name} is invalid")
    if not _is_git_sha1(value["source_git_head"]):
        raise T3IntegrationError("authority source_git_head is invalid")
    imports = value["import_origins"]
    if type(imports) is not dict or set(imports) != _IMPORT_KEYS:
        raise T3IntegrationError("authority import origins mismatch")
    for name, path in imports.items():
        _absolute_path(path, f"import_origins.{name}")
    for name in (
        "approval_path", "authority_record_path", "build_report_path", "core_path", "cwd", "decision_path",
        "evidence_directory", "guard_path", "input_path", "installed_package_root",
        "installed_wheel_path", "launcher_path", "outcome_path", "python_executable",
        "python_resolved_executable",
        "hp_source_root", "hp_worker_path",
        "pyvenv_cfg_path", "result_path", "run_root",
        "site_packages_root", "venv_root", "worker_path",
    ):
        _absolute_path(value[name], name)
    if schema == AUTHORITY_SCHEMA:
        _absolute_path(value["sealed_result_path"], "sealed_result_path")
    _bounded_string(
        value["python_executable_link_target"],
        "python_executable_link_target",
        maximum=4096,
    )
    records = _validate_runtime_wheel_records(value["runtime_wheels"])
    idt_wheel = next(item for item in records if _normalized_distribution_name(str(item["name"])) == "idt-lab")
    if idt_wheel["path"] != value["installed_wheel_path"] or idt_wheel["sha256"] != value["installed_wheel_sha256"]:
        raise T3IntegrationError("authority idt-lab wheel bindings mismatch")


def _validate_pre_run_approval(authority: Mapping[str, object]) -> bytes:
    path = _absolute_path(authority["approval_path"], "approval_path")
    if path.name != "APPROVAL.json" or path == _absolute_path(
        authority["decision_path"], "decision_path"
    ):
        raise T3IntegrationError("approval path is invalid")
    data = _read_regular_file_no_symlinks(path, maximum_bytes=MAX_AUTHORITY_BYTES)
    if _sha256(data) != authority["approval_sha256"]:
        raise T3IntegrationError("approval SHA-256 mismatch")
    try:
        value = parse_json_bytes(data)
    except Exception as exc:
        raise T3IntegrationError("approval is invalid JSON") from exc
    if type(value) is not dict or set(value) != _APPROVAL_KEYS:
        raise T3IntegrationError("approval schema fields mismatch")
    if canonical_json_bytes(value) != data:
        raise T3IntegrationError("approval is not canonical JSON")
    if (
        value["approval_schema"] != APPROVAL_SCHEMA
        or value["approved_by"] != "Human"
        or value["approved_scope"] != authority["live_scope"]
        or value["decision_id"] != authority["decision_id"]
        or value["run_id"] != authority["run_id"]
        or value["case_id"] != authority["case_id"]
        or value["input_sha256"] != authority["input_sha256"]
        or value["source_git_head"] != authority["source_git_head"]
        or value["installed_wheel_sha256"] != authority["installed_wheel_sha256"]
        or value["launcher_sha256"] != authority["launcher_sha256"]
        or value["timeout_seconds"] != authority["timeout_seconds"]
        or value["termination_grace_seconds"] != authority["termination_grace_seconds"]
        or value["run_once_no_retry"] is not True
        or value["add1_closed"] is not False
        or value["t3_accepted"] is not False
        or value["r2_normative"] is not False
        or value["verified_available"] is not False
        or type(value["limitations"]) is not list
        or not value["limitations"]
        or any(not _bounded_string(item, "limitations", maximum=512) for item in value["limitations"])
    ):
        raise T3IntegrationError("approval binding mismatch")
    return data


def _exact_limit(value: object, name: str, *, positive: bool) -> float:
    token = _bounded_string(value, name, maximum=128)
    try:
        decimal_value = Decimal(token)
    except InvalidOperation as exc:
        raise T3IntegrationError(f"authority {name} is not decimal") from exc
    number = float(decimal_value)
    if not decimal_value.is_finite() or not math.isfinite(number) or Decimal.from_float(number) != decimal_value:
        raise T3IntegrationError(f"authority {name} is not exactly representable")
    if (positive and number <= 0) or (not positive and number < 0):
        raise T3IntegrationError(f"authority {name} has invalid sign")
    return number


def _validate_fixed_layout(authority: Mapping[str, object]) -> None:
    root = _absolute_path(authority["run_root"], "run_root")
    if root.name != authority["run_id"]:
        raise T3IntegrationError("authority run root does not match run ID")
    expected = {
        "authority_record_path": root / "AUTHORITY_RECORD.json",
        "launcher_path": root / "TRUSTED_LAUNCHER.py",
        "input_path": root / f"{authority['case_id']}.input.json",
        "evidence_directory": root / "EVIDENCE",
        "guard_path": root / "EVIDENCE" / "RUN_GUARD.json",
        "result_path": root / "EVIDENCE" / "RESULT.json",
        "outcome_path": root / "EVIDENCE" / "OUTCOME.json",
    }
    for name, expected_path in expected.items():
        if _absolute_path(authority[name], name) != expected_path:
            raise T3IntegrationError(f"authority {name} violates fixed run layout")


def _verify_external_pins(authority: Mapping[str, object], **pins: object) -> None:
    mapping = {
        "authority_record_path": pins["authority_record_path"],
        "decision_path": pins["decision_path"],
        "decision_sha256": pins["expected_decision_sha256"],
        "decision_id": pins["expected_decision_id"],
        "run_id": pins["expected_run_id"],
        "run_root": pins["expected_run_root"],
        "launcher_path": pins["launcher_path"],
        "launcher_sha256": pins["expected_launcher_sha256"],
    }
    for name, expected in mapping.items():
        actual = authority.get(name)
        if isinstance(expected, Path):
            actual = _absolute_path(actual, name)
        if actual != expected:
            raise T3IntegrationError(f"external {name} pin mismatch")
    for name in ("expected_authority_sha256", "expected_decision_sha256", "expected_launcher_sha256"):
        if not _is_sha256(pins[name]):
            raise T3IntegrationError(f"external {name} pin is invalid")


def _wheel_record(path: Path, expected_sha256: str) -> dict[str, tuple[str, int]]:
    wheel = _read_regular_file_no_symlinks(path, maximum_bytes=MAX_IDENTITY_FILE_BYTES)
    if _sha256(wheel) != expected_sha256:
        raise T3IntegrationError("runtime wheel SHA-256 mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)) or any(name.startswith("/") or ".." in Path(name).parts or "\\" in name for name in names):
                raise T3IntegrationError("runtime wheel member set is unsafe")
            record_names = [name for name in names if name.endswith(".dist-info/RECORD")]
            if len(record_names) != 1:
                raise T3IntegrationError("runtime wheel RECORD is missing or ambiguous")
            rows = list(csv.reader(io.StringIO(archive.read(record_names[0]).decode("utf-8"))))
            record: dict[str, tuple[str, int]] = {}
            self_row_seen = False
            for row in rows:
                if len(row) != 3 or row[0] in record:
                    raise T3IntegrationError("runtime wheel RECORD row is invalid")
                if row[0] == record_names[0]:
                    if row[1] or row[2]:
                        raise T3IntegrationError("runtime wheel RECORD self-row is invalid")
                    self_row_seen = True
                    continue
                if not row[1].startswith("sha256=") or not row[2].isdigit():
                    raise T3IntegrationError("runtime wheel RECORD digest is invalid")
                record[row[0]] = (row[1][7:], int(row[2]))
            payload_names = {
                name
                for name in names
                if not name.endswith("/") and name != record_names[0]
            }
            if not self_row_seen or set(record) != payload_names:
                raise T3IntegrationError("runtime wheel RECORD set is not exact")
            payload: dict[str, tuple[str, int]] = {}
            for name in names:
                if name.endswith("/") or name == record_names[0]:
                    continue
                if name not in record:
                    raise T3IntegrationError("runtime wheel member is absent from RECORD")
                data = archive.read(name)
                encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
                expected_digest, expected_size = record[name]
                if encoded != expected_digest or len(data) != expected_size:
                    raise T3IntegrationError("runtime wheel RECORD verification failed")
                payload[name] = (_sha256(data), len(data))
            return payload
    except T3IntegrationError:
        raise
    except (OSError, UnicodeError, zipfile.BadZipFile) as exc:
        raise T3IntegrationError("runtime wheel is malformed") from exc


def _path_is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _verify_installed_distribution(wheel: Mapping[str, object], payload: Mapping[str, tuple[str, int]], venv_root: Path) -> None:
    name = str(wheel["name"])
    try:
        distribution = importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError as exc:
        raise T3IntegrationError(f"runtime distribution missing: {name}") from exc
    if distribution.version != wheel["version"]:
        raise T3IntegrationError(f"runtime distribution version mismatch: {name}")
    files = list(distribution.files or ())
    by_name = {str(item).replace(os.sep, "/"): item for item in files}
    if len(by_name) != len(files):
        raise T3IntegrationError(f"runtime distribution RECORD duplicates: {name}")
    for member, (expected_sha, expected_size) in payload.items():
        item = by_name.get(member)
        if item is None:
            raise T3IntegrationError(f"installed wheel member missing: {name}")
        installed_path = Path(os.path.abspath(distribution.locate_file(item)))
        if not _path_is_within(installed_path, venv_root):
            raise T3IntegrationError(f"installed RECORD path escapes venv: {name}")
        data = _read_regular_file_no_symlinks(installed_path, maximum_bytes=MAX_IDENTITY_FILE_BYTES)
        if _sha256(data) != expected_sha or len(data) != expected_size:
            raise T3IntegrationError(f"installed wheel payload mismatch: {name}")
    for item in files:
        item_name = str(item).replace(os.sep, "/")
        if item_name.endswith((".pyc", ".pyo")):
            raise T3IntegrationError(f"unapproved runtime bytecode found: {name}")
        if item.hash is None:
            if not item_name.endswith(".dist-info/RECORD"):
                raise T3IntegrationError(f"installed RECORD has unhashed entry: {name}")
            continue
        if item.hash.mode != "sha256":
            raise T3IntegrationError(f"installed RECORD uses non-SHA256 entry: {name}")
        installed_path = Path(os.path.abspath(distribution.locate_file(item)))
        if not _path_is_within(installed_path, venv_root):
            raise T3IntegrationError(f"installed RECORD path escapes venv: {name}")
        data = _read_regular_file_no_symlinks(installed_path, maximum_bytes=MAX_IDENTITY_FILE_BYTES)
        encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
        if encoded != item.hash.value:
            raise T3IntegrationError(f"installed RECORD digest mismatch: {name}")


def _identity_command(arguments: tuple[str, ...]) -> str:
    try:
        completed = subprocess.run(
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=5,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise T3IntegrationError("Homebrew runtime identity command failed") from exc
    if (
        completed.returncode != 0
        or len(completed.stdout) > _IDENTITY_COMMAND_MAX_BYTES
        or len(completed.stderr) > _IDENTITY_COMMAND_MAX_BYTES
    ):
        raise T3IntegrationError("Homebrew runtime identity command failed")
    try:
        return completed.stdout.decode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise T3IntegrationError("Homebrew runtime identity output is invalid") from exc


def _require_no_acl(path: Path) -> None:
    output = _identity_command(("/bin/ls", "-lde", str(path)))
    lines = output.splitlines()
    if len(lines) != 1 or not lines[0] or lines[0].split(maxsplit=1)[0].endswith("+"):
        raise T3IntegrationError("Homebrew runtime ACL is not empty")


def _require_path_identity(
    path: Path, *, kind: str, uid: int, gid: int, mode: int
) -> None:
    try:
        metadata = os.lstat(path)
    except OSError as exc:
        raise T3IntegrationError("Homebrew runtime path is missing") from exc
    kinds = {
        "directory": stat.S_ISDIR,
        "file": stat.S_ISREG,
        "symlink": stat.S_ISLNK,
    }
    if kind not in kinds or not kinds[kind](metadata.st_mode):
        raise T3IntegrationError("Homebrew runtime path type mismatch")
    if (
        metadata.st_uid != uid
        or metadata.st_gid != gid
        or stat.S_IMODE(metadata.st_mode) != mode
    ):
        raise T3IntegrationError("Homebrew runtime path metadata mismatch")
    _require_no_acl(path)


def _parse_directory_record(output: str) -> dict[str, list[str]]:
    record: dict[str, list[str]] = {}
    for line in output.splitlines():
        if not line or line[:1].isspace() or ":" not in line:
            raise T3IntegrationError("admin group record is malformed")
        key, values = line.split(":", 1)
        if key in record:
            raise T3IntegrationError("admin group record has duplicate fields")
        record[key] = values.strip().split()
    return record


def _require_exact_admin_group() -> None:
    record = _parse_directory_record(
        _identity_command(("/usr/bin/dscl", ".", "-read", "/Groups/admin"))
    )
    if "NestedGroups" in record or "NestedGroupMembership" in record:
        raise T3IntegrationError("admin group has nested membership")
    try:
        primary_gid = int(record["PrimaryGroupID"][0])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise T3IntegrationError("admin group identity is incomplete") from exc
    if (
        primary_gid != _TA_P1_HOMEBREW_ADMIN_GID
        or frozenset(record.get("GroupMembership", ()))
        != _TA_P1_HOMEBREW_ADMIN_NAMES
        or frozenset(record.get("GroupMembers", ()))
        != _TA_P1_HOMEBREW_ADMIN_GUIDS
    ):
        raise T3IntegrationError("admin group membership mismatch")
    for user in sorted(_TA_P1_HOMEBREW_ADMIN_NAMES):
        output = _identity_command(
            ("/usr/bin/dsmemberutil", "checkmembership", "-U", user, "-G", "admin")
        )
        if output.strip() != "user is a member of the group":
            raise T3IntegrationError("admin effective membership mismatch")


def _read_exact_homebrew_file(path: Path, *, expected_sha256: str) -> bytes:
    descriptor: int | None = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.geteuid()
            or metadata.st_gid != _TA_P1_HOMEBREW_ADMIN_GID
            or stat.S_IMODE(metadata.st_mode) != 0o755
            or metadata.st_size > MAX_IDENTITY_FILE_BYTES
        ):
            raise T3IntegrationError("Homebrew runtime file metadata mismatch")
        chunks: list[bytes] = []
        remaining = metadata.st_size
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) != metadata.st_size or _sha256(data) != expected_sha256:
            raise T3IntegrationError("Homebrew runtime file SHA-256 mismatch")
        return data
    except OSError as exc:
        raise T3IntegrationError("Homebrew runtime file is unsafe") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _mach_o_dependencies(path: Path) -> frozenset[str]:
    output = _identity_command(("/usr/bin/otool", "-L", str(path)))
    lines = output.splitlines()
    if not lines or lines[0] != f"{path}:":
        raise T3IntegrationError("Homebrew Mach-O identity is malformed")
    dependencies: set[str] = set()
    for line in lines[1:]:
        value = line.strip()
        if " (" not in value:
            raise T3IntegrationError("Homebrew Mach-O dependency is malformed")
        dependencies.add(value.split(" (", 1)[0])
    return frozenset(dependencies)


def _verify_ta_p1_homebrew_python(
    authority: Mapping[str, object], python: Path, resolved: Path, venv_root: Path
) -> bytes:
    if (
        authority.get("source_git_head") != _TA_P1_HOMEBREW_SOURCE_HEAD
        or resolved != _TA_P1_HOMEBREW_PYTHON
        or authority.get("python_executable_sha256")
        != _TA_P1_HOMEBREW_PYTHON_SHA256
    ):
        raise T3IntegrationError("Homebrew Python exception does not match TA-P1 pins")
    secondary = python.parent / "python3.12"
    try:
        if os.readlink(secondary) != str(
            _TA_P1_HOMEBREW_OPT_LINK / "bin/python3.12"
        ):
            raise T3IntegrationError("Homebrew Python symlink chain mismatch")
        if os.readlink(_TA_P1_HOMEBREW_OPT_LINK) != _TA_P1_HOMEBREW_OPT_LINK_TARGET:
            raise T3IntegrationError("Homebrew opt symlink target mismatch")
    except OSError as exc:
        raise T3IntegrationError("Homebrew Python symlink chain is missing") from exc

    _require_exact_admin_group()
    user_uid = os.geteuid()
    identities = (
        (
            _TA_P1_HOMEBREW_PREFIX,
            "directory",
            _TA_P1_HOMEBREW_PREFIX_UID,
            _TA_P1_HOMEBREW_PREFIX_GID,
            0o755,
        ),
        (_TA_P1_HOMEBREW_CELLAR, "directory", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o775),
        (_TA_P1_HOMEBREW_CELLAR / "python@3.12", "directory", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
        (_TA_P1_HOMEBREW_PYTHON_ROOT, "directory", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
        (_TA_P1_HOMEBREW_PYTHON_ROOT / "Frameworks", "directory", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
        (_TA_P1_HOMEBREW_PYTHON_ROOT / "Frameworks/Python.framework", "directory", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
        (_TA_P1_HOMEBREW_PYTHON_ROOT / "Frameworks/Python.framework/Versions", "directory", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
        (_TA_P1_HOMEBREW_PYTHON_ROOT / "Frameworks/Python.framework/Versions/3.12", "directory", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
        (_TA_P1_HOMEBREW_OPT, "directory", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o775),
        (_TA_P1_HOMEBREW_OPT_LINK, "symlink", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
        (_TA_P1_HOMEBREW_PYTHON, "file", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
        (_TA_P1_HOMEBREW_FRAMEWORK, "file", user_uid, _TA_P1_HOMEBREW_ADMIN_GID, 0o755),
    )
    for path, kind, uid, gid, mode in identities:
        _require_path_identity(path, kind=kind, uid=uid, gid=gid, mode=mode)

    python_data = _read_exact_homebrew_file(
        _TA_P1_HOMEBREW_PYTHON,
        expected_sha256=_TA_P1_HOMEBREW_PYTHON_SHA256,
    )
    _read_exact_homebrew_file(
        _TA_P1_HOMEBREW_FRAMEWORK,
        expected_sha256=_TA_P1_HOMEBREW_FRAMEWORK_SHA256,
    )
    cellar_framework = str(_TA_P1_HOMEBREW_FRAMEWORK)
    opt_framework = str(
        _TA_P1_HOMEBREW_OPT_LINK
        / "Frameworks/Python.framework/Versions/3.12/Python"
    )
    if _mach_o_dependencies(_TA_P1_HOMEBREW_PYTHON) != frozenset(
        {cellar_framework, "/usr/lib/libSystem.B.dylib"}
    ):
        raise T3IntegrationError("Homebrew Python dependencies mismatch")
    if _mach_o_dependencies(_TA_P1_HOMEBREW_FRAMEWORK) != frozenset(
        {
            opt_framework,
            "/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation",
            "/usr/lib/libSystem.B.dylib",
        }
    ):
        raise T3IntegrationError("Homebrew framework dependencies mismatch")
    if (
        Path(sys.executable).absolute() != python
        or Path(sys.prefix).absolute() != venv_root
        or Path(sys.base_prefix).absolute() == venv_root
    ):
        raise T3IntegrationError("runtime Python or venv origin mismatch")
    return python_data


def _verify_python_executable(
    authority: Mapping[str, object], venv_root: Path
) -> None:
    python = _absolute_path(authority["python_executable"], "python_executable")
    try:
        metadata = os.lstat(python)
        link_target = os.readlink(python)
    except OSError as exc:
        raise T3IntegrationError("runtime Python symlink is missing") from exc
    if (
        not stat.S_ISLNK(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or metadata.st_mode & 0o022
        or link_target != authority["python_executable_link_target"]
    ):
        raise T3IntegrationError("runtime Python symlink identity mismatch")
    resolved = _absolute_path(
        authority["python_resolved_executable"], "python_resolved_executable"
    )
    try:
        actual_resolved = python.resolve(strict=True)
    except OSError as exc:
        raise T3IntegrationError("runtime Python symlink cannot be resolved") from exc
    if actual_resolved != resolved:
        raise T3IntegrationError("runtime Python resolved origin mismatch")
    try:
        python_data = _read_regular_file_no_symlinks(
            resolved, maximum_bytes=MAX_IDENTITY_FILE_BYTES
        )
    except T3IntegrationError:
        python_data = _verify_ta_p1_homebrew_python(
            authority, python, resolved, venv_root
        )
    if _sha256(python_data) != authority["python_executable_sha256"]:
        raise T3IntegrationError("runtime Python SHA-256 mismatch")
    if Path(sys.executable).absolute() != python or Path(sys.prefix).absolute() != venv_root or Path(sys.base_prefix).absolute() == venv_root:
        raise T3IntegrationError("runtime Python or venv origin mismatch")


def _default_runtime_validator(authority: Mapping[str, object]) -> None:
    venv_root = _absolute_path(authority["venv_root"], "venv_root")
    _verify_python_executable(authority, venv_root)
    pyvenv = _absolute_path(authority["pyvenv_cfg_path"], "pyvenv_cfg_path")
    if _sha256(_read_regular_file_no_symlinks(pyvenv, maximum_bytes=MAX_AUTHORITY_BYTES)) != authority["pyvenv_cfg_sha256"]:
        raise T3IntegrationError("runtime pyvenv.cfg SHA-256 mismatch")
    site_root = _absolute_path(authority["site_packages_root"], "site_packages_root")
    if not _path_is_within(site_root, venv_root):
        raise T3IntegrationError("runtime site-packages escapes venv")
    records = _validate_runtime_wheel_records(authority["runtime_wheels"])
    expected = {_normalized_distribution_name(str(item["name"])): str(item["version"]) for item in records}
    distributions = list(importlib.metadata.distributions(path=[str(site_root)]))
    actual = {
        _normalized_distribution_name(str(dist.metadata["Name"])): dist.version
        for dist in distributions
    }
    if len(actual) != len(distributions):
        raise T3IntegrationError("runtime installed distribution names are duplicated")
    if actual != expected:
        raise T3IntegrationError("runtime installed distribution closure mismatch")
    for wheel in records:
        payload = _wheel_record(_absolute_path(wheel["path"], "runtime_wheels.path"), str(wheel["sha256"]))
        _verify_installed_distribution(wheel, payload, venv_root)
    package_root = _absolute_path(authority["installed_package_root"], "installed_package_root")
    if not _path_is_within(package_root, site_root):
        raise T3IntegrationError("installed package root escapes site-packages")
    imports = authority["import_origins"]
    assert isinstance(imports, dict)
    for module, expected in imports.items():
        spec = importlib.util.find_spec(module)
        if spec is None or spec.origin is None:
            raise T3IntegrationError(f"runtime import origin missing: {module}")
        actual_path = Path(spec.origin).absolute()
        if actual_path != _absolute_path(expected, f"import_origins.{module}") or not _path_is_within(actual_path, venv_root):
            raise T3IntegrationError(f"runtime import origin mismatch: {module}")


def _verify_bound_files(authority: Mapping[str, object], *, launcher_path: Path, expected_launcher_sha256: str, decision_path: Path, expected_decision_sha256: str) -> bytes:
    if _sha256(_read_regular_file_no_symlinks(decision_path, maximum_bytes=MAX_IDENTITY_FILE_BYTES)) != expected_decision_sha256:
        raise T3IntegrationError("Human Decision SHA-256 mismatch")
    if _sha256(_read_regular_file_no_symlinks(launcher_path, maximum_bytes=MAX_AUTHORITY_BYTES)) != expected_launcher_sha256:
        raise T3IntegrationError("run-specific launcher SHA-256 mismatch")
    bound_files = [
        ("build_report_path", "build_report_sha256"), ("core_path", "core_sha256"),
        ("hp_worker_path", "hp_worker_sha256"),
        ("worker_path", "worker_sha256"),
    ]
    if authority["authority_schema"] == AUTHORITY_SCHEMA:
        bound_files.append(("sealed_result_path", "sealed_result_sha256"))
    for path_name, hash_name in bound_files:
        content = _read_regular_file_no_symlinks(_absolute_path(authority[path_name], path_name), maximum_bytes=MAX_IDENTITY_FILE_BYTES)
        if _sha256(content) != authority[hash_name]:
            raise T3IntegrationError(f"authority {path_name} identity mismatch")
    if authority["authority_schema"] == FIXED_FIXTURE_AUTHORITY_SCHEMA:
        profile_path = Path(str(_fixed_fixture_profile.__file__)).absolute()
        package_root = _absolute_path(
            authority["installed_package_root"], "installed_package_root"
        )
        if not _path_is_within(profile_path, package_root):
            raise T3IntegrationError("fixed-fixture profile escapes installed package")
        profile_bytes = _read_regular_file_no_symlinks(
            profile_path, maximum_bytes=MAX_IDENTITY_FILE_BYTES
        )
        if (
            _sha256(profile_bytes) != authority["fixture_profile_sha256"]
            or FIXTURE_SET_SHA256 != authority["fixture_set_sha256"]
        ):
            raise T3IntegrationError("fixed-fixture installed profile mismatch")
    try:
        hp_manifest = build_hp_core_manifest(
            _absolute_path(authority["hp_source_root"], "hp_source_root")
        )
    except Exception as exc:
        raise T3IntegrationError("authority HP source root identity failed") from exc
    if hp_manifest.aggregate_sha256 != authority["hp_core_sha256"]:
        raise T3IntegrationError("authority HP source aggregate mismatch")
    build_report = _read_regular_file_no_symlinks(_absolute_path(authority["build_report_path"], "build_report_path"), maximum_bytes=MAX_IDENTITY_FILE_BYTES)
    if f"GIT_HEAD={authority['source_git_head']}\n".encode("ascii") not in build_report.splitlines(keepends=True):
        raise T3IntegrationError("build report source HEAD binding missing")
    job_bytes = _read_regular_file_no_symlinks(_absolute_path(authority["input_path"], "input_path"), maximum_bytes=MAX_JOB_BYTES)
    if _sha256(job_bytes) != authority["job_bytes_sha256"]:
        raise T3IntegrationError("authority job bytes SHA-256 mismatch")
    return job_bytes


def _write_durable_create_only(path: Path, evidence: Path, data: bytes, *, diagnostic: str) -> None:
    if path.parent != evidence:
        raise T3IntegrationError(f"{diagnostic} path escapes evidence directory")
    directory = _open_directory_without_symlinks(evidence)
    descriptor: int | None = None
    try:
        try:
            descriptor = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        except OSError as exc:
            raise T3IntegrationError(f"{diagnostic} already exists or cannot be created") from exc
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise T3IntegrationError(f"short {diagnostic} write")
            view = view[written:]
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_nlink != 1 or stat.S_IMODE(metadata.st_mode) != 0o600:
            raise T3IntegrationError(f"{diagnostic} metadata mismatch")
        _sync_regular_file(descriptor)
        os.close(descriptor)
        descriptor = None
        os.fsync(directory)
        reader = os.open(path.name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=directory)
        try:
            chunks: list[bytes] = []
            while True:
                chunk = os.read(reader, 65_536)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            os.close(reader)
        if b"".join(chunks) != data:
            raise T3IntegrationError(f"{diagnostic} read-back mismatch")
    except T3IntegrationError:
        raise
    except OSError as exc:
        raise T3IntegrationError(f"{diagnostic} persistence failed") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(directory)


def _outcome_record(capability: _OneShotReferenceCapability, *, state: str, diagnostic: str, result_sha256: str | None) -> bytes:
    return canonical_json_bytes({
        "authority_record_sha256": capability.authority_record_sha256,
        "decision_id": capability.decision_id, "decision_sha256": capability.decision_sha256,
        "diagnostic": diagnostic, "result_sha256": result_sha256,
        "run_id": capability.run_id, "schema": OUTCOME_SCHEMA,
        "state": state, "verified": False,
    })


def _assert_initial_durable_state(capability: _OneShotReferenceCapability) -> None:
    directory = _open_directory_without_symlinks(capability.evidence_directory)
    try:
        for path in (capability.guard_path, capability.result_path, capability.outcome_path):
            try:
                os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise T3IntegrationError("durable run artifact already exists")
    finally:
        os.close(directory)


def _assert_non_normative_result(value: object) -> dict[str, object]:
    if type(value) is not dict or value.get("verified") is not False or value.get("add1_closed") is not False or value.get("r2_normative_status") != "NON_NORMATIVE" or value.get("execution_class") != "LIVE_QUALIFIED_HP_R2_T3" or value.get("execution_mode") != "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3":
        raise T3IntegrationError("live result attempts a status promotion")
    return value


def _execute_pinned_ta_p1_authority(
    *, authority_record_path: Path, expected_authority_sha256: str,
    decision_path: Path, expected_decision_sha256: str, expected_decision_id: str,
    expected_run_id: str, expected_run_root: Path, launcher_path: Path,
    expected_launcher_sha256: str,
    trace_sink: Callable[[dict[str, object]], None] | None = None,
) -> dict[str, object]:
    """Execute after an external Human procedure verifies every supplied pin.

    The arguments re-check byte identity and consistency inside the isolated
    process; they are not secret capabilities and do not themselves prove
    authorization. The external procedure must independently verify the exact
    decision, authority and launcher digests immediately before execution.
    """

    authority, _ = _load_authority(authority_record_path, expected_authority_sha256)
    _validate_static_authority(authority)
    _validate_fixed_layout(authority)
    _verify_external_pins(
        authority, authority_record_path=authority_record_path,
        expected_authority_sha256=expected_authority_sha256,
        decision_path=decision_path, expected_decision_sha256=expected_decision_sha256,
        expected_decision_id=expected_decision_id, expected_run_id=expected_run_id,
        expected_run_root=expected_run_root, launcher_path=launcher_path,
        expected_launcher_sha256=expected_launcher_sha256,
    )
    _validate_pre_run_approval(authority)
    _default_runtime_validator(authority)
    job_bytes = _verify_bound_files(
        authority, launcher_path=launcher_path,
        expected_launcher_sha256=expected_launcher_sha256,
        decision_path=decision_path,
        expected_decision_sha256=expected_decision_sha256,
    )
    try:
        job = parse_json_bytes(job_bytes)
    except Exception as exc:
        raise T3IntegrationError("authorized job is invalid JSON") from exc
    if type(job) is not dict or canonical_json_bytes(job) != job_bytes:
        raise T3IntegrationError("authorized job is not canonical JSON")
    timeout = _exact_limit(authority["timeout_seconds"], "timeout_seconds", positive=True)
    grace = _exact_limit(authority["termination_grace_seconds"], "termination_grace_seconds", positive=False)
    capability = _OneShotReferenceCapability(
        authority_record_path=authority_record_path,
        authority_record_sha256=expected_authority_sha256,
        approval_path=_absolute_path(authority["approval_path"], "approval_path"),
        approval_sha256=str(authority["approval_sha256"]),
        decision_id=expected_decision_id, decision_path=decision_path,
        decision_sha256=expected_decision_sha256, approved_by="Human",
        run_id=expected_run_id, run_root=expected_run_root,
        baseline_git_head=str(authority["source_git_head"]),
        installed_package_sha256=str(authority["installed_wheel_sha256"]),
        input_sha256=str(authority["input_sha256"]),
        hp_core_sha256=str(authority["hp_core_sha256"]),
        hp_worker_sha256=str(authority["hp_worker_sha256"]),
        core_sha256=str(authority["core_sha256"]),
        worker_sha256=str(authority["worker_sha256"]),
        sealed_result_sha256=(
            str(authority["sealed_result_sha256"])
            if authority["authority_schema"] == AUTHORITY_SCHEMA else None
        ),
        hp_worker_path=_absolute_path(authority["hp_worker_path"], "hp_worker_path"),
        hp_source_root=_absolute_path(authority["hp_source_root"], "hp_source_root"),
        worker_path=_absolute_path(authority["worker_path"], "worker_path"),
        cwd=_absolute_path(authority["cwd"], "cwd"),
        evidence_directory=_absolute_path(authority["evidence_directory"], "evidence_directory"),
        guard_path=_absolute_path(authority["guard_path"], "guard_path"),
        result_path=_absolute_path(authority["result_path"], "result_path"),
        outcome_path=_absolute_path(authority["outcome_path"], "outcome_path"),
        timeout_seconds=timeout, termination_grace_seconds=grace,
        case_id=str(authority["case_id"]),
        job_bytes_sha256=str(authority["job_bytes_sha256"]),
        fixture_set_sha256=(
            str(authority["fixture_set_sha256"])
            if authority["authority_schema"] == FIXED_FIXTURE_AUTHORITY_SCHEMA
            else None
        ),
        fixture_profile_sha256=(
            str(authority["fixture_profile_sha256"])
            if authority["authority_schema"] == FIXED_FIXTURE_AUTHORITY_SCHEMA
            else None
        ),
    )
    _assert_initial_durable_state(capability)
    protocol_mode = (
        trace_sink is None
        and Path(sys.argv[0]).absolute() == launcher_path.absolute()
    )
    protocol_traces: list[dict[str, object]] | None = [] if protocol_mode else None
    effective_trace_sink = (
        protocol_traces.append if protocol_traces is not None else trace_sink
    )
    claim_owned = False
    try:
        live_result = _execute_live_reference(
            job, authorization=capability,
            hp_worker=capability.hp_worker_path,
            hp_source_root=capability.hp_source_root,
            worker=capability.worker_path,
            cwd=capability.cwd, timeout_seconds=timeout,
            termination_grace_seconds=grace,
            trace_sink=effective_trace_sink,
        )
        claim_owned = True
        result = _assert_non_normative_result(live_result)
        result_bytes = canonical_json_bytes(result)
        _write_durable_create_only(capability.result_path, capability.evidence_directory, result_bytes, diagnostic="result")
        _write_durable_create_only(
            capability.outcome_path, capability.evidence_directory,
            _outcome_record(capability, state="COMPLETED_SUCCESS", diagnostic="NONE", result_sha256=_sha256(result_bytes)),
            diagnostic="outcome",
        )
        if protocol_traces is not None:
            if (
                len(protocol_traces) != 2
                or {record.get("role") for record in protocol_traces} != {"HP", "R2"}
            ):
                raise T3IntegrationError("complete HP/R2 execution trace is unavailable")
            envelope = canonical_json_bytes(
                {
                    "children": protocol_traces,
                    "result": result,
                    "schema": "idt-lab-trusted-launcher-output-1",
                }
            )
            view = memoryview(envelope)
            while view:
                written = os.write(sys.stdout.fileno(), view)
                if written <= 0:
                    raise T3IntegrationError("trusted launcher stdout short write")
                view = view[written:]
        return result
    except _GuardAlreadyClaimedError:
        raise
    except Exception as caught:
        failure = caught
        if isinstance(caught, _GuardClaimedExecutionError):
            claim_owned = True
            failure = caught.failure
        if claim_owned and not capability.outcome_path.exists():
            try:
                _write_durable_create_only(
                    capability.outcome_path, capability.evidence_directory,
                    _outcome_record(capability, state="COMPLETED_FAILURE", diagnostic=type(failure).__name__, result_sha256=None),
                    diagnostic="outcome",
                )
            except Exception as outcome_exc:
                raise T3IntegrationError("terminal outcome could not be persisted; guard remains consumed") from outcome_exc
        if failure is not caught:
            raise failure from caught
        raise


def _execute_pinned_ta_p1_report_envelope(**pins: object) -> dict[str, object]:
    """Return the full trusted result plus the two bounded child records.

    This is the report-owner entrypoint. It does not create a second execution
    route: all authority, one-shot and durable-result behavior remains owned by
    ``_execute_pinned_ta_p1_authority``.
    """

    traces: list[dict[str, object]] = []
    if "trace_sink" in pins:
        raise T3IntegrationError("report envelope owns the trace sink")
    result = _execute_pinned_ta_p1_authority(
        **pins,  # type: ignore[arg-type]
        trace_sink=traces.append,
    )
    if len(traces) != 2 or {record.get("role") for record in traces} != {"HP", "R2"}:
        raise T3IntegrationError("complete HP/R2 execution trace is unavailable")
    return {
        "children": traces,
        "result": result,
        "schema": "idt-lab-trusted-launcher-output-1",
    }


__all__: list[str] = []
