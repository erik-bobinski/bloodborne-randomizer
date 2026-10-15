"""`BloodborneRandomizer.exe track` (docs/SPEC-in-game-tracker.md, section 6).

The command finds a seed's plan and starts the packaged bb-tracker with the
right paths. It never writes beside the plan: plans live inside verified
builds and exported packages.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools.bb_standalone_app.settings import AppDirs
from tools.bb_standalone_app.track import (
    PLAN_NAME,
    TrackError,
    find_plan,
    main,
    tracker_arguments,
)

ROOT = Path(__file__).resolve().parents[1]
ENTRY_SPEC = importlib.util.spec_from_file_location(
    "standalone_entry_for_track", ROOT / "packaging/standalone_entry.py")
standalone_entry = importlib.util.module_from_spec(ENTRY_SPEC)
ENTRY_SPEC.loader.exec_module(standalone_entry)


class TrackTests(unittest.TestCase):
    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self.root = Path(self._directory.name)
        self.dirs = AppDirs(self.root / "data")
        self.package = self.root / "package"
        (self.package / "tools").mkdir(parents=True)
        (self.package / "tools" / "bb-tracker.exe").write_bytes(b"tracker")
        self.shad_log = self.root / "shad_log.txt"

    def tearDown(self):
        self._directory.cleanup()

    def _build(self, name: str, *, tracker_logic: bool = True, mtime: int = 0) -> Path:
        build = self.dirs.overlays / name
        build.mkdir(parents=True)
        document = {"format": "bb-standalone-item-plan-v1", "seed": name}
        if tracker_logic:
            document["tracker_logic"] = {"format": "bb-tracker-logic-v1"}
        plan = build / PLAN_NAME
        plan.write_text(json.dumps(document), encoding="utf-8")
        if mtime:
            os.utime(plan, (mtime, mtime))
        return plan

    def test_the_newest_build_is_tracked_by_default(self):
        self._build("old", mtime=1_000_000)
        newest = self._build("new", mtime=2_000_000)
        self.assertEqual(newest.resolve(), find_plan(None, self.dirs))

    def test_a_build_or_package_folder_or_plan_file_names_its_plan(self):
        plan = self._build("chosen")
        self.assertEqual(plan.resolve(), find_plan(plan.parent, self.dirs))
        self.assertEqual(plan.resolve(), find_plan(plan, self.dirs))
        with self.assertRaisesRegex(TrackError, PLAN_NAME):
            find_plan(self.root / "nowhere", self.dirs)

    def test_no_seed_yet_is_a_plain_refusal(self):
        with self.assertRaisesRegex(TrackError, "Randomize first"):
            find_plan(None, self.dirs)

    def test_arguments_keep_hints_out_of_the_plans_folder(self):
        plan = self._build("args")
        arguments = tracker_arguments(plan, self.package, self.dirs,
                                      shad_log=self.shad_log, dock=True)
        self.assertEqual(str(self.package / "tools" / "bb-tracker.exe"), arguments[0])
        value = {flag: arguments[index + 1] for index, flag in enumerate(arguments[:-1])
                 if flag.startswith("--") and not arguments[index + 1].startswith("--")}
        self.assertEqual(str(plan), value["--plan"])
        self.assertEqual(str(self.shad_log), value["--shad-log"])
        hints = Path(value["--hints"])
        self.assertEqual(self.dirs.root / "tracker", hints.parent)
        self.assertNotEqual(plan.parent, hints.parent)
        self.assertIn("--dock-tracker", arguments)
        undocked = tracker_arguments(plan, self.package, self.dirs,
                                     shad_log=self.shad_log, dock=False)
        self.assertNotIn("--dock-tracker", undocked)

    def test_old_plans_and_missing_trackers_are_refused(self):
        old = self._build("old", tracker_logic=False)
        with self.assertRaisesRegex(TrackError, "before the tracker existed"):
            tracker_arguments(old, self.package, self.dirs, shad_log=self.shad_log, dock=False)
        (self.package / "tools" / "bb-tracker.exe").unlink()
        new = self._build("new")
        with self.assertRaisesRegex(TrackError, "does not include the tracker"):
            tracker_arguments(new, self.package, self.dirs, shad_log=self.shad_log, dock=False)

    def test_main_starts_the_tracker_detached_and_writes_nothing_beside_the_plan(self):
        plan = self._build("run")
        started = []
        before = sorted(path.name for path in plan.parent.iterdir())
        with redirect_stdout(io.StringIO()):
            result = main(["--shad-log", str(self.shad_log)], package_root=self.package,
                          dirs=self.dirs, popen=lambda arguments, **_: started.append(arguments))
        self.assertEqual(0, result)
        self.assertEqual(1, len(started))
        self.assertEqual(str(plan.resolve()), started[0][started[0].index("--plan") + 1])
        self.assertEqual(before, sorted(path.name for path in plan.parent.iterdir()))

    def test_a_refusal_returns_two_without_starting_anything(self):
        started = []
        output = io.StringIO()
        with redirect_stdout(output):
            result = main([], package_root=self.package, dirs=self.dirs,
                          popen=lambda arguments, **_: started.append(arguments))
        self.assertEqual(2, result)
        self.assertFalse(started, "a refusal starts nothing")
        self.assertIn("Cannot start the tracker", output.getvalue())

    def test_the_entry_point_routes_track(self):
        plan = self._build("routed")
        with patch("tools.bb_standalone_app.track.default_app_dirs", return_value=self.dirs),                 patch("tools.bb_standalone_app.track.subprocess.Popen") as popen,                 redirect_stdout(io.StringIO()):
            result = standalone_entry.main(
                ["track", "--shad-log", str(self.shad_log)], package_root=self.package)
        self.assertEqual(0, result)
        arguments = popen.call_args.args[0]
        self.assertEqual(str(plan.resolve()), arguments[arguments.index("--plan") + 1])


if __name__ == "__main__":
    unittest.main()
