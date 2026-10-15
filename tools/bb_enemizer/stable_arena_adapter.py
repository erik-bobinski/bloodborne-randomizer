"""Source-backed receiving arena dispatch for stable combat packages.

Each receiver keeps its own completion, fog, co-op and helper lifecycle.
This registry never treats a successful build as a geometry or playtest claim.
"""
from __future__ import annotations

from importlib import import_module

from .boss_contracts import ARENAS, actor_addition_requirements, contract_capability, patch_contract_swap, plan_contract_swap
from .encounter_recipes import EncounterRecipe

# Explicit names: no numeric map-prefix inference.
_RECEIVERS = {
    "father-gascoigne": ("gascoigne", "GASCOIGNE"),
    "laurence": ("laurence", "LAURENCE"),
    "ludwig": ("ludwig", "LUDWIG"),
    "orphan-of-kos": ("orphan", "ORPHAN"),
    "martyr-logarius": ("logarius", "LOGARIUS"),
    "lady-maria": ("maria", "MARIA"),
    "gehrman": ("gehrman", "GEHRMAN"),
    "moon-presence": ("moon", "MOON"),
    "micolash": ("micolash", "MICOLASH"),
    "celestial-emissary": ("celestial", "CELESTIAL"),
}
_BASE = {arena.key: arena for arena in ARENAS}

def _receiver(key):
    if key not in _RECEIVERS:
        raise ValueError(f"no source-backed stable receiver for {key}")
    stem, constant = _RECEIVERS[key]
    module = import_module(f"{__package__}.{stem}_arena_contract")
    suffix = "celestial_emissary" if stem == "celestial" else stem
    return (getattr(module, constant + "_ARENA_CONTRACT"),
            getattr(module, "patch_portable_donor_at_" + suffix),
            getattr(module, "native_plan_portable_donor_at_" + suffix))

def receiving_arena(key):
    return _BASE[key] if key in _BASE else _receiver(key)[0]

def patch_stable_package(arena_key, donor, destination, donor_source):
    if arena_key == donor.key:
        raise ValueError("native identity belongs to vanilla control")
    if arena_key in _BASE:
        arena = _BASE[arena_key]
        capability = contract_capability(arena, donor)
        if capability is None:
            raise ValueError(f"no complete stable receiver for {arena_key} <- {donor.key}")
        return patch_contract_swap(arena, donor, destination, donor_source,
            allow_materialized_actor_additions=capability.requires_actor_additions)
    return _receiver(arena_key)[1](destination, donor, donor_source)

def plan_stable_package(arena_key, donor, slots, npcs, effects, seed):
    if arena_key == donor.key:
        raise ValueError("native identity belongs to vanilla control")
    if arena_key in _BASE:
        return plan_contract_swap(_BASE[arena_key], donor, slots, npcs, effects, seed)
    return _receiver(arena_key)[2](donor, slots, npcs, effects, seed)

def stable_package_recipe(arena_key, donor):
    arena = receiving_arena(arena_key)
    return EncounterRecipe(arena, donor, "stable-source-pinned-receiver-v1",
        lambda destination, source: patch_stable_package(arena_key, donor, destination, source),
        lambda slots, npcs, effects, seed: plan_stable_package(arena_key, donor, slots, npcs, effects, seed),
        lambda slots: actor_addition_requirements(arena, donor, slots))

# The remaining receivers have a pinned, independently reviewed specialization
# which supplies their destination retirement and progression boundary.
import copy
import hashlib
import re
from dataclasses import replace, asdict
from functools import cache
from pathlib import Path
from tools.bb_inputs import read_blob, read_prefix
from .boss_contracts import CLERIC_ARENA, BSB_PACKAGE, CLERIC_PACKAGE, AMYGDALA_PACKAGE, EBRIETAS_PACKAGE, _amygdala_wake_after_entry, _ebrietas_pre_damage_guard, _ebrietas_wake_after_damage
from .boss_canary import event_blocks
from .gascoigne_arena_contract import _replace_events, _remap, _noop
from .model import Archetype, Swap, slot_placement
from .scaling import plan_scaling

BUNDLE=Path(__file__).resolve().parents[2]/'research/bb_inputs.db'
_EXTRA = {
    'rom': ('m32_00_00_00.emevd.dcx.js',3200800,Archetype('c5100',510000,510000,334233600),2,13201800,13204800,13204802,13204803,13204804,13201802,32,0),
    'the-one-reborn': ('m28_00_00_00.emevd.dcx.js',2800800,Archetype('c5070',507000,0,6553600),2,12801800,12804800,12804802,12804803,12804804,12801802,28,0),
    'living-failures': ('m35_00_00_00.emevd.dcx.js',3500851,Archetype('c4030',403000,403000,0),1,13501850,13504858,13504852,13504853,13504854,13501851,35,0),
    'mergos-wet-nurse': ('m26_00_00_00.emevd.dcx.js',2600800,Archetype('c5510',551000,551000,0),1,12601800,12604800,12604802,12604803,12604804,12601802,26,0),
    'shadows-of-yharnam': ('m27_00_00_00.emevd.dcx.js',2700800,Archetype('c2120',212700,212700,0),2,12701800,12704800,12704802,12704803,12704804,12701802,27,0),
    'witch-of-hemwick': ('m22_00_00_00.emevd.dcx.js',2200800,Archetype('c2100',210020,210020,0),1,12201800,12204800,12204802,12204803,12204804,12201802,22,0),
}
_original_receiving_arena=receiving_arena

