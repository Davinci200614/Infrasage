"""Offline checks for the LLM tool registry: schemas, validation and wrapper wiring."""
import json
from unittest.mock import MagicMock, Mock

import pytest

from backend.core.models import Decision
from backend.daemon.incidents import append_incident
from backend.tools import registry
from backend.tools.schemas import PROBE_SERVICES
from lab.voting_app_diagnostics import CollectorManager, OPERATIONS
from scripts import demo_live_investigation
from tests.test_live_investigation import HELPER, PING, RID, RUNTIME, TCP, WID, WORKER, raw_result

PROBE_ARGS = ['--redis-id', RID, '--worker-id', WID, '--redis-host', 'redis',
              '--redis-port', '6379', '--helper-image', HELPER]


def walk(node):
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


@pytest.fixture(autouse=True)
def isolated_incidents(tmp_path, monkeypatch):
    """Never read the real daemon incident log from tests."""
    path = tmp_path / 'daemon' / 'incidents.jsonl'
    monkeypatch.setattr(registry, 'INCIDENTS_PATH', path)
    monkeypatch.setattr(registry, '_last_investigation', None)
    return path


@pytest.fixture
def lab_env(tmp_path, monkeypatch):
    manifest = tmp_path / 'manifest.json'
    manifest.write_text('{}')
    monkeypatch.setattr(registry, 'MANIFEST_PATH', manifest)
    client = MagicMock()
    monkeypatch.setattr(registry.docker, 'from_env', lambda **kwargs: client)
    lab = MagicMock()
    monkeypatch.setattr(registry, 'VotingAppLab', lambda *args: lab)
    monkeypatch.setattr(registry, 'resolve_investigation_args', lambda lab, client: (list(PROBE_ARGS), None))
    monkeypatch.setattr(registry, '_last_investigation', None)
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
        return manager

    monkeypatch.setattr(registry, 'CollectorManager', scripted_manager)
    monkeypatch.setattr(demo_live_investigation, 'CollectorManager', scripted_manager)
    return scripted, calls


def test_schema_export_is_openai_and_ollama_compatible():
    tools = registry.openai_tools()
    assert [t['function']['name'] for t in tools] == [
        'get_lab_status', 'run_probe', 'run_investigation', 'explain_trace_or_catalogue']
    for tool in tools:
        assert tool['type'] == 'function'
        parameters = tool['function']['parameters']
        assert parameters['type'] == 'object' and parameters['additionalProperties'] is False
        assert not any(isinstance(n, dict) and ('$ref' in n or '$defs' in n) for n in walk(parameters))
    investigation = tools[2]['function']['parameters']['properties']
    assert investigation['confidence_threshold']['default'] == 0.80
    assert investigation['max_attempts']['default'] == 5
    assert investigation['policy']['default'] == 'ratio'
    json.dumps(tools)


def test_probe_literals_match_adapter_operations():
    assert set(PROBE_SERVICES) == set(OPERATIONS)
    probe_enum = registry.openai_tools()[1]['function']['parameters']['properties']['probe_name']['enum']
    assert set(probe_enum) == set(OPERATIONS)


