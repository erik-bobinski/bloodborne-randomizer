"""Pinned direct character effects for experimental chalice donors.

Whole source banks are retained. This proves staged bytes, not recursive FXR
dependencies or the game's runtime precedence between area and subarea banks.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

PROOF_FILE = Path(__file__).with_suffix('.json')
PROOF_SHA256 = 'a3790dfba3151081c45d76e48e27c252f5f536e69d3adcf31607f310bd841ede'


def _proof() -> dict:
    raw = PROOF_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PROOF_SHA256:
        raise ValueError('chalice character effect proof resource changed')
    return json.loads(raw)


def supports_character(arena_key: str, character: str) -> bool:
    destination = _destination(_proof(), arena_key)
    return destination is not None and character in destination['characters']


def _destination(proof: dict, arena_key: str) -> dict | None:
    # Gascoigne and Cleric are in the same m24_01 maps and load the exact
    # same destination bank. The pinned bank conflict proof therefore applies
    # to both encounters; actor/geometry support is checked by their adapters.
    if arena_key == 'father-gascoigne':
        return proof['destinations']['cleric-beast']
    return proof['destinations'].get(arena_key)


def character_ffx_plan(actor: dict, arena_key: str) -> dict:
    proof = _proof()
    character = actor['source_archetype']['model_name']
    target = _destination(proof, arena_key)
    if target is None or character not in target['characters']:
        raise ValueError('chalice character bank delivery lacks a conflict-free arena proof')
    if not actor['destination_map'].startswith(target['bank'] + '_'):
        raise ValueError('chalice character bank destination map mismatch')
    template = proof['characters'][character]
    requirement = copy.deepcopy(template['requirement_template'])
    requirement.update({key: actor[key] for key in
                        ('source_map', 'source_part', 'source_entity_id')})
    destination = proof['banks'][target['bank']]
    deliveries, merges = [], []
    for bank, roots in template['bank_roots'].items():
        source = proof['banks'][bank]
        deliveries.append({
            'format': 'bb-boss-character-ffx-bank-requirement-v1',
            **{key: actor[key] for key in (
                'source_map', 'source_part', 'source_entity_id',
                'destination_map', 'destination_part', 'destination_entity_id')},
            'source_character': character,
            'source_ffx_file': source['file'],
            'destination_ffx_file': destination['file'],
            'roots': copy.deepcopy(roots),
        })
        merges.append({
            'source_file': source['file'], 'source_sha256': source['sha256'],
            'destination_file': destination['file'],
            'destination_sha256': destination['sha256'],
            'required_effect_ids': sorted(root['witness']['effect_id'] for root in roots),
            'policy': 'preserve_destination_union_source_v1',
        })
        isolation = proof.get('literal_isolation_proofs', {}).get(bank+'->'+target['bank'])
        if isolation:
            ids = isolation['excluded_effect_ids']
            if set(ids) & set(merges[-1]['required_effect_ids']):
                raise ValueError('Chalice isolation would omit a required character effect')
            if (source['sha256'], destination['sha256']) != (
                    isolation['source_sha256'], isolation['destination_sha256']):
                raise ValueError('Chalice isolation bank provenance drift')
            merges[-1]['policy'] = 'chalice_destination_literal_isolation_v1'
            merges[-1]['preserve_destination_effect_ids'] = list(ids)
    return {
        'boss_character_ffx_requirements': [requirement],
        'boss_character_ffx_bank_requirements': deliveries,
        'boss_ffx_merges': merges,
        'chalice_character_effect_limits': {
            'global_bank_roots_not_delivered': template['global_bank_roots_not_delivered'],
            'unresolved_direct_roots': template['unresolved_direct_roots'],
            'recursive_fxr_dependencies': 'not-validated',
            'runtime_bank_precedence': 'not-validated',
        },
    }
