from collections import Counter
from copy import deepcopy
import json

import pytest

from backend.diagnosis.catalogue_loader import DEFAULT_CATALOGUE_DIR, load_catalogues
from backend.diagnosis.probability_estimator import (
    cross_validation_folds, evaluate, fit_model, load_traces, main, stratified_split,
)


@pytest.fixture
def catalogue():
    return load_catalogues(research_mode=True)


def experiment(catalogue, name, scenario, hypothesis, outcome='running'):
    observation = {
        'test_identifier': 'redis_runtime_state', 'target_identifier': 'container-id',
        'execution_status': 'completed', 'observed_outcome': outcome,
        'timestamp': '2026-12-08T10:00:00+00:00',
    }
    unavailable = {
        **observation, 'test_identifier': 'redis_service_health',
        'execution_status': 'unavailable', 'observed_outcome': None,
    }
    return {
        'schema_version': 1, 'run_id': name, 'scenario': scenario,
        'successful_experiment': True, 'fault_injection_verified': True,
        'restoration': {'success': True}, 'ground_truth': {'catalogue_hypothesis': hypothesis},
        'model': {'model_id': catalogue.metadata['model']['model_id']},
        'investigation': {
            'result': {'observations': [observation, unavailable]},
            'evidence_records': [{'observation': observation, 'measurement_id': [name], 'metadata': {}}],
        },
    }


def save(directory, document, name=None):
    file = directory / f'{name or document["run_id"]}.json'
    file.write_text(json.dumps(document))
    return file


@pytest.fixture
def dataset(tmp_path, catalogue):
    samples = tmp_path / 'traces'
    samples.mkdir()
    for i in range(6):
        save(samples, experiment(catalogue, f'fault-{i}', 'redis-stopped', 'redis_process_stopped', 'stopped'))
        save(samples, experiment(catalogue, f'healthy-{i}', 'healthy', None))
        save(samples, experiment(catalogue, f'unknown-{i}', 'novel', 'other_unknown'))
    return samples


def test_empirical_rows_and_counts_preserve_the_baseline(catalogue, dataset):
    traces, fingerprint = load_traces(dataset, catalogue)
    baseline = deepcopy(catalogue.metadata['model'])
    model = fit_model(catalogue, traces, alpha=2)
    hypothesis, test = 'redis_process_stopped', 'redis_runtime_state'
    assert len(fingerprint) == 64
    assert model['status'] == 'calibrated'
    assert model['training_counts'] == {
        hypothesis: {test: {'samples': 6, 'outcomes': {'running': 0, 'stopped': 6, 'restarting': 0}}}
    }
    assert model['likelihoods'][test][hypothesis] == pytest.approx({'running': 1/6, 'stopped': 2/3, 'restarting': 1/6})
    assert model['priors'] == baseline['priors']
    for test_id, rows in baseline['likelihoods'].items():
        for hyp, row in rows.items():
            if (test_id, hyp) != (test, hypothesis):
                assert model['likelihoods'][test_id][hyp] == row
    assert catalogue.metadata['model'] == baseline
    assert fit_model(catalogue, [t for t in traces if t.hypothesis is None], 1)['status'] == 'provisional'


def test_stratified_splits_and_leave_one_out(catalogue, dataset):
    traces, _ = load_traces(dataset, catalogue)
    training, held_out = stratified_split(traces, 1/3, 42)
    assert not ({t.run_id for t in training} & {t.run_id for t in held_out})
    assert Counter(t.scenario for t in held_out) == {'healthy': 2, 'novel': 2, 'redis-stopped': 2}
    folds = cross_validation_folds(traces, 3, 42)
    assert all(Counter(t.scenario for t in fold) == Counter(t.scenario for t in held_out) for fold in folds)
    assert Counter(t.run_id for fold in folds for t in fold) == Counter(t.run_id for t in traces)
    assert folds == cross_validation_folds(list(reversed(traces)), 3, 42)
    assert all(len(fold) == 1 for fold in cross_validation_folds(traces, len(traces), 42))
    provisional, calibrated = evaluate(catalogue, [(training, held_out)], 1)
    for result in (provisional, calibrated):
        assert result['Held-out runs'] == 6
        assert result['Runs with a modelled truth label'] == 4
        assert result['Healthy control false-positive rate'] == 0
        assert result['Unknown control false-positive rate'] == 0
        assert result['Abstention rate'] == 1


