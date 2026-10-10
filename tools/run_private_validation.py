"""Run the private regression ledger without putting game-derived failures on stdout.

Use an owner-controlled machine and an evidence directory outside every Git
checkout. The detailed log and input paths are private; only summary.json is
intended for review outside that machine. This is not a release attestation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid


COUNTS = ("collected", "skipped", "failures", "errors", "gate_problem_count",
          "unaccounted_skip_count")


def public_summary(raw: object, returncode: int) -> dict:
    """Copy a fixed numeric schema, never arbitrary failure text or input paths."""
    valid = (isinstance(raw, dict) and raw.get("format") == "bb-test-summary-v1"
             and raw.get("phase") == "completed"
             and raw.get("tier") == "private"
             and all(type(raw.get(key)) is int and raw[key] >= 0 for key in COUNTS)
             and raw["collected"] > 0)
    result = {"format": "bb-private-validation-v1", "passed": False}
    if valid:
        result.update({key: raw[key] for key in COUNTS})
        result["passed"] = (returncode == 0 and raw.get("passed") is True
                            and all(raw[key] == 0 for key in
                                    ("failures", "errors", "gate_problem_count",
                                     "unaccounted_skip_count")))
    return result


def private_directory(root: Path, repository: Path) -> Path:
    root, repository = root.resolve(), repository.resolve()
    if root == repository or repository in root.parents:
        raise ValueError("Private evidence must be outside the source checkout")
    existing = root
    while not existing.exists():
        existing = existing.parent
    check = subprocess.run(["git", "-C", str(existing), "rev-parse", "--git-dir"],
                           capture_output=True)
    if check.returncode == 0:
        raise ValueError("Private evidence must not be inside a Git repository")
    root.mkdir(parents=True, exist_ok=True)
    destination = root / uuid.uuid4().hex
    destination.mkdir(mode=0o700)
    return destination


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(repository: Path, evidence_root: Path, writer_inputs: Path) -> bool:
    destination = private_directory(evidence_root, repository)
    report = destination / "summary.json"
    report.write_text(json.dumps({"format": "bb-private-validation-v1", "passed": False})
                      + "\n", encoding="utf-8")
    # The fixture preflight and native writer tests run in the child. Validate
    # the external files here as well and check that no original was modified.
    inputs = json.loads(writer_inputs.read_text(encoding="utf-8"))
    paths = {key: Path(inputs[key]).resolve(strict=True)
             for key in ("writer", "gameparam", "paramdef")}
    before = {key: file_hash(path) for key, path in paths.items()}
    environment = dict(os.environ, BB_STANDALONE_WRITER_INPUTS=str(writer_inputs.resolve()))
    command = [sys.executable, str(repository / "tools/run_tests.py"), "--tier", "private",
               "--expect-file", str(repository / "tests/expected_counts_private.tsv"),
               "--summary-json", str(destination / "raw-summary.json"), "-v"]
    with (destination / "private-tests.log").open("w", encoding="utf-8") as log:
        result = subprocess.run(command, cwd=repository, env=environment,
                                stdout=log, stderr=subprocess.STDOUT)
    after = {key: file_hash(path) for key, path in paths.items()}
    (destination / "private-input-receipt.json").write_text(json.dumps({
        "paths": {key: str(path) for key, path in paths.items()},
        "before": before, "after": after}, indent=2) + "\n", encoding="utf-8")
    try:
        raw = json.loads((destination / "raw-summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    summary = public_summary(raw, result.returncode)
    summary["originals_unchanged"] = before == after
    summary["passed"] = summary["passed"] and before == after
    report.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, sort_keys=True))
    return summary["passed"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--writer-inputs", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return 0 if run(Path(__file__).resolve().parents[1], args.evidence_root,
                        args.writer_inputs) else 1
    except (OSError, ValueError, KeyError, TypeError):
        # Do not echo paths, manifest values or child output into public CI logs.
        print("Private validation could not complete; inspect the local inputs and evidence directory.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
