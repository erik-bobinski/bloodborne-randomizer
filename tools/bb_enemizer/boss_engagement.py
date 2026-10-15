"""Source-pinned entry corrections for donors in Paarl's long receiving arena."""
import hashlib
from .boss_canary import event_blocks, parse_events
from .boss_activation import arena_entry_predicate

SOURCE_PINS = {
    12301702: '374db59c960671a66ac7afdd712cc0576d03a554ec7ca3d74f0902799bfd517d',
    12304730: 'a31229b0a44d29decd6daff6120c28e8d6e00e5bfe0f3517551bbcf00e9acffa',
}
LOAD_GUARDED_DONORS = frozenset({
    'abhorrent-beast', 'beast-possessed-soul', 'bloodletting-beast',
    'headless-bloodletting-beast', 'keeper-of-old-lords', 'pthumerian-descendant',
    'pthumerian-elder', 'undead-giant', 'watchdog-of-the-old-lords', 'father-gascoigne',
})


def correct_paarl_receiver_entry(arena, package, original: str, patched: str) -> str:
    if arena.key != 'darkbeast-paarl' or package.key == 'darkbeast-paarl':
        return patched
    before, after = event_blocks(original), event_blocks(patched)
    for eid, digest in SOURCE_PINS.items():
        if hashlib.sha256(before[eid].encode()).hexdigest() != digest:
            raise ValueError('Paarl donor entry source drift')
    edits = {}
    entry = after[12301702]
    distance = 'EntityInRadiusOfEntity(2300810, 10000, 16)'
    if entry.count(distance) != 1:
        raise ValueError('Paarl donor first-entry distance witness drift')
    # Use the native inside-fog crossing, latched after entry. The music box
    # includes exterior approach space and must not release donor combat.
    edits[12301702] = entry.replace(distance,
        '(' + arena_entry_predicate(arena.key) + ')', 1)
    fog = after[12304730]
    motion = 'RotateCharacter(2300810, 10000, 3008, false);'
    if fog.count(motion) != 1:
        raise ValueError('Paarl donor fog-turn witness drift')
    # Animationless rotation (-1, false) is witnessed by original Ebrietas
    # activation event 12421802. Preserve turning toward the player, but do
    # not force Paarl's c5080 animation onto the donor's model.
    edits[12304730] = fog.replace(motion,
        'RotateCharacter(2300810, 10000, -1, false);', 1)
    if package.key in LOAD_GUARDED_DONORS:
        health = after[12304702]
        disable = '    SetCharacterAIState(2300810, Disabled);'
        enable = '    SetCharacterAIState(2300810, Enabled);'
        if health.count(disable) != 1 or health.count(enable) != 1:
            raise ValueError('Paarl donor health AI lifecycle drift')
        health = health.replace(disable,
            '    SetCharacterBackreadState(2300810, false);\n'
            '    SetCharacterDefaultBackreadState(2300810, Enabled);\n'
            '    WaitFor(CharacterBackreadStatus(2300810));\n' + disable, 1)
        health = health.replace(enable,
            '    WaitFor(CharacterBackreadStatus(2300810));\n' + enable, 1)
        edits[12304702] = health
    lines = patched.splitlines()
    for event in reversed(parse_events(patched)):
        if event.event_id in edits:
            lines[event.first_line-1:event.last_line] = edits[event.event_id].splitlines()
    return '\n'.join(lines)+'\n'