def receiving_arena(key):
    if key not in _EXTRA:return _original_receiving_arena(key)
    f,a,arch,count,terminal,start,health,music,camera,entry,mapid,sub=_EXTRA[key]
    return replace(CLERIC_ARENA,key=key,event_file=f,map_prefix=f[:7],actor=a,archetype=arch,
        destination_count=count,completion_event=terminal,start_flag=start,health_bar_event=health,
        music_event=music,lockcam_event=camera,activation_event=entry,lockcam_map=mapid,lockcam_subarea=sub)

ALL_RECEIVER_KEYS=(*_BASE,*_RECEIVERS,*_EXTRA)
# Separate allocations for sibling encounters sharing the same native flag bank.
_RECEIVER_OFFSETS={
    'cleric-beast':104,'blood-starved-beast':32,'darkbeast-paarl':224,
    'vicar-amelia':104,'amygdala':32,'ebrietas':32,'father-gascoigne':224,
    'laurence':32,'ludwig':224,'orphan-of-kos':104,'martyr-logarius':32,
    'lady-maria':288,'gehrman':32,'moon-presence':224,'micolash':32,
    'celestial-emissary':224,'rom':104,'the-one-reborn':32,'living-failures':464,
    'mergos-wet-nurse':224,'shadows-of-yharnam':32,'witch-of-hemwick':32,
}
_RECEIVER_WINDOW=96

@cache
def _text(event_file):
    return read_blob(BUNDLE,'event/'+event_file).decode('utf-8-sig')

@cache
def _original_literals():
    return frozenset(int(x) for prefix in ('event/','mined/')
        for b in read_prefix(BUNDLE,prefix).values()
        for x in re.findall(rb'(?<![\w])-?\d+(?![\w])',b))

def _recipient_only_plan(key,slots):
    """Validate native receiving Parts without requiring an unused dummy donor.

    Rom and One Reborn originally gained their receiving closure through m29
    specialization. Only that closure is used here; m29 actor/model/source
    bindings and its scaling plan are never part of this plan.
    """
    arena=receiving_arena(key)
    targets=sorted((row for row in slots if row.entity_id==arena.actor and
        row.map_name.startswith(arena.map_prefix)),key=lambda row:row.map_name)
    if (len(targets)!=arena.destination_count or any(row.dummy or row.talk_id or
        row.archetype!=arena.archetype for row in targets)):
        raise ValueError('stable receiver native primary roster drift')
    retained=[]
    if key=='rom':
        from . import ebrietas_rom_contract as rom
        if {row.map_name for row in targets}!=set(rom.ROM_STATES):
            raise ValueError('Rom native receiving states drift')
        for state in rom.ROM_STATES:
            specs=[(3200200+i,rom.SPIDER_ARCHETYPE,None,rom.ROM_SPIDER_PINS[state][i],
                'retain_native_part_disabled_alive_until_destination_completion') for i in range(30)]
            specs.extend((3200801,arch,part,rom.POSTBOSS_PINS[state][part],
                'retain_native_post_defeat_actor_unchanged') for part,arch in rom.POSTBOSS_ARCHETYPES.items())
            for entity,arch,part,fingerprint,policy in specs:
                rows=[row for row in slots if row.map_name==state and row.entity_id==entity and
                    row.archetype==arch and (part is None or row.part_name==part)]
                if len(rows)!=1:raise ValueError('Rom native retained helper drift')
                row=rows[0]
                retained.append({'map':state,'part':row.part_name,'entity_id':entity,
                    'archetype':asdict(arch),'source_provenance':rom._pin(fingerprint),
                    'source_initialization':rom._initialization(),'policy':policy})
    elif key=='the-one-reborn':
        from . import rom_one_reborn_contract as one
        if {row.map_name for row in targets}!=set(one.STATES) or any(row.collision_name!='h000100' for row in targets):
            raise ValueError('One Reborn native receiving states or collision drift')
        for state in one.STATES:
            for entity in (one.PRIMARY,*one.RETAINED):
                witness=one.ACTOR_WITNESSES[state][entity]
                rows=[row for row in slots if row.map_name==state and row.entity_id==entity]
                if (len(rows)!=1 or rows[0].part_name!=witness['part'] or
                    asdict(rows[0].archetype)!=witness['archetype'] or rows[0].dummy or rows[0].talk_id):
                    raise ValueError('One Reborn native retained roster drift')
                row=rows[0]
                if entity==one.PRIMARY:continue
                retained.append({'map':state,'part':row.part_name,'entity_id':entity,
                    'archetype':asdict(row.archetype),'source_provenance':{'format':'bb-boss-actor-pin-v1','part_sha256':witness['sha256']},
                    'source_initialization':copy.deepcopy(witness['initialization']),
                    'policy':'disabled; original proxy killed after replacement death'})
    else:raise ValueError('recipient-only closure lacks a reviewed arena')
    swap=Swap(targets[0].logical_key,[row.key for row in targets],
        {row.key:row.archetype for row in targets},arena.archetype,arena.archetype,
        destinations={row.key:slot_placement(row) for row in targets})
    return {'swaps':[swap.json()],'boss_contract':{'retained_destination_helpers':retained}}


