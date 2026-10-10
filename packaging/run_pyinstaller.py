"""Freeze with the selected Python and Windows paths, not ambient tool DLLs."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


def build_environment(environment, prefix: Path, base_prefix: Path):
    result = {key: value for key, value in environment.items()
              if key.upper() not in ("PATH", "PYTHONPATH", "PYTHONHOME")}
    windows = Path(next(value for key, value in result.items() if key.upper() == "SYSTEMROOT"))
    paths = []
    for root in (prefix, base_prefix):
        paths.extend((root, root / "DLLs", root / "Scripts"))
    paths.extend((windows / "System32", windows))
    result["PATH"] = os.pathsep.join(dict.fromkeys(str(path.resolve()) for path in paths))
    # The selected executable already identifies its interpreter. Ambient
    # Python overrides can import unrelated build helpers or native packages.
    return result


def main():
    if sys.platform != "win32":
        raise SystemExit("This freezer wrapper is for the Windows package builders")
    environment = build_environment(os.environ, Path(sys.prefix), Path(sys.base_prefix))
    return subprocess.call([sys.executable, "-m", "PyInstaller", *sys.argv[1:]], env=environment)


if __name__ == "__main__":
    raise SystemExit(main())
