"""Standalone randomizer release pipeline: versioning, finalize, notes, smoke
helpers, and static checks of build_standalone.ps1 and the workflows.

The PowerShell and the workflows only run on GitHub's Windows runners, so like
tests/test_fork_release_workflow.py these read them as text.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock
from pathlib import Path

# The Archipelago integration job copies this suite into _ap without .github.
ROOT = next(path for path in Path(__file__).resolve().parents
            if (path / ".github/workflows/release.yaml").is_file())
PACKAGING = ROOT / "packaging"
SIGNED = ("BloodborneRandomizer.exe", "BloodborneRandomizerGUI.exe",
          "tools/BBStandaloneItemWriter.exe", "tools/BBStandaloneEnemyWriter.exe")


def _load(name: str, path: Path):
    if str(PACKAGING) not in sys.path:
        sys.path.insert(0, str(PACKAGING))
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


standalone_version = _load("standalone_version", PACKAGING / "standalone_version.py")
finalize = _load("finalize_standalone_package", PACKAGING / "finalize_standalone_package.py")
notes = _load("standalone_release_notes", PACKAGING / "standalone_release_notes.py")
smoke = _load("smoke_standalone_package", PACKAGING / "smoke_standalone_package.py")
cusa_smoke = _load("smoke_cusa00900", PACKAGING / "smoke_cusa00900.py")
ap_version = _load("version_metadata", PACKAGING / "version_metadata.py")
entry = _load("standalone_entry_for_release_tests", PACKAGING / "standalone_entry.py")
seam = _load("standalone_version_seam_for_tests", ROOT / "tools/bb_standalone_app/version.py")

AP_SHAPED = ("v0.2.0.9", "v0.1.0-beta.5", "v1.0.0", "V1.0.0", "v0.1.0-signing-canary.2",
             "v1.0.0-rc.1", "standalone-1.0.0")
NOT_VERSIONS = ("", "1.0", "1.0.0.0", "01.0.0", "1.00.0", "1.0.0-rc.0", "1.0.0-rc.01",
                "1.0.0-beta.1", "1.0.0-rc", "standalone-v1.0", "standalone-v1.0.0.0",
                "standalone-V1.0.0", "standalone-v1.0.0-rc.1-x", "65536.0.0")


def workflow(name: str) -> str:
    return (ROOT / ".github/workflows" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def step(text: str, name: str) -> str:
    starts = list(re.finditer(r"^      - name: " + re.escape(name) + r"[ \t]*$", text, re.MULTILINE))
    if len(starts) != 1:
        raise AssertionError(f"expected one step {name!r}, found {len(starts)}")
    end = re.search(r"^      - (?:name|uses):|^  [a-z][\w-]*:", text[starts[0].end():], re.MULTILINE)
    stop = starts[0].end() + end.start() if end else len(text)
    return text[starts[0].start():stop]


def job(text: str, name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\n", text, re.MULTILINE)
    if match is None:
        raise AssertionError(f"no job {name}")
    end = re.search(r"^  [a-z][\w-]*:\n", text[match.end():], re.MULTILINE)
    return text[match.start():match.end() + end.start() if end else len(text)]


class StandaloneVersionTests(unittest.TestCase):
    def test_release_and_candidate_tags_and_bare_versions_parse(self):
        final = standalone_version.parse("standalone-v1.0.0")
        self.assertEqual(("1.0.0", "standalone-v1.0.0", (1, 0, 0, 0), False),
                         (final.product_version, final.tag, final.file_version_tuple,
                          final.prerelease))
        self.assertEqual("BloodborneStandaloneRandomizer-1.0.0-win-x64.zip", final.archive_name)
        candidate = standalone_version.parse("1.2.3-rc.4")
        self.assertEqual(("1.2.3-rc.4", "standalone-v1.2.3-rc.4", "1.2.3.4", True),
                         (candidate.product_version, candidate.tag, candidate.file_version,
                          candidate.prerelease))

    def test_archipelago_tags_and_malformed_versions_are_refused(self):
        ledger = [line.split("\t")[1] for line in
                  (ROOT / "release/CHANNELS.tsv").read_text(encoding="utf-8").splitlines()
                  if line and not line.startswith("#") and line.split("\t")[1].startswith("v")]
        self.assertTrue(ledger)
        for raw in (*AP_SHAPED, *NOT_VERSIONS, *ledger):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                standalone_version.parse(raw)
        self.assertEqual(2, standalone_version.main(["--release-version", "v0.2.0.9"]))

    def test_the_archipelago_stamper_refuses_standalone_tags(self):
        for raw in ("standalone-v1.0.0", "standalone-v1.0.0-rc.1"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                ap_version.parse_release_version(raw)

    def test_the_build_script_guard_matches_the_python_rule(self):
        script = (PACKAGING / "build_standalone.ps1").read_text(encoding="utf-8")
        guard = re.search(r"-cnotmatch '([^']+)'", script).group(1)
        for raw in ("standalone-v1.0.0", "standalone-v10.20.30-rc.7", "1.0.0", "0.0.1-rc.1"):
            with self.subTest(raw=raw):
                self.assertRegex(raw, guard)
                standalone_version.parse(raw)
        for raw in (*AP_SHAPED, *NOT_VERSIONS):
            if raw == "65536.0.0":  # range is the Python stamper's job
                continue
            with self.subTest(raw=raw):
                self.assertIsNone(re.fullmatch(guard.strip("^$"), raw))

    def test_stamped_files_are_what_the_app_and_windows_read(self):
        with tempfile.TemporaryDirectory() as raw:
            output = Path(raw)
            metadata = standalone_version.write(output, "standalone-v1.0.0-rc.2")
            self.assertEqual("1.0.0-rc.2", seam.product_version(output))
            self.assertEqual(metadata, json.loads(
                (output / "version-metadata.json").read_text(encoding="utf-8")))
            self.assertEqual("standalone-v1.0.0-rc.2", metadata["release_tag"])
            self.assertEqual([1, 0, 0, 2], metadata["file_version_tuple"])
            for name, original in (("console-version.txt", "BloodborneRandomizer.exe"),
                                   ("gui-version.txt", "BloodborneRandomizerGUI.exe")):
                text = (output / name).read_text(encoding="utf-8")
                self.assertIn("filevers=(1, 0, 0, 2)", text)
                self.assertIn("flags=0x2", text)
                self.assertIn(f"StringStruct('OriginalFilename', '{original}')", text)
                self.assertIn("StringStruct('ProductVersion', '1.0.0-rc.2')", text)
                self.assertIn("StringStruct('ProductName', 'Bloodborne Standalone Randomizer')",
                              text)
            self.assertEqual(entry.GUI_EXECUTABLE, "BloodborneRandomizerGUI.exe")
            self.assertEqual(set(metadata["native_writers"]),
                             {"BBStandaloneItemWriter.exe", "BBStandaloneEnemyWriter.exe"})
        self.assertIn("flags=0x0", standalone_version.pyinstaller_version_text(
            standalone_version.parse("1.0.0"), description="d", original_filename="f"))

    def test_archive_names_agree_across_the_helpers(self):
        for version in ("1.0.0", "1.0.0-rc.3", "dev"):
            self.assertEqual(standalone_version.archive_name(version),
                             finalize.archive_name(version))


class FinalizeTests(unittest.TestCase):
    def package(self, root: Path, version: str = "1.0.0") -> Path:
        package = root / "BloodborneStandaloneRandomizer"
        (package / "tools").mkdir(parents=True)
        (package / "_internal").mkdir()
        for relative in SIGNED:
            (package / relative).write_bytes(b"unsigned " + relative.encode())
        (package / "_internal/data.json").write_text("{}", encoding="utf-8")
        manifest = {"format": "bb-standalone-package-v1", "product_version": version,
                    "files": list(finalize.inventory(package).values())}
        (package / "package-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return package

    def test_unsigned_build_is_archived_with_a_checksum(self):
        with tempfile.TemporaryDirectory() as raw:
            package = self.package(Path(raw), "dev")
            result = finalize.finalize(package, Path(raw) / "out")
            archive = Path(result["archive"])
            self.assertEqual("BloodborneStandaloneRandomizer-dev-win-x64.zip", archive.name)
            self.assertEqual(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n",
                             Path(result["checksum"]).read_text(encoding="ascii"))
            with zipfile.ZipFile(archive) as opened:
                names = sorted(opened.namelist())
            self.assertIn("BloodborneStandaloneRandomizer/package-manifest.json", names)
            top_level = sorted({name.split("/", 1)[0] for name in names})
            self.assertEqual(["BloodborneStandaloneRandomizer"], top_level)
            self.assertEqual(6, len(names))
            self.assertIsInstance(result["signed_executables"], list)
            self.assertEqual(0, len(result["signed_executables"]))

    def test_signing_may_change_exactly_the_declared_executables(self):
        with tempfile.TemporaryDirectory() as raw:
            package = self.package(Path(raw))
            for relative in SIGNED:
                (package / relative).write_bytes(b"signed " + relative.encode())
            result = finalize.finalize(package, Path(raw) / "out", SIGNED)
            manifest = json.loads((package / "package-manifest.json").read_text(encoding="utf-8"))
            listed = {row["path"]: row["sha256"] for row in manifest["files"]}
            for relative in SIGNED:
                self.assertEqual(hashlib.sha256((package / relative).read_bytes()).hexdigest(),
                                 listed[relative])
            self.assertEqual(sorted(SIGNED), manifest["signed_executables"])
            self.assertEqual("BloodborneStandaloneRandomizer-1.0.0-win-x64.zip",
                             Path(result["archive"]).name)

    def test_any_other_change_is_refused(self):
        cases = {
            "not signed": lambda p: (p / "_internal/data.json").write_text("[]"),
            "added": lambda p: (p / "_internal/extra.json").write_text("{}"),
            "removed": lambda p: (p / "_internal/data.json").unlink(),
        }
        for label, mutate in cases.items():
            with self.subTest(label=label), tempfile.TemporaryDirectory() as raw:
                package = self.package(Path(raw))
                mutate(package)
                with self.assertRaises(ValueError):
                    finalize.finalize(package, Path(raw) / "out")
                self.assertFalse((Path(raw) / "out").exists())
        with tempfile.TemporaryDirectory() as raw:
            package = self.package(Path(raw))
            with self.assertRaisesRegex(ValueError, "byte-identical"):
                finalize.finalize(package, Path(raw) / "out", ["BloodborneRandomizer.exe"])
            with self.assertRaisesRegex(ValueError, "relative"):
                finalize.refresh_manifest(package, ["../outside.exe"])
            with self.assertRaisesRegex(ValueError, "outside the package"):
                finalize.write_archive(package, package / "inside.zip")
            self.assertEqual(1, finalize.main(["--package", str(package), "--output-dir",
                                               str(Path(raw) / "out"), "--signed", "missing.exe"]))


class ReleaseNotesTests(unittest.TestCase):
    CHANGELOG = "# x\n\n## 1.1.0 (unreleased)\n\nNext.\n\n## 1.0.0 (2026-10-10)\n\nFirst.\n"

    def render(self, version: str, changelog: str = CHANGELOG, attested: bool = True) -> str:
        return notes.render(raw_version=version, changelog=changelog,
                            archive=standalone_version.archive_name(
                                standalone_version.parse(version).product_version),
                            sha256="a" * 64, repository="4laric/bb-archipelago",
                            commit="b" * 40, run_url="https://example.invalid/run",
                            attested=attested)

    def test_notes_carry_the_section_checksum_attestation_and_source(self):
        text = self.render("standalone-v1.0.0")
        self.assertIn("First.", text)
        self.assertNotIn("Next.", text)
        self.assertIn(f"{'a' * 64}  BloodborneStandaloneRandomizer-1.0.0-win-x64.zip", text)
        self.assertIn("gh attestation verify BloodborneStandaloneRandomizer-1.0.0-win-x64.zip", text)
        self.assertIn("BBFormats", text)
        self.assertNotIn("SoulsFormats", text)
        self.assertNotIn("GPL", text)
        self.assertNotIn("gh attestation", self.render("1.0.0", attested=False))

    def test_candidates_are_labelled_and_finals_need_a_dated_section(self):
        candidate = self.render("standalone-v1.1.0-rc.1")
        self.assertIn("Release candidate 1.1.0-rc.1", candidate)
        self.assertIn("Next.", candidate)
        with self.assertRaisesRegex(ValueError, "unreleased"):
            self.render("standalone-v1.1.0")
        with self.assertRaisesRegex(ValueError, "no '## 2.0.0' section"):
            self.render("standalone-v2.0.0")

    def test_the_repository_changelog_has_the_first_release_section(self):
        text = (ROOT / "docs/STANDALONE-CHANGELOG.md").read_text(encoding="utf-8")
        heading, body = notes.changelog_section(text, "1.0.0")
        self.assertTrue(heading.startswith("## 1.0.0"))
        self.assertIn("Known limitations", body)
        self.assertIn("Boss shuffle is experimental", body)
        self.assertIn("1.0.0-rc.1", self.render("1.0.0-rc.1", text))


class SmokeHelperTests(unittest.TestCase):
    def test_regional_chalice_smoke_requires_every_family_and_reports_variants(self):
        from tools.bb_enemizer.boss_selection import CHALICE_FAMILIES, RELEASE_ARENAS

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            donors = {arena: CHALICE_FAMILIES[index % len(CHALICE_FAMILIES)]
                      for index, arena in enumerate(RELEASE_ARENAS)}
            donors[RELEASE_ARENAS[-1]] = "headless-bloodletting-beast"
            assignment = {"selected_families": list(CHALICE_FAMILIES), "arena_to_donor": donors}
            plan = {"boss_contract": {"boss_selection_assignment": assignment}}
            path = root / "source-enemizer-plan.json"
            path.write_text(json.dumps(plan))
            coverage = cusa_smoke.chalice_coverage(root)
            self.assertIn("bloodletting-beast", coverage)
            self.assertIn("headless-bloodletting-beast", coverage)
            donors.pop(RELEASE_ARENAS[-1])
            path.write_text(json.dumps(plan))
            with self.assertRaisesRegex(cusa_smoke.SmokeFailure, "every release arena"):
                cusa_smoke.chalice_coverage(root)

    def test_boss_build_requires_explicit_game_root(self):
        common = ["package", "--expected-version", "dev", "--skip-items-build"]
        for arguments in (["--boss-build"], ["--game-root", "game"]):
            with self.subTest(arguments=arguments), self.assertRaises(SystemExit) as error:
                smoke.main(common + arguments)
            self.assertEqual(error.exception.code, 2)
        with mock.patch.object(smoke, "smoke", return_value={"ok": True}) as run:
            self.assertEqual(smoke.main(common + ["--boss-build", "--game-root", "game"]), 0)
            self.assertEqual(run.call_args.kwargs["boss_game_root"], Path("game"))
        with mock.patch.object(smoke, "smoke", return_value={"ok": True}) as run:
            self.assertEqual(smoke.main(common), 0)
            self.assertIsNone(run.call_args.kwargs["boss_game_root"])

    def test_real_boss_smoke_runs_windowed_full_generation_and_checks_payload(self):
        from tools import export_standalone_mod
        from tools.bb_enemizer.boss_selection import normalize_selection
        identity = {"seed": "Y9ETW-CXGXF", "options": {
            "items": {"enabled": True, "include_dlc": True},
            "enemies": {"enabled": True, "rng_version": "slot-v2"},
            "bosses": {"enabled": True, "pool": "custom",
                       "bosses": list(normalize_selection(("preset:main",)))}}}

        with tempfile.TemporaryDirectory() as raw:
            runner = mock.Mock(work=Path(raw))
            runner.run.return_value = subprocess.CompletedProcess(
                [], 0, "boss_encounters=21\n", "native warning\n")
            files = {"dvdroot_ps4/" + str(i) + suffix: "digest"
                     for i, suffix in enumerate((".parambnd.dcx", ".msb.dcx",
                                                 ".luabnd.dcx", ".emevd.dcx", ".ffxbnd.dcx"))}
            with mock.patch.object(export_standalone_mod, "validate_overlay") as validate, \
                    mock.patch.object(smoke, "payload_hashes", return_value=files):
                validate.return_value.identity = identity
                report = smoke.check_player_boss_build(runner, Path("game"))
            command = runner.run.call_args.args
            self.assertEqual(command[:2], (smoke.GUI, "build"))
            for option in ("--include-dlc", "--randomize-items", "--randomize-enemies",
                           "--randomize-bosses", "Y9ETW-CXGXF", "preset:main", "slot-v2"):
                self.assertIn(option, command)
            validate.assert_called_once_with(Path(raw) / "boss-build")
            self.assertFalse(report["runtime_validated"])
            self.assertEqual((Path(raw) / "boss-build.log").read_text(),
                             "boss_encounters=21\nnative warning\n")
            with mock.patch.object(export_standalone_mod, "validate_overlay") as validate, \
                    mock.patch.object(smoke, "payload_hashes", return_value={}):
                validate.return_value.identity = identity
                with self.assertRaisesRegex(smoke.SmokeError, "payload"):
                    smoke.check_player_boss_build(runner, Path("game"))
            runner.run.return_value = subprocess.CompletedProcess([], 0, "", "")
            with self.assertRaisesRegex(smoke.SmokeError, "lost native writer output"):
                smoke.check_player_boss_build(runner, Path("game"))

    def test_restricted_environment_drops_python_and_dotnet(self):
        environment = smoke.restricted_environment({
            "PATH": "/opt/python/bin:/usr/bin", "Path": "x", "PYTHONPATH": "x",
            "pythonLocation": "x", "DOTNET_ROOT": "x", "NUGET_PACKAGES": "x",
            "TEMP": "/tmp", "SystemRoot": r"C:\Windows",
        })
        for key in ("PYTHONPATH", "pythonLocation", "DOTNET_ROOT", "NUGET_PACKAGES", "Path"):
            self.assertNotIn(key, environment)
        self.assertEqual("/tmp", environment["TEMP"])
        self.assertNotIn("/opt/python", environment["PATH"])

    def test_missing_frozen_hooks_are_reported_or_required(self):
        class Unknown:
            def run(self, *arguments, expect=None, timeout=0):
                return subprocess.CompletedProcess(arguments, 2, "", "Unknown command: x")

        self.assertEqual("not exercised", smoke.check_boss_planning(Unknown(), False))
        self.assertEqual("seam", smoke.check_version_command(Unknown(), "1.0.0", False))
        with self.assertRaises(smoke.SmokeError):
            smoke.check_boss_planning(Unknown(), True)
        with self.assertRaises(smoke.SmokeError):
            smoke.check_version_command(Unknown(), "1.0.0", True)

    def test_fake_game_root_is_where_the_build_command_reads(self):
        with tempfile.TemporaryDirectory() as raw:
            inputs = Path(raw) / "inputs" / "parambnd"
            inputs.mkdir(parents=True)
            (inputs / "gameparam.parambnd.dcx").write_bytes(b"g")
            (inputs / "paramdef.paramdefbnd.dcx").write_bytes(b"d")
            game = smoke.fake_game_root(inputs.parent, Path(raw) / "game")
            # The build command resolves the install exactly as the desktop app does.
            from tools.bb_standalone_app import install

            folders = install.resolve_game_folder(game)
            self.assertIsNone(folders.patch)
            root = folders.base / "dvdroot_ps4"
            self.assertEqual(b"g", (root / smoke.GAMEPARAM).read_bytes())
            self.assertEqual(b"d", (root / smoke.PARAMDEF).read_bytes())
            self.assertEqual(smoke.ITEM_WRITER, "tools/BBStandaloneItemWriter" + (".exe" if os.name == "nt" else ""))

    def test_manifest_and_version_checks_refuse_drift(self):
        with tempfile.TemporaryDirectory() as raw:
            package = Path(raw) / "BloodborneStandaloneRandomizer"
            for relative in smoke.REQUIRED:
                if relative != smoke.MANIFEST_NAME:
                    (package / relative).parent.mkdir(parents=True, exist_ok=True)
                    (package / relative).write_bytes(relative.encode())
            manifest = {"format": "bb-standalone-package-v1", "product_version": "1.0.0",
                        "includes_archipelago_runtime": False,
                        "includes_pinned_research_bundle": False,
                        "includes_raw_game_data": False, "includes_player_game_files": False,
                        "files": list(finalize.inventory(package).values())}
            (package / smoke.MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
            smoke.check_manifest(package, "1.0.0")
            with self.assertRaisesRegex(smoke.SmokeError, "product_version"):
                smoke.check_manifest(package, "1.0.1")
            with self.assertRaisesRegex(smoke.SmokeError, "the package does not bundle"):
                smoke.check_version_stamp(package, "1.0.0")
            self.assertEqual("dev", smoke.check_version_stamp(package, "dev"))
            (package / smoke.VERSION_FILE).write_text('{"product_version": "1.0.0"}')
            self.assertEqual("1.0.0", smoke.check_version_stamp(package, "1.0.0"))
            with self.assertRaisesRegex(smoke.SmokeError, "manifest file list differs"):
                smoke.check_manifest(package, "1.0.0")
            with self.assertRaisesRegex(smoke.SmokeError, "outside the checkout"):
                smoke._outside_checkout(ROOT / "build")


class BuildScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = (PACKAGING / "build_standalone.ps1").read_text(encoding="utf-8")

    def test_release_version_stamps_the_seam_resources_writers_and_manifest(self):
        script = self.script
        self.assertIn("[string]$ReleaseVersion", script)
        self.assertIn('packaging\\standalone_version.py") `\n        --release-version $ReleaseVersion',
                      script)
        self.assertIn('"--version-file", $consoleVersionFile', script)
        self.assertIn("standalone-version.json');.\"", script)
        self.assertIn("elseif ($_ -eq $consoleVersionFile) { $guiVersionFile }", script)
        for prop in ("Version", "FileVersion", "AssemblyVersion", "InformationalVersion",
                     "Product", "Company", "Copyright", "Description"):
            self.assertIn(f'"-p:{prop}=', script)
        self.assertIn("@versionProperties", script)
        self.assertIn("product_version = $productVersion", script)
        self.assertIn("version = $versionMetadata", script)
        self.assertIn('$productVersion = "dev"', script)
        self.assertIn('"BloodborneStandaloneRandomizer-$productVersion-win-x64.zip"', script)

    def test_the_manifest_is_written_before_finalize_and_signing_can_sit_between(self):
        script = self.script
        manifest = script.index('(Join-Path $package "package-manifest.json")')
        finalize_call = script.index('packaging\\finalize_standalone_package.py")')
        self.assertLess(script.index("$rawGameData = "), manifest)
        self.assertLess(manifest, finalize_call)
        self.assertIn("if (-not $NoArchive) {", script[manifest:finalize_call])
        self.assertNotIn("Compress-Archive", script)

    def test_licenses_and_changelog_ship_and_the_data_gates_are_intact(self):
        script = self.script
        for source, target in (('"LICENSE"', '"LICENSE.txt"'), ('"LICENSING.md"', '"LICENSING.md"'),
                               ('"docs\\STANDALONE-CHANGELOG.md"', '"CHANGELOG.md"')):
            self.assertIn(source, script)
            self.assertIn(target, script)
        self.assertIn("contains raw or extracted game data", script)
        self.assertIn("contains forbidden network runtime files", script)
        self.assertNotIn("bb_inputs.db", script)
        for path in ("LICENSE", "LICENSING.md", "docs/STANDALONE-CHANGELOG.md"):
            self.assertTrue((ROOT / path).is_file(), path)

    def test_version_verifier_checks_every_first_party_executable(self):
        verifier = (PACKAGING / "verify_standalone_version.ps1").read_text(encoding="utf-8")
        for relative in SIGNED:
            self.assertIn(relative.replace("/", "\\"), verifier)
        self.assertIn("_internal\\standalone-version.json", verifier)
        for field in ("ProductName", "FileDescription", "CompanyName", "ProductVersion",
                      "FileVersion", "OriginalFilename", "LegalCopyright"):
            self.assertIn(f"{field} = ", verifier)


class StandaloneReleaseWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = workflow("standalone-release.yaml")
        cls.release = workflow("release.yaml")
        cls.package = job(cls.workflow, "package")
        cls.publish = job(cls.workflow, "publish")
        cls.validation = job(cls.workflow, "validate-gui-generation")

    def test_triggers_are_standalone_tags_and_a_draft_by_default_dispatch(self):
        self.assertIn('  push:\n    tags: ["standalone-v*"]\n', self.workflow)
        dispatch = self.workflow[self.workflow.index("  workflow_dispatch:"):
                                 self.workflow.index("\npermissions:")]
        self.assertIn("      version:\n", dispatch)
        self.assertRegex(dispatch, r"draft:\n(?:\s+\w+:.*\n)*?\s+type: boolean\n\s+default: true")
        self.assertNotIn("branches", self.workflow[:self.workflow.index("\npermissions:")])

    def test_the_two_products_tags_cannot_cross(self):
        self.assertIn('    tags: ["v*"]\n', self.release)
        self.assertIn('if (-not $tag.StartsWith("v")) { throw "release tags must start with v: $tag" }',
                      self.release)
        self.assertFalse("standalone-v1.0.0".startswith("v"))
        self.assertNotIn("tags:", workflow("tests.yaml").split("\njobs:")[0])
        for name in ("bblauncher-check.yaml", "client-pin-check.yaml", "site-checks.yaml"):
            self.assertNotIn("tags:", workflow(name).split("\njobs:")[0], name)
        resolve = step(self.package, "Resolve the release version")
        self.assertIn("packaging/standalone_version.py --release-version", resolve)
        self.assertIn("is not the canonical", resolve)

    def test_secrets_permissions_and_actions_match_the_archipelago_release(self):
        self.assertIn("\npermissions:\n  contents: read\n", self.workflow)
        self.assertIn("    environment: release-signing\n", self.package)
        self.assertIn("    permissions:\n      contents: write\n      id-token: write\n"
                      "      attestations: write\n", self.package)
        self.assertEqual(2, self.workflow.count("environment:"))
        self.assertIn("bloodborne-private-windows", self.validation)
        release_uses = set(re.findall(r"uses: (\S+)", self.release)) | set(
            re.findall(r"uses: (\S+)", workflow("tests.yaml")))
        for action in set(re.findall(r"uses: (\S+)", self.workflow)):
            self.assertIn(action, release_uses | {"actions/download-artifact@v4"}, action)
        for pinned in ("azure/login@", "azure/artifact-signing-action@"):
            ours = re.search(re.escape(pinned) + r"([0-9a-f]{40})", self.workflow).group(1)
            theirs = re.search(re.escape(pinned) + r"([0-9a-f]{40})", self.release).group(1)
            self.assertEqual(theirs, ours)
        signing = step(self.package, "Authenticode-sign first-party executables")
        release_signing = step(self.release, "Authenticode-sign first-party executables")
        for line in release_signing.splitlines():
            if re.match(r"\s+(endpoint|signing-account-name|certificate-profile-name|file-digest|"
                        r"timestamp-|exclude-|client-id)", line):
                self.assertIn(line, signing)
        for secret in re.findall(r"\$\{\{ (?:secrets|vars)\.\w+ \}\}", self.workflow):
            if "BB_CUSA00900_ROOT" not in secret:
                self.assertIn(secret, self.release)

    def test_build_smoke_sign_finalize_attest_publish_order(self):
        names = ["Build the standalone package",
                 "Verify Windows version metadata",
                 "Packaging smoke - the unsigned package runs outside the checkout",
                 "Authenticode-sign first-party executables",
                 "Verify signatures and create the final signed archive",
                 "Packaging smoke - the signed archive as extracted by a player",
                 "Attest the release artifacts",
                 "Write the release notes"]
        positions = [self.package.index(f"- name: {name}\n") for name in names]
        self.assertEqual(sorted(positions), positions)
        self.assertIn("needs: [package, validate-gui-generation]", self.publish)
        self.assertIn("--verify-only", self.publish)
        self.assertIn("--game-root", self.validation)
        build = step(self.package, names[0])
        self.assertIn("-NoArchive", build)
        self.assertIn("-ReleaseVersion $env:RELEASE_TAG", build)
        self.assertIn('python-version: "3.12"', self.package)
        # The writers build from the repo alone; no external format library is fetched.
        self.assertNotIn("SoulsFormats", self.package)
        self.assertNotIn("SoulsFormats", (PACKAGING / "build_standalone.ps1").read_text(encoding="utf-8"))
        clean = step(self.package, "The package was built from this clean commit")
        self.assertIn("dirty_worktree", clean)

    def test_the_signed_files_are_the_finalized_and_verified_files(self):
        signing = step(self.package, "Authenticode-sign first-party executables")
        signed = re.findall(r"BloodborneStandaloneRandomizer\\(\S+\.exe)", signing)
        self.assertEqual(sorted(path.replace("/", "\\") for path in SIGNED), sorted(signed))
        finalize_step = step(self.package, "Verify signatures and create the final signed archive")
        for relative in SIGNED:
            self.assertIn(f'"{relative.replace("/", chr(92))}"', finalize_step)
        self.assertIn("Get-AuthenticodeSignature", finalize_step)
        self.assertIn("TimeStamperCertificate", finalize_step)
        self.assertIn("packaging/finalize_standalone_package.py --package $package --output-dir build @signed",
                      finalize_step)
        extracted = step(self.package, "Packaging smoke - the signed archive as extracted by a player")
        self.assertIn("Expand-Archive", extracted)
        self.assertIn("verify_standalone_version.ps1", extracted)
        self.assertIn("--require-gui-native-regression", extracted)
        self.assertIn("--native-fixture work\\native-fixture", extracted)

    def test_rc_is_a_prerelease_and_a_final_release_is_never_latest(self):
        publish = step(self.publish, "Publish the release with the package zip")
        commands, current = [], None
        for line in publish.splitlines():
            stripped = line.strip()
            if current is None and re.match(r"gh release (create|edit|upload) ", stripped):
                current = []
            if current is not None:
                current.append(stripped.rstrip("`").strip())
                if not stripped.endswith("`"):
                    commands.append(" ".join(current))
                    current = None
        creates = [command for command in commands if command.startswith("gh release create")]
        edits = [command for command in commands if command.startswith("gh release edit")]
        self.assertEqual((4, 4), (len(creates), len(edits)))
        kinds = set()
        for command in creates + edits:
            flags = set(command.split())
            self.assertIn("--notes-file", flags)
            self.assertIn('"$title"', flags)
            draft = "--draft" in flags
            prerelease = "--prerelease" in flags
            kinds.add((draft, prerelease))
            if draft or prerelease:
                latest = sorted(flag for flag in flags if flag.startswith("--latest"))
                self.assertNotIn("--latest", latest, command)
                self.assertNotIn("--latest=false", latest, command)
                self.assertEqual(0, len(latest), command)
            else:
                self.assertIn("--latest=false", flags, command)
            if command in creates:
                self.assertTrue(command.endswith("$archive $checksum"), command)
        self.assertEqual({(True, True), (True, False), (False, True), (False, False)}, kinds)
        code = "\n".join(line for line in self.workflow.splitlines()
                         if not line.lstrip().startswith("#"))
        self.assertNotRegex(code, r"--latest(?!=false)")
        self.assertIn("gh release upload \"$env:RELEASE_TAG\" --repo ${{ github.repository }} "
                      "$archive $checksum --clobber", commands)
        self.assertIn("Refusing to upload draft artifacts into the existing published release",
                      publish)
        resolve = step(self.package, "Resolve the release version")
        self.assertIn('$env:EVENT_NAME -eq "workflow_dispatch" -and $env:INPUT_DRAFT -eq "true"',
                      resolve)
        self.assertIn("RELEASE_PRERELEASE=", resolve)

    def test_attestation_notes_and_artifacts(self):
        attest = step(self.package, "Attest the release artifacts")
        self.assertIn("if: env.RELEASE_DRAFT != 'true'", attest)
        self.assertIn("subject-path: build/${{ env.RELEASE_ARCHIVE }}", attest)
        notes_step = step(self.package, "Write the release notes")
        self.assertIn("packaging/standalone_release_notes.py", notes_step)
        self.assertNotIn("--souls-pin", notes_step)
        tests = job(self.workflow, "tests")
        self.assertIn('--pattern "test_standalone*.py"', tests)
        self.assertIn('--tier public', tests)
        self.assertIn('tests/expected_counts_standalone_public.tsv', tests)
        self.assertNotIn("tools/build_standalone_enemy_data.py --check", tests)
        self.assertIn("tools/build_standalone_enemy_data.py --check", workflow("private-validation.yaml"))
        self.assertIn("    needs: [tests, source-compliance]\n", self.package)
        for text in (self.package, job(workflow("tests.yaml"), "standalone-package")):
            self.assertIn("--require-gui-native-regression", text)
            self.assertNotIn("tools/bb_inputs.py --extract", text)

    def test_untrusted_inputs_reach_scripts_only_through_the_environment(self):
        for line in self.workflow.splitlines():
            if "github.event.inputs" in line or "github.ref_name" in line:
                self.assertRegex(line.strip(), r"^(?:[A-Z_]+: |group: )", line)


class TestsWorkflowStandaloneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = workflow("tests.yaml")
        cls.filter = job(cls.workflow, "standalone-inputs")
        cls.package = job(cls.workflow, "standalone-package")

    def regex(self) -> re.Pattern:
        block = re.search(r"patterns='\n(.*?)\n\s*'\n", self.filter, re.S).group(1)
        return re.compile("|".join(line.strip() for line in block.splitlines() if line.strip()))

    def test_the_filter_covers_what_the_package_is_built_from(self):
        regex = self.regex()
        script = (PACKAGING / "build_standalone.ps1").read_text(encoding="utf-8")
        touched = ["packaging/build_standalone.ps1", "packaging/standalone_entry.py",
                   "packaging/standalone_version.py", "packaging/standalone_release_notes.py",
                   "packaging/smoke_standalone_package.py", "packaging/merge_windowed_twin.py",
                   "packaging/finalize_standalone_package.py",
                   "tools/bb_formats/Emevd.cs", "tools/bbhost_compat.py",
                   "tools/bb_event_writer/NativeEvents.cs", "tools/check_standalone_boss_inputs.py",
                   "tools/native_subprocess.py", "tools/packaged_native_probe.py",
                   "packaging/run_pyinstaller.py", "packaging/copy_vc_runtime.ps1",
                   "tests/native_events/Program.cs",
                   "packaging/verify_standalone_version.ps1", "packaging/STANDALONE-README.txt",
                   "tools/bb_standalone_app/gui.py", "tools/bb_standalone/catalog.py",
                   "tools/build_standalone_randomizer.py", "tools/export_standalone_mod.py",
                   "tools/standalone_boss_builder.py", "tools/bb_enemizer/cli.py",
                   "tools/bb_suppression_writer/Program.cs", "worlds/bloodborne/data.py",
                   "research/enemizer/standalone_boss_inputs.sqlite",
                   ".github/workflows/standalone-release.yaml", "docs/STANDALONE-CHANGELOG.md"]
        touched += [path.replace("\\", "/") for path in
                    re.findall(r"Join-Path \$repo '([^']+)'\);", script)]
        for path in touched:
            with self.subTest(path=path):
                self.assertRegex(path, regex)
        for path in ("bb_launcher/ui.py", "site/wizard.html", "docs/LAUNCHER.md",
                     "worlds/bloodborne/docs/setup_en.md", "packaging/build_launcher.ps1"):
            with self.subTest(path=path):
                self.assertIsNone(regex.search(path))

    def test_the_package_job_builds_smokes_and_uploads_without_secrets(self):
        self.assertIn("needs: [standalone-inputs, source-compliance]", self.package)
        self.assertIn("github.event_name == 'workflow_dispatch'", self.package)
        self.assertIn("needs.standalone-inputs.outputs.changed == 'true'", self.package)
        self.assertIn("runs-on: windows-latest", self.package)
        self.assertIn('python-version: "3.12"', self.package)
        self.assertIn("./packaging/build_standalone.ps1 @arguments", self.package)
        self.assertNotIn("NoArchive", self.package)
        self.assertIn("packaging/smoke_standalone_package.py", self.package)
        self.assertIn("--require-gui-native-regression", self.package)
        self.assertNotIn("tools/bb_inputs.py --extract", self.package)
        self.assertIn("actions/upload-artifact@v4", self.package)
        self.assertIn("-win-x64.zip.sha256", self.package)
        for forbidden in ("secrets.", "environment:", "azure/", "gh release"):
            self.assertNotIn(forbidden, self.package)
        self.assertIn("standalone_version:", self.workflow.split("\njobs:")[0])
        self.assertIn("github.event.inputs.standalone_version", self.package)


class ReleaseDocsTests(unittest.TestCase):
    def test_release_procedure_and_playtest_checklist(self):
        text = (ROOT / "docs/STANDALONE-RELEASE.md").read_text(encoding="utf-8")
        for needle in ("standalone-v1.0.0-rc.1", "SmartScreen", "CUSA03173-UPDATE",
                       "No Winter Lanterns", "Choose bosses", "Expanded coverage",
                       "same seed", "Mods-Active", "BBLauncher", "uninstall",
                       "source tier drift", "7420", "ScalingTransplant.NativeLevel",
                       "npc_native_level", "--latest=false", "Set as the latest release",
                       "Nexus"):
            self.assertIn(needle.lower(), text.lower())

    def test_nexus_release_copy_is_complete_and_keeps_the_summary_short(self):
        text = (ROOT / "docs/STANDALONE-NEXUS-PAGE.md").read_text(encoding="utf-8")
        summary = re.search(r"<!-- summary -->\n(.*?)\n<!-- /summary -->", text, re.S).group(1)
        self.assertLessEqual(len(summary.strip()), 350)
        self.assertNotIn("TODO(owner)", text)
        self.assertIn("bbhost", text)
        self.assertIn("unverified", text)
        self.assertIn("BBLauncher", text)
        self.assertIn("[b]", text)
        self.assertIn("CUSA03173", text)

    def test_obsolete_package_checkpoint_is_labelled(self):
        text = (ROOT / "docs/STANDALONE-RANDOMIZER.md").read_text(encoding="utf-8")
        self.assertIn("predates 1.0 packaging", text)
        self.assertIn("STANDALONE-RELEASE.md", text)


if __name__ == "__main__":
    unittest.main()
