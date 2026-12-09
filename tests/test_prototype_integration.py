"""Regression coverage for the diagnostic/twin boundary: the public bridge and trace export."""
from datetime import datetime, timezone
import importlib
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from backend.core.models import (
    BeliefState, Decision, ExecutionStatus, InvestigationResult as CoreResult, LiveInvestigationResult, Observation,
)

from backend.collectors.tcp_probe import helper_source_sha

api = importlib.import_module('backend.api.investigate')

PROJECT = 'infrasage-lab'
IDS = {'vote': 'a' * 64, 'redis': 'b' * 64, 'worker': 'c' * 64, 'db': 'd' * 64, 'result': 'e' * 64}
BACK_TIER = '1' * 64
HELPER = 'sha256:' + 'f' * 64


@pytest.mark.parametrize('outcome', ['running', 'stopped', 'restarting', 'connected', 'refused', 'timeout'])
def test_api_preserves_diagnostic_outcome_semantics(outcome):
    assert api._map_outcome(outcome) == outcome


def test_service_resolution_rejects_ambiguous_compose_identity():
    client = MagicMock()
    client.containers.list.return_value = [MagicMock(), MagicMock()]
    with pytest.raises((ValueError, RuntimeError)):
        api._resolve_container(client, PROJECT, 'redis')
    assert client.containers.list.call_args.kwargs['all'] is True


@pytest.mark.parametrize('failure_phase', ['start_measurement', 'stop_measurement'])
def test_energy_telemetry_failure_does_not_discard_collected_evidence(failure_phase):
    raw = {'test_id': 'redis_runtime_state', 'status': 'completed', 'data': {'status': 'stopped'}}
    action = MagicMock(return_value=raw)
    energy = MagicMock()
    getattr(energy, failure_phase).side_effect = RuntimeError('measurement unavailable')
    evidence, joules, method = api._measure_action(energy, action)
    assert evidence is raw
    assert joules is None
    assert method == 'not_measured'
    action.assert_called_once_with()


def _live(hypothesis, *, observations=()):
    decision = Decision.ABSTAIN if hypothesis is None else Decision.DIAGNOSED
    beliefs = {hypothesis or 'other_unknown': .9, 'redis_process_stopped' if hypothesis != 'redis_process_stopped'
               else 'no_fault': .1}
    result = CoreResult(decision, 'test', hypothesis, beliefs, [BeliefState(beliefs)], list(observations), [], 0., 0.)
    return LiveInvestigationResult(result, [{'event': 'started'}], [], [], .01)


