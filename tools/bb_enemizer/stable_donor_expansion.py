"""Shared canonical combat payload for explicitly registered receiver ports.

No routes are registered here. A receiving adapter owns the destination lifecycle.
"""
from dataclasses import dataclass
from pathlib import Path
from .boss_contracts import ArenaContract, CLERIC_ARENA

BUNDLE = Path(__file__).resolve().parents[2] / 'research/bb_inputs.db'


@dataclass(frozen=True)
class CanonicalStablePayload:
    donor_key: str
    arena_key: str
    original: str
    patched: str
    native_plan: dict
    canonical_arena: ArenaContract = CLERIC_ARENA
    canonical_source_state_bindings: tuple[tuple[str, str], ...] = (
        ('00', '00'), ('01', '01'), ('11', '11'))
