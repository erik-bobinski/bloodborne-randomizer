"""Pinned whole-bank closure excluding unrelated Micolash variants, never required meteor roots."""
from .bullet_ffx import _apply_isolation, PROOF_FILE, PROOF_SHA256
import hashlib
import json


EXCLUDED = [626200, 626210, 626217, 626220, 626221, 626223, 626224]


def apply_living_failures_effect_delivery(plan):
    if plan['boss_contract']['donor'] != 'living-failures':
        raise ValueError('Living Failures effect policy requires its donor contract')
    raw = PROOF_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PROOF_SHA256:
        raise ValueError('Living Failures effect bank proof resource changed')
    proof = json.loads(raw)
    isolated = False
    for merge in plan.get('boss_ffx_merges', []):
        if (merge['source_file'] == 'frpg_sfxbnd_m35.ffxbnd.dcx'
                and merge['destination_file'] in {
                    'frpg_sfxbnd_m22.ffxbnd.dcx', 'frpg_sfxbnd_m23.ffxbnd.dcx',
                    'frpg_sfxbnd_m28.ffxbnd.dcx'}):
            if (merge['source_sha256'], merge['destination_sha256']) != (
                    proof['banks'][merge['source_file']], proof['banks'][merge['destination_file']]):
                raise ValueError('Living Failures effect bank provenance drift')
            _apply_isolation(merge, {'excluded_effect_ids': EXCLUDED})
            isolated = True
    plan['boss_contract']['living_failures_effect_limits'] = {
        'literal_isolation_applied': isolated,
        'retained_source_fxr_count': 338 if isolated else None,
        'excluded_unrelated_micolash_variants': EXCLUDED if isolated else [],
        'required_meteor_roots_preserved': True,
        'recursive_fxr_dependencies': 'not-validated', 'runtime_bank_precedence': 'not-validated'}
