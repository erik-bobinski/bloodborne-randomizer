from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from bb_launcher.cli import main as cli_main
from bb_launcher.core import (
    SERIAL,
    STALE_BARE_SERIAL_REMEDY,
    ValidationError,
    sha256_file,
    stale_bare_serial_process,
)
from bb_launcher.plan import (
    DEFAULT_SERVER,
    DEFAULT_SHAD_BUILD,
    generate_process_plan,
    write_process_plan,
)
from bb_launcher.client_config import session_paths, substitute_plan_arguments
from bb_launcher.workflow import (
    PROCESS_PLAN_FORMAT,
    load_process_plan,
    resolve_process_plan,
)


def make_executable(root: Path, name: str, payload: bytes) -> Path:
    path = root / name
    path.write_bytes(payload)
    return path


def make_request(root: Path, *, player_name: str = "Alice", runtime_build: str = "r1") -> Path:
    path = root / "request.json"
    path.write_text(
        json.dumps(
            {
                "format": "bb-seed-request-v1",
                "player": 1,
                "player_name": player_name,
                "runtime_build": runtime_build,
                "world_version": "0.1.0",
                "enemizer_seed": "seed-1",
                "suppression": {"plan_sha256": "0" * 64},
            }
        ),
        encoding="utf-8",
    )
    return path


class PlanGenerationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.shad = make_executable(self.root, "shadPS4.exe", b"shad")
        self.client = make_executable(self.root, "bb-ap-client.exe", b"client")
        self.ce = make_executable(self.root, "cheatengine.exe", b"ce")

    def test_generated_plan_is_pinned_portable_and_loadable(self) -> None:
        document = generate_process_plan(
            shad_executable=self.shad,
            client_executable=self.client,
            slot="Alice",
            runtime_build="r1",
        )
        self.assertEqual(document["format"], PROCESS_PLAN_FORMAT)
        self.assertEqual(document["shad_build"], DEFAULT_SHAD_BUILD)
        names = [record["name"] for record in document["processes"]]
        self.assertEqual(names, ["shadPS4", "AP client"])
        by_name = {record["name"]: record for record in document["processes"]}
        self.assertEqual(by_name["shadPS4"]["sha256"], sha256_file(self.shad))
        self.assertEqual(by_name["AP client"]["sha256"], sha256_file(self.client))
        self.assertEqual(by_name["shadPS4"]["arguments"], ["{game_path}"])
        client_args = by_name["AP client"]["arguments"]
        self.assertEqual(client_args[0], DEFAULT_SERVER)
        self.assertEqual(client_args[1], "Alice")
        self.assertIn("{runtime_config}", client_args)
        self.assertIn("{ledger}", client_args)
        self.assertNotIn("--assume-correct-save", client_args)
        self.assertEqual(
            client_args[2:],
            [
                "{runtime_config}",
                "{ledger}",
                "--log-file",
                "{client_log}",
            ],
        )
        loaded = load_process_plan(write_process_plan(self.root / "plan.json", document))
        self.assertEqual([spec.name for spec in loaded.processes], names)

    def test_the_client_is_told_where_to_write_its_own_log(self) -> None:
        # bb-archipelago#181: the client tees its output to the console AND to
        # client.log itself (clients#425), so the plan has to name the file.
        # The plan stays portable: the path is the {client_log} placeholder,
        # resolved at launch to this session's own directory.
        document = generate_process_plan(
            shad_executable=self.shad,
            client_executable=self.client,
            slot="Alice",
            runtime_build="r1",
        )
        by_name = {record["name"]: record for record in document["processes"]}
        client_args = by_name["AP client"]["arguments"]
        self.assertIn("--log-file", client_args)
        self.assertEqual(
            client_args[client_args.index("--log-file") + 1],
            "{client_log}",
            "the flag must carry the placeholder, not a machine-specific path",
        )
        # No per-machine path leaked into the document.
        self.assertNotIn("client.log", json.dumps(document))
        # shadPS4 is not given the flag: it has no tee of its own and keeps the
        # launcher's capture.
        self.assertNotIn("--log-file", by_name["shadPS4"]["arguments"])

    def test_dock_tracker_adds_one_client_flag_and_nothing_else(self) -> None:
        # docs/SPEC-in-game-tracker.md section 8: the launcher passes the
        # Play checkbox to the client as a flag and holds no tracker logic.
        plain = generate_process_plan(
            shad_executable=self.shad, client_executable=self.client,
            slot="Alice", runtime_build="r1",
        )
        docked = generate_process_plan(
            shad_executable=self.shad, client_executable=self.client,
            slot="Alice", runtime_build="r1", dock_tracker=True,
        )
        by_name = {record["name"]: record for record in docked["processes"]}
        plain_by_name = {record["name"]: record for record in plain["processes"]}
        self.assertNotIn("--dock-tracker", plain_by_name["AP client"]["arguments"])
        self.assertEqual(
            [*plain_by_name["AP client"]["arguments"], "--dock-tracker"],
            by_name["AP client"]["arguments"],
        )
        self.assertEqual(plain_by_name["shadPS4"], by_name["shadPS4"])

    def test_the_client_log_placeholder_resolves_to_this_sessions_file(self) -> None:
        paths = session_paths(self.root / "state", seed="seed-1", slot="Alice")
        resolved = substitute_plan_arguments(
            ("--log-file", "{client_log}"), paths, game_path=self.root
        )
        self.assertEqual(resolved, ("--log-file", str(paths.client_log)))
        self.assertEqual(paths.client_log.name, "client.log")
        self.assertEqual(paths.client_log.parent, paths.session)

    def test_resolve_leaves_the_client_to_write_its_own_log_but_not_shadps4(
        self,
    ) -> None:
        # bb-archipelago#181: both children still NAME a session log -- that is
        # what the early-exit dialog reads -- but only shadPS4 has it written by
        # the launcher.  The client is marked self_logging, so launch_processes
        # neither pipes nor pumps it and its console stays real.
        plan = load_process_plan(
            write_process_plan(
                self.root / "plan.json",
                generate_process_plan(
                    shad_executable=self.shad,
                    client_executable=self.client,
                    slot="Alice",
                    runtime_build="r1",
                ),
            )
        )
        paths = session_paths(self.root / "state", seed="seed-1", slot="Alice")
        resolved = resolve_process_plan(plan, paths, game_path=self.root / "game")
        by_name = {spec.name: spec for spec in resolved.processes}
        client = by_name["AP client"]
        shad = by_name["shadPS4"]
        self.assertTrue(client.self_logging)
        self.assertFalse(shad.self_logging)
        self.assertEqual(client.log_path, paths.client_log)
        self.assertEqual(shad.log_path, paths.shad_process_log)
        self.assertNotEqual(client.log_path, shad.log_path)
        # And the client was actually told where to write it.
        self.assertIn("--log-file", client.arguments)
        self.assertIn(str(paths.client_log), client.arguments)

    def test_a_plan_pinned_before_the_flag_keeps_the_launchers_own_tee(self) -> None:
        # No staleness gate is needed here, and this is why: an entry that was
        # never told --log-file is not self-logging, so the launcher keeps
        # capturing it (bb-archipelago#179) and client.log stays populated.
        # (The other direction cannot happen at all: the plan pins the client by
        # SHA-256, so an old exe can never be paired with a new plan.)
        document = generate_process_plan(
            shad_executable=self.shad,
            client_executable=self.client,
            slot="Alice",
            runtime_build="r1",
        )
        for record in document["processes"]:
            arguments = record["arguments"]
            if "--log-file" in arguments:
                index = arguments.index("--log-file")
                del arguments[index : index + 2]
        stale = load_process_plan(
            write_process_plan(self.root / "stale.json", document)
        )
        paths = session_paths(self.root / "state", seed="seed-1", slot="Alice")
        resolved = resolve_process_plan(stale, paths, game_path=self.root / "game")
        client = {spec.name: spec for spec in resolved.processes}["AP client"]
        self.assertNotIn("--log-file", client.arguments)
        self.assertFalse(
            client.self_logging,
            "an entry that was never told to log itself must keep the launcher's tee",
        )
        self.assertEqual(client.log_path, paths.client_log)

    def test_a_vanilla_launch_cannot_satisfy_the_client_log_placeholder(self) -> None:
        # With no AP session there is no session directory to name, so the
        # placeholder fails closed rather than reaching the client as a literal.
        with self.assertRaises(ValidationError):
            substitute_plan_arguments(
                ("--log-file", "{client_log}"), None, game_path=self.root
            )

    def test_shadps4_is_launched_by_path_not_by_bare_game_id(self) -> None:
        # bb-archipelago#177, the motivating case: oz's launcher game-folder
        # field was set correctly and shadPS4 still exited with
        # "Game ID or file path not found: CUSA03173", because the bare ID is
        # resolved only against the emulator's own install_dirs config -- empty
        # on any copy that has never been opened and configured. shadPS4 0.18
        # takes "Game path or ID" positionally and skips that lookup entirely
        # when the argument is an existing path (src/main.cpp), so a generated
        # plan hands it the game directory through the {game_path} placeholder
        # and no in-emulator setup is needed.
        document = generate_process_plan(
            shad_executable=self.shad,
            client_executable=self.client,
            slot="Alice",
            runtime_build="r1",
        )
        shad_entry = document["processes"][0]
        self.assertEqual(shad_entry["name"], "shadPS4")
        self.assertEqual(shad_entry["arguments"], ["{game_path}"])
        self.assertNotIn(SERIAL, shad_entry["arguments"])
        # The absolute path is NOT baked into the file: the plan stays portable
        # between machines and resolves against the launcher's own settings.
        self.assertNotIn(SERIAL, json.dumps(shad_entry))
        # ... and at launch it resolves to the installation's game directory,
        # which is the folder whose CUSA03173-patch / CUSA03173-mods siblings
        # shadPS4 overlays on top of /app0.
        plan = load_process_plan(write_process_plan(self.root / "bypath.json", document))
        game = self.root / "game" / SERIAL
        resolved = substitute_plan_arguments(
            plan.processes[0].arguments, None, game_path=game
        )
        self.assertEqual(resolved, (str(game),))

    def test_a_pre_177_plan_refuses_to_launch_instead_of_failing_in_the_emulator(self) -> None:
        # A plan generated before #177 is on disk for every current playtester,
        # and write_process_plan never overwrites one without force. Rather
        # than silently rewriting a document the player may have hand-edited,
        # every launch path refuses it with the regenerate remedy -- the same
        # thing the Doctor reports up front.
        document = generate_process_plan(
            shad_executable=self.shad,
            client_executable=self.client,
            slot="Alice",
            runtime_build="r1",
        )
        document["processes"][0]["arguments"] = [SERIAL]
        stale = self.root / "stale.json"
        stale.write_text(json.dumps(document), encoding="utf-8")
        plan = load_process_plan(stale)
        self.assertEqual(plan.processes[0].arguments, (SERIAL,))
        with self.assertRaisesRegex(ValidationError, "bare game ID"):
            resolve_process_plan(plan, None, game_path=self.root / "game" / SERIAL)
        # The refusal is the plan's shape, not a missing substitution: it fires
        # before any placeholder work.
        self.assertIsNotNone(stale_bare_serial_process(plan.processes))
        self.assertIn("regenerate the launch plan", STALE_BARE_SERIAL_REMEDY)
        # Narrow by construction: a host who wrote a real path is left alone.
        current = load_process_plan(
            write_process_plan(self.root / "current.json", generate_process_plan(
                shad_executable=self.shad,
                client_executable=self.client,
                slot="Alice",
                runtime_build="r1",
            ))
        )
        self.assertIsNone(stale_bare_serial_process(current.processes))

    def test_generation_refuses_bad_components(self) -> None:
        missing = self.root / "absent.exe"
        with self.assertRaises(ValidationError):
            generate_process_plan(
                shad_executable=missing,
                client_executable=self.client,
                slot="Alice",
                runtime_build="r1",
            )
        with self.assertRaises(ValidationError):
            generate_process_plan(
                shad_executable=self.shad,
                client_executable=self.client,
                server="bad server",
                slot="Alice",
                runtime_build="r1",
            )
        with self.assertRaises(ValidationError):
            generate_process_plan(
                shad_executable=self.shad,
                client_executable=self.client,
                slot=" ",
                runtime_build="r1",
            )

    def test_a_generated_plan_can_never_pin_a_cheat_engine_bridge(self) -> None:
        # bb-archipelago#153: native delivery is the client's default, and the
        # CE bridge can mark a backlog of items delivered when none arrived
        # (#163). A packaged player must not be put on that lane by default --
        # so the generated shape has two children and generation has no CE
        # knob left to pass, from the CLI or from the UI.
        document = generate_process_plan(
            shad_executable=self.shad,
            client_executable=self.client,
            slot="Alice",
            runtime_build="r1",
        )
        self.assertEqual(
            [record["name"] for record in document["processes"]], ["shadPS4", "AP client"]
        )
        blob = json.dumps(document)
        self.assertNotIn("cheatengine", blob.lower())
        self.assertNotIn(".CT", blob)
        with self.assertRaises(TypeError):
            generate_process_plan(
                shad_executable=self.shad,
                client_executable=self.client,
                ce_executable=self.ce,
                slot="Alice",
                runtime_build="r1",
            )
        # The CLI knob is gone too: argparse refuses it rather than silently
        # generating a plan without the lane the caller asked for.
        output = self.root / "cli-ce.json"
        with self.assertRaises(SystemExit):
            cli_main(
                [
                    "plan",
                    "--output", str(output),
                    "--shad", str(self.shad),
                    "--client", str(self.client),
                    "--slot", "Alice",
                    "--runtime-build", "r1",
                    "--ce", str(self.ce),
                ]
            )
        self.assertFalse(output.exists())
        ui_source = (
            Path(__file__).resolve().parents[1] / "bb_launcher" / "ui.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("ce_executable", ui_source)

    def test_write_never_clobbers_without_force(self) -> None:
        document = generate_process_plan(
            shad_executable=self.shad,
            client_executable=self.client,
            slot="Alice",
            runtime_build="r1",
        )
        output = write_process_plan(self.root / "plan.json", document)
        first = output.read_bytes()
        with self.assertRaises(ValidationError):
            write_process_plan(output, document)
        self.assertEqual(output.read_bytes(), first)
        rewritten = write_process_plan(output, document, force=True)
        self.assertEqual(rewritten, output)
        loaded = load_process_plan(output)
        self.assertEqual(loaded.runtime_build, "r1")

    def test_cli_plan_derives_identity_from_ap_request(self) -> None:
        request = make_request(self.root, player_name="Bob", runtime_build="r9")
        output = self.root / "plan.json"
        code = cli_main(
            [
                "plan",
                "--output", str(output),
                "--shad", str(self.shad),
                "--client", str(self.client),
                "--ap-request", str(request),
            ]
        )
        self.assertEqual(code, 0)
        document = json.loads(output.read_text(encoding="utf-8-sig"))
        self.assertEqual(document["runtime_build"], "r9")
        client_args = document["processes"][-1]["arguments"]
        self.assertEqual(client_args[1], "Bob")
        conflicting = self.root / "conflict.json"
        code = cli_main(
            [
                "plan",
                "--output", str(conflicting),
                "--shad", str(self.shad),
                "--client", str(self.client),
                "--ap-request", str(request),
                "--slot", "Carol",
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse(conflicting.exists())


if __name__ == "__main__":
    unittest.main()
