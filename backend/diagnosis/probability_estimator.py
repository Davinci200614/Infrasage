"""Fit offline likelihood rows and compare models on recorded, held-out evidence."""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import random
import sys
from tempfile import NamedTemporaryFile

from backend.core.models import Decision, ExecutionStatus, Observation
from backend.core.orchestrator import StoppingConfig, stopping_decision
from backend.diagnosis.bayesian import apply_observation
from backend.diagnosis.catalogue_loader import DEFAULT_CATALOGUE_DIR, LoadedCatalogues, load_catalogues


DEFAULT_OUTPUT = DEFAULT_CATALOGUE_DIR.parent / 'generated' / 'probabilities.calibrated.json'


@dataclass(frozen=True)
class Trace:
    run_id: str
    scenario: str
    hypothesis: str | None
    observations: tuple[Observation, ...]
    attempts: int


def _identifier(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} must be a nonempty string')
    return value


def _parse_trace(document, catalogue: LoadedCatalogues) -> Trace:
    if type(document['schema_version']) is not int or document['schema_version'] != 1:
        raise ValueError('unsupported experiment schema version')
    if (document['successful_experiment'] is not True or document['fault_injection_verified'] is not True
            or document['restoration']['success'] is not True):
        raise ValueError('experiment lacks verified ground truth or successful restoration')
    hypothesis = document['ground_truth']['catalogue_hypothesis']
    if hypothesis is not None and _identifier(hypothesis, 'hypothesis') not in catalogue.initial_prior:
        raise ValueError(f'ground-truth hypothesis {hypothesis!r} is outside the catalogue')
    if document['model']['model_id'] != catalogue.metadata['model']['model_id']:
        raise ValueError('trace model ID differs from the selected catalogue')

    investigation = document['investigation']
    attempts = investigation['result']['observations']
    records = investigation['evidence_records']
    if not isinstance(attempts, list) or not isinstance(records, list):
        raise ValueError('observations and evidence_records must be arrays')

    completed = []
    seen_tests = set()
    for attempt in attempts:
        test_id = attempt['test_identifier']
        if test_id not in catalogue.tests or test_id in seen_tests:
            raise ValueError(f'unknown or repeated attempted test {test_id!r}')
        seen_tests.add(test_id)
        status = ExecutionStatus(attempt['execution_status'])
        if status == ExecutionStatus.COMPLETED:
            completed.append(attempt)
        elif attempt['observed_outcome'] is not None:
            raise ValueError('an unsuccessful attempt contains an outcome')

    if [record['observation'] for record in records] != completed:
        raise ValueError('admitted evidence disagrees with completed observations')
    observations, seen_groups, seen_measurements = [], set(), set()
    for record in records:
        sample = record['observation']
        key = record['measurement_id']
        if not isinstance(record['metadata'], dict):
            raise ValueError('admitted evidence requires provenance')
        if record['metadata'].get('identity_verified', True) is not True:
            raise ValueError('admitted evidence contains an unverified identity')
        if not isinstance(key, list) or not key or any(not isinstance(v, str) or not v for v in key):
            raise ValueError('admitted evidence requires a measurement ID')
        test_id = sample['test_identifier']
        group = catalogue.test_metadata[test_id]['evidence_group']
        if group in seen_groups or tuple(key) in seen_measurements:
            raise ValueError('duplicate admitted measurement or evidence group')
        seen_groups.add(group)
        seen_measurements.add(tuple(key))
        outcome = sample['observed_outcome']
        if outcome not in catalogue.tests[test_id].outcomes:
            raise ValueError(f'unsupported outcome {outcome!r} for {test_id!r}')
        stamp = datetime.fromisoformat(sample['timestamp'])
        if stamp.utcoffset() is None:
            raise ValueError('admitted observation timestamp must have a timezone')
        observations.append(Observation(test_id, _identifier(sample['target_identifier'], 'target'),
                                        ExecutionStatus.COMPLETED, outcome, timestamp=stamp))
    return Trace(_identifier(document['run_id'], 'run ID'), _identifier(document['scenario'], 'scenario'),
                 hypothesis, tuple(observations), len(attempts))


def load_traces(directory: Path, catalogue: LoadedCatalogues) -> tuple[list[Trace], str]:
    """Load direct-engine or launcher-backed experiment exports, one record per run."""
    files = sorted(directory.glob('*.json'))
    if not files:
        raise ValueError(f'no experiment JSON files in {directory}')
    traces, run_ids, labels = [], set(), {}
    digest = hashlib.sha256()
    for file in files:
        try:
            raw = file.read_bytes()
            trace = _parse_trace(json.loads(raw), catalogue)
            if trace.run_id in run_ids:
                raise ValueError(f'duplicate run ID {trace.run_id}')
            if labels.setdefault(trace.scenario, trace.hypothesis) != trace.hypothesis:
                raise ValueError(f'inconsistent ground truth for scenario {trace.scenario}')
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeError, OSError) as error:
            raise ValueError(f'{file}: {error}') from error
        run_ids.add(trace.run_id)
        traces.append(trace)
        digest.update(file.name.encode('utf-8') + b'\0' + hashlib.sha256(raw).digest())
    return traces, digest.hexdigest()


