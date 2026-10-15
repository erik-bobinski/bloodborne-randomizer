"""Keep transplanted Living Failures completion owned by aggregate health."""
from __future__ import annotations

import re

from .boss_canary import event_blocks
from .one_reborn_donor import _replace_events


def describe_completion(plan: dict) -> None:
    plan['boss_contract']['terminal_policy'] = (
        'destination rewards and progression retained; individual deaths do not '
        'complete the encounter; completion waits for the aggregate-zero cleanup flag')


def guard_completion(arena, original: str, patched: str) -> tuple[str, tuple[dict, ...]]:
    """Bind destination death observers to the source's aggregate-zero signal.

    The receiving primary is a respawning individual, not the health owner.
    Slot zero of the authored death-cleanup event completes only after the
    referred-health proxy reaches zero. Its event flag is therefore the combat
    completion witness, including for destinations with a compound terminal.
    """
    before, after = event_blocks(original), event_blocks(patched)
    pairs = set(re.findall(rf'CreateReferredDamagePair\({arena.actor}, (\d+)\);', patched))
    if len(pairs) != 1:
        raise ValueError('Living Failures requires one referred aggregate health owner')
    proxy = int(pairs.pop())
    candidates = [eid for eid, body in after.items()
                  if eid not in before and 'function(chrEntityId)' in body
                  and f'WaitFor(HPRatio({proxy}) == 0);' in body
                  and 'ForceCharacterDeath(chrEntityId, true);' in body]
    if len(candidates) != 1:
        raise ValueError('Living Failures requires one aggregate-zero cleanup event')
    bridge = candidates[0]
    call = f'$InitializeEvent(0, {bridge}, {arena.actor});'
    if after[0].count(call) != 1:
        raise ValueError('Living Failures aggregate cleanup lacks primary slot zero')
    death, complete = f'CharacterDead({arena.actor})', f'EventFlag({bridge})'
    edits, terminals = {}, ()
    terminal = after[arena.completion_event]
    if death in terminal:
        if terminal.count(death) != 1 or terminal != before[arena.completion_event]:
            raise ValueError('Living Failures destination completion predicate drift')
        edits[arena.completion_event] = terminal.replace(death, complete)
        terminals = ({'event_id': arena.completion_event, 'original_actor': arena.actor,
                      'bridge_event_id': bridge},)
    # Destination helper terminals and sound cleanup must also observe the
    # aggregate. Retain individual-death checks inside donor combat counters.
    for eid, body in after.items():
        wait = f'WaitFor({death});'
        if eid != arena.completion_event and wait in body:
            edits[eid] = body.replace(wait, f'WaitFor({complete});')
    if not edits:
        raise ValueError('Living Failures has no destination death observers')
    return _replace_events(patched, edits), terminals
