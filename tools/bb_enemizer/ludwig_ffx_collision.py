"""Pinned m34->m23 Ludwig delivery retaining native BSB effect variants.

Ludwig's m34 bank and Old Yharnam's m23 bank carry different bytes for ten
FXRs, so the whole-bank union refused every BSB and Paarl placement. The
excluded group has no literal Int32LE reference from the remaining 596 m34
FXRs or any reviewed Ludwig TAE/Bullet/EMEVD root; all other bank resources
are copied. This is a narrow literal-reference isolation proof, not a general
Bloodborne FXR dependency parser. The native writer re-checks every pin.
"""
PRESERVED_EFFECTS = [620900, 620901, 620910, 620911, 620915,
                     620921, 620955, 620961, 620965, 620990]
SOURCE_SHA = 'c02322d8ad0e50b18e5f678f3bbfe735971e24aa4c5484f3849ace93f1dfd3b3'
DESTINATION_SHA = 'b92037c5ae58ac81e5e59f7b9596966faf65ea56bf1b9ea9913045097213cfec'
POLICY = 'ludwig_m34_m23_preserve_bsb_literal_isolation_v1'


def apply_ludwig_ffx_collision_policy(plan):
    actors = [*plan.get('primary_init_source_bindings', []),
              *plan.get('boss_actor_additions', [])]
    for row in plan.get('boss_ffx_merges', []):
        if (row['source_file'], row['destination_file']) != (
                'frpg_sfxbnd_m34.ffxbnd.dcx', 'frpg_sfxbnd_m23.ffxbnd.dcx'):
            continue
        if not actors or any(a['source_map'] != 'm34_00_00_00'
                or a['source_archetype']['model_name'] != 'c4510'
                or a['source_archetype']['npc_param_id'] not in (451000, 451001)
                for a in actors):
            raise ValueError('Ludwig FFX isolation requires only reviewed Ludwig actors')
        if (row['source_sha256'], row['destination_sha256']) != (SOURCE_SHA, DESTINATION_SHA):
            raise ValueError('Ludwig FFX isolation bank provenance drift')
        if set(row['required_effect_ids']) & set(PRESERVED_EFFECTS):
            raise ValueError('Ludwig FFX isolation excludes a required effect')
        row['policy'] = POLICY
        row['preserve_destination_effect_ids'] = list(PRESERVED_EFFECTS)
