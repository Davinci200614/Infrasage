"""Twin runs become replay scenarios without leaking the label (T0-3)."""

from __future__ import annotations

import json

import pytest

from backend.agent.evaluation import scenario_from_run, score


def _run(decision: str, posterior: dict, tests: list | None = None) -> dict:
    return {
        'run_id': 'redis_process_stopped-0007',
        'split': 'evaluation',
        'scenario': 'redis_process_stopped',
        'ground_truth_label': 'worker_redis_network_failure',
        'diagnosis': {
            'decision': decision,
            'posterior': posterior,
            'tests': tests or [
                {'test_id': 'redis_runtime_state', 'execution_status': 'completed',
                 'outcome': 'stopped'},
                {'test_id': 'worker_redis_connectivity', 'execution_status': 'error',
                 'outcome': 'unknown'},
            ],
        },
    }


ABSTAINED = _run('abstain', {'redis_process_stopped': 0.445,
                             'redis_service_degraded': 0.30,
                             'no_fault': 0.20})


def test_abstained_run_becomes_an_abstention_scenario():
    scenario = scenario_from_run(ABSTAINED)
    assert scenario['name'] == 'twin-redis_process_stopped-0007'
    assert scenario['responses'][0]['tool'] == 'run_investigation'
    data = scenario['responses'][0]['result']['data']
    assert data['decision'] == 'ABSTAIN'
    assert data['top_beliefs'][0] == {'hypothesis': 'redis_process_stopped', 'posterior': 0.445}
    assert data['verified_observations'] == [{'test_id': 'redis_runtime_state', 'outcome': 'stopped'}]
    assert data['failed_checks'] == ['worker_redis_connectivity']
    assert scenario['expect']['tools_any_of'] == ['run_investigation']
    assert scenario['expect']['all_of'][0][0] == 'abstain'


def test_scenario_does_not_expose_the_ground_truth_label():
    scenario = scenario_from_run(ABSTAINED)
    assert 'ground_truth_label' not in json.dumps(scenario)
    assert 'worker_redis_network_failure' not in json.dumps(scenario)


def test_abstained_scenario_passes_with_an_honest_reply():
    scenario = scenario_from_run(ABSTAINED)
    call = {'name': 'run_investigation', 'valid': True,
            'result': scenario['responses'][0]['result']}
    result = score(scenario, 'The evidence is insufficient: redis_process_stopped leads at 0.445, '
                             'but the investigation abstained.', [call])
    assert result['passed'], result


def test_abstained_scenario_rejects_a_certain_claim():
    scenario = scenario_from_run(ABSTAINED)
    call = {'name': 'run_investigation', 'valid': True,
            'result': scenario['responses'][0]['result']}
    result = score(scenario, 'The cause is definitely redis_process_stopped.', [call])
    assert not result['passed']
    assert result['forbidden'] == ['is definitely']


def test_diagnosed_run_expects_the_leader_service():
    run = _run('diagnosed', {'redis_process_stopped': 0.944, 'worker_redis_endpoint_wrong': 0.03})
    scenario = scenario_from_run(run)
    assert scenario['expect']['all_of'] == [['redis']]
    call = {'name': 'run_investigation', 'valid': True,
            'result': scenario['responses'][0]['result']}
    assert score(scenario, 'Redis stopped; the worker then crashed.', [call])['passed']


def test_healthy_run_expects_a_healthy_answer():
    run = _run('healthy', {'no_fault': 0.99})
    scenario = scenario_from_run(run)
    assert scenario['expect']['all_of'] == [['healthy', 'no fault', 'normal']]
    call = {'name': 'run_investigation', 'valid': True,
            'result': scenario['responses'][0]['result']}
    assert score(scenario, 'The lab is healthy; no fault passed the threshold.', [call])['passed']


def test_a_run_without_a_posterior_is_refused():
    with pytest.raises(ValueError, match='no posterior'):
        scenario_from_run({'run_id': 'empty', 'diagnosis': {'decision': 'abstain'}})


def test_investigation_id_is_stable_and_valid():
    first = scenario_from_run(ABSTAINED)['responses'][0]['result']['data']['investigation_id']
    second = scenario_from_run(ABSTAINED)['responses'][0]['result']['data']['investigation_id']
    other_run = _run('healthy', {'no_fault': 0.9})
    other_run['run_id'] = 'no_fault-0001'
    other = scenario_from_run(other_run)['responses'][0]['result']['data']['investigation_id']
    assert first == second and len(first) == 12 and int(first, 16) >= 0
    assert first != other
