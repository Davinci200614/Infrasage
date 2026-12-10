"""Offline checks for the LLM tool registry: schemas, validation and inference-tool wiring."""
from concurrent.futures import ThreadPoolExecutor
import json
from unittest.mock import MagicMock, Mock

import pytest
import yaml
from pydantic import ValidationError

from backend.core.models import Decision
from backend.daemon.incidents import append_incident
from lab.apps import voting_app as voting_app_module
from backend.tools import diagnosis, incident_tools, lab_access, registry
from backend.tools.schemas import PROBE_SERVICES
from backend.tools.store import INVESTIGATIONS, InvestigationStore
from lab.voting_app_diagnostics import CollectorManager, OPERATIONS
from lab import investigation_service
from lab import voting_app_diagnostics as diagnostics_module
from tests.test_live_investigation import (
    EXTENDED_ARGS, HELPER, PING, RID, RUNTIME, TCP, WID, WORKER, extended_raw, raw_result,
)

def test_schemas_derive_names_from_the_adapter_and_the_declared_compose():
    from backend.tools import schemas
    from lab.voting_app_descriptor import COMPOSE_PATH, VOTING_APP
    from lab.voting_app_probes import LIVE_PROBES
    declared = yaml.safe_load(COMPOSE_PATH.read_text(encoding='utf-8'))
    assert schemas.PROBE_SERVICES == LIVE_PROBES == dict(VOTING_APP.live_probes)
    assert set(schemas.SERVICE_NAMES) == set(declared['services']) == set(VOTING_APP.services)
    for service in schemas.SERVICE_NAMES:
        schemas.InspectServiceArgs(service=service)
    with pytest.raises(ValidationError):
        schemas.InspectServiceArgs(service='not-a-service')


PROBE_ARGS = ['--redis-id', RID, '--worker-id', WID, '--redis-host', 'redis',
              '--redis-port', '6379', '--helper-image', HELPER, *EXTENDED_ARGS]
TOOL_NAMES = ['list_services', 'inspect_service', 'get_logs', 'get_recent_events', 'test_connectivity',
              'explain_path', 'get_config_diff', 'run_probe', 'run_investigation', 'assess_investigation',
              'get_investigation',
              'list_incidents', 'get_incident', 'explain_hypothesis', 'compare_hypotheses']


def walk(node):
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def tool_parameters(name):
    return next(t['function']['parameters'] for t in registry.openai_tools() if t['function']['name'] == name)


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    """Never read the real daemon incident log, and start with an empty investigation store."""
    path = tmp_path / 'daemon' / 'incidents.jsonl'
    monkeypatch.setattr(incident_tools, 'INCIDENTS_PATH', path)
    INVESTIGATIONS.clear()
    yield path
    INVESTIGATIONS.clear()


@pytest.fixture
def lab_env(tmp_path, monkeypatch):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('{}')
    monkeypatch.setattr(voting_app_module, 'MANIFEST_PATH', manifest)
    client = MagicMock()
    monkeypatch.setattr(voting_app_module.docker, 'from_env', lambda **kwargs: client)
    lab = MagicMock()
    monkeypatch.setattr(voting_app_module, 'VotingAppLab', lambda *args: lab)
    monkeypatch.setattr(voting_app_module, 'resolve_investigation_args', lambda lab, client: (list(PROBE_ARGS), None))
    return client, lab


@pytest.fixture
def outcomes(monkeypatch):
    """Patch the collector so each probe returns a scripted raw outcome."""
    scripted = {}
    calls = []

    def scripted_manager(catalogue):
        manager = CollectorManager(catalogue)

        def execute(test, target, **kwargs):
            calls.append(test.identifier)
            return raw_result(test.identifier, scripted.get(test.identifier))
        manager.execute_investigation_test = Mock(side_effect=execute)
        manager._docker = lambda **kwargs: None
        return manager

    def extended(test_id, collector, context, deadline_at):
        calls.append(test_id)
        return extended_raw(test_id, scripted, context)

    monkeypatch.setattr(diagnostics_module, 'execute_probe', extended)
    monkeypatch.setattr(voting_app_module, 'CollectorManager', scripted_manager)
    monkeypatch.setattr(investigation_service, 'CollectorManager', scripted_manager)
    return scripted, calls


