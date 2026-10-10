#!/usr/bin/env python3
"""Write the GitHub release notes for a standalone randomizer release.

The notes are the ``docs/STANDALONE-CHANGELOG.md`` section for the version
(``## X.Y.Z ...``; a release candidate ``X.Y.Z-rc.N`` uses the ``X.Y.Z``
section), followed by the archive's SHA-256, how to verify its attestation,
and the source the release was built from (the native writers link
SoulsFormatsNEXT, which is GPL-3.0, so the corresponding source is named).

A final release refuses a section still headed "unreleased": the changelog is
dated in the commit that is tagged. A release candidate is labelled as one.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from standalone_version import parse  # noqa: E402

CHANGELOG = ROOT / "docs" / "STANDALONE-CHANGELOG.md"
SOULSFORMATS = "https://github.com/soulsmods/SoulsFormatsNEXT"
_HEADING = re.compile(r"^## (?P<version>\d+\.\d+\.\d+)\b(?P<rest>.*)$", re.MULTILINE)


def changelog_section(text: str, version: str) -> tuple[str, str]:
    """The heading line and body of the ``## version`` section."""
    headings = list(_HEADING.finditer(text))
    for index, heading in enumerate(headings):
        if heading.group("version") != version:
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[heading.end():end].strip()
        if not body:
            raise ValueError(f"the changelog section for {version} is empty")
        return heading.group(0).strip(), body
    raise ValueError(f"docs/STANDALONE-CHANGELOG.md has no '## {version}' section")


def render(*, raw_version: str, changelog: str, archive: str, sha256: str, repository: str,
           commit: str, run_url: str, souls_pin: str, attested: bool) -> str:
    version = parse(raw_version)
    base = ".".join(str(part) for part in version.file_version_tuple[:3])
    heading, body = changelog_section(changelog, base)
    if not version.prerelease and "unreleased" in heading.lower():
        raise ValueError(f"{heading!r} still says unreleased; date it before tagging {version.tag}")
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("archive SHA-256 must be 64 lowercase hex digits")
    lines = []
    if version.prerelease:
        lines += [
            f"**Release candidate {version.product_version} for playtesting.** "
            f"It is not the {base} release; do not redistribute it.",
            "",
        ]
    lines += [body, "", "## Download", "",
              f"`{archive}` (Windows x64). Extract the whole folder somewhere of its own and "
              "read `README.txt` inside it.", "",
              "SHA-256:", "", "```", f"{sha256}  {archive}", "```", ""]
    if attested:
        lines += ["Build provenance attestation:", "", "```",
                  f"gh attestation verify {archive} --repo {repository}", "```", ""]
    lines += [
        "## Source",
        "",
        f"- Built by {run_url} from [{commit[:12]}](https://github.com/{repository}/tree/{commit}).",
        f"- The native writers link [SoulsFormatsNEXT]({SOULSFORMATS}/tree/{souls_pin}) "
        f"(GPL-3.0) at `{souls_pin}`; see `LICENSING.md` in the package.",
        "",
        "This is the standalone randomizer, not the Archipelago launcher. Archipelago "
        "releases are tagged `v*` and are listed separately.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--release-version", required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--run-url", required=True)
    parser.add_argument("--souls-pin", required=True)
    parser.add_argument("--attested", action="store_true")
    parser.add_argument("--changelog", type=Path, default=CHANGELOG)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        checksum = args.archive.with_name(args.archive.name + ".sha256")
        recorded = checksum.read_text(encoding="ascii").split()
        if len(recorded) != 2 or recorded[1] != args.archive.name:
            raise ValueError(f"{checksum} does not name {args.archive.name}")
        if hashlib.sha256(args.archive.read_bytes()).hexdigest() != recorded[0]:
            raise ValueError(f"{checksum} does not match {args.archive.name}")
        notes = render(raw_version=args.release_version,
                       changelog=args.changelog.read_text(encoding="utf-8"),
                       archive=args.archive.name, sha256=recorded[0],
                       repository=args.repository, commit=args.commit, run_url=args.run_url,
                       souls_pin=args.souls_pin, attested=args.attested)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    args.output.write_text(notes, encoding="utf-8", newline="\n")
    print(notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
