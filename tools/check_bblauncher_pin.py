#!/usr/bin/env python3
"""Fail when the BBLauncher-AP pin moves to a fork commit that lacks the previous pin.

`packaging/bblauncher-ref.txt` names the 4laric/BB_Launcher-AP commit that
releases build. c054fca (2026-09-30) moved it from fork 3224575d to fork main
at 90a933ec, which did not contain 3224575d. Fork PRs #6 to #12 had been
merged into a stacked branch after that branch reached fork main, so fork main
never received them, among them fork #7, the shadPS4 IPC START fix. v0.2.0.9
and v0.2.0.10 shipped that pin, and BBLauncher-AP's Launch left shadPS4 on a
black screen (#520). The pinned build and the fork's own tests passed, because
a fork commit without #7 has no #7 tests either. Nothing checked which way the
pin had moved.

This check requires the new pin to descend from the previous one
(`git merge-base --is-ancestor`). The fork's history comes from a commits-only
partial clone, never a `--depth` clone: a shallow history can cut an old pin
off from a new one, and the answer would be wrong. For the same reason it
refuses a shallow checkout of this repository, where the previous pin and the
commits since it are read.

The previous pin is the one at `--base` (a pull request's base), or with
`--previous-release` the one at the release published most recently before
`--release-tag`, as listed by `gh release list --json
tagName,publishedAt,isDraft`. Publication order decides, not this
repository's history: v0.2.0.10 was tagged on a release branch, not on main. A
tag whose release never published shipped nothing, so it is not a baseline;
otherwise a release this check stopped would become the next release's
baseline.

A deliberate rollback is allowed by a trailer in any commit after the previous
pin's revision (the final paragraph of the message, next to Co-Authored-By):

    Allow-BBLauncher-Pin-Rollback: <fork commit> <reason>

The fork commit is the one the pin rolls back to. The trailer allows any new
pin that contains it, so later forward moves keep passing while an unrelated
move backwards still fails. A label would not reach the release check; the
commit history is what both checks read.

The check also warns, without failing, when the new pin is not on fork main;
the pin normally follows fork main's head (bblauncher_fork/BUNDLE-LAYOUT.md).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PIN_PATH = "packaging/bblauncher-ref.txt"
FORK_URL = "https://github.com/4laric/BB_Launcher-AP.git"
FORK_MAIN = "refs/heads/main"
TRAILER = "Allow-BBLauncher-Pin-Rollback"
FULL_SHA = re.compile(r"[0-9a-f]{40}")
FORK_COMMIT = re.compile(r"[0-9a-fA-F]{7,40}")
# The rollback line anywhere in a message, to explain why one outside the
# trailer paragraph allowed nothing.
TRAILER_LINE = re.compile(rf"^[ \t]*{re.escape(TRAILER)}[ \t]*:", re.IGNORECASE | re.MULTILINE)
# How many dropped fork commits a failure lists by subject.
SHOW_DROPPED = 20


def run(cwd: Path, *args: str, env: dict[str, str] | None = None):
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True,
        encoding="utf-8", errors="replace",
    )


def git(cwd: Path, *args: str) -> str:
    result = run(cwd, *args)
    if result.returncode != 0:
        raise SystemExit(
            f"ERROR: git {' '.join(args)} failed in {cwd}:\n  {result.stderr.strip()}"
        )
    return result.stdout


def annotate(level: str, title: str, message: str) -> None:
    # A GitHub Actions annotation, so the verdict shows on the pull request.
    if os.environ.get("GITHUB_ACTIONS") == "true":
        text = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{level} file={PIN_PATH},title={title}::{text}")


class Fork:
    """A commits-only partial clone of the fork: its whole history, no files."""

    def __init__(self, url: str, scratch: Path):
        self.url = url
        self.path = scratch / "fork.git"
        git(scratch, "clone", "--quiet", "--bare", "--filter=tree:0", url, str(self.path))
        # Every commit here arrives with all of its ancestors, so reads never
        # need to fetch on demand; a missing commit is just missing.
        self.env = {**os.environ, "GIT_NO_LAZY_FETCH": "1"}

    def read(self, *args: str):
        return run(self.path, *args, env=self.env)

    def has(self, commit: str) -> bool:
        return self.read("cat-file", "-e", f"{commit}^{{commit}}").returncode == 0

    def fetch(self, commit: str) -> bool:
        # The clone brings every branch. A commit that only a pull request ref
        # reaches is fetched by id -- with all of its history, not --depth.
        if not self.has(commit):
            run(self.path, "fetch", "--quiet", "origin", commit)
        return self.has(commit)

    def resolve(self, name: str) -> str | None:
        result = self.read("rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
        return result.stdout.strip() if result.returncode == 0 else None

    def is_ancestor(self, older: str, newer: str) -> bool:
        result = self.read("merge-base", "--is-ancestor", older, newer)
        if result.returncode not in (0, 1):
            raise SystemExit(
                f"ERROR: git merge-base --is-ancestor {older} {newer} failed in the "
                f"fork clone:\n  {result.stderr.strip()}"
            )
        return result.returncode == 0

    def count(self, revisions: str) -> int:
        result = self.read("rev-list", "--count", revisions)
        if result.returncode != 0:
            raise SystemExit(f"ERROR: git rev-list --count {revisions} failed in the fork clone.")
        return int(result.stdout)

    def subjects(self, revisions: str, limit: int) -> list[str]:
        result = self.read("log", f"--max-count={limit}", "--format=%H %s", revisions)
        if result.returncode != 0:
            raise SystemExit(f"ERROR: git log {revisions} failed in the fork clone.")
        lines = []
        for line in result.stdout.splitlines():
            commit, _, subject = line.partition(" ")
            lines.append(f"{commit[:12]} {subject}")
        return lines


def refuse_shallow(repo: Path) -> None:
    if git(repo, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise SystemExit(
            f"ERROR: {repo} is a shallow clone. The previous pin, the release tags "
            "and any rollback line are read from history, and a shallow history "
            "can hide them. Check out with fetch-depth: 0."
        )


def resolve_commit(repo: Path, revision: str) -> str:
    result = run(repo, "rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}")
    if result.returncode != 0:
        raise SystemExit(
            f"ERROR: {revision} is not a commit in {repo}; cannot read the pin "
            "there. Check out with fetch-depth: 0."
        )
    return result.stdout.strip()


def read_pin(repo: Path, commit: str) -> str | None:
    if run(repo, "cat-file", "-e", f"{commit}:{PIN_PATH}").returncode != 0:
        return None
    pin = git(repo, "show", f"{commit}:{PIN_PATH}").strip()
    if not FULL_SHA.fullmatch(pin):
        raise SystemExit(
            f"ERROR: {PIN_PATH} at {commit[:12]} must hold one full commit SHA, "
            f"found {pin!r}."
        )
    return pin


def previous_release(releases_file: Path, release_tag: str | None) -> str:
    """The tag of the release published most recently before this one.

    `releases_file` is `gh release list --json tagName,publishedAt,isDraft`.
    Publication order, not this repository's history, decides: v0.2.0.10 was
    tagged on a release branch, not on main, and it is still the release
    players have. A tag whose release never published shipped nothing, so it
    is not a baseline.
    """
    try:
        releases = json.loads(releases_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"ERROR: cannot read the release list {releases_file}: {exc}")
    published = []
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get("isDraft") is not False:
            continue
        tag, when = release.get("tagName"), release.get("publishedAt")
        try:
            published.append((datetime.fromisoformat(when.replace("Z", "+00:00")), str(tag)))
        except (AttributeError, ValueError):
            raise SystemExit(
                f"ERROR: {releases_file} lists release {tag!r} without a readable "
                f"publishedAt ({when!r}), so it cannot be ordered."
            )
    published.sort(key=lambda release: release[0], reverse=True)
    tags = [tag for _, tag in published]
    if release_tag in tags:
        # Rebuilding a published release compares it with the one before it.
        tags = tags[tags.index(release_tag) + 1:]
    if not tags:
        raise SystemExit(
            f"ERROR: {releases_file} lists no published release before "
            f"{release_tag or 'this one'}. Expected the output of gh release list "
            "--json tagName,publishedAt,isDraft; an empty list is not evidence "
            "that nothing shipped, so this refuses to pass."
        )
    return tags[0]


def rollback_trailers(repo: Path, base: str, head: str):
    """Rollback trailers in base..head, as (commit, value), and the commits
    whose message has the line somewhere git does not read as a trailer.

    Only git's trailer block counts, the final paragraph of a message, where
    Co-Authored-By goes. A commit body that merely documents the override,
    example SHA included, allows nothing.
    """
    log = git(repo, "log", f"--format=%x1e%H%x1f%(trailers:key={TRAILER},valueonly,unfold)"
                           "%x1f%B", f"{base}..{head}")
    trailers, misplaced = [], []
    for record in log.split("\x1e")[1:]:
        commit, _, rest = record.partition("\x1f")
        values, _, message = rest.partition("\x1f")
        trailers.extend((commit, value.strip()) for value in values.splitlines())
        if not values and TRAILER_LINE.search(message):
            misplaced.append(commit)
    return trailers, misplaced


def honored_rollback(fork: Fork, new: str, trailers: list[tuple[str, str]]):
    """The first rollback trailer the new pin satisfies, and why the others fail."""
    refused = []
    for commit, text in trailers:
        target, reason = (text.split(None, 1) + ["", ""])[:2]
        if not FORK_COMMIT.fullmatch(target):
            refused.append(f"{commit[:12]}: {text!r} does not start with a fork commit")
            continue
        if not reason:
            refused.append(f"{commit[:12]}: {text!r} gives no reason")
            continue
        resolved = fork.resolve(target.lower())
        if resolved is None or not fork.is_ancestor(resolved, new):
            refused.append(f"{commit[:12]}: the new pin does not contain {target}")
            continue
        return (commit, resolved, reason), refused
    return None, refused


def check(fork: Fork, repo: Path, base: str, head: str, old: str | None,
          new: str, base_label: str) -> int:
    if old is None:
        print(f"{PIN_PATH} does not exist at {base_label}; there is no previous pin to compare.")
        return 0
    if old == new:
        print("The pin is unchanged.")
        return 0
    old_known = fork.fetch(old)
    if old_known and fork.is_ancestor(old, new):
        print(f"OK: the new pin contains the previous pin and adds "
              f"{fork.count(f'{old}..{new}')} fork commit(s).")
        return 0

    if old_known:
        dropped = fork.count(f"{new}..{old}")
        problem = (f"The new pin drops {dropped} fork commit(s) that the previous pin has:\n"
                   + "\n".join(f"  {line}" for line in fork.subjects(f"{new}..{old}", SHOW_DROPPED)))
        if dropped > SHOW_DROPPED:
            problem += f"\n  ... and {dropped - SHOW_DROPPED} more"
    else:
        problem = (f"The previous pin {old} is no longer in {fork.url}, so nothing "
                   "shows that the new pin contains it.")

    trailers, misplaced = rollback_trailers(repo, base, head)
    allowed, refused = honored_rollback(fork, new, trailers)
    refused += [f"{commit[:12]}: the {TRAILER} line is not in the message's final "
                "trailer paragraph, so git does not read it as a trailer"
                for commit in misplaced]
    if allowed is not None:
        commit, target, reason = allowed
        message = (f"The new pin does not contain the previous pin. Commit {commit[:12]} "
                   f"allows the rollback to {target[:12]}: {reason}")
        print(f"WARNING: {message}\n{problem}")
        annotate("warning", "BBLauncher pin rolled back", message)
        return 0

    sys.stdout.flush()  # keep the pins above the error in a CI log
    sys.stderr.write(
        f"ERROR: the new BBLauncher-AP pin does not contain the previous pin.\n"
        f"{problem}\n"
        "v0.2.0.9 and v0.2.0.10 shipped a move like this (c054fca, #520) and lost\n"
        "the fork's shadPS4 IPC START fix. If this is an accident, pin a fork\n"
        "commit that contains the previous pin: normally fork main's head, after\n"
        "the missing work is merged into fork main. If the rollback is\n"
        "deliberate, add this trailer to the final paragraph of the message of\n"
        "a commit that changes the pin, next to any Co-Authored-By line:\n\n"
        f"    {TRAILER}: {new[:12]} <why the older fork ships>\n"
    )
    if refused:
        sys.stderr.write("Rollback trailers that do not allow this pin:\n"
                         + "".join(f"  {line}\n" for line in refused))
    annotate("error", "BBLauncher pin moves backwards",
             f"The new pin {new[:12]} does not contain the previous pin {old[:12]}. "
             "See the job log for the dropped fork commits and the rollback trailer.")
    return 1


def report_fork_main(fork: Fork, new: str) -> None:
    fork_main = fork.resolve(FORK_MAIN)
    if fork_main is None:
        print(f"WARNING: {fork.url} has no main branch to compare the pin with.")
        return
    if new == fork_main:
        print("Fork main is at the new pin.")
    elif fork.is_ancestor(new, fork_main):
        print(f"Fork main ({fork_main[:12]}) is {fork.count(f'{new}..{fork_main}')} "
              "commit(s) ahead of the new pin.")
    else:
        message = (f"The new pin {new[:12]} is not on fork main ({fork_main[:12]}). The "
                   "pin normally follows fork main's head; merge the work into fork main "
                   "and pin that, unless shipping an unmerged fork commit is deliberate.")
        print(f"WARNING: {message}")
        annotate("warning", "BBLauncher pin is not on fork main", message)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    previous = parser.add_mutually_exclusive_group(required=True)
    previous.add_argument("--base", metavar="REV",
                          help="read the previous pin at REV, e.g. a pull request's base")
    previous.add_argument("--previous-release", metavar="RELEASES_JSON", type=Path,
                          help="read the previous pin at the most recently published "
                               "release in this file, the output of gh release list "
                               "--json tagName,publishedAt,isDraft")
    parser.add_argument("--head", default="HEAD", metavar="REV",
                        help="read the new pin at REV (default: HEAD)")
    parser.add_argument("--release-tag", metavar="TAG",
                        help="the tag being released; never its own baseline")
    parser.add_argument("--repo", type=Path, default=REPO,
                        help=argparse.SUPPRESS)  # test seam only
    parser.add_argument("--fork", default=FORK_URL,
                        help=argparse.SUPPRESS)  # test seam only
    args = parser.parse_args(argv)
    if args.release_tag and not args.previous_release:
        parser.error("--release-tag needs --previous-release")

    repo = args.repo.resolve()
    refuse_shallow(repo)
    head = resolve_commit(repo, args.head)
    if args.previous_release:
        base_label = previous_release(args.previous_release, args.release_tag)
        base = resolve_commit(repo, f"refs/tags/{base_label}")
    else:
        base_label = args.base
        base = resolve_commit(repo, base_label)
        if FULL_SHA.fullmatch(base_label):
            base_label = base_label[:12]
    old = read_pin(repo, base)
    new = read_pin(repo, head)
    if new is None:
        raise SystemExit(f"ERROR: {PIN_PATH} does not exist at {args.head}.")

    print(f"previous pin: {old or '(none)'}  ({PIN_PATH} at {base_label})")
    print(f"new pin:      {new}  ({PIN_PATH} at {args.head})")
    with tempfile.TemporaryDirectory(prefix="bblauncher-pin-") as scratch:
        fork = Fork(args.fork, Path(scratch))
        if not fork.fetch(new):
            raise SystemExit(
                f"ERROR: the new pin {new} is not a commit in {args.fork}. A release "
                "cannot build a fork commit that does not exist."
            )
        status = check(fork, repo, base, head, old, new, base_label)
        report_fork_main(fork, new)
    return status


if __name__ == "__main__":
    sys.exit(main())
