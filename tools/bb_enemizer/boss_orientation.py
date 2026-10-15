"""Reviewed entry-facing corrections for transplanted bosses."""
from __future__ import annotations


def apply_amelia_entry_rotation(plan: dict) -> int:
    """Amelia turns during her opening animation; start opposite the arena yaw."""
    changed = set()
    for key in ('primary_init_source_bindings', 'boss_actor_initializations'):
        for actor in plan.get(key, []):
            if (actor.get('source_entity_id') != 2400800
                    or not actor.get('source_map','').startswith('m24_00_')
                    or actor.get('source_archetype') != {
                        'model_name':'c5020','npc_param_id':502000,
                        'think_param_id':502000,'chara_init_id':0}):
                continue
            if (actor['destination_map'].startswith('m24_00_')
                    and actor['destination_entity_id'] == 2400800):
                continue
            if actor.get('destination_yaw_offset_degrees', 180) != 180:
                raise ValueError('Amelia entry-facing correction conflicts with declared rotation')
            actor['destination_yaw_offset_degrees'] = 180
            changed.add((actor['destination_map'],actor['destination_part']))
    return len(changed)
