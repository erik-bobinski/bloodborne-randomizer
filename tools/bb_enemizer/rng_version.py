"""Ordinary placement RNG compatibility, independent of the manifest schema."""
from __future__ import annotations

import hashlib
import random

LEGACY_RNG_VERSION = "legacy-v1"
SLOT_RNG_VERSION = "slot-v2"
RNG_VERSIONS = (LEGACY_RNG_VERSION, SLOT_RNG_VERSION)


def validate_rng_version(value: object) -> str:
    if not isinstance(value, str) or value not in RNG_VERSIONS:
        raise ValueError(f"unsupported enemizer RNG version {value!r}; expected {RNG_VERSIONS}")
    return value


def request_rng_version(request: dict) -> str:
    # Missing is the original algorithm, including pre-version seed requests.
    return validate_rng_version(request.get("enemizer_rng_version", LEGACY_RNG_VERSION))


def slot_rng(seed: str, logical_key: str, domain: str) -> random.Random:
    """Length-framed UTF-8 components prevent delimiter/Unicode ambiguities.

    Family and variant selection have distinct domains. Only the canonical
    logical placement identity participates, never traversal order or its
    alternate-state copies. Candidate-pool changes can still change choices.
    """
    digest = hashlib.sha256()
    for component in ("bb-enemizer", SLOT_RNG_VERSION, domain, seed, logical_key):
        encoded = component.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return random.Random(int.from_bytes(digest.digest(), "big"))
