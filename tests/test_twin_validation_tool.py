"""validate_in_twin: opt-in, sandbox-only, run as a separate process. No Docker here."""
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from backend.tools import diagnosis, registry, twin_validation


@pytest.fixture
def switch(monkeypatch):
    """tests/conftest.py already points ENV_FILE at an empty temp dir and clears the switch."""
    def turn(value):
        monkeypatch.setenv(twin_validation.SWITCH, value)
    return turn


@pytest.fixture
def child(monkeypatch):
    """Script the subprocess: what it prints and how it exits."""
    calls = []
    outcome = {'report': None, 'stdout': None, 'returncode': 0, 'raise': None}

    def run(command, **kwargs):
        calls.append((command, kwargs))
        if outcome['raise']:
            raise outcome['raise']
        stdout = outcome['stdout'] if outcome['stdout'] is not None else json.dumps(outcome['report'])
        return SimpleNamespace(stdout='progress line\n' + stdout + '\n', stderr='', returncode=outcome['returncode'])

    monkeypatch.setattr(twin_validation.subprocess, 'run', run)
    return calls, outcome


def candidate(hypothesis, status, *differing):
    return {'hypothesis': hypothesis, 'fault': hypothesis, 'status': status, 'compared': 19, 'reason': None,
            'differences': [{'test_id': t, 'real': ['completed', 'stopped'], 'sandbox': ['completed', 'running']}
                            for t in differing]}


def report(*candidates, reproduced=()):
    return {'ok': True, 'evidence_kind': 'sandbox_validation', 'observed_decision': 'diagnosed',
            'candidates': list(candidates), 'reproduced': list(reproduced),
            'conclusive': len(reproduced) == 1, 'statement': 's', 'elapsed_seconds': 80.5, 'sandbox_residue': []}


def validate(*hypotheses, investigation_id=None):
    arguments = {'hypotheses': list(hypotheses)}
    if investigation_id:
        arguments['investigation_id'] = investigation_id
    return registry.dispatch('validate_in_twin', arguments)


def test_disabled_by_default_hidden_from_the_model_and_refused(switch, child):
    calls, _ = child
    assert 'validate_in_twin' not in [t['function']['name'] for t in registry.openai_tools()]
    result = validate('redis_process_stopped')
    assert not result.ok and 'disabled' in result.error and calls == []
    switch('0')
    assert not twin_validation.enabled()


def test_dotenv_switch_wins_over_the_environment(switch):
    switch('0')
    twin_validation.ENV_FILE.write_text(f'{twin_validation.SWITCH}=1\n')
    assert twin_validation.enabled()
    assert 'validate_in_twin' in [t['function']['name'] for t in registry.openai_tools()]


def test_runs_the_twin_as_a_separate_process_and_confirms(switch, child):
    switch('1')
    calls, outcome = child
    outcome['report'] = report(candidate('redis_process_stopped', 'reproduced'),
                               reproduced=['redis_process_stopped'])
    result = validate('redis_process_stopped', investigation_id='abc123def456')
    assert result.ok, result.error
    command, kwargs = calls[0]
    assert command[:3] == [sys.executable, '-m', 'backend.twin.agent_validation']
    assert '--allow-fault-injection' in command and command[-2:] == ['--hypothesis', 'redis_process_stopped']
    assert kwargs['cwd'] == twin_validation.ROOT and kwargs['timeout'] == twin_validation.TIMEOUT_SECONDS
    data = result.data
    assert data['interpretation'] == 'confirmed' and data['validated_hypothesis'] == 'redis_process_stopped'
    assert data['enters_posterior'] is False and data['evidence_kind'] == 'sandbox_validation'
    assert data['investigation_id'] == 'abc123def456'


@pytest.mark.parametrize('candidates, reproduced, expected, differing', [
    ([candidate('worker_process_stopped', 'different', 'redis_runtime_state', 'not_a_probe')], [],
     'refuted', ['redis_runtime_state']),
    ([candidate('redis_service_degraded', 'no_fault')], [], 'not_testable', []),
    ([candidate('a', 'reproduced'), candidate('b', 'reproduced')], ['a', 'b'], 'inconclusive', []),
    ([candidate('a', 'skipped')], [], 'inconclusive', []),
])
def test_interpretations(switch, child, candidates, reproduced, expected, differing):
    switch('1')
    _, outcome = child
    outcome['report'] = report(*candidates, reproduced=reproduced)
    hypotheses = [c['hypothesis'] for c in candidates]
    known = set(diagnosis._catalogue().initial_prior)
    if not set(hypotheses) <= known:
        hypotheses = ['redis_process_stopped']
    result = validate(*hypotheses)
    assert result.ok, result.error
    assert result.data['interpretation'] == expected and result.data['differing_probes'] == differing


@pytest.mark.parametrize('stdout, returncode, raised, message', [
    ('not json', 1, None, 'returned no report'),
    (json.dumps({'ok': False, 'error': 'warm-up failed'}), 1, None, 'warm-up failed'),
    ('', 0, subprocess.TimeoutExpired('x', 600), 'exceeded'),
])
def test_failures_are_returned_as_data(switch, child, stdout, returncode, raised, message):
    switch('1')
    _, outcome = child
    outcome.update(stdout=stdout, returncode=returncode, **{'raise': raised})
    result = validate('redis_process_stopped')
    assert not result.ok and message in result.error


@pytest.mark.parametrize('hypotheses, message', [
    (['not_a_cause'], 'Unknown hypothesis'),
    (['a', 'b', 'c'], 'Invalid arguments'),
    ([], 'Invalid arguments'),
    (['redis_process_stopped', 'redis_process_stopped'], 'Invalid arguments'),
    (['Bad Name'], 'Invalid arguments'),
])
def test_arguments_are_checked_before_any_process_starts(switch, child, hypotheses, message):
    switch('1')
    calls, _ = child
    result = validate(*hypotheses)
    assert not result.ok and message in result.error and calls == []


def test_shares_the_live_action_lock(switch, child):
    switch('1')
    calls, _ = child
    with diagnosis.exclusive_live_action():
        result = validate('redis_process_stopped')
    assert not result.ok and diagnosis.BUSY_MESSAGE in result.error and calls == []
