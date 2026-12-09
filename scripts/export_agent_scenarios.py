#!/usr/bin/env python3
"""Export frozen twin runs as agent replay scenarios. Reads records only."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from backend.agent.evaluation import scenario_from_run  # noqa: E402


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs', type=Path, default=ROOT / 'experiments/runs',
                        help='Directory of frozen twin run records.')
    parser.add_argument('--out', type=Path, default=ROOT / 'experiments/data/agent/scenarios',
                        help='Directory for the generated scenarios.')
    parser.add_argument('--split', default='evaluation', help='Run split to export.')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    written = skipped = 0
    for path in sorted(args.runs.glob('*.json')):
        run = json.loads(path.read_text(encoding='utf-8'))
        if run.get('lab_status') != 'valid' or run.get('split') != args.split:
            continue
        try:
            scenario = scenario_from_run(run)
        except ValueError:
            skipped += 1
            continue
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / f"{scenario['name']}.json").write_text(
            json.dumps(scenario, indent=2), encoding='utf-8')
        written += 1
    print(f'{written} scenarios -> {args.out} ({skipped} runs without a posterior)')
    return 0 if written else 1


if __name__ == '__main__':
    raise SystemExit(main())
