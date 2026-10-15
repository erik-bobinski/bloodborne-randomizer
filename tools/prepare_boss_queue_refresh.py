"""Prepare an external suite proposal from explicitly verified build case IDs."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.triage_boss_matrix import refresh_suite_proposal


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', type=Path, required=True)
    parser.add_argument('--verified-cases', type=Path, required=True,
                        help='JSON list of case IDs extracted from successful native build checks')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.resolve().is_relative_to(args.suite.resolve()):
        raise ValueError('proposal must be outside the live suite')
    source = (args.suite / 'suite.json').read_bytes()
    suite = json.loads(source.decode('utf-8-sig'))
    verified = json.loads(args.verified_cases.read_text(encoding='utf-8-sig'))
    if not isinstance(verified, list) or any(not isinstance(v, str) for v in verified):
        raise ValueError('verified cases must be a JSON list of IDs')
    known = {c['id'] for c in suite['cases']}
    if set(verified) - known:
        raise ValueError('verified cases include IDs absent from suite')
    session_path = args.suite / 'session.json'
    session_raw = session_path.read_bytes() if session_path.exists() else None
    session = json.loads(session_raw.decode('utf-8-sig')) if session_raw else {}
    proposal, changed = refresh_suite_proposal(suite, verified, current_case=session.get('current_case'))
    receipt = dict(format='bb-boss-queue-refresh-proposal-v1',
                   source_suite_sha256=hashlib.sha256(source).hexdigest(),
                   source_session_sha256=hashlib.sha256(session_raw).hexdigest() if session_raw else None,
                   current_case=session.get('current_case'), changed_cases=changed,
                   interpretation='Only adapter-missing cases become pending. No gameplay outcome is asserted.',
                   suite=proposal)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    print(f'Prepared {len(changed)} newly verified pending cases; live suite and session unchanged.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
