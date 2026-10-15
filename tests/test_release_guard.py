"""Release guard regression tests for content hidden in distributable artifacts."""

from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "packaging" / "release_guard.py"


def run_guard(*paths: Path):
    process = subprocess.run(
        [sys.executable, str(GUARD), *(str(path) for path in paths)],
        capture_output=True, text=True, check=False,
    )
    return process.returncode, json.loads(process.stdout)


class ReleaseGuardTests(unittest.TestCase):
    def test_clean_source_zip_and_text_references_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / "source.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("README.md", "Do not ship bb_inputs.db or .dcx files.")
                archive.writestr("fixture.json", json.dumps({"includes_game_files": False}))
            code, report = run_guard(artifact)
            self.assertEqual(code, 0, report)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(len(report["artifacts"][0]["sha256"]), 64)
            self.assertEqual(report["artifacts"][0]["sha256"], report["scanned_files"][0]["sha256"])

    def test_renamed_sqlite_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "innocuous.bin"
            artifact.write_bytes(b"SQLite format 3\x00" + b"\x00" * 100)
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("SQLite database content", str(report["findings"]))

    def test_nested_zip_and_case_insensitive_name_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            nested = io.BytesIO()
            with zipfile.ZipFile(nested, "w") as archive:
                archive.writestr("research/BB_INPUTS.DB", b"not a real database")
            artifact = Path(directory) / "source.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("inner.zip", nested.getvalue())
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("prohibited bb_inputs.db", str(report["findings"]))

    def test_game_extension_and_manifest_flags_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "manifest.json").write_text(json.dumps({"release": {"includes_pinned_research_bundle": True}}))
            (root / "scene.DCX").write_bytes(b"game data")
            code, report = run_guard(root)
            self.assertNotEqual(code, 0)
            reasons = str(report["findings"])
            self.assertIn("includes_pinned_research_bundle", reasons)
            self.assertIn("game archive extension", reasons)
            self.assertEqual(len(report["scanned_files"]), 2)

    def test_unreadable_or_malformed_archives_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "broken.zip").write_bytes(b"not a zip")
            (root / "unknown.7z").write_bytes(b"unknown")
            code, report = run_guard(root, root / "missing.zip")
            self.assertNotEqual(code, 0)
            reasons = str(report["findings"])
            self.assertIn("malformed ZIP", reasons)
            self.assertIn("unsupported archive", reasons)
            self.assertIn("missing or unsupported", reasons)

    def test_renamed_archive_signatures_and_apworld_are_rejected(self):
        signatures = {
            "7z": b"7z\xbc\xaf\x27\x1c",
            "rar": b"Rar!\x1a\x07\x00",
            "gzip": b"\x1f\x8b\x08\x00",
            "bzip2": b"BZh9",
            "xz": b"\xfd7zXZ\x00",
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for label, magic in signatures.items():
                (root / f"{label}.bin").write_bytes(magic + b"payload")
            (root / "broken.apworld").write_bytes(b"not a zip")
            code, report = run_guard(root)
            self.assertNotEqual(code, 0)
            reasons = [finding["reason"] for finding in report["findings"]]
            # 7z and RAR cannot be opened; renamed gzip/bzip2/xz are decompressed
            # and their invalid payloads fail closed.
            self.assertEqual(sum("unsupported archive" in reason for reason in reasons), 2, reasons)
            self.assertEqual(sum("unreadable compressed file" in reason for reason in reasons), 3, reasons)
            self.assertTrue(any("malformed ZIP" in reason for reason in reasons))

    def test_oversized_manifest_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "manifest.json"
            with artifact.open("wb") as output:
                output.truncate(8 * 1024**2 + 1)
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("manifest size limit", str(report["findings"]))
            self.assertEqual(len(report["artifacts"][0]["sha256"]), 64)

    def test_large_non_manifest_json_in_a_package_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "package.zip"
            payload = json.dumps({"templates": ["x" * 1024] * (8 * 1024 + 1)})
            with zipfile.ZipFile(artifact, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("tools/native_plan_templates.json", payload)
                archive.writestr("package-manifest.json", json.dumps({"includes_raw_game_data": False}))
            code, report = run_guard(artifact)
            self.assertEqual(code, 0, report)
            self.assertEqual(report["status"], "passed")
            self.assertGreater(len(payload), 8 * 1024**2)

    def test_large_non_manifest_json_flags_are_still_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "package.zip"
            payload = json.dumps({
                "templates": "x" * (8 * 1024**2),
                "metadata": {"includes_game_files": True},
            })
            with zipfile.ZipFile(artifact, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("tools/native_plan_templates.json", payload)
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("manifest declares includes_game_files=true", str(report["findings"]))

    def test_unlisted_compressed_member_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "source.zip"
            frame = bytes.fromhex("28b52ffd") + b"not an upstream test vector"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("tests/golden-decompression/rle-first-block.zst", frame)
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("unsupported archive format", str(report["findings"]))

    def test_zip_links_pass_only_when_contained(self):
        def link(name: str, target: str) -> tuple[zipfile.ZipInfo, str]:
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120777 << 16)
            return info, target

        cases = {
            "README": (0, "passed"),
            "../README": (0, "passed"),
            "../../../outside": (1, "symbolic link in archive"),
            "/etc/passwd": (1, "symbolic link in archive"),
            "C:/Windows": (1, "symbolic link in archive"),
        }
        for target, (expected_code, expected) in cases.items():
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                artifact = Path(directory) / "source.zip"
                with zipfile.ZipFile(artifact, "w") as archive:
                    archive.writestr("runtime/README", "upstream readme")
                    archive.writestr(*link("runtime/libunwind/README.md", target))
                code, report = run_guard(artifact)
                self.assertEqual(expected_code, int(code != 0), report)
                self.assertIn(expected, json.dumps(report))

    def test_raw_zip_backslashes_are_rejected_before_platform_normalization(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("a/b/c", b"")
        # Windows ZipInfo.filename normalizes this to a/b/c while the original
        # central-directory name still contains backslashes.
        raw = data.getvalue().replace(b"a/b/c", b"a\\b\\c")
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "raw-path.zip"
            artifact.write_bytes(raw)
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("unsafe ZIP member path", str(report["findings"]))

    def test_zip_link_names_must_be_safe_on_windows_and_posix(self):
        unsafe_names = ("..\\outside", "../outside", "/outside", "C:/outside")
        for name in unsafe_names:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                artifact = Path(directory) / "source.zip"
                link = zipfile.ZipInfo(name)
                link.external_attr = 0o120777 << 16
                with zipfile.ZipFile(artifact, "w") as archive:
                    archive.writestr(link, "inside")
                code, report = run_guard(artifact)
                self.assertNotEqual(code, 0)
                self.assertIn("unsafe ZIP member path", str(report["findings"]))

    def test_accepted_zip_links_and_directories_count_as_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "source.zip"
            link = zipfile.ZipInfo("runtime/README-link")
            link.external_attr = 0o120777 << 16
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("runtime/", "")
                archive.writestr("runtime/README", "upstream readme")
                archive.writestr(link, "README")
            code, report = run_guard(artifact)
            self.assertEqual(code, 0, report)
            self.assertEqual(report["entries_scanned"], 4)

    def test_zip_link_target_cannot_traverse_another_link(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "source.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("root/", "")
                for name, target in (
                    ("runtime/a", "../root"),
                    ("runtime/b", "a/../../outside"),
                ):
                    link = zipfile.ZipInfo(name)
                    link.external_attr = 0o120777 << 16
                    archive.writestr(link, target)
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("symbolic link in archive", str(report["findings"]))

    def test_compressed_files_are_decompressed_and_inspected(self):
        import bz2
        import gzip
        import lzma

        clean = b"hello world\n"
        for name, data in (("hello.txt.gz", gzip.compress(clean)),
                           ("sample1.bz2", bz2.compress(clean)),
                           ("notes.txt.xz", lzma.compress(clean))):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                artifact = Path(directory) / "source.zip"
                with zipfile.ZipFile(artifact, "w") as archive:
                    archive.writestr(f"examples/{name}", data)
                code, report = run_guard(artifact)
                self.assertEqual(code, 0, report)
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "source.zip"
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("examples/data.gz",
                                 gzip.compress(b"SQLite format 3\x00" + b"\x00" * 100))
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("SQLite database content", str(report["findings"]))

    def test_source_tarballs_are_inspected_with_contained_links(self):
        def tarball(mode: str, entries) -> bytes:
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode=mode) as archive:
                for name, kind, value in entries:
                    info = tarfile.TarInfo(name)
                    if kind == "file":
                        info.size = len(value)
                        archive.addfile(info, io.BytesIO(value))
                    else:
                        info.type = tarfile.SYMTYPE
                        info.linkname = value
                        archive.addfile(info)
            return buffer.getvalue()

        cases = {
            "crate with contained link": ("demo-1.0.crate", "w:gz", [
                ("demo-1.0/README", "file", b"readme"),
                ("demo-1.0/docs/README.md", "link", "../README")], True, ""),
            "debian xz source": ("pkg_1.0.orig.tar.xz", "w:xz", [
                ("pkg-1.0/main.c", "file", b"int main(void){return 0;}")], True, ""),
            "escaping link": ("bad.tar.gz", "w:gz", [
                ("pkg/a", "link", "../../outside")], False, "symbolic link in archive"),
            "member below link": ("bad.tar.gz", "w:gz", [
                ("pkg/dir", "link", "../elsewhere"),
                ("pkg/dir/file", "file", b"x")], False, "below symbolic link"),
            "prohibited member": ("bad.crate", "w:gz", [
                ("x/research/bb_inputs.db", "file", b"x")], False, "prohibited bb_inputs.db"),
        }
        for label, (name, mode, entries, passes, reason) in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as directory:
                artifact = Path(directory) / "source.zip"
                with zipfile.ZipFile(artifact, "w") as archive:
                    archive.writestr(f"sources/{name}", tarball(mode, entries))
                code, report = run_guard(artifact)
                self.assertEqual(passes, code == 0, report)
                self.assertIn(reason, json.dumps(report))

    def test_tarball_compression_must_match_its_name(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "source.zip"
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
                info = tarfile.TarInfo("a.txt")
                info.size = 1
                archive.addfile(info, io.BytesIO(b"a"))
            with zipfile.ZipFile(artifact, "w") as archive:
                archive.writestr("sources/mislabeled.tar.xz", buffer.getvalue())
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("does not match its name", str(report["findings"]))

    def test_tar_gz_is_inspected(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "source.tar.gz"
            data = b"game"
            with tarfile.open(artifact, "w:gz") as archive:
                info = tarfile.TarInfo("game/animation.HKX")
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            code, report = run_guard(artifact)
            self.assertNotEqual(code, 0)
            self.assertIn("game archive extension", str(report["findings"]))


class PinnedSourceTemplateTests(unittest.TestCase):
    def test_exact_hugo_template_only_and_never_database_name(self):
        raw = '''{
  "name": "{{ .Site.Title }}",
  "short_name": "{{ .Site.Title }}",
  "start_url": "{{ "./" | relURL }}",
  "scope": "{{ "./" | relURL }}",
  "display": "standalone",
  "background_color": "#000000",
  "theme_color": "#000000",
  "icons": [
    {
      "src": "{{ "./favicon.svg" | relURL }}",
      "sizes": "512x512"
    }
  ]
}
'''.replace('\n', '\r\n').encode()
        with tempfile.TemporaryDirectory() as directory:
            for name, content, accepted in (
                ('manifest.json', raw, True),
                ('manifest.json', raw + b' ', False),
                ('bb_inputs.db', raw, False),
            ):
                path = Path(directory) / name
                path.write_bytes(content)
                code, report = run_guard(path)
                self.assertEqual(code == 0, accepted, report)


if __name__ == "__main__":
    unittest.main()
