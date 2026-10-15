"""Refuse attaching a validated candidate to a different remote commit."""
import argparse
import re
import subprocess


def check_tag(remote: str, tag: str, revision: str) -> None:
    if not re.fullmatch(r"standalone-v\d+\.\d+\.\d+(?:-rc\.\d+)?", tag):
        raise ValueError("expected a canonical standalone release tag")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("expected a full commit SHA")
    ref = "refs/tags/" + tag
    result = subprocess.run(["git", "ls-remote", "--exit-code", remote, ref, ref + "^{}"],
                            capture_output=True, text=True, timeout=60)
    if result.returncode == 2:
        # No matching tag: gh release create --target supplies the validated SHA.
        return
    result.check_returncode()  # Authentication/network errors are never absence.
    refs = {name: sha for sha, name in (line.split() for line in result.stdout.splitlines())}
    actual = refs.get(ref + "^{}", refs.get(ref))
    if actual != revision:
        raise ValueError(f"remote {tag} does not name the validated candidate commit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    check_tag(args.remote, args.tag, args.revision)
    print("Remote tag is absent or matches the validated candidate commit")


if __name__ == "__main__":
    main()
