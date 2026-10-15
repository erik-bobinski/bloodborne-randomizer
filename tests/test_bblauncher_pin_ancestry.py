"""The BBLauncher-AP pin only moves forward (tools/check_bblauncher_pin.py).

c054fca moved packaging/bblauncher-ref.txt from a fork commit that had the
shadPS4 IPC START fix (fork #7) to an older fork main that did not, and
v0.2.0.9 and v0.2.0.10 shipped a black screen (#520). These tests build a
synthetic fork with the same shape -- a stacked branch whose fix fork main
never received -- and a synthetic bb-archipelago whose pin moves across it,
then run the check against both. Nothing touches the network or the real
fork: the synthetic fork is served over file:// with the partial-clone and
fetch-by-id settings GitHub offers, so the check takes the path it takes in CI.
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.check_bblauncher_pin import PIN_PATH, TRAILER, main

# The Archipelago integration job copies this suite into _ap without .github.
ROOT = next(path for path in Path(__file__).resolve().parents
            if (path / ".github/workflows/release.yaml").is_file())


def git(cwd: Path, *args: str, stdin: str = "") -> str:
    # Bytes in and out: Windows text mode would write CRLF into a tree entry.
    result = subprocess.run(["git", *args], cwd=cwd, input=stdin.encode("utf-8"),
                            capture_output=True)
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {result.stderr.decode(errors='replace')}")
    return result.stdout.decode("utf-8").strip()


class GitFixture(unittest.TestCase):
    """A synthetic fork and a synthetic bb-archipelago, built once per class.

    Both are bare repositories written with plumbing, so a test states the
    history it needs in a few lines and no working tree is involved.
    """

    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="bblauncher-pin-test-")
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name)
        config = cls.root / "gitconfig"
        config.write_text("", encoding="utf-8")
        # Neither the user's nor the system's git configuration may reach the
        # fixture: signing, hooks or another default branch would change it.
        environment = mock.patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(config),
            "GIT_AUTHOR_NAME": "Fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "Fixture",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_TERMINAL_PROMPT": "0",
        })
        environment.start()
        cls.addClassCleanup(environment.stop)
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                     "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GITHUB_ACTIONS"):
            os.environ.pop(name, None)
        cls.fork = cls.build_fork(cls.root / "fork.git")
        cls.bb = cls.root / "bb.git"
        git(cls.root, "init", "--quiet", "--bare", "--initial-branch=main", str(cls.bb))
        cls.trees = {None: git(cls.bb, "mktree")}

    @classmethod
    def build_fork(cls, path: Path) -> SimpleNamespace:
        git(cls.root, "init", "--quiet", "--bare", "--initial-branch=main", str(path))
        # What GitHub offers: partial clones and fetching a reachable commit by id.
        git(path, "config", "uploadpack.allowFilter", "true")
        git(path, "config", "uploadpack.allowReachableSHA1InWant", "true")
        empty = git(path, "mktree")

        def commit(message: str, *parents: str) -> str:
            return git(path, "commit-tree", empty, "-m", message,
                       *[arg for parent in parents for arg in ("-p", parent)])

        fork = SimpleNamespace(url=path.as_uri())
        fork.shared = commit("Expose the good boss pool in the AP launcher", commit("Fork root"))
        # The stacked branch: fork #7's fix, then the commit c054fca moved away from.
        fork.fix = commit("Allow one IPC game start for the owned emulator process", fork.shared)
        fork.stacked = commit("Add the opt-in No Winter Lanterns control", fork.fix)
        # Fork main without the stacked branch: c054fca's new pin.
        fork.behind = commit("Fork main moves on without the stacked branch", fork.shared)
        fork.behind2 = commit("Fork main moves on again", fork.behind)
        # The stacked branch reaches fork main: the shape of #521's pin.
        fork.merged = commit("Merge the stacked branch into fork main", fork.behind2, fork.stacked)
        fork.main = commit("Fork main after the merge", fork.merged)
        fork.side = commit("An experiment off fork main", fork.merged)
        # Only a pull request ref reaches this, and it is not that ref's tip.
        fork.pull = commit("A commit only a pull request reaches", fork.merged)
        for ref, target in (("refs/heads/main", fork.main),
                            ("refs/heads/stack", fork.stacked),
                            ("refs/heads/side", fork.side),
                            ("refs/pull/9/head", commit("The pull request's head", fork.pull))):
            git(path, "update-ref", ref, target)
        return fork

    def tree(self, pin: str | None) -> str:
        if pin not in self.trees:
            folder, name = PIN_PATH.split("/")
            blob = git(self.bb, "hash-object", "-w", "--stdin", stdin=f"{pin}\n")
            inner = git(self.bb, "mktree", stdin=f"100644 blob {blob}\t{name}\n")
            self.trees[pin] = git(self.bb, "mktree", stdin=f"040000 tree {inner}\t{folder}\n")
        return self.trees[pin]

    def commit(self, pin: str | None, parent: str | None = None,
               message: str = "Change the BBLauncher pin", tag: str | None = None) -> str:
        """A bb-archipelago commit whose packaging/bblauncher-ref.txt holds pin
        (or that has no such file, for None)."""
        sha = git(self.bb, "commit-tree", self.tree(pin), "-m", message,
                  *(("-p", parent) if parent else ()))
        if tag:
            git(self.bb, "tag", tag, sha)
        return sha

    def arguments(self, *args: str) -> list[str]:
        return [*args, "--repo", str(self.bb), "--fork", self.fork.url]

    def check(self, *args: str) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(self.arguments(*args))
        return code, out.getvalue() + err.getvalue()

    def refused(self, *args: str) -> str:
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            main(self.arguments(*args))
        return str(caught.exception)


class PinDirection(GitFixture):
    def test_a_forward_move_passes_and_reports_fork_main(self):
        base = self.commit(self.fork.shared)
        code, output = self.check("--base", base, "--head", self.commit(self.fork.merged, base))
        self.assertEqual(0, code, output)
        self.assertIn("OK: the new pin contains the previous pin and adds 5 fork commit(s).", output)
        self.assertIn(f"Fork main ({self.fork.main[:12]}) is 1 commit(s) ahead of the new pin.",
                      output)

    def test_the_c054fca_move_fails_and_names_the_fix_it_drops(self):
        base = self.commit(self.fork.stacked)
        code, output = self.check("--base", base, "--head", self.commit(self.fork.behind, base))
        self.assertEqual(1, code, output)
        self.assertIn("ERROR: the new BBLauncher-AP pin does not contain the previous pin.", output)
        self.assertIn("drops 2 fork commit(s) that the previous pin has:", output)
        self.assertIn(f"{self.fork.fix[:12]} Allow one IPC game start for the owned emulator "
                      "process", output)
        self.assertIn(f"{self.fork.stacked[:12]} Add the opt-in No Winter Lanterns control", output)
        # The way out is spelled out, with the new pin filled in.
        self.assertIn(f"{TRAILER}: {self.fork.behind[:12]} <why the older fork ships>", output)

    def test_the_521_repin_onto_the_merged_fork_main_passes(self):
        base = self.commit(self.fork.behind)
        code, output = self.check("--base", base, "--head", self.commit(self.fork.merged, base))
        self.assertEqual(0, code, output)
        self.assertIn("adds 4 fork commit(s)", output)

    def test_a_move_back_along_fork_main_fails(self):
        base = self.commit(self.fork.merged)
        code, output = self.check("--base", base, "--head", self.commit(self.fork.behind, base))
        self.assertEqual(1, code, output)
        self.assertIn("drops 4 fork commit(s)", output)

    def test_an_unchanged_pin_passes(self):
        base = self.commit(self.fork.merged)
        head = self.commit(self.fork.merged, base, message="Touch the build script")
        code, output = self.check("--base", base, "--head", head)
        self.assertEqual(0, code, output)
        self.assertIn("The pin is unchanged.", output)

    def test_the_first_pin_has_nothing_to_compare_with(self):
        base = self.commit(None)
        code, output = self.check("--base", base, "--head", self.commit(self.fork.merged, base))
        self.assertEqual(0, code, output)
        self.assertIn("there is no previous pin to compare", output)

    def test_a_commit_only_a_pull_request_reaches_is_fetched_with_its_history(self):
        # The clone brings branches; this pin hides behind a pull ref's tip.
        base = self.commit(self.fork.shared)
        code, output = self.check("--base", base, "--head", self.commit(self.fork.pull, base))
        self.assertEqual(0, code, output)
        self.assertIn("OK: the new pin contains the previous pin and adds 6 fork commit(s).", output)

    def test_a_pin_off_fork_main_warns_without_failing(self):
        base = self.commit(self.fork.merged)
        code, output = self.check("--base", base, "--head", self.commit(self.fork.side, base))
        self.assertEqual(0, code, output)
        self.assertIn(f"WARNING: The new pin {self.fork.side[:12]} is not on fork main "
                      f"({self.fork.main[:12]}).", output)


class FailsClosed(GitFixture):
    def test_a_pin_the_fork_does_not_have(self):
        base = self.commit(self.fork.merged)
        message = self.refused("--base", base, "--head", self.commit("1" * 40, base))
        self.assertIn(f"the new pin {'1' * 40} is not a commit in", message)

    def test_a_pin_that_is_not_a_full_sha(self):
        base = self.commit(self.fork.merged)
        message = self.refused("--base", base, "--head", self.commit("main", base))
        self.assertIn("must hold one full commit SHA, found 'main'", message)

    def test_a_base_this_checkout_does_not_have(self):
        message = self.refused("--base", "f" * 40, "--head", self.commit(self.fork.merged))
        self.assertIn(f"{'f' * 40} is not a commit", message)

    def test_a_shallow_checkout(self):
        base = self.commit(self.fork.shared)
        head = self.commit(self.fork.merged, base)
        git(self.bb, "update-ref", "refs/heads/shallow-source", head)
        shallow = self.root / "shallow.git"
        git(self.root, "clone", "--quiet", "--bare", "--depth=1", "--branch=shallow-source",
            self.bb.as_uri(), str(shallow))
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            main(["--base", base, "--head", head, "--repo", str(shallow), "--fork", self.fork.url])
        self.assertIn("is a shallow clone", str(caught.exception))


class RollbackTrailer(GitFixture):
    def rolled_back(self, trailer: str, pin: str | None = None) -> tuple[str, str]:
        base = self.commit(self.fork.stacked)
        message = ("Roll BBLauncher-AP back\n\nFork #15 breaks the AP page.\n\n"
                   f"{trailer}\nCo-Authored-By: Fixture <fixture@example.invalid>\n")
        return base, self.commit(pin or self.fork.behind, base, message=message)

    def test_a_trailer_naming_the_new_pin_allows_the_rollback(self):
        base, head = self.rolled_back(f"{TRAILER}: {self.fork.behind[:10]} fork #15 breaks it")
        code, output = self.check("--base", base, "--head", head)
        self.assertEqual(0, code, output)
        self.assertIn(f"allows the rollback to {self.fork.behind[:12]}: fork #15 breaks it", output)
        # Allowed is not silent: the dropped commits are still listed.
        self.assertIn("Allow one IPC game start for the owned emulator process", output)

    def test_the_key_is_case_insensitive_like_any_git_trailer(self):
        base, head = self.rolled_back(f"{TRAILER.lower()}: {self.fork.behind} fork #15 breaks it")
        self.assertEqual(0, self.check("--base", base, "--head", head)[0])

    def test_a_later_forward_move_keeps_the_allowance(self):
        # A release compares across a whole cycle: roll back, then move on.
        base, rolled = self.rolled_back(f"{TRAILER}: {self.fork.behind} fork #15 breaks it")
        head = self.commit(self.fork.behind2, rolled)
        code, output = self.check("--base", base, "--head", head)
        self.assertEqual(0, code, output)

    def test_an_earlier_rollback_does_not_cover_an_unrelated_move(self):
        base, rolled = self.rolled_back(f"{TRAILER}: {self.fork.behind} fork #15 breaks it")
        head = self.commit(self.fork.fix, rolled)
        code, output = self.check("--base", base, "--head", head)
        self.assertEqual(1, code, output)
        self.assertIn(f"the new pin does not contain {self.fork.behind}", output)

    def test_a_trailer_needs_a_reason(self):
        base, head = self.rolled_back(f"{TRAILER}: {self.fork.behind}")
        code, output = self.check("--base", base, "--head", head)
        self.assertEqual(1, code, output)
        self.assertIn("gives no reason", output)

    def test_a_trailer_needs_the_fork_commit(self):
        base, head = self.rolled_back(f"{TRAILER}: fork #15 breaks the AP page")
        code, output = self.check("--base", base, "--head", head)
        self.assertEqual(1, code, output)
        self.assertIn("does not start with a fork commit", output)

    def test_a_trailer_before_the_base_does_not_count(self):
        base = self.commit(self.fork.stacked, message=(
            f"Pin the stacked fork\n\n{TRAILER}: {self.fork.behind} decided too early\n"))
        code, output = self.check("--base", base, "--head", self.commit(self.fork.behind, base))
        self.assertEqual(1, code, output)

    def test_a_line_in_the_body_is_documentation_not_a_decision(self):
        # A body that documents the override, real SHA included, allows nothing.
        base = self.commit(self.fork.stacked)
        head = self.commit(self.fork.behind, base, message=(
            "Document the rollback trailer\n\nWrite it like this:\n"
            f"{TRAILER}: {self.fork.behind} fork #15 breaks it\nand the check honors it.\n"))
        code, output = self.check("--base", base, "--head", head)
        self.assertEqual(1, code, output)
        self.assertIn("is not in the message's final trailer paragraph", output)


class PreviousRelease(GitFixture):
    def releases(self, *published: tuple[str, str | None, bool]) -> Path:
        path = self.root / f"{self.id()}.json"
        path.write_text(json.dumps([{"tagName": tag, "publishedAt": when, "isDraft": draft}
                                    for tag, when, draft in published]), encoding="utf-8")
        return path

    def test_the_baseline_is_the_latest_published_release_even_off_this_branch(self):
        # v0.2.0.10 was tagged on a release branch, not on main.
        first = self.commit(self.fork.stacked, tag="v1.0.0.1")
        self.commit(self.fork.behind, first, tag="v1.0.0.2")
        head = self.commit(self.fork.behind2, first)
        releases = self.releases(("v1.0.0.1", "2026-09-28T21:40:02Z", False),
                                 ("v1.0.0.2", "2026-10-05T02:10:26Z", False))
        code, output = self.check("--previous-release", str(releases),
                                  "--release-tag", "v1.0.0.3", "--head", head)
        self.assertEqual(0, code, output)
        self.assertIn(f"({PIN_PATH} at v1.0.0.2)", output)

    def test_a_tag_that_never_published_is_not_a_baseline(self):
        # Otherwise a release this check stopped would become the next baseline.
        first = self.commit(self.fork.stacked, tag="v2.0.0.1")
        stopped = self.commit(self.fork.behind, first, tag="v2.0.0.2")
        head = self.commit(self.fork.behind2, stopped)
        releases = self.releases(("v2.0.0.2", None, True),
                                 ("v2.0.0.1", "2026-09-28T21:40:02Z", False))
        code, output = self.check("--previous-release", str(releases),
                                  "--release-tag", "v2.0.0.3", "--head", head)
        self.assertEqual(1, code, output)
        self.assertIn(f"({PIN_PATH} at v2.0.0.1)", output)

    def test_rebuilding_a_published_release_compares_with_the_one_before_it(self):
        first = self.commit(self.fork.stacked, tag="v3.0.0.1")
        second = self.commit(self.fork.behind, first, tag="v3.0.0.2")
        releases = self.releases(("v3.0.0.2", "2026-10-01T04:59:27Z", False),
                                 ("v3.0.0.1", "2026-09-28T21:40:02Z", False))
        code, output = self.check("--previous-release", str(releases),
                                  "--release-tag", "v3.0.0.2", "--head", second)
        self.assertEqual(1, code, output)
        self.assertIn(f"({PIN_PATH} at v3.0.0.1)", output)

    def test_an_empty_release_list_fails_closed(self):
        message = self.refused("--previous-release", str(self.releases()),
                               "--head", self.commit(self.fork.merged))
        self.assertIn("lists no published release", message)

    def test_a_published_release_missing_from_the_checkout_fails_closed(self):
        releases = self.releases(("v9.9.9.9", "2026-10-05T02:10:26Z", False))
        message = self.refused("--previous-release", str(releases),
                               "--head", self.commit(self.fork.merged))
        self.assertIn("refs/tags/v9.9.9.9 is not a commit", message)


class GitHubAnnotations(GitFixture):
    def test_a_backwards_pin_annotates_an_error_on_the_pin_file(self):
        base = self.commit(self.fork.stacked)
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            code, output = self.check("--base", base, "--head", self.commit(self.fork.behind, base))
        self.assertEqual(1, code, output)
        self.assertIn(f"::error file={PIN_PATH},title=BBLauncher pin moves backwards::", output)

    def test_a_pin_off_fork_main_annotates_a_warning(self):
        base = self.commit(self.fork.merged)
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            code, output = self.check("--base", base, "--head", self.commit(self.fork.side, base))
        self.assertEqual(0, code, output)
        self.assertIn(f"::warning file={PIN_PATH},title=BBLauncher pin is not on fork main::",
                      output)


class Workflows(unittest.TestCase):
    @staticmethod
    def workflow(name: str) -> str:
        return (ROOT / ".github/workflows" / name).read_text(encoding="utf-8").replace("\r\n", "\n")

    @staticmethod
    def job(text: str, name: str) -> str:
        start = re.search(rf"^  {re.escape(name)}:\n", text, re.MULTILINE)
        if start is None:
            raise AssertionError(f"no job {name}")
        end = re.search(r"^  [a-z][\w-]*:\n", text[start.end():], re.MULTILINE)
        return text[start.start():start.end() + end.start() if end else len(text)]

    def test_pull_requests_compare_with_their_base_and_main_with_the_last_release(self):
        workflow = self.workflow("bblauncher-check.yaml")
        triggers = workflow.split("\njobs:")[0]
        # A change to the checker runs the checker, on pull requests and on main.
        self.assertEqual(2, triggers.count("- tools/check_bblauncher_pin.py\n"))
        job = self.job(workflow, "ancestry")
        self.assertIn("fetch-depth: 0", job)
        self.assertNotIn("--depth", job)
        self.assertIn("BASE_SHA: ${{ github.event.pull_request.base.sha }}", job)
        self.assertIn('python tools/check_bblauncher_pin.py --base "$BASE_SHA"', job)
        self.assertIn("--json tagName,publishedAt,isDraft", job)
        self.assertIn("--previous-release", job)

    def test_a_release_checks_the_pin_against_the_last_release_before_packaging(self):
        release = self.workflow("release.yaml")
        job = self.job(release, "bblauncher-pin")
        self.assertIn("fetch-depth: 0", job)
        self.assertNotIn("--depth", job)
        self.assertIn("--exclude-drafts", job)
        self.assertIn("--json tagName,publishedAt,isDraft", job)
        self.assertIn("--previous-release", job)
        self.assertIn('--release-tag "$tag"', job)
        # The package waits for it, and a scan-only rerun skips both alike.
        package = self.job(release, "package")
        self.assertIn("    needs: [bblauncher-pin, source-compliance]\n", package)
        condition = "if: ${{ github.event_name != 'workflow_dispatch' || !inputs.scan_only }}"
        self.assertIn(condition, job)
        self.assertIn(condition, package)


if __name__ == "__main__":
    unittest.main()
