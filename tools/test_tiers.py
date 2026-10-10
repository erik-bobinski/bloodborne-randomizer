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
