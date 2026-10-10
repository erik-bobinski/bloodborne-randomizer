"""Native-parameter reference scaling for the nine pinned m29 boss donors.

These NPCs have no GameClearSpEffectID tier and are initialized with dungeon
depth scaling by their native runtime. A receiving story arena cannot inherit
that depth. Match its original encounter's effective NG health instead, and
normalize persistent attack/defense rates without changing move coefficients.
"""
from __future__ import annotations

import math

SOURCE_NPCS = (10305006, 210305016, 10216090, 10501006, 10504006,
               10750090, 10313090, 10509006, 10509010)
DESTINATION_NPCS = (500241,209000,508000,502000,512000,251000,271000,
                    805000,452000,450000,403000,451000,232000,551000,
                    6380,540000,454000,510000,212700,507000,210020,250080)
EFFECT_FIRST = 60300
EFFECT_LAST = EFFECT_FIRST + len(SOURCE_NPCS) * len(DESTINATION_NPCS) - 1
FIELDS = ('maxHpRate','physicsAttackPowerRate','physicsDiffenceRate')
STAT_FIELDS = ('maxHpRate',) + tuple(f'{e}AttackPowerRate' for e in ('physics','magic','fire','thunder')) + tuple(f'{e}DiffenceRate' for e in ('physics','magic','fire','thunder'))


def health_owners(npc):
    # Source-pinned original referred damage and multi-bar health graphs.
    if npc == 250080:
        # Celestial's primary HP omits its supporting-enemy pressure. A solo
        # chalice replacement uses nearby Ebrietas as its late-game reference.
        return (251000,)
    if npc == 403000:
        return (403050,)  # LF's total-health proxy, not one short-lived body.
    if npc == 212700:
        return (212700,212710,212720)
    if npc == 210020:
        return (210020,210020)
    return (npc,)


def persistent_rates(row, effects):
    rates = [1.]*9
    for slot in range(8):
        effect_id = int(row[f'spEffectID{slot}'])
        if effect_id < 0:
            continue
        effect = effects.get(effect_id)
        if effect is None:
            # The pinned original Moon Presence NPC has a dangling 71100
            # marker with no original SpEffectParam row: there is no stat
            # effect for the engine to apply. The writer verifies its absence.
            if int(row['ID']) == 540000 and slot == 7 and effect_id == 71100:
                continue
            raise ValueError(f'chalice scaling lacks native effect {effect_id}')
        values = [float(effect[f]) for f in STAT_FIELDS]
        if values == [1.]*9:
            continue
        if int(effect['spCategory']) != 0 or float(effect['effectEndurance']) != -1:
            raise ValueError('chalice scaling requires persistent category-0 native stat rates')
        if any(not math.isfinite(v) or v <= 0 for v in values):
            raise ValueError('chalice scaling has invalid native stat rate')
        rates = [a*b for a,b in zip(rates,values)]
    return tuple(rates)


def native_base_hp(npc, row):
    hp = float(row['hp'])
    if npc == 6380:
        if hp != 0:
            raise ValueError('Micolash native player-NPC HP provenance drift')
        # Original CharaInitParam6380 baseHp0/baseVit50, exactly the vitality
        # knot in CalcCorrectGraph100 stageMaxVal3=50 / stageMaxGrowVal3=1500.
        # The writer validates those original rows before accepting this.
        hp = 1500.
    if not math.isfinite(hp) or hp <= 0:
        raise ValueError('chalice reference must have positive native base HP')
    return hp


def normalization(source_npc, destination_npc, npcs, effects):
    if source_npc not in SOURCE_NPCS or destination_npc not in DESTINATION_NPCS:
        raise ValueError('chalice scaling needs reviewed donor and story reference NPCs')
    source = npcs[source_npc]
    if int(source['GameClearSpEffectID']) != -1:
        raise ValueError('chalice donor gained an unreviewed native NG tier')
    source_rates = persistent_rates(source,effects)
    owner_ids = health_owners(destination_npc)
    destination_hp = sum(native_base_hp(i,npcs[i])*persistent_rates(npcs[i],effects)[0]
                         for i in owner_ids)
    destination_rates = persistent_rates(npcs[owner_ids[0]],effects)
    source_hp = native_base_hp(source_npc,source)*source_rates[0]
    attack = tuple(destination_rates[i]/source_rates[i] for i in range(1,5))
    defense = tuple(destination_rates[i]/source_rates[i] for i in range(5,9))
    ratios = (destination_hp/source_hp,attack[0],defense[0])
    if any(not math.isfinite(v) or v <= 0 for v in ratios):
        raise ValueError('chalice normalization produced invalid ratio')
    effect = EFFECT_FIRST + SOURCE_NPCS.index(source_npc)*len(DESTINATION_NPCS) + DESTINATION_NPCS.index(destination_npc)
    return (tuple(round(v,6) for v in ratios),effect,owner_ids,
            tuple(round(v,6) for v in attack),tuple(round(v,6) for v in defense))