def test_schema_export_is_openai_and_ollama_compatible():
    tools = registry.openai_tools()
    assert [t['function']['name'] for t in tools] == TOOL_NAMES
    for tool in tools:
        assert tool['type'] == 'function'
        assert len(tool['function']['description']) > 60
        parameters = tool['function']['parameters']
        assert parameters['type'] == 'object' and parameters['additionalProperties'] is False
        assert not any(isinstance(n, dict) and ('$ref' in n or '$defs' in n) for n in walk(parameters))
    investigation = tool_parameters('run_investigation')['properties']
    assert investigation['confidence_threshold']['default'] == 0.80
    assert investigation['max_attempts']['default'] == 8
    assert investigation['policy']['default'] == 'ratio'
    assert investigation['resume_from']['default'] is None
    assert investigation['include_tests']['anyOf'][0]['items']['enum']
    assert tool_parameters('run_probe')['required'] == ['probe_name']
    assert {spec.layer for spec in registry.TOOL_REGISTRY.values()} == {'evidence', 'inference', 'sandbox_action'}
    # Only the opt-in sandbox tool writes, and only to disposable sandboxes.
    assert [spec.name for spec in registry.TOOL_REGISTRY.values() if spec.layer == 'sandbox_action'] == [
        'validate_in_twin']
    assert all(spec.enabled is None for spec in registry.TOOL_REGISTRY.values() if spec.layer != 'sandbox_action')
    json.dumps(tools)


def test_removed_tools_are_unknown():
    for name in ('get_lab_status', 'explain_trace_or_catalogue'):
        assert registry.dispatch(name, {}).error == f'Unknown tool: {name}'


def test_probe_literals_match_adapter_operations():
    from lab.voting_app_probes import EXTENDED_PROBES
    live = set(OPERATIONS) | set(EXTENDED_PROBES)
    assert set(PROBE_SERVICES) == live
    assert set(tool_parameters('run_probe')['properties']['probe_name']['enum']) == live
    assert {PROBE_SERVICES[test_id] for test_id in EXTENDED_PROBES} <= {'db', 'redis', 'result', 'vote', 'worker'}


@pytest.mark.parametrize('name,arguments', [
    ('run_probe', {'probe_name': 'postgres_connection_saturation'}),
    ('run_probe', {'probe_name': TCP, 'target_service': 'redis'}),
    ('run_probe', {}),
    ('run_investigation', {'confidence_threshold': 0}),
    ('run_investigation', {'confidence_threshold': 1.5}),
    ('run_investigation', {'max_attempts': -1}),
    ('run_investigation', {'max_attempts': True}),
    ('run_investigation', {'max_attempts': 21}),
    ('run_investigation', {'policy': 'random'}),
    ('run_investigation', {'unexpected': 1}),
    ('run_investigation', {'resume_from': 'not-hex'}),
    ('run_investigation', {'include_tests': ['not_a_probe']}),
    ('compare_hypotheses', {'hypothesis_a': 'Bad Id', 'hypothesis_b': 'no_fault'}),
    ('compare_hypotheses', {'hypothesis_a': 'no_fault'}),
    ('explain_path', {'from_service': 'redis', 'to_service': 'redis'}),
    ('list_services', {'verbose': True}),
    ('explain_hypothesis', {'hypothesis_id': 'Bad Id'}),
    ('get_investigation', {'investigation_id': 'not-hex'}),
    ('get_incident', {'incident_id': '../etc/passwd'}),
    ('list_incidents', {'limit': 0}),
    ('list_incidents', {'limit': 51}),
    ('run_investigation', '{not json'),
    ('run_investigation', '[1, 2]'),
])
def test_invalid_arguments_are_returned_not_raised(name, arguments, lab_env):
    client, lab = lab_env
    result = registry.dispatch(name, arguments)
    assert result.ok is False and result.error.startswith('Invalid arguments')
    lab.validate_resources.assert_not_called()


def test_unknown_tool_is_reported():
    result = registry.dispatch('inject_fault', {})
    assert not result.ok and result.error == 'Unknown tool: inject_fault'