@pytest.mark.parametrize('name,arguments', [
    ('run_probe', {'probe_name': 'postgres_runtime_state', 'target_service': 'redis'}),
    ('run_probe', {'probe_name': TCP, 'target_service': 'redis'}),
    ('run_probe', {'probe_name': RUNTIME}),
    ('run_investigation', {'confidence_threshold': 0}),
    ('run_investigation', {'confidence_threshold': 1.5}),
    ('run_investigation', {'max_attempts': -1}),
    ('run_investigation', {'max_attempts': True}),
    ('run_investigation', {'max_attempts': 11}),
    ('run_investigation', {'policy': 'random'}),
    ('run_investigation', {'unexpected': 1}),
    ('get_lab_status', {'verbose': True}),
    ('explain_trace_or_catalogue', {'hypothesis_id': 'Bad Id'}),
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
    monkeypatch.setattr(registry, 'MANIFEST_PATH', tmp_path / 'absent.json')
    result = registry.dispatch('get_lab_status', '{}')
    assert not result.ok and 'No Voting App manifest' in result.error
    (tmp_path / 'absent.json').write_text('{}')

    def unavailable(**kwargs):
        raise registry.docker.errors.DockerException('Docker unavailable')
    monkeypatch.setattr(registry.docker, 'from_env', unavailable)
    result = registry.dispatch('run_investigation', None)
    assert not result.ok and 'Docker unavailable' in result.error


def test_ownership_failure_closes_client(lab_env):
    client, lab = lab_env
    lab.validate_resources.side_effect = ValueError('ownership mismatch')
    result = registry.dispatch('get_lab_status', {})
    assert not result.ok and 'ownership mismatch' in result.error
    client.close.assert_called_once()


def test_get_lab_status_reports_services_and_urls(lab_env):
    client, lab = lab_env
    lab.manifest = {'services': {'redis': 'r', 'vote': 'v', 'result': 'x'}}
    states = {'redis': 'running', 'vote': 'running', 'result': 'exited'}
    lab.owned_container.side_effect = lambda name: MagicMock(status=states[name])
    lab.service_url.return_value = 'http://127.0.0.1:8080'
    result = registry.dispatch('get_lab_status')
    assert result.ok
    assert result.data == {'services': states, 'urls': {'vote': 'http://127.0.0.1:8080', 'result': None}}
    client.close.assert_called_once()


@pytest.mark.parametrize('probe,service', [(RUNTIME, 'redis'), (WORKER, 'worker'), (PING, 'redis'), (TCP, 'worker')])
def test_run_probe_executes_exactly_one_test(probe, service, lab_env, outcomes):
    scripted, calls = outcomes
    scripted[PING] = 'healthy'
    result = registry.dispatch('run_probe', {'probe_name': probe, 'target_service': service})
    assert result.ok, result.error
    assert calls == [probe]
    assert result.data['admitted'] is True
    assert result.data['observation']['test_identifier'] == probe
    assert 'decision' not in result.data


def test_run_probe_reports_runtime_only_tcp_skip(lab_env, monkeypatch, outcomes):
    _, calls = outcomes
    reason = 'Redis has no current IP on its owned network.'
    monkeypatch.setattr(registry, 'resolve_investigation_args', lambda lab, client: (
        ['--redis-id', RID, '--worker-id', WID, '--runtime-only', '--tcp-skip-reason', reason], reason))
    result = registry.dispatch('run_probe', {'probe_name': TCP, 'target_service': 'worker'})
    assert not result.ok and reason in result.error
    assert calls == []


def test_run_investigation_defaults_diagnose_worker_network_fault(lab_env, outcomes):
    scripted, calls = outcomes
    scripted.update({PING: 'healthy', TCP: 'network_unreachable'})
    result = registry.dispatch('run_investigation', {})
    assert result.ok, result.error
    assert result.data['stopping'] == {'max_attempts': 5, 'confidence_threshold': 0.8, 'policy': 'ratio'}
    assert TCP in calls
    assert result.data['decision'] == Decision.DIAGNOSED
    assert result.data['diagnosed_hypothesis'] == 'worker_redis_network_failure'

    explained = registry.dispatch('explain_trace_or_catalogue', {})
    assert explained.ok and explained.data['source'] == 'last_investigation'
    assert [step['test_id'] for step in explained.data['steps']] == calls
    assert explained.data['steps'][-1]['leader_after']['hypothesis'] == 'worker_redis_network_failure'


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


def test_explain_without_trace_lists_catalogue(lab_env):
    result = registry.dispatch('explain_trace_or_catalogue', {})
    assert result.ok and result.data['source'] == 'catalogue'
    assert len(result.data['hypotheses']) == 15


DAEMON_TRACE = {'source': 'last_investigation', 'decision': 'DIAGNOSED', 'reason': 'confidence threshold reached',
                'diagnosed_hypothesis': 'worker_redis_network_failure', 'stopping': {}, 'steps': [
                    {'test_id': TCP, 'status': 'completed', 'outcome': 'network_unreachable',
                     'leader_after': {'hypothesis': 'worker_redis_network_failure', 'posterior': .81}}],
                'skipped_checks': [], 'failed_checks': []}


def test_explain_falls_back_to_latest_daemon_incident(isolated_incidents):
    append_incident({'timestamp': 'older', 'trace': {**DAEMON_TRACE, 'decision': 'ABSTAIN'}}, isolated_incidents)
    append_incident({'timestamp': '2026-12-08T14:00:00+00:00', 'trace': DAEMON_TRACE,
                     'trigger_event': {'reason': 'docker_event', 'degraded': {'worker': ['detached=redis-tier']}}},
                    isolated_incidents)
    with isolated_incidents.open('a') as handle:
        handle.write('{"timestamp": "truncated by a cra')
    result = registry.dispatch('explain_trace_or_catalogue', {})
    assert result.ok
    assert result.data['source'] == 'daemon_incident'
    assert result.data['incident_at'] == '2026-12-08T14:00:00+00:00'
    assert result.data['trigger_reason'] == 'docker_event'
    assert result.data['decision'] == 'DIAGNOSED'
    assert result.data['steps'][0]['outcome'] == 'network_unreachable'


def test_in_memory_trace_takes_priority_over_daemon_incident(lab_env, outcomes, isolated_incidents):
    append_incident({'timestamp': 't', 'trace': DAEMON_TRACE}, isolated_incidents)
    assert registry.dispatch('run_investigation', {}).ok
    result = registry.dispatch('explain_trace_or_catalogue', {})
    assert result.data['source'] == 'last_investigation'
    assert registry.last_investigation_explanation()['source'] == 'last_investigation'


def test_incident_without_trace_falls_back_to_catalogue(isolated_incidents):
    append_incident({'timestamp': 't', 'trace': None}, isolated_incidents)
    result = registry.dispatch('explain_trace_or_catalogue', {})
    assert result.ok and result.data['source'] == 'catalogue'
    assert registry.last_investigation_explanation() is None


def test_explain_known_and_unknown_hypothesis(lab_env):
    result = registry.dispatch('explain_trace_or_catalogue', {'hypothesis_id': 'worker_redis_network_failure'})
    assert result.ok
    assert set(result.data['likelihoods']) == set(OPERATIONS)
    assert result.data['likelihoods'][TCP]['network_unreachable'] == pytest.approx(0.6)
    assert result.data['knowledge']['component']
    missing = registry.dispatch('explain_trace_or_catalogue', {'hypothesis_id': 'not_a_hypothesis'})
    assert not missing.ok and 'Unknown hypothesis' in missing.error
