"""Reviewed entry fixes required by the new variety ports."""
import hashlib
import re
from .boss_canary import event_blocks, parse_events
from .boss_activation import arena_entry_predicate

def correct_micolash_receiver_resume(arena, original: str, patched: str) -> str:
    if arena.key != 'micolash':
        return patched
    before, after = event_blocks(original), event_blocks(patched)
    eid = 12601852
    if hashlib.sha256(before[eid].encode()).hexdigest() != '1f584b3150d603147023e28cf6ad672b63c8ed4397b7d976e9e2017bfa397aef':
        raise ValueError('Micolash receiver entry source drift')
    body = after[eid]
    anchor = '    EndIf(ThisEvent());'
    if body.count(anchor) != 1:
        raise ValueError('Micolash receiver resume witness drift')
    # Entry is persistent, while donor readiness is reset on map load. Native
    # health restores start on resume; replacement health waits for readiness
    # first. Restore start from completed entry to break that dependency cycle.
    resume = ('    if (ThisEvent()) {\n'
              '        ChangeCharacterEnableState(2600850, Enabled);\n'
              '        SetEventFlag(12604850, ON);\n'
              '        EndEvent();\n'
              '    }')
    lines = patched.splitlines()
    for event in reversed(parse_events(patched)):
        if event.event_id == eid:
            lines[event.first_line-1:event.last_line] = body.replace(anchor, resume, 1).splitlines()
    return '\n'.join(lines) + '\n'

def correct_celestial_receiver_visibility(arena, original: str, patched: str) -> str:
    if arena.key != 'celestial-emissary':
        return patched
    before, after = event_blocks(original), event_blocks(patched)
    eid = 12424702
    if hashlib.sha256(before[eid].encode()).hexdigest() != 'b95fb234bbd7f7f9696b5352703a0efb8f965fdafde6860489b2e017fe7ccb4b':
        raise ValueError('Celestial receiver health source drift')
    body = after[eid]
    anchor = '    SetCharacterAIState(2420810, Enabled);'
    if body.count(anchor) != 1:
        raise ValueError('Celestial receiver primary AI witness drift')
    bars = list(re.finditer(r'(?m)^    DisplayBossHealthBar\(Enabled,[^\n]+', body))
    if bars and bars[0].start() < body.index(anchor):
        anchor = bars[0][0]
    release = ('    ChangeCharacterEnableState(2420810, Enabled);\n'
               '    SetCharacterBackreadState(2420810, false);\n'
               '    SetCharacterDefaultBackreadState(2420810, Enabled);\n'
               '    WaitFor(CharacterBackreadStatus(2420810));\n')
    lines = patched.splitlines()
    for event in reversed(parse_events(patched)):
        if event.event_id == eid:
            lines[event.first_line-1:event.last_line] = body.replace(anchor, release + anchor, 1).splitlines()
    return '\n'.join(lines) + '\n'

def correct_rom_receiver_entry(arena, original: str, patched: str) -> str:
    """Replacement startup can be invincible, so Rom's first-hit trigger deadlocks."""
    if arena.key != 'rom':
        return patched
    before, after = event_blocks(original), event_blocks(patched)
    eid = 13201802
    if hashlib.sha256(before[eid].encode()).hexdigest() != '9ac690a52a2c21af5b5469de792caab012a501463ae8728261636b49e34fc444':
        raise ValueError('Rom replacement entry source drift')
    body = after[eid]
    hit = 'HasDamageType(3200800, -1, DamageType.Unspecified)'
    predicate = '(' + arena_entry_predicate('rom') + ')'
    if body.count(hit) == 1:
        body = body.replace(hit, predicate, 1)
    elif body.count(predicate) != 1:
        raise ValueError('Rom replacement entry trigger drift')
    anchor = '    EndIf(ThisEvent());'
    if body.count(anchor) != 1:
        raise ValueError('Rom replacement resume witness drift')
    body = body.replace(anchor, '    if (ThisEvent()) {\n'
        '        SetEventFlag(13204800, ON);\n'
        '        EndEvent();\n'
        '    }', 1)
    lines = patched.splitlines()
    for event in reversed(parse_events(patched)):
        if event.event_id == eid:
            lines[event.first_line-1:event.last_line] = body.splitlines()
    return '\n'.join(lines) + '\n'