def test_missing_manifest_and_docker_failure_are_data(tmp_path, monkeypatch):
    monkeypatch.setattr(voting_app_module, 'MANIFEST_PATH', tmp_path / 'absent.json')
    result = registry.dispatch('list_services', '{}')
    assert not result.ok and 'No Voting App manifest' in result.error
    (tmp_path / 'absent.json').write_text('{}')

    def unavailable(**kwargs):
        raise voting_app_module.docker.errors.DockerException('Docker unavailable')
    monkeypatch.setattr(voting_app_module.docker, 'from_env', unavailable)
    result = registry.dispatch('run_investigation', None)
    assert not result.ok and 'Docker unavailable' in result.error


def test_ownership_failure_closes_client(lab_env):
    client, lab = lab_env
    lab.validate_resources.side_effect = ValueError('ownership mismatch')
    result = registry.dispatch('list_services', {})
    assert not result.ok and 'ownership mismatch' in result.error
    client.close.assert_called_once()


@pytest.mark.parametrize('probe,service', [(RUNTIME, 'redis'), (WORKER, 'worker'), (PING, 'redis'), (TCP, 'worker')])
def test_run_probe_executes_exactly_one_test(probe, service, lab_env, outcomes):
    scripted, calls = outcomes
    scripted[PING] = 'healthy'
    result = registry.dispatch('run_probe', {'probe_name': probe})
    assert result.ok, result.error
    assert calls == [probe]
    assert result.data['target_service'] == service
    assert result.data['admitted'] is True
    assert result.data['observation']['test_identifier'] == probe
    assert 'decision' not in result.data
    assert registry.dispatch('run_probe', {'probe_name': probe, 'target_service': service}).ok


def test_run_probe_reports_runtime_only_tcp_skip(lab_env, monkeypatch, outcomes):
    _, calls = outcomes
    reason = 'Redis has no current IP on its owned network.'
    monkeypatch.setattr(voting_app_module, 'resolve_investigation_args', lambda lab, client: (
        ['--redis-id', RID, '--worker-id', WID, '--runtime-only', '--tcp-skip-reason', reason], reason))
    result = registry.dispatch('run_probe', {'probe_name': TCP})
    assert not result.ok and reason in result.error
    assert calls == []


def test_run_investigation_defaults_diagnose_worker_network_fault(lab_env, outcomes):
    scripted, calls = outcomes
    scripted.update({PING: 'healthy', TCP: 'network_unreachable', 'worker_network_attachment': 'redis_tier_detached'})
    result = registry.dispatch('run_investigation', {})
    assert result.ok, result.error
    assert result.data['stopping'] == {'max_attempts': 8, 'confidence_threshold': 0.8, 'policy': 'ratio'}
    assert TCP in calls or 'worker_network_attachment' in calls
    assert result.data['decision'] == Decision.DIAGNOSED
    assert result.data['diagnosed_hypothesis'] == 'worker_redis_network_failure'
    assert result.warnings == []
    identifier = result.data['investigation_id']

    for arguments in ({}, {'investigation_id': identifier}):
        explained = registry.dispatch('get_investigation', arguments)
        assert explained.ok and explained.data['source'] == 'investigation'
        assert explained.data['investigation_id'] == identifier
        assert [step['test_id'] for step in explained.data['steps']] == calls
        assert explained.data['steps'][-1]['leader_after']['hypothesis'] == 'worker_redis_network_failure'
    assert registry.last_investigation_explanation()['investigation_id'] == identifier


def test_run_investigation_warns_when_tcp_is_skipped(lab_env, monkeypatch, outcomes):
    reason = 'Redis has no current IP on its owned network.'
    monkeypatch.setattr(voting_app_module, 'resolve_investigation_args', lambda lab, client: (
        ['--redis-id', RID, '--worker-id', WID, '--runtime-only', '--tcp-skip-reason', reason], reason))
    result = registry.dispatch('run_investigation', {})
    assert result.ok, result.error
    assert result.warnings == [f'worker_redis_connectivity skipped: {reason}']
    assert '_warnings' not in result.data


