#!/usr/bin/env python3
"""Create the runtime profile that "lab run" needs on YOUR computer.

Publication add-on for SAD-IDT Laboratory 1.0.0. It is NOT part of the code at
commit 52862fe and is NOT covered by the author's qualification of that code.
A profile made here describes your own installation. It certifies nothing.

Usage (with the Python of the virtual environment where idt-lab is installed):
    VENV/bin/python -I -B make_runtime_profile.py --wheel PATH_TO_WHEEL

It writes two new files and never overwrites an existing one:
    VENV/share/idt-lab/ordinary-runtime-profile.json
    VENV/share/idt-lab/environment-manifest.txt
"""
import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
import platform
import stat
import sys
from pathlib import Path

SOURCE_COMMIT = "52862fef09752eb27da30555e3e1dcb7f89a8fae"
# SHA-256 of every source file at that commit, relative to site-packages.
CODE = {
    "hp_v0_4.py":
        "005f5a08ca03f94b88f2b7e130e251f04a29473cea51becd9e11a8352d8a7fca",
    "idt_lab/__init__.py":
        "e4547b380b702350f7946f99015dae578f6037c6a63f75d28ca5966cd9dd8d08",
    "idt_lab/__main__.py":
        "0c8ab609d2ac5ece23401564c6432f4e811865defc5357ec1c29087050b9079f",
    "idt_lab/_hp_worker.py":
        "5d3e6ba416bd2a9e6257385c52073d4db0d1ef7689e0c207ce1f1500e251bf3f",
    "idt_lab/_ordinary_hp_worker.py":
        "523dc7d590bb44049235269a8aded0715513e75b7ddbaaa1716c3091acdffa31",
    "idt_lab/_ordinary_r2_worker.py":
        "224bbf81aaf006c7ba68eb6cbaa2f5e1f0c110610b3e05b24ea4fbde177dcc75",
    "idt_lab/_r2_worker.py":
        "2e26df8e4963f240d4cc04c32b5c31d379eb8cf7262d21a6b3763bad41bb4088",
    "idt_lab/admitted_case.py":
        "c56e100a6c26af556846f367a83420671755903cf8f5eaae39fef714738a818d",
    "idt_lab/canonical.py":
        "8e09d95abcee91dd35bcdbf7fc5cb39c27ffcbf9ff8ec2584f1237b2f5cc14d5",
    "idt_lab/cli.py":
        "698aaccbb181a915310bcddf0acd114e682dcc7a60d00a562a4ec3f6828b16a9",
    "idt_lab/comparison.py":
        "6ae03391213844a45241a8141605505b73371fe6e3ff575490efb5b15bb2a67c",
    "idt_lab/contracts.py":
        "f2456ceaba2095e140cb617fdccff2c87c3cdf4c799e7e86eb5208a1f1b08682",
    "idt_lab/fixed_fixture_profile_v1.py":
        "49a3f3c7555742e8132cc5424820549b4316520216b87b3d5b35c2e003500c8e",
    "idt_lab/hp_core_identity.py":
        "a5cdfac0e9f1dc1b2a8337d7384367940aa58c628adf58afe36cba9b09a840fb",
    "idt_lab/instrument_cards/k9-hp-v0.4.json":
        "379d1a002083e6354e6d0f243af48612707d55f17401148a863299edae96366b",
    "idt_lab/instrument_cards/r2-v3-ta-p1-sealed.json":
        "2b3bbf5c48d0f79803a0d975ac87356e635777253587971f5ea426d3fd34cac7",
    "idt_lab/instrument_cards/r2-v3.json":
        "0b6b859250366c973f6e24641b85fbb70f4829b0f9757fe118f096c3f4a1c949",
    "idt_lab/instruments/__init__.py":
        "2537072657a0cde05d7b27ed0ff20ed08a52d95f9eaa5c78f888d67b5e72bb37",
    "idt_lab/instruments/k9_hp_v0_4.py":
        "c7d9b2b2015baffe6c1dde8c24b9d543b65210fd80c35670f38b59f8d95f9bd0",
    "idt_lab/schemas/job.schema.json":
        "9e0371ab6538393d3a64877545113985812f4d3432ff9f2e7b36093bd06f781b",
    "idt_lab/subprocess_safety.py":
        "655d61fc6a355ad55e34e8422176d90cf680eaa6d598c6af7d6b876e4886437f",
    "idt_lab/t3_integration.py":
        "ab6a6f753f3af727f080c5944f9282d363bcb7dd6b50cc62d408a542314eb6bb",
    "idt_lab/t3_live_launcher.py":
        "fb5dc5b994fa0f34aa4abfe359a0d010348b670bc81186a485e97148370ec2d4",
    "idt_lab/t4_reporting.py":
        "f0a13b4545e78b26a1678e89f0d26d331d53306b8dd4649cfd0b67c4b9e149fd",
    "idt_lab/worker_protocol.py":
        "b2b6bd0c58b972a52e689ff7d8415d13c3efd751229cf08822124454a6e65f23",
    "input_adapter_v0_4.py":
        "578ce5afd418a95d79d391e1f85c0ac88c653122438a3bce6212325310736277",
    "r2_reference_v3.py":
        "76db9ce807f17f3954913db44d1e0a357395b285f900a58d4d4f7f042eb59c26",
    "zero_chi2_v0_4.py":
        "6629c85166f699c832975414c4f2ac8374c23b7297b1af835f459ce47a4570ab",
}


