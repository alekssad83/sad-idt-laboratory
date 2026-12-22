"""Finite standalone worker for byte-exact T3 transport tests only."""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import time


MAX_REQUEST_BYTES = 65_536
MAX_TRUSTED_REQUEST_BYTES = 1_048_576


def _canonical_line(value: object) -> bytes:
    return (
        json.dumps(
            value,
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        + b"\n"
    )


def _success(data: bytes) -> None:
    sys.stdout.buffer.write(
        _canonical_line(
            {
                "input_b64": base64.b64encode(data).decode("ascii"),
                "input_sha256": hashlib.sha256(data).hexdigest(),
                "status": "SYNTHETIC_ONLY",
            }
        )
    )


def main() -> int:
    maximum = MAX_REQUEST_BYTES
    if len(sys.argv) == 3 and sys.argv[1] == "--transport-policy":
        if sys.argv[2] != "SYNTHETIC_BOUNDARY_TEST":
            return 64
        maximum = MAX_TRUSTED_REQUEST_BYTES
    elif len(sys.argv) != 1:
        return 64
    prefix = sys.stdin.buffer.read(len(b"duplex:"))
    if prefix == b"duplex:":
        sys.stdout.buffer.write(_canonical_line({"payload": "x" * 50_000}))
        sys.stdout.buffer.flush()
        remainder = sys.stdin.buffer.read(maximum + 1)
        if len(prefix) + len(remainder) > maximum:
            return 64
        return 0

    remainder = sys.stdin.buffer.read(maximum + 1)
    data = prefix + remainder
    if len(data) > maximum:
        return 64
    if data.startswith(b"echo:"):
        _success(data)
        return 0
    if data == b"nonzero":
        return 7
    if data == b"invalid-utf8":
        sys.stdout.buffer.write(b"\xff\n")
        return 0
    if data == b"multiple":
        sys.stdout.buffer.write(b'{"one":1}\n{"two":2}\n')
        return 0
    if data == b"noncanonical":
        sys.stdout.buffer.write(b'{"status": "OK"}\n')
        return 0
    if data == b"stdout-overflow":
        sys.stdout.buffer.write(b"x" * 65_537)
        sys.stdout.buffer.flush()
        time.sleep(1.0)
        return 0
    if data == b"stderr-overflow":
        sys.stderr.buffer.write(b"x" * 16_385)
        sys.stderr.buffer.flush()
        time.sleep(1.0)
        return 0
    if data == b"stderr":
        sys.stderr.buffer.write(b"synthetic warning\n")
        sys.stdout.buffer.write(_canonical_line({"status": "SYNTHETIC_ONLY"}))
        return 0
    if data == b"timeout":
        time.sleep(1.0)
        _success(data)
        return 0
    if data == b"empty":
        return 0
    _success(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