def test_run_investigation_overrides_reach_stopping(lab_env, outcomes):
    scripted, calls = outcomes
    scripted.update({PING: 'healthy', TCP: 'network_unreachable'})
    result = registry.dispatch('run_investigation', json.dumps(
        {'confidence_threshold': 0.95, 'max_attempts': 2, 'policy': 'information_gain'}))
    assert result.ok, result.error
    assert result.data['stopping'] == {'max_attempts': 2, 'confidence_threshold': 0.95,
                                       'policy': 'information_gain'}
    assert len(calls) == 2
    assert result.data['decision'] == Decision.ABSTAIN


def test_run_investigation_resumes_the_stored_posterior_without_repeating_a_probe(lab_env, outcomes):
    scripted, calls = outcomes
    scripted.update({PING: 'healthy', TCP: 'network_unreachable'})
    first = registry.dispatch('run_investigation', {'max_attempts': 1, 'confidence_threshold': 0.99})
    assert first.ok, first.error
    identifier = first.data['investigation_id']
    ran_first = {row['test_id'] for row in first.data['verified_observations']} | {
        row['test_id'] for row in first.data['failed_checks']}
    assert ran_first
    calls.clear()

    second = registry.dispatch('run_investigation', json.dumps(
        {'resume_from': identifier, 'max_attempts': 4, 'confidence_threshold': 0.8}))
    assert second.ok, second.error
    assert second.data['resumed_from'] == identifier
    assert not ran_first & set(calls)
    assert not ran_first & {row['test_id'] for row in second.data['skipped_checks']}
    # A probe from the first round cannot be targeted again.
    repeated = registry.dispatch('run_investigation', json.dumps(
        {'resume_from': identifier, 'include_tests': sorted(ran_first)}))
    assert not repeated.ok and 'already ran' in repeated.error


def test_get_investigation_without_runs_or_unknown_id_is_an_error():
    assert 'call run_investigation first' in registry.dispatch('get_investigation', {}).error
    assert 'Unknown or expired' in registry.dispatch('get_investigation', {'investigation_id': 'a' * 12}).error
    assert registry.last_investigation_explanation() is None


def test_store_evicts_oldest_and_is_thread_safe():
    store = InvestigationStore(capacity=3)
    ids = [store.put({'n': n}) for n in range(5)]
    assert len(store) == 3
    assert store.get(ids[0]) is None and store.get(ids[1]) is None
    assert store.latest() == (ids[4], {'n': 4})
    concurrent = InvestigationStore(capacity=20)
    with ThreadPoolExecutor(max_workers=8) as pool:
        identifiers = list(pool.map(lambda n: concurrent.put({'n': n}), range(200)))
    assert len(set(identifiers)) == 200 and len(concurrent) == 20
    with pytest.raises(ValueError):
        InvestigationStore(capacity=0)


def test_compare_hypotheses_ranks_the_probes_that_separate_two_leaders():
    result = registry.dispatch('compare_hypotheses', {
        'hypothesis_a': 'redis_process_stopped', 'hypothesis_b': 'redis_service_degraded'})
    assert result.ok, result.error
    probes = [row['test_id'] for row in result.data['separating_probes']]
    assert 'redis_runtime_state' in probes[:2]
    assert all(0 < row['separation'] <= 1 for row in result.data['separating_probes'])
    assert result.data['observable_live']['redis_process_stopped'] is True
    repeated = registry.dispatch('compare_hypotheses', {
        'hypothesis_a': 'no_fault', 'hypothesis_b': 'no_fault'})
    assert not repeated.ok and 'different hypotheses' in repeated.error


def test_explain_hypothesis_lists_catalogue_with_observability():
    result = registry.dispatch('explain_hypothesis', {})
    assert result.ok and result.data['source'] == 'catalogue'
    rows = {row['id']: row for row in result.data['hypotheses']}
    assert len(rows) == 16
    # Every hypothesis, including the healthy baseline, now has a live probe that can support it.
    assert all(row['observable_live'] for row in rows.values())
    assert rows['no_fault']['prior'] == pytest.approx(0.2, abs=1e-4)


def test_observability_threshold_flags_a_hypothesis_no_live_probe_separates(monkeypatch):
    monkeypatch.setattr(diagnosis, 'LIVE_PROBES', ('redis_runtime_state',))
    loaded = diagnosis._catalogue()
    assert diagnosis._observability(loaded, 'redis_process_stopped')[1] is True
    assert diagnosis._observability(loaded, 'host_disk_pressure')[1] is False
    assert diagnosis._observability(loaded, 'no_fault')[1] is True