def open_world_hypotheses(catalogue: LoadedCatalogues) -> tuple[str, ...]:
    return tuple(h for h, definition in catalogue.metadata['knowledge']['hypotheses'].items()
                 if definition.get('category') == 'open_world')


def fit_model(catalogue: LoadedCatalogues, training: list[Trace], alpha: float) -> dict:
    """Fit only measured fault/test rows, using a symmetric Dirichlet prior."""
    if not math.isfinite(alpha) or alpha <= 0:
        raise ValueError('alpha must be positive and finite')
    model = deepcopy(catalogue.metadata['model'])
    controls = open_world_hypotheses(catalogue)
    counts = defaultdict(Counter)
    for trace in training:
        if trace.hypothesis is None or trace.hypothesis in controls:
            continue
        for obs in trace.observations:
            counts[trace.hypothesis, obs.test_identifier][obs.observed_outcome] += 1

    training_counts = {}
    for (hypothesis, test_id), frequencies in sorted(counts.items()):
        vocabulary = catalogue.tests[test_id].outcomes
        samples = frequencies.total()
        row_counts = {outcome: frequencies[outcome] for outcome in vocabulary}
        denominator = samples + alpha * len(vocabulary)
        row = {outcome: (count + alpha) / denominator for outcome, count in row_counts.items()}
        if min(row.values()) <= 0:
            raise ValueError('alpha is outside the supported floating-point range')
        model['likelihoods'][test_id][hypothesis] = row
        training_counts.setdefault(hypothesis, {})[test_id] = {
            'samples': samples, 'outcomes': row_counts,
        }

    model['status'] = 'calibrated' if training_counts else 'provisional'
    model['training_counts'] = training_counts
    model['usage_policy']['live_diagnosis'] = False
    model['usage_policy']['reason'] = 'Offline, partial likelihood fit. Production diagnosis is unsupported.'
    return model


def _strata(traces: list[Trace], seed: int) -> list[list[Trace]]:
    groups = defaultdict(list)
    for trace in sorted(traces, key=lambda record: record.run_id):
        groups[trace.scenario].append(trace)
    rng = random.Random(seed)
    result = [groups[scenario] for scenario in sorted(groups)]
    for group in result:
        rng.shuffle(group)
    return result


def stratified_split(traces: list[Trace], fraction: float, seed: int) -> tuple[list[Trace], list[Trace]]:
    if not 0 < fraction < 1:
        raise ValueError('test fraction must be between zero and one')
    training, held_out = [], []
    for group in _strata(traces, seed):
        size = min(len(group) - 1, max(1, round(len(group) * fraction)))
        held_out.extend(group[:size])
        training.extend(group[size:])
    if not held_out:
        raise ValueError('stratified holdout needs at least one repeated scenario')
    return training, held_out


def cross_validation_folds(traces: list[Trace], folds: int, seed: int) -> list[list[Trace]]:
    if not 2 <= folds <= len(traces):
        raise ValueError('fold count must be between 2 and the number of runs')
    partitions = [[] for _ in range(folds)]
    index = 0
    for group in _strata(traces, seed):
        for trace in group:
            partitions[index % folds].append(trace)
            index += 1
    return partitions


@dataclass(frozen=True)
class Prediction:
    trace: Trace
    posterior: dict[str, float]
    top: str
    decision: Decision


def predict(catalogue: LoadedCatalogues, model: dict, traces: list[Trace]) -> list[Prediction]:
    """Rescore the same admitted evidence for both models and apply the terminal rule."""
    tests = {tid: replace(test, likelihoods=model['likelihoods'][tid]) for tid, test in catalogue.tests.items()}
    stopping = StoppingConfig(unknown_hypotheses=open_world_hypotheses(catalogue))
    predictions = []
    for trace in traces:
        beliefs = dict(model['priors'])
        for obs in trace.observations:
            beliefs = apply_observation(beliefs, tests[obs.test_identifier], obs)
        top = min(beliefs, key=lambda h: (-beliefs[h], h))
        decision, _ = stopping_decision(beliefs, (), trace.attempts, len(trace.observations), 0, stopping)
        predictions.append(Prediction(trace, beliefs, top, decision))
    return predictions


