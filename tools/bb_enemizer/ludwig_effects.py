"""Deliver Ludwig's complete m34 bank and verify both forms' projectile roots."""
import hashlib
import json

from .bullet_ffx import PROOF_FILE, PROOF_SHA256, apply_bullet_effect_delivery
from .ludwig_ffx_collision import SOURCE_SHA, apply_ludwig_ffx_collision_policy
from .ludwig_donor import SOURCE_EVENT_SHA256, LUDWIG_EFFECT_OCCURRENCE_COUNT


def apply_ludwig_effect_delivery(plan):
    raw = PROOF_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PROOF_SHA256:
        raise ValueError('Ludwig effect bank proof changed')
    banks = json.loads(raw)['banks']
    source = 'frpg_sfxbnd_m34.ffxbnd.dcx'
    if banks[source] != SOURCE_SHA:
        raise ValueError('Ludwig source effect bank drift')
    actors = [*plan.get('primary_init_source_bindings', []),
              *plan.get('boss_actor_additions', [])]
    if not actors or any(a['source_archetype']['model_name'] != 'c4510' or
                        a['source_archetype']['npc_param_id'] not in (451000, 451001)
                        for a in actors):
        raise ValueError('Ludwig effect delivery requires both reviewed source bodies')
    if {a['source_archetype']['npc_param_id'] for a in actors} != {451000, 451001}:
        raise ValueError('Ludwig effect delivery lacks a phase body')
    if not plan.get('boss_emevd_ffx_requirements'):
        from .ludwig_shadows_contract import DEFAULT_IDS as shadows
        from .ludwig_orphan_contract import DEFAULT_IDS as orphan
        arena = plan.get('boss_contract', {}).get('arena')
        events = {'shadows-of-yharnam': ('m27_00_00_00', shadows.event_ids()[13404840]),
                  'orphan-of-kos': ('m36_00_00_00', orphan.event_ids[13404840])}
        if arena in events:
            destination_map, event = events[arena]
            plan['boss_emevd_ffx_requirements'] = [{
                'format': 'bb-boss-emevd-ffx-requirement-v1',
                'source_map': 'm34_00_00_00', 'destination_map': destination_map,
                'source_event_file': 'm34_00_00_00.emevd.dcx',
                'source_event_sha256': SOURCE_EVENT_SHA256, 'source_event_id': 13404840,
                'destination_event_file': destination_map + '.emevd.dcx',
                'destination_event_id': event, 'effect_id': 645114,
                'occurrence_count': LUDWIG_EFFECT_OCCURRENCE_COUNT,
            }]
    merges = {(r['source_file'], r['destination_file']): r
              for r in plan.get('boss_ffx_merges', [])}
    for actor in actors:
        destination = 'frpg_sfxbnd_' + actor['destination_map'][:3] + '.ffxbnd.dcx'
        row = merges.setdefault((source, destination), {
            'source_file': source, 'source_sha256': SOURCE_SHA,
            'destination_file': destination, 'destination_sha256': banks[destination],
            'required_effect_ids': [], 'policy': 'preserve_destination_union_source_v1',
        })
        # Full-bank delivery includes the character/animation-driven sword
        # glow, not merely the EMEVD transition burst and ranged bullets.
        row['required_effect_ids'] = sorted(set(row['required_effect_ids']) | {645114})
    plan['boss_ffx_merges'] = list(merges.values())
    if apply_bullet_effect_delivery(plan):
        raise ValueError('Ludwig projectile effects were deferred')
    apply_ludwig_ffx_collision_policy(plan)
