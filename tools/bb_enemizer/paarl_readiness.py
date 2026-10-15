"""Load Paarl before his native startup and limb initialization instructions."""
from __future__ import annotations

import re
from .boss_canary import event_blocks, parse_events
from .boss_activation import ACTIVATION_POLICIES


def guard_paarl_readiness(arena, original: str, patched: str) -> str:
    before, after = event_blocks(original), event_blocks(patched)
    actor = ACTIVATION_POLICIES[arena.key].actor
    edits = {}
    health_count = phase_count = limb_count = wake_count = 0
    for eid, body in after.items():
        # BSB and native Paarl share a map. Only the replacement's changed
        # controllers are eligible; neighboring vanilla controllers stay intact.
        if before.get(eid) == body:
            continue
        if arena.key == 'vicar-amelia' and eid == ACTIVATION_POLICIES[arena.key].health_event:
            # Amelia's original post-entry animation would override Paarl's wake.
            motion = f"    ForceAnimationPlayback({actor}, 7002, false, false, false);"
            already_guarded = f"    SetCharacterDefaultBackreadState({actor}, Enabled);" in body
            if motion not in before[eid] or body.count(motion) not in (0, 1) or (motion not in body and not already_guarded):
                raise ValueError('Amelia post-entry animation witness drift')
            body = body.replace(motion + '\n', '', 1)
        if arena.key == 'mergos-wet-nurse' and f'ForceAnimationPlayback({actor}, 7001,' in body:
            enable_actor = f"    ChangeCharacterEnableState({actor}, Enabled);"
            wake = f"    ForceAnimationPlayback({actor}, 7001, false, false, false);"
            if body.count(enable_actor) != 1 or body.count(wake) != 1:
                raise ValueError('Paarl Wet Nurse activation witness drift')
            loaded_wake = f"    WaitFor(CharacterBackreadStatus({actor}));\n" + wake
            if (enable_actor + '\n' + wake not in body
                    and enable_actor + '\n' + loaded_wake not in body):
                body = body.replace(enable_actor + '\n', '', 1).replace(wake, enable_actor + '\n' + wake, 1)
        disable = f"    SetCharacterAIState({actor}, Disabled);"
        enable = f"    SetCharacterAIState({actor}, Enabled);"
        if disable in body and enable in body:
            if body.count(disable) != 1 or body.count(enable) != 1:
                raise ValueError('Paarl health controller initialization drift')
            health_count += 1
            initialization = disable + '\n' + (
                f"    SetCharacterBackreadState({actor}, false);\n"
                f"    SetCharacterDefaultBackreadState({actor}, Enabled);\n"
                f"    SetNetworkUpdateRate({actor}, true, CharacterUpdateFrequency.AlwaysUpdate);\n"
                f"    SetCharacterGravity({actor}, Enabled);\n"
                f"    SetCharacterMaphits({actor}, false);")
            if initialization not in body:
                body = body.replace(disable, initialization, 1)
            loaded_enable = f"    WaitFor(CharacterBackreadStatus({actor}));\n" + enable
            if loaded_enable not in body:
                body = body.replace(enable, loaded_enable, 1)
        lines = body.splitlines()
        output = []
        guarded_limb = False
        for line in lines:
            phase = f"RequestCharacterAICommand({actor}, 2, 1);" in line
            limb = f"CreateNPCPart({actor}," in line and not guarded_limb
            intro = bool(re.search(rf'ForceAnimationPlayback\({actor}, 700[01],', line))
            # Preserve the native pre-combat limb initialization and co-op HP
            # scaling order. A combat-start gate here would change that order.
            if phase or limb or intro:
                indent = line[:len(line)-len(line.lstrip())]
                wait = f"{indent}WaitFor(CharacterBackreadStatus({actor}));"
                if not output or output[-1] != wait:
                    output.append(wait)
                phase_count += int(phase)
                limb_count += int(limb)
                guarded_limb = guarded_limb or limb
                if intro:
                    wake_count += 1
            output.append(line)
        updated = '\n'.join(output)
        if updated != after[eid]:
            edits[eid] = updated
    if (health_count, phase_count, limb_count) != (1, 1, 1) or wake_count < 1:
        raise ValueError(f'Paarl startup controller coverage drift: '
                         f'{health_count}/{phase_count}/{limb_count}/{wake_count}')
    lines = patched.splitlines()
    for event in reversed(parse_events(patched)):
        if event.event_id in edits:
            lines[event.first_line-1:event.last_line] = edits[event.event_id].splitlines()
    return '\n'.join(lines) + '\n'