def summarize(predictions: list[Prediction], unknown: tuple[str, ...]) -> dict:
    labelled = [p for p in predictions if p.trace.hypothesis is not None]
    true_probabilities = [p.posterior[p.trace.hypothesis] for p in labelled]
    healthy = [p for p in predictions if p.trace.hypothesis is None]
    unknown_controls = [p for p in labelled if p.trace.hypothesis in unknown]

    def mean(values):
        return math.fsum(values) / len(values) if values else None

    return {
        'Held-out runs': len(predictions),
        'Runs with a modelled truth label': len(labelled),
        'Top-1 accuracy': mean([p.top == p.trace.hypothesis for p in labelled]),
        'Mean true-hypothesis posterior': mean(true_probabilities),
        'Multiclass Brier score': mean([
            math.fsum((prob - (h == p.trace.hypothesis)) ** 2 for h, prob in p.posterior.items())
            for p in labelled
        ]),
        'Log-loss': mean([-math.log(max(prob, 1e-15)) for prob in true_probabilities]),
        'Diagnosis rate': mean([p.decision == Decision.DIAGNOSED for p in predictions]),
        'Abstention rate': mean([p.decision == Decision.ABSTAIN for p in predictions]),
        'Healthy controls': len(healthy),
        'Healthy control false-positive rate': mean([p.decision == Decision.DIAGNOSED for p in healthy]),
        'Unknown controls': len(unknown_controls),
        'Unknown control false-positive rate': mean([p.decision == Decision.DIAGNOSED for p in unknown_controls]),
    }


def evaluate(catalogue, splits, alpha):
    baseline, calibrated = [], []
    for training, held_out in splits:
        baseline.extend(predict(catalogue, catalogue.metadata['model'], held_out))
        calibrated.extend(predict(catalogue, fit_model(catalogue, training, alpha), held_out))
    unknown = open_world_hypotheses(catalogue)
    return summarize(baseline, unknown), summarize(calibrated, unknown)


def _print_comparison(title, baseline, calibrated):
    def display(value):
        return 'n/a' if value is None else f'{value:.6f}' if isinstance(value, float) else str(value)

    print(f'\n{title}')
    print('| Metric | Provisional Catalogue | Calibrated Catalogue |')
    print('| --- | ---: | ---: |')
    for metric in baseline:
        print(f'| {metric} | {display(baseline[metric])} | {display(calibrated[metric])} |')


def _write_validated(model, output: Path, catalogue_directory: Path):
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps(model, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        load_catalogues(catalogue_directory, probabilities_path=temporary, research_mode=True)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path, help='Directory of labelled experiment JSON traces')
    parser.add_argument('--catalogues', type=Path, default=DEFAULT_CATALOGUE_DIR)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--alpha', type=float, default=1.0)
    parser.add_argument('--test-fraction', type=float, default=1 / 3)
    parser.add_argument('--seed', type=int, default=42)
    strategy = parser.add_mutually_exclusive_group()
    strategy.add_argument('--folds', type=int, default=3)
    strategy.add_argument('--leave-one-out', action='store_true')
    args = parser.parse_args(argv)

    try:
        output = args.output.resolve()
        if (output.is_relative_to(args.input.resolve())
                or any(output.is_relative_to(directory.resolve())
                       for directory in (args.catalogues, DEFAULT_CATALOGUE_DIR))):
            raise ValueError('output must be outside the input and baseline catalogue directories')
        catalogue = load_catalogues(args.catalogues, research_mode=True)
        traces, fingerprint = load_traces(args.input, catalogue)
        training, held_out = stratified_split(traces, args.test_fraction, args.seed)
        folds = cross_validation_folds(traces, len(traces) if args.leave_one_out else args.folds, args.seed)
        holdout_scores = evaluate(catalogue, [(training, held_out)], args.alpha)
        cv_scores = evaluate(catalogue, [
            ([trace for index, fold in enumerate(folds) if index != held_index for trace in fold], held_fold)
            for held_index, held_fold in enumerate(folds)
        ], args.alpha)
        model = fit_model(catalogue, traces, args.alpha)
        model.update(version=f'{model["version"]}+offline', source_dataset=str(args.input),
                     calibration={
                         'method': 'symmetric_dirichlet', 'alpha': args.alpha,
                         'dataset_sha256': fingerprint, 'runs': len(traces),
                         'scenario_counts': dict(sorted(Counter(trace.scenario for trace in traces).items())),
                         'baseline_model_id': catalogue.metadata['model']['model_id'],
                         'baseline_version': catalogue.metadata['model']['version'],
                         'control_policy': 'Healthy and open-world controls excluded from fitting',
                         'evaluation': {'seed': args.seed, 'test_fraction': args.test_fraction,
                                        'folds': len(folds), 'leave_one_out': args.leave_one_out},
                     })
        _write_validated(model, output, args.catalogues)
    except (ValueError, ArithmeticError, OSError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1

    print(f'Loaded {len(traces)} runs from {args.input}.')
    print('Both models replay the same admitted evidence at the 0.95 diagnosis threshold.')
    _print_comparison(f'Stratified holdout ({len(training)} train / {len(held_out)} test)', *holdout_scores)
    title = 'Leave-one-out' if args.leave_one_out else f'{len(folds)}-fold stratified cross-validation'
    _print_comparison(f'{title} ({len(traces)} out-of-fold predictions)', *cv_scores)
    rows = sum(len(tests) for tests in model['training_counts'].values())
    print(f'\nWrote {model["status"]} model with {rows} fitted rows from the full dataset to {args.output}.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
