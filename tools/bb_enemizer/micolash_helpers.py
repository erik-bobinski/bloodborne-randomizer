"""Retire Micolash's immortal chase puppets when another boss owns the arena."""
import hashlib

from .boss_canary import event_blocks

PUPPET_EVENT = 12604890
SOURCE_SHA256 = 'e093d152acef8a4ec290e3d086f6159c1f4fb4c8648f2d602776fde9b9f10bb5'


def retire_chase_puppets(arena_key: str, original: str, patched: str) -> str:
    if arena_key != 'micolash':
        return patched
    source = event_blocks(original).get(PUPPET_EVENT, '')
    if hashlib.sha256(source.encode()).hexdigest() != SOURCE_SHA256:
        raise ValueError('Micolash chase puppet controller provenance changed')
    current = event_blocks(patched).get(PUPPET_EVENT, '')
    if current != source:
        raise ValueError('Micolash chase puppet controller already modified')
    # Keep the original parameterized initializer slots. They identify only
    # the sixteen chase puppets, leaving ordinary map enemies and Wet Nurse's
    # encounter untouched. Disable the actors on every map load, before entry.
    replacement = '''$Event(12604890, Default, function(chrEntityId, unused_eventFlagId, unused_eventFlagId2) {
    SetCharacterAIState(chrEntityId, Disabled);
    SetCharacterImmortality(chrEntityId, Disabled);
    SetCharacterInvincibility(chrEntityId, Disabled);
    ChangeCharacterEnableState(chrEntityId, Disabled);
});'''
    normalized = '\n'.join(patched.splitlines()) + '\n'
    if normalized.count(current) != 1:
        raise ValueError('Micolash chase puppet controller is not unique')
    return normalized.replace(current, replacement, 1)
