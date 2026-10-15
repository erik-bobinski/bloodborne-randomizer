"""Frozen GUI regression seam using production event writes and lawful fixtures."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from tools.bb_enemizer.native_events import write_native_events
from tools.native_subprocess import run_native


def main(arguments, package_root: Path) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--refuse", action="store_true")
    args = parser.parse_args(arguments)
    args.output.mkdir(parents=True, exist_ok=True)
    recipe = json.loads((args.fixture / "recipe.json").read_text())
    if args.refuse:
        recipe["original_sha256"] = "0" * 64
    command = [str(package_root / "tools" / ("BBStandaloneEnemyWriter.exe" if sys.platform == "win32" else "BBStandaloneEnemyWriter"))]
    target = args.output / "output.emevd.dcx"
    write_native_events(command, args.fixture / "original.emevd.dcx", target,
                        args.output / "recipe.json", recipe)
    dump = args.output / "actual.json"
    run_native(command + ["--native-event-dump", str(target), str(dump)])
    actual = next(iter(json.loads(dump.read_text()).values()))
    expected = next(iter(json.loads((args.fixture / "expected.json").read_text()).values()))
    if actual != expected:
        raise ValueError("synthetic persisted event bytes/instructions/parameters differ")
    # The real writer emits its pin report to stdout. This must survive the
    # windowed process boundary, along with refusal diagnostics on stderr.
    run_native(command + ["--boss-encounter-pins", str(target)])
    (args.output / "passed.json").write_text(json.dumps({"passed": True,
        "source_sha256": recipe["original_sha256"], "output_sha256": actual["sha256"],
        "event_ids": [event["id"] for event in actual["events"]]}))
    return 0
