"""Read-only gameplay risk triage; adapter registration is not runtime validation."""
from __future__ import annotations

import argparse
import copy
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Qualitative review heuristics, not measured collision geometry or probabilities.
CRAMPED = {'cleric-beast', 'blood-starved-beast', 'witch-of-hemwick', 'micolash',
           'lady-maria', 'martyr-logarius'}
LARGE = {'amygdala', 'bloodletting-beast', 'headless-bloodletting-beast',
         'cleric-beast', 'darkbeast-paarl', 'loran-darkbeast', 'ebrietas',
         'laurence', 'ludwig', 'moon-presence', 'the-one-reborn',
         'vicar-amelia', 'watchdog-of-the-old-lords', 'undead-giant'}
MOBILE = {'amygdala', 'ludwig', 'orphan-of-kos', 'martyr-logarius',
          'gehrman', 'darkbeast-paarl', 'loran-darkbeast', 'abhorrent-beast'}
TRANSFORM = {'father-gascoigne', 'ludwig', 'laurence', 'celestial-emissary'}
HELPERS = {'rom', 'the-one-reborn', 'witch-of-hemwick', 'living-failures',
           'shadows-of-yharnam', 'celestial-emissary'}
SCRIPTED = {'micolash', 'mergos-wet-nurse', 'rom', 'witch-of-hemwick',
            'living-failures', 'moon-presence', 'the-one-reborn'}
EFFECTS = {'ludwig', 'laurence', 'lady-maria', 'martyr-logarius', 'orphan-of-kos',
           'moon-presence', 'mergos-wet-nurse', 'darkbeast-paarl', 'loran-darkbeast',
           'living-failures', 'rom', 'ebrietas', 'micolash', 'pthumerian-elder',
           'keeper-of-old-lords', 'watchdog-of-the-old-lords'}


def queue_key(case):
    """Controls unlock an arena; pending encounters then descend by structural risk."""
    if case.get('kind') == 'control':
        return (0, 0, case['id'])
    score = sum(f['points'] for f in risk_factors(case['arena'], case['donor']))
    return (1, -score, case['id'])


def next_risk_case(suite, checkpoints, *, arena=None, session=None):
    """Read-only next pending ID. Never replace an active, unrecorded case."""
    lookup = {c['id']: c for c in suite['cases']}
    current = (session or {}).get('current_case')
    if current and lookup.get(current, {}).get('status') == 'pending':
        return None
    pending = []
    for case in suite['cases']:
        if case.get('status') != 'pending' or (arena and case['arena'] != arena):
            continue
        if case['arena'] not in checkpoints:
            continue
        if case.get('kind') != 'control' and lookup.get(
                f"{case['arena']}--vanilla", {}).get('status') != 'pass':
            continue
        pending.append(case)
    return min(pending, key=queue_key)['id'] if pending else None


def refresh_suite_proposal(suite, verified_cases, *, current_case=None):
    """Queue only formerly unavailable, verified IDs. Keep all observations intact."""
    refreshed = copy.deepcopy(suite)
    changed = []
    verified = set(verified_cases)
    for case in refreshed['cases']:
        if (case['id'] in verified and case['id'] != current_case
                and case.get('kind') == 'encounter'
                and case.get('status') == 'adapter-missing'):
            case['status'] = 'pending'
            case['queue_reason'] = 'new adapter verified; gameplay unobserved'
            changed.append(case['id'])
    return refreshed, sorted(changed)


def risk_factors(arena, donor):
    factors = []
    for applies, points, reason in (
        (arena in CRAMPED and donor in LARGE, 5, 'large donor in constrained arena'),
        (arena in CRAMPED and donor in MOBILE, 4, 'jumping/mobile donor near walls or edges'),
        (donor in TRANSFORM, 4, 'transformation: phase handoff, health and actor state'),
        (donor in HELPERS, 4, 'helpers/group: spawn, shared health and completion'),
        (donor in SCRIPTED, 4, 'scripted combat/AI: event dependencies and termination'),
        (donor in EFFECTS, 2, 'effects/projectiles: loading, ID isolation and visibility'),
        (arena in {'micolash', 'rom'}, 3, 'receiver entry/relocation has special event flow'),
    ):
        if applies:
            factors.append({'points': points, 'reason': reason})
    return factors


