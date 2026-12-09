#!/usr/bin/env python3
"""Score fixed likelihood models on held-out labelled traces, without fitting anything.

The estimator CLI fits and splits its own input. This script answers a different
question: how do already-built models (for example the bundled model and a twin-fitted
candidate) perform on evaluation runs neither was fitted on? Every model replays the same
admitted evidence with the estimator's own predict() and summarize().
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))

from backend.diagnosis.catalogue_loader import DEFAULT_CATALOGUE_DIR, load_catalogues  # noqa: E402
from backend.diagnosis.probability_estimator import (  # noqa: E402
    load_traces, open_world_hypotheses, per_scenario, predict, summarize,
)


def _model(spec: str) -> tuple[str, Path]:
    name, separator, path = spec.partition('=')
    if not separator or not name or not path:
        raise argparse.ArgumentTypeError('use NAME=PATH')
    return name, Path(path)


def score(input_dir: Path, models: list[tuple[str, Path]], catalogues: Path = DEFAULT_CATALOGUE_DIR,
          confidence_threshold: float = 0.80) -> dict[str, dict]:
    catalogue = load_catalogues(catalogues, research_mode=True)
    traces, fingerprint = load_traces(input_dir, catalogue)
    unknown = open_world_hypotheses(catalogue)
    report = {'_input': {'runs': len(traces), 'dataset_sha256': fingerprint}}
    for name, path in models:
        model = json.loads(path.read_text(encoding='utf-8'))
        predictions = predict(catalogue, model, traces, confidence_threshold)
        report[name] = {'summary': summarize(predictions, unknown), 'per_scenario': per_scenario(predictions),
                        'model': {'id': model.get('model_id'), 'version': model.get('version'),
                                  'status': model.get('status')}}
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='Directory of labelled held-out traces')
    parser.add_argument('--model', type=_model, action='append', required=True, help='NAME=PATH, repeatable')
    parser.add_argument('--catalogues', type=Path, default=DEFAULT_CATALOGUE_DIR)
    parser.add_argument('--confidence-threshold', type=float, default=0.80)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    try:
        report = score(args.input, args.model, args.catalogues, args.confidence_threshold)
    except (ValueError, OSError, KeyError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0
    names = [name for name, _ in args.model]
    print(f"{report['_input']['runs']} held-out runs, threshold {args.confidence_threshold:.2f}")
    print('| Metric | ' + ' | '.join(names) + ' |')
    print('| --- |' + ' --- |' * len(names))
    for metric in report[names[0]]['summary']:
        cells = []
        for name in names:
            value = report[name]['summary'][metric]
            cells.append('n/a' if value is None else f'{value:.3f}' if isinstance(value, float) else str(value))
        print(f'| {metric} | ' + ' | '.join(cells) + ' |')
    print('\nPer scenario (correct/wrong/abstain of runs)')
    print('| Scenario | ' + ' | '.join(names) + ' |')
    print('| --- |' + ' --- |' * len(names))
    for scenario in report[names[0]]['per_scenario']:
        cells = [f"{r['correct']}/{r['wrong']}/{r['abstain']} of {r['runs']}"
                 for r in (report[name]['per_scenario'][scenario] for name in names)]
        print(f'| {scenario} | ' + ' | '.join(cells) + ' |')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