def test_explain_known_and_unknown_hypothesis():
    result = registry.dispatch('explain_hypothesis', {'hypothesis_id': 'worker_redis_network_failure'})
    assert result.ok
    assert set(result.data['likelihoods']) == set(diagnosis.LIVE_PROBES)
    assert result.data['expected_live_signature']['worker_network_attachment']['outcome'] == 'redis_tier_detached'
    row = diagnosis._catalogue().tests[TCP].likelihoods['worker_redis_network_failure']
    assert result.data['likelihoods'][TCP]['network_unreachable'] == pytest.approx(row['network_unreachable'])
    assert row['network_unreachable'] > 0.5
    assert result.data['knowledge']['component']
    assert result.data['expected_live_signature'][TCP]['outcome'] == 'network_unreachable'
    assert result.data['observable_live'] is True
    assert any(rel['test_id'] == TCP and rel['live'] for rel in result.data['relationships'])
    missing = registry.dispatch('explain_hypothesis', {'hypothesis_id': 'not_a_hypothesis'})
    assert not missing.ok and 'Unknown hypothesis' in missing.error


DAEMON_TRACE = {'source': 'investigation', 'decision': 'DIAGNOSED', 'reason': 'confidence threshold reached',
                'diagnosed_hypothesis': 'worker_redis_network_failure', 'stopping': {}, 'steps': [
                    {'test_id': TCP, 'status': 'completed', 'outcome': 'network_unreachable',
                     'leader_after': {'hypothesis': 'worker_redis_network_failure', 'posterior': .81}}],
                'skipped_checks': [], 'failed_checks': []}
NEW_ID = 'ab' * 16


def write_incidents(path):
    append_incident({'timestamp': 'older', 'trace': {**DAEMON_TRACE, 'decision': 'ABSTAIN'},
                     'investigation_result': {'ok': True, 'data': {'decision': 'ABSTAIN'}}}, path)
    append_incident({'incident_id': NEW_ID, 'timestamp': '2026-12-08T14:00:00+00:00', 'trace': DAEMON_TRACE,
                     'trigger_event': {'reason': 'docker_event', 'degraded': {'worker': ['detached=redis-tier']},
                                       'events': [{'action': 'disconnect'}]},
                     'investigation_result': {'ok': True, 'data': {
                         'decision': 'DIAGNOSED', 'diagnosed_hypothesis': 'worker_redis_network_failure'}}}, path)
    with path.open('a') as handle:
        handle.write('{"timestamp": "truncated by a cra')


def test_list_incidents_newest_first_with_legacy_ids(isolated_state):
    assert registry.dispatch('list_incidents', {}).data == {'total': 0, 'incidents': []}
    write_incidents(isolated_state)
    result = registry.dispatch('list_incidents', {})
    assert result.ok and result.data['total'] == 2
    assert [row['incident_id'] for row in result.data['incidents']] == [NEW_ID, 'line-1']
    assert result.data['incidents'][0]['diagnosed_hypothesis'] == 'worker_redis_network_failure'
    assert len(registry.dispatch('list_incidents', {'limit': 1}).data['incidents']) == 1


def test_get_incident_latest_by_id_and_errors(isolated_state):
    assert 'No daemon incidents' in registry.dispatch('get_incident', {}).error
    write_incidents(isolated_state)
    latest = registry.dispatch('get_incident', {})
    assert latest.ok
    assert latest.data['source'] == 'daemon_incident'
    assert latest.data['incident_id'] == NEW_ID
    assert latest.data['incident_at'] == '2026-12-08T14:00:00+00:00'
    assert latest.data['trigger_reason'] == 'docker_event'
    assert latest.data['decision'] == 'DIAGNOSED'
    assert latest.data['steps'][0]['outcome'] == 'network_unreachable'
    assert latest.data['events'] == [{'action': 'disconnect'}]
    legacy = registry.dispatch('get_incident', {'incident_id': 'line-1'})
    assert legacy.ok and legacy.data['decision'] == 'ABSTAIN'
    assert 'Unknown incident' in registry.dispatch('get_incident', {'incident_id': 'cd' * 16}).error


