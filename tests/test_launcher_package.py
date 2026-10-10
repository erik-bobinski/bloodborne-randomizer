from __future__ import annotations

import json
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bb_launcher.resources import application_root, resource_root
from bb_launcher.workflow import EnemizerToolchain, ValidationError
from tests.player_inputs_fixture import write_player_inputs


def load_version_metadata_module():
    path = Path(__file__).resolve().parents[1] / "packaging" / "version_metadata.py"
    spec = importlib.util.spec_from_file_location("bb_version_metadata", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class LauncherPackageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repo = Path(__file__).resolve().parents[1]
        self.app = self.root / "app"
        tools = self.app / "tools"
        tools.mkdir(parents=True)
        for name in ("BBEnemizerWriter.exe", "MSBBMiner.exe"):
            (tools / name).write_bytes(b"fake executable")
        planner = tools / "BBEnemizerPlanner"
        planner.mkdir()
        (planner / "BBEnemizerPlanner.exe").write_bytes(b"fake executable")
        self.maps = self.root / "MapStudio"
        self.maps.mkdir()
        (self.maps / "m24_01_00_00.msb.dcx").write_bytes(b"compressed map")
        self.gameparam = self.root / 'gameparam.parambnd.dcx'
        self.paramdef = self.root / 'paramdef.paramdefbnd.dcx'
        self.gameparam.write_bytes(b'parameters')
        self.paramdef.write_bytes(b'definitions')

    def tearDown(self):
        self.temporary.cleanup()

    def test_checkout_resource_roots_are_the_repository(self):
        self.assertEqual(resource_root(), self.repo)
        self.assertEqual(application_root(), self.repo)

    def test_bundled_toolchain_mines_plans_and_writes_without_python_or_dotnet(self):
        commands: list[list[str]] = []

        def runner(command, _cwd, _progress):
            command = [str(item) for item in command]
            commands.append(command)
            executable = Path(command[0]).name
            if command[1] == '--player-inputs':
                write_player_inputs(command[5], command[2], command[3], command[4])
            elif executable == "BBEnemizerPlanner.exe":
                output = Path(command[command.index("--output") + 1])
                output.write_text(
                    json.dumps(
                        {
                            "format": "bb-enemizer-plan-v2",
                            "seed": "package-seed",
                            "dry_run": True,
                            "swaps": [{"logical_key": "one"}],
                        }
                    ),
                    encoding="utf-8",
                )
            elif executable == "BBEnemizerWriter.exe":
                output = Path(command[3])
                output.mkdir()
                (output / "m24_01_00_00.msb.dcx").write_bytes(b"randomized")

        toolchain = EnemizerToolchain(self.repo, app_root=self.app, runner=runner)
        self.assertTrue(toolchain.is_bundled)
        result = toolchain.build(
            seed="package-seed",
            inventory=None,
            map_studio_source=self.maps,
            gameparam=self.gameparam, paramdef=self.paramdef,
            soulsformats_next=None,
            output_root=self.root / "output",
            allow_tier_mixing=False,
            preserve_locomotion=False,
            progress=lambda _message: None,
        )
        self.assertEqual(
            [Path(command[0]).name for command in commands],
            ["BBEnemizerWriter.exe", "BBEnemizerPlanner.exe", "BBEnemizerWriter.exe"],
        )
        self.assertEqual(commands[0][1], "--player-inputs")
        self.assertNotIn('--bundle', commands[1])
        self.assertEqual(result.map_studio.name, "MapStudio")
        self.assertNotIn("dotnet", " ".join(" ".join(command) for command in commands).lower())
        self.assertNotIn("tools.bb_enemizer.cli", " ".join(" ".join(command) for command in commands))

    def test_bundled_event_writer_writes_both_overlays_without_dotnet(self):
        commands: list[list[str]] = []

        def runner(command, _cwd, _progress):
            command = [str(item) for item in command]
            commands.append(command)
            Path(command[command.index("--output") + 1]).write_bytes(b"overlay")
            Path(command[command.index("--manifest") + 1]).write_text("{}", encoding="utf-8")

        (self.app / "tools" / "BBEventWriter.exe").write_bytes(b"fake executable")
        toolchain = EnemizerToolchain(self.repo, app_root=self.app, runner=runner)
        source = self.root / "m24_00_00_00.emevd.dcx"
        source.write_bytes(b"licensed")
        rows = self.root / "rows.json"
        rows.write_text("{}", encoding="utf-8")
        toolchain.write_cathedral_event(
            source=source, output=self.root / "m24.out", manifest=self.root / "m24.json",
            soulsformats_next=None, progress=lambda _message: None,
        )
        toolchain.write_common_event(
            request_path=rows, source=source, output=self.root / "common.out",
            manifest=self.root / "common.json", soulsformats_next=None,
            progress=lambda _message: None,
        )
        self.assertEqual(
            [(Path(command[0]).name, command[1]) for command in commands],
            [("BBEventWriter.exe", "cathedral"), ("BBEventWriter.exe", "common")],
        )
        self.assertIn("--request", commands[1])
        self.assertNotIn("dotnet", " ".join(" ".join(command) for command in commands).lower())

    def test_unbundled_event_writer_needs_soulsformats(self):
        toolchain = EnemizerToolchain(self.repo, app_root=self.app)
        with self.assertRaisesRegex(ValidationError, "SoulsFormatsNEXT is required"):
            toolchain.write_cathedral_event(
                source=self.root / "m24.dcx", output=self.root / "out", manifest=self.root / "m.json",
                soulsformats_next=None, progress=lambda _message: None,
            )

    def test_every_world_resource_file_is_bundled_by_the_launcher_build(self):
        """The apworld opens its tables through importlib.resources; each one
        must exist and the build must bundle the directory, not a hand list."""
        import re
        package = self.repo / "worlds" / "bloodborne"
        referenced = set()
        for source in package.glob("*.py"):
            referenced.update(re.findall(
                r'(?:read_resource_text|joinpath)\("([A-Za-z0-9_]+\.(?:tsv|json))"\)',
                source.read_text(encoding="utf-8"),
            ))
        self.assertIn("attire_additions.tsv", referenced)
        self.assertIn("ids.tsv", referenced)
        for name in sorted(referenced):
            self.assertTrue((package / name).is_file(), name)
        script = (self.repo / "packaging" / "build_launcher.ps1").read_text(encoding="utf-8")
        self.assertIn('Get-ChildItem -LiteralPath (Join-Path $repo "worlds\\bloodborne") -File', script)
        self.assertIn('".tsv", ".json"', script)
        self.assertIn("@worldData", script)

    def test_package_bundles_the_apworld_the_launcher_installs(self):
        """The zip must contain worlds/bloodborne.apworld, built before it.

        Players who generate seeds had to fetch the separate release asset and
        place it by hand; the launcher can only install what it ships.
        """
        script = (self.repo / "packaging" / "build_launcher.ps1").read_text(encoding="utf-8")
        self.assertIn("[string]$ApworldPath", script)
        self.assertIn("[switch]$SkipApworld", script)
        self.assertIn('$worldsDestination = Join-Path $package "worlds"', script)
        self.assertIn('Copy-Item -LiteralPath $resolvedApworld', script)
        self.assertIn('bloodborne.apworld not found', script)
        self.assertIn("includes_apworld = (-not $SkipApworld)", script)
        # The manifest hashes every file under the package, so the apworld is
        # covered without naming it; keep that enumeration.
        self.assertIn("Get-ChildItem -LiteralPath $package -File -Recurse", script)
        # The local full build makes the apworld before it makes the package.
        driver = (self.repo / "build.ps1").read_text(encoding="utf-8")
        self.assertIn('-ApworldPath (Join-Path $BuildDir "bloodborne.apworld")', driver)
        # -Package turns on -Apworld, and the packaging stage runs after it.
        self.assertIn("$Apworld = $true", driver)
        self.assertLess(driver.rindex("if ($Apworld) {"), driver.rindex("if ($Package) {"))

    def test_both_workflows_build_the_apworld_before_the_launcher_package(self):
        workflows = next(
            candidate / ".github" / "workflows"
            for candidate in (self.repo, *self.repo.parents)
            if (candidate / ".github" / "workflows" / "release.yaml").is_file()
        )
        for name, package_step in (
            ("release.yaml", "- name: Build the launcher package"),
            ("tests.yaml", "- name: Build the full commit playtest distribution"),
        ):
            workflow = (workflows / name).read_text(encoding="utf-8")
            self.assertIn("-ApworldPath $PWD\\build\\bloodborne.apworld", workflow, name)
            apworld_step = workflow.index("- name: Package the apworld")
            self.assertLess(apworld_step, workflow.index(package_step), name)
            # Exactly one apworld build; the old post-package step is gone.
            self.assertEqual(1, workflow.count("run: ./build.ps1 -Apworld"), name)
            # The standalone artifact survives.
            self.assertIn("build/bloodborne.apworld", workflow, name)

    def test_self_check_reports_the_bundled_apworld_and_fails_a_package_without_it(self):
        from bb_launcher.self_check import run_self_check
        report = self.root / "apworld-check.json"
        bundled = self.app / "worlds" / "bloodborne.apworld"
        marker = "bundled bloodborne.apworld missing"
        with patch("bb_launcher.self_check.bundled_apworld_path", return_value=bundled):
            self.assertEqual(1, run_self_check(report, require_bundled_tools=True))
            absent = json.loads(report.read_text(encoding="utf-8"))
            self.assertFalse(absent["apworld"]["present"])
            self.assertEqual(str(bundled), absent["apworld"]["path"])
            self.assertTrue([p for p in absent["problems"] if marker in p], absent["problems"])

            bundled.parent.mkdir(parents=True)
            bundled.write_bytes(b"apworld")
            run_self_check(report, require_bundled_tools=True)
            present = json.loads(report.read_text(encoding="utf-8"))
            self.assertTrue(present["apworld"]["present"])
            self.assertFalse([p for p in present["problems"] if marker in p], present["problems"])
            # Witness: the report still examined the same package, and the only
            # thing that changed is the apworld complaint.
            self.assertTrue(absent["problems"], "witness: the missing case did report problems")

    def test_self_check_passes_on_a_checkout_and_reports_the_world(self):
        from bb_launcher.self_check import run_self_check
        report = self.root / "self-check.json"
        # A checkout has no bundled tools beside it; only the frozen package must.
        self.assertEqual(0, run_self_check(report, require_bundled_tools=False))
        data = json.loads(report.read_text(encoding="utf-8"))
        self.assertTrue(data["ok"], data["problems"])
        self.assertGreater(data["world"]["attire_catalog"], 68)
        self.assertGreater(data["world"]["runtime_items"], 200)
        self.assertEqual(59, data["world"]["category8_awards"])
        self.assertIn("BBEventWriter.exe", data["tools"])
        # The GUI actually constructs (or, on headless CI with no display,
        # says so without failing the check) -- see the ``gui`` regression
        # tests below for what a real construction failure looks like.
        self.assertIn("gui", data)
        self.assertIn(data["gui"]["ok"], (True, False))

    def test_self_check_reports_a_gui_construction_failure(self):
        """The class of bug this check exists for: a real packaged release
        crashed on launch ('Slave index 2 out of bounds') with nothing in the
        source-text/AST test suite able to see it, because none of them build
        a real widget tree. This proves the self-check would have."""
        from bb_launcher.self_check import run_self_check

        report = self.root / "gui-check.json"
        with patch("bb_launcher.self_check._check_gui_boot",
                   return_value={"ok": False, "skipped": False,
                                 "error": "TclError('Slave index 2 out of bounds')",
                                 "traceback": "..."}):
            self.assertEqual(1, run_self_check(report, require_bundled_tools=False))
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertFalse(data["ok"])
            self.assertTrue([p for p in data["problems"] if "GUI failed to construct" in p], data["problems"])

    def test_gui_boot_check_treats_no_display_as_skipped_not_failed(self):
        """Headless Linux CI (this repo's unit-test job) has no display at
        all; that must never fail the self-check or the tests that call it
        with require_bundled_tools=True, which exist to test other failure
        modes entirely."""
        from bb_launcher.self_check import _check_gui_boot

        class _FakeTclError(Exception):
            pass

        class _NoDisplayTkinter:
            TclError = _FakeTclError

            def Tk(self):
                raise _FakeTclError("no display name and no $DISPLAY environment variable")

        with patch.dict("sys.modules", {"tkinter": _NoDisplayTkinter()}):
            result = _check_gui_boot()
        self.assertTrue(result["ok"])
        self.assertTrue(result["skipped"])

    def test_self_check_fails_when_a_bundled_tool_is_required_and_missing(self):
        from bb_launcher.self_check import run_self_check
        self.assertEqual(1, run_self_check(self.root / "r.json", require_bundled_tools=True))
        data = json.loads((self.root / "r.json").read_text(encoding="utf-8"))
        self.assertTrue(any("bundled tool missing" in problem for problem in data["problems"]))

    def test_self_check_requires_matching_player_patch_resources(self):
        from bb_launcher.self_check import BUNDLED_TOOLS, run_self_check

        app = self.root / "frozen-app"
        tools = app / "tools"
        for name in BUNDLED_TOOLS:
            path = tools / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if name != "BBBossEncounterBuilder/BBBossEncounterBuilder.exe":
                path.write_bytes(b"tool")
        planner = tools / "BBEnemizerPlanner" / "BBEnemizerPlanner.exe"
        planner.parent.mkdir(parents=True, exist_ok=True)
        planner.write_bytes(b"planner")
        apworld = app / "worlds" / "bloodborne.apworld"
        apworld.parent.mkdir(parents=True, exist_ok=True)
        apworld.write_bytes(b"apworld")
        toolchain = SimpleNamespace(app_root=app, planner_executable=planner)
        report = self.root / "reviewed-self-check.json"
        with (
            patch("bb_launcher.self_check.resource_root", return_value=app),
            patch("bb_launcher.self_check.application_root", return_value=app),
            patch("bb_launcher.self_check.bundled_apworld_path", return_value=apworld),
            patch("bb_launcher.self_check.EnemizerToolchain", return_value=toolchain),
        ):
            self.assertEqual(1, run_self_check(report, require_bundled_tools=True))
            absent = json.loads(report.read_text(encoding="utf-8"))
            self.assertIn(
                "bundled tool missing: BBBossEncounterBuilder/BBBossEncounterBuilder.exe",
                absent["problems"],
            )
            self.assertTrue(
                any(problem.startswith("bundled boss launcher patch missing:") for problem in absent["problems"]),
                absent["problems"],
            )

            builder = tools / "BBBossEncounterBuilder" / "BBBossEncounterBuilder.exe"
            builder.parent.mkdir(parents=True, exist_ok=True)
            builder.write_bytes(b"builder")
            names = ('native_routes_base.json', 'native_routes_update.json', 'native_plan_templates.json')
            for name in names:
                bundle = app / 'tools/bb_enemizer' / name
                bundle.parent.mkdir(parents=True, exist_ok=True)
                bundle.write_bytes(b'reviewed patch')
            self.assertEqual(1, run_self_check(report, require_bundled_tools=True))
            missing = json.loads(report.read_text())
            self.assertTrue(any('builder patch missing' in problem for problem in missing['problems']))
            for name in names:
                builder_bundle = builder.parent / '_internal/tools/bb_enemizer' / name
                builder_bundle.parent.mkdir(parents=True, exist_ok=True)
                builder_bundle.write_bytes(b'wrong patch')
            self.assertEqual(1, run_self_check(report, require_bundled_tools=True))
            mismatched = json.loads(report.read_text())
            self.assertTrue(any('patches differ' in problem for problem in mismatched['problems']))
            for name in names:
                (builder.parent / '_internal/tools/bb_enemizer' / name).write_bytes(b'reviewed patch')
            self.assertEqual(0, run_self_check(report, require_bundled_tools=True))
            present = json.loads(report.read_text())
            self.assertTrue(present['tools']['BBBossEncounterBuilder/BBBossEncounterBuilder.exe'])
            self.assertEqual(set(names), set(present['boss_patches']))
            self.assertNotIn('boss_inputs', present)

    def test_release_and_bundle_jobs_run_the_packaging_smoke(self):
        # The Archipelago-tier job copies tests/ into the Archipelago checkout
        # (_ap/, which has its own .github) inside this repository's
        # workspace, so the release configuration is found by walking up.
        workflows = next(
            candidate / ".github" / "workflows"
            for candidate in (self.repo, *self.repo.parents)
            if (candidate / ".github" / "workflows" / "release.yaml").is_file()
        )
        for name in ("release.yaml", "tests.yaml"):
            workflow = (workflows / name).read_text(encoding="utf-8")
            self.assertIn("Start-Process", workflow, name)
            self.assertIn('"--self-check"', workflow, name)
            self.assertIn("-Wait -PassThru", workflow, name)
            self.assertIn("bb-ap-client.exe\" --check-contract", workflow, name)
            self.assertIn("tools/export_runtime_contract.py", workflow, name)

    def test_exported_contract_is_the_widest_pool(self):
        from tools.export_runtime_contract import widest_slot_data
        slot_data = widest_slot_data()
        from worlds.bloodborne import ITEM_ID_BY_KEY, ITEM_NAME_TO_ID
        from worlds.bloodborne.attire import PHANTOM_ATTIRE_ITEM_KEYS
        phantom_ids = {str(ITEM_ID_BY_KEY[key]) for key in PHANTOM_ATTIRE_ITEM_KEYS}
        self.assertEqual(
            set(slot_data["runtime_items"]),
            {str(value) for value in ITEM_NAME_TO_ID.values()} - phantom_ids,
        )
        self.assertIn("sustain_item", slot_data)

    def test_the_client_is_pinned_by_commit_and_both_workflows_build_the_pin(self):
        import re
        pin = (self.repo / "packaging" / "client-ref.txt").read_text(encoding="utf-8").strip()
        self.assertRegex(pin, r"^[0-9a-f]{40}$")
        source = json.loads((self.repo / "packaging" / "client-public-source.json").read_text(encoding="utf-8"))
        self.assertEqual(pin, source["historical_client_revision"])
        self.assertEqual("bb-release-source", source["public_source_branch"])
        workflows = next(
            candidate / ".github" / "workflows"
            for candidate in (self.repo, *self.repo.parents)
            if (candidate / ".github" / "workflows" / "release.yaml").is_file()
        )
        for name in ("release.yaml", "tests.yaml"):
            workflow = (workflows / name).read_text(encoding="utf-8")
            self.assertIn("packaging/client-public-source.json", workflow, name)
            self.assertIn("inputs.client_repository", workflow, name)
            self.assertIn("steps.client-pin.outputs.ref", workflow, name)
            self.assertIn("-ClientRef", workflow, name)
            self.assertIn(f'default: "{source["public_source_repository"]}"', workflow, name)
            self.assertIn('"https://git.peliarch.ca/$env:CLIENT_REPOSITORY.git"', workflow, name)
            self.assertIn("git -C _client checkout --detach $env:CLIENT_REF", workflow, name)
            # No workflow may quietly default the client to a moving branch.
            self.assertNotRegex(workflow, r"client_ref \|\| '(main|codex/[^']+)'", name)
        release = (workflows / "release.yaml").read_text(encoding="utf-8")
        self.assertIn("https://git.peliarch.ca/${{ inputs.client_repository }}/src/commit/", release)
        self.assertIn("bb-ap-client.exe --version", release)
        script = (self.repo / "packaging" / "build_launcher.ps1").read_text(encoding="utf-8")
        self.assertIn("[string]$ClientRef", script)
        self.assertIn("ref = if ($ClientRef)", script)

    def test_release_refuses_a_client_pin_behind_the_clients_repo_main(self):
        # v0.1.0-beta.6 shipped the beta.5 client: the pin was valid and the
        # checked-out SHA matched it, but nobody had bumped it. Shipping the
        # pin is not enough; the pin has to be current.
        workflows = next(
            candidate / ".github" / "workflows"
            for candidate in (self.repo, *self.repo.parents)
            if (candidate / ".github" / "workflows" / "release.yaml").is_file()
        )
        release = (workflows / "release.yaml").read_text(encoding="utf-8")
        self.assertIn("The client pin is current", release)
        self.assertIn("allow_stale_client", release)
        self.assertIn('git -C _client fetch --depth=1 origin "${{ steps.client-pin.outputs.branch }}"', release)
        # The escape hatches, and only those, skip the check.
        self.assertIn(
            "if: ${{ !inputs.allow_stale_client && !github.event.inputs.client_ref }}",
            release,
        )
        # The existing "checked-out SHA equals the pin" enforcement stays.
        self.assertIn("is not the pinned", release)
        # The failure has to tell the operator how to get out of it.
        self.assertIn("packaging/client-public-source.json in its own pull request", release)

    def test_binder_job_runs_on_pull_requests_that_touch_its_inputs(self):
        # #391..#397 left main red because the binder job could not see a pull
        # request move SUPPRESSION_PLAN_SHA256 away from EXPECTED_OUTPUT_SHA256.
        workflows = next(
            candidate / ".github" / "workflows"
            for candidate in (self.repo, *self.repo.parents)
            if (candidate / ".github" / "workflows" / "release.yaml").is_file()
        )
        tests_workflow = (workflows / "tests.yaml").read_text(encoding="utf-8")
        self.assertIn("binder-inputs:", tests_workflow)
        self.assertIn("needs.binder-inputs.outputs.changed == 'true'", tests_workflow)
        # The dispatch and main-push paths are unchanged.
        for unchanged in (
            "github.ref == 'refs/heads/main'",
            "github.event_name == 'workflow_dispatch'",
            "github.event_name == 'repository_dispatch'",
        ):
            self.assertIn(unchanged, tests_workflow)
        # Every file the binder build reads is in the filter.
        for path in (
            r"^worlds/bloodborne/__init__\.py$",
            r"^tools/plan_vanilla_suppression\.py$",
            r"^tools/check_suppression_plan_pin\.py$",
            r"^tools/build_vanilla_suppression\.ps1$",
            r"^tools/bb_inputs\.py$",
            "^tools/bb_suppression_writer/",
            "^tools/bb_objact_miner/",
            r"^research/private-inputs-manifest\.json$",
            r"^research/joined/objact_params\.tsv$",
            r"^tests/fixtures/shop-seed-request\.json$",
            r"^\.github/workflows/tests\.yaml$",
        ):
            self.assertIn(path, tests_workflow, path)
            # A filter entry that names a file nobody ships is a filter that
            # will quietly stop matching.
            # Probe against the repository that owns the workflows: in the
            # Archipelago tier self.repo is the _ap/ checkout tests were copied
            # into, not this repository.
            probe = path.strip("^$").replace("\\", "").rstrip("/")
            self.assertTrue((workflows.parent.parent / probe).exists(), probe)

    def test_partial_package_does_not_claim_to_be_bundled(self):
        (self.app / "tools" / "BBEnemizerWriter.exe").unlink()
        toolchain = EnemizerToolchain(self.repo, app_root=self.app)
        self.assertFalse(toolchain.is_bundled)
        with self.assertRaisesRegex(ValidationError, "enemy input reader is unavailable"):
            toolchain.build(
                seed="seed",
                inventory=None,
                map_studio_source=self.maps,
                gameparam=self.gameparam, paramdef=self.paramdef,
                soulsformats_next=None,
                output_root=self.root / "partial",
                allow_tier_mixing=False,
                preserve_locomotion=False,
                progress=lambda _message: None,
            )

    def test_package_contract_is_self_contained_and_excludes_game_files(self):
        script = (self.repo / "packaging" / "build_launcher.ps1").read_text(encoding="utf-8")
        self.assertIn("'--self-contained', 'true'", script)
        self.assertIn("-p:PublishSingleFile=true", script)
        self.assertIn('includes_game_files = $false', script)
        self.assertIn("package-manifest.json", script)
        self.assertIn('Join-Path $repo "SECURITY.md"', script)
        self.assertIn('Join-Path $tools "bb-ap-client.exe"', script)
        self.assertIn('path = "tools/bb-ap-client.exe"', script)
        self.assertIn("$clientRecord", script)
        self.assertIn("Cannot rebuild the package while it is running", script)
        self.assertIn("Get-Process", script)
        self.assertIn("catch [UnauthorizedAccessException]", script)
        driver = (self.repo / "build.ps1").read_text(encoding="utf-8")
        self.assertIn("[switch]$Package", driver)
        self.assertNotIn("build_vanilla_suppression.ps1", driver)
        self.assertIn('includes_suppression = $false', script)
        self.assertIn('suppression_plan_template.json', script)
        self.assertIn("build_launcher.ps1", driver)
        self.assertIn("packaging/build_client_materials.py", driver)
        self.assertIn("[Text.UTF8Encoding]::new($false)", script)
        suppression_builder = (self.repo / "tools" / "build_vanilla_suppression.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("[Text.UTF8Encoding]::new($false)", suppression_builder)
        self.assertNotIn(
            "ConvertTo-Json | Set-Content -LiteralPath $Manifest -Encoding utf8",
            suppression_builder,
        )
        miner = (self.repo / "tools" / "msbb_miner" / "Program.cs").read_text(encoding="utf-8")
        self.assertIn('.EndsWith(".msb.dcx"', miner)
        writer = (self.repo / "tools" / "bb_enemizer_writer" / "Program.cs").read_text(
            encoding="utf-8"
        )
        self.assertIn('.EndsWith(".msb", StringComparison.OrdinalIgnoreCase)', writer)
        self.assertIn('bare + ".msb.dcx"', writer)

    def test_release_tag_maps_to_display_and_numeric_windows_versions(self):
        module = load_version_metadata_module()
        version = module.parse_release_version("v0.1.0-beta.1")
        self.assertEqual(version.product_version, "0.1.0-beta.1")
        self.assertEqual(version.file_version, "0.1.0.1")
        self.assertEqual(version.file_version_tuple, (0, 1, 0, 1))
        self.assertTrue(version.prerelease)

    def test_signing_canary_and_stable_tags_are_versioned_deterministically(self):
        module = load_version_metadata_module()
        canary = module.parse_release_version("v0.1.0-signing-canary.2")
        stable = module.parse_release_version("v1.2.3")
        self.assertEqual(canary.file_version, "0.1.0.2")
        self.assertEqual(canary.product_version, "0.1.0-signing-canary.2")
        self.assertEqual(stable.file_version, "1.2.3.0")
        self.assertFalse(stable.prerelease)

    def test_four_part_vrmf_tags_are_player_releases_not_prereleases(self):
        # Version.Release.Modification.Fixpack: v0.1.0.0 is a player release
        # whose paired client tag is bb-0.1.0.0. The first three fields are the
        # seed-compatibility line and must still equal the world's
        # world_version, so the Windows file version is unchanged in shape.
        module = load_version_metadata_module()
        version = module.parse_release_version("v0.1.0.0")
        self.assertEqual(version.product_version, "0.1.0.0")
        self.assertEqual(version.file_version, "0.1.0.0")
        self.assertEqual(version.file_version_tuple, (0, 1, 0, 0))
        self.assertFalse(version.prerelease)
        fixpack = module.parse_release_version("v0.1.0.3")
        self.assertEqual(fixpack.product_version, "0.1.0.3")
        self.assertEqual(fixpack.file_version_tuple, (0, 1, 0, 3))
        self.assertFalse(fixpack.prerelease)

    def test_release_publishes_four_part_tags_as_latest_not_prerelease(self):
        workflows = next(
            candidate / ".github" / "workflows"
            for candidate in (self.repo, *self.repo.parents)
            if (candidate / ".github" / "workflows" / "release.yaml").is_file()
        )
        release = (workflows / "release.yaml").read_text(encoding="utf-8")
        # Both jobs resolve the tag, and both classify it the same way.
        self.assertEqual(
            2, release.count("RELEASE_PRERELEASE=$prerelease")
        )
        self.assertEqual(
            2,
            release.count(
                r"""$prerelease = if ($tag -match '^v\d+\.\d+\.\d+\.\d+$')"""
            ),
        )
        # The publish step honours it instead of hard-coding --prerelease.
        self.assertIn('$isPrerelease = $env:RELEASE_PRERELEASE -eq "true"', release)
        self.assertIn(
            "--notes-file packaging/PACKAGE-README.txt --latest `", release
        )
        self.assertIn(
            "--notes-file packaging/PACKAGE-README.txt --draft=false --prerelease=false --latest",
            release,
        )
        # A re-dispatched tag that was drafted first must actually clear
        # draft:true on publish/prerelease, not just set --prerelease and
        # --latest -- see the release-publish-draft-clear fix.
        self.assertIn(
            "--notes-file packaging/PACKAGE-README.txt --draft=false --prerelease", release
        )
        # Splatting the flags from an array reached gh as a bare "-" and failed
        # the first v0.1.0.0 release. Each branch spells its command out.
        self.assertNotIn("@createFlags", release)
        self.assertNotIn("@editFlags", release)

    def test_invalid_or_unrepresentable_release_versions_are_rejected(self):
        module = load_version_metadata_module()
        for value in (
            "beta.1",
            "v0.1",
            "v0.1.0-beta",
            "v65536.0.0",
            "v0.1.0.0.1",
            "v0.1.0.",
            "v0.1.0.0-beta.1",
            "v0.1.0.65536",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                module.parse_release_version(value)

    def test_release_verifies_every_executable_version_before_signing(self):
        candidates = (
            Path.cwd() / ".github" / "workflows" / "release.yaml",
            self.repo / ".github" / "workflows" / "release.yaml",
        )
        workflow_path = next((path for path in candidates if path.is_file()), None)
        if workflow_path is None:
            self.assertEqual(Path.cwd().name, "_ap")
            return
        workflow = workflow_path.read_text(encoding="utf-8")
        verifier = (self.repo / "packaging" / "verify_version_metadata.ps1").read_text(
            encoding="utf-8"
        )
        self.assertIn("BB_RELEASE_VERSION: ${{ env.RELEASE_TAG }}", workflow)
        self.assertIn("-ReleaseVersion $env:RELEASE_TAG", workflow)
        self.assertIn("releaseRuntimeVersion", verifier)
        self.assertIn("manifest.runtime_version", verifier)
        metadata_gate = workflow.index("- name: Verify Windows version metadata")
        signing = workflow.index("- name: Authenticode-sign first-party executables")
        self.assertLess(metadata_gate, signing)
        for target in (
            "BloodborneAPLauncher.exe",
            "tools\\bb-ap-client.exe",
            "tools\\BBEnemizerPlanner\\BBEnemizerPlanner.exe",
            "tools\\BBEnemizerWriter.exe",
            "tools\\BBSuppressionWriter.exe",
            "tools\\BBToastWriter.exe",
            "tools\\BBEventWriter.exe",
            "tools\\MSBBMiner.exe",
        ):
            self.assertIn(target, verifier)
        for field in (
            "ProductName",
            "FileDescription",
            "CompanyName",
            "ProductVersion",
            "FileVersion",
            "OriginalFilename",
            "LegalCopyright",
        ):
            self.assertIn(field, verifier)

    def test_release_build_stamps_the_exact_client_checkout(self):
        candidates = (
            Path.cwd() / ".github" / "workflows" / "release.yaml",
            self.repo / ".github" / "workflows" / "release.yaml",
        )
        workflow_path = next((path for path in candidates if path.is_file()), None)
        if workflow_path is None:
            # The AP tier copies tests/ into its _ap checkout but deliberately
            # does not install repository automation. The unit tier runs this
            # same test against the real checkout and owns this static gate.
            self.assertEqual(Path.cwd().name, "_ap")
            return
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertIn("git -C _client rev-parse HEAD", workflow)
        self.assertIn("BB_BUILD_SHA: ${{ steps.client-sha.outputs.sha }}", workflow)
        self.assertLess(
            workflow.index("git -C _client rev-parse HEAD"),
            workflow.index("packaging/build_client_materials.py"),
        )

    def test_release_attests_both_artifacts_before_upload(self):
        candidates = (
            Path.cwd() / ".github" / "workflows" / "release.yaml",
            self.repo / ".github" / "workflows" / "release.yaml",
        )
        workflow_path = next((path for path in candidates if path.is_file()), None)
        if workflow_path is None:
            self.assertEqual(Path.cwd().name, "_ap")
            return
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertIn("id-token: write", workflow)
        self.assertIn("attestations: write", workflow)
        self.assertIn("uses: actions/attest-build-provenance@v2", workflow)
        self.assertIn("if: env.RELEASE_DRAFT != 'true'", workflow)
        self.assertIn("build/BloodborneAPLauncher-win-x64.zip", workflow)
        self.assertIn("build/bloodborne.apworld", workflow)
        self.assertLess(
            workflow.index("uses: actions/attest-build-provenance@v2"),
            workflow.index('gh release create "$env:RELEASE_TAG"'),
        )

    def test_manual_draft_release_stays_private_until_published(self):
        workflow_path = Path.cwd() / ".github" / "workflows" / "release.yaml"
        if not workflow_path.is_file():
            self.assertEqual(Path.cwd().name, "_ap")
            return
        workflow = workflow_path.read_text(encoding="utf-8")
        publish = workflow[
            workflow.index("- name: Publish the release with the package zip") :
            workflow.index("  virustotal:")
        ]
        self.assertIn(
            'draft:\n        description: "Keep the release private to repository '
            'collaborators while it is tested"\n        type: boolean\n'
            '        default: false',
            workflow,
        )
        self.assertIn('"RELEASE_DRAFT=$draft"', workflow)
        self.assertIn("--json isDraft", publish)
        self.assertIn("$isDraft -and -not $existingIsDraft", publish)
        self.assertIn("Refusing to upload draft artifacts", publish)
        # GitHub's API rejects make_latest set to any value, even false,
        # on a release that is also draft:true ("Latest release cannot be
        # draft or prerelease", HTTP 422) -- --latest must never be passed
        # for a draft, on the edit branch or the create branch.
        self.assertNotIn("--latest=false", publish)
        self.assertIn(
            '--notes-file packaging/PACKAGE-README.txt --draft --target "$env:GITHUB_SHA"',
            publish,
        )
        self.assertIn(
            '--notes-file packaging/PACKAGE-README.txt --draft `',
            publish,
        )
        # --target appears on the create branch (a brand-new release) and on
        # the edit branch (so a moved tag corrects an existing draft's stored
        # commit too, not only a freshly created one).
        self.assertEqual(2, publish.count('--target "$env:GITHUB_SHA"'))
        self.assertLess(
            publish.index("$isDraft -and -not $existingIsDraft"),
            publish.index("gh release upload"),
        )

    def test_draft_release_skips_public_attestation_and_virustotal(self):
        workflow_path = Path.cwd() / ".github" / "workflows" / "release.yaml"
        if not workflow_path.is_file():
            self.assertEqual(Path.cwd().name, "_ap")
            return
        workflow = workflow_path.read_text(encoding="utf-8")
        attestation = workflow[
            workflow.index("- name: Attest the release artifacts") :
            workflow.index("- name: Hash the release artifacts")
        ]
        scan = workflow[workflow.index("  virustotal:") :]
        self.assertIn("if: env.RELEASE_DRAFT != 'true'", attestation)
        self.assertIn("inputs.draft", scan.split("runs-on:", 1)[0])

    def test_release_notes_hash_both_artifacts_before_release_creation(self):
        candidates = (
            Path.cwd() / ".github" / "workflows" / "release.yaml",
            self.repo / ".github" / "workflows" / "release.yaml",
        )
        workflow_path = next((path for path in candidates if path.is_file()), None)
        if workflow_path is None:
            self.assertEqual(Path.cwd().name, "_ap")
            return
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertIn("Get-FileHash $f -Algorithm SHA256", workflow)
        self.assertIn("$env:GITHUB_REPOSITORY/actions/runs/$env:GITHUB_RUN_ID", workflow)
        self.assertIn('"build\\BloodborneAPLauncher-win-x64.zip"', workflow)
        self.assertIn('"build\\bloodborne.apworld"', workflow)
        self.assertLess(
            workflow.index("- name: Hash the release artifacts"),
            workflow.index("gh release create"),
        )

    def test_release_signs_and_verifies_the_explicit_catalog_before_archiving(self):
        workflow_path = Path.cwd() / ".github" / "workflows" / "release.yaml"
        if not workflow_path.is_file():
            self.assertEqual(Path.cwd().name, "_ap")
            return
        workflow = workflow_path.read_text(encoding="utf-8")
        self.assertIn("environment: release-signing", workflow)
        self.assertIn("azure/login@8216e11d8cd9b42fe925c852af8e76311ff067ac", workflow)
        self.assertIn(
            "azure/artifact-signing-action@c0ae2c1d0c1847ab81ac0ab8521bee597cfedd30",
            workflow,
        )
        self.assertIn("-NoArchive", workflow)
        for target in (
            "BloodborneAPLauncher.exe",
            "tools\\bb-ap-client.exe",
            "tools\\BBEnemizerPlanner\\BBEnemizerPlanner.exe",
            "tools\\BBSuppressionWriter.exe",
            "tools\\BBEnemizerWriter.exe",
            "tools\\BBToastWriter.exe",
            "tools\\BBEventWriter.exe",
            "tools\\MSBBMiner.exe",
        ):
            self.assertIn(target, workflow)
        signing = workflow.index("- name: Authenticode-sign first-party executables")
        verification = workflow.index("- name: Verify signatures and create the final signed archive")
        archive = workflow.index("Compress-Archive", verification)
        attestation = workflow.index("uses: actions/attest-build-provenance@v2")
        release = workflow.index('gh release create "$env:RELEASE_TAG"')
        self.assertLess(signing, verification)
        self.assertLess(verification, archive)
        self.assertLess(archive, attestation)
        self.assertLess(attestation, release)
        self.assertIn('$signature.Status -ne "Valid"', workflow)
        self.assertIn("TimeStamperCertificate", workflow)

    def test_release_virustotal_scan_is_bounded_and_non_blocking(self):
        workflow_path = Path.cwd() / ".github" / "workflows" / "release.yaml"
        if not workflow_path.is_file():
            self.assertEqual(Path.cwd().name, "_ap")
            return
        workflow = workflow_path.read_text(encoding="utf-8")
        scan = workflow[workflow.index("  virustotal:") :]
        self.assertIn("needs: package", scan)
        self.assertIn("needs.package.result == 'success'", scan)
        self.assertIn("inputs.scan_only", scan)
        self.assertIn("continue-on-error: true", scan)
        self.assertIn("secrets.VIRUSTOTAL_API_KEY", scan)
        self.assertIn("if: env.VIRUSTOTAL_API_KEY != ''", scan)
        self.assertIn("/api/v3/files/upload_url", scan)
        self.assertIn("/api/v3/files\"", scan)
        self.assertIn("& curl.exe", scan)
        self.assertIn('--form "file=@$($path.FullName)"', scan)
        self.assertNotIn("-Form @{ file = $path }", scan)
        self.assertIn("ConvertFrom-Json", scan)
        self.assertIn("upload returned no analysis id", scan)
        self.assertIn("$attempt -le 12", scan)
        self.assertIn("Start-Sleep -Seconds 15", scan)
        self.assertGreaterEqual(scan.count("Start-Sleep -Seconds 16"), 2)
        self.assertIn("Expand-Archive -LiteralPath $archive", scan)
        for target in (
            "BloodborneAPLauncher.exe",
            "tools/bb-ap-client.exe",
            "tools/BBEnemizerPlanner/BBEnemizerPlanner.exe",
            "tools/BBSuppressionWriter.exe",
            "tools/BBEnemizerWriter.exe",
            "tools/BBToastWriter.exe",
            "tools/BBEventWriter.exe",
            "tools/MSBBMiner.exe",
        ):
            self.assertIn(f'Label = "{target}"', scan)
        self.assertIn("VirusTotal scan target is missing", scan)
        self.assertIn("$target.Label", scan)
        self.assertIn("gh release edit", scan)
        self.assertIn("https://www.virustotal.com/gui/file/$sha256", scan)


if __name__ == "__main__":
    unittest.main()
