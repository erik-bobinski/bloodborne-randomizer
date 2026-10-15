"""Explicit test selection; private dependencies never become automatic skips."""
from __future__ import annotations

import json
from pathlib import Path
import unittest


def private_inputs(test):
    """Mark a TestCase or test method as requiring verified private inputs."""
    test.requires_private_inputs = True
    return test


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def select(suite, tier):
    if tier not in ("all", "public", "private"):
        raise ValueError(f"Unknown test tier: {tier}")
    selected, excluded = [], []
    for test in flatten(suite):
        method = getattr(test, test._testMethodName, None)
        private = (getattr(test, "requires_private_inputs", False)
                   or getattr(method, "requires_private_inputs", False))
        if tier == "all" or private == (tier == "private"):
            selected.append(test)
        else:
            excluded.append(test.id())
    if not selected:
        raise ValueError(f"No tests selected for {tier} tier")
    return unittest.TestSuite(selected), excluded


def preflight(repository: Path, tier: str):
    manifest = repository / "research/private-inputs-manifest.json"
    if tier == "private":
        from tools.restore_private_inputs import restore
        # Identical source/destination verifies every existing file; no file
        # can be restored from itself if absent. Nothing is downloaded.
        restore(repository, repository, manifest)
    elif tier == "public":
        data = json.loads(manifest.read_text(encoding="utf-8"))
        present = [row["path"] for row in data["files"]
                   if (repository / row["path"]).exists()]
        if present:
            raise ValueError("Public tests require a clean source export without private inputs: "
                             + ", ".join(present))


def select_environment(suite, environment, manifest=None):
    """Partition public tests using reviewed dependency IDs, never runtime skips."""
    if environment not in ("all", "shared", "ap"):
        raise ValueError(f"Unknown test environment: {environment}")
    if environment == "all":
        return suite, []
    manifest = manifest or Path(__file__).with_name("ap_test_selection.txt")
    rows = [line.split("#", 1)[0].strip() for line in manifest.read_text(encoding="utf-8").splitlines()]
    rows = [row for row in rows if row]
    if not rows or len(rows) != len(set(rows)):
        raise ValueError("AP selection manifest is empty or contains duplicate IDs")
    tests = list(flatten(suite))
    ids = [test.id() for test in tests]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate collected test IDs")
    stale = set(rows) - set(ids)
    if stale:
        raise ValueError("AP selection IDs did not name collected public tests: " + ", ".join(sorted(stale)))
    ap = set(rows)
    selected = [test for test in tests if (test.id() in ap) == (environment == "ap")]
    excluded = [test.id() for test in tests if (test.id() in ap) != (environment == "ap")]
    if not selected:
        raise ValueError(f"No tests selected for {environment} environment")
    return unittest.TestSuite(selected), excluded
