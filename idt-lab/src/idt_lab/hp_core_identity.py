"""Deterministic source identity for the three frozen K9 HP v0.4 modules.

The aggregate produced here identifies bytes that match the fixed C1_FINAL
allowlist.  It does not import or execute those bytes and does not establish
runtime identity, provenance, trust, or scientific correctness.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat

from .canonical import canonical_json_bytes


MANIFEST_FORMAT_VERSION = "t3-hp-core-manifest-1"


class HPCoreIdentityError(ValueError):
    """A candidate source set does not match the frozen C1_FINAL allowlist."""


@dataclass(frozen=True)
class FrozenCoreSource:
    module_name: str
    file_name: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class HPCoreManifest:
    format_version: str
    modules: tuple[FrozenCoreSource, ...]
    canonical_bytes: bytes
    aggregate_sha256: str


FROZEN_CORE_ALLOWLIST = (
    FrozenCoreSource(
        module_name="hp_v0_4",
        file_name="hp_v0_4.py",
        size_bytes=24_032,
        sha256="005f5a08ca03f94b88f2b7e130e251f04a29473cea51becd9e11a8352d8a7fca",
    ),
    FrozenCoreSource(
        module_name="input_adapter_v0_4",
        file_name="input_adapter_v0_4.py",
        size_bytes=5_643,
        sha256="578ce5afd418a95d79d391e1f85c0ac88c653122438a3bce6212325310736277",
    ),
    FrozenCoreSource(
        module_name="zero_chi2_v0_4",
        file_name="zero_chi2_v0_4.py",
        size_bytes=9_498,
        sha256="6629c85166f699c832975414c4f2ac8374c23b7297b1af835f459ce47a4570ab",
    ),
)


def _read_verified_source(directory_fd: int, source: FrozenCoreSource) -> bytes:
    if "/" in source.file_name or source.file_name in {"", ".", ".."}:
        raise HPCoreIdentityError("frozen source name is invalid")
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_CLOEXEC"):
        raise HPCoreIdentityError("safe source opening is unsupported")
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        descriptor = os.open(source.file_name, flags, dir_fd=directory_fd)
    except OSError as exc:
        raise HPCoreIdentityError(
            f"frozen source is missing or unsafe: {source.file_name}"
        ) from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise HPCoreIdentityError(
                f"frozen source is not a regular file: {source.file_name}"
            )
        if metadata.st_size != source.size_bytes:
            raise HPCoreIdentityError(
                f"frozen source size mismatch: {source.file_name}"
            )

        chunks: list[bytes] = []
        remaining = source.size_bytes + 1
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b"".join(chunks)
        if len(content) != source.size_bytes:
            raise HPCoreIdentityError(
                f"frozen source changed size while reading: {source.file_name}"
            )
        if hashlib.sha256(content).hexdigest() != source.sha256:
            raise HPCoreIdentityError(
                f"frozen source SHA-256 mismatch: {source.file_name}"
            )
        return content
    except OSError as exc:
        raise HPCoreIdentityError(
            f"frozen source could not be read: {source.file_name}"
        ) from exc
    finally:
        os.close(descriptor)


def build_hp_core_manifest(source_root: Path) -> HPCoreManifest:
    """Read and verify the fixed source set, then build its canonical manifest."""

    root = Path(source_root)
    if not root.is_absolute():
        raise HPCoreIdentityError("source root must be absolute")
    if not hasattr(os, "O_DIRECTORY") or not hasattr(os, "O_NOFOLLOW"):
        raise HPCoreIdentityError("safe source directory opening is unsupported")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        directory_fd = os.open(root, flags)
    except OSError as exc:
        raise HPCoreIdentityError("source root is missing or unsafe") from exc
    try:
        if not stat.S_ISDIR(os.fstat(directory_fd).st_mode):
            raise HPCoreIdentityError("source root is not a directory")
        for source in FROZEN_CORE_ALLOWLIST:
            _read_verified_source(directory_fd, source)
    finally:
        os.close(directory_fd)

    manifest_value = {
        "format_version": MANIFEST_FORMAT_VERSION,
        "modules": [
            {
                "file_name": source.file_name,
                "module_name": source.module_name,
                "sha256": source.sha256,
                "size_bytes": source.size_bytes,
            }
            for source in FROZEN_CORE_ALLOWLIST
        ],
    }
    canonical_bytes = canonical_json_bytes(manifest_value)
    return HPCoreManifest(
        format_version=MANIFEST_FORMAT_VERSION,
        modules=FROZEN_CORE_ALLOWLIST,
        canonical_bytes=canonical_bytes,
        aggregate_sha256=hashlib.sha256(canonical_bytes).hexdigest(),
    )


__all__ = [
    "FROZEN_CORE_ALLOWLIST",
    "HPCoreIdentityError",
    "HPCoreManifest",
    "MANIFEST_FORMAT_VERSION",
    "build_hp_core_manifest",
]