def _baseline_uncached(key,destination,slots=None,npcs=None,effects=None,seed='stable-receiver'):
    """Reuse source-pinned retirement, never reuse the baseline donor combat."""
    if key not in _EXTRA:
        donor=CLERIC_PACKAGE if key=='blood-starved-beast' else BSB_PACKAGE
        source=_text(donor.event_file)
        return (patch_stable_package(key,donor,destination,source),
            plan_stable_package(key,donor,slots,npcs,effects,seed) if slots is not None else None)
    if key=='rom':
        from . import chalice_rom as m
        from .chalice_humanoid_donors import DONORS
        donor=DONORS['keeper-of-old-lords'];source=_text(donor.event_file)
        return m.patch_rom(destination,source,donor),_recipient_only_plan(key,slots) if slots is not None else None
    if key=='the-one-reborn':
        from . import chalice_one_reborn as m
        source=_text(m.DONOR.event_file)
        return m.patch_one_reborn(destination,source),_recipient_only_plan(key,slots) if slots is not None else None
    if key=='living-failures':
        from . import bsb_living_failures_contract as m
        source=_text(BSB_PACKAGE.event_file)
        return m.patch_bsb_at_living_failures(destination,source),m.native_plan_bsb_at_living_failures(slots,npcs,effects,seed) if slots is not None else None
    if key=='mergos-wet-nurse':
        from . import bsb_wet_nurse_contract as m
        source=_text(BSB_PACKAGE.event_file)
        return m.patch_bsb_at_wet_nurse(destination,source),m.native_plan_bsb_at_wet_nurse(slots,npcs,effects,seed) if slots is not None else None
    if key=='shadows-of-yharnam':
        from . import one_reborn_shadows_contract as m
        source=_text('m28_00_00_00.emevd.dcx.js')
        return m.patch_one_reborn_at_shadows(destination,source),m.native_plan_one_reborn_at_shadows(slots,npcs,effects,seed) if slots is not None else None
    from . import amelia_witch_contract as m
    source=_text('m24_00_00_00.emevd.dcx.js')
    return m.patch_amelia_at_witch(destination,source),m.native_plan_amelia_at_witch(slots,npcs,effects,seed) if slots is not None else None


@cache
def _baseline_source(key,destination):
    return _baseline_uncached(key,destination)

def _baseline(key,destination,slots=None,npcs=None,effects=None,seed='stable-receiver'):
    if slots is None:return _baseline_source(key,destination)
    return _baseline_uncached(key,destination,slots,npcs,effects,seed)


