"""Fresh-attempt Ludwig body handoff without the source arena's underfloor stash."""


def _once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError('Ludwig handoff source witness drift')
    return text.replace(old, new, 1)


def fresh_health(text: str) -> str:
    """Keep the paired pool resident but invisible at the arena anchor.

    The live Shadows test showed full HP after re-enabling the second body.
    Keep it enabled; hide the two display groups authored by NPC 451001.
    Each attempt clears the phase graph, so the source's saved
    phase shortcut is inappropriate here: only the handoff may reveal phase 2.
    """
    text = _once(text, '    SetCharacterAIState(3400801, Disabled);\n',
        '    SetCharacterAIState(3400801, Disabled);\n'
        '    ChangeCharacterEnableState(3400801, Enabled);\n'
        '    ChangeCharacterDispmask(3400801, 1, OFF);\n'
        '    ChangeCharacterDispmask(3400801, 11, OFF);\n'
        '    SetCharacterBackreadState(3400801, false);\n'
        '    SetCharacterDefaultBackreadState(3400801, Enabled);\n'
        '    SetCharacterGravity(3400801, Disabled);\n')
    text = _once(text, '    CreateReferredDamagePair(3400800, 3400801);',
        '    WaitFor(CharacterBackreadStatus(3400800) && CharacterBackreadStatus(3400801));\n'
        '    SetCharacterInvincibility(3400801, Disabled);\n'
        '    CreateReferredDamagePair(3400800, 3400801);')
    begin = text.index('    if (!EventFlag(13404825)) {', text.index('L4:'))
    end = text.index('    CreatePlaylog(', begin)
    text = text[:begin] + (
        '    SetCharacterAIState(3400800, Enabled);\n'
        '    SetNetworkUpdateRate(3400800, true, CharacterUpdateFrequency.AlwaysUpdate);\n'
        '    SetNetworkUpdateRate(3400801, true, CharacterUpdateFrequency.AlwaysUpdate);\n'
        '    DisplayBossHealthBar(Enabled, 3400800, 0, 451000);\n'
    ) + text[end:]
    return text


def fresh_transition(text: str) -> str:
    text = _once(text,
        '    if (ThisEvent()) {\n'
        '        ChangeCharacterEnableState(3400800, Disabled);\n'
        '        EndEvent();\n'
        '    }\n', '')
    text = _once(text,
        '    WaitFor(CharacterType(10000, TargetType.Alive) && EventFlag(13404824));',
        '    WaitFor(CharacterType(10000, TargetType.Alive) && EventFlag(13404824));\n'
        '    WaitFor(CharacterBackreadStatus(3400800) && CharacterBackreadStatus(3400801) && '
        'HPRatio(3400800) > 0 && HPRatio(3400800) < 0.5);')
    # A warp is a request. Keep its source alive/loaded through a frame and
    # update the target before issuing it, rather than hiding the source in
    # the same frame while the target is still NoUpdate.
    text = _once(text,
        '    WarpCharacterAndCopyFloor(3400801, TargetEntityType.Character, 3400800, -1, 3400800);\n'
        '    ChangeCharacterEnableState(3400801, Enabled);\n',
        '    SetNetworkUpdateRate(3400801, true, CharacterUpdateFrequency.AlwaysUpdate);\n'
        '    WarpCharacterAndCopyFloor(3400801, TargetEntityType.Character, 3400800, -1, 3400800);\n'
        '    WaitFixedTimeFrames(1);\n'
        '    ChangeCharacterDispmask(3400801, 1, ON);\n'
        '    ChangeCharacterDispmask(3400801, 11, ON);\n')
    return text