def triage(suite, *, arenas, donors, routes, checkpoints=()):
    """Latest case status is authoritative; old successes never clear a retest."""
    cases = {}
    controls = {}
    for case in suite['cases']:
        if case.get('kind') == 'control':
            controls[case['arena']] = case.get('status')
            continue
        key = case['arena'], case.get('donor')
        if key in cases:
            raise ValueError(f'duplicate encounter case: {key}')
        cases[key] = case
    pairs = []
    for arena in sorted(set(arenas)):
        for donor in sorted(set(donors)):
            if arena == donor:
                continue
            case = cases.get((arena, donor), {})
            status = case.get('status', 'not-in-suite')
            outcome = {'pass': 'passed', 'fail': 'failed'}.get(status, 'untested')
            factors = risk_factors(arena, donor)
            score = sum(f['points'] for f in factors)
            registered = (arena, donor) in routes
            checkpoint = arena in checkpoints
            control = controls.get(arena, 'not-in-suite')
            blockers = []
            if not registered:
                blockers.append('adapter unregistered')
            if not checkpoint:
                blockers.append('checkpoint missing')
            if control != 'pass':
                blockers.append('vanilla control has not passed')
            if not case:
                blockers.append('case missing from smoke suite')
            elif status not in {'pending', 'pass', 'fail'}:
                blockers.append('smoke case requires queue refresh')
            pairs.append(dict(id=f'{arena}--{donor}', arena=arena, donor=donor,
                              outcome=outcome, smoke_status=status,
                              previous_results=case.get('previous_results', []),
                              notes=case.get('notes', ''), recorded_at=case.get('recorded_at'),
                              build_sha256=case.get('build_sha256'),
                              adapter_registered=registered, checkpoint=checkpoint,
                              control_status=control, blockers=blockers,
                              ready=not blockers and outcome != 'passed',
                              risk_score=score, risk_band='high' if score >= 10 else
                              'medium' if score >= 5 else 'lower', risk_factors=factors))
    # Failures first, then unobserved risk; availability never conceals high risk.
    pairs.sort(key=lambda row: ({'failed': 0, 'untested': 1, 'passed': 2}[row['outcome']],
                                -row['risk_score'], row['id']))
    for rank, row in enumerate(pairs, 1):
        row['priority_rank'] = rank
    return dict(format='bb-boss-risk-triage-v1',
                scope=dict(arenas=sorted(set(arenas)), donors=sorted(set(donors))),
                candidate_pair_count=len(pairs), counts=dict(Counter(p['outcome'] for p in pairs)),
                smoke_status_counts=dict(Counter(p['smoke_status'] for p in pairs)),
                ready_count=sum(p['ready'] for p in pairs),
                adapter_registered_count=sum(p['adapter_registered'] for p in pairs),
                interpretation='Scores are qualitative testing priorities, not compatibility findings. '
                'Passed means a current smoke observation on the recorded build; notes may only '
                'cover fighting, not killing. Pending/invalid/absent cases remain untested even '
                'with historical passes. Registration proves neither native construction nor gameplay.',
                pairs=pairs)


def markdown(report):
    lines = ['# Boss matrix risk triage', '', report['interpretation'], '',
             f"Pairs: {report['candidate_pair_count']}; outcomes: {report['counts']}; "
             f"ready: {report['ready_count']}; registered: {report['adapter_registered_count']}.", '',
             '## Highest priority outstanding cases', '',
             '| Case | Outcome | Score | Testing prerequisites | Risk reasons |',
             '| --- | --- | ---: | --- | --- |']
    for row in [p for p in report['pairs'] if p['outcome'] != 'passed'][:25]:
        lines.append(f"| {row['id']} | {row['outcome']} | {row['risk_score']} | "
                     f"{', '.join(row['blockers']) or 'ready'} | "
                     f"{'; '.join(f['reason'] for f in row['risk_factors'])} |")
    lines += ['', '## Highest priority ready cases', '']
    for row in [p for p in report['pairs'] if p['ready']][:15]:
        lines.append(f"- {row['id']}: {row['outcome']}, score {row['risk_score']}.")
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--markdown', type=Path)
    args = parser.parse_args(argv)
    from tools.build_boss_encounters import ARENAS, PACKAGES, good_boss_routes
    suite_path = args.suite / 'suite.json'
    raw = suite_path.read_bytes()
    report = triage(json.loads(raw.decode('utf-8-sig')),
                    arenas=ARENAS, donors=PACKAGES,
                    routes=good_boss_routes(), checkpoints={a for a in ARENAS
                    if (args.suite / 'checkpoints' / a / 'checkpoint.json').is_file()})
    report['unimplemented_donor_variants'] = ['loran-darkbeast']
    report['native_control_count'] = len(ARENAS)
    report['matrix_including_native_controls'] = report['candidate_pair_count'] + len(ARENAS)
    report['source'] = {'suite': str(suite_path.resolve()), 'suite_sha256': hashlib.sha256(raw).hexdigest()}
    # Explicit destinations only; no write to the input suite or playtest board.
    destinations = [args.output] + ([args.markdown] if args.markdown else [])
    for destination in destinations:
        if destination.resolve().is_relative_to(args.suite.resolve()):
            raise ValueError('report destination must be outside the smoke suite')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown(report), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('candidate_pair_count', 'counts', 'ready_count', 'adapter_registered_count')}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
