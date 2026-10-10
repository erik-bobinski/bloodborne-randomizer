"""Export reviewed suppression instructions without original parameter row names."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from tools.plan_vanilla_suppression import build_complete_plan, serialize_plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--research', type=Path, default=Path('research'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    plan = build_complete_plan(args.research, {'goods_id': '1000', 'name': 'Blood Vial'})
    if plan.refusals:
        raise ValueError('refused suppression edits require review before template export')
    raw = serialize_plan(plan).encode('utf-8')
    data = json.loads(raw)
    for edit in data['edits']:
        edit['lot_name'] = None
    record = {'format': 'bb-player-suppression-template-v1',
              'plan_sha256': hashlib.sha256(raw).hexdigest(), 'plan': data}
    args.output.write_bytes((json.dumps(record, indent=2) + '\n').encode())


if __name__ == '__main__':
    main()
