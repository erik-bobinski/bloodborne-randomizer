"""Keep an invisible transformation body loaded before pairing its health."""
from __future__ import annotations


def loaded_phase_health(body: str, primary: int, phase: int) -> str:
    """Preserve visibility; gate co-op HP correction and combat on both bodies.

    Character visibility and backread are separate engine states. A hidden
    actor still needs a loaded HP pool to receive referred damage. Do not
    enable its model here: the transformation event owns that transition.
    """
    replacements = (
        (f"    SetCharacterAIState({phase}, Disabled);",
         f"    SetCharacterAIState({phase}, Disabled);\n"
         f"    SetCharacterBackreadState({phase}, false);\n"
         f"    SetCharacterDefaultBackreadState({phase}, Enabled);"),
        ("    GotoIf(L1, NumberOfCoopClients() == 0);",
         f"    WaitFor(CharacterBackreadStatus({primary}) && CharacterBackreadStatus({phase}));\n"
         "    GotoIf(L1, NumberOfCoopClients() == 0);"),
        (f"    CreateReferredDamagePair({primary}, {phase});",
         f"    SetCharacterInvincibility({phase}, Disabled);\n"
         f"    CreateReferredDamagePair({primary}, {phase});"),
    )
    for old, new in replacements:
        if body.count(old) != 1:
            raise ValueError("linked phase health requires one reviewed startup/co-op/pair witness")
        body = body.replace(old, new)
    return body


def loaded_proxy_health(body: str, proxy: int) -> str:
    """Keep a shared health proxy available before scaling or enabling combat.

    A later clone may remain unloaded until its emergence. Only the persistent
    health target must be present when either source's damage pair is created.
    """
    replacements = (
        (f"    SetCharacterGravity({proxy}, Disabled);",
         f"    SetCharacterBackreadState({proxy}, false);\n"
         f"    SetCharacterDefaultBackreadState({proxy}, Enabled);\n"
         f"    SetNetworkUpdateRate({proxy}, true, CharacterUpdateFrequency.AlwaysUpdate);\n"
         f"    SetCharacterGravity({proxy}, Disabled);"),
        ("    GotoIf(L1, NumberOfCoopClients() == 0);",
         f"    WaitFor(CharacterBackreadStatus({proxy}));\n"
         "    GotoIf(L1, NumberOfCoopClients() == 0);"),
    )
    for old, new in replacements:
        if body.count(old) != 1:
            raise ValueError("shared proxy health requires one reviewed startup/co-op witness")
        body = body.replace(old, new)
    return body
