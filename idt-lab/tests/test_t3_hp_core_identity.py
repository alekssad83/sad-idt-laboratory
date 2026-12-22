from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import sys

import pytest

from idt_lab.hp_core_identity import (
    FROZEN_CORE_ALLOWLIST,
    HPCoreIdentityError,
    HPCoreManifest,
    MANIFEST_FORMAT_VERSION,
    build_hp_core_manifest,
)


SOURCE_ROOT = (Path(__file__).parents[1] / "src").resolve()
EXPECTED_MANIFEST = (
    b'{"format_version":"t3-hp-core-manifest-1","modules":['
    b'{"file_name":"hp_v0_4.py","module_name":"hp_v0_4",'
    b'"sha256":"005f5a08ca03f94b88f2b7e130e251f04a29473cea51becd9e11a8352d8a7fca",'
    b'"size_bytes":24032},'
    b'{"file_name":"input_adapter_v0_4.py","module_name":"input_adapter_v0_4",'
    b'"sha256":"578ce5afd418a95d79d391e1f85c0ac88c653122438a3bce6212325310736277",'
    b'"size_bytes":5643},'
    b'{"file_name":"zero_chi2_v0_4.py","module_name":"zero_chi2_v0_4",'
    b'"sha256":"6629c85166f699c832975414c4f2ac8374c23b7297b1af835f459ce47a4570ab",'
    b'"size_bytes":9498}]}\n'
)
EXPECTED_AGGREGATE = hashlib.sha256(EXPECTED_MANIFEST).hexdigest()


def _copy_frozen_sources(destination: Path) -> None:
    for source in FROZEN_CORE_ALLOWLIST:
        destination.joinpath(source.file_name).write_bytes(
            SOURCE_ROOT.joinpath(source.file_name).read_bytes()
        )


def test_fixed_sources_produce_exact_deterministic_manifest() -> None:
    first = build_hp_core_manifest(SOURCE_ROOT)
    second = build_hp_core_manifest(SOURCE_ROOT)

    assert first == second
    assert first.format_version == MANIFEST_FORMAT_VERSION
    assert first.modules == FROZEN_CORE_ALLOWLIST
    assert first.canonical_bytes == EXPECTED_MANIFEST
    assert first.canonical_bytes.endswith(b"\n")
    assert not first.canonical_bytes.endswith(b"\n\n")
    assert first.aggregate_sha256 == EXPECTED_AGGREGATE


def test_allowlist_order_and_names_are_fixed() -> None:
    assert [source.module_name for source in FROZEN_CORE_ALLOWLIST] == [
        "hp_v0_4",
        "input_adapter_v0_4",
        "zero_chi2_v0_4",
    ]
    assert [source.file_name for source in FROZEN_CORE_ALLOWLIST] == [
        "hp_v0_4.py",
        "input_adapter_v0_4.py",
        "zero_chi2_v0_4.py",
    ]


def test_wrong_size_is_rejected(tmp_path: Path) -> None:
    _copy_frozen_sources(tmp_path)
    target = tmp_path / "hp_v0_4.py"
    target.write_bytes(target.read_bytes() + b"x")
    with pytest.raises(HPCoreIdentityError, match="size mismatch"):
        build_hp_core_manifest(tmp_path)


def test_wrong_hash_with_same_size_is_rejected(tmp_path: Path) -> None:
    _copy_frozen_sources(tmp_path)
    target = tmp_path / "input_adapter_v0_4.py"
    content = bytearray(target.read_bytes())
    content[0] ^= 1
    target.write_bytes(content)
    with pytest.raises(HPCoreIdentityError, match="SHA-256 mismatch"):
        build_hp_core_manifest(tmp_path)


@pytest.mark.parametrize("missing_name", [source.file_name for source in FROZEN_CORE_ALLOWLIST])
def test_missing_or_renamed_source_is_rejected(
    tmp_path: Path, missing_name: str
) -> None:
    for source in FROZEN_CORE_ALLOWLIST:
        if source.file_name != missing_name:
            tmp_path.joinpath(source.file_name).write_bytes(
                SOURCE_ROOT.joinpath(source.file_name).read_bytes()
            )
    tmp_path.joinpath(f"renamed-{missing_name}").write_bytes(
        SOURCE_ROOT.joinpath(missing_name).read_bytes()
    )
    with pytest.raises(HPCoreIdentityError, match="missing or unsafe"):
        build_hp_core_manifest(tmp_path)


def test_symlinked_source_is_rejected(tmp_path: Path) -> None:
    _copy_frozen_sources(tmp_path)
    link = tmp_path / "zero_chi2_v0_4.py"
    link.unlink()
    link.symlink_to(SOURCE_ROOT / "zero_chi2_v0_4.py")
    with pytest.raises(HPCoreIdentityError, match="missing or unsafe"):
        build_hp_core_manifest(tmp_path)


def test_symlinked_source_root_is_rejected(tmp_path: Path) -> None:
    actual = tmp_path / "actual"
    actual.mkdir()
    _copy_frozen_sources(actual)
    link = tmp_path / "linked-root"
    link.symlink_to(actual, target_is_directory=True)
    with pytest.raises(HPCoreIdentityError, match="root is missing or unsafe"):
        build_hp_core_manifest(link)


def test_relative_source_root_is_rejected() -> None:
    with pytest.raises(HPCoreIdentityError, match="must be absolute"):
        build_hp_core_manifest(Path("src"))


def test_identity_check_does_not_import_or_assign_trust() -> None:
    script = r'''
from pathlib import Path
import sys

source_root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(source_root))
from idt_lab.hp_core_identity import build_hp_core_manifest

forbidden = {"hp_v0_4", "input_adapter_v0_4", "zero_chi2_v0_4"}
before = forbidden.intersection(sys.modules)
manifest = build_hp_core_manifest(source_root)
after = forbidden.intersection(sys.modules)
assert before == set(), sorted(before)
assert after == set(), sorted(after)
assert b"trusted" not in manifest.canonical_bytes
assert b"ComparisonInput" not in manifest.canonical_bytes
assert b"laboratory_status" not in manifest.canonical_bytes
print(manifest.aggregate_sha256)
'''
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(SOURCE_ROOT)],
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout == EXPECTED_AGGREGATE + "\n"
    assert set(HPCoreManifest.__dataclass_fields__) == {
        "format_version",
        "modules",
        "canonical_bytes",
        "aggregate_sha256",
    }
