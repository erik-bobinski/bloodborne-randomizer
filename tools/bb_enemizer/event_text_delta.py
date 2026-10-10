"""Apply authored line edits to a pinned, locally supplied original event.

Copy operations contain zero-based half-open line ranges, never game text.
Literal operations contain only replacement lines authored by the mod.
"""
from __future__ import annotations

import hashlib
from collections.abc import Sequence


def apply_event_text_delta(original: str, source_sha256: str,
                           operations: Sequence[tuple[int, int] | str],
                           output_sha256: str) -> str:
    if hashlib.sha256(original.encode("utf-8")).hexdigest() != source_sha256:
        raise ValueError("Original event text does not match the pinned source")
    source_lines = original.split("\n")
    output_lines: list[str] = []
    for operation in operations:
        if isinstance(operation, str):
            if "\n" in operation or "\r" in operation:
                raise ValueError("An authored event edit must be one line")
            output_lines.append(operation)
        elif (isinstance(operation, tuple) and len(operation) == 2
              and all(type(value) is int for value in operation)
              and 0 <= operation[0] < operation[1] <= len(source_lines)):
            output_lines.extend(source_lines[operation[0]:operation[1]])
        else:
            raise ValueError("Invalid original event line reference")
    output = "\n".join(output_lines)
    if hashlib.sha256(output.encode("utf-8")).hexdigest() != output_sha256:
        raise ValueError("Reconstructed event text does not match the pinned output")
    return output