@pytest.mark.parametrize('error', ['duplicate', 'missing admission', 'unknown label', 'unverified', 'failure outcome'])
def test_rejects_inconsistent_source_data(tmp_path, catalogue, error):
    doc = experiment(catalogue, 'test', 'healthy', None)
    if error == 'duplicate':
        save(tmp_path, doc, name='duplicate')
    elif error == 'missing admission':
        doc['investigation']['evidence_records'].clear()
    elif error == 'unknown label':
        doc['ground_truth']['catalogue_hypothesis'] = 'not_in_catalogue'
    elif error == 'unverified':
        doc['investigation']['evidence_records'][0]['metadata']['identity_verified'] = False
    else:
        doc['investigation']['result']['observations'][1]['observed_outcome'] = 'running'
    save(tmp_path, doc)
    with pytest.raises(ValueError, match=r'\.json:'):
        load_traces(tmp_path, catalogue)


def test_cli_writes_validated_model_and_protects_baseline(catalogue, dataset, tmp_path, capsys):
    destination = tmp_path / 'generated' / 'model.json'
    args = ['--input', str(dataset)]
    assert main([*args, '--output', str(destination), '--alpha', '2', '--leave-one-out']) == 0
    model = load_catalogues(research_mode=True, probabilities_path=destination).metadata['model']
    assert model['calibration']['alpha'] == 2
    assert model['calibration']['evaluation']['folds'] == 18
    assert model['source_dataset'] == str(dataset)
    assert not model['usage_policy']['live_diagnosis']
    output = capsys.readouterr().out
    assert 'Provisional Catalogue | Calibrated Catalogue' in output
    assert 'Leave-one-out (18 out-of-fold predictions)' in output
    baseline_path = DEFAULT_CATALOGUE_DIR / 'probabilities.json'
    baseline = baseline_path.read_bytes()
    assert main([*args, '--output', str(baseline_path)]) == 1
    assert baseline_path.read_bytes() == baseline
    with pytest.raises(PermissionError):
        load_catalogues(probabilities_path=destination)


@pytest.mark.parametrize('alpha', [0, -1, float('inf'), float('nan')])
def test_rejects_invalid_alpha(catalogue, alpha):
    with pytest.raises(ValueError, match='alpha'):
        fit_model(catalogue, [], alpha)


def test_no_fault_labelled_healthy_runs_fit_the_null_row_and_score_as_healthy(tmp_path, catalogue):
    from backend.diagnosis.probability_estimator import out_of_fold_predictions, per_scenario, summarize
    samples = tmp_path / 'phaseB'
    samples.mkdir()
    for i in range(6):
        save(samples, experiment(catalogue, f'fault-{i}', 'redis_stopped', 'redis_process_stopped', 'stopped'))
        save(samples, experiment(catalogue, f'healthy-{i}', 'healthy', 'no_fault'))
    traces, _ = load_traces(samples, catalogue)
    model = fit_model(catalogue, traces, alpha=1)
    assert model['training_counts']['no_fault']['redis_runtime_state']['outcomes']['running'] == 6
    folds = cross_validation_folds(traces, 3, 42)
    splits = [([t for j, f in enumerate(folds) if j != i for t in f], fold) for i, fold in enumerate(folds)]
    baseline, calibrated = out_of_fold_predictions(catalogue, splits, 1, confidence_threshold=0.5)
    summary = summarize(calibrated, ())
    assert summary['Healthy controls'] == 6 and summary['Fault runs'] == 6
    assert summary['Healthy control false-positive rate'] == 0
    rows = per_scenario(calibrated)
    assert set(rows) == {'healthy', 'redis_stopped'}
    assert all(row['correct'] + row['wrong'] + row['abstain'] == row['runs'] == 6 for row in rows.values())


def test_prior_strength_keeps_unseen_outcomes_near_the_engineering_estimate(tmp_path, catalogue):
    samples = tmp_path / 'stopped'
    samples.mkdir()
    for i in range(6):
        save(samples, experiment(catalogue, f'fault-{i}', 'redis_stopped', 'redis_process_stopped', 'stopped'))
    traces, _ = load_traces(samples, catalogue)
    base = catalogue.metadata['model']['likelihoods']['redis_runtime_state']['redis_process_stopped']
    flat = fit_model(catalogue, traces, alpha=0.1)['likelihoods']['redis_runtime_state']['redis_process_stopped']
    tied = fit_model(catalogue, traces, alpha=0.1, prior_strength=5)['likelihoods']['redis_runtime_state'][
        'redis_process_stopped']
    assert sum(tied.values()) == pytest.approx(1)
    assert tied['restarting'] == pytest.approx((0.1 + 5 * base['restarting']) / (6 + 0.3 + 5))
    assert tied['restarting'] > flat['restarting']
    assert tied['stopped'] > 0.5
    with pytest.raises(ValueError):
        fit_model(catalogue, traces, alpha=0.1, prior_strength=-1)
