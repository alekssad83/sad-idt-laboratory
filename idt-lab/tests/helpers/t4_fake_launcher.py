"""Synthetic bounded launcher used only by T4 reporting tests."""

from __future__ import annotations

import os
import json
from pathlib import Path
import sys
import traceback


def main() -> int:
    try:
        request = json.loads(sys.stdin.buffer.read())
    except Exception:
        return 65
    mode = request.get("mode", "success") if type(request) is dict else "invalid"
    if mode == "true_e2e":
        try:
            source_root = request.get("source_root")
            capability_data = request.get("capability")
            job = request.get("job")
            if type(source_root) is not str or type(capability_data) is not dict or type(job) is not dict:
                return 66
            sys.path.insert(0, source_root)
            from idt_lab.canonical import canonical_json_bytes
            from idt_lab.t3_integration import (
                _SyntheticReferenceContext,
                _execute_synthetic_reference_pair,
            )

            context = _SyntheticReferenceContext(**capability_data)
            hp_worker = Path(request["hp_worker"])
            r2_worker = Path(request["r2_worker"])
            cwd = Path(request["cwd"])
            traces: list[dict[str, object]] = []
            result = _execute_synthetic_reference_pair(
                job,
                context=context,
                hp_worker=hp_worker,
                worker=r2_worker,
                cwd=cwd,
                timeout_seconds=float(request["timeout_seconds"]),
                termination_grace_seconds=float(request["termination_grace_seconds"]),
                trace_sink=traces.append,
            )
            os.write(
                sys.stdout.fileno(),
                canonical_json_bytes(
                    {
                        "schema": "idt-lab-trusted-launcher-output-1",
                        "result": result,
                        "children": traces,
                    }
                ),
            )
            return 0
        except Exception:
            Path("launcher-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            return 70
    if mode == "envelope" and type(request.get("envelope")) is dict:
        encoded = json.dumps(
            request["envelope"], allow_nan=False, ensure_ascii=False,
            separators=(",", ":"), sort_keys=True,
        ).encode("utf-8") + b"\n"
        os.write(sys.stdout.fileno(), encoded)
        return 0
    if mode == "success":
        os.write(sys.stdout.fileno(), b'{"status":"SYNTHETIC"}\n')
        return 0
    if mode == "noncanonical":
        os.write(sys.stdout.fileno(), b'{"status": "SYNTHETIC"}\n')
        return 0
    if mode == "stderr":
        os.write(sys.stderr.fileno(), b"synthetic diagnostic\n")
        return 7
    if mode == "overflow":
        os.write(sys.stdout.fileno(), b"x" * 70_000)
        return 0
    return 64


if __name__ == "__main__":
    raise SystemExit(main())
