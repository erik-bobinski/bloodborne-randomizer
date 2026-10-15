"""The in-game tracker overlay's launcher side (docs/SPEC-in-game-tracker.md,
sections 4 and 7.3).

The launcher holds no tracker logic: with the Play option on, the generated
plan gives shadPS4 -- and only shadPS4 -- the Vulkan layer in its environment,
and tells the client where to write the view the layer draws. Both resolve to
the same per-session file.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from bb_launcher.client_config import TRACKER_VIEW_NAME, session_paths
from bb_launcher.core import (
    OVERLAY_LAYER_NAME,
    OVERLAY_MANIFEST_NAME,
    ProcessSpec,
    ValidationError,
    child_environment,
    launch_processes,
)
from bb_launcher.plan import generate_process_plan, write_process_plan
from bb_launcher.workflow import load_process_plan, resolve_process_plan


def make_executable(root: Path, name: str, payload: bytes) -> Path:
    path = root / name
    path.write_bytes(payload)
    return path


class OverlayPlanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.shad = make_executable(self.root, "shadPS4.exe", b"shad")
        self.client = make_executable(self.root, "bb-ap-client.exe", b"client")
        self.layer = self.root / "tools" / "bb_tracker_layer"
        self.layer.mkdir(parents=True)
        (self.layer / OVERLAY_MANIFEST_NAME).write_text("{}", encoding="utf-8")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _plan(self, **extra):
        return generate_process_plan(
            shad_executable=self.shad, client_executable=self.client,
            slot="Alice", runtime_build="r1", **extra,
        )

    def test_the_layer_goes_to_shadps4_only_and_the_client_writes_the_view(self) -> None:
        plain = {record["name"]: record for record in self._plan()["processes"]}
        overlay = {record["name"]: record
                   for record in self._plan(overlay_layer_dir=self.layer)["processes"]}
        self.assertNotIn("environment", plain["shadPS4"])
        self.assertEqual(
            {
                "VK_ADD_LAYER_PATH": str(self.layer.resolve()),
                "VK_INSTANCE_LAYERS": OVERLAY_LAYER_NAME,
                "BB_TRACKER_VIEW": "{tracker_view}",
            },
            overlay["shadPS4"]["environment"],
        )
        self.assertNotIn("environment", overlay["AP client"])
        self.assertEqual(
            [*plain["AP client"]["arguments"], "--overlay-view", "{tracker_view}"],
            overlay["AP client"]["arguments"],
        )
        self.assertEqual(plain["shadPS4"]["arguments"], overlay["shadPS4"]["arguments"])

    def test_a_missing_layer_is_refused_before_anything_launches(self) -> None:
        with self.assertRaisesRegex(ValidationError, "not installed"):
            self._plan(overlay_layer_dir=self.root / "nowhere")

    def test_both_ends_resolve_to_the_same_session_file(self) -> None:
        plan = load_process_plan(write_process_plan(
            self.root / "plan.json", self._plan(overlay_layer_dir=self.layer)))
        paths = session_paths(self.root / "state", seed="seed", slot="Alice")
        resolved = {spec.name: spec for spec in resolve_process_plan(
            plan, paths, game_path=self.root).processes}
        view = str(paths.session / TRACKER_VIEW_NAME)
        self.assertEqual(view, resolved["shadPS4"].environment["BB_TRACKER_VIEW"])
        client = list(resolved["AP client"].arguments)
        self.assertEqual(view, client[client.index("--overlay-view") + 1])

    def test_a_vanilla_launch_drops_the_overlay(self) -> None:
        plan = load_process_plan(write_process_plan(
            self.root / "plan.json", self._plan(overlay_layer_dir=self.layer)))
        shad_only = type(plan)(plan.shad_build, plan.runtime_build, plan.processes[:1])
        resolved = resolve_process_plan(shad_only, None, game_path=self.root)
        self.assertIsNone(resolved.processes[0].environment)

    def test_a_plan_may_set_only_the_overlay_variables(self) -> None:
        document = self._plan(overlay_layer_dir=self.layer)
        document["processes"][0]["environment"]["PATH"] = "C:/elsewhere"
        path = self.root / "tampered.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaisesRegex(ValidationError, "does not allow: PATH"):
            load_process_plan(path)


class ChildEnvironmentTests(unittest.TestCase):
    def test_layer_lists_join_what_the_player_already_has(self) -> None:
        base = {"VK_INSTANCE_LAYERS": "VK_LAYER_RENDERDOC_Capture", "OTHER": "kept"}
        merged = child_environment(
            {"VK_INSTANCE_LAYERS": OVERLAY_LAYER_NAME, "BB_TRACKER_VIEW": "view.json"}, base)
        self.assertEqual(
            "VK_LAYER_RENDERDOC_Capture" + os.pathsep + OVERLAY_LAYER_NAME,
            merged["VK_INSTANCE_LAYERS"],
        )
        self.assertEqual("view.json", merged["BB_TRACKER_VIEW"])
        self.assertEqual("kept", merged["OTHER"])
        again = child_environment({"VK_INSTANCE_LAYERS": OVERLAY_LAYER_NAME}, merged)
        self.assertEqual(merged["VK_INSTANCE_LAYERS"], again["VK_INSTANCE_LAYERS"],
                         "the layer is listed once")

    def test_only_the_process_that_asks_gets_an_environment(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            shad = make_executable(root, "shadPS4.exe", b"shad")
            client = make_executable(root, "bb-ap-client.exe", b"client")
            popen = Mock()
            launch_processes(
                [
                    ProcessSpec("shadPS4", shad, environment={"BB_TRACKER_VIEW": "view.json"}),
                    ProcessSpec("AP client", client),
                ],
                popen=popen,
            )
            shad_call, client_call = popen.call_args_list
            self.assertEqual("view.json", shad_call.kwargs["env"]["BB_TRACKER_VIEW"])
            self.assertNotIn("env", client_call.kwargs)


if __name__ == "__main__":
    unittest.main()
