"""Preserve native tool diagnostics across frozen Python process boundaries."""
from __future__ import annotations

import os
import subprocess
import sys


def run_native(command, *, check=True, capture_output=False, text=True):
    # A windowed frozen executable may have Python streams supplied by its
    # parent without inheritable OS handles. Capture the native child's output
    # explicitly and replay it through Python so the parent log receives it.
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    result = subprocess.run(command, check=False, capture_output=True, stdin=subprocess.DEVNULL,
                            text=text, encoding='utf-8' if text else None,
                            errors='replace' if text else None, **options)
    if not capture_output or result.returncode:
        for output, stream in ((result.stdout, sys.stdout), (result.stderr, sys.stderr)):
            if output:
                if isinstance(output, bytes):
                    output = output.decode('utf-8', errors='replace')
                print(output, end='' if output.endswith('\n') else '\n', file=stream, flush=True)
    if check:
        result.check_returncode()
    return result
