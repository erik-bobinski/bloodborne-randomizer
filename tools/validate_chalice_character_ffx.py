"""Preflight every declared chalice character/arena bank closure against original bytes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.bb_enemizer.chalice_character_ffx import _proof, character_ffx_plan


def validate(writer, sfx, output, jobs=4):
    proof = _proof()
    output.mkdir(parents=True, exist_ok=True)
    cases = []
    for arena, destination in sorted(proof['destinations'].items()):
        for character in sorted(destination['characters']):
            cases.append((arena, character, destination['bank']))

    def run(case):
        arena, character, bank = case
        # This binding supplies map/model context to the isolation policy.
        # It is not an actor provenance proof or an attempted native transplant.
        actor = dict(source_map='m29_01_11_00', source_part=character+'_0000',
                     source_entity_id=2900800, source_archetype={'model_name': character},
                     destination_map=bank+'_00_00', destination_part='bank_preflight_context',
                     destination_entity_id=2400800)
        plan = character_ffx_plan(actor, arena)
        plan['boss_actor_initializations'] = [actor]
        case_id = arena+'--'+character
        plan_path, report_path = output/(case_id+'.plan.json'), output/(case_id+'.report.json')
        plan_path.write_text(json.dumps(plan, indent=2)+'\n', encoding='utf-8')
        command = [str(writer.resolve()), '--boss-ffx-preflight', str(plan_path.resolve()),
                   str(sfx.resolve()), str(report_path.resolve())]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f'{case_id}: writer preflight failed: {result.stderr[:800]}')
        report = json.loads(report_path.read_text(encoding='utf-8-sig'))
        if report.get('format') != 'bb-boss-ffx-preflight-v1' or report.get('conflicts'):
            raise ValueError(f'{case_id}: unresolved bank conflicts: {report}')
        return dict(arena=arena, character=character, conflicts=0,
                    required_root_count=sum(len(row['roots']) for row in plan['boss_character_ffx_bank_requirements']),
                    destination_files=sorted({row['destination_file'] for row in plan['boss_ffx_merges']}),
                    policies=sorted({row['policy'] for row in plan['boss_ffx_merges']}))

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(run, cases))
    summary = dict(format='bb-chalice-full-bank-validation-v1',
                   writer_sha256=hashlib.sha256(writer.read_bytes()).hexdigest(),
                   proof_sha256=hashlib.sha256(Path(__file__).with_name('bb_enemizer').joinpath('chalice_character_ffx.json').read_bytes()).hexdigest(),
                   case_count=len(rows), conflict_count=0,
                   scope='Full original bank bytes and isolation closure validated by native writer preflight. '
                   'Context actors are synthetic; actor transplantation, recursive FXR dependencies and runtime '
                   'area/subarea precedence are not validated by this report.', cases=rows)
    (output/'summary.json').write_text(json.dumps(summary, indent=2)+'\n', encoding='utf-8')
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--writer', type=Path, required=True)
    parser.add_argument('--sfx', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args(argv)
    if args.jobs < 1:
        raise ValueError('jobs must be positive')
    if args.output.resolve().is_relative_to(args.sfx.resolve()):
        raise ValueError('output must be outside original SFX inputs')
    result = validate(args.writer, args.sfx, args.output, args.jobs)
    print(f"bank_cases={result['case_count']} conflicts={result['conflict_count']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