def _canonical_mapping(arena,payload,destination):
    source_arena=getattr(payload,'canonical_arena',None) or CLERIC_ARENA
    original,patched=event_blocks(payload.original),event_blocks(payload.patched)
    if payload.arena_key!=source_arena.key or payload.original!=_text(source_arena.event_file):
        raise ValueError('canonical payload lacks its exact receiving source witness')
    mapping={source_arena.actor:arena.actor,source_arena.completion_event:arena.completion_event,
        source_arena.start_flag:arena.start_flag,source_arena.health_bar_event:arena.health_bar_event,
        source_arena.lockcam_event:arena.lockcam_event,source_arena.activation_event:arena.activation_event,
        source_arena.music_event:arena.music_event,(12414223 if source_arena.key=='cleric-beast' else int(str(source_arena.completion_event)[:3]+'04223')):arena.health_bar_event//1000*1000+223,
        12415400:arena.start_flag,source_arena.actor//10000*10000+10:arena.actor//10000*10000+10}
    # Reserve a full slot family for each added routine; slots are event flags.
    owned={0,source_arena.completion_event,source_arena.start_flag,source_arena.health_bar_event,source_arena.activation_event,source_arena.music_event,source_arena.lockcam_event,source_arena.co_op_entry_event}
    added=sorted((set(patched)-set(original)) | {eid for eid,body in patched.items() if eid in original and eid not in owned and body!=original[eid] and len(body.splitlines())>3})
    allocated=set(_original_literals())|set(map(int,re.findall(r'(?<![\w])-?\d+(?![\w])',destination)))
    base=arena.health_bar_event//1000*1000+_RECEIVER_OFFSETS[arena.key]
    window = 120 if payload.donor_key in ('rom', 'the-one-reborn') else _RECEIVER_WINDOW
    if window == 120:
        for key, offset in _RECEIVER_OFFSETS.items():
            other=receiving_arena(key)
            if key!=arena.key and other.health_bar_event//1000==arena.health_bar_event//1000:
                if max(base,other.health_bar_event//1000*1000+offset)<min(base+window,other.health_bar_event//1000*1000+offset+window):
                    raise ValueError('Rom flag window overlaps a sibling receiver')
    cursor=base
    for event in added:
        width = 8
        if payload.donor_key in ('ludwig', 'living-failures', 'shadows-of-yharnam', 'the-one-reborn', 'celestial-emissary', 'rom', 'witch-of-hemwick'):
            calls = re.findall(r'\$InitializeEvent\(\s*(\d+)\s*,\s*' + str(event) + r'(?:,|\))', patched[0])
            if not calls:
                from .shadows_orphan_contract import DEFAULT_IDS as shadows
                if payload.donor_key != 'shadows-of-yharnam' or event not in (shadows.distance_pair, shadows.distance_all):
                    raise ValueError('Compact group controller lacks a static initializer slot witness')
                # These two routines are dormant in the original donor too.
                # Preserve them without inventing initializer calls.
                width = 8
            else:
                width = max(int(slot) for slot in calls) + 1
            limit = 8
            if payload.donor_key == 'the-one-reborn':limit = 24
            if payload.donor_key == 'rom':limit = 30
            if payload.donor_key == 'celestial-emissary':
                from .celestial_donor import DEFAULT_ALLOCATION as celestial
                # Eight source cleanup calls use sparse slots through twelve.
                if event == celestial.generator_cleanup:
                    limit = 13
            if not 1 <= width <= limit:
                raise ValueError('Compact group controller slot family exceeds reviewed bounds')
        while any(cursor+i in allocated for i in range(width)):
            cursor+=width
        if cursor+width-1>=base+window:
            raise ValueError('stable receiver native event allocation exhausted')
        mapping[event]=cursor;allocated.update(range(cursor,cursor+width));cursor+=width
        if payload.donor_key == 'witch-of-hemwick':
            for slot in range(1,width):mapping[event+slot]=mapping[event]+slot
    # Allocate donor readiness/notification flags declared in canonical ctor or contract.
    all_text=payload.patched
    project_flags={int(x) for x in re.findall(r'(?:EventFlag|SetEventFlag)\((129\d{5}),',all_text)}
    project_flags|={int(x) for x in re.findall(r'(?:EventFlag|SetEventFlag)\((129\d{5})\)',all_text)}
    if payload.donor_key == 'father-gascoigne':
        from .gascoigne_donor import DEFAULT_GASCOIGNE_IDS
        project_flags.add(DEFAULT_GASCOIGNE_IDS.notification_flag)
    if payload.donor_key == 'bloodletting-beast':
        from .chalice_giant_bloodletting_donors import PART_VALUE_FLAG, PART_CHANGED_FLAG
        # The limb event passes these only as initializer arguments. Its
        # EventValueOperation uses ten contiguous bits, not one ordinary flag.
        project_flags.add(PART_CHANGED_FLAG)
        while any(cursor+i in allocated for i in range(10)):cursor+=1
        for i in range(10):mapping[PART_VALUE_FLAG+i]=cursor+i
        allocated.update(range(cursor,cursor+10));cursor+=10
    if payload.donor_key == 'micolash':
        from .micolash_donor import DEFAULT_IDS
        project_flags.update(DEFAULT_IDS.values())
    if payload.donor_key == 'mergos-wet-nurse':
        from .wet_nurse_donor import DEFAULT_ALLOCATION as nurse
        project_flags.add(nurse.notification_flag)
        # Range instructions require contiguous destination flags, including
        # flags appearing only as initializer operands or range endpoints.
        for first, count in ((nurse.warp_flag_first, 6), (nurse.support_flag_first, 4)):
            while any(cursor+i in allocated for i in range(count)):
                cursor += 1
            for i in range(count):
                mapping[first+i] = cursor+i
            allocated.update(range(cursor, cursor+count))
            cursor += count
    if payload.donor_key == 'ludwig':
        from .ludwig_donor import arena_ludwig_allocation
        project_flags.update(arena_ludwig_allocation(source_arena).values()[:-1])
    if payload.donor_key == 'shadows-of-yharnam':
        project_flags.add(12704808)
    if payload.donor_key == 'witch-of-hemwick':
        from .witch_amygdala_contract import DEFAULT_IDS as witch
        project_flags.update(witch.project_ids())
        for first,count in ((witch.visibility_flag_first,2),(witch.warp_flag_first,10),
                (witch.minion_count_flag,10),(witch.minion_status_first,3),
                (witch.generator_state_first,2),(witch.summon_permission_first,2)):
            while any(cursor+i in allocated for i in range(count)):cursor+=1
            for i in range(count):mapping[first+i]=cursor+i
            allocated.update(range(cursor,cursor+count));cursor+=count
    if payload.donor_key == 'the-one-reborn':
        from .one_reborn_donor import DEFAULT_ALLOCATION as one
        project_flags.update(one.values()[:-9])
        first = one.caster_count_flag
        while any(cursor+i in allocated for i in range(4)):
            cursor += 1
        for i in range(4):
            mapping[first+i] = cursor+i
        allocated.update(range(cursor,cursor+4))
        cursor += 4
    if payload.donor_key == 'living-failures':
        from .living_failures_laurence_contract import DEFAULT_IDS as failures
        project_flags.update((failures.phase_music_flag, failures.generator_enable_flag,
            failures.generator_phase_flag, failures.scheduler_active_flag))
        # Event-value counters and wave-selection ranges require contiguous bits.
        for first, count in ((failures.wave_flags_start, 6),
                (failures.combat_count_value, 3), (failures.support_count_value, 3)):
            while any(cursor+i in allocated for i in range(count)):
                cursor += 1
            for i in range(count):
                mapping[first+i] = cursor+i
            allocated.update(range(cursor, cursor+count))
            cursor += count
    for flag in sorted(project_flags-set(mapping)):
        while cursor in allocated:cursor+=1
        mapping[flag]=cursor;allocated.add(cursor);cursor+=1
    guard_width = 2 if payload.donor_key == 'rom' else 16
    while any(x in allocated for x in range(cursor,cursor+guard_width)):cursor+=guard_width
    ready,cleanup=cursor,cursor+(1 if payload.donor_key=='rom' else 8)
    if cursor+guard_width-1>=base+window:raise ValueError('stable receiver readiness allocation exhausted')
    return mapping,ready,cleanup


def _destination_cleanup(arena,baseline,original,event):
    """Extract only destination helper instructions from pinned lifecycle bodies."""
    changed=event_blocks(baseline)
    helper_lines=[]
    # Destination-only cleanup/terminal bridges are identified by actor roles;
    # imported donor actor ranges are never retained by this receiver.
    arena_prefix=str(arena.actor)[:3]
    witnesses=[]
    for eid,block in changed.items():
        if eid in original and eid!=arena.health_bar_event:continue
        for line in block.splitlines():
            match=re.match(r'\s*(?:ChangeCharacterEnableState|SetCharacterAIState|SetCharacterHPBarDisplay|SetCharacterGravity|SetCharacterInvincibility|SetCharacterImmortality)\((\d+),',line)
            if match and match[1].startswith(arena_prefix) and int(match[1])!=arena.actor:
                entity=int(match[1])
                helper_lines.extend([f'    ChangeCharacterEnableState({entity}, Disabled);',f'    SetCharacterAIState({entity}, Disabled);',f'    SetCharacterHPBarDisplay({entity}, Disabled);'])
            if re.match(r'\s*DeactivateGenerator\('+arena_prefix+r'\d+, Disabled\);',line):helper_lines.append(line)
    # Native terminal witnesses are explicit receiving semantics.
    if arena.key=='father-gascoigne':witnesses=[] # OR terminal observes primary; beast stays alive until completion.
    else:witnesses={'the-one-reborn':[2800803],'living-failures':[3500850],
        'mergos-wet-nurse':[2600802],'shadows-of-yharnam':[2700801,2700802],
        'witch-of-hemwick':[2200801],'celestial-emissary':[2420811]}.get(arena.key,[])
    # These native shadows require immortality release because retained helpers
    # must not die before the transplanted donor terminal has fired.
    initialization='\n'.join(dict.fromkeys(helper_lines))
    initialization+='\n'+ '\n'.join(f'    SetCharacterInvincibility({x}, Enabled);\n    SetCharacterImmortality({x}, Enabled);' for x in witnesses)
    deaths='\n'.join(f'    SetCharacterInvincibility({x}, Disabled);\n    SetCharacterImmortality({x}, Disabled);\n    ForceCharacterDeath({x}, false);' for x in witnesses)
    gascoigne='\n    WaitFor(EventFlag(12411800));\n    ForceCharacterDeath(2410811, false);' if arena.key=='father-gascoigne' else ''
    if arena.key=='micolash':
        initialization+='\n    SetEventFlag(72600301, OFF);'
        deaths+='\n    SetEventFlag(72600301, ON);'
    return f'$Event({event}, Default, function() {{\n{initialization}\n    EndIf(EventFlag({arena.completion_event}));\n    WaitFor(CharacterDead({arena.actor}));\n{deaths}{gascoigne}\n}});'


def patch_canonical_donor(arena_key,payload,destination):
    """Compose reviewed canonical combat into a source-pinned receiver."""
    source_arena=getattr(payload,'canonical_arena',None) or CLERIC_ARENA
    arena=receiving_arena(arena_key)
    if arena_key==payload.donor_key:raise ValueError('native identity belongs to control')
    if arena_key==source_arena.key:return payload.patched
    baseline,_=_baseline(arena_key,destination)
    original,base,canonical=event_blocks(destination),event_blocks(baseline),event_blocks(payload.patched)
    mapping,ready,cleanup=_canonical_mapping(arena,payload,destination)
    additions={mapping[e]:_remap(body,mapping) for e,body in canonical.items() if e in mapping and mapping[e]!=e and e not in {0,source_arena.completion_event,source_arena.health_bar_event,source_arena.activation_event,source_arena.music_event,source_arena.lockcam_event,source_arena.co_op_entry_event}}
    additions={eid:body.replace(f'SetLockcamSlotNumber({source_arena.lockcam_map}, {source_arena.lockcam_subarea},',f'SetLockcamSlotNumber({arena.lockcam_map}, {arena.lockcam_subarea},') for eid,body in additions.items()}
    if payload.donor_key == 'father-gascoigne':
        from .boss_activation import arena_entry_predicate
        from .gascoigne_donor import DEFAULT_GASCOIGNE_IDS
        eid = mapping[DEFAULT_GASCOIGNE_IDS.readiness_event]
        old = arena_entry_predicate(source_arena.key)
        if additions[eid].count(old) != 1:
            raise ValueError('Gascoigne canonical readiness lacks its pinned entry predicate')
        additions[eid] = additions[eid].replace(old, arena_entry_predicate(arena_key), 1)
    if payload.donor_key == 'ludwig':
        from .boss_activation import arena_entry_predicate
        from .ludwig_donor import arena_ludwig_allocation
        eid = mapping[arena_ludwig_allocation(source_arena).readiness_event]
        old = arena_entry_predicate(source_arena.key)
        if additions[eid].count(old) != 1:
            raise ValueError('Ludwig canonical readiness lacks its pinned entry predicate')
        additions[eid] = additions[eid].replace(old, arena_entry_predicate(arena_key), 1)
    # Retain recipient retirement/entry edits; discard the baseline donor routines.
    edits={e:b for e,b in base.items() if e in original and e!=0 and b!=original[e]}
    for eid in (*arena.phase_slots,arena.part_routine_event,arena.cloth_routine_event):
        if eid is not None and eid in original:edits[eid]=_noop(original[eid])
    for eid in (arena.activation_event,arena.co_op_entry_event):
        if eid not in original:continue
        body=edits.get(eid,original[eid])
        body=re.sub(rf'(?m)^\s*ForceAnimationPlayback\({arena.actor},[^\n]+\);\n?','',body)
        body=re.sub(rf'(?m)^\s*IssueShortWarpRequest\({arena.actor},[^\n]+\);\n?','',body)
        edits[eid]=body
    ctor='\n'.join(line for line in base[0].splitlines() if line in original[0].splitlines())
    canonical_original=event_blocks(payload.original)
    # Copy exact new initialization and reset statements, preserving source slots.
    calls=[line for line in canonical[0].splitlines() if line not in canonical_original[0].splitlines()
        and (re.search(r'\$InitializeEvent\(',line) or 'CreateBulletOwner(' in line or 'SetEventFlag(' in line)]
    for line in canonical[0].splitlines():
        match=re.search(r'\$InitializeEvent\([^,]+, (\d+)',line)
        if match and int(match[1]) in mapping and mapping[int(match[1])] in additions and line not in calls:calls.append(line)
    calls=[_remap(line,mapping) for line in calls]
    resets=[f'    SetEventFlag({ready}, OFF);',f'    SetEventFlag({arena.health_bar_event}, OFF);']
    resets.extend(line for line in calls if 'SetEventFlag(' in line)
    calls=[line for line in calls if 'SetEventFlag(' not in line]
    anchors=[line for line in ctor.splitlines() if re.search(r'\$InitializeEvent\([^,]+,\s*'+str(arena.health_bar_event)+r'(?:,|\))',line)]
    if len(anchors)!=1:raise ValueError('receiver lacks its unique native health initializer')
    ctor=ctor.replace(anchors[0],'\n'.join(dict.fromkeys(resets))+'\n'+anchors[0],1)
    ctor=ctor.rsplit('});',1)[0]+'\n'+'\n'.join(calls)+f'\n    $InitializeEvent(0, {ready});\n    $InitializeEvent(0, {cleanup});\n}});'
    if arena.key == 'rom' and payload.donor_key == 'amygdala':
        from .boss_activation import arena_entry_predicate
        body = edits.get(arena.activation_event, original[arena.activation_event])
        hit = 'HasDamageType(3200800, -1, DamageType.Unspecified)'
        if body.count(hit) != 1:
            raise ValueError('Amygdala at Rom lacks the pinned first-hit entry trigger')
        edits[arena.activation_event] = body.replace(hit, '(' + arena_entry_predicate('rom') + ')', 1)
    edits[0]=ctor
    health=_remap(canonical[source_arena.health_bar_event],mapping)
    # Destination-owned notification/telemetry are carried from its pinned
    # compatible health adapter, rather than changing reward or terminal bodies.
    for instruction in ('CreatePlaylog','StartTimeMeasurement'):
        dest_rows=re.findall(rf'(?m)^\s*{instruction}\([^\n]+\);',base[arena.health_bar_event])
        if len(dest_rows)!=1:raise ValueError(f'{arena.key} health lacks unique {instruction}')
        health,count=re.subn(rf'(?m)^\s*{instruction}\([^\n]+\);',lambda m:dest_rows[0],health)
        if count!=1:raise ValueError('canonical health lacks unique telemetry')
    health=health.replace('L4:\n','L4:\n    WaitFor(EventFlag('+str(ready)+'));\n',1)
    if f'WaitFor(EventFlag({ready}));' not in health:
        health=health.replace(f'    SetCharacterAIState({arena.actor}, Enabled);',f'    WaitFor(EventFlag({ready}));\n    SetCharacterAIState({arena.actor}, Enabled);',1)
    # Native arena readiness flags are retained from its proven receiver.
    local_writes=re.findall(r'(?m)^\s*SetEventFlag\((\d+), ON\);',base[arena.health_bar_event])
    for flag in dict.fromkeys(local_writes):
        if str(flag).startswith(str(arena.completion_event)[:3]) and f'SetEventFlag({flag}, ON);' not in health:
            health=health.replace('L0:\n',f'L0:\n    SetEventFlag({flag}, ON);\n',1)
    edits[arena.health_bar_event]=health
    camera=_remap(canonical[source_arena.lockcam_event],mapping)
    camera=camera.replace(f'SetLockcamSlotNumber({source_arena.lockcam_map}, {source_arena.lockcam_subarea},',f'SetLockcamSlotNumber({arena.lockcam_map}, {arena.lockcam_subarea},')
    edits[arena.lockcam_event]=camera
    # Keep the destination's sound IDs, room area and start ownership. Derive
    # only the donor phase witness from its already reviewed Cleric music.
    music=base[arena.music_event]
    donor_music=canonical[source_arena.music_event]
    witnesses=re.findall(rf'(?:CharacterHasEventMessage\({source_arena.actor}, \d+\)|EventFlag\(129\d{{5}}\))',donor_music)
    if payload.donor_key == 'father-gascoigne':
        from .gascoigne_donor import DEFAULT_GASCOIGNE_IDS
        witnesses = [f'EventFlag({DEFAULT_GASCOIGNE_IDS.phase_event})']
    if payload.donor_key == 'micolash':
        from .micolash_donor import DEFAULT_IDS
        witnesses = [f'EventFlag({DEFAULT_IDS.phase_marker_flag})']
    if payload.donor_key == 'mergos-wet-nurse':
        from .wet_nurse_donor import DEFAULT_ALLOCATION as nurse
        witnesses = [f'HPRatio({nurse.proxy_entity}) < 0.7']
    if payload.donor_key == 'ludwig':
        from .ludwig_donor import arena_ludwig_allocation
        witnesses = [f'EventFlag({arena_ludwig_allocation(source_arena).phase_24})']
    if payload.donor_key == 'shadows-of-yharnam':
        witnesses = ['EventFlag(12704808)']
    if payload.donor_key == 'witch-of-hemwick':
        witnesses = [f'(CharacterHPValue({source_arena.actor}) == 1 || CharacterHPValue(980800) == 1)']
    witness=_remap(witnesses[-1],mapping) if witnesses else f'CharacterHPValue({arena.actor}) < 0'
    music=re.sub(rf'CharacterHasEventMessage\({arena.actor}, \d+\)',lambda m:witness,music)
    # Baseline BSB's model-only event phase flags must not survive.
    baseline_new=set(base)-set(original)
    music=re.sub(r'EventFlag\((\d+)\)',lambda m:witness if int(m[1]) in baseline_new else m[0],music)
    if payload.donor_key == 'witch-of-hemwick' and arena.key in ('cleric-beast','darkbeast-paarl'):
        flag=12414707 if arena.key=='cleric-beast' else 12304715
        old=f'chrFlagArea &= EventFlag({flag});'
        if music.count(old)!=1:raise ValueError('Witch native receiver music phase witness drift')
        music=music.replace(old,f'chrFlagArea &= {witness};',1)
    if payload.donor_key == 'living-failures' and arena.key == 'darkbeast-paarl':
        # Paarl's retained music switches on its native limb controller's
        # completion flag, rather than an added baseline phase event.
        native_phase = 'chrFlagArea &= EventFlag(12304715);'
        if music.count(native_phase) != 1:
            raise ValueError('Living Failures/Paarl native music phase witness drift')
        music = music.replace(native_phase, f'chrFlagArea &= {witness};', 1)
    edits[arena.music_event]=music
    pre,post='',''
    if payload.donor_key=='amygdala':
        pre=f'    ForceAnimationPlayback({arena.actor}, 7003, true, false, false);\n'
        post=_amygdala_wake_after_entry(arena)
    elif payload.donor_key=='ebrietas':
        pre=_ebrietas_pre_damage_guard(arena)
        post=_ebrietas_wake_after_damage(arena)
    elif payload.donor_key=='celestial-emissary':
        from .celestial_donor import _source_activation_parts, _direct_mapping, DEFAULT_ALLOCATION, EVENT_FILE
        native_activation=event_blocks(_text(EVENT_FILE))[12421702]
        before,after=_source_activation_parts(native_activation,_direct_mapping(source_arena,DEFAULT_ALLOCATION))
        pre=_remap(before,mapping)+'\n'
        post=_remap(after,mapping)+'\n'
    else:
        # Only donor-authored animation instructions surviving canonical entry
        # normalization are carried; Gehrman/Orphan intentionally have none.
        rows=re.findall(rf'(?m)^\s*ForceAnimationPlayback\({source_arena.actor},[^\n]+\);',canonical[source_arena.activation_event])
        post='\n'.join(_remap(row,mapping) for row in rows)+'\n'
    added_flags=[line for line in canonical[source_arena.activation_event].splitlines()
        if 'SetEventFlag(' in line and line not in canonical_original[source_arena.activation_event].splitlines()]
    post+='\n'.join(_remap(line,mapping) for line in added_flags)+'\n'
    # Celestial entry hides the primary; its original portable activation
    # restores visibility. Canonical packages must preserve that receiving
    # lifecycle explicitly even when their source activation never hides them.
    visible = (f'    ChangeCharacterEnableState({arena.actor}, Enabled);\n'
               if arena.key == 'celestial-emissary' else '')
    additions[ready]=f'$Event({ready}, Default, function() {{\n    EndIf(EventFlag({arena.completion_event}));\n    SetCharacterAIState({arena.actor}, Disabled);\n{pre}    WaitFor(EventFlag({arena.start_flag}));\n{visible}{post}}});'
    additions[cleanup]=_destination_cleanup(arena,baseline,original,cleanup)
    output=_replace_events(destination,edits).rstrip()+'\n\n'+'\n\n'.join(additions.values())+'\n'
    final=event_blocks(output)
    if final[arena.completion_event]!=original[arena.completion_event]:raise ValueError('stable receiver changed progression')
    if set(final)!=set(original)|set(additions):raise ValueError('stable receiver event identity drift')
    return output

def plan_canonical_donor(arena_key,payload,slots,npcs,effects,seed):
    """Recompute recipient scaling while retaining every donor native pin."""
    if arena_key==payload.donor_key:raise ValueError('native identity belongs to control')
    if not payload.native_plan:raise ValueError('canonical donor native plan is required')
    source_arena=getattr(payload,'canonical_arena',None) or CLERIC_ARENA
    if arena_key==source_arena.key:return copy.deepcopy(payload.native_plan)
    arena=receiving_arena(arena_key)
    destination=_text(arena.event_file)
    _,baseline=_baseline(arena_key,destination,slots,npcs,effects,seed)
    template=payload.native_plan
    target_keys=baseline['swaps'][0]['destination_keys']
    by_key={slot.key:slot for slot in slots}
    destinations=[by_key[key] for key in target_keys]
    if any(row.entity_id!=arena.actor for row in destinations):raise ValueError('stable recipient primary role drift')
    target_archetype=Archetype(**template['swaps'][0]['target'])
    swap=Swap(destinations[0].logical_key,target_keys,
        {row.key:row.archetype for row in destinations},destinations[0].archetype,target_archetype,
        destinations={row.key:slot_placement(row) for row in destinations})
    changes,skips=plan_scaling([swap],destinations,dict(npcs),dict(effects),boss_tiers=True)
    result=copy.deepcopy(template)
    result.update(seed=seed,swaps=[swap.json()],swap_count=1)
    result['scaling']={'enabled':bool(changes),'mechanism':'inferred_static_npc_clone_sp_effect',
        'change_count':len(changes),'changes':[change.json() for change in changes],
        'skip_count':len(skips),'skips':skips}
    mapping,ready,cleanup=_canonical_mapping(arena,payload,destination)
    def remap_metadata(value):
        if isinstance(value,int):return mapping.get(value,value)
        if isinstance(value,list):return [remap_metadata(row) for row in value]
        if isinstance(value,dict):return {key:remap_metadata(row) for key,row in value.items()}
        return value
    result['boss_contract']=remap_metadata(result['boss_contract'])
    result['boss_contract'].update(arena=arena_key,donor=payload.donor_key,
        receiving_adapter='stable-source-pinned-canonical-receiver-v1',runtime_status='unobserved',
        preserved_destination_events=[arena.completion_event],
        retained_destination_helpers=copy.deepcopy(baseline['boss_contract'].get('retained_destination_helpers',[])),
        receiving_readiness_event=ready,receiving_cleanup_event=cleanup,
        geometry_status='native receiving anchor; no collision mesh fit claim')
    result['options']={'experimental_boss_contract':f'{arena_key}<-{payload.donor_key}'}
    bindings=template['primary_init_source_bindings']
    new_bindings=[]
    for target in destinations:
        state=target.map_name.rsplit('_',1)[-1]
        state=dict(getattr(payload,'canonical_source_state_bindings',()) or (('00','00'),('01','01'),('11','11'))).get(state)
        if state is None:raise ValueError('recipient state has no explicit canonical policy')
        source=next((row for row in bindings if row['destination_map'].endswith('_'+state)),None)
        if source is None:raise ValueError('canonical primary has no declared map-state source')
        binding=copy.deepcopy(source)
        binding.update(destination_map=target.map_name,destination_part=target.part_name,
            destination_entity_id=target.entity_id,destination_original_talk_id=target.talk_id)
        if target.talk_id:
            binding['destination_talk_id_override']=0
            binding['required_native_fields']=list(dict.fromkeys([*binding.get('required_native_fields',[]),'destination_talk_id_override']))
        new_bindings.append(binding)
    result['primary_init_source_bindings']=new_bindings
    # Materialize every helper in every physical destination state. Its source
    # identity, initialization and anchor provenance are preserved byte-for-byte.
    for field in ('boss_actor_additions','boss_actor_addition_requirements','boss_actor_scaling_requirements'):
        if field not in template:continue
        rows=template[field]
        groups={}
        for row in rows:
            identity=row.get('destination_entity_id',row.get('destination_part'))
            groups.setdefault(identity,[]).append(row)
        rebuilt=[]
        for target in destinations:
            state=target.map_name.rsplit('_',1)[-1]
            state=dict(getattr(payload,'canonical_source_state_bindings',()) or (('00','00'),('01','01'),('11','11'))).get(state)
            if state is None:raise ValueError('recipient helper state has no explicit canonical policy')
            for identity,group in groups.items():
                source=next((row for row in group if row.get('destination_map','').endswith('_'+state)),None)
                if source is None:raise ValueError('canonical helper has no declared map-state source')
                row=copy.deepcopy(source)
                if (source_arena.key == 'cleric-beast' and payload.donor_key == 'shadows-of-yharnam'
                        and row.get('source_entity_id') == 2700802
                        and row.get('placement_policy') == 'destination-anchor'):
                    # The carriage correction belongs to the bridge. Canonical
                    # transport must retain the forest formation at other arenas.
                    row.pop('placement_policy')
                row['destination_map']=target.map_name
                if 'destination_anchor_part' in row:row['destination_anchor_part']=target.part_name
                if 'destination_anchor_entity_id' in row:row['destination_anchor_entity_id']=target.entity_id
                if 'parent_destination_key' in row:row['parent_destination_key']=target.key
                rebuilt.append(row)
        result[field]=rebuilt
    if result.get('boss_actor_additions'):
        result['boss_contract']['helper_scaling_parent']={
            row['destination_map']+':'+row['destination_part']:destinations[0].key
            for row in result['boss_actor_additions']}
    return result