def stop(message):
    print("STOP: " + message, file=sys.stderr)
    raise SystemExit(2)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_new(path, data):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--wheel", required=True, help="the wheel you installed")
    arguments = parser.parse_args()

    if not sys.dont_write_bytecode:
        stop("start Python with -B (see the usage text in this file)")
    if sys.platform != "darwin" or platform.machine() != "x86_64":
        stop("Laboratory 1.0 runs only on macOS with an Intel (x86_64) Python; "
             "this is %s %s" % (sys.platform, platform.machine()))
    if sys.version_info < (3, 12):
        stop("Python 3.12 or newer is required")
    if sys.prefix == sys.base_prefix:
        stop("use the Python of a virtual environment")
    prefix = Path(sys.prefix)
    if prefix.resolve(strict=True) != prefix:
        stop("the environment path contains a symbolic link (/tmp and /var are "
             "links on macOS); create the environment under your home folder")

    # Workers are started with the resolved interpreter, so a link to a Python
    # outside the environment would lose the installed packages.
    executable = Path(sys.executable)
    if executable.resolve(strict=True) != executable or prefix not in executable.parents:
        stop("the environment's python is a link; create the environment with: "
             "python3.12 -m venv --copies NEW_FOLDER, and start its bin/python")

    wheel = Path(arguments.wheel)
    if not wheel.is_file() or wheel.suffix != ".whl":
        stop("wheel not found: %s" % wheel)

    try:
        distribution = metadata.distribution("idt-lab")
    except metadata.PackageNotFoundError:
        stop("idt-lab is not installed in this environment")
    site = Path(distribution.locate_file("")).resolve(strict=True)
    if prefix not in site.parents:
        stop("idt-lab is installed outside this environment")

    # The commit is named in the profile only if every source file matches it.
    for name, expected in CODE.items():
        path = site / name
        if path.is_symlink() or not path.is_file():
            stop("missing or unsafe source file: %s" % name)
        if sha256_file(path) != expected:
            stop("source file differs from commit %s: %s" % (SOURCE_COMMIT[:7], name))
    package = site / "idt_lab"
    present = {
        str(path.relative_to(site))
        for path in package.rglob("*")
        if path.is_file() and path.suffix not in (".pyc", ".pyo")
    }
    extra = sorted(present - set(CODE))
    if extra:
        stop("unexpected file in the package: %s" % extra[0])
    cached = [p for p in package.rglob("*") if p.suffix in (".pyc", ".pyo")]
    top = site / "__pycache__"
    if top.is_dir():
        cores = ("hp_v0_4.", "input_adapter_v0_4.", "zero_chi2_v0_4.", "r2_reference_v3.")
        cached += [p for p in top.iterdir() if p.name.startswith(cores)]
    if cached:
        stop("Python cache files are present and Laboratory 1.0 refuses them. "
             "Create a new environment and install with: pip install --no-compile")

    sys.path.insert(0, str(site))
    from idt_lab import t3_integration as laboratory
    from idt_lab.canonical import canonical_json_bytes, parse_json_bytes

    packages = sorted(
        "%s==%s" % (item.metadata["Name"], item.version)
        for item in metadata.distributions()
    )
    interpreter = Path(sys.executable).resolve(strict=True)
    manifest = "\n".join(
        ["idt-lab environment manifest (made by make_runtime_profile.py)",
         "source_commit=" + SOURCE_COMMIT,
         "python=" + platform.python_version(),
         "macos=" + platform.mac_ver()[0],
         "wheel=" + wheel.name,
         "[packages]"] + packages
        + ["[laboratory files]"]
        + ["%s  %s" % (digest, name) for name, digest in sorted(CODE.items())]
    ) + "\n"
    manifest_bytes = manifest.encode("utf-8")

    profile = {
        "schema": "idt-lab-ordinary-runtime-profile-1",
        "format_version": 1,
        "platform_runtime_profile": "macOS Intel x86_64",
        "source_git_head": SOURCE_COMMIT,
        "installed_wheel_sha256": sha256_file(wheel),
        "dependency_lock_sha256": hashlib.sha256(
            ("\n".join(packages) + "\n").encode("utf-8")).hexdigest(),
        "runtime_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "interpreter_sha256": sha256_file(interpreter),
        "hp_worker_sha256": CODE["idt_lab/_ordinary_hp_worker.py"],
        "r2_worker_sha256": CODE["idt_lab/_ordinary_r2_worker.py"],
        "hp_core_sha256": laboratory.HP_CORE_AGGREGATE_SHA256,
        "r2_core_sha256": laboratory.R2_SOURCE_SHA256,
        # Fixed in the code: the author's timing evidence, not a measurement here.
        "perf_evidence_sha256": laboratory.ORDINARY_PERF_EVIDENCE_SHA256,
        "default_timeout_seconds": 30,
        "maximum_timeout_seconds": 30,
        "termination_grace_seconds": 0.5,
    }
    data = canonical_json_bytes(parse_json_bytes(json.dumps(profile).encode("ascii")))

    folder = prefix / "share" / "idt-lab"
    folder.mkdir(parents=True, exist_ok=True)
    for part in (prefix / "share", folder):
        if not stat.S_ISDIR(os.lstat(part).st_mode):
            stop("unsafe folder: %s" % part)
    target = folder / "ordinary-runtime-profile.json"
    listing = folder / "environment-manifest.txt"
    if os.path.lexists(target) or os.path.lexists(listing):
        stop("a profile already exists in %s; nothing was changed" % folder)
    write_new(listing, manifest_bytes)
    write_new(target, data)

    # The program's own check has the last word.
    laboratory._validated_ordinary_runtime_profile()
    print("PROFILE_CREATED: %s" % target)
    print("PROFILE_SHA256=%s" % hashlib.sha256(data).hexdigest())
    print("STATUS=SELF_MADE_NOT_QUALIFIED_BY_AUTHOR")


if __name__ == "__main__":
    main()
