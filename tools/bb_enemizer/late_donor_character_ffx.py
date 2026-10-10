"""Pinned typed Orphan/Maria character roots delivered through their area banks.

Shared common/patch roots are audited in the proof and remain native global
dependencies. Typed root delivery does not establish recursive FXR or runtime
closure.
"""
import copy
import hashlib
import json
from functools import cache
from pathlib import Path

PROOF_FILE = Path(__file__).with_suffix('.json')
PROOF_SHA256 = '521ffd8f5ed1c634d176c7943643edcb3c4bcda49b549e24dbdbac71a17e7852'


@cache
def proof():
    raw = PROOF_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PROOF_SHA256:
        raise ValueError('Orphan/Maria character effect proof resource changed')
    return json.loads(raw)


def apply_character_effect_delivery(plan):
    source = proof()
    requirements, deliveries = {}, []
    merges = {(r['source_file'], r['destination_file']): copy.deepcopy(r)
              for r in plan.get('boss_ffx_merges', [])}
    actors = [*plan['primary_init_source_bindings'], *plan.get('boss_actor_additions', [])]
    donor = plan['boss_contract']['donor']
    expected = {'c4540', 'c4541', 'c4543'} if donor == 'orphan-of-kos' else {'c4520'}
    if {a['source_archetype']['model_name'] for a in actors} != expected:
        raise ValueError('Orphan/Maria effect delivery requires the complete donor actor roster')
    for actor in actors:
        character = actor['source_archetype']['model_name']
        template = source['characters'][character]
        identity = (actor['source_map'], actor['source_part'], actor['source_entity_id'])
        requirement = copy.deepcopy(template['requirement_template'])
        requirement.update(zip(('source_map', 'source_part', 'source_entity_id'), identity))
        requirements[identity] = requirement
        roots = copy.deepcopy(template['bank_roots'])
        if not roots:
            continue
        source_file = template['source_bank']
        destination_file = 'frpg_sfxbnd_' + actor['destination_map'][:3] + '.ffxbnd.dcx'
        deliveries.append({
            'format': 'bb-boss-character-ffx-bank-requirement-v1',
            **{key: actor[key] for key in ('source_map', 'source_part', 'source_entity_id',
                'destination_map', 'destination_part', 'destination_entity_id')},
            'source_character': character, 'source_ffx_file': source_file,
            'destination_ffx_file': destination_file, 'roots': roots,
        })
        key = (source_file, destination_file)
        merge = merges.setdefault(key, {
            'source_file': source_file, 'source_sha256': source['banks'][source_file],
            'destination_file': destination_file, 'destination_sha256': source['banks'][destination_file],
            'required_effect_ids': [], 'policy': 'preserve_destination_union_source_v1',
        })
        if (merge['source_sha256'], merge['destination_sha256']) != (
                source['banks'][source_file], source['banks'][destination_file]):
            raise ValueError('Orphan/Maria character bank provenance drift')
        merge['required_effect_ids'] = sorted(set(merge['required_effect_ids']) |
                                            {r['witness']['effect_id'] for r in roots})
    plan['boss_character_ffx_requirements'] = list(requirements.values())
    plan['boss_character_ffx_bank_requirements'] = deliveries
    plan['boss_ffx_merges'] = [merges[key] for key in sorted(merges)]
