"""Owner-admitted Beast-Possessed Soul ports to story and DLC receivers."""
from .boss_contracts import CLERIC_ARENA
from .encounter_recipes import EncounterRecipe
from .chalice_beast_donors import DONORS, patch_chalice_beast, native_plan_chalice_beast
from .stable_donor_expansion import CanonicalStablePayload
from .stable_arena_adapter import _text, receiving_arena, patch_canonical_donor, plan_canonical_donor
from .hemwick_donors import finish_variety_entry
from .chalice_character_ffx import character_ffx_plan
from .chalice_recipes import source_manifest
from .good_boss_pool import GOOD_ARENAS

DONOR=next(d for d in DONORS if d.key=='beast-possessed-soul')

def payload(source,slots=None,npcs=None,effects=None,seed='beast-soul'):
    original=_text(CLERIC_ARENA.event_file)
    return CanonicalStablePayload(DONOR.key,CLERIC_ARENA.key,original,
        patch_chalice_beast(CLERIC_ARENA,DONOR,original,source),
        {} if slots is None else native_plan_chalice_beast(CLERIC_ARENA,DONOR,slots,npcs,effects,seed))

def patch_donor(arena,destination,source):
    return finish_variety_entry(arena,DONOR.key,destination,
        patch_canonical_donor(arena,payload(source),destination))

def plan_donor(arena,slots,npcs,effects,seed):
    combat=payload(_text(DONOR.event_file),slots,npcs,effects,seed)
    plan=plan_canonical_donor(arena,combat,slots,npcs,effects,seed)
    requirements={};deliveries=[];merges={}
    for actor in plan['primary_init_source_bindings']:
        assets=character_ffx_plan(actor,arena)
        for row in assets['boss_character_ffx_requirements']:
            requirements[row['source_map'],row['source_part'],row['source_entity_id']]=row
        deliveries.extend(assets['boss_character_ffx_bank_requirements'])
        for row in assets['boss_ffx_merges']:merges[row['source_file'],row['destination_file']]=row
        plan['boss_contract']['chalice_character_effect_limits']=assets['chalice_character_effect_limits']
    plan.update(boss_character_ffx_requirements=list(requirements.values()),
                boss_character_ffx_bank_requirements=deliveries,boss_ffx_merges=list(merges.values()))
    plan['boss_contract']['chalice_source_constructor']=source_manifest(DONOR.key)
    plan['boss_contract']['receiving_adapter']='beast-soul-owner-admitted-v1'
    return plan

def recipes(existing_keys):
    for arena in GOOD_ARENAS:
        if (arena,DONOR.key) in existing_keys:continue
        yield EncounterRecipe(receiving_arena(arena),DONOR,'beast-soul-owner-admitted-v1',
            lambda destination,source,a=arena:patch_donor(a,destination,source),
            lambda slots,npcs,effects,seed,a=arena:plan_donor(a,slots,npcs,effects,seed),lambda slots:[])
