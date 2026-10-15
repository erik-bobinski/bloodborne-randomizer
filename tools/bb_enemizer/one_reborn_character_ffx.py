"""Original typed character roots delivered through One Reborn's whole SFX bank.

This establishes direct root delivery, not recursive FXR or runtime closure.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Sequence

PROOF_FILE = Path(__file__).with_suffix(".json")
PROOF_SHA256 = "ea41be98e7cd690e3ba3273c71ddbc8d9489929bd0c979f0dccb6c709a0c21d1"


def _proof():
    raw = PROOF_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PROOF_SHA256:
        raise ValueError("One Reborn character effect proof resource changed")
    return json.loads(raw)


def character_ffx_plan(actors: Sequence[dict], arena_key: str) -> dict:
    """Bind original TAE proofs to every core, body and caster destination."""
    proof = _proof()
    destination = proof["destinations"][arena_key]
    source = proof["source_bank"]
    rosters: dict[str, Counter] = defaultdict(Counter)
    for actor in actors:
        rosters[actor["destination_map"]][actor["source_archetype"]["model_name"]] += 1
    expected = Counter({"c5070": 1, "c5071": 1, "c5072": 1, "c1050": 7})
    if not rosters or any(roster != expected for roster in rosters.values()):
        raise ValueError("One Reborn character delivery requires the complete multipart roster")

    requirements, deliveries = [], []
    seen_sources, seen_destinations = set(), set()
    all_roots: set[int] = set()
    for actor in actors:
        character = actor["source_archetype"]["model_name"]
        if character == "c5072":
            # Its original TAE has no events in the reviewed 96/100/118 profile.
            continue
        template = proof["characters"][character]
        identity = (actor["source_map"], actor["source_part"], actor["source_entity_id"])
        destination_identity = (actor["destination_map"], actor["destination_part"],
                                actor["destination_entity_id"])
        if destination_identity in seen_destinations:
            raise ValueError("duplicate One Reborn character delivery destination")
        seen_destinations.add(destination_identity)
        if identity not in seen_sources:
            requirement = copy.deepcopy(template["requirement_template"])
            requirement.update(zip(("source_map", "source_part", "source_entity_id"), identity))
            requirements.append(requirement)
            seen_sources.add(identity)
        roots = copy.deepcopy(template["bank_roots"])
        all_roots.update(root["witness"]["effect_id"] for root in roots)
        deliveries.append({
            "format": "bb-boss-character-ffx-bank-requirement-v1",
            **{key: actor[key] for key in (
                "source_map", "source_part", "source_entity_id",
                "destination_map", "destination_part", "destination_entity_id")},
            "source_character": character,
            "source_ffx_file": source["file"],
            "destination_ffx_file": destination["file"],
            "roots": roots,
        })
    return {
        "boss_character_ffx_requirements": requirements,
        "boss_character_ffx_bank_requirements": deliveries,
        "boss_ffx_merges": [{
            "source_file": source["file"], "source_sha256": source["sha256"],
            "destination_file": destination["file"],
            "destination_sha256": destination["sha256"],
            "required_effect_ids": sorted(all_roots),
            "policy": "preserve_destination_union_source_v1",
        }],
    }


def apply_character_effect_delivery(plan, arena_key):
    """Deliver all declared m28 character/projectile roots through the pinned bank."""
    if plan['boss_contract']['donor'] != 'the-one-reborn':
        raise ValueError('One Reborn bank delivery requires its donor contract')
    actors = [*plan['primary_init_source_bindings'], *plan.get('boss_actor_additions', [])]
    assets = character_ffx_plan(actors, arena_key)
    merge, = assets['boss_ffx_merges']
    required = set(merge['required_effect_ids'])
    retained = []
    for row in plan.get('boss_ffx_merges', []):
        if row['source_file'] == merge['source_file']:
            if row['source_sha256'] != merge['source_sha256']:
                raise ValueError('One Reborn source bank provenance drift')
            required.update(row['required_effect_ids'])
        else:
            retained.append(row)
    for row in plan.get('boss_bullet_ffx_requirements', []):
        if row['source_ffx_file'] != merge['source_file']:
            raise ValueError('One Reborn projectile delivery uses an unrelated bank')
        row['destination_ffx_file'] = merge['destination_file']
        required.update(row['required_effect_ids'])
    merge['required_effect_ids'] = sorted(required)
    plan.update(assets)
    plan['boss_ffx_merges'] = [*retained, merge]
    plan['one_reborn_effect_delivery'] = dict(
        format='bb-one-reborn-pinned-bank-delivery-v1', arena=arena_key,
        destination_file=merge['destination_file'], destination_sha256=merge['destination_sha256'],
        runtime_bank_precedence='not-validated', recursive_fxr_dependencies='not-validated')


def bullet_destination(plan, actor):
    """Permit repeat projectile finalization without reverting to the area bank."""
    marker = plan.get('one_reborn_effect_delivery')
    if marker is None:
        return None
    proof = _proof()
    destination = proof['destinations'][marker['arena']]
    if (marker.get('format') != 'bb-one-reborn-pinned-bank-delivery-v1'
            or plan['boss_contract']['donor'] != 'the-one-reborn'
            or not actor['source_map'].startswith('m28_')
            or actor['source_archetype']['model_name'] not in {'c5070', 'c5071', 'c5072', 'c1050'}
            or (marker['destination_file'], marker['destination_sha256']) !=
            (destination['file'], destination['sha256'])):
        raise ValueError('One Reborn projectile destination provenance drift')
    expected_files = {'frpg_sfxbnd_'+actor['destination_map'][:3]+'.ffxbnd.dcx',
                      'frpg_sfxbnd_'+actor['destination_map'][:6]+'.ffxbnd.dcx'}
    if destination['file'] not in expected_files:
        raise ValueError('One Reborn projectile destination does not match actor map')
    return destination
