"""Deliver reviewed NPC projectile effects without changing original Bullet rows."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

PROOF_FILE = Path(__file__).with_suffix('.json')
PROOF_SHA256 = '0d0a703d43c67d5733ce9c98b606abb3b62d6be8458af4c33151d6154dd2ab59'
ISOLATION_POLICY = 'stable_bullet_destination_literal_isolation_v1'


def _isolation(proof, npc, source_file, destination_file):
    row = proof.get('literal_isolation_proofs', {}).get(source_file + '->' + destination_file)
    if row is None or npc not in row['source_npc_param_ids']:
        return None
    if (row['source_sha256'], row['destination_sha256']) != (
            proof['banks'][source_file], proof['banks'][destination_file]):
        raise ValueError('Stable bullet isolation bank provenance drift')
    return row


def _apply_isolation(merge, isolation):
    omitted = set(isolation['excluded_effect_ids'])
    if omitted & set(merge['required_effect_ids']):
        raise ValueError('Stable bullet isolation would omit a required effect')
    if merge['policy'] not in ('preserve_destination_union_source_v1', ISOLATION_POLICY):
        raise ValueError('Stable bullet isolation disagrees with existing merge policy')
    if merge['policy'] == ISOLATION_POLICY and set(merge['preserve_destination_effect_ids']) != omitted:
        raise ValueError('Stable bullet isolation omission witness drift')
    merge['policy'] = ISOLATION_POLICY
    merge['preserve_destination_effect_ids'] = list(isolation['excluded_effect_ids'])


def apply_bullet_effect_delivery(plan: dict) -> list[dict]:
    raw = PROOF_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PROOF_SHA256:
        raise ValueError('NPC bullet effect proof resource changed')
    proof = json.loads(raw)
    actors = [*plan.get('primary_init_source_bindings', []),
              *plan.get('boss_actor_additions', [])]
    requirements = []
    deferred = []
    conflicts = {tuple(row['banks']): row['entries']
                 for row in proof['conflicting_bank_pairs']}
    merges = {(row['source_file'], row['destination_file']): row
              for row in plan.get('boss_ffx_merges', [])}
    for actor in actors:
        npc = actor['source_archetype']['npc_param_id']
        source_file = 'frpg_sfxbnd_' + actor['source_map'][:3] + '.ffxbnd.dcx'
        family = proof['families'].get(str(npc) + '/' + source_file)
        if family is None:
            continue
        destination_file = 'frpg_sfxbnd_' + actor['destination_map'][:3] + '.ffxbnd.dcx'
        override = None
        if plan.get('one_reborn_effect_delivery'):
            from .one_reborn_character_ffx import bullet_destination
            override = bullet_destination(plan, actor)
            destination_file = override['file']
        if override is None and destination_file not in proof['banks']:
            raise ValueError('NPC bullet effects lack a reviewed destination bank')
        destination_sha256 = override['sha256'] if override else proof['banks'][destination_file]
        key = (source_file, destination_file)
        if override and key not in merges:
            raise ValueError('One Reborn projectile override lacks its pinned full-bank merge')
        isolation = _isolation(proof, npc, source_file, destination_file)
        # Preserve working routes when a complete owner bank cannot be unioned.
        # Selective copying requires a separate proof of recursive FXR resources.
        if key not in merges:
            other_banks = {destination_file} | {
                row['source_file'] for row in merges.values()
                if row['destination_file'] == destination_file}
            blockers = []
            for bank in sorted(other_banks):
                entries = conflicts.get(tuple(sorted([source_file,bank])), [])
                if bank == destination_file and isolation is not None:
                    # Only the destination collision has a pinned all-byte-offset
                    # reverse-reference proof. Other source-bank collisions remain
                    # blockers; this is not a general FXR dependency parser.
                    excluded = {f'effect/f{effect:09d}.fxr'
                                for effect in isolation['excluded_effect_ids']}
                    if set(entries) <= excluded:
                        entries = []
                if bank not in proof['banks'] or entries:
                    blockers.append({'bank':bank,'conflicting_entries':entries,
                                     'unreviewed_bank':bank not in proof['banks']})
            if blockers:
                deferred.append({'source_map':actor['source_map'],
                    'destination_map':actor['destination_map'],
                    'destination_part':actor['destination_part'],
                    'source_npc_param_id':npc,'source_file':source_file,
                    'destination_file':destination_file,'blockers':blockers})
                continue
        requirement = {
            'format': 'bb-boss-bullet-ffx-requirement-v1',
            **{key: actor[key] for key in ('source_map', 'source_part', 'source_entity_id',
                'destination_map', 'destination_part', 'destination_entity_id')},
            'source_npc_param_id': npc,
            'behavior_variation_id': family['behavior_variation_id'],
            'source_behavior_param_sha256': proof['source_behavior_param_sha256'],
            'source_bullet_param_sha256': proof['source_bullet_param_sha256'],
            'source_ffx_file': source_file, 'destination_ffx_file': destination_file,
            'required_effect_ids': copy.deepcopy(family['required_effect_ids']),
        }
        requirements.append(requirement)
        if key not in merges:
            merges[key] = {
                'source_file': source_file, 'source_sha256': proof['banks'][source_file],
                'destination_file': destination_file,
                'destination_sha256': destination_sha256,
                'required_effect_ids': [], 'policy': 'preserve_destination_union_source_v1',
            }
        row = merges[key]
        if (row['source_sha256'] != proof['banks'][source_file]
                or row['destination_sha256'] != destination_sha256):
            raise ValueError('NPC bullet effect bank provenance disagrees with existing delivery')
        row['required_effect_ids'] = sorted(set(row['required_effect_ids']) | set(family['required_effect_ids']))
        if isolation is not None:
            _apply_isolation(row, isolation)
    if requirements:
        plan['boss_bullet_ffx_requirements'] = requirements
        plan['boss_ffx_merges'] = [merges[key] for key in sorted(merges)]
    return deferred