def test_incident_without_trace_still_reports_summary(isolated_state):
    append_incident({'timestamp': 't', 'trace': None,
                     'investigation_result': {'ok': False, 'error': 'Docker unavailable'}}, isolated_state)
    result = registry.dispatch('get_incident', {})
    assert result.ok and result.data['investigation_ok'] is False
    assert result.data['investigation_error'] == 'Docker unavailable'
    assert 'steps' not in result.data


def test_a_second_live_action_is_refused_while_one_runs(lab_env, monkeypatch):
    import threading
    started, release = threading.Event(), threading.Event()
    runs = []

    def blocking_payload(*args, **kwargs):
        runs.append(1)
        started.set()
        assert release.wait(5)
        raise RuntimeError('scripted end')

    monkeypatch.setattr(voting_app_module, 'run_live_investigation_payload', blocking_payload)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(registry.dispatch, 'run_investigation', {})
        assert started.wait(5)
        for name, arguments in (('run_investigation', {}), ('run_probe', {'probe_name': PING})):
            busy = registry.dispatch(name, arguments)
            assert not busy.ok and diagnosis.BUSY_MESSAGE in busy.error
        release.set()
        assert 'scripted end' in first.result(5).error
    assert runs == [1]
    # The lock is released after a failure, so the next action runs.
    release.set()
    assert 'scripted end' in registry.dispatch('run_investigation', {}).error
    assert runs == [1, 1]


def test_a_third_round_never_repeats_a_probe_from_the_first(lab_env, outcomes):
    scripted, calls = outcomes
    scripted[PING] = 'healthy'
    ran, previous, first_round = set(), None, None
    for _ in range(3):
        arguments = {'max_attempts': 1, 'confidence_threshold': 0.99}
        if previous:
            arguments['resume_from'] = previous
        calls.clear()
        result = registry.dispatch('run_investigation', arguments)
        assert result.ok, result.error
        assert not ran & set(calls)
        ran |= set(calls)
        first_round = first_round or set(calls)
        previous = result.data['investigation_id']
        if len(ran) == 2:
            # Targeting a first-round probe from the second round is refused.
            repeated = registry.dispatch('run_investigation', {
                'resume_from': previous, 'include_tests': sorted(first_round)})
            assert not repeated.ok and 'already ran' in repeated.error
    assert len(ran) == 3


def test_run_all_included_runs_every_included_probe_past_the_threshold(lab_env, outcomes):
    scripted, calls = outcomes
    scripted[PING] = 'healthy'
    first = registry.dispatch('run_investigation', {'max_attempts': 1, 'confidence_threshold': 0.01})
    assert first.ok, first.error
    unused = [row['test_id'] for row in first.data['skipped_checks']
              if row['reason'] == first.data['reason']][:2]
    assert len(unused) == 2
    for run_all, expected in ((False, 1), (True, 2)):
        calls.clear()
        result = registry.dispatch('run_investigation', {
            'resume_from': first.data['investigation_id'], 'include_tests': unused,
            'run_all_included': run_all, 'max_attempts': 2, 'confidence_threshold': 0.01})
        assert result.ok, result.error
        assert len(calls) == expected and set(calls) <= set(unused)


def test_incident_tools_show_only_the_active_application(isolated_state):
    incidents = isolated_state
    from backend.daemon.incidents import append_incident as add
    base = {'trigger_event': {'reason': 'docker_event'}, 'investigation_result': {'ok': False}}
    add({**base, 'incident_id': 'a' * 32}, incidents)                               # legacy: the demo lab
    add({**base, 'incident_id': 'b' * 32, 'application': 'flask-mysql'}, incidents)  # another app
    add({**base, 'incident_id': 'c' * 32, 'application': 'voting-app'}, incidents)
    listed = registry.dispatch('list_incidents', {})
    assert [i['incident_id'] for i in listed.data['incidents']] == ['c' * 32, 'a' * 32]
    assert registry.dispatch('get_incident', {}).data['incident_id'] == 'c' * 32
    assert not registry.dispatch('get_incident', {'incident_id': 'b' * 32}).ok