@pytest.fixture
def bridge(monkeypatch):
    """A twin-shaped Compose project: five services on one back-tier network, no Docker access."""
    client = MagicMock()
    containers = {}
    for index, (service, cid) in enumerate(IDS.items(), start=2):
        container = MagicMock()
        container.id = cid
        container.attrs = {
            'Config': {'Labels': {'com.docker.compose.project': PROJECT, 'com.docker.compose.service': service}},
            'State': {'Status': 'running'},
            'NetworkSettings': {
                'Networks': {f'{PROJECT}_back-tier': {'NetworkID': BACK_TIER, 'IPAddress': f'172.18.0.{index}'}},
                'Ports': {'80/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '8080' if service == 'vote' else '8081'}]}
                if service in ('vote', 'result') else {},
            },
        }
        containers[service] = container

    def list_containers(*, all, filters):
        assert all is True
        labels = dict(value.split('=', 1) for value in filters['label'])
        assert labels['com.docker.compose.project'] == PROJECT
        return [containers[labels['com.docker.compose.service']]]

    back_tier = MagicMock(id=BACK_TIER)
    back_tier.name = f'{PROJECT}_back-tier'

    def list_networks(*, filters):
        labels = dict(value.split('=', 1) for value in filters['label'])
        return [back_tier] if labels['com.docker.compose.network'] == 'back-tier' else []

    client.containers.list.side_effect = list_containers
    client.networks.list.side_effect = list_networks
    client.images.get.return_value.id = HELPER
    client.images.get.return_value.attrs = {'Config': {'Labels': {
        'org.infrasage.tcp-probe': 'v1', 'org.infrasage.tcp-probe.sha256': helper_source_sha(),
    }}}
    monkeypatch.setattr(api.docker, 'from_env', lambda **kwargs: client)
    manager = MagicMock()
    monkeypatch.setattr(api, 'CollectorManager', lambda loaded: manager)
    run = MagicMock(return_value=_live(None))
    monkeypatch.setattr(api, 'run_voting_app_investigation', run)
    return client, manager, containers, run


def test_bridge_binds_every_service_by_compose_labels_and_maps_roles_to_back_tier(bridge):
    client, manager, containers, run = bridge
    result = api.investigate(api.LabTarget())
    config = run.call_args.args[2]
    context = config.probe_context
    assert context.containers == IDS
    assert context.networks == {'redis-tier': BACK_TIER, 'db-tier': BACK_TIER}
    assert context.endpoints == {'redis': ('172.18.0.3', 6379), 'db': ('172.18.0.5', 5432)}
    assert context.urls == {'vote': 'http://127.0.0.1:8080/', 'result': 'http://127.0.0.1:8081/'}
    assert context.helper_image == HELPER
    assert config.probe_config['helper_image'] == HELPER
    assert config.probe_config['redis_host'] == '172.18.0.3'
    assert config.redis_target == {'container_id': IDS['redis']}
    assert config.worker_target == {'container_id': IDS['worker']}
    assert len(config.test_ids) == 18
    assert result.decision == 'abstain' and result.abstained is True
    client.close.assert_called_once_with()
    manager.close.assert_called_once_with()


def test_bridge_prefers_role_networks_when_the_project_has_them(bridge):
    client, _, containers, run = bridge
    tiers = {}
    for name, nid in (('redis-tier', '2' * 64), ('db-tier', '3' * 64)):
        tiers[name] = MagicMock(id=nid)
        tiers[name].name = f'{PROJECT}_{name}'
    client.networks.list.side_effect = lambda *, filters: [
        tiers[label.split('=', 1)[1]] for label in filters['label']
        if label.startswith('com.docker.compose.network=') and label.split('=', 1)[1] in tiers]
    containers['redis'].attrs['NetworkSettings']['Networks'] = {
        f'{PROJECT}_redis-tier': {'NetworkID': '2' * 64, 'IPAddress': '10.0.0.2'}}
    api.investigate(api.LabTarget())
    context = run.call_args.args[2].probe_context
    assert context.networks == {'redis-tier': '2' * 64, 'db-tier': '3' * 64}
    assert context.endpoints['redis'] == ('10.0.0.2', 6379)
    assert 'db' not in context.endpoints  # db is not on the db-tier network here


def test_bridge_refuses_a_project_without_networks(bridge):
    client, manager, _, run = bridge
    client.networks.list.side_effect = lambda *, filters: []
    with pytest.raises(ValueError, match='back-tier'):
        api.investigate(api.LabTarget())
    run.assert_not_called()
    client.close.assert_called_once_with()


@pytest.mark.parametrize('reason', ['missing_helper', 'outdated_helper', 'no_redis_endpoint'])
def test_bridge_keeps_runtime_checks_without_tcp_prerequisites(bridge, reason):
    client, manager, containers, run = bridge
    if reason == 'missing_helper':
        client.images.get.side_effect = api.docker.errors.ImageNotFound('missing')
    elif reason == 'outdated_helper':
        client.images.get.return_value.attrs['Config']['Labels']['org.infrasage.tcp-probe.sha256'] = 'outdated'
    else:
        containers['redis'].attrs['NetworkSettings']['Networks'] = {}
    api.investigate(api.LabTarget())
    config = run.call_args.args[2]
    assert config.probe_config is None
    # Same binding as the launcher's runtime-only mode; extended runtime probes stay bound.
    assert {'redis_runtime_state', 'postgres_runtime_state', 'worker_exit_reason'} <= set(config.test_ids)
    client.close.assert_called_once_with()
    manager.close.assert_called_once_with()


@pytest.mark.parametrize('exhaustive', [False, True])
def test_bridge_stopping_matches_launcher_defaults_or_runs_every_probe(bridge, exhaustive):
    _, _, _, run = bridge
    result = api.investigate(api.LabTarget(), exhaustive=exhaustive)
    stopping = run.call_args.args[4]
    if exhaustive:
        assert stopping.confidence_threshold == 1.0
        assert stopping.max_tests == len(run.call_args.args[2].test_ids)
        assert stopping.minimum_information_gain_bits == 0.0
    else:
        assert stopping.confidence_threshold == api.DEFAULT_CONFIDENCE
        assert stopping.max_tests == api.DEFAULT_MAX_ATTEMPTS
    assert result.payload['stopping']['exhaustive'] is exhaustive
    assert run.call_args.kwargs['energy_measure'] is None


def test_bridge_reports_healthy_as_no_fault_with_full_payload(bridge):
    _, _, _, run = bridge
    stamp = datetime.now(timezone.utc)
    observations = [Observation('redis_runtime_state', 'docker:' + IDS['redis'], ExecutionStatus.COMPLETED,
                                'running', .02, timestamp=stamp),
                    Observation('vote_http_check', 'http:vote', ExecutionStatus.UNAVAILABLE, timestamp=stamp)]
    run.return_value = _live('no_fault', observations=observations)
    result = api.investigate(api.LabTarget())
    assert result.decision == 'no_fault' and result.abstained is False
    assert result.payload['healthy'] is True
    assert result.payload['model']['status'] == 'calibrated'
    assert [(t.test_id, t.outcome, t.execution_status) for t in result.tests] == [
        ('redis_runtime_state', 'running', 'completed'), ('vote_http_check', 'unknown', 'error')]
    assert result.tests[0].latency_ms == 20 and result.tests[0].energy_method == 'not_measured'
    json.dumps(result.payload, allow_nan=False)


def test_bridge_records_measured_energy_only_for_valid_readings(bridge):
    _, _, _, run = bridge
    energy = MagicMock()
    energy.stop_measurement.return_value = MagicMock(energy_joules=1.5, energy_method='measured')

    def fake_run(*args, energy_measure=None, **kwargs):
        evidence, joules, method = energy_measure('redis_runtime_state', lambda: 'evidence')
        assert (evidence, joules, method) == ('evidence', 1.5, 'measured')
        observation = Observation('redis_runtime_state', 'docker:' + IDS['redis'], ExecutionStatus.COMPLETED,
                                  'running', .01, measured_energy_joules=joules)
        return _live('redis_process_stopped', observations=[observation])

    run.side_effect = fake_run
    result = api.investigate(api.LabTarget(), energy)
    assert result.tests[0].energy_joules == 1.5 and result.tests[0].energy_method == 'measured'


@pytest.mark.parametrize('baseline_ok', [True, False])
def test_generated_twin_success_and_failure_records_validate(tmp_path, monkeypatch, baseline_ok):
    import jsonschema
    from backend.twin.ground_truth import store
    from backend.twin.runner import experiment

    monkeypatch.setattr(experiment, 'RUNS_DIR', tmp_path / 'runs')
    monkeypatch.setattr(store, 'DIR', tmp_path / 'ground_truth')
    monkeypatch.setattr(experiment.lab, 'reset', lambda: None)
    monkeypatch.setattr(experiment.lab, 'down', lambda: None)
    monkeypatch.setattr(experiment.lab, 'residue', lambda: {'containers': [], 'networks': [], 'volumes': []})
    monkeypatch.setattr(experiment.lab, 'check_baseline', lambda **kwargs: {'ok': baseline_ok})
    monkeypatch.setattr(experiment, 'run_workload', lambda **kwargs: [])
    monkeypatch.setattr(experiment.injector, 'apply', lambda fault, project: {
        'method': 'docker_stop', 'status': 'verified',
        'injected_at': datetime.now(timezone.utc).isoformat(),
    })
    monkeypatch.setattr(experiment.injector, 'revert', lambda fault, project: {'status': 'verified'})
    record = experiment.run('redis_process_stopped', seed=420,
                            run_id='redis_process_stopped-0001', warmup_seconds=0,
                            investigate=experiment.stub_investigate)
    assert record['lab_status'] == ('valid' if baseline_ok else 'invalid_baseline')
    schema_path = Path(__file__).resolve().parents[1] / 'experiments/schema/run_record.schema.json'
    jsonschema.validate(record, json.loads(schema_path.read_text()),
                        format_checker=jsonschema.FormatChecker())


def test_run_record_schema_accepts_every_catalogue_outcome():
    import yaml

    root = Path(__file__).resolve().parents[1]
    schema = json.loads((root / 'experiments/schema/run_record.schema.json').read_text())
    enum = schema['properties']['diagnosis']['properties']['tests']['items']['properties']['outcome']['enum']
    catalogue = yaml.safe_load((root / 'backend/diagnosis/catalogues/tests.yaml').read_text())['tests']
    outcomes = {outcome for test in catalogue.values() for outcome in test.get('outcomes') or []}
    assert outcomes - set(enum) == set()


# --- twin runs feed the single estimator -------------------------------------------------------

def _twin_run(runs, run_id, *, label='redis_process_stopped', outcome='stopped', split='calibration',
              lab_status='valid', injection='verified', failed_attempt=False, sidecar=True):
    """Write a twin run record plus the engine payload the bridge would have produced."""
    from backend.diagnosis.catalogue_loader import load_catalogues

    stamp = datetime.now(timezone.utc)
    completed = Observation('redis_runtime_state', 'docker:' + IDS['redis'], ExecutionStatus.COMPLETED,
                            outcome, .01, timestamp=stamp)
    observations = [completed]
    if failed_attempt:
        observations.append(Observation('worker_redis_connectivity', 'docker:' + IDS['worker'],
                                        ExecutionStatus.FAILED, timestamp=stamp))
    live = _live(label if label != 'other_unknown' else None, observations=observations)
    from backend.core.models import Evidence
    live.evidence_records.append(Evidence(completed, {'identity_verified': True}, ('docker', IDS['redis'], 'state')))
    model = load_catalogues(research_mode=True).metadata['model']
    payload = json.loads(json.dumps({
        'model': {k: model[k] for k in ('model_id', 'version', 'status')},
        'stopping': {'exhaustive': split == 'calibration'}, 'healthy': False,
        'investigation': __import__('dataclasses').asdict(live)}, default=str))
    reference = f'investigations/{run_id}.json'
    if sidecar:
        (runs / 'investigations').mkdir(parents=True, exist_ok=True)
        (runs / reference).write_text(json.dumps(payload))
    record = {'run_id': run_id, 'split': split, 'seed': 420, 'scenario': label, 'lab_status': lab_status,
              'injection': {'status': injection}, 'ground_truth_label': label,
              'diagnosis': {'tests': [{'test_id': o.test_identifier, 'raw_reference': reference}
                                      for o in observations]}}
    (runs / f'{run_id}.json').write_text(json.dumps(record))


def test_exported_twin_runs_load_through_the_estimator(tmp_path):
    from backend.diagnosis.catalogue_loader import load_catalogues
    from backend.diagnosis.probability_estimator import fit_model, load_traces
    from backend.twin.scoring.export_traces import export

    runs, out = tmp_path / 'runs', tmp_path / 'traces'
    runs.mkdir()
    _twin_run(runs, 'redis_process_stopped-0001', failed_attempt=True)
    _twin_run(runs, 'other_unknown-0001', label='other_unknown', outcome='running')
    assert len(export(runs, out)) == 2

    catalogue = load_catalogues(research_mode=True)
    traces, _ = load_traces(out, catalogue)
    by_id = {trace.run_id: trace for trace in traces}
    stopped = by_id['twin-redis_process_stopped-0001']
    assert stopped.hypothesis == 'redis_process_stopped'
    assert [(o.test_identifier, o.observed_outcome) for o in stopped.observations] == [
        ('redis_runtime_state', 'stopped')]
    assert stopped.attempts == 2  # the failed acquisition is counted, never used as evidence
    model = fit_model(catalogue, traces, .1, prior_strength=5)
    assert model['training_counts']['redis_process_stopped']['redis_runtime_state']['outcomes']['stopped'] == 1
    assert 'other_unknown' not in model['training_counts']  # open-world control is never fitted


@pytest.mark.parametrize('changes', [
    {'lab_status': 'dirty'}, {'injection': 'failed'}, {'split': 'evaluation'}, {'sidecar': False},
])
def test_export_skips_unverified_unrestored_held_out_or_incomplete_runs(tmp_path, changes):
    from backend.twin.scoring.export_traces import export

    runs = tmp_path / 'runs'
    runs.mkdir()
    _twin_run(runs, 'redis_process_stopped-0001', **changes)
    assert export(runs, tmp_path / 'traces') == []


def test_validation_runs_are_excluded_from_loading(tmp_path, monkeypatch):
    from backend.twin.scoring import aggregate
    monkeypatch.setattr(aggregate, 'RUNS_DIR', tmp_path)
    for rid in ('validation-repro-001', 'redis_process_stopped-0001'):
        (tmp_path / (rid + '.json')).write_text(json.dumps({'run_id': rid}))
    (tmp_path / 'investigations').mkdir()
    (tmp_path / 'investigations' / 'redis_process_stopped-0001.json').write_text('{}')
    assert [run['run_id'] for run in aggregate.load_runs()] == ['redis_process_stopped-0001']


@pytest.mark.parametrize('reading, expected', [((2.0, 'measured'), (2.0, 'measured')),
                                               ((float('nan'), 'measured'), (None, 'not_measured')),
                                               ((None, 'not_measured'), (None, 'not_measured'))])
def test_adapter_energy_hook_wraps_one_acquisition(reading, expected):
    from backend.core.models import Evidence
    from lab.voting_app_diagnostics import VotingAppDiagnostics, build_investigation_config

    config = build_investigation_config({'container_id': IDS['redis']}, {'container_id': IDS['worker']},
                                        runtime_only=True)
    calls = []

    def measure(test_id, action):
        calls.append(test_id)
        return (action(), *reading)

    adapter = VotingAppDiagnostics(MagicMock(), config, measure)
    observation = Observation('redis_runtime_state', 'docker:' + IDS['redis'], ExecutionStatus.COMPLETED, 'running')
    adapter._acquire = MagicMock(return_value=Evidence(observation, {'identity_verified': True}))
    binding = MagicMock()
    binding.test.identifier = 'redis_runtime_state'
    evidence = adapter.execute(binding, deadline_seconds=1)
    adapter._acquire.assert_called_once_with(binding, deadline_seconds=1)
    assert calls == ['redis_runtime_state']
    assert (evidence.observation.measured_energy_joules, evidence.metadata['energy_method']) == expected
    assert evidence.observation.observed_outcome == 'running' and evidence.metadata['identity_verified'] is True


def test_adapter_without_energy_hook_returns_the_acquired_evidence_unchanged():
    from lab.voting_app_diagnostics import VotingAppDiagnostics, build_investigation_config

    config = build_investigation_config({'container_id': IDS['redis']}, {'container_id': IDS['worker']},
                                        runtime_only=True)
    adapter = VotingAppDiagnostics(MagicMock(), config)
    sentinel = object()
    adapter._acquire = MagicMock(return_value=sentinel)
    assert adapter.execute(MagicMock(), deadline_seconds=1) is sentinel


def test_bridge_probes_the_pre_fault_redis_endpoint_when_redis_lost_its_address(bridge):
    _, _, containers, run = bridge
    containers['redis'].attrs['NetworkSettings']['Networks'] = {}  # stopped: no IP
    api.investigate(api.LabTarget(redis_host='172.18.0.3'))
    config = run.call_args.args[2]
    assert config.probe_context.endpoints['redis'] == ('172.18.0.3', 6379)
    assert config.probe_config['redis_host'] == '172.18.0.3'


def test_bridge_rejects_a_malformed_redis_host(bridge):
    with pytest.raises(ValueError):
        api.investigate(api.LabTarget(redis_host='redis; rm -rf /'))
