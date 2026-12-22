"""Thin installed-package HP adapter for private ordinary execution."""

from __future__ import annotations

import hashlib
import importlib
from importlib.machinery import PathFinder, SourceFileLoader
import os
from pathlib import Path
import stat
import sys

sys.dont_write_bytecode = True

_RUNTIME_DEPENDENCIES_READY = False

def _absolute_lexical(path: object) -> Path:
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError("idt_lab import origin is unavailable")
    return Path(os.path.abspath(os.fspath(path)))


def _verify_source_spec(
    fullname: str,
    search_path: list[str] | None,
    *,
    expected_origin: Path,
    expected_package_root: Path | None = None,
) -> None:
    spec = PathFinder.find_spec(fullname, search_path)
    if spec is None or not isinstance(spec.loader, SourceFileLoader):
        raise ValueError("idt_lab import loader is untrusted")
    if _absolute_lexical(spec.origin) != expected_origin:
        raise ValueError("idt_lab import origin mismatch")
    locations = spec.submodule_search_locations
    if expected_package_root is None:
        if locations is not None:
            raise ValueError("idt_lab submodule origin is not a source module")
    elif locations is None or tuple(
        _absolute_lexical(candidate) for candidate in locations
    ) != (expected_package_root,):
        raise ValueError("idt_lab submodule search locations mismatch")


def _preflight_import_layout(source_root: Path) -> None:
    """Check actual import resolution without executing package code."""

    root = _absolute_lexical(source_root)
    package_root = root / "idt_lab"
    _verify_source_spec(
        "idt_lab",
        None,
        expected_origin=package_root / "__init__.py",
        expected_package_root=package_root,
    )
    for name in ("_hp_worker", "worker_protocol"):
        _verify_source_spec(
            f"idt_lab.{name}",
            [str(package_root)],
            expected_origin=package_root / f"{name}.py",
        )


def _verify_loaded_package_origin(package: object, source_root: Path) -> None:
    package_root = _absolute_lexical(source_root) / "idt_lab"
    try:
        package_file = _absolute_lexical(getattr(package, "__file__", None))
        package_paths = tuple(
            _absolute_lexical(candidate)
            for candidate in getattr(package, "__path__", ())
        )
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError("idt_lab import origin is unavailable") from exc
    if (
        package_file != package_root / "__init__.py"
        or package_paths != (package_root,)
    ):
        raise ValueError("idt_lab import origin mismatch")


def _install_runtime_dependencies(source_root: Path) -> None:
    """Import Laboratory modules only after the executable preflight."""

    global _RUNTIME_DEPENDENCIES_READY, _hp_worker, transport_policy_caps
    _preflight_import_layout(source_root)
    if _RUNTIME_DEPENDENCIES_READY:
        _verify_import_origin(source_root)
        return
    package = importlib.import_module("idt_lab")
    _verify_loaded_package_origin(package, source_root)
    hp_worker = importlib.import_module("idt_lab._hp_worker")
    protocol = importlib.import_module("idt_lab.worker_protocol")

    _hp_worker = hp_worker
    transport_policy_caps = protocol.transport_policy_caps
    _RUNTIME_DEPENDENCIES_READY = True
    _verify_import_origin(source_root)


def _read_regular_sha256(path: Path) -> str:
    descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 1_048_576:
            raise ValueError("ordinary HP worker source is unsafe")
        digest = hashlib.sha256()
        remaining = metadata.st_size
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
        if remaining:
            raise ValueError("ordinary HP worker changed while reading")
        return digest.hexdigest()
    finally:
        os.close(descriptor)


def _reject_unverified_bytecode(source_root: Path) -> None:
    """Reject package/core bytecode before importing any Laboratory module."""

    package_root = source_root / "idt_lab"
    try:
        package_metadata = os.lstat(package_root)
    except OSError as exc:
        raise ValueError("idt_lab package directory is unavailable") from exc
    if not stat.S_ISDIR(package_metadata.st_mode):
        raise ValueError("unverified package symlink is present")
    for directory, directory_names, file_names in os.walk(
        package_root, followlinks=False
    ):
        for name in (*directory_names, *file_names):
            if os.path.islink(Path(directory, name)):
                raise ValueError("unverified package symlink is present")
        if any(name.endswith((".pyc", ".pyo")) for name in file_names):
            raise ValueError("unverified package bytecode is present")
    top_cache = source_root / "__pycache__"
    if os.path.lexists(top_cache):
        if top_cache.is_symlink() or not top_cache.is_dir():
            raise ValueError("unverified frozen-core cache is unsafe")
        if any(
            candidate.name.startswith(
                ("hp_v0_4.", "input_adapter_v0_4.", "zero_chi2_v0_4.")
            )
            and candidate.name.endswith((".pyc", ".pyo"))
            for candidate in top_cache.iterdir()
        ):
            raise ValueError("unverified frozen-core bytecode is present")


def _verify_import_origin(source_root: Path) -> None:
    """Bind the imported package and HP dependency to one installed layout."""

    package = sys.modules.get("idt_lab")
    if package is None:
        raise ValueError("idt_lab package was not imported")
    try:
        package_root = (Path(source_root) / "idt_lab").resolve(strict=True)
        package_file = Path(getattr(package, "__file__", "")).resolve(strict=True)
        hp_worker_file = Path(_hp_worker.__file__).resolve(strict=True)
        package_paths = {
            Path(candidate).resolve(strict=True)
            for candidate in getattr(package, "__path__", ())
        }
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        raise ValueError("idt_lab import origin is unavailable") from exc
    if (
        package_file != package_root / "__init__.py"
        or hp_worker_file != package_root / "_hp_worker.py"
        or package_paths != {package_root}
    ):
        raise ValueError("idt_lab import origin mismatch")


def process_ordinary_request(request_bytes: bytes, *, source_root: Path) -> bytes:
    """Run the frozen HP callable after its existing identity checks."""

    root = Path(source_root)
    _reject_unverified_bytecode(root)
    _install_runtime_dependencies(root)
    _verify_import_origin(root)
    _hp_worker._verify_frozen_source_root(root)
    analyze_case = _hp_worker._load_frozen_analyze_case(root)
    response = _hp_worker.process_request(
        request_bytes,
        actual_core_sha256=_hp_worker.HP_CORE_AGGREGATE_SHA256,
        analyze_case=analyze_case,
    )
    _hp_worker._verify_frozen_source_root(root)
    return response


def main() -> int:
    """Read one bounded request and emit one canonical response."""

    try:
        if len(sys.argv) != 1:
            return 64
        worker = Path(sys.argv[0])
        if not worker.is_absolute() or worker.resolve() != Path(__file__).resolve():
            return 64
        worker_sha256 = _read_regular_sha256(worker)
        source_root = worker.parent.parent
        _reject_unverified_bytecode(source_root)
        _install_runtime_dependencies(source_root)
        _verify_import_origin(source_root)
        caps = transport_policy_caps(None)
        request = sys.stdin.buffer.read(caps.request_cap + 1)
        if len(request) > caps.request_cap:
            return 65
        response = process_ordinary_request(request, source_root=source_root)
        if _read_regular_sha256(worker) != worker_sha256:
            return 70
        sys.stdout.buffer.write(response)
        sys.stdout.buffer.flush()
        return 0
    except BaseException:
        return 70


if __name__ == "__main__":
    raise SystemExit(main())
