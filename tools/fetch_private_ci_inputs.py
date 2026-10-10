"""Restore reviewed research inputs from an owner-provided, private HTTPS ZIP.

The archive URL and its SHA-256 are supplied as Forgejo secrets. Only the six
manifested files are accepted; the archive, URL, and input bytes are never
printed or uploaded. This runs only in a disposable private CI container.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "research/private-inputs-manifest.json"
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.restore_private_inputs import restore


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise ValueError("private input URL redirected")


def fetch() -> int:
    url = os.environ.get("BB_PRIVATE_INPUTS_ZIP_URL", "")
    digest = os.environ.get("BB_PRIVATE_INPUTS_ZIP_SHA256", "")
    if not url or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        raise ValueError("private CI input URL and SHA-256 must be configured")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("private CI input URL must be HTTPS without embedded credentials")
    expected = {row["path"]: row for row in json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]}
    with tempfile.TemporaryDirectory(prefix="bb-private-ci-") as directory:
        staging = Path(directory)
        archive = staging / "inputs.zip"
        hasher = hashlib.sha256()
        count = 0
        with build_opener(NoRedirect).open(url, timeout=60) as response, archive.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > MAX_ARCHIVE_BYTES:
                    raise ValueError("private CI archive exceeds size limit")
                hasher.update(chunk)
                output.write(chunk)
        if hasher.hexdigest().lower() != digest.lower():
            raise ValueError("private CI archive digest mismatch")
        mirror = staging / "mirror"
        with zipfile.ZipFile(archive) as bundle:
            infos = bundle.infolist()
            if len(infos) != len(expected) or {info.filename for info in infos} != set(expected):
                raise ValueError("private CI archive does not match reviewed manifest paths")
            for info in infos:
                row = expected[info.filename]
                if info.is_dir() or info.file_size != row["size"] or (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("private CI archive member type or size mismatch")
                raw = bundle.read(info)
                if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                    raise ValueError("private CI archive member digest mismatch")
                target = mirror / info.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
        return restore(ROOT, mirror, MANIFEST)


if __name__ == "__main__":
    try:
        restored = fetch()
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
        raise SystemExit("Private CI inputs unavailable or invalid; inspect the owner-provided URL, archive, and SHA-256") from None
    print(f"Verified and restored {restored} private research inputs in the disposable runner")
